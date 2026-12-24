# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Agent runs: the web API the user asks with and the API a worker reports to."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlmodel import Session, select

from humancompiler_api import agent_run_service, attachment_service
from humancompiler_api.attachment_storage import (
    InMemoryAttachmentStorage,
    get_attachment_storage,
)
from humancompiler_api.auth import AuthUser, get_current_user
from humancompiler_api.config import settings
from humancompiler_api.database import get_session
from humancompiler_api.main import app
from humancompiler_api.models import (
    AgentAuditLog,
    AgentChange,
    AgentRun,
    AgentRunTurn,
    AgentScope,
    AgentToken,
    AgentWorker,
    ContextNote,
    Goal,
    Log,
    NoteAttachment,
    Project,
    Task,
    TaskStatus,
)
from humancompiler_api.scheduler import notification_scheduler
from tests.agent_api_helpers import (
    bearer,
    client,
    issue_token,
    seed_goal,
    seed_note,
    seed_project,
    seed_task,
    seed_user,
    use_session,
)
from tests.attachment_helpers import image_bytes

USER_A = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
USER_B = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
RUNS = "/api/agent-runs"
WORKER = "/api/agent/v1/worker"
BASE_COMMIT = "a" * 40
HEAD_COMMIT = "b" * 40

RESULT = {
    "summary": "誤差は **0.2%** だった。",
    "verdict": "supports",
    "verdict_reason": "基準の 1% を下回る",
    "metrics": [
        {"name": "誤差", "value": 0.2, "unit": "%", "condition": "N|M=100"},
        {"name": "粒子数", "value": 6.02e23},
    ],
    "caveats": ["N=100 だけで確かめた"],
    "next_steps": ["N=1000 でも試す"],
}


@pytest.fixture
def storage() -> InMemoryAttachmentStorage:
    return InMemoryAttachmentStorage()


@pytest.fixture(autouse=True)
def api_session(session: Session, storage: InMemoryAttachmentStorage) -> Iterator[None]:
    use_session(session)
    seed_user(session, USER_A)
    seed_user(session, USER_B)
    app.dependency_overrides[get_attachment_storage] = lambda: storage
    log_in(USER_A)
    yield
    for dependency in (get_session, get_attachment_storage, get_current_user):
        app.dependency_overrides.pop(dependency, None)


def log_in(user_id: UUID) -> None:
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        user_id=str(user_id), email="web-user@example.com"
    )


@pytest.fixture
def project(session: Session) -> Project:
    return seed_project(session, USER_A)


@pytest.fixture
def goal(session: Session, project: Project) -> Goal:
    return seed_goal(session, project)


@pytest.fixture
def task(session: Session, goal: Goal) -> Task:
    return seed_task(session, goal)


class Worker:
    """A registered worker, as the program on the PC calls the API."""

    def __init__(self, session: Session, project_id: UUID | None, name: str = "pc"):
        self.name = name
        self.token = issue_token(session, USER_A, [AgentScope.RUNS_EXECUTE], name)
        self.workspaces = [
            {
                "key": "lab",
                "project_id": str(project_id or uuid4()),
                "repos": ["simulation", "paper"],
                "default_repo": "simulation",
                "max_cost_usd_per_turn": 10,
                "max_minutes_per_turn": 60,
            }
        ]
        response = self.register()
        assert response.status_code == 200, response.text
        self.id = response.json()["id"]

    def post(self, path: str, body: Any = None):
        return client.post(f"{WORKER}{path}", json=body, headers=bearer(self.token))

    def register(self, **changes: Any):
        body = {"name": self.name, "version": "1.0", "workspaces": self.workspaces}
        return self.post("/register", body | changes)

    def claim(self) -> dict[str, Any]:
        response = self.post("/claim")
        assert response.status_code == 200, response.text
        return response.json()

    def report(self, claimed: dict[str, Any], action: str, **body: Any):
        keys = {"lease_id": claimed["lease_id"], "turn_id": claimed["turn_id"]}
        return self.post(f"/runs/{claimed['run_id']}/{action}", keys | body)

    def finish(self, claimed: dict[str, Any], **body: Any) -> str:
        response = self.report(claimed, "finish", **body)
        assert response.status_code == 200, response.text
        return response.json()["status"]

    def figure(self, claimed: dict[str, Any], data: bytes, caption: str = "図1"):
        return client.post(
            f"{WORKER}/runs/{claimed['run_id']}/figures",
            headers=bearer(self.token),
            data={
                "lease_id": claimed["lease_id"],
                "turn_id": claimed["turn_id"],
                "caption": caption,
            },
            files={"file": ("figure.png", data, "image/png")},
        )


@pytest.fixture
def worker(session: Session, project: Project) -> Worker:
    return Worker(session, project.id)


def spec(instructions: str = "誤差を測る", **extra: Any) -> dict[str, Any]:
    context = {"task_title": "Task", "note_markdown": "背景"}
    return {"instructions": instructions, "context": context, **extra}


