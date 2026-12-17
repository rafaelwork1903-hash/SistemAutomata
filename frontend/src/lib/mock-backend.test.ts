import test from "node:test";
import assert from "node:assert/strict";
import { createMockBackendStore, dispatchApiRequest } from "./mock-backend";
import type { AgentRun, Approval, Task, TokenPair, Workflow } from "./types";

function call(
  store: ReturnType<typeof createMockBackendStore>,
  method: string,
  path: string,
  opts: { token?: string; body?: unknown; query?: string } = {},
) {
  const pathSegments = path.replace(/^\/+|\/+$/g, "").split("/").filter(Boolean);
  const headers: Record<string, string | undefined> = {};
  if (opts.token) headers["authorization"] = `Bearer ${opts.token}`;
  return dispatchApiRequest(store, {
    method,
    pathSegments,
    query: new URLSearchParams(opts.query ?? ""),
    headers,
    body: opts.body,
  });
}

test("demo user can log in and read seeded dashboard tasks & approvals", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  assert.equal(loginRes.status, 200);
  const tokens = loginRes.body as TokenPair;
  assert.ok(tokens.access_token);

  const tasksRes = call(store, "GET", "tasks", { token: tokens.access_token });
  assert.equal(tasksRes.status, 200);
  assert.equal((tasksRes.body as { total: number }).total, 3);

  const approvalsRes = call(store, "GET", "approvals", {
    token: tokens.access_token,
    query: "status=pending",
  });
  assert.equal(approvalsRes.status, 200);
  assert.equal((approvalsRes.body as { total: number }).total, 1);
});

test("register enforces tenant isolation and supports full task -> agent run lifecycle", () => {
  const store = createMockBackendStore();
  const regRes = call(store, "POST", "auth/register", {
    body: {
      email: "nueva@empresa.com",
      password: "Password123!",
      full_name: "Lucía Ruiz",
      org_name: "Empresa Nueva",
    },
  });
  assert.equal(regRes.status, 201);
  const tokens = regRes.body as TokenPair;

  // Must not see demo org tasks (multi-tenant isolation)
  const initialTasks = call(store, "GET", "tasks", { token: tokens.access_token });
  assert.equal((initialTasks.body as { total: number }).total, 0);

  // Create agent task
  const createRes = call(store, "POST", "tasks", {
    token: tokens.access_token,
    body: { title: "Revisar logs", priority: "high", assignee_type: "agent" },
  });
  assert.equal(createRes.status, 201);
  const task = createRes.body as Task;

  // Starting agent without Linear label authorization must be forbidden
  const blockedRun = call(store, "POST", "agents/runs", {
    token: tokens.access_token,
    body: { task_id: task.id, goal: "Analizar logs" },
  });
  assert.equal(blockedRun.status, 403);

  // Authorize and run
  const authRes = call(store, "POST", `tasks/${task.id}/authorize-agent`, {
    token: tokens.access_token,
    query: "authorized=true",
  });
  assert.equal(authRes.status, 200);
  assert.equal((authRes.body as Task).agent_label_authorized, true);

  const runRes = call(store, "POST", "agents/runs", {
    token: tokens.access_token,
    body: { task_id: task.id, provider: "gemini", model: "gemini-2.0-flash", goal: "Analizar logs" },
  });
  assert.equal(runRes.status, 201);
  const run = runRes.body as AgentRun;
  assert.equal(run.status, "succeeded");
  assert.equal(run.steps.length, 3);
});

test("approving HITL request resolves linked agent run and creates notification", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const decideRes = call(store, "POST", "approvals/appr-demo-1/decide", {
    token,
    body: { approve: true, note: "Confirmado" },
  });
  assert.equal(decideRes.status, 200);
  assert.equal((decideRes.body as Approval).status, "approved");

  const runRes = call(store, "GET", "agents/runs/run-demo-1", { token });
  assert.equal(runRes.status, 200);
  assert.equal((runRes.body as AgentRun).status, "succeeded");
});

test("workflows can be created from templates and executed", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const tplRes = call(store, "POST", "workflows/from-template/webhook_to_slack", { token });
  assert.equal(tplRes.status, 201);
  const wf = tplRes.body as Workflow;
  assert.equal(wf.definition.nodes.length, 3);

  const runRes = call(store, "POST", `workflows/${wf.id}/runs`, { token, body: { input: {} } });
  assert.equal(runRes.status, 201);
  assert.equal((runRes.body as { status: string }).status, "succeeded");
});

