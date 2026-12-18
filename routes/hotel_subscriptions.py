"""
Hotel Building Subscription Management

Each building in a hotel property requires its own subscription to access PMS functions.
Routes handle building-level subscription status, plans, and payments.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from dependencies import get_current_user, get_db
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty, HotelBuilding
from models.restaurant_subscription import (
    SubscriptionPlan,
    TenantSubscription,
    SubscriptionPayment,
)
from pydantic import BaseModel, Field, ConfigDict


router = APIRouter(prefix="/api/hotel/subscriptions", tags=["Hotel Building Subscriptions"])


# ============================================================
# Pydantic Schemas
# ============================================================

class SubscriptionPlanResponse(BaseModel):
    id: UUID
    plan_code: str
    name: str
    description: Optional[str]
    price: Decimal
    gst_applicable: bool
    discount_pct: Decimal
    currency: str
    billing_cycle: str
    duration_days: int
    features: List[str]
    is_active: bool
    is_popular: bool

    model_config = ConfigDict(from_attributes=True)


class BuildingSubscriptionStatus(BaseModel):
    building_id: UUID
    building_name: str
    building_code: str
    is_active: bool
    status: str
    plan_name: Optional[str] = None
    plan_code: Optional[str] = None
    expires_at: Optional[datetime] = None
    days_remaining: Optional[int] = None
    auto_renew: bool
    subscription_id: Optional[UUID] = None


class PropertySubscriptionOverview(BaseModel):
    property_id: UUID
    property_name: str
    total_buildings: int
    active_subscriptions: int
    expired_subscriptions: int
    buildings: List[BuildingSubscriptionStatus]


class CreateBuildingSubscriptionRequest(BaseModel):
    building_id: UUID
    plan_id: UUID
    payment_method: str = "MANUAL"  # MANUAL, RAZORPAY, UPI, BANK_TRANSFER
    payment_reference: Optional[str] = None
    notes: Optional[str] = None
    auto_renew: bool = True
    price_paid: Optional[Decimal] = None  # Override plan price if needed


class RenewBuildingSubscriptionRequest(BaseModel):
    subscription_id: UUID
    plan_id: Optional[UUID] = None  # If changing plan
    payment_method: str = "MANUAL"
    payment_reference: Optional[str] = None
    notes: Optional[str] = None
    auto_renew: bool = True
    price_paid: Optional[Decimal] = None


class BuildingSubscriptionResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    building_id: UUID
    plan_id: UUID
    status: str
    price_paid: Decimal
    currency: str
    started_at: datetime
    expires_at: datetime
    payment_method: Optional[str]
    payment_reference: Optional[str]
    invoice_number: Optional[str]
    notes: Optional[str]
    auto_renew: bool
    created_at: datetime
    updated_at: datetime
    plan: Optional[SubscriptionPlanResponse] = None
    building: Optional[dict] = None

    model_config = ConfigDict(from_attributes=True)


class SubscriptionPaymentResponse(BaseModel):
    id: UUID
    subscription_id: UUID
    tenant_id: UUID
    amount: Decimal
    currency: str
    payment_gateway: str
    gateway_order_id: Optional[str]
    gateway_payment_id: Optional[str]
    status: str
    payment_date: datetime
    notes: Optional[str]

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# Helper Functions
# ============================================================

def _get_hotel_subscription_query(db: Session, tenant_id: UUID):
    """Get subscription query for hotel buildings (filter by building_id, not outlet_id)"""
    return db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == tenant_id,
        TenantSubscription.building_id.isnot(None)
    )


def _check_building_access(db: Session, building_id: UUID, current_user: User) -> HotelBuilding:
    """Verify user has access to the building"""
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    return building


def _check_property_access(db: Session, property_id: UUID, current_user: User) -> HotelProperty:
    """Verify user has access to the property"""
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == property_id,
        HotelProperty.tenant_id == current_user.tenant_id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can access property-level subscriptions")
    
    return prop


def _is_subscription_active(subscription: TenantSubscription) -> bool:
    """Check if subscription is currently active"""
    now = datetime.utcnow()
    return (
        subscription.expires_at > now and 
        subscription.status not in ("CANCELLED", "PENDING_PAYMENT", "EXPIRED")
    )


def _get_days_remaining(expires_at: datetime) -> int:
    """Calculate days remaining until expiry"""
    now = datetime.utcnow()
    if expires_at <= now:
        return 0
    delta = expires_at - now
    return delta.days


# ============================================================
# Subscription Plans (Shared with Restaurant)
# ============================================================

@router.get("/plans", response_model=List[SubscriptionPlanResponse])
def list_subscription_plans(
    active_only: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all available subscription plans for hotel buildings"""
    query = db.query(SubscriptionPlan)
    if active_only:
        query = query.filter(SubscriptionPlan.is_active == True)
    plans = query.order_by(SubscriptionPlan.price).all()
    return plans


