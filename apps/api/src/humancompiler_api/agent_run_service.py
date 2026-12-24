# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Agent runs: the queue of work a user asks an agent to do on their own PC.

A plain module of functions, the only place that changes a run's status.
``docs/design/agent-runs.md`` has the states and why they are as they are.

Two sides use it, and each only moves a run in its own states:

- the user (``routers/agent_runs``), while a run waits for the user or is
  queued;
- the worker that holds the run's lease (``routers/agent_worker``), while it is
  running.

Every change locks the run's row first and then checks its state, so a double
click, two tabs or a late report never act twice. A run whose worker went
silent becomes ``interrupted`` and is never started again by itself: a
half-done calculation must not run twice, or cost twice, unnoticed.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from humancompiler_api import agent_write_service, attachment_service, proposal_service
from humancompiler_api.agent_auth import AgentPrincipal
from humancompiler_api.agent_run_models import (
    CONTEXT_MAX,
    PROGRESS_KEPT,
    ClaimedParent,
    ClaimResponse,
    FinishRequest,
    HeartbeatRequest,
    HeartbeatResponse,
    PastTurn,
    ProgressEntry,
    RunAcceptRequest,
    RunAnswerRequest,
    RunContext,
    RunContextPreview,
    RunCreateRequest,
    RunDetail,
    RunFeedbackRequest,
    RunResumeRequest,
    RunsWaitingResponse,
    RunSummary,
    RunTurnResponse,
    WaitingJobRequest,
    WorkerRegisterRequest,
    WorkerResponse,
    WorkerWorkspace,
)
from humancompiler_api.agent_write_service import OwnedNoteTarget
from humancompiler_api.config import settings
from humancompiler_api.models import (
    AgentChange,
    AgentChangeAction,
    AgentChangeActor,
    AgentChangeEntity,
    AgentRun,
    AgentRunOutcome,
    AgentRunRelation,
    AgentRunStatus,
    AgentRunTurn,
    AgentRunTurnKind,
    AgentToken,
    AgentWorker,
    ContextNote,
    Goal,
    NoteAttachment,
    NoteSection,
    Project,
    Task,
    TaskStatus,
)
from humancompiler_api.note_attachment_refs import (
    attachment_markdown,
    attachment_references,
)
from humancompiler_api.note_markdown import (
    agent_result_heading,
    append_html,
    markdown_to_note_html,
)
from humancompiler_api.note_markdown_out import note_html_to_markdown
from humancompiler_api.proposal_payloads import NoteTarget

# How long a claimed run stays claimed without a word from its worker, which
# sends a heartbeat every 30 seconds.
LEASE = timedelta(seconds=120)
# A worker not heard from for this long is shown as offline.
ONLINE_WINDOW = timedelta(seconds=60)
SUMMARY_LATEST = 3
EXCERPT_MAX = 120

LEASED = (AgentRunStatus.RUNNING.value, AgentRunStatus.WAITING_JOB.value)
CLOSED = (AgentRunStatus.DONE.value, AgentRunStatus.CANCELLED.value)
WAITING_FOR_USER = (
    AgentRunStatus.NEEDS_INPUT.value,
    AgentRunStatus.REVIEW.value,
    AgentRunStatus.FAILED.value,
    AgentRunStatus.INTERRUPTED.value,
)
_STATUS_AFTER = {
    AgentRunOutcome.RESULT.value: AgentRunStatus.REVIEW.value,
    AgentRunOutcome.QUESTION.value: AgentRunStatus.NEEDS_INPUT.value,
    AgentRunOutcome.JOB_APPROVAL.value: AgentRunStatus.NEEDS_INPUT.value,
    AgentRunOutcome.ERROR.value: AgentRunStatus.FAILED.value,
    AgentRunOutcome.CANCELLED.value: AgentRunStatus.CANCELLED.value,
}


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")


def _lock_run(session: Session, run_id: UUID, *owner: Any) -> AgentRun:
    """Read a run under a row lock (a no-op on SQLite), or 404."""
    run = session.exec(
        select(AgentRun)
        .where(AgentRun.id == run_id, *owner)
        .with_for_update()
        # Use the locked row's values, not a copy the session already holds.
        .execution_options(populate_existing=True)
    ).first()
    if run is None:
        raise _not_found()
    return run


def _lock_user_run(session: Session, user_id: UUID, run_id: UUID) -> AgentRun:
    return _lock_run(session, run_id, AgentRun.user_id == user_id)


def _turns(session: Session, run_id: UUID) -> list[AgentRunTurn]:
    return list(
        session.exec(
            select(AgentRunTurn)
            .where(AgentRunTurn.run_id == run_id)
            .order_by(col(AgentRunTurn.seq))
            .execution_options(populate_existing=True)
        ).all()
    )


def _latest_turn(session: Session, run_id: UUID) -> AgentRunTurn:
    turn = session.exec(
        select(AgentRunTurn)
        .where(AgentRunTurn.run_id == run_id)
        .order_by(col(AgentRunTurn.seq).desc())
        .limit(1)
        .execution_options(populate_existing=True)
    ).first()
    if turn is None:
        raise RuntimeError(f"Run {run_id} has no turn")
    return turn


# --- The user's side ------------------------------------------------------------


def _workspace(worker: AgentWorker, key: str) -> WorkerWorkspace:
    for item in worker.workspaces:
        if item.get("key") == key:
            return WorkerWorkspace.model_validate(item)
    raise _unprocessable(f"The worker does not offer the workspace {key!r}")


