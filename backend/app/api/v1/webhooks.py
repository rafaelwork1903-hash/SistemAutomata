"""Inbound webhooks — workflow triggers, Linear, Slack & GitHub synchronization.

These endpoints are unauthenticated by JWT (external systems call them);
every path authenticates via unguessable tokens or provider HMAC signatures.
Unexpected internal processing failures are persisted to the tenant-scoped
webhook DLQ (``webhook_deliveries``) for exponential-backoff retries.
"""

import hashlib
import hmac
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent_runtime import AgentRuntime, RuntimeDeps
from app.ai.tool_executor import OrgToolExecutor
from app.api.v1.events import publish_event
from app.core.config import settings
from app.db.models import (
    ActorType,
    Approval,
    ApprovalStatus,
    Integration,
    IntegrationStatus,
    Organization,
    Provider,
    RunStatus,
    Task,
    TaskStatus,
    WebhookDelivery,
    Workflow,
    WorkflowRun,
)
from app.db.session import get_db, set_rls_org
from app.services.approval_service import (
    ApprovalAlreadyDecided,
    ApprovalNotFound,
    ApprovalService,
)
from app.services.audit_service import record_audit
from app.services.billing_service import (
    BillingService,
    BillingUnavailableError,
    BillingValidationError,
    StripeSignatureError,
    resolve_stripe_event_org_id,
    verify_stripe_signature,
)
from app.services.task_orchestrator import TaskOrchestrator
from app.services.webhook_dlq import WebhookDLQService
from app.workers.arq_worker import enqueue_job
from app.workflows.dag_engine import DAGEngine
from app.workflows.node_executors import NodeExecutorRegistry, build_workflow_services

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

SLACK_TIMESTAMP_TOLERANCE_SECONDS = 300
_SAFE_HEADER_ALLOWLIST = frozenset(
    {"content-type", "user-agent", "x-github-event", "x-slack-request-timestamp"}
)


def _safe_headers(raw_headers: Any) -> dict[str, str]:
    """Keep only non-sensitive metadata headers; strip all signatures/secrets."""
    result: dict[str, str] = {}
    for key, value in dict(raw_headers or {}).items():
        lowered = str(key).lower()
        if lowered in _SAFE_HEADER_ALLOWLIST:
            result[lowered] = str(value)
    return result


