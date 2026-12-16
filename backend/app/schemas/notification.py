"""Notification schemas — multichannel inbox, Web Push, Mobile Push, and preferences."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.connectors.mobile_push import mask_push_token
from app.db.models import (
    CHANNELS,
    DEFAULT_CHANNELS_ENABLED,
    MobilePushDevice,
    Notification,
    NotificationPreference,
)

MobilePushPlatformLiteral = Literal["expo", "fcm", "apns"]
_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_ALLOWED_CHANNELS = frozenset(DEFAULT_CHANNELS_ENABLED.keys())


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    channel: str
    category: str
    title: str
    body: str | None
    data: dict
    source_task_id: uuid.UUID | None
    delivery_status: str
    sent_at: datetime | None
    read_at: datetime | None
    created_at: datetime

    @classmethod
    def from_notification(cls, notification: Notification) -> NotificationRead:
        return cls.model_validate(notification)


class NotificationList(BaseModel):
    items: list[NotificationRead]
    total: int
    unread: int = 0


class MarkReadRequest(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list)  # empty → mark all


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscribeRequest(BaseModel):
    endpoint: str
    keys: PushKeys
    user_agent: str | None = None


class SendNotificationRequest(BaseModel):
    """Direct send (org admins) to a user across chosen channels."""

    user_id: uuid.UUID
    title: str = Field(min_length=1, max_length=300)
    body: str | None = None
    channels: list[str] = Field(default_factory=lambda: ["in_app"])
    category: str = "general"
    data: dict = Field(default_factory=dict)
    source_task_id: uuid.UUID | None = None


def _validate_hhmm(value: str) -> str:
    cleaned = value.strip()
    if not _HHMM_RE.match(cleaned):
        raise ValueError("Invalid time format; expected HH:MM (00:00..23:59)")
    return cleaned


class NotificationPreferenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channels_enabled: dict[str, bool]
    quiet_hours_enabled: bool
    quiet_start: str
    quiet_end: str
    timezone: str
    bypass_critical_hitl: bool
    updated_at: datetime | None = None

    @classmethod
    def default_read(cls) -> NotificationPreferenceRead:
        return cls(
            channels_enabled=dict(DEFAULT_CHANNELS_ENABLED),
            quiet_hours_enabled=False,
            quiet_start="22:00",
            quiet_end="08:00",
            timezone="UTC",
            bypass_critical_hitl=True,
            updated_at=None,
        )

    @classmethod
    def from_preference(cls, pref: NotificationPreference) -> NotificationPreferenceRead:
        merged = dict(DEFAULT_CHANNELS_ENABLED)
        if isinstance(pref.channels_enabled, dict):
            for key in DEFAULT_CHANNELS_ENABLED:
                if key in pref.channels_enabled:
                    merged[key] = bool(pref.channels_enabled[key])
        return cls(
            channels_enabled=merged,
            quiet_hours_enabled=bool(pref.quiet_hours_enabled),
            quiet_start=pref.quiet_start,
            quiet_end=pref.quiet_end,
            timezone=pref.timezone,
            bypass_critical_hitl=bool(pref.bypass_critical_hitl),
            updated_at=pref.updated_at,
        )


class NotificationPreferenceUpdate(BaseModel):
    channels_enabled: dict[str, StrictBool] = Field(
        default_factory=lambda: dict(DEFAULT_CHANNELS_ENABLED)
    )
    quiet_hours_enabled: StrictBool = False
    quiet_start: str = "22:00"
    quiet_end: str = "08:00"
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    bypass_critical_hitl: StrictBool = True

    @field_validator("channels_enabled")
    @classmethod
    def _validate_channels(cls, value: dict[str, bool]) -> dict[str, bool]:
        unknown = set(value.keys()) - _ALLOWED_CHANNELS
        if unknown:
            raise ValueError(f"Unsupported notification channels: {sorted(unknown)}")
        merged = dict(DEFAULT_CHANNELS_ENABLED)
        for key, enabled in value.items():
            merged[key] = bool(enabled)
        return merged

    @field_validator("quiet_start", "quiet_end")
    @classmethod
    def _validate_quiet_times(cls, value: str) -> str:
        return _validate_hhmm(value)

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("timezone cannot be empty")
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown IANA timezone: {cleaned!r}") from exc
        return cleaned


class MobilePushDeviceCreate(BaseModel):
    platform: MobilePushPlatformLiteral
    token: str = Field(min_length=8, max_length=512)
    device_name: str | None = Field(default=None, max_length=120)
    app_version: str | None = Field(default=None, max_length=40)

    @field_validator("token")
    @classmethod
    def _validate_token(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 8 or any(ch.isspace() for ch in cleaned):
            raise ValueError("Push token must be at least 8 non-whitespace characters")
        return cleaned

    @field_validator("device_name", "app_version")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class MobilePushDeviceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    platform: str
    token_masked: str
    device_name: str | None = None
    app_version: str | None = None
    is_active: bool
    last_seen_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_device(cls, device: MobilePushDevice) -> MobilePushDeviceRead:
        return cls(
            id=device.id,
            org_id=device.org_id,
            user_id=device.user_id,
            platform=device.platform,
            token_masked=mask_push_token(device.token),
            device_name=device.device_name,
            app_version=device.app_version,
            is_active=device.is_active,
            last_seen_at=device.last_seen_at,
            created_at=device.created_at,
            updated_at=device.updated_at,
        )


__all__ = [
    "CHANNELS",
    "MarkReadRequest",
    "MobilePushDeviceCreate",
    "MobilePushDeviceRead",
    "MobilePushPlatformLiteral",
    "NotificationList",
    "NotificationPreferenceRead",
    "NotificationPreferenceUpdate",
    "NotificationRead",
    "PushSubscribeRequest",
    "SendNotificationRequest",
]
