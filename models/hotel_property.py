import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Boolean, Date, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from .database import Base
from utils.timezone import get_current_time


class HotelProperty(Base):
    __tablename__ = "hotel_properties"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    code = Column(String(50), index=True)
    address = Column(Text, nullable=False)
    city = Column(String(100))
    state = Column(String(100))
    gstin = Column(String(20))
    phone = Column(String(30))
    email = Column(String(150))
    check_in_time = Column(String(10), default="14:00")
    check_out_time = Column(String(10), default="11:00")
    cform_config = Column(JSONB, default=dict)
    tax_config = Column(JSONB, default=dict)
    cancellation_policy = Column(JSONB, default=dict)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    buildings = relationship("HotelBuilding", back_populates="property", cascade="all, delete-orphan")


class HotelBuilding(Base):
    __tablename__ = "hotel_buildings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(120), nullable=False)
    code = Column(String(30))
    # License document file paths (stored in uploads/licenses/)
    trade_licence_file = Column(String(500), nullable=True)  # PDF/Image file path
    gst_certificate_file = Column(String(500), nullable=True)  # PDF/Image file path
    fire_licence_file = Column(String(500), nullable=True)  # PDF/Image file path
    # Optional license numbers for quick reference
    trade_licence_no = Column(String(100), nullable=True)
    gst_no = Column(String(20), nullable=True)
    fire_licence_no = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    total_floors = Column(Integer, default=1)
    address = Column(Text, nullable=True)
    amenities = Column(JSONB, default=list)
    profile_image_url = Column(Text, nullable=True)
    photos = Column(JSONB, default=list)
    is_active = Column(Boolean, default=True)
    is_main = Column(Boolean, default=False, index=True)  # Main/primary building flag
    created_at = Column(DateTime, default=datetime.utcnow)

    property = relationship("HotelProperty", back_populates="buildings")
    # rooms relationship removed - DB uses floor_id in hotel_rooms, not building_id


class HotelRoomCategory(Base):
    __tablename__ = "hotel_room_categories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=True, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(100), nullable=False)
    base_price = Column(Numeric(12, 2), nullable=False, default=0)
    max_adults = Column(Integer, default=2)
    max_children = Column(Integer, default=1)
    standard_occupancy = Column(Integer, default=2)
    extra_bed_charge = Column(Numeric(10, 2), default=0)
    amenities = Column(JSONB, default=list)
    photos = Column(JSONB, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    building = relationship("HotelBuilding", backref="room_categories")
    property = relationship("HotelProperty", backref="room_categories")


class HotelRoom(Base):
    __tablename__ = "hotel_rooms"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=True, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    floor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_floors.id", ondelete="SET NULL"), nullable=True, index=True)
    floor_number = Column(Integer, nullable=False, default=1)  # Human-readable floor number
    category_id = Column(UUID(as_uuid=True), ForeignKey("hotel_room_categories.id", ondelete="RESTRICT"), nullable=False, index=True)
    room_number = Column(String(30), nullable=False, index=True)
    bed_config = Column(String(100), default="Queen")
    status = Column(String(30), default="Available", index=True)
    is_active = Column(Boolean, default=True)
    photos = Column(JSONB, default=list, nullable=False)  # Room photos
    amenities = Column(JSONB, default=list, nullable=False)  # Room-specific amenities
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    category = relationship("HotelRoomCategory", backref="rooms")
    building = relationship("HotelBuilding", backref="rooms")


class HotelFloor(Base):
    """Hotel floor within a building"""
    __tablename__ = "hotel_floors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=True, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="CASCADE"), nullable=False, index=True)
    floor_number = Column(Integer, nullable=False)  # Human-readable floor number (1, 2, 3...)
    name = Column(String(100), nullable=True)  # e.g., "Ground Floor", "Mezzanine", "Penthouse"
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Relationships
    building = relationship("HotelBuilding", backref="floors")
    property = relationship("HotelProperty", backref="floors")
    rooms = relationship("HotelRoom", backref="floor")


class HotelRatePlan(Base):
    __tablename__ = "hotel_rate_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    category_id = Column(UUID(as_uuid=True), ForeignKey("hotel_room_categories.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    meal_plan = Column(String(20), default="EP")
    base_rate = Column(Numeric(12, 2), nullable=False)
    weekday_rate = Column(Numeric(12, 2), nullable=True)
    weekend_rate = Column(Numeric(12, 2), nullable=True)
    seasonal_rules = Column(JSONB, default=list)
    corporate_rates = Column(JSONB, default=dict)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelAmenity(Base):
    __tablename__ = "hotel_amenities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(120), nullable=False)
    category = Column(String(60), default="General")  # Room, Building, Property, General
    icon = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelPricingRule(Base):
    """Dynamic pricing rules (discount / markup / flat override) affecting room rates."""
    __tablename__ = "hotel_pricing_rules"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    room_category_id = Column(UUID(as_uuid=True), ForeignKey("hotel_room_categories.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    reason = Column(Text, nullable=True)
    adjustment_type = Column(String(20), default="discount", nullable=False)  # discount | markup | flat_override
    percentage = Column(Numeric(6, 2), default=0, nullable=False)
    flat_override = Column(Numeric(12, 2), nullable=True)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    days_of_week = Column(JSONB, default=list, nullable=False)
    priority = Column(Integer, default=10, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class HotelPricingHistory(Base):
    """Audit log for pricing rule changes and category default base_price updates."""
    __tablename__ = "hotel_pricing_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    room_category_id = Column(UUID(as_uuid=True), ForeignKey("hotel_room_categories.id", ondelete="SET NULL"), nullable=True, index=True)
    pricing_rule_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    action = Column(String(40), nullable=False)  # RULE_CREATED | RULE_UPDATED | RULE_TOGGLED | RULE_DELETED | DEFAULT_PRICE_UPDATED
    rule_name = Column(String(150), nullable=True)
    adjustment_type = Column(String(20), nullable=True)
    percentage = Column(Numeric(6, 2), nullable=True)
    flat_override = Column(Numeric(12, 2), nullable=True)
    previous_base_price = Column(Numeric(12, 2), nullable=True)
    new_base_price = Column(Numeric(12, 2), nullable=True)
    notes = Column(Text, nullable=True)
    changed_by = Column(UUID(as_uuid=True), nullable=True)
    changed_by_name = Column(String(150), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
