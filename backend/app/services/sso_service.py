"""Enterprise SSO / OIDC configuration and authentication service (Fase 3B)."""

from __future__ import annotations

import base64
import ipaddress
import json
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import VaultError, decrypt_secret, encrypt_secret, mask_secret
from app.core.security import (
    TOKEN_TYPE_SSO_STATE,
    create_access_token,
    create_refresh_token,
    create_sso_state_token,
    decode_token,
    hash_password,
)
from app.db.models import (
    SSO_ALLOWED_DEFAULT_ROLES,
    SSO_PROTOCOLS,
    Membership,
    Organization,
    OrgSSOConfig,
    SSOProtocol,
    User,
)
from app.db.session import set_rls_org
from app.services.audit_service import record_audit

logger = logging.getLogger(__name__)

_SSO_NONCE_PREFIX = "sso:nonce:"
_MEMORY_SSO_NONCES: dict[str, float] = {}
_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]+)+$")
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}


class SSOError(Exception):
    """Base exception for Enterprise SSO flows."""


class SSOValidationError(SSOError):
    """Raised when SSO configuration or callback parameters are invalid (HTTP 400)."""


class SSONotEnabledError(SSOError):
    """Raised when an org does not have SSO enabled or configured (HTTP 404)."""


class SSOForbiddenDomainError(SSOError):
    """Raised when a user's email domain is not allowed or auto-provisioning is off (HTTP 403)."""


class SSOProviderError(SSOError):
    """Raised when the upstream identity provider fails or rejects code exchange (HTTP 502)."""


