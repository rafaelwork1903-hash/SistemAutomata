// In-memory Node.js backend store & router mirroring SistemAutomata /api/v1/* contracts.
// Allows the Next.js frontend to boot and operate end-to-end inside AI Studio's Node.js runtime
// without requiring an external Python FastAPI, PostgreSQL, or Redis instance.

import crypto from "node:crypto";
import type {
  AgentRun,
  Approval,
  AuditLogEntry,
  AuditSummary,
  BillingPlanId,
  BillingSummary,
  DigestChannel,
  DigestConfig,
  DigestFrequency,
  Integration,
  LLMProfile,
  MarketplaceCategory,
  MarketplaceTemplate,
  MembershipDetailed,
  MobilePushDevice,
  NotificationChannelKey,
  NotificationPreferences,
  NotificationRead,
  OAuthProvider,
  ObservabilitySummary,
  OrgQuotas,
  OrganizationRead,
  PlanCatalogItem,
  Provider,
  QuotaLimits,
  Role,
  SSOConfig,
  SSODefaultRole,
  SSOProtocol,
  SandboxRun,
  SandboxStatus,
  SentinelConfig,
  SentinelFindingItem,
  SentinelRunSummary,
  SubscriptionStatus,
  Task,
  TaskPriority,
  TaskStatus,
  TokenPair,
  ToolSpec,
  UserRead,
  WebhookDeliveryItem,
  WindowSuccessRate,
  Workflow,
  WorkflowDefinition,
  WorkflowRun,
  WorkflowRunStep,
  WorkflowTemplate,
} from "./types";

interface StoredWebhookDelivery extends WebhookDeliveryItem {
  org_id: string;
}

interface StoredUser extends UserRead {
  password: string;
}

interface SessionRecord {
  accessToken: string;
  refreshToken: string;
  userId: string;
  orgId: string;
}

interface StoredTemplate {
  key: string;
  name: string;
  description: string;
  trigger_type: Workflow["trigger_type"];
  definition: WorkflowDefinition;
}

export interface ApiDispatchRequest {
  method: string;
  pathSegments: string[];
  query: URLSearchParams;
  headers: Record<string, string | undefined>;
  body?: unknown;
}

export interface ApiDispatchResponse {
  status: number;
  body?: unknown;
  rawBody?: string;
  headers?: Record<string, string>;
}

export type RealtimeListener = (event: { orgId: string; type: string; payload: Record<string, unknown> }) => void;

export interface MockBackendStore {
  users: Map<string, StoredUser>;
  organizations: Map<string, OrganizationRead>;
  memberships: Map<string, MembershipDetailed>;
  sessionsByAccess: Map<string, SessionRecord>;
  sessionsByRefresh: Map<string, SessionRecord>;
  tasks: Map<string, Task>;
  workflows: Map<string, Workflow>;
  workflowRuns: Map<string, WorkflowRun>;
  agentRuns: Map<string, AgentRun>;
  approvals: Map<string, Approval>;
  notifications: Map<string, NotificationRead>;
  integrations: Map<string, Integration>;
  sandboxRuns: Map<string, SandboxRun>;
  billingSubscriptions: Map<
    string,
    {
      plan: BillingPlanId;
      status: SubscriptionStatus;
      stripe_customer_id: string | null;
      stripe_subscription_id: string | null;
      current_period_end: string | null;
      cancel_at_period_end: boolean;
    }
  >;
  ssoConfigs: Map<string, SSOConfig>;
  marketplaceTemplates: Map<string, MarketplaceTemplate>;
  auditLogs: Map<string, AuditLogEntry>;
  webhookDeliveries: Map<string, StoredWebhookDelivery>;
  pushSubscriptions: Map<string, { id: string; userId: string; endpoint: string }>;
  notificationPreferences: Map<string, NotificationPreferences & { org_id: string; user_id: string }>;
  mobilePushDevices: Map<string, MobilePushDevice & { token: string }>;
  listeners: Set<RealtimeListener>;
}

const LLM_PROFILES: LLMProfile[] = [
  { name: "gemini-flash", provider: "gemini", model: "gemini-2.0-flash", temperature: 0.2, max_output_tokens: 2048, supports_tools: true, supports_json_mode: true },
  { name: "gemini-pro", provider: "gemini", model: "gemini-2.0-pro", temperature: 0.1, max_output_tokens: 2048, supports_tools: true, supports_json_mode: true },
  { name: "gpt-4o-mini", provider: "openai", model: "gpt-4o-mini", temperature: 0.2, max_output_tokens: 2048, supports_tools: true, supports_json_mode: true },
  { name: "gpt-4o", provider: "openai", model: "gpt-4o", temperature: 0.1, max_output_tokens: 2048, supports_tools: true, supports_json_mode: true },
  { name: "claude-haiku", provider: "anthropic", model: "claude-3-5-haiku-latest", temperature: 0.2, max_output_tokens: 4096, supports_tools: true, supports_json_mode: true },
  { name: "claude-sonnet", provider: "anthropic", model: "claude-3-5-sonnet-latest", temperature: 0.1, max_output_tokens: 4096, supports_tools: true, supports_json_mode: true },
  { name: "ollama-llama3", provider: "ollama", model: "llama3.1:8b", temperature: 0.2, max_output_tokens: 2048, supports_tools: false, supports_json_mode: true },
];

const TOOL_SPECS: ToolSpec[] = [
  { name: "linear.list_issues", description: "Lista issues de Linear por equipo", parameters: { team_key: "string" }, requires_approval: false, risk_level: "READ" },
  { name: "github.create_draft_pr", description: "Crea una rama y Draft PR en GitHub", parameters: { repo: "string", title: "string" }, requires_approval: true, risk_level: "WRITE_CRITICAL" },
  { name: "odoo.update_record", description: "Actualiza un registro en Odoo ERP", parameters: { model: "string", id: "number" }, requires_approval: true, risk_level: "WRITE_CRITICAL" },
  { name: "slack.post_message", description: "Publica un mensaje en un canal de Slack", parameters: { channel: "string", text: "string" }, requires_approval: true, risk_level: "WRITE_CRITICAL" },
  { name: "sandbox_run", description: "Clona un repositorio HTTPS opcional y ejecuta pruebas/linters en un contenedor Docker efímero.", parameters: { commands: "array", repo_url: "string", ref: "string" }, requires_approval: true, risk_level: "WRITE_CRITICAL" },
];

const WORKFLOW_TEMPLATES: StoredTemplate[] = [
  {
    key: "incident_to_linear",
    name: "Alerta → Linear + Slack",
    description: "Clasifica una alerta entrante y crea issue en Linear solo si es crítica, notificando a Slack.",
    trigger_type: "webhook",
    definition: {
      nodes: [
        { id: "trigger", type: "webhook_trigger", label: "Alerta entrante", config: {}, position: { x: 0, y: 0 } },
        { id: "severity_check", type: "condition", label: "¿Es crítica?", config: { left: "{{input.severity}}", operator: "eq", right: "critical" }, position: { x: 200, y: 0 } },
        { id: "create_issue", type: "linear_action", label: "Crear issue en Linear", config: { action: "create_issue", title: "Alerta: {{input.title}}" }, position: { x: 400, y: -80 } },
        { id: "slack_warn", type: "slack_message", label: "Avisar a #ops", config: { channel: "#ops", text: "Alerta crítica: {{input.title}}" }, position: { x: 400, y: 100 } },
        { id: "register_task", type: "create_task", label: "Registrar tarea de seguimiento", config: { title: "Seguimiento de alerta", priority: "high" }, position: { x: 620, y: -80 } },
      ],
      edges: [
        { source: "trigger", target: "severity_check" },
        { source: "severity_check", target: "create_issue", branch: "true" },
        { source: "severity_check", target: "slack_warn", branch: "true" },
        { source: "create_issue", target: "register_task" },
      ],
    },
  },
  {
    key: "daily_standup_notify",
    name: "Recordatorio diario de standup",
    description: "Notificación multicanal (in-app + Slack) para el standup diario.",
    trigger_type: "schedule",
    definition: {
      nodes: [
        { id: "trigger", type: "schedule_trigger", label: "Lun-Vie 08:45", config: { cron: "45 8 * * 1-5" }, position: { x: 0, y: 0 } },
        { id: "notify", type: "notify_user", label: "Avisar al equipo", config: { title: "Standup en 15 minutos", channels: ["in_app", "slack"] }, position: { x: 220, y: 0 } },
      ],
      edges: [{ source: "trigger", target: "notify" }],
    },
  },
  {
    key: "webhook_to_slack",
    name: "Webhook → Slack",
    description: "Reenvía cualquier webhook entrante formateado a un canal de Slack.",
    trigger_type: "webhook",
    definition: {
      nodes: [
        { id: "trigger", type: "webhook_trigger", label: "Webhook", config: {}, position: { x: 0, y: 0 } },
        { id: "format", type: "transform", label: "Formatear mensaje", config: { template: { text: "Nuevo evento recibido" } }, position: { x: 220, y: 0 } },
        { id: "send", type: "slack_message", label: "Publicar en Slack", config: { channel: "#general" }, position: { x: 440, y: 0 } },
      ],
      edges: [
        { source: "trigger", target: "format" },
        { source: "format", target: "send" },
      ],
    },
  },
  {
    key: "pr_review_agent",
    name: "PR abierto → tarea + agente revisor",
    description: "Crea una tarea de revisión y lanza un agente IA (requiere etiqueta autorizada en Linear).",
    trigger_type: "webhook",
    definition: {
      nodes: [
        { id: "trigger", type: "webhook_trigger", label: "GitHub webhook", config: {}, position: { x: 0, y: 0 } },
        { id: "create_task", type: "create_task", label: "Tarea de revisión", config: { title: "Revisar PR", priority: "medium" }, position: { x: 220, y: 0 } },
        { id: "agent", type: "agent_task", label: "Agente revisor", config: { profile: "gpt-4o-mini", goal: "Analiza el PR y resume riesgos." }, position: { x: 440, y: 0 } },
      ],
      edges: [
        { source: "trigger", target: "create_task" },
        { source: "create_task", target: "agent" },
      ],
    },
  },
];

const SYSTEM_MARKETPLACE_META: Record<
  string,
  {
    category: MarketplaceCategory;
    tags: string[];
    version: string;
    required_integrations: string[];
  }
> = {
  incident_to_linear: {
    category: "alerts",
    tags: ["alerts", "linear", "slack", "incident"],
    version: "1.0.0",
    required_integrations: ["linear", "slack"],
  },
  daily_standup_notify: {
    category: "operations",
    tags: ["standup", "schedule", "slack", "notifications"],
    version: "1.0.0",
    required_integrations: ["slack"],
  },
  webhook_to_slack: {
    category: "alerts",
    tags: ["webhook", "slack", "transform"],
    version: "1.0.0",
    required_integrations: ["slack"],
  },
  pr_review_agent: {
    category: "engineering",
    tags: ["github", "ai-agent", "pull-request"],
    version: "1.0.0",
    required_integrations: ["github", "linear"],
  },
};

const MARKETPLACE_SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])$/;
const MARKETPLACE_CATEGORIES = new Set<MarketplaceCategory>([
  "operations",
  "engineering",
  "erp",
  "alerts",
  "custom",
]);
const FORBIDDEN_SECRET_KEYS = new Set([
  "secret",
  "secret_envelope",
  "client_secret",
  "client_secret_envelope",
  "api_key",
  "apikey",
  "access_token",
  "refresh_token",
  "password",
  "passwd",
  "private_key",
  "signing_secret",
  "webhook_secret",
  "bearer_token",
  "auth_token",
]);

function validateMarketplaceSecrets(val: unknown): string | null {
  if (Array.isArray(val)) {
    for (const item of val) {
      const err = validateMarketplaceSecrets(item);
      if (err) return err;
    }
    return null;
  }
  if (typeof val === "object" && val !== null) {
    for (const [k, v] of Object.entries(val)) {
      const lower = k.trim().toLowerCase();
      if (
        FORBIDDEN_SECRET_KEYS.has(lower) ||
        lower.endsWith("_secret") ||
        lower.endsWith("_api_key") ||
        lower.endsWith("_access_token") ||
        lower.endsWith("_password") ||
        lower.endsWith("_envelope")
      ) {
        return `Embedded secret key '${k}' is forbidden in templates`;
      }
      const err = validateMarketplaceSecrets(v);
      if (err) return err;
    }
    return null;
  }
  if (typeof val === "string") {
    const t = val.trim();
    if (!(t.startsWith("{{") && t.endsWith("}}"))) {
      const l = t.toLowerCase();
      if (l.startsWith("sk-") || l.startsWith("ghp_") || l.startsWith("xoxb-") || l.startsWith("whsec_")) {
        return "Embedded credential token detected in template definition";
      }
    }
  }
  return null;
}

function validateMarketplaceDefinition(def: unknown): string | null {
  if (typeof def !== "object" || def === null || Array.isArray(def)) {
    return "Template definition must be a JSON object";
  }
  const obj = def as { nodes?: unknown; edges?: unknown };
  if (!Array.isArray(obj.nodes) || obj.nodes.length === 0) {
    return "Template definition must have at least one node";
  }
  const edges = Array.isArray(obj.edges) ? obj.edges : [];
  const nodeIds: string[] = [];
  const nodeSet = new Set<string>();
  for (const n of obj.nodes) {
    if (typeof n !== "object" || n === null) return "Invalid workflow node";
    const id = String((n as { id?: unknown }).id ?? "");
    if (!id) return "Each node must have a non-empty id";
    if (nodeSet.has(id)) return `Duplicated node id '${id}'`;
    nodeSet.add(id);
    nodeIds.push(id);
  }
  const adj = new Map<string, string[]>();
  for (const id of nodeIds) adj.set(id, []);
  for (const e of edges) {
    if (typeof e !== "object" || e === null) return "Invalid workflow edge";
    const src = String((e as { source?: unknown }).source ?? "");
    const tgt = String((e as { target?: unknown }).target ?? "");
    if (!nodeSet.has(src) || !nodeSet.has(tgt)) return "Edge references unknown node";
    if (src === tgt) return `Self-loop detected on node '${src}'`;
    adj.get(src)?.push(tgt);
  }
  const state = new Map<string, number>();
  for (const root of nodeIds) {
    if ((state.get(root) ?? 0) !== 0) continue;
    const stack: [string, number][] = [[root, 0]];
    while (stack.length > 0) {
      const top = stack[stack.length - 1];
      const [node, idx] = top;
      if (idx === 0) state.set(node, 1);
      const nextList = adj.get(node) ?? [];
      if (idx < nextList.length) {
        top[1] = idx + 1;
        const nxt = nextList[idx];
        const st = state.get(nxt) ?? 0;
        if (st === 1) return `Cycle detected at node '${nxt}'`;
        if (st === 0) stack.push([nxt, 0]);
      } else {
        state.set(node, 2);
        stack.pop();
      }
    }
  }
  return validateMarketplaceSecrets(def);
}

function serializeSystemMarketplaceTemplate(tpl: StoredTemplate): MarketplaceTemplate {
  const meta = SYSTEM_MARKETPLACE_META[tpl.key] ?? {
    category: "custom" as MarketplaceCategory,
    tags: [],
    version: "1.0.0",
    required_integrations: [],
  };
  return {
    template_ref: tpl.key,
    id: null,
    org_id: null,
    key: tpl.key,
    slug: tpl.key,
    source: "system",
    readonly: true,
    name: tpl.name,
    description: tpl.description,
    category: meta.category,
    trigger_type: tpl.trigger_type,
    tags: [...meta.tags],
    version: meta.version,
    definition: structuredClone(tpl.definition),
    required_integrations: [...meta.required_integrations],
    is_published: true,
    install_count: 0,
    created_by: null,
    created_at: null,
    updated_at: null,
  };
}

const OAUTH_PROVIDERS: OAuthProvider[] = [
  { provider: "github", authorize_url: "https://github.com/login/oauth/authorize", default_scopes: ["repo", "read:user"], supports_refresh: false, configured: false },
  { provider: "linear", authorize_url: "https://linear.app/oauth/authorize", default_scopes: ["read", "write"], supports_refresh: true, configured: false },
  { provider: "slack", authorize_url: "https://slack.com/oauth/v2/authorize", default_scopes: ["chat:write", "channels:read"], supports_refresh: true, configured: false },
  { provider: "gmail", authorize_url: "https://accounts.google.com/o/oauth2/v2/auth", default_scopes: ["https://www.googleapis.com/auth/gmail.send"], supports_refresh: true, configured: false },
];

function nowIso(): string {
  return new Date().toISOString();
}

function makeId(): string {
  return crypto.randomUUID();
}

function slugify(name: string): string {
  return (
    name
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "org"
  );
}

function maskSecret(secret?: string): string {
  if (!secret) return "—";
  if (secret.length <= 4) return "****";
  return `****${secret.slice(-4)}`;
}

function normalizeRole(role?: string): Role {
  const upper = (role ?? "MEMBER").toUpperCase();
  if (upper === "OWNER" || upper === "ADMIN" || upper === "MEMBER" || upper === "VIEWER") {
    return upper;
  }
  return "MEMBER";
}

function emitRealtime(store: MockBackendStore, orgId: string, type: string, payload: Record<string, unknown>) {
  for (const listener of store.listeners) {
    try {
      listener({ orgId, type, payload });
    } catch {
      // Ignore broken listener
    }
  }
}

function createSession(store: MockBackendStore, userId: string, orgId: string): TokenPair {
  const accessToken = `sa_acc_${crypto.randomBytes(24).toString("hex")}`;
  const refreshToken = `sa_ref_${crypto.randomBytes(24).toString("hex")}`;
  const session: SessionRecord = { accessToken, refreshToken, userId, orgId };
  store.sessionsByAccess.set(accessToken, session);
  store.sessionsByRefresh.set(refreshToken, session);
  return {
    access_token: accessToken,
    refresh_token: refreshToken,
    token_type: "bearer",
    expires_in: 3600,
  };
}