test("sandbox endpoints allow admin execution, block SSRF URLs, and support deletion", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const listBefore = call(store, "GET", "sandbox/runs", { token });
  assert.equal(listBefore.status, 200);
  assert.equal((listBefore.body as { total: number }).total, 1);

  const ssrfRes = call(store, "POST", "sandbox/exec", {
    token,
    body: { commands: ["echo hi"], repo_url: "http://127.0.0.1/secret.git" },
  });
  assert.equal(ssrfRes.status, 400);

  const execRes = call(store, "POST", "sandbox/exec", {
    token,
    body: { commands: ["python --version", "pytest -q"], timeout_seconds: 60 },
  });
  assert.equal(execRes.status, 200);
  const created = execRes.body as { id: string; status: string; exit_code: number };
  assert.equal(created.status, "succeeded");
  assert.equal(created.exit_code, 0);

  const delRes = call(store, "DELETE", `sandbox/runs/${created.id}`, { token });
  assert.equal(delRes.status, 204);

  const getMissing = call(store, "GET", `sandbox/runs/${created.id}`, { token });
  assert.equal(getMissing.status, 404);
});

test("observability summary and quota updates enforce 429 limits", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const summaryRes = call(store, "GET", "observability/summary", { token });
  assert.equal(summaryRes.status, 200);
  const summary = summaryRes.body as {
    quotas: { quotas: { max_active_workflows: number }; usage: { workflows: number } };
  };
  assert.equal(summary.quotas.quotas.max_active_workflows, 50);

  // Set workflow quota to current active count so next creation fails with 429
  const currentWorkflows = summary.quotas.usage.workflows;
  const patchRes = call(store, "PATCH", "observability/quotas", {
    token,
    body: { max_active_workflows: currentWorkflows, max_sandbox_runs_per_month: 1 },
  });
  assert.equal(patchRes.status, 200);

  const blockedWorkflow = call(store, "POST", "workflows", {
    token,
    body: { name: "Blocked Workflow", definition: { nodes: [], edges: [] } },
  });
  assert.equal(blockedWorkflow.status, 429);

  // Deactivating an existing workflow frees a slot, creating a replacement fills it,
  // and attempting to reactivate the disabled workflow must return 429
  const listedWf = call(store, "GET", "workflows", { token }).body as Workflow[];
  const targetWfId = listedWf[0].id;
  assert.equal(
    call(store, "PATCH", `workflows/${targetWfId}`, { token, body: { is_active: false } }).status,
    200,
  );
  assert.equal(
    call(store, "POST", "workflows", {
      token,
      body: { name: "Replacement Workflow", definition: { nodes: [], edges: [] } },
    }).status,
    201,
  );
  assert.equal(
    call(store, "PATCH", `workflows/${targetWfId}`, { token, body: { is_active: true } }).status,
    429,
  );

  // Setting 0 = unlimited restores creation
  const unlimitedRes = call(store, "PATCH", "observability/quotas", {
    token,
    body: { max_active_workflows: 0 },
  });
  assert.equal(unlimitedRes.status, 200);
  const allowedWorkflow = call(store, "POST", "workflows", {
    token,
    body: { name: "Unlimited Workflow", definition: { nodes: [], edges: [] } },
  });
  assert.equal(allowedWorkflow.status, 201);
});