def request_run(worker: Worker, task: Task | None, **changes: Any):
    body = {
        "worker_id": worker.id,
        "workspace": "lab",
        "task_id": str(task.id) if task else None,
        "spec": spec(),
    }
    return client.post(RUNS, json=body | changes)


def make_run(worker: Worker, task: Task, **changes: Any) -> dict[str, Any]:
    response = request_run(worker, task, **changes)
    assert response.status_code == 201, response.text
    return response.json()


def reviewed(worker: Worker, task: Task, **result: Any) -> dict[str, Any]:
    """A run whose first turn came back with a result."""
    run = make_run(worker, task)
    claimed = worker.claim()
    assert claimed["run_id"] == run["id"]
    status = worker.finish(
        claimed,
        outcome="result",
        result=RESULT | result,
        base_commit=BASE_COMMIT,
        head_commit=HEAD_COMMIT,
        session_id="session-1",
        cost_usd=1.25,
    )
    assert status == "review"
    return detail(run["id"])


def detail(run_id: str) -> dict[str, Any]:
    response = client.get(f"{RUNS}/{run_id}")
    assert response.status_code == 200, response.text
    return response.json()


def act(run_id: str, action: str, **body: Any):
    return client.post(f"{RUNS}/{run_id}/{action}", json=body)


def expire(session: Session) -> int:
    later = datetime.now(UTC) + timedelta(seconds=121)
    return agent_run_service.interrupt_expired_runs(session, later)


# --- The whole way round --------------------------------------------------------


def test_a_run_goes_from_the_request_to_the_note(
    session: Session, worker: Worker, task: Task
):
    run = make_run(worker, task)
    assert run["status"] == "queued"
    assert run["title"] == "Task"
    assert run["excerpt"] == "誤差を測る"
    assert run["repo"] == "simulation"
    assert run["branch"] == f"hc/run-{run['id'][:8]}"
    assert run["max_cost_usd"] == 10
    assert (run["worker_name"], run["project_title"]) == ("pc", "Project")

    first = worker.claim()
    assert first["kind"] == "initial"
    assert first["spec"]["instructions"] == "誤差を測る"
    assert first["spec"]["context"]["note_markdown"] == "背景"
    assert first["history"] == []
    assert first["project_id"] == str(task.goal.project_id)
    beat = worker.report(
        first,
        "heartbeat",
        progress=[{"at": "2026-12-23T10:00:00Z", "text": "x" * 500}],
        session_id="session-1",
        base_commit=BASE_COMMIT,
        cost_usd=0.5,
    )
    assert beat.json()["cancel_requested"] is False
    running = detail(run["id"])
    assert running["status"] == "running"
    assert len(running["progress"][0]["text"]) == 200
    assert running["total_cost_usd"] == 0.5
    assert (
        worker.finish(
            first,
            outcome="result",
            result=RESULT,
            cost_usd=1.25,
            head_commit=HEAD_COMMIT,
        )
        == "review"
    )

    # Feedback goes on in the same session.
    assert act(run["id"], "feedback", message="軸を対数に").json()["status"] == "queued"
    second = worker.claim()
    assert (second["kind"], second["seq"]) == ("feedback", 2)
    assert second["message"] == "軸を対数に"
    assert second["session_id"] == "session-1"
    assert second["base_commit"] == BASE_COMMIT
    assert [past["seq"] for past in second["history"]] == [1]
    assert second["lease_id"] != first["lease_id"]
    worker.finish(second, outcome="result", result=RESULT, cost_usd=0.75)

    done = detail(run["id"])
    assert done["total_cost_usd"] == 2
    assert [turn["outcome"] for turn in done["turns"]] == ["result", "result"]
    draft = done["note_draft"]
    assert "**判定:** 支持" in draft
    assert "| 誤差 | 0.2 % |  | N\\|M=100 |" in draft
    assert f"(/agent-runs/{run['id']})" in draft

    closed = act(run["id"], "accept", note_markdown=draft, complete_task=True)
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "done"
    assert closed.json()["closed_at"] is not None
    assert closed.json()["note_draft"] is None

    (note,) = session.exec(select(ContextNote)).all()
    assert (note.task_id, note.section) == (task.id, "log")
    assert "エージェントの実行結果" in note.content
    assert "<td>N|M=100</td>" in note.content
    session.refresh(task)
    assert task.status == TaskStatus.COMPLETED
    changes = session.exec(select(AgentChange)).all()
    assert {(row.actor, row.entity_type) for row in changes} == {
        ("user", "context_note"),
        ("user", "task"),
    }
    assert all(row.agent_token_id is None for row in changes)
    # The agent's time is not the user's work time.
    assert session.exec(select(Log)).all() == []


# --- Asking for a run -----------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"workspace": "other"},
        {"repo": "secrets"},
        {"max_cost_usd": 10.01},
        {"max_cost_usd": 0},
        {"worker_id": str(uuid4())},
        {"spec": None},
        {"spec": spec("   ")},
        {"spec": spec("x" * 8001)},
        {"spec": spec() | {"context": {"note_markdown": "x" * 30_001}}},
        {"spec": spec() | {"command": "rm -rf /"}},
        {"spec": spec("nul\x00")},
        {"path": "/etc"},
        {"relation": "replication"},
        {"message": "extra"},
        {"project_id": str(uuid4())},
    ],
)
def test_a_request_outside_the_rules_is_refused(
    session: Session, worker: Worker, task: Task, changes: dict[str, Any]
):
    assert request_run(worker, task, **changes).status_code == 422
    assert session.exec(select(AgentRun)).all() == []


