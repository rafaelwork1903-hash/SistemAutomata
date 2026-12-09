"""Auth endpoints: register, login, refresh, me, org selection."""

import logging
import uuid
from datetime import UTC, datetime

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TenantContext, bearer_scheme, get_tenant_context
from app.core.config import settings
from app.core.rbac import Role
from app.core.security import (
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.models import Membership, Organization, User
from app.db.session import get_db, set_rls_user
from app.schemas import (
    LoginRequest,
    OrganizationRead,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserRead,
    UserUpdate,
)
from app.services.audit_service import record_audit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


def _issue_tokens(user: User, org_id: str | None, role: str | None) -> TokenPair:
    return TokenPair(
        access_token=create_access_token(str(user.id), org_id, role),
        refresh_token=create_refresh_token(str(user.id)),
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


async def _get_default_membership(session: AsyncSession, user_id: uuid.UUID) -> Membership | None:
    result = await session.execute(
        select(Membership)
        .where(Membership.user_id == user_id)
        .order_by(Membership.is_default.desc(), Membership.created_at.asc())
        .limit(1)
    )
    return result.scalar_one_or_none()


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, session: AsyncSession = Depends(get_db)) -> TokenPair:
    """Create user + first organization (as OWNER) and return tokens."""
    existing = (
        await session.execute(select(User).where(User.email == payload.email.lower()))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
    )
    session.add(user)
    await session.flush()

    base_slug = payload.org_name.lower().replace(" ", "-")
    slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"
    org = Organization(name=payload.org_name, slug=slug)
    session.add(org)
    await session.flush()

    # Membership WITH CHECK requires this user's RLS identity context.
    await set_rls_user(session, str(user.id))
    membership = Membership(
        org_id=org.id,
        user_id=user.id,
        role=Role.OWNER.name,
        is_default=True,
    )
    session.add(membership)
    await session.commit()

    return _issue_tokens(user, str(org.id), Role.OWNER.name)


@router.post("/login", response_model=TokenPair)
async def login(payload: LoginRequest, session: AsyncSession = Depends(get_db)) -> TokenPair:
    user = (
        await session.execute(select(User).where(User.email == payload.email.lower()))
    ).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account disabled")

    user.last_login_at = datetime.now(UTC)
    await set_rls_user(session, str(user.id))
    membership = await _get_default_membership(session, user.id)
    await session.commit()

    org_id = str(membership.org_id) if membership else None
    return _issue_tokens(user, org_id, membership.role if membership else None)


@router.post("/refresh", response_model=TokenPair)
async def refresh(payload: RefreshRequest, session: AsyncSession = Depends(get_db)) -> TokenPair:
    try:
        claims = decode_token(payload.refresh_token, TOKEN_TYPE_REFRESH)
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        ) from None

    user = await session.get(User, uuid.UUID(str(claims["sub"])))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive or missing")

    await set_rls_user(session, str(user.id))
    membership = await _get_default_membership(session, user.id)
    org_id = str(membership.org_id) if membership else None
    return _issue_tokens(user, org_id, membership.role if membership else None)


@router.get("/me", response_model=UserRead)
async def me(context: TenantContext = Depends(get_tenant_context)) -> UserRead:
    user = await context.session.get(User, context.user_id)
    assert user is not None  # guaranteed by deps
    return UserRead.model_validate(user)


@router.patch("/me", response_model=UserRead)
async def update_me(
    payload: UserUpdate,
    context: TenantContext = Depends(get_tenant_context),
) -> UserRead:
    user = await context.session.get(User, context.user_id)
    assert user is not None  # guaranteed by deps
    user.full_name = payload.full_name.strip()
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="user.profile_updated",
        resource_type="user",
        resource_id=user.id,
    )
    return UserRead.model_validate(user)


@router.get("/me/orgs", response_model=list[OrganizationRead])
async def my_organizations(context: TenantContext = Depends(get_tenant_context)) -> list[OrganizationRead]:
    """Organizations the caller belongs to (RLS user context grants this)."""
    await set_rls_user(context.session, context.user_id)
    result = await context.session.execute(
        select(Organization)
        .join(Membership, Membership.org_id == Organization.id)
        .where(Membership.user_id == context.user_id)
        .order_by(Organization.created_at.asc())
    )
    return [OrganizationRead.model_validate(org) for org in result.scalars()]


@router.post("/me/select-org", response_model=TokenPair)
async def select_organization(
    org_id: str,
    session: AsyncSession = Depends(get_db),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> TokenPair:
    """Issue a new token pair scoped to the chosen organization."""
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        claims = decode_token(credentials.credentials, "access")
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from None

    user = await session.get(User, uuid.UUID(str(claims["sub"])))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive or missing")

    await set_rls_user(session, str(user.id))
    try:
        org_uuid = uuid.UUID(org_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid org id") from exc
    membership = (
        await session.execute(
            select(Membership).where(Membership.user_id == user.id, Membership.org_id == org_uuid)
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this organization")

    return _issue_tokens(user, str(membership.org_id), membership.role)


__all__ = ["router"]
