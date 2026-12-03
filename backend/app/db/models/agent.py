"""Agent models — LLM agent runs controlled by Linear labels + HITL gate."""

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
    from app.db.models.task import Task


class AgentRunStatus(str, enum.Enum):
    QUEUED = "queued"
    PLANNING = "planning"
    EXECUTING = "executing"
    WAITING_APPROVAL = "waiting_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepKind(str, enum.Enum):
    THOUGHT = "thought"
    ACTION = "action"
    OBSERVATION = "observation"
    TOOL_CALL = "tool_call"
    OUTPUT = "output"


AGENT_RUN_STATUSES: tuple[str, ...] = tuple(status.value for status in AgentRunStatus)


class AgentRun(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_org_status", "org_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(
        String(24), default=AgentRunStatus.QUEUED.value, nullable=False, server_default=AgentRunStatus.QUEUED.value
    )
    provider: Mapped[str] = mapped_column(String(30), default="openai", nullable=False, server_default="openai")
    model: Mapped[str] = mapped_column(String(80), default="", nullable=False, server_default="")
    system_prompt: Mapped[str | None] = mapped_column(Text)
    goal: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    output: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    token_usage: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    linear_issue_id: Mapped[str | None] = mapped_column(String(64), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    task: Mapped["Task"] = relationship(viewonly=True)
    steps: Mapped[list["AgentRunStep"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentRunStep.seq",
        lazy="selectin",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AgentRun {self.id} [{self.status}] {self.provider}/{self.model}>"


class AgentRunStep(OrgScopedMixin, Base):
    __tablename__ = "agent_run_steps"
    __table_args__ = (Index("ix_agent_run_steps_run_seq", "run_id", "seq"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq: Mapped[int] = mapped_column(default=0, nullable=False, server_default=sa.text("0"))
    kind: Mapped[str] = mapped_column(String(20), default=StepKind.THOUGHT.value, server_default=StepKind.THOUGHT.value)
    name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    input: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    output: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(
        String(20), default=AgentRunStatus.EXECUTING.value, nullable=False, server_default=AgentRunStatus.EXECUTING.value
    )

    run: Mapped[AgentRun] = relationship(back_populates="steps", viewonly=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AgentRunStep #{self.seq} {self.kind}:{self.name}>"


__all__ = [
    "AGENT_RUN_STATUSES",
    "AgentRun",
    "AgentRunStatus",
    "AgentRunStep",
    "StepKind",
]
