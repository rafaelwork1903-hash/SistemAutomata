"""Organization & membership schemas."""

import uuid
from datetime import datetime

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.core.rbac import ROLE_NAMES
from app.db.models import PLAN_NAMES, Membership, Organization
from app.schemas.auth import MembershipRead

DigestFrequency = Literal["daily", "weekly"]
DigestChannel = Literal["in_app", "email", "slack"]
DEFAULT_DIGEST_CHANNELS: tuple[DigestChannel, ...] = ("in_app", "email", "slack")


class DigestConfigRead(BaseModel):
    """Normalized organization scheduled-digest configuration."""

    enabled: bool = False
    frequency: DigestFrequency = "daily"
    channels: list[DigestChannel] = Field(
        default_factory=lambda: list(DEFAULT_DIGEST_CHANNELS)
    )
    last_sent_at: str | None = None


class DigestConfigUpdate(BaseModel):
    """Validated payload to update organization scheduled-digest settings."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    frequency: DigestFrequency = "daily"
    channels: list[DigestChannel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_enabled_channels(self) -> "DigestConfigUpdate":
        self.channels = list(dict.fromkeys(self.channels))
        if self.enabled and not self.channels:
            raise ValueError(
                "At least one notification channel is required when digest is enabled"
            )
        return self


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str | None = Field(default=None, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")
    plan: str = Field(default="free")


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    plan: str | None = None
    settings: dict | None = None
    is_active: bool | None = None


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    plan: str
    is_active: bool
    settings: dict
    created_at: datetime

    @classmethod
    def from_org(cls, org: Organization) -> "OrganizationRead":
        return cls.model_validate(org)


class MemberInvite(BaseModel):
    """Invite by email: the user is created (inactive) if missing."""

    email: str
    role: str = Field(default="member")


class MembershipUpdate(BaseModel):
    role: str


class MembershipDetailed(MembershipRead):
    model_config = ConfigDict(from_attributes=True)

    user_email: str | None = None
    user_full_name: str | None = None
    created_at: datetime

    @classmethod
    def from_membership(cls, membership: Membership) -> "MembershipDetailed":
        return cls(
            id=membership.id,
            org_id=membership.org_id,
            user_id=membership.user_id,
            role=membership.role,
            is_default=membership.is_default,
            created_at=membership.created_at,
            user_email=getattr(getattr(membership, "user", None), "email", None),
            user_full_name=getattr(getattr(membership, "user", None), "full_name", None),
        )


__all__ = [
    "DEFAULT_DIGEST_CHANNELS",
    "PLAN_NAMES",
    "ROLE_NAMES",
    "DigestChannel",
    "DigestConfigRead",
    "DigestConfigUpdate",
    "DigestFrequency",
    "MemberInvite",
    "MembershipDetailed",
    "MembershipUpdate",
    "OrganizationCreate",
    "OrganizationRead",
    "OrganizationUpdate",
]