function seedDemoData(store: MockBackendStore) {
  const ts = nowIso();
  const userId = "user-demo-owner";
  const orgId = "org-demo-main";

  store.users.set(userId, {
    id: userId,
    email: "admin@sistemautomata.com",
    password: "password123",
    full_name: "Ana Operadora",
    is_active: true,
    created_at: ts,
  });

  store.organizations.set(orgId, {
    id: orgId,
    name: "SistemAutomata Ops",
    slug: "sistemautomata-ops",
    plan: "pro",
    is_active: true,
    settings: { linear_ai_label: "ai-agent", default_profile: "gemini-flash" },
    created_at: ts,
  });

  const membershipId = "mem-demo-owner";
  store.memberships.set(membershipId, {
    id: membershipId,
    org_id: orgId,
    user_id: userId,
    role: "OWNER",
    is_default: true,
    user_email: "admin@sistemautomata.com",
    user_full_name: "Ana Operadora",
    created_at: ts,
  });

  const task1Id = "task-demo-1";
  const task2Id = "task-demo-2";
  const task3Id = "task-demo-3";

  store.tasks.set(task1Id, {
    id: task1Id,
    org_id: orgId,
    title: "Conciliar facturas pendientes en Odoo",
    description: "Revisar lote mensual y proponer asientos contables bajo aprobación HITL.",
    status: "in_progress",
    priority: "high",
    assignee_type: "agent",
    assignee_user_id: null,
    created_by: userId,
    linear_issue_id: "OPS-142",
    linear_team_key: "OPS",
    agent_label_authorized: true,
    metadata: { linear_label: "ai-agent" },
    due_at: null,
    completed_at: null,
    created_at: ts,
    updated_at: ts,
  });

  store.tasks.set(task2Id, {
    id: task2Id,
    org_id: orgId,
    title: "Auditar alertas de webhooks DLQ",
    description: "Confirmar reintentos exitosos del último despliegue.",
    status: "todo",
    priority: "medium",
    assignee_type: "human",
    assignee_user_id: userId,
    created_by: userId,
    linear_issue_id: "OPS-145",
    linear_team_key: "OPS",
    agent_label_authorized: false,
    metadata: {},
    due_at: null,
    completed_at: null,
    created_at: ts,
    updated_at: ts,
  });

  store.tasks.set(task3Id, {
    id: task3Id,
    org_id: orgId,
    title: "Resumen ejecutivo semanal de incidentes",
    description: "Compilación automática enviada a #ops y correo de dirección.",
    status: "done",
    priority: "low",
    assignee_type: "agent",
    assignee_user_id: null,
    created_by: userId,
    linear_issue_id: "OPS-139",
    linear_team_key: "OPS",
    agent_label_authorized: true,
    metadata: { linear_label: "ai-agent" },
    due_at: null,
    completed_at: ts,
    created_at: ts,
    updated_at: ts,
  });

  const run1Id = "run-demo-1";
  store.agentRuns.set(run1Id, {
    id: run1Id,
    org_id: orgId,
    task_id: task1Id,
    status: "waiting_approval",
    provider: "gemini",
    model: "gemini-2.0-flash",
    system_prompt: null,
    goal: "Conciliar facturas pendientes en Odoo y preparar actualización",
    plan: { steps: ["Consultar facturas abiertas", "Validar totales", "Solicitar aprobación HITL para escritura en Odoo"] },
    output: { summary: "Se detectaron 3 facturas listas para conciliar. Esperando aprobación humana antes de escribir en Odoo." },
    error: null,
    token_usage: { input_tokens: 1420, output_tokens: 380 },
    linear_issue_id: "OPS-142",
    started_at: ts,
    finished_at: null,
    created_at: ts,
    steps: [
      {
        id: "step-demo-1",
        seq: 1,
        kind: "thought",
        name: "Planificación inicial",
        input: { goal: "Conciliar facturas pendientes en Odoo" },
        output: { plan: "Verificar etiqueta ai-agent en Linear y consultar facturas abiertas." },
        status: "succeeded",
      },
      {
        id: "step-demo-2",
        seq: 2,
        kind: "tool_call",
        name: "odoo.update_record",
        input: { model: "account.move", count: 3, risk_level: "WRITE_CRITICAL" },
        output: { state: "paused_for_hitl" },
        status: "waiting_approval",
      },
    ],
  });

  const approval1Id = "appr-demo-1";
  store.approvals.set(approval1Id, {
    id: approval1Id,
    org_id: orgId,
    task_id: task1Id,
    agent_run_id: run1Id,
    requested_by: userId,
    title: "WRITE_CRITICAL: Actualizar 3 facturas en Odoo (OPS-142)",
    description: "El agente solicita autorización para aplicar asientos de conciliación en account.move.",
    payload: { tool: "odoo.update_record", risk_level: "WRITE_CRITICAL", records: 3 },
    status: "pending",
    decided_by: null,
    decision_note: null,
    requested_at: ts,
    decided_at: null,
    expires_at: null,
    created_at: ts,
  });

  const notif1Id = "notif-demo-1";
  store.notifications.set(notif1Id, {
    id: notif1Id,
    org_id: orgId,
    user_id: userId,
    channel: "in_app",
    category: "approval",
    title: "Aprobación HITL requerida en OPS-142",
    body: "Un agente IA pausó la escritura en Odoo a la espera de tu decisión.",
    data: { approval_id: approval1Id, agent_run_id: run1Id },
    source_task_id: task1Id,
    delivery_status: "delivered",
    sent_at: ts,
    read_at: null,
    created_at: ts,
  });

  const dev1Id = "dev-demo-1";
  const dev1Token = "ExponentPushToken[demo-iphone-ops-987654]";
  store.mobilePushDevices.set(dev1Id, {
    id: dev1Id,
    org_id: orgId,
    user_id: userId,
    platform: "expo",
    token: dev1Token,
    token_masked: maskPushToken(dev1Token),
    device_name: "iPhone Ops Principal",
    app_version: "1.4.0",
    is_active: true,
    last_seen_at: ts,
    created_at: ts,
    updated_at: ts,
  });

  const wfTemplate = WORKFLOW_TEMPLATES[0];
  const wf1Id = "wf-demo-1";
  store.workflows.set(wf1Id, {
    id: wf1Id,
    org_id: orgId,
    name: wfTemplate.name,
    description: wfTemplate.description,
    definition: structuredClone(wfTemplate.definition),
    trigger_type: wfTemplate.trigger_type,
    is_active: true,
    version: 1,
    created_by: userId,
    created_at: ts,
    updated_at: ts,
  });

  const int1Id = "int-demo-1";
  store.integrations.set(int1Id, {
    id: int1Id,
    org_id: orgId,
    provider: "linear",
    name: "Linear Operaciones",
    config: { team: "OPS", ai_label: "ai-agent" },
    status: "connected",
    last_error: null,
    last_checked_at: ts,
    created_at: ts,
    secret_masked: "****9f2a",
  });

  const sbx1Id = "sbx-demo-1";
  store.sandboxRuns.set(sbx1Id, {
    id: sbx1Id,
    org_id: orgId,
    requested_by: userId,
    task_id: task1Id,
    agent_run_id: run1Id,
    image: "python:3.12-slim",
    repo_url: "https://github.com/sistemautomata/demo-repo.git",
    ref: "main",
    commands: ["ruff check .", "pytest -q"],
    status: "succeeded",
    exit_code: 0,
    stdout: "All checks passed!\n14 passed in 0.82s",
    stderr: "",
    truncated: false,
    timeout_seconds: 120,
    duration_ms: 940,
    started_at: ts,
    finished_at: ts,
    created_at: ts,
    updated_at: ts,
  });

  const tplDemoId = "tpl-demo-erp-1";
  store.marketplaceTemplates.set(tplDemoId, {
    template_ref: tplDemoId,
    id: tplDemoId,
    org_id: orgId,
    key: null,
    slug: "conciliacion-odoo-hitl",
    source: "organization",
    readonly: false,
    name: "Conciliación Odoo + Aprobación HITL",
    description: "Flujo organizacional estándar para validar asientos contables en Odoo y notificar a #finanzas.",
    category: "erp",
    trigger_type: "manual",
    tags: ["odoo", "finanzas", "hitl"],
    version: "1.2.0",
    definition: {
      nodes: [
        { id: "trigger", type: "manual_trigger", label: "Inicio manual", config: {}, position: { x: 0, y: 0 } },
        { id: "odoo_sync", type: "odoo_action", label: "Leer facturas Odoo", config: { model: "account.move" }, position: { x: 240, y: 0 } },
        { id: "slack_notify", type: "slack_message", label: "Resumen #finanzas", config: { channel: "#finanzas", text: "Conciliación lista" }, position: { x: 480, y: 0 } },
      ],
      edges: [
        { source: "trigger", target: "odoo_sync" },
        { source: "odoo_sync", target: "slack_notify" },
      ],
    },
    required_integrations: ["odoo", "slack"],
    is_published: true,
    install_count: 4,
    created_by: userId,
    created_at: ts,
    updated_at: ts,
  });

  const nowMs = Date.now();
  const auditEntries: AuditLogEntry[] = [
    {
      id: "aud-demo-1",
      org_id: orgId,
      actor_user_id: userId,
      actor_type: "user",
      action: "task.created",
      resource_type: "task",
      resource_id: task1Id,
      ip_address: "127.0.0.1",
      data: { title: "Conciliar facturas Odoo", priority: "high" },
      detail: "Tarea OPS-142 creada y autorizada para agente IA",
      created_at: new Date(nowMs - 3600_000).toISOString(),
    },
    {
      id: "aud-demo-2",
      org_id: orgId,
      actor_user_id: null,
      actor_type: "agent",
      action: "approval.requested",
      resource_type: "approval",
      resource_id: approval1Id,
      ip_address: null,
      data: { tool: "odoo.update_record", risk_level: "WRITE_CRITICAL", records: 3 },
      detail: "Pausa HITL obligatoria antes de escritura en Odoo",
      created_at: new Date(nowMs - 2400_000).toISOString(),
    },
    {
      id: "aud-demo-3",
      org_id: orgId,
      actor_user_id: userId,
      actor_type: "user",
      action: "sandbox.executed",
      resource_type: "sandbox_run",
      resource_id: sbx1Id,
      ip_address: "127.0.0.1",
      data: { image: "python:3.12-slim", exit_code: 0 },
      detail: "Tests unitarios verificados en contenedor efímero",
      created_at: new Date(nowMs - 1200_000).toISOString(),
    },
    {
      id: "aud-demo-4",
      org_id: orgId,
      actor_user_id: userId,
      actor_type: "user",
      action: "marketplace.template_installed",
      resource_type: "workflow",
      resource_id: wf1Id,
      ip_address: "127.0.0.1",
      data: { template_slug: "conciliacion-odoo-hitl", version: "1.2.0" },
      detail: "Flujo instalado desde el catálogo interno",
      created_at: new Date(nowMs - 600_000).toISOString(),
    },
  ];
  for (const entry of auditEntries) {
    store.auditLogs.set(entry.id, entry);
  }

  const dlqItems: StoredWebhookDelivery[] = [
    {
      id: "dlq-demo-1",
      org_id: orgId,
      provider: "github",
      event_type: "pull_request.opened",
      endpoint_path: "/api/v1/webhooks/github/acme-ops",
      status: "dead_letter",
      attempts: 5,
      max_attempts: 5,
      next_retry_at: null,
      last_error: "Linear API timeout (504 Gateway Timeout) al vincular PR #48",
      processed_at: null,
      created_at: new Date(nowMs - 5400_000).toISOString(),
    },
    {
      id: "dlq-demo-2",
      org_id: orgId,
      provider: "slack",
      event_type: "block_actions",
      endpoint_path: "/api/v1/webhooks/slack/interactions/acme-ops",
      status: "retrying",
      attempts: 2,
      max_attempts: 5,
      next_retry_at: new Date(nowMs + 120_000).toISOString(),
      last_error: "Redis lock contention transitoria",
      processed_at: null,
      created_at: new Date(nowMs - 1800_000).toISOString(),
    },
    {
      id: "dlq-demo-3",
      org_id: orgId,
      provider: "stripe",
      event_type: "invoice.payment_succeeded",
      endpoint_path: "/api/v1/webhooks/stripe",
      status: "succeeded",
      attempts: 1,
      max_attempts: 5,
      next_retry_at: null,
      last_error: null,
      processed_at: new Date(nowMs - 900_000).toISOString(),
      created_at: new Date(nowMs - 950_000).toISOString(),
    },
  ];
  for (const item of dlqItems) {
    store.webhookDeliveries.set(item.id, item);
  }
}

export function createMockBackendStore(): MockBackendStore {
  const store: MockBackendStore = {
    users: new Map(),
    organizations: new Map(),
    memberships: new Map(),
    sessionsByAccess: new Map(),
    sessionsByRefresh: new Map(),
    tasks: new Map(),
    workflows: new Map(),
    workflowRuns: new Map(),
    agentRuns: new Map(),
    approvals: new Map(),
    notifications: new Map(),
    integrations: new Map(),
    sandboxRuns: new Map(),
    billingSubscriptions: new Map(),
    ssoConfigs: new Map(),
    marketplaceTemplates: new Map(),
    auditLogs: new Map(),
    webhookDeliveries: new Map(),
    pushSubscriptions: new Map(),
    notificationPreferences: new Map(),
    mobilePushDevices: new Map(),
    listeners: new Set(),
  };
  seedDemoData(store);
  return store;
}

const globalStoreRef = globalThis as typeof globalThis & {
  __sistemAutomataMockStore?: MockBackendStore;
};

export function getMockBackendStore(): MockBackendStore {
  if (!globalStoreRef.__sistemAutomataMockStore) {
    globalStoreRef.__sistemAutomataMockStore = createMockBackendStore();
  }
  return globalStoreRef.__sistemAutomataMockStore;
}

export function authenticateBearer(
  store: MockBackendStore,
  authHeader?: string,
): SessionRecord | null {
  if (!authHeader || !authHeader.startsWith("Bearer ")) return null;
  const token = authHeader.slice(7).trim();
  return store.sessionsByAccess.get(token) ?? null;
}

function userPublic(u: StoredUser): UserRead {
  return {
    id: u.id,
    email: u.email,
    full_name: u.full_name,
    is_active: u.is_active,
    created_at: u.created_at,
  };
}

function getUserOrganizations(store: MockBackendStore, userId: string): OrganizationRead[] {
  const orgIds = new Set<string>();
  for (const m of store.memberships.values()) {
    if (m.user_id === userId) orgIds.add(m.org_id);
  }
  const result: OrganizationRead[] = [];
  for (const orgId of orgIds) {
    const org = store.organizations.get(orgId);
    if (org) result.push(org);
  }
  return result;
}

function requireSession(
  store: MockBackendStore,
  headers: Record<string, string | undefined>,
): { session: SessionRecord } | { error: ApiDispatchResponse } {
  const auth = headers["authorization"] ?? headers["Authorization"];
  const session = authenticateBearer(store, auth);
  if (!session) {
    return { error: { status: 401, body: { detail: "No autenticado" } } };
  }
  return { session };
}

function asObj(val: unknown): Record<string, unknown> {
  if (typeof val === "object" && val !== null && !Array.isArray(val)) {
    return val as Record<string, unknown>;
  }
  return {};
}

const DEFAULT_MOCK_QUOTAS: QuotaLimits = {
  max_agent_runs_per_month: 500,
  max_llm_tokens_per_month: 2_000_000,
  max_sandbox_runs_per_month: 100,
  max_active_workflows: 50,
};

function resolveOrgQuotas(org: OrganizationRead | undefined): QuotaLimits {
  const raw = asObj(org?.settings?.quotas);
  const pick = (key: keyof QuotaLimits): number => {
    const val = raw[key];
    return typeof val === "number" && Number.isInteger(val) && val >= 0
      ? val
      : DEFAULT_MOCK_QUOTAS[key];
  };
  return {
    max_agent_runs_per_month: pick("max_agent_runs_per_month"),
    max_llm_tokens_per_month: pick("max_llm_tokens_per_month"),
    max_sandbox_runs_per_month: pick("max_sandbox_runs_per_month"),
    max_active_workflows: pick("max_active_workflows"),
  };
}

function recordMockAudit(
  store: MockBackendStore,
  params: {
    orgId: string;
    actorUserId?: string | null;
    actorType?: string;
    action: string;
    resourceType: string;
    resourceId?: string | null;
    ipAddress?: string | null;
    data?: Record<string, unknown>;
    detail?: string | null;
  },
): AuditLogEntry {
  const entry: AuditLogEntry = {
    id: makeId(),
    org_id: params.orgId,
    actor_user_id: params.actorUserId ?? null,
    actor_type: params.actorType ?? (params.actorUserId ? "user" : "system"),
    action: params.action,
    resource_type: params.resourceType,
    resource_id: params.resourceId ?? null,
    ip_address: params.ipAddress ?? "127.0.0.1",
    data: params.data ?? {},
    detail: params.detail ?? null,
    created_at: nowIso(),
  };
  store.auditLogs.set(entry.id, entry);
  return entry;
}

const CSV_FORMULA_PREFIXES = new Set(["=", "+", "-", "@", "\t", "\r", "\n"]);

function sanitizeCsvCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  const text =
    typeof value === "object" ? JSON.stringify(value) : String(value);
  if (!text) return "";
  const trimmedLeft = text.replace(/^\s+/, "");
  if (
    CSV_FORMULA_PREFIXES.has(text[0]) ||
    (trimmedLeft.length > 0 && CSV_FORMULA_PREFIXES.has(trimmedLeft[0]))
  ) {
    return `'${text}`;
  }
  return text;
}