def _turn_budget(workspace: WorkerWorkspace, requested: Decimal | None) -> Decimal:
    limit = workspace.max_cost_usd_per_turn
    if requested is None:
        return limit
    if requested > limit:
        raise _unprocessable(
            f"max_cost_usd is over the workspace's limit of {limit} USD a turn"
        )
    return requested


def _user_worker(session: Session, user_id: UUID, worker_id: UUID) -> AgentWorker:
    worker = session.exec(
        select(AgentWorker).where(
            AgentWorker.id == worker_id, AgentWorker.user_id == user_id
        )
    ).first()
    if worker is None:
        raise _unprocessable("Unknown worker_id")
    return worker


def _new_run(
    session: Session, user_id: UUID, data: RunCreateRequest
) -> tuple[AgentRun, str]:
    """A run on a task or project, and the message of its first turn."""
    if data.worker_id is None or data.workspace is None or data.spec is None:
        raise RuntimeError("RunCreateRequest let an incomplete run through")
    task_title: str | None = None
    if data.task_id is not None:
        target = agent_write_service.owned_note_target(
            session, user_id, "tasks", data.task_id
        )
        task_title = session.exec(
            select(Task.title).where(Task.id == data.task_id)
        ).first()
    else:
        target = agent_write_service.owned_note_target(
            session,
            user_id,
            "projects",
            data.project_id,  # type: ignore[arg-type]
        )
    worker = _user_worker(session, user_id, data.worker_id)
    workspace = _workspace(worker, data.workspace)
    if workspace.project_id != target.project_id:
        raise _unprocessable("The workspace belongs to another project")
    repo = data.repo or workspace.default_repo
    if repo is None:
        raise _unprocessable("repo is required: the workspace has several")
    if repo not in workspace.repos:
        raise _unprocessable("The workspace has no such repo")
    title = data.title or task_title or data.spec.instructions.strip().splitlines()[0]
    run = AgentRun(
        user_id=user_id,
        worker_id=worker.id,
        workspace=workspace.key,
        repo=repo,
        task_id=data.task_id,
        project_id=target.project_id,
        title=title[:200],
        spec=data.spec.model_dump(mode="json"),
        max_cost_usd=_turn_budget(workspace, data.max_cost_usd),
    )
    return run, ""


def _repeated_run(
    session: Session, user_id: UUID, data: RunCreateRequest
) -> tuple[AgentRun, str]:
    """A run that repeats another where that one ran, and its first message."""
    parent = session.exec(
        select(AgentRun).where(
            AgentRun.id == data.parent_run_id, AgentRun.user_id == user_id
        )
    ).first()
    if parent is None:
        raise _unprocessable("Unknown parent_run_id")
    if data.relation is None:
        raise RuntimeError("RunCreateRequest let a repeat without relation through")
    replication = data.relation is AgentRunRelation.REPLICATION
    start_from = data.start_from or ("base" if replication else "head")
    commit = parent.base_commit if start_from == "base" else parent.head_commit
    if commit is None:
        raise _conflict(f"The parent run has no {start_from} commit to start from")
    worker = _user_worker(session, user_id, parent.worker_id)
    workspace = _workspace(worker, parent.workspace)
    # The worker may have registered the key for another folder since.
    if workspace.project_id != parent.project_id:
        raise _unprocessable("The workspace now belongs to another project")
    if parent.repo not in workspace.repos:
        raise _unprocessable("The worker no longer offers the parent run's repo")
    budget = (
        min(parent.max_cost_usd, workspace.max_cost_usd_per_turn)
        if data.max_cost_usd is None
        else _turn_budget(workspace, data.max_cost_usd)
    )
    run = AgentRun(
        user_id=user_id,
        worker_id=parent.worker_id,
        workspace=parent.workspace,
        repo=parent.repo,
        task_id=parent.task_id,
        project_id=parent.project_id,
        parent_run_id=parent.id,
        relation=data.relation.value,
        parent_result_shared=data.share_parent_result,
        title=data.title or parent.title,
        spec=parent.spec if data.spec is None else data.spec.model_dump(mode="json"),
        max_cost_usd=budget,
        base_commit=commit,
    )
    return run, data.message


def _run_by_key(
    session: Session, user_id: UUID, idempotency_key: str
) -> AgentRun | None:
    return session.exec(
        select(AgentRun).where(
            AgentRun.user_id == user_id, AgentRun.idempotency_key == idempotency_key
        )
    ).first()


