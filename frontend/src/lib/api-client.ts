// Typed HTTP client for SistemAutomata FastAPI backend.
// Mirrors the Hito 1A API contract: /api/v1/{auth,orgs,tasks,workflows,agents,approvals,notifications,integrations,webhooks,events}
// Auth: Bearer JWT in access_token; refresh token rotated via /auth/refresh.
// Tokens live in memory (session) — never localStorage — to keep XSS surface small.
import type {
  AgentRun,
  AgentRunList,
  Approval,
  ApprovalList,
  AuditExportFormat,
  AuditLogPage,
  AuditLogQueryParams,
  AuditRetentionPolicy,
  AuditSummary,
  BillingCheckoutResponse,
  BillingPortalResponse,
  BillingSummary,
  DigestConfig,
  DigestConfigUpdatePayload,
  DigestSendResult,
  Integration,
  LLMProfile,
  MarketplaceExportBundle,
  MarketplaceImportPayload,
  MarketplacePublishFromWorkflowPayload,
  MarketplaceTemplate,
  MarketplaceTemplateCreatePayload,
  MarketplaceTemplateUpdatePayload,
  MembershipDetailed,
  MobilePushDevice,
  MobilePushDeviceCreatePayload,
  NotificationList,
  NotificationPreferences,
  NotificationPreferencesUpdatePayload,
  OAuthAuthorizeResult,
  OAuthProvider,
  OAuthRefreshResult,
  ObservabilitySummary,
  OrgQuotas,
  OrgQuotasUpdatePayload,
  OrganizationRead,
  SSOAuthorizeResult,
  SSOConfig,
  SSOConfigUpdatePayload,
  SandboxExecPayload,
  SandboxRun,
  SandboxRunList,
  SentinelConfig,
  SentinelConfigUpdatePayload,
  SentinelRunSummary,
  Task,
  TaskList,
  TokenPair,
  ToolSpec,
  UserRead,
  WebhookDeliveryPage,
  WebhookRetryResult,
  Workflow,
  WorkflowRun,
  WorkflowTemplate,
} from "./types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

let accessToken: string | null = null;
let refreshToken: string | null = null;

export function setTokens(pair: TokenPair) {
  accessToken = pair.access_token;
  refreshToken = pair.refresh_token;
}

export function getTokens() {
  return { accessToken, refreshToken };
}

export function clearTokens() {
  accessToken = null;
  refreshToken = null;
}

async function refreshAccessToken(): Promise<string | null> {
  if (!refreshToken) return null;
  try {
    const res = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!res.ok) return null;
    const pair: TokenPair = await res.json();
    setTokens(pair);
    return pair.access_token;
  } catch {
    return null;
  }
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public body?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(
  input: string,
  init: RequestInit = {},
  retries = 1,
): Promise<T> {
  const url = input.startsWith("http") ? input : `${API_BASE}${input}`;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string>),
  };
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;

  const res = await fetch(url, { ...init, headers });

  // 401 with a refresh token → rotate once and retry the original call.
  if (res.status === 401 && accessToken && retries > 0) {
    const rotated = await refreshAccessToken();
    if (rotated) {
      return request<T>(input, init, retries - 1);
    }
    clearTokens();
    throw new ApiError(401, "Sesión expirada. Inicia sesión de nuevo.");
  }

  if (!res.ok) {
    let body: unknown;
    try {
      body = await res.json();
    } catch {
      body = await res.text();
    }
    const detail =
      body && typeof body === "object" && "detail" in body
        ? (body as { detail?: unknown }).detail
        : res.statusText;
    const message =
      typeof detail === "string"
        ? detail
        : detail != null
          ? JSON.stringify(detail)
          : res.statusText;
    throw new ApiError(res.status, message, body);
  }

  if (res.status === 204) return undefined as T;
  return res.json();
}