def test_a_task_of_another_project_cannot_use_the_workspace(
    session: Session, worker: Worker
):
    other = seed_task(session, seed_goal(session, seed_project(session, USER_A)))
    assert request_run(worker, other).status_code == 422


def test_another_users_task_and_worker_are_unknown(
    session: Session, worker: Worker, task: Task
):
    theirs = seed_task(session, seed_goal(session, seed_project(session, USER_B)))
    assert request_run(worker, theirs).status_code == 404
    log_in(USER_B)
    assert request_run(worker, theirs).status_code == 422


def test_a_run_on_a_project_and_the_default_title(
    session: Session, worker: Worker, project: Project
):
    response = request_run(
        worker, None, project_id=str(project.id), spec=spec("一行目\n二行目")
    )
    assert response.status_code == 201, response.text
    assert response.json()["title"] == "一行目"
    assert response.json()["task_id"] is None


def test_the_same_idempotency_key_makes_one_run(
    session: Session, worker: Worker, task: Task
):
    body = {
        "worker_id": worker.id,
        "workspace": "lab",
        "task_id": str(task.id),
        "spec": spec(),
    }
    headers = {"Idempotency-Key": "key-1"}
    first = client.post(RUNS, json=body, headers=headers)
    second = client.post(RUNS, json=body, headers=headers)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert len(session.exec(select(AgentRunTurn)).all()) == 1


def test_context_preview_shows_what_a_run_would_get(
    session: Session, goal: Goal, task: Task, project: Project
):
    seed_note(session, USER_A, task=task, content="<h2>計画</h2>", content_type="html")
    seed_note(session, USER_A, task=task, section="log", content="過去の結果")
    preview = client.get(f"{RUNS}/context", params={"task_id": str(task.id)}).json()
    assert preview == {
        "context": {
            "project_title": "Project",
            "goal_title": "Goal",
            "task_title": "Task",
            "note_markdown": "## 計画",
        },
        "truncated": False,
    }

    seed_note(session, USER_A, project=project, content="長" * 40_000)
    long = client.get(f"{RUNS}/context", params={"project_id": str(project.id)}).json()
    assert long["truncated"] is True
    assert sum(len(text or "") for text in long["context"].values()) == 30_000

    assert client.get(f"{RUNS}/context").status_code == 422
    log_in(USER_B)
    theirs = client.get(f"{RUNS}/context", params={"task_id": str(task.id)})
    assert theirs.status_code == 404


def test_list_summary_and_other_users(session: Session, worker: Worker, task: Task):
    review = reviewed(worker, task)
    queued = make_run(worker, task, title="Later")

    listed = client.get(RUNS).json()
    assert listed["total"] == 2
    assert listed["items"][0]["id"] == queued["id"]
    only = client.get(RUNS, params={"status": ["review", "failed"]}).json()
    assert [item["id"] for item in only["items"]] == [review["id"]]
    assert client.get(RUNS, params={"task_id": str(uuid4())}).json()["total"] == 0

    summary = client.get(f"{RUNS}/summary").json()
    assert summary["waiting_count"] == 1
    assert summary["by_status"]["review"] == 1
    assert [item["id"] for item in summary["latest"]] == [review["id"]]

    log_in(USER_B)
    assert client.get(RUNS).json()["total"] == 0
    assert client.get(f"{RUNS}/summary").json()["waiting_count"] == 0
    assert client.get("/api/agent-workers").json()["items"] == []
    assert client.get(f"{RUNS}/{review['id']}").status_code == 404
    for action, body in [
        ("feedback", {"message": "m"}),
        ("answer", {"message": "m"}),
        ("resume", {}),
        ("accept", {}),
        ("cancel", {}),
    ]:
        assert act(review["id"], action, **body).status_code == 404


# --- States ---------------------------------------------------------------------


def in_state(session: Session, worker: Worker, task: Task, state: str) -> str:
    run_id = make_run(worker, task)["id"]
    if state in ("queued", "cancelled"):
        if state == "cancelled":
            assert act(run_id, "cancel").status_code == 200
        return run_id
    claimed = worker.claim()
    if state == "waiting_job":
        worker.report(claimed, "waiting-job", waiting=True)
    elif state == "needs_input":
        worker.finish(claimed, outcome="question", question={"questions": ["?"]})
    elif state in ("review", "done"):
        worker.finish(claimed, outcome="result", result=RESULT)
        if state == "done":
            assert act(run_id, "accept").status_code == 200
    elif state == "failed":
        worker.finish(claimed, outcome="error", error_code="credit_exhausted")
    elif state == "interrupted":
        assert expire(session) == 1
    return run_id


