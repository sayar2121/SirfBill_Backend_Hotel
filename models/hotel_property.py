import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from .database import Base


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
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    code = Column(String(30))
    trade_licence_no = Column(String(100), nullable=True)
    gst_no = Column(String(20), nullable=True)
    fire_licence_no = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    total_floors = Column(Integer, default=1)
    address = Column(Text, nullable=True)
    amenities = Column(JSONB, default=list)
    has_elevator = Column(Boolean, default=True)
    has_parking = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    property = relationship("HotelProperty", back_populates="buildings")
    rooms = relationship("HotelRoom", back_populates="building", cascade="all, delete-orphan")


class HotelRoomCategory(Base):
    __tablename__ = "hotel_room_categories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    base_price = Column(Numeric(12, 2), nullable=False, default=0)
    max_adults = Column(Integer, default=2)
    max_children = Column(Integer, default=1)
    standard_occupancy = Column(Integer, default=2)
    extra_bed_charge = Column(Numeric(10, 2), default=0)
    amenities = Column(JSONB, default=list)
    photos = Column(JSONB, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelRoom(Base):
    __tablename__ = "hotel_rooms"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="CASCADE"), nullable=False, index=True)
    floor_number = Column(Integer, nullable=False, default=1)
    category_id = Column(UUID(as_uuid=True), ForeignKey("hotel_room_categories.id", ondelete="RESTRICT"), nullable=False, index=True)
    room_number = Column(String(30), nullable=False, index=True)
    bed_config = Column(String(100), default="Queen")
    status = Column(String(30), default="Available", index=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    building = relationship("HotelBuilding", back_populates="rooms")


class HotelRatePlan(Base):
    __tablename__ = "hotel_rate_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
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