@router.get("/plans/{plan_id}", response_model=SubscriptionPlanResponse)
def get_subscription_plan(
    plan_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get subscription plan by ID"""
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    return plan


# ============================================================
# Building Subscription Status
# ============================================================

@router.get("/building/{building_id}/status", response_model=BuildingSubscriptionStatus)
def get_building_subscription_status(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get subscription status for a specific building"""
    building = _check_building_access(db, building_id, current_user)
    
    # Get active subscription for this building
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id == building_id
    ).order_by(TenantSubscription.expires_at.desc()).first()
    
    if not subscription:
        return BuildingSubscriptionStatus(
            building_id=building.id,
            building_name=building.name,
            building_code=building.code,
            is_active=False,
            status="NO_SUBSCRIPTION",
            auto_renew=True
        )
    
    is_active = _is_subscription_active(subscription)
    days_remaining = _get_days_remaining(subscription.expires_at) if subscription.expires_at else None
    
    return BuildingSubscriptionStatus(
        building_id=building.id,
        building_name=building.name,
        building_code=building.code,
        is_active=is_active,
        status=subscription.status,
        plan_name=subscription.plan.name if subscription.plan else None,
        plan_code=subscription.plan.plan_code if subscription.plan else None,
        expires_at=subscription.expires_at,
        days_remaining=days_remaining,
        auto_renew=subscription.auto_renew,
        subscription_id=subscription.id
    )


