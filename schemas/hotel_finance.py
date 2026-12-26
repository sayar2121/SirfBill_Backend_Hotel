from datetime import date
from decimal import Decimal
from typing import Optional, List, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class AccountCreate(BaseModel):
    property_id: UUID
    code: str
    name: str
    account_type: str  # Asset, Liability, Equity, Revenue, Expense


class JournalLineInput(BaseModel):
    account_id: UUID
    cost_centre: Optional[str] = None
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")


class JournalEntryCreate(BaseModel):
    property_id: UUID
    entry_date: Optional[date] = None
    reference_type: Optional[str] = None
    reference_id: Optional[str] = None
    narration: Optional[str] = None
    lines: List[JournalLineInput]

    @model_validator(mode="after")
    def check_balanced(self):
        total_debit = sum(l.debit for l in self.lines)
        total_credit = sum(l.credit for l in self.lines)
        if total_debit != total_credit or total_debit <= 0:
            raise ValueError("Double-entry journal must balance (total_debit == total_credit > 0)")
        return self


class BanquetHallCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    name: str
    hall_type: str = "Banquet Hall"
    floor_number: Optional[int] = None
    capacity: int = Field(default=100, ge=1)
    base_rent: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    pricing_by_event_type: Dict[str, Any] = Field(default_factory=dict)
    amenities: List[str] = Field(default_factory=list)
    photos: List[str] = Field(default_factory=list)
    area_sqft: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    dimensions: Optional[str] = None
    theater_capacity: Optional[int] = Field(default=None, ge=0)
    banquet_capacity: Optional[int] = Field(default=None, ge=0)
    catering_included: bool = False
    is_outdoor: bool = False
    parking_slots: Optional[int] = Field(default=None, ge=0)
    description: Optional[str] = None
    is_active: bool = True
    status: str = Field(default="Available", pattern="^(Available|Maintenance|Inactive)$")


class BanquetHallUpdate(BaseModel):
    building_id: Optional[UUID] = None
    name: Optional[str] = None
    hall_type: Optional[str] = None
    floor_number: Optional[int] = None
    capacity: Optional[int] = Field(default=None, ge=1)
    base_rent: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    pricing_by_event_type: Optional[Dict[str, Any]] = None
    amenities: Optional[List[str]] = None
    photos: Optional[List[str]] = None
    area_sqft: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    dimensions: Optional[str] = None
    theater_capacity: Optional[int] = Field(default=None, ge=0)
    banquet_capacity: Optional[int] = Field(default=None, ge=0)
    catering_included: Optional[bool] = None
    is_outdoor: Optional[bool] = None
    parking_slots: Optional[int] = Field(default=None, ge=0)
    description: Optional[str] = None
    is_active: Optional[bool] = None


class BanquetHallStatusUpdate(BaseModel):
    """Manual status override for a banquet hall."""
    status: str = Field(
        ...,
        pattern="^(Dirty|Assigned|Cleaning|Inspection|Clean|Available|Maintenance|Inactive|Booked|Quoted|Reserved)$",
    )


class BanquetPackageCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    name: str
    category: str = "Catering"
    event_type: Optional[str] = None
    price: Decimal = Field(..., ge=Decimal("0.00"))
    unit: str = "flat"
    description: Optional[str] = None
    is_active: bool = True


class BanquetPackageUpdate(BaseModel):
    building_id: Optional[UUID] = None
    name: Optional[str] = None
    category: Optional[str] = None
    event_type: Optional[str] = None
    price: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    unit: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None


class EventBookingCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    hall_id: UUID
    event_title: Optional[str] = None
    client_name: str
    client_phone: str
    client_email: Optional[str] = None
    event_type: str
    event_date: date
    event_end_date: Optional[date] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    expected_guests: int = Field(default=50, ge=1)
    hall_rent: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    catering_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    decoration_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    additional_services: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    discount_percentage: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("100.00"))
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    advance_paid: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    payment_mode: str = "Cash"
    packages: List[Dict[str, Any]] = Field(default_factory=list)
    notes: Optional[str] = None
    status: str = "Confirmed"

    @model_validator(mode="after")
    def validate_event_dates(self):
        if self.event_end_date is not None and self.event_end_date < self.event_date:
            raise ValueError("event_end_date must be on or after event_date")
        return self


class EventBookingUpdate(BaseModel):
    building_id: Optional[UUID] = None
    hall_id: Optional[UUID] = None
    event_title: Optional[str] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    client_email: Optional[str] = None
    event_type: Optional[str] = None
    event_date: Optional[date] = None
    event_end_date: Optional[date] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    expected_guests: Optional[int] = Field(default=None, ge=1)
    hall_rent: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    catering_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    decoration_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    additional_services: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    discount_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    discount_percentage: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
    tax_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    packages: Optional[List[Dict[str, Any]]] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class EventPaymentRequest(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    mode: str = "Cash"
    reference_no: Optional[str] = None
    settle_and_complete: bool = False


class InventoryItemCreate(BaseModel):
    property_id: UUID
    store_name: str = "Main Store"
    department: str = "General"
    name: str
    category: str
    unit: str = "pcs"
    min_stock_alert: Decimal = Decimal("0.00")


class StockMovementCreate(BaseModel):
    item_id: UUID
    movement_type: str  # StockIn, StockOut, Transfer, Wastage, Audit
    quantity: Decimal
    reference: Optional[str] = None


class VendorCreate(BaseModel):
    property_id: UUID
    name: str
    phone: Optional[str] = None
    gstin: Optional[str] = None


class PurchaseOrderCreate(BaseModel):
    property_id: UUID
    vendor_id: UUID
    total_amount: Decimal
    items: List[Dict[str, Any]] = Field(default_factory=list)
