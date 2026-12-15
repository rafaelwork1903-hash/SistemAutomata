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
