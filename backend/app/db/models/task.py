"""Task model — the operational panel's core entity (human vs AI agent)."""

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, OrgScopedMixin, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.agent import AgentRun


class TaskStatus(str, enum.Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    REVIEW = "review"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskPriority(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class AssigneeType(str, enum.Enum):
    HUMAN = "human"
    AGENT = "agent"


TASK_STATUSES: tuple[str, ...] = tuple(status.value for status in TaskStatus)
TASK_PRIORITIES: tuple[str, ...] = tuple(priority.value for priority in TaskPriority)


class Task(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_org_status", "org_id", "status"),
        Index("ix_tasks_org_assignee", "org_id", "assignee_type", "assignee_user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default=TaskStatus.TODO.value, nullable=False, index=True, server_default=TaskStatus.TODO.value
    )
    priority: Mapped[str] = mapped_column(
        String(20), default=TaskPriority.MEDIUM.value, nullable=False, server_default=TaskPriority.MEDIUM.value
    )

    assignee_type: Mapped[str] = mapped_column(
        String(10), default=AssigneeType.HUMAN.value, nullable=False, server_default=AssigneeType.HUMAN.value
    )
    assignee_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    # Linear synchronization (agents only act on Linear-labelled tasks)
    linear_issue_id: Mapped[str | None] = mapped_column(String(64), index=True)
    linear_team_key: Mapped[str | None] = mapped_column(String(64))
    agent_label_authorized: Mapped[bool] = mapped_column(default=False, nullable=False, server_default=sa.false())

    metadata_: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        default=dict,
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    agent_runs: Mapped[list["AgentRun"]] = relationship(
        primaryjoin="Task.id==AgentRun.task_id", viewonly=True
    )

    @property
    def is_agent_task(self) -> bool:
        return self.assignee_type == AssigneeType.AGENT.value

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Task {self.title!r} [{self.status}]>"


__all__ = [
    "TASK_PRIORITIES",
    "TASK_STATUSES",
    "AssigneeType",
    "Task",
    "TaskPriority",
    "TaskStatus",
]
