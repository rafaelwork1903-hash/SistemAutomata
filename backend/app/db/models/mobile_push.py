"""Mobile push device tokens and per-user notification preferences (quiet hours)."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgScopedMixin, TimestampMixin


class MobilePushPlatform(str, enum.Enum):
    EXPO = "expo"
    FCM = "fcm"
    APNS = "apns"


MOBILE_PUSH_PLATFORMS: tuple[str, ...] = tuple(p.value for p in MobilePushPlatform)

DEFAULT_CHANNELS_ENABLED: dict[str, bool] = {
    "in_app": True,
    "email": True,
    "slack": True,
    "push": True,
}


def default_channels_enabled() -> dict[str, bool]:
    """Fresh default dict per row for SQLAlchemy ``default`` factory."""
    return dict(DEFAULT_CHANNELS_ENABLED)


class MobilePushDevice(OrgScopedMixin, TimestampMixin, Base):
    """Registered mobile push endpoint (Expo Push, FCM, or APNs) scoped by org + user."""

    __tablename__ = "mobile_push_devices"
    __table_args__ = (
        UniqueConstraint("org_id", "token", name="uq_mobile_push_devices_org_token"),
        Index("ix_mobile_push_devices_org_user_active", "org_id", "user_id", "is_active"),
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
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    token: Mapped[str] = mapped_column(Text, nullable=False)
    device_name: Mapped[str | None] = mapped_column(String(120))
    app_version: Mapped[str | None] = mapped_column(String(40))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, server_default=sa.true()
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MobilePushDevice platform={self.platform!r} active={self.is_active}>"


class NotificationPreference(OrgScopedMixin, TimestampMixin, Base):
    """Per-user, per-organization channel toggles and quiet-hours schedule."""

    __tablename__ = "notification_preferences"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_notification_preferences_org_user"),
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
    channels_enabled: Mapped[dict] = mapped_column(
        JSONB,
        default=default_channels_enabled,
        nullable=False,
        server_default=sa.text(
            '\'{"in_app": true, "email": true, "slack": true, "push": true}\'::jsonb'
        ),
    )
    quiet_hours_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=sa.false()
    )
    quiet_start: Mapped[str] = mapped_column(
        String(5), default="22:00", nullable=False, server_default="22:00"
    )
    quiet_end: Mapped[str] = mapped_column(
        String(5), default="08:00", nullable=False, server_default="08:00"
    )
    timezone: Mapped[str] = mapped_column(
        String(64), default="UTC", nullable=False, server_default="UTC"
    )
    bypass_critical_hitl: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, server_default=sa.true()
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<NotificationPreference user={self.user_id} quiet={self.quiet_hours_enabled}>"
        )


__all__ = [
    "DEFAULT_CHANNELS_ENABLED",
    "MOBILE_PUSH_PLATFORMS",
    "MobilePushDevice",
    "MobilePushPlatform",
    "NotificationPreference",
    "default_channels_enabled",
]
