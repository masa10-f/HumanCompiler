import re
from datetime import UTC, date as Date, datetime, time as Time
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Any, ClassVar, Literal
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)
from sqlalchemy import ARRAY, JSON, Text, UniqueConstraint, text, UUID as SQLAlchemyUUID
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import DateTime, String, event, func, select
from sqlalchemy import inspect as sqlalchemy_inspect
from sqlalchemy import update as sqlalchemy_update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import column_property
from sqlmodel import Column, Relationship, SQLModel
from sqlmodel import Field as SQLField


from humancompiler_api.note_attachment_refs import (
    CAPTION_MAX_LENGTH,
    attachment_references,
    normalize_caption,
)
from humancompiler_api.note_text import (
    NOTE_TEXT_HEAD_LENGTH,
    note_excerpt,
    note_plain_text,
)
from humancompiler_api.openai_models import DEFAULT_OPENAI_MODEL

GOAL_DUE_DATE_DESCRIPTION = (
    "Goal deadline in ISO 8601 format. Date-only values are interpreted as "
    "00:00 JST; datetime values must include a timezone offset."
)
COMMITMENT_DESCRIPTION = (
    "required (counts toward the project's projected completion), optional "
    "(nice to have, planned after the required work) or stretch (planned last). "
    "A task is at most as firm as its goal. Cannot be null."
)
GOAL_DUE_DATE_ONLY_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Plain text a task can be created with; it becomes the task's note.
TASK_NOTE_TEXT_MAX_LENGTH = 20000
# The largest value tasks.estimate_hours (NUMERIC(5,2)) holds.
MAX_ESTIMATE_HOURS = Decimal("999.99")


def prepare_due_date(value: Any) -> Any:
    """Convert an unambiguous calendar date into the start of that day in JST."""
    if isinstance(value, str) and GOAL_DUE_DATE_ONLY_PATTERN.fullmatch(value):
        return f"{value}T00:00:00+09:00"
    return value


def require_due_date_timezone(value: datetime | None) -> datetime | None:
    """Reject ambiguous due-date datetimes that do not include an offset."""
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError("due_date datetime must include a timezone offset")
    return value


class TaskStatus(StrEnum):
    """Task status enum"""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ProjectStatus(StrEnum):
    """Project status enum"""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class GoalStatus(StrEnum):
    """Goal status enum"""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Commitment(StrEnum):
    """How firmly a goal or task belongs to the project's plan.

    Only required work counts toward the projected completion on the timeline;
    optional work comes after it and stretch work comes last. A task inside an
    optional or stretch goal is at most as firm as its goal.
    """

    REQUIRED = "required"
    OPTIONAL = "optional"
    STRETCH = "stretch"


class WorkType(StrEnum):
    """Work type classification for tasks"""

    LIGHT_WORK = "light_work"
    STUDY = "study"
    FOCUSED_WORK = "focused_work"


class SlotKind(StrEnum):
    """Time slot kind for scheduling."""

    LIGHT_WORK = "light_work"
    STUDY = "study"
    FOCUSED_WORK = "focused_work"
    MEETING = "meeting"


class SortBy(StrEnum):
    """Sort field options for list endpoints"""

    STATUS = "status"
    TITLE = "title"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    PRIORITY = "priority"


class SortOrder(StrEnum):
    """Sort order options"""

    ASC = "asc"
    DESC = "desc"


class TaskWorkspaceSortBy(StrEnum):
    """Sort field options for the cross-project task workspace."""

    DUE_DATE = "due_date"
    PRIORITY = "priority"
    STATUS = "status"
    TITLE = "title"
    UPDATED_AT = "updated_at"
    LAST_WORKED_AT = "last_worked_at"


class TaskWorkspacePlanFilter(StrEnum):
    """Plan-membership filters for the cross-project task workspace."""

    TODAY = "today"
    UNPLANNED = "unplanned"


class CheckoutType(StrEnum):
    """Checkout type for work sessions"""

    MANUAL = "manual"
    SCHEDULED = "scheduled"
    OVERDUE = "overdue"
    INTERRUPTED = "interrupted"


class SessionDecision(StrEnum):
    """Decision made at session checkout"""

    CONTINUE = "continue"
    SWITCH = "switch"
    BREAK = "break"
    COMPLETE = "complete"


class SwitchDisposition(StrEnum):
    """How the current task is left when atomically switching tasks."""

    COMPLETE = "complete"
    PAUSE = "pause"
    DEFER = "defer"


class ContinueReason(StrEnum):
    """Reason for continuing a session"""

    GOOD_STOPPING_POINT = "good_stopping_point"
    WAITING_FOR_BLOCKER = "waiting_for_blocker"
    NEED_RESEARCH = "need_research"
    IN_FLOW_STATE = "in_flow_state"
    UNEXPECTED_COMPLEXITY = "unexpected_complexity"
    TIME_CONSTRAINT = "time_constraint"
    OTHER = "other"


class NotificationLevel(StrEnum):
    """Notification urgency level for checkout reminders"""

    LIGHT = "light"  # 5 min before: gentle reminder
    STRONG = "strong"  # At checkout time: urgent
    OVERDUE = "overdue"  # Past due: critical


class DeviceType(StrEnum):
    """Device type for push subscriptions"""

    DESKTOP = "desktop"
    MOBILE = "mobile"
    TABLET = "tablet"


class RescheduleSuggestionStatus(StrEnum):
    """Status of a reschedule suggestion"""

    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"


class RescheduleTriggerType(StrEnum):
    """Trigger type for reschedule suggestion"""

    CHECKOUT = "checkout"
    MANUAL_CHECKOUT = "manual_checkout"
    OVERDUE_RECOVERY = "overdue_recovery"


class TriageRunSource(StrEnum):
    """Source that created a triage run"""

    MANUAL = "manual"
    SCHEDULED = "scheduled"


class TriageRunStatus(StrEnum):
    """Lifecycle status for a triage run"""

    READY = "ready"
    APPLIED = "applied"
    PARTIALLY_APPLIED = "partially_applied"


class TriageRecommendation(StrEnum):
    """Available triage actions for a task"""

    KEEP = "keep"
    CANCEL = "cancel"


class TriageTaskType(StrEnum):
    """Task source types supported by triage"""

    TASK = "task"
    QUICK_TASK = "quick_task"


# Model-specific allowed sort fields for validation
ALLOWED_SORT_FIELDS = {
    "Project": {"status", "title", "created_at", "updated_at"},
    "Goal": {"status", "title", "created_at", "updated_at"},
    "Task": {"status", "title", "created_at", "updated_at", "priority"},
    "Log": {"created_at", "updated_at"},
    "QuickTask": {
        "status",
        "title",
        "created_at",
        "updated_at",
        "priority",
        "due_date",
    },
}

# Status priority configurations for consistent sorting.
# Ascending order puts active work first: in progress, then not started,
# then paused projects, then closed items.
STATUS_PRIORITY = {
    "default": {"in_progress": 1, "pending": 2, "completed": 3, "cancelled": 4},
    "project": {
        "in_progress": 1,
        "pending": 2,
        "paused": 3,
        "completed": 4,
        "cancelled": 5,
    },
    "goal": {"in_progress": 1, "pending": 2, "completed": 3, "cancelled": 4},
    "task": {"in_progress": 1, "pending": 2, "completed": 3, "cancelled": 4},
}


# Database Models (SQLModel)
class UserBase(SQLModel):
    """Base user model"""

    email: str = SQLField(unique=True, index=True)


class User(UserBase, table=True):  # type: ignore[call-arg]
    """User database model"""

    __tablename__ = "users"

    id: UUID | None = SQLField(default=None, primary_key=True)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    projects: list["Project"] = Relationship(back_populates="owner")
    schedules: list["Schedule"] = Relationship(back_populates="user")
    daily_plan_documents: list["DailyPlanDocument"] = Relationship(
        back_populates="user"
    )
    settings: "UserSettings" = Relationship(back_populates="user")
    work_sessions: list["WorkSession"] = Relationship(back_populates="user")
    push_subscriptions: list["PushSubscription"] = Relationship(back_populates="user")
    quick_tasks: list["QuickTask"] = Relationship(back_populates="owner")


class ProjectBase(SQLModel):
    """Base project model"""

    title: str = SQLField(min_length=1, max_length=200)
    description: str | None = SQLField(default=None, max_length=1000)
    status: ProjectStatus = SQLField(
        default=ProjectStatus.PENDING,
        sa_column=Column(
            SQLEnum(ProjectStatus, values_callable=lambda x: [e.value for e in x])
        ),
    )


