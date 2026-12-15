"""Pydantic schema package re-exports."""


from pydantic import BaseModel

from app.schemas.agent import AgentRunCreate, AgentRunList, AgentRunRead, AgentRunStepRead
from app.schemas.approval import ApprovalCreate, ApprovalDecision, ApprovalList, ApprovalRead
from app.schemas.auth import (
    AuthContext,
    LoginRequest,
    MembershipRead,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserRead,
    UserUpdate,
)
from app.schemas.integration import (
    IntegrationCreate,
    IntegrationRead,
    IntegrationTestResult,
    IntegrationUpdate,
)
from app.schemas.notification import (
    MarkReadRequest,
    NotificationList,
    NotificationRead,
    PushSubscribeRequest,
    SendNotificationRequest,
)
from app.schemas.organization import (
    MemberInvite,
    MembershipDetailed,
    MembershipUpdate,
    OrganizationCreate,
    OrganizationRead,
    OrganizationUpdate,
)
from app.schemas.sandbox import SandboxExecRequest, SandboxRunList, SandboxRunRead
from app.schemas.task import TaskCreate, TaskList, TaskRead, TaskUpdate
from app.schemas.workflow import (
    NodePosition,
    WorkflowCreate,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowRead,
    WorkflowRunCreate,
    WorkflowRunList,
    WorkflowRunRead,
    WorkflowRunStepRead,
    WorkflowUpdate,
)


class Page[ItemT](BaseModel):
    """Generic paginated envelope."""

    items: list[ItemT]
    total: int
    offset: int = 0
    limit: int = 50


__all__ = [
    "AgentRunCreate",
    "AgentRunList",
    "AgentRunRead",
    "AgentRunStepRead",
    "ApprovalCreate",
    "ApprovalDecision",
    "ApprovalList",
    "ApprovalRead",
    "AuthContext",
    "IntegrationCreate",
    "IntegrationRead",
    "IntegrationTestResult",
    "IntegrationUpdate",
    "LoginRequest",
    "MarkReadRequest",
    "MemberInvite",
    "MembershipDetailed",
    "MembershipRead",
    "MembershipUpdate",
    "NodePosition",
    "NotificationList",
    "NotificationRead",
    "OrganizationCreate",
    "OrganizationRead",
    "OrganizationUpdate",
    "Page",
    "PushSubscribeRequest",
    "RefreshRequest",
    "RegisterRequest",
    "SandboxExecRequest",
    "SandboxRunList",
    "SandboxRunRead",
    "SendNotificationRequest",
    "TaskCreate",
    "TaskList",
    "TaskRead",
    "TaskUpdate",
    "TokenPair",
    "UserRead",
    "UserUpdate",
    "WorkflowCreate",
    "WorkflowDefinition",
    "WorkflowEdge",
    "WorkflowNode",
    "WorkflowRead",
    "WorkflowRunCreate",
    "WorkflowRunList",
    "WorkflowRunRead",
    "WorkflowRunStepRead",
    "WorkflowUpdate",
]
