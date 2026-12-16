"""Pydantic schemas for audit log querying, summary, and safe export."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AuditActorType = Literal["user", "agent", "system", "webhook"]
AuditExportFormat = Literal["csv", "json"]


class AuditLogRead(BaseModel):
    """Serialized immutable audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    actor_user_id: uuid.UUID | None = None
    actor_type: str
    action: str
    resource_type: str
    resource_id: str | None = None
    ip_address: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    detail: str | None = None
    created_at: datetime


class AuditLogPage(BaseModel):
    """Paginated response envelope for audit logs."""

    items: list[AuditLogRead]
    total: int
    limit: int
    offset: int


class AuditSummaryRead(BaseModel):
    """Aggregated counts of audit activity inside a time window."""

    window_hours: int = Field(ge=1, le=720)
    since: datetime
    total_events: int = Field(ge=0)
    by_action: dict[str, int]
    by_resource_type: dict[str, int]
    by_actor_type: dict[str, int]


__all__ = [
    "AuditActorType",
    "AuditExportFormat",
    "AuditLogPage",
    "AuditLogRead",
    "AuditSummaryRead",
]