function csvEscape(value: string): string {
  if (value.includes(",") || value.includes('"') || value.includes("\n") || value.includes("\r")) {
    return `"${value.replace(/"/g, '""')}"`;
  }
  return value;
}

const VALID_DIGEST_CHANNELS: DigestChannel[] = ["in_app", "email", "slack"];

function normalizeMockDigestConfig(org: OrganizationRead): DigestConfig {
  const settings = asObj(org.settings);
  const raw = asObj(settings.digest);
  const enabled = raw.enabled === true;
  const freqRaw = typeof raw.frequency === "string" ? raw.frequency.toLowerCase() : "daily";
  const frequency: DigestFrequency = freqRaw === "weekly" ? "weekly" : "daily";
  let channels: DigestChannel[];
  if (Array.isArray(raw.channels)) {
    const filtered = raw.channels
      .map((item) => String(item).trim().toLowerCase())
      .filter((item): item is DigestChannel =>
        VALID_DIGEST_CHANNELS.includes(item as DigestChannel),
      );
    channels = [...new Set(filtered)];
  } else {
    channels = [...VALID_DIGEST_CHANNELS];
  }
  const lastSent = typeof raw.last_sent_at === "string" && raw.last_sent_at ? raw.last_sent_at : null;
  return { enabled, frequency, channels, last_sent_at: lastSent };
}

function normalizeMockSentinelConfig(org: OrganizationRead): SentinelConfig {
  const settings = asObj(org.settings);
  const raw = asObj(settings.sentinel);
  const cooldownRaw = raw.cooldown_minutes;
  const cooldown =
    typeof cooldownRaw === "number" && Number.isInteger(cooldownRaw)
      ? Math.min(1440, Math.max(15, cooldownRaw))
      : 60;
  return {
    enabled: raw.enabled === true,
    monitor_dlq: raw.monitor_dlq !== false,
    monitor_blocked_tasks: raw.monitor_blocked_tasks !== false,
    monitor_failed_runs: raw.monitor_failed_runs !== false,
    monitor_github_ci: raw.monitor_github_ci === true,
    auto_launch_agent: raw.auto_launch_agent === true,
    cooldown_minutes: cooldown,
    last_run_at: typeof raw.last_run_at === "string" && raw.last_run_at ? raw.last_run_at : null,
    last_alert_at:
      typeof raw.last_alert_at === "string" && raw.last_alert_at ? raw.last_alert_at : null,
  };
}

function getCallerRole(store: MockBackendStore, orgId: string, userId: string): Role {
  const membership = [...store.memberships.values()].find(
    (m) => m.org_id === orgId && m.user_id === userId,
  );
  return (membership?.role ?? "VIEWER") as Role;
}

function buildOrgQuotas(store: MockBackendStore, orgId: string): OrgQuotas {
  const now = new Date();
  const periodStart = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1));
  const periodEnd = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
  const startIso = periodStart.toISOString();
  const endIso = periodEnd.toISOString();
  const period = `${periodStart.getUTCFullYear()}-${String(periodStart.getUTCMonth() + 1).padStart(2, "0")}`;

  const org = store.organizations.get(orgId);
  const quotas = resolveOrgQuotas(org);

  const monthAgentRuns = [...store.agentRuns.values()].filter(
    (r) => r.org_id === orgId && r.created_at >= startIso && r.created_at < endIso,
  );
  const llmTokens = monthAgentRuns.reduce((sum, run) => {
    const usage = run.token_usage ?? {};
    const input = typeof usage.input_tokens === "number" ? Math.max(0, usage.input_tokens) : 0;
    const output = typeof usage.output_tokens === "number" ? Math.max(0, usage.output_tokens) : 0;
    return sum + input + output;
  }, 0);
  const sandboxRuns = [...store.sandboxRuns.values()].filter(
    (r) => r.org_id === orgId && r.created_at >= startIso && r.created_at < endIso,
  ).length;
  const activeWorkflows = [...store.workflows.values()].filter(
    (w) => w.org_id === orgId && w.is_active,
  ).length;

  const usage = {
    agent_runs: monthAgentRuns.length,
    llm_tokens: llmTokens,
    sandbox_runs: sandboxRuns,
    workflows: activeWorkflows,
  };
  const pct = (used: number, limit: number) =>
    limit > 0 ? Math.round((used / limit) * 1000) / 10 : 0;

  return {
    org_id: orgId,
    period,
    period_start: startIso,
    period_end: endIso,
    quotas,
    usage,
    utilization: {
      agent_runs: pct(usage.agent_runs, quotas.max_agent_runs_per_month),
      llm_tokens: pct(usage.llm_tokens, quotas.max_llm_tokens_per_month),
      sandbox_runs: pct(usage.sandbox_runs, quotas.max_sandbox_runs_per_month),
      workflows: pct(usage.workflows, quotas.max_active_workflows),
    },
    unlimited_convention: "0 = unlimited",
  };
}

function checkMockQuota(
  store: MockBackendStore,
  orgId: string,
  resource: "agent_runs" | "llm_tokens" | "sandbox_runs" | "workflows",
): ApiDispatchResponse | null {
  const data = buildOrgQuotas(store, orgId);
  const limitMap = {
    agent_runs: data.quotas.max_agent_runs_per_month,
    llm_tokens: data.quotas.max_llm_tokens_per_month,
    sandbox_runs: data.quotas.max_sandbox_runs_per_month,
    workflows: data.quotas.max_active_workflows,
  };
  const limit = limitMap[resource];
  const used = data.usage[resource];
  if (limit > 0 && used >= limit) {
    return {
      status: 429,
      body: {
        detail: `Monthly quota exceeded for ${resource}: ${used}/${limit} (update org quotas to increase)`,
      },
    };
  }
  return null;
}

function summarizeRate(statuses: string[], failedSet: string[]): WindowSuccessRate {
  const total = statuses.length;
  const succeeded = statuses.filter((s) => s === "succeeded").length;
  const failed = statuses.filter((s) => failedSet.includes(s)).length;
  const completed = succeeded + failed;
  return {
    total,
    succeeded,
    failed,
    success_rate_pct: completed > 0 ? Math.round((succeeded / completed) * 1000) / 10 : 0,
  };
}

