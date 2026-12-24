# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Requests and responses of agent runs (``docs/design/agent-runs.md``).

What the user sends is refused (422) when it is too long or malformed. What a
worker reports is cleaned instead wherever that loses nothing that matters
(text is cut, NUL is dropped): it reports work that has already been paid for,
and a refused report would be sent again unchanged for ever.
"""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
import math
import re
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

from humancompiler_api.models import (
    AgentRunOutcome,
    AgentRunRelation,
    AgentRunStatus,
    AgentRunTurnKind,
    NoteAttachmentResponse,
)
from humancompiler_api.proposal_payloads import _NoNulRequest

MESSAGE_MAX = 8000
CONTEXT_MAX = 30_000
PROGRESS_KEPT = 20
PROGRESS_TEXT_MAX = 200
NOTE_MARKDOWN_MAX = 50_000

_FORBID_EXTRA = ConfigDict(extra="forbid")
# A worker newer than this API may send fields it does not know yet.
_IGNORE_EXTRA = ConfigDict(extra="ignore")

# Decimals go out as numbers, not as the strings Pydantic writes by default.
Usd = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
TurnBudget = Annotated[Usd, Field(gt=0, max_digits=8, decimal_places=2)]


def _cut(limit: int) -> Callable[[Any], Any]:
    def cut(value: Any) -> Any:
        if isinstance(value, str) and len(value) > limit:
            return value[: limit - 1] + "…"
        return value

    return cut


def _first(limit: int) -> Callable[[Any], Any]:
    return lambda value: value[:limit] if isinstance(value, list) else value


# Deeper than this, a reported value is kept as its text.
_MAX_DEPTH = 20


def _storable(value: Any, depth: int = 0) -> Any:
    """``value`` without what PostgreSQL refuses in TEXT and JSONB: NUL, lone
    surrogates, NaN and infinities (kept as text, so a metric that diverged
    still shows it)."""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict | list) and depth >= _MAX_DEPTH:
        return "…"
    if isinstance(value, dict):
        return {
            _storable(str(key)): _storable(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_storable(item, depth + 1) for item in value]
    return value


def _commit_or_none(value: Any) -> Any:
    """A full commit id, or None: a cut or made-up one would name nothing."""
    if not isinstance(value, str):
        return value
    commit = value.strip().lower()
    return commit if re.fullmatch(r"[0-9a-f]{40,64}", commit) else None


def _session_or_none(value: Any) -> Any:
    """A session id is only of use whole, so one that is too long is dropped."""
    return None if isinstance(value, str) and len(value) > 100 else value


ReportedCommit = Annotated[str | None, BeforeValidator(_commit_or_none)]
ReportedSession = Annotated[str | None, BeforeValidator(_session_or_none)]


class _WorkerReport(BaseModel):
    """A body a worker sends."""

    model_config = _IGNORE_EXTRA

    @model_validator(mode="before")
    @classmethod
    def clean(cls, data: Any) -> Any:
        return _storable(data)


# --- What a run is asked to do -------------------------------------------------


class RunContext(BaseModel):
    """Reference text for the agent, copied when the run was made.

    The API stores what the client sends and does not look the item up again,
    so what the agent reads is what the user was shown."""

    model_config = _FORBID_EXTRA

    project_title: str | None = None
    goal_title: str | None = None
    task_title: str | None = None
    note_markdown: str = ""

    def length(self) -> int:
        return sum(len(text or "") for text in self.__dict__.values())

    @model_validator(mode="after")
    def check_length(self) -> Self:
        if self.length() > CONTEXT_MAX:
            raise ValueError(f"context must be at most {CONTEXT_MAX} characters")
        return self


class RunContextPreview(BaseModel):
    """The context a task or project would give a run now."""

    context: RunContext
    # The note was longer than a run takes, and its end was cut.
    truncated: bool


class RunParameter(BaseModel):
    model_config = _FORBID_EXTRA

    name: str = Field(min_length=1, max_length=200)
    value: bool | int | float | Annotated[str, Field(max_length=1000)]

    @field_validator("value")
    @classmethod
    def require_finite(cls, value: Any) -> Any:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("value must be a finite number")
        return value


OptionalText = Annotated[str | None, Field(max_length=4000)]


class RunSpec(BaseModel):
    """What the user asks for. The experiment fields match an ``experiment``
    proposal's; parameters are kept apart from the text so a varied repeat
    shows what changed."""

    model_config = _FORBID_EXTRA

    instructions: str = Field(min_length=1, max_length=MESSAGE_MAX)
    question: OptionalText = None
    method: OptionalText = None
    supports_if: OptionalText = None
    refutes_if: OptionalText = None
    parameters: list[RunParameter] = Field(default_factory=list, max_length=50)
    context: RunContext

    @field_validator("instructions")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("instructions must not be blank")
        return value


class RunCreateRequest(_NoNulRequest):
    """Body of POST /api/agent-runs: a new run, or a repeat of ``parent_run_id``.

    A repeat runs where its parent ran. A replication keeps the parent's spec
    unchanged (``message`` may add to it) and never gets the parent's result; a
    variation brings its own spec."""

    model_config = _FORBID_EXTRA

    title: str | None = Field(default=None, min_length=1, max_length=200)
    max_cost_usd: TurnBudget | None = None

    # A new run.
    worker_id: UUID | None = None
    workspace: str | None = Field(default=None, min_length=1, max_length=100)
    repo: str | None = Field(default=None, min_length=1, max_length=200)
    task_id: UUID | None = None
    project_id: UUID | None = None

    spec: RunSpec | None = None

    # A repeat.
    parent_run_id: UUID | None = None
    relation: AgentRunRelation | None = None
    message: str = Field(default="", max_length=MESSAGE_MAX)
    start_from: Literal["base", "head"] | None = Field(
        default=None,
        description=(
            "The parent's commit to start from: base (where it started, so its "
            "code is written again) or head (where it ended). Default: base for "
            "a replication, head for a variation."
        ),
    )
    share_parent_result: bool = False

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        place = ("worker_id", "workspace", "repo", "task_id", "project_id")
        repeat = ("relation", "message", "start_from", "share_parent_result")
        if self.parent_run_id is None:
            for name in repeat:
                if getattr(self, name):
                    raise ValueError(f"{name} needs parent_run_id")
            if self.worker_id is None or self.workspace is None:
                raise ValueError("worker_id and workspace are required")
            if (self.task_id is None) == (self.project_id is None):
                raise ValueError("exactly one of task_id and project_id is required")
            if self.spec is None:
                raise ValueError("spec is required")
            return self
        for name in place:
            if getattr(self, name) is not None:
                raise ValueError(f"{name} comes from the parent run")
        if self.relation is None:
            raise ValueError("relation is required with parent_run_id")
        if self.relation is AgentRunRelation.REPLICATION:
            if self.spec is not None:
                raise ValueError("a replication keeps the parent's spec")
            if self.share_parent_result:
                raise ValueError("a replication does not get the parent's result")
        else:
            if self.spec is None:
                raise ValueError("spec is required for a variation")
            if self.message:
                raise ValueError("write a variation's changes in its spec")
        return self


class RunFeedbackRequest(_NoNulRequest):
    model_config = _FORBID_EXTRA

    message: str = Field(min_length=1, max_length=MESSAGE_MAX)

    @field_validator("message")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value


class RunAnswerRequest(_NoNulRequest):
    """An answer to the agent's questions, or a decision on the job it wants."""

    model_config = _FORBID_EXTRA

    answers: dict[
        Annotated[str, Field(max_length=4000)], Annotated[str, Field(max_length=4000)]
    ] = Field(
        default_factory=dict,
        max_length=10,
        description="For a question: the answer to each, by the question's text.",
    )
    approved: bool | None = Field(
        default=None, description="For a job approval: whether to run the job."
    )
    message: str = Field(default="", max_length=MESSAGE_MAX)


