"""Pydantic schema package re-exports."""


from pydantic import BaseModel

from app.schemas.agent import AgentRunCreate, AgentRunList, AgentRunRead, AgentRunStepRead
from app.schemas.approval import ApprovalCreate, ApprovalDecision, ApprovalList, ApprovalRead
from app.schemas.audit import (
    AuditActorType,
    AuditExportFormat,
    AuditLogPage,
    AuditLogRead,
    AuditRetentionRead,
    AuditRetentionUpdate,
    AuditSummaryRead,
)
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
from app.schemas.billing_sso import (
    BillingCheckoutRequest,
    BillingCheckoutResponse,
    BillingPortalResponse,
    BillingSummaryRead,
    PlanCatalogItemRead,
    SSOAuthorizeResponse,
    SSOCallbackResponse,
    SSOConfigRead,
    SSOConfigUpdate,
)
from app.schemas.integration import (
    IntegrationCreate,
    IntegrationRead,
    IntegrationTestResult,
    IntegrationUpdate,
)
from app.schemas.marketplace import (
    MarketplaceExportBundle,
    MarketplaceExportBundleTemplate,
    MarketplaceImportRequest,
    MarketplaceInstallRequest,
    MarketplacePublishFromWorkflowRequest,
    MarketplaceTemplateCreate,
    MarketplaceTemplateRead,
    MarketplaceTemplateUpdate,
)
from app.schemas.notification import (
    MarkReadRequest,
    MobilePushDeviceCreate,
    MobilePushDeviceRead,
    NotificationList,
    NotificationPreferenceRead,
    NotificationPreferenceUpdate,
    NotificationRead,
    PushSubscribeRequest,
    SendNotificationRequest,
)
from app.schemas.observability import (
    HttpMetricsSummary,
    ObservabilitySummaryRead,
    OrgQuotasRead,
    OrgQuotasUpdate,
    QuotaLimitsRead,
    QuotaUsageRead,
    QuotaUtilizationRead,
    TelemetryStatusRead,
    WindowSuccessRate,
)
from app.schemas.organization import (
    DigestConfigRead,
    DigestConfigUpdate,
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
    "AuditActorType",
    "AuditExportFormat",
    "AuditLogPage",
    "AuditLogRead",
    "AuditRetentionRead",
    "AuditRetentionUpdate",
    "AuditSummaryRead",
    "AuthContext",
    "BillingCheckoutRequest",
    "BillingCheckoutResponse",
    "BillingPortalResponse",
    "BillingSummaryRead",
    "DigestConfigRead",
    "DigestConfigUpdate",
    "HttpMetricsSummary",
    "IntegrationCreate",
    "IntegrationRead",
    "IntegrationTestResult",
    "IntegrationUpdate",
    "LoginRequest",
    "MarkReadRequest",
    "MarketplaceExportBundle",
    "MarketplaceExportBundleTemplate",
    "MarketplaceImportRequest",
    "MarketplaceInstallRequest",
    "MarketplacePublishFromWorkflowRequest",
    "MarketplaceTemplateCreate",
    "MarketplaceTemplateRead",
    "MarketplaceTemplateUpdate",
    "MemberInvite",
    "MembershipDetailed",
    "MembershipRead",
    "MembershipUpdate",
    "MobilePushDeviceCreate",
    "MobilePushDeviceRead",
    "NodePosition",
    "NotificationList",
    "NotificationPreferenceRead",
    "NotificationPreferenceUpdate",
    "NotificationRead",
    "ObservabilitySummaryRead",
    "OrgQuotasRead",
    "OrgQuotasUpdate",
    "OrganizationCreate",
    "OrganizationRead",
    "OrganizationUpdate",
    "Page",
    "PlanCatalogItemRead",
    "PushSubscribeRequest",
    "QuotaLimitsRead",
    "QuotaUsageRead",
    "QuotaUtilizationRead",
    "RefreshRequest",
    "RegisterRequest",
    "SSOAuthorizeResponse",
    "SSOCallbackResponse",
    "SSOConfigRead",
    "SSOConfigUpdate",
    "SandboxExecRequest",
    "SandboxRunList",
    "SandboxRunRead",
    "SendNotificationRequest",
    "TaskCreate",
    "TaskList",
    "TaskRead",
    "TaskUpdate",
    "TelemetryStatusRead",
    "TokenPair",
    "UserRead",
    "UserUpdate",
    "WindowSuccessRate",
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