ALLOWED = {
    "queued": {"cancel"},
    "running": {"cancel"},
    "waiting_job": {"cancel"},
    "needs_input": {"answer", "cancel"},
    "review": {"feedback", "accept", "cancel"},
    "failed": {"resume", "cancel"},
    "interrupted": {"resume", "cancel"},
    "done": set(),
    "cancelled": set(),
}


@pytest.mark.parametrize("state", ALLOWED)
def test_only_the_moves_of_a_state_are_accepted(
    session: Session, worker: Worker, task: Task, state: str
):
    bodies = {
        "feedback": {"message": "m"},
        "answer": {"message": "m"},
        "resume": {},
        "accept": {},
        "cancel": {},
    }
    for action, body in bodies.items():
        run_id = in_state(session, worker, task, state)
        assert detail(run_id)["status"] == state
        turns = len(detail(run_id)["turns"])
        response = act(run_id, action, **body)
        if action in ALLOWED[state]:
            assert response.status_code == 200, (action, response.text)
            if action in ("feedback", "answer", "resume"):
                # Sent twice, it makes one turn.
                assert act(run_id, action, **body).status_code == 409
                assert len(detail(run_id)["turns"]) == turns + 1
        else:
            assert response.status_code == 409, action
            assert len(detail(run_id)["turns"]) == turns
        # Leave nothing queued for the next round's claim.
        for row in session.exec(select(AgentRun)).all():
            row.status = "done"
            session.add(row)
        session.commit()


def test_an_answer_fits_what_was_asked(worker: Worker, task: Task):
    run_id = make_run(worker, task)["id"]
    question = {"questions": [{"question": "どちら？", "options": ["A", "B"]}]}
    worker.finish(worker.claim(), outcome="question", question=question)
    assert detail(run_id)["turns"][0]["question"] == question
    assert act(run_id, "answer").status_code == 422
    assert act(run_id, "answer", approved=True).status_code == 422
    assert act(run_id, "answer", answers={"どちら？": "A"}).status_code == 200

    claimed = worker.claim()
    assert claimed["answer"] == {"answers": {"どちら？": "A"}}
    assert claimed["history"][0]["question"] == question
    job = {"command": "python run.py", "hours": 3}
    worker.finish(claimed, outcome="job_approval", question=job)
    assert act(run_id, "answer", message="はい").status_code == 422
    assert act(run_id, "answer", approved=False, message="短く").status_code == 200
    claimed = worker.claim()
    assert (claimed["answer"], claimed["message"]) == ({"approved": False}, "短く")


def test_resume_can_raise_the_limit_within_the_workspace(worker: Worker, task: Task):
    run_id = make_run(worker, task, max_cost_usd=2)["id"]
    worker.finish(worker.claim(), outcome="error", error_code="max_budget")
    assert act(run_id, "resume", max_cost_usd=11).status_code == 422
    assert detail(run_id)["status"] == "failed"
    assert act(run_id, "resume", max_cost_usd=8).status_code == 200
    assert worker.claim()["max_cost_usd"] == 8


# --- Repeating a run ------------------------------------------------------------


def repeat(run: dict[str, Any], relation: str, **body: Any):
    return client.post(
        RUNS, json={"parent_run_id": run["id"], "relation": relation, **body}
    )


def test_a_replication_keeps_the_spec_and_hides_the_result(worker: Worker, task: Task):
    parent = reviewed(worker, task, summary="SECRET-CONCLUSION")
    response = repeat(parent, "replication", message="別の乱数で")
    assert response.status_code == 201, response.text
    child = response.json()
    assert child["spec"] == parent["spec"]
    assert child["parent_result_shared"] is False
    assert child["parent"]["id"] == parent["id"]
    assert [item["id"] for item in detail(parent["id"])["children"]] == [child["id"]]

    raw = worker.post("/claim")
    assert "SECRET-CONCLUSION" not in raw.text
    claimed = raw.json()
    assert claimed["parent"] == {
        "run_id": parent["id"],
        "relation": "replication",
        "result": None,
    }
    # It starts where the parent started, without the parent's code or memory.
    assert claimed["base_commit"] == BASE_COMMIT
    assert claimed["session_id"] is None
    assert claimed["message"] == "別の乱数で"


def test_a_variation_starts_from_the_parents_code(worker: Worker, task: Task):
    parent = reviewed(worker, task)
    changed = spec("N=1000 で測る", parameters=[{"name": "N", "value": 1000}])
    hidden = repeat(parent, "variation", spec=changed)
    shared = repeat(parent, "variation", spec=changed, share_parent_result=True)
    assert (hidden.status_code, shared.status_code) == (201, 201)

    claimed = worker.claim()
    assert claimed["parent"]["result"] is None
    assert claimed["base_commit"] == HEAD_COMMIT
    assert claimed["spec"]["parameters"] == [{"name": "N", "value": 1000}]
    assert worker.claim()["parent"]["result"]["summary"] == RESULT["summary"]


