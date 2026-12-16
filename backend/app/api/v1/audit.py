"""Audit & compliance endpoints (admin-only, RLS + explicit org_id)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.deps import TenantContext, require_admin
from app.core.config import settings
from app.db.models import ActorType, Organization
from app.schemas.audit import (
    AuditActorType,
    AuditExportFormat,
    AuditLogPage,
    AuditLogRead,
    AuditRetentionRead,
    AuditRetentionUpdate,
    AuditSummaryRead,
)
from app.services.audit_query_service import AuditQueryService, resolve_org_retention_days
from app.services.audit_service import record_audit

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/logs", response_model=AuditLogPage)
async def list_audit_logs(
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    actor_type: AuditActorType | None = Query(default=None),
    actor_user_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: TenantContext = Depends(require_admin),
) -> AuditLogPage:
    """List tenant-scoped audit log entries with combinable filters (admin only)."""
    service = AuditQueryService(context.session, context.org_id)
    items, total = await service.list_logs(
        action=action,
        resource_type=resource_type,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        search=search,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return AuditLogPage(
        items=[AuditLogRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/summary", response_model=AuditSummaryRead)
async def get_audit_summary(
    hours: int = Query(default=24, ge=1, le=720),
    context: TenantContext = Depends(require_admin),
) -> AuditSummaryRead:
    """Return aggregated audit counts for the active organization (admin only)."""
    service = AuditQueryService(context.session, context.org_id)
    try:
        summary = await service.get_summary(hours=hours)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return AuditSummaryRead.model_validate(summary)


@router.get("/export")
async def export_audit_logs(
    request: Request,
    fmt: AuditExportFormat = Query(default="csv"),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    actor_type: AuditActorType | None = Query(default=None),
    actor_user_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    max_rows: int = Query(default=5000, ge=1, le=5000),
    context: TenantContext = Depends(require_admin),
) -> Response:
    """Export audit log entries as sanitized CSV or JSON and record ``audit.exported``."""
    service = AuditQueryService(context.session, context.org_id)
    client_ip = request.client.host if request.client else None
    content, media_type, filename, _row_count = await service.export_logs(
        fmt=fmt,
        max_rows=max_rows,
        action=action,
        resource_type=resource_type,
        actor_type=actor_type,
        actor_user_id=actor_user_id,
        search=search,
        date_from=date_from,
        date_to=date_to,
        exported_by_user_id=context.user_id,
        ip_address=client_ip,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/retention", response_model=AuditRetentionRead)
async def get_audit_retention(
    context: TenantContext = Depends(require_admin),
) -> AuditRetentionRead:
    """Return the active organization's audit log retention policy (admin only)."""
    org = await context.session.get(Organization, context.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    days = resolve_org_retention_days(
        org.settings, default_days=settings.default_audit_retention_days
    )
    return AuditRetentionRead(retention_days=days, auto_purge_enabled=days > 0)


@router.patch("/retention", response_model=AuditRetentionRead)
async def update_audit_retention(
    payload: AuditRetentionUpdate,
    context: TenantContext = Depends(require_admin),
) -> AuditRetentionRead:
    """Update the organization's audit retention policy and record an AuditLog entry."""
    org = await context.session.get(Organization, context.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

    days = int(payload.retention_days)
    base_settings = dict(org.settings or {})
    base_settings["audit_retention"] = {"retention_days": days}
    # Assign a fresh top-level dict so SQLAlchemy tracks the JSONB change (INC-011).
    org.settings = base_settings
    await context.session.flush()

    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        actor_type=ActorType.USER.value,
        action="audit.retention_updated",
        resource_type="organization",
        resource_id=str(org.id),
        data={"retention_days": days, "auto_purge_enabled": days > 0},
    )
    return AuditRetentionRead(retention_days=days, auto_purge_enabled=days > 0)


__all__ = ["router"]
