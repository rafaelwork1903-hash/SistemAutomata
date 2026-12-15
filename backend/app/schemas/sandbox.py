"""Pydantic schemas for ephemeral Docker sandbox runs."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SandboxExecRequest(BaseModel):
    commands: list[str] = Field(min_length=1, max_length=20)
    repo_url: str | None = Field(default=None, max_length=500)
    ref: str | None = Field(default=None, max_length=120)
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    use_github_token: bool = True
    task_id: uuid.UUID | None = None
    agent_run_id: uuid.UUID | None = None


class SandboxRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    requested_by: uuid.UUID | None
    task_id: uuid.UUID | None
    agent_run_id: uuid.UUID | None
    image: str
    repo_url: str | None
    ref: str | None
    commands: list[str]
    status: str
    exit_code: int | None
    stdout: str
    stderr: str
    truncated: bool
    timeout_seconds: int
    duration_ms: int | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SandboxRunList(BaseModel):
    items: list[SandboxRunRead]
    total: int
    offset: int = 0
    limit: int = 50


__all__ = [
    "SandboxExecRequest",
    "SandboxRunList",
    "SandboxRunRead",
]