class Project(ProjectBase, table=True):  # type: ignore[call-arg]
    """Project database model"""

    __tablename__ = "projects"

    id: UUID | None = SQLField(default=None, primary_key=True)
    owner_id: UUID = SQLField(foreign_key="users.id")
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    owner: User = Relationship(back_populates="projects")
    goals: list["Goal"] = Relationship(
        back_populates="project",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


def commitment_column() -> Any:
    """A NOT NULL VARCHAR(20) column with the default migration 050 gives it."""
    return Column(
        SQLEnum(
            Commitment,
            values_callable=lambda x: [e.value for e in x],
            native_enum=False,
            length=20,
        ),
        nullable=False,
        server_default=Commitment.REQUIRED.value,
    )


class GoalBase(SQLModel):
    """Base goal model"""

    title: str = SQLField(min_length=1, max_length=200)
    description: str | None = SQLField(default=None, max_length=1000)
    due_date: datetime | None = SQLField(
        default=None, description=GOAL_DUE_DATE_DESCRIPTION
    )
    status: GoalStatus = SQLField(
        default=GoalStatus.PENDING,
        sa_column=Column(
            SQLEnum(GoalStatus, values_callable=lambda x: [e.value for e in x])
        ),
    )
    commitment: Commitment = SQLField(
        default=Commitment.REQUIRED,
        sa_column=commitment_column(),
        description=COMMITMENT_DESCRIPTION,
    )


class Goal(GoalBase, table=True):  # type: ignore[call-arg]
    """Goal database model"""

    __tablename__ = "goals"

    id: UUID | None = SQLField(default=None, primary_key=True)
    project_id: UUID = SQLField(foreign_key="projects.id", ondelete="CASCADE")
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    # Sum of the goal's task estimates, mapped below once Task is defined.
    estimate_hours: ClassVar[Decimal]

    # Relationships
    project: Project = Relationship(back_populates="goals")
    tasks: list["Task"] = Relationship(
        back_populates="goal",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    dependencies: list["GoalDependency"] = Relationship(
        back_populates="goal",
        sa_relationship_kwargs={
            "foreign_keys": "GoalDependency.goal_id",
            "cascade": "all, delete-orphan",
        },
    )
    dependent_goals: list["GoalDependency"] = Relationship(
        back_populates="depends_on_goal",
        sa_relationship_kwargs={
            "foreign_keys": "GoalDependency.depends_on_goal_id",
            "cascade": "all, delete-orphan",
        },
    )


class TaskBase(SQLModel):
    """Base task model.

    A task has no description or memo of its own: its note (``ContextNote``) is
    its body. The ``tasks.description`` and ``tasks.memo`` columns are kept,
    unused, until the migration after 044 drops them."""

    title: str = SQLField(min_length=1, max_length=200)
    estimate_hours: Decimal = SQLField(gt=0, max_digits=5, decimal_places=2)
    due_date: datetime | None = SQLField(default=None)
    status: TaskStatus = SQLField(
        default=TaskStatus.PENDING,
        sa_column=Column(
            SQLEnum(TaskStatus, values_callable=lambda x: [e.value for e in x])
        ),
    )
    work_type: WorkType = SQLField(
        default=WorkType.LIGHT_WORK,
        sa_column=Column(
            SQLEnum(WorkType, values_callable=lambda x: [e.value for e in x])
        ),
        description="Work type classification for scheduling optimization",
    )
    priority: int = SQLField(
        default=3,
        ge=1,
        le=5,
        description="Task priority level (1=highest, 5=lowest)",
    )
    commitment: Commitment = SQLField(
        default=Commitment.REQUIRED,
        sa_column=commitment_column(),
        description=COMMITMENT_DESCRIPTION,
    )


class Task(TaskBase, table=True):  # type: ignore[call-arg]
    """Task database model"""

    __tablename__ = "tasks"

    id: UUID | None = SQLField(default=None, primary_key=True)
    goal_id: UUID = SQLField(foreign_key="goals.id", ondelete="CASCADE")
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    # Opening of the note's visible text, mapped below once ContextNote is
    # defined. Read when the task is loaded, and a note write also advances
    # updated_at in the database, so reload the task after its note changes in
    # the same session.
    note_text_head: ClassVar[str | None]

    @property
    def note_excerpt(self) -> str | None:
        """The opening of the task's note as one line; None without note text."""
        return note_excerpt(self.note_text_head)

    # Relationships
    goal: Goal = Relationship(back_populates="tasks")
    logs: list["Log"] = Relationship(
        back_populates="task",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    dependencies: list["TaskDependency"] = Relationship(
        back_populates="task",
        sa_relationship_kwargs={
            "foreign_keys": "TaskDependency.task_id",
            "cascade": "all, delete-orphan",
        },
    )
    dependent_tasks: list["TaskDependency"] = Relationship(
        back_populates="depends_on_task",
        sa_relationship_kwargs={
            "foreign_keys": "TaskDependency.depends_on_task_id",
            "cascade": "all, delete-orphan",
        },
    )
    work_sessions: list["WorkSession"] = Relationship(
        back_populates="task",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


# A goal's estimate is the sum of its task estimates, cancelled tasks excluded.
# It is computed whenever a goal is loaded, so it is never stored or edited.
Goal.estimate_hours = column_property(  # type: ignore[assignment]
    select(func.coalesce(func.sum(Task.estimate_hours), 0))
    .where(
        Task.goal_id == Goal.id,  # type: ignore[arg-type]
        Task.status != TaskStatus.CANCELLED,
    )
    .correlate_except(Task)
    .scalar_subquery()
)


class QuickTaskBase(SQLModel):
    """Base quick task model for unclassified tasks not belonging to any project"""

    title: str = SQLField(min_length=1, max_length=200)
    description: str | None = SQLField(default=None, max_length=1000)
    estimate_hours: Decimal = SQLField(
        default=Decimal("0.5"), gt=0, max_digits=5, decimal_places=2
    )
    due_date: datetime | None = SQLField(default=None)
    status: TaskStatus = SQLField(
        default=TaskStatus.PENDING,
        sa_column=Column(
            SQLEnum(TaskStatus, values_callable=lambda x: [e.value for e in x])
        ),
    )
    work_type: WorkType = SQLField(
        default=WorkType.LIGHT_WORK,
        sa_column=Column(
            SQLEnum(WorkType, values_callable=lambda x: [e.value for e in x])
        ),
        description="Work type classification for scheduling optimization",
    )
    priority: int = SQLField(
        default=3,
        ge=1,
        le=5,
        description="Task priority level (1=highest, 5=lowest)",
    )


class QuickTask(QuickTaskBase, table=True):  # type: ignore[call-arg]
    """Quick task database model for unclassified tasks"""

    __tablename__ = "quick_tasks"

    id: UUID | None = SQLField(default=None, primary_key=True)
    owner_id: UUID = SQLField(foreign_key="users.id", index=True)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    owner: "User" = Relationship(back_populates="quick_tasks")


class GoalDependencyBase(SQLModel):
    """Base goal dependency model"""

    pass


class GoalDependency(GoalDependencyBase, table=True):  # type: ignore[call-arg]
    """Goal dependency database model"""

    __tablename__ = "goal_dependencies"
    __table_args__ = {"extend_existing": True}

    id: UUID | None = SQLField(
        default=None,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    goal_id: UUID = SQLField(foreign_key="goals.id", ondelete="CASCADE")
    depends_on_goal_id: UUID = SQLField(foreign_key="goals.id", ondelete="CASCADE")
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    goal: "Goal" = Relationship(
        back_populates="dependencies",
        sa_relationship_kwargs={"foreign_keys": "[GoalDependency.goal_id]"},
    )
    depends_on_goal: "Goal" = Relationship(
        back_populates="dependent_goals",
        sa_relationship_kwargs={"foreign_keys": "[GoalDependency.depends_on_goal_id]"},
    )


class TaskDependencyBase(SQLModel):
    """Base task dependency model"""

    pass


class TaskDependency(TaskDependencyBase, table=True):  # type: ignore[call-arg]
    """Task dependency database model"""

    __tablename__ = "task_dependencies"
    __table_args__ = {"extend_existing": True}

    id: UUID | None = SQLField(
        default=None,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    task_id: UUID = SQLField(foreign_key="tasks.id", ondelete="CASCADE")
    depends_on_task_id: UUID = SQLField(foreign_key="tasks.id", ondelete="CASCADE")
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    task: Task = Relationship(
        back_populates="dependencies",
        sa_relationship_kwargs={"foreign_keys": "[TaskDependency.task_id]"},
    )
    depends_on_task: Task = Relationship(
        back_populates="dependent_tasks",
        sa_relationship_kwargs={"foreign_keys": "[TaskDependency.depends_on_task_id]"},
    )


class ScheduleBase(SQLModel):
    """Base schedule model"""

    # Calendar keys use naive midnight, independent of SQLModel's UTC datetime default.
    date: datetime = SQLField(
        sa_column=Column(DateTime(timezone=False), nullable=False)
    )
    plan_json: dict[str, Any] = SQLField(sa_column=Column(JSON), default_factory=dict)


class Schedule(ScheduleBase, table=True):  # type: ignore[call-arg]
    """Schedule database model for daily schedules"""

    __tablename__ = "schedules"

    id: UUID | None = SQLField(default=None, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id")
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    user: User = Relationship(back_populates="schedules")


class DailyPlanDocument(SQLModel, table=True):  # type: ignore[call-arg]
    """Versioned source document for one user's daily plan note."""

    __tablename__ = "daily_plan_documents"
    __table_args__ = (
        UniqueConstraint("user_id", "date", name="uq_daily_plan_documents_user_date"),
    )

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id")
    date: Date
    revision: int = SQLField(default=1, ge=1)
    document_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        default_factory=dict,
    )
    search_text: str = SQLField(
        default="", sa_column=Column(Text, nullable=False, server_default="")
    )
    created_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))

    user: User = Relationship(back_populates="daily_plan_documents")


class WeeklyNote(SQLModel, table=True):  # type: ignore[call-arg]
    """One user's free-form note for one week: seven days from ``week_start``.

    ``week_start`` is on the weekday the user's ``week_start_day`` was when
    the note was created. ``content`` is the HTML the web editor saves; an empty
    note is stored as ``""``.
    """

    __tablename__ = "weekly_notes"
    __table_args__ = (
        UniqueConstraint("user_id", "week_start", name="uq_weekly_notes_user_week"),
    )

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE")
    week_start: Date
    content: str = SQLField(
        default="", sa_column=Column(Text, nullable=False, server_default="")
    )
    content_type: str = SQLField(default="html", max_length=20)
    created_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))


class LogBase(SQLModel):
    """Base log model"""

    actual_minutes: int = SQLField(gt=0)
    comment: str | None = SQLField(default=None, max_length=500)


class Log(LogBase, table=True):  # type: ignore[call-arg]
    """Log database model"""

    __tablename__ = "logs"

    id: UUID | None = SQLField(default=None, primary_key=True)
    task_id: UUID = SQLField(foreign_key="tasks.id", ondelete="CASCADE")
    # The Runner session this time was measured in; NULL for a time entered by
    # hand, in the daily note or by an agent. A session has at most one log.
    work_session_id: UUID | None = SQLField(
        default=None,
        foreign_key="work_sessions.id",
        ondelete="SET NULL",
        unique=True,
    )
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    task: Task = Relationship(back_populates="logs")


class WorkSessionBase(SQLModel):
    """Base work session model"""

    planned_checkout_at: datetime
    planned_outcome: str | None = SQLField(default=None, max_length=500)


class WorkSession(WorkSessionBase, table=True):  # type: ignore[call-arg]
    """Work session database model for Runner/Focus mode"""

    __tablename__ = "work_sessions"

    id: UUID | None = SQLField(default=None, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    task_id: UUID = SQLField(foreign_key="tasks.id", ondelete="CASCADE", index=True)

    # Timing
    started_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))
    ended_at: datetime | None = SQLField(default=None)

    # Pause/Resume fields
    paused_at: datetime | None = SQLField(
        default=None,
        description="Timestamp when the session was paused. NULL means active or ended.",
    )
    total_paused_seconds: int = SQLField(
        default=0,
        description="Total accumulated pause time in seconds across all pause/resume cycles.",
    )

    # Session outcome
    checkout_type: CheckoutType | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(CheckoutType, values_callable=lambda x: [e.value for e in x])
        ),
    )
    decision: SessionDecision | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(SessionDecision, values_callable=lambda x: [e.value for e in x])
        ),
    )
    continue_reason: ContinueReason | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(ContinueReason, values_callable=lambda x: [e.value for e in x])
        ),
    )
    switch_disposition: SwitchDisposition | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(SwitchDisposition, values_callable=lambda x: [e.value for e in x])
        ),
    )
    interruption_note: str | None = SQLField(default=None, max_length=2000)

    # KPT reflection
    kpt_keep: str | None = SQLField(default=None, max_length=500)
    kpt_problem: str | None = SQLField(default=None, max_length=500)
    kpt_try: str | None = SQLField(default=None, max_length=500)

    # Additional metadata
    remaining_estimate_hours: Decimal | None = SQLField(
        default=None, ge=0, max_digits=5, decimal_places=2
    )

    # Snooze tracking (Issue #228)
    snooze_count: int = SQLField(default=0)
    last_snooze_at: datetime | None = SQLField(default=None)

    # Notification state tracking (Issue #228)
    notification_5min_sent: bool = SQLField(default=False)
    notification_checkout_sent: bool = SQLField(default=False)
    notification_overdue_sent: bool = SQLField(default=False)

    # Unresponsive session tracking (Issue #228)
    marked_unresponsive_at: datetime | None = SQLField(default=None)

    # Manual execution flag (for tasks not in today's schedule)
    is_manual_execution: bool = SQLField(default=False)

    # Timestamps
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    user: "User" = Relationship(back_populates="work_sessions")
    task: "Task" = Relationship(back_populates="work_sessions")


class PushSubscriptionBase(SQLModel):
    """Base push subscription model for Web Push notifications"""

    endpoint: str = SQLField(max_length=2000)
    p256dh_key: str = SQLField(max_length=500)
    auth_key: str = SQLField(max_length=500)
    user_agent: str | None = SQLField(default=None, max_length=500)
    device_type: DeviceType | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(DeviceType, values_callable=lambda x: [e.value for e in x])
        ),
    )


class PushSubscription(PushSubscriptionBase, table=True):  # type: ignore[call-arg]
    """Push subscription database model for storing Web Push API subscriptions"""

    __tablename__ = "push_subscriptions"

    id: UUID | None = SQLField(default=None, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True)

    # Status tracking
    is_active: bool = SQLField(default=True)
    last_successful_push: datetime | None = SQLField(default=None)
    failure_count: int = SQLField(default=0)

    # Timestamps
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    user: "User" = Relationship(back_populates="push_subscriptions")


class UserSettingsBase(SQLModel):
    """Base user settings model"""

    openai_api_key_encrypted: str | None = SQLField(default=None, max_length=500)
    openai_model: str = SQLField(default=DEFAULT_OPENAI_MODEL, max_length=50)
    ai_features_enabled: bool = SQLField(default=False)

    # Email notification settings (Issue #261)
    email_notifications_enabled: bool = SQLField(
        default=False,
        description="Enable email notifications for task deadlines",
    )
    email_deadline_reminder_hours: int = SQLField(
        default=24,
        description="Hours before deadline to send reminder email (e.g., 24, 48, 72)",
    )
    # Unused since overdue alert emails were removed. The column is kept until
    # a later migration drops it: the previous release still reads it during
    # deploy.
    email_overdue_alerts_enabled: bool = SQLField(
        default=True,
        description="Send alerts when tasks become overdue",
    )
    email_daily_digest_enabled: bool = SQLField(
        default=False,
        description="Send daily digest of upcoming task deadlines",
    )
    email_daily_digest_hour: int = SQLField(
        default=9,
        description="Hour of day (0-23) to send daily digest (in user's timezone)",
    )
    # Weekday new weekly notes' weeks start on: "sunday" ... "saturday".
    week_start_day: str = SQLField(default="sunday", max_length=10)


