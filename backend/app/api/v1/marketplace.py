"""Internal Workflow Marketplace endpoints (/api/v1/marketplace)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import TenantContext, get_tenant_context, require_admin, require_member
from app.core.rbac import Role, role_at_least
from app.schemas.marketplace import (
    MarketplaceExportBundle,
    MarketplaceImportRequest,
    MarketplaceInstallRequest,
    MarketplacePublishFromWorkflowRequest,
    MarketplaceTemplateCreate,
    MarketplaceTemplateRead,
    MarketplaceTemplateUpdate,
)
from app.schemas.workflow import WorkflowRead
from app.services.marketplace_service import (
    MarketplaceConflictError,
    MarketplaceForbiddenError,
    MarketplaceNotFoundError,
    MarketplaceService,
    MarketplaceValidationError,
)
from app.services.quota_service import QuotaExceededError

router = APIRouter(prefix="/marketplace", tags=["marketplace"])


def _handle_marketplace_error(exc: Exception) -> HTTPException:
    if isinstance(exc, MarketplaceNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, MarketplaceConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, MarketplaceForbiddenError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, MarketplaceValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if isinstance(exc, QuotaExceededError):
        return HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/templates", response_model=list[MarketplaceTemplateRead])
async def list_marketplace_templates(
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    source: str = Query(default="all"),
    include_unpublished: bool = Query(default=False),
    context: TenantContext = Depends(get_tenant_context),
) -> list[MarketplaceTemplateRead]:
    """List unified system and organization templates (only ADMIN/OWNER may view drafts)."""
    if include_unpublished and not role_at_least(context.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only ADMIN or OWNER may inspect unpublished templates",
        )
    service = MarketplaceService(context.session, context.org_id)
    try:
        items = await service.list_templates(
            context.org_id,
            category=category,
            search=search,
            source=source,
            include_unpublished=include_unpublished,
        )
    except MarketplaceValidationError as exc:
        raise _handle_marketplace_error(exc) from exc
    return [MarketplaceTemplateRead.model_validate(item) for item in items]


@router.get("/templates/{template_ref}", response_model=MarketplaceTemplateRead)
async def get_marketplace_template(
    template_ref: str,
    context: TenantContext = Depends(get_tenant_context),
) -> MarketplaceTemplateRead:
    """Return detail for a system template (by key) or org template (by UUID/slug)."""
    service = MarketplaceService(context.session, context.org_id)
    include_unpublished = role_at_least(context.role, Role.ADMIN)
    try:
        item = await service.get_template(
            context.org_id,
            template_ref,
            include_unpublished=include_unpublished,
        )
    except MarketplaceNotFoundError as exc:
        raise _handle_marketplace_error(exc) from exc
    return MarketplaceTemplateRead.model_validate(item)


@router.post(
    "/templates",
    response_model=MarketplaceTemplateRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_marketplace_template(
    payload: MarketplaceTemplateCreate,
    context: TenantContext = Depends(require_admin),
) -> MarketplaceTemplateRead:
    """Create and publish an organization workflow template (ADMIN/OWNER)."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        item = await service.create_template(
            context.org_id,
            payload.model_dump(),
            actor_user_id=context.user_id,
        )
    except (MarketplaceValidationError, MarketplaceConflictError) as exc:
        raise _handle_marketplace_error(exc) from exc
    return MarketplaceTemplateRead.model_validate(item)


