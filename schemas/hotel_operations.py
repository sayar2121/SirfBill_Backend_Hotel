from decimal import Decimal
from typing import Optional, List, Dict, Any, Union
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field


class HousekeepingTaskCreate(BaseModel):
    property_id: UUID
    room_id: UUID
    room_number: Optional[str] = None
    task_type: str = "Checkout"  # Checkout, Stayover, DeepClean
    cleaning_type: Optional[str] = None
    assigned_to: Optional[UUID] = None
    assigned_staff: Optional[str] = None
    status: str = "Dirty"
    checklist: Optional[Union[Dict[str, bool], List[Dict[str, Any]]]] = None
    minibar_items: Optional[List[Dict[str, Any]]] = None
    damage_notes: Optional[str] = None
    notes: Optional[str] = None
    front_desk_note: Optional[str] = None


class HousekeepingStatusUpdate(BaseModel):
    status: str  # Dirty, Assigned, Cleaning, Inspection, Clean, Available
    assigned_to: Optional[UUID] = None
    checklist: Optional[Union[Dict[str, bool], List[Dict[str, Any]]]] = None
    minibar_items: Optional[List[Dict[str, Any]]] = None
    damage_notes: Optional[str] = None
    notes: Optional[str] = None
    front_desk_note: Optional[str] = None


class HousekeepingConsumableItemInput(BaseModel):
    item_id: UUID
    quantity: Decimal = Field(..., gt=Decimal("0"))
    charge_to_guest: bool = False
    unit_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))


class HousekeepingConsumablesCreate(BaseModel):
    property_id: UUID
    room_id: UUID
    room_number: Optional[str] = None
    store_id: Optional[UUID] = None
    items: List[HousekeepingConsumableItemInput]
    notes: Optional[str] = None


class LostAndFoundCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    room_number: Optional[str] = None
    item_name: str
    description: Optional[str] = None
    found_location: Optional[str] = None
    found_by_name: Optional[str] = None


class LostAndFoundStatusUpdate(BaseModel):
    status: str  # Stored, Claimed, Disposed


class LinenCreate(BaseModel):
    property_id: UUID
    item_name: str
    clean_count: int = Field(default=0, ge=0)
    laundry_count: int = Field(default=0, ge=0)
    damaged_count: int = Field(default=0, ge=0)
    notes: Optional[str] = None
    inventory_item_id: Optional[UUID] = None
    deduct_qty: Optional[int] = Field(default=None, ge=0)
    store_id: Optional[UUID] = None


class LinenUpdate(BaseModel):
    clean_count: Optional[int] = Field(default=None, ge=0)
    laundry_count: Optional[int] = Field(default=None, ge=0)
    damaged_count: Optional[int] = Field(default=None, ge=0)
    notes: Optional[str] = None
    inventory_item_id: Optional[UUID] = None
    deduct_qty: Optional[int] = Field(default=None, ge=0)
    store_id: Optional[UUID] = None


class MinibarCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    room_number: str
    items_summary: str
    amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    items: Optional[List[Dict[str, Any]]] = None
    store_id: Optional[UUID] = None
    charge_to_guest: bool = True


class DamageReportCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    room_number: Optional[str] = None
    reservation_id: Optional[UUID] = None
    item_name: str
    description: Optional[str] = None
    estimated_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    severity: str = "Medium"  # Low, Medium, High
    charge_to_guest: bool = True
    replacement_item_id: Optional[UUID] = None
    replacement_qty: Optional[Decimal] = Field(default=None, ge=Decimal("0"))


class DamageReportStatusUpdate(BaseModel):
    status: str  # Reported, InProgress, Resolved, ChargedToGuest, Due
    payment_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    payment_mode: str = "Cash"
    reference_no: Optional[str] = None


class DamageNoticeEmailRequest(BaseModel):
    property_id: UUID
    reservation_id: UUID
    room_number: Optional[str] = None
    guest_name: str
    guest_email: EmailStr
    amount: Decimal = Field(..., ge=Decimal("0"))
    item_details: str
    subject: str
    message: str


class RoomServiceOrderCreate(BaseModel):
    property_id: UUID
    folio_id: UUID
    room_id: UUID
    service_type: str  # Food, Beverage, Laundry, WakeUpCall, Amenity
    items: List[Dict[str, Any]] = Field(default_factory=list)
    notes: Optional[str] = None
    total_amount: Decimal = Decimal("0.00")


class RoomServiceStatusUpdate(BaseModel):
    status: str  # Requested, Assigned, InProgress, Delivered
    assigned_to: Optional[UUID] = None


class MaintenanceTicketCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    room_number: Optional[str] = None
    area_label: Optional[str] = None
    category: str  # Electrical, Plumbing, AC, Furniture, Equipment
    issue: Optional[str] = None
    description: Optional[str] = None
    priority: str = "Medium"
    assigned_to: Optional[str | UUID] = None
    assigned_staff_id: Optional[UUID] = None
    block_room: Optional[bool] = None
    blocks_room: bool = False
    estimated_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    notes: Optional[str] = None
    status: str = "Pending"


class MaintenanceTicketUpdate(BaseModel):
    status: Optional[str] = None  # Pending, InProgress, Completed, Cancelled
    actual_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    cost: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    estimated_cost: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    notes: Optional[str] = None
    assigned_to: Optional[str | UUID] = None
    assigned_staff_id: Optional[UUID] = None
    priority: Optional[str] = None
    block_room: Optional[bool] = None


class MaintenanceStatusUpdate(BaseModel):
    status: str  # Open, InProgress, Completed, Approved, Cancelled
    cost: Optional[Decimal] = None
    actual_cost: Optional[Decimal] = None
    notes: Optional[str] = None
    assigned_to: Optional[str | UUID] = None