@pytest.mark.parametrize(
    ("relation", "body"),
    [
        ("replication", {"spec": spec()}),
        ("replication", {"share_parent_result": True}),
        ("variation", {}),
        ("variation", {"spec": spec(), "message": "m"}),
        ("variation", {"spec": spec(), "repo": "paper"}),
    ],
)
def test_a_repeat_outside_the_rules_is_refused(
    worker: Worker, task: Task, relation: str, body: dict[str, Any]
):
    parent = reviewed(worker, task)
    assert repeat(parent, relation, **body).status_code == 422


def test_a_repeat_stays_in_the_project_of_its_parent(
    session: Session, worker: Worker, task: Task
):
    parent = reviewed(worker, task)
    other = seed_project(session, USER_A)
    moved = worker.workspaces[0] | {"project_id": str(other.id)}
    assert worker.register(workspaces=[moved]).status_code == 200
    assert repeat(parent, "replication").status_code == 422
    assert repeat(parent, "variation", spec=spec()).status_code == 422
    assert len(session.exec(select(AgentRun)).all()) == 1


def test_a_run_that_never_started_cannot_be_repeated(worker: Worker, task: Task):
    parent = make_run(worker, task)
    assert repeat(parent, "replication").status_code == 409
    log_in(USER_B)
    assert repeat(parent, "replication").status_code == 422


# --- The worker's reports -------------------------------------------------------


def test_a_repeated_finish_changes_nothing(worker: Worker, task: Task):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    report = {
        "outcome": "result",
        "result": RESULT,
        "facts": {"files": 3, "rate": 1e30},
        "cost_usd": 1.23456,
    }
    assert worker.finish(claimed, **report) == "review"
    assert worker.finish(claimed, **report) == "review"
    assert detail(run_id)["total_cost_usd"] == 1.2346
    other = worker.report(claimed, "finish", outcome="error", error_code="x")
    assert other.status_code == 409

    act(run_id, "feedback", message="もう一度")
    assert worker.finish(claimed, **report) == "queued"
    assert len(detail(run_id)["turns"]) == 2


def test_a_report_under_an_old_lease_is_refused(
    session: Session, worker: Worker, task: Task
):
    run_id = make_run(worker, task)["id"]
    old = worker.claim()
    assert expire(session) == 1
    act(run_id, "resume")
    new = worker.claim()
    for claimed in (old, new | {"turn_id": old["turn_id"]}):
        assert worker.report(claimed, "heartbeat").status_code == 409
        assert worker.report(claimed, "waiting-job", waiting=True).status_code == 409
        assert worker.figure(claimed, image_bytes()).status_code == 409
    late = worker.report(old, "finish", outcome="result", result=RESULT)
    assert late.status_code == 409
    assert detail(run_id)["status"] == "running"
    assert worker.report(new, "heartbeat").status_code == 200


def test_a_silent_run_is_interrupted_and_not_started_again(
    session: Session, worker: Worker, task: Task
):
    run_id = make_run(worker, task)["id"]
    worker.claim()
    assert agent_run_service.interrupt_expired_runs(session) == 0
    assert expire(session) == 1
    assert expire(session) == 0
    assert detail(run_id)["status"] == "interrupted"
    assert detail(run_id)["turns"][0]["outcome"] == "interrupted"
    assert worker.post("/claim").status_code == 204


@pytest.mark.parametrize("report", ["heartbeat", "finish"])
def test_a_worker_that_was_asleep_takes_its_run_up_again(
    session: Session, worker: Worker, task: Task, report: str
):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    expire(session)
    if report == "heartbeat":
        assert worker.report(claimed, "heartbeat").json()["status"] == "running"
        turn = detail(run_id)["turns"][0]
        assert (turn["outcome"], turn["finished_at"]) == (None, None)
    else:
        assert worker.finish(claimed, outcome="result", result=RESULT) == "review"


def test_waiting_for_a_job_keeps_the_turn_open(
    session: Session, worker: Worker, task: Task
):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    waiting = worker.report(claimed, "waiting-job", waiting=True)
    assert waiting.json()["status"] == "waiting_job"
    assert worker.report(claimed, "heartbeat").json()["status"] == "waiting_job"
    worker.report(claimed, "waiting-job", waiting=False)
    assert detail(run_id)["status"] == "running"
    assert worker.finish(claimed, outcome="result", result=RESULT) == "review"


def test_cancelling_a_running_run_waits_for_the_worker(worker: Worker, task: Task):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    unasked = worker.report(claimed, "finish", outcome="cancelled")
    assert unasked.status_code == 409

    cancelled = act(run_id, "cancel").json()
    assert (cancelled["status"], cancelled["cancel_requested"]) == ("running", True)
    assert worker.report(claimed, "heartbeat").json()["cancel_requested"] is True
    assert worker.finish(claimed, outcome="cancelled", cost_usd=0.4) == "cancelled"
    assert detail(run_id)["total_cost_usd"] == 0.4


def test_a_result_that_crosses_a_cancel_is_kept(worker: Worker, task: Task):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    act(run_id, "cancel")
    assert worker.finish(claimed, outcome="result", result=RESULT) == "cancelled"
    assert detail(run_id)["turns"][0]["result"]["summary"] == RESULT["summary"]


