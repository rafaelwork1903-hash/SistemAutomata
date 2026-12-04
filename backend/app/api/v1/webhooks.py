"""Inbound webhooks — workflow triggers and Linear issue synchronization.

These endpoints are unauthenticated by design (external systems call them);
every path authenticates via unguessable tokens instead.
"""

import hmac
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Integration, RunStatus, Task, Workflow, WorkflowRun
from app.db.session import get_db, set_rls_org
from app.workflows.dag_engine import DAGEngine
from app.workflows.node_executors import NodeExecutorRegistry, WorkflowServices

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/workflow/{token}", status_code=status.HTTP_202_ACCEPTED)
async def trigger_workflow(token: str, request: Request, session: AsyncSession = Depends(get_db)) -> dict:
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

    await set_rls_org(session, workflow.org_id)
    run = WorkflowRun(
        org_id=workflow.org_id,
        workflow_id=workflow.id,
        status=RunStatus.RUNNING.value,
        input=payload,
        started_at=datetime.now(UTC),
    )
    session.add(run)
    await session.flush()

    services = WorkflowServices(org_id=str(workflow.org_id), extra={"session": session})
    engine = DAGEngine(NodeExecutorRegistry(services))
    try:
        summary = await engine.execute(workflow.definition, payload)
    except Exception as exc:  # noqa: BLE001 - webhook must answer, not crash
        run.status = RunStatus.FAILED.value
        run.error = str(exc)[:500]
        run.finished_at = datetime.now(UTC)
        await session.commit()
        return {"run_id": str(run.id), "status": run.status}

    run.status = summary["status"]
    run.output = {"steps": summary["steps"]}
    run.finished_at = datetime.now(UTC)
    await session.commit()
    return {"run_id": str(run.id), "status": run.status}


@router.post("/linear", status_code=status.HTTP_202_ACCEPTED)
async def linear_webhook(request: Request, session: AsyncSession = Depends(get_db)) -> dict:
    """Linear webhook: sync issue state & AI-label authorization onto linked tasks.

    The org is resolved from the ``X-SistemAutomata-Org`` header (configured
    in the Linear webhook settings) and verified with the org's Linear
    integration webhook secret (``X-Linear-Signature`` HMAC, when set).
    """
    org_header = request.headers.get("x-sistemautomata-org")
    if not org_header:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing org header")
    try:
        org_id = uuid.UUID(org_header)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid org header") from exc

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
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")

    try:
        payload: dict = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON") from exc

    issue = payload.get("data") or {}
    issue_id = str(issue.get("id") or "")
    if not issue_id:
        return {"processed": 0}

    tasks = (
        await session.execute(select(Task).where(Task.linear_issue_id == issue_id, Task.org_id == org_id))
    ).scalars().all()
    updated = 0
    state_name = str(issue.get("state", {}).get("name", "")).lower()
    mapping = {"done": "done", "completed": "done", "canceled": "cancelled", "cancelled": "cancelled"}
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
    await session.commit()
    return {"processed": updated}


__all__ = ["router"]