class RunResumeRequest(_NoNulRequest):
    model_config = _FORBID_EXTRA

    message: str = Field(default="", max_length=MESSAGE_MAX)
    max_cost_usd: TurnBudget | None = None


class RunAcceptRequest(_NoNulRequest):
    """Close a run. ``note_markdown`` is added to the log as sent (start from the
    run's ``note_draft``); leave it out to write nothing."""

    model_config = _FORBID_EXTRA

    note_markdown: str | None = Field(default=None, max_length=NOTE_MARKDOWN_MAX)
    complete_task: bool = False


# --- What the web shows ---------------------------------------------------------


class RunSummary(BaseModel):
    """A run in a list."""

    id: UUID
    title: str
    excerpt: str
    status: AgentRunStatus
    worker_id: UUID
    worker_name: str
    workspace: str
    repo: str
    task_id: UUID | None
    task_title: str | None
    task_goal_id: UUID | None
    project_id: UUID | None
    project_title: str | None
    parent_run_id: UUID | None
    relation: AgentRunRelation | None
    cancel_requested: bool
    max_cost_usd: Usd
    total_cost_usd: Usd
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None


class RunTurnResponse(BaseModel):
    id: UUID
    seq: int
    kind: AgentRunTurnKind
    message: str
    answer: dict[str, Any] | None
    outcome: AgentRunOutcome | None
    question: dict[str, Any] | None
    result: dict[str, Any] | None
    facts: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    cost_usd: Usd | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RunDetail(RunSummary):
    spec: dict[str, Any]
    parent_result_shared: bool | None
    base_commit: str | None
    head_commit: str | None
    branch: str | None
    progress: list[dict[str, Any]]
    turns: list[RunTurnResponse]
    parent: RunSummary | None
    children: list[RunSummary]
    figures: list[NoteAttachmentResponse]
    # While the run waits for review: text for the note, to edit and send back
    # when closing the run.
    note_draft: str | None