test("billing summary returns plan catalog and SSO config enforces anti-SSRF and role bounds", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const billingRes = call(store, "GET", "billing/summary", { token });
  assert.equal(billingRes.status, 200);
  const billingBody = billingRes.body as {
    plan: string;
    stripe_configured: boolean;
    plans: { id: string }[];
  };
  assert.equal(billingBody.stripe_configured, false);
  assert.equal(billingBody.plans.length, 3);

  const checkoutRes = call(store, "POST", "billing/checkout", {
    token,
    body: { plan: "pro" },
  });
  assert.equal(checkoutRes.status, 503);

  // Reject SSRF issuer_url and ADMIN default_role
  const ssrfRes = call(store, "PUT", "sso/config", {
    token,
    body: {
      enabled: true,
      protocol: "oidc",
      issuer_url: "https://169.254.169.254/latest",
      client_id: "cid-1",
      default_role: "MEMBER",
    },
  });
  assert.equal(ssrfRes.status, 400);

  const adminRoleRes = call(store, "PUT", "sso/config", {
    token,
    body: {
      enabled: true,
      protocol: "oidc",
      issuer_url: "https://idp.acme.com",
      client_id: "cid-1",
      default_role: "ADMIN",
    },
  });
  assert.equal(adminRoleRes.status, 400);

  // Valid SSO config masks client_secret and enables public authorize
  const saveRes = call(store, "PUT", "sso/config", {
    token,
    body: {
      enabled: true,
      protocol: "oidc",
      provider_name: "Okta",
      issuer_url: "https://idp.acme.com/oauth2/default",
      client_id: "okta-client-1",
      client_secret: "super-secret-value-9988",
      allowed_domains: ["acme.com"],
      default_role: "VIEWER",
      auto_provision: true,
    },
  });
  assert.equal(saveRes.status, 200);
  const saved = saveRes.body as {
    org_slug: string;
    has_client_secret: boolean;
    secret_masked: string;
  };
  assert.equal(saved.has_client_secret, true);
  assert.ok(!saved.secret_masked.includes("super-secret-value"));
  assert.ok(saved.secret_masked.endsWith("9988"));

  const authzRes = call(store, "GET", `sso/${saved.org_slug}/authorize`);
  assert.equal(authzRes.status, 200);
  assert.ok(
    (authzRes.body as { authorize_url: string }).authorize_url.startsWith(
      "https://idp.acme.com/oauth2/default/authorize?",
    ),
  );
});

test("marketplace catalog supports publish-from-workflow, secret/cycle rejection, install quota 429, and export/import", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const catalogRes = call(store, "GET", "marketplace/templates", { token });
  assert.equal(catalogRes.status, 200);
  const catalog = catalogRes.body as { slug: string; source: string; install_count: number }[];
  assert.ok(catalog.some((t) => t.source === "system" && t.slug === "incident_to_linear"));
  assert.ok(catalog.some((t) => t.source === "organization" && t.slug === "conciliacion-odoo-hitl"));

  // Reject cyclic DAG & embedded secret on create/import
  const secretCreate = call(store, "POST", "marketplace/templates", {
    token,
    body: {
      slug: "bad-secret-tpl",
      name: "Bad Secret",
      category: "alerts",
      definition: {
        nodes: [{ id: "n1", type: "http_request", label: "API", config: { api_key: "sk-123" } }],
        edges: [],
      },
    },
  });
  assert.equal(secretCreate.status, 422);

  const cycleImport = call(store, "POST", "marketplace/templates/import", {
    token,
    body: {
      schema_version: "1.0",
      template: {
        slug: "cyclic-tpl",
        name: "Cyclic",
        category: "custom",
        definition: {
          nodes: [
            { id: "a", type: "transform", label: "A", config: {} },
            { id: "b", type: "transform", label: "B", config: {} },
          ],
          edges: [
            { source: "a", target: "b" },
            { source: "b", target: "a" },
          ],
        },
      },
    },
  });
  assert.equal(cycleImport.status, 422);

  const nonStringMetaImport = call(store, "POST", "marketplace/templates/import", {
    token,
    body: {
      schema_version: "1.0",
      template: {
        slug: "bad-name-import",
        name: { bad: 1 },
        definition: {
          nodes: [{ id: "a", type: "transform", label: "A", config: {} }],
          edges: [],
        },
      },
    },
  });
  assert.equal(nonStringMetaImport.status, 422);

  const outerSecretImport = call(store, "POST", "marketplace/templates/import", {
    token,
    body: {
      schema_version: "1.0",
      template: {
        slug: "outer-secret-import",
        name: "Outer Secret",
        api_key: "sk-outer-123",
        definition: {
          nodes: [{ id: "a", type: "transform", label: "A", config: {} }],
          edges: [],
        },
      },
    },
  });
  assert.equal(outerSecretImport.status, 422);

  // Publish from existing demo workflow
  const pubRes = call(store, "POST", "marketplace/templates/from-workflow/wf-demo-1", {
    token,
    body: { slug: "alerta-demo-publicada", category: "alerts", version: "1.1.0" },
  });
  assert.equal(pubRes.status, 201);
  const published = pubRes.body as { id: string; slug: string; install_count: number };
  assert.equal(published.install_count, 0);

  // Install increments install_count and creates a real workflow
  const installRes = call(store, "POST", `marketplace/templates/${published.id}/install`, {
    token,
    body: { name: "Flujo Instalado desde Marketplace" },
  });
  assert.equal(installRes.status, 201);
  assert.equal((installRes.body as Workflow).name, "Flujo Instalado desde Marketplace");

  const detailRes = call(store, "GET", `marketplace/templates/${published.id}`, { token });
  assert.equal(detailRes.status, 200);
  assert.equal((detailRes.body as { install_count: number }).install_count, 1);

  // Export JSON bundle and import into a second tenant
  const exportRes = call(store, "GET", `marketplace/templates/${published.id}/export`, { token });
  assert.equal(exportRes.status, 200);
  const bundle = exportRes.body as { schema_version: string; template: { slug: string } };
  assert.equal(bundle.schema_version, "1.0");

  const regRes = call(store, "POST", "auth/register", {
    body: {
      email: "tenant2@corp.com",
      password: "Password123!",
      org_name: "Corp Dos",
    },
  });
  const token2 = (regRes.body as TokenPair).access_token;

  // Cross-tenant isolation -> 404
  assert.equal(call(store, "GET", `marketplace/templates/${published.id}`, { token: token2 }).status, 404);

  const importRes = call(store, "POST", "marketplace/templates/import", {
    token: token2,
    body: bundle,
  });
  assert.equal(importRes.status, 201);

  // Enforce 429 on install when active_workflows quota is reached
  assert.equal(
    call(store, "PATCH", "observability/quotas", { token, body: { max_active_workflows: 2 } }).status,
    200,
  );
  assert.equal(
    call(store, "POST", `marketplace/templates/${published.id}/install`, { token, body: {} }).status,
    429,
  );
});

