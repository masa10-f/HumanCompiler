# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

import logging
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from humancompiler_api.agent_audit import AgentAuditMiddleware
from humancompiler_api.client_ip import TrustedClientIPMiddleware
from humancompiler_api.config import settings
from humancompiler_api.common.error_handlers import (
    ServiceError,
    service_exception_handler,
)
from humancompiler_api.database import db
from humancompiler_api.mcp_server import MCP_PATH, mcp_app, mcp_lifespan
from humancompiler_api.performance_monitor import performance_monitor
from humancompiler_api.rate_limiter import configure_rate_limiting, limiter
from humancompiler_api.exceptions import (
    HumanCompilerException,
    general_exception_handler,
    http_exception_handler,
    humancompiler_exception_handler,
    pydantic_validation_exception_handler,
    validation_exception_handler,
)
from humancompiler_api.routers import (
    agent_attachments,
    agent_proposals,
    agent_runs,
    agent_tokens,
    agent_v1,
    agent_worker,
    agent_writes,
    ai_planning,
    context_export,
    daily_plans,
    dashboard,
    data_export,
    goal_dependencies,
    goals,
    hooks,
    logs,
    monitoring,
    note_attachments,
    notes,
    notifications,
    progress,
    proposals,
    projects,
    quick_tasks,
    reports,
    reschedule,
    scheduler,
    simple_backup_api,
    tasks,
    timeline,
    triage,
    users,
    user_settings,
    websocket,
    weekly_notes,
    weekly_rhythm,
    work_sessions,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # The MCP session manager runs for the whole life of the app, around the
    # existing startup and shutdown.
    async with mcp_lifespan():
        async with _app_lifespan(app):
            yield


@asynccontextmanager
async def _app_lifespan(app: FastAPI):
    # Startup
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)
    logger.info("🚀 FastAPI server starting up...")

    # Database migrations are now run manually before deployment
    # Use: python migrate.py apply
    # Auto-migration disabled for faster startup (Fly.io health check timeout)
    logger.info("💡 Migrations should be run manually: python migrate.py apply")

    # Log configuration info
    logger.info(f"Environment: {settings.environment}")
    logger.info(f"Host: {settings.host}, Port: {settings.port}")
    logger.info(f"Debug mode: {settings.debug}")

    # Test database connection (non-blocking)
    try:
        if await db.health_check():
            logger.info("✅ Database connection successful")

            # Run database migrations (使用の際はmigration_manager.pyを利用してください)
            logger.info(
                "💡 マイグレーション実行時は 'python migrate.py apply' を使用してください"
            )

            # Setup performance monitoring
            engine = db.get_engine()
            performance_monitor.setup_listeners(engine)
            logger.info("✅ Performance monitoring enabled")

            # Pre-warm connection pool to trigger dialect initialization
            # (select pg_catalog.version()) during startup with retries,
            # instead of failing on the first user request.
            if db.warm_pool(max_retries=3, retry_delay=2.0):
                logger.info("✅ Connection pool pre-warmed")
            else:
                logger.warning(
                    "⚠️ Connection pool warm-up failed — first request may be slow"
                )

            # Simple backup system (ローカル定期バックアップはcronで実行)
            logger.info(
                "💡 バックアップ設定は docs/dev/local-backup-guide.md を参照してください"
            )

            # Start notification scheduler (Issue #228)
            try:
                from humancompiler_api.scheduler.notification_scheduler import (
                    start_notification_scheduler,
                )

                if start_notification_scheduler():
                    logger.info("✅ Notification scheduler started")
            except Exception as e:
                logger.warning(f"⚠️ Failed to start notification scheduler: {e}")
        else:
            logger.warning("⚠️ Database connection failed, continuing in degraded mode")
    except Exception as e:
        logger.warning(
            f"⚠️ Database health check error: {e}, continuing in degraded mode"
        )

    logger.info("✅ FastAPI server startup complete")
    yield
    # Shutdown
    logger.info("🔄 FastAPI server shutting down...")

    # Stop notification scheduler (Issue #228)
    try:
        from humancompiler_api.scheduler.notification_scheduler import (
            stop_notification_scheduler,
        )

        if stop_notification_scheduler():
            logger.info("✅ Notification scheduler stopped")
    except Exception as e:
        logger.warning(f"⚠️ Failed to stop notification scheduler: {e}")

    # Simple backup system - no scheduler to stop
    logger.info("✅ Server shutdown complete")


