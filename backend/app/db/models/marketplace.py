"""Workflow marketplace template model (Fase 3C)."""

from __future__ import annotations

import enum
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgScopedMixin, TimestampMixin
from app.db.models.workflow import TriggerType


class TemplateCategory(str, enum.Enum):
    OPERATIONS = "operations"
    ENGINEERING = "engineering"
    ERP = "erp"
    ALERTS = "alerts"
    CUSTOM = "custom"


TEMPLATE_CATEGORIES: tuple[str, ...] = tuple(category.value for category in TemplateCategory)


class WorkflowTemplate(OrgScopedMixin, TimestampMixin, Base):
    """Tenant-scoped reusable workflow template with versioning and strict RLS."""

    __tablename__ = "workflow_templates"
    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="uq_workflow_templates_org_slug"),
        Index("ix_workflow_templates_org_category", "org_id", "category"),
        Index("ix_workflow_templates_org_published", "org_id", "is_published"),
        {"comment": "Tenant-scoped workflow marketplace templates"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False, server_default="")
    category: Mapped[str] = mapped_column(
        String(32),
        default=TemplateCategory.CUSTOM.value,
        nullable=False,
        server_default=TemplateCategory.CUSTOM.value,
    )
    trigger_type: Mapped[str] = mapped_column(
        String(20),
        default=TriggerType.MANUAL.value,
        nullable=False,
        server_default=TriggerType.MANUAL.value,
    )
    tags: Mapped[list[str]] = mapped_column(
        JSONB, default=list, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    version: Mapped[str] = mapped_column(
        String(32), default="1.0.0", nullable=False, server_default="1.0.0"
    )
    definition: Mapped[dict] = mapped_column(
        JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    required_integrations: Mapped[list[str]] = mapped_column(
        JSONB, default=list, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    is_published: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, server_default=sa.true()
    )
    install_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, server_default=sa.text("0")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<WorkflowTemplate {self.slug!r} v{self.version} org={self.org_id}>"


__all__ = [
    "TEMPLATE_CATEGORIES",
    "TemplateCategory",
    "WorkflowTemplate",
]
