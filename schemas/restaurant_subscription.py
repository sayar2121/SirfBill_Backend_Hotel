from datetime import datetime
from decimal import Decimal
from typing import Optional, List, Any
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict


# Subscription Plan Schemas
class SubscriptionPlanBase(BaseModel):
    plan_code: str = Field(..., max_length=50, description="Unique plan code (e.g., RESTAURANT_PRO_299)")
    name: str = Field(..., max_length=100, description="Display name of the plan")
    description: Optional[str] = Field(None, description="Plan description")
    price: Decimal = Field(..., ge=0, description="Plan price")
    gst_applicable: bool = Field(True, description="Whether GST is applicable")
    discount_pct: Decimal = Field(Decimal("0.00"), ge=0, le=100, description="Discount percentage")
    currency: str = Field("INR", max_length=10, description="Currency code")
    billing_cycle: str = Field("MONTHLY", max_length=20, description="Billing cycle: MONTHLY, QUARTERLY, YEARLY")
    duration_days: int = Field(..., gt=0, description="Duration in days")
    features: List[Any] = Field(default_factory=list, description="List of features included")
    is_active: bool = Field(True, description="Whether the plan is active")
    is_popular: bool = Field(False, description="Whether the plan is marked as popular")


class SubscriptionPlanCreate(SubscriptionPlanBase):
    pass


class SubscriptionPlanUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = None
    price: Optional[Decimal] = Field(None, ge=0)
    gst_applicable: Optional[bool] = None
    discount_pct: Optional[Decimal] = Field(None, ge=0, le=100)
    currency: Optional[str] = Field(None, max_length=10)
    billing_cycle: Optional[str] = Field(None, max_length=20)
    duration_days: Optional[int] = Field(None, gt=0)
    features: Optional[List[Any]] = None
    is_active: Optional[bool] = None
    is_popular: Optional[bool] = None


