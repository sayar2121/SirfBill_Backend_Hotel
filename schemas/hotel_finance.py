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
    name: str
    capacity: int = 100
    base_rent: Decimal = Decimal("0.00")
    amenities: List[str] = Field(default_factory=list)


class EventBookingCreate(BaseModel):
    property_id: UUID
    hall_id: UUID
    client_name: str
    client_phone: str
    event_type: str
    event_date: date
    hall_rent: Decimal = Decimal("0.00")
    catering_amount: Decimal = Decimal("0.00")
    decoration_amount: Decimal = Decimal("0.00")
    additional_services: Decimal = Decimal("0.00")
    advance_paid: Decimal = Decimal("0.00")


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
