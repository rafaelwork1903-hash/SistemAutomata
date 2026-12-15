"""Enterprise SSO/OIDC configuration (admin) and public authorize/callback endpoints."""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TenantContext, require_admin
from app.core.config import settings
from app.db.session import get_db
from app.schemas.billing_sso import (
    SSOAuthorizeResponse,
    SSOCallbackResponse,
    SSOConfigRead,
    SSOConfigUpdate,
)
from app.services.sso_service import (
    SSOForbiddenDomainError,
    SSONotEnabledError,
    SSOProviderError,
    SSOService,
    SSOValidationError,
)

router = APIRouter(prefix="/sso", tags=["sso"])


@router.get("/config", response_model=SSOConfigRead)
async def get_sso_config(
    context: TenantContext = Depends(require_admin),
) -> SSOConfigRead:
    """Return the active organization's SSO configuration (secret masked, never plaintext)."""
    service = SSOService(context.session, context.org_id)
    try:
        data = await service.get_config_summary(context.org_id)
    except SSOValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return SSOConfigRead.model_validate(data)


@router.put("/config", response_model=SSOConfigRead)
async def update_sso_config(
    payload: SSOConfigUpdate,
    context: TenantContext = Depends(require_admin),
) -> SSOConfigRead:
    """Create or update Enterprise SSO configuration (Vault-encrypted secret + AuditLog)."""
    service = SSOService(context.session, context.org_id)
    try:
        data = await service.upsert_config(
            context.org_id,
            payload.model_dump(),
            actor_user_id=context.user_id,
        )
    except SSOValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return SSOConfigRead.model_validate(data)


@router.get("/{org_slug}/authorize", response_model=SSOAuthorizeResponse)
async def sso_authorize(
    org_slug: str,
    session: AsyncSession = Depends(get_db),
) -> SSOAuthorizeResponse:
    """Public OIDC authorize endpoint: returns a signed anti-CSRF ``state`` and authorize URL."""
    service = SSOService(session)
    try:
        data = await service.build_oidc_authorize_url(org_slug)
    except SSONotEnabledError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SSOValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return SSOAuthorizeResponse.model_validate(data)


@router.get("/{org_slug}/callback", response_model=SSOCallbackResponse)
async def sso_callback(
    org_slug: str,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    response_mode: Literal["redirect", "json"] = Query(default="redirect"),
    session: AsyncSession = Depends(get_db),
) -> SSOCallbackResponse | RedirectResponse:
    """Public OIDC callback: validates state/nonce, checks domains, and issues standard JWTs."""
    service = SSOService(session)
    try:
        result = await service.handle_oidc_callback(
            org_slug,
            code=code,
            state=state,
            error=error,
        )
    except SSOValidationError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SSOForbiddenDomainError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except SSONotEnabledError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SSOProviderError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    if response_mode == "json":
        return SSOCallbackResponse.model_validate(result)

    # Never put raw JWT tokens in query parameters (avoids proxy/browser history leaks).
    frontend = settings.frontend_base_url.rstrip("/")
    safe_slug = quote(str(result["org_slug"]), safe="")
    redirect_url = f"{frontend}/login#sso_status=ok&org={safe_slug}"
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)


__all__ = ["router"]
