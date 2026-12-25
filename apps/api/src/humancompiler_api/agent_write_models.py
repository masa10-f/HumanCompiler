# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Request bodies for agent writes (``/api/agent/v1`` POST, PATCH and PUT).

The limits match ``GoalUpdate`` / ``TaskUpdate`` in ``models.py``. Updates only
change the fields that were sent, so an unset field and an explicit ``null``
mean different things; ``model_fields_set`` tells them apart.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from humancompiler_api.models import (
    COMMITMENT_DESCRIPTION,
    Commitment,
    GoalStatus,
    TaskStatus,
    WorkType,
)
from humancompiler_api.proposal_payloads import DueDate, NoteSectionName

Hours = Annotated[Decimal, Field(gt=0, max_digits=5, decimal_places=2)]
Priority = Annotated[int, Field(ge=1, le=5)]
DEPENDS_ON_MAX = 20

NoteTargetKind = Literal["projects", "goals", "tasks"]
# What a note is on as the MCP tools name it, and as the REST paths do.
NoteKind = Literal["project", "goal", "task"]
NOTE_TARGET_KINDS: dict[NoteKind, NoteTargetKind] = {
    "project": "projects",
    "goal": "goals",
    "task": "tasks",
}

EXPECTED_UPDATED_AT_DESCRIPTION = (
    "The updated_at you last read. If the stored value differs, nothing is "
    "written and the answer is 409 with the current updated_at."
)

TASK_DESCRIPTION_DESCRIPTION = (
    "Plain text that opens the new task's note, one paragraph per line. A "
    "task's note is its body: tasks have no description field, and the task "
    "answers with note_excerpt, the opening of its note."
)
FORMER_TASK_TEXT_FIELDS = frozenset({"description", "memo", "memo_append"})
FORMER_TASK_TEXT_FIELDS_DETAIL = (
    "description, memo and memo_append are no longer task fields: a task's "
    "note is its body. Append to or replace the task's note instead."
)

NOTE_REPLACE_LOSES = (
    "A replace keeps headings, lists, checklists (- [ ] / - [x]), pipe tables, "
    "bold, italic, code, links and attached images (keep each "
    "![caption](attachment:<id>) line as you read it; one you leave out is "
    "removed from the note and its file is deleted 7 days later), but loses "
    "what Markdown cannot carry here: text colour and highlight."
)

NOTE_IMAGES = (
    "The only image a note shows is one attached to it, written "
    "![caption](attachment:<id>) with the id an attachment upload returned; an "
    "image with any other URL is shown as a link and never loaded."
)


class _AgentWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _AgentUpdate(_AgentWrite):
    """A partial update: only the fields that were sent change.

    Optional fields default to None so they can be left out; the fields in
    ``NOT_NULLABLE`` reject an explicit ``null``.
    """

    NOT_NULLABLE: ClassVar[frozenset[str]] = frozenset()

    expected_updated_at: datetime = Field(description=EXPECTED_UPDATED_AT_DESCRIPTION)

    @model_validator(mode="after")
    def reject_null_for_required_fields(self) -> "_AgentUpdate":
        for name in sorted(self.NOT_NULLABLE & self.model_fields_set):
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self

    def sent_fields(self) -> set[str]:
        """The entity fields the request sets (null included)."""
        return self.model_fields_set - {"expected_updated_at"}


class AgentGoalCreate(_AgentWrite):
    project_id: UUID
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    due_date: DueDate = None
    commitment: Commitment = Field(
        default=Commitment.REQUIRED, description=COMMITMENT_DESCRIPTION
    )


class AgentGoalUpdate(_AgentUpdate):
    NOT_NULLABLE: ClassVar[frozenset[str]] = frozenset(
        {"title", "status", "commitment"}
    )

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    due_date: DueDate = None
    status: GoalStatus | None = None
    commitment: Commitment | None = Field(
        default=None, description=COMMITMENT_DESCRIPTION
    )


