"""Tenant vault encryption (AES-256-GCM).

Every organization owns a data key derived from the master KEK via HKDF
seeded with the org id, so a leaked ciphertext for one tenant cannot be
decrypted with another tenant's key. Ciphertexts are stored as
``v1:<b64 nonce>:<b64 payload>`` envelopes.
"""

import base64
import hashlib
import hmac
import json
import os
from typing import Literal

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

_ENVELOPE_VERSION: Literal[1] = 1
_NONCE_BYTES = 12


class VaultError(Exception):
    """Raised when the vault master key is invalid or decryption fails."""


def _load_master_key() -> bytes:
    raw = settings.vault_master_kek.strip()
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except Exception as exc:  # pragma: no cover - defensive
        raise VaultError("VAULT_MASTER_KEK is not valid base64") from exc
    if len(key) != 32:
        # Deterministically stretch weak dev keys so local bootstrapping works.
        key = hashlib.sha256(key).digest()
    return key


def derive_org_key(org_id: str) -> bytes:
    """Derive a per-organization 32-byte key with HKDF-SHA256."""
    master = _load_master_key()
    salt = hmac.new(master, b"org-salt", hashlib.sha256).digest()
    prk = hmac.new(salt, master, hashlib.sha256).digest()
    info = b"sistemautomata:vault:" + str(org_id).encode()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


def encrypt_secret(org_id: str, plaintext: str) -> str:
    """Encrypt a secret for an organization; returns a versioned envelope."""
    key = derive_org_key(org_id)
    nonce = os.urandom(_NONCE_BYTES)
    aad = f"org:{org_id}:v{_ENVELOPE_VERSION}".encode()
    payload = AESGCM(key).encrypt(nonce, plaintext.encode(), aad)
    return "v1:{}:{}".format(
        base64.urlsafe_b64encode(nonce).decode().rstrip("="),
        base64.urlsafe_b64encode(payload).decode().rstrip("="),
    )


def decrypt_secret(org_id: str, envelope: str) -> str:
    """Decrypt a vault envelope; raises VaultError on tamper or wrong key."""
    try:
        version, nonce_b64, payload_b64 = envelope.split(":")
    except ValueError as exc:
        raise VaultError("Malformed vault envelope") from exc
    if version != f"v{_ENVELOPE_VERSION}":
        raise VaultError(f"Unsupported envelope version {version!r}")

    key = derive_org_key(org_id)
    nonce = base64.urlsafe_b64decode(nonce_b64 + "=" * (-len(nonce_b64) % 4))
    payload = base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4))
    aad = f"org:{org_id}:v{_ENVELOPE_VERSION}".encode()
    try:
        return AESGCM(key).decrypt(nonce, payload, aad).decode()
    except Exception as exc:
        raise VaultError("Vault decryption failed (wrong org or tampered data)") from exc


def mask_secret(secret: str, keep: int = 4) -> str:
    """Human-safe representation, e.g. ``lin_••••••••abcd``."""
    if not secret:
        return ""
    tail = secret[-keep:] if len(secret) > keep else secret
    return "•" * max(len(secret) - keep, 4) + tail


def extract_access_token(secret_envelope_plaintext: str) -> str:
    """Extract an OAuth2 ``access_token`` from JSON vault plaintext, or return PAT as-is."""
    text = (secret_envelope_plaintext or "").strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, dict) and isinstance(data.get("access_token"), str):
        return data["access_token"]
    return text


__all__ = [
    "VaultError",
    "decrypt_secret",
    "derive_org_key",
    "encrypt_secret",
    "extract_access_token",
    "mask_secret",
]
