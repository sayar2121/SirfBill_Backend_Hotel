import uuid
from datetime import datetime
from sqlalchemy import Column, String, Numeric, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB

from .database import Base


class HotelHousekeepingTask(Base):
    __tablename__ = "hotel_housekeeping_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    task_type = Column(String(30), default="Checkout")  # Checkout, Stayover, DeepClean
    status = Column(String(30), default="Dirty", index=True)  # Dirty, Assigned, Cleaning, Inspection, Clean, Available
    assigned_to = Column(UUID(as_uuid=True), nullable=True, index=True)
    supervisor_id = Column(UUID(as_uuid=True), nullable=True)
    checklist = Column(JSONB, default=list)
    minibar_items = Column(JSONB, default=list)
    damage_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HotelLostAndFound(Base):
    __tablename__ = "hotel_lost_and_found"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True)
    item_name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    found_by = Column(UUID(as_uuid=True), nullable=True)
    status = Column(String(30), default="Stored")  # Stored, Claimed, Disposed
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelRoomServiceOrder(Base):
    __tablename__ = "hotel_room_service_orders"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    folio_id = Column(UUID(as_uuid=True), ForeignKey("hotel_folios.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    service_type = Column(String(30), nullable=False)  # Food, Beverage, Laundry, WakeUpCall, Amenity
    items = Column(JSONB, default=list)
    notes = Column(Text, nullable=True)
    status = Column(String(30), default="Requested", index=True)  # Requested, Assigned, InProgress, Delivered
    assigned_to = Column(UUID(as_uuid=True), nullable=True)
    total_amount = Column(Numeric(12, 2), default=0)
    posted_to_folio = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelMaintenanceTicket(Base):
    __tablename__ = "hotel_maintenance_tickets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True, index=True)
    category = Column(String(40), nullable=False)  # Electrical, Plumbing, AC, Furniture, Equipment
    priority = Column(String(20), default="Medium")  # Low, Medium, High, Urgent
    description = Column(Text, nullable=False)
    status = Column(String(30), default="Open", index=True)  # Open, InProgress, Completed, Approved
    blocks_room = Column(Boolean, default=False)
    cost = Column(Numeric(12, 2), default=0)
    assigned_to = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