test("audit explorer filters, sanitizes CSV formula cells, records audit.exported, and enforces admin RBAC", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  // Inject an audit entry with spreadsheet formula payloads to verify CSV neutralization
  const demoOrgId = [...store.organizations.values()][0].id;
  store.auditLogs.set("aud-formula-test", {
    id: "aud-formula-test",
    org_id: demoOrgId,
    actor_user_id: null,
    actor_type: "webhook",
    action: "webhook.received",
    resource_type: "webhook_delivery",
    resource_id: "=CMD|' /C calc'!A0",
    ip_address: "10.0.0.1",
    data: { note: "+1-SUM(A1)" },
    detail: "@SUM(1+1)",
    created_at: new Date().toISOString(),
  });

  // Summary endpoint
  const summaryRes = call(store, "GET", "audit/summary", { token, query: "hours=24" });
  assert.equal(summaryRes.status, 200);
  const summary = summaryRes.body as {
    total_events: number;
    by_actor_type: Record<string, number>;
  };
  assert.ok(summary.total_events >= 5);
  assert.equal(summary.by_actor_type.webhook, 1);

  // Filter by actor_type + search
  const filteredRes = call(store, "GET", "audit/logs", {
    token,
    query: "actor_type=webhook&search=CMD",
  });
  assert.equal(filteredRes.status, 200);
  const filtered = filteredRes.body as { total: number; items: { id: string }[] };
  assert.equal(filtered.total, 1);
  assert.equal(filtered.items[0].id, "aud-formula-test");

  // CSV export sanitizes leading = / + / - / @ and records audit.exported
  const csvRes = call(store, "GET", "audit/export", {
    token,
    query: "fmt=csv&actor_type=webhook",
  });
  assert.equal(csvRes.status, 200);
  assert.ok(csvRes.headers?.["Content-Disposition"]?.includes(`audit-logs-${demoOrgId}.csv`));
  const csvText = String(csvRes.rawBody ?? csvRes.body);
  assert.ok(csvText.includes("'=CMD|"));
  assert.ok(csvText.includes("'@SUM(1+1)"));

  const exportedLogRes = call(store, "GET", "audit/logs", {
    token,
    query: "action=audit.exported",
  });
  assert.equal(exportedLogRes.status, 200);
  assert.equal((exportedLogRes.body as { total: number }).total, 1);

  // Non-admin (MEMBER) receives 403 on audit, DLQ, and digest endpoints
  const inviteRes = call(store, "POST", "orgs/members", {
    token,
    body: { email: "member3d@sistemautomata.com", role: "MEMBER" },
  });
  assert.equal(inviteRes.status, 201);
  const memberLogin = call(store, "POST", "auth/login", {
    body: { email: "member3d@sistemautomata.com", password: "password123" },
  });
  const memberToken = (memberLogin.body as TokenPair).access_token;

  assert.equal(call(store, "GET", "audit/logs", { token: memberToken }).status, 403);
  assert.equal(call(store, "GET", "audit/export?fmt=json", { token: memberToken }).status, 403);
  assert.equal(call(store, "GET", "webhooks/dlq", { token: memberToken }).status, 403);
  assert.equal(call(store, "GET", "orgs/digest/config", { token: memberToken }).status, 403);
});