class AgentTaskCreate(_AgentWrite):
    goal_id: UUID
    title: str = Field(min_length=1, max_length=200)
    estimate_hours: Hours
    description: str | None = Field(
        default=None,
        max_length=1000,
        description=TASK_DESCRIPTION_DESCRIPTION,
    )
    due_date: DueDate = None
    priority: Priority = Field(
        default=3, description="1 (highest) to 5 (lowest). Cannot be null."
    )
    work_type: WorkType = Field(
        default=WorkType.LIGHT_WORK, description="Cannot be null."
    )
    commitment: Commitment = Field(
        default=Commitment.REQUIRED, description=COMMITMENT_DESCRIPTION
    )
    depends_on: list[UUID] = Field(
        default_factory=list,
        max_length=DEPENDS_ON_MAX,
        description=(
            "IDs of the user's tasks that must be finished first, without "
            "duplicates. Any missing or foreign ID gives 404 and creates nothing."
        ),
    )

    @model_validator(mode="after")
    def reject_duplicate_depends_on(self) -> "AgentTaskCreate":
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError("depends_on cannot list a task twice")
        return self


class AgentDependencyCreate(_AgentWrite):
    depends_on_task_id: UUID = Field(
        description="The user's task that must be finished first."
    )


class AgentTaskUpdate(_AgentUpdate):
    NOT_NULLABLE: ClassVar[frozenset[str]] = frozenset(
        {
            "title",
            "estimate_hours",
            "status",
            "priority",
            "work_type",
            "commitment",
            "goal_id",
        }
    )

    title: str | None = Field(default=None, min_length=1, max_length=200)
    estimate_hours: Hours | None = None
    due_date: DueDate = None
    status: TaskStatus | None = None
    priority: Priority | None = Field(
        default=None, description="1 (highest) to 5 (lowest). Cannot be null."
    )
    work_type: WorkType | None = Field(default=None, description="Cannot be null.")
    commitment: Commitment | None = Field(
        default=None, description=COMMITMENT_DESCRIPTION
    )
    goal_id: UUID | None = Field(
        default=None, description="Move the task to another goal (destructive)."
    )

    @model_validator(mode="before")
    @classmethod
    def reject_former_text_fields(cls, data: Any) -> Any:
        if isinstance(data, dict) and FORMER_TASK_TEXT_FIELDS & data.keys():
            raise ValueError(FORMER_TASK_TEXT_FIELDS_DETAIL)
        return data


NOTE_SECTIONS = (
    "An item has two notes. The overview is what is true now (purpose, "
    "decisions, next steps): short, kept current, and what reads return by "
    "default. The log is what happened (work summaries, findings, how a "
    "decision was reached): it grows, and is read only on request."
)


class AgentNoteAppend(_AgentWrite):
    section: NoteSectionName = Field(
        default="log",
        description=(
            "Which note to add to. Leave it out for the log, where records of "
            "work belong; overview only when the text is part of what the "
            "item is (e.g. the body of a task you just created)."
        ),
    )
    content_markdown: str = Field(
        min_length=1,
        max_length=20000,
        description=(
            "Markdown added to the end of the note under a heading with your "
            "token name and today's date. Raw HTML is shown as text."
        ),
    )


class AgentNoteReplace(_AgentWrite):
    section: NoteSectionName = Field(
        default="overview",
        description=(
            "Which note to replace. Leave it out for the overview; log only "
            "when the user asks you to tidy the log."
        ),
    )
    expected_updated_at: datetime | None = Field(
        description=(
            f"{EXPECTED_UPDATED_AT_DESCRIPTION} It is the updated_at of the "
            "note of that section. Required; send null only when the item has "
            "no such note yet, which creates it."
        )
    )
    content_markdown: str = Field(
        max_length=100000,
        description=(
            "Markdown that becomes the whole note; an empty string empties it. "
            "Raw HTML is shown as text. "
            f"{NOTE_REPLACE_LOSES}"
        ),
    )


LOG_MINUTES_MAX = 24 * 60
LOG_COMMENT_MAX = 500


class AgentLogCreate(_AgentWrite):
    task_id: UUID
    actual_minutes: int = Field(
        gt=0,
        le=LOG_MINUTES_MAX,
        description=f"Minutes worked, 1 to {LOG_MINUTES_MAX}.",
    )
    comment: str | None = Field(
        default=None,
        max_length=LOG_COMMENT_MAX,
        description=(
            "What was done in this time, written so the user can read it later. "
            f"Up to {LOG_COMMENT_MAX} characters."
        ),
    )
