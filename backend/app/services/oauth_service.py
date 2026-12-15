"""OAuth2 secure service — provider-aware OAuth2 flows for connectors.

Implements the complete OAuth2 authorization-code flow for GitHub, Slack,
Linear and Google/Gmail with:

* Anti-CSRF ``state`` as a purpose-bound JWT (``purpose="oauth_state"``)
  signed with the app JWT secret, carrying org_id, user_id, provider,
  integration_name and a single-use nonce.
* Nonce stored in Redis (``oauth:state:{nonce}``) with TTL, falling back to
  an in-memory store when Redis is unavailable (tests/dev without Redis).
* Atomic consumption of the nonce on callback (`GETDEL`/`pop`) to reject
  replays and manipulations (400 Bad Request).
* Encrypted token storage in the Vault: OAuth tokens are serialized to JSON
  and encrypted with ``encrypt_secret(org_id, ...)`` in
  ``Integration.secret_envelope`` — **never** plaintext in ``config`` nor
  exposed in API responses/logs.
* Backward-compatible ``extract_access_token()`` so existing connectors that
  read manual PATs/API keys keep working alongside OAuth2 tokens.

RLS contract (INC-004): every DB write binds ``app.current_org_id`` via
``set_rls_org`` and filters explicitly by ``org_id`` (defense in depth).
"""

from __future__ import annotations

import json
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import VaultError, decrypt_secret, encrypt_secret, extract_access_token
from app.core.security import (
    TOKEN_TYPE_OAUTH_STATE,
    create_oauth_state_token,
    decode_token,
)
from app.db.models import Integration, IntegrationStatus
from app.db.session import set_rls_org

logger = logging.getLogger(__name__)

# Providers that support OAuth2 authorization-code flow.
OAUTH_PROVIDERS: tuple[str, ...] = ("github", "slack", "linear", "gmail")

# Providers able to refresh an access token with a refresh_token.
OAUTH_REFRESHABLE: frozenset[str] = frozenset({"gmail", "linear", "slack"})

# Default OAuth2 scopes per provider (minimal, safe starting set).
OAUTH_DEFAULT_SCOPES: dict[str, list[str]] = {
    "github": ["repo", "read:user"],
    "slack": ["chat:write", "commands"],
    "linear": ["read", "write"],
    "gmail": ["https://www.googleapis.com/auth/gmail.send"],
}

# Provider-specific token endpoints.
OAUTH_TOKEN_URLS: dict[str, str] = {
    "github": "https://github.com/login/oauth/access_token",
    "slack": "https://slack.com/api/oauth.v2.access",
    "linear": "https://api.linear.app/oauth/token",
    "gmail": "https://oauth2.googleapis.com/token",
}

# Provider-specific authorize endpoints.
OAUTH_AUTHORIZE_URLS: dict[str, str] = {
    "github": "https://github.com/login/oauth/authorize",
    "slack": "https://slack.com/oauth/v2/authorize",
    "linear": "https://linear.app/oauth/authorize",
    "gmail": "https://accounts.google.com/o/oauth2/v2/auth",
}

# In-memory fallback for the anti-CSRF nonce when Redis is unavailable.
_nonce_store: dict[str, dict[str, Any]] = {}


def _is_redis_available() -> bool:
    return bool(settings.redis_url)


async def _store_nonce(nonce: str, ttl_seconds: int) -> None:
    """Store a single-use nonce with TTL (Redis preferred, memory fallback)."""
    ttl = max(int(ttl_seconds), 1)
    now_ts = datetime.now(UTC).timestamp()
    entry = {"created_at": now_ts, "expires_at": now_ts + ttl, "ttl_seconds": ttl}
    if _is_redis_available():
        try:
            redis = __import__("redis.asyncio", fromlist=["Redis"]).Redis.from_url(
                settings.redis_url, decode_responses=True
            )
            try:
                await redis.setex(
                    f"oauth:state:{nonce}",
                    ttl,
                    json.dumps(entry),
                )
            finally:
                await redis.aclose()
            return
        except Exception:
            logger.warning("Redis unavailable for OAuth nonce storage; using in-memory fallback", exc_info=True)
    _nonce_store[nonce] = entry


