"""Integration endpoints — connector credentials (vault-encrypted) + health test."""

import time
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.ai.mcp_bridge import MCPBridge, MCPError
from app.api.deps import TenantContext, get_tenant_context, require_admin
from app.connectors import ConnectorContext, ConnectorError, WebPushConnector, get_connector
from app.core.crypto import encrypt_secret
from app.db.models import PROVIDERS, Integration, IntegrationStatus
from app.schemas import IntegrationCreate, IntegrationRead, IntegrationTestResult, IntegrationUpdate
from app.services.audit_service import record_audit

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("", response_model=list[IntegrationRead])
async def list_integrations(
    provider: str | None = Query(default=None),
    context: TenantContext = Depends(get_tenant_context),
) -> list[IntegrationRead]:
    query = select(Integration).where(Integration.org_id == context.org_id)
    if provider:
        query = query.where(Integration.provider == provider)
    result = await context.session.execute(query.order_by(Integration.created_at.asc()))
    return [IntegrationRead.from_integration(integration) for integration in result.scalars()]


@router.post("", response_model=IntegrationRead, status_code=status.HTTP_201_CREATED)
async def create_integration(
    payload: IntegrationCreate,
    context: TenantContext = Depends(require_admin),
) -> IntegrationRead:
    if payload.provider not in PROVIDERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown provider")
    existing = (
        await context.session.execute(
            select(Integration).where(
                Integration.org_id == context.org_id, Integration.name == payload.name
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Integration name already exists")

    integration = Integration(
        org_id=context.org_id,
        provider=payload.provider,
        name=payload.name,
        config=payload.config,
        secret_envelope=encrypt_secret(str(context.org_id), payload.secret) if payload.secret else None,
        created_by=context.user_id,
    )
    context.session.add(integration)
    await context.session.flush()
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="integration.created",
        resource_type="integration",
        resource_id=integration.id,
        data={"provider": integration.provider, "name": integration.name},
    )
    return IntegrationRead.from_integration(integration)


@router.patch("/{integration_id}", response_model=IntegrationRead)
async def update_integration(
    integration_id: uuid.UUID,
    payload: IntegrationUpdate,
    context: TenantContext = Depends(require_admin),
) -> IntegrationRead:
    integration = await context.session.get(Integration, integration_id)
    if integration is None or integration.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    if payload.config is not None:
        integration.config = {**integration.config, **payload.config}
    if payload.secret is not None:
        integration.secret_envelope = encrypt_secret(str(context.org_id), payload.secret)
    if payload.status is not None:
        normalized_status = payload.status.lower()
        valid_statuses = {item.value for item in IntegrationStatus}
        if normalized_status not in valid_statuses:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown status")
        integration.status = normalized_status
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="integration.updated",
        resource_type="integration",
        resource_id=integration.id,
        data={
            "provider": integration.provider,
            "status": integration.status,
            "secret_rotated": payload.secret is not None,
        },
    )
    return IntegrationRead.from_integration(integration)


@router.delete("/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    integration_id: uuid.UUID,
    context: TenantContext = Depends(require_admin),
) -> None:
    integration = await context.session.get(Integration, integration_id)
    if integration is None or integration.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="integration.deleted",
        resource_type="integration",
        resource_id=integration.id,
        data={"provider": integration.provider, "name": integration.name},
    )
    await context.session.delete(integration)


@router.post("/{integration_id}/test", response_model=IntegrationTestResult)
async def test_integration(
    integration_id: uuid.UUID,
    context: TenantContext = Depends(get_tenant_context),
) -> IntegrationTestResult:
    """Run the connector's health check against the stored credential."""
    integration = await context.session.get(Integration, integration_id)
    if integration is None or integration.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Integration not found")

    started = time.monotonic()
    connector_context = ConnectorContext(
        org_id=str(context.org_id),
        provider=integration.provider,
        config=integration.config or {},
        secret_envelope=integration.secret_envelope,
    )

    if integration.provider == "mcp":
        try:
            bridge = MCPBridge(str(context.org_id), integration.config or {})
            tools = await bridge.list_tools()
            latency = int((time.monotonic() - started) * 1000)
            integration.last_checked_at = datetime.now(UTC)
            integration.status = IntegrationStatus.CONNECTED.value
            integration.last_error = None
            return IntegrationTestResult(
                ok=True, detail=f"{len(tools)} tools discovered", latency_ms=latency
            )
        except MCPError as exc:
            integration.last_checked_at = datetime.now(UTC)
            integration.status = IntegrationStatus.ERROR.value
            integration.last_error = str(exc)
            return IntegrationTestResult(ok=False, detail=str(exc))

    if integration.provider == "webpush":
        connector = WebPushConnector(connector_context)
        result = await connector.health_check()
        latency = int((time.monotonic() - started) * 1000)
        integration.last_checked_at = datetime.now(UTC)
        detail = result.error or (None if result.ok else "Web Push VAPID keys not configured")
        if result.ok:
            integration.status = IntegrationStatus.CONNECTED.value
            integration.last_error = None
        else:
            integration.status = IntegrationStatus.ERROR.value
            integration.last_error = detail
        return IntegrationTestResult(ok=result.ok, detail=detail, latency_ms=latency)

    try:
        connector = get_connector(integration.provider, connector_context)
    except ConnectorError as exc:
        integration.status = IntegrationStatus.ERROR.value
        integration.last_error = str(exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        result = await connector.health_check()
        latency = int((time.monotonic() - started) * 1000)
        integration.last_checked_at = datetime.now(UTC)
        if result.ok:
            integration.status = IntegrationStatus.CONNECTED.value
            integration.last_error = None
        else:
            integration.status = IntegrationStatus.ERROR.value
            integration.last_error = result.error
        return IntegrationTestResult(ok=result.ok, detail=result.error, latency_ms=latency)
    except ConnectorError as exc:
        integration.last_checked_at = datetime.now(UTC)
        integration.status = IntegrationStatus.ERROR.value
        integration.last_error = str(exc)
        return IntegrationTestResult(ok=False, detail=str(exc))
    finally:
        await connector.close()


__all__ = ["router"]
