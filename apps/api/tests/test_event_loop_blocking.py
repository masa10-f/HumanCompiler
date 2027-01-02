# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Blocking database work must never run on the event loop.

A synchronous query in an ``async def`` handler stops every other request, the
health check and the return of connections to the pool. With the pool exhausted,
that deadlocked production until Supavisor's 60s checkout timeout.
"""

import asyncio
import importlib
import inspect
import pkgutil
import tomllib
import typing
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from sqlmodel import Session

from humancompiler_api import database, routers
from humancompiler_api.auth import AuthUser, get_current_user
from humancompiler_api.main import app
from humancompiler_api.routers import goal_dependencies

# The pool size set in Supabase for the production project.
SUPAVISOR_POOL_SIZE = 15


def _endpoints() -> dict[str, typing.Callable]:
    found = {}
    for info in pkgutil.iter_modules(routers.__path__):
        module = importlib.import_module(f"{routers.__name__}.{info.name}")
        for value in vars(module).values():
            if isinstance(value, APIRouter):
                for route in value.routes:
                    if isinstance(route, APIRoute):
                        name = f"{info.name}.{route.endpoint.__name__}"
                        found[name] = route.endpoint
    return found


def _takes_session(endpoint: typing.Callable) -> bool:
    hints = typing.get_type_hints(inspect.unwrap(endpoint))
    return Session in hints.values()


def test_endpoints_with_a_database_session_are_not_async():
    endpoints = _endpoints()
    with_session = {n: e for n, e in endpoints.items() if _takes_session(e)}
    # Guards the test itself: the routers were found and their hints resolved.
    assert len(with_session) > 100

    blocking = [n for n, e in with_session.items() if inspect.iscoroutinefunction(e)]
    assert blocking == [], "declare these with `def`, so they run in a worker thread"


@pytest.mark.asyncio
async def test_goal_dependencies_query_runs_off_the_event_loop(monkeypatch):
    on_loop = []

    def get_goal_dependencies(*_args):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return []

    monkeypatch.setattr(
        goal_dependencies.goal_service, "get_goal_dependencies", get_goal_dependencies
    )
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: AuthUser(user_id=str(uuid4()), email="test@example.com"),
    )
    monkeypatch.setitem(app.dependency_overrides, database.get_db, lambda: None)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/api/goal-dependencies/goal/{uuid4()}/")

    assert response.status_code == 200
    assert on_loop == [False]


def test_production_and_preview_pools_fit_in_supavisor_together():
    """Both apps use the production database (see fly.preview.toml)."""
    api_root = Path(database.__file__).parents[2]
    production = tomllib.loads((api_root / "fly.toml").read_text())["env"]
    preview = tomllib.loads((api_root / "fly.preview.toml").read_text())["env"]

    def most_connections(env: dict[str, str]) -> int:
        return int(env.get("DB_POOL_SIZE", database.POOL_SIZE_DEFAULT)) + int(
            env.get("DB_MAX_OVERFLOW", database.MAX_OVERFLOW_DEFAULT)
        )

    assert (
        most_connections(production) + most_connections(preview) < SUPAVISOR_POOL_SIZE
    )


def test_pool_gives_up_before_the_health_check_disposes_the_engine():
    assert database.POOL_TIMEOUT_DEFAULT < database.DB_HEALTH_CHECK_TIMEOUT_SECONDS