class UserSettings(UserSettingsBase, table=True):  # type: ignore[call-arg]
    """User settings database model"""

    __tablename__ = "user_settings"

    id: UUID | None = SQLField(
        default=None,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    user_id: UUID = SQLField(foreign_key="users.id", unique=True)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    # Relationships
    user: User = Relationship(back_populates="settings")


class AgentScope(StrEnum):
    """Permission granted to an agent token. Fixed when the token is created."""

    PROJECTS_READ = "projects:read"
    GOALS_READ = "goals:read"
    TASKS_READ = "tasks:read"
    QUICK_TASKS_READ = "quick_tasks:read"
    LOGS_READ = "logs:read"
    WORK_SESSIONS_READ = "work_sessions:read"
    NOTES_READ = "notes:read"
    DAILY_PLANS_READ = "daily_plans:read"
    WEEKLY_NOTES_READ = "weekly_notes:read"
    CONTEXT_READ = "context:read"
    ATTACHMENTS_READ = "attachments:read"
    PROPOSALS_READ = "proposals:read"
    QUICK_TASKS_WRITE = "quick_tasks:write"
    PROPOSALS_WRITE = "proposals:write"
    GOALS_WRITE = "goals:write"
    TASKS_WRITE = "tasks:write"
    NOTES_WRITE = "notes:write"
    LOGS_WRITE = "logs:write"
    ATTACHMENTS_WRITE = "attachments:write"
    WRITES_UNCONFIRMED = "writes:unconfirmed"
    RUNS_EXECUTE = "runs:execute"


# User-facing (Japanese) descriptions shown in the token settings UI.
AGENT_SCOPE_DESCRIPTIONS: dict[AgentScope, str] = {
    AgentScope.PROJECTS_READ: "Project の取得",
    AgentScope.GOALS_READ: "Goal の取得",
    AgentScope.TASKS_READ: "Task の取得",
    AgentScope.QUICK_TASKS_READ: "QuickTask の取得",
    AgentScope.LOGS_READ: "作業ログ（Log）の取得",
    AgentScope.WORK_SESSIONS_READ: "WorkSession の取得",
    AgentScope.NOTES_READ: "ContextNote の取得",
    AgentScope.DAILY_PLANS_READ: "DailyPlanDocument の取得",
    AgentScope.WEEKLY_NOTES_READ: "週次ノート（WeeklyNote）の取得",
    AgentScope.CONTEXT_READ: (
        "context export（Markdown）の取得。ノート、タスク、作業履歴、日次ノートを"
        "まとめて読むため、実質的に広い読み取り権限になる"
    ),
    AgentScope.ATTACHMENTS_READ: (
        "ノートに添付した画像の取得（メタデータと、期限つきのダウンロードURL）"
    ),
    AgentScope.PROPOSALS_READ: "提案の一覧・取得（そのユーザーのすべての提案）",
    AgentScope.QUICK_TASKS_WRITE: "POST /api/hooks/quick-tasks（既存 hook の互換）",
    AgentScope.PROPOSALS_WRITE: "提案の送信（POST /api/agent/v1/proposals）",
    AgentScope.GOALS_WRITE: "Goal の作成・更新",
    AgentScope.TASKS_WRITE: "Task の作成・更新と依存関係の追加・削除",
    AgentScope.NOTES_WRITE: "Project / Goal / Task のノートへの追記と書き換え",
    AgentScope.LOGS_WRITE: "作業ログ（Log：作業時間と作業内容）の記録",
    AgentScope.ATTACHMENTS_WRITE: (
        "Project / Goal / Task のノートへの画像の添付（縮小したプレビューを保存）"
    ),
    AgentScope.WRITES_UNCONFIRMED: (
        "中止・書き換え・移動・依存関係の削除を、承認なしで実行する（強い権限）"
    ),
    AgentScope.RUNS_EXECUTE: (
        "依頼された実行（Agent Run）の受け取りと報告。PC で動かすワーカー専用"
    ),
}

# Scopes the UI flags with a warning badge.
AGENT_BROAD_SCOPES: frozenset[AgentScope] = frozenset(
    {AgentScope.CONTEXT_READ, AgentScope.WRITES_UNCONFIRMED}
)


class AgentTokenPresetInfo(BaseModel):
    """A named set of scopes offered when creating an agent token."""

    key: str
    label: str
    description: str
    scopes: list[str]


# The web UI builds its presets from this list, so adding a preset here shows up
# on screen without a web change. The response order is the definition order.
_WORKING_AGENT_SCOPES: list[str] = [
    *(scope.value for scope in AgentScope if scope.value.endswith(":read")),
    AgentScope.GOALS_WRITE.value,
    AgentScope.TASKS_WRITE.value,
    AgentScope.NOTES_WRITE.value,
    AgentScope.LOGS_WRITE.value,
    AgentScope.ATTACHMENTS_WRITE.value,
    AgentScope.PROPOSALS_WRITE.value,
]

AGENT_TOKEN_PRESETS: tuple[AgentTokenPresetInfo, ...] = (
    AgentTokenPresetInfo(
        key="quick_task_hook",
        label="Quick task hook",
        description="外部の hook から Quick Task を登録する（POST /api/hooks/quick-tasks）",
        scopes=[AgentScope.QUICK_TASKS_WRITE.value],
    ),
    AgentTokenPresetInfo(
        key="read_only",
        label="読み取り専用エージェント",
        description=(
            "Agent API の読み取りをすべて許可する。context:read（広い読み取り権限）を含む"
        ),
        scopes=[scope.value for scope in AgentScope if scope.value.endswith(":read")],
    ),
    AgentTokenPresetInfo(
        key="proposing_agent",
        label="提案するエージェント",
        description=(
            "Agent API の読み取りすべてと、提案の送信を許可する。"
            "context:read（広い読み取り権限）を含む"
        ),
        scopes=[
            *(scope.value for scope in AgentScope if scope.value.endswith(":read")),
            AgentScope.PROPOSALS_WRITE.value,
        ],
    ),
    AgentTokenPresetInfo(
        key="working_agent_confirmed",
        label="作業するエージェント（確認あり）",
        description=(
            "Agent API の読み取りすべてと、Goal・Task・ノート・作業ログの書き込み、"
            "画像の添付、提案の送信を許可する。"
            "中止・書き換え・移動などの消える操作は、承認が必要"
            "（承認の仕組みは今後の更新で追加。それまでは拒否される）"
        ),
        scopes=list(_WORKING_AGENT_SCOPES),
    ),
    AgentTokenPresetInfo(
        key="working_agent_unconfirmed",
        label="作業するエージェント（確認なし）",
        description=(
            "上と同じ権限に加えて、消える操作（中止・書き換え・移動・依存関係の削除）を"
            "承認なしで実行する（強い権限）"
        ),
        scopes=[*_WORKING_AGENT_SCOPES, AgentScope.WRITES_UNCONFIRMED.value],
    ),
    AgentTokenPresetInfo(
        key="worker",
        label="ワーカー",
        description=(
            "PC で動かすワーカーが、依頼された実行を受け取り、結果を報告する。"
            "ノートや Task は読めない（必要な内容は依頼に含まれる）"
        ),
        scopes=[AgentScope.RUNS_EXECUTE.value],
    ),
)


class ProposalKind(StrEnum):
    """What an agent proposal asks the user to do."""

    GOAL = "goal"
    TASK = "task"
    QUICK_TASK = "quick_task"
    NOTE_APPEND = "note_append"
    CONTRADICTION = "contradiction"
    DECISION_REQUEST = "decision_request"
    EXPERIMENT = "experiment"


class ProposalStatus(StrEnum):
    """Where a proposal is in the inbox."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    EDITED = "edited"
    REJECTED = "rejected"


class ProposalRejectCategory(StrEnum):
    """Why the user rejected a proposal."""

    DUPLICATE = "duplicate"
    WRONG = "wrong"
    NOT_VALUABLE = "not_valuable"
    NOT_NOW = "not_now"
    OTHER = "other"


class ProposalResultType(StrEnum):
    """What entity an accepted proposal created."""

    GOAL = "goal"
    TASK = "task"
    QUICK_TASK = "quick_task"
    CONTEXT_NOTE = "context_note"


class AgentToken(SQLModel, table=True):  # type: ignore[call-arg]
    """User-scoped, hashed token for agents, limited by scopes."""

    __tablename__ = "agent_tokens"

    id: UUID | None = SQLField(
        default=None,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    name: str = SQLField(min_length=1, max_length=100)
    description: str | None = SQLField(default=None, max_length=500)
    scopes: list[str] = SQLField(
        sa_column=Column(ARRAY(Text()).with_variant(JSON(), "sqlite"), nullable=False)
    )
    token_hash: str = SQLField(max_length=64, unique=True, index=True)
    token_prefix: str = SQLField(max_length=32)
    last_used_at: datetime | None = SQLField(default=None)
    revoked_at: datetime | None = SQLField(default=None)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))


class AgentProposal(SQLModel, table=True):  # type: ignore[call-arg]
    """A change an agent proposes. The user accepts, edits or rejects it.

    ``payload`` is what the agent sent and is never modified; ``final_payload``
    is set on every accept (the user's edited payload if they edited it, else
    the original) and stays NULL until then. The enum-like columns are plain
    TEXT holding the ``.value`` of the matching ``Proposal*`` enum."""

    __tablename__ = "agent_proposals"

    id: UUID | None = SQLField(
        default=None,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    token_id: UUID | None = SQLField(
        default=None, foreign_key="agent_tokens.id", ondelete="SET NULL"
    )
    agent_name: str = SQLField(max_length=100)
    kind: str = SQLField(sa_column=Column("kind", Text(), nullable=False))
    title: str = SQLField(min_length=1, max_length=200)
    rationale: str = SQLField(
        default="", sa_column=Column("rationale", Text(), nullable=False)
    )
    payload: dict[str, Any] = SQLField(
        sa_column=Column(JSON().with_variant(JSONB(), "postgresql"), nullable=False)
    )
    final_payload: dict[str, Any] | None = SQLField(
        default=None,
        # none_as_null: None must be SQL NULL, not the JSON value null.
        sa_column=Column(
            JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
    )
    sources: list[dict[str, Any]] = SQLField(
        default_factory=list,
        sa_column=Column(JSON().with_variant(JSONB(), "postgresql"), nullable=False),
    )
    idempotency_key: str = SQLField(min_length=1, max_length=200)
    project_id: UUID | None = SQLField(default=None)
    status: str = SQLField(
        default=ProposalStatus.PENDING.value,
        sa_column=Column("status", Text(), nullable=False),
    )
    reject_category: str | None = SQLField(
        default=None, sa_column=Column("reject_category", Text(), nullable=True)
    )
    decision_note: str | None = SQLField(
        default=None, sa_column=Column("decision_note", Text(), nullable=True)
    )
    decision_option: int | None = SQLField(default=None)
    result_type: str | None = SQLField(
        default=None, sa_column=Column("result_type", Text(), nullable=True)
    )
    result_id: UUID | None = SQLField(default=None)
    decided_at: datetime | None = SQLField(
        default=None, sa_column=Column("decided_at", DateTime(timezone=True))
    )
    created_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("created_at", DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("updated_at", DateTime(timezone=True), nullable=False),
    )


class AgentRunStatus(StrEnum):
    """Where an agent run is (``docs/design/agent-runs.md``)."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_JOB = "waiting_job"
    NEEDS_INPUT = "needs_input"
    REVIEW = "review"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    DONE = "done"
    CANCELLED = "cancelled"


class AgentRunRelation(StrEnum):
    """How a run repeats its parent: the same conditions, or changed ones."""

    REPLICATION = "replication"
    VARIATION = "variation"


class AgentRunTurnKind(StrEnum):
    """What the user did to start a turn."""

    INITIAL = "initial"
    FEEDBACK = "feedback"
    ANSWER = "answer"
    RESUME = "resume"


class AgentRunOutcome(StrEnum):
    """How a turn ended."""

    RESULT = "result"
    QUESTION = "question"
    JOB_APPROVAL = "job_approval"
    ERROR = "error"
    INTERRUPTED = "interrupted"
    CANCELLED = "cancelled"


def _json_column(*, nullable: bool = False) -> Column[Any]:
    """A JSONB column (JSON on SQLite). None is SQL NULL, not the JSON null."""
    return Column(
        JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"),
        nullable=nullable,
    )


class AgentWorker(SQLModel, table=True):  # type: ignore[call-arg]
    """A program on one of the user's PCs that runs agent runs.

    It is known by its name: a new token registering the same name takes the
    row over once the old token is revoked. ``workspaces`` is what the worker
    reported (see ``agent_run_models.WorkerWorkspace``)."""

    __tablename__ = "agent_workers"
    __table_args__ = (
        UniqueConstraint("token_id", name="uq_agent_workers_token"),
        UniqueConstraint("user_id", "name", name="uq_agent_workers_user_name"),
    )

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE")
    token_id: UUID | None = SQLField(
        default=None, foreign_key="agent_tokens.id", ondelete="SET NULL"
    )
    name: str = SQLField(min_length=1, max_length=100)
    version: str = SQLField(max_length=50)
    workspaces: list[dict[str, Any]] = SQLField(
        default_factory=list, sa_column=_json_column()
    )
    notice: str | None = SQLField(default=None, max_length=500)
    last_seen_at: datetime | None = SQLField(
        default=None, sa_column=Column("last_seen_at", DateTime(timezone=True))
    )
    created_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("created_at", DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("updated_at", DateTime(timezone=True), nullable=False),
    )


class AgentRun(SQLModel, table=True):  # type: ignore[call-arg]
    """Work the user asked an agent to do on a worker.

    Only ``agent_run_service`` changes ``status``, with the row locked. The
    enum-like columns are plain TEXT holding the ``.value`` of the matching
    ``AgentRun*`` enum. ``spec`` is never changed after creation."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_agent_runs_user_idempotency"
        ),
    )

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE")
    worker_id: UUID = SQLField(foreign_key="agent_workers.id")
    workspace: str = SQLField(max_length=100)
    repo: str = SQLField(max_length=200)
    task_id: UUID | None = SQLField(
        default=None, foreign_key="tasks.id", ondelete="SET NULL", index=True
    )
    project_id: UUID | None = SQLField(default=None)
    proposal_id: UUID | None = SQLField(
        default=None, foreign_key="agent_proposals.id", ondelete="SET NULL"
    )
    parent_run_id: UUID | None = SQLField(
        default=None, foreign_key="agent_runs.id", ondelete="SET NULL", index=True
    )
    relation: str | None = SQLField(
        default=None, sa_column=Column("relation", Text(), nullable=True)
    )
    parent_result_shared: bool | None = SQLField(default=None)
    title: str = SQLField(min_length=1, max_length=200)
    spec: dict[str, Any] = SQLField(sa_column=_json_column())
    status: str = SQLField(
        default=AgentRunStatus.QUEUED.value,
        sa_column=Column("status", Text(), nullable=False),
    )
    idempotency_key: str | None = SQLField(default=None, max_length=200)
    max_cost_usd: Decimal = SQLField(max_digits=8, decimal_places=2)
    base_commit: str | None = SQLField(default=None, max_length=64)
    head_commit: str | None = SQLField(default=None, max_length=64)
    branch: str | None = SQLField(default=None, max_length=200)
    session_id: str | None = SQLField(default=None, max_length=100)
    lease_id: UUID | None = SQLField(default=None)
    lease_expires_at: datetime | None = SQLField(
        default=None, sa_column=Column("lease_expires_at", DateTime(timezone=True))
    )
    cancel_requested_at: datetime | None = SQLField(
        default=None, sa_column=Column("cancel_requested_at", DateTime(timezone=True))
    )
    progress: list[dict[str, Any]] = SQLField(
        default_factory=list, sa_column=_json_column()
    )
    total_cost_usd: Decimal = SQLField(
        default=Decimal(0), max_digits=10, decimal_places=4
    )
    closed_at: datetime | None = SQLField(
        default=None, sa_column=Column("closed_at", DateTime(timezone=True))
    )
    created_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("created_at", DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("updated_at", DateTime(timezone=True), nullable=False),
    )


class AgentRunTurn(SQLModel, table=True):  # type: ignore[call-arg]
    """One exchange of a run: what the user asked and what came back.

    ``result`` is what the agent wrote and ``facts`` what the worker measured;
    they are kept apart because the first is only the agent's word."""

    __tablename__ = "agent_run_turns"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_agent_run_turns_run_seq"),
    )

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    run_id: UUID = SQLField(foreign_key="agent_runs.id", ondelete="CASCADE")
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE", index=True)
    seq: int
    kind: str = SQLField(sa_column=Column("kind", Text(), nullable=False))
    message: str = SQLField(
        default="", sa_column=Column("message", Text(), nullable=False)
    )
    answer: dict[str, Any] | None = SQLField(
        default=None, sa_column=_json_column(nullable=True)
    )
    outcome: str | None = SQLField(
        default=None, sa_column=Column("outcome", Text(), nullable=True)
    )
    question: dict[str, Any] | None = SQLField(
        default=None, sa_column=_json_column(nullable=True)
    )
    result: dict[str, Any] | None = SQLField(
        default=None, sa_column=_json_column(nullable=True)
    )
    facts: dict[str, Any] | None = SQLField(
        default=None, sa_column=_json_column(nullable=True)
    )
    error_code: str | None = SQLField(
        default=None, sa_column=Column("error_code", Text(), nullable=True)
    )
    error_message: str | None = SQLField(
        default=None, sa_column=Column("error_message", Text(), nullable=True)
    )
    cost_usd: Decimal | None = SQLField(default=None, max_digits=10, decimal_places=4)
    started_at: datetime | None = SQLField(
        default=None, sa_column=Column("started_at", DateTime(timezone=True))
    )
    finished_at: datetime | None = SQLField(
        default=None, sa_column=Column("finished_at", DateTime(timezone=True))
    )
    created_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("created_at", DateTime(timezone=True), nullable=False),
    )


