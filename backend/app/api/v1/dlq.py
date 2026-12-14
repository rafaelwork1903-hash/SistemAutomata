"""Dead-letter queue administration endpoints (authenticated, admin-only).

Lists failed webhook deliveries, enables manual retry and manual discard.
Every operation enforces ``require_admin`` (RBAC, INC-005) and filters
explicitly by ``org_id`` (defense in depth on top of RLS).
"""

import uuid
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TenantContext, require_admin
from app.db.models import WebhookDelivery
from app.services.webhook_dlq import WebhookDeliveryNotFound, WebhookDLQService

router = APIRouter(prefix="/webhooks/dlq", tags=["webhooks-dlq"])

RetryProcessor = Callable[[WebhookDelivery], Awaitable[None]]


def default_processor_factory(session: AsyncSession, org_id: str) -> RetryProcessor:
    """Build the replay callable for one tenant session (used by API and ARQ cron)."""

    async def _reprocess(delivery: WebhookDelivery) -> None:
        from app.api.v1.webhooks import replay_webhook_delivery

        await replay_webhook_delivery(session, org_id, delivery)

    return _reprocess


@router.get("", response_model=dict)
async def list_dlq(
    status_filter: str | None = Query(default=None, alias="status"),
    provider: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    context: TenantContext = Depends(require_admin),
) -> dict:
    """List this organization's webhook deliveries (newest first, admin only)."""
    service = WebhookDLQService(context.session, context.org_id)
    items, total = await service.list_deliveries(
        status=status_filter, provider=provider, offset=offset, limit=limit
    )
    return {
        "items": [
            {
                "id": str(d.id),
                "provider": d.provider,
                "event_type": d.event_type,
                "endpoint_path": d.endpoint_path,
                "status": d.status,
                "attempts": d.attempts,
                "max_attempts": d.max_attempts,
                "next_retry_at": d.next_retry_at.isoformat() if d.next_retry_at else None,
                "last_error": d.last_error,
                "processed_at": d.processed_at.isoformat() if d.processed_at else None,
                "created_at": d.created_at.isoformat(),
            }
            for d in items
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.post("/{delivery_id}/retry", response_model=dict, status_code=status.HTTP_202_ACCEPTED)
async def retry_dlq(
    delivery_id: uuid.UUID = Path(...),
    context: TenantContext = Depends(require_admin),
) -> dict:
    """Re-execute one delivery once via the default processor (admin only)."""
    service = WebhookDLQService(context.session, context.org_id)
    processor = default_processor_factory(context.session, str(context.org_id))
    try:
        delivery = await service.retry_delivery(
            delivery_id, processor, actor_user_id=context.user_id
        )
    except WebhookDeliveryNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "id": str(delivery.id),
        "status": delivery.status,
        "attempts": delivery.attempts,
        "next_retry_at": delivery.next_retry_at.isoformat() if delivery.next_retry_at else None,
        "processed_at": delivery.processed_at.isoformat() if delivery.processed_at else None,
        "last_error": delivery.last_error,
    }


@router.delete("/{delivery_id}", status_code=status.HTTP_204_NO_CONTENT)
async def discard_dlq(
    delivery_id: uuid.UUID = Path(...),
    context: TenantContext = Depends(require_admin),
) -> None:
    """Drop one delivery from the queue (manual discard, admin only)."""
    service = WebhookDLQService(context.session, context.org_id)
    try:
        await service.discard_delivery(delivery_id, actor_user_id=context.user_id)
    except WebhookDeliveryNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


__all__ = ["default_processor_factory", "router"]