test("digest config validates channels on enable, preserves last_sent_at, and DLQ console retries & discards", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  // Reject enabled=true with empty channels (422)
  const invalidDigest = call(store, "PATCH", "orgs/digest/config", {
    token,
    body: { enabled: true, frequency: "daily", channels: [] },
  });
  assert.equal(invalidDigest.status, 422);

  // Valid update + send manual digest + update again preserving last_sent_at
  const saveDigest = call(store, "PATCH", "orgs/digest/config", {
    token,
    body: { enabled: true, frequency: "weekly", channels: ["in_app", "slack"] },
  });
  assert.equal(saveDigest.status, 200);
  assert.equal((saveDigest.body as { enabled: boolean }).enabled, true);

  const sendDigest = call(store, "POST", "orgs/digest/send", {
    token,
    query: "window_hours=24",
  });
  assert.equal(sendDigest.status, 202);

  const getAfterSend = call(store, "GET", "orgs/digest/config", { token });
  assert.equal(getAfterSend.status, 200);
  const lastSent = (getAfterSend.body as { last_sent_at: string | null }).last_sent_at;
  assert.ok(lastSent);

  const updateAgain = call(store, "PATCH", "orgs/digest/config", {
    token,
    body: { enabled: false, frequency: "daily", channels: [] },
  });
  assert.equal(updateAgain.status, 200);
  assert.equal((updateAgain.body as { last_sent_at: string | null }).last_sent_at, lastSent);

  // DLQ list, filter, retry, discard
  const dlqDead = call(store, "GET", "webhooks/dlq", {
    token,
    query: "status=dead_letter&provider=github",
  });
  assert.equal(dlqDead.status, 200);
  assert.equal((dlqDead.body as { total: number }).total, 1);

  const retryRes = call(store, "POST", "webhooks/dlq/dlq-demo-1/retry", { token });
  assert.equal(retryRes.status, 202);
  assert.equal((retryRes.body as { status: string }).status, "succeeded");

  const discardRes = call(store, "DELETE", "webhooks/dlq/dlq-demo-2", { token });
  assert.equal(discardRes.status, 204);

  // Zero / out-of-range query parameters must fail with 422 rather than silently defaulting
  assert.equal(call(store, "GET", "audit/summary", { token, query: "hours=0" }).status, 422);
  assert.equal(call(store, "GET", "audit/export", { token, query: "fmt=csv&max_rows=0" }).status, 422);
  assert.equal(call(store, "POST", "orgs/digest/send", { token, query: "window_hours=0" }).status, 422);

  // Newline formula injection + timezone-offset date filtering (+00:00 vs Z)
  const demoOrgId = [...store.organizations.values()][0].id;
  store.auditLogs.set("aud-nl-test", {
    id: "aud-nl-test",
    org_id: demoOrgId,
    actor_user_id: null,
    actor_type: "webhook",
    action: "webhook.nl",
    resource_type: "webhook_delivery",
    resource_id: "\n=CMD",
    ip_address: null,
    data: {},
    detail: "payload newline",
    created_at: "2026-12-16T06:00:00.000Z",
  });
  const tzFiltered = call(store, "GET", "audit/logs", {
    token,
    query: `action=webhook.nl&date_from=${encodeURIComponent("2026-12-16T06:00:00+00:00")}&date_to=${encodeURIComponent("2026-12-16T06:00:00+00:00")}`,
  });
  assert.equal(tzFiltered.status, 200);
  assert.equal((tzFiltered.body as { total: number }).total, 1);

  const nlCsv = call(store, "GET", "audit/export", { token, query: "fmt=csv&action=webhook.nl" });
  assert.equal(nlCsv.status, 200);
  assert.ok(String(nlCsv.rawBody ?? nlCsv.body).includes("'\n=CMD"));
});

