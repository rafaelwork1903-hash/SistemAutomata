"""Integration models — connector credentials + Web Push subscriptions."""

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgScopedMixin, TimestampMixin


class Provider(str, enum.Enum):
    LINEAR = "linear"
    GITHUB = "github"
    SLACK = "slack"
    GMAIL = "gmail"
    ODOO = "odoo"
    HTTP = "http"
    WEBPUSH = "webpush"
    MCP = "mcp"


PROVIDERS: tuple[str, ...] = tuple(provider.value for provider in Provider)


class IntegrationStatus(str, enum.Enum):
    CONNECTED = "connected"
    ERROR = "error"
    DISABLED = "disabled"


class Integration(OrgScopedMixin, TimestampMixin, Base):
    """One configured connector per organization.

    Secrets (API keys, tokens) live encrypted in the tenant vault:
    ``secret_envelope`` is produced by ``core.crypto.encrypt_secret``.
    """

    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_integrations_org_name"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    provider: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    secret_envelope: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default=IntegrationStatus.CONNECTED.value, nullable=False, server_default=IntegrationStatus.CONNECTED.value
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Integration {self.provider}:{self.name} [{self.status}]>"


class PushSubscription(TimestampMixin, Base):
    """A device registered for Web Push (VAPID); tenant-scoped via org_id."""

    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    p256dh: Mapped[str] = mapped_column(String(255), nullable=False)
    auth: Mapped[str] = mapped_column(String(255), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(Text)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PushSubscription user={self.user_id}>"


__all__ = [
    "PROVIDERS",
    "Integration",
    "IntegrationStatus",
    "Provider",
    "PushSubscription",
]
