"""Integration tests: full API flows (auth, tasks, HITL, tenants, workflows)."""

import uuid
from unittest.mock import patch

from app.ai.agent_runtime import RuntimeDeps


class FakeLLM:
    """Deterministic planner/finalizer for integration tests."""

    def __init__(self, task_id: str):
        self.task_id = task_id

    async def complete(self, profile, *, system, messages, json_mode=False):
        from app.ai.llm_router import LLMResponse

        if "meticulous" in system:
            return LLMResponse(
                text=(
                    '{"steps": ['
                    '{"tool": "http_request", "args": {"method": "GET", "url": "https://example.com/api"}},'
                    f'{{"tool": "update_task", "args": {{"task_id": "{self.task_id}", "status": "in_progress"}}}}'
                    "]}"
                ),
                provider="openai",
                model="fake",
                usage={"input_tokens": 10, "output_tokens": 20},
            )
        return LLMResponse(
            text="Resumen: ejecutado",
            provider="openai",
            model="fake",
            usage={"input_tokens": 5, "output_tokens": 5},
        )


async def test_health(client) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_register_login_me(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    me = await client.get("/api/v1/auth/me", headers=auth)
    assert me.status_code == 200
    assert me.json()["email"] == tenant["email"]

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": tenant["email"], "password": "supersecret1"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    bad = await client.post(
        "/api/v1/auth/login",
        json={"email": tenant["email"], "password": "wrong-password"},
    )
    assert bad.status_code == 401


async def test_unauthenticated_requests_rejected(client) -> None:
    assert (await client.get("/api/v1/tasks")).status_code == 401
    assert (
        await client.get("/api/v1/tasks", headers={"Authorization": "Bearer garbage"})
    ).status_code == 401