@router.get("/property/{property_id}/overview", response_model=PropertySubscriptionOverview)
def get_property_subscription_overview(
    property_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get subscription overview for all buildings in a property (hotel_admin only)"""
    prop = _check_property_access(db, property_id, current_user)
    
    buildings = db.query(HotelBuilding).filter(
        HotelBuilding.property_id == property_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).all()
    
    building_statuses = []
    active_count = 0
    expired_count = 0
    
    for building in buildings:
        subscription = db.query(TenantSubscription).filter(
            TenantSubscription.tenant_id == current_user.tenant_id,
            TenantSubscription.building_id == building.id
        ).order_by(TenantSubscription.expires_at.desc()).first()
        
        if subscription:
            is_active = _is_subscription_active(subscription)
            days_remaining = _get_days_remaining(subscription.expires_at) if subscription.expires_at else None
            
            if is_active:
                active_count += 1
            else:
                expired_count += 1
            
            building_statuses.append(BuildingSubscriptionStatus(
                building_id=building.id,
                building_name=building.name,
                building_code=building.code,
                is_active=is_active,
                status=subscription.status,
                plan_name=subscription.plan.name if subscription.plan else None,
                plan_code=subscription.plan.plan_code if subscription.plan else None,
                expires_at=subscription.expires_at,
                days_remaining=days_remaining,
                auto_renew=subscription.auto_renew,
                subscription_id=subscription.id
            ))
        else:
            expired_count += 1
            building_statuses.append(BuildingSubscriptionStatus(
                building_id=building.id,
                building_name=building.name,
                building_code=building.code,
                is_active=False,
                status="NO_SUBSCRIPTION",
                auto_renew=True
            ))
    
    return PropertySubscriptionOverview(
        property_id=prop.id,
        property_name=prop.name,
        total_buildings=len(buildings),
        active_subscriptions=active_count,
        expired_subscriptions=expired_count,
        buildings=building_statuses
    )


# ============================================================
# Create Building Subscription
# ============================================================

@router.post("/building", response_model=BuildingSubscriptionResponse, status_code=status.HTTP_201_CREATED)
def create_building_subscription(
    request: CreateBuildingSubscriptionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new subscription for a building (hotel_admin only)"""
    # Only hotel_admin can create building subscriptions
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can create building subscriptions")
    
    # Verify building exists and belongs to tenant
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == request.building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify plan exists
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == request.plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    
    # Check if building already has an active subscription
    existing = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id == request.building_id,
        TenantSubscription.status.in_(["ACTIVE", "TRIAL", "PENDING_PAYMENT"])
    ).first()
    if existing:
        raise HTTPException(
            status_code=400, 
            detail=f"Building already has an active subscription (ID: {existing.id}). Cancel or wait for expiry first."
        )
    
    # Calculate dates
    started_at = datetime.utcnow()
    expires_at = started_at + timedelta(days=plan.duration_days)
    
    # Use plan price if not overridden
    price_paid = request.price_paid or plan.price
    
    # Generate invoice number
    invoice_number = f"INV-HTL-{building.code}-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    
    subscription = TenantSubscription(
        tenant_id=current_user.tenant_id,
        building_id=request.building_id,
        plan_id=request.plan_id,
        status="ACTIVE",
        price_paid=price_paid,
        currency=plan.currency,
        started_at=started_at,
        expires_at=expires_at,
        payment_method=request.payment_method,
        payment_reference=request.payment_reference,
        invoice_number=invoice_number,
        notes=request.notes,
        auto_renew=request.auto_renew,
        purchased_by_id=current_user.id,
    )
    
    db.add(subscription)
    db.commit()
    db.refresh(subscription)
    
    return BuildingSubscriptionResponse(
        id=subscription.id,
        tenant_id=subscription.tenant_id,
        building_id=subscription.building_id,
        plan_id=subscription.plan_id,
        status=subscription.status,
        price_paid=subscription.price_paid,
        currency=subscription.currency,
        started_at=subscription.started_at,
        expires_at=subscription.expires_at,
        payment_method=subscription.payment_method,
        payment_reference=subscription.payment_reference,
        invoice_number=subscription.invoice_number,
        notes=subscription.notes,
        auto_renew=subscription.auto_renew,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
        plan=SubscriptionPlanResponse.model_validate(plan) if plan else None,
        building={
            "id": building.id,
            "name": building.name,
            "code": building.code
        }
    )


# ============================================================
# Get Building Subscription Details
# ============================================================

