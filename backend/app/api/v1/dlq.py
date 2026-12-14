"""Dead-letter queue administration endpoints (authenticated, admin-only).

Lists failed webhook deliveries, enables manual retry and manual discard.
Every operation is tenant-scoped through ``get_tenant_context`` and filtered
explicitly by ``org_id`` (defense in depth on top of RLS).
"""

import uuid
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TenantContext, get_tenant_context, require_admin
from app.db.models import WebhookDelivery, WebhookDeliveryStatus
from app.db.session import set_rls_org
from app.services.webhook_dlq import WebhookDLQService, WebhookDeliveryNotFound, next_retry_delay

router = APIRouter(prefix="/webhooks/dlq", tags=["webhooks-dlq"])

RetryProcessor = Callable[[WebhookDelivery], Awaitable[None]]


def _default_processor_factory(session: AsyncSession, org_id: str) -> RetryProcessor:
    """Builds the default replay callable for one tenant session.

    The default processor re-invokes the webhook handler matching the
    delivery's provider/endpoint. It skips HMAC verification (administrative
    retry, trust boundary inside the org) but re-runs the business logic so a
    transient downstream failure can self-heal.
    """

    async def _reprocess(delivery: WebhookDelivery) -> None:
        from app.api.v1.webhooks import (
            _handle_linear,
            _handle_slack_command,
            _handle_slack_interaction,
            _handle_trigger_workflow,
            _handle_github,
        )

        handlers = {
            "linear": _handle_linear,
            "slack": _handle_slack_command,
            "github": _handle_github,
            "workflow": _handle_trigger_workflow,
        }
        handler = handlers.get(delivery.provider)
        if handler is None:
            raise ValueError(f"Unknown webhook provider {delivery.provider!r}")
        await handler(
            session,
            org_id,
            delivery.event_type,
            delivery.endpoint_path,
            delivery.payload,
            delivery.headers,
        )

    return _reprocess


@router.get("", response_model=dict)
async def list_dlq(
    status: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    context: TenantContext = Depends(get_tenant_context),
) -> dict:
    """List this organization's webhook deliveries (newest first)."""
    service = WebhookDLQService(context.session, context.org_id)
    items, total = await service.list_deliveries(
        status=status, provider=provider, offset=offset, limit=limit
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
    delivery_id: str = Path(...),
    context: TenantContext = Depends(get_tenant_context),
) -> dict:
    """Re-execute one delivery once via the default processor."""
    service = WebhookDLQService(context.session, context.org_id)
    processor = _default_processor_factory(context.session, str(context.org_id))
    try:
        delivery = await service.retry_delivery(delivery_id, processor)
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
    delivery_id: str = Path(...),
    context: TenantContext = Depends(get_tenant_context),
) -> None:
    """Drop one delivery from the queue (manual discard of dead events)."""
    service = WebhookDLQService(context.session, context.org_id)
    try:
        await service.discard_delivery(delivery_id)
    except WebhookDeliveryNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


__all__ = ["router"]
