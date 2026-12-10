from decimal import Decimal
from typing import Optional, List, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field


class HousekeepingTaskCreate(BaseModel):
    property_id: UUID
    room_id: UUID
    task_type: str = "Checkout"  # Checkout, Stayover, DeepClean
    assigned_to: Optional[UUID] = None


class HousekeepingStatusUpdate(BaseModel):
    status: str  # Dirty, Assigned, Cleaning, Inspection, Clean, Available
    assigned_to: Optional[UUID] = None
    checklist: Optional[List[Dict[str, Any]]] = None
    minibar_items: Optional[List[Dict[str, Any]]] = None
    damage_notes: Optional[str] = None


class LostAndFoundCreate(BaseModel):
    property_id: UUID
    room_id: Optional[UUID] = None
    item_name: str
    description: Optional[str] = None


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
    category: str  # Electrical, Plumbing, AC, Furniture, Equipment
    priority: str = "Medium"
    description: str
    blocks_room: bool = False


class MaintenanceStatusUpdate(BaseModel):
    status: str  # Open, InProgress, Completed, Approved
    cost: Optional[Decimal] = None
    assigned_to: Optional[UUID] = None
