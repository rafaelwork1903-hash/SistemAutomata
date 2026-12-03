"""Shared FastAPI dependencies: auth context + RLS-bound tenant session."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import Role, role_at_least
from app.core.security import TOKEN_TYPE_ACCESS, decode_token
from app.db.models import Membership, User
from app.db.session import SessionLocal, set_rls_org, set_rls_user

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(slots=True)
class TenantContext:
    """Everything a handler needs: an RLS-bound session + auth claims."""

    session: AsyncSession
    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str
    email: str | None = None
    is_superuser: bool = False

    @property
    def auth(self) -> dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "org_id": str(self.org_id),
            "role": self.role,
        }


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


async def get_tenant_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AsyncIterator[TenantContext]:
    """Resolve the bearer token into a tenant-scoped, RLS-bound session.

    The transaction wraps the whole request: membership is verified with the
    user-identity RLS context, then the org context is bound for all
    subsequent queries (deny-by-default isolation).
    """
    if credentials is None or not credentials.credentials:
        raise _unauthorized()
    try:
        payload = decode_token(credentials.credentials, TOKEN_TYPE_ACCESS)
    except jwt.PyJWTError as exc:
        raise _unauthorized(f"Invalid token: {exc}") from exc

    subject = payload.get("sub")
    org_claim = payload.get("org_id")
    if not subject:
        raise _unauthorized("Token missing subject")
    if not org_claim:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token has no active organization; login again selecting an org",
        )

    async with SessionLocal() as session, session.begin():
        await set_rls_user(session, subject)
        user = await session.get(User, uuid.UUID(str(subject)))
        if user is None or not user.is_active:
            raise _unauthorized("User inactive or missing")

        if user.is_superuser:
            role = Role.OWNER.name
        else:
            membership = (
                await session.execute(
                    select(Membership).where(
                        Membership.user_id == user.id,
                        Membership.org_id == uuid.UUID(str(org_claim)),
                    )
                )
            ).scalar_one_or_none()
            if membership is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You are not a member of this organization",
                )
            role = membership.role

        await set_rls_org(session, org_claim)
        yield TenantContext(
            session=session,
            user_id=user.id,
            org_id=uuid.UUID(str(org_claim)),
            role=role,
            email=user.email,
            is_superuser=user.is_superuser,
        )


def require_role(minimum: str | Role):
    """Dependency factory: enforce a minimum hierarchical role."""

    async def _checker(context: TenantContext = Depends(get_tenant_context)) -> TenantContext:
        if not role_at_least(context.role, minimum):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role {Role.coerce(minimum).name} or higher",
            )
        return context

    return _checker


require_member = require_role(Role.MEMBER)
require_admin = require_role(Role.ADMIN)
require_owner = require_role(Role.OWNER)


__all__ = [
    "TenantContext",
    "bearer_scheme",
    "get_tenant_context",
    "require_admin",
    "require_member",
    "require_owner",
    "require_role",
]
