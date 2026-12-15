"""OAuth2 API endpoints — provider authorization, callback and token refresh.

Endpoints:
* ``GET /api/v1/oauth/providers`` — lista proveedores configurados (admin).
* ``GET /api/v1/oauth/{provider}/authorize`` — URL de autorización OAuth2 (admin).
* ``GET /api/v1/oauth/{provider}/callback`` — callback del proveedor (público).
* ``POST /api/v1/oauth/{provider}/{integration_id}/refresh`` — refresca token (admin).

El callback es público porque lo invoca el proveedor OAuth2 tras la
autorización del usuario; la validación de ``state`` (anti-CSRF) protege
el flujo contra replay y manipulación.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse

from app.api.deps import TenantContext, require_admin
from app.core.config import settings
from app.services.oauth_service import OAUTH_PROVIDERS, OAuthService

router = APIRouter(prefix="/oauth", tags=["oauth"])


@router.get("/providers", response_model=list[dict])
async def list_oauth_providers(
    context: TenantContext = Depends(require_admin),
) -> list[dict]:
    """Lista proveedores OAuth2 con su estado de configuración (sin secretos)."""
    return OAuthService.list_providers()


@router.get("/{provider}/authorize", response_model=dict)
async def oauth_authorize(
    provider: str,
    name: str | None = Query(default=None),
    context: TenantContext = Depends(require_admin),
) -> dict:
    """Devuelve la URL de autorización OAuth2 con estado anti-CSRF firmado."""
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Proveedor OAuth2 no soportado")
    service = OAuthService(context.session, context.org_id)
    return await service.build_authorize_url(
        provider=provider,
        user_id=context.user_id,
        integration_name=name,
    )


@router.get("/{provider}/callback", response_model=None)
async def oauth_callback(
    provider: str,
    code: str | None = Query(default=None),
    state: str = Query(...),
    error: str | None = Query(default=None),
    response_mode: str = Query(default="redirect"),
) -> dict | RedirectResponse:
    """Callback público del proveedor OAuth2.

    Valida el ``state`` (anti-CSRF), intercambia el ``code`` por tokens y
    crea/actualiza la ``Integration`` con el token cifrado en el Vault.
    Nunca expone tokens en la respuesta ni en logs.
    """
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Proveedor OAuth2 no soportado")
    if response_mode not in ("redirect", "json"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="response_mode inválido")

    # Necesitamos una sesión para validar el state y crear la integración.
    # El callback es público: no hay TenantContext, así que abrimos una sesión
    # sin RLS y dejamos que OAuthService.handle_callback fije el contexto
    # del org desde el state firmado.
    from app.db.session import SessionLocal

    async with SessionLocal() as session:
        service = OAuthService(session, "00000000-0000-0000-0000-000000000000")
        try:
            integration = await service.handle_callback(
                provider=provider, code=code, state=state, error=error
            )
        except HTTPException:
            if response_mode == "json":
                raise
            return RedirectResponse(
                url=(
                    f"{settings.frontend_base_url}"
                    f"/settings/integrations?oauth_status=error&provider={provider}"
                    f"&reason=state_invalid"
                ),
                status_code=status.HTTP_302_FOUND,
            )

    frontend_base = settings.frontend_base_url

    if response_mode == "json":
        return {
            "id": str(integration.id),
            "provider": integration.provider,
            "name": integration.name,
            "status": integration.status,
            "oauth_account": (integration.config or {}).get("oauth_account", {}),
            "token_expires_at": (integration.config or {}).get("token_expires_at"),
        }

    return RedirectResponse(
        url=(
            f"{frontend_base}/settings/integrations"
            f"?oauth_status=connected&provider={provider}"
            f"&integration_id={integration.id}"
        ),
        status_code=status.HTTP_302_FOUND,
    )


@router.post("/{provider}/{integration_id}/refresh", response_model=dict)
async def oauth_refresh(
    provider: str,
    integration_id: str,
    context: TenantContext = Depends(require_admin),
) -> dict:
    """Refresca el token OAuth2 de una integración de la organización."""
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Proveedor OAuth2 no soportado")
    service = OAuthService(context.session, context.org_id)
    try:
        integration = await service.refresh_integration_token(integration_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    config = integration.config or {}
    return {
        "id": str(integration.id),
        "provider": integration.provider,
        "name": integration.name,
        "status": integration.status,
        "oauth_account": config.get("oauth_account", {}),
        "token_expires_at": config.get("token_expires_at"),
    }


__all__ = ["router"]
