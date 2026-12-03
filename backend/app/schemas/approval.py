"""Approval (Human-in-the-Loop) schemas."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import APPROVAL_STATUSES, Approval


class ApprovalCreate(BaseModel):
    task_id: uuid.UUID | None = None
    agent_run_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    payload: dict = Field(default_factory=dict)
    expires_at: datetime | None = None


class ApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    task_id: uuid.UUID | None
    agent_run_id: uuid.UUID | None
    requested_by: uuid.UUID | None
    title: str
    description: str | None
    payload: dict
    status: str
    decided_by: uuid.UUID | None
    decision_note: str | None
    requested_at: datetime | None
    decided_at: datetime | None
    expires_at: datetime | None
    created_at: datetime

    @classmethod
    def from_approval(cls, approval: Approval) -> "ApprovalRead":
        return cls.model_validate(approval)


class ApprovalDecision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=2000)


class ApprovalList(BaseModel):
    items: list[ApprovalRead]
    total: int


__all__ = ["APPROVAL_STATUSES", "ApprovalCreate", "ApprovalDecision", "ApprovalList", "ApprovalRead"]