async def _consume_nonce(nonce: str) -> bool:
    """Atomically consume a nonce once. Returns True if it was valid and unexpired."""
    if _is_redis_available():
        try:
            redis = __import__("redis.asyncio", fromlist=["Redis"]).Redis.from_url(
                settings.redis_url, decode_responses=True
            )
            try:
                result = await redis.getdel(f"oauth:state:{nonce}")
                return result is not None
            finally:
                await redis.aclose()
        except Exception:
            logger.warning("Redis unavailable for OAuth nonce consumption; using in-memory fallback", exc_info=True)
    now_ts = datetime.now(UTC).timestamp()
    expired_keys = [k for k, v in _nonce_store.items() if float(v.get("expires_at", 0)) <= now_ts]
    for key in expired_keys:
        _nonce_store.pop(key, None)
    entry = _nonce_store.pop(nonce, None)
    return entry is not None and float(entry.get("expires_at", 0)) > now_ts


class OAuthError(Exception):
    """Raised for OAuth2 flow failures that should map to HTTP errors."""


class OAuthService:
    """Secure OAuth2 service for tenant-scoped connector integrations."""

    def __init__(self, session: Any, org_id: str | uuid.UUID | None = None):
        self.session = session
        self.org_id: uuid.UUID | None = uuid.UUID(str(org_id)) if org_id is not None else None

    # ------------------------------------------------------------------ catalog

    @staticmethod
    def list_providers() -> list[dict[str, Any]]:
        """Return provider metadata without exposing secrets."""
        configured = {
            "github": bool(settings.github_oauth_client_id and settings.github_oauth_client_secret),
            "slack": bool(settings.slack_oauth_client_id and settings.slack_oauth_client_secret),
            "linear": bool(settings.linear_oauth_client_id and settings.linear_oauth_client_secret),
            "gmail": bool(settings.google_oauth_client_id and settings.google_oauth_client_secret),
        }
        return [
            {
                "provider": provider,
                "authorize_url": OAUTH_AUTHORIZE_URLS[provider],
                "default_scopes": OAUTH_DEFAULT_SCOPES[provider],
                "supports_refresh": provider in OAUTH_REFRESHABLE,
                "configured": configured[provider],
            }
            for provider in OAUTH_PROVIDERS
        ]

    @staticmethod
    def _require_credentials(provider: str) -> None:
        client_id = OAuthService._client_id_for(provider)
        client_secret = OAuthService._client_secret_for(provider)
        if not client_id or not client_secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    f"OAuth2 no configurado para {provider}: faltan credenciales de aplicación "
                    f"en el servidor ({provider.upper()}_OAUTH_CLIENT_ID / {provider.upper()}_OAUTH_CLIENT_SECRET)"
                ),
            )

    @staticmethod
    def _client_id_for(provider: str) -> str:
        return {
            "github": settings.github_oauth_client_id,
            "slack": settings.slack_oauth_client_id,
            "linear": settings.linear_oauth_client_id,
            "gmail": settings.google_oauth_client_id,
        }[provider]

    @staticmethod
    def _client_secret_for(provider: str) -> str:
        return {
            "github": settings.github_oauth_client_secret,
            "slack": settings.slack_oauth_client_secret,
            "linear": settings.linear_oauth_client_secret,
            "gmail": settings.google_oauth_client_secret,
        }[provider]

    # ------------------------------------------------------------------ authorize URL

    async def build_authorize_url(
        self,
        provider: str,
        user_id: str | uuid.UUID,
        *,
        integration_name: str | None = None,
        scopes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Build the provider authorization URL with a signed, single-use ``state``."""
        if provider not in OAUTH_PROVIDERS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Proveedor OAuth2 no soportado: {provider!r}")
        if self.org_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Contexto de organización requerido")
        self._require_credentials(provider)

        user_id_str = str(user_id)
        nonce = secrets.token_urlsafe(32)
        await _store_nonce(nonce, settings.oauth_state_ttl_seconds)

        state_token = create_oauth_state_token(
            user_id=user_id_str,
            org_id=str(self.org_id),
            provider=provider,
            nonce=nonce,
            integration_name=integration_name,
        )

        client_id = self._client_id_for(provider)
        redirect_uri = f"{settings.oauth_redirect_base_url.rstrip('/')}/api/v1/oauth/{provider}/callback"
        scope_list = scopes or OAUTH_DEFAULT_SCOPES[provider]

        params: dict[str, str] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scope_list),
            "state": state_token,
        }

        if provider == "gmail":
            params["access_type"] = "offline"
            params["prompt"] = "consent"
            params["response_type"] = "code"
        elif provider == "linear":
            params["response_type"] = "code"

        from urllib.parse import urlencode

        authorize_url = f"{OAUTH_AUTHORIZE_URLS[provider]}?{urlencode(params)}"

        return {
            "provider": provider,
            "authorize_url": authorize_url,
            "state": state_token,
            "expires_in": settings.oauth_state_ttl_seconds,
        }

    # ------------------------------------------------------------------ callback

    async def handle_callback(
        self,
        provider: str,
        code: str | None,
        state: str,
        *,
        error: str | None = None,
    ) -> Integration:
        """Exchange the authorization code for tokens and create/update the Integration."""
        if provider not in OAUTH_PROVIDERS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Proveedor OAuth2 no soportado: {provider!r}")

        # Provider error takes precedence.
        if error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El proveedor {provider} rechazó la autorización: {error}",
            )
        if not code:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Falta el código de autorización (code)")

        # Validate the signed state JWT.
        try:
            claims = decode_token(state, expected_type=TOKEN_TYPE_OAUTH_STATE)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="State inválido o expirado") from exc

        if claims.get("provider") != provider:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="State no coincide con el proveedor")
        raw_state_org = claims.get("org_id")
        try:
            state_org_id = uuid.UUID(str(raw_state_org))
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="State sin organización válida"
            ) from exc
        if self.org_id is not None and state_org_id != self.org_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="State no pertenece a esta organización")
        target_org_id = self.org_id or state_org_id
        self.org_id = target_org_id

        nonce = claims.get("nonce")
        if not nonce or not await _consume_nonce(nonce):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="State ya consumido o inexistente (replay)")

        user_id_str = str(claims.get("sub") or "")
        integration_name = claims.get("integration_name")

        # Exchange code for tokens.
        token_data = await self._exchange_code_for_tokens(provider, code)

        # Bind RLS context before touching the DB (INC-004).
        await set_rls_org(self.session, target_org_id)

        access_token = str(token_data.get("access_token") or "")
        if not access_token:
            raise OAuthError(f"{provider} no devolvió access_token")
        refresh_token = token_data.get("refresh_token")
        token_type = token_data.get("token_type", "Bearer")
        scope = str(token_data.get("scope") or "")
        expires_in = token_data.get("expires_in")

        token_payload: dict[str, Any] = {
            "access_token": access_token,
            "token_type": token_type,
            "scope": scope,
        }
        if refresh_token:
            token_payload["refresh_token"] = refresh_token
        if expires_in is not None:
            token_payload["expires_at"] = (
                datetime.now(UTC) + timedelta(seconds=int(expires_in))
            ).isoformat()

        oauth_account: dict[str, Any] = {
            k: v
            for k, v in token_data.items()
            if k in ("login", "id", "email", "team_id", "team_name", "user_id", "scope")
            and v is not None
        }
        if isinstance(token_data.get("team"), dict):
            if token_data["team"].get("id"):
                oauth_account.setdefault("team_id", token_data["team"]["id"])
            if token_data["team"].get("name"):
                oauth_account.setdefault("team_name", token_data["team"]["name"])
        if isinstance(token_data.get("authed_user"), dict) and token_data["authed_user"].get("id"):
            oauth_account.setdefault("user_id", token_data["authed_user"]["id"])

        name = integration_name or f"{provider.title()} OAuth"
        now = datetime.now(UTC)

        scopes_parsed = [s for s in scope.replace(",", " ").split() if s]
        config: dict[str, Any] = {
            "auth_mode": "oauth2",
            "scopes": scopes_parsed or OAUTH_DEFAULT_SCOPES[provider],
            "token_expires_at": token_payload.get("expires_at"),
            "oauth_account": oauth_account,
        }

        existing = (
            await self.session.execute(
                select(Integration).where(
                    Integration.org_id == target_org_id,
                    Integration.provider == provider,
                    Integration.name == name,
                )
            )
        ).scalar_one_or_none()

        if existing is not None:
            integration = existing
            integration.config = {**(integration.config or {}), **config}
            integration.secret_envelope = encrypt_secret(str(target_org_id), json.dumps(token_payload))
            integration.status = IntegrationStatus.CONNECTED.value
            integration.last_error = None
            integration.last_checked_at = now
        else:
            integration = Integration(
                org_id=target_org_id,
                provider=provider,
                name=name,
                config=config,
                secret_envelope=encrypt_secret(str(target_org_id), json.dumps(token_payload)),
                status=IntegrationStatus.CONNECTED.value,
                last_error=None,
                last_checked_at=now,
                created_by=uuid.UUID(user_id_str) if user_id_str else None,
            )
            self.session.add(integration)

        await self.session.flush()

        from app.services.audit_service import record_audit

        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=uuid.UUID(user_id_str) if user_id_str else None,
            actor_type="user",
            action="integration.oauth_connected",
            resource_type="integration",
            resource_id=integration.id,
            data={"provider": provider, "name": integration.name, "scopes": config["scopes"]},
        )

        return integration

    # ------------------------------------------------------------------ token exchange

    async def _exchange_code_for_tokens(self, provider: str, code: str) -> dict[str, Any]:
        self._require_credentials(provider)
        client_id = self._client_id_for(provider)
        client_secret = self._client_secret_for(provider)
        redirect_uri = f"{settings.oauth_redirect_base_url.rstrip('/')}/api/v1/oauth/{provider}/callback"

        async with httpx.AsyncClient(timeout=30.0) as client:
            if provider == "github":
                response = await client.post(
                    OAUTH_TOKEN_URLS[provider],
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                    headers={"Accept": "application/json"},
                )
            elif provider == "slack":
                response = await client.post(
                    OAUTH_TOKEN_URLS[provider],
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                )
            else:  # linear & gmail
                response = await client.post(
                    OAUTH_TOKEN_URLS[provider],
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                    },
                )

        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = f"Error intercambiando código con {provider}: {exc.response.status_code}"
            try:
                body = exc.response.json()
                if isinstance(body, dict):
                    detail += f" ({body.get('error') or body.get('error_description') or body})"
            except ValueError:
                detail += f" ({exc.response.text[:200]})"
            raise OAuthError(detail) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise OAuthError(f"Respuesta no JSON de {provider}") from exc

        if not isinstance(data, dict):
            raise OAuthError(f"Respuesta inesperada de {provider}")
        if data.get("ok") is False or data.get("error"):
            err = data.get("error_description") or data.get("error") or "oauth_error"
            raise OAuthError(f"Error OAuth2 de {provider}: {err}")
        if not data.get("access_token"):
            raise OAuthError(f"Respuesta de {provider} sin access_token")
        return data

    # ------------------------------------------------------------------ refresh

    async def refresh_integration_token(
        self,
        integration_id: str | uuid.UUID,
        *,
        expected_provider: str | None = None,
        actor_user_id: str | uuid.UUID | None = None,
    ) -> Integration:
        """Refresh an OAuth2 integration's access token, re-encrypting the envelope."""
        if self.org_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Contexto de organización requerido")
        integration_uuid = uuid.UUID(str(integration_id))
        await set_rls_org(self.session, self.org_id)

        integration = await self.session.get(Integration, integration_uuid)
        if integration is None or integration.org_id != self.org_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integración no encontrada")
        if expected_provider is not None and integration.provider != expected_provider:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"La integración pertenece a {integration.provider}, no a {expected_provider}",
            )
        if integration.provider not in OAUTH_PROVIDERS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Integración no es OAuth2")
        if integration.provider not in OAUTH_REFRESHABLE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El proveedor {integration.provider} no soporta refresh de token",
            )

        try:
            plaintext = decrypt_secret(str(self.org_id), integration.secret_envelope or "")
            token_payload = json.loads(plaintext)
        except (VaultError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La integración no contiene credenciales OAuth2 válidas",
            ) from exc
        if not isinstance(token_payload, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La integración no contiene credenciales OAuth2 válidas",
            )

        refresh_token = token_payload.get("refresh_token")
        if not refresh_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No hay refresh_token almacenado; reconecte la integración",
            )

        self._require_credentials(integration.provider)
        client_id = self._client_id_for(integration.provider)
        client_secret = self._client_secret_for(integration.provider)

        async with httpx.AsyncClient(timeout=30.0) as client:
            if integration.provider == "gmail":
                response = await client.post(
                    OAUTH_TOKEN_URLS[integration.provider],
                    data={
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    },
                )
            else:  # slack & linear
                form_data: dict[str, Any] = {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                }
                response = await client.post(
                    OAUTH_TOKEN_URLS[integration.provider], data=form_data
                )

        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = f"Error refrescando token de {integration.provider}: {exc.response.status_code}"
            raise OAuthError(detail) from exc

        try:
            token_data = response.json()
        except ValueError as exc:
            raise OAuthError(f"Respuesta no JSON al refrescar {integration.provider}") from exc
        if not isinstance(token_data, dict) or token_data.get("ok") is False or token_data.get("error"):
            err = token_data.get("error_description") or token_data.get("error") if isinstance(token_data, dict) else "invalid_response"
            raise OAuthError(f"Error refrescando token de {integration.provider}: {err}")

        new_access = str(token_data.get("access_token") or "")
        if not new_access:
            raise OAuthError(f"Respuesta de refresh de {integration.provider} sin access_token")
        new_refresh = token_data.get("refresh_token") or refresh_token
        token_type = token_data.get("token_type", token_payload.get("token_type", "Bearer"))
        scope = str(token_data.get("scope") or token_payload.get("scope") or "")
        expires_in = token_data.get("expires_in")

        updated_payload: dict[str, Any] = {
            "access_token": new_access,
            "token_type": token_type,
            "scope": scope,
            "refresh_token": new_refresh,
        }
        if expires_in is not None:
            updated_payload["expires_at"] = (
                datetime.now(UTC) + timedelta(seconds=int(expires_in))
            ).isoformat()

        integration.secret_envelope = encrypt_secret(str(self.org_id), json.dumps(updated_payload))
        config = dict(integration.config or {})
        config["token_expires_at"] = updated_payload.get("expires_at")
        scopes_parsed = [s for s in scope.replace(",", " ").split() if s]
        config["scopes"] = scopes_parsed or config.get("scopes", OAUTH_DEFAULT_SCOPES[integration.provider])
        integration.config = config
        integration.status = IntegrationStatus.CONNECTED.value
        integration.last_error = None
        integration.last_checked_at = datetime.now(UTC)
        await self.session.flush()

        from app.services.audit_service import record_audit

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=uuid.UUID(str(actor_user_id)) if actor_user_id else None,
            actor_type="user" if actor_user_id else "system",
            action="integration.oauth_refreshed",
            resource_type="integration",
            resource_id=integration.id,
            data={"provider": integration.provider, "name": integration.name},
        )

        return integration

    # ------------------------------------------------------------------ backward compatibility

    @staticmethod
    def extract_access_token(secret_envelope_plaintext: str) -> str:
        """Delegate to ``app.core.crypto.extract_access_token``."""
        return extract_access_token(secret_envelope_plaintext)


# Convenience aliases
__all__ = [
    "OAUTH_AUTHORIZE_URLS",
    "OAUTH_DEFAULT_SCOPES",
    "OAUTH_PROVIDERS",
    "OAUTH_REFRESHABLE",
    "OAUTH_TOKEN_URLS",
    "OAuthError",
    "OAuthService",
]
