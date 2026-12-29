import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB

from .database import Base


class HotelHousekeepingTask(Base):
    __tablename__ = "hotel_housekeeping_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="CASCADE"), nullable=False, index=True)
    room_number = Column(String(30), nullable=True)
    task_type = Column(String(30), default="Checkout")  # Checkout, Stayover, DeepClean
    cleaning_type = Column(String(40), default="Checkout")
    status = Column(String(30), default="Dirty", index=True)  # Dirty, Assigned, Cleaning, Inspection, Clean, Available
    assigned_to = Column(UUID(as_uuid=True), nullable=True, index=True)
    assigned_staff = Column(String(150), nullable=True)
    supervisor_id = Column(UUID(as_uuid=True), nullable=True)
    checklist = Column(JSONB, default=dict)
    minibar_items = Column(JSONB, default=list)
    damage_notes = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    front_desk_note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HotelLostAndFound(Base):
    __tablename__ = "hotel_lost_and_found"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True)
    room_number = Column(String(30), nullable=True)
    reservation_id = Column(UUID(as_uuid=True), ForeignKey("hotel_reservations.id", ondelete="SET NULL"), nullable=True, index=True)
    guest_name = Column(String(150), nullable=True)
    item_name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    found_location = Column(String(150), nullable=True)
    found_by = Column(UUID(as_uuid=True), nullable=True)
    found_by_name = Column(String(150), nullable=True)
    status = Column(String(30), default="Stored")  # Stored, Claimed, Disposed
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelHousekeepingLinen(Base):
    __tablename__ = "hotel_housekeeping_linen"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    item_name = Column(String(150), nullable=False)
    clean_count = Column(Integer, default=0, nullable=False)
    laundry_count = Column(Integer, default=0, nullable=False)
    damaged_count = Column(Integer, default=0, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class HotelHousekeepingMinibar(Base):
    __tablename__ = "hotel_housekeeping_minibar"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True)
    room_number = Column(String(30), nullable=False)
    items_summary = Column(Text, nullable=False)
    amount = Column(Numeric(12, 2), default=0, nullable=False)
    recorded_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class HotelHousekeepingDamageReport(Base):
    __tablename__ = "hotel_housekeeping_damage_reports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True)
    room_number = Column(String(30), nullable=True)
    reservation_id = Column(UUID(as_uuid=True), ForeignKey("hotel_reservations.id", ondelete="SET NULL"), nullable=True, index=True)
    guest_name = Column(String(150), nullable=True)
    item_name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    estimated_cost = Column(Numeric(12, 2), default=0, nullable=False)
    severity = Column(String(30), default="Medium", nullable=False)  # Low, Medium, High
    status = Column(String(30), default="Reported", nullable=False)  # Reported, InProgress, Resolved, ChargedToGuest
    charge_to_guest = Column(Boolean, default=True, nullable=False)
    replacement_item_id = Column(UUID(as_uuid=True), nullable=True)
    replacement_qty = Column(Numeric(12, 3), default=0)
    posted_to_folio = Column(Boolean, default=False, nullable=False)
    reported_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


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


class HotelHousekeepingNote(Base):
    __tablename__ = "hotel_housekeeping_notes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    reservation_id = Column(UUID(as_uuid=True), ForeignKey("hotel_reservations.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True)
    room_number = Column(String(30), nullable=True)
    note_type = Column(String(40), nullable=False)  # Checklist, Minibar, Damage, Missing, Consumable
    note = Column(Text, nullable=False)
    amount = Column(Numeric(12, 2), default=0, nullable=False)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class HotelMaintenanceTicket(Base):
    __tablename__ = "hotel_maintenance_tickets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_code = Column(String(40), unique=True, nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True, index=True)
    room_number = Column(String(30), nullable=True)
    area_label = Column(String(150), nullable=True)
    category = Column(String(40), nullable=False)  # Electrical, Plumbing, AC, Furniture, Equipment
    issue = Column(Text, nullable=True)
    priority = Column(String(20), default="Medium")  # Low, Medium, High, Urgent
    description = Column(Text, nullable=False)
    status = Column(String(30), default="Pending", index=True)  # Pending, InProgress, Completed, Cancelled
    blocks_room = Column(Boolean, default=False)
    previous_room_status = Column(String(30), nullable=True)
    estimated_cost = Column(Numeric(12, 2), default=0)
    actual_cost = Column(Numeric(12, 2), default=0)
    cost = Column(Numeric(12, 2), default=0)
    assigned_to = Column(UUID(as_uuid=True), nullable=True)
    assigned_to_name = Column(String(150), nullable=True)
    assigned_staff_id = Column(UUID(as_uuid=True), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
