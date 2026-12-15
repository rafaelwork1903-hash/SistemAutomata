"""Stripe billing and subscription admin endpoints (RBAC admin/owner + RLS)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import TenantContext, require_admin
from app.schemas.billing_sso import (
    BillingCheckoutRequest,
    BillingCheckoutResponse,
    BillingPortalResponse,
    BillingSummaryRead,
)
from app.services.billing_service import (
    BillingService,
    BillingUnavailableError,
    BillingValidationError,
)

router = APIRouter(prefix="/billing", tags=["billing"])


@router.get("/summary", response_model=BillingSummaryRead)
async def get_billing_summary(
    context: TenantContext = Depends(require_admin),
) -> BillingSummaryRead:
    """Return active plan, subscription status, monthly quota usage, and plan catalog."""
    service = BillingService(context.session, context.org_id)
    try:
        data = await service.get_billing_summary(context.org_id)
    except BillingValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return BillingSummaryRead.model_validate(data)


@router.post("/checkout", response_model=BillingCheckoutResponse)
async def create_billing_checkout(
    payload: BillingCheckoutRequest,
    context: TenantContext = Depends(require_admin),
) -> BillingCheckoutResponse:
    """Create a Stripe Checkout Session for upgrading the organization plan."""
    service = BillingService(context.session, context.org_id)
    try:
        result = await service.create_checkout_session(
            context.org_id,
            payload.plan,
            actor_user_id=context.user_id,
        )
    except BillingUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except BillingValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return BillingCheckoutResponse.model_validate(result)


@router.post("/portal", response_model=BillingPortalResponse)
async def create_billing_portal(
    context: TenantContext = Depends(require_admin),
) -> BillingPortalResponse:
    """Create a Stripe Customer Portal URL for managing payment methods and invoices."""
    service = BillingService(context.session, context.org_id)
    try:
        result = await service.create_portal_session(
            context.org_id,
            actor_user_id=context.user_id,
        )
    except BillingUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except BillingValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return BillingPortalResponse.model_validate(result)


__all__ = ["router"]
