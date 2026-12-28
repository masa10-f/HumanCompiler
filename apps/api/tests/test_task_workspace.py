from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlmodel import select

from conftest import create_test_data
from humancompiler_api.common.error_handlers import ResourceNotFoundError
from humancompiler_api.models import (
    GoalCreate,
    Log,
    ProjectCreate,
    ProjectStatus,
    Schedule,
    TaskCreate,
    TaskDependency,
    TaskStatus,
    TaskUpdate,
    TaskWorkspaceSortBy,
    UserCreate,
    WorkSession,
)
from humancompiler_api.auth import AuthUser
from humancompiler_api.routers.tasks import (
    _dependency_state,
    _extract_planned_task_ids,
    _plan_date_windows,
    build_workspace_items,
    get_task_dependency_context,
    get_task_dependency_graph,
    get_task_recommendations,
    get_task_workspace_summary,
)
from humancompiler_api.services import (
    GoalService,
    ProjectService,
    TaskService,
    UserService,
    task_service as shared_task_service,
)


def test_workspace_lists_and_filters_tasks_across_projects(session, test_user_id):
    first = create_test_data(session, test_user_id)
    project_service = ProjectService()
    goal_service = GoalService()
    task_service = TaskService()
    second_project = project_service.create_project(
        session, ProjectCreate(title="Second project"), test_user_id
    )
    second_goal = goal_service.create_goal(
        session,
        GoalCreate(
            project_id=second_project.id,
            title="Second goal",
            estimate_hours=Decimal("8"),
        ),
        test_user_id,
    )
    first_task = task_service.create_task(
        session,
        TaskCreate(
            goal_id=first["goal"].id,
            title="Write workspace tests",
            estimate_hours=Decimal("2"),
            priority=1,
        ),
        test_user_id,
    )
    prerequisite = task_service.create_task(
        session,
        TaskCreate(
            goal_id=second_goal.id,
            title="Prepare fixtures",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    session.add(Log(id=uuid4(), task_id=first_task.id, actual_minutes=30))
    session.add(
        TaskDependency(
            id=uuid4(),
            task_id=first_task.id,
            depends_on_task_id=prerequisite.id,
        )
    )
    session.flush()

    rows, total = task_service.get_workspace_tasks(
        session,
        test_user_id,
        statuses=[TaskStatus.PENDING],
        search="workspace",
        sort_by=TaskWorkspaceSortBy.PRIORITY,
    )
    items = build_workspace_items(session, rows, test_user_id)

    assert total == 1
    assert len(items) == 1
    assert items[0].project_title == first["project"].title
    assert items[0].goal_title == first["goal"].title
    assert items[0].remaining_estimate_hours == Decimal("1.50")
    assert items[0].is_blocked is True
    assert items[0].is_ready is False
    assert items[0].blocking_task_ids == [prerequisite.id]

    blocked_rows, blocked_total = task_service.get_workspace_tasks(
        session, test_user_id, blocked=True
    )
    assert blocked_total == 1
    assert [row[0].id for row in blocked_rows] == [first_task.id]


def test_ready_requires_actionable_status_and_completed_dependencies(
    session, test_user_id
):
    data = create_test_data(session, test_user_id)
    task_service = TaskService()
    prerequisite = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Prerequisite",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    dependent = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Dependent",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    dependency = TaskDependency(
        id=uuid4(),
        task_id=dependent.id,
        depends_on_task_id=prerequisite.id,
    )
    dependency.depends_on_task = prerequisite

    assert _dependency_state(dependent, [dependency])[0:2] == (False, True)

    prerequisite.status = TaskStatus.COMPLETED
    assert _dependency_state(dependent, [dependency])[0:2] == (True, False)

    dependent.status = TaskStatus.COMPLETED
    assert _dependency_state(dependent, [dependency])[0:2] == (False, False)

    dependent.status = TaskStatus.PENDING
    prerequisite.status = TaskStatus.CANCELLED
    assert _dependency_state(dependent, [dependency])[0:2] == (False, True)


@pytest.mark.asyncio
async def test_workspace_summary_and_dependency_context(session, test_user_id):
    data = create_test_data(session, test_user_id)
    task_service = TaskService()
    prerequisite = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Prepare",
            estimate_hours=Decimal("1"),
            status=TaskStatus.IN_PROGRESS,
        ),
        test_user_id,
    )
    dependent = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Publish",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    session.add(
        TaskDependency(
            id=uuid4(),
            task_id=dependent.id,
            depends_on_task_id=prerequisite.id,
        )
    )
    session.flush()
    user = AuthUser(str(test_user_id), "test@example.com")

    summary = await get_task_workspace_summary(session, user)
    context = await get_task_dependency_context(dependent.id, session, user)

    assert summary.total == 2
    assert summary.ready == 1
    assert summary.blocked == 1
    assert summary.in_progress == 1
    assert [item.id for item in context.prerequisites] == [prerequisite.id]
    assert context.prerequisites[0].project_title == data["project"].title


