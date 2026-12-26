from datetime import date
from decimal import Decimal
from typing import Optional, List, Literal
from uuid import UUID
from pydantic import BaseModel, Field


class StoreCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    name: str
    code: str
    department: str = "General"
    manager_name: Optional[str] = None
    is_active: bool = True


class StoreUpdate(BaseModel):
    building_id: Optional[UUID] = None
    name: Optional[str] = None
    code: Optional[str] = None
    department: Optional[str] = None
    manager_name: Optional[str] = None
    is_active: Optional[bool] = None


class UnitCreate(BaseModel):
    property_id: UUID
    name: str
    short_code: str


class CategoryCreate(BaseModel):
    property_id: UUID
    name: str
    description: Optional[str] = None


class InventoryItemCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    store_id: Optional[UUID] = None
    vendor_id: Optional[UUID] = None
    store_name: Optional[str] = None
    department: str = "General"
    item_code: Optional[str] = None
    name: str
    category: str
    unit: str = "Pcs"
    current_stock: Decimal = Field(default=Decimal("0.000"), ge=Decimal("0"))
    min_stock: Decimal = Field(default=Decimal("0.000"), ge=Decimal("0"))
    reorder_qty: Decimal = Field(default=Decimal("0.000"), ge=Decimal("0"))
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    hsn_code: Optional[str] = None
    gst_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    storage_location: Optional[str] = None
    photo_url: Optional[str] = None
    notes: Optional[str] = None
    batch_number: Optional[str] = None
    expiry_date: Optional[date] = None
    is_active: bool = True


class InventoryItemUpdate(BaseModel):
    building_id: Optional[UUID] = None
    store_id: Optional[UUID] = None
    vendor_id: Optional[UUID] = None
    store_name: Optional[str] = None
    department: Optional[str] = None
    item_code: Optional[str] = None
    name: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    current_stock: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    min_stock: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    reorder_qty: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    unit_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    hsn_code: Optional[str] = None
    gst_rate: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    storage_location: Optional[str] = None
    photo_url: Optional[str] = None
    notes: Optional[str] = None
    batch_number: Optional[str] = None
    expiry_date: Optional[date] = None
    is_active: Optional[bool] = None


class StockMovementCreate(BaseModel):
    property_id: UUID
    item_id: UUID
    store_id: Optional[UUID] = None
    movement_type: Literal["IN", "OUT"]
    quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    reference_no: Optional[str] = None
    department: Optional[str] = None
    notes: Optional[str] = None


class StockTransferCreate(BaseModel):
    property_id: UUID
    item_id: UUID
    from_store_id: UUID
    to_store_id: UUID
    quantity: Decimal = Field(..., gt=Decimal("0"))
    transfer_type: Literal["InterDepartment", "InterBuilding"] = "InterDepartment"
    request_type: Literal["Transfer", "Request"] = "Transfer"
    from_building_id: Optional[UUID] = None
    to_building_id: Optional[UUID] = None
    transport_staff_id: Optional[UUID] = None
    transport_person_name: Optional[str] = None
    transport_person_phone: Optional[str] = None
    vehicle_no: Optional[str] = None
    status: Optional[Literal["Initiated", "Requested", "Approved", "Dispatched", "Received", "Rejected"]] = None
    notes: Optional[str] = None


class StockTransferStatusUpdate(BaseModel):
    status: Literal["Initiated", "Approved", "Dispatched", "Received", "Rejected"]
    transport_staff_id: Optional[UUID] = None
    transport_person_name: Optional[str] = None
    transport_person_phone: Optional[str] = None
    vehicle_no: Optional[str] = None
    notes: Optional[str] = None


class StockAdjustmentCreate(BaseModel):
    property_id: UUID
    item_id: UUID
    store_id: Optional[UUID] = None
    adjusted_qty: Decimal = Field(..., ge=Decimal("0"))
    reason: str
    notes: Optional[str] = None


class BatchCreate(BaseModel):
    property_id: UUID
    item_id: UUID
    store_id: Optional[UUID] = None
    batch_number: str
    quantity: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    expiry_date: Optional[date] = None
    received_date: Optional[date] = None


class WastageCreate(BaseModel):
    property_id: UUID
    item_id: UUID
    store_id: Optional[UUID] = None
    batch_id: Optional[UUID] = None
    batch_number: Optional[str] = None
    quantity: Decimal = Field(..., gt=Decimal("0"))
    reason: str
    wastage_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    reported_by: Optional[str] = None
    notes: Optional[str] = None


class AuditItemInput(BaseModel):
    item_id: UUID
    system_qty: Decimal
    physical_qty: Decimal = Field(..., ge=Decimal("0"))
    variance: Optional[Decimal] = None
    notes: Optional[str] = None


class StockAuditCreate(BaseModel):
    property_id: UUID
    store_id: Optional[UUID] = None
    audit_date: Optional[date] = None
    items: List[AuditItemInput]
    auto_adjust: bool = False


class ConsumptionCreate(BaseModel):
    property_id: UUID
    store_id: Optional[UUID] = None
    item_id: UUID
    department: str
    quantity: Decimal = Field(..., gt=Decimal("0"))
    reference_type: Optional[str] = None
    reference_id: Optional[str] = None
    notes: Optional[str] = None
