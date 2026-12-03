"""Unit tests for the tenant vault (AES-256-GCM)."""

import pytest

from app.core.crypto import VaultError, decrypt_secret, encrypt_secret, mask_secret

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"


def test_roundtrip() -> None:
    envelope = encrypt_secret(ORG_A, "sk-live-abc123")
    assert envelope.startswith("v1:")
    assert "sk-live-abc123" not in envelope
    assert decrypt_secret(ORG_A, envelope) == "sk-live-abc123"


def test_cross_tenant_denied() -> None:
    envelope = encrypt_secret(ORG_A, "secret")
    with pytest.raises(VaultError):
        decrypt_secret(ORG_B, envelope)


def test_tampered_payload_denied() -> None:
    envelope = encrypt_secret(ORG_A, "secret")
    _, nonce, payload = envelope.split(":")
    tampered = payload[:-4] + ("AAAA" if not payload.endswith("AAAA") else "BBBB")
    with pytest.raises(VaultError):
        decrypt_secret(ORG_A, f"v1:{nonce}:{tampered}")


def test_malformed_envelope() -> None:
    with pytest.raises(VaultError):
        decrypt_secret(ORG_A, "not-an-envelope")


def test_mask_secret() -> None:
    assert mask_secret("linear-key-1234", keep=4).endswith("1234")
    assert "linear" not in mask_secret("linear-key-1234")
    assert mask_secret("", keep=4) == ""
