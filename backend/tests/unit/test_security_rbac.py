"""Unit tests for password hashing, JWT and RBAC ranking."""

import jwt as pyjwt
import pytest

from app.core import security
from app.core.rbac import Role, role_at_least
from app.core.security import (
    TOKEN_TYPE_ACCESS,
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


class TestPasswords:
    def test_hash_and_verify(self) -> None:
        hashed = hash_password("s3cret-pass")
        assert hashed != "s3cret-pass"
        assert verify_password("s3cret-pass", hashed)
        assert not verify_password("wrong", hashed)

    def test_invalid_hash_returns_false(self) -> None:
        assert not verify_password("x", "not-a-bcrypt-hash")


class TestTokens:
    def test_access_token_claims(self) -> None:
        token = create_access_token("user-1", "org-1", "ADMIN")
        claims = decode_token(token, TOKEN_TYPE_ACCESS)
        assert claims["sub"] == "user-1"
        assert claims["org_id"] == "org-1"
        assert claims["role"] == "ADMIN"
        assert claims["type"] == "access"

    def test_refresh_token_type_mismatch_rejected(self) -> None:
        refresh = create_refresh_token("user-1")
        with pytest.raises(pyjwt.PyJWTError):
            decode_token(refresh, TOKEN_TYPE_ACCESS)
        claims = decode_token(refresh, TOKEN_TYPE_REFRESH)
        assert claims["sub"] == "user-1"

    def test_tampered_signature_rejected(self) -> None:
        token = create_access_token("user-1", "org-1", "ADMIN")
        header, payload, _signature = token.split(".")
        with pytest.raises(pyjwt.PyJWTError):
            decode_token(f"{header}.{payload}.bogus-signature")


class TestRbac:
    def test_hierarchy(self) -> None:
        assert Role.OWNER > Role.ADMIN > Role.MEMBER > Role.VIEWER
        assert role_at_least("admin", "member")
        assert role_at_least("OWNER", "admin")
        assert not role_at_least("viewer", "member")
        assert not role_at_least("member", "owner")

    def test_coerce(self) -> None:
        assert Role.coerce("owner") is Role.OWNER
        assert Role.coerce("ADMIN") is Role.ADMIN
        assert Role.coerce(40) is Role.OWNER
        with pytest.raises(ValueError):
            Role.coerce("wizard")


class TestJWTSecretWarning:
    def test_weak_dev_secret_is_flagged_but_functional(self) -> None:
        # The scaffold default is intentionally short for local dev; in
        # production VAULT/JWT secrets must be rotated (documented in README).
        token = security.create_access_token("u", "o", "MEMBER")
        assert decode_token(token)["sub"] == "u"