test("notification preferences validate timezone/HH:MM/bools, mobile push masks tokens, and audit retention enforces 422/403", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  // Default preferences
  const defaultPrefRes = call(store, "GET", "notifications/preferences", { token });
  assert.equal(defaultPrefRes.status, 200);
  assert.equal((defaultPrefRes.body as { quiet_hours_enabled: boolean }).quiet_hours_enabled, false);

  // Reject invalid quiet hours & timezone & non-boolean toggles
  assert.equal(
    call(store, "PUT", "notifications/preferences", {
      token,
      body: {
        channels_enabled: { in_app: true, email: true, slack: true, push: true },
        quiet_hours_enabled: true,
        quiet_start: "25:00",
        quiet_end: "08:00",
        timezone: "UTC",
        bypass_critical_hitl: true,
      },
    }).status,
    422,
  );
  assert.equal(
    call(store, "PUT", "notifications/preferences", {
      token,
      body: {
        channels_enabled: { in_app: true, email: true, slack: true, push: true },
        quiet_hours_enabled: true,
        quiet_start: "22:00",
        quiet_end: "08:00",
        timezone: "Mars/Olympus",
        bypass_critical_hitl: true,
      },
    }).status,
    422,
  );
  assert.equal(
    call(store, "PUT", "notifications/preferences", {
      token,
      body: {
        channels_enabled: { in_app: true, email: "yes", slack: true, push: true },
        quiet_hours_enabled: true,
        quiet_start: "22:00",
        quiet_end: "08:00",
        timezone: "America/Mexico_City",
        bypass_critical_hitl: true,
      },
    }).status,
    422,
  );

  // Valid preferences save and persist
  const savedPrefRes = call(store, "PUT", "notifications/preferences", {
    token,
    body: {
      channels_enabled: { in_app: true, email: false, slack: true, push: true },
      quiet_hours_enabled: true,
      quiet_start: "22:00",
      quiet_end: "08:00",
      timezone: "America/Mexico_City",
      bypass_critical_hitl: true,
    },
  });
  assert.equal(savedPrefRes.status, 200);
  const savedPref = savedPrefRes.body as {
    channels_enabled: Record<string, boolean>;
    timezone: string;
    quiet_hours_enabled: boolean;
  };
  assert.equal(savedPref.channels_enabled.email, false);
  assert.equal(savedPref.timezone, "America/Mexico_City");
  assert.equal(savedPref.quiet_hours_enabled, true);

  // Register mobile device -> token masked; revoke -> deleted
  const rawToken = "ExponentPushToken[mobile-unit-secret-8899]";
  const regDevRes = call(store, "POST", "notifications/devices", {
    token,
    body: { platform: "expo", token: rawToken, device_name: "Pixel Guardia", app_version: "1.5.0" },
  });
  assert.equal(regDevRes.status, 201);
  const createdDev = regDevRes.body as { id: string; token_masked: string; token?: string };
  assert.equal(createdDev.token, undefined);
  assert.ok(!createdDev.token_masked.includes("mobile-unit-secret"));

  const listDevRes = call(store, "GET", "notifications/devices", { token });
  assert.equal(listDevRes.status, 200);
  assert.ok((listDevRes.body as { id: string }[]).some((d) => d.id === createdDev.id));

  assert.equal(call(store, "DELETE", `notifications/devices/${createdDev.id}`, { token }).status, 204);

  // Audit retention policy: defaults, strict validation (1..29 & bools rejected), RBAC 403, audit log
  const getRetRes = call(store, "GET", "audit/retention", { token });
  assert.equal(getRetRes.status, 200);
  assert.equal((getRetRes.body as { retention_days: number }).retention_days, 0);

  assert.equal(call(store, "PATCH", "audit/retention", { token, body: { retention_days: 15 } }).status, 422);
  assert.equal(call(store, "PATCH", "audit/retention", { token, body: { retention_days: true } }).status, 422);
  assert.equal(call(store, "PATCH", "audit/retention", { token, body: { retention_days: 3651 } }).status, 422);

  const patchRetRes = call(store, "PATCH", "audit/retention", {
    token,
    body: { retention_days: 90 },
  });
  assert.equal(patchRetRes.status, 200);
  assert.equal((patchRetRes.body as { auto_purge_enabled: boolean }).auto_purge_enabled, true);

  const retAuditRes = call(store, "GET", "audit/logs", {
    token,
    query: "action=audit.retention_updated",
  });
  assert.equal(retAuditRes.status, 200);
  assert.equal((retAuditRes.body as { total: number }).total, 1);

  // Non-admin (MEMBER) receives 403 on audit retention
  call(store, "POST", "orgs/members", {
    token,
    body: { email: "member3e@sistemautomata.com", role: "MEMBER" },
  });
  const memberLogin = call(store, "POST", "auth/login", {
    body: { email: "member3e@sistemautomata.com", password: "password123" },
  });
  const memberToken = (memberLogin.body as TokenPair).access_token;
  assert.equal(call(store, "GET", "audit/retention", { token: memberToken }).status, 403);
  assert.equal(
    call(store, "PATCH", "audit/retention", { token: memberToken, body: { retention_days: 90 } }).status,
    403,
  );
});

