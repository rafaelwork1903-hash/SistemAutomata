"""Auth & account schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.db.models import Membership, User


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    is_active: bool
    created_at: datetime

    @classmethod
    def from_user(cls, user: User) -> "UserRead":
        return cls.model_validate(user)


class UserUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)

    @field_validator("full_name")
    @classmethod
    def reject_blank_full_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("full_name must contain non-whitespace characters")
        return value


class RegisterRequest(BaseModel):
    """Sign-up: creates the user, their first organization and OWNER membership."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=200)
    org_name: str = Field(min_length=2, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class MembershipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    is_default: bool

    @classmethod
    def from_membership(cls, membership: Membership) -> "MembershipRead":
        return cls.model_validate(membership)


class AuthContext(BaseModel):
    """Everything derived from a bearer token for one request."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    role: str
    email: str | None = None
    is_superuser: bool = False


__all__ = [
    "AuthContext",
    "LoginRequest",
    "MembershipRead",
    "RefreshRequest",
    "RegisterRequest",
    "TokenPair",
    "UserRead",
    "UserUpdate",
]
