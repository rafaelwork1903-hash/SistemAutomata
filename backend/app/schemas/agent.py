"""Agent run schemas — Linear-controlled AI agents."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import AGENT_RUN_STATUSES, AgentRun, AgentRunStep


class AgentRunCreate(BaseModel):
    task_id: uuid.UUID
    goal: str | None = Field(default=None, max_length=4000)
    provider: str | None = Field(default=None, max_length=30)  # None → org default
    model: str | None = Field(default=None, max_length=80)
    system_prompt: str | None = None


class AgentRunStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    kind: str
    name: str
    input: dict
    output: dict
    status: str

    @classmethod
    def from_step(cls, step: AgentRunStep) -> "AgentRunStepRead":
        return cls.model_validate(step)


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    task_id: uuid.UUID | None
    status: str
    provider: str
    model: str
    system_prompt: str | None
    goal: str | None
    plan: dict
    output: dict
    error: str | None
    token_usage: dict
    linear_issue_id: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    steps: list[AgentRunStepRead] = Field(default_factory=list)

    @classmethod
    def from_run(cls, run: AgentRun, steps: list[AgentRunStep] | None = None) -> "AgentRunRead":
        """Serialize a run; ``steps`` must be preloaded by the caller
        (relationship lazy-loads are illegal during response encoding)."""
        data = {column.name: getattr(run, column.name) for column in AgentRun.__table__.columns}
        data["steps"] = [AgentRunStepRead.model_validate(step) for step in (steps or [])]
        return cls.model_validate(data)


class AgentRunList(BaseModel):
    items: list[AgentRunRead]
    total: int


__all__ = ["AGENT_RUN_STATUSES", "AgentRunCreate", "AgentRunList", "AgentRunRead", "AgentRunStepRead"]