@pytest.mark.asyncio
async def test_workspace_summary_uses_lightweight_aggregate_query(
    session, test_user_id, monkeypatch
):
    data = create_test_data(session, test_user_id)
    TaskService().create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Aggregate-only task",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )

    def unexpected_workspace_load(*args, **kwargs):
        raise AssertionError("summary must not hydrate workspace task rows")

    def unexpected_dependency_load(*args, **kwargs):
        raise AssertionError("summary must not hydrate task dependencies")

    monkeypatch.setattr(
        shared_task_service, "get_workspace_tasks", unexpected_workspace_load
    )
    monkeypatch.setattr(
        shared_task_service,
        "get_task_dependencies_batch",
        unexpected_dependency_load,
    )

    summary = await get_task_workspace_summary(
        session, AuthUser(str(test_user_id), "test@example.com")
    )

    assert summary.total == 1
    assert summary.ready == 1


@pytest.mark.asyncio
async def test_recommendation_reason_names_priority_in_japanese(session, test_user_id):
    data = create_test_data(session, test_user_id)
    TaskService().create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="High priority",
            estimate_hours=Decimal("1"),
            priority=2,
        ),
        test_user_id,
    )

    recommendations = await get_task_recommendations(
        session, AuthUser(user_id=test_user_id, email="test@example.com")
    )

    assert [item.reason for item in recommendations] == ["優先度 高"]


def test_workspace_summary_treats_task_due_now_as_overdue(session, test_user_id):
    data = create_test_data(session, test_user_id)
    now = datetime(2026, 7, 20, 12, tzinfo=UTC)
    TaskService().create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Due now",
            estimate_hours=Decimal("1"),
            due_date=now,
        ),
        test_user_id,
    )

    summary = TaskService().get_workspace_summary_counts(session, test_user_id, now=now)

    assert summary["overdue"] == 1


@pytest.mark.asyncio
async def test_dependency_context_raises_not_found_for_missing_or_unowned_task(
    session, test_user_id
):
    other_user_id = uuid4()
    UserService().create_user(
        session, UserCreate(email="dependency-owner@example.com"), other_user_id
    )
    other_project = ProjectService().create_project(
        session, ProjectCreate(title="Other project"), other_user_id
    )
    other_goal = GoalService().create_goal(
        session,
        GoalCreate(
            project_id=other_project.id,
            title="Other goal",
            estimate_hours=Decimal("1"),
        ),
        other_user_id,
    )
    other_task = TaskService().create_task(
        session,
        TaskCreate(
            goal_id=other_goal.id,
            title="Other task",
            estimate_hours=Decimal("1"),
        ),
        other_user_id,
    )
    user = AuthUser(str(test_user_id), "test@example.com")

    with pytest.raises(ResourceNotFoundError):
        await get_task_dependency_context(uuid4(), session, user)
    with pytest.raises(ResourceNotFoundError):
        await get_task_dependency_context(other_task.id, session, user)


