import uuid
from sqlalchemy import Column, String, DateTime, Boolean, Numeric, Integer, Text, JSON, UUID as SQLUUID, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .database import Base
from utils.timezone import get_current_time


class HardwareProduct(Base):
    """
    Hardware product catalog for POS equipment, printers, KDS screens, etc.
    """
    __tablename__ = "hardware_products"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    sku = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(200), nullable=False, index=True)
    category = Column(String(50), nullable=False, index=True)  # PRINTER, TERMINAL, KDS, PDA, SCANNER, ROUTER, etc.
    brand = Column(String(100), nullable=False)
    model_number = Column(String(100), nullable=True)
    short_description = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    specifications = Column(JSON, default=dict, nullable=False)  # Technical specs
    features = Column(JSON, default=list, nullable=False)  # Key features list
    price = Column(Numeric(10, 2), nullable=False)  # Base price
    offer_price = Column(Numeric(10, 2), nullable=True)  # Discounted/offer price
    mrp = Column(Numeric(10, 2), nullable=True)  # Maximum retail price
    discount_pct = Column(Numeric(5, 2), nullable=False, default=0.00)
    tax_rate = Column(Numeric(5, 2), nullable=False, default=18.00)  # GST rate
    primary_image_url = Column(Text, nullable=True)
    images = Column(JSON, default=list, nullable=False)  # Additional images
    stock_quantity = Column(Integer, nullable=False, default=0)
    in_stock = Column(Boolean, nullable=False, default=True)
    warranty_months = Column(Integer, nullable=False, default=12)
    is_popular = Column(Boolean, nullable=False, default=False)
    is_featured = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)

    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Relationships
    orders = relationship("HardwareOrder", back_populates="product")


class HardwareOrder(Base):
    """
    Hardware purchase orders placed by restaurants.
    Supports both HARDWARE and SERVICE_PLAN order types.
    """
    __tablename__ = "hardware_orders"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    outlet_id = Column(UUID(as_uuid=True), ForeignKey('restaurant_outlets.id', ondelete='SET NULL'), nullable=True, index=True)
    product_id = Column(UUID(as_uuid=True), ForeignKey('hardware_products.id', ondelete='RESTRICT'), nullable=True, index=True)
    
    order_number = Column(String(50), unique=True, nullable=False, index=True)
    quantity = Column(Integer, nullable=False)
    unit_price = Column(Numeric(10, 2), nullable=False)
    total_price = Column(Numeric(10, 2), nullable=False)
    
    # For SERVICE_PLAN orders (plan_id references service_plans.plan_code)
    plan_id = Column(String(100), nullable=True)  # Service plan code
    plan_name = Column(String(150), nullable=True)
    plan_price = Column(Numeric(10, 2), nullable=False, default=0.00)
    
    order_type = Column(String(30), nullable=False, default='HARDWARE')  # HARDWARE, SERVICE_PLAN
    order_source = Column(String(30), nullable=False, default='DASHBOARD')  # DASHBOARD, API, POS
    
    contact_name = Column(String(150), nullable=False)
    contact_phone = Column(String(30), nullable=False)
    contact_email = Column(String(120), nullable=True)
    shipping_address = Column(Text, nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    pincode = Column(String(20), nullable=True)
    
    status = Column(String(30), nullable=False, index=True)  # PENDING, CONFIRMED, PROCESSING, SHIPPED, DELIVERED, CANCELLED, RETURNED
    payment_status = Column(String(30), nullable=False, index=True)  # PENDING, PAID, PARTIAL, REFUNDED, FAILED
    payment_method = Column(String(50), nullable=True)  # UPI, CARD, COD, RAZORPAY, BANK_TRANSFER
    payment_reference = Column(String(100), nullable=True)
    
    tracking_number = Column(String(100), nullable=True)
    courier_partner = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)

    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Relationships
    product = relationship("HardwareProduct", back_populates="orders")
    outlet = relationship("RestaurantOutlet", backref="hardware_orders")