def create_run(
    session: Session,
    user_id: UUID,
    data: RunCreateRequest,
    idempotency_key: str | None = None,
) -> tuple[AgentRun, bool]:
    """Queue a run. Returns ``(run, created)``.

    A repeated idempotency key returns the stored run, whatever its state and
    whatever the new request says."""
    if idempotency_key is not None:
        existing = _run_by_key(session, user_id, idempotency_key)
        if existing is not None:
            return existing, False
    try:
        if data.parent_run_id is None:
            run, message = _new_run(session, user_id, data)
        else:
            run, message = _repeated_run(session, user_id, data)
        run.id = uuid4()
        run.branch = f"hc/run-{str(run.id)[:8]}"
        run.idempotency_key = idempotency_key
        session.add(run)
        session.flush()
        session.add(
            AgentRunTurn(
                run_id=run.id,
                user_id=user_id,
                seq=1,
                kind=AgentRunTurnKind.INITIAL.value,
                message=message,
            )
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        if idempotency_key is not None:
            # A concurrent request with the same key committed first.
            winner = _run_by_key(session, user_id, idempotency_key)
            if winner is not None:
                return winner, False
        # The task or the parent was deleted after the check.
        raise _conflict("What the run refers to no longer exists") from None
    except Exception:
        session.rollback()
        raise
    session.refresh(run)
    return run, True


def _add_turn(
    session: Session,
    run: AgentRun,
    kind: AgentRunTurnKind,
    message: str,
    answer: dict[str, Any] | None = None,
) -> None:
    """Queue a locked run again with one more turn. Commits."""
    last = _latest_turn(session, run.id)
    session.add(
        AgentRunTurn(
            run_id=run.id,
            user_id=run.user_id,
            seq=last.seq + 1,
            kind=kind.value,
            message=message,
            answer=answer,
        )
    )
    run.status = AgentRunStatus.QUEUED.value
    # A worker that still holds the last lease can no longer report to the run.
    run.lease_id = None
    run.lease_expires_at = None
    run.cancel_requested_at = None
    run.progress = []
    run.updated_at = datetime.now(UTC)
    session.add(run)
    session.commit()


def send_feedback(
    session: Session, user_id: UUID, run_id: UUID, data: RunFeedbackRequest
) -> AgentRun:
    """Have the agent go on from the result the user has read."""
    try:
        run = _lock_user_run(session, user_id, run_id)
        if run.status != AgentRunStatus.REVIEW.value:
            raise _conflict("The run is not waiting for review")
        _add_turn(session, run, AgentRunTurnKind.FEEDBACK, data.message)
    except Exception:
        session.rollback()
        raise
    return run


def answer_question(
    session: Session, user_id: UUID, run_id: UUID, data: RunAnswerRequest
) -> AgentRun:
    """Answer the agent's questions, or decide on the job it wants to run."""
    try:
        run = _lock_user_run(session, user_id, run_id)
        if run.status != AgentRunStatus.NEEDS_INPUT.value:
            raise _conflict("The run is not waiting for an answer")
        answer: dict[str, Any]
        if _latest_turn(session, run.id).outcome == AgentRunOutcome.JOB_APPROVAL.value:
            if data.approved is None or data.answers:
                raise _unprocessable("A job approval needs approved, and no answers")
            answer = {"approved": data.approved}
        else:
            if data.approved is not None:
                raise _unprocessable("approved is only for a job approval")
            if not data.answers and not data.message.strip():
                raise _unprocessable("A question needs answers or a message")
            answer = {"answers": data.answers}
        _add_turn(session, run, AgentRunTurnKind.ANSWER, data.message, answer)
    except Exception:
        session.rollback()
        raise
    return run


def resume_run(
    session: Session, user_id: UUID, run_id: UUID, data: RunResumeRequest
) -> AgentRun:
    """Go on with a run that failed or whose worker went silent."""
    try:
        run = _lock_user_run(session, user_id, run_id)
        if run.status not in (
            AgentRunStatus.FAILED.value,
            AgentRunStatus.INTERRUPTED.value,
        ):
            raise _conflict("Only a failed or interrupted run can be resumed")
        if data.max_cost_usd is not None:
            worker = _user_worker(session, user_id, run.worker_id)
            run.max_cost_usd = _turn_budget(
                _workspace(worker, run.workspace), data.max_cost_usd
            )
        _add_turn(session, run, AgentRunTurnKind.RESUME, data.message)
    except Exception:
        session.rollback()
        raise
    return run


def cancel_run(session: Session, user_id: UUID, run_id: UUID) -> AgentRun:
    """Stop a run.

    One that a worker holds is only marked: the worker sees the mark at its
    next heartbeat, stops the agent and reports, and the run is cancelled then.
    If the worker is silent the run becomes ``interrupted``, still marked, and
    cancelling it once more closes it."""
    try:
        run = _lock_user_run(session, user_id, run_id)
        if run.status in CLOSED:
            raise _conflict("The run is already closed")
        now = datetime.now(UTC)
        if run.status in LEASED:
            run.cancel_requested_at = run.cancel_requested_at or now
        else:
            turn = _latest_turn(session, run.id)
            if turn.outcome is None:
                turn.outcome = AgentRunOutcome.CANCELLED.value
                turn.finished_at = now
                session.add(turn)
            run.cancel_requested_at = run.cancel_requested_at or now
            _close(run, AgentRunStatus.CANCELLED, now)
        run.updated_at = now
        session.add(run)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return run


def _close(run: AgentRun, final: AgentRunStatus, now: datetime) -> None:
    run.status = final.value
    run.closed_at = now
    run.lease_expires_at = None


def _run_note_target(session: Session, user_id: UUID, run: AgentRun) -> OwnedNoteTarget:
    """The task of the run, or its project if it has none."""
    try:
        if run.task_id is not None:
            return agent_write_service.owned_note_target(
                session, user_id, "tasks", run.task_id
            )
        if run.project_id is not None:
            return agent_write_service.owned_note_target(
                session, user_id, "projects", run.project_id
            )
    except HTTPException as error:
        if error.status_code != status.HTTP_404_NOT_FOUND:
            raise
    raise _conflict(
        "The run's task and project no longer exist; close it without a note"
    )


def _check_image_limit(session: Session, target: NoteTarget, added: int) -> None:
    """Refuse figures that would take the item's notes over the image limit."""
    limit = settings.attachment_max_per_note
    over = attachment_service.shown_images(session, target) + added - limit
    if added and over > 0:
        raise _unprocessable(
            f"The note can show at most {limit} images; "
            f"leave out {min(over, added)} of the "
            f"{added} figures"
        )


def _write_result_note(
    session: Session, user_id: UUID, run: AgentRun, markdown: str, now: datetime
) -> None:
    """Add the result to the log of the run's task or project. Not committed.

    The run's figures the text shows become the note's: ``_sync_note_attachments``
    attaches those the note already holds, so they are moved there first."""
    target = _run_note_target(session, user_id, run)
    note = proposal_service.lock_note(session, target.target, NoteSection.LOG)
    if note is None:
        note = proposal_service.create_note(
            session, user_id, target.target, NoteSection.LOG
        )
    heading = agent_result_heading(now.astimezone(proposal_service.APP_TIMEZONE).date())
    block = heading + markdown_to_note_html(markdown)
    shown = attachment_references(block, "html")
    if shown:
        figures = session.exec(
            select(NoteAttachment)
            .where(
                NoteAttachment.run_id == run.id,
                NoteAttachment.user_id == user_id,
                col(NoteAttachment.note_id).is_(None),
                col(NoteAttachment.id).in_(shown),
            )
            .with_for_update()
        ).all()
        _check_image_limit(session, target.target, len(figures))
        for figure in figures:
            figure.note_id = note.id
            session.add(figure)
        session.flush()
    old_length = len(note.content)
    note.content = append_html(note.content, block)
    # The web editor loads every note as HTML, whatever content_type says.
    note.content_type = "html"
    note.updated_at = now
    session.add(note)
    session.flush()
    if note.id is None:
        raise RuntimeError("Context note has no id")
    session.add(
        AgentChange(
            user_id=user_id,
            actor=AgentChangeActor.USER.value,
            entity_type=AgentChangeEntity.CONTEXT_NOTE.value,
            entity_id=note.id,
            project_id=target.project_id,
            goal_id=target.goal_id,
            action=AgentChangeAction.APPEND.value,
            before={"length": old_length},
            after={"appended_html": block, "agent_run_id": str(run.id)},
        )
    )


def _complete_task(session: Session, user_id: UUID, run: AgentRun) -> None:
    """Mark the run's task completed; a cancelled task stays cancelled."""
    if run.task_id is None:
        raise _unprocessable("complete_task needs a run on a task")
    found = session.exec(
        select(Task, Goal)
        .join(Goal, col(Task.goal_id) == col(Goal.id))
        .join(Project, col(Goal.project_id) == col(Project.id))
        .where(Task.id == run.task_id, Project.owner_id == user_id)
        .with_for_update(of=Task)
        .execution_options(populate_existing=True)
    ).first()
    if found is None:
        raise _conflict("The run's task no longer exists")
    task, goal = found
    if task.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
        return
    before = TaskStatus(task.status).value
    task.status = TaskStatus.COMPLETED
    task.updated_at = datetime.now(UTC)
    session.add(task)
    session.add(
        AgentChange(
            user_id=user_id,
            actor=AgentChangeActor.USER.value,
            entity_type=AgentChangeEntity.TASK.value,
            entity_id=run.task_id,
            project_id=goal.project_id,
            goal_id=goal.id,
            action=AgentChangeAction.UPDATE.value,
            before={"status": before},
            after={
                "status": TaskStatus.COMPLETED.value,
                "agent_run_id": str(run.id),
            },
        )
    )


def accept_run(
    session: Session, user_id: UUID, run_id: UUID, data: RunAcceptRequest
) -> AgentRun:
    """Close a reviewed run, adding its result to the log if the user says so.

    The note, the task and the run are written in one transaction. No work log
    (``logs``) is written: those are the hours of people."""
    try:
        run = _lock_user_run(session, user_id, run_id)
        if run.status != AgentRunStatus.REVIEW.value:
            raise _conflict("The run is not waiting for review")
        now = datetime.now(UTC)
        if data.note_markdown is not None and data.note_markdown.strip():
            _write_result_note(session, user_id, run, data.note_markdown, now)
        if data.complete_task:
            _complete_task(session, user_id, run)
        _close(run, AgentRunStatus.DONE, now)
        run.updated_at = now
        session.add(run)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return run


def preview_context(
    session: Session, user_id: UUID, task_id: UUID | None, project_id: UUID | None
) -> RunContextPreview:
    """The context a new run on the task or project would get now.

    The client shows it to the user and sends it back in the run's spec."""
    if (task_id is None) == (project_id is None):
        raise _unprocessable("exactly one of task_id and project_id is required")
    context = RunContext()
    if task_id is not None:
        target = agent_write_service.owned_note_target(
            session, user_id, "tasks", task_id
        )
        context.task_title = session.exec(
            select(Task.title).where(Task.id == task_id)
        ).first()
        context.goal_title = session.exec(
            select(Goal.title).where(Goal.id == target.goal_id)
        ).first()
    else:
        target = agent_write_service.owned_note_target(
            session,
            user_id,
            "projects",
            project_id,  # type: ignore[arg-type]
        )
    context.project_title = session.exec(
        select(Project.title).where(Project.id == target.project_id)
    ).first()
    note = _read_overview(session, target.target)
    markdown = ""
    if note is not None:
        markdown = (
            note_html_to_markdown(note.content)
            if note.content_type == "html"
            else note.content
        )
    room = CONTEXT_MAX - context.length()
    context.note_markdown = markdown[:room]
    return RunContextPreview(context=context, truncated=len(markdown) > room)


def _read_overview(session: Session, target: NoteTarget) -> ContextNote | None:
    query = select(ContextNote).where(
        ContextNote.section == NoteSection.OVERVIEW.value,
        ContextNote.task_id == target.task_id
        if target.task_id is not None
        else ContextNote.project_id == target.project_id,
    )
    return session.exec(query).first()


# --- What the user reads --------------------------------------------------------


def _summaries(session: Session, *conditions: Any, order: Any = None) -> Any:
    """A query of runs with the names of what they point at."""
    query = (
        select(AgentRun, AgentWorker.name, Task.title, Task.goal_id, Project.title)
        .join(AgentWorker, col(AgentRun.worker_id) == col(AgentWorker.id))
        .outerjoin(Task, col(AgentRun.task_id) == col(Task.id))
        .outerjoin(Project, col(AgentRun.project_id) == col(Project.id))
        .where(*conditions)
    )
    return query.order_by(*order) if order else query


def _excerpt(spec: dict[str, Any]) -> str:
    """The first line of the instructions: runs on one task share its title."""
    return str(spec.get("instructions", "")).strip().partition("\n")[0][:EXCERPT_MAX]


def _summary(row: Any) -> RunSummary:
    run, worker_name, task_title, task_goal_id, project_title = row
    return RunSummary(
        id=run.id,
        title=run.title,
        excerpt=_excerpt(run.spec),
        status=AgentRunStatus(run.status),
        worker_id=run.worker_id,
        worker_name=worker_name,
        workspace=run.workspace,
        repo=run.repo,
        task_id=run.task_id,
        task_title=task_title,
        task_goal_id=task_goal_id,
        project_id=run.project_id,
        project_title=project_title,
        parent_run_id=run.parent_run_id,
        relation=AgentRunRelation(run.relation) if run.relation else None,
        cancel_requested=run.cancel_requested_at is not None,
        max_cost_usd=run.max_cost_usd,
        total_cost_usd=run.total_cost_usd,
        created_at=as_utc(run.created_at),
        updated_at=as_utc(run.updated_at),
        closed_at=as_utc(run.closed_at),
    )


def as_utc(value: Any) -> Any:
    """SQLite gives naive datetimes back; they are UTC."""
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def list_runs(
    session: Session,
    user_id: UUID,
    *,
    statuses: list[AgentRunStatus] | None = None,
    task_id: UUID | None = None,
    project_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[RunSummary], int]:
    """One page of the user's runs, the last changed first, and their number."""
    conditions: list[Any] = [AgentRun.user_id == user_id]
    if statuses:
        conditions.append(
            col(AgentRun.status).in_([status_.value for status_ in statuses])
        )
    if task_id is not None:
        conditions.append(AgentRun.task_id == task_id)
    if project_id is not None:
        conditions.append(AgentRun.project_id == project_id)
    total = session.exec(
        select(func.count()).select_from(AgentRun).where(*conditions)
    ).one()
    order = (col(AgentRun.updated_at).desc(), col(AgentRun.id))
    rows = session.exec(
        _summaries(session, *conditions, order=order).offset(offset).limit(limit)
    ).all()
    return [_summary(row) for row in rows], total


def runs_waiting(session: Session, user_id: UUID) -> RunsWaitingResponse:
    """The runs that wait for the user, for the header and the dashboard."""
    counts = session.exec(
        select(AgentRun.status, func.count())
        .where(AgentRun.user_id == user_id, col(AgentRun.status).in_(WAITING_FOR_USER))
        .group_by(AgentRun.status)
    ).all()
    by_status = dict.fromkeys(map(AgentRunStatus, WAITING_FOR_USER), 0)
    by_status.update({AgentRunStatus(name): count for name, count in counts})
    latest, _ = list_runs(
        session,
        user_id,
        statuses=[AgentRunStatus(name) for name in WAITING_FOR_USER],
        limit=SUMMARY_LATEST,
    )
    return RunsWaitingResponse(
        waiting_count=sum(by_status.values()), by_status=by_status, latest=latest
    )


def get_run_detail(session: Session, user_id: UUID, run_id: UUID) -> RunDetail:
    """One of the user's runs with its turns, figures, parent and repeats."""
    owned = AgentRun.user_id == user_id
    row = session.exec(_summaries(session, owned, AgentRun.id == run_id)).first()
    if row is None:
        raise _not_found()
    run: AgentRun = row[0]
    turns = _turns(session, run.id)
    figures = list(
        session.exec(
            select(NoteAttachment)
            .where(NoteAttachment.run_id == run.id, NoteAttachment.user_id == user_id)
            .order_by(col(NoteAttachment.created_at), col(NoteAttachment.id))
        ).all()
    )
    parent = (
        session.exec(
            _summaries(session, owned, AgentRun.id == run.parent_run_id)
        ).first()
        if run.parent_run_id is not None
        else None
    )
    children = session.exec(
        _summaries(
            session,
            owned,
            AgentRun.parent_run_id == run.id,
            order=(col(AgentRun.created_at), col(AgentRun.id)),
        )
    ).all()
    return RunDetail(
        **dict(_summary(row)),
        spec=run.spec,
        parent_result_shared=run.parent_result_shared,
        base_commit=run.base_commit,
        head_commit=run.head_commit,
        branch=run.branch,
        progress=run.progress,
        turns=[_turn_response(turn) for turn in turns],
        parent=_summary(parent) if parent is not None else None,
        children=[_summary(child) for child in children],
        figures=[attachment_service.attachment_response(figure) for figure in figures],
        note_draft=note_draft(run, turns[-1], figures)
        if run.status == AgentRunStatus.REVIEW.value
        else None,
    )


def _turn_response(turn: AgentRunTurn) -> RunTurnResponse:
    values = {name: getattr(turn, name) for name in RunTurnResponse.model_fields}
    return RunTurnResponse.model_validate(
        {name: as_utc(value) for name, value in values.items()}
    )


_VERDICTS = {
    "supports": "支持",
    "refutes": "否定",
    "inconclusive": "判定できない",
}


def _cell(value: Any) -> str:
    """Text for a Markdown table cell or heading: one line, no column breaks."""
    text = "" if value is None else str(value)
    return " ".join(text.split()).replace("|", "\\|")


def note_draft(run: AgentRun, turn: AgentRunTurn, figures: list[NoteAttachment]) -> str:
    """The Markdown offered for the log when the user closes the run.

    The user edits it before it is written: leaving a figure's line out leaves
    the figure out of the note."""
    result = turn.result or {}
    parts = [f"### {_cell(run.title)}"]
    verdict = _VERDICTS.get(result.get("verdict", ""))
    if verdict:
        reason = _cell(result.get("verdict_reason"))
        parts.append(f"**判定:** {verdict}" + (f"（{reason}）" if reason else ""))
    if result.get("summary"):
        parts.append(result["summary"].strip())
    if result.get("metrics"):
        lines = ["| 指標 | 値 | 不確かさ | 条件 |", "|---|---|---|---|"]
        for metric in result["metrics"]:
            value = " ".join(
                part
                for part in (_cell(metric.get("value")), _cell(metric.get("unit")))
                if part
            )
            cells = [
                _cell(metric.get("name")),
                value,
                _cell(metric.get("uncertainty")),
                _cell(metric.get("condition")),
            ]
            lines.append("| " + " | ".join(cells) + " |")
        parts.append("\n".join(lines))
    # Only the figures of this result: an earlier turn's may be superseded.
    named = {str(item.get("attachment_id")) for item in result.get("figures", [])}
    parts.extend(
        attachment_markdown(figure.id, figure.caption)
        for figure in figures
        if figure.id is not None and str(figure.id) in named
    )
    if result.get("caveats"):
        parts.append(
            "**確かめていないこと**\n\n"
            + "\n".join(f"- {' '.join(line.split())}" for line in result["caveats"])
        )
    source = [f"[実行の記録](/agent-runs/{run.id})"]
    if run.head_commit:
        source.insert(0, f"commit `{run.head_commit[:12]}`（{_cell(run.repo)}）")
    parts.append(" ・ ".join(source))
    return "\n\n".join(parts)


def list_workers(session: Session, user_id: UUID) -> list[WorkerResponse]:
    rows = session.exec(
        select(AgentWorker, AgentToken.revoked_at)
        .outerjoin(AgentToken, col(AgentWorker.token_id) == col(AgentToken.id))
        .where(AgentWorker.user_id == user_id)
        .order_by(col(AgentWorker.name))
    ).all()
    now = datetime.now(UTC)
    return [
        worker_response(worker, worker.token_id is not None and revoked is None, now)
        for worker, revoked in rows
    ]


def worker_response(
    worker: AgentWorker, connected: bool, now: datetime
) -> WorkerResponse:
    seen = as_utc(worker.last_seen_at)
    return WorkerResponse(
        id=worker.id,
        name=worker.name,
        version=worker.version,
        online=connected and seen is not None and now - seen <= ONLINE_WINDOW,
        connected=connected,
        notice=worker.notice,
        last_seen_at=seen,
        workspaces=[WorkerWorkspace.model_validate(item) for item in worker.workspaces],
    )


# --- The worker's side ----------------------------------------------------------


def register_worker(
    session: Session, principal: AgentPrincipal, data: WorkerRegisterRequest
) -> AgentWorker:
    """Create or update the worker of the token.

    A worker is known by its name. A new token takes a name over once the old
    token is revoked or deleted, so replacing a token keeps the runs; while the
    old one is active, a second PC cannot take the name by mistake."""
    try:
        mine = session.exec(
            select(AgentWorker).where(AgentWorker.token_id == principal.token_id)
        ).first()
        named = session.exec(
            select(AgentWorker)
            .where(
                AgentWorker.user_id == principal.user_id, AgentWorker.name == data.name
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if named is not None and named.token_id != principal.token_id:
            if mine is not None:
                raise _conflict(f"This token already belongs to worker {mine.name!r}")
            if named.token_id is not None:
                active = session.exec(
                    select(AgentToken.id).where(
                        AgentToken.id == named.token_id,
                        col(AgentToken.revoked_at).is_(None),
                    )
                ).first()
                if active is not None:
                    raise _conflict(
                        f"Worker {data.name!r} is registered with another active "
                        "token. Revoke that token, or use another name"
                    )
        now = datetime.now(UTC)
        worker = (
            named
            or mine
            or AgentWorker(user_id=principal.user_id, name=data.name, version="")
        )
        worker.token_id = principal.token_id
        worker.name = data.name
        worker.version = data.version
        worker.workspaces = [item.model_dump(mode="json") for item in data.workspaces]
        worker.notice = data.notice
        worker.last_seen_at = now
        worker.updated_at = now
        session.add(worker)
        session.commit()
    except IntegrityError:
        session.rollback()
        raise _conflict("The worker was registered concurrently; retry") from None
    except Exception:
        session.rollback()
        raise
    session.refresh(worker)
    return worker


def _token_worker(session: Session, principal: AgentPrincipal) -> AgentWorker:
    worker = session.exec(
        select(AgentWorker).where(
            AgentWorker.token_id == principal.token_id,
            AgentWorker.user_id == principal.user_id,
        )
    ).first()
    if worker is None:
        raise _conflict("Register the worker first")
    return worker


def claim_run(session: Session, principal: AgentPrincipal) -> ClaimResponse | None:
    """Give the worker its oldest queued run, or None.

    ``SKIP LOCKED``: two claims at the same moment never get the same run."""
    try:
        worker = _token_worker(session, principal)
        run = session.exec(
            select(AgentRun)
            .where(
                AgentRun.worker_id == worker.id,
                AgentRun.status == AgentRunStatus.QUEUED.value,
            )
            .order_by(col(AgentRun.created_at), col(AgentRun.id))
            .limit(1)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).first()
        now = datetime.now(UTC)
        worker.last_seen_at = now
        session.add(worker)
        if run is None:
            session.commit()
            return None
        turns = _turns(session, run.id)
        turn = turns[-1]
        run.status = AgentRunStatus.RUNNING.value
        run.lease_id = uuid4()
        run.lease_expires_at = now + LEASE
        run.updated_at = now
        turn.started_at = now
        session.add(run)
        session.add(turn)
        claimed = ClaimResponse(
            run_id=run.id,
            turn_id=turn.id,
            lease_id=run.lease_id,
            lease_expires_at=run.lease_expires_at,
            project_id=run.project_id,
            workspace=run.workspace,
            repo=run.repo,
            title=run.title,
            spec=run.spec,
            kind=AgentRunTurnKind(turn.kind),
            seq=turn.seq,
            message=turn.message,
            answer=turn.answer,
            history=[
                PastTurn(
                    seq=past.seq,
                    kind=AgentRunTurnKind(past.kind),
                    message=past.message,
                    answer=past.answer,
                    question=past.question,
                    outcome=AgentRunOutcome(past.outcome) if past.outcome else None,
                )
                for past in turns[:-1]
            ],
            branch=run.branch,
            base_commit=run.base_commit,
            head_commit=run.head_commit,
            session_id=run.session_id,
            max_cost_usd=run.max_cost_usd,
            parent=_claimed_parent(session, run),
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return claimed


def _claimed_parent(session: Session, run: AgentRun) -> ClaimedParent | None:
    if run.parent_run_id is None or run.relation is None:
        return None
    result: dict[str, Any] | None = None
    if run.parent_result_shared:
        result = session.exec(
            select(AgentRunTurn.result)
            .where(
                AgentRunTurn.run_id == run.parent_run_id,
                AgentRunTurn.outcome == AgentRunOutcome.RESULT.value,
            )
            .order_by(col(AgentRunTurn.seq).desc())
            .limit(1)
        ).first()
    return ClaimedParent(
        run_id=run.parent_run_id,
        relation=AgentRunRelation(run.relation),
        result=result,
    )


def _lock_worker_run(session: Session, worker: AgentWorker, run_id: UUID) -> AgentRun:
    """A run given to this worker; any other one is reported as not found."""
    return _lock_run(session, run_id, AgentRun.worker_id == worker.id)


def _take_report(
    session: Session, worker: AgentWorker, run: AgentRun, lease_id: UUID, turn_id: UUID
) -> AgentRunTurn:
    """Check that the locked run is the worker's to report on; extend its lease.

    A run that became ``interrupted`` while the PC slept or the network was
    down is running again with the first report under the same lease, unless
    the user has acted on it since (which takes the lease away)."""
    turn = _latest_turn(session, run.id)
    if run.lease_id is None or run.lease_id != lease_id or turn.id != turn_id:
        raise _conflict("The run is no longer held under this lease")
    if run.status == AgentRunStatus.INTERRUPTED.value:
        run.status = AgentRunStatus.RUNNING.value
        turn.outcome = None
        turn.finished_at = None
    elif run.status not in LEASED:
        raise _conflict("The run is no longer running")
    now = datetime.now(UTC)
    run.lease_expires_at = now + LEASE
    run.updated_at = now
    worker.last_seen_at = now
    session.add(run)
    session.add(turn)
    session.add(worker)
    return turn


def _add_progress(run: AgentRun, entries: list[ProgressEntry]) -> None:
    if entries:
        added = [entry.model_dump(mode="json") for entry in entries]
        run.progress = [*run.progress, *added][-PROGRESS_KEPT:]


def _set_cost(run: AgentRun, turn: AgentRunTurn, cost: Decimal | None) -> None:
    """Record what the turn has cost so far, and the run's sum with it."""
    if cost is None:
        return
    run.total_cost_usd += cost - (turn.cost_usd or Decimal(0))
    turn.cost_usd = cost


def heartbeat(
    session: Session, principal: AgentPrincipal, run_id: UUID, data: HeartbeatRequest
) -> HeartbeatResponse:
    """Keep the run, and tell the worker whether the user wants it stopped."""
    try:
        worker = _token_worker(session, principal)
        run = _lock_worker_run(session, worker, run_id)
        if (
            run.status == AgentRunStatus.CANCELLED.value
            and run.lease_id == data.lease_id
        ):
            # Cancelled while the worker was silent: it may still be working.
            session.rollback()
            return HeartbeatResponse(
                status=AgentRunStatus.CANCELLED,
                cancel_requested=True,
                lease_expires_at=None,
            )
        turn = _take_report(session, worker, run, data.lease_id, data.turn_id)
        _add_progress(run, data.progress)
        _set_cost(run, turn, data.cost_usd)
        # Known early, these let an interrupted run be resumed and repeated.
        run.session_id = data.session_id or run.session_id
        run.base_commit = run.base_commit or data.base_commit
        response = HeartbeatResponse(
            status=AgentRunStatus(run.status),
            cancel_requested=run.cancel_requested_at is not None,
            lease_expires_at=run.lease_expires_at,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return response


def set_waiting_job(
    session: Session, principal: AgentPrincipal, run_id: UUID, data: WaitingJobRequest
) -> HeartbeatResponse:
    """Say that the agent has stopped until a long job ends, or that it ended.

    The turn stays open and the lease is kept by heartbeats as before."""
    try:
        worker = _token_worker(session, principal)
        run = _lock_worker_run(session, worker, run_id)
        _take_report(session, worker, run, data.lease_id, data.turn_id)
        _add_progress(run, data.progress)
        run.status = (
            AgentRunStatus.WAITING_JOB if data.waiting else AgentRunStatus.RUNNING
        ).value
        response = HeartbeatResponse(
            status=AgentRunStatus(run.status),
            cancel_requested=run.cancel_requested_at is not None,
            lease_expires_at=run.lease_expires_at,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return response


def hold_for_figure(
    session: Session,
    principal: AgentPrincipal,
    run_id: UUID,
    lease_id: UUID,
    turn_id: UUID,
) -> None:
    """Check that the worker may add a figure to the run, and extend its lease."""
    try:
        worker = _token_worker(session, principal)
        run = _lock_worker_run(session, worker, run_id)
        _take_report(session, worker, run, lease_id, turn_id)
        session.commit()
    except Exception:
        session.rollback()
        raise


def _plain(value: Any) -> Any:
    """``value`` with every number a float: JSONB gives 6e23 back as an int."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        try:
            return float(value)
        except OverflowError:
            return str(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _finished_values(data: FinishRequest) -> dict[str, Any]:
    """The turn's columns a finish report sets."""
    return {
        "outcome": data.outcome,
        "result": data.result.model_dump(mode="json") if data.result else None,
        "question": data.question or None,
        "facts": data.facts,
        "error_code": data.error_code,
        "error_message": data.error_message,
    }


def finish_turn(
    session: Session, principal: AgentPrincipal, run_id: UUID, data: FinishRequest
) -> AgentRunStatus:
    """End the turn and hand the run to the user.

    A worker that did not get the answer sends the same report again; that
    changes nothing and succeeds, whatever the user has done since. If the user
    asked to cancel, the run is cancelled whatever the outcome, which the turn
    still keeps."""
    values = _finished_values(data)
    try:
        worker = _token_worker(session, principal)
        run = _lock_worker_run(session, worker, run_id)
        sent = session.exec(
            select(AgentRunTurn)
            .where(AgentRunTurn.id == data.turn_id, AgentRunTurn.run_id == run.id)
            .execution_options(populate_existing=True)
        ).first()
        if (
            sent is not None
            and sent.outcome is not None
            and sent.outcome != AgentRunOutcome.INTERRUPTED.value
        ):
            stored = {name: getattr(sent, name) for name in values}
            if _plain(stored) != _plain(values):
                raise _conflict("The turn has already ended with another report")
            current = AgentRunStatus(run.status)
            session.rollback()
            return current

        turn = _take_report(session, worker, run, data.lease_id, data.turn_id)
        if data.outcome == "cancelled" and run.cancel_requested_at is None:
            raise _conflict("Nobody asked to cancel the run; report an error instead")
        now = datetime.now(UTC)
        for name, value in values.items():
            setattr(turn, name, value)
        turn.finished_at = now
        _set_cost(run, turn, data.cost_usd)
        run.session_id = data.session_id or run.session_id
        run.base_commit = run.base_commit or data.base_commit
        run.head_commit = data.head_commit or run.head_commit
        run.lease_id = None
        run.lease_expires_at = None
        if run.cancel_requested_at is not None:
            _close(run, AgentRunStatus.CANCELLED, now)
        else:
            run.status = _STATUS_AFTER[data.outcome]
        final = AgentRunStatus(run.status)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return final


# --- The scheduler's side -------------------------------------------------------


def interrupt_expired_runs(session: Session, now: datetime | None = None) -> int:
    """Mark the runs whose worker went silent; return how many.

    The lease id stays, so the worker can take the run up again if it was only
    asleep (see ``_take_report``)."""
    now = now or datetime.now(UTC)
    runs = session.exec(
        select(AgentRun)
        .where(col(AgentRun.status).in_(LEASED), col(AgentRun.lease_expires_at) < now)
        # A locked run is being reported on right now, so it is not silent.
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()
    for run in runs:
        turn = _latest_turn(session, run.id)
        turn.outcome = AgentRunOutcome.INTERRUPTED.value
        turn.finished_at = now
        run.status = AgentRunStatus.INTERRUPTED.value
        run.updated_at = now
        session.add(turn)
        session.add(run)
    session.commit()
    return len(runs)