def validate_issuer_url(raw_url: str) -> str:
    """Validate an OIDC/SAML issuer URL with strict anti-SSRF protections.

    Requirements:
    - ``https://`` scheme only (no ``http://``, ``file://``, etc.)
    - Non-empty hostname without embedded credentials
    - Blocks ``localhost``, ``*.localhost``, ``*.local``, ``*.internal``, cloud metadata hosts
    - Blocks private, loopback, link-local (e.g. ``169.254.169.254``), reserved, multicast IPs
    """
    url = (raw_url or "").strip()
    if not url:
        raise SSOValidationError("issuer_url is required")
    if len(url) > 500:
        raise SSOValidationError("issuer_url exceeds maximum length (500)")

    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise SSOValidationError("issuer_url must use https://")
    if parsed.username is not None or parsed.password is not None:
        raise SSOValidationError("issuer_url must not contain embedded credentials")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSOValidationError("issuer_url must include a valid hostname")

    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
    ):
        raise SSOValidationError("issuer_url hostname is not permitted (SSRF protection)")

    # Block IP literals pointing to loopback, private, link-local, or reserved ranges.
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        # Also reject single-label hostnames (e.g. "redis", "postgres", "intranet")
        if "." not in hostname:
            raise SSOValidationError(
                "issuer_url must use a public fully-qualified domain name"
            ) from None
    else:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        if (
            not ip_obj.is_global
            or ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise SSOValidationError(
                "issuer_url cannot point to private, loopback, or link-local IP addresses"
            )

    return url.rstrip("/")


def normalize_allowed_domains(domains: list[str] | None) -> list[str]:
    """Normalize and validate an organization's allowed SSO email domains."""
    if not domains:
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in domains:
        item = (raw or "").strip().lower().lstrip("@")
        if not item:
            continue
        if not _DOMAIN_RE.match(item):
            raise SSOValidationError(f"Invalid email domain in allowed_domains: {raw!r}")
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return cleaned


def _decode_jwt_payload_unverified(id_token: str) -> dict[str, Any]:
    """Extract JSON claims from an OIDC ``id_token`` returned directly by the IdP over HTTPS."""
    parts = id_token.split(".")
    if len(parts) < 2:
        raise SSOProviderError("Malformed id_token returned by identity provider")
    payload_b64 = parts[1]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        claims = json.loads(decoded.decode("utf-8"))
    except Exception as exc:
        raise SSOProviderError("Unable to decode id_token claims") from exc
    if not isinstance(claims, dict):
        raise SSOProviderError("Invalid id_token payload format")
    return claims


async def _store_sso_nonce(nonce: str, ttl_seconds: int) -> None:
    """Persist single-use SSO nonce in Redis with epoch-float memory fallback (INC-014)."""
    expires_at = datetime.now(UTC).timestamp() + max(int(ttl_seconds), 1)
    try:
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        try:
            await redis.setex(f"{_SSO_NONCE_PREFIX}{nonce}", max(int(ttl_seconds), 1), "1")
            return
        finally:
            await redis.aclose()
    except Exception:
        logger.debug("Redis unavailable for SSO nonce storage; using memory fallback")
    _MEMORY_SSO_NONCES[nonce] = expires_at


async def _consume_sso_nonce(nonce: str) -> bool:
    """Atomically consume a single-use SSO nonce via Redis ``GETDEL`` or memory pop."""
    try:
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        try:
            val = await redis.getdel(f"{_SSO_NONCE_PREFIX}{nonce}")
            if val is not None:
                return True
        finally:
            await redis.aclose()
    except Exception:
        logger.debug("Redis unavailable for SSO nonce consume; checking memory fallback")

    now_ts = datetime.now(UTC).timestamp()
    # Prune expired in-memory nonces opportunistically.
    expired = [key for key, exp in _MEMORY_SSO_NONCES.items() if exp < now_ts]
    for key in expired:
        _MEMORY_SSO_NONCES.pop(key, None)

    exp = _MEMORY_SSO_NONCES.pop(nonce, None)
    return exp is not None and exp >= now_ts


def _build_callback_url(org_slug: str) -> str:
    base = settings.oauth_redirect_base_url.rstrip("/")
    return f"{base}/api/v1/sso/{org_slug}/callback"


class SSOService:
    """Tenant-scoped Enterprise SSO/OIDC configuration and authentication service."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID | None = None) -> None:
        self.session = session
        self.org_id = org_id

    def _resolve_org_id(self, org_id: uuid.UUID | None) -> uuid.UUID:
        if org_id is not None and self.org_id is not None and org_id != self.org_id:
            raise SSOValidationError("Organization ID mismatch in SSOService")
        target = org_id or self.org_id
        if target is None:
            raise SSOValidationError("org_id is required")
        return target

    async def get_config(self, org_id: uuid.UUID | None = None) -> OrgSSOConfig | None:
        target_org_id = self._resolve_org_id(org_id)
        await set_rls_org(self.session, target_org_id)
        return (
            await self.session.execute(
                select(OrgSSOConfig).where(OrgSSOConfig.org_id == target_org_id)
            )
        ).scalar_one_or_none()

    def serialize_config(
        self,
        config: OrgSSOConfig | None,
        *,
        org_id: uuid.UUID,
        org_slug: str,
    ) -> dict[str, Any]:
        """Serialize ``OrgSSOConfig`` safely without ever exposing plaintext ``client_secret``."""
        secret_masked = ""
        has_secret = False
        if config and config.client_secret_envelope:
            has_secret = True
            try:
                plaintext = decrypt_secret(str(org_id), config.client_secret_envelope)
                secret_masked = mask_secret(plaintext)
            except VaultError:
                secret_masked = "••••••••"

        return {
            "org_id": str(org_id),
            "org_slug": org_slug,
            "enabled": bool(config.enabled) if config else False,
            "protocol": config.protocol if config else SSOProtocol.OIDC.value,
            "provider_name": config.provider_name if config else "",
            "issuer_url": config.issuer_url if config else "",
            "client_id": config.client_id if config else "",
            "has_client_secret": has_secret,
            "secret_masked": secret_masked,
            "allowed_domains": list(config.allowed_domains or []) if config else [],
            "default_role": config.default_role if config else "MEMBER",
            "auto_provision": bool(config.auto_provision) if config else False,
            "callback_url": _build_callback_url(org_slug),
            "updated_at": config.updated_at.isoformat() if config and config.updated_at else None,
        }

    async def get_config_summary(self, org_id: uuid.UUID | None = None) -> dict[str, Any]:
        target_org_id = self._resolve_org_id(org_id)
        await set_rls_org(self.session, target_org_id)
        org = (
            await self.session.execute(
                select(Organization).where(Organization.id == target_org_id)
            )
        ).scalar_one_or_none()
        if org is None:
            raise SSOValidationError("Organization not found")
        config = await self.get_config(target_org_id)
        return self.serialize_config(config, org_id=target_org_id, org_slug=org.slug)

    async def upsert_config(
        self,
        org_id: uuid.UUID,
        payload: dict[str, Any],
        *,
        actor_user_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Validate and persist ``OrgSSOConfig``, encrypting ``client_secret`` in Vault."""
        target_org_id = self._resolve_org_id(org_id)
        await set_rls_org(self.session, target_org_id)

        org = (
            await self.session.execute(
                select(Organization).where(Organization.id == target_org_id)
            )
        ).scalar_one_or_none()
        if org is None:
            raise SSOValidationError("Organization not found")

        enabled = bool(payload.get("enabled", False))
        protocol = str(payload.get("protocol") or SSOProtocol.OIDC.value).strip().lower()
        if protocol not in SSO_PROTOCOLS:
            raise SSOValidationError(f"Unsupported SSO protocol: {protocol!r}")

        default_role = str(payload.get("default_role") or "MEMBER").strip().upper()
        if default_role not in SSO_ALLOWED_DEFAULT_ROLES:
            raise SSOValidationError(
                "default_role must be VIEWER or MEMBER (ADMIN and OWNER are forbidden for SSO)"
            )

        provider_name = str(payload.get("provider_name") or "").strip()[:120]
        raw_issuer_url = str(payload.get("issuer_url") or "").strip()
        client_id = str(payload.get("client_id") or "").strip()[:255]
        raw_secret = payload.get("client_secret")
        clear_secret = bool(payload.get("clear_client_secret", False))
        allowed_domains = normalize_allowed_domains(payload.get("allowed_domains"))
        auto_provision = bool(payload.get("auto_provision", False))

        issuer_url = ""
        if raw_issuer_url:
            issuer_url = validate_issuer_url(raw_issuer_url)
        elif enabled:
            raise SSOValidationError("issuer_url is required when SSO is enabled")

        if enabled and not client_id:
            raise SSOValidationError("client_id is required when SSO is enabled")

        config = await self.get_config(target_org_id)
        if config is None:
            config = OrgSSOConfig(org_id=target_org_id)
            self.session.add(config)

        config.enabled = enabled
        config.protocol = protocol
        config.provider_name = provider_name
        config.issuer_url = issuer_url
        config.client_id = client_id
        config.allowed_domains = allowed_domains
        config.default_role = default_role
        config.auto_provision = auto_provision

        secret_rotated = False
        if clear_secret:
            config.client_secret_envelope = None
            secret_rotated = True
        elif isinstance(raw_secret, str) and raw_secret.strip():
            config.client_secret_envelope = encrypt_secret(
                str(target_org_id), raw_secret.strip()
            )
            secret_rotated = True

        await self.session.flush()

        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="org.sso_updated",
            resource_type="org_sso_config",
            resource_id=config.id,
            data={
                "enabled": config.enabled,
                "protocol": config.protocol,
                "provider_name": config.provider_name,
                "issuer_url": config.issuer_url,
                "allowed_domains": config.allowed_domains,
                "default_role": config.default_role,
                "auto_provision": config.auto_provision,
                "secret_updated": secret_rotated,
            },
        )
        return self.serialize_config(config, org_id=target_org_id, org_slug=org.slug)

    async def build_oidc_authorize_url(self, org_slug: str) -> dict[str, Any]:
        """Build a signed anti-CSRF OIDC authorization URL for ``org_slug``."""
        slug = (org_slug or "").strip().lower()
        if not slug:
            raise SSOValidationError("org_slug is required")

        org = (
            await self.session.execute(
                select(Organization).where(
                    Organization.slug == slug,
                    Organization.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if org is None:
            raise SSONotEnabledError("Organization not found or inactive")

        await set_rls_org(self.session, org.id)
        config = await self.get_config(org.id)
        if config is None or not config.enabled:
            raise SSONotEnabledError("Enterprise SSO is not enabled for this organization")
        if config.protocol != SSOProtocol.OIDC.value:
            raise SSOValidationError("Only OIDC authorize flows are supported on this endpoint")

        issuer_url = validate_issuer_url(config.issuer_url)
        if not config.client_id:
            raise SSOValidationError("SSO client_id is not configured")

        nonce = secrets.token_urlsafe(24)
        ttl = max(int(settings.sso_state_ttl_seconds), 30)
        await _store_sso_nonce(nonce, ttl)
        state = create_sso_state_token(
            str(org.id), org.slug, nonce, expires_delta=timedelta(seconds=ttl)
        )

        redirect_uri = _build_callback_url(org.slug)
        query = urlencode(
            {
                "client_id": config.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
            }
        )
        authorize_url = f"{issuer_url}/authorize?{query}"
        return {
            "org_slug": org.slug,
            "provider_name": config.provider_name or "OIDC",
            "authorize_url": authorize_url,
            "state": state,
            "expires_in": ttl,
        }

    async def exchange_oidc_code(
        self,
        config: OrgSSOConfig,
        *,
        code: str,
        redirect_uri: str,
        client_secret: str,
        expected_nonce: str | None = None,
    ) -> dict[str, Any]:
        """Exchange authorization ``code`` at the IdP token endpoint and extract user claims."""
        issuer_url = validate_issuer_url(config.issuer_url)
        token_url = f"{issuer_url}/token"
        form_data: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": config.client_id,
        }
        if client_secret:
            form_data["client_secret"] = client_secret

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.post(
                    token_url,
                    data=form_data,
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            logger.warning("OIDC token exchange failed for %s: %s", token_url, exc)
            raise SSOProviderError("Unable to reach OIDC identity provider") from exc

        if response.status_code >= 400:
            raise SSOProviderError(
                f"OIDC identity provider rejected token exchange ({response.status_code})"
            )

        try:
            token_payload = response.json()
        except ValueError as exc:
            raise SSOProviderError("Invalid JSON response from OIDC token endpoint") from exc
        if not isinstance(token_payload, dict):
            raise SSOProviderError("Invalid OIDC token endpoint payload")

        claims: dict[str, Any] = {}
        id_token = token_payload.get("id_token")
        if isinstance(id_token, str) and id_token.strip():
            claims = _decode_jwt_payload_unverified(id_token.strip())
            if (
                expected_nonce is not None
                and "nonce" in claims
                and str(claims.get("nonce") or "") != expected_nonce
            ):
                raise SSOValidationError("OIDC id_token nonce mismatch")
            if "aud" in claims:
                aud = claims["aud"]
                aud_matches = (
                    (isinstance(aud, str) and aud == config.client_id)
                    or (isinstance(aud, list) and config.client_id in aud)
                )
                if not aud_matches:
                    raise SSOProviderError("OIDC id_token audience mismatch")
            exp = claims.get("exp")
            if (
                isinstance(exp, (int, float))
                and not isinstance(exp, bool)
                and float(exp) < datetime.now(UTC).timestamp() - 60.0
            ):
                raise SSOProviderError("OIDC id_token is expired")
            if claims.get("email_verified") is False:
                raise SSOForbiddenDomainError("OIDC identity provider email is not verified")

        email = str(claims.get("email") or token_payload.get("email") or "").strip().lower()
        full_name = str(
            claims.get("name")
            or claims.get("preferred_username")
            or token_payload.get("name")
            or ""
        ).strip()

        if not email and isinstance(token_payload.get("access_token"), str):
            userinfo_url = f"{issuer_url}/userinfo"
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    ui_resp = await client.get(
                        userinfo_url,
                        headers={"Authorization": f"Bearer {token_payload['access_token']}"},
                    )
                if ui_resp.status_code < 400:
                    ui_data = ui_resp.json()
                    if isinstance(ui_data, dict):
                        if ui_data.get("email_verified") is False:
                            raise SSOForbiddenDomainError(
                                "OIDC userinfo email is not verified"
                            )
                        email = str(ui_data.get("email") or "").strip().lower()
                        if not full_name:
                            full_name = str(ui_data.get("name") or "").strip()
            except SSOForbiddenDomainError:
                raise
            except Exception as exc:
                logger.warning("OIDC userinfo lookup failed: %s", exc)

        if not email or "@" not in email:
            raise SSOProviderError("OIDC provider did not return a valid email claim")

        return {
            "email": email,
            "full_name": full_name or email.split("@", 1)[0],
            "sub": str(claims.get("sub") or ""),
        }

    async def handle_oidc_callback(
        self,
        org_slug: str,
        *,
        code: str | None,
        state: str | None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Validate signed state + single-use nonce, exchange OIDC code, and issue JWTs."""
        if error:
            raise SSOValidationError(f"OIDC provider returned error: {error}")
        if not code or not state:
            raise SSOValidationError("Missing required OIDC 'code' or 'state' parameter")

        slug = (org_slug or "").strip().lower()
        try:
            state_claims = decode_token(state, expected_type=TOKEN_TYPE_SSO_STATE)
        except jwt.PyJWTError as exc:
            raise SSOValidationError("Invalid or expired SSO state token") from exc

        if str(state_claims.get("org_slug") or "").lower() != slug:
            raise SSOValidationError("SSO state does not match organization slug")

        nonce = str(state_claims.get("nonce") or "").strip()
        if not nonce or not await _consume_sso_nonce(nonce):
            raise SSOValidationError("SSO state nonce is invalid, expired, or already used")

        try:
            org_id = uuid.UUID(str(state_claims["org_id"]))
        except (KeyError, ValueError) as exc:
            raise SSOValidationError("Invalid org_id in SSO state token") from exc

        await set_rls_org(self.session, org_id)

        org = (
            await self.session.execute(
                select(Organization).where(
                    Organization.id == org_id,
                    Organization.slug == slug,
                    Organization.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if org is None:
            raise SSONotEnabledError("Organization not found or inactive")

        config = await self.get_config(org_id)
        if config is None or not config.enabled:
            raise SSONotEnabledError("Enterprise SSO is not enabled for this organization")
        if config.protocol != SSOProtocol.OIDC.value:
            raise SSOValidationError("Organization SSO protocol is not OIDC")

        client_secret = ""
        if config.client_secret_envelope:
            try:
                client_secret = decrypt_secret(str(org_id), config.client_secret_envelope)
            except VaultError as exc:
                raise SSOProviderError("Failed to decrypt organization SSO client secret") from exc

        identity = await self.exchange_oidc_code(
            config,
            code=code,
            redirect_uri=_build_callback_url(org.slug),
            client_secret=client_secret,
            expected_nonce=nonce,
        )
        email = str(identity["email"]).strip().lower()
        full_name = str(identity.get("full_name") or email.split("@", 1)[0]).strip()[:200]
        email_domain = email.rsplit("@", 1)[-1].lower()

        allowed_domains = [d.lower() for d in (config.allowed_domains or []) if isinstance(d, str)]
        if allowed_domains and email_domain not in allowed_domains:
            raise SSOForbiddenDomainError(
                f"Email domain '{email_domain}' is not allowed for organization '{org.slug}'"
            )

        user = (
            await self.session.execute(
                select(User).where(func.lower(User.email) == email)
            )
        ).scalar_one_or_none()

        provisioned_user = False
        if user is None:
            if not config.auto_provision:
                raise SSOForbiddenDomainError(
                    "User account does not exist and SSO auto-provisioning is disabled"
                )
            user = User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(secrets.token_urlsafe(32)),
                is_active=True,
            )
            self.session.add(user)
            await self.session.flush()
            provisioned_user = True
        elif not user.is_active:
            raise SSOForbiddenDomainError("User account is disabled")

        membership = (
            await self.session.execute(
                select(Membership).where(
                    Membership.org_id == org_id,
                    Membership.user_id == user.id,
                )
            )
        ).scalar_one_or_none()

        provisioned_membership = False
        if membership is None:
            if not config.auto_provision:
                raise SSOForbiddenDomainError(
                    "User is not a member of this organization and auto-provisioning is disabled"
                )
            safe_role = (
                config.default_role
                if config.default_role in SSO_ALLOWED_DEFAULT_ROLES
                else "MEMBER"
            )
            membership = Membership(
                org_id=org_id,
                user_id=user.id,
                role=safe_role,
                is_default=provisioned_user,
            )
            self.session.add(membership)
            await self.session.flush()
            provisioned_membership = True

        access_token = create_access_token(
            str(user.id),
            org_id=str(org_id),
            role=membership.role,
        )
        refresh_token = create_refresh_token(str(user.id))

        await record_audit(
            self.session,
            org_id=org_id,
            actor_user_id=user.id,
            action="auth.sso_login",
            resource_type="user",
            resource_id=user.id,
            data={
                "org_slug": org.slug,
                "protocol": config.protocol,
                "provider_name": config.provider_name,
                "email_domain": email_domain,
                "role": membership.role,
                "auto_provisioned_user": provisioned_user,
                "auto_provisioned_membership": provisioned_membership,
            },
        )
        await self.session.commit()

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": settings.jwt_access_token_expire_minutes * 60,
            "org_id": str(org_id),
            "org_slug": org.slug,
            "user_id": str(user.id),
            "email": user.email,
            "role": membership.role,
        }


__all__ = [
    "SSOError",
    "SSOForbiddenDomainError",
    "SSONotEnabledError",
    "SSOProviderError",
    "SSOService",
    "SSOValidationError",
    "_consume_sso_nonce",
    "_store_sso_nonce",
    "normalize_allowed_domains",
    "validate_issuer_url",
]
