import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Date, DateTime, ForeignKey, Text, UniqueConstraint, Boolean
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from .database import Base


class HotelReservation(Base):
    __tablename__ = "hotel_reservations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    guest_id = Column(UUID(as_uuid=True), ForeignKey("hotel_guests.id", ondelete="RESTRICT"), nullable=False, index=True)
    booking_code = Column(String(40), unique=True, nullable=False, index=True)
    
    # Source type: WalkIn, Phone, Website, OTA, Corporate, TravelAgent, Group, RepeatGuest
    source = Column(String(40), default="WalkIn", index=True)
    status = Column(String(30), default="Confirmed", index=True)
    
    # Foreign keys for different reservation types
    corporate_id = Column(UUID(as_uuid=True), ForeignKey("hotel_corporates.id", ondelete="SET NULL"), nullable=True, index=True)
    travel_agent_id = Column(UUID(as_uuid=True), ForeignKey("hotel_travel_agents.id", ondelete="SET NULL"), nullable=True, index=True)
    ota_id = Column(UUID(as_uuid=True), ForeignKey("hotel_otas.id", ondelete="SET NULL"), nullable=True, index=True)
    group_booking_id = Column(UUID(as_uuid=True), ForeignKey("hotel_group_bookings.id", ondelete="SET NULL"), nullable=True, index=True)
    
    # OTA specific fields
    ota_booking_id = Column(String(100), nullable=True, index=True)  # OTA's booking reference
    ota_confirmation_number = Column(String(100), nullable=True)
    
    # Corporate specific fields
    corporate_contract_rate = Column(Numeric(12, 2), nullable=True)  # Special corporate rate
    corporate_voucher_number = Column(String(50), nullable=True)
    
    # Travel agent specific fields
    travel_agent_commission = Column(Numeric(12, 2), nullable=True)  # Calculated commission
    travel_agent_voucher_number = Column(String(50), nullable=True)
    
    # Group booking specific fields
    group_room_number = Column(Integer, nullable=True)  # Room number in group block
    group_rate_override = Column(Numeric(12, 2), nullable=True)  # Override group rate
    
    # Repeat guest fields
    is_repeat_guest = Column(Boolean, default=False)
    previous_stay_count = Column(Integer, default=0)
    loyalty_discount = Column(Numeric(5, 2), default=0)  # Loyalty discount %
    
    # Dates and occupancy
    check_in_date = Column(Date, nullable=False, index=True)
    check_out_date = Column(Date, nullable=False, index=True)
    nights = Column(Integer, nullable=False, default=1)
    adults = Column(Integer, default=1)
    children = Column(Integer, default=0)
    
    # Special requests and notes
    special_requests = Column(Text)
    internal_notes = Column(Text)  # Staff-only notes
    
    # Pricing
    advance_amount = Column(Numeric(12, 2), default=0)
    total_estimated_charges = Column(Numeric(14, 2), default=0)
    payment_status = Column(String(30), default="Pending", index=True)
    
    # Cancellation
    cancellation_reason = Column(Text, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    cancelled_by = Column(UUID(as_uuid=True), nullable=True)
    cancellation_fee = Column(Numeric(12, 2), default=0)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    confirmed_at = Column(DateTime, nullable=True)
    actual_check_in_at = Column(DateTime, nullable=True)
    actual_check_out_at = Column(DateTime, nullable=True)
    
    # Relationships
    rooms = relationship("HotelReservationRoom", back_populates="reservation", cascade="all, delete-orphan")
    folio = relationship("HotelFolio", back_populates="reservation", uselist=False, cascade="all, delete-orphan")
    corporate = relationship("HotelCorporate", back_populates="reservations")
    travel_agent = relationship("HotelTravelAgent", back_populates="reservations")
    ota = relationship("HotelOTA", back_populates="reservations")
    group_booking = relationship("HotelGroupBooking", back_populates="reservations")


class HotelReservationRoom(Base):
    __tablename__ = "hotel_reservation_rooms"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reservation_id = Column(UUID(as_uuid=True), ForeignKey("hotel_reservations.id", ondelete="CASCADE"), nullable=False, index=True)
    room_category_id = Column(UUID(as_uuid=True), ForeignKey("hotel_room_categories.id", ondelete="RESTRICT"), nullable=False)
    room_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rooms.id", ondelete="SET NULL"), nullable=True, index=True)
    rate_plan_id = Column(UUID(as_uuid=True), ForeignKey("hotel_rate_plans.id", ondelete="SET NULL"), nullable=True)
    nightly_rate = Column(Numeric(12, 2), nullable=False, default=0)
    accompanying_guests = Column(JSONB, default=list)
    
    # Additional fields for different reservation types
    is_complimentary = Column(Boolean, default=False)  # Comp room
    discount_amount = Column(Numeric(12, 2), default=0)  # Room-level discount
    discount_reason = Column(String(100), nullable=True)
    pricing_rule_id = Column(UUID(as_uuid=True), ForeignKey("hotel_pricing_rules.id", ondelete="SET NULL"), nullable=True, index=True)
    pricing_rule_name = Column(String(150), nullable=True)
    pricing_adjustment_amount = Column(Numeric(12, 2), default=0)
    
    reservation = relationship("HotelReservation", back_populates="rooms")


class HotelFolio(Base):
    __tablename__ = "hotel_folios"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    reservation_id = Column(UUID(as_uuid=True), ForeignKey("hotel_reservations.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    guest_id = Column(UUID(as_uuid=True), ForeignKey("hotel_guests.id", ondelete="RESTRICT"), nullable=False, index=True)
    folio_number = Column(String(40), unique=True, nullable=False, index=True)
    status = Column(String(20), default="Open", index=True)
    total_charges = Column(Numeric(14, 2), default=0)
    total_taxes = Column(Numeric(14, 2), default=0)
    total_payments = Column(Numeric(14, 2), default=0)
    balance_due = Column(Numeric(14, 2), default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    reservation = relationship("HotelReservation", back_populates="folio")
    items = relationship("HotelFolioItem", back_populates="folio", cascade="all, delete-orphan")
    payments = relationship("HotelPayment", back_populates="folio", cascade="all, delete-orphan")


class HotelFolioItem(Base):
    __tablename__ = "hotel_folio_items"
    __table_args__ = (
        UniqueConstraint("folio_id", "source_module", "reference_id", name="uq_folio_source_ref"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    folio_id = Column(UUID(as_uuid=True), ForeignKey("hotel_folios.id", ondelete="CASCADE"), nullable=False, index=True)
    source_module = Column(String(40), nullable=False)
    item_type = Column(String(60), nullable=True)
    reference_id = Column(String(100), nullable=True, index=True)
    description = Column(String(255), nullable=False)
    quantity = Column(Numeric(10, 2), default=1)
    unit_price = Column(Numeric(12, 2), default=0)
    amount = Column(Numeric(12, 2), nullable=False)
    notes = Column(Text, nullable=True)
    tax_amount = Column(Numeric(12, 2), default=0)
    cgst = Column(Numeric(12, 2), default=0)
    sgst = Column(Numeric(12, 2), default=0)
    posted_at = Column(DateTime, default=datetime.utcnow)
    posted_by = Column(UUID(as_uuid=True), nullable=True)

    folio = relationship("HotelFolio", back_populates="items")


class HotelPayment(Base):
    __tablename__ = "hotel_payments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    folio_id = Column(UUID(as_uuid=True), ForeignKey("hotel_folios.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    mode = Column(String(30), nullable=False)
    reference_no = Column(String(100), nullable=True)
    cashier_id = Column(UUID(as_uuid=True), nullable=True)
    paid_at = Column(DateTime, default=datetime.utcnow)

    folio = relationship("HotelFolio", back_populates="payments")