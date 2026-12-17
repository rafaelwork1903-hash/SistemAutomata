"""Organization & membership endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import TenantContext, get_tenant_context, require_admin, require_member
from app.core.rbac import ROLE_NAMES, Role
from app.db.models import PLAN_NAMES, ActorType, Membership, Organization, User
from app.db.session import set_rls_user
from app.schemas import (
    DigestConfigRead,
    DigestConfigUpdate,
    MemberInvite,
    MembershipDetailed,
    MembershipUpdate,
    OrganizationCreate,
    OrganizationRead,
    OrganizationUpdate,
    SentinelConfigRead,
    SentinelConfigUpdate,
    SentinelRunSummaryRead,
)
from app.schemas.organization import DEFAULT_DIGEST_CHANNELS
from app.services.audit_service import record_audit
from app.services.digest_service import DigestService
from app.services.sentinel_service import SentinelService

router = APIRouter(prefix="/orgs", tags=["organizations"])


def _normalize_digest_config(org: Organization) -> DigestConfigRead:
    org_settings = org.settings if isinstance(org.settings, dict) else {}
    raw = org_settings.get("digest") if isinstance(org_settings.get("digest"), dict) else {}
    enabled = raw.get("enabled") is True
    raw_frequency = str(raw.get("frequency") or "daily").lower()
    frequency = raw_frequency if raw_frequency in ("daily", "weekly") else "daily"
    raw_channels = raw.get("channels")
    if isinstance(raw_channels, list):
        channels = [
            ch
            for ch in dict.fromkeys(str(item).strip().lower() for item in raw_channels)
            if ch in ("in_app", "email", "slack")
        ]
    else:
        channels = list(DEFAULT_DIGEST_CHANNELS)
    last_sent = raw.get("last_sent_at")
    return DigestConfigRead(
        enabled=enabled,
        frequency=frequency,  # type: ignore[arg-type]
        channels=channels,  # type: ignore[arg-type]
        last_sent_at=str(last_sent) if last_sent else None,
    )


async def _current_org(context: TenantContext) -> Organization:
    org = await context.session.get(Organization, context.org_id)
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return org


@router.post("", response_model=OrganizationRead, status_code=status.HTTP_201_CREATED)
async def create_organization(
    payload: OrganizationCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> OrganizationRead:
    """Create a new organization; the caller becomes its OWNER."""
    base_slug = (payload.slug or payload.name.lower().replace(" ", "-"))[:60]
    slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"
    if payload.plan not in PLAN_NAMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown plan")

    org = Organization(name=payload.name, slug=slug, plan=payload.plan)
    context.session.add(org)
    await context.session.flush()
    # Membership insert needs the user-identity RLS context (WITH CHECK).
    await set_rls_user(context.session, str(context.user_id))
    context.session.add(
        Membership(org_id=org.id, user_id=context.user_id, role=Role.OWNER.name, is_default=False)
    )
    return OrganizationRead.model_validate(org)


@router.get("/current", response_model=OrganizationRead)
async def current_organization(context: TenantContext = Depends(require_member)) -> OrganizationRead:
    return OrganizationRead.model_validate(await _current_org(context))


@router.patch("/current", response_model=OrganizationRead)
async def update_organization(
    payload: OrganizationUpdate,
    context: TenantContext = Depends(require_admin),
) -> OrganizationRead:
    org = await _current_org(context)
    data = payload.model_dump(exclude_unset=True)
    if "plan" in data and data["plan"] not in PLAN_NAMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown plan")
    if "settings" in data and data["settings"] is not None:
        org.settings = {**org.settings, **data.pop("settings")}
    for field, value in data.items():
        if value is not None:
            setattr(org, field, value)
    return OrganizationRead.model_validate(org)


@router.get("/digest/config", response_model=DigestConfigRead)
async def get_digest_config(
    context: TenantContext = Depends(require_admin),
) -> DigestConfigRead:
    """Return normalized scheduled-digest settings for the current organization."""
    org = await _current_org(context)
    return _normalize_digest_config(org)


@router.patch("/digest/config", response_model=DigestConfigRead)
async def update_digest_config(
    payload: DigestConfigUpdate,
    context: TenantContext = Depends(require_admin),
) -> DigestConfigRead:
    """Update scheduled-digest settings (new top-level JSONB dict) and record AuditLog."""
    org = await _current_org(context)
    base_settings = dict(org.settings) if isinstance(org.settings, dict) else {}
    prev_digest = base_settings.get("digest")
    new_digest = dict(prev_digest) if isinstance(prev_digest, dict) else {}
    new_digest["enabled"] = payload.enabled
    new_digest["frequency"] = payload.frequency
    new_digest["channels"] = list(payload.channels)
    # Reassign top-level dict so SQLAlchemy JSONB dirty tracking persists reliably (INC-011).
    org.settings = {**base_settings, "digest": new_digest}
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        actor_type=ActorType.USER.value,
        action="digest.config_updated",
        resource_type="organization",
        resource_id=org.id,
        data={
            "enabled": payload.enabled,
            "frequency": payload.frequency,
            "channels": list(payload.channels),
        },
    )
    await context.session.flush()
    return _normalize_digest_config(org)


@router.post("/digest/send", response_model=dict, status_code=status.HTTP_202_ACCEPTED)
async def send_org_digest(
    window_hours: int = Query(default=24, ge=1, le=168),
    channels: list[str] | None = Query(default=None),
    context: TenantContext = Depends(require_admin),
) -> dict:
    """Build and send an operational digest to this organization's admins."""
    service = DigestService(context.session, context.org_id)
    try:
        return await service.send_org_digest(
            channels=channels,
            window_hours=window_hours,
            actor_user_id=context.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/sentinel/config", response_model=SentinelConfigRead)
async def get_sentinel_config(
    context: TenantContext = Depends(require_admin),
) -> SentinelConfigRead:
    """Return normalized proactive Sentinel settings for the current organization."""
    service = SentinelService(context.session, context.org_id)
    try:
        return SentinelConfigRead(**await service.get_config())
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch("/sentinel/config", response_model=SentinelConfigRead)
async def update_sentinel_config(
    payload: SentinelConfigUpdate,
    context: TenantContext = Depends(require_admin),
) -> SentinelConfigRead:
    """Update proactive Sentinel settings and record an AuditLog event."""
    service = SentinelService(context.session, context.org_id)
    try:
        updated = await service.update_config(
            payload.model_dump(exclude_unset=True),
            actor_user_id=context.user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return SentinelConfigRead(**updated)


@router.post("/sentinel/run", response_model=SentinelRunSummaryRead)
async def run_sentinel_now(
    context: TenantContext = Depends(require_admin),
) -> SentinelRunSummaryRead:
    """Trigger an immediate Sentinel analysis sweep for the current organization."""
    service = SentinelService(context.session, context.org_id)
    try:
        summary = await service.run_analysis(actor_user_id=context.user_id, force_run=True)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return SentinelRunSummaryRead(**summary)


@router.get("/members", response_model=list[MembershipDetailed])
async def list_members(context: TenantContext = Depends(require_member)) -> list[MembershipDetailed]:
    result = await context.session.execute(
        select(Membership).where(Membership.org_id == context.org_id).order_by(Membership.created_at.asc())
    )
    members = result.scalars().unique().all()
    detailed = []
    for membership in members:
        user = await context.session.get(User, membership.user_id)
        detailed.append(
            MembershipDetailed(
                id=membership.id,
                org_id=membership.org_id,
                user_id=membership.user_id,
                role=membership.role,
                is_default=membership.is_default,
                created_at=membership.created_at,
                user_email=user.email if user else None,
                user_full_name=user.full_name if user else None,
            )
        )
    return detailed


@router.post("/members", response_model=MembershipDetailed, status_code=status.HTTP_201_CREATED)
async def invite_member(
    payload: MemberInvite,
    context: TenantContext = Depends(require_admin),
) -> MembershipDetailed:
    role = payload.role.upper()
    if role not in ROLE_NAMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown role")
    if Role.coerce(role) >= Role.OWNER and context.role != Role.OWNER.name:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only owners can grant owner role")

    user = (
        await context.session.execute(select(User).where(User.email == payload.email.lower()))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No user with that email; they must register first",
        )
    existing = (
        await context.session.execute(
            select(Membership).where(
                Membership.org_id == context.org_id, Membership.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Already a member")

    await set_rls_user(context.session, str(user.id))
    membership = Membership(
        org_id=context.org_id,
        user_id=user.id,
        role=role,
        invite_note=None,
    )
    context.session.add(membership)
    return MembershipDetailed(
        id=membership.id,
        org_id=membership.org_id,
        user_id=membership.user_id,
        role=membership.role,
        is_default=membership.is_default,
        created_at=membership.created_at,
        user_email=user.email,
        user_full_name=user.full_name,
    )


@router.patch("/members/{membership_id}", response_model=MembershipDetailed)
async def update_member_role(
    membership_id: uuid.UUID,
    payload: MembershipUpdate,
    context: TenantContext = Depends(require_admin),
) -> MembershipDetailed:
    role = payload.role.upper()
    if role not in ROLE_NAMES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown role")
    membership = await context.session.get(Membership, membership_id)
    if membership is None or membership.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found")
    if Role.coerce(role) >= Role.OWNER and context.role != Role.OWNER.name:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only owners can grant owner role")
    membership.role = role
    user = await context.session.get(User, membership.user_id)
    return MembershipDetailed(
        id=membership.id,
        org_id=membership.org_id,
        user_id=membership.user_id,
        role=membership.role,
        is_default=membership.is_default,
        created_at=membership.created_at,
        user_email=user.email if user else None,
        user_full_name=user.full_name if user else None,
    )


@router.delete("/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    membership_id: uuid.UUID,
    context: TenantContext = Depends(require_admin),
) -> None:
    membership = await context.session.get(Membership, membership_id)
    if membership is None or membership.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found")
    if membership.role == Role.OWNER.name:
        owners = (
            await context.session.execute(
                select(Membership).where(Membership.org_id == context.org_id, Membership.role == "OWNER")
            )
        ).scalars().all()
        if len(list(owners)) <= 1:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot remove the last owner")
    await context.session.delete(membership)


__all__ = ["router"]