async def _resolve_org_by_slug(session: AsyncSession, org_slug: str) -> Organization:
    org = (
        await session.execute(
            select(Organization).where(
                Organization.slug == org_slug,
                Organization.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    await set_rls_org(session, org.id)
    return org


async def _get_connected_integration(
    session: AsyncSession, org_id: uuid.UUID, provider: str
) -> Integration:
    integration = (
        await session.execute(
            select(Integration).where(
                Integration.org_id == org_id,
                Integration.provider == provider,
                Integration.status == IntegrationStatus.CONNECTED.value,
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"No connected {provider} integration"
        )
    return integration


def _verify_slack_signature(
    signing_secret: str | None,
    timestamp: str | None,
    body_bytes: bytes,
    signature: str | None,
    *,
    now: float | None = None,
) -> bool:
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - ts) > SLACK_TIMESTAMP_TOLERANCE_SECONDS:
        return False
    basestring = f"v0:{timestamp}:".encode() + body_bytes
    expected = "v0=" + hmac.new(signing_secret.encode(), basestring, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def _verify_github_signature(
    webhook_secret: str | None,
    body_bytes: bytes,
    signature: str | None,
) -> bool:
    if not webhook_secret or not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(webhook_secret.encode(), body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


async def _capture_dlq(
    session: AsyncSession,
    org_id: str | uuid.UUID,
    provider: str,
    event_type: str,
    endpoint_path: str,
    payload: dict[str, Any] | None,
    error: str | Exception,
    headers: Any = None,
    max_attempts: int = 5,
) -> WebhookDelivery | None:
    """Persist a failed webhook event to the DLQ and record an audit entry."""
    try:
        dlq = WebhookDLQService(session, org_id)
        delivery = await dlq.enqueue_failed(
            provider=provider,
            event_type=event_type,
            endpoint_path=endpoint_path,
            payload=payload or {},
            error=str(error)[:500],
            headers=_safe_headers(headers),
            max_attempts=max_attempts,
        )
        await record_audit(
            session,
            org_id=org_id,
            actor_type=ActorType.SYSTEM.value,
            action="webhook.captured_dlq",
            resource_type="webhook_delivery",
            resource_id=delivery.id,
            data={
                "provider": provider,
                "event_type": event_type,
                "endpoint": endpoint_path,
            },
        )
        return delivery
    except Exception as exc:  # noqa: BLE001 - DLQ capture must never crash webhook response
        logger.warning("DLQ capture failed for %s (%s): %s", provider, endpoint_path, exc)
        return None


# ------------------------------------------------------------------ handlers


async def _process_workflow_trigger(
    session: AsyncSession, workflow: Workflow, payload: dict[str, Any]
) -> dict[str, Any]:
    run = WorkflowRun(
        org_id=workflow.org_id,
        workflow_id=workflow.id,
        status=RunStatus.RUNNING.value,
        input=payload,
        started_at=datetime.now(UTC),
    )
    session.add(run)
    await session.flush()

    services = build_workflow_services(session, str(workflow.org_id), enqueue=enqueue_job)
    engine = DAGEngine(NodeExecutorRegistry(services))
    summary = await engine.execute(workflow.definition, payload)
    run.status = summary["status"]
    run.output = {"steps": summary["steps"]}
    run.finished_at = datetime.now(UTC)
    await session.flush()
    return {"run_id": str(run.id), "status": run.status}


async def _process_linear_payload(
    session: AsyncSession,
    org_id: uuid.UUID,
    integration: Integration,
    payload: dict[str, Any],
) -> dict[str, Any]:
    issue = payload.get("data") or {}
    issue_id = str(issue.get("id") or "")
    if not issue_id:
        return {"processed": 0}

    tasks = (
        await session.execute(
            select(Task).where(Task.linear_issue_id == issue_id, Task.org_id == org_id)
        )
    ).scalars().all()
    updated = 0
    state_name = str(issue.get("state", {}).get("name", "")).lower()
    mapping = {
        "done": "done",
        "completed": "done",
        "canceled": "cancelled",
        "cancelled": "cancelled",
    }
    ai_label_name = str((integration.config or {}).get("ai_label", "ai-agent")).lower()
    raw_labels = issue.get("labels")
    has_labels_payload = isinstance(raw_labels, list)
    label_names = (
        {str(lbl.get("name", "")).lower() for lbl in raw_labels if isinstance(lbl, dict)}
        if has_labels_payload
        else set()
    )
    for task in tasks:
        changed = False
        if state_name in mapping:
            task.status = mapping[state_name]
            if mapping[state_name] == "done" and task.completed_at is None:
                task.completed_at = datetime.now(UTC)
            changed = True
        if has_labels_payload:
            authorized = ai_label_name in label_names
            if task.agent_label_authorized != authorized:
                task.agent_label_authorized = authorized
                changed = True
        if changed:
            updated += 1
    await session.flush()
    return {"processed": updated}


async def _process_slack_command(
    session: AsyncSession,
    org: Organization,
    form_text: str,
) -> dict[str, Any]:
    form = parse_qs(form_text, keep_blank_values=True)
    text = (form.get("text") or [""])[0].strip()
    slack_user = (form.get("user_id") or ["slack"])[0]
    parts = text.split(maxsplit=1)
    subcommand = parts[0].lower() if parts else "help"
    argument = parts[1].strip() if len(parts) > 1 else ""

    if subcommand in ("", "help"):
        return {
            "response_type": "ephemeral",
            "text": (
                "Comandos `/automata`:\n"
                "• `/automata task <título>` — Crea tarea humana\n"
                "• `/automata agent <título>` — Crea tarea autorizada y lanza agente IA\n"
                "• `/automata status` — Resumen operativo de la organización"
            ),
        }

    if subcommand == "status":
        open_tasks = (
            await session.execute(
                select(func.count())
                .select_from(Task)
                .where(
                    Task.org_id == org.id,
                    Task.status.notin_([TaskStatus.DONE.value, TaskStatus.CANCELLED.value]),
                )
            )
        ).scalar_one()
        pending_approvals = (
            await session.execute(
                select(func.count())
                .select_from(Approval)
                .where(
                    Approval.org_id == org.id,
                    Approval.status == ApprovalStatus.PENDING.value,
                )
            )
        ).scalar_one()
        return {
            "response_type": "ephemeral",
            "text": f"📊 Estado `{org.name}`: {open_tasks} tareas abiertas, {pending_approvals} aprobaciones pendientes.",
        }

    if subcommand in ("task", "agent"):
        if not argument:
            return {"response_type": "ephemeral", "text": f"Uso: `/automata {subcommand} <título>`"}
        orchestrator = TaskOrchestrator(session, org.id)
        is_agent = subcommand == "agent"
        task = await orchestrator.create(
            {
                "title": argument[:300],
                "assignee_type": "agent" if is_agent else "human",
                "agent_label_authorized": is_agent,
                "metadata": {"source": "slack_command", "slack_user_id": slack_user},
            }
        )
        run_info = ""
        if is_agent:
            run = await orchestrator.start_agent_run(task.id, goal=argument)
            if settings.agent_execution_mode == "worker":
                await enqueue_job("agent_run_execute", org_id=str(org.id), run_id=str(run.id))
            else:
                executor = OrgToolExecutor(session, org.id)
                await AgentRuntime(session, RuntimeDeps(tool_executor=executor)).execute_run(
                    str(run.id)
                )
            run_info = f" (run `{str(run.id)[:8]}` -> {run.status})"

        await record_audit(
            session,
            org_id=org.id,
            actor_type=ActorType.SYSTEM.value,
            action="webhook.slack.command",
            resource_type="task",
            resource_id=task.id,
            data={"subcommand": subcommand, "slack_user": slack_user},
        )
        await session.flush()
        return {
            "response_type": "in_channel",
            "text": f"✅ Tarea creada ({'Agente IA' if is_agent else 'Humano'}): *{task.title}*{run_info}",
        }

    return {
        "response_type": "ephemeral",
        "text": f"Subcomando desconocido `{subcommand}`. Usa `/automata help`.",
    }


async def _process_slack_interaction(
    session: AsyncSession,
    org: Organization,
    payload: dict[str, Any],
) -> dict[str, Any]:
    slack_user = str(
        (payload.get("user") or {}).get("username")
        or (payload.get("user") or {}).get("id")
        or "slack"
    )
    actions = payload.get("actions") or []
    results: list[str] = []

    async def _enqueue_or_inline(name: str, **kwargs: Any) -> str | None:
        if name != "agent_resume":
            return None
        if settings.agent_execution_mode == "worker":
            job_id = await enqueue_job("agent_resume", **kwargs)
            if job_id is not None:
                return job_id
        executor = OrgToolExecutor(session, org.id)
        run = await AgentRuntime(session, RuntimeDeps(tool_executor=executor)).resume_run(
            kwargs["run_id"], approved=kwargs["approved"], decision_note=kwargs.get("note")
        )
        return f"inline:{run.status}"

    service = ApprovalService(session, org.id, enqueue=_enqueue_or_inline)
    for action in actions:
        action_id = str(action.get("action_id") or "")
        if action_id not in ("approve_action", "reject_action"):
            continue
        approval_id = str(action.get("value") or "")
        approve = action_id == "approve_action"
        try:
            approval = await service.decide(
                approval_id,
                decided_by=None,
                approve=approve,
                note=f"Decided from Slack by {slack_user}",
            )
            results.append(f"{approval.status}: {approval.title}")
        except (ApprovalNotFound, ValueError):
            results.append(f"not_found: {approval_id}")
        except ApprovalAlreadyDecided as exc:
            results.append(f"already_decided: {exc}")

    await record_audit(
        session,
        org_id=org.id,
        actor_type=ActorType.SYSTEM.value,
        action="webhook.slack.interaction",
        resource_type="approval",
        data={"slack_user": slack_user, "results": results},
    )
    await session.flush()
    return {
        "response_type": "in_channel",
        "text": " | ".join(results) if results else "Sin acciones procesadas.",
    }


async def _process_github_payload(
    session: AsyncSession,
    org: Organization,
    integration_id: uuid.UUID,
    event_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    action = str(payload.get("action") or "")
    repo_info = payload.get("repository") or {}
    full_name = str(repo_info.get("full_name") or "")
    owner, _, repo = full_name.partition("/")
    workflow_input: dict[str, Any] = {
        "source": "github",
        "event": event_name,
        "action": action,
        "owner": owner,
        "repo": repo,
    }
    created_task_id: str | None = None

    if event_name == "pull_request" and action in ("opened", "reopened", "synchronize"):
        pr = payload.get("pull_request") or {}
        workflow_input.update(
            {
                "pr_number": pr.get("number"),
                "pr_title": pr.get("title"),
                "url": pr.get("html_url"),
                "head_ref": ((pr.get("head") or {}).get("ref")),
            }
        )
    elif event_name == "workflow_run" and action == "completed":
        wf_run = payload.get("workflow_run") or {}
        conclusion = str(wf_run.get("conclusion") or "")
        workflow_input["conclusion"] = conclusion
        workflow_input["url"] = wf_run.get("html_url")
        if conclusion == "failure":
            task = await TaskOrchestrator(session, org.id).create(
                {
                    "title": f"CI fallido en {full_name or 'GitHub'}: {wf_run.get('name', 'workflow')}",
                    "description": f"Run URL: {wf_run.get('html_url', '')}",
                    "priority": "high",
                    "assignee_type": "human",
                    "metadata": {"source": "github_webhook", "event": event_name},
                }
            )
            created_task_id = str(task.id)

    triggered_runs: list[str] = []
    workflows = (
        await session.execute(
            select(Workflow).where(
                Workflow.org_id == org.id,
                Workflow.is_active.is_(True),
                Workflow.trigger_type == "webhook",
            )
        )
    ).scalars().all()
    services = build_workflow_services(session, str(org.id), enqueue=enqueue_job)
    engine = DAGEngine(NodeExecutorRegistry(services))
    for wf in workflows:
        nodes = (wf.definition or {}).get("nodes") or []
        matches = any(
            isinstance(n, dict)
            and n.get("type") == "webhook_trigger"
            and (n.get("config") or {}).get("source") == "github"
            for n in nodes
        )
        if not matches:
            continue
        wf_run_row = WorkflowRun(
            org_id=org.id,
            workflow_id=wf.id,
            status=RunStatus.RUNNING.value,
            input=workflow_input,
            started_at=datetime.now(UTC),
        )
        session.add(wf_run_row)
        await session.flush()
        try:
            summary = await engine.execute(wf.definition, workflow_input)
            wf_run_row.status = summary["status"]
            wf_run_row.output = {"steps": summary["steps"]}
        except Exception as exc:  # noqa: BLE001 - never crash webhook receiver
            wf_run_row.status = RunStatus.FAILED.value
            wf_run_row.error = str(exc)[:500]
        wf_run_row.finished_at = datetime.now(UTC)
        triggered_runs.append(str(wf_run_row.id))

    await record_audit(
        session,
        org_id=org.id,
        actor_type=ActorType.SYSTEM.value,
        action="webhook.github",
        resource_type="integration",
        resource_id=integration_id,
        data={"event": event_name, "action": action, "triggered_runs": len(triggered_runs)},
    )
    await publish_event(
        org.id,
        "github.webhook",
        {"event": event_name, "action": action, "task_id": created_task_id},
    )
    await session.flush()
    return {
        "event": event_name,
        "action": action,
        "created_task_id": created_task_id,
        "triggered_runs": triggered_runs,
    }


async def replay_webhook_delivery(
    session: AsyncSession,
    org_id: str | uuid.UUID,
    delivery: WebhookDelivery,
) -> None:
    """Replay a stored DLQ delivery inside an already RLS-bound tenant session."""
    org_uuid = uuid.UUID(str(org_id))
    org = await session.get(Organization, org_uuid)
    if org is None:
        raise LookupError(f"Organization {org_id} not found")

    provider = delivery.provider
    payload = dict(delivery.payload or {})

    if provider == "workflow":
        token = str(payload.get("token") or delivery.endpoint_path.rsplit("/", 1)[-1])
        workflow = (
            await session.execute(
                select(Workflow).where(Workflow.org_id == org_uuid, Workflow.webhook_token == token)
            )
        ).scalar_one_or_none()
        if workflow is None or not workflow.is_active:
            raise LookupError("Workflow no longer exists or is inactive")
        inner_payload = payload.get("payload") if "payload" in payload else payload
        await _process_workflow_trigger(session, workflow, dict(inner_payload or {}))
        return

    if provider == "linear":
        integration = await _get_connected_integration(session, org_uuid, Provider.LINEAR.value)
        await _process_linear_payload(session, org_uuid, integration, payload)
        return

    if provider == "slack":
        if delivery.event_type == "interaction":
            inner = payload.get("interaction")
            if isinstance(inner, dict):
                await _process_slack_interaction(session, org, inner)
            else:
                await _process_slack_interaction(session, org, payload)
        else:
            raw_form = str(payload.get("raw_form") or "")
            await _process_slack_command(session, org, raw_form)
        return

    if provider == "github":
        integration = await _get_connected_integration(session, org_uuid, Provider.GITHUB.value)
        event_name = (
            (delivery.headers or {}).get("x-github-event") or delivery.event_type or "ping"
        )
        await _process_github_payload(session, org, integration.id, event_name, payload)
        return

    if provider == "stripe":
        service = BillingService(session, org_uuid)
        await service.handle_stripe_webhook_event(
            payload,
            resolved_org_id=org_uuid,
            commit=False,
        )
        return

    raise ValueError(f"Unknown webhook provider {provider!r}")


# ------------------------------------------------------------------ routes


@router.post("/workflow/{token}", status_code=status.HTTP_202_ACCEPTED)
async def trigger_workflow(
    token: str, request: Request, session: AsyncSession = Depends(get_db)
) -> dict:
    """Public webhook entry: fires the workflow carrying this token."""
    workflow = (
        await session.execute(select(Workflow).where(Workflow.webhook_token == token))
    ).scalar_one_or_none()
    if workflow is None or not workflow.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown webhook")

    try:
        payload: dict = await request.json()
    except ValueError:
        payload = {}

    org_id = workflow.org_id
    workflow_id = workflow.id
    await set_rls_org(session, org_id)
    try:
        result = await _process_workflow_trigger(session, workflow, payload)
        await session.commit()
        return result
    except Exception as exc:  # noqa: BLE001 - webhook must answer and capture to DLQ
        await session.rollback()
        await set_rls_org(session, org_id)
        failed_run = WorkflowRun(
            org_id=org_id,
            workflow_id=workflow_id,
            status=RunStatus.FAILED.value,
            input=payload,
            error=str(exc)[:500],
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
        session.add(failed_run)
        await session.flush()
        await _capture_dlq(
            session,
            org_id,
            "workflow",
            "trigger_workflow",
            request.url.path,
            {"token": token, "payload": payload},
            exc,
            headers=request.headers,
        )
        await session.commit()
        return {"run_id": str(failed_run.id), "status": failed_run.status}


@router.post("/linear", status_code=status.HTTP_202_ACCEPTED)
async def linear_webhook(request: Request, session: AsyncSession = Depends(get_db)) -> dict:
    """Linear webhook: sync issue state & AI-label authorization onto linked tasks."""
    org_header = request.headers.get("x-sistemautomata-org")
    if not org_header:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing org header")
    try:
        org_id = uuid.UUID(org_header)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid org header"
        ) from exc

    await set_rls_org(session, org_id)
    integration = (
        await session.execute(
            select(Integration).where(
                Integration.org_id == org_id,
                Integration.provider == "linear",
                Integration.status == "connected",
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No Linear integration")

    secret = (integration.config or {}).get("webhook_secret")
    if secret:
        signature = request.headers.get("x-linear-signature", "")
        body = await request.body()
        expected = hmac.new(secret.encode(), body, "sha256").hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature"
            )

    try:
        payload: dict = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON") from exc

    try:
        result = await _process_linear_payload(session, org_id, integration, payload)
        await session.commit()
        return result
    except HTTPException:
        raise
    except Exception as exc:
        await session.rollback()
        await set_rls_org(session, org_id)
        await _capture_dlq(
            session,
            org_id,
            "linear",
            "issue_sync",
            request.url.path,
            payload,
            exc,
            headers=request.headers,
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook processing failed; event captured in DLQ",
        ) from exc


@router.post("/slack/commands/{org_slug}")
async def slack_slash_command(
    org_slug: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Handle Slack ``/automata`` slash commands with HMAC signature verification."""
    org = await _resolve_org_by_slug(session, org_slug)
    org_id = org.id
    integration = await _get_connected_integration(session, org_id, Provider.SLACK.value)

    body = await request.body()
    secret = (integration.config or {}).get("signing_secret")
    if not _verify_slack_signature(
        secret,
        request.headers.get("x-slack-request-timestamp"),
        body,
        request.headers.get("x-slack-signature"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Slack signature"
        )

    form_text = body.decode("utf-8", errors="replace")
    try:
        result = await _process_slack_command(session, org, form_text)
        await session.commit()
        return result
    except HTTPException:
        raise
    except Exception as exc:
        await session.rollback()
        await set_rls_org(session, org_id)
        await _capture_dlq(
            session,
            org_id,
            "slack",
            "command",
            request.url.path,
            {"raw_form": form_text},
            exc,
            headers=request.headers,
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook processing failed; event captured in DLQ",
        ) from exc


@router.post("/slack/interactions/{org_slug}")
async def slack_interactions(
    org_slug: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Handle interactive Slack approval buttons (``approve_action`` / ``reject_action``)."""
    org = await _resolve_org_by_slug(session, org_slug)
    org_id = org.id
    integration = await _get_connected_integration(session, org_id, Provider.SLACK.value)

    body = await request.body()
    secret = (integration.config or {}).get("signing_secret")
    if not _verify_slack_signature(
        secret,
        request.headers.get("x-slack-request-timestamp"),
        body,
        request.headers.get("x-slack-signature"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Slack signature"
        )

    form = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    raw_payload = (form.get("payload") or ["{}"])[0]
    try:
        payload = json.loads(raw_payload)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid interaction payload"
        ) from exc

    try:
        result = await _process_slack_interaction(session, org, payload)
        await session.commit()
        return result
    except HTTPException:
        raise
    except Exception as exc:
        await session.rollback()
        await set_rls_org(session, org_id)
        await _capture_dlq(
            session,
            org_id,
            "slack",
            "interaction",
            request.url.path,
            {"interaction": payload},
            exc,
            headers=request.headers,
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook processing failed; event captured in DLQ",
        ) from exc


@router.post("/github/{org_slug}", status_code=status.HTTP_202_ACCEPTED)
async def github_webhook(
    org_slug: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """GitHub webhook receiver (``pull_request``, ``workflow_run``) with HMAC-SHA256."""
    org = await _resolve_org_by_slug(session, org_slug)
    org_id = org.id
    integration = await _get_connected_integration(session, org_id, Provider.GITHUB.value)
    integration_id = integration.id

    body = await request.body()
    secret = (integration.config or {}).get("webhook_secret")
    if not _verify_github_signature(secret, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid GitHub signature"
        )

    try:
        payload: dict[str, Any] = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON") from exc

    event_name = request.headers.get("x-github-event", "ping")
    try:
        result = await _process_github_payload(session, org, integration_id, event_name, payload)
        await session.commit()
        return result
    except HTTPException:
        raise
    except Exception as exc:
        await session.rollback()
        await set_rls_org(session, org_id)
        await _capture_dlq(
            session,
            org_id,
            "github",
            event_name,
            request.url.path,
            payload,
            exc,
            headers=request.headers,
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook processing failed; event captured in DLQ",
        ) from exc


@router.post("/stripe")
async def stripe_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Signed public Stripe webhook receiver synchronizing plan, quotas, and subscriptions."""
    body = await request.body()
    try:
        verify_stripe_signature(body, request.headers.get("stripe-signature"))
    except BillingUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except StripeSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)
        ) from exc

    try:
        payload: dict[str, Any] = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON"
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Stripe event payload"
        )

    event_name = str(payload.get("type") or "unknown")
    # INC-013: resolve and cache scalar org_id BEFORE entering try/rollback blocks.
    resolved_org_id = await resolve_stripe_event_org_id(session, payload)
    try:
        service = BillingService(session, resolved_org_id)
        return await service.handle_stripe_webhook_event(
            payload,
            resolved_org_id=resolved_org_id,
        )
    except BillingValidationError as exc:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except HTTPException:
        await session.rollback()
        raise
    except Exception as exc:
        await session.rollback()
        if resolved_org_id is not None:
            await set_rls_org(session, resolved_org_id)
            await _capture_dlq(
                session,
                resolved_org_id,
                "stripe",
                event_name,
                request.url.path,
                payload,
                exc,
                headers=request.headers,
            )
            await session.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stripe webhook processing failed",
        ) from exc


__all__ = [
    "_capture_dlq",
    "_verify_github_signature",
    "_verify_slack_signature",
    "replay_webhook_delivery",
    "router",
]