def test_a_worker_that_wakes_after_the_cancel_is_told_to_stop(
    session: Session, worker: Worker, task: Task
):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    act(run_id, "cancel")
    expire(session)
    assert detail(run_id)["status"] == "interrupted"
    assert act(run_id, "cancel").json()["status"] == "cancelled"
    beat = worker.report(claimed, "heartbeat")
    assert beat.status_code == 200
    assert (beat.json()["status"], beat.json()["cancel_requested"]) == (
        "cancelled",
        True,
    )


def test_a_report_the_database_would_refuse_is_cleaned(worker: Worker, task: Task):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    body = {
        "lease_id": claimed["lease_id"],
        "turn_id": claimed["turn_id"],
        "outcome": "result",
        "result": {
            "summary": "a\x00b" + "x" * 30_000,
            "metrics": [{"name": "loss", "value": float("nan")}],
            "added_in_a_newer_worker": 1,
        },
        "facts": {"output": "\ud800", "loss": float("inf")},
    }
    response = client.post(
        f"{WORKER}/runs/{run_id}/finish",
        content=json.dumps(body),
        headers=bearer(worker.token) | {"Content-Type": "application/json"},
    )
    assert response.status_code == 200, response.text
    turn = detail(run_id)["turns"][0]
    assert turn["result"]["summary"].startswith("abx")
    assert len(turn["result"]["summary"]) == 20_000
    assert turn["result"]["metrics"][0]["value"] == "nan"
    assert turn["facts"] == {"output": "?", "loss": "inf"}


@pytest.mark.parametrize(
    "body",
    [
        {"outcome": "result"},
        {"outcome": "question"},
        {"outcome": "error"},
        {"outcome": "error", "error_code": "x", "result": RESULT},
        {"outcome": "interrupted"},
        {"outcome": "result", "result": RESULT, "cost_usd": -1},
    ],
)
def test_a_finish_that_does_not_fit_its_outcome(
    worker: Worker, task: Task, body: dict[str, Any]
):
    make_run(worker, task)
    assert worker.report(worker.claim(), "finish", **body).status_code == 422


def test_a_malformed_id_does_not_cost_the_result(
    session: Session, worker: Worker, task: Task
):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    bad = {"session_id": "s" * 101, "base_commit": "abc1234"}
    assert worker.report(claimed, "heartbeat", **bad).status_code == 200
    status = worker.finish(
        claimed,
        outcome="result",
        result=RESULT,
        session_id="s" * 101,
        base_commit=BASE_COMMIT.upper() + "\n",
        head_commit="main; rm -rf",
    )
    assert status == "review"
    run = session.exec(select(AgentRun)).one()
    assert (run.session_id, run.head_commit) == (None, None)
    assert run.base_commit == BASE_COMMIT
    assert detail(run_id)["turns"][0]["result"]["summary"] == RESULT["summary"]


# --- Workers and permissions ----------------------------------------------------


def test_only_the_scope_opens_the_worker_api_and_it_opens_nothing_else(
    session: Session, worker: Worker, task: Task
):
    others = [scope for scope in AgentScope if scope is not AgentScope.RUNS_EXECUTE]
    broad = bearer(issue_token(session, USER_A, others))
    assert client.post(f"{WORKER}/claim", headers=broad).status_code == 403
    mine = bearer(worker.token)
    for path in ("tasks", "projects", "proposals", f"tasks/{task.id}"):
        assert client.get(f"/api/agent/v1/{path}", headers=mine).status_code == 403


def test_an_agent_token_cannot_ask_for_a_run(worker: Worker, task: Task):
    app.dependency_overrides.pop(get_current_user)
    for method, path in [
        ("POST", RUNS),
        ("GET", RUNS),
        ("GET", "/api/agent-workers"),
        ("POST", f"{RUNS}/{uuid4()}/feedback"),
    ]:
        response = client.request(method, path, json={}, headers=bearer(worker.token))
        assert response.status_code in (401, 403), path


def test_a_worker_sees_only_its_own_runs(
    session: Session, worker: Worker, task: Task, project: Project
):
    run = make_run(worker, task)
    other = Worker(session, project.id, "laptop")
    assert other.post("/claim").status_code == 204
    claimed = worker.claim()
    assert claimed["run_id"] == run["id"]
    assert other.report(claimed, "heartbeat").status_code == 404
    assert (
        other.report(claimed, "finish", outcome="error", error_code="x").status_code
        == 404
    )
    assert other.figure(claimed, image_bytes()).status_code == 404


def test_an_unregistered_token_must_register_first(session: Session):
    token = issue_token(session, USER_A, [AgentScope.RUNS_EXECUTE])
    assert client.post(f"{WORKER}/claim", headers=bearer(token)).status_code == 409