async def test_task_crud_and_validation(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    created = await client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"title": "Preparar despliegue", "priority": "high", "assignee_type": "human"},
    )
    assert created.status_code == 201
    task = created.json()
    assert task["status"] == "todo"
    assert task["metadata"] == {}

    updated = await client.patch(
        f"/api/v1/tasks/{task['id']}", headers=auth, json={"status": "done"}
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "done"
    assert updated.json()["completed_at"] is not None

    listing = await client.get("/api/v1/tasks?status=done", headers=auth)
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    invalid = await client.post(
        "/api/v1/tasks", headers=auth, json={"title": "x", "priority": "ultra"}
    )
    assert invalid.status_code == 400


async def test_agent_gate_blocks_human_tasks(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    task = (
        await client.post(
            "/api/v1/tasks", headers=auth, json={"title": "Humana", "assignee_type": "human"}
        )
    ).json()
    response = await client.post("/api/v1/agents/runs", headers=auth, json={"task_id": task["id"]})
    assert response.status_code == 403
    assert "not authorized" in response.json()["detail"]


async def test_hitl_pause_reject_and_resume(tenant) -> None:
    """Full agent lifecycle: plan → HITL pause → reject → resume → review."""
    client, auth = tenant["client"], tenant["auth"]
    task = (
        await client.post(
            "/api/v1/tasks",
            headers=auth,
            json={
                "title": "Investigar incidencia",
                "description": "Revisar logs",
                "assignee_type": "agent",
                "agent_label_authorized": True,
            },
        )
    ).json()

    with patch("app.api.v1.agents._deps", return_value=RuntimeDeps(llm=FakeLLM(task["id"]))):
        started = await client.post("/api/v1/agents/runs", headers=auth, json={"task_id": task["id"]})
    assert started.status_code == 202
    run = started.json()
    assert run["status"] == "waiting_approval"
    run_id = run["id"]

    pending = await client.get("/api/v1/approvals?status=pending", headers=auth)
    assert pending.status_code == 200
    assert pending.json()["total"] == 1
    approval = pending.json()["items"][0]
    assert approval["payload"]["tool"] == "http_request"

    decided = await client.post(
        f"/api/v1/approvals/{approval['id']}/decide",
        headers=auth,
        json={"approve": False, "note": "URL no autorizada"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "rejected"

    final = (await client.get(f"/api/v1/agents/runs/{run_id}", headers=auth)).json()
    assert final["status"] == "succeeded"
    assert any("rejected_by_reviewer" in str(step["output"]) for step in final["steps"])
    # The remaining non-restricted step still executed:
    assert any(step["name"] == "update_task" for step in final["steps"])

    task_after = (await client.get("/api/v1/tasks", headers=auth)).json()["items"][0]
    assert task_after["status"] == "review"

    decided_twice = await client.post(
        f"/api/v1/approvals/{approval['id']}/decide",
        headers=auth,
        json={"approve": True},
    )
    assert decided_twice.status_code == 409


async def test_hitl_approve_executes_tool(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    task = (
        await client.post(
            "/api/v1/tasks",
            headers=auth,
            json={"title": "Con aprobación", "assignee_type": "agent", "agent_label_authorized": True},
        )
    ).json()

    with patch(
        "app.api.v1.agents._deps",
        return_value=RuntimeDeps(llm=FakeLLM(task["id"])),
    ):
        started = await client.post("/api/v1/agents/runs", headers=auth, json={"task_id": task["id"]})
    run_id = started.json()["id"]
    approval = (
        await client.get("/api/v1/approvals?status=pending", headers=auth)
    ).json()["items"][0]

    decided = await client.post(
        f"/api/v1/approvals/{approval['id']}/decide",
        headers=auth,
        json={"approve": True, "note": "ok"},
    )
    assert decided.status_code == 200

    final = (await client.get(f"/api/v1/agents/runs/{run_id}", headers=auth)).json()
    assert final["status"] == "succeeded"
    http_steps = [step for step in final["steps"] if step["name"] == "http_request"]
    assert http_steps, "approved tool must execute"


async def test_tenant_isolation_through_api(tenant, second_tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    await client.post("/api/v1/tasks", headers=auth, json={"title": "Privada"})
    other = await client.get("/api/v1/tasks", headers=second_tenant["auth"])
    assert other.json()["total"] == 0


async def test_workflow_from_template_and_run(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    created = await client.post("/api/v1/workflows/from-template/webhook_to_slack", headers=auth)
    assert created.status_code == 201
    workflow_id = created.json()["id"]

    started = await client.post(
        f"/api/v1/workflows/{workflow_id}/runs", headers=auth, json={"input": {"event_type": "deploy"}}
    )
    # The run executes inline; the slack node fails (no integration) but the
    # engine must still produce a structured result.
    assert started.status_code == 202
    body = started.json()
    assert body["status"] in ("succeeded", "failed")
    assert len(body["steps"]) == 3

    runs = await client.get(f"/api/v1/workflows/{workflow_id}/runs", headers=auth)
    assert runs.status_code == 200
    assert runs.json()["total"] >= 1


async def test_invalid_workflow_definition_rejected(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    bad = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={
            "name": "Ciclo",
            "definition": {
                "nodes": [{"id": "a", "type": "http"}, {"id": "b", "type": "http"}],
                "edges": [
                    {"source": "a", "target": "b"},
                    {"source": "b", "target": "a"},
                ],
            },
        },
    )
    assert bad.status_code == 422


async def test_integrations_vault_roundtrip(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    created = await client.post(
        "/api/v1/integrations",
        headers=auth,
        json={"provider": "linear", "name": "Linear main", "config": {"team": "OPS"}, "secret": "lin_api_secret_123"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["secret_masked"].endswith("_123")
    assert "lin_api_secret_123" not in body["secret_masked"]

    listed = (await client.get("/api/v1/integrations", headers=auth)).json()
    assert listed[0]["provider"] == "linear"

    dup = await client.post(
        "/api/v1/integrations",
        headers=auth,
        json={"provider": "linear", "name": "Linear main"},
    )
    assert dup.status_code == 409


async def test_notifications_inbox_and_mark_read(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    me = (await client.get("/api/v1/auth/me", headers=auth)).json()
    sent = await client.post(
        "/api/v1/notifications/send",
        headers=auth,
        json={"user_id": me["id"], "title": "Hola", "body": "Mundo", "channels": ["in_app"]},
    )
    assert sent.status_code == 202
    assert sent.json()["dispatched"][0]["ok"] is True

    inbox = await client.get("/api/v1/notifications", headers=auth)
    assert inbox.status_code == 200
    assert inbox.json()["total"] == 1
    assert inbox.json()["unread"] == 1

    marked = await client.post("/api/v1/notifications/read", headers=auth, json={"ids": []})
    assert marked.json()["updated"] == 1
    inbox_after = await client.get("/api/v1/notifications", headers=auth)
    assert inbox_after.json()["unread"] == 0


async def test_org_members_rbac(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    members = await client.get("/api/v1/orgs/members", headers=auth)
    assert members.status_code == 200
    assert members.json()[0]["role"] == "OWNER"

    # Invite requires an existing user
    missing = await client.post(
        "/api/v1/orgs/members",
        headers=auth,
        json={"email": f"ghost-{uuid.uuid4().hex[:6]}@nowhere.test", "role": "member"},
    )
    assert missing.status_code == 404

    current = await client.get("/api/v1/orgs/current", headers=auth)
    assert current.status_code == 200
