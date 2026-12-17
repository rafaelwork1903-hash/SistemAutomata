// Shared domain types — mirror of the Hito 1A backend schemas (app/schemas/*)

export type TaskStatus =
  | "todo"
  | "in_progress"
  | "blocked"
  | "review"
  | "done"
  | "cancelled";

export type TaskPriority = "low" | "medium" | "high" | "urgent";
export type AssigneeType = "human" | "agent";
export type RunStatus =
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "planning"
  | "queued"
  | "executing"
  | "waiting_approval";
export type ApprovalStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "expired"
  | "cancelled";
export type Role = "VIEWER" | "MEMBER" | "ADMIN" | "OWNER";
export type Provider =
  | "linear"
  | "github"
  | "slack"
  | "gmail"
  | "odoo"
  | "http"
  | "webpush"
  | "mcp";

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface UserRead {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
}

export interface OrganizationRead {
  id: string;
  name: string;
  slug: string;
  plan: string;
  is_active: boolean;
  settings: Record<string, unknown>;
  created_at: string;
}

export interface MembershipDetailed {
  id: string;
  org_id: string;
  user_id: string;
  role: Role;
  is_default: boolean;
  user_email?: string | null;
  user_full_name?: string | null;
  created_at: string;
}

export interface Task {
  id: string;
  org_id: string;
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  assignee_type: AssigneeType;
  assignee_user_id: string | null;
  created_by: string | null;
  linear_issue_id: string | null;
  linear_team_key: string | null;
  agent_label_authorized: boolean;
  metadata: Record<string, unknown>;
  due_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskList {
  items: Task[];
  total: number;
}

export interface WorkflowNode {
  id: string;
  type: string;
  label: string;
  config: Record<string, unknown>;
  position: { x: number; y: number };
}

export interface WorkflowEdge {
  source: string;
  target: string;
  branch?: string | null;
}

export interface WorkflowDefinition {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

export interface Workflow {
  id: string;
  org_id: string;
  name: string;
  description: string | null;
  definition: WorkflowDefinition;
  trigger_type: "manual" | "webhook" | "schedule" | "event";
  is_active: boolean;
  version: number;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRunStep {
  id: string;
  seq: number;
  node_id: string;
  node_type: string;
  status: string;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  error: string | null;
  attempt: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  status: RunStatus;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  steps: WorkflowRunStep[];
}

export interface AgentRunStep {
  id: string;
  seq: number;
  kind: "thought" | "action" | "observation" | "tool_call" | "output";
  name: string;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  status: string;
  error?: string | null;
}

export interface AgentRun {
  id: string;
  org_id: string;
  task_id: string | null;
  status: RunStatus;
  provider: string;
  model: string;
  system_prompt: string | null;
  goal: string | null;
  plan: Record<string, unknown>;
  output: Record<string, unknown>;
  error: string | null;
  token_usage: Record<string, number>;
  linear_issue_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  steps: AgentRunStep[];
}

export interface AgentRunList {
  items: AgentRun[];
  total: number;
}

export interface Approval {
  id: string;
  org_id: string;
  task_id: string | null;
  agent_run_id: string | null;
  requested_by: string | null;
  title: string;
  description: string | null;
  payload: Record<string, unknown>;
  status: ApprovalStatus;
  decided_by: string | null;
  decision_note: string | null;
  requested_at: string | null;
  decided_at: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface ApprovalList {
  items: Approval[];
  total: number;
}

export interface NotificationRead {
  id: string;
  org_id: string;
  user_id: string;
  channel: "in_app" | "email" | "slack" | "push";
  category: string;
  title: string;
  body: string | null;
  data: Record<string, unknown>;
  source_task_id: string | null;
  delivery_status: string;
  sent_at: string | null;
  read_at: string | null;
  created_at: string;
}

export interface NotificationList {
  items: NotificationRead[];
  total: number;
  unread: number;
}

export interface Integration {
  id: string;
  org_id: string;
  provider: Provider;
  name: string;
  config: Record<string, unknown>;
  status: "connected" | "error" | "disabled";
  last_error: string | null;
  last_checked_at: string | null;
  created_at: string;
  secret_masked: string;
}

export interface OAuthProvider {
  provider: Provider;
  authorize_url: string;
  default_scopes: string[];
  supports_refresh: boolean;
  configured: boolean;
}

export interface OAuthAuthorizeResult {
  provider: Provider;
  authorize_url: string;
  state: string;
  expires_in: number;
}

export interface OAuthRefreshResult {
  id: string;
  provider: Provider;
  name: string;
  status: "connected" | "error" | "disabled";
  oauth_account: Record<string, unknown>;
  token_expires_at: string | null;
}

export interface LLMProfile {
  name: string;
  provider: string;
  model: string;
  temperature: number;
  max_output_tokens: number;
  supports_tools: boolean;
  supports_json_mode: boolean;
}

export interface ToolSpec {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
  requires_approval: boolean;
  risk_level?: "READ" | "WRITE_SOFT" | "WRITE_CRITICAL";
}

export interface WorkflowTemplate {
  key: string;
  name: string;
  description: string;
  trigger_type: Workflow["trigger_type"];
}

export const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  todo: "Por hacer",
  in_progress: "En progreso",
  blocked: "Bloqueada",
  review: "En revisión",
  done: "Hecha",
  cancelled: "Cancelada",
};

export const TASK_PRIORITY_LABELS: Record<TaskPriority, string> = {
  low: "Baja",
  medium: "Media",
  high: "Alta",
  urgent: "Urgente",
};

export const RUN_STATUS_LABELS: Record<string, string> = {
  queued: "En cola",
  pending: "Pendiente",
  planning: "Planificando",
  executing: "Ejecutando",
  running: "Ejecutando",
  waiting_approval: "Esperando aprobación",
  succeeded: "Exitoso",
  failed: "Fallido",
  cancelled: "Cancelado",
};

export type SandboxStatus =
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "timed_out"
  | "cancelled";

export interface SandboxRun {
  id: string;
  org_id: string;
  requested_by: string | null;
  task_id: string | null;
  agent_run_id: string | null;
  image: string;
  repo_url: string | null;
  ref: string | null;
  commands: string[];
  status: SandboxStatus;
  exit_code: number | null;
  stdout: string;
  stderr: string;
  truncated: boolean;
  timeout_seconds: number;
  duration_ms: number | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SandboxRunList {
  items: SandboxRun[];
  total: number;
  offset: number;
  limit: number;
}

export interface SandboxExecPayload {
  commands: string[];
  repo_url?: string;
  ref?: string;
  timeout_seconds?: number;
  use_github_token?: boolean;
}

export const SANDBOX_STATUS_LABELS: Record<string, string> = {
  pending: "Pendiente",
  running: "Ejecutando",
  succeeded: "Exitoso",
  failed: "Fallido",
  timed_out: "Tiempo agotado",
  cancelled: "Cancelado",
};

export const ROLE_LABELS: Record<Role, string> = {
  VIEWER: "Observador",
  MEMBER: "Miembro",
  ADMIN: "Administrador",
  OWNER: "Propietario",
};

export interface QuotaLimits {
  max_agent_runs_per_month: number;
  max_llm_tokens_per_month: number;
  max_sandbox_runs_per_month: number;
  max_active_workflows: number;
}

export interface QuotaUsage {
  agent_runs: number;
  llm_tokens: number;
  sandbox_runs: number;
  workflows: number;
}

export interface QuotaUtilization {
  agent_runs: number;
  llm_tokens: number;
  sandbox_runs: number;
  workflows: number;
}

export interface OrgQuotas {
  org_id: string;
  period: string;
  period_start: string;
  period_end: string;
  quotas: QuotaLimits;
  usage: QuotaUsage;
  utilization: QuotaUtilization;
  unlimited_convention: string;
}

export interface OrgQuotasUpdatePayload {
  max_agent_runs_per_month?: number;
  max_llm_tokens_per_month?: number;
  max_sandbox_runs_per_month?: number;
  max_active_workflows?: number;
}

export interface WindowSuccessRate {
  total: number;
  succeeded: number;
  failed: number;
  success_rate_pct: number;
}

export interface HttpMetricsSummary {
  total_requests: number;
  errors_5xx: number;
  p50_ms: number;
  p95_ms: number;
  avg_ms: number;
}

export interface TelemetryStatus {
  otel_enabled: boolean;
  otel_active: boolean;
  otel_service_name: string;
  metrics_enabled: boolean;
}

export interface ObservabilitySummary {
  org_id: string;
  window_days: number;
  quotas: OrgQuotas;
  agent_runs_7d: WindowSuccessRate;
  workflow_runs_7d: WindowSuccessRate;
  sandbox_runs_7d: WindowSuccessRate;
  webhook_dlq_dead_letters: number;
  approvals_pending: number;
  http_metrics: HttpMetricsSummary;
  telemetry: TelemetryStatus;
}

export type BillingPlanId = "free" | "pro" | "enterprise";
export type SubscriptionStatus = "active" | "trialing" | "past_due" | "canceled";

export interface PlanCatalogItem {
  id: BillingPlanId;
  name: string;
  tagline: string;
  monthly_price_usd: number;
  quotas: QuotaLimits;
  features: string[];
  is_current: boolean;
  checkout_available: boolean;
}

export interface BillingSummary {
  org_id: string;
  plan: BillingPlanId;
  status: SubscriptionStatus;
  stripe_customer_id: string | null;
  stripe_subscription_id: string | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  stripe_configured: boolean;
  portal_available: boolean;
  configured_prices: Record<string, boolean>;
  period: string;
  quotas: QuotaLimits;
  usage: QuotaUsage;
  utilization: QuotaUtilization;
  plans: PlanCatalogItem[];
}

export interface BillingCheckoutResponse {
  checkout_url: string;
  session_id: string;
  plan: "pro" | "enterprise";
}

export interface BillingPortalResponse {
  portal_url: string;
}

export const BILLING_STATUS_LABELS: Record<SubscriptionStatus, string> = {
  active: "Activa",
  trialing: "En prueba",
  past_due: "Pago pendiente",
  canceled: "Cancelada",
};

export type SSOProtocol = "oidc" | "saml";
export type SSODefaultRole = "VIEWER" | "MEMBER";

export interface SSOConfig {
  org_id: string;
  org_slug: string;
  enabled: boolean;
  protocol: SSOProtocol;
  provider_name: string;
  issuer_url: string;
  client_id: string;
  has_client_secret: boolean;
  secret_masked: string;
  allowed_domains: string[];
  default_role: SSODefaultRole;
  auto_provision: boolean;
  callback_url: string;
  updated_at: string | null;
}

export interface SSOConfigUpdatePayload {
  enabled: boolean;
  protocol: SSOProtocol;
  provider_name: string;
  issuer_url: string;
  client_id: string;
  client_secret?: string | null;
  clear_client_secret?: boolean;
  allowed_domains: string[];
  default_role: SSODefaultRole;
  auto_provision: boolean;
}

export interface SSOAuthorizeResult {
  org_slug: string;
  provider_name: string;
  authorize_url: string;
  state: string;
  expires_in: number;
}

export type MarketplaceCategory = "operations" | "engineering" | "erp" | "alerts" | "custom";
export type MarketplaceSource = "system" | "organization";

export interface MarketplaceTemplate {
  template_ref: string;
  id: string | null;
  org_id: string | null;
  key: string | null;
  slug: string;
  source: MarketplaceSource;
  readonly: boolean;
  name: string;
  description: string;
  category: MarketplaceCategory;
  trigger_type: Workflow["trigger_type"];
  tags: string[];
  version: string;
  definition: WorkflowDefinition;
  required_integrations: string[];
  is_published: boolean;
  install_count: number;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface MarketplaceTemplateCreatePayload {
  slug: string;
  name: string;
  description?: string;
  category?: MarketplaceCategory;
  trigger_type?: Workflow["trigger_type"];
  tags?: string[];
  version?: string;
  definition: WorkflowDefinition;
  required_integrations?: string[];
  is_published?: boolean;
}

export interface MarketplacePublishFromWorkflowPayload {
  slug?: string;
  name?: string;
  description?: string;
  category?: MarketplaceCategory;
  tags?: string[];
  version?: string;
  required_integrations?: string[];
  is_published?: boolean;
}

export interface MarketplaceTemplateUpdatePayload {
  name?: string;
  description?: string;
  category?: MarketplaceCategory;
  trigger_type?: Workflow["trigger_type"];
  tags?: string[];
  version?: string;
  definition?: WorkflowDefinition;
  required_integrations?: string[];
  is_published?: boolean;
}

export interface MarketplaceExportBundleTemplate {
  slug: string;
  name: string;
  description: string;
  category: MarketplaceCategory;
  trigger_type: Workflow["trigger_type"];
  tags: string[];
  version: string;
  required_integrations: string[];
  definition: WorkflowDefinition;
}

export interface MarketplaceExportBundle {
  schema_version: string;
  exported_at?: string | null;
  template: MarketplaceExportBundleTemplate;
}

export interface MarketplaceImportPayload {
  schema_version: string;
  exported_at?: string | null;
  template: Record<string, unknown>;
  is_published?: boolean;
}

export const MARKETPLACE_CATEGORY_LABELS: Record<MarketplaceCategory, string> = {
  operations: "Operaciones",
  engineering: "Ingeniería",
  erp: "ERP",
  alerts: "Alertas",
  custom: "Personalizado",
};

export type AuditActorType = "user" | "agent" | "system" | "webhook";
export type AuditExportFormat = "csv" | "json";

export interface AuditLogEntry {
  id: string;
  org_id: string;
  actor_user_id: string | null;
  actor_type: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  ip_address: string | null;
  data: Record<string, unknown>;
  detail: string | null;
  created_at: string;
}

export interface AuditLogPage {
  items: AuditLogEntry[];
  total: number;
  limit: number;
  offset: number;
}

export interface AuditSummary {
  window_hours: number;
  since: string;
  total_events: number;
  by_action: Record<string, number>;
  by_resource_type: Record<string, number>;
  by_actor_type: Record<string, number>;
}

export interface AuditLogQueryParams {
  action?: string;
  resource_type?: string;
  actor_type?: string;
  actor_user_id?: string;
  search?: string;
  date_from?: string;
  date_to?: string;
  limit?: number;
  offset?: number;
}

export type WebhookDeliveryStatus = "pending" | "retrying" | "succeeded" | "dead_letter";

export interface WebhookDeliveryItem {
  id: string;
  provider: string;
  event_type: string;
  endpoint_path: string;
  status: WebhookDeliveryStatus | string;
  attempts: number;
  max_attempts: number;
  next_retry_at: string | null;
  last_error: string | null;
  processed_at: string | null;
  created_at: string;
}

export interface WebhookDeliveryPage {
  items: WebhookDeliveryItem[];
  total: number;
  offset: number;
  limit: number;
}

export interface WebhookRetryResult {
  id: string;
  status: WebhookDeliveryStatus | string;
  attempts: number;
  next_retry_at: string | null;
  processed_at: string | null;
  last_error: string | null;
}

export type DigestFrequency = "daily" | "weekly";
export type DigestChannel = "in_app" | "email" | "slack";

export interface DigestConfig {
  enabled: boolean;
  frequency: DigestFrequency;
  channels: DigestChannel[];
  last_sent_at: string | null;
}

export interface DigestConfigUpdatePayload {
  enabled: boolean;
  frequency: DigestFrequency;
  channels: DigestChannel[];
}

export interface DigestSendResult {
  digest: {
    org_id: string;
    org_name: string;
    window_hours: number;
    window_start: string;
    generated_at: string;
    metrics: Record<string, number>;
    summary: string;
    llm: { provider: string; model: string } | null;
  };
  recipients: number;
  dispatched: {
    user_id: string;
    channels: { channel: string; ok: boolean }[];
  }[];
}

export const AUDIT_ACTOR_LABELS: Record<string, string> = {
  user: "Usuario",
  agent: "Agente IA",
  system: "Sistema",
  webhook: "Webhook",
};

export const DLQ_STATUS_LABELS: Record<string, string> = {
  pending: "Pendiente",
  retrying: "Reintentando",
  succeeded: "Exitoso",
  dead_letter: "Dead-letter",
};

export type NotificationChannelKey = "in_app" | "email" | "slack" | "push";

export interface NotificationPreferences {
  channels_enabled: Record<NotificationChannelKey, boolean>;
  quiet_hours_enabled: boolean;
  quiet_start: string;
  quiet_end: string;
  timezone: string;
  bypass_critical_hitl: boolean;
  updated_at: string | null;
}

export interface NotificationPreferencesUpdatePayload {
  channels_enabled: Record<NotificationChannelKey, boolean>;
  quiet_hours_enabled: boolean;
  quiet_start: string;
  quiet_end: string;
  timezone: string;
  bypass_critical_hitl: boolean;
}

export type MobilePushPlatform = "expo" | "fcm" | "apns";

export interface MobilePushDevice {
  id: string;
  org_id: string;
  user_id: string;
  platform: MobilePushPlatform | string;
  token_masked: string;
  device_name: string | null;
  app_version: string | null;
  is_active: boolean;
  last_seen_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface MobilePushDeviceCreatePayload {
  platform: MobilePushPlatform;
  token: string;
  device_name?: string;
  app_version?: string;
}

export interface AuditRetentionPolicy {
  retention_days: number;
  auto_purge_enabled: boolean;
}

export interface SentinelConfig {
  enabled: boolean;
  monitor_dlq: boolean;
  monitor_blocked_tasks: boolean;
  monitor_failed_runs: boolean;
  monitor_github_ci: boolean;
  auto_launch_agent: boolean;
  cooldown_minutes: number;
  last_run_at: string | null;
  last_alert_at: string | null;
}

export interface SentinelConfigUpdatePayload {
  enabled?: boolean;
  monitor_dlq?: boolean;
  monitor_blocked_tasks?: boolean;
  monitor_failed_runs?: boolean;
  monitor_github_ci?: boolean;
  auto_launch_agent?: boolean;
  cooldown_minutes?: number;
}

export interface SentinelFindingItem {
  category: string;
  resource_id: string;
  title: string;
  detail: string | null;
}

export interface SentinelRunSummary {
  org_id: string;
  checked_at: string;
  enabled: boolean;
  dlq_dead_letters: number;
  failed_agent_runs: number;
  failed_workflow_runs: number;
  blocked_tasks: number;
  overdue_tasks: number;
  github_ci_failures: number;
  total_findings: number;
  agents_launched: number;
  launched_task_ids: string[];
  alert_triggered: boolean;
  deduplicated_cooldown: boolean;
  recipients: number;
  findings: SentinelFindingItem[];
}