test("mock notifications/test enforces disabled channels and active quiet hours", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  const now = new Date();
  const startDt = new Date(now.getTime() - 3600_000);
  const endDt = new Date(now.getTime() + 3600_000);
  const fmt = (d: Date) =>
    `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;

  const putRes = call(store, "PUT", "notifications/preferences", {
    token,
    body: {
      channels_enabled: { in_app: true, email: false, slack: true, push: true },
      quiet_hours_enabled: true,
      quiet_start: fmt(startDt),
      quiet_end: fmt(endDt),
      timezone: "UTC",
      bypass_critical_hitl: true,
    },
  });
  assert.equal(putRes.status, 200);

  const testRes = call(store, "POST", "notifications/test", {
    token,
    query: "channels=in_app&channels=email&channels=push",
  });
  assert.equal(testRes.status, 200);
  const dispatched = (
    testRes.body as { dispatched: { channel: string; ok: boolean; detail: string | null }[] }
  ).dispatched;
  const byChannel = Object.fromEntries(dispatched.map((d) => [d.channel, d]));
  assert.equal(byChannel.in_app.ok, true);
  assert.equal(byChannel.in_app.detail, "quiet_hours_active");
  assert.equal(byChannel.email.ok, false);
  assert.equal(byChannel.email.detail, "channel_disabled");
  assert.equal(byChannel.push.ok, false);
  assert.equal(byChannel.push.detail, "quiet_hours_active");
});

test("sentinel config validates cooldown/booleans, enforces Linear gate, deduplicates cooldown, and enforces RBAC", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  // Defaults + strict validation
  const defRes = call(store, "GET", "orgs/sentinel/config", { token });
  assert.equal(defRes.status, 200);
  assert.equal((defRes.body as { enabled: boolean; cooldown_minutes: number }).enabled, false);
  assert.equal((defRes.body as { cooldown_minutes: number }).cooldown_minutes, 60);

  assert.equal(
    call(store, "PATCH", "orgs/sentinel/config", { token, body: { cooldown_minutes: 10 } }).status,
    422,
  );
  assert.equal(
    call(store, "PATCH", "orgs/sentinel/config", { token, body: { cooldown_minutes: true } }).status,
    422,
  );
  assert.equal(
    call(store, "PATCH", "orgs/sentinel/config", { token, body: { enabled: "yes" } }).status,
    422,
  );

  // Enable Sentinel + auto_launch_agent
  const patchRes = call(store, "PATCH", "orgs/sentinel/config", {
    token,
    body: {
      enabled: true,
      monitor_dlq: true,
      monitor_blocked_tasks: true,
      monitor_failed_runs: true,
      auto_launch_agent: true,
      cooldown_minutes: 30,
    },
  });
  assert.equal(patchRes.status, 200);
  assert.equal((patchRes.body as { auto_launch_agent: boolean }).auto_launch_agent, true);

  // Create a blocked human task (must NEVER auto-launch) and a blocked authorized agent task
  const humanBlocked = call(store, "POST", "tasks", {
    token,
    body: { title: "Bloqueada humana", status: "blocked", assignee_type: "human" },
  });
  assert.equal(humanBlocked.status, 201);
  const humanTaskId = (humanBlocked.body as Task).id;

  const agentUnauthorized = call(store, "POST", "tasks", {
    token,
    body: { title: "Agente sin etiqueta", status: "blocked", assignee_type: "agent" },
  });
  assert.equal(agentUnauthorized.status, 201);
  const unauthTaskId = (agentUnauthorized.body as Task).id;

  const agentAuthorized = call(store, "POST", "tasks", {
    token,
    body: { title: "Agente autorizado bloqueado", status: "blocked", assignee_type: "agent" },
  });
  assert.equal(agentAuthorized.status, 201);
  const authTaskId = (agentAuthorized.body as Task).id;
  call(store, "POST", `tasks/${authTaskId}/authorize-agent`, {
    token,
    query: "authorized=true",
  });

  // First run detects findings (seeded dead_letter + blocked tasks), alerts admins, and launches ONLY authTaskId
  const run1 = call(store, "POST", "orgs/sentinel/run", { token });
  assert.equal(run1.status, 200);
  const s1 = run1.body as {
    dlq_dead_letters: number;
    blocked_tasks: number;
    agents_launched: number;
    launched_task_ids: string[];
    alert_triggered: boolean;
    deduplicated_cooldown: boolean;
  };
  assert.ok(s1.dlq_dead_letters >= 1);
  assert.equal(s1.blocked_tasks, 3);
  assert.equal(s1.agents_launched, 1);
  assert.deepEqual(s1.launched_task_ids, [authTaskId]);
  assert.ok(!s1.launched_task_ids.includes(humanTaskId));
  assert.ok(!s1.launched_task_ids.includes(unauthTaskId));
  assert.equal(s1.alert_triggered, true);
  assert.equal(s1.deduplicated_cooldown, false);

  // Second run within cooldown_minutes deduplicates alert and skips already-active task
  const run2 = call(store, "POST", "orgs/sentinel/run", { token });
  assert.equal(run2.status, 200);
  const s2 = run2.body as {
    alert_triggered: boolean;
    deduplicated_cooldown: boolean;
    agents_launched: number;
  };
  assert.equal(s2.alert_triggered, false);
  assert.equal(s2.deduplicated_cooldown, true);
  assert.equal(s2.agents_launched, 0);

  // Non-admin receives 403
  call(store, "POST", "orgs/members", {
    token,
    body: { email: "member4a@sistemautomata.com", role: "MEMBER" },
  });
  const memberLogin = call(store, "POST", "auth/login", {
    body: { email: "member4a@sistemautomata.com", password: "password123" },
  });
  const memberToken = (memberLogin.body as TokenPair).access_token;
  assert.equal(call(store, "GET", "orgs/sentinel/config", { token: memberToken }).status, 403);
  assert.equal(
    call(store, "PATCH", "orgs/sentinel/config", { token: memberToken, body: { enabled: false } })
      .status,
    403,
  );
  assert.equal(call(store, "POST", "orgs/sentinel/run", { token: memberToken }).status, 403);
});

test("sentinel does not auto-launch healthy authorized agent tasks when no blocked or overdue tasks exist", () => {
  const store = createMockBackendStore();
  const loginRes = call(store, "POST", "auth/login", {
    body: { email: "admin@sistemautomata.com", password: "password123" },
  });
  const token = (loginRes.body as TokenPair).access_token;

  // Enable Sentinel with auto_launch_agent on a store that has only healthy open tasks
  assert.equal(
    call(store, "PATCH", "orgs/sentinel/config", {
      token,
      body: {
        enabled: true,
        monitor_dlq: false,
        monitor_blocked_tasks: true,
        monitor_failed_runs: false,
        auto_launch_agent: true,
        cooldown_minutes: 30,
      },
    }).status,
    200,
  );

  // Clear due_at on seeded tasks and ensure none are blocked
  for (const task of store.tasks.values()) {
    task.status = "todo";
    task.due_at = null;
  }

  const healthyAgent = call(store, "POST", "tasks", {
    token,
    body: { title: "Agente saludable todo", assignee_type: "agent" },
  });
  assert.equal(healthyAgent.status, 201);
  const healthyId = (healthyAgent.body as Task).id;
  call(store, "POST", `tasks/${healthyId}/authorize-agent`, {
    token,
    query: "authorized=true",
  });

  const run = call(store, "POST", "orgs/sentinel/run", { token });
  assert.equal(run.status, 200);
  const summary = run.body as {
    blocked_tasks: number;
    overdue_tasks: number;
    agents_launched: number;
    launched_task_ids: string[];
  };
  assert.equal(summary.blocked_tasks, 0);
  assert.equal(summary.overdue_tasks, 0);
  assert.equal(summary.agents_launched, 0);
  assert.deepEqual(summary.launched_task_ids, []);
});

