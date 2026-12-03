"""Notification schemas — multichannel inbox + Web Push registration."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import CHANNELS, Notification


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
    def from_notification(cls, notification: Notification) -> "NotificationRead":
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


__all__ = [
    "CHANNELS",
    "MarkReadRequest",
    "NotificationList",
    "NotificationRead",
    "PushSubscribeRequest",
    "SendNotificationRequest",
]
