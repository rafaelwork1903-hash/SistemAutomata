"""SandboxRun model — ephemeral Docker sandbox execution audit trail."""

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgScopedMixin, TimestampMixin


class SandboxStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


SANDBOX_STATUSES: tuple[str, ...] = tuple(status.value for status in SandboxStatus)


class SandboxRun(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "sandbox_runs"
    __table_args__ = (
        Index("ix_sandbox_runs_org_status", "org_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tasks.id", ondelete="SET NULL"), index=True
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    image: Mapped[str] = mapped_column(String(200), nullable=False)
    repo_url: Mapped[str | None] = mapped_column(String(500))
    ref: Mapped[str | None] = mapped_column(String(120))
    commands: Mapped[list] = mapped_column(
        JSONB, default=list, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(24),
        default=SandboxStatus.PENDING.value,
        server_default=SandboxStatus.PENDING.value,
        nullable=False,
        index=True,
    )
    exit_code: Mapped[int | None] = mapped_column(Integer)
    stdout: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    stderr: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    truncated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.text("false"), nullable=False
    )
    container_name: Mapped[str | None] = mapped_column(String(120))
    timeout_seconds: Mapped[int] = mapped_column(
        Integer, default=120, server_default=sa.text("120"), nullable=False
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SandboxRun {self.id} [{self.status}] exit={self.exit_code}>"


__all__ = [
    "SANDBOX_STATUSES",
    "SandboxRun",
    "SandboxStatus",
]
