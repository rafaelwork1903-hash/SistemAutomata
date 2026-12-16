"""Notification endpoints — inbox, read state, push registration, admin send."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import TenantContext, get_tenant_context, require_admin
from app.db.models import (
    MobilePushDevice,
    Notification,
    NotificationPreference,
    PushSubscription,
)
from app.schemas import (
    MarkReadRequest,
    MobilePushDeviceCreate,
    MobilePushDeviceRead,
    NotificationList,
    NotificationPreferenceRead,
    NotificationPreferenceUpdate,
    NotificationRead,
    PushSubscribeRequest,
    SendNotificationRequest,
)
from app.services.notification_router import NotificationRouter

router = APIRouter(prefix="/notifications", tags=["notifications"])

_SAFE_DISPATCH_DETAILS = {
    "apns_not_configured",
    "channel_disabled",
    "expo_device_not_registered",
    "fcm_not_configured",
    "no gmail integration",
    "no push subscriptions",
    "no slack channel configured",
    "no slack integration",
    "push_failed",
    "quiet_hours_active",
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


@router.get("/preferences", response_model=NotificationPreferenceRead)
async def get_notification_preferences(
    context: TenantContext = Depends(get_tenant_context),
) -> NotificationPreferenceRead:
    """Return the caller's notification channel toggles and quiet hours."""
    pref = (
        await context.session.execute(
            select(NotificationPreference).where(
                NotificationPreference.org_id == context.org_id,
                NotificationPreference.user_id == context.user_id,
            )
        )
    ).scalar_one_or_none()
    if pref is None:
        return NotificationPreferenceRead.default_read()
    return NotificationPreferenceRead.from_preference(pref)


@router.put("/preferences", response_model=NotificationPreferenceRead)
async def update_notification_preferences(
    payload: NotificationPreferenceUpdate,
    context: TenantContext = Depends(get_tenant_context),
) -> NotificationPreferenceRead:
    """Upsert the caller's notification preferences within the active organization."""
    pref = (
        await context.session.execute(
            select(NotificationPreference).where(
                NotificationPreference.org_id == context.org_id,
                NotificationPreference.user_id == context.user_id,
            )
        )
    ).scalar_one_or_none()
    if pref is None:
        pref = NotificationPreference(
            org_id=context.org_id,
            user_id=context.user_id,
            channels_enabled=dict(payload.channels_enabled),
            quiet_hours_enabled=bool(payload.quiet_hours_enabled),
            quiet_start=payload.quiet_start,
            quiet_end=payload.quiet_end,
            timezone=payload.timezone,
            bypass_critical_hitl=bool(payload.bypass_critical_hitl),
        )
        context.session.add(pref)
    else:
        pref.channels_enabled = dict(payload.channels_enabled)
        pref.quiet_hours_enabled = bool(payload.quiet_hours_enabled)
        pref.quiet_start = payload.quiet_start
        pref.quiet_end = payload.quiet_end
        pref.timezone = payload.timezone
        pref.bypass_critical_hitl = bool(payload.bypass_critical_hitl)
    await context.session.flush()
    await context.session.refresh(pref)
    return NotificationPreferenceRead.from_preference(pref)


@router.get("/devices", response_model=list[MobilePushDeviceRead])
async def list_mobile_push_devices(
    context: TenantContext = Depends(get_tenant_context),
) -> list[MobilePushDeviceRead]:
    """List mobile push devices registered by the caller in the active org."""
    result = await context.session.execute(
        select(MobilePushDevice)
        .where(
            MobilePushDevice.org_id == context.org_id,
            MobilePushDevice.user_id == context.user_id,
        )
        .order_by(MobilePushDevice.created_at.desc())
    )
    return [MobilePushDeviceRead.from_device(device) for device in result.scalars()]


@router.post(
    "/devices",
    response_model=MobilePushDeviceRead,
    status_code=status.HTTP_201_CREATED,
)
async def register_mobile_push_device(
    payload: MobilePushDeviceCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> MobilePushDeviceRead:
    """Register or reactivate a mobile push token (upsert by org + token)."""
    existing = (
        await context.session.execute(
            select(MobilePushDevice).where(
                MobilePushDevice.org_id == context.org_id,
                MobilePushDevice.token == payload.token,
            )
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if existing is not None:
        existing.user_id = context.user_id
        existing.platform = payload.platform
        existing.device_name = payload.device_name
        existing.app_version = payload.app_version
        existing.is_active = True
        existing.last_seen_at = now
        await context.session.flush()
        await context.session.refresh(existing)
        return MobilePushDeviceRead.from_device(existing)

    device = MobilePushDevice(
        org_id=context.org_id,
        user_id=context.user_id,
        platform=payload.platform,
        token=payload.token,
        device_name=payload.device_name,
        app_version=payload.app_version,
        is_active=True,
        last_seen_at=now,
    )
    context.session.add(device)
    await context.session.flush()
    await context.session.refresh(device)
    return MobilePushDeviceRead.from_device(device)


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mobile_push_device(
    device_id: uuid.UUID,
    context: TenantContext = Depends(get_tenant_context),
) -> None:
    """Revoke/remove a caller's mobile push device inside the active organization."""
    device = await context.session.get(MobilePushDevice, device_id)
    if (
        device is None
        or device.org_id != context.org_id
        or device.user_id != context.user_id
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    await context.session.delete(device)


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
