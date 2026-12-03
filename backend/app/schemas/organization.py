"""Organization & membership schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.rbac import ROLE_NAMES
from app.db.models import PLAN_NAMES, Membership, Organization
from app.schemas.auth import MembershipRead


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
    "PLAN_NAMES",
    "ROLE_NAMES",
    "MemberInvite",
    "MembershipDetailed",
    "MembershipUpdate",
    "OrganizationCreate",
    "OrganizationRead",
    "OrganizationUpdate",
]