@router.get("/building/{building_id}", response_model=BuildingSubscriptionResponse)
def get_building_subscription(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get detailed subscription info for a building"""
    building = _check_building_access(db, building_id, current_user)
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id == building_id
    ).order_by(TenantSubscription.expires_at.desc()).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="No subscription found for this building")
    
    return BuildingSubscriptionResponse(
        id=subscription.id,
        tenant_id=subscription.tenant_id,
        building_id=subscription.building_id,
        plan_id=subscription.plan_id,
        status=subscription.status,
        price_paid=subscription.price_paid,
        currency=subscription.currency,
        started_at=subscription.started_at,
        expires_at=subscription.expires_at,
        payment_method=subscription.payment_method,
        payment_reference=subscription.payment_reference,
        invoice_number=subscription.invoice_number,
        notes=subscription.notes,
        auto_renew=subscription.auto_renew,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
        plan=SubscriptionPlanResponse.model_validate(subscription.plan) if subscription.plan else None,
        building={
            "id": building.id,
            "name": building.name,
            "code": building.code
        }
    )


# ============================================================
# Renew Building Subscription
# ============================================================

@router.post("/building/renew", response_model=BuildingSubscriptionResponse)
def renew_building_subscription(
    request: RenewBuildingSubscriptionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Renew or extend a building subscription (hotel_admin only)"""
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can renew building subscriptions")
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.id == request.subscription_id,
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id.isnot(None)
    ).first()
    if not subscription:
        raise HTTPException(status_code=404, detail="Subscription not found")
    
    # Determine plan
    plan_id = request.plan_id or subscription.plan_id
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    
    # Calculate new expiry (extend from current expiry if active, else from now)
    now = datetime.utcnow()
    base_date = subscription.expires_at if _is_subscription_active(subscription) else now
    new_expires_at = base_date + timedelta(days=plan.duration_days)
    
    price_paid = request.price_paid or plan.price
    invoice_number = f"INV-HTL-{subscription.building.code if subscription.building else 'BLD'}-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    
    # Update subscription
    subscription.plan_id = plan_id
    subscription.status = "ACTIVE"
    subscription.price_paid = price_paid
    subscription.currency = plan.currency
    subscription.expires_at = new_expires_at
    subscription.payment_method = request.payment_method
    subscription.payment_reference = request.payment_reference
    subscription.invoice_number = invoice_number
    subscription.notes = request.notes
    subscription.auto_renew = request.auto_renew
    subscription.purchased_by_id = current_user.id
    subscription.updated_at = datetime.utcnow()
    
    db.commit()
    db.refresh(subscription)
    
    return BuildingSubscriptionResponse(
        id=subscription.id,
        tenant_id=subscription.tenant_id,
        building_id=subscription.building_id,
        plan_id=subscription.plan_id,
        status=subscription.status,
        price_paid=subscription.price_paid,
        currency=subscription.currency,
        started_at=subscription.started_at,
        expires_at=subscription.expires_at,
        payment_method=subscription.payment_method,
        payment_reference=subscription.payment_reference,
        invoice_number=subscription.invoice_number,
        notes=subscription.notes,
        auto_renew=subscription.auto_renew,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
        plan=SubscriptionPlanResponse.model_validate(plan) if plan else None,
        building={
            "id": subscription.building.id if subscription.building else None,
            "name": subscription.building.name if subscription.building else None,
            "code": subscription.building.code if subscription.building else None
        }
    )


# ============================================================
# Cancel Building Subscription
# ============================================================

@router.post("/building/{building_id}/cancel")
def cancel_building_subscription(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel a building subscription (hotel_admin only)"""
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can cancel building subscriptions")
    
    building = _check_building_access(db, building_id, current_user)
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id == building_id,
        TenantSubscription.status.in_(["ACTIVE", "TRIAL"])
    ).first()
    
    if not subscription:
        raise HTTPException(status_code=404, detail="No active subscription found for this building")
    
    subscription.status = "CANCELLED"
    subscription.auto_renew = False
    subscription.updated_at = datetime.utcnow()
    
    db.commit()
    
    return {
        "message": f"Subscription for building '{building.name}' cancelled successfully",
        "building_id": building_id,
        "subscription_id": subscription.id
    }


# ============================================================
# Subscription Payments History
# ============================================================

@router.get("/building/{building_id}/payments", response_model=List[SubscriptionPaymentResponse])
def get_building_subscription_payments(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get payment history for a building's subscription"""
    building = _check_building_access(db, building_id, current_user)
    
    subscriptions = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id == building_id
    ).all()
    
    if not subscriptions:
        return []
    
    subscription_ids = [s.id for s in subscriptions]
    
    payments = db.query(SubscriptionPayment).filter(
        SubscriptionPayment.subscription_id.in_(subscription_ids)
    ).order_by(SubscriptionPayment.payment_date.desc()).all()
    
    return payments