class AgentChangeActor(StrEnum):
    """Who made a change recorded in ``agent_changes``."""

    AGENT = "agent"
    USER = "user"


class AgentChangeEntity(StrEnum):
    """Kind of entity a change touched."""

    GOAL = "goal"
    TASK = "task"
    CONTEXT_NOTE = "context_note"
    TASK_DEPENDENCY = "task_dependency"
    LOG = "log"


class AgentChangeAction(StrEnum):
    """What a change did to its entity."""

    CREATE = "create"
    UPDATE = "update"
    APPEND = "append"
    REPLACE = "replace"
    REVERT = "revert"


class AgentChange(SQLModel, table=True):  # type: ignore[call-arg]
    """One change made through the Agent Gateway, or a user's revert of one.

    ``before`` and ``after`` hold the entity state as JSON (``before`` is NULL
    for creates). ``entity_id``, ``project_id``, ``goal_id``, ``proposal_id``
    and ``reverts_change_id`` have no foreign key: the history outlives the
    entities. ``agent_name`` copies the token's name at write time. The
    enum-like columns are plain TEXT holding the ``.value`` of the matching
    ``AgentChange*`` enum."""

    __tablename__ = "agent_changes"

    id: UUID = SQLField(
        default_factory=uuid4,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE")
    actor: str = SQLField(sa_column=Column("actor", Text(), nullable=False))
    agent_token_id: UUID | None = SQLField(
        default=None, foreign_key="agent_tokens.id", ondelete="SET NULL"
    )
    agent_name: str | None = SQLField(default=None, max_length=100)
    proposal_id: UUID | None = SQLField(default=None)
    entity_type: str = SQLField(sa_column=Column("entity_type", Text(), nullable=False))
    entity_id: UUID
    project_id: UUID | None = SQLField(default=None)
    goal_id: UUID | None = SQLField(default=None)
    action: str = SQLField(sa_column=Column("action", Text(), nullable=False))
    before: dict[str, Any] | None = SQLField(
        default=None,
        # none_as_null: None must be SQL NULL, not the JSON value null.
        sa_column=Column(
            JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
    )
    after: dict[str, Any] = SQLField(
        sa_column=Column(JSON().with_variant(JSONB(), "postgresql"), nullable=False)
    )
    destructive: bool = SQLField(default=False)
    reverts_change_id: UUID | None = SQLField(default=None)
    reverted_at: datetime | None = SQLField(
        default=None, sa_column=Column("reverted_at", DateTime(timezone=True))
    )
    created_at: datetime = SQLField(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column("created_at", DateTime(timezone=True), nullable=False),
    )


class AgentAuditLog(SQLModel, table=True):  # type: ignore[call-arg]
    """One row per Agent Gateway request. Never holds bodies, query values or
    token secrets; ``route`` is the route template."""

    __tablename__ = "agent_audit_logs"

    id: UUID | None = SQLField(
        default=None,
        sa_column=Column(
            "id",
            SQLAlchemyUUID,
            primary_key=True,
            server_default=text("gen_random_uuid()"),
        ),
    )
    token_id: UUID | None = SQLField(
        default=None, foreign_key="agent_tokens.id", ondelete="SET NULL"
    )
    user_id: UUID | None = SQLField(
        default=None, foreign_key="users.id", ondelete="CASCADE"
    )
    token_prefix: str | None = SQLField(default=None, max_length=32)
    method: str = SQLField(max_length=10)
    route: str = SQLField(max_length=200)
    required_scope: str | None = SQLField(default=None, max_length=50)
    status_code: int
    duration_ms: int
    client_ip: str | None = SQLField(default=None, max_length=45)
    created_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))


# Email Notification Models (Issue #261)
class EmailNotificationType(StrEnum):
    """Type of email notification"""

    DEADLINE_REMINDER = "deadline_reminder"
    # Overdue alert emails were removed (the daily digest lists overdue tasks).
    # Kept only so existing log rows still load; never send with it.
    OVERDUE_ALERT = "overdue_alert"
    DAILY_DIGEST = "daily_digest"


class EmailNotificationStatus(StrEnum):
    """Status of email notification"""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class EmailNotificationLogBase(SQLModel):
    """Base email notification log model"""

    notification_type: EmailNotificationType = SQLField(
        sa_column=Column(
            SQLEnum(
                EmailNotificationType, values_callable=lambda x: [e.value for e in x]
            )
        )
    )
    status: EmailNotificationStatus = SQLField(
        default=EmailNotificationStatus.PENDING,
        sa_column=Column(
            SQLEnum(
                EmailNotificationStatus, values_callable=lambda x: [e.value for e in x]
            )
        ),
    )
    error_message: str | None = SQLField(default=None, max_length=500)


class EmailNotificationLog(EmailNotificationLogBase, table=True):  # type: ignore[call-arg]
    """Email notification log for tracking sent emails and preventing duplicates"""

    __tablename__ = "email_notification_logs"

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    task_id: UUID | None = SQLField(default=None, index=True)
    quick_task_id: UUID | None = SQLField(default=None, index=True)
    sent_at: datetime | None = SQLField(default=None)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))


# Reschedule Models (Issue #227)
class RescheduleSuggestionBase(SQLModel):
    """Base reschedule suggestion model"""

    trigger_type: RescheduleTriggerType = SQLField(
        sa_column=Column(
            SQLEnum(
                RescheduleTriggerType, values_callable=lambda x: [e.value for e in x]
            )
        )
    )
    trigger_decision: str | None = SQLField(default=None, max_length=50)
    original_schedule_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )
    proposed_schedule_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )
    diff_json: dict[str, Any] = SQLField(sa_column=Column(JSON), default_factory=dict)
    status: RescheduleSuggestionStatus = SQLField(
        default=RescheduleSuggestionStatus.PENDING,
        sa_column=Column(
            SQLEnum(
                RescheduleSuggestionStatus,
                values_callable=lambda x: [e.value for e in x],
            )
        ),
    )


class RescheduleSuggestion(RescheduleSuggestionBase, table=True):  # type: ignore[call-arg]
    """Reschedule suggestion database model for checkout-based rescheduling"""

    __tablename__ = "reschedule_suggestions"

    id: UUID | None = SQLField(default=None, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    work_session_id: UUID = SQLField(foreign_key="work_sessions.id", index=True)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    decided_at: datetime | None = SQLField(default=None)
    expires_at: datetime | None = SQLField(default=None)


class RescheduleDecisionBase(SQLModel):
    """Base reschedule decision model"""

    accepted: bool
    reason: str | None = SQLField(default=None, max_length=1000)
    context_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )


class RescheduleDecision(RescheduleDecisionBase, table=True):  # type: ignore[call-arg]
    """Reschedule decision database model for learning logs"""

    __tablename__ = "reschedule_decisions"

    id: UUID | None = SQLField(default=None, primary_key=True)
    suggestion_id: UUID = SQLField(foreign_key="reschedule_suggestions.id", index=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))


# API Request/Response Models (Pydantic)
class UserCreate(UserBase):
    """User creation request"""

    pass


class UserUpdate(BaseModel):
    """User update request"""

    email: str | None = Field(None, min_length=1)


class UserResponse(UserBase):
    """User response model"""

    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ProjectCreate(ProjectBase):
    """Project creation request"""

    pass


class ProjectUpdate(BaseModel):
    """Project update request"""

    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=1000)
    status: ProjectStatus | None = None


class ProjectResponse(ProjectBase):
    """Project response model"""

    id: UUID
    owner_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GoalCreate(GoalBase):
    """Goal creation request"""

    project_id: UUID

    @field_validator("due_date", mode="before")
    @classmethod
    def prepare_due_date(cls, value: Any) -> Any:
        return prepare_due_date(value)

    @field_validator("due_date")
    @classmethod
    def validate_due_date_timezone(cls, value: datetime | None) -> datetime | None:
        return require_due_date_timezone(value)


