"""Organization and Membership models."""

import enum
import uuid

import sqlalchemy as sa
from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.rbac import Role
from app.db.base import Base, OrgScopedMixin, TimestampMixin


class Plan(str, enum.Enum):
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


PLAN_NAMES: tuple[str, ...] = tuple(plan.value for plan in Plan)


class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    plan: Mapped[str] = mapped_column(
        String(20),
        default=Plan.FREE.value,
        nullable=False,
        server_default=Plan.FREE.value,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, server_default=sa.true())
    settings: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Organization {self.slug!r}>"


class Membership(OrgScopedMixin, TimestampMixin, Base):
    """Links a user to an organization with a hierarchical role."""

    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_memberships_org_user"),
        {"comment": "User-to-tenant membership with RBAC role"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(20), default=Role.MEMBER.name, nullable=False, server_default=Role.MEMBER.name)
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=sa.false()
    )
    invite_note: Mapped[str | None] = mapped_column(Text)

    organization: Mapped[Organization] = relationship(back_populates="memberships")

    @property
    def role_rank(self) -> int:
        return Role.coerce(self.role).value

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Membership org={self.org_id} user={self.user_id} role={self.role}>"


__all__ = ["PLAN_NAMES", "Membership", "Organization", "Plan"]
