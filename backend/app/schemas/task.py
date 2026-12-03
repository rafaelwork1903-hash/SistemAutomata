"""Task schemas — the operational panel's core entity."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import TASK_PRIORITIES, TASK_STATUSES, Task


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    priority: str = "medium"
    assignee_type: str = "human"  # human | agent
    assignee_user_id: uuid.UUID | None = None
    due_at: datetime | None = None
    linear_issue_id: str | None = Field(default=None, max_length=64)
    linear_team_key: str | None = Field(default=None, max_length=64)
    agent_label_authorized: bool = False
    metadata: dict = Field(default_factory=dict)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    assignee_type: str | None = None
    assignee_user_id: uuid.UUID | None = None
    due_at: datetime | None = None
    linear_issue_id: str | None = None
    agent_label_authorized: bool | None = None
    metadata: dict | None = None


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    title: str
    description: str | None
    status: str
    priority: str
    assignee_type: str
    assignee_user_id: uuid.UUID | None
    created_by: uuid.UUID | None
    linear_issue_id: str | None
    linear_team_key: str | None
    agent_label_authorized: bool
    metadata: dict = Field(alias="metadata_", serialization_alias="metadata")
    due_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_task(cls, task: Task) -> "TaskRead":
        return cls.model_validate(task)


class TaskList(BaseModel):
    items: list[TaskRead]
    total: int


__all__ = ["TASK_PRIORITIES", "TASK_STATUSES", "TaskCreate", "TaskList", "TaskRead", "TaskUpdate"]