class GoalUpdate(BaseModel):
    """Goal update request"""

    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=1000)
    due_date: datetime | None = Field(None, description=GOAL_DUE_DATE_DESCRIPTION)
    status: GoalStatus | None = None
    commitment: Commitment | None = Field(None, description=COMMITMENT_DESCRIPTION)

    @field_validator("commitment")
    @classmethod
    def reject_null_commitment(cls, value: Commitment | None) -> Commitment:
        if value is None:
            raise ValueError("commitment cannot be null")
        return value

    @field_validator("due_date", mode="before")
    @classmethod
    def prepare_due_date(cls, value: Any) -> Any:
        return prepare_due_date(value)

    @field_validator("due_date")
    @classmethod
    def validate_due_date_timezone(cls, value: datetime | None) -> datetime | None:
        return require_due_date_timezone(value)

    @field_validator("status")
    @classmethod
    def validate_status_transition(cls, v: GoalStatus | None) -> GoalStatus | None:
        """Validate goal status transitions according to business rules"""
        if v is None:
            return v

        # Define valid status transitions
        valid_transitions = {
            GoalStatus.PENDING: [GoalStatus.IN_PROGRESS, GoalStatus.CANCELLED],
            GoalStatus.IN_PROGRESS: [GoalStatus.COMPLETED, GoalStatus.CANCELLED],
            GoalStatus.COMPLETED: [
                GoalStatus.IN_PROGRESS
            ],  # Allow reopening completed goals
            GoalStatus.CANCELLED: [
                GoalStatus.PENDING,
                GoalStatus.IN_PROGRESS,
            ],  # Allow reactivating cancelled goals
        }

        # For creation, any status is valid
        # For updates, validation happens in the service layer with current status context
        return v


class GoalResponse(GoalBase):
    """Goal response model"""

    id: UUID
    project_id: UUID
    # Sum of the goal's task estimates, cancelled tasks excluded.
    estimate_hours: Decimal = Field(ge=0)
    created_at: datetime
    updated_at: datetime
    dependencies: list["GoalDependencyResponse"] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("estimate_hours")
    def serialize_estimate_hours(self, value: Decimal) -> float:
        """Convert Decimal to float for JSON serialization"""
        return float(value)


class TaskCreate(TaskBase):
    """Task creation request.

    ``note`` is plain text that becomes the new task's note, one paragraph per
    line. ``description`` is the former field of the same purpose: it is still
    accepted and goes to the top of the note."""

    goal_id: UUID
    note: str | None = Field(default=None, max_length=TASK_NOTE_TEXT_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=1000)

    def note_text(self) -> str | None:
        """The text for the new task's note, or None when there is none."""
        parts = [
            part.strip() for part in (self.description, self.note) if part is not None
        ]
        return "\n".join(part for part in parts if part) or None

    @field_validator("due_date", mode="before")
    @classmethod
    def prepare_due_date(cls, value: Any) -> Any:
        return prepare_due_date(value)

    @field_validator("due_date")
    @classmethod
    def validate_due_date_timezone(cls, value: datetime | None) -> datetime | None:
        return require_due_date_timezone(value)


class TaskUpdate(BaseModel):
    """Task update request.

    A task's text is its note, so there is nothing to send here. Text in the
    former ``description`` or ``memo`` is rejected, not dropped: a web bundle
    loaded before the change would otherwise lose what the user typed."""

    title: str | None = Field(None, min_length=1, max_length=200)
    estimate_hours: Decimal | None = Field(None, gt=0, max_digits=5, decimal_places=2)
    due_date: datetime | None = None
    status: TaskStatus | None = None
    work_type: WorkType | None = None
    priority: int | None = Field(None, ge=1, le=5)
    commitment: Commitment | None = Field(None, description=COMMITMENT_DESCRIPTION)
    goal_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_former_text_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            for name in ("description", "memo"):
                value = data.get(name)
                if isinstance(value, str) and value.strip():
                    raise ValueError(
                        f"{name} is no longer a task field: edit the task's note"
                    )
        return data

    @field_validator("commitment")
    @classmethod
    def reject_null_commitment(cls, value: Commitment | None) -> Commitment:
        if value is None:
            raise ValueError("commitment cannot be null")
        return value

    @field_validator("due_date", mode="before")
    @classmethod
    def prepare_due_date(cls, value: Any) -> Any:
        return prepare_due_date(value)

    @field_validator("due_date")
    @classmethod
    def validate_due_date_timezone(cls, value: datetime | None) -> datetime | None:
        return require_due_date_timezone(value)


class TaskResponse(TaskBase):
    """Task response model"""

    id: UUID
    goal_id: UUID
    created_at: datetime
    updated_at: datetime
    # The opening of the task's note as one line; None without note text.
    note_excerpt: str | None = None
    dependencies: list["TaskDependencyResponse"] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("estimate_hours")
    def serialize_estimate_hours(self, value: Decimal) -> float:
        """Convert Decimal to float for JSON serialization"""
        return float(value)


class TaskWorkspaceItem(TaskResponse):
    """Task enriched with hierarchy and execution context for the workspace."""

    project_id: UUID
    project_title: str
    goal_title: str
    remaining_estimate_hours: Decimal = Field(ge=0)
    is_blocked: bool = False
    is_ready: bool = False
    blocking_task_ids: list[UUID] = Field(default_factory=list)
    last_worked_at: datetime | None = None
    planned_today: bool = False
    planned_today_unplaced: bool = False

    @field_serializer("remaining_estimate_hours")
    def serialize_remaining_estimate_hours(self, value: Decimal) -> float:
        """Convert Decimal to float for JSON serialization."""
        return float(value)


class TaskWorkspacePage(BaseModel):
    """Paginated task workspace response."""

    items: list[TaskWorkspaceItem]
    total: int
    skip: int
    limit: int


class TaskWorkspaceSummary(BaseModel):
    """Counts used by the task workspace decision filters."""

    total: int = 0
    ready: int = 0
    blocked: int = 0
    in_progress: int = 0
    overdue: int = 0


class TaskDependencyContextTask(BaseModel):
    """Task and hierarchy information shown in dependency context panels."""

    id: UUID
    title: str
    status: TaskStatus
    project_id: UUID
    project_title: str
    goal_id: UUID
    goal_title: str
    is_ready: bool = False
    is_blocked: bool = False


class TaskDependencyContext(BaseModel):
    """Both directions of a task dependency relationship."""

    prerequisites: list[TaskDependencyContextTask] = Field(default_factory=list)
    dependents: list[TaskDependencyContextTask] = Field(default_factory=list)


class TaskDependencyGraphNode(TaskDependencyContextTask):
    """A task node in the filtered dependency graph."""

    priority: int
    due_date: datetime | None = None
    is_context: bool = False


class TaskDependencyGraphEdge(BaseModel):
    """Directed dependency edge from prerequisite to dependent task."""

    id: UUID
    prerequisite_task_id: UUID
    dependent_task_id: UUID
    prerequisite_status: TaskStatus


class TaskDependencyGraphResponse(BaseModel):
    """Bounded graph payload for the task dependency map."""

    nodes: list[TaskDependencyGraphNode] = Field(default_factory=list)
    edges: list[TaskDependencyGraphEdge] = Field(default_factory=list)
    total: int = 0
    node_count: int = 0
    exceeds_limit: bool = False
    limit: int = 200


class TaskRecommendation(BaseModel):
    """A safe, read-only next-task recommendation with an explicit rationale."""

    task: TaskWorkspaceItem
    score: int
    reason: str


class TaskSummary(BaseModel):
    """Minimal task info for embedding in other responses (e.g., work session history)"""

    id: UUID
    title: str
    status: TaskStatus

    model_config = ConfigDict(from_attributes=True)


class QuickTaskCreate(QuickTaskBase):
    """Quick task creation request - no goal_id required"""

    @field_validator("due_date", mode="before")
    @classmethod
    def prepare_due_date(cls, value: Any) -> Any:
        return prepare_due_date(value)

    @field_validator("due_date")
    @classmethod
    def validate_due_date_timezone(cls, value: datetime | None) -> datetime | None:
        return require_due_date_timezone(value)


class QuickTaskUpdate(BaseModel):
    """Quick task update request"""

    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=1000)
    estimate_hours: Decimal | None = Field(None, gt=0)
    due_date: datetime | None = None
    status: TaskStatus | None = None
    work_type: WorkType | None = None
    priority: int | None = Field(None, ge=1, le=5)

    @field_validator("due_date", mode="before")
    @classmethod
    def prepare_due_date(cls, value: Any) -> Any:
        return prepare_due_date(value)

    @field_validator("due_date")
    @classmethod
    def validate_due_date_timezone(cls, value: datetime | None) -> datetime | None:
        return require_due_date_timezone(value)


