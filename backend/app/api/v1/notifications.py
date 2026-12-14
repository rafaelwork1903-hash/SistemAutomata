"""Notification endpoints — inbox, read state, push registration, admin send."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import TenantContext, get_tenant_context, require_admin
from app.db.models import Notification, PushSubscription
from app.schemas import (
    MarkReadRequest,
    NotificationList,
    NotificationRead,
    PushSubscribeRequest,
    SendNotificationRequest,
)
from app.services.notification_router import NotificationRouter

router = APIRouter(prefix="/notifications", tags=["notifications"])

_SAFE_DISPATCH_DETAILS = {
    "no gmail integration",
    "no push subscriptions",
    "no slack channel configured",
    "no slack integration",
    "unknown_channel",
    "user_not_found",
    "vapid keys not configured",
}


@router.get("", response_model=NotificationList)
async def list_notifications(
    unread_only: bool = False,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    context: TenantContext = Depends(get_tenant_context),
) -> NotificationList:
    base = select(Notification).where(
        Notification.org_id == context.org_id,
        Notification.user_id == context.user_id,
    )
    total = (
        await context.session.execute(
            select(func.count()).select_from(Notification).where(
                Notification.org_id == context.org_id,
                Notification.user_id == context.user_id,
            )
        )
    ).scalar_one()
    unread = (
        await context.session.execute(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.org_id == context.org_id,
                Notification.user_id == context.user_id,
                Notification.read_at.is_(None),
            )
        )
    ).scalar_one()
    if unread_only:
        base = base.where(Notification.read_at.is_(None))
    result = await context.session.execute(
        base.order_by(Notification.created_at.desc()).offset(offset).limit(limit)
    )
    return NotificationList(
        items=[NotificationRead.from_notification(n) for n in result.scalars()],
        total=int(total),
        unread=int(unread),
    )


@router.post("/read", response_model=dict)
async def mark_read(
    payload: MarkReadRequest,
    context: TenantContext = Depends(get_tenant_context),
) -> dict:
    query = select(Notification).where(
        Notification.org_id == context.org_id,
        Notification.user_id == context.user_id,
        Notification.read_at.is_(None),
    )
    if payload.ids:
        query = query.where(Notification.id.in_(payload.ids))
    result = await context.session.execute(query)
    now = datetime.now(UTC)
    updated = 0
    for notification in result.scalars():
        notification.read_at = now
        updated += 1
    return {"updated": updated}


@router.post("/push/subscribe", status_code=status.HTTP_201_CREATED)
async def subscribe_push(
    payload: PushSubscribeRequest,
    context: TenantContext = Depends(get_tenant_context),
) -> dict:
    """Register a device endpoint for Web Push (VAPID)."""
    existing = (
        await context.session.execute(
            select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint)
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.p256dh = payload.keys.p256dh
        existing.auth = payload.keys.auth
        existing.user_agent = payload.user_agent
        return {"subscription_id": str(existing.id), "updated": True}

    subscription = PushSubscription(
        org_id=context.org_id,
        user_id=context.user_id,
        endpoint=payload.endpoint,
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
        user_agent=payload.user_agent,
    )
    context.session.add(subscription)
    await context.session.flush()
    return {"subscription_id": str(subscription.id), "updated": False}


@router.post("/test", status_code=status.HTTP_202_ACCEPTED)
async def test_notification(
    channels: list[str] = Query(default=["in_app", "push"]),
    context: TenantContext = Depends(get_tenant_context),
) -> dict:
    """Send a test notification to the caller, without duplicate channel effects."""
    service = NotificationRouter(context.session, context.org_id)
    results = await service.dispatch(
        user_id=context.user_id,
        title="SistemAutomata test notification",
        body="Your notification settings are working correctly.",
        category="test",
        data={"test": True},
        channels=list(dict.fromkeys(channels)),
    )
    dispatched = []
    for result in results:
        # Connector exceptions can contain credentials; expose only static router diagnostics.
        if result.detail in _SAFE_DISPATCH_DETAILS:
            detail = result.detail
        else:
            detail = None if result.ok else "dispatch_failed"
        dispatched.append({"channel": result.channel, "ok": result.ok, "detail": detail})
    return {"dispatched": dispatched}


@router.post("/send", status_code=status.HTTP_202_ACCEPTED)
async def send_notification(
    payload: SendNotificationRequest,
    context: TenantContext = Depends(require_admin),
) -> dict:
    """Direct multichannel send to one user (admin only)."""
    service = NotificationRouter(context.session, context.org_id)
    results = await service.dispatch(
        user_id=payload.user_id,
        title=payload.title,
        body=payload.body,
        category=payload.category,
        data=payload.data,
        task_id=payload.source_task_id,
        channels=payload.channels,
    )
    return {
        "dispatched": [
            {"channel": r.channel, "ok": r.ok, "detail": r.detail} for r in results
        ]
    }


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_notification(
    notification_id: uuid.UUID,
    context: TenantContext = Depends(get_tenant_context),
) -> None:
    notification = await context.session.get(Notification, notification_id)
    if notification is None or notification.user_id != context.user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    await context.session.delete(notification)


__all__ = ["router"]
