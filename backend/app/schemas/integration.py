"""Integration (connector) schemas — secrets never round-trip."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.crypto import mask_secret
from app.db.models import PROVIDERS, Integration, IntegrationStatus, Provider


class IntegrationCreate(BaseModel):
    provider: str
    name: str = Field(min_length=1, max_length=120)
    config: dict = Field(default_factory=dict)
    secret: str | None = Field(default=None, description="Plaintext credential; encrypted at rest")


class IntegrationUpdate(BaseModel):
    config: dict | None = None
    secret: str | None = None
    status: str | None = None


class IntegrationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    provider: str
    name: str
    config: dict
    status: str
    last_error: str | None
    last_checked_at: datetime | None
    created_at: datetime
    secret_masked: str = ""

    @classmethod
    def from_integration(cls, integration: Integration) -> "IntegrationRead":
        masked = ""
        if integration.secret_envelope:
            try:
                from app.core.crypto import decrypt_secret, extract_access_token

                masked = mask_secret(
                    extract_access_token(
                        decrypt_secret(str(integration.org_id), integration.secret_envelope)
                    )
                )
            except Exception:  # noqa: BLE001 - never leak decryption errors
                masked = "••••"
        return cls(
            id=integration.id,
            org_id=integration.org_id,
            provider=integration.provider,
            name=integration.name,
            config=integration.config,
            status=integration.status,
            last_error=integration.last_error,
            last_checked_at=integration.last_checked_at,
            created_at=integration.created_at,
            secret_masked=masked,
        )


class IntegrationTestResult(BaseModel):
    ok: bool
    detail: str | None = None
    latency_ms: int | None = None


__all__ = [
    "PROVIDERS",
    "IntegrationCreate",
    "IntegrationRead",
    "IntegrationStatus",
    "IntegrationTestResult",
    "IntegrationUpdate",
    "Provider",
]