class QuickTaskResponse(QuickTaskBase):
    """Quick task response model"""

    id: UUID
    owner_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("estimate_hours")
    def serialize_estimate_hours(self, value: Decimal) -> float:
        """Convert Decimal to float for JSON serialization"""
        return float(value)

    @field_serializer("due_date")
    def serialize_due_date(self, value: datetime | None) -> str | None:
        """Serialize due_date with timezone info"""
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    @field_serializer("created_at", "updated_at")
    def serialize_datetimes(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class QuickTaskConvertRequest(BaseModel):
    """Request to convert a quick task to a regular task"""

    goal_id: UUID = Field(..., description="Target goal ID to move the task to")


class ScheduleCreate(ScheduleBase):
    """Schedule creation request"""

    pass


class ScheduleUpdate(BaseModel):
    """Schedule update request"""

    date: datetime | None = None
    plan_json: dict[str, Any] | None = None


class ScheduleResponse(ScheduleBase):
    """Schedule response model"""

    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LogCreate(LogBase):
    """Log creation request.

    A time record can also say where the task stands, as a Runner checkout
    does: ``remaining_estimate_hours`` moves the task's estimate so that this
    much is left after the recorded time, and ``complete_task`` finishes it."""

    task_id: UUID
    remaining_estimate_hours: Decimal | None = Field(
        default=None, ge=0, le=MAX_ESTIMATE_HOURS
    )
    complete_task: bool = False


class LogUpdate(BaseModel):
    """Log update request"""

    actual_minutes: int | None = Field(None, gt=0)
    comment: str | None = Field(None, max_length=500)


class LogResponse(LogBase):
    """Log response model"""

    id: UUID
    task_id: UUID
    # The Runner session this time was measured in, if any.
    work_session_id: UUID | None = None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_datetimes(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            # Assume naive datetime is UTC and add timezone info
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


# Work Session API Models
class WorkSessionStartRequest(BaseModel):
    """Request model for starting a work session"""

    task_id: UUID
    planned_checkout_at: datetime
    planned_outcome: str | None = Field(None, max_length=500)
    is_manual_execution: bool = Field(
        default=False,
        description="True if the task was manually selected (not from today's schedule)",
    )


class WorkSessionCheckoutRequest(BaseModel):
    """Request model for checking out a work session"""

    checkout_type: CheckoutType = CheckoutType.MANUAL
    decision: SessionDecision
    continue_reason: ContinueReason | None = None
    kpt_keep: str | None = Field(None, max_length=500)
    kpt_problem: str | None = Field(None, max_length=500)
    kpt_try: str | None = Field(None, max_length=500)
    remaining_estimate_hours: Decimal | None = Field(None, ge=0, le=MAX_ESTIMATE_HOURS)
    next_task_id: UUID | None = None


class WorkSessionSwitchRequest(BaseModel):
    """Atomically close the active session and start another task."""

    next_task_id: UUID
    disposition: SwitchDisposition
    interruption_note: str | None = Field(None, max_length=2000)
    planned_checkout_at: datetime
    planned_outcome: str | None = Field(None, max_length=500)
    remaining_estimate_hours: Decimal | None = Field(None, ge=0, le=MAX_ESTIMATE_HOURS)

    @model_validator(mode="after")
    def require_interruption_note(self):
        if self.disposition != SwitchDisposition.COMPLETE and not (
            self.interruption_note and self.interruption_note.strip()
        ):
            raise ValueError(
                "An interruption note is required when pausing or deferring"
            )
        return self


class WorkSessionResumeContextResponse(BaseModel):
    """Most recent interruption context for restarting a task."""

    task_id: UUID
    interruption_note: str
    interrupted_at: datetime
    disposition: SwitchDisposition
    remaining_estimate_hours: Decimal | None = None

    model_config = ConfigDict(from_attributes=True)


class WorkSessionUpdate(BaseModel):
    """Request model for updating a work session's KPT fields.

    Only allows updating KPT (Keep/Problem/Try) reflection fields.
    Other session data cannot be modified after checkout.
    """

    kpt_keep: str | None = Field(None, max_length=500)
    kpt_problem: str | None = Field(None, max_length=500)
    kpt_try: str | None = Field(None, max_length=500)


class WorkSessionPauseRequest(BaseModel):
    """Request model for pausing a work session (currently empty, but can be extended)"""

    pass


class WorkSessionResumeRequest(BaseModel):
    """Request model for resuming a paused work session"""

    extend_checkout: bool = Field(
        default=True,
        description="Whether to extend planned_checkout_at by the paused duration",
    )


class WorkSessionResponse(WorkSessionBase):
    """Work session response model"""

    id: UUID
    user_id: UUID
    task_id: UUID
    started_at: datetime
    ended_at: datetime | None
    paused_at: datetime | None = None
    total_paused_seconds: int = 0
    checkout_type: CheckoutType | None
    decision: SessionDecision | None
    continue_reason: ContinueReason | None
    switch_disposition: SwitchDisposition | None = None
    interruption_note: str | None = None
    kpt_keep: str | None
    kpt_problem: str | None
    kpt_try: str | None
    remaining_estimate_hours: Decimal | None
    actual_minutes: int | None = None
    # Snooze tracking (Issue #228)
    snooze_count: int = 0
    last_snooze_at: datetime | None = None
    # Unresponsive tracking (Issue #228)
    marked_unresponsive_at: datetime | None = None
    # Manual execution flag
    is_manual_execution: bool = False
    created_at: datetime
    updated_at: datetime
    # Optional task info for history display (Issue #236)
    task: TaskSummary | None = None

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("remaining_estimate_hours")
    def serialize_remaining_estimate_hours(self, value: Decimal | None) -> float | None:
        """Convert Decimal to float for JSON serialization"""
        return float(value) if value is not None else None

    @field_serializer(
        "started_at",
        "ended_at",
        "created_at",
        "updated_at",
        "planned_checkout_at",
        "paused_at",
        "last_snooze_at",
        "marked_unresponsive_at",
    )
    def serialize_datetimes(self, value: datetime | None) -> str | None:
        """Ensure datetime is serialized with UTC timezone info"""
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class WorkSessionWithLogResponse(WorkSessionResponse):
    """Work session response with generated log"""

    generated_log: LogResponse | None = None


class WorkRecordResponse(BaseModel):
    """One piece of work on a task: a time log, a Runner session, or both.

    A Runner checkout writes a session and a log for the same work; they are
    one record. A time entered by hand has only the log, and a session that is
    still running, or whose log is gone, has only the session."""

    # When the work was recorded: the log's creation, or the session's end
    # (its start while it is running).
    at: datetime
    task_id: UUID
    task_title: str
    goal_id: UUID
    project_id: UUID
    log: LogResponse | None = None
    session: WorkSessionResponse | None = None

    @field_serializer("at")
    def serialize_at(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class WorkSessionSwitchResponse(BaseModel):
    """Previous and newly active sessions returned by an atomic switch."""

    previous_session: WorkSessionResponse
    current_session: WorkSessionResponse
    generated_log: LogResponse


class UserSettingsCreate(BaseModel):
    """User settings creation request"""

    openai_api_key: str = Field(min_length=1)
    openai_model: str = Field(default=DEFAULT_OPENAI_MODEL, max_length=50)


class UserSettingsUpdate(BaseModel):
    """User settings update request"""

    openai_api_key: str | None = Field(None, min_length=1)
    openai_model: str | None = Field(None, max_length=50)


class UserSettingsResponse(BaseModel):
    """User settings response model"""

    id: UUID
    user_id: UUID
    openai_model: str
    ai_features_enabled: bool
    created_at: datetime
    updated_at: datetime
    has_api_key: bool = Field(description="Whether API key is configured")
    # Email notification settings (Issue #261)
    email_notifications_enabled: bool = False
    email_deadline_reminder_hours: int = 24
    email_daily_digest_enabled: bool = False
    email_daily_digest_hour: int = 9

    @field_serializer("created_at", "updated_at")
    def serialize_datetimes(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            # Assume naive datetime is UTC and add timezone info
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


def _serialize_utc(value: datetime | None) -> str | None:
    """Serialize a datetime with UTC timezone info (naive values are UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


class AgentTokenCreate(BaseModel):
    """Agent token creation request. Scopes are fixed once the token exists."""

    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    scopes: list[AgentScope] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Normalize token names and reject whitespace-only values."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("Agent token name cannot be empty")
        return stripped

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        """Normalize descriptions; blank values become None."""
        if value is None:
            return None
        return value.strip() or None


class AgentTokenResponse(BaseModel):
    """Agent token metadata response. Neither secret nor hash is ever returned."""

    id: UUID
    name: str
    description: str | None
    scopes: list[str]
    token_prefix: str
    last_used_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("last_used_at", "created_at", "updated_at")
    def serialize_datetimes(self, value: datetime | None) -> str | None:
        """Ensure datetimes are serialized with UTC timezone info."""
        return _serialize_utc(value)


class AgentTokenCreatedResponse(AgentTokenResponse):
    """Agent token creation response, including the one-time token secret."""

    token: str

    model_config = ConfigDict(from_attributes=True)


class AgentScopeInfo(BaseModel):
    """A scope that can be granted to an agent token, with its description."""

    scope: str
    description: str
    broad: bool


class AgentScopeCatalog(BaseModel):
    """Grantable scopes and the token presets built from them."""

    scopes: list[AgentScopeInfo]
    presets: list[AgentTokenPresetInfo]


class ProposalResult(BaseModel):
    """The entity an accepted proposal created."""

    type: ProposalResultType
    id: UUID


class AgentProposalResponse(BaseModel):
    """A proposal as the Agent API shows it. ``token_id`` is never exposed."""

    id: UUID
    kind: ProposalKind
    status: ProposalStatus
    title: str
    rationale: str
    payload: dict[str, Any]
    final_payload: dict[str, Any] | None
    sources: list[dict[str, Any]]
    idempotency_key: str
    agent_name: str
    project_id: UUID | None
    reject_category: ProposalRejectCategory | None
    decision_note: str | None
    decision_option: int | None
    result: ProposalResult | None
    created_at: datetime
    decided_at: datetime | None
    updated_at: datetime

    @classmethod
    def from_row(cls, row: AgentProposal) -> "AgentProposalResponse":
        """Build the response from a stored row."""
        result = (
            ProposalResult(type=ProposalResultType(row.result_type), id=row.result_id)
            if row.result_type is not None and row.result_id is not None
            else None
        )
        return cls(
            id=row.id,  # type: ignore[arg-type]
            kind=ProposalKind(row.kind),
            status=ProposalStatus(row.status),
            title=row.title,
            rationale=row.rationale,
            payload=row.payload,
            final_payload=row.final_payload,
            sources=row.sources,
            idempotency_key=row.idempotency_key,
            agent_name=row.agent_name,
            project_id=row.project_id,
            reject_category=(
                ProposalRejectCategory(row.reject_category)
                if row.reject_category is not None
                else None
            ),
            decision_note=row.decision_note,
            decision_option=row.decision_option,
            result=result,
            created_at=row.created_at,
            decided_at=row.decided_at,
            updated_at=row.updated_at,
        )

    @field_serializer("created_at", "decided_at", "updated_at")
    def serialize_datetimes(self, value: datetime | None) -> str | None:
        """Ensure datetimes are serialized with UTC timezone info."""
        return _serialize_utc(value)


class ProposalResponse(AgentProposalResponse):
    """A proposal as the web inbox shows it, with names of what it points at."""

    project_name: str | None = None
    goal_title: str | None = None
    task_title: str | None = None
    task_goal_id: UUID | None = None


class ProposalListResponse(BaseModel):
    """One page of the inbox. ``total`` counts all rows matching the filters."""

    items: list[ProposalResponse]
    total: int


class ProposalSummaryItem(BaseModel):
    """A pending proposal in the dashboard and header summary."""

    id: UUID
    kind: ProposalKind
    title: str
    agent_name: str
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str | None:
        """Ensure created_at is serialized with UTC timezone info."""
        return _serialize_utc(value)


class ProposalSummaryResponse(BaseModel):
    """How many proposals wait, and the newest three."""

    pending_count: int
    latest: list[ProposalSummaryItem]


class AgentAuditLogResponse(BaseModel):
    """One audit row of an agent request, as shown to the token's owner."""

    id: UUID
    token_id: UUID | None
    token_prefix: str | None
    method: str
    route: str
    required_scope: str | None
    status_code: int
    duration_ms: int
    client_ip: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str | None:
        """Ensure created_at is serialized with UTC timezone info."""
        return _serialize_utc(value)


class AgentMeResponse(BaseModel):
    """Identity of the agent token that made the request."""

    token_name: str
    token_prefix: str
    scopes: list[str]
    user_id: UUID


class EmailNotificationSettingsUpdate(BaseModel):
    """Email notification settings update request (Issue #261)"""

    email_notifications_enabled: bool | None = None
    email_deadline_reminder_hours: int | None = Field(None, ge=1, le=168)
    email_daily_digest_enabled: bool | None = None
    email_daily_digest_hour: int | None = Field(None, ge=0, le=23)


class TriageCapacitySettingsUpdate(BaseModel):
    """Capacity settings update request for task triage."""

    weekly_capacity_hours: Decimal = Field(default=Decimal("40.00"), gt=0)
    meeting_buffer_hours: Decimal = Field(default=Decimal("5.00"), ge=0)
    project_allocations: dict[str, int] = Field(default_factory=dict)
    inbox_allocation_percent: int = Field(default=0, ge=0, le=100)
    work_type_caps: dict[str, float] = Field(default_factory=dict)
    cadence_days: int = Field(default=7, ge=1, le=365)
    auto_generate_enabled: bool = False
    use_ai_rank_adjustment: bool = False


class TriageCapacitySettingsResponse(BaseModel):
    """Capacity settings response for task triage."""

    id: UUID
    user_id: UUID
    weekly_capacity_hours: Decimal
    meeting_buffer_hours: Decimal
    project_allocations: dict[str, int]
    inbox_allocation_percent: int
    work_type_caps: dict[str, float]
    cadence_days: int
    auto_generate_enabled: bool
    use_ai_rank_adjustment: bool
    last_auto_triage_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @field_serializer(
        "weekly_capacity_hours",
        "meeting_buffer_hours",
    )
    def serialize_decimal_hours(self, value: Decimal) -> float:
        return float(value)

    @field_serializer("created_at", "updated_at", "last_auto_triage_at")
    def serialize_triage_datetimes(self, value: datetime | None) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


class TriageRunCreateRequest(BaseModel):
    """Request to generate a triage run immediately."""

    use_ai_rank_adjustment: bool | None = None


class TriageItemOverrideRequest(BaseModel):
    """Request to override a triage item recommendation."""

    user_override: TriageRecommendation | None = None


class TriageApplyRequest(BaseModel):
    """Request to apply selected triage cancellations."""

    item_ids: list[UUID] | None = None


class TriageApplyResponse(BaseModel):
    """Result of applying triage cancellations."""

    success: bool
    run_id: UUID
    applied_count: int
    skipped_count: int
    failed_count: int
    errors: list[str] = Field(default_factory=list)


class TriageItemResponse(BaseModel):
    """Response model for a triage recommendation item."""

    id: UUID
    run_id: UUID
    task_id: UUID | None
    quick_task_id: UUID | None
    item_type: TriageTaskType
    title: str
    description: str | None
    project_id: UUID | None
    project_title: str | None
    goal_id: UUID | None
    goal_title: str | None
    status_at_generation: TaskStatus
    priority: int
    work_type: WorkType
    estimate_hours: Decimal
    remaining_hours: Decimal
    capacity_load_hours: Decimal
    due_date: datetime | None
    bucket_key: str
    bucket_title: str
    deterministic_score: Decimal
    ai_score_delta: Decimal
    ai_reason: str | None
    final_score: Decimal
    reason_codes: list[str]
    task_snapshot: dict[str, Any]
    recommendation: TriageRecommendation
    user_override: TriageRecommendation | None
    applied_action: TriageRecommendation | None
    applied_at: datetime | None
    apply_error: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer(
        "estimate_hours",
        "remaining_hours",
        "capacity_load_hours",
        "deterministic_score",
        "ai_score_delta",
        "final_score",
    )
    def serialize_triage_decimals(self, value: Decimal) -> float:
        return float(value)

    @field_serializer("due_date", "created_at", "updated_at", "applied_at")
    def serialize_triage_item_datetimes(self, value: datetime | None) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


class TriageRunResponse(BaseModel):
    """Response model for a triage run and its items."""

    id: UUID
    user_id: UUID
    source: TriageRunSource
    status: TriageRunStatus
    summary: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    items: list[TriageItemResponse] = Field(default_factory=list)

    @field_serializer("created_at", "updated_at")
    def serialize_triage_run_datetimes(self, value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


class TaskDependencyCreate(BaseModel):
    """Task dependency creation request"""

    depends_on_task_id: UUID


class TaskDependencyTaskInfo(BaseModel):
    """Task information for dependencies to avoid circular references"""

    id: UUID
    title: str
    status: TaskStatus

    model_config = ConfigDict(from_attributes=True)


class TaskDependencyResponse(BaseModel):
    """Task dependency response model"""

    id: UUID
    task_id: UUID
    depends_on_task_id: UUID
    created_at: datetime
    depends_on_task: TaskDependencyTaskInfo | None = None

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            # Assume naive datetime is UTC and add timezone info
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


class GoalDependencyCreate(BaseModel):
    """Goal dependency creation request"""

    goal_id: UUID
    depends_on_goal_id: UUID


class GoalDependencyGoalInfo(BaseModel):
    """Goal information for dependencies to avoid circular references"""

    id: UUID
    title: str
    project_id: UUID

    model_config = ConfigDict(from_attributes=True)


class GoalDependencyResponse(BaseModel):
    """Goal dependency response model"""

    id: UUID
    goal_id: UUID
    depends_on_goal_id: UUID
    created_at: datetime
    depends_on_goal: GoalDependencyGoalInfo | None = None

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            # Assume naive datetime is UTC and add timezone info
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


# Error Response Models
class ErrorDetail(BaseModel):
    """Error detail model following API standardization"""

    code: str = Field(..., description="Error code for programmatic handling")
    message: str = Field(..., description="Human-readable error message")
    details: dict[str, Any] | None = Field(
        default=None, description="Additional error context"
    )


class ErrorResponse(BaseModel):
    """Standardized error response model"""

    error: ErrorDetail

    @classmethod
    def create(
        cls, code: str, message: str, details: dict[str, Any] | None = None
    ) -> "ErrorResponse":
        """Create a standardized error response"""
        return cls(error=ErrorDetail(code=code, message=message, details=details))


class ValidationErrorResponse(BaseModel):
    """Validation error response model"""

    error: ErrorDetail

    @classmethod
    def create(
        cls, message: str, validation_errors: list[dict[str, Any]]
    ) -> "ValidationErrorResponse":
        """Create a validation error response"""
        return cls(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message=message,
                details={"validation_errors": validation_errors},
            )
        )


# Weekly Report Models
class WeeklyReportRequest(BaseModel):
    """Request model for weekly work report generation"""

    week_start_date: str = Field(
        ...,
        description=(
            "First day of the report (YYYY-MM-DD). Any day; the report covers "
            "seven days from it."
        ),
    )
    project_ids: list[str] | None = Field(
        default=None, description="Optional list of project IDs to filter the report"
    )
    include_notes: bool = Field(
        default=True,
        description=(
            "Use project, goal, and task notes as context for the background "
            "and next-step sections"
        ),
    )

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={
            "example": {
                "week_start_date": "2023-12-18",
                "project_ids": ["uuid1", "uuid2"],
                "include_notes": True,
            }
        },
    )


class TaskProgressSummary(BaseModel):
    """Task progress summary for weekly report"""

    task_id: str
    task_title: str
    project_title: str
    goal_title: str
    estimated_hours: float
    actual_minutes: int
    completion_percentage: float
    status: TaskStatus
    work_logs: list[str]  # Comments from work logs

    model_config = ConfigDict(from_attributes=True)


class ProjectProgressSummary(BaseModel):
    """Project progress summary for weekly report"""

    project_id: str
    project_title: str
    total_estimated_hours: float
    total_actual_minutes: int
    total_tasks: int
    completed_tasks: int
    completion_percentage: float
    tasks: list[TaskProgressSummary]

    model_config = ConfigDict(from_attributes=True)


class WeeklyWorkSummary(BaseModel):
    """Weekly work time summary"""

    total_actual_minutes: int
    total_estimated_hours: float
    total_tasks_worked: int
    total_completed_tasks: int
    overall_completion_percentage: float
    daily_breakdown: dict[str, int]  # Date -> minutes worked
    project_breakdown: dict[str, int]  # Project title -> minutes worked

    model_config = ConfigDict(from_attributes=True)


class WeeklyReportNoteReference(BaseModel):
    """A context note that was used to generate a weekly report"""

    entity_type: Literal["project", "goal", "task"]
    entity_id: str
    title: str
    project_id: str
    goal_id: str | None = None


class WeeklyReportResponse(BaseModel):
    """Response model for weekly work report"""

    week_start_date: str
    week_end_date: str
    work_summary: WeeklyWorkSummary
    project_summaries: list[ProjectProgressSummary]
    markdown_report: str
    referenced_notes: list[WeeklyReportNoteReference] = Field(default_factory=list)
    generated_at: datetime

    @field_serializer("generated_at")
    def serialize_generated_at(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            # Assume naive datetime is UTC and add timezone info
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


# Push Subscription API Models (Issue #228)
class PushSubscriptionCreate(BaseModel):
    """Request model for registering a push subscription"""

    endpoint: str = Field(..., max_length=2000)
    keys: dict[str, str] = Field(
        ..., description="Keys object with p256dh and auth properties"
    )
    user_agent: str | None = Field(None, max_length=500)
    device_type: DeviceType | None = None

    @field_validator("keys")
    @classmethod
    def validate_keys(cls, v: dict[str, str]) -> dict[str, str]:
        """Validate that keys contain required p256dh and auth"""
        if "p256dh" not in v or "auth" not in v:
            raise ValueError("Keys must contain p256dh and auth properties")
        return v


class PushSubscriptionResponse(PushSubscriptionBase):
    """Response model for push subscription"""

    id: UUID
    user_id: UUID
    is_active: bool
    last_successful_push: datetime | None
    failure_count: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("last_successful_push", "created_at", "updated_at")
    def serialize_datetimes(self, value: datetime | None) -> str | None:
        """Ensure datetime is serialized with UTC timezone info"""
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


# Snooze API Models (Issue #228)
class SnoozeRequest(BaseModel):
    """Request model for snoozing a session checkout"""

    snooze_minutes: int = Field(default=5, ge=1, le=15)


class SnoozeResponse(BaseModel):
    """Response model for snooze action"""

    session: WorkSessionResponse
    new_planned_checkout_at: datetime
    snooze_count: int
    max_snooze_count: int = 2

    @field_serializer("new_planned_checkout_at")
    def serialize_datetime(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


# WebSocket Notification Models (Issue #228)
class NotificationMessage(BaseModel):
    """WebSocket notification message model"""

    id: str = Field(..., description="Unique notification ID")
    type: str = Field(default="notification", description="Message type")
    level: NotificationLevel
    title: str
    body: str
    session_id: str
    action_url: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_serializer("timestamp")
    def serialize_timestamp(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


# Reschedule API Models (Issue #227)
class ScheduleDiffItem(BaseModel):
    """Individual diff item in a schedule change"""

    task_id: str
    task_title: str
    change_type: str  # "pushed", "added", "removed", "reordered"
    original_slot_index: int | None = None
    new_slot_index: int | None = None
    reason: str


class ScheduleDiff(BaseModel):
    """Schedule diff between original and proposed schedules"""

    pushed_tasks: list[ScheduleDiffItem] = Field(default_factory=list)
    added_tasks: list[ScheduleDiffItem] = Field(default_factory=list)
    removed_tasks: list[ScheduleDiffItem] = Field(default_factory=list)
    reordered_tasks: list[ScheduleDiffItem] = Field(default_factory=list)
    total_changes: int = 0
    has_significant_changes: bool = False


class RescheduleSuggestionResponse(BaseModel):
    """Response model for reschedule suggestion"""

    id: UUID
    user_id: UUID
    work_session_id: UUID
    trigger_type: RescheduleTriggerType
    trigger_decision: str | None
    original_schedule_json: dict[str, Any]
    proposed_schedule_json: dict[str, Any]
    diff_json: dict[str, Any]
    diff: ScheduleDiff | None = None
    status: RescheduleSuggestionStatus
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime | None

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("created_at", "decided_at", "expires_at")
    def serialize_datetimes(self, value: datetime | None) -> str | None:
        """Ensure datetime is serialized with UTC timezone info"""
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class RescheduleDecisionRequest(BaseModel):
    """Request model for accepting/rejecting a reschedule suggestion"""

    reason: str | None = Field(None, max_length=1000)


class RescheduleDecisionResponse(BaseModel):
    """Response model for reschedule decision"""

    id: UUID
    suggestion_id: UUID
    user_id: UUID
    accepted: bool
    reason: str | None
    context_json: dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class WorkSessionWithRescheduleResponse(BaseModel):
    """Work session response with optional reschedule suggestion"""

    session: "WorkSessionWithLogResponse"
    reschedule_suggestion: RescheduleSuggestionResponse | None = None


# Context Notes Models (Issue #258)
class ContentType(StrEnum):
    """Content type for context notes"""

    MARKDOWN = "markdown"
    HTML = "html"
    TIPTAP_JSON = "tiptap_json"


class TriageCapacitySettings(SQLModel, table=True):  # type: ignore[call-arg]
    """Per-user capacity settings for task triage."""

    __tablename__ = "triage_capacity_settings"

    id: UUID | None = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", unique=True, index=True)
    weekly_capacity_hours: Decimal = SQLField(
        default=Decimal("40.00"), gt=0, max_digits=5, decimal_places=2
    )
    meeting_buffer_hours: Decimal = SQLField(
        default=Decimal("5.00"), ge=0, max_digits=5, decimal_places=2
    )
    project_allocations_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )
    inbox_allocation_percent: int = SQLField(default=0, ge=0, le=100)
    work_type_caps_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )
    cadence_days: int = SQLField(default=7, ge=1, le=365)
    auto_generate_enabled: bool = SQLField(default=False)
    use_ai_rank_adjustment: bool = SQLField(default=False)
    last_auto_triage_at: datetime | None = SQLField(default=None)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))


class WeeklyRhythmBlock(SQLModel, table=True):  # type: ignore[call-arg]
    """One block of a user's weekday template for daily notes.

    A template is the set of rows of one user; it is replaced as a whole. The
    daily note inserts a weekday's rows as /schedule lines, fixed events and
    breaks.
    """

    __tablename__ = "weekly_rhythm_blocks"

    id: UUID = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True, ondelete="CASCADE")
    # 0 = Monday ... 6 = Sunday, as datetime.date.weekday() returns.
    weekday: int = SQLField(ge=0, le=6)
    start_time: Time
    end_time: Time
    # schedule: a /schedule line; event: a fixed event; break: a break.
    kind: str = SQLField(default="schedule", max_length=20)
    title: str | None = SQLField(default=None, max_length=200)
    project_id: UUID | None = SQLField(
        default=None, foreign_key="projects.id", ondelete="SET NULL"
    )
    work_type: str = SQLField(default="light_work", max_length=20)
    # Kept out of future in-week rebalancing (experiments, sleep-adjacent slots).
    locked: bool = SQLField(default=False)
    created_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = SQLField(default_factory=lambda: datetime.now(UTC))


class TaskTriageRun(SQLModel, table=True):  # type: ignore[call-arg]
    """A generated triage review batch."""

    __tablename__ = "task_triage_runs"

    id: UUID | None = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", index=True)
    source: TriageRunSource = SQLField(
        default=TriageRunSource.MANUAL,
        sa_column=Column(
            SQLEnum(TriageRunSource, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        ),
    )
    status: TriageRunStatus = SQLField(
        default=TriageRunStatus.READY,
        sa_column=Column(
            SQLEnum(TriageRunStatus, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        ),
    )
    summary_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    items: list["TaskTriageItem"] = Relationship(
        back_populates="run",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class TaskTriageItem(SQLModel, table=True):  # type: ignore[call-arg]
    """A single task recommendation within a triage run."""

    __tablename__ = "task_triage_items"

    id: UUID | None = SQLField(default_factory=uuid4, primary_key=True)
    run_id: UUID = SQLField(foreign_key="task_triage_runs.id", index=True)
    task_id: UUID | None = SQLField(default=None, foreign_key="tasks.id", index=True)
    quick_task_id: UUID | None = SQLField(
        default=None, foreign_key="quick_tasks.id", index=True
    )
    item_type: TriageTaskType = SQLField(
        default=TriageTaskType.TASK,
        sa_column=Column(
            SQLEnum(TriageTaskType, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        ),
    )

    title: str = SQLField(max_length=200)
    description: str | None = SQLField(default=None, max_length=1000)
    project_id: UUID | None = SQLField(default=None, foreign_key="projects.id")
    project_title: str | None = SQLField(default=None, max_length=200)
    goal_id: UUID | None = SQLField(default=None, foreign_key="goals.id")
    goal_title: str | None = SQLField(default=None, max_length=200)
    status_at_generation: TaskStatus = SQLField(
        default=TaskStatus.PENDING,
        sa_column=Column(
            SQLEnum(TaskStatus, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        ),
    )
    priority: int = SQLField(default=3, ge=1, le=5)
    work_type: WorkType = SQLField(
        default=WorkType.LIGHT_WORK,
        sa_column=Column(
            SQLEnum(WorkType, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        ),
    )
    estimate_hours: Decimal = SQLField(default=Decimal("0.00"), ge=0)
    remaining_hours: Decimal = SQLField(default=Decimal("0.00"), ge=0)
    due_date: datetime | None = SQLField(default=None)

    bucket_key: str = SQLField(max_length=120)
    bucket_title: str = SQLField(max_length=200)
    deterministic_score: Decimal = SQLField(default=Decimal("0.00"))
    ai_score_delta: Decimal = SQLField(default=Decimal("0.00"))
    ai_reason: str | None = SQLField(default=None, max_length=1000)
    final_score: Decimal = SQLField(default=Decimal("0.00"))
    reason_codes_json: list[str] = SQLField(
        sa_column=Column(JSON), default_factory=list
    )
    task_snapshot_json: dict[str, Any] = SQLField(
        sa_column=Column(JSON), default_factory=dict
    )

    recommendation: TriageRecommendation = SQLField(
        default=TriageRecommendation.KEEP,
        sa_column=Column(
            SQLEnum(
                TriageRecommendation, values_callable=lambda x: [e.value for e in x]
            ),
            nullable=False,
        ),
    )
    user_override: TriageRecommendation | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(
                TriageRecommendation, values_callable=lambda x: [e.value for e in x]
            ),
            nullable=True,
        ),
    )
    applied_action: TriageRecommendation | None = SQLField(
        default=None,
        sa_column=Column(
            SQLEnum(
                TriageRecommendation, values_callable=lambda x: [e.value for e in x]
            ),
            nullable=True,
        ),
    )
    applied_at: datetime | None = SQLField(default=None)
    apply_error: str | None = SQLField(default=None, max_length=1000)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))

    run: TaskTriageRun = Relationship(back_populates="items")


class NoteSection(StrEnum):
    """Which of an item's two notes a row is.

    ``overview`` holds what is true now (purpose, decisions, next steps): it is
    kept short and rewritten in place, lists and excerpts show it, and reads
    return it by default. ``log`` holds what happened (work summaries,
    findings, how a decision was reached): it is added to over time and read
    on request."""

    OVERVIEW = "overview"
    LOG = "log"


class ContextNoteBase(SQLModel):
    """Base context note model"""

    content: str = SQLField(default="")
    content_type: str = SQLField(default="markdown", max_length=20)


class ContextNote(ContextNoteBase, table=True):  # type: ignore[call-arg]
    """Context note database model for rich text notes on projects, goals, and tasks

    An item has up to two notes, one per ``section`` (see ``NoteSection``)."""

    __tablename__ = "context_notes"
    __table_args__ = (
        UniqueConstraint("project_id", "section", name="unique_project_note_section"),
        UniqueConstraint("goal_id", "section", name="unique_goal_note_section"),
        UniqueConstraint("task_id", "section", name="unique_task_note_section"),
    )

    id: UUID | None = SQLField(default_factory=uuid4, primary_key=True)

    # Owner (for RLS - no complex JOINs needed)
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE")

    # Target entity (exactly one must be set)
    project_id: UUID | None = SQLField(
        default=None, foreign_key="projects.id", ondelete="CASCADE"
    )
    goal_id: UUID | None = SQLField(
        default=None, foreign_key="goals.id", ondelete="CASCADE"
    )
    task_id: UUID | None = SQLField(
        default=None, foreign_key="tasks.id", ondelete="CASCADE"
    )

    # A NoteSection value: the item's overview or its log.
    section: str = SQLField(
        default=NoteSection.OVERVIEW.value,
        sa_column=Column(
            "section", String(20), nullable=False, server_default="overview"
        ),
    )

    # The visible text of ``content``, for search and list excerpts. Set from
    # ``content`` on every insert and update (see ``_set_note_content_text``).
    content_text: str = SQLField(
        default="", sa_column=Column(Text, nullable=False, server_default="")
    )

    # Timestamps
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))


@event.listens_for(ContextNote, "before_insert")
@event.listens_for(ContextNote, "before_update")
def _set_note_content_text(_mapper: Any, connection: Any, note: ContextNote) -> None:
    """Keep content_text current, and the task's updated_at with it.

    A task answers with the opening of its overview (note_excerpt), so a change
    to the overview's text changes the task's response: advancing the task's
    updated_at lets incremental sync by updated_at pick it up. A change to the
    task's log changes nothing the task answers with, so the task is left."""
    content_text = note_plain_text(note.content, note.content_type)
    if (
        note.task_id is not None
        and note.section == NoteSection.OVERVIEW
        and content_text != note.content_text
    ):
        connection.execute(
            sqlalchemy_update(Task)
            .where(Task.id == note.task_id)  # type: ignore[arg-type]
            .values(updated_at=datetime.now(UTC))
        )
    note.content_text = content_text


Task.note_text_head = column_property(  # type: ignore[assignment]
    select(func.substr(ContextNote.content_text, 1, NOTE_TEXT_HEAD_LENGTH))
    .where(ContextNote.task_id == Task.id)  # type: ignore[arg-type]
    .where(ContextNote.section == NoteSection.OVERVIEW.value)  # type: ignore[arg-type]
    .correlate_except(ContextNote)
    .limit(1)
    .scalar_subquery()
)


class NoteAttachment(SQLModel, table=True):  # type: ignore[call-arg]
    """An image attached to a context note.

    The files are in a private storage bucket: a preview (``object_key``) and a
    thumbnail (``thumb_object_key``), both WebP. The original is never stored;
    ``source`` says where it came from, as the uploader reported it. No URL is
    stored: the API signs a short-lived one on every read.

    The note refers to the attachment by id (see ``note_attachment_refs``).
    ``detached_at`` is the time since which it has not: set at upload, cleared
    by the note write that adds the reference (``_sync_note_attachments``).
    ``note_id`` becomes NULL when the note is deleted, so the cleanup job can
    still delete the files. A figure of an agent run has ``run_id`` and no note
    until the user puts the run's result in one; it is kept with the run."""

    __tablename__ = "note_attachments"

    id: UUID | None = SQLField(default_factory=uuid4, primary_key=True)
    user_id: UUID = SQLField(foreign_key="users.id", ondelete="CASCADE", index=True)
    note_id: UUID | None = SQLField(
        default=None, foreign_key="context_notes.id", ondelete="SET NULL", index=True
    )
    run_id: UUID | None = SQLField(
        default=None, foreign_key="agent_runs.id", ondelete="SET NULL", index=True
    )
    bucket: str = SQLField(max_length=100)
    object_key: str = SQLField(max_length=500)
    thumb_object_key: str = SQLField(max_length=500)
    byte_size: int
    thumb_byte_size: int
    width: int
    height: int
    # SHA-256 of the stored preview, hex.
    sha256: str = SQLField(max_length=64)
    caption: str = SQLField(default="", max_length=CAPTION_MAX_LENGTH)
    source: dict[str, Any] | None = SQLField(
        default=None,
        # none_as_null: None must be SQL NULL, not the JSON value null.
        sa_column=Column(
            JSON(none_as_null=True).with_variant(
                JSONB(none_as_null=True), "postgresql"
            ),
            nullable=True,
        ),
    )
    detached_at: datetime | None = SQLField(default=None)
    created_at: datetime | None = SQLField(default_factory=lambda: datetime.now(UTC))


@event.listens_for(ContextNote, "before_update")
def _sync_note_attachments(_mapper: Any, connection: Any, note: ContextNote) -> None:
    """Make the note's attachments follow the references in its new content.

    An attachment the content refers to is attached (``detached_at`` NULL) and
    takes the caption the note gives it; one it no longer refers to is detached
    from now. Runs on every write path (web editor, agent writes, accepted
    proposals). A note without attachments costs one indexed SELECT.

    An upload is held by the item's overview until a note refers to it, and an
    image can be moved between the item's overview and log, so the attachments
    of both notes are looked at: one this note now refers to becomes this
    note's, and one held by the other note is never detached from here. One
    this note held and no longer refers to goes to the item's other note when
    that note still shows it (an image copied to both and removed from one),
    and is detached only when neither does."""
    if not sqlalchemy_inspect(note).attrs.content.history.has_changes():
        return
    table = NoteAttachment.__table__  # type: ignore[attr-defined]
    notes = ContextNote.__table__  # type: ignore[attr-defined]
    if note.project_id is not None:
        same_item = notes.c.project_id == note.project_id
    elif note.goal_id is not None:
        same_item = notes.c.goal_id == note.goal_id
    elif note.task_id is not None:
        same_item = notes.c.task_id == note.task_id
    else:
        same_item = notes.c.id == note.id
    rows = connection.execute(
        select(table.c.id, table.c.caption, table.c.detached_at, table.c.note_id).where(
            table.c.note_id.in_(select(notes.c.id).where(same_item))
        )
    ).all()
    if not rows:
        return
    references = attachment_references(note.content, note.content_type)
    now = datetime.now(UTC)
    # The item's other note and the images it refers to, read only when this
    # note drops an image it held.
    other: tuple[Any, dict[UUID, str]] | None = None

    def other_note() -> tuple[Any, dict[UUID, str]]:
        row = connection.execute(
            select(notes.c.id, notes.c.content, notes.c.content_type).where(
                same_item, notes.c.id != note.id
            )
        ).first()
        if row is None:
            return None, {}
        return row[0], attachment_references(row[1], row[2])

    for attachment_id, caption, detached_at, holder_id in rows:
        values: dict[str, Any] = {}
        if attachment_id in references:
            new_caption = normalize_caption(references[attachment_id])
            if holder_id != note.id:
                values["note_id"] = note.id
            if detached_at is not None:
                values["detached_at"] = None
            if new_caption != caption:
                values["caption"] = new_caption
        elif holder_id == note.id and detached_at is None:
            if other is None:
                other = other_note()
            if attachment_id in other[1]:
                values["note_id"] = other[0]
            else:
                values["detached_at"] = now
        if values:
            connection.execute(
                sqlalchemy_update(table)
                .where(table.c.id == attachment_id)
                .values(**values)
            )


# Context Notes API Models
class ContextNoteCreate(BaseModel):
    """Context note creation request"""

    content: str = Field(default="")
    content_type: str = Field(default="markdown", max_length=20)


class ContextNoteUpdate(BaseModel):
    """Context note update request.

    ``expected_updated_at`` is the note's updated_at when the editor read it; a
    note changed since gives 409. Leaving it out overwrites, as before."""

    content: str | None = None
    content_type: str | None = Field(None, max_length=20)
    expected_updated_at: datetime | None = None


class AttachmentSource(BaseModel):
    """Where an attached image came from, as the uploader reported it.

    The original file stays where the data is; HumanCompiler keeps only a
    preview. Nothing here is checked."""

    model_config = ConfigDict(extra="forbid")

    path: str | None = Field(None, max_length=1000, description="Path of the original")
    script: str | None = Field(
        None, max_length=1000, description="The script that made the image"
    )
    host: str | None = Field(None, max_length=255, description="Machine it is on")
    sha256: str | None = Field(
        None,
        pattern=r"^[0-9a-fA-F]{64}$",
        description="SHA-256 of the original file, hex",
    )


class NoteAttachmentResponse(BaseModel):
    """An attached image. ``markdown`` is the reference to put in a note."""

    id: UUID
    note_id: UUID | None
    caption: str
    width: int
    height: int
    byte_size: int
    thumb_byte_size: int
    sha256: str
    source: dict[str, Any] | None
    created_at: datetime
    markdown: str
    # True when the same image was already attached to the note and this is it.
    reused: bool = False

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class AttachmentUrlsRequest(BaseModel):
    """The attachments a note being shown refers to."""

    ids: list[UUID] = Field(max_length=100)


class AttachmentUrlItem(BaseModel):
    """Short-lived signed URLs of one attachment's thumbnail and preview."""

    id: UUID
    url: str
    thumb_url: str
    width: int
    height: int
    caption: str


class AttachmentUrlsResponse(BaseModel):
    """Signed URLs for the requested ids that are the user's attachments.

    An id that is unknown, deleted or another user's is left out."""

    items: list[AttachmentUrlItem]
    expires_at: datetime

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> str:
        return value.isoformat()


class AttachmentUrlResponse(BaseModel):
    """A short-lived signed URL of one attachment."""

    url: str
    expires_at: datetime

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> str:
        return value.isoformat()


class AttachmentUsageResponse(BaseModel):
    """How much of the user's attachment storage is in use."""

    used_bytes: int
    limit_bytes: int
    count: int


class ContextNoteResponse(BaseModel):
    """Context note response model"""

    id: UUID
    project_id: UUID | None
    goal_id: UUID | None
    task_id: UUID | None
    # "overview" or "log" (see NoteSection).
    section: str
    content: str
    content_type: str
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_datetimes(self, value: datetime) -> str:
        """Ensure datetime is serialized with UTC timezone info"""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()

    model_config = ConfigDict(from_attributes=True)


class NoteLogSummary(BaseModel):
    """How much an item's log holds, without its text."""

    updated_at: datetime
    # Characters of visible text.
    characters: int

    @field_serializer("updated_at")
    def serialize_updated_at(self, value: datetime) -> str:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()


class ContextNoteWithLogResponse(ContextNoteResponse):
    """A note as the web reads it.

    ``log`` is set on an overview whose item has a log with text, so the page
    can say there is one without loading it; None otherwise and on a log."""

    log: NoteLogSummary | None = None
