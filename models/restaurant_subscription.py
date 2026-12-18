import uuid
from sqlalchemy import Column, String, DateTime, Boolean, Numeric, Integer, Text, JSON, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .database import Base
from utils.timezone import get_current_time


class SubscriptionPlan(Base):
    """
    Platform subscription tiers (SaaS licensing plans).
    Examples: SILVER, GOLD, PLATINUM, ENTERPRISE or RESTAURANT_PRO_299
    """
    __tablename__ = "subscription_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    plan_code = Column(String(50), unique=True, nullable=False, index=True)  # e.g., RESTAURANT_PRO_299, SILVER, GOLD
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    price = Column(Numeric(10, 2), nullable=False)
    gst_applicable = Column(Boolean, server_default='true', nullable=False)
    discount_pct = Column(Numeric(5, 2), server_default='0.00', nullable=False)
    currency = Column(String(10), nullable=False, default='INR')
    billing_cycle = Column(String(20), nullable=False, default='MONTHLY')  # MONTHLY, QUARTERLY, YEARLY
    duration_days = Column(Integer, nullable=False)  # e.g., 30, 90, 365
    features = Column(JSON, default=list, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    is_popular = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Relationships
    tenant_subscriptions = relationship("TenantSubscription", back_populates="plan")


class TenantSubscription(Base):
    """
    Active tenant/branch subscription license and validity.
    Each tenant (restaurant/hotel) can have multiple branch/building subscriptions.
    tenant_id is a UUID identifier for the organization (no separate tenants table).
    For restaurants: outlet_id references restaurant_outlets
    For hotels: building_id references hotel_buildings
    """
    __tablename__ = "tenant_subscriptions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)  # Organization/tenant identifier
    outlet_id = Column(UUID(as_uuid=True), ForeignKey('restaurant_outlets.id', ondelete='SET NULL'), nullable=True, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey('hotel_buildings.id', ondelete='SET NULL'), nullable=True, index=True)
    plan_id = Column(UUID(as_uuid=True), ForeignKey('subscription_plans.id', ondelete='RESTRICT'), nullable=False, index=True)
    status = Column(String(30), nullable=False, default='ACTIVE', index=True)  # ACTIVE, TRIAL, EXPIRED, CANCELLED, PENDING_PAYMENT
    price_paid = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(10), nullable=False, default='INR')
    started_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    payment_method = Column(String(50), nullable=True)  # UPI, RAZORPAY, FREE_TRIAL, MANUAL_UPI, etc.
    payment_reference = Column(String(100), nullable=True)
    invoice_number = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    auto_renew = Column(Boolean, nullable=False, default=True)
    purchased_by_id = Column(UUID(as_uuid=True), ForeignKey('users.id', ondelete='SET NULL'), nullable=True)

    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Relationships
    plan = relationship("SubscriptionPlan", back_populates="tenant_subscriptions")
    payments = relationship("SubscriptionPayment", back_populates="subscription", cascade="all, delete-orphan")
    outlet = relationship("RestaurantOutlet", foreign_keys=[outlet_id])
    building = relationship("HotelBuilding", foreign_keys=[building_id])


class SubscriptionPayment(Base):
    """
    Razorpay gateway payment invoices for platform renewals.
    Records all payment attempts for subscription renewals.
    tenant_id is a UUID identifier for the organization (no separate tenants table).
    """
    __tablename__ = "subscription_payments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    subscription_id = Column(UUID(as_uuid=True), ForeignKey('tenant_subscriptions.id', ondelete='CASCADE'), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)  # Organization/tenant identifier
    amount = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(10), nullable=False, default='INR')
    payment_gateway = Column(String(50), nullable=False)  # RAZORPAY, MANUAL_UPI, etc.
    gateway_order_id = Column(String(100), nullable=True)
    gateway_payment_id = Column(String(100), nullable=True)
    status = Column(String(30), nullable=False)  # SUCCESS, FAILED, PENDING, REFUNDED
    payment_date = Column(DateTime, nullable=False)
    notes = Column(Text, nullable=True)

    # Relationships
    subscription = relationship("TenantSubscription", back_populates="payments")