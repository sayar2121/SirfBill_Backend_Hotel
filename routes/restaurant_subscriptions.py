"""
Restaurant Subscription Routes
Handles platform licensing, subscription status, renewals, and payment verification.
"""
from datetime import datetime, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_

from models.database import get_db
from models import (
    SubscriptionPlan,
    TenantSubscription,
    SubscriptionPayment,
    RestaurantOutlet,
    User,
)
from schemas import (
    SubscriptionPlanResponse,
    SubscriptionPlanCreate,
    SubscriptionPlanUpdate,
    TenantSubscriptionResponse,
    TenantSubscriptionCreate,
    TenantSubscriptionUpdate,
    SubscriptionPaymentResponse,
    SubscriptionStatusResponse,
    SubscriptionPlanWithSubscription,
    CreateSubscriptionOrderRequest,
    VerifySubscriptionPaymentRequest,
    SubscriptionInvoiceResponse,
    BranchSubscriptionStatus,
)
from dependencies import get_current_user, get_admin_user, check_active_subscription
from utils.timezone import get_current_time
from core.templates import templates

router = APIRouter(prefix="/api/subscriptions", tags=["Subscriptions"])


# ============================================================
# Helper Functions
# ============================================================

def get_or_create_default_plan(db: Session) -> SubscriptionPlan:
    """Get or create the default ₹299/month plan."""
    plan = db.query(SubscriptionPlan).filter(
        SubscriptionPlan.plan_code == 'RESTAURANT_PRO_299'
    ).first()
    
    if not plan:
        plan = SubscriptionPlan(
            plan_code='RESTAURANT_PRO_299',
            name='SirfBill Restaurant Pro',
            description='Complete all-in-one restaurant management platform for point-of-sale, recipe costing, kitchen display, and perpetual inventory.',
            price=Decimal('299.00'),
            currency='INR',
            billing_cycle='MONTHLY',
            duration_days=30,
            features=[
                "Fast Touch POS Billing & Multi-Station KOT Printing",
                "Complete Recipe Management & Automatic BOM Inventory Deductions",
                "Multi-Branch Real-Time Inventory & Stock Transfers",
                "Physical Stock Audit & Variance Reconciliation",
                "Wastage & Spoilage Loss Tracking with Rupee Costing",
                "Interactive Table Layout & Live Kitchen Display (KDS)",
                "Automated Purchase Orders & Vendor GRN Inwarding",
                "Role-Based Multi-Staff Logins & Daily Shift Closure Reports"
            ],
            is_active=True,
            is_popular=True,
        )
        db.add(plan)
        db.commit()
        db.refresh(plan)
    
    return plan


def calculate_gst_amount(amount: Decimal, gst_rate: Decimal = Decimal('18.00')) -> Decimal:
    """Calculate GST amount."""
    return (amount * gst_rate / Decimal('100')).quantize(Decimal('0.01'))


def generate_invoice_number() -> str:
    """Generate unique invoice number."""
    now = get_current_time()
    return f"SUB-{now.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"


def format_date_indian(dt: datetime) -> str:
    """Format date as DD-MM-YYYY."""
    return dt.strftime("%d-%m-%Y") if dt else ""


def format_datetime_indian(dt: datetime) -> str:
    """Format datetime as DD-MM-YYYY HH:MM."""
    return dt.strftime("%d-%m-%Y %H:%M") if dt else ""