function buildAuditQueryParams(params?: AuditLogQueryParams): URLSearchParams {
  const qs = new URLSearchParams();
  if (!params) return qs;
  if (params.action) qs.set("action", params.action);
  if (params.resource_type) qs.set("resource_type", params.resource_type);
  if (params.actor_type) qs.set("actor_type", params.actor_type);
  if (params.actor_user_id) qs.set("actor_user_id", params.actor_user_id);
  if (params.search) qs.set("search", params.search);
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  if (typeof params.limit === "number") qs.set("limit", String(params.limit));
  if (typeof params.offset === "number") qs.set("offset", String(params.offset));
  return qs;
}

async function requestBlob(
  input: string,
  retries = 1,
): Promise<{ blob: Blob; filename: string }> {
  const url = input.startsWith("http") ? input : `${API_BASE}${input}`;
  const headers: Record<string, string> = {};
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;

  const res = await fetch(url, { method: "GET", headers });

  if (res.status === 401 && accessToken && retries > 0) {
    const rotated = await refreshAccessToken();
    if (rotated) {
      return requestBlob(input, retries - 1);
    }
    clearTokens();
    throw new ApiError(401, "Sesión expirada. Inicia sesión de nuevo.");
  }

  if (!res.ok) {
    let body: unknown;
    try {
      body = await res.json();
    } catch {
      body = await res.text();
    }
    const detail =
      body && typeof body === "object" && "detail" in body
        ? (body as { detail?: unknown }).detail
        : res.statusText;
    const message =
      typeof detail === "string"
        ? detail
        : detail != null
          ? JSON.stringify(detail)
          : res.statusText;
    throw new ApiError(res.status, message, body);
  }

  const disposition = res.headers.get("content-disposition") ?? "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const filename = match?.[1] ?? "audit-logs";
  return { blob: await res.blob(), filename };
}

