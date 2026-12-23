# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Worker API for agent runs (``/api/agent/v1/worker``, scope runs:execute).

A worker on the user's PC asks for work here and reports on it. It sees only
the runs given to it, and nothing else of the user's data: what a run needs is
in the answer to the claim. It cannot make a run.

A worker asks for work every 15 seconds and reports on each run every 30, so a
claim that finds nothing and a heartbeat that succeeds are left out of the
audit log; everything else, failures included, is recorded.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlmodel import Session

from humancompiler_api import agent_run_service, attachment_service
from humancompiler_api.agent_auth import AUDIT_STATE, AgentPrincipal, require_scope
from humancompiler_api.agent_run_models import (
    ClaimResponse,
    FinishRequest,
    FinishResponse,
    HeartbeatRequest,
    HeartbeatResponse,
    WaitingJobRequest,
    WorkerRegisterRequest,
    WorkerResponse,
)
from humancompiler_api.attachment_storage import (
    AttachmentStorage,
    get_attachment_storage,
)
from humancompiler_api.database import get_session
from humancompiler_api.models import AgentScope, NoteAttachmentResponse
from humancompiler_api.routers.agent_attachments import _parse_source
from humancompiler_api.routers.agent_proposals import body_capped_route
from humancompiler_api.routers.note_attachments import (
    ATTACHMENT_MAX_BODY_BYTES,
    read_upload,
)

# A result with its facts is text and numbers; the figures go separately.
REPORT_MAX_BODY_BYTES = 512 * 1024

router = APIRouter(prefix="/api/agent/v1/worker", tags=["agent-worker"])
report_router = APIRouter(route_class=body_capped_route(REPORT_MAX_BODY_BYTES))
figure_router = APIRouter(route_class=body_capped_route(ATTACHMENT_MAX_BODY_BYTES))

SessionDep = Annotated[Session, Depends(get_session)]
Worker = Annotated[AgentPrincipal, Depends(require_scope(AgentScope.RUNS_EXECUTE))]

_LEASE_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"description": "No such run, or not given to this worker"},
    409: {
        "description": (
            "The run is no longer held under this lease (or the worker is not "
            "registered): stop the agent and do not report on the turn again"
        )
    },
}


@report_router.post(
    "/register",
    response_model=WorkerResponse,
    summary="Register the worker, or update what it offers",
    description=(
        "Call at start, whenever the settings change, and when the worker stops "
        "or starts taking runs (notice). The token becomes the worker's. "
        "Another token can register the same name only once the first is "
        "revoked (409 until then). Never send an absolute path: repos are named "
        "relative to the workspace folder."
    ),
    responses={409: {"description": "The name or the token is another worker's"}},
)
def register(
    data: WorkerRegisterRequest, session: SessionDep, principal: Worker
) -> WorkerResponse:
    worker = agent_run_service.register_worker(session, principal, data)
    return agent_run_service.worker_response(
        worker, True, agent_run_service.as_utc(worker.last_seen_at)
    )


@router.post(
    "/claim",
    response_model=ClaimResponse,
    summary="Take the oldest queued run",
    description=(
        "Answers 204 when nothing is queued. The run is the worker's until "
        "lease_expires_at; every heartbeat extends it by 120 seconds. Send "
        "lease_id and turn_id with every report. A run whose lease expires "
        "becomes interrupted and waits for the user; it is never given out "
        "again by itself."
    ),
    responses={
        204: {"description": "Nothing to do"},
        409: {"description": "The worker is not registered"},
    },
)
def claim(
    request: Request, session: SessionDep, principal: Worker
) -> ClaimResponse | Response:
    claimed = agent_run_service.claim_run(session, principal)
    if claimed is None:
        setattr(request.state, AUDIT_STATE, False)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return claimed


@report_router.post(
    "/runs/{run_id}/heartbeat",
    response_model=HeartbeatResponse,
    summary="Keep a run",
    description=(
        "Send every 30 seconds. cancel_requested tells the worker to stop the "
        "agent and finish with outcome cancelled (nothing more to send when "
        "status is already cancelled). After the PC slept, the first heartbeat "
        "takes an interrupted run up again, as running: send waiting-job once "
        "more if a job is still running."
    ),
    responses=_LEASE_ERRORS,
)
def heartbeat(
    run_id: UUID,
    data: HeartbeatRequest,
    request: Request,
    session: SessionDep,
    principal: Worker,
) -> HeartbeatResponse:
    response = agent_run_service.heartbeat(session, principal, run_id, data)
    setattr(request.state, AUDIT_STATE, False)
    return response


@report_router.post(
    "/runs/{run_id}/waiting-job",
    response_model=HeartbeatResponse,
    summary="Say that a long job started or ended",
    responses=_LEASE_ERRORS,
)
def waiting_job(
    run_id: UUID, data: WaitingJobRequest, session: SessionDep, principal: Worker
) -> HeartbeatResponse:
    return agent_run_service.set_waiting_job(session, principal, run_id, data)


@figure_router.post(
    "/runs/{run_id}/figures",
    response_model=NoteAttachmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a figure of the run",
    description=(
        "Send multipart/form-data with lease_id, turn_id, file, caption "
        "(required) and optionally source, before finish; put the returned id "
        "in the result's figures as attachment_id. "
        f"{attachment_service.ATTACHMENT_GUIDE.split(' To show it', 1)[0]} "
        "It is kept with the run."
    ),
    responses={
        200: {"description": "The run already had this image"},
        **_LEASE_ERRORS,
        413: {"description": "The image or the request is too large"},
        422: {"description": "Not an accepted image, or a limit is reached"},
    },
)
def upload_figure(
    run_id: UUID,
    response: Response,
    lease_id: Annotated[UUID, Form()],
    turn_id: Annotated[UUID, Form()],
    file: Annotated[UploadFile, File()],
    caption: Annotated[str, Form(max_length=2000)],
    session: SessionDep,
    storage: Annotated[AttachmentStorage, Depends(get_attachment_storage)],
    principal: Worker,
    source: Annotated[str | None, Form(max_length=8000)] = None,
) -> NoteAttachmentResponse:
    parsed_source = _parse_source(source)
    agent_run_service.hold_for_figure(session, principal, run_id, lease_id, turn_id)
    attachment, reused = attachment_service.create_run_figure(
        session,
        storage,
        principal.user_id,
        run_id,
        read_upload(file),
        caption,
        parsed_source,
    )
    if reused:
        response.status_code = status.HTTP_200_OK
    return attachment_service.attachment_response(attachment, reused=reused)


@report_router.post(
    "/runs/{run_id}/finish",
    response_model=FinishResponse,
    summary="End the turn",
    description=(
        "Ends the turn with a result, a question, a job that needs approval, an "
        "error, or because it was cancelled. Write the report to disk before "
        "sending it: the same report sent again answers 200 and changes "
        "nothing, so send it until it is answered. Text over a limit is cut, "
        "not refused."
    ),
    responses={**_LEASE_ERRORS, 413: {"description": "The report is over 512 KB"}},
)
def finish(
    run_id: UUID, data: FinishRequest, session: SessionDep, principal: Worker
) -> FinishResponse:
    return FinishResponse(
        status=agent_run_service.finish_turn(session, principal, run_id, data)
    )


router.include_router(report_router)
router.include_router(figure_router)
