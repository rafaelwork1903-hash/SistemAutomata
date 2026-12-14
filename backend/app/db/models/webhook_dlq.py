"""WebhookDelivery model — dead-letter queue for failed webhook processing.

Failed inbound webhook events (Linear, Slack, GitHub, workflow triggers) are
persisted here with safe headers only (never signatures, secrets or raw
tokens) and replayed with exponential backoff until they succeed or exhaust
``max_attempts`` and land in ``dead_letter``.
"""

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import DateTime, Index, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgScopedMixin, TimestampMixin


class WebhookDeliveryStatus(str, enum.Enum):
    PENDING = "pending"
    RETRYING = "retrying"
    SUCCEEDED = "succeeded"
    DEAD_LETTER = "dead_letter"


WEBHOOK_DELIVERY_PROVIDERS: tuple[str, ...] = ("linear", "slack", "github", "workflow")
WEBHOOK_DELIVERY_STATUSES: tuple[str, ...] = tuple(
    status.value for status in WebhookDeliveryStatus
)


class WebhookDelivery(OrgScopedMixin, TimestampMixin, Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        Index("ix_webhook_deliveries_retry_due", "org_id", "status", "next_retry_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="workflow", server_default="workflow")
    event_type: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    endpoint_path: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    # Safe headers only: content type, user agent, event names — never
    # signatures (X-Slack-Signature, X-Hub-Signature-256, X-Linear-Signature),
    # authorization, cookies or any raw credential.
    headers: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False, server_default=sa.text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(
        String(20),
        default=WebhookDeliveryStatus.PENDING.value,
        server_default=WebhookDeliveryStatus.PENDING.value,
        nullable=False,
        index=True,
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=sa.text("0"), nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, server_default=sa.text("5"), nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<WebhookDelivery {self.provider}/{self.event_type} {self.status} ({self.attempts}/{self.max_attempts})>"


__all__ = [
    "WEBHOOK_DELIVERY_PROVIDERS",
    "WEBHOOK_DELIVERY_STATUSES",
    "WebhookDelivery",
    "WebhookDeliveryStatus",
]
