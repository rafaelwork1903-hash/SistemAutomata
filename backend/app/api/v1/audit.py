"""Audit & compliance endpoints (admin-only, RLS + explicit org_id)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.deps import TenantContext, require_admin
from app.schemas.audit import (
    AuditActorType,
    AuditExportFormat,
    AuditLogPage,
    AuditLogRead,
    AuditSummaryRead,
)
from app.services.audit_query_service import AuditQueryService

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


__all__ = ["router"]
