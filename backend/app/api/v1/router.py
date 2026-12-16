"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1 import (
    agents,
    approvals,
    audit,
    auth,
    billing,
    dlq,
    events,
    integrations,
    marketplace,
    notifications,
    oauth,
    observability,
    orgs,
    sandbox,
    sso,
    tasks,
    webhooks,
    workflows,
)

api_router = APIRouter(prefix="/api/v1")

for module_router in (
    auth.router,
    orgs.router,
    oauth.router,
    billing.router,
    sso.router,
    tasks.router,
    workflows.router,
    marketplace.router,
    agents.router,
    approvals.router,
    notifications.router,
    events.router,
    integrations.router,
    webhooks.router,
    dlq.router,
    sandbox.router,
    observability.router,
    audit.router,
):
    api_router.include_router(module_router)

__all__ = ["api_router"]
