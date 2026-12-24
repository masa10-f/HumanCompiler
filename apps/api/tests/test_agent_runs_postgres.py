# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>

"""Agent runs on PostgreSQL, where row locks and foreign keys are real.

SQLite, which the API tests use, ignores ``FOR UPDATE SKIP LOCKED``."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import os
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import Engine, event, text
from sqlmodel import Session, SQLModel, create_engine, select

from humancompiler_api import agent_run_service
from humancompiler_api.agent_auth import AgentPrincipal
from humancompiler_api.agent_run_models import (
    FinishRequest,
    RunAcceptRequest,
    RunCreateRequest,
    RunFeedbackRequest,
    WorkerRegisterRequest,
)
from humancompiler_api.models import (
    AgentRun,
    AgentRunTurn,
    AgentToken,
    ContextNote,
    Goal,
    Project,
    Task,
    TaskStatus,
    User,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("NOTEBOOK_TEST_POSTGRES_URL"), reason="requires test PostgreSQL"
)


@pytest.fixture
def engine() -> Iterator[Engine]:
    # No production table is touched, even when running against an existing database.
    url = os.environ["NOTEBOOK_TEST_POSTGRES_URL"]
    schema = f"agent_runs_orm_test_{uuid4().hex}"
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = create_engine(
        url, pool_size=10, connect_args={"options": f"-csearch_path={schema}"}
    )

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
    """A user with a task, and a registered worker."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.user_id, self.task_id = uuid4(), uuid4()
        project_id, goal_id, token_id = uuid4(), uuid4(), uuid4()
        with Session(engine) as session:
            session.add(User(id=self.user_id, email=f"{self.user_id}@example.com"))
            session.flush()
            session.add(Project(id=project_id, owner_id=self.user_id, title="P"))
            session.flush()
            session.add(Goal(id=goal_id, project_id=project_id, title="G"))
            session.flush()
            session.add(
                Task(id=self.task_id, goal_id=goal_id, title="T", estimate_hours=1)
            )
            session.add(
                AgentToken(
                    id=token_id,
                    user_id=self.user_id,
                    name="pc",
                    scopes=["runs:execute"],
                    token_hash=uuid4().hex,
                    token_prefix="hc_agent_",
                )
            )
            session.commit()
        self.principal = AgentPrincipal(
            token_id, self.user_id, frozenset({"runs:execute"}), "hc_agent_"
        )
        workspace = {
            "key": "lab",
            "project_id": project_id,
            "repos": ["."],
            "max_cost_usd_per_turn": 10,
            "max_minutes_per_turn": 60,
        }
        with Session(engine) as session:
            self.worker_id = agent_run_service.register_worker(
                session,
                self.principal,
                WorkerRegisterRequest.model_validate(
                    {"name": "pc", "version": "1", "workspaces": [workspace]}
                ),
            ).id

    def create(self, key: str | None = None) -> UUID:
        data = RunCreateRequest.model_validate(
            {
                "worker_id": self.worker_id,
                "workspace": "lab",
                "task_id": self.task_id,
                "spec": {"instructions": "i", "context": {}},
            }
        )
        with Session(self.engine) as session:
            run, _ = agent_run_service.create_run(session, self.user_id, data, key)
            return run.id

    def claim(self) -> Any:
        with Session(self.engine) as session:
            return agent_run_service.claim_run(session, self.principal)

    def finish(self, claimed: Any, **result: Any) -> str:
        report = FinishRequest.model_validate(
            {
                "lease_id": claimed.lease_id,
                "turn_id": claimed.turn_id,
                "outcome": "result",
                "result": {"summary": "s"} | result,
                "cost_usd": 1.23456,
            }
        )
        with Session(self.engine) as session:
            return agent_run_service.finish_turn(
                session, self.principal, claimed.run_id, report
            ).value


