"""Timeline visualization API endpoints for project progress tracking"""

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, select
from sqlalchemy.orm import selectinload

from ..auth import get_current_user, AuthUser
from ..database import get_session
from ..rate_limiter import limiter
from ..config import settings
from ..models import (
    Project,
    Goal,
    Task,
    TaskStatus,
    GoalStatus,
    SortBy,
    SortOrder,
    TriageCapacitySettings,
)
from .schemas.timeline import (
    GoalTimelineData,
    ProjectCapacity,
    ProjectInfo,
    ProjectOverviewData,
    ProjectStatistics,
    ProjectTimelineResponse,
    TaskTimelineData,
    TimelineInfo,
    TimelineOverviewInfo,
    TimelineOverviewResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter()

F = TypeVar("F", bound=Callable[..., Awaitable[Any]])


# Defaults mirror a fresh TriageCapacitySettings row (40h/week, 5h buffer).
DEFAULT_WEEKLY_CAPACITY_HOURS = Decimal("40.00")
DEFAULT_MEETING_BUFFER_HOURS = Decimal("5.00")


def resolve_project_capacity(
    session: Session, user_id: UUID, project_id: UUID
) -> ProjectCapacity:
    """Derive a project's weekly work hours from the triage capacity settings.

    The weekly hours available to a project are the user's effective weekly
    capacity (working hours minus buffer) multiplied by the project's effort
    ratio, the same budget capacity triage assigns once allocations are saved.

    Without saved settings, triage splits the capacity equally among the
    buckets that have candidates at that moment. The timeline does not mirror
    that split; it reports a 0% effort ratio so the page can ask the user to
    set one.
    """
    capacity_settings = session.exec(
        select(TriageCapacitySettings).where(TriageCapacitySettings.user_id == user_id)
    ).first()

    if capacity_settings is None:
        weekly_capacity = DEFAULT_WEEKLY_CAPACITY_HOURS
        meeting_buffer = DEFAULT_MEETING_BUFFER_HOURS
        effort_percent = 0
    else:
        weekly_capacity = Decimal(str(capacity_settings.weekly_capacity_hours))
        meeting_buffer = Decimal(str(capacity_settings.meeting_buffer_hours))
        allocations = capacity_settings.project_allocations_json or {}
        raw_percent = allocations.get(str(project_id))
        # Keys are saved without the "project:" prefix since normalisation was
        # added; the prefixed lookup only covers rows saved before that.
        if raw_percent is None:
            raw_percent = allocations.get(f"project:{project_id}", 0)
        try:
            effort_percent = min(100, max(0, int(raw_percent)))
        except (TypeError, ValueError):
            effort_percent = 0

    effective_capacity = max(Decimal("0"), weekly_capacity - meeting_buffer)
    weekly_work_hours = effective_capacity * Decimal(effort_percent) / Decimal(100)

    return ProjectCapacity(
        weekly_capacity_hours=float(weekly_capacity),
        meeting_buffer_hours=float(meeting_buffer),
        effective_capacity_hours=float(effective_capacity),
        effort_percent=effort_percent,
        weekly_work_hours=round(float(weekly_work_hours), 2),
        configured=capacity_settings is not None,
    )


def conditional_rate_limit(rate: str) -> Callable[[F], F]:
    """Apply rate limiting only in non-test environments"""

    def decorator(func: F) -> F:
        if settings.environment == "test":
            return func
        else:
            # Ensure proper async handling and response wrapping
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                # Apply rate limiting
                limited_func = limiter.limit(rate)(func)
                return await limited_func(*args, **kwargs)

            return wrapper

    return decorator


def build_project_timeline(
    session: Session,
    project: Project,
    *,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    time_unit: str = "day",
) -> ProjectTimelineResponse:
    """Timeline data of ``project``: its goals, tasks, recorded work and capacity.

    The caller checks that the project belongs to the user. Also serves the
    agent API's ``GET /api/agent/v1/projects/{id}/timeline``, which the
    roadmap CLI (``packages/cli``) draws from.
    """
    # Set default date range if not provided
    if not start_date:
        start_date = project.created_at.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    if not end_date:
        end_date = datetime.now().replace(
            hour=23, minute=59, second=59, microsecond=999999
        )

    # Get all goals for the project with tasks, logs, and dependencies in a single query (fix N+1 problem)
    goals_statement = (
        select(Goal)
        .options(
            selectinload(Goal.tasks).selectinload(Task.logs),
            selectinload(Goal.dependencies),
            selectinload(Goal.dependent_goals),
        )
        .where(Goal.project_id == project.id)
    )
    goals = session.exec(goals_statement).all()

    goals_data: list[GoalTimelineData] = []

    for goal in goals:
        # Use preloaded tasks from the relationship (N+1 problem fixed)
        tasks = goal.tasks

        # Get dependency goal IDs
        dependency_ids = [str(dep.depends_on_goal_id) for dep in goal.dependencies]

        tasks_data: list[TaskTimelineData] = []
        # Timestamps of recorded work, used to place past work on the chart.
        # Logs on cancelled tasks are included: that effort was really spent.
        goal_log_times: list[datetime] = []
        for task in tasks:
            # Use preloaded logs from the relationship (N+1 problem fixed)
            logs = task.logs

            total_actual_minutes = sum(log.actual_minutes for log in logs)
            # A log is recorded after its work, so the work began
            # `actual_minutes` before the log's timestamp. Logs carry no
            # separate work date, so work entered in bulk later is placed
            # at the time it was entered.
            work_spans = [
                (
                    log.created_at - timedelta(minutes=log.actual_minutes),
                    log.created_at,
                )
                for log in logs
                if log.created_at is not None
            ]
            first_logged_at = (
                min(start for start, _ in work_spans) if work_spans else None
            )
            last_logged_at = max(end for _, end in work_spans) if work_spans else None
            if first_logged_at is not None:
                goal_log_times.append(first_logged_at)
            if last_logged_at is not None:
                goal_log_times.append(last_logged_at)
            estimate_minutes = float(task.estimate_hours) * 60
            progress_percentage = (
                min((total_actual_minutes / estimate_minutes) * 100, 100)
                if estimate_minutes > 0
                else 0
            )

            # Determine task status color
            status_color = _get_status_color(task.status, progress_percentage)

            tasks_data.append(
                TaskTimelineData(
                    id=str(task.id),
                    title=task.title,
                    description=task.note_excerpt,
                    status=task.status,
                    estimate_hours=float(task.estimate_hours),
                    due_date=task.due_date.isoformat() if task.due_date else None,
                    commitment=task.commitment,
                    created_at=task.created_at.isoformat(),
                    updated_at=task.updated_at.isoformat(),
                    progress_percentage=round(progress_percentage, 1),
                    status_color=status_color,
                    actual_hours=round(total_actual_minutes / 60, 2),
                    logs_count=len(logs),
                    first_logged_at=first_logged_at.isoformat()
                    if first_logged_at
                    else None,
                    last_logged_at=last_logged_at.isoformat()
                    if last_logged_at
                    else None,
                )
            )

        # Sort tasks by created_at for timeline display
        tasks_data.sort(key=lambda x: x.created_at)

        goals_data.append(
            GoalTimelineData(
                id=str(goal.id),
                title=goal.title,
                description=goal.description,
                status=goal.status,
                estimate_hours=float(goal.estimate_hours),
                start_date=None,
                end_date=None,
                due_date=goal.due_date.isoformat() if goal.due_date else None,
                commitment=goal.commitment,
                dependencies=dependency_ids,
                created_at=goal.created_at.isoformat(),
                updated_at=goal.updated_at.isoformat(),
                tasks=tasks_data,
                actual_start_date=min(goal_log_times).isoformat()
                if goal_log_times
                else None,
                actual_end_date=max(goal_log_times).isoformat()
                if goal_log_times
                else None,
            )
        )

    # Sort goals by created_at for timeline display
    goals_data.sort(key=lambda x: x.created_at)

    capacity = resolve_project_capacity(session, project.owner_id, project.id)

    return ProjectTimelineResponse(
        project=ProjectInfo(
            id=str(project.id),
            title=project.title,
            description=project.description,
            status=project.status,
            weekly_work_hours=capacity.weekly_work_hours,
            capacity=capacity,
            created_at=project.created_at.isoformat(),
            updated_at=project.updated_at.isoformat(),
        ),
        timeline=TimelineInfo(
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            time_unit=time_unit,
        ),
        goals=goals_data,
    )


@router.get("/projects/{project_id}", response_model=ProjectTimelineResponse)
async def get_project_timeline(
    project_id: UUID,
    start_date: datetime = Query(None, description="Timeline start date"),
    end_date: datetime = Query(None, description="Timeline end date"),
    time_unit: str = Query("day", description="Time unit: day, week, month"),
    sort_by: SortBy = Query(SortBy.STATUS, description="Sort field"),
    sort_order: SortOrder = Query(SortOrder.ASC, description="Sort order"),
    current_user: AuthUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ProjectTimelineResponse:
    """
    Get timeline data for a specific project

    Returns project timeline with goals and tasks arranged by time periods.
    The project's weekly work hours come from the capacity triage settings
    (effective weekly capacity x the project's effort ratio).
    """
    try:
        logger.info(
            f"Getting timeline for project {project_id}, user {current_user.user_id} ({current_user.email})"
        )

        # Verify project ownership
        project = session.get(Project, project_id)
        logger.info(f"Project lookup result: {project is not None}")

        if not project:
            logger.warning(f"Project {project_id} not found in database")
            raise HTTPException(status_code=404, detail="Project not found")

        logger.info(f"Project found: {project.title}, owner: {project.owner_id}")
        logger.info(
            f"Type check - project.owner_id: {type(project.owner_id)}, current_user.user_id: {type(current_user.user_id)}"
        )
        logger.info(
            f"Values - project.owner_id: '{project.owner_id}', current_user.user_id: '{current_user.user_id}'"
        )

        # Convert both to strings for comparison to avoid UUID vs string issues
        project_owner_str = str(project.owner_id)
        user_id_str = str(current_user.user_id)

        if project_owner_str != user_id_str:
            logger.warning(
                f"Project {project_id} ownership mismatch: owner={project_owner_str}, user={user_id_str}"
            )
            raise HTTPException(status_code=404, detail="Project not found")

        logger.info(f"Project ownership verified for {project_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error verifying project {project_id}: {e}", exc_info=True)
        # Don't expose internal errors to client in production
        if settings.environment == "development":
            detail = f"Failed to verify project: {str(e)}"
        else:
            detail = "Internal server error occurred while verifying project"
        raise HTTPException(status_code=500, detail=detail)

    try:
        return build_project_timeline(
            session,
            project,
            start_date=start_date,
            end_date=end_date,
            time_unit=time_unit,
        )

    except Exception as e:
        logger.error(
            f"Error getting project timeline for project {project_id}: {e}",
            exc_info=True,
        )
        # Don't expose internal errors to client in production
        if settings.environment == "development":
            detail = f"Failed to get project timeline: {str(e)}"
        else:
            detail = "Internal server error occurred while retrieving project timeline"

        raise HTTPException(status_code=500, detail=detail)


@router.get("/overview", response_model=TimelineOverviewResponse)
async def get_timeline_overview(
    start_date: datetime = Query(None, description="Timeline start date"),
    end_date: datetime = Query(None, description="Timeline end date"),
    current_user: AuthUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> TimelineOverviewResponse:
    """
    Get timeline overview for all projects of the current user

    Returns summary timeline data for dashboard display
    """
    try:
        logger.info(
            f"Getting timeline overview for user {current_user.user_id} ({current_user.email})"
        )
        # Set default date range if not provided
        if not start_date:
            # Default to last 3 months
            start_date = (datetime.now() - timedelta(days=90)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
        if not end_date:
            end_date = datetime.now().replace(
                hour=23, minute=59, second=59, microsecond=999999
            )

        # Get all projects for the user with goals and tasks preloaded (fix N+1 problem)
        # Convert user_id to UUID for proper comparison
        user_id = current_user.user_id
        if isinstance(user_id, str):
            from uuid import UUID

            user_id = UUID(user_id)

        projects_statement = (
            select(Project)
            .options(selectinload(Project.goals).selectinload(Goal.tasks))
            .where(Project.owner_id == user_id)
        )
        projects = session.exec(projects_statement).all()

        logger.info(f"Found {len(projects)} projects for user {current_user.user_id}")

        if len(projects) == 0:
            logger.warning(f"No projects found for user {current_user.user_id}")

        projects_data: list[ProjectOverviewData] = []

        for project in projects:
            # Use preloaded goals from the relationship (N+1 problem fixed)
            goals = project.goals

            total_goals = len(goals)
            completed_goals = len(
                [g for g in goals if g.status == GoalStatus.COMPLETED]
            )
            in_progress_goals = len(
                [g for g in goals if g.status == GoalStatus.IN_PROGRESS]
            )

            # Get all tasks for this project from preloaded relationships (N+1 problem fixed)
            all_tasks = []
            for goal in goals:
                all_tasks.extend(goal.tasks)

            total_tasks = len(all_tasks)
            completed_tasks = len(
                [t for t in all_tasks if t.status == TaskStatus.COMPLETED]
            )
            in_progress_tasks = len(
                [t for t in all_tasks if t.status == TaskStatus.IN_PROGRESS]
            )

            projects_data.append(
                ProjectOverviewData(
                    id=str(project.id),
                    title=project.title,
                    description=project.description,
                    status=project.status,
                    created_at=project.created_at.isoformat(),
                    updated_at=project.updated_at.isoformat(),
                    statistics=ProjectStatistics(
                        total_goals=total_goals,
                        completed_goals=completed_goals,
                        in_progress_goals=in_progress_goals,
                        total_tasks=total_tasks,
                        completed_tasks=completed_tasks,
                        in_progress_tasks=in_progress_tasks,
                        goals_completion_rate=round(
                            (completed_goals / total_goals) * 100, 1
                        )
                        if total_goals > 0
                        else 0,
                        tasks_completion_rate=round(
                            (completed_tasks / total_tasks) * 100, 1
                        )
                        if total_tasks > 0
                        else 0,
                    ),
                )
            )

        # Sort projects by updated_at (most recent first)
        projects_data.sort(key=lambda x: x.updated_at, reverse=True)

        return TimelineOverviewResponse(
            timeline=TimelineOverviewInfo(
                start_date=start_date.isoformat(),
                end_date=end_date.isoformat(),
            ),
            projects=projects_data,
        )

    except Exception as e:
        logger.error(
            f"Error getting timeline overview for user {current_user.user_id}: {e}",
            exc_info=True,  # Include full stack trace
        )
        # Don't expose internal errors to client in production
        if settings.environment == "development":
            detail = f"Failed to get timeline overview: {str(e)}"
        else:
            detail = "Internal server error occurred while retrieving timeline overview"

        raise HTTPException(status_code=500, detail=detail)


def _get_status_color(status: TaskStatus, progress_percentage: float) -> str:
    """
    Get color code for task status visualization

    Returns appropriate color for timeline display
    """
    if status == TaskStatus.COMPLETED:
        return "#22c55e"  # Green
    elif status == TaskStatus.IN_PROGRESS:
        if progress_percentage >= 80:
            return "#facc15"  # Yellow (nearly complete)
        elif progress_percentage >= 50:
            return "#f97316"  # Orange (halfway)
        else:
            return "#3b82f6"  # Blue (started)
    elif status == TaskStatus.CANCELLED:
        return "#ef4444"  # Red
    else:  # PENDING
        return "#6b7280"  # Gray