class RunListResponse(BaseModel):
    """One page. ``total`` counts all rows matching the filters."""

    items: list[RunSummary]
    total: int


class RunsWaitingResponse(BaseModel):
    """The runs that wait for the user: how many by status, and the newest."""

    waiting_count: int
    by_status: dict[AgentRunStatus, int]
    latest: list[RunSummary]


# --- Workers --------------------------------------------------------------------

_DRIVE = re.compile(r"^[A-Za-z]:")


def _relative_repo(value: str) -> str:
    """A repository's path below the workspace folder; ``.`` is the folder."""
    if value == ".":
        return value
    if (
        value.startswith(("/", "~"))
        or "\\" in value
        or _DRIVE.match(value)
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        raise ValueError("a repository is named relative to the workspace folder")
    return value


RepoName = Annotated[
    str, Field(min_length=1, max_length=200), AfterValidator(_relative_repo)
]


class WorkerWorkspace(BaseModel):
    """A folder a worker may work in. HumanCompiler never learns its path."""

    model_config = _IGNORE_EXTRA

    key: str = Field(min_length=1, max_length=100)
    project_id: UUID = Field(description="The HumanCompiler project it belongs to")
    repos: list[RepoName] = Field(min_length=1, max_length=100)
    default_repo: RepoName | None = None
    max_cost_usd_per_turn: TurnBudget
    max_minutes_per_turn: int = Field(gt=0, le=7 * 24 * 60)
    jobs_enabled: bool = False

    @model_validator(mode="after")
    def check_default(self) -> Self:
        if self.default_repo is None and len(self.repos) == 1:
            self.default_repo = self.repos[0]
        if self.default_repo is not None and self.default_repo not in self.repos:
            raise ValueError("default_repo must be one of repos")
        return self


class WorkerRegisterRequest(_WorkerReport):
    name: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=50)
    workspaces: list[WorkerWorkspace] = Field(max_length=100)
    notice: Annotated[str | None, BeforeValidator(_cut(500))] = Field(
        default=None,
        description=(
            "Why the worker takes no runs now, shown to the user (for example "
            "the monthly budget is used up). Leave out when it does."
        ),
    )

    @field_validator("workspaces")
    @classmethod
    def unique_keys(cls, value: list[WorkerWorkspace]) -> list[WorkerWorkspace]:
        keys = [workspace.key for workspace in value]
        if len(set(keys)) != len(keys):
            raise ValueError("workspace keys must be unique")
        return value


class WorkerResponse(BaseModel):
    id: UUID
    name: str
    version: str
    online: bool
    # False once the worker's token is revoked: it cannot come back until a
    # new token registers the same name.
    connected: bool
    notice: str | None
    last_seen_at: datetime | None
    workspaces: list[WorkerWorkspace]


class WorkerListResponse(BaseModel):
    items: list[WorkerResponse]


class ClaimedParent(BaseModel):
    """The run this one repeats. ``result`` is only there if the user shares it."""

    run_id: UUID
    relation: AgentRunRelation
    result: dict[str, Any] | None


class PastTurn(BaseModel):
    """An earlier turn, for when the agent's session cannot be resumed."""

    seq: int
    kind: AgentRunTurnKind
    message: str
    answer: dict[str, Any] | None
    question: dict[str, Any] | None
    outcome: AgentRunOutcome | None


class ClaimResponse(BaseModel):
    """All a worker needs for one turn; it has no access to notes or tasks."""

    run_id: UUID
    turn_id: UUID
    lease_id: UUID
    lease_expires_at: datetime
    project_id: UUID | None = Field(
        description="The project the workspace must still belong to on the worker"
    )
    workspace: str
    repo: str
    title: str
    spec: dict[str, Any]
    kind: AgentRunTurnKind
    seq: int
    message: str
    answer: dict[str, Any] | None
    history: list[PastTurn]
    branch: str | None
    base_commit: str | None
    head_commit: str | None
    session_id: str | None
    max_cost_usd: Usd
    parent: ClaimedParent | None


class _LeasedReport(_WorkerReport):
    lease_id: UUID
    turn_id: UUID


def _last(value: Any) -> Any:
    return value[-PROGRESS_KEPT:] if isinstance(value, list) else value


