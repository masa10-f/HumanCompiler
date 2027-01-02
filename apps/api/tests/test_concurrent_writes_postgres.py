# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>

"""Requests that check something and then write, sent at the same moment.

The endpoints run in worker threads, so only the database keeps another request
from writing between the check and the write. SQLite, which the API tests use,
ignores the row locks that do it."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import os
from threading import Barrier, BrokenBarrierError
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import Engine, event, text
from sqlmodel import Session, SQLModel, create_engine, select

from humancompiler_api import agent_write_service, services
from humancompiler_api.agent_auth import AgentPrincipal
from humancompiler_api.auth import AuthUser
from humancompiler_api.models import (
    AgentToken,
    Goal,
    GoalDependency,
    Project,
    QuickTask,
    Schedule,
    Task,
    TaskDependency,
    User,
)
from humancompiler_api.routers import tasks as tasks_router

pytestmark = pytest.mark.skipif(
    not os.environ.get("NOTEBOOK_TEST_POSTGRES_URL"), reason="requires test PostgreSQL"
)

PLAN_DATE = "2026-01-05"


@pytest.fixture
def engine() -> Iterator[Engine]:
    # No production table is touched, even when running against an existing database.
    url = os.environ["NOTEBOOK_TEST_POSTGRES_URL"]
    schema = f"concurrent_writes_test_{uuid4().hex}"
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})

    @event.listens_for(scoped, "connect")
    def use_test_schema(dbapi_connection, _record) -> None:
        # As in test_note_attachments_postgres: keep the app's pool listener
        # from pointing these connections at public.
        with dbapi_connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema}"')
        dbapi_connection.commit()

    try:
        SQLModel.metadata.create_all(scoped)
        yield scoped
    finally:
        scoped.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


class Setup:
    """A user with two goals and two tasks."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.user_id = uuid4()
        self.goals = (uuid4(), uuid4())
        self.tasks = (uuid4(), uuid4())
        project_id, token_id = uuid4(), uuid4()
        self.add(User(id=self.user_id, email=f"{self.user_id}@example.com"))
        self.add(Project(id=project_id, owner_id=self.user_id, title="P"))
        self.add(
            *(Goal(id=id_, project_id=project_id, title="G") for id_ in self.goals)
        )
        self.add(
            *(
                Task(id=id_, goal_id=self.goals[0], title="T", estimate_hours=1)
                for id_ in self.tasks
            ),
            AgentToken(
                id=token_id,
                user_id=self.user_id,
                name="pc",
                scopes=["tasks:write"],
                token_hash=uuid4().hex,
                token_prefix="hc_agent_",
            ),
        )
        self.principal = AgentPrincipal(
            token_id, self.user_id, frozenset({"tasks:write"}), "hc_agent_"
        )

    def add(self, *rows: SQLModel) -> None:
        with Session(self.engine) as session:
            session.add_all(rows)
            session.commit()

    def rows(self, model: type[SQLModel]) -> list[Any]:
        with Session(self.engine) as session:
            return list(session.exec(select(model)).all())


@pytest.fixture
def setup(engine: Engine) -> Setup:
    return Setup(engine)


Call = Callable[[Session], Any]


def race(
    monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
    check: tuple[Any, str],
    calls: tuple[Call, Call],
) -> list[Any]:
    """Run two requests so that both pass ``check`` before either writes, unless
    a lock makes one wait. Returns each result, or the status of its error."""
    both_checked = Barrier(2)
    owner, name = check
    original = getattr(owner, name)

    def checked(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        try:
            both_checked.wait(timeout=1)
        except BrokenBarrierError:
            pass  # The other request is waiting for this one's lock.
        return result

    monkeypatch.setattr(owner, name, checked)

    def request(call: Call) -> Any:
        with Session(engine) as session:
            try:
                return call(session)
            except HTTPException as error:
                return error.status_code

    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(request, calls))