class SubscriptionPlanResponse(SubscriptionPlanBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# Tenant Subscription Schemas
class TenantSubscriptionBase(BaseModel):
    tenant_id: UUID = Field(..., description="Tenant ID")
    outlet_id: Optional[UUID] = Field(None, description="Outlet/Branch ID (null for tenant-level)")
    plan_id: UUID = Field(..., description="Subscription plan ID")
    status: str = Field("ACTIVE", max_length=30, description="Status: ACTIVE, TRIAL, EXPIRED, CANCELLED, PENDING_PAYMENT")
    price_paid: Decimal = Field(..., ge=0, description="Price paid for this subscription")
    currency: str = Field("INR", max_length=10, description="Currency code")
    started_at: datetime = Field(..., description="Subscription start date")
    expires_at: datetime = Field(..., description="Subscription expiry date")
    payment_method: Optional[str] = Field(None, max_length=50, description="Payment method used")
    payment_reference: Optional[str] = Field(None, max_length=100, description="Payment reference ID")
    invoice_number: Optional[str] = Field(None, max_length=100, description="Invoice number")
    notes: Optional[str] = Field(None, description="Additional notes")
    auto_renew: bool = Field(True, description="Whether subscription auto-renews")
    purchased_by_id: Optional[UUID] = Field(None, description="User ID who purchased")


class TenantSubscriptionCreate(TenantSubscriptionBase):
    pass


class TenantSubscriptionUpdate(BaseModel):
    outlet_id: Optional[UUID] = None
    plan_id: Optional[UUID] = None
    status: Optional[str] = Field(None, max_length=30)
    price_paid: Optional[Decimal] = Field(None, ge=0)
    currency: Optional[str] = Field(None, max_length=10)
    started_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    payment_method: Optional[str] = Field(None, max_length=50)
    payment_reference: Optional[str] = Field(None, max_length=100)
    invoice_number: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = None
    auto_renew: Optional[bool] = None
    purchased_by_id: Optional[UUID] = None


class TenantSubscriptionResponse(TenantSubscriptionBase):
    id: UUID
    created_at: datetime
    updated_at: datetime
    plan: Optional[SubscriptionPlanResponse] = None

    model_config = ConfigDict(from_attributes=True)


# Subscription Payment Schemas
class SubscriptionPaymentBase(BaseModel):
    subscription_id: UUID = Field(..., description="Tenant subscription ID")
    tenant_id: UUID = Field(..., description="Tenant ID")
    amount: Decimal = Field(..., ge=0, description="Payment amount")
    currency: str = Field("INR", max_length=10, description="Currency code")
    payment_gateway: str = Field(..., max_length=50, description="Payment gateway: RAZORPAY, MANUAL_UPI, etc.")
    gateway_order_id: Optional[str] = Field(None, max_length=100, description="Gateway order ID")
    gateway_payment_id: Optional[str] = Field(None, max_length=100, description="Gateway payment ID")
    status: str = Field(..., max_length=30, description="Payment status: SUCCESS, FAILED, PENDING, REFUNDED")
    payment_date: datetime = Field(..., description="Payment date")
    notes: Optional[str] = Field(None, description="Payment notes")


class SubscriptionPaymentCreate(SubscriptionPaymentBase):
    pass


class SubscriptionPaymentUpdate(BaseModel):
    gateway_order_id: Optional[str] = Field(None, max_length=100)
    gateway_payment_id: Optional[str] = Field(None, max_length=100)
    status: Optional[str] = Field(None, max_length=30)
    payment_date: Optional[datetime] = None
    notes: Optional[str] = None


class SubscriptionPaymentResponse(SubscriptionPaymentBase):
    id: UUID
    subscription: Optional[TenantSubscriptionResponse] = None

    model_config = ConfigDict(from_attributes=True)


# Combined/Extended Schemas for API responses
class SubscriptionStatusResponse(BaseModel):
    """Response for subscription status check"""
    is_active: bool
    status: str
    plan_name: Optional[str] = None
    plan_code: Optional[str] = None
    expires_at: Optional[datetime] = None
    days_remaining: Optional[int] = None
    auto_renew: bool = True


class SubscriptionPlanWithSubscription(SubscriptionPlanResponse):
    """Subscription plan with current tenant's subscription info"""
    current_subscription: Optional[TenantSubscriptionResponse] = None


class CreateSubscriptionOrderRequest(BaseModel):
    """Request to create a Razorpay order for subscription"""
    plan_id: UUID = Field(..., description="Plan ID to subscribe to")
    outlet_id: Optional[UUID] = Field(None, description="Outlet ID (for branch-specific subscription)")
    billing_cycle: Optional[str] = Field(None, max_length=20, description="Override billing cycle")


class VerifySubscriptionPaymentRequest(BaseModel):
    """Request to verify Razorpay payment"""
    razorpay_order_id: str = Field(..., description="Razorpay order ID")
    razorpay_payment_id: str = Field(..., description="Razorpay payment ID")
    razorpay_signature: str = Field(..., description="Razorpay signature")
    subscription_id: Optional[UUID] = Field(None, description="Existing subscription ID (for renewals)")
    plan_id: Optional[UUID] = Field(None, description="Plan ID (for new subscriptions)")
    outlet_id: Optional[UUID] = Field(None, description="Outlet ID")


class SubscriptionInvoiceResponse(BaseModel):
    """Subscription invoice for PDF generation"""
    invoice_number: str
    invoice_date: datetime
    plan_name: str
    plan_code: str
    billing_cycle: str
    amount: Decimal
    gst_amount: Decimal
    total_amount: Decimal
    currency: str
    tenant_name: str
    tenant_address: Optional[str] = None
    tenant_gstin: Optional[str] = None
    outlet_name: Optional[str] = None
    outlet_address: Optional[str] = None
    payment_method: str
    payment_reference: Optional[str] = None
    subscription_period_start: datetime
    subscription_period_end: datetime


# Branch/Outlet subscription status
class BranchSubscriptionStatus(BaseModel):
    """Outlet/branch with its subscription status"""
    outlet_id: UUID
    outlet_name: str
    outlet_code: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    is_active: bool
    has_subscription: bool
    subscription_status: Optional[str] = None
    plan_name: Optional[str] = None
    plan_code: Optional[str] = None
    expires_at: Optional[datetime] = None
    days_remaining: Optional[int] = None
    auto_renew: bool = True