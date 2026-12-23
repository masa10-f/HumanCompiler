# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Web API for agent runs (``/api/agent-runs``, Supabase login).

The user asks for a run, reads what came back, and sends feedback, repeats it
or closes it. A run makes a program work on the user's PC, so no agent token
opens these endpoints. The rules live in ``agent_run_service``.

The handlers are plain ``def``: FastAPI runs them in a worker thread, so a wait
for a run's row lock does not hold up the event loop.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlmodel import Session

from humancompiler_api import agent_run_service
from humancompiler_api.agent_run_models import (
    RunAcceptRequest,
    RunAnswerRequest,
    RunContextPreview,
    RunCreateRequest,
    RunDetail,
    RunFeedbackRequest,
    RunListResponse,
    RunResumeRequest,
    RunsWaitingResponse,
    WorkerListResponse,
)
from humancompiler_api.auth import AuthUser, get_current_user
from humancompiler_api.common.error_handlers import validate_uuid
from humancompiler_api.database import get_session
from humancompiler_api.models import AgentRunStatus

router = APIRouter(prefix="/agent-runs", tags=["agent-runs"])
workers_router = APIRouter(prefix="/agent-workers", tags=["agent-runs"])


def get_user_id(current_user: Annotated[AuthUser, Depends(get_current_user)]) -> UUID:
    return validate_uuid(current_user.user_id, "user_id")


SessionDep = Annotated[Session, Depends(get_session)]
UserId = Annotated[UUID, Depends(get_user_id)]


@workers_router.get("", response_model=WorkerListResponse)
def list_workers(session: SessionDep, user_id: UserId) -> WorkerListResponse:
    """The user's workers, whether each is online, and the folders it offers."""
    return WorkerListResponse(items=agent_run_service.list_workers(session, user_id))


@router.post(
    "",
    response_model=RunDetail,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The Idempotency-Key was already used"}},
)
def create_run(
    data: RunCreateRequest,
    response: Response,
    session: SessionDep,
    user_id: UserId,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
) -> RunDetail:
    """Ask for a run on a task or project, or repeat an earlier run.

    Send an Idempotency-Key header so that a request sent twice makes one run."""
    run, created = agent_run_service.create_run(session, user_id, data, idempotency_key)
    if not created:
        response.status_code = status.HTTP_200_OK
    return agent_run_service.get_run_detail(session, user_id, run.id)


@router.get("", response_model=RunListResponse)
def list_runs(
    session: SessionDep,
    user_id: UserId,
    run_status: Annotated[list[AgentRunStatus] | None, Query(alias="status")] = None,
    task_id: UUID | None = None,
    project_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunListResponse:
    """List the user's runs, the last changed first. Repeat status for several."""
    items, total = agent_run_service.list_runs(
        session,
        user_id,
        statuses=run_status,
        task_id=task_id,
        project_id=project_id,
        limit=limit,
        offset=offset,
    )
    return RunListResponse(items=items, total=total)


@router.get("/summary", response_model=RunsWaitingResponse)
def runs_summary(session: SessionDep, user_id: UserId) -> RunsWaitingResponse:
    """How many runs wait for the user, and the newest three."""
    return agent_run_service.runs_waiting(session, user_id)


@router.get("/context", response_model=RunContextPreview)
def preview_context(
    session: SessionDep,
    user_id: UserId,
    task_id: UUID | None = None,
    project_id: UUID | None = None,
) -> RunContextPreview:
    """The task's (or project's) titles and overview note as a run would get them.

    Show it to the user before the run is made, and send it back as
    spec.context: what is stored and run is exactly what was shown."""
    return agent_run_service.preview_context(session, user_id, task_id, project_id)


@router.get("/{run_id}", response_model=RunDetail)
def get_run(run_id: UUID, session: SessionDep, user_id: UserId) -> RunDetail:
    """One run with every turn, its figures, its parent and its repeats."""
    return agent_run_service.get_run_detail(session, user_id, run_id)


@router.post("/{run_id}/feedback", response_model=RunDetail)
def send_feedback(
    run_id: UUID, data: RunFeedbackRequest, session: SessionDep, user_id: UserId
) -> RunDetail:
    """Have the agent go on from its result, with everything it remembers."""
    agent_run_service.send_feedback(session, user_id, run_id, data)
    return agent_run_service.get_run_detail(session, user_id, run_id)


@router.post("/{run_id}/answer", response_model=RunDetail)
def answer(
    run_id: UUID, data: RunAnswerRequest, session: SessionDep, user_id: UserId
) -> RunDetail:
    """Answer the agent's questions, or approve or refuse the job it wants."""
    agent_run_service.answer_question(session, user_id, run_id, data)
    return agent_run_service.get_run_detail(session, user_id, run_id)


@router.post("/{run_id}/resume", response_model=RunDetail)
def resume(
    run_id: UUID, data: RunResumeRequest, session: SessionDep, user_id: UserId
) -> RunDetail:
    """Go on with a failed or interrupted run, with a new cost limit if given."""
    agent_run_service.resume_run(session, user_id, run_id, data)
    return agent_run_service.get_run_detail(session, user_id, run_id)


@router.post("/{run_id}/accept", response_model=RunDetail)
def accept(
    run_id: UUID, data: RunAcceptRequest, session: SessionDep, user_id: UserId
) -> RunDetail:
    """Close a reviewed run, adding note_markdown to the task's log if sent."""
    agent_run_service.accept_run(session, user_id, run_id, data)
    return agent_run_service.get_run_detail(session, user_id, run_id)


@router.post("/{run_id}/cancel", response_model=RunDetail)
def cancel(run_id: UUID, session: SessionDep, user_id: UserId) -> RunDetail:
    """Stop a run. One that is running stops when its worker next reports."""
    agent_run_service.cancel_run(session, user_id, run_id)
    return agent_run_service.get_run_detail(session, user_id, run_id)