@router.post(
    "/templates/from-workflow/{workflow_id}",
    response_model=MarketplaceTemplateRead,
    status_code=status.HTTP_201_CREATED,
)
async def publish_workflow_as_template(
    workflow_id: uuid.UUID,
    payload: MarketplacePublishFromWorkflowRequest | None = None,
    context: TenantContext = Depends(require_admin),
) -> MarketplaceTemplateRead:
    """Publish an existing organization workflow as a reusable Marketplace template."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        item = await service.publish_from_workflow(
            context.org_id,
            workflow_id,
            payload.model_dump(exclude_unset=True) if payload is not None else {},
            actor_user_id=context.user_id,
        )
    except (
        MarketplaceNotFoundError,
        MarketplaceConflictError,
        MarketplaceValidationError,
    ) as exc:
        raise _handle_marketplace_error(exc) from exc
    return MarketplaceTemplateRead.model_validate(item)


@router.post(
    "/templates/import",
    response_model=MarketplaceTemplateRead,
    status_code=status.HTTP_201_CREATED,
)
async def import_marketplace_template(
    payload: MarketplaceImportRequest,
    context: TenantContext = Depends(require_admin),
) -> MarketplaceTemplateRead:
    """Import a portable versioned JSON template bundle into the organization."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        item = await service.import_template_json(
            context.org_id,
            {
                "schema_version": payload.schema_version,
                "exported_at": payload.exported_at,
                "template": payload.template,
            },
            actor_user_id=context.user_id,
            is_published=payload.is_published,
        )
    except (MarketplaceConflictError, MarketplaceValidationError) as exc:
        raise _handle_marketplace_error(exc) from exc
    return MarketplaceTemplateRead.model_validate(item)


@router.patch("/templates/{template_id}", response_model=MarketplaceTemplateRead)
async def update_marketplace_template(
    template_id: str,
    payload: MarketplaceTemplateUpdate,
    context: TenantContext = Depends(require_admin),
) -> MarketplaceTemplateRead:
    """Update metadata, definition, version, or publication state of an org template."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        item = await service.update_template(
            context.org_id,
            template_id,
            payload.model_dump(exclude_unset=True),
            actor_user_id=context.user_id,
        )
    except (
        MarketplaceNotFoundError,
        MarketplaceForbiddenError,
        MarketplaceValidationError,
    ) as exc:
        raise _handle_marketplace_error(exc) from exc
    return MarketplaceTemplateRead.model_validate(item)


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_marketplace_template(
    template_id: str,
    context: TenantContext = Depends(require_admin),
) -> None:
    """Delete an organization template (read-only system templates return 403)."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        await service.delete_template(
            context.org_id,
            template_id,
            actor_user_id=context.user_id,
        )
    except (MarketplaceNotFoundError, MarketplaceForbiddenError) as exc:
        raise _handle_marketplace_error(exc) from exc


@router.post(
    "/templates/{template_ref}/install",
    response_model=WorkflowRead,
    status_code=status.HTTP_201_CREATED,
)
async def install_marketplace_template(
    template_ref: str,
    payload: MarketplaceInstallRequest | None = None,
    context: TenantContext = Depends(require_member),
) -> WorkflowRead:
    """Clone a system or published org template into an active organization Workflow."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        workflow = await service.install_template(
            context.org_id,
            template_ref,
            name=payload.name if payload is not None else None,
            actor_user_id=context.user_id,
            allow_unpublished=role_at_least(context.role, Role.ADMIN),
        )
    except (MarketplaceNotFoundError, MarketplaceValidationError, QuotaExceededError) as exc:
        raise _handle_marketplace_error(exc) from exc
    return WorkflowRead.model_validate(workflow)


@router.get("/templates/{template_id}/export", response_model=MarketplaceExportBundle)
async def export_marketplace_template(
    template_id: str,
    context: TenantContext = Depends(get_tenant_context),
) -> MarketplaceExportBundle:
    """Export an organization or system template as a portable versioned JSON bundle."""
    service = MarketplaceService(context.session, context.org_id)
    try:
        bundle = await service.export_template_json(
            context.org_id,
            template_id,
            include_unpublished=role_at_least(context.role, Role.ADMIN),
        )
    except (MarketplaceNotFoundError, MarketplaceValidationError) as exc:
        raise _handle_marketplace_error(exc) from exc
    return MarketplaceExportBundle.model_validate(bundle)


__all__ = ["router"]
