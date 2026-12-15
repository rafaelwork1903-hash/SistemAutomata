"""Password hashing and JWT issuance/verification."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

TOKEN_TYPE_ACCESS = "access"
TOKEN_TYPE_REFRESH = "refresh"
TOKEN_TYPE_OAUTH_STATE = "oauth_state"
TOKEN_TYPE_SSO_STATE = "sso_state"


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return pwd_context.verify(password, password_hash)
    except ValueError:
        return False


def _create_token(
    subject: str,
    token_type: str,
    expires_delta: timedelta,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(
    user_id: str,
    org_id: str | None = None,
    role: str | None = None,
) -> str:
    """Short-lived bearer token carrying the active tenant context."""
    return _create_token(
        user_id,
        TOKEN_TYPE_ACCESS,
        timedelta(minutes=settings.jwt_access_token_expire_minutes),
        {"org_id": org_id, "role": role},
    )


def create_refresh_token(user_id: str) -> str:
    return _create_token(
        user_id,
        TOKEN_TYPE_REFRESH,
        timedelta(days=settings.jwt_refresh_token_expire_days),
    )


def create_oauth_state_token(
    user_id: str,
    org_id: str,
    provider: str,
    nonce: str,
    integration_name: str | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Short-lived, purpose-bound JWT used as anti-CSRF ``state`` for OAuth2 flows."""
    delta = expires_delta or timedelta(seconds=settings.oauth_state_ttl_seconds)
    return _create_token(
        user_id,
        TOKEN_TYPE_OAUTH_STATE,
        delta,
        {
            "org_id": org_id,
            "provider": provider,
            "nonce": nonce,
            "integration_name": integration_name,
        },
    )


def create_sso_state_token(
    org_id: str,
    org_slug: str,
    nonce: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Short-lived, purpose-bound JWT used as anti-CSRF ``state`` for Enterprise SSO flows."""
    delta = expires_delta or timedelta(seconds=settings.sso_state_ttl_seconds)
    return _create_token(
        org_id,
        TOKEN_TYPE_SSO_STATE,
        delta,
        {
            "org_id": org_id,
            "org_slug": org_slug,
            "nonce": nonce,
        },
    )


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    """Decode and validate a JWT; raises ``jwt.PyJWTError`` on failure."""
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
    )
    if expected_type and payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Expected {expected_type} token")
    return payload


__all__ = [
    "TOKEN_TYPE_ACCESS",
    "TOKEN_TYPE_OAUTH_STATE",
    "TOKEN_TYPE_REFRESH",
    "TOKEN_TYPE_SSO_STATE",
    "create_access_token",
    "create_oauth_state_token",
    "create_refresh_token",
    "create_sso_state_token",
    "decode_token",
    "hash_password",
    "verify_password",
]