def number_to_words_indian(num: Decimal) -> str:
    """Convert number to Indian currency words (Rupees and Paise)."""
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
    teens = ["Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
    
    def convert_hundreds(n):
        if n == 0:
            return ""
        result = ""
        if n >= 100:
            result += ones[n // 100] + " Hundred "
            n %= 100
        if n >= 20:
            result += tens[n // 10] + " "
            n %= 10
        elif n >= 10:
            result += teens[n - 10] + " "
            n = 0
        if n > 0:
            result += ones[n] + " "
        return result
    
    # Handle integer part (rupees)
    rupees = int(num)
    paise = int(round((num - rupees) * 100))
    
    parts = []
    
    if rupees >= 10000000:  # Crore
        parts.append(convert_hundreds(rupees // 10000000).strip() + " Crore")
        rupees %= 10000000
    if rupees >= 100000:  # Lakh
        parts.append(convert_hundreds(rupees // 100000).strip() + " Lakh")
        rupees %= 100000
    if rupees >= 1000:  # Thousand
        parts.append(convert_hundreds(rupees // 1000).strip() + " Thousand")
        rupees %= 1000
    if rupees > 0:
        parts.append(convert_hundreds(rupees).strip())
    
    result = " ".join(parts).strip()
    
    if not result:
        result = "Zero"
    
    result += " Rupees"
    
    if paise > 0:
        result += " and " + convert_hundreds(paise).strip() + " Paise"
    
    result += " Only"
    return result.title()


def prepare_invoice_data(subscription: TenantSubscription, db: Session, current_user: User) -> dict:
    """Prepare all data needed for the subscription invoice template."""
    plan = subscription.plan
    outlet = None
    if subscription.outlet_id:
        outlet = db.query(RestaurantOutlet).filter(RestaurantOutlet.id == subscription.outlet_id).first()
    
    # Get payment record
    payment = db.query(SubscriptionPayment).filter(
        SubscriptionPayment.subscription_id == subscription.id
    ).order_by(SubscriptionPayment.payment_date.desc()).first()
    
    # Calculate amounts
    base_amount = subscription.price_paid
    gst_amount = calculate_gst_amount(base_amount) if plan and plan.gst_applicable else Decimal('0')
    cgst = (gst_amount / 2).quantize(Decimal('0.01'))
    sgst = (gst_amount / 2).quantize(Decimal('0.01'))
    total_tax = gst_amount
    gross_amount = base_amount + total_tax
    
    # Company info (SirfBill/Naiyo24)
    company = {
        "logo_url": "/uploads/brand/LOGO.png",
        "icon_url": "/uploads/brand/sirfbill_icon.png",
        "cin": "U73100WB2024PTC271832",
        "gstin": "19AATCM4745N1ZH",
    }
    
    return {
        "company": company,
        "invoice": {
            "invoice_number": subscription.invoice_number or generate_invoice_number(),
            "formatted_started_at": format_date_indian(subscription.started_at),
            "formatted_expires_at": format_date_indian(subscription.expires_at),
            "tenant_id": str(subscription.tenant_id),
            "payment_method": subscription.payment_method or "Razorpay Gateway (Online UPI/Card)",
            "payment_reference": subscription.payment_reference or "RZP_TXN_COMPLETED",
        },
        "plan": {
            "name": plan.name if plan else "SirfBill Restaurant Pro",
            "duration_days": plan.duration_days if plan else 30,
            "billing_cycle": plan.billing_cycle if plan else "Monthly",
        },
        "outlet": {
            "name": outlet.name if outlet else None,
            "address": outlet.address if outlet else "Registered Branch Location",
            "phone": outlet.phone if outlet else None,
            "logo_url": outlet.logo_url if outlet else None,
        },
        "tenant_name": "Restaurant Super Admin",  # Could be enhanced with tenant lookup
        "user": {
            "phone": current_user.phone,
            "email": current_user.email,
        },
        "outlet_logo_url": outlet.logo_url if outlet else None,
        "signature_url": None,  # Could be fetched from settings
        "calculation": {
            "base_amount": f"{base_amount:,.2f}",
            "cgst": f"{cgst:,.2f}",
            "sgst": f"{sgst:,.2f}",
            "total_tax": f"{total_tax:,.2f}",
            "gross_amount": f"{gross_amount:,.2f}",
            "amount_in_words": number_to_words_indian(gross_amount),
        },
    }


# ============================================================
# Plan Management (Admin only)
# ============================================================

@router.get("/plans", response_model=List[SubscriptionPlanResponse])
def list_subscription_plans(
    active_only: bool = Query(True, description="Show only active plans"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """List all subscription plans (Admin only)."""
    query = db.query(SubscriptionPlan)
    if active_only:
        query = query.filter(SubscriptionPlan.is_active == True)
    plans = query.order_by(SubscriptionPlan.sort_order, SubscriptionPlan.price).all()
    return plans


@router.get("/plans/{plan_id}", response_model=SubscriptionPlanResponse)
def get_subscription_plan(
    plan_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Get subscription plan by ID (Admin only)."""
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    return plan


@router.post("/plans", response_model=SubscriptionPlanResponse, status_code=status.HTTP_201_CREATED)
def create_subscription_plan(
    plan_data: SubscriptionPlanCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Create new subscription plan (Admin only)."""
    # Check for duplicate plan_code
    existing = db.query(SubscriptionPlan).filter(
        SubscriptionPlan.plan_code == plan_data.plan_code
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Plan code already exists")
    
    plan = SubscriptionPlan(**plan_data.model_dump())
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


@router.patch("/plans/{plan_id}", response_model=SubscriptionPlanResponse)
def update_subscription_plan(
    plan_id: UUID,
    plan_data: SubscriptionPlanUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Update subscription plan (Admin only)."""
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    
    update_data = plan_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(plan, field, value)
    
    plan.updated_at = get_current_time()
    db.commit()
    db.refresh(plan)
    return plan


@router.delete("/plans/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subscription_plan(
    plan_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Delete subscription plan (Admin only)."""
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    
    # Check if plan has active subscriptions
    active_subs = db.query(TenantSubscription).filter(
        TenantSubscription.plan_id == plan_id,
        TenantSubscription.status.in_(['ACTIVE', 'TRIAL'])
    ).count()
    
    if active_subs > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot delete plan with {active_subs} active subscriptions"
        )
    
    db.delete(plan)
    db.commit()


# ============================================================
# Subscription Status (Tenant/User)
# ============================================================

@router.get("/status", response_model=SubscriptionStatusResponse)
def get_subscription_status(
    outlet_id: Optional[UUID] = Query(None, description="Outlet ID (defaults to user's outlet)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get current subscription status for the tenant/outlet.
    Returns active status, plan details, expiry, and days remaining.
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    # Determine outlet_id
    target_outlet_id = outlet_id or current_user.outlet_id
    
    # Query subscription
    query = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == tenant_id
    )
    
    if target_outlet_id:
        query = query.filter(TenantSubscription.outlet_id == target_outlet_id)
    else:
        # For tenant-level, get the most recent subscription
        query = query.filter(TenantSubscription.outlet_id.is_(None))
    
    subscription = query.order_by(TenantSubscription.expires_at.desc()).first()
    
    if not subscription:
        return SubscriptionStatusResponse(
            is_active=False,
            status="NO_SUBSCRIPTION",
            auto_renew=True
        )
    
    now = get_current_time()
    is_active = (
        subscription.expires_at > now and 
        subscription.status not in ("CANCELLED", "PENDING_PAYMENT", "EXPIRED")
    )
    
    days_remaining = None
    if subscription.expires_at:
        delta = subscription.expires_at - now
        days_remaining = max(0, delta.days)
    
    return SubscriptionStatusResponse(
        is_active=is_active,
        status=subscription.status,
        plan_name=subscription.plan.name if subscription.plan else None,
        plan_code=subscription.plan.plan_code if subscription.plan else None,
        expires_at=subscription.expires_at,
        days_remaining=days_remaining,
        auto_renew=subscription.auto_renew
    )


@router.get("/my-subscription", response_model=TenantSubscriptionResponse)
def get_my_subscription(
    outlet_id: Optional[UUID] = Query(None, description="Outlet ID (defaults to user's outlet)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get detailed subscription info for current tenant/outlet."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    target_outlet_id = outlet_id or current_user.outlet_id
    
    query = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == tenant_id
    )
    
    if target_outlet_id:
        query = query.filter(TenantSubscription.outlet_id == target_outlet_id)
    else:
        query = query.filter(TenantSubscription.outlet_id.is_(None))
    
    subscription = query.order_by(TenantSubscription.expires_at.desc()).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="No subscription found")
    
    return subscription


# ============================================================
# Branch/Outlet Subscription Management
# ============================================================

@router.get("/branches", response_model=List[BranchSubscriptionStatus])
def list_branches_with_subscription(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List all outlets/branches for the current tenant with their subscription status.
    Returns outlets with subscription info (active, expired, none).
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    # Get all outlets for this tenant
    outlets = db.query(RestaurantOutlet).filter(
        RestaurantOutlet.tenant_id == tenant_id,
        RestaurantOutlet.is_active == True
    ).order_by(RestaurantOutlet.name).all()
    
    now = get_current_time()
    result = []
    
    for outlet in outlets:
        # Get subscription for this outlet
        subscription = db.query(TenantSubscription).filter(
            TenantSubscription.tenant_id == tenant_id,
            TenantSubscription.outlet_id == outlet.id
        ).order_by(TenantSubscription.expires_at.desc()).first()
        
        has_subscription = subscription is not None
        is_active = False
        subscription_status = None
        plan_name = None
        plan_code = None
        expires_at = None
        days_remaining = None
        auto_renew = True
        
        if subscription:
            subscription_status = subscription.status
            is_active = (
                subscription.expires_at > now and 
                subscription.status not in ("CANCELLED", "PENDING_PAYMENT", "EXPIRED")
            )
            if subscription.plan:
                plan_name = subscription.plan.name
                plan_code = subscription.plan.plan_code
            expires_at = subscription.expires_at
            if subscription.expires_at:
                delta = subscription.expires_at - now
                days_remaining = max(0, delta.days)
            auto_renew = subscription.auto_renew
        
        result.append(BranchSubscriptionStatus(
            outlet_id=outlet.id,
            outlet_name=outlet.name,
            outlet_code=outlet.code,
            address=outlet.address,
            phone=outlet.phone,
            is_active=outlet.is_active,
            has_subscription=has_subscription,
            subscription_status=subscription_status,
            plan_name=plan_name,
            plan_code=plan_code,
            expires_at=expires_at,
            days_remaining=days_remaining,
            auto_renew=auto_renew
        ))
    
    return result


@router.get("/plans/public", response_model=List[SubscriptionPlanResponse])
def list_public_subscription_plans(
    active_only: bool = Query(True, description="Show only active plans"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List all available subscription plans for purchase (public access for authenticated users).
    Does not require admin privileges - used by frontend for plan selection.
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    query = db.query(SubscriptionPlan)
    if active_only:
        query = query.filter(SubscriptionPlan.is_active == True)
    plans = query.order_by(SubscriptionPlan.sort_order, SubscriptionPlan.price).all()
    return plans


# ============================================================
# Create Subscription Order (Razorpay Integration)
# ============================================================

@router.post("/create-order")
def create_subscription_order(
    request: CreateSubscriptionOrderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create a Razorpay order for subscription payment.
    Returns order_id and amount for frontend to initiate payment.
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    # Validate plan
    plan = db.query(SubscriptionPlan).filter(
        SubscriptionPlan.id == request.plan_id,
        SubscriptionPlan.is_active == True
    ).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found or inactive")
    
    # Determine outlet
    outlet_id = request.outlet_id or current_user.outlet_id
    
    if outlet_id:
        outlet = db.query(RestaurantOutlet).filter(
            RestaurantOutlet.id == outlet_id,
            RestaurantOutlet.tenant_id == tenant_id
        ).first()
        if not outlet:
            raise HTTPException(status_code=404, detail="Outlet not found")
    
    # Calculate amount (with GST if applicable)
    base_amount = plan.price
    if plan.gst_applicable:
        # Assuming plan.discount_pct is 0 by default, but could be used
        gst_amount = calculate_gst_amount(base_amount)
        total_amount = base_amount + gst_amount
    else:
        total_amount = base_amount
    
    # Apply billing cycle multiplier if overridden
    billing_cycle = request.billing_cycle or plan.billing_cycle
    if billing_cycle == 'QUARTERLY':
        total_amount = total_amount * 3
        duration_days = 90
    elif billing_cycle == 'YEARLY':
        total_amount = total_amount * 12
        duration_days = 365
    else:
        duration_days = plan.duration_days
    
    # TODO: Integrate with Razorpay SDK to create actual order
    # For now, return mock order data
    mock_order_id = f"order_{uuid4().hex[:20]}"
    
    return {
        "order_id": mock_order_id,
        "amount": int(total_amount * 100),  # Razorpay expects paise
        "currency": plan.currency,
        "plan_id": str(plan.id),
        "plan_name": plan.name,
        "billing_cycle": billing_cycle,
        "duration_days": duration_days,
        "outlet_id": str(outlet_id) if outlet_id else None,
        "tenant_id": str(tenant_id),
        "gst_amount": float(calculate_gst_amount(base_amount)) if plan.gst_applicable else 0,
        "total_amount": float(total_amount)
    }


# ============================================================
# Verify Payment & Activate/Renew Subscription
# ============================================================

@router.post("/verify-payment", response_model=TenantSubscriptionResponse)
def verify_subscription_payment(
    request: VerifySubscriptionPaymentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Verify Razorpay payment signature and activate/extend subscription.
    Creates or updates TenantSubscription and records SubscriptionPayment.
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    # TODO: Verify Razorpay signature using Razorpay SDK
    # For now, assume payment is verified
    payment_verified = True  # Replace with actual verification
    
    if not payment_verified:
        raise HTTPException(status_code=400, detail="Payment verification failed")
    
    # Determine outlet
    outlet_id = request.outlet_id or current_user.outlet_id
    
    if outlet_id:
        outlet = db.query(RestaurantOutlet).filter(
            RestaurantOutlet.id == outlet_id,
            RestaurantOutlet.tenant_id == tenant_id
        ).first()
        if not outlet:
            raise HTTPException(status_code=404, detail="Outlet not found")
    
    # Get plan
    plan_id = request.plan_id
    if request.subscription_id:
        # Renewal - get plan from existing subscription
        existing_sub = db.query(TenantSubscription).filter(
            TenantSubscription.id == request.subscription_id,
            TenantSubscription.tenant_id == tenant_id
        ).first()
        if not existing_sub:
            raise HTTPException(status_code=404, detail="Subscription not found")
        plan_id = existing_sub.plan_id
    
    plan = db.query(SubscriptionPlan).filter(
        SubscriptionPlan.id == plan_id,
        SubscriptionPlan.is_active == True
    ).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found or inactive")
    
    # Calculate amount and dates
    now = get_current_time()
    base_amount = plan.price
    gst_amount = calculate_gst_amount(base_amount) if plan.gst_applicable else Decimal('0')
    total_amount = base_amount + gst_amount
    
    # Determine billing cycle and duration
    if request.subscription_id:
        # For renewal, use existing subscription's billing cycle
        existing_sub = db.query(TenantSubscription).filter(
            TenantSubscription.id == request.subscription_id
        ).first()
        # Could store billing_cycle in subscription, default to plan's
        duration_days = plan.duration_days
    else:
        duration_days = plan.duration_days
    
    expires_at = now + timedelta(days=duration_days)
    
    # Create or update subscription
    if request.subscription_id:
        # Renewal
        subscription = db.query(TenantSubscription).filter(
            TenantSubscription.id == request.subscription_id,
            TenantSubscription.tenant_id == tenant_id
        ).first()
        
        if not subscription:
            raise HTTPException(status_code=404, detail="Subscription not found")
        
        # Extend from current expiry if active, else from now
        if subscription.expires_at > now and subscription.status == 'ACTIVE':
            expires_at = subscription.expires_at + timedelta(days=duration_days)
        
        subscription.plan_id = plan.id
        subscription.status = 'ACTIVE'
        subscription.price_paid = total_amount
        subscription.currency = plan.currency
        subscription.started_at = now if subscription.status != 'ACTIVE' else subscription.started_at
        subscription.expires_at = expires_at
        subscription.payment_method = 'RAZORPAY'
        subscription.payment_reference = request.razorpay_payment_id
        subscription.invoice_number = generate_invoice_number()
        subscription.auto_renew = True
        subscription.purchased_by_id = current_user.id
        subscription.updated_at = now
        
        if outlet_id:
            subscription.outlet_id = outlet_id
    else:
        # New subscription
        subscription = TenantSubscription(
            tenant_id=tenant_id,
            outlet_id=outlet_id,
            plan_id=plan.id,
            status='ACTIVE',
            price_paid=total_amount,
            currency=plan.currency,
            started_at=now,
            expires_at=expires_at,
            payment_method='RAZORPAY',
            payment_reference=request.razorpay_payment_id,
            invoice_number=generate_invoice_number(),
            notes=f"Subscription activated via Razorpay order {request.razorpay_order_id}",
            auto_renew=True,
            purchased_by_id=current_user.id
        )
        db.add(subscription)
    
    db.flush()  # Get subscription ID
    
    # Record payment
    payment = SubscriptionPayment(
        subscription_id=subscription.id,
        tenant_id=tenant_id,
        amount=total_amount,
        currency=plan.currency,
        payment_gateway='RAZORPAY',
        gateway_order_id=request.razorpay_order_id,
        gateway_payment_id=request.razorpay_payment_id,
        status='SUCCESS',
        payment_date=now,
        notes=f"Subscription {'renewal' if request.subscription_id else 'activation'} for {plan.name}"
    )
    db.add(payment)
    
    db.commit()
    db.refresh(subscription)
    
    return subscription


# ============================================================
# Payment History
# ============================================================

@router.get("/history", response_model=List[SubscriptionPaymentResponse])
def get_subscription_history(
    outlet_id: Optional[UUID] = Query(None, description="Filter by outlet"),
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get subscription payment history for the tenant."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    query = db.query(SubscriptionPayment).filter(
        SubscriptionPayment.tenant_id == tenant_id
    )
    
    if outlet_id:
        # Join with subscriptions to filter by outlet
        query = query.join(TenantSubscription).filter(
            TenantSubscription.outlet_id == outlet_id
        )
    
    payments = query.order_by(
        SubscriptionPayment.payment_date.desc()
    ).offset(offset).limit(limit).all()
    
    return payments


# ============================================================
# Invoice Generation
# ============================================================

@router.get("/invoice/{subscription_id}", response_model=SubscriptionInvoiceResponse)
def get_subscription_invoice(
    subscription_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get invoice data for PDF generation."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == subscription_id,
        TenantSubscription.tenant_id == tenant_id
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    # Get payment record
    payment = db.query(SubscriptionPayment).filter(
        SubscriptionPayment.subscription_id == subscription_id
    ).order_by(SubscriptionPayment.payment_date.desc()).first()
    
    # Get tenant/outlet info (simplified - adjust based on your models)
    tenant_name = "SirfBill Restaurant"  # Replace with actual tenant lookup
    tenant_address = None
    tenant_gstin = None
    outlet_name = None
    outlet_address = None
    
    if subscription.outlet_id:
        outlet = db.query(RestaurantOutlet).filter(
            RestaurantOutlet.id == subscription.outlet_id
        ).first()
        if outlet:
            outlet_name = outlet.name
            outlet_address = outlet.address
    
    base_amount = subscription.price_paid
    gst_amount = Decimal('0')
    if subscription.plan and subscription.plan.gst_applicable:
        gst_amount = calculate_gst_amount(base_amount)
    
    return SubscriptionInvoiceResponse(
        invoice_number=subscription.invoice_number or generate_invoice_number(),
        invoice_date=subscription.created_at or get_current_time(),
        plan_name=subscription.plan.name if subscription.plan else "Unknown Plan",
        plan_code=subscription.plan.plan_code if subscription.plan else "UNKNOWN",
        billing_cycle=subscription.plan.billing_cycle if subscription.plan else "MONTHLY",
        amount=base_amount,
        gst_amount=gst_amount,
        total_amount=base_amount + gst_amount,
        currency=subscription.currency,
        tenant_name=tenant_name,
        tenant_address=tenant_address,
        tenant_gstin=tenant_gstin,
        outlet_name=outlet_name,
        outlet_address=outlet_address,
        payment_method=subscription.payment_method or "RAZORPAY",
        payment_reference=subscription.payment_reference,
        subscription_period_start=subscription.started_at,
        subscription_period_end=subscription.expires_at
    )


# ============================================================
# Admin: List All Subscriptions
# ============================================================

@router.get("/admin/all", response_model=List[TenantSubscriptionResponse])
def list_all_subscriptions(
    tenant_id: Optional[UUID] = Query(None, description="Filter by tenant"),
    status: Optional[str] = Query(None, description="Filter by status"),
    outlet_id: Optional[UUID] = Query(None, description="Filter by outlet"),
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """List all tenant subscriptions (Admin only)."""
    query = db.query(TenantSubscription)
    
    if tenant_id:
        query = query.filter(TenantSubscription.tenant_id == tenant_id)
    if status:
        query = query.filter(TenantSubscription.status == status)
    if outlet_id:
        query = query.filter(TenantSubscription.outlet_id == outlet_id)
    
    subscriptions = query.order_by(
        TenantSubscription.created_at.desc()
    ).offset(offset).limit(limit).all()
    
    return subscriptions


# ============================================================
# Admin: Manual Subscription Management
# ============================================================

@router.post("/admin/create", response_model=TenantSubscriptionResponse)
def admin_create_subscription(
    subscription_data: TenantSubscriptionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Manually create a subscription for a tenant (Admin only)."""
    # Validate plan
    plan = db.query(SubscriptionPlan).filter(
        SubscriptionPlan.id == subscription_data.plan_id,
        SubscriptionPlan.is_active == True
    ).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found or inactive")
    
    # Validate outlet if provided
    if subscription_data.outlet_id:
        outlet = db.query(RestaurantOutlet).filter(
            RestaurantOutlet.id == subscription_data.outlet_id,
            RestaurantOutlet.tenant_id == subscription_data.tenant_id
        ).first()
        if not outlet:
            raise HTTPException(status_code=404, detail="Outlet not found for this tenant")
    
    subscription = TenantSubscription(**subscription_data.model_dump())
    db.add(subscription)
    db.commit()
    db.refresh(subscription)
    
    return subscription


@router.patch("/admin/{subscription_id}", response_model=TenantSubscriptionResponse)
def admin_update_subscription(
    subscription_id: UUID,
    subscription_data: TenantSubscriptionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Update subscription (Admin only)."""
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == subscription_id
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    update_data = subscription_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(subscription, field, value)
    
    subscription.updated_at = get_current_time()
    db.commit()
    db.refresh(subscription)
    
    return subscription


@router.post("/admin/{subscription_id}/extend")
def admin_extend_subscription(
    subscription_id: UUID,
    days: int = Query(..., gt=0, description="Days to extend"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Extend subscription expiry (Admin only)."""
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == subscription_id
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    now = get_current_time()
    if subscription.expires_at > now:
        subscription.expires_at = subscription.expires_at + timedelta(days=days)
    else:
        subscription.expires_at = now + timedelta(days=days)
    
    subscription.status = 'ACTIVE'
    subscription.updated_at = now
    db.commit()
    
    return {"message": f"Subscription extended by {days} days", "expires_at": subscription.expires_at}


@router.post("/admin/{subscription_id}/cancel")
def admin_cancel_subscription(
    subscription_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Cancel subscription (Admin only)."""
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == subscription_id
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    subscription.status = 'CANCELLED'
    subscription.auto_renew = False
    subscription.updated_at = get_current_time()
    db.commit()
    
    return {"message": "Subscription cancelled"}


# ============================================================
# Invoice Template Rendering
# ============================================================

@router.get("/invoice/{subscription_id}/view", response_class=HTMLResponse)
def view_subscription_invoice(
    subscription_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Render the subscription invoice as HTML for viewing/printing.
    Uses the Jinja2 template: templates/subscription_invoice_template.html
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == subscription_id,
        TenantSubscription.tenant_id == tenant_id
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    # Prepare template data
    template_data = prepare_invoice_data(subscription, db, current_user)
    template_data["request"] = request  # Required by Jinja2Templates
    
    return templates.TemplateResponse("subscription_invoice_template.html", template_data)


@router.get("/invoice/{subscription_id}/download")
def download_subscription_invoice(
    subscription_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get invoice data as JSON for PDF generation or download.
    Returns structured data matching SubscriptionInvoiceResponse schema.
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == subscription_id,
        TenantSubscription.tenant_id == tenant_id
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    # Use the existing invoice response logic
    from schemas import SubscriptionInvoiceResponse
    return get_subscription_invoice(subscription_id, db, current_user)
