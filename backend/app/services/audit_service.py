"""Audit service — immutable tenant-scoped trail in ``audit_logs``."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ActorType, AuditLog


async def record_audit(
    session: AsyncSession,
    *,
    org_id: str | uuid.UUID,
    action: str,
    resource_type: str,
    resource_id: str | uuid.UUID | None = None,
    actor_user_id: str | uuid.UUID | None = None,
    actor_type: str = ActorType.USER.value,
    ip_address: str | None = None,
    data: dict[str, Any] | None = None,
    detail: str | None = None,
) -> AuditLog:
    """Append an immutable audit log entry inside the caller's tenant session."""
    entry = AuditLog(
        org_id=uuid.UUID(str(org_id)),
        actor_user_id=uuid.UUID(str(actor_user_id)) if actor_user_id else None,
        actor_type=actor_type,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        ip_address=ip_address,
        data=data or {},
        detail=detail,
    )
    session.add(entry)
    await session.flush()
    return entry


__all__ = ["record_audit"]