@pytest.mark.asyncio
async def test_dependency_graph_uses_prerequisite_to_dependent_direction(
    session, test_user_id
):
    data = create_test_data(session, test_user_id)
    task_service = TaskService()
    prerequisite = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Prepare",
            estimate_hours=Decimal("1"),
            status=TaskStatus.COMPLETED,
        ),
        test_user_id,
    )
    dependent = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Publish",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    relationship = TaskDependency(
        id=uuid4(),
        task_id=dependent.id,
        depends_on_task_id=prerequisite.id,
    )
    session.add(relationship)
    session.flush()

    graph = await get_task_dependency_graph(
        session,
        AuthUser(str(test_user_id), "test@example.com"),
        search="Publish",
    )

    assert graph.exceeds_limit is False
    assert {node.id for node in graph.nodes} == {prerequisite.id, dependent.id}
    assert len(graph.edges) == 1
    assert graph.edges[0].prerequisite_task_id == prerequisite.id
    assert graph.edges[0].dependent_task_id == dependent.id
    nodes = {node.id: node for node in graph.nodes}
    assert nodes[prerequisite.id].is_context is True
    assert nodes[dependent.id].is_context is False


@pytest.mark.asyncio
async def test_dependency_graph_skips_workspace_work_aggregates(
    session, test_user_id, monkeypatch
):
    data = create_test_data(session, test_user_id)
    task = TaskService().create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Graph root",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )

    def unexpected_workspace_load(*args, **kwargs):
        raise AssertionError("graph must not load workspace work aggregates")

    monkeypatch.setattr(
        shared_task_service, "get_workspace_tasks", unexpected_workspace_load
    )

    graph = await get_task_dependency_graph(
        session, AuthUser(str(test_user_id), "test@example.com")
    )

    assert [node.id for node in graph.nodes] == [task.id]


@pytest.mark.asyncio
async def test_dependency_graph_reports_limit_without_partial_graph(
    session, test_user_id, monkeypatch
):
    def oversized_workspace(*args, **kwargs):
        return [], 201

    monkeypatch.setattr(
        shared_task_service, "get_workspace_graph_tasks", oversized_workspace
    )

    graph = await get_task_dependency_graph(
        session,
        AuthUser(str(test_user_id), "test@example.com"),
    )

    assert graph.exceeds_limit is True
    assert graph.total == 201
    assert graph.nodes == []
    assert graph.edges == []