# Browsers can't set headers on WebSocket, so the client sends its access token
# as ?token=..., and uvicorn logs the full path with query string. Mask it so
# valid tokens never land in the logs.
_TOKEN_QUERY_RE = re.compile(r"(?<=[?&]token=)[^&\s\"]+")


class RedactTokenFilter(logging.Filter):
    """Mask ?token=... query values in log records"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _TOKEN_QUERY_RE.sub("[REDACTED]", record.msg)
        # Keep args as a tuple: uvicorn's AccessFormatter unpacks it
        if isinstance(record.args, tuple):
            record.args = tuple(
                _TOKEN_QUERY_RE.sub("[REDACTED]", arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


for _logger_name in ("uvicorn.error", "uvicorn.access"):
    logging.getLogger(_logger_name).addFilter(RedactTokenFilter())


# Initialize FastAPI app
app = FastAPI(
    title=settings.api_title,
    description=settings.api_description,
    version=settings.api_version,
    lifespan=lifespan,
)


# Configure CORS with dynamic Vercel domain support
def is_origin_allowed(origin: str) -> bool:
    """Check if origin is allowed based on our CORS policy"""
    logger = logging.getLogger(__name__)

    # Enhanced logging for debugging
    logger.info(f"CORS: Checking origin: {origin}")

    # Extract domain info for debugging
    if origin.endswith(".vercel.app"):
        subdomain = (
            origin.replace("https://", "")
            .replace("http://", "")
            .replace(".vercel.app", "")
        )
        logger.info(f"CORS: Vercel subdomain extracted: '{subdomain}'")

    # Check static allowed origins
    if origin in settings.cors_origins_list:
        logger.info(f"CORS: Origin {origin} allowed by static list")
        return True

    # Check dynamic Vercel domains
    if settings.is_vercel_domain_allowed(origin):
        logger.info(f"CORS: Origin {origin} allowed by Vercel domain check")
        return True

    # Check Fly.io API domains (for cross-environment access)
    if settings.is_fly_domain_allowed(origin):
        logger.info(f"CORS: Origin {origin} allowed by Fly.io domain check")
        return True

    logger.warning(
        f"CORS: Origin {origin} BLOCKED - not in allowed list or domain patterns"
    )
    logger.info(f"CORS: Available static origins: {settings.cors_origins_list}")
    return False


# Slow request threshold in seconds
SLOW_REQUEST_THRESHOLD = 1.0


# Record agent requests in agent_audit_logs. Added before rate limiting so it
# runs inside DefaultRateLimitMiddleware: the default 429s are not recorded.
app.add_middleware(AgentAuditMiddleware)

# Configure rate limiting. Registered before the CORS middleware so the limiter
# runs inside it and 429 responses still get CORS headers.
configure_rate_limiting(app)


# Custom CORS middleware for dynamic Vercel domains + request timing
@app.middleware("http")
async def cors_middleware(request, call_next):
    perf_logger = logging.getLogger("humancompiler.perf")
    origin = request.headers.get("origin")

    # Handle preflight requests first
    if request.method == "OPTIONS":
        if origin and is_origin_allowed(origin):
            # Create a successful OPTIONS response
            from fastapi.responses import Response

            preflight_response = Response(status_code=200)
            preflight_response.headers["Access-Control-Allow-Origin"] = origin
            preflight_response.headers["Access-Control-Allow-Credentials"] = "true"
            preflight_response.headers["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
            # "*" does not cover Authorization, so reflect the requested headers.
            preflight_response.headers["Access-Control-Allow-Headers"] = (
                request.headers.get("access-control-request-headers") or "*"
            )
            preflight_response.headers["Vary"] = (
                "Origin, Access-Control-Request-Headers"
            )
            preflight_response.headers["Access-Control-Max-Age"] = "86400"
            return preflight_response

    # Start timing
    start_time = time.monotonic()

    # Wrap call_next in try-catch to ensure CORS headers are always added
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception as e:
        # Preserve exception handler behavior while still adding CORS headers.
        if isinstance(e, HTTPException):
            status_code = e.status_code
            response = await http_exception_handler(request, e)
        else:
            response = await general_exception_handler(request, e)

    # Log request timing
    duration = time.monotonic() - start_time
    method = request.method
    path = request.url.path

    if duration >= SLOW_REQUEST_THRESHOLD:
        perf_logger.warning("SLOW %s %s %d %.3fs", method, path, status_code, duration)
    else:
        perf_logger.info("%s %s %d %.3fs", method, path, status_code, duration)

    # Add timing header for client-side observability
    response.headers["X-Response-Time"] = f"{duration:.3f}s"

    # Always add CORS headers for allowed origins
    if origin and is_origin_allowed(origin):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = (
            "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        )
        response.headers["Access-Control-Allow-Headers"] = "*"
        response.headers["Access-Control-Max-Age"] = "86400"

    return response


# Remove standard CORS middleware - using custom CORS middleware only
# The custom cors_middleware function above handles all CORS processing

# Rewrite the client address from Fly-Client-IP (Issue #358). Added last so it
# is the outermost middleware and everything below sees the trusted IP.
app.add_middleware(TrustedClientIPMiddleware)

# Add exception handlers
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(ValidationError, pydantic_validation_exception_handler)
app.add_exception_handler(ServiceError, service_exception_handler)
app.add_exception_handler(HumanCompilerException, humancompiler_exception_handler)
app.add_exception_handler(Exception, general_exception_handler)

# Include API routers
app.include_router(users.router, prefix="/api")
app.include_router(dashboard.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(goals.router, prefix="/api")
app.include_router(tasks.router, prefix="/api")
app.include_router(goal_dependencies.router)
app.include_router(logs.router, prefix="/api")
app.include_router(progress.router, prefix="/api")
app.include_router(scheduler.router, prefix="/api")
app.include_router(daily_plans.router, prefix="/api")
app.include_router(timeline.router, prefix="/api/timeline", tags=["timeline"])
app.include_router(quick_tasks.router, prefix="/api")
app.include_router(ai_planning.router, prefix="/api")
app.include_router(reports.router, prefix="/api")
app.include_router(user_settings.router)
app.include_router(monitoring.router)
app.include_router(simple_backup_api.router)
app.include_router(data_export.router, tags=["data-export"])
app.include_router(agent_tokens.router)
app.include_router(agent_v1.router)
app.include_router(agent_proposals.router)
app.include_router(agent_writes.router)
app.include_router(agent_attachments.router)
app.include_router(agent_worker.router)
app.include_router(agent_runs.router, prefix="/api")
app.include_router(agent_runs.workers_router, prefix="/api")
app.include_router(proposals.router, prefix="/api")
app.include_router(hooks.router, prefix="/api")
app.include_router(work_sessions.router, prefix="/api")
# Issue #227: Reschedule router
app.include_router(reschedule.router, prefix="/api")
# Issue #228: Notification/Escalation routers
app.include_router(notifications.router, prefix="/api")
app.include_router(websocket.router)
# Context notes router
app.include_router(notes.router, prefix="/api")
app.include_router(note_attachments.router, prefix="/api")
app.include_router(context_export.router, prefix="/api")
# Capacity triage router
app.include_router(triage.router, prefix="/api")
# Weekday template for daily notes
app.include_router(weekly_rhythm.router, prefix="/api")
app.include_router(weekly_notes.router, prefix="/api")


# MCP server (Streamable HTTP). A route, not a mount: a mount at /mcp would
# redirect POST /mcp to /mcp/ with a 307.
app.add_route(MCP_PATH, mcp_app, include_in_schema=False)


# Health check endpoint
@app.get("/health")
@limiter.limit("1000 per minute")
async def health_check(request: Request):
    """Health check endpoint"""
    db_healthy = await db.health_check()

    # Minimal information exposure for security
    if db_healthy:
        return JSONResponse({"status": "healthy", "message": "OK"})
    else:
        return JSONResponse(
            {"status": "unhealthy", "message": "Service temporarily unavailable"},
            status_code=503,
        )


# Root endpoint
@app.get("/")
@limiter.limit("1000 per minute")
async def root(request: Request):
    """Root endpoint with API information"""
    # Minimal information exposure for security
    return JSONResponse({"message": "HumanCompiler API", "status": "active"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "humancompiler_api.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        reload_dirs=["./"],
    )