def test_a_new_token_takes_the_worker_over_once_the_old_is_revoked(
    session: Session, worker: Worker, task: Task, project: Project
):
    run = make_run(worker, task)
    old_token = worker.token
    row = session.exec(select(AgentWorker)).one()
    old = session.get(AgentToken, row.token_id)
    assert old is not None

    worker.token = issue_token(session, USER_A, [AgentScope.RUNS_EXECUTE], "new")
    assert worker.register().status_code == 409
    old.revoked_at = datetime.now(UTC)
    session.add(old)
    session.commit()
    (shown,) = client.get("/api/agent-workers").json()["items"]
    assert (shown["connected"], shown["online"]) == (False, False)

    assert worker.register().json()["id"] == worker.id
    assert worker.claim()["run_id"] == run["id"]
    worker.token, new_token = old_token, worker.token
    assert worker.post("/claim").status_code == 401

    # One token is one worker: it can be renamed, not become a second one.
    worker.token = new_token
    assert worker.register(name="renamed").json()["id"] == worker.id
    Worker(session, project.id, "laptop")
    assert worker.register(name="laptop").status_code == 409


def test_the_list_says_which_workers_are_online(session: Session, worker: Worker):
    worker.register(notice="今月の上限に達した")
    (shown,) = client.get("/api/agent-workers").json()["items"]
    assert shown["online"] is True
    assert shown["notice"] == "今月の上限に達した"
    assert shown["workspaces"][0]["max_cost_usd_per_turn"] == 10
    assert "token" not in json.dumps(shown)

    row = session.exec(select(AgentWorker)).one()
    row.last_seen_at = datetime.now(UTC) - timedelta(seconds=90)
    session.add(row)
    session.commit()
    (shown,) = client.get("/api/agent-workers").json()["items"]
    assert (shown["connected"], shown["online"]) == (True, False)


@pytest.mark.parametrize(
    "repo", ["/home/me/lab", "~/lab", "../other", "a/../../b", "C:/lab", "a\\b", "a//b"]
)
def test_a_worker_cannot_send_a_path(worker: Worker, repo: str):
    workspaces = [worker.workspaces[0] | {"repos": [repo], "default_repo": repo}]
    assert worker.register(workspaces=workspaces).status_code == 422


def test_workspaces_have_one_key_each_and_a_default_among_their_repos(worker: Worker):
    (workspace,) = worker.workspaces
    assert worker.register(workspaces=[workspace, workspace]).status_code == 422
    bad = workspace | {"default_repo": "other"}
    assert worker.register(workspaces=[bad]).status_code == 422
    single = {key: value for key, value in workspace.items() if key != "default_repo"}
    registered = worker.register(workspaces=[single | {"repos": ["."]}]).json()
    assert registered["workspaces"][0]["default_repo"] == "."


def test_routine_requests_are_left_out_of_the_audit_log(
    session: Session, worker: Worker, task: Task
):
    def routes() -> list[tuple[str, int]]:
        session.expire_all()
        rows = session.exec(select(AgentAuditLog)).all()
        return sorted(
            (row.route.removeprefix(WORKER), row.status_code)
            for row in rows
            if row.route != f"{WORKER}/register"
        )

    assert worker.post("/claim").status_code == 204
    assert routes() == []
    make_run(worker, task)
    claimed = worker.claim()
    assert worker.report(claimed, "heartbeat").status_code == 200
    assert routes() == [("/claim", 200)]
    stale = claimed | {"lease_id": str(uuid4())}
    assert worker.report(stale, "heartbeat").status_code == 409
    worker.finish(claimed, outcome="result", result=RESULT)
    assert routes() == [
        ("/claim", 200),
        ("/runs/{run_id}/finish", 200),
        ("/runs/{run_id}/heartbeat", 409),
    ]


async def test_the_job_interrupts_silent_runs(
    session: Session, worker: Worker, task: Task, monkeypatch: pytest.MonkeyPatch
):
    run_id = make_run(worker, task)["id"]
    worker.claim()
    run = session.exec(select(AgentRun)).one()
    run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.add(run)
    session.commit()
    monkeypatch.setattr(
        notification_scheduler.db, "get_engine", lambda: session.get_bind()
    )
    await notification_scheduler.interrupt_expired_agent_runs()
    session.expire_all()
    assert detail(run_id)["status"] == "interrupted"


# --- Figures and the note -------------------------------------------------------


def sweep(session: Session, storage: InMemoryAttachmentStorage) -> int:
    return attachment_service.sweep_attachments(
        session, storage, datetime.now(UTC) + timedelta(days=30)
    )


