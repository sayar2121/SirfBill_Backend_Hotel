import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Date, DateTime, ForeignKey, Text, Boolean
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from .database import Base


class HotelCorporate(Base):
    """Corporate clients for corporate reservations"""
    __tablename__ = "hotel_corporates"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    name = Column(String(150), nullable=False, index=True)
    code = Column(String(30), nullable=False, index=True)
    gstin = Column(String(20), nullable=True)
    contact_person = Column(String(100), nullable=True)
    phone = Column(String(30), nullable=True)
    email = Column(String(150), nullable=True)
    address = Column(Text, nullable=True)
    
    credit_limit = Column(Numeric(14, 2), default=0)
    payment_terms = Column(String(30), default="NET_30")  # NET_15, NET_30, NET_45, NET_60
    discount_percentage = Column(Numeric(5, 2), default=0)  # Corporate discount %
    
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    reservations = relationship("HotelReservation", back_populates="corporate")


class HotelTravelAgent(Base):
    """Travel agents for travel agent reservations"""
    __tablename__ = "hotel_travel_agents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    name = Column(String(150), nullable=False, index=True)
    code = Column(String(30), nullable=False, index=True)
    iata_number = Column(String(20), nullable=True)
    contact_person = Column(String(100), nullable=True)
    phone = Column(String(30), nullable=True)
    email = Column(String(150), nullable=True)
    address = Column(Text, nullable=True)
    
    commission_percentage = Column(Numeric(5, 2), default=10)  # Standard 10% commission
    payment_terms = Column(String(30), default="NET_30")
    credit_limit = Column(Numeric(14, 2), default=0)
    
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    reservations = relationship("HotelReservation", back_populates="travel_agent")


class HotelOTA(Base):
    """OTA (Online Travel Agency) partners for OTA reservations"""
    __tablename__ = "hotel_otas"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    name = Column(String(150), nullable=False, index=True)  # Booking.com, Expedia, MakeMyTrip, etc.
    code = Column(String(30), nullable=False, index=True)
    contact_person = Column(String(100), nullable=True)
    phone = Column(String(30), nullable=True)
    email = Column(String(150), nullable=True)
    
    commission_percentage = Column(Numeric(5, 2), default=15)  # OTA commission %
    contract_details = Column(JSONB, default=dict)  # Contract terms, rate parity, etc.
    
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    reservations = relationship("HotelReservation", back_populates="ota")


class HotelGroupBooking(Base):
    """Group bookings for group reservations"""
    __tablename__ = "hotel_group_bookings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    group_name = Column(String(150), nullable=False, index=True)
    group_code = Column(String(40), unique=True, nullable=False, index=True)
    contact_person = Column(String(100), nullable=True)
    phone = Column(String(30), nullable=True)
    email = Column(String(150), nullable=True)
    
    # Group details
    total_rooms = Column(Integer, default=0)
    check_in_date = Column(Date, nullable=True)
    check_out_date = Column(Date, nullable=True)
    status = Column(String(30), default="Enquiry")  # Enquiry, Quoted, Confirmed, Blocked, Cancelled
    
    # Pricing
    group_rate = Column(Numeric(12, 2), default=0)
    commission_percentage = Column(Numeric(5, 2), default=0)
    
    # Block details
    release_date = Column(Date, nullable=True)  # Date by which rooms must be picked up
    cutoff_date = Column(Date, nullable=True)   # Final cutoff for changes
    
    special_requests = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    reservations = relationship("HotelReservation", back_populates="group_booking")


class HotelReservationSourceType:
    """Enumeration of reservation source types"""
    WALK_IN = "WalkIn"
    PHONE = "Phone"
    WEBSITE = "Website"
    OTA = "OTA"
    CORPORATE = "Corporate"
    TRAVEL_AGENT = "TravelAgent"
    GROUP = "Group"
    REPEAT_GUEST = "RepeatGuest"
    
    ALL = [
        WALK_IN, PHONE, WEBSITE, OTA, 
        CORPORATE, TRAVEL_AGENT, GROUP, REPEAT_GUEST
    ]