def test_workspace_filters_by_project_status_and_plan_membership(session, test_user_id):
    pending_data = create_test_data(session, test_user_id)
    project_service = ProjectService()
    goal_service = GoalService()
    task_service = TaskService()
    active_project = project_service.create_project(
        session,
        ProjectCreate(title="Active project", status=ProjectStatus.IN_PROGRESS),
        test_user_id,
    )
    active_goal = goal_service.create_goal(
        session,
        GoalCreate(
            project_id=active_project.id,
            title="Active goal",
            estimate_hours=Decimal("8"),
        ),
        test_user_id,
    )
    pending_task = task_service.create_task(
        session,
        TaskCreate(
            goal_id=pending_data["goal"].id,
            title="Pending project task",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    planned_task = task_service.create_task(
        session,
        TaskCreate(
            goal_id=active_goal.id,
            title="Planned active task",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    unplanned_task = task_service.create_task(
        session,
        TaskCreate(
            goal_id=active_goal.id,
            title="Unplanned active task",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )

    active_rows, active_total = task_service.get_workspace_tasks(
        session,
        test_user_id,
        project_status=ProjectStatus.IN_PROGRESS,
    )
    assert active_total == 2
    assert {row[0].id for row in active_rows} == {planned_task.id, unplanned_task.id}
    assert pending_task.id not in {row[0].id for row in active_rows}

    planned_rows, planned_total = task_service.get_workspace_tasks(
        session,
        test_user_id,
        included_task_ids={planned_task.id},
    )
    assert planned_total == 1
    assert [row[0].id for row in planned_rows] == [planned_task.id]

    unplanned_rows, unplanned_total = task_service.get_workspace_tasks(
        session,
        test_user_id,
        excluded_task_ids={planned_task.id},
    )
    assert unplanned_total == 2
    assert {row[0].id for row in unplanned_rows} == {
        pending_task.id,
        unplanned_task.id,
    }


def test_extract_planned_task_ids_supports_camel_case_assignments(
    session, test_user_id
):
    UserService().create_user(
        session, UserCreate(email="schedule-owner@example.com"), test_user_id
    )
    task_id = uuid4()
    session.add(
        Schedule(
            id=uuid4(),
            user_id=test_user_id,
            # Schedule dates are stored as naive JST calendar dates. Using a raw
            # UTC timestamp makes this test cross midnight nine hours too late.
            date=_plan_date_windows()[0],
            plan_json={"assignments": [{"taskId": str(task_id)}]},
        )
    )
    session.flush()

    today_ids, placed_today_ids = _extract_planned_task_ids(session, test_user_id)

    assert str(task_id) in today_ids
    assert str(task_id) in placed_today_ids


def test_plan_date_windows_use_jst_calendar_boundaries():
    day_start, day_end = _plan_date_windows(datetime(2026, 7, 15, 16, 0, tzinfo=UTC))

    assert day_start == datetime(2026, 7, 16)
    assert day_end == datetime(2026, 7, 17)


def test_moving_task_preserves_related_records(session, test_user_id):
    data = create_test_data(session, test_user_id)
    goal_service = GoalService()
    task_service = TaskService()
    destination = goal_service.create_goal(
        session,
        GoalCreate(
            project_id=data["project"].id,
            title="Destination",
            estimate_hours=Decimal("5"),
        ),
        test_user_id,
    )
    task = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Movable task",
            estimate_hours=Decimal("2"),
        ),
        test_user_id,
    )
    prerequisite = task_service.create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Prerequisite",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )
    log = Log(id=uuid4(), task_id=task.id, actual_minutes=15)
    dependency = TaskDependency(
        id=uuid4(), task_id=task.id, depends_on_task_id=prerequisite.id
    )
    work_session = WorkSession(
        id=uuid4(),
        user_id=test_user_id,
        task_id=task.id,
        planned_checkout_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session.add(log)
    session.add(dependency)
    session.add(work_session)
    session.flush()

    updated = task_service.update_task(
        session, task.id, test_user_id, TaskUpdate(goal_id=destination.id)
    )

    assert updated.goal_id == destination.id
    assert session.get(Log, log.id).task_id == task.id
    assert session.get(TaskDependency, dependency.id).task_id == task.id
    assert session.get(WorkSession, work_session.id).task_id == task.id


def test_moving_task_rejects_goal_owned_by_another_user(session, test_user_id):
    data = create_test_data(session, test_user_id)
    other_user_id = uuid4()
    UserService().create_user(
        session, UserCreate(email="other@example.com"), other_user_id
    )
    other_project = ProjectService().create_project(
        session, ProjectCreate(title="Other project"), other_user_id
    )
    other_goal = GoalService().create_goal(
        session,
        GoalCreate(
            project_id=other_project.id,
            title="Other goal",
            estimate_hours=Decimal("5"),
        ),
        other_user_id,
    )
    task = TaskService().create_task(
        session,
        TaskCreate(
            goal_id=data["goal"].id,
            title="Owned task",
            estimate_hours=Decimal("1"),
        ),
        test_user_id,
    )

    with pytest.raises(ResourceNotFoundError):
        TaskService().update_task(
            session, task.id, test_user_id, TaskUpdate(goal_id=other_goal.id)
        )

    assert (
        session.exec(select(type(task)).where(type(task).id == task.id)).one().goal_id
        == data["goal"].id
    )