def together(count: int, call: Any) -> list[Any]:
    """Call ``count`` times at the same moment; exceptions are returned."""
    barrier = Barrier(count)

    def one(_index: int) -> Any:
        barrier.wait()
        try:
            return call()
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(one, range(count)))


def test_claims_at_the_same_moment_get_different_runs(engine: Engine):
    setup = Setup(engine)
    runs = {setup.create() for _ in range(4)}
    claimed = [found for found in together(8, setup.claim) if found is not None]
    # SKIP LOCKED may leave a run for the next claim, but never gives one twice.
    while (more := setup.claim()) is not None:
        claimed.append(more)
    assert sorted(item.run_id for item in claimed) == sorted(runs)


def test_a_claim_passes_over_a_locked_run(engine: Engine):
    setup = Setup(engine)
    first, second = setup.create(), setup.create()
    with Session(engine) as holder:
        holder.exec(select(AgentRun).where(AgentRun.id == first).with_for_update())
        claimed = setup.claim()
        assert claimed is not None and claimed.run_id == second
        assert setup.claim() is None
        holder.rollback()
    claimed = setup.claim()
    assert claimed is not None and claimed.run_id == first


def test_feedback_sent_twice_makes_one_turn(engine: Engine):
    setup = Setup(engine)
    run_id = setup.create()
    assert setup.finish(setup.claim()) == "review"

    def send() -> str:
        with Session(engine) as session:
            return agent_run_service.send_feedback(
                session, setup.user_id, run_id, RunFeedbackRequest(message="m")
            ).status

    assert sorted(map(str, together(4, send))) == ["409", "409", "409", "queued"]
    with Session(engine) as session:
        assert len(session.exec(select(AgentRunTurn)).all()) == 2


def test_one_key_sent_at_the_same_moment_makes_one_run(engine: Engine):
    setup = Setup(engine)
    assert len(set(together(4, lambda: setup.create("key")))) == 1
    with Session(engine) as session:
        assert len(session.exec(select(AgentRun)).all()) == 1


def test_a_repeated_report_matches_what_jsonb_gives_back(engine: Engine):
    setup = Setup(engine)
    setup.create()
    claimed = setup.claim()
    metrics = [{"name": "n", "value": 6.02e23}, {"name": "e", "value": 1e-12}]
    assert setup.finish(claimed, metrics=metrics) == "review"
    assert setup.finish(claimed, metrics=metrics) == "review"


def test_accept_writes_the_note_the_task_and_the_run(engine: Engine):
    setup = Setup(engine)
    run_id = setup.create()
    setup.finish(setup.claim())
    with Session(engine) as session:
        agent_run_service.accept_run(
            session,
            setup.user_id,
            run_id,
            RunAcceptRequest(note_markdown="結果", complete_task=True),
        )
    with Session(engine) as session:
        assert session.get_one(AgentRun, run_id).status == "done"
        assert session.get_one(Task, setup.task_id).status == TaskStatus.COMPLETED
        assert "結果" in session.exec(select(ContextNote)).one().content


def test_the_lease_check_leaves_a_run_being_reported_on(engine: Engine):
    setup = Setup(engine)
    run_id = setup.create()
    setup.claim()
    later = datetime.now(UTC) + timedelta(minutes=3)
    with Session(engine) as holder:
        holder.exec(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
        with Session(engine) as session:
            assert agent_run_service.interrupt_expired_runs(session, later) == 0
        holder.rollback()
    with Session(engine) as session:
        assert agent_run_service.interrupt_expired_runs(session, later) == 1


def test_deleting_the_task_keeps_the_run(engine: Engine):
    setup = Setup(engine)
    run_id = setup.create()
    setup.finish(setup.claim())
    with Session(engine) as session:
        session.delete(session.get_one(Task, setup.task_id))
        session.commit()
        shown = agent_run_service.get_run_detail(session, setup.user_id, run_id)
        assert (shown.task_id, shown.status.value) == (None, "review")
