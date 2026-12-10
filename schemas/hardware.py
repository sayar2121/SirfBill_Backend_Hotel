from datetime import datetime
from decimal import Decimal
from typing import Optional, List, Any
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict


# Hardware Product Schemas
class HardwareProductBase(BaseModel):
    sku: str = Field(..., max_length=50, description="Unique SKU")
    name: str = Field(..., max_length=200, description="Product name")
    category: str = Field(..., max_length=50, description="Category: PRINTER, TERMINAL, KDS, PDA, SCANNER, ROUTER, etc.")
    brand: str = Field(..., max_length=100, description="Brand name")
    model_number: Optional[str] = Field(None, max_length=100, description="Model number")
    short_description: Optional[str] = Field(None, description="Short description")
    description: Optional[str] = Field(None, description="Full description")
    specifications: List[Any] = Field(default_factory=dict, description="Technical specifications")
    features: List[Any] = Field(default_factory=list, description="Key features")
    price: Decimal = Field(..., ge=0, description="Base price")
    offer_price: Optional[Decimal] = Field(None, ge=0, description="Offer/discounted price")
    mrp: Optional[Decimal] = Field(None, ge=0, description="Maximum retail price")
    discount_pct: Decimal = Field(Decimal("0.00"), ge=0, le=100, description="Discount percentage")
    tax_rate: Decimal = Field(Decimal("18.00"), ge=0, le=100, description="GST rate")
    primary_image_url: Optional[str] = Field(None, description="Primary image URL")
    images: List[Any] = Field(default_factory=list, description="Additional images")
    stock_quantity: int = Field(0, ge=0, description="Available stock")
    in_stock: bool = Field(True, description="Whether in stock")
    warranty_months: int = Field(12, ge=0, description="Warranty in months")
    is_popular: bool = Field(False, description="Mark as popular")
    is_featured: bool = Field(False, description="Mark as featured")
    is_active: bool = Field(True, description="Whether active")
    sort_order: int = Field(0, description="Display sort order")


class HardwareProductCreate(HardwareProductBase):
    pass


class HardwareProductUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=50)
    brand: Optional[str] = Field(None, max_length=100)
    model_number: Optional[str] = Field(None, max_length=100)
    short_description: Optional[str] = None
    description: Optional[str] = None
    specifications: Optional[List[Any]] = None
    features: Optional[List[Any]] = None
    price: Optional[Decimal] = Field(None, ge=0)
    offer_price: Optional[Decimal] = Field(None, ge=0)
    mrp: Optional[Decimal] = Field(None, ge=0)
    discount_pct: Optional[Decimal] = Field(None, ge=0, le=100)
    tax_rate: Optional[Decimal] = Field(None, ge=0, le=100)
    primary_image_url: Optional[str] = None
    images: Optional[List[Any]] = None
    stock_quantity: Optional[int] = Field(None, ge=0)
    in_stock: Optional[bool] = None
    warranty_months: Optional[int] = Field(None, ge=0)
    is_popular: Optional[bool] = None
    is_featured: Optional[bool] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class HardwareProductResponse(HardwareProductBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# Hardware Order Schemas
class HardwareOrderBase(BaseModel):
    tenant_id: UUID = Field(..., description="Tenant ID")
    outlet_id: Optional[UUID] = Field(None, description="Outlet/Branch ID")
    product_id: Optional[UUID] = Field(None, description="Hardware product ID (required for HARDWARE orders)")
    order_number: str = Field(..., max_length=50, description="Unique order number")
    quantity: int = Field(..., gt=0, description="Quantity ordered")
    unit_price: Decimal = Field(..., ge=0, description="Unit price")
    total_price: Decimal = Field(..., ge=0, description="Total price")
    plan_id: Optional[str] = Field(None, max_length=100, description="Service plan code (for SERVICE_PLAN orders)")
    plan_name: Optional[str] = Field(None, max_length=150, description="Service plan name")
    plan_price: Decimal = Field(Decimal("0.00"), ge=0, description="Service plan price")
    order_type: str = Field("HARDWARE", max_length=30, description="Order type: HARDWARE, SERVICE_PLAN")
    order_source: str = Field("DASHBOARD", max_length=30, description="Order source: DASHBOARD, API, POS")
    contact_name: str = Field(..., max_length=150, description="Contact person name")
    contact_phone: str = Field(..., max_length=30, description="Contact phone")
    contact_email: Optional[str] = Field(None, max_length=120, description="Contact email")
    shipping_address: Optional[str] = Field(None, description="Shipping address")
    city: Optional[str] = Field(None, max_length=100, description="City")
    state: Optional[str] = Field(None, max_length=100, description="State")
    pincode: Optional[str] = Field(None, max_length=20, description="Pincode")
    status: str = Field("PENDING", max_length=30, description="Order status")
    payment_status: str = Field("PENDING", max_length=30, description="Payment status")
    payment_method: Optional[str] = Field(None, max_length=50, description="Payment method")
    payment_reference: Optional[str] = Field(None, max_length=100, description="Payment reference")
    tracking_number: Optional[str] = Field(None, max_length=100, description="Tracking number")
    courier_partner: Optional[str] = Field(None, max_length=100, description="Courier partner")
    notes: Optional[str] = Field(None, description="Order notes")


class HardwareOrderCreate(HardwareOrderBase):
    pass


class HardwareOrderUpdate(BaseModel):
    outlet_id: Optional[UUID] = None
    product_id: Optional[UUID] = None
    quantity: Optional[int] = Field(None, gt=0)
    unit_price: Optional[Decimal] = Field(None, ge=0)
    total_price: Optional[Decimal] = Field(None, ge=0)
    plan_id: Optional[str] = Field(None, max_length=100)
    plan_name: Optional[str] = Field(None, max_length=150)
    plan_price: Optional[Decimal] = Field(None, ge=0)
    order_type: Optional[str] = Field(None, max_length=30)
    order_source: Optional[str] = Field(None, max_length=30)
    contact_name: Optional[str] = Field(None, max_length=150)
    contact_phone: Optional[str] = Field(None, max_length=30)
    contact_email: Optional[str] = Field(None, max_length=120)
    shipping_address: Optional[str] = None
    city: Optional[str] = Field(None, max_length=100)
    state: Optional[str] = Field(None, max_length=100)
    pincode: Optional[str] = Field(None, max_length=20)
    status: Optional[str] = Field(None, max_length=30)
    payment_status: Optional[str] = Field(None, max_length=30)
    payment_method: Optional[str] = Field(None, max_length=50)
    payment_reference: Optional[str] = Field(None, max_length=100)
    tracking_number: Optional[str] = Field(None, max_length=100)
    courier_partner: Optional[str] = Field(None, max_length=100)
    notes: Optional[str] = None


class HardwareOrderResponse(HardwareOrderBase):
    id: UUID
    created_at: datetime
    updated_at: datetime
    product: Optional[HardwareProductResponse] = None

    model_config = ConfigDict(from_attributes=True)


# Order status constants
class OrderStatus:
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    PROCESSING = "PROCESSING"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"
    RETURNED = "RETURNED"
    ALL = [PENDING, CONFIRMED, PROCESSING, SHIPPED, DELIVERED, CANCELLED, RETURNED]


class PaymentStatus:
    PENDING = "PENDING"
    PAID = "PAID"
    PARTIAL = "PARTIAL"
    REFUNDED = "REFUNDED"
    FAILED = "FAILED"
    ALL = [PENDING, PAID, PARTIAL, REFUNDED, FAILED]


class OrderType:
    HARDWARE = "HARDWARE"
    SERVICE_PLAN = "SERVICE_PLAN"
    ALL = [HARDWARE, SERVICE_PLAN]


class OrderSource:
    DASHBOARD = "DASHBOARD"
    API = "API"
    POS = "POS"
    ALL = [DASHBOARD, API, POS]


# Category constants for hardware products
class HardwareCategory:
    PRINTER = "PRINTER"
    TERMINAL = "TERMINAL"
    KDS = "KDS"
    PDA = "PDA"
    SCANNER = "SCANNER"
    ROUTER = "ROUTER"
    CASH_DRAWER = "CASH_DRAWER"
    DISPLAY = "DISPLAY"
    ACCESSORY = "ACCESSORY"
    ALL = [PRINTER, TERMINAL, KDS, PDA, SCANNER, ROUTER, CASH_DRAWER, DISPLAY, ACCESSORY]