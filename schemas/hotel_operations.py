from decimal import Decimal
from typing import Optional, List, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field


class HousekeepingTaskCreate(BaseModel):
    property_id: UUID
    room_id: UUID
    room_number: Optional[str] = None
    task_type: str = "Checkout"  # Checkout, Stayover, DeepClean
    cleaning_type: Optional[str] = None
    assigned_to: Optional[UUID] = None
    assigned_staff: Optional[str] = None
    status: str = "Dirty"


class HousekeepingStatusUpdate(BaseModel):
    status: str  # Dirty, Assigned, Cleaning, Inspection, Clean, Available
    assigned_to: Optional[UUID] = None
    checklist: Optional[List[Dict[str, Any]]] = None
    minibar_items: Optional[List[Dict[str, Any]]] = None
    damage_notes: Optional[str] = None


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


class MinibarCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    room_number: str
    items_summary: str
    amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class DamageReportCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    room_number: Optional[str] = None
    item_name: str
    description: Optional[str] = None
    estimated_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    severity: str = "Medium"  # Low, Medium, High


class DamageReportStatusUpdate(BaseModel):
    status: str  # Reported, InProgress, Resolved, ChargedToGuest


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
