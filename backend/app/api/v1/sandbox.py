"""Ephemeral Docker sandbox endpoints (admin-only, RLS + explicit org_id)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import select

from app.api.deps import TenantContext, require_admin
from app.core.crypto import VaultError, decrypt_secret, extract_access_token
from app.core.observability import metrics_registry
from app.db.models import Integration, IntegrationStatus, Provider
from app.schemas.sandbox import SandboxExecRequest, SandboxRunList, SandboxRunRead
from app.services.quota_service import QuotaExceededError, QuotaService
from app.services.sandbox_service import (
    SandboxError,
    SandboxRunNotFound,
    SandboxService,
    SandboxUnavailableError,
    SandboxValidationError,
)

router = APIRouter(prefix="/sandbox", tags=["sandbox"])


async def _resolve_org_github_token(context: TenantContext) -> str | None:
    stmt = (
        select(Integration)
        .where(
            Integration.org_id == context.org_id,
            Integration.provider == Provider.GITHUB.value,
            Integration.status == IntegrationStatus.CONNECTED.value,
        )
        .order_by(Integration.created_at.asc())
        .limit(1)
    )
    integration = (await context.session.execute(stmt)).scalar_one_or_none()
    if integration is None or not integration.secret_envelope:
        return None
    try:
        plaintext = decrypt_secret(str(context.org_id), integration.secret_envelope)
    except VaultError:
        return None
    token = extract_access_token(plaintext)
    return token or None


@router.get("/runs", response_model=SandboxRunList)
async def list_sandbox_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    context: TenantContext = Depends(require_admin),
) -> SandboxRunList:
    """List sandbox execution runs for the active organization (admin only)."""
    service = SandboxService(context.session, context.org_id)
    items, total = await service.list_runs(status=status_filter, offset=offset, limit=limit)
    return SandboxRunList(
        items=[SandboxRunRead.model_validate(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.post("/exec", response_model=SandboxRunRead, status_code=status.HTTP_200_OK)
async def execute_sandbox(
    payload: SandboxExecRequest,
    context: TenantContext = Depends(require_admin),
) -> SandboxRunRead:
    """Execute commands (and optional HTTPS repo clone) inside an ephemeral Docker sandbox."""
    try:
        await QuotaService(context.session, context.org_id).check_quota(
            context.org_id, "sandbox_runs"
        )
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc

    github_token: str | None = None
    if payload.repo_url and payload.use_github_token:
        github_token = await _resolve_org_github_token(context)

    service = SandboxService(context.session, context.org_id)
    try:
        run = await service.execute_in_sandbox(
            context.org_id,
            repo_url=payload.repo_url,
            ref=payload.ref,
            commands=payload.commands,
            github_token=github_token,
            timeout_seconds=payload.timeout_seconds,
            actor_user_id=context.user_id,
            task_id=payload.task_id,
            agent_run_id=payload.agent_run_id,
        )
    except SandboxValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SandboxUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except SandboxError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    metrics_registry.record_sandbox_run(run.status)
    return SandboxRunRead.model_validate(run)


@router.get("/runs/{run_id}", response_model=SandboxRunRead)
async def get_sandbox_run(
    run_id: uuid.UUID = Path(...),
    context: TenantContext = Depends(require_admin),
) -> SandboxRunRead:
    """Fetch details and truncated logs for one sandbox run in this organization."""
    service = SandboxService(context.session, context.org_id)
    try:
        run = await service.get_run(run_id)
    except SandboxRunNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return SandboxRunRead.model_validate(run)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sandbox_run(
    run_id: uuid.UUID = Path(...),
    context: TenantContext = Depends(require_admin),
) -> None:
    """Delete a sandbox run record (cleaning up any active container first)."""
    service = SandboxService(context.session, context.org_id)
    try:
        await service.delete_run(run_id, actor_user_id=context.user_id)
    except SandboxRunNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


__all__ = ["router"]
