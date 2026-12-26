import uuid
from datetime import datetime, date
from sqlalchemy import Column, String, Numeric, Boolean, Date, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB

from .database import Base


class HotelInventoryStore(Base):
    __tablename__ = "hotel_inventory_stores"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(120), nullable=False)
    code = Column(String(40), nullable=False, index=True)
    department = Column(String(80), nullable=False, default="General")
    manager_name = Column(String(120), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HotelInventoryUnit(Base):
    __tablename__ = "hotel_inventory_units"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(60), nullable=False)
    short_code = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryCategory(Base):
    __tablename__ = "hotel_inventory_categories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryTransfer(Base):
    __tablename__ = "hotel_inventory_transfers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    from_store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="CASCADE"), nullable=False, index=True)
    to_store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="CASCADE"), nullable=False, index=True)
    transfer_type = Column(String(30), default="InterDepartment", nullable=False)  # InterDepartment, InterBuilding
    request_type = Column(String(20), default="Transfer", nullable=False)  # Transfer, Request
    from_building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True)
    to_building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True)
    transport_staff_id = Column(UUID(as_uuid=True), nullable=True)
    transport_person_name = Column(String(120), nullable=True)
    transport_person_phone = Column(String(40), nullable=True)
    vehicle_no = Column(String(50), nullable=True)
    status = Column(String(30), default="Received", nullable=False, index=True)  # Requested, Approved, Dispatched, Received, Rejected
    quantity = Column(Numeric(12, 3), nullable=False)
    notes = Column(Text, nullable=True)
    performed_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryAdjustment(Base):
    __tablename__ = "hotel_inventory_adjustments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    previous_qty = Column(Numeric(12, 3), default=0)
    adjusted_qty = Column(Numeric(12, 3), nullable=False)
    variance = Column(Numeric(12, 3), default=0)
    reason = Column(String(120), nullable=False)
    notes = Column(Text, nullable=True)
    performed_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryBatch(Base):
    __tablename__ = "hotel_inventory_batches"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    batch_number = Column(String(80), nullable=False, index=True)
    quantity = Column(Numeric(12, 3), default=0)
    unit_cost = Column(Numeric(12, 2), default=0)
    expiry_date = Column(Date, nullable=True, index=True)
    received_date = Column(Date, default=date.today)
    grn_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    grn_number = Column(String(40), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryWastage(Base):
    __tablename__ = "hotel_inventory_wastages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    batch_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_batches.id", ondelete="SET NULL"), nullable=True, index=True)
    batch_number = Column(String(80), nullable=True)
    quantity = Column(Numeric(12, 3), nullable=False)
    reason = Column(String(150), nullable=False)
    wastage_cost = Column(Numeric(12, 2), default=0)
    reported_by = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryAudit(Base):
    __tablename__ = "hotel_inventory_audits"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    audit_date = Column(Date, default=date.today, nullable=False)
    items = Column(JSONB, default=list)
    auto_adjust = Column(Boolean, default=False)
    performed_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelInventoryConsumption(Base):
    __tablename__ = "hotel_inventory_consumptions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    department = Column(String(80), nullable=False)
    quantity = Column(Numeric(12, 3), nullable=False)
    reference_type = Column(String(60), nullable=True)
    reference_id = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    performed_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