class ProgressEntry(BaseModel):
    model_config = _IGNORE_EXTRA

    at: datetime
    text: Annotated[str, BeforeValidator(_cut(PROGRESS_TEXT_MAX))]


def _round_usd(value: Any) -> Any:
    """Round a reported cost to the stored four decimals instead of refusing it."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return Decimal(str(value)).quantize(Decimal("0.0001"))
    return value


ReportedCost = Annotated[
    Usd, BeforeValidator(_round_usd), Field(ge=0, max_digits=10, decimal_places=4)
]


class HeartbeatRequest(_LeasedReport):
    progress: Annotated[list[ProgressEntry], BeforeValidator(_last)] = Field(
        default_factory=list, description="What happened since the last heartbeat"
    )
    session_id: ReportedSession = None
    base_commit: ReportedCommit = None
    cost_usd: ReportedCost | None = Field(
        default=None, description="The turn's cost so far"
    )


class HeartbeatResponse(BaseModel):
    status: AgentRunStatus
    cancel_requested: bool
    lease_expires_at: datetime | None


class WaitingJobRequest(_LeasedReport):
    waiting: bool = Field(description="True when the job starts, false when it ends")
    progress: Annotated[list[ProgressEntry], BeforeValidator(_last)] = Field(
        default_factory=list
    )


class RunMetric(BaseModel):
    model_config = _IGNORE_EXTRA

    name: Annotated[str, BeforeValidator(_cut(200))]
    value: int | float | Annotated[str, BeforeValidator(_cut(200))]
    unit: Annotated[str | None, BeforeValidator(_cut(50))] = None
    uncertainty: int | float | Annotated[str, BeforeValidator(_cut(200))] | None = None
    condition: Annotated[str | None, BeforeValidator(_cut(500))] = None


class RunFigure(BaseModel):
    model_config = _IGNORE_EXTRA

    path: Annotated[str, BeforeValidator(_cut(1000))]
    caption: Annotated[str, BeforeValidator(_cut(500))] = ""
    attachment_id: UUID | None = Field(
        default=None, description="The id the figures endpoint returned for it"
    )


class RunArtifact(BaseModel):
    model_config = _IGNORE_EXTRA

    path: Annotated[str, BeforeValidator(_cut(1000))]
    description: Annotated[str, BeforeValidator(_cut(1000))] = ""


Line = Annotated[str, BeforeValidator(_cut(2000))]


class RunResult(BaseModel):
    """What the agent says it found. Nothing here is checked."""

    model_config = _IGNORE_EXTRA

    summary: Annotated[str, BeforeValidator(_cut(20_000))]
    verdict: Literal["supports", "refutes", "inconclusive", "not_applicable"] = (
        "not_applicable"
    )
    verdict_reason: Annotated[str, BeforeValidator(_cut(4000))] = ""
    metrics: Annotated[list[RunMetric], BeforeValidator(_first(200))] = Field(
        default_factory=list
    )
    figures: Annotated[list[RunFigure], BeforeValidator(_first(50))] = Field(
        default_factory=list
    )
    artifacts: Annotated[list[RunArtifact], BeforeValidator(_first(200))] = Field(
        default_factory=list
    )
    reproduce: Annotated[list[Line], BeforeValidator(_first(50))] = Field(
        default_factory=list
    )
    caveats: Annotated[list[Line], BeforeValidator(_first(50))] = Field(
        default_factory=list
    )
    next_steps: Annotated[list[Line], BeforeValidator(_first(50))] = Field(
        default_factory=list
    )


class FinishRequest(_LeasedReport):
    """How the turn ended. ``result`` goes with a result, ``question`` with a
    question or a job approval, ``error_code`` with an error."""

    outcome: Literal["result", "question", "job_approval", "error", "cancelled"]
    result: RunResult | None = None
    question: dict[str, Any] | None = None
    error_code: Annotated[str | None, BeforeValidator(_cut(100))] = None
    error_message: Annotated[str | None, BeforeValidator(_cut(4000))] = None
    facts: dict[str, Any] | None = None
    cost_usd: ReportedCost | None = None
    session_id: ReportedSession = None
    base_commit: ReportedCommit = None
    head_commit: ReportedCommit = None

    @model_validator(mode="after")
    def check_outcome(self) -> Self:
        asks = self.outcome in ("question", "job_approval")
        if (self.result is not None) != (self.outcome == "result"):
            raise ValueError("result goes with outcome result, and only with it")
        if bool(self.question) != asks:
            raise ValueError(
                "question goes with outcome question or job_approval, and only them"
            )
        if self.outcome == "error" and not self.error_code:
            raise ValueError("error_code is required for outcome error")
        return self


class FinishResponse(BaseModel):
    status: AgentRunStatus