export function dispatchApiRequest(
  store: MockBackendStore,
  req: ApiDispatchRequest,
): ApiDispatchResponse {
  const method = req.method.toUpperCase();
  const seg = req.pathSegments;
  const body = asObj(req.body);
  const resource = seg[0] ?? "";

  // ---------------- PUBLIC SSO AUTHORIZE (FASE 3B) ----------------
  if (resource === "sso" && seg.length === 3 && seg[2] === "authorize" && method === "GET") {
    const slug = seg[1].trim().toLowerCase();
    const org = [...store.organizations.values()].find((o) => o.slug.toLowerCase() === slug);
    if (!org || !org.is_active) {
      return { status: 404, body: { detail: "Organization not found or inactive" } };
    }
    const cfg = store.ssoConfigs.get(org.id);
    if (!cfg || !cfg.enabled) {
      return { status: 404, body: { detail: "Enterprise SSO is not enabled for this organization" } };
    }
    if (cfg.protocol !== "oidc") {
      return { status: 400, body: { detail: "Only OIDC authorize flows are supported on this endpoint" } };
    }
    const state = `sso_${crypto.randomBytes(12).toString("hex")}`;
    const nonce = crypto.randomBytes(12).toString("hex");
    const qs = new URLSearchParams({
      client_id: cfg.client_id,
      redirect_uri: cfg.callback_url,
      response_type: "code",
      scope: "openid email profile",
      state,
      nonce,
    }).toString();
    return {
      status: 200,
      body: {
        org_slug: org.slug,
        provider_name: cfg.provider_name || "OIDC",
        authorize_url: `${cfg.issuer_url.replace(/\/+$/, "")}/authorize?${qs}`,
        state,
        expires_in: 600,
      },
    };
  }

  // ---------------- AUTH ----------------
  if (resource === "auth") {
    const action = seg[1] ?? "";

    if (method === "POST" && action === "register") {
      const email = String(body.email ?? "").trim().toLowerCase();
      const password = String(body.password ?? "");
      const fullName = String(body.full_name ?? "").trim() || email.split("@")[0] || "Usuario";
      const orgName = String(body.org_name ?? "").trim();

      if (!email || !password || !orgName) {
        return { status: 422, body: { detail: "Correo, contraseña y nombre de organización son obligatorios." } };
      }
      if (password.length < 8) {
        return { status: 422, body: { detail: "La contraseña debe tener al menos 8 caracteres." } };
      }
      for (const existing of store.users.values()) {
        if (existing.email.toLowerCase() === email) {
          return { status: 409, body: { detail: "Ya existe un usuario con ese correo electrónico." } };
        }
      }

      const ts = nowIso();
      const userId = makeId();
      const orgId = makeId();
      store.users.set(userId, {
        id: userId,
        email,
        password,
        full_name: fullName,
        is_active: true,
        created_at: ts,
      });
      store.organizations.set(orgId, {
        id: orgId,
        name: orgName,
        slug: `${slugify(orgName)}-${orgId.slice(0, 6)}`,
        plan: "free",
        is_active: true,
        settings: { linear_ai_label: "ai-agent" },
        created_at: ts,
      });
      const memId = makeId();
      store.memberships.set(memId, {
        id: memId,
        org_id: orgId,
        user_id: userId,
        role: "OWNER",
        is_default: true,
        user_email: email,
        user_full_name: fullName,
        created_at: ts,
      });
      // Welcome notification so the new organization has immediate activity
      const welcomeId = makeId();
      store.notifications.set(welcomeId, {
        id: welcomeId,
        org_id: orgId,
        user_id: userId,
        channel: "in_app",
        category: "system",
        title: `Bienvenido a ${orgName}`,
        body: "Tu espacio operativo está listo. Crea tareas, conecta servicios o diseña tu primer flujo.",
        data: {},
        source_task_id: null,
        delivery_status: "delivered",
        sent_at: ts,
        read_at: null,
        created_at: ts,
      });

      const tokens = createSession(store, userId, orgId);
      return { status: 201, body: tokens };
    }

    if (method === "POST" && action === "login") {
      const email = String(body.email ?? "").trim().toLowerCase();
      const password = String(body.password ?? "");
      let found: StoredUser | undefined;
      for (const u of store.users.values()) {
        if (u.email.toLowerCase() === email) {
          found = u;
          break;
        }
      }
      if (!found || found.password !== password) {
        return { status: 401, body: { detail: "Credenciales inválidas. Usa admin@sistemautomata.com / password123 o crea una organización." } };
      }
      const orgs = getUserOrganizations(store, found.id);
      if (orgs.length === 0) {
        return { status: 403, body: { detail: "El usuario no pertenece a ninguna organización." } };
      }
      const tokens = createSession(store, found.id, orgs[0].id);
      return { status: 200, body: tokens };
    }

    if (method === "POST" && action === "refresh") {
      const refToken = String(body.refresh_token ?? "");
      const oldSession = store.sessionsByRefresh.get(refToken);
      if (!oldSession) {
        return { status: 401, body: { detail: "Token de actualización inválido." } };
      }
      store.sessionsByAccess.delete(oldSession.accessToken);
      store.sessionsByRefresh.delete(oldSession.refreshToken);
      const tokens = createSession(store, oldSession.userId, oldSession.orgId);
      return { status: 200, body: tokens };
    }

    const authCheck = requireSession(store, req.headers);
    if ("error" in authCheck) return authCheck.error;
    const { session } = authCheck;
    const user = store.users.get(session.userId);
    if (!user) return { status: 401, body: { detail: "Usuario no encontrado." } };

    if (action === "me" && seg.length === 2) {
      if (method === "GET") return { status: 200, body: userPublic(user) };
      if (method === "PATCH") {
        const fullName = String(body.full_name ?? "").trim();
        if (!fullName) return { status: 422, body: { detail: "El nombre completo no puede estar vacío." } };
        user.full_name = fullName;
        for (const m of store.memberships.values()) {
          if (m.user_id === user.id) m.user_full_name = fullName;
        }
        return { status: 200, body: userPublic(user) };
      }
    }

    if (action === "me" && seg[2] === "orgs" && method === "GET") {
      return { status: 200, body: getUserOrganizations(store, user.id) };
    }

    if (action === "me" && seg[2] === "select-org" && method === "POST") {
      const orgId = req.query.get("org_id") ?? "";
      const orgs = getUserOrganizations(store, user.id);
      if (!orgs.some((o) => o.id === orgId)) {
        return { status: 403, body: { detail: "No perteneces a esa organización." } };
      }
      const tokens = createSession(store, user.id, orgId);
      return { status: 200, body: tokens };
    }

    return { status: 404, body: { detail: "Ruta de autenticación no encontrada." } };
  }

  // All remaining routes require an authenticated session
  const authCheck = requireSession(store, req.headers);
  if ("error" in authCheck) return authCheck.error;
  const { session } = authCheck;
  const orgId = session.orgId;

  // ---------------- ORGANIZATIONS ----------------
  if (resource === "orgs") {
    if (seg.length === 1 && method === "POST") {
      const name = String(body.name ?? "").trim();
      if (!name) return { status: 422, body: { detail: "El nombre de la organización es obligatorio." } };
      const ts = nowIso();
      const newOrgId = makeId();
      const org: OrganizationRead = {
        id: newOrgId,
        name,
        slug: String(body.slug ?? "").trim() || `${slugify(name)}-${newOrgId.slice(0, 6)}`,
        plan: String(body.plan ?? "free"),
        is_active: true,
        settings: {},
        created_at: ts,
      };
      store.organizations.set(newOrgId, org);
      const user = store.users.get(session.userId);
      const memId = makeId();
      store.memberships.set(memId, {
        id: memId,
        org_id: newOrgId,
        user_id: session.userId,
        role: "OWNER",
        is_default: false,
        user_email: user?.email ?? null,
        user_full_name: user?.full_name ?? null,
        created_at: ts,
      });
      return { status: 201, body: org };
    }

    if (seg[1] === "current") {
      const org = store.organizations.get(orgId);
      if (!org) return { status: 404, body: { detail: "Organización no encontrada." } };
      if (method === "GET") return { status: 200, body: org };
      if (method === "PATCH") {
        if (typeof body.name === "string" && body.name.trim()) org.name = body.name.trim();
        if (typeof body.plan === "string" && body.plan.trim()) org.plan = body.plan.trim();
        if (typeof body.is_active === "boolean") org.is_active = body.is_active;
        if (typeof body.settings === "object" && body.settings !== null && !Array.isArray(body.settings)) {
          org.settings = { ...org.settings, ...(body.settings as Record<string, unknown>) };
        }
        return { status: 200, body: org };
      }
    }

    if (seg[1] === "digest") {
      const role = getCallerRole(store, orgId, session.userId);
      if (role !== "OWNER" && role !== "ADMIN") {
        return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
      }
      const org = store.organizations.get(orgId);
      if (!org) return { status: 404, body: { detail: "Organización no encontrada." } };

      if (seg[2] === "config" && seg.length === 3) {
        if (method === "GET") {
          return { status: 200, body: normalizeMockDigestConfig(org) };
        }
        if (method === "PATCH") {
          if (typeof body.enabled !== "boolean") {
            return { status: 422, body: { detail: "enabled must be a boolean" } };
          }
          const freq = String(body.frequency ?? "daily").trim().toLowerCase();
          if (freq !== "daily" && freq !== "weekly") {
            return { status: 422, body: { detail: "frequency must be 'daily' or 'weekly'" } };
          }
          if (!Array.isArray(body.channels)) {
            return { status: 422, body: { detail: "channels must be an array" } };
          }
          const channels: DigestChannel[] = [];
          for (const rawCh of body.channels) {
            const norm = String(rawCh).trim().toLowerCase();
            if (!VALID_DIGEST_CHANNELS.includes(norm as DigestChannel)) {
              return { status: 422, body: { detail: `Unsupported digest channel: ${norm}` } };
            }
            if (!channels.includes(norm as DigestChannel)) {
              channels.push(norm as DigestChannel);
            }
          }
          if (body.enabled && channels.length === 0) {
            return {
              status: 422,
              body: { detail: "At least one notification channel is required when digest is enabled" },
            };
          }
          const currentDigest = asObj(asObj(org.settings).digest);
          const nextDigest: Record<string, unknown> = {
            ...currentDigest,
            enabled: body.enabled,
            frequency: freq,
            channels,
          };
          org.settings = { ...asObj(org.settings), digest: nextDigest };
          recordMockAudit(store, {
            orgId,
            actorUserId: session.userId,
            actorType: "user",
            action: "digest.config_updated",
            resourceType: "organization",
            resourceId: org.id,
            data: { enabled: body.enabled, frequency: freq, channels },
          });
          return { status: 200, body: normalizeMockDigestConfig(org) };
        }
      }

      if (seg[2] === "send" && seg.length === 3 && method === "POST") {
        const rawHours = req.query.get("window_hours");
        const hours = rawHours === null ? 24 : Number(rawHours);
        if (!Number.isInteger(hours) || hours < 1 || hours > 168) {
          return { status: 422, body: { detail: "window_hours must be between 1 and 168" } };
        }
        const queryChannels = req.query.getAll("channels");
        const cfg = normalizeMockDigestConfig(org);
        const selectedChannels =
          queryChannels.length > 0
            ? queryChannels
            : cfg.channels.length > 0
              ? cfg.channels
              : [...VALID_DIGEST_CHANNELS];

        const now = nowIso();
        const cutoffIso = new Date(Date.now() - hours * 3600_000).toISOString();
        const metrics = {
          tasks_created: [...store.tasks.values()].filter(
            (t) => t.org_id === orgId && t.created_at >= cutoffIso,
          ).length,
          tasks_completed: [...store.tasks.values()].filter(
            (t) => t.org_id === orgId && t.status === "done" && (t.completed_at ?? "") >= cutoffIso,
          ).length,
          tasks_blocked: [...store.tasks.values()].filter(
            (t) => t.org_id === orgId && t.status === "blocked" && t.updated_at >= cutoffIso,
          ).length,
          agent_runs_succeeded: [...store.agentRuns.values()].filter(
            (r) => r.org_id === orgId && r.status === "succeeded",
          ).length,
          agent_runs_failed: [...store.agentRuns.values()].filter(
            (r) => r.org_id === orgId && r.status === "failed",
          ).length,
          approvals_pending: [...store.approvals.values()].filter(
            (a) => a.org_id === orgId && a.status === "pending",
          ).length,
          webhook_dead_letters: [...store.webhookDeliveries.values()].filter(
            (d) => d.org_id === orgId && d.status === "dead_letter",
          ).length,
        };
        const summaryText =
          `Digest de ${org.name} — últimas ${hours} horas: ${metrics.tasks_created} tareas creadas, ` +
          `${metrics.tasks_completed} completadas y ${metrics.tasks_blocked} bloqueadas; ` +
          `${metrics.approvals_pending} aprobaciones pendientes; ` +
          `${metrics.webhook_dead_letters} webhooks en dead-letter.`;

        const recipients = [...store.memberships.values()]
          .filter((m) => m.org_id === orgId && (m.role === "OWNER" || m.role === "ADMIN"))
          .map((m) => m.user_id);

        if (selectedChannels.includes("in_app")) {
          for (const uid of recipients) {
            const nid = makeId();
            store.notifications.set(nid, {
              id: nid,
              org_id: orgId,
              user_id: uid,
              channel: "in_app",
              category: "digest",
              title: `Digest operativo — ${org.name}`,
              body: summaryText,
              data: { org_id: orgId, metrics, window_hours: hours },
              source_task_id: null,
              delivery_status: "delivered",
              sent_at: now,
              read_at: null,
              created_at: now,
            });
          }
        }

        const currentDigest = asObj(asObj(org.settings).digest);
        org.settings = {
          ...asObj(org.settings),
          digest: { ...currentDigest, last_sent_at: now },
        };
        recordMockAudit(store, {
          orgId,
          actorUserId: session.userId,
          actorType: "user",
          action: "digest.sent",
          resourceType: "organization",
          resourceId: org.id,
          data: { window_hours: hours, channels: selectedChannels, recipients: recipients.length, metrics },
        });
        return {
          status: 202,
          body: {
            digest: {
              org_id: orgId,
              org_name: org.name,
              window_hours: hours,
              window_start: cutoffIso,
              generated_at: now,
              metrics,
              summary: summaryText,
              llm: null,
            },
            recipients: recipients.length,
            dispatched: recipients.map((uid) => ({
              user_id: uid,
              channels: selectedChannels.map((ch) => ({ channel: ch, ok: true })),
            })),
          },
        };
      }
    }

    if (seg[1] === "sentinel") {
      const role = getCallerRole(store, orgId, session.userId);
      if (role !== "OWNER" && role !== "ADMIN") {
        return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
      }
      const org = store.organizations.get(orgId);
      if (!org) return { status: 404, body: { detail: "Organización no encontrada." } };

      if (seg[2] === "config" && seg.length === 3) {
        if (method === "GET") {
          return { status: 200, body: normalizeMockSentinelConfig(org) };
        }
        if (method === "PATCH") {
          const allowedKeys = new Set([
            "enabled",
            "monitor_dlq",
            "monitor_blocked_tasks",
            "monitor_failed_runs",
            "monitor_github_ci",
            "auto_launch_agent",
            "cooldown_minutes",
          ]);
          for (const key of Object.keys(body)) {
            if (!allowedKeys.has(key)) {
              return { status: 422, body: { detail: `Extra inputs are not permitted: ${key}` } };
            }
          }
          const current = normalizeMockSentinelConfig(org);
          const next = { ...current };
          for (const boolKey of [
            "enabled",
            "monitor_dlq",
            "monitor_blocked_tasks",
            "monitor_failed_runs",
            "monitor_github_ci",
            "auto_launch_agent",
          ] as const) {
            if (body[boolKey] !== undefined && body[boolKey] !== null) {
              if (typeof body[boolKey] !== "boolean") {
                return { status: 422, body: { detail: `${boolKey} must be a boolean` } };
              }
              next[boolKey] = body[boolKey] as boolean;
            }
          }
          if (body.cooldown_minutes !== undefined && body.cooldown_minutes !== null) {
            const rawCd = body.cooldown_minutes;
            if (typeof rawCd !== "number" || !Number.isInteger(rawCd) || rawCd < 15 || rawCd > 1440) {
              return {
                status: 422,
                body: { detail: "cooldown_minutes must be an integer between 15 and 1440" },
              };
            }
            next.cooldown_minutes = rawCd;
          }

          const prevSentinel = asObj(asObj(org.settings).sentinel);
          org.settings = {
            ...asObj(org.settings),
            sentinel: { ...prevSentinel, ...next },
          };
          recordMockAudit(store, {
            orgId,
            actorUserId: session.userId,
            actorType: "user",
            action: "sentinel.config_updated",
            resourceType: "organization",
            resourceId: org.id,
            data: {
              enabled: next.enabled,
              monitor_dlq: next.monitor_dlq,
              monitor_blocked_tasks: next.monitor_blocked_tasks,
              monitor_failed_runs: next.monitor_failed_runs,
              monitor_github_ci: next.monitor_github_ci,
              auto_launch_agent: next.auto_launch_agent,
              cooldown_minutes: next.cooldown_minutes,
            },
          });
          return { status: 200, body: normalizeMockSentinelConfig(org) };
        }
      }

      if (seg[2] === "run" && seg.length === 3 && method === "POST") {
        const cfg = normalizeMockSentinelConfig(org);
        const now = nowIso();
        const nowMs = Date.now();
        const findings: SentinelFindingItem[] = [];
        let dlqDeadLetters = 0;
        let failedAgentRuns = 0;
        let failedWorkflowRuns = 0;
        let blockedTasks = 0;
        let overdueTasks = 0;
        const candidateTasks: Task[] = [];

        if (cfg.monitor_dlq) {
          const dlqs = [...store.webhookDeliveries.values()].filter(
            (d) => d.org_id === orgId && d.status === "dead_letter",
          );
          dlqDeadLetters = dlqs.length;
          for (const d of dlqs) {
            findings.push({
              category: "dlq",
              resource_id: d.id,
              title: `Webhook ${d.provider}/${d.event_type} en dead-letter`,
              detail: d.last_error,
            });
          }
        }

        if (cfg.monitor_failed_runs) {
          const failedAgents = [...store.agentRuns.values()].filter(
            (r) => r.org_id === orgId && r.status === "failed",
          );
          failedAgentRuns = failedAgents.length;
          for (const r of failedAgents) {
            findings.push({
              category: "failed_run",
              resource_id: r.id,
              title: `Corrida de agente fallida (${r.provider}/${r.model})`,
              detail: r.error,
            });
          }
          const failedWfs = [...store.workflowRuns.values()].filter((wr) => {
            const wf = store.workflows.get(wr.workflow_id);
            return wf?.org_id === orgId && wr.status === "failed";
          });
          failedWorkflowRuns = failedWfs.length;
          for (const wr of failedWfs) {
            findings.push({
              category: "failed_run",
              resource_id: wr.id,
              title: "Ejecución de workflow fallida",
              detail: wr.error,
            });
          }
        }

        if (cfg.monitor_blocked_tasks) {
          for (const t of store.tasks.values()) {
            if (t.org_id !== orgId || t.status === "done" || t.status === "cancelled") continue;
            const isBlocked = t.status === "blocked";
            const dueMs = t.due_at ? Date.parse(t.due_at) : Number.NaN;
            const isOverdue = !Number.isNaN(dueMs) && dueMs < nowMs;
            if (!isBlocked && !isOverdue) continue;
            candidateTasks.push(t);
            if (isBlocked) blockedTasks += 1;
            else overdueTasks += 1;
            findings.push({
              category: "blocked_task",
              resource_id: t.id,
              title: `Tarea ${isBlocked ? "bloqueada" : "vencida"}: ${t.title}`,
              detail: `status=${t.status}, assignee_type=${t.assignee_type}, authorized=${t.agent_label_authorized}`,
            });
          }
        }

        const launchedTaskIds: string[] = [];
        if (cfg.auto_launch_agent) {
          const tasksToCheck =
            candidateTasks.length > 0
              ? candidateTasks
              : cfg.monitor_blocked_tasks
                ? []
                : [...store.tasks.values()].filter((t) => {
                    if (
                      t.org_id !== orgId ||
                      t.status === "done" ||
                      t.status === "cancelled" ||
                      t.assignee_type !== "agent" ||
                      t.agent_label_authorized !== true
                    ) {
                      return false;
                    }
                    const dueMs = t.due_at ? Date.parse(t.due_at) : Number.NaN;
                    return t.status === "blocked" || (!Number.isNaN(dueMs) && dueMs < nowMs);
                  });
          for (const t of tasksToCheck) {
            if (t.assignee_type !== "agent" || t.agent_label_authorized !== true) continue;
            if (t.status === "done" || t.status === "cancelled") continue;
            const hasActiveRun = [...store.agentRuns.values()].some(
              (r) =>
                r.org_id === orgId &&
                r.task_id === t.id &&
                (r.status === "queued" ||
                  r.status === "planning" ||
                  r.status === "executing" ||
                  r.status === "waiting_approval"),
            );
            if (hasActiveRun) continue;
            const runId = makeId();
            store.agentRuns.set(runId, {
              id: runId,
              org_id: orgId,
              task_id: t.id,
              status: "queued",
              provider: "gemini",
              model: "gemini-2.0-flash",
              system_prompt: null,
              goal: `Análisis proactivo Centinela sobre tarea autorizada '${t.title}'`,
              plan: { requested_by: session.userId },
              output: {},
              error: null,
              token_usage: {},
              linear_issue_id: t.linear_issue_id,
              started_at: now,
              finished_at: null,
              created_at: now,
              steps: [],
            });
            recordMockAudit(store, {
              orgId,
              actorUserId: session.userId,
              actorType: "system",
              action: "sentinel.agent_launched",
              resourceType: "agent_run",
              resourceId: runId,
              data: {
                task_id: t.id,
                linear_issue_id: t.linear_issue_id,
                agent_label_authorized: t.agent_label_authorized,
              },
            });
            launchedTaskIds.push(t.id);
          }
        }

        const totalFindings = findings.length;
        const lastAlertMs = cfg.last_alert_at ? Date.parse(cfg.last_alert_at) : Number.NaN;
        let alertTriggered = false;
        let deduplicatedCooldown = false;
        let recipientsCount = 0;

        if (totalFindings > 0) {
          if (
            Number.isFinite(lastAlertMs) &&
            nowMs - lastAlertMs < cfg.cooldown_minutes * 60_000
          ) {
            deduplicatedCooldown = true;
          } else {
            alertTriggered = true;
            const recipients = [...store.memberships.values()]
              .filter((m) => m.org_id === orgId && (m.role === "OWNER" || m.role === "ADMIN"))
              .map((m) => m.user_id);
            recipientsCount = recipients.length;
            for (const uid of recipients) {
              const pref = store.notificationPreferences.get(`${orgId}:${uid}`);
              if (pref && pref.channels_enabled.in_app === false) continue;
              const nid = makeId();
              store.notifications.set(nid, {
                id: nid,
                org_id: orgId,
                user_id: uid,
                channel: "in_app",
                category: "sentinel",
                title: `Alerta Centinela — ${org.name}`,
                body: `Centinela [${org.name}]: ${totalFindings} hallazgo(s) detectado(s).`,
                data: { org_id: orgId, finding_count: totalFindings },
                source_task_id: null,
                delivery_status: "delivered",
                sent_at: now,
                read_at: null,
                created_at: now,
              });
            }
            recordMockAudit(store, {
              orgId,
              actorUserId: session.userId,
              actorType: "user",
              action: "sentinel.alert_triggered",
              resourceType: "organization",
              resourceId: org.id,
              data: { finding_count: totalFindings, recipients: recipientsCount },
            });
          }
        }

        const prevSentinel = asObj(asObj(org.settings).sentinel);
        org.settings = {
          ...asObj(org.settings),
          sentinel: {
            ...prevSentinel,
            ...cfg,
            last_run_at: now,
            last_alert_at: alertTriggered ? now : cfg.last_alert_at,
          },
        };

        const summary: SentinelRunSummary = {
          org_id: orgId,
          checked_at: now,
          enabled: cfg.enabled,
          dlq_dead_letters: dlqDeadLetters,
          failed_agent_runs: failedAgentRuns,
          failed_workflow_runs: failedWorkflowRuns,
          blocked_tasks: blockedTasks,
          overdue_tasks: overdueTasks,
          github_ci_failures: 0,
          total_findings: totalFindings,
          agents_launched: launchedTaskIds.length,
          launched_task_ids: launchedTaskIds,
          alert_triggered: alertTriggered,
          deduplicated_cooldown: deduplicatedCooldown,
          recipients: recipientsCount,
          findings,
        };
        return { status: 200, body: summary };
      }
    }

    if (seg[1] === "members") {
      if (seg.length === 2 && method === "GET") {
        const list = [...store.memberships.values()].filter((m) => m.org_id === orgId);
        return { status: 200, body: list };
      }
      if (seg.length === 2 && method === "POST") {
        const email = String(body.email ?? "").trim().toLowerCase();
        if (!email) return { status: 422, body: { detail: "El correo electrónico es obligatorio." } };
        const role = normalizeRole(typeof body.role === "string" ? body.role : "MEMBER");
        let memberUser = [...store.users.values()].find((u) => u.email.toLowerCase() === email);
        const ts = nowIso();
        if (!memberUser) {
          memberUser = {
            id: makeId(),
            email,
            password: "password123",
            full_name: email.split("@")[0] || "Miembro",
            is_active: true,
            created_at: ts,
          };
          store.users.set(memberUser.id, memberUser);
        }
        const existing = [...store.memberships.values()].find(
          (m) => m.org_id === orgId && m.user_id === memberUser!.id,
        );
        if (existing) {
          return { status: 409, body: { detail: "El usuario ya es miembro de esta organización." } };
        }
        const mem: MembershipDetailed = {
          id: makeId(),
          org_id: orgId,
          user_id: memberUser.id,
          role,
          is_default: false,
          user_email: memberUser.email,
          user_full_name: memberUser.full_name,
          created_at: ts,
        };
        store.memberships.set(mem.id, mem);
        return { status: 201, body: mem };
      }
      if (seg.length === 3) {
        const mem = store.memberships.get(seg[2]);
        if (!mem || mem.org_id !== orgId) {
          return { status: 404, body: { detail: "Membresía no encontrada." } };
        }
        if (method === "PATCH") {
          mem.role = normalizeRole(typeof body.role === "string" ? body.role : mem.role);
          return { status: 200, body: mem };
        }
        if (method === "DELETE") {
          store.memberships.delete(mem.id);
          return { status: 204 };
        }
      }
    }

    return { status: 404, body: { detail: "Ruta de organización no encontrada." } };
  }

  // ---------------- TASKS ----------------
  if (resource === "tasks") {
    if (seg.length === 1 && method === "GET") {
      const statusFilter = req.query.get("status");
      const limit = Math.max(1, Number(req.query.get("limit") ?? "50") || 50);
      let items = [...store.tasks.values()]
        .filter((t) => t.org_id === orgId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (statusFilter) items = items.filter((t) => t.status === statusFilter);
      return { status: 200, body: { items: items.slice(0, limit), total: items.length } };
    }

    if (seg.length === 1 && method === "POST") {
      const title = String(body.title ?? "").trim();
      if (!title) return { status: 422, body: { detail: "El título es obligatorio." } };
      const ts = nowIso();
      const task: Task = {
        id: makeId(),
        org_id: orgId,
        title,
        description: typeof body.description === "string" && body.description.trim() ? body.description.trim() : null,
        status: (typeof body.status === "string" ? body.status : "todo") as TaskStatus,
        priority: (typeof body.priority === "string" ? body.priority : "medium") as TaskPriority,
        assignee_type: body.assignee_type === "agent" ? "agent" : "human",
        assignee_user_id: body.assignee_type === "agent" ? null : session.userId,
        created_by: session.userId,
        linear_issue_id: typeof body.linear_issue_id === "string" ? body.linear_issue_id : null,
        linear_team_key: typeof body.linear_team_key === "string" ? body.linear_team_key : null,
        agent_label_authorized: Boolean(body.agent_label_authorized ?? false),
        metadata: asObj(body.metadata),
        due_at: typeof body.due_at === "string" ? body.due_at : null,
        completed_at: null,
        created_at: ts,
        updated_at: ts,
      };
      store.tasks.set(task.id, task);
      emitRealtime(store, orgId, "task.created", { task_id: task.id });
      return { status: 201, body: task };
    }

    const taskId = seg[1];
    const task = store.tasks.get(taskId);
    if (!task || task.org_id !== orgId) {
      return { status: 404, body: { detail: "Tarea no encontrada." } };
    }

    if (seg.length === 2 && method === "GET") return { status: 200, body: task };
    if (seg.length === 2 && method === "PATCH") {
      if (typeof body.title === "string" && body.title.trim()) task.title = body.title.trim();
      if (typeof body.description === "string") task.description = body.description;
      if (typeof body.status === "string") {
        task.status = body.status as TaskStatus;
        task.completed_at = task.status === "done" ? nowIso() : null;
      }
      if (typeof body.priority === "string") task.priority = body.priority as TaskPriority;
      if (body.assignee_type === "human" || body.assignee_type === "agent") {
        task.assignee_type = body.assignee_type;
      }
      task.updated_at = nowIso();
      emitRealtime(store, orgId, "task.updated", { task_id: task.id, status: task.status });
      return { status: 200, body: task };
    }
    if (seg.length === 2 && method === "DELETE") {
      store.tasks.delete(task.id);
      emitRealtime(store, orgId, "task.deleted", { task_id: task.id });
      return { status: 204 };
    }
    if (seg[2] === "authorize-agent" && method === "POST") {
      const authorized = req.query.get("authorized") === "true";
      task.agent_label_authorized = authorized;
      task.updated_at = nowIso();
      emitRealtime(store, orgId, "task.updated", { task_id: task.id, agent_label_authorized: authorized });
      return { status: 200, body: task };
    }
    if (seg[2] === "notify" && method === "POST") {
      const channels = req.query.getAll("channels");
      const targetChannels = channels.length > 0 ? channels : ["in_app"];
      const ts = nowIso();
      if (targetChannels.includes("in_app")) {
        const nId = makeId();
        store.notifications.set(nId, {
          id: nId,
          org_id: orgId,
          user_id: session.userId,
          channel: "in_app",
          category: "task",
          title: `Recordatorio de tarea: ${task.title}`,
          body: task.description,
          data: { task_id: task.id },
          source_task_id: task.id,
          delivery_status: "delivered",
          sent_at: ts,
          read_at: null,
          created_at: ts,
        });
      }
      return {
        status: 200,
        body: {
          dispatched: targetChannels.map((ch) => ({
            channel: ch,
            ok: true,
            detail: ch === "in_app" ? "Entregado en bandeja" : "Simulado en entorno local",
          })),
        },
      };
    }

    return { status: 404, body: { detail: "Ruta de tarea no encontrada." } };
  }

  // ---------------- WORKFLOWS ----------------
  if (resource === "workflows") {
    if (seg[1] === "templates" && method === "GET") {
      const list: WorkflowTemplate[] = WORKFLOW_TEMPLATES.map(({ key, name, description, trigger_type }) => ({
        key,
        name,
        description,
        trigger_type,
      }));
      return { status: 200, body: list };
    }

    if (seg[1] === "from-template" && seg[2] && method === "POST") {
      const tpl = WORKFLOW_TEMPLATES.find((t) => t.key === seg[2]);
      if (!tpl) return { status: 404, body: { detail: "Plantilla no encontrada." } };
      const quotaErr = checkMockQuota(store, orgId, "workflows");
      if (quotaErr) return quotaErr;
      const ts = nowIso();
      const wf: Workflow = {
        id: makeId(),
        org_id: orgId,
        name: tpl.name,
        description: tpl.description,
        definition: structuredClone(tpl.definition),
        trigger_type: tpl.trigger_type,
        is_active: true,
        version: 1,
        created_by: session.userId,
        created_at: ts,
        updated_at: ts,
      };
      store.workflows.set(wf.id, wf);
      return { status: 201, body: wf };
    }

    if (seg[1] === "runs" && seg[2] && method === "GET") {
      const run = store.workflowRuns.get(seg[2]);
      if (!run) return { status: 404, body: { detail: "Ejecución de flujo no encontrada." } };
      const wf = store.workflows.get(run.workflow_id);
      if (!wf || wf.org_id !== orgId) return { status: 404, body: { detail: "Ejecución de flujo no encontrada." } };
      return { status: 200, body: run };
    }

    if (seg.length === 1 && method === "GET") {
      const items = [...store.workflows.values()]
        .filter((w) => w.org_id === orgId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      return { status: 200, body: items };
    }

    if (seg.length === 1 && method === "POST") {
      const quotaErr = checkMockQuota(store, orgId, "workflows");
      if (quotaErr) return quotaErr;
      const name = String(body.name ?? "").trim() || "Flujo nuevo";
      const def = asObj(body.definition);
      const nodes = Array.isArray(def.nodes) ? def.nodes : [];
      const edges = Array.isArray(def.edges) ? def.edges : [];
      const ts = nowIso();
      const wf: Workflow = {
        id: makeId(),
        org_id: orgId,
        name,
        description: typeof body.description === "string" ? body.description : null,
        definition: {
          nodes: nodes as WorkflowDefinition["nodes"],
          edges: edges as WorkflowDefinition["edges"],
        },
        trigger_type: (typeof body.trigger_type === "string" ? body.trigger_type : "manual") as Workflow["trigger_type"],
        is_active: true,
        version: 1,
        created_by: session.userId,
        created_at: ts,
        updated_at: ts,
      };
      store.workflows.set(wf.id, wf);
      return { status: 201, body: wf };
    }

    const wfId = seg[1];
    const wf = store.workflows.get(wfId);
    if (!wf || wf.org_id !== orgId) {
      return { status: 404, body: { detail: "Flujo no encontrado." } };
    }

    if (seg.length === 2 && method === "GET") return { status: 200, body: wf };
    if (seg.length === 2 && method === "PATCH") {
      if (body.is_active === true && !wf.is_active) {
        const quotaErr = checkMockQuota(store, orgId, "workflows");
        if (quotaErr) return quotaErr;
      }
      if (typeof body.name === "string" && body.name.trim()) wf.name = body.name.trim();
      if (typeof body.description === "string") wf.description = body.description;
      if (typeof body.is_active === "boolean") wf.is_active = body.is_active;
      if (typeof body.definition === "object" && body.definition !== null) {
        const d = asObj(body.definition);
        wf.definition = {
          nodes: Array.isArray(d.nodes) ? (d.nodes as WorkflowDefinition["nodes"]) : wf.definition.nodes,
          edges: Array.isArray(d.edges) ? (d.edges as WorkflowDefinition["edges"]) : wf.definition.edges,
        };
        wf.version += 1;
      }
      wf.updated_at = nowIso();
      return { status: 200, body: wf };
    }
    if (seg.length === 2 && method === "DELETE") {
      store.workflows.delete(wf.id);
      return { status: 204 };
    }

    if (seg[2] === "runs") {
      if (method === "GET") {
        const items = [...store.workflowRuns.values()]
          .filter((r) => r.workflow_id === wf.id)
          .sort((a, b) => b.created_at.localeCompare(a.created_at));
        return { status: 200, body: { items, total: items.length } };
      }
      if (method === "POST") {
        const ts = nowIso();
        const input = asObj(body.input);
        const steps: WorkflowRunStep[] = wf.definition.nodes.map((node, index) => ({
          id: makeId(),
          seq: index + 1,
          node_id: node.id,
          node_type: node.type,
          status: "succeeded",
          input: index === 0 ? input : { from_step: index },
          output: { node: node.label, executed: true },
          error: null,
          attempt: 1,
          started_at: ts,
          finished_at: ts,
        }));
        const run: WorkflowRun = {
          id: makeId(),
          workflow_id: wf.id,
          status: "succeeded",
          input,
          output: { nodes_executed: steps.length },
          error: null,
          started_at: ts,
          finished_at: ts,
          created_at: ts,
          steps,
        };
        store.workflowRuns.set(run.id, run);
        return { status: 201, body: run };
      }
    }

    return { status: 404, body: { detail: "Ruta de flujo no encontrada." } };
  }

  // ---------------- AGENTS ----------------
  if (resource === "agents") {
    if (seg[1] === "profiles" && method === "GET") {
      return { status: 200, body: LLM_PROFILES };
    }
    if (seg[1] === "tools" && method === "GET") {
      return { status: 200, body: TOOL_SPECS };
    }
    if (seg[1] === "notifications" && seg[2] === "recent" && method === "GET") {
      const limit = Math.max(1, Number(req.query.get("limit") ?? "10") || 10);
      const items = [...store.notifications.values()]
        .filter((n) => n.org_id === orgId)
        .slice(0, limit);
      return { status: 200, body: items };
    }

    if (seg[1] === "runs") {
      if (seg.length === 2 && method === "GET") {
        const limit = Math.max(1, Number(req.query.get("limit") ?? "50") || 50);
        const items = [...store.agentRuns.values()]
          .filter((r) => r.org_id === orgId)
          .sort((a, b) => b.created_at.localeCompare(a.created_at));
        return { status: 200, body: { items: items.slice(0, limit), total: items.length } };
      }

      if (seg.length === 2 && method === "POST") {
        const agentQuotaErr =
          checkMockQuota(store, orgId, "agent_runs") ?? checkMockQuota(store, orgId, "llm_tokens");
        if (agentQuotaErr) return agentQuotaErr;
        const taskId = String(body.task_id ?? "");
        const task = store.tasks.get(taskId);
        if (!task || task.org_id !== orgId) {
          return { status: 404, body: { detail: "Tarea no encontrada." } };
        }
        if (!task.agent_label_authorized) {
          return {
            status: 403,
            body: { detail: "La tarea no tiene autorización de agente IA (etiqueta ai-agent en Linear)." },
          };
        }

        const ts = nowIso();
        const provider = typeof body.provider === "string" && body.provider ? body.provider : "gemini";
        const model = typeof body.model === "string" && body.model ? body.model : "gemini-2.0-flash";
        const goal = typeof body.goal === "string" && body.goal.trim() ? body.goal.trim() : task.title;

        const run: AgentRun = {
          id: makeId(),
          org_id: orgId,
          task_id: task.id,
          status: "succeeded",
          provider,
          model,
          system_prompt: typeof body.system_prompt === "string" ? body.system_prompt : null,
          goal,
          plan: { steps: ["Validar autorización de etiqueta", "Analizar objetivo", "Generar resumen operativo"] },
          output: {
            summary: `Ejecución completada para "${goal}" usando ${provider}/${model}. Etiqueta IA verificada sin acciones críticas pendientes.`,
          },
          error: null,
          token_usage: { input_tokens: 640, output_tokens: 215 },
          linear_issue_id: task.linear_issue_id,
          started_at: ts,
          finished_at: ts,
          created_at: ts,
          steps: [
            {
              id: makeId(),
              seq: 1,
              kind: "thought",
              name: "Verificación de contrato Linear",
              input: { task_id: task.id, agent_label_authorized: true },
              output: { verified: true },
              status: "succeeded",
            },
            {
              id: makeId(),
              seq: 2,
              kind: "action",
              name: "Análisis y ejecución",
              input: { goal, provider, model },
              output: { progress: "100%" },
              status: "succeeded",
            },
            {
              id: makeId(),
              seq: 3,
              kind: "output",
              name: "Resultado final",
              input: {},
              output: { summary: `Tarea "${task.title}" procesada correctamente.` },
              status: "succeeded",
            },
          ],
        };
        store.agentRuns.set(run.id, run);
        emitRealtime(store, orgId, "agent.run.created", { run_id: run.id, status: run.status });
        return { status: 201, body: run };
      }

      const runId = seg[2];
      const run = store.agentRuns.get(runId);
      if (!run || run.org_id !== orgId) {
        return { status: 404, body: { detail: "Ejecución de agente no encontrada." } };
      }

      if (seg.length === 3 && method === "GET") return { status: 200, body: run };
      if (seg[3] === "cancel" && method === "POST") {
        run.status = "cancelled";
        run.finished_at = nowIso();
        emitRealtime(store, orgId, "agent.run.cancelled", { run_id: run.id });
        return { status: 200, body: run };
      }
    }

    return { status: 404, body: { detail: "Ruta de agentes no encontrada." } };
  }

  // ---------------- APPROVALS (HITL) ----------------
  if (resource === "approvals") {
    if (seg.length === 1 && method === "GET") {
      const statusFilter = req.query.get("status");
      const limit = Math.max(1, Number(req.query.get("limit") ?? "50") || 50);
      let items = [...store.approvals.values()]
        .filter((a) => a.org_id === orgId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (statusFilter) items = items.filter((a) => a.status === statusFilter);
      return { status: 200, body: { items: items.slice(0, limit), total: items.length } };
    }

    if (seg.length === 1 && method === "POST") {
      const title = String(body.title ?? "").trim();
      if (!title) return { status: 422, body: { detail: "El título es obligatorio." } };
      const ts = nowIso();
      const appr: Approval = {
        id: makeId(),
        org_id: orgId,
        task_id: typeof body.task_id === "string" ? body.task_id : null,
        agent_run_id: typeof body.agent_run_id === "string" ? body.agent_run_id : null,
        requested_by: session.userId,
        title,
        description: typeof body.description === "string" ? body.description : null,
        payload: asObj(body.payload),
        status: "pending",
        decided_by: null,
        decision_note: null,
        requested_at: ts,
        decided_at: null,
        expires_at: null,
        created_at: ts,
      };
      store.approvals.set(appr.id, appr);
      emitRealtime(store, orgId, "approval.created", { approval_id: appr.id });
      return { status: 201, body: appr };
    }

    const appr = store.approvals.get(seg[1]);
    if (!appr || appr.org_id !== orgId) {
      return { status: 404, body: { detail: "Aprobación no encontrada." } };
    }

    if (seg.length === 2 && method === "GET") return { status: 200, body: appr };
    if (seg[2] === "decide" && method === "POST") {
      const approve = Boolean(body.approve);
      const note = typeof body.note === "string" ? body.note : null;
      const ts = nowIso();
      appr.status = approve ? "approved" : "rejected";
      appr.decided_by = session.userId;
      appr.decision_note = note;
      appr.decided_at = ts;

      if (appr.agent_run_id) {
        const linkedRun = store.agentRuns.get(appr.agent_run_id);
        if (linkedRun && linkedRun.org_id === orgId) {
          linkedRun.status = approve ? "succeeded" : "cancelled";
          linkedRun.finished_at = ts;
          linkedRun.steps.push({
            id: makeId(),
            seq: linkedRun.steps.length + 1,
            kind: "output",
            name: approve ? "Aprobación HITL concedida" : "Aprobación HITL rechazada",
            input: { approval_id: appr.id },
            output: { approved: approve, note: note ?? "" },
            status: approve ? "succeeded" : "cancelled",
          });
          if (approve) {
            linkedRun.output = {
              summary: "Acción crítica aprobada por operador humano y completada con éxito.",
            };
          }
          emitRealtime(store, orgId, "agent.run.updated", { run_id: linkedRun.id, status: linkedRun.status });
        }
      }

      const notifId = makeId();
      store.notifications.set(notifId, {
        id: notifId,
        org_id: orgId,
        user_id: session.userId,
        channel: "in_app",
        category: "approval",
        title: approve ? `Aprobado: ${appr.title}` : `Rechazado: ${appr.title}`,
        body: note || (approve ? "El agente reanudó y finalizó la ejecución." : "La acción crítica fue cancelada."),
        data: { approval_id: appr.id },
        source_task_id: appr.task_id,
        delivery_status: "delivered",
        sent_at: ts,
        read_at: null,
        created_at: ts,
      });

      emitRealtime(store, orgId, "approval.decided", { approval_id: appr.id, status: appr.status });
      emitRealtime(store, orgId, "notification.created", { notification_id: notifId });
      return { status: 200, body: appr };
    }

    return { status: 404, body: { detail: "Ruta de aprobaciones no encontrada." } };
  }

  // ---------------- NOTIFICATIONS ----------------
  if (resource === "notifications") {
    if (seg.length === 1 && method === "GET") {
      const limit = Math.max(1, Number(req.query.get("limit") ?? "100") || 100);
      const all = [...store.notifications.values()]
        .filter((n) => n.org_id === orgId && n.user_id === session.userId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      const unread = all.filter((n) => !n.read_at).length;
      return { status: 200, body: { items: all.slice(0, limit), total: all.length, unread } };
    }

    if (seg[1] === "test" && method === "POST") {
      const channels = req.query.getAll("channels");
      const rawChannels = channels.length > 0 ? channels : ["in_app", "push"];
      const targetChannels = [...new Set(rawChannels)];
      const prefKey = `${orgId}:${session.userId}`;
      const pref =
        store.notificationPreferences.get(prefKey) ??
        defaultNotificationPreferences(orgId, session.userId);
      const quietActive = isMockQuietHoursActive(pref);
      const ts = nowIso();
      const dispatched: { channel: string; ok: boolean; detail: string | null }[] = [];

      for (const ch of targetChannels) {
        if (ch !== "in_app" && ch !== "push" && ch !== "email" && ch !== "slack") {
          dispatched.push({ channel: ch, ok: false, detail: "unknown_channel" });
          continue;
        }
        if (!pref.channels_enabled[ch]) {
          dispatched.push({ channel: ch, ok: false, detail: "channel_disabled" });
          continue;
        }
        if (ch === "in_app") {
          const nId = makeId();
          store.notifications.set(nId, {
            id: nId,
            org_id: orgId,
            user_id: session.userId,
            channel: "in_app",
            category: "test",
            title: "Notificación de prueba",
            body: "Verificación multicanal desde SistemAutomata.",
            data: { channels: targetChannels },
            source_task_id: null,
            delivery_status: "delivered",
            sent_at: ts,
            read_at: null,
            created_at: ts,
          });
          emitRealtime(store, orgId, "notification.created", { notification_id: nId });
          dispatched.push({
            channel: ch,
            ok: true,
            detail: quietActive ? "quiet_hours_active" : "Entregada en bandeja in-app",
          });
          continue;
        }
        if (quietActive) {
          dispatched.push({ channel: ch, ok: false, detail: "quiet_hours_active" });
          continue;
        }
        dispatched.push({ channel: ch, ok: true, detail: "Simulada en modo local" });
      }

      return {
        status: 200,
        body: { dispatched },
      };
    }

    if (seg[1] === "read" && method === "POST") {
      const ids = Array.isArray(body.ids) ? body.ids.map(String) : [];
      const ts = nowIso();
      let marked = 0;
      for (const n of store.notifications.values()) {
        if (n.org_id === orgId && n.user_id === session.userId && !n.read_at) {
          if (ids.length === 0 || ids.includes(n.id)) {
            n.read_at = ts;
            marked += 1;
          }
        }
      }
      return { status: 200, body: { marked } };
    }

    if (seg[1] === "push" && seg[2] === "subscribe" && method === "POST") {
      const id = makeId();
      store.pushSubscriptions.set(id, {
        id,
        userId: session.userId,
        endpoint: String(body.endpoint ?? ""),
      });
      return { status: 201, body: { id, ok: true } };
    }

    if (seg[1] === "preferences" && seg.length === 2) {
      const prefKey = `${orgId}:${session.userId}`;
      const existing = store.notificationPreferences.get(prefKey);
      if (method === "GET") {
        const pref = existing ?? defaultNotificationPreferences(orgId, session.userId);
        return {
          status: 200,
          body: {
            channels_enabled: { ...pref.channels_enabled },
            quiet_hours_enabled: pref.quiet_hours_enabled,
            quiet_start: pref.quiet_start,
            quiet_end: pref.quiet_end,
            timezone: pref.timezone,
            bypass_critical_hitl: pref.bypass_critical_hitl,
            updated_at: pref.updated_at,
          },
        };
      }
      if (method === "PUT") {
        const parsed = validateNotificationPreferenceBody(body);
        if (typeof parsed === "string") {
          return { status: 422, body: { detail: parsed } };
        }
        const updated: NotificationPreferences & { org_id: string; user_id: string } = {
          org_id: orgId,
          user_id: session.userId,
          channels_enabled: parsed.channels_enabled,
          quiet_hours_enabled: parsed.quiet_hours_enabled,
          quiet_start: parsed.quiet_start,
          quiet_end: parsed.quiet_end,
          timezone: parsed.timezone,
          bypass_critical_hitl: parsed.bypass_critical_hitl,
          updated_at: nowIso(),
        };
        store.notificationPreferences.set(prefKey, updated);
        return {
          status: 200,
          body: {
            channels_enabled: { ...updated.channels_enabled },
            quiet_hours_enabled: updated.quiet_hours_enabled,
            quiet_start: updated.quiet_start,
            quiet_end: updated.quiet_end,
            timezone: updated.timezone,
            bypass_critical_hitl: updated.bypass_critical_hitl,
            updated_at: updated.updated_at,
          },
        };
      }
    }

    if (seg[1] === "devices" && seg.length === 2 && method === "GET") {
      const items = [...store.mobilePushDevices.values()]
        .filter((d) => d.org_id === orgId && d.user_id === session.userId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at))
        .map(serializeMobileDevice);
      return { status: 200, body: items };
    }

    if (seg[1] === "devices" && seg.length === 2 && method === "POST") {
      const platform = body.platform;
      if (platform !== "expo" && platform !== "fcm" && platform !== "apns") {
        return { status: 422, body: { detail: "platform must be 'expo', 'fcm', or 'apns'" } };
      }
      if (typeof body.token !== "string") {
        return { status: 422, body: { detail: "token must be a string" } };
      }
      const token = body.token.trim();
      if (token.length < 8 || token.length > 512 || /\s/.test(token)) {
        return {
          status: 422,
          body: { detail: "Push token must be 8..512 non-whitespace characters" },
        };
      }
      const deviceName =
        typeof body.device_name === "string" && body.device_name.trim()
          ? body.device_name.trim().slice(0, 120)
          : null;
      const appVersion =
        typeof body.app_version === "string" && body.app_version.trim()
          ? body.app_version.trim().slice(0, 40)
          : null;
      const ts = nowIso();
      const existing = [...store.mobilePushDevices.values()].find(
        (d) => d.org_id === orgId && d.token === token,
      );
      if (existing) {
        existing.user_id = session.userId;
        existing.platform = platform;
        existing.device_name = deviceName;
        existing.app_version = appVersion;
        existing.is_active = true;
        existing.last_seen_at = ts;
        existing.updated_at = ts;
        return { status: 201, body: serializeMobileDevice(existing) };
      }
      const created: MobilePushDevice & { token: string } = {
        id: makeId(),
        org_id: orgId,
        user_id: session.userId,
        platform,
        token,
        token_masked: maskPushToken(token),
        device_name: deviceName,
        app_version: appVersion,
        is_active: true,
        last_seen_at: ts,
        created_at: ts,
        updated_at: ts,
      };
      store.mobilePushDevices.set(created.id, created);
      return { status: 201, body: serializeMobileDevice(created) };
    }

    if (seg[1] === "devices" && seg[2] && seg.length === 3 && method === "DELETE") {
      const dev = store.mobilePushDevices.get(seg[2]);
      if (!dev || dev.org_id !== orgId || dev.user_id !== session.userId) {
        return { status: 404, body: { detail: "Device not found" } };
      }
      store.mobilePushDevices.delete(dev.id);
      return { status: 204 };
    }

    if (seg.length === 2 && method === "DELETE") {
      const n = store.notifications.get(seg[1]);
      if (!n || n.org_id !== orgId) return { status: 404, body: { detail: "Notificación no encontrada." } };
      store.notifications.delete(n.id);
      return { status: 204 };
    }

    return { status: 404, body: { detail: "Ruta de notificaciones no encontrada." } };
  }

  // ---------------- INTEGRATIONS ----------------
  if (resource === "integrations") {
    if (seg.length === 1 && method === "GET") {
      const providerFilter = req.query.get("provider");
      let items = [...store.integrations.values()]
        .filter((i) => i.org_id === orgId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (providerFilter) items = items.filter((i) => i.provider === providerFilter);
      return { status: 200, body: items };
    }

    if (seg.length === 1 && method === "POST") {
      const provider = String(body.provider ?? "").trim() as Provider;
      const name = String(body.name ?? "").trim();
      if (!provider || !name) {
        return { status: 422, body: { detail: "Proveedor y nombre son obligatorios." } };
      }
      const ts = nowIso();
      const item: Integration = {
        id: makeId(),
        org_id: orgId,
        provider,
        name,
        config: asObj(body.config),
        status: "connected",
        last_error: null,
        last_checked_at: ts,
        created_at: ts,
        secret_masked: maskSecret(typeof body.secret === "string" ? body.secret : undefined),
      };
      store.integrations.set(item.id, item);
      return { status: 201, body: item };
    }

    const item = store.integrations.get(seg[1]);
    if (!item || item.org_id !== orgId) {
      return { status: 404, body: { detail: "Integración no encontrada." } };
    }

    if (seg[2] === "test" && method === "POST") {
      item.status = "connected";
      item.last_error = null;
      item.last_checked_at = nowIso();
      return { status: 200, body: { ok: true, detail: "Conexión validada (entorno local)", latency_ms: 18 } };
    }

    if (seg.length === 2 && method === "DELETE") {
      store.integrations.delete(item.id);
      return { status: 204 };
    }

    return { status: 404, body: { detail: "Ruta de integraciones no encontrada." } };
  }

  // ---------------- OAUTH ----------------
  if (resource === "oauth") {
    if (seg[1] === "providers" && method === "GET") {
      return { status: 200, body: OAUTH_PROVIDERS };
    }
    if (seg[2] === "authorize" && method === "GET") {
      const provider = seg[1] as Provider;
      const match = OAUTH_PROVIDERS.find((p) => p.provider === provider);
      if (!match) return { status: 404, body: { detail: "Proveedor OAuth no soportado." } };
      return {
        status: 400,
        body: { detail: `OAuth2 para ${provider} requiere credenciales de servidor en .env.` },
      };
    }
    if (seg[3] === "refresh" && method === "POST") {
      const item = store.integrations.get(seg[2]);
      if (!item || item.org_id !== orgId) {
        return { status: 404, body: { detail: "Integración no encontrada." } };
      }
      return {
        status: 200,
        body: {
          id: item.id,
          provider: item.provider,
          name: item.name,
          status: item.status,
          oauth_account: {},
          token_expires_at: new Date(Date.now() + 3600_000).toISOString(),
        },
      };
    }

    return { status: 404, body: { detail: "Ruta OAuth no encontrada." } };
  }

  // ---------------- SANDBOX (FASE 2C) ----------------
  if (resource === "sandbox") {
    const membership = [...store.memberships.values()].find(
      (m) => m.org_id === orgId && m.user_id === session.userId,
    );
    const role = membership?.role ?? "VIEWER";
    if (role !== "OWNER" && role !== "ADMIN") {
      return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
    }

    if (seg[1] === "runs" && seg.length === 2 && method === "GET") {
      const statusFilter = req.query.get("status");
      const offset = Math.max(0, Number(req.query.get("offset") ?? "0") || 0);
      const limit = Math.max(1, Number(req.query.get("limit") ?? "50") || 50);
      let items = [...store.sandboxRuns.values()]
        .filter((r) => r.org_id === orgId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (statusFilter) {
        items = items.filter((r) => r.status === statusFilter);
      }
      return {
        status: 200,
        body: { items: items.slice(offset, offset + limit), total: items.length, offset, limit },
      };
    }

    if (seg[1] === "exec" && seg.length === 2 && method === "POST") {
      const sandboxQuotaErr = checkMockQuota(store, orgId, "sandbox_runs");
      if (sandboxQuotaErr) return sandboxQuotaErr;
      const commands = Array.isArray(body.commands)
        ? body.commands.map((c) => String(c).trim()).filter(Boolean)
        : [];
      if (commands.length === 0) {
        return { status: 400, body: { detail: "commands must be a non-empty list" } };
      }
      const repoUrl = typeof body.repo_url === "string" && body.repo_url.trim() ? body.repo_url.trim() : null;
      if (repoUrl) {
        if (repoUrl.startsWith("-") || !repoUrl.startsWith("https://")) {
          return { status: 400, body: { detail: "Only https:// repository URLs are allowed" } };
        }
        const host = repoUrl.slice(8).split("/")[0]?.split(":")[0]?.toLowerCase() ?? "";
        if (!host || host === "localhost" || host === "127.0.0.1" || host === "169.254.169.254") {
          return { status: 400, body: { detail: "Repository host is blocked (SSRF protection)" } };
        }
      }
      const ref = typeof body.ref === "string" && body.ref.trim() ? body.ref.trim() : null;
      if (ref && (ref.startsWith("-") || ref.includes(".."))) {
        return { status: 400, body: { detail: "ref contains invalid characters" } };
      }

      const ts = nowIso();
      const timeoutSeconds = Math.min(Math.max(Number(body.timeout_seconds ?? 120) || 120, 1), 600);
      const isFailure = commands.some((c) => c.includes("exit 1") || c.includes("false"));
      const statusValue: SandboxStatus = isFailure ? "failed" : "succeeded";
      const run: SandboxRun = {
        id: makeId(),
        org_id: orgId,
        requested_by: session.userId,
        task_id: typeof body.task_id === "string" ? body.task_id : null,
        agent_run_id: typeof body.agent_run_id === "string" ? body.agent_run_id : null,
        image: "python:3.12-slim",
        repo_url: repoUrl,
        ref,
        commands,
        status: statusValue,
        exit_code: isFailure ? 1 : 0,
        stdout: isFailure
          ? ""
          : commands.map((cmd) => `$ ${cmd}\nOK`).join("\n"),
        stderr: isFailure ? "Command exited with non-zero status 1" : "",
        truncated: false,
        timeout_seconds: timeoutSeconds,
        duration_ms: 145,
        started_at: ts,
        finished_at: ts,
        created_at: ts,
        updated_at: ts,
      };
      store.sandboxRuns.set(run.id, run);
      return { status: 200, body: run };
    }

    if (seg[1] === "runs" && seg[2]) {
      const run = store.sandboxRuns.get(seg[2]);
      if (!run || run.org_id !== orgId) {
        return { status: 404, body: { detail: "Sandbox run not found" } };
      }
      if (method === "GET") return { status: 200, body: run };
      if (method === "DELETE") {
        store.sandboxRuns.delete(run.id);
        return { status: 204 };
      }
    }

    return { status: 404, body: { detail: "Ruta de sandbox no encontrada." } };
  }

  // ---------------- OBSERVABILITY & QUOTAS (FASE 3A) ----------------
  if (resource === "observability") {
    const membership = [...store.memberships.values()].find(
      (m) => m.org_id === orgId && m.user_id === session.userId,
    );
    const role = membership?.role ?? "VIEWER";
    if (role !== "OWNER" && role !== "ADMIN") {
      return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
    }

    if (seg[1] === "quotas" && seg.length === 2) {
      if (method === "GET") {
        return { status: 200, body: buildOrgQuotas(store, orgId) };
      }
      if (method === "PATCH") {
        const org = store.organizations.get(orgId);
        if (!org) return { status: 404, body: { detail: "Organization not found" } };
        const allowedKeys: (keyof QuotaLimits)[] = [
          "max_agent_runs_per_month",
          "max_llm_tokens_per_month",
          "max_sandbox_runs_per_month",
          "max_active_workflows",
        ];
        const current = resolveOrgQuotas(org);
        const next: QuotaLimits = { ...current };
        let updatedCount = 0;
        for (const [key, val] of Object.entries(body)) {
          if (!allowedKeys.includes(key as keyof QuotaLimits)) {
            return { status: 422, body: { detail: `Unsupported quota key: ${key}` } };
          }
          if (typeof val !== "number" || !Number.isInteger(val) || val < 0) {
            return {
              status: 400,
              body: { detail: `Quota '${key}' must be an integer >= 0 (0 = unlimited)` },
            };
          }
          next[key as keyof QuotaLimits] = val;
          updatedCount += 1;
        }
        if (updatedCount === 0) {
          return { status: 400, body: { detail: "Provide at least one quota field to update" } };
        }
        org.settings = { ...(org.settings ?? {}), quotas: next };
        return { status: 200, body: buildOrgQuotas(store, orgId) };
      }
    }

    if (seg[1] === "summary" && seg.length === 2 && method === "GET") {
      const cutoffIso = new Date(Date.now() - 7 * 86_400_000).toISOString();
      const agentStatuses = [...store.agentRuns.values()]
        .filter((r) => r.org_id === orgId && r.created_at >= cutoffIso)
        .map((r) => r.status);
      const orgWorkflowIds = new Set(
        [...store.workflows.values()].filter((w) => w.org_id === orgId).map((w) => w.id),
      );
      const workflowStatuses = [...store.workflowRuns.values()]
        .filter((r) => orgWorkflowIds.has(r.workflow_id) && r.created_at >= cutoffIso)
        .map((r) => r.status);
      const sandboxStatuses = [...store.sandboxRuns.values()]
        .filter((r) => r.org_id === orgId && r.created_at >= cutoffIso)
        .map((r) => r.status);
      const approvalsPending = [...store.approvals.values()].filter(
        (a) => a.org_id === orgId && a.status === "pending",
      ).length;

      const dlqDeadLetters = [...store.webhookDeliveries.values()].filter(
        (d) => d.org_id === orgId && d.status === "dead_letter",
      ).length;

      const summary: ObservabilitySummary = {
        org_id: orgId,
        window_days: 7,
        quotas: buildOrgQuotas(store, orgId),
        agent_runs_7d: summarizeRate(agentStatuses, ["failed"]),
        workflow_runs_7d: summarizeRate(workflowStatuses, ["failed"]),
        sandbox_runs_7d: summarizeRate(sandboxStatuses, ["failed", "timed_out"]),
        webhook_dlq_dead_letters: dlqDeadLetters,
        approvals_pending: approvalsPending,
        http_metrics: {
          total_requests: 128,
          errors_5xx: 0,
          p50_ms: 14.2,
          p95_ms: 42.8,
          avg_ms: 19.6,
        },
        telemetry: {
          otel_enabled: false,
          otel_active: false,
          otel_service_name: "sistemautomata-api",
          metrics_enabled: true,
        },
      };
      return { status: 200, body: summary };
    }

    return { status: 404, body: { detail: "Ruta de observabilidad no encontrada." } };
  }

  // ---------------- BILLING & STRIPE (FASE 3B) ----------------
  if (resource === "billing") {
    const membership = [...store.memberships.values()].find(
      (m) => m.org_id === orgId && m.user_id === session.userId,
    );
    const role = membership?.role ?? "VIEWER";
    if (role !== "OWNER" && role !== "ADMIN") {
      return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
    }
    const org = store.organizations.get(orgId);
    if (!org) return { status: 404, body: { detail: "Organization not found" } };

    const sub = store.billingSubscriptions.get(orgId) ?? {
      plan: (["free", "pro", "enterprise"].includes(org.plan) ? org.plan : "free") as BillingPlanId,
      status: "active" as SubscriptionStatus,
      stripe_customer_id: null,
      stripe_subscription_id: null,
      current_period_end: null,
      cancel_at_period_end: false,
    };

    if (seg[1] === "summary" && seg.length === 2 && method === "GET") {
      const quotasData = buildOrgQuotas(store, orgId);
      const catalog: PlanCatalogItem[] = [
        {
          id: "free",
          name: "Free",
          tagline: "Operación base para equipos evaluando agentes autónomos",
          monthly_price_usd: 0,
          quotas: {
            max_agent_runs_per_month: 500,
            max_llm_tokens_per_month: 2_000_000,
            max_sandbox_runs_per_month: 100,
            max_active_workflows: 50,
          },
          features: [
            "500 ejecuciones de agentes / mes",
            "2M tokens LLM / mes",
            "100 ejecuciones de sandbox Docker / mes",
            "Hasta 50 workflows activos",
          ],
          is_current: sub.plan === "free",
          checkout_available: false,
        },
        {
          id: "pro",
          name: "Pro",
          tagline: "Escala operativa para equipos de producto y operaciones",
          monthly_price_usd: 79,
          quotas: {
            max_agent_runs_per_month: 5_000,
            max_llm_tokens_per_month: 20_000_000,
            max_sandbox_runs_per_month: 1_000,
            max_active_workflows: 250,
          },
          features: [
            "5,000 ejecuciones de agentes / mes",
            "20M tokens LLM / mes",
            "1,000 ejecuciones de sandbox Docker / mes",
            "Hasta 250 workflows activos",
            "Soporte prioritario y portal Stripe",
          ],
          is_current: sub.plan === "pro",
          checkout_available: false,
        },
        {
          id: "enterprise",
          name: "Enterprise",
          tagline: "Capacidad ilimitada, SSO/OIDC corporativo y gobierno estricto",
          monthly_price_usd: 299,
          quotas: {
            max_agent_runs_per_month: 0,
            max_llm_tokens_per_month: 0,
            max_sandbox_runs_per_month: 0,
            max_active_workflows: 0,
          },
          features: [
            "Ejecuciones, tokens y sandboxes ilimitados (0 = sin límite)",
            "Workflows activos ilimitados",
            "Enterprise SSO (OIDC / SAML) por organización",
            "Aislamiento RLS + auditoría forense completa",
          ],
          is_current: sub.plan === "enterprise",
          checkout_available: false,
        },
      ];

      const summary: BillingSummary = {
        org_id: orgId,
        plan: sub.plan,
        status: sub.status,
        stripe_customer_id: sub.stripe_customer_id,
        stripe_subscription_id: sub.stripe_subscription_id,
        current_period_end: sub.current_period_end,
        cancel_at_period_end: sub.cancel_at_period_end,
        stripe_configured: false,
        portal_available: false,
        configured_prices: { pro: false, enterprise: false },
        period: quotasData.period,
        quotas: quotasData.quotas,
        usage: quotasData.usage,
        utilization: quotasData.utilization,
        plans: catalog,
      };
      return { status: 200, body: summary };
    }

    if (seg[1] === "checkout" && seg.length === 2 && method === "POST") {
      return {
        status: 503,
        body: {
          detail:
            "Stripe billing is not configured on this server (missing STRIPE_SECRET_KEY or plan price ID)",
        },
      };
    }

    if (seg[1] === "portal" && seg.length === 2 && method === "POST") {
      return {
        status: 503,
        body: {
          detail: "Stripe billing is not configured on this server (missing STRIPE_SECRET_KEY)",
        },
      };
    }

    return { status: 404, body: { detail: "Ruta de facturación no encontrada." } };
  }

  // ---------------- ENTERPRISE SSO CONFIG (FASE 3B) ----------------
  if (resource === "sso" && seg[1] === "config" && seg.length === 2) {
    const membership = [...store.memberships.values()].find(
      (m) => m.org_id === orgId && m.user_id === session.userId,
    );
    const role = membership?.role ?? "VIEWER";
    if (role !== "OWNER" && role !== "ADMIN") {
      return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
    }
    const org = store.organizations.get(orgId);
    if (!org) return { status: 404, body: { detail: "Organization not found" } };

    const defaultConfig: SSOConfig = store.ssoConfigs.get(orgId) ?? {
      org_id: orgId,
      org_slug: org.slug,
      enabled: false,
      protocol: "oidc",
      provider_name: "",
      issuer_url: "",
      client_id: "",
      has_client_secret: false,
      secret_masked: "",
      allowed_domains: [],
      default_role: "MEMBER",
      auto_provision: false,
      callback_url: `http://localhost:8000/api/v1/sso/${org.slug}/callback`,
      updated_at: null,
    };

    if (method === "GET") {
      return { status: 200, body: defaultConfig };
    }

    if (method === "PUT") {
      const enabled = Boolean(body.enabled);
      const protocol = String(body.protocol ?? "oidc").trim().toLowerCase() as SSOProtocol;
      if (protocol !== "oidc" && protocol !== "saml") {
        return { status: 400, body: { detail: `Unsupported SSO protocol: ${protocol}` } };
      }
      const defaultRole = String(body.default_role ?? "MEMBER").trim().toUpperCase();
      if (defaultRole !== "VIEWER" && defaultRole !== "MEMBER") {
        return {
          status: 400,
          body: {
            detail: "default_role must be VIEWER or MEMBER (ADMIN and OWNER are forbidden for SSO)",
          },
        };
      }
      const issuerUrl = String(body.issuer_url ?? "").trim();
      if (issuerUrl) {
        if (!issuerUrl.startsWith("https://")) {
          return { status: 400, body: { detail: "issuer_url must use https://" } };
        }
        const host = issuerUrl.slice(8).split("/")[0]?.split(":")[0]?.toLowerCase() ?? "";
        if (
          !host ||
          !host.includes(".") ||
          host === "localhost" ||
          host === "127.0.0.1" ||
          host === "169.254.169.254" ||
          host.startsWith("10.") ||
          host.startsWith("192.168.")
        ) {
          return { status: 400, body: { detail: "issuer_url hostname is not permitted (SSRF protection)" } };
        }
      } else if (enabled) {
        return { status: 400, body: { detail: "issuer_url is required when SSO is enabled" } };
      }

      const clientId = String(body.client_id ?? "").trim();
      if (enabled && !clientId) {
        return { status: 400, body: { detail: "client_id is required when SSO is enabled" } };
      }

      const rawSecret = typeof body.client_secret === "string" ? body.client_secret.trim() : "";
      const clearSecret = Boolean(body.clear_client_secret);
      const hasSecret = clearSecret ? false : rawSecret ? true : defaultConfig.has_client_secret;
      const secretMasked = clearSecret
        ? ""
        : rawSecret
          ? `••••${rawSecret.slice(-4)}`
          : defaultConfig.secret_masked;

      const domains = Array.isArray(body.allowed_domains)
        ? body.allowed_domains
            .map((d) => String(d).trim().toLowerCase().replace(/^@/, ""))
            .filter(Boolean)
        : [];

      const updated: SSOConfig = {
        ...defaultConfig,
        enabled,
        protocol,
        provider_name: String(body.provider_name ?? "").trim(),
        issuer_url: issuerUrl.replace(/\/+$/, ""),
        client_id: clientId,
        has_client_secret: hasSecret,
        secret_masked: secretMasked,
        allowed_domains: domains,
        default_role: defaultRole as SSODefaultRole,
        auto_provision: Boolean(body.auto_provision),
        updated_at: nowIso(),
      };
      store.ssoConfigs.set(orgId, updated);
      return { status: 200, body: updated };
    }
  }

  // ---------------- WORKFLOW MARKETPLACE (FASE 3C) ----------------
  if (resource === "marketplace") {
    const membership = [...store.memberships.values()].find(
      (m) => m.org_id === orgId && m.user_id === session.userId,
    );
    const role = membership?.role ?? "VIEWER";
    const isAdmin = role === "OWNER" || role === "ADMIN";
    const isMemberOrHigher = role !== "VIEWER";

    const findOrgTemplate = (ref: string): MarketplaceTemplate | undefined =>
      [...store.marketplaceTemplates.values()].find(
        (t) => t.org_id === orgId && (t.id === ref || t.slug === ref),
      );

    // GET /marketplace/templates
    if (seg[1] === "templates" && seg.length === 2 && method === "GET") {
      const includeUnpublished = req.query.get("include_unpublished") === "true";
      if (includeUnpublished && !isAdmin) {
        return { status: 403, body: { detail: "Only ADMIN or OWNER may inspect unpublished templates" } };
      }
      const category = (req.query.get("category") ?? "").trim().toLowerCase();
      const search = (req.query.get("search") ?? "").trim().toLowerCase();
      const source = (req.query.get("source") ?? "all").trim().toLowerCase();

      const items: MarketplaceTemplate[] = [];
      if (source === "all" || source === "organization") {
        for (const tpl of store.marketplaceTemplates.values()) {
          if (tpl.org_id !== orgId) continue;
          if (!tpl.is_published && !includeUnpublished) continue;
          items.push(structuredClone(tpl));
        }
      }
      if (source === "all" || source === "system") {
        for (const sys of WORKFLOW_TEMPLATES) {
          items.push(serializeSystemMarketplaceTemplate(sys));
        }
      }
      const filtered = items.filter((item) => {
        if (category && item.category !== category) return false;
        if (search) {
          const hay = `${item.name} ${item.description} ${item.slug} ${item.tags.join(" ")}`.toLowerCase();
          if (!hay.includes(search)) return false;
        }
        return true;
      });
      return { status: 200, body: filtered };
    }

    // POST /marketplace/templates
    if (seg[1] === "templates" && seg.length === 2 && method === "POST") {
      if (!isAdmin) return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
      const slug = String(body.slug ?? "").trim();
      if (!MARKETPLACE_SLUG_RE.test(slug)) {
        return { status: 422, body: { detail: "Slug must be 2-80 lowercase alphanumeric/hyphen chars" } };
      }
      if (WORKFLOW_TEMPLATES.some((t) => t.key === slug) || findOrgTemplate(slug)) {
        return { status: 409, body: { detail: `Template slug '${slug}' already exists` } };
      }
      const name = String(body.name ?? "").trim();
      if (!name) return { status: 422, body: { detail: "Template name is required" } };
      const category = String(body.category ?? "custom").trim().toLowerCase() as MarketplaceCategory;
      if (!MARKETPLACE_CATEGORIES.has(category)) {
        return { status: 422, body: { detail: `Unsupported category: ${category}` } };
      }
      const defErr = validateMarketplaceDefinition(body.definition);
      if (defErr) return { status: 422, body: { detail: defErr } };
      const ts = nowIso();
      const id = makeId();
      const tpl: MarketplaceTemplate = {
        template_ref: id,
        id,
        org_id: orgId,
        key: null,
        slug,
        source: "organization",
        readonly: false,
        name,
        description: String(body.description ?? "").trim(),
        category,
        trigger_type: (typeof body.trigger_type === "string" ? body.trigger_type : "manual") as Workflow["trigger_type"],
        tags: Array.isArray(body.tags) ? body.tags.map((t) => String(t).trim().toLowerCase()).filter(Boolean) : [],
        version: String(body.version ?? "1.0.0").trim() || "1.0.0",
        definition: structuredClone(body.definition) as WorkflowDefinition,
        required_integrations: Array.isArray(body.required_integrations)
          ? body.required_integrations.map((r) => String(r).trim().toLowerCase()).filter(Boolean)
          : [],
        is_published: body.is_published !== undefined ? Boolean(body.is_published) : true,
        install_count: 0,
        created_by: session.userId,
        created_at: ts,
        updated_at: ts,
      };
      store.marketplaceTemplates.set(id, tpl);
      return { status: 201, body: structuredClone(tpl) };
    }

    // POST /marketplace/templates/from-workflow/{workflow_id}
    if (seg[1] === "templates" && seg[2] === "from-workflow" && seg[3] && method === "POST") {
      if (!isAdmin) return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
      const wf = store.workflows.get(seg[3]);
      if (!wf || wf.org_id !== orgId) {
        return { status: 404, body: { detail: "Workflow not found" } };
      }
      const name = String(body.name ?? wf.name).trim();
      const rawSlug = typeof body.slug === "string" && body.slug.trim() ? body.slug.trim() : slugify(name);
      if (!MARKETPLACE_SLUG_RE.test(rawSlug)) {
        return { status: 422, body: { detail: "Invalid template slug" } };
      }
      if (WORKFLOW_TEMPLATES.some((t) => t.key === rawSlug) || findOrgTemplate(rawSlug)) {
        return { status: 409, body: { detail: `Template slug '${rawSlug}' already exists` } };
      }
      const defErr = validateMarketplaceDefinition(wf.definition);
      if (defErr) return { status: 422, body: { detail: defErr } };
      const category = String(body.category ?? "custom").trim().toLowerCase() as MarketplaceCategory;
      const ts = nowIso();
      const id = makeId();
      const tpl: MarketplaceTemplate = {
        template_ref: id,
        id,
        org_id: orgId,
        key: null,
        slug: rawSlug,
        source: "organization",
        readonly: false,
        name,
        description: body.description !== undefined ? String(body.description) : (wf.description ?? ""),
        category: MARKETPLACE_CATEGORIES.has(category) ? category : "custom",
        trigger_type: wf.trigger_type,
        tags: Array.isArray(body.tags) ? body.tags.map((t) => String(t).trim().toLowerCase()).filter(Boolean) : [],
        version: String(body.version ?? "1.0.0").trim() || "1.0.0",
        definition: structuredClone(wf.definition),
        required_integrations: Array.isArray(body.required_integrations)
          ? body.required_integrations.map((r) => String(r).trim().toLowerCase()).filter(Boolean)
          : [],
        is_published: body.is_published !== undefined ? Boolean(body.is_published) : true,
        install_count: 0,
        created_by: session.userId,
        created_at: ts,
        updated_at: ts,
      };
      store.marketplaceTemplates.set(id, tpl);
      return { status: 201, body: structuredClone(tpl) };
    }

    // POST /marketplace/templates/import
    if (seg[1] === "templates" && seg[2] === "import" && seg.length === 3 && method === "POST") {
      if (!isAdmin) return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
      if (body.schema_version !== "1.0") {
        return { status: 422, body: { detail: "Unsupported schema_version; expected '1.0'" } };
      }
      if (typeof body.template !== "object" || body.template === null || Array.isArray(body.template)) {
        return { status: 422, body: { detail: "Import bundle must contain a 'template' object" } };
      }
      const rawTpl = body.template as Record<string, unknown>;
      const outerSecretErr = validateMarketplaceSecrets(rawTpl);
      if (outerSecretErr) return { status: 422, body: { detail: outerSecretErr } };
      if (typeof rawTpl.name !== "string" || !rawTpl.name.trim()) {
        return { status: 422, body: { detail: "Template 'name' must be a non-empty string" } };
      }
      for (const fieldName of ["slug", "description", "category", "trigger_type", "version"] as const) {
        const v = rawTpl[fieldName];
        if (v !== undefined && v !== null && typeof v !== "string") {
          return { status: 422, body: { detail: `Template '${fieldName}' must be a string` } };
        }
      }
      const slug = (typeof rawTpl.slug === "string" ? rawTpl.slug.trim() : "") || slugify(rawTpl.name);
      if (!MARKETPLACE_SLUG_RE.test(slug)) {
        return { status: 422, body: { detail: "Invalid template slug" } };
      }
      if (WORKFLOW_TEMPLATES.some((t) => t.key === slug) || findOrgTemplate(slug)) {
        return { status: 409, body: { detail: `Template slug '${slug}' already exists` } };
      }
      const defErr = validateMarketplaceDefinition(rawTpl.definition);
      if (defErr) return { status: 422, body: { detail: defErr } };
      const category = String(rawTpl.category ?? "custom").trim().toLowerCase() as MarketplaceCategory;
      const ts = nowIso();
      const id = makeId();
      const tpl: MarketplaceTemplate = {
        template_ref: id,
        id,
        org_id: orgId,
        key: null,
        slug,
        source: "organization",
        readonly: false,
        name: rawTpl.name.trim(),
        description: String(rawTpl.description ?? "").trim(),
        category: MARKETPLACE_CATEGORIES.has(category) ? category : "custom",
        trigger_type: (typeof rawTpl.trigger_type === "string" ? rawTpl.trigger_type : "manual") as Workflow["trigger_type"],
        tags: Array.isArray(rawTpl.tags) ? rawTpl.tags.map((t) => String(t).trim().toLowerCase()).filter(Boolean) : [],
        version: String(rawTpl.version ?? "1.0.0").trim() || "1.0.0",
        definition: structuredClone(rawTpl.definition) as WorkflowDefinition,
        required_integrations: Array.isArray(rawTpl.required_integrations)
          ? rawTpl.required_integrations.map((r) => String(r).trim().toLowerCase()).filter(Boolean)
          : [],
        is_published: body.is_published !== undefined ? Boolean(body.is_published) : true,
        install_count: 0,
        created_by: session.userId,
        created_at: ts,
        updated_at: ts,
      };
      store.marketplaceTemplates.set(id, tpl);
      return { status: 201, body: structuredClone(tpl) };
    }

    // Routes targeting /marketplace/templates/{ref}[/install|/export]
    if (seg[1] === "templates" && seg[2]) {
      const ref = seg[2];
      const sys = WORKFLOW_TEMPLATES.find((t) => t.key === ref);
      const orgTpl = sys ? undefined : findOrgTemplate(ref);

      if (seg.length === 3 && method === "GET") {
        if (sys) return { status: 200, body: serializeSystemMarketplaceTemplate(sys) };
        if (!orgTpl || (!orgTpl.is_published && !isAdmin)) {
          return { status: 404, body: { detail: "Workflow template not found" } };
        }
        return { status: 200, body: structuredClone(orgTpl) };
      }

      if (seg.length === 3 && method === "PATCH") {
        if (!isAdmin) return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
        if (sys) return { status: 403, body: { detail: "Built-in system templates are read-only" } };
        if (!orgTpl) return { status: 404, body: { detail: "Workflow template not found" } };
        if (body.definition !== undefined) {
          const defErr = validateMarketplaceDefinition(body.definition);
          if (defErr) return { status: 422, body: { detail: defErr } };
          orgTpl.definition = structuredClone(body.definition) as WorkflowDefinition;
        }
        if (typeof body.name === "string" && body.name.trim()) orgTpl.name = body.name.trim();
        if (typeof body.description === "string") orgTpl.description = body.description.trim();
        if (typeof body.version === "string" && body.version.trim()) orgTpl.version = body.version.trim();
        if (typeof body.is_published === "boolean") orgTpl.is_published = body.is_published;
        if (Array.isArray(body.tags)) {
          orgTpl.tags = body.tags.map((t) => String(t).trim().toLowerCase()).filter(Boolean);
        }
        orgTpl.updated_at = nowIso();
        return { status: 200, body: structuredClone(orgTpl) };
      }

      if (seg.length === 3 && method === "DELETE") {
        if (!isAdmin) return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
        if (sys) return { status: 403, body: { detail: "Built-in system templates cannot be deleted" } };
        if (!orgTpl || !orgTpl.id) return { status: 404, body: { detail: "Workflow template not found" } };
        store.marketplaceTemplates.delete(orgTpl.id);
        return { status: 204 };
      }

      if (seg.length === 4 && seg[3] === "install" && method === "POST") {
        if (!isMemberOrHigher) {
          return { status: 403, body: { detail: "Requires role MEMBER or higher" } };
        }
        const resolved = sys ? serializeSystemMarketplaceTemplate(sys) : orgTpl;
        if (!resolved || (!resolved.is_published && !isAdmin)) {
          return { status: 404, body: { detail: "Workflow template not found" } };
        }
        const quotaErr = checkMockQuota(store, orgId, "workflows");
        if (quotaErr) return quotaErr;

        const ts = nowIso();
        const wf: Workflow = {
          id: makeId(),
          org_id: orgId,
          name: typeof body.name === "string" && body.name.trim() ? body.name.trim() : resolved.name,
          description: resolved.description,
          definition: structuredClone(resolved.definition),
          trigger_type: resolved.trigger_type,
          is_active: true,
          version: 1,
          created_by: session.userId,
          created_at: ts,
          updated_at: ts,
        };
        store.workflows.set(wf.id, wf);
        if (orgTpl) {
          orgTpl.install_count += 1;
          orgTpl.updated_at = ts;
        }
        return { status: 201, body: wf };
      }

      if (seg.length === 4 && seg[3] === "export" && method === "GET") {
        const resolved = sys ? serializeSystemMarketplaceTemplate(sys) : orgTpl;
        if (!resolved || (!resolved.is_published && !isAdmin)) {
          return { status: 404, body: { detail: "Workflow template not found" } };
        }
        return {
          status: 200,
          body: {
            schema_version: "1.0",
            exported_at: nowIso(),
            template: {
              slug: resolved.slug,
              name: resolved.name,
              description: resolved.description,
              category: resolved.category,
              trigger_type: resolved.trigger_type,
              tags: [...resolved.tags],
              version: resolved.version,
              required_integrations: [...resolved.required_integrations],
              definition: structuredClone(resolved.definition),
            },
          },
        };
      }
    }
  }

  // ---------------- AUDIT & COMPLIANCE (FASE 3D) ----------------
  if (resource === "audit") {
    const role = getCallerRole(store, orgId, session.userId);
    if (role !== "OWNER" && role !== "ADMIN") {
      return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
    }

    const filterAudit = (): AuditLogEntry[] => {
      const action = req.query.get("action")?.trim() ?? "";
      const resourceType = req.query.get("resource_type")?.trim() ?? "";
      const actorType = req.query.get("actor_type")?.trim() ?? "";
      const actorUserId = req.query.get("actor_user_id")?.trim() ?? "";
      const search = req.query.get("search")?.trim().toLowerCase() ?? "";
      const dateFrom = req.query.get("date_from")?.trim() ?? "";
      const dateTo = req.query.get("date_to")?.trim() ?? "";

      const dateFromMs = dateFrom ? Date.parse(dateFrom) : Number.NaN;
      const dateToMs = dateTo ? Date.parse(dateTo) : Number.NaN;

      return [...store.auditLogs.values()]
        .filter((entry) => {
          if (entry.org_id !== orgId) return false;
          if (action && entry.action !== action) return false;
          if (resourceType && entry.resource_type !== resourceType) return false;
          if (actorType && entry.actor_type !== actorType) return false;
          if (actorUserId && entry.actor_user_id !== actorUserId) return false;
          const entryMs = Date.parse(entry.created_at);
          if (dateFrom && (Number.isNaN(dateFromMs) ? entry.created_at < dateFrom : entryMs < dateFromMs)) {
            return false;
          }
          if (dateTo && (Number.isNaN(dateToMs) ? entry.created_at > dateTo : entryMs > dateToMs)) {
            return false;
          }
          if (search) {
            const hay = `${entry.action} ${entry.resource_type} ${entry.resource_id ?? ""} ${entry.detail ?? ""} ${JSON.stringify(entry.data ?? {})}`.toLowerCase();
            if (!hay.includes(search)) return false;
          }
          return true;
        })
        .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
    };

    if (seg[1] === "logs" && seg.length === 2 && method === "GET") {
      const limit = Math.min(200, Math.max(1, Number(req.query.get("limit") ?? "50") || 50));
      const offset = Math.max(0, Number(req.query.get("offset") ?? "0") || 0);
      const matched = filterAudit();
      return {
        status: 200,
        body: {
          items: matched.slice(offset, offset + limit).map((item) => structuredClone(item)),
          total: matched.length,
          limit,
          offset,
        },
      };
    }

    if (seg[1] === "summary" && seg.length === 2 && method === "GET") {
      const rawHours = req.query.get("hours");
      const hours = rawHours === null ? 24 : Number(rawHours);
      if (!Number.isInteger(hours) || hours < 1 || hours > 720) {
        return { status: 422, body: { detail: "hours must be between 1 and 720" } };
      }
      const sinceIso = new Date(Date.now() - hours * 3600_000).toISOString();
      const rows = [...store.auditLogs.values()].filter(
        (entry) => entry.org_id === orgId && entry.created_at >= sinceIso,
      );
      const byAction: Record<string, number> = {};
      const byResourceType: Record<string, number> = {};
      const byActorType: Record<string, number> = {};
      for (const row of rows) {
        byAction[row.action] = (byAction[row.action] ?? 0) + 1;
        byResourceType[row.resource_type] = (byResourceType[row.resource_type] ?? 0) + 1;
        byActorType[row.actor_type] = (byActorType[row.actor_type] ?? 0) + 1;
      }
      const summary: AuditSummary = {
        window_hours: hours,
        since: sinceIso,
        total_events: rows.length,
        by_action: byAction,
        by_resource_type: byResourceType,
        by_actor_type: byActorType,
      };
      return { status: 200, body: summary };
    }

    if (seg[1] === "export" && seg.length === 2 && method === "GET") {
      const fmt = (req.query.get("fmt") ?? "csv").trim().toLowerCase();
      if (fmt !== "csv" && fmt !== "json") {
        return { status: 422, body: { detail: "fmt must be 'csv' or 'json'" } };
      }
      const rawMaxRows = req.query.get("max_rows");
      const parsedMaxRows = rawMaxRows === null ? 5000 : Number(rawMaxRows);
      if (!Number.isInteger(parsedMaxRows) || parsedMaxRows < 1 || parsedMaxRows > 5000) {
        return { status: 422, body: { detail: "max_rows must be between 1 and 5000" } };
      }
      const rows = filterAudit().slice(0, parsedMaxRows);

      recordMockAudit(store, {
        orgId,
        actorUserId: session.userId,
        actorType: "user",
        action: "audit.exported",
        resourceType: "audit_log",
        data: { format: fmt, row_count: rows.length },
      });

      if (fmt === "csv") {
        const header = [
          "id",
          "created_at",
          "actor_type",
          "actor_user_id",
          "action",
          "resource_type",
          "resource_id",
          "ip_address",
          "detail",
          "data",
        ];
        const lines = [
          header.join(","),
          ...rows.map((r) =>
            [
              r.id,
              r.created_at,
              r.actor_type,
              r.actor_user_id,
              r.action,
              r.resource_type,
              r.resource_id,
              r.ip_address,
              r.detail,
              r.data,
            ]
              .map((cell) => csvEscape(sanitizeCsvCell(cell)))
              .join(","),
          ),
        ];
        const csvContent = `${lines.join("\n")}\n`;
        return {
          status: 200,
          rawBody: csvContent,
          body: csvContent,
          headers: {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": `attachment; filename="audit-logs-${orgId}.csv"`,
          },
        };
      }

      const jsonRows = rows.map((item) => structuredClone(item));
      return {
        status: 200,
        rawBody: JSON.stringify(jsonRows, null, 2),
        body: jsonRows,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Content-Disposition": `attachment; filename="audit-logs-${orgId}.json"`,
        },
      };
    }

    if (seg[1] === "retention" && seg.length === 2 && method === "GET") {
      const org = store.organizations.get(orgId);
      const section = (org?.settings?.audit_retention ?? null) as { retention_days?: unknown } | null;
      const rawDays = section?.retention_days;
      const days =
        typeof rawDays === "number" &&
        Number.isInteger(rawDays) &&
        (rawDays === 0 || (rawDays >= 30 && rawDays <= 3650))
          ? rawDays
          : 0;
      return {
        status: 200,
        body: { retention_days: days, auto_purge_enabled: days > 0 },
      };
    }

    if (seg[1] === "retention" && seg.length === 2 && method === "PATCH") {
      const org = store.organizations.get(orgId);
      if (!org) return { status: 404, body: { detail: "Organization not found" } };
      const rawDays = body.retention_days;
      if (
        typeof rawDays !== "number" ||
        !Number.isInteger(rawDays) ||
        (rawDays !== 0 && (rawDays < 30 || rawDays > 3650))
      ) {
        return {
          status: 422,
          body: { detail: "retention_days must be 0 (unlimited) or between 30 and 3650 days" },
        };
      }
      org.settings = {
        ...(org.settings ?? {}),
        audit_retention: { retention_days: rawDays },
      };
      recordMockAudit(store, {
        orgId,
        actorUserId: session.userId,
        actorType: "user",
        action: "audit.retention_updated",
        resourceType: "organization",
        resourceId: org.id,
        data: { retention_days: rawDays, auto_purge_enabled: rawDays > 0 },
      });
      return {
        status: 200,
        body: { retention_days: rawDays, auto_purge_enabled: rawDays > 0 },
      };
    }

    return { status: 404, body: { detail: "Ruta de auditoría no encontrada." } };
  }

  // ---------------- WEBHOOKS DLQ (FASE 3D) ----------------
  if (resource === "webhooks" && seg[1] === "dlq") {
    const role = getCallerRole(store, orgId, session.userId);
    if (role !== "OWNER" && role !== "ADMIN") {
      return { status: 403, body: { detail: "Requires role ADMIN or higher" } };
    }

    if (seg.length === 2 && method === "GET") {
      const statusFilter = req.query.get("status")?.trim() ?? "";
      const providerFilter = req.query.get("provider")?.trim() ?? "";
      const offset = Math.max(0, Number(req.query.get("offset") ?? "0") || 0);
      const limit = Math.min(200, Math.max(1, Number(req.query.get("limit") ?? "50") || 50));

      const matched = [...store.webhookDeliveries.values()]
        .filter((d) => {
          if (d.org_id !== orgId) return false;
          if (statusFilter && d.status !== statusFilter) return false;
          if (providerFilter && d.provider !== providerFilter) return false;
          return true;
        })
        .sort((a, b) => b.created_at.localeCompare(a.created_at));

      return {
        status: 200,
        body: {
          items: matched.slice(offset, offset + limit).map(({ org_id: _org, ...rest }) => rest),
          total: matched.length,
          offset,
          limit,
        },
      };
    }

    const deliveryId = seg[2];
    const delivery = deliveryId ? store.webhookDeliveries.get(deliveryId) : undefined;
    if (!delivery || delivery.org_id !== orgId) {
      return { status: 404, body: { detail: `Delivery ${deliveryId ?? ""} not found` } };
    }

    if (seg.length === 4 && seg[3] === "retry" && method === "POST") {
      const ts = nowIso();
      delivery.status = "succeeded";
      delivery.processed_at = ts;
      delivery.next_retry_at = null;
      delivery.last_error = null;
      recordMockAudit(store, {
        orgId,
        actorUserId: session.userId,
        actorType: "user",
        action: "webhook.dlq.retried",
        resourceType: "webhook_delivery",
        resourceId: delivery.id,
        data: {
          provider: delivery.provider,
          event_type: delivery.event_type,
          attempts: delivery.attempts,
          status: delivery.status,
        },
      });
      return {
        status: 202,
        body: {
          id: delivery.id,
          status: delivery.status,
          attempts: delivery.attempts,
          next_retry_at: delivery.next_retry_at,
          processed_at: delivery.processed_at,
          last_error: delivery.last_error,
        },
      };
    }

    if (seg.length === 3 && method === "DELETE") {
      recordMockAudit(store, {
        orgId,
        actorUserId: session.userId,
        actorType: "user",
        action: "webhook.dlq.discarded",
        resourceType: "webhook_delivery",
        resourceId: delivery.id,
        data: {
          provider: delivery.provider,
          event_type: delivery.event_type,
          status: delivery.status,
        },
      });
      store.webhookDeliveries.delete(delivery.id);
      return { status: 204 };
    }

    return { status: 404, body: { detail: "Ruta de DLQ no encontrada." } };
  }

  return { status: 404, body: { detail: `Endpoint /api/v1/${seg.join("/")} no encontrado.` } };
}

const HHMM_RE = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
const ALLOWED_CHANNELS: NotificationChannelKey[] = ["in_app", "email", "slack", "push"];

function maskPushToken(token: string): string {
  const clean = token.trim();
  if (clean.length <= 8) return "*".repeat(clean.length);
  if (clean.length <= 20) return `${clean.slice(0, 4)}...${clean.slice(-4)}`;
  return `${clean.slice(0, 10)}...${clean.slice(-6)}`;
}

function serializeMobileDevice(dev: MobilePushDevice & { token: string }): MobilePushDevice {
  const { token: _secretToken, ...publicFields } = dev;
  return { ...publicFields, token_masked: maskPushToken(_secretToken) };
}

function defaultNotificationPreferences(
  orgId: string,
  userId: string,
): NotificationPreferences & { org_id: string; user_id: string } {
  return {
    org_id: orgId,
    user_id: userId,
    channels_enabled: { in_app: true, email: true, slack: true, push: true },
    quiet_hours_enabled: false,
    quiet_start: "22:00",
    quiet_end: "08:00",
    timezone: "UTC",
    bypass_critical_hitl: true,
    updated_at: null,
  };
}

function isMockQuietHoursActive(
  pref: Pick<NotificationPreferences, "quiet_hours_enabled" | "quiet_start" | "quiet_end" | "timezone">,
  now: Date = new Date(),
): boolean {
  if (!pref.quiet_hours_enabled) return false;
  const parseMin = (hhmm: string): number => {
    const [h, m] = hhmm.split(":").map(Number);
    return (Number.isFinite(h) ? h : 0) * 60 + (Number.isFinite(m) ? m : 0);
  };
  const startMin = parseMin(pref.quiet_start);
  const endMin = parseMin(pref.quiet_end);
  if (startMin === endMin) return false;

  let currentMin = now.getUTCHours() * 60 + now.getUTCMinutes();
  try {
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: pref.timezone || "UTC",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(now);
    const hourVal = Number(parts.find((p) => p.type === "hour")?.value ?? now.getUTCHours()) % 24;
    const minVal = Number(parts.find((p) => p.type === "minute")?.value ?? now.getUTCMinutes());
    if (Number.isFinite(hourVal) && Number.isFinite(minVal)) {
      currentMin = hourVal * 60 + minVal;
    }
  } catch {
    // Fallback to UTC if timezone is unavailable
  }

  if (startMin < endMin) {
    return startMin <= currentMin && currentMin < endMin;
  }
  return currentMin >= startMin || currentMin < endMin;
}

function validateNotificationPreferenceBody(
  body: Record<string, unknown>,
):
  | {
      channels_enabled: Record<NotificationChannelKey, boolean>;
      quiet_hours_enabled: boolean;
      quiet_start: string;
      quiet_end: string;
      timezone: string;
      bypass_critical_hitl: boolean;
    }
  | string {
  const rawChannels = body.channels_enabled;
  const channels: Record<NotificationChannelKey, boolean> = {
    in_app: true,
    email: true,
    slack: true,
    push: true,
  };
  if (rawChannels !== undefined) {
    if (typeof rawChannels !== "object" || rawChannels === null || Array.isArray(rawChannels)) {
      return "channels_enabled must be an object";
    }
    for (const [k, v] of Object.entries(rawChannels as Record<string, unknown>)) {
      if (!ALLOWED_CHANNELS.includes(k as NotificationChannelKey)) {
        return `Unsupported notification channel '${k}'`;
      }
      if (typeof v !== "boolean") {
        return `Channel toggle '${k}' must be boolean`;
      }
      channels[k as NotificationChannelKey] = v;
    }
  }
  const quietHoursEnabled = body.quiet_hours_enabled ?? false;
  if (typeof quietHoursEnabled !== "boolean") {
    return "quiet_hours_enabled must be boolean";
  }
  const bypassHitl = body.bypass_critical_hitl ?? true;
  if (typeof bypassHitl !== "boolean") {
    return "bypass_critical_hitl must be boolean";
  }
  const quietStart = typeof body.quiet_start === "string" ? body.quiet_start.trim() : "22:00";
  const quietEnd = typeof body.quiet_end === "string" ? body.quiet_end.trim() : "08:00";
  if (!HHMM_RE.test(quietStart) || !HHMM_RE.test(quietEnd)) {
    return "quiet_start and quiet_end must use HH:MM (00:00..23:59)";
  }
  const timezone = typeof body.timezone === "string" ? body.timezone.trim() : "UTC";
  if (!timezone || timezone.length > 64) {
    return "timezone must be a valid non-empty IANA timezone";
  }
  try {
    new Intl.DateTimeFormat(undefined, { timeZone: timezone });
  } catch {
    return `Unknown IANA timezone '${timezone}'`;
  }
  return {
    channels_enabled: channels,
    quiet_hours_enabled: quietHoursEnabled,
    quiet_start: quietStart,
    quiet_end: quietEnd,
    timezone,
    bypass_critical_hitl: bypassHitl,
  };
}