def test_figures_wait_with_the_run_and_go_to_the_note(
    session: Session, storage: InMemoryAttachmentStorage, worker: Worker, task: Task
):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    kept = worker.figure(claimed, image_bytes(color=(1, 2, 3)), "残す図")
    dropped = worker.figure(claimed, image_bytes(color=(200, 2, 3)), "載せない図")
    again = worker.figure(claimed, image_bytes(color=(1, 2, 3)), "残す図")
    assert (kept.status_code, dropped.status_code) == (201, 201), kept.text
    assert (again.status_code, again.json()["id"]) == (200, kept.json()["id"])
    # Nothing is in a note before the user has looked.
    assert session.exec(select(ContextNote)).all() == []
    assert kept.json()["note_id"] is None
    figures = [
        {"path": f"{n}.png", "caption": "c", "attachment_id": figure.json()["id"]}
        for n, figure in enumerate((kept, dropped))
    ]
    worker.finish(claimed, outcome="result", result=RESULT | {"figures": figures})
    assert sweep(session, storage) == 0

    run = detail(run_id)
    assert [figure["caption"] for figure in run["figures"]] == ["残す図", "載せない図"]
    kept_line, dropped_line = (figure.json()["markdown"] for figure in (kept, dropped))
    assert kept_line in run["note_draft"] and dropped_line in run["note_draft"]
    text = run["note_draft"].replace(dropped_line, "")
    assert act(run_id, "accept", note_markdown=text).status_code == 200

    (note,) = session.exec(select(ContextNote)).all()
    session.expire_all()
    rows = {str(row.id): row for row in session.exec(select(NoteAttachment)).all()}
    shown, unused = rows[kept.json()["id"]], rows[dropped.json()["id"]]
    assert (shown.note_id, shown.detached_at) == (note.id, None)
    assert unused.note_id is None
    assert sweep(session, storage) == 0

    # Without the run, only the figure the note shows stays.
    for row in (shown, unused):
        row.run_id = None
        session.add(row)
    session.commit()
    assert sweep(session, storage) == 1
    assert [str(row.id) for row in session.exec(select(NoteAttachment)).all()] == [
        kept.json()["id"]
    ]


def test_figures_over_the_notes_limit_change_nothing(
    session: Session,
    worker: Worker,
    task: Task,
    monkeypatch: pytest.MonkeyPatch,
):
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    first, second = (
        worker.figure(claimed, image_bytes(color=(shade, 2, 3)), "図").json()
        for shade in (1, 200)
    )
    worker.finish(claimed, outcome="result", result=RESULT)
    # A run may hold as many images as a note: this note has less room.
    monkeypatch.setattr(settings, "attachment_max_per_note", 1)
    text = f"結果\n\n{first['markdown']}\n\n{second['markdown']}"

    refused = act(run_id, "accept", note_markdown=text)
    assert refused.status_code == 422
    assert refused.json()["detail"] == (
        "The note can show at most 1 images; leave out 1 of the 2 figures"
    )
    session.expire_all()
    assert session.exec(select(ContextNote)).all() == []
    assert {row.note_id for row in session.exec(select(NoteAttachment)).all()} == {None}
    assert detail(run_id)["status"] == "review"

    fewer = text.replace(second["markdown"], "")
    assert act(run_id, "accept", note_markdown=fewer).json()["status"] == "done"

    # A full note takes no more figures, and still takes a result without one.
    run_id = make_run(worker, task)["id"]
    claimed = worker.claim()
    third = worker.figure(claimed, image_bytes(color=(90, 2, 3)), "図").json()
    worker.finish(claimed, outcome="result", result=RESULT)
    full = act(run_id, "accept", note_markdown=third["markdown"])
    assert full.status_code == 422
    # Shown again from the log, the first figure is not a new one.
    again = act(run_id, "accept", note_markdown=first["markdown"])
    assert again.json()["status"] == "done"


def test_a_figure_needs_a_caption_and_an_image(worker: Worker, task: Task):
    make_run(worker, task)
    claimed = worker.claim()
    assert worker.figure(claimed, image_bytes(), "  ").status_code == 422
    assert worker.figure(claimed, b"not an image").status_code == 422


def test_accept_without_text_writes_no_note(
    session: Session, worker: Worker, task: Task
):
    run = reviewed(worker, task)
    assert act(run["id"], "accept", note_markdown="  ").json()["status"] == "done"
    assert session.exec(select(ContextNote)).all() == []
    assert session.exec(select(AgentChange)).all() == []


def test_a_failed_accept_leaves_the_note_and_the_run(
    session: Session,
    worker: Worker,
    task: Task,
    monkeypatch: pytest.MonkeyPatch,
):
    run = reviewed(worker, task)

    def fail(*_args: Any) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(agent_run_service, "_complete_task", fail)
    failed = act(run["id"], "accept", note_markdown="結果", complete_task=True)
    assert failed.status_code == 500
    assert session.exec(select(ContextNote)).all() == []
    assert detail(run["id"])["status"] == "review"


def test_a_result_of_a_project_run_goes_to_the_projects_log(
    session: Session, worker: Worker, project: Project
):
    seed_note(
        session,
        USER_A,
        project=project,
        section="log",
        content="<p>前</p>",
        content_type="html",
    )
    run_id = request_run(worker, None, project_id=str(project.id)).json()["id"]
    worker.finish(worker.claim(), outcome="result", result=RESULT)
    assert act(run_id, "accept", complete_task=True).status_code == 422
    unsafe = "<script>x</script> [l](javascript:alert(1))"
    assert act(run_id, "accept", note_markdown=unsafe).status_code == 200
    note = session.exec(select(ContextNote)).one()
    assert note.content.startswith("<p>前</p><p><strong>")
    assert "<script" not in note.content
    assert "href=" not in note.content
