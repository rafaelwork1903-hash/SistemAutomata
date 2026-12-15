"""Fase 2C E2E coverage: Sandbox RBAC, persistence, AuditLog, token masking, 503 & RLS."""

from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.core.crypto import encrypt_secret
from app.core.security import create_access_token
from app.db.models import AuditLog, Integration, Membership, SandboxRun, User
from app.db.session import tenant_session
from app.services.sandbox_service import SandboxExecutionResult


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase2c.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase2C {role}",
        is_active=True,
    )
    async with tenant_session(org_id) as session:
        session.add(user)
        await session.flush()
        session.add(
            Membership(
                org_id=uuid.UUID(org_id),
                user_id=user.id,
                role=role,
                is_default=False,
            )
        )
        await session.flush()
        user_id = str(user.id)
    token = create_access_token(user_id, org_id, role)
    return {"Authorization": f"Bearer {token}"}, user_id


async def test_sandbox_endpoints_enforce_rbac(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")
    fake_id = str(uuid.uuid4())

    for forbidden_auth in (member_auth, viewer_auth):
        assert (await client.get("/api/v1/sandbox/runs", headers=forbidden_auth)).status_code == 403
        assert (
            await client.post(
                "/api/v1/sandbox/exec",
                headers=forbidden_auth,
                json={"commands": ["echo hi"]},
            )
        ).status_code == 403
        assert (
            await client.get(f"/api/v1/sandbox/runs/{fake_id}", headers=forbidden_auth)
        ).status_code == 403
        assert (
            await client.delete(f"/api/v1/sandbox/runs/{fake_id}", headers=forbidden_auth)
        ).status_code == 403

    for allowed_auth in (admin_auth, owner_auth):
        resp = await client.get("/api/v1/sandbox/runs", headers=allowed_auth)
        assert resp.status_code == 200
        assert "items" in resp.json()


async def test_sandbox_exec_returns_503_when_disabled(tenant) -> None:
    with patch("app.services.sandbox_service.settings.sandbox_enabled", False):
        resp = await tenant["client"].post(
            "/api/v1/sandbox/exec",
            headers=tenant["auth"],
            json={"commands": ["python --version"]},
        )
    assert resp.status_code == 503


async def test_sandbox_exec_persists_run_audit_and_masks_github_token(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    raw_token = "gho_super_secret_fase2c_token_987"
    envelope = encrypt_secret(
        tenant["org_id"],
        json.dumps({"access_token": raw_token, "token_type": "bearer"}),
    )
    async with tenant_session(tenant["org_id"]) as session:
        session.add(
            Integration(
                org_id=uuid.UUID(tenant["org_id"]),
                provider="github",
                name="GitHub Sandbox OAuth",
                config={"auth_mode": "oauth2"},
                secret_envelope=envelope,
                status="connected",
            )
        )
        await session.flush()

    captured_env: dict[str, str] = {}

    async def _fake_docker_run(**kwargs) -> SandboxExecutionResult:
        captured_env.update(kwargs.get("env") or {})
        return SandboxExecutionResult(
            exit_code=0,
            stdout=f"Cloning with {raw_token}\n3 tests passed",
            stderr=f"warning header={raw_token}",
            duration_ms=112,
        )

    with (
        patch.multiple(
            "app.services.sandbox_service.settings",
            sandbox_enabled=True,
            sandbox_image="python:3.12-slim",
            sandbox_max_output_bytes=65536,
        ),
        patch(
            "app.services.sandbox_service.DockerSandboxRunner.run",
            new=AsyncMock(side_effect=_fake_docker_run),
        ),
        patch(
            "app.services.sandbox_service.DockerSandboxRunner.cleanup",
            new=AsyncMock(),
        ),
    ):
        exec_resp = await client.post(
            "/api/v1/sandbox/exec",
            headers=auth,
            json={
                "repo_url": "https://github.com/acme/sistemautomata.git",
                "ref": "main",
                "commands": ["ruff check .", "pytest -q"],
            },
        )

    assert exec_resp.status_code == 200, exec_resp.text
    body = exec_resp.json()
    assert body["status"] == "succeeded"
    assert body["exit_code"] == 0
    assert captured_env.get("GITHUB_TOKEN") == raw_token
    assert raw_token not in exec_resp.text
    assert "***REDACTED***" in body["stdout"]
    assert "***REDACTED***" in body["stderr"]

    run_id = uuid.UUID(body["id"])

    async with tenant_session(tenant["org_id"]) as session:
        stored = await session.get(SandboxRun, run_id)
        assert stored is not None
        assert stored.org_id == uuid.UUID(tenant["org_id"])
        assert raw_token not in stored.stdout
        assert raw_token not in stored.stderr
        assert raw_token not in (stored.repo_url or "")

        audit_logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.action == "sandbox.executed",
                    AuditLog.resource_id == str(run_id),
                )
            )
        ).scalars().all()
        assert len(audit_logs) == 1
        assert str(audit_logs[0].actor_user_id) == tenant["user_id"]
        assert raw_token not in json.dumps(audit_logs[0].data)

    get_resp = await client.get(f"/api/v1/sandbox/runs/{run_id}", headers=auth)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == str(run_id)
    assert raw_token not in get_resp.text

    del_resp = await client.delete(f"/api/v1/sandbox/runs/{run_id}", headers=auth)
    assert del_resp.status_code == 204

    after_del = await client.get(f"/api/v1/sandbox/runs/{run_id}", headers=auth)
    assert after_del.status_code == 404

    async with tenant_session(tenant["org_id"]) as session:
        del_logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.action == "sandbox.deleted",
                    AuditLog.resource_id == str(run_id),
                )
            )
        ).scalars().all()
        assert len(del_logs) == 1


async def test_sandbox_runs_are_rls_isolated_between_tenants(
    tenant, second_tenant
) -> None:
    with (
        patch("app.services.sandbox_service.settings.sandbox_enabled", True),
        patch(
            "app.services.sandbox_service.DockerSandboxRunner.run",
            new=AsyncMock(
                return_value=SandboxExecutionResult(exit_code=0, stdout="ok", stderr="", duration_ms=15)
            ),
        ),
        patch(
            "app.services.sandbox_service.DockerSandboxRunner.cleanup",
            new=AsyncMock(),
        ),
    ):
        resp = await tenant["client"].post(
            "/api/v1/sandbox/exec",
            headers=tenant["auth"],
            json={"commands": ["echo isolated"]},
        )
    assert resp.status_code == 200
    run_id = resp.json()["id"]

    other_list = await second_tenant["client"].get(
        "/api/v1/sandbox/runs", headers=second_tenant["auth"]
    )
    assert other_list.status_code == 200
    assert all(item["id"] != run_id for item in other_list.json()["items"])

    other_get = await second_tenant["client"].get(
        f"/api/v1/sandbox/runs/{run_id}", headers=second_tenant["auth"]
    )
    assert other_get.status_code == 404

    other_del = await second_tenant["client"].delete(
        f"/api/v1/sandbox/runs/{run_id}", headers=second_tenant["auth"]
    )
    assert other_del.status_code == 404