# ============================================================
# Check Building Access (for middleware/dependencies)
# ============================================================

@router.get("/building/{building_id}/check-access")
def check_building_subscription_access(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check if building has active subscription (used by middleware)"""
    building = _check_building_access(db, building_id, current_user)
    
    subscription = db.query(TenantSubscription).filter(
        TenantSubscription.tenant_id == current_user.tenant_id,
        TenantSubscription.building_id == building_id
    ).order_by(TenantSubscription.expires_at.desc()).first()
    
    if not subscription:
        return {
            "has_access": False,
            "reason": "NO_SUBSCRIPTION",
            "message": f"Building '{building.name}' has no active subscription. Please purchase a subscription to access PMS features."
        }
    
    is_active = _is_subscription_active(subscription)
    days_remaining = _get_days_remaining(subscription.expires_at) if subscription.expires_at else 0
    
    if not is_active:
        return {
            "has_access": False,
            "reason": subscription.status,
            "message": f"Subscription for '{building.name}' is {subscription.status.lower()}. Please renew to continue.",
            "days_remaining": days_remaining,
            "expires_at": subscription.expires_at,
            "plan_name": subscription.plan.name if subscription.plan else None
        }
    
    # Warning if expiring soon
    warning = None
    if days_remaining <= 7:
        warning = f"Subscription expires in {days_remaining} day(s). Please renew soon."
    
    return {
        "has_access": True,
        "building_id": building_id,
        "building_name": building.name,
        "plan_name": subscription.plan.name if subscription.plan else None,
        "expires_at": subscription.expires_at,
        "days_remaining": days_remaining,
        "auto_renew": subscription.auto_renew,
        "warning": warning
    }


# ============================================================
# Bulk Operations (hotel_admin only)
# ============================================================

@router.post("/property/{property_id}/create-all")
def create_subscriptions_for_all_buildings(
    property_id: UUID,
    plan_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create subscriptions for all buildings in a property that don't have one (hotel_admin only)"""
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can perform bulk operations")
    
    prop = _check_property_access(db, property_id, current_user)
    
    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    
    buildings = db.query(HotelBuilding).filter(
        HotelBuilding.property_id == property_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).all()
    
    created = []
    skipped = []
    
    for building in buildings:
        # Check if already has active subscription
        existing = db.query(TenantSubscription).filter(
            TenantSubscription.tenant_id == current_user.tenant_id,
            TenantSubscription.building_id == building.id,
            TenantSubscription.status.in_(["ACTIVE", "TRIAL", "PENDING_PAYMENT"])
        ).first()
        
        if existing:
            skipped.append({
                "building_id": building.id,
                "building_name": building.name,
                "reason": "Already has active subscription"
            })
            continue
        
        started_at = datetime.utcnow()
        expires_at = started_at + timedelta(days=plan.duration_days)
        invoice_number = f"INV-HTL-{building.code}-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        
        subscription = TenantSubscription(
            tenant_id=current_user.tenant_id,
            building_id=building.id,
            plan_id=plan_id,
            status="ACTIVE",
            price_paid=plan.price,
            currency=plan.currency,
            started_at=started_at,
            expires_at=expires_at,
            payment_method="BULK_CREATED",
            invoice_number=invoice_number,
            notes=f"Bulk created for property {prop.name}",
            auto_renew=True,
            purchased_by_id=current_user.id,
        )
        db.add(subscription)
        db.flush()
        
        created.append({
            "subscription_id": subscription.id,
            "building_id": building.id,
            "building_name": building.name,
            "expires_at": expires_at
        })
    
    db.commit()
    
    return {
        "property_id": property_id,
        "property_name": prop.name,
        "plan_name": plan.name,
        "created_count": len(created),
        "skipped_count": len(skipped),
        "created": created,
        "skipped": skipped
    }


import uuid