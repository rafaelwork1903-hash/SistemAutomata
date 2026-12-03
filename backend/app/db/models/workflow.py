"""Workflow models — visual DAG definitions and their executions."""

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, OrgScopedMixin, TimestampMixin


class TriggerType(str, enum.Enum):
    MANUAL = "manual"
    WEBHOOK = "webhook"
    SCHEDULE = "schedule"
    EVENT = "event"


class RunStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TRIGGER_TYPES: tuple[str, ...] = tuple(trigger.value for trigger in TriggerType)
RUN_STATUSES: tuple[str, ...] = tuple(status.value for status in RunStatus)


class Workflow(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "workflows"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    definition: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    trigger_type: Mapped[str] = mapped_column(
        String(20), default=TriggerType.MANUAL.value, nullable=False, server_default=TriggerType.MANUAL.value
    )
    webhook_token: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False, server_default=sa.true())
    version: Mapped[int] = mapped_column(default=1, nullable=False, server_default=sa.text("1"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    runs: Mapped[list["WorkflowRun"]] = relationship(
        back_populates="workflow", cascade="all, delete-orphan", viewonly=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Workflow {self.name!r} v{self.version}>"


class WorkflowRun(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (Index("ix_workflow_runs_org_status", "org_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), default=RunStatus.PENDING.value, nullable=False, server_default=RunStatus.PENDING.value
    )
    input: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    output: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    workflow: Mapped[Workflow] = relationship(viewonly=True)
    steps: Mapped[list["WorkflowRunStep"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="WorkflowRunStep.seq",
        lazy="selectin",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<WorkflowRun {self.id} [{self.status}]>"


class WorkflowRunStep(OrgScopedMixin, Base):
    __tablename__ = "workflow_run_steps"
    __table_args__ = (Index("ix_workflow_run_steps_run_seq", "run_id", "seq"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq: Mapped[int] = mapped_column(default=0, nullable=False, server_default=sa.text("0"))
    node_id: Mapped[str] = mapped_column(String(120), nullable=False)
    node_type: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=RunStatus.PENDING.value, nullable=False, server_default=RunStatus.PENDING.value
    )
    input: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    output: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(default=1, nullable=False, server_default=sa.text("1"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    run: Mapped[WorkflowRun] = relationship(back_populates="steps", viewonly=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<WorkflowRunStep node={self.node_id} [{self.status}]>"


__all__ = [
    "RUN_STATUSES",
    "TRIGGER_TYPES",
    "RunStatus",
    "TriggerType",
    "Workflow",
    "WorkflowRun",
    "WorkflowRunStep",
]