def user_adds(setup: Setup, task_id: UUID, depends_on_id: UUID) -> Call:
    return lambda session: services.task_service.add_task_dependency(
        session, task_id, depends_on_id, setup.user_id
    )


def agent_adds(setup: Setup, task_id: UUID, depends_on_id: UUID) -> Call:
    return lambda session: agent_write_service.add_task_dependency(
        session, setup.principal, task_id, depends_on_id
    )


@pytest.mark.parametrize("second", [user_adds, agent_adds])
def test_opposite_task_dependencies_do_not_close_a_cycle(
    monkeypatch, setup: Setup, second
):
    # The user's and the agent's write call the same check; wrap it for both.
    check = services._dependency_path_exists
    monkeypatch.setattr(
        agent_write_service,
        "_dependency_path_exists",
        lambda *args: services._dependency_path_exists(*args),
    )
    assert check is services._dependency_path_exists
    a, b = setup.tasks

    race(
        monkeypatch,
        setup.engine,
        (services, "_dependency_path_exists"),
        (user_adds(setup, a, b), second(setup, b, a)),
    )

    assert len(setup.rows(TaskDependency)) == 1


def test_opposite_goal_dependencies_do_not_close_a_cycle(monkeypatch, setup: Setup):
    a, b = setup.goals

    def add(goal_id: UUID, depends_on_id: UUID) -> Call:
        return lambda session: services.goal_service.add_goal_dependency(
            session, goal_id, depends_on_id, setup.user_id
        )

    race(
        monkeypatch,
        setup.engine,
        (services, "_dependency_path_exists"),
        (add(a, b), add(b, a)),
    )

    assert len(setup.rows(GoalDependency)) == 1


def test_a_quick_task_converted_twice_makes_one_task(monkeypatch, setup: Setup):
    quick_task_id = uuid4()
    setup.add(QuickTask(id=quick_task_id, owner_id=setup.user_id, title="Q"))
    service = services.quick_task_service

    def convert(session: Session) -> str:
        return service.convert_to_task(
            session, quick_task_id, setup.goals[0], setup.user_id
        ).title

    results = race(
        monkeypatch,
        setup.engine,
        (service.goal_service, "get_goal"),
        (convert, convert),
    )

    assert sorted(map(str, results)) == ["404", "Q"]
    assert [task.title for task in setup.rows(Task)].count("Q") == 1
    assert setup.rows(QuickTask) == []


@pytest.mark.parametrize("target", ["task", "plan"])
def test_a_bulk_change_does_not_overwrite_another(
    monkeypatch, setup: Setup, target: str
):
    setup.add(
        Schedule(
            id=uuid4(),
            user_id=setup.user_id,
            date=datetime.strptime(PLAN_DATE, "%Y-%m-%d"),
            plan_json={"assignments": [], "planned_task_ids": []},
        )
    )
    user = AuthUser(user_id=str(setup.user_id), email="user@example.com")

    def mutation(index: int) -> dict[str, Any]:
        if target == "task":
            return {"task_id": setup.tasks[0], "patch": {"priority": index + 1}}
        plan = {"scope": "daily", "target_date": PLAN_DATE, "action": "add"}
        return {"task_id": setup.tasks[index], "plans": [plan]}

    def apply(index: int) -> Call:
        request = tasks_router.BulkTaskRequest.model_validate(
            {"mutations": [mutation(index)]}
        )
        with Session(setup.engine) as session:
            preview = tasks_router.preview_bulk_task_changes(request, session, user)
        apply_request = tasks_router.BulkTaskApplyRequest(
            mutations=request.mutations,
            expected_task_versions=preview.expected_task_versions,
            expected_plan_versions=preview.expected_plan_versions,
        )

        def call(session: Session) -> str:
            tasks_router.apply_bulk_task_changes(apply_request, session, user)
            return "applied"

        return call

    results = race(
        monkeypatch, setup.engine, (tasks_router, "_preview_bulk"), (apply(0), apply(1))
    )

    assert sorted(map(str, results)) == ["409", "applied"]