export const api = {
  // ---------- auth ----------
  register: (body: { email: string; password: string; full_name?: string; org_name: string }) =>
    request<TokenPair>("/api/v1/auth/register", { method: "POST", body: JSON.stringify(body) }),
  login: (email: string, password: string) =>
    request<TokenPair>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  refresh: () => {
    if (!refreshToken) {
      return Promise.reject(new ApiError(401, "No hay token de actualización disponible."));
    }
    return request<TokenPair>("/api/v1/auth/refresh", {
      method: "POST",
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  },
  me: () => request<UserRead>("/api/v1/auth/me"),
  myOrganizations: () => request<OrganizationRead[]>("/api/v1/auth/me/orgs"),
  selectOrganization: (orgId: string) =>
    request<TokenPair>(
      `/api/v1/auth/me/select-org?org_id=${encodeURIComponent(orgId)}`,
      { method: "POST" },
    ),
  updateMe: (body: { full_name: string }) =>
    request<UserRead>("/api/v1/auth/me", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // ---------- organizations ----------
  createOrganization: (body: { name: string; slug?: string; plan?: string }) =>
    request<OrganizationRead>("/api/v1/orgs", { method: "POST", body: JSON.stringify(body) }),
  currentOrganization: () => request<OrganizationRead>("/api/v1/orgs/current"),
  updateOrganization: (body: {
    name?: string;
    plan?: string;
    settings?: Record<string, unknown>;
    is_active?: boolean;
  }) => request<OrganizationRead>("/api/v1/orgs/current", { method: "PATCH", body: JSON.stringify(body) }),
  listMembers: () => request<MembershipDetailed[]>("/api/v1/orgs/members"),
  inviteMember: (body: { email: string; role?: string }) =>
    request<MembershipDetailed>("/api/v1/orgs/members", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateMemberRole: (membershipId: string, role: string) =>
    request<MembershipDetailed>(`/api/v1/orgs/members/${membershipId}`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),
  removeMember: (membershipId: string) =>
    request<void>(`/api/v1/orgs/members/${membershipId}`, { method: "DELETE" }),

  // ---------- tasks ----------
  listTasks: (params?: Record<string, string>) => {
    const qs = params ? `?${new URLSearchParams(params).toString()}` : "";
    return request<TaskList>(`/api/v1/tasks${qs}`);
  },
  createTask: (body: Record<string, unknown>) =>
    request<Task>("/api/v1/tasks", { method: "POST", body: JSON.stringify(body) }),
  getTask: (id: string) => request<Task>(`/api/v1/tasks/${id}`),
  updateTask: (id: string, body: Record<string, unknown>) =>
    request<Task>(`/api/v1/tasks/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTask: (id: string) => request<void>(`/api/v1/tasks/${id}`, { method: "DELETE" }),
  authorizeAgent: (taskId: string, authorized: boolean) =>
    request<Task>(`/api/v1/tasks/${taskId}/authorize-agent?authorized=${authorized}`, {
      method: "POST",
    }),
  notifyAssignee: (taskId: string, channels: string[] = ["in_app"]) => {
    const qs = new URLSearchParams();
    channels.forEach((ch) => qs.append("channels", ch));
    return request<{ dispatched: { channel: string; ok: boolean; detail: string | null }[] }>(
      `/api/v1/tasks/${taskId}/notify?${qs.toString()}`,
      { method: "POST" },
    );
  },

  // ---------- workflows ----------
  listTemplates: () => request<WorkflowTemplate[]>("/api/v1/workflows/templates"),
  createFromTemplate: (key: string) =>
    request<Workflow>(`/api/v1/workflows/from-template/${encodeURIComponent(key)}`, {
      method: "POST",
    }),
  listWorkflows: () => request<Workflow[]>("/api/v1/workflows"),
  createWorkflow: (body: Record<string, unknown>) =>
    request<Workflow>("/api/v1/workflows", { method: "POST", body: JSON.stringify(body) }),
  getWorkflow: (id: string) => request<Workflow>(`/api/v1/workflows/${id}`),
  updateWorkflow: (id: string, body: Record<string, unknown>) =>
    request<Workflow>(`/api/v1/workflows/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteWorkflow: (id: string) => request<void>(`/api/v1/workflows/${id}`, { method: "DELETE" }),
  startWorkflowRun: (workflowId: string, input: Record<string, unknown> = {}) =>
    request<WorkflowRun>(`/api/v1/workflows/${workflowId}/runs`, {
      method: "POST",
      body: JSON.stringify({ input }),
    }),
  listWorkflowRuns: (workflowId: string) =>
    request<{ items: WorkflowRun[]; total: number }>(`/api/v1/workflows/${workflowId}/runs`),
  getWorkflowRun: (runId: string) => request<WorkflowRun>(`/api/v1/workflows/runs/${runId}`),

  // ---------- agents ----------
  listProfiles: () => request<LLMProfile[]>("/api/v1/agents/profiles"),
  listTools: () => request<ToolSpec[]>("/api/v1/agents/tools"),
  startAgentRun: (body: {
    task_id: string;
    provider?: string;
    model?: string;
    system_prompt?: string;
    goal?: string;
  }) => request<AgentRun>("/api/v1/agents/runs", { method: "POST", body: JSON.stringify(body) }),
  listAgentRuns: (params?: Record<string, string>) => {
    const qs = params ? `?${new URLSearchParams(params).toString()}` : "";
    return request<AgentRunList>(`/api/v1/agents/runs${qs}`);
  },
  getAgentRun: (id: string) => request<AgentRun>(`/api/v1/agents/runs/${id}`),
  cancelAgentRun: (id: string) =>
    request<AgentRun>(`/api/v1/agents/runs/${id}/cancel`, { method: "POST" }),
  recentAgentNotifications: (limit = 10) =>
    request<Record<string, unknown>[]>(`/api/v1/agents/notifications/recent?limit=${limit}`),

  // ---------- approvals ----------
  listApprovals: (params?: Record<string, string>) => {
    const qs = params ? `?${new URLSearchParams(params).toString()}` : "";
    return request<ApprovalList>(`/api/v1/approvals${qs}`);
  },
  createApproval: (body: Record<string, unknown>) =>
    request<Approval>("/api/v1/approvals", { method: "POST", body: JSON.stringify(body) }),
  getApproval: (id: string) => request<Approval>(`/api/v1/approvals/${id}`),
  decideApproval: (id: string, approve: boolean, note?: string) =>
    request<Approval>(`/api/v1/approvals/${id}/decide`, {
      method: "POST",
      body: JSON.stringify({ approve, note }),
    }),

  // ---------- notifications ----------
  listNotifications: (params?: Record<string, string>) => {
    const qs = params ? `?${new URLSearchParams(params).toString()}` : "";
    return request<NotificationList>(`/api/v1/notifications${qs}`);
  },
  sendTestNotification: (channels: string[] = ["in_app", "push"]) => {
    const qs = new URLSearchParams();
    channels.forEach((ch) => qs.append("channels", ch));
    return request<{ dispatched: { channel: string; ok: boolean; detail: string | null }[] }>(
      `/api/v1/notifications/test?${qs.toString()}`,
      { method: "POST" },
    );
  },
  markNotificationsRead: (ids: string[] = []) =>
    request<{ marked: number }>("/api/v1/notifications/read", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),
  subscribePush: (body: {
    endpoint: string;
    keys: { p256dh: string; auth: string };
    user_agent?: string;
  }) =>
    request<Record<string, unknown>>("/api/v1/notifications/push/subscribe", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteNotification: (id: string) =>
    request<void>(`/api/v1/notifications/${id}`, { method: "DELETE" }),

  // ---------- integrations ----------
  listIntegrations: (provider?: string) => {
    const qs = provider ? `?provider=${encodeURIComponent(provider)}` : "";
    return request<Integration[]>(`/api/v1/integrations${qs}`);
  },
  createIntegration: (body: {
    provider: string;
    name: string;
    config?: Record<string, unknown>;
    secret?: string;
  }) => request<Integration>("/api/v1/integrations", { method: "POST", body: JSON.stringify(body) }),
  testIntegration: (id: string) =>
    request<{ ok: boolean; detail: string | null; latency_ms: number | null }>(
      `/api/v1/integrations/${id}/test`,
      { method: "POST" },
    ),
  deleteIntegration: (id: string) =>
    request<void>(`/api/v1/integrations/${id}`, { method: "DELETE" }),

  // ---------- OAuth2 ----------
  listOAuthProviders: () => request<OAuthProvider[]>("/api/v1/oauth/providers"),
  getOAuthAuthorizeUrl: (provider: string, name?: string) => {
    const qs = name ? `?name=${encodeURIComponent(name)}` : "";
    return request<OAuthAuthorizeResult>(`/api/v1/oauth/${provider}/authorize${qs}`);
  },
  refreshOAuthIntegration: (provider: string, integrationId: string) =>
    request<OAuthRefreshResult>(
      `/api/v1/oauth/${provider}/${encodeURIComponent(integrationId)}/refresh`,
      { method: "POST" },
    ),

  // ---------- Sandbox (Fase 2C) ----------
  listSandboxRuns: (params?: Record<string, string>) => {
    const qs = params ? `?${new URLSearchParams(params).toString()}` : "";
    return request<SandboxRunList>(`/api/v1/sandbox/runs${qs}`);
  },
  execSandbox: (body: SandboxExecPayload) =>
    request<SandboxRun>("/api/v1/sandbox/exec", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getSandboxRun: (runId: string) =>
    request<SandboxRun>(`/api/v1/sandbox/runs/${encodeURIComponent(runId)}`),
  deleteSandboxRun: (runId: string) =>
    request<void>(`/api/v1/sandbox/runs/${encodeURIComponent(runId)}`, { method: "DELETE" }),

  // ---------- Observability & Quotas (Fase 3A) ----------
  getObservabilitySummary: () =>
    request<ObservabilitySummary>("/api/v1/observability/summary"),
  getObservabilityQuotas: () =>
    request<OrgQuotas>("/api/v1/observability/quotas"),
  updateObservabilityQuotas: (body: OrgQuotasUpdatePayload) =>
    request<OrgQuotas>("/api/v1/observability/quotas", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // ---------- Billing & Stripe (Fase 3B) ----------
  getBillingSummary: () => request<BillingSummary>("/api/v1/billing/summary"),
  createBillingCheckout: (plan: "pro" | "enterprise") =>
    request<BillingCheckoutResponse>("/api/v1/billing/checkout", {
      method: "POST",
      body: JSON.stringify({ plan }),
    }),
  createBillingPortal: () =>
    request<BillingPortalResponse>("/api/v1/billing/portal", {
      method: "POST",
    }),

  // ---------- Enterprise SSO / OIDC (Fase 3B) ----------
  getSSOConfig: () => request<SSOConfig>("/api/v1/sso/config"),
  updateSSOConfig: (body: SSOConfigUpdatePayload) =>
    request<SSOConfig>("/api/v1/sso/config", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  getSSOAuthorizeUrl: (orgSlug: string) =>
    request<SSOAuthorizeResult>(
      `/api/v1/sso/${encodeURIComponent(orgSlug.trim().toLowerCase())}/authorize`,
    ),

  // ---------- Marketplace (Fase 3C) ----------
  listMarketplaceTemplates: (params?: {
    category?: string;
    search?: string;
    source?: string;
    include_unpublished?: boolean;
  }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.search) qs.set("search", params.search);
    if (params?.source) qs.set("source", params.source);
    if (params?.include_unpublished) qs.set("include_unpublished", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<MarketplaceTemplate[]>(`/api/v1/marketplace/templates${suffix}`);
  },
  getMarketplaceTemplate: (templateRef: string) =>
    request<MarketplaceTemplate>(
      `/api/v1/marketplace/templates/${encodeURIComponent(templateRef)}`,
    ),
  createMarketplaceTemplate: (body: MarketplaceTemplateCreatePayload) =>
    request<MarketplaceTemplate>("/api/v1/marketplace/templates", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  publishWorkflowToMarketplace: (
    workflowId: string,
    body: MarketplacePublishFromWorkflowPayload = {},
  ) =>
    request<MarketplaceTemplate>(
      `/api/v1/marketplace/templates/from-workflow/${encodeURIComponent(workflowId)}`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  updateMarketplaceTemplate: (templateId: string, body: MarketplaceTemplateUpdatePayload) =>
    request<MarketplaceTemplate>(
      `/api/v1/marketplace/templates/${encodeURIComponent(templateId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    ),
  deleteMarketplaceTemplate: (templateId: string) =>
    request<void>(`/api/v1/marketplace/templates/${encodeURIComponent(templateId)}`, {
      method: "DELETE",
    }),
  installMarketplaceTemplate: (templateRef: string, body?: { name?: string }) =>
    request<Workflow>(
      `/api/v1/marketplace/templates/${encodeURIComponent(templateRef)}/install`,
      {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      },
    ),
  exportMarketplaceTemplate: (templateId: string) =>
    request<MarketplaceExportBundle>(
      `/api/v1/marketplace/templates/${encodeURIComponent(templateId)}/export`,
    ),
  importMarketplaceTemplate: (body: MarketplaceImportPayload) =>
    request<MarketplaceTemplate>("/api/v1/marketplace/templates/import", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // ---------- Audit & Compliance (Fase 3D) ----------
  listAuditLogs: (params?: AuditLogQueryParams) => {
    const qs = buildAuditQueryParams(params).toString();
    return request<AuditLogPage>(`/api/v1/audit/logs${qs ? `?${qs}` : ""}`);
  },
  getAuditSummary: (hours = 24) =>
    request<AuditSummary>(`/api/v1/audit/summary?hours=${encodeURIComponent(String(hours))}`),
  exportAuditLogs: (fmt: AuditExportFormat, params?: AuditLogQueryParams) => {
    const qs = buildAuditQueryParams({
      action: params?.action,
      resource_type: params?.resource_type,
      actor_type: params?.actor_type,
      actor_user_id: params?.actor_user_id,
      search: params?.search,
      date_from: params?.date_from,
      date_to: params?.date_to,
    });
    qs.set("fmt", fmt);
    return requestBlob(`/api/v1/audit/export?${qs.toString()}`);
  },

  // ---------- Webhooks DLQ & Scheduled Digests (Fase 3D) ----------
  listDlqDeliveries: (params?: {
    status?: string;
    provider?: string;
    offset?: number;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.provider) qs.set("provider", params.provider);
    if (typeof params?.offset === "number") qs.set("offset", String(params.offset));
    if (typeof params?.limit === "number") qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<WebhookDeliveryPage>(`/api/v1/webhooks/dlq${suffix}`);
  },
  retryDlqDelivery: (deliveryId: string) =>
    request<WebhookRetryResult>(
      `/api/v1/webhooks/dlq/${encodeURIComponent(deliveryId)}/retry`,
      { method: "POST" },
    ),
  discardDlqDelivery: (deliveryId: string) =>
    request<void>(`/api/v1/webhooks/dlq/${encodeURIComponent(deliveryId)}`, {
      method: "DELETE",
    }),
  getDigestConfig: () => request<DigestConfig>("/api/v1/orgs/digest/config"),
  updateDigestConfig: (body: DigestConfigUpdatePayload) =>
    request<DigestConfig>("/api/v1/orgs/digest/config", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  sendOrgDigest: (params?: { window_hours?: number; channels?: string[] }) => {
    const qs = new URLSearchParams();
    if (typeof params?.window_hours === "number") {
      qs.set("window_hours", String(params.window_hours));
    }
    params?.channels?.forEach((ch) => qs.append("channels", ch));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<DigestSendResult>(`/api/v1/orgs/digest/send${suffix}`, {
      method: "POST",
    });
  },

  // ---------- Notification Preferences & Mobile Push Devices (Fase 3E) ----------
  getNotificationPreferences: () =>
    request<NotificationPreferences>("/api/v1/notifications/preferences"),
  updateNotificationPreferences: (body: NotificationPreferencesUpdatePayload) =>
    request<NotificationPreferences>("/api/v1/notifications/preferences", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  listMobilePushDevices: () => request<MobilePushDevice[]>("/api/v1/notifications/devices"),
  registerMobilePushDevice: (body: MobilePushDeviceCreatePayload) =>
    request<MobilePushDevice>("/api/v1/notifications/devices", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteMobilePushDevice: (deviceId: string) =>
    request<void>(`/api/v1/notifications/devices/${encodeURIComponent(deviceId)}`, {
      method: "DELETE",
    }),

  // ---------- Audit Retention Policy (Fase 3E) ----------
  getAuditRetention: () => request<AuditRetentionPolicy>("/api/v1/audit/retention"),
  updateAuditRetention: (retentionDays: number) =>
    request<AuditRetentionPolicy>("/api/v1/audit/retention", {
      method: "PATCH",
      body: JSON.stringify({ retention_days: retentionDays }),
    }),

  // ---------- Proactive Sentinel (Fase 4A) ----------
  getSentinelConfig: () => request<SentinelConfig>("/api/v1/orgs/sentinel/config"),
  updateSentinelConfig: (body: SentinelConfigUpdatePayload) =>
    request<SentinelConfig>("/api/v1/orgs/sentinel/config", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  runSentinelNow: () =>
    request<SentinelRunSummary>("/api/v1/orgs/sentinel/run", {
      method: "POST",
    }),
};

export { API_BASE };
