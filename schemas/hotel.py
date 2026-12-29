from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List, Dict, Any
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict, model_validator


class PropertyCreate(BaseModel):
    name: str
    code: Optional[str] = None
    address: str
    city: Optional[str] = None
    state: Optional[str] = None
    gstin: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    check_in_time: str = "14:00"
    check_out_time: str = "11:00"
    cform_config: Dict[str, Any] = Field(default_factory=dict)
    tax_config: Dict[str, Any] = Field(default_factory=dict)


class PropertyUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    gstin: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    check_in_time: Optional[str] = None
    check_out_time: Optional[str] = None
    cform_config: Optional[Dict[str, Any]] = None
    tax_config: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class BuildingCreate(BaseModel):
    property_id: Optional[UUID] = None
    name: str
    code: Optional[str] = None
    # License numbers (optional, for quick reference)
    trade_licence_no: Optional[str] = None
    gst_no: Optional[str] = None
    fire_licence_no: Optional[str] = None
    description: Optional[str] = None
    total_floors: int = 1
    address: Optional[str] = None
    amenities: List[str] = Field(default_factory=list)
    is_active: bool = True
    is_main: bool = False  # Mark as main/primary building


class BuildingUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None
    trade_licence_no: Optional[str] = None
    gst_no: Optional[str] = None
    fire_licence_no: Optional[str] = None
    description: Optional[str] = None
    total_floors: Optional[int] = None
    address: Optional[str] = None
    amenities: Optional[List[str]] = None
    is_active: Optional[bool] = None
    is_main: Optional[bool] = None


class BuildingLicenseUpload(BaseModel):
    """Response for license file upload"""
    trade_licence_file: Optional[str] = None
    gst_certificate_file: Optional[str] = None
    fire_licence_file: Optional[str] = None


class RoomCategoryCreate(BaseModel):
    tenant_id: UUID
    property_id: UUID
    building_id: Optional[UUID] = None  # Optional - can be property-level
    name: str
    base_price: Decimal
    max_adults: int = 2
    max_children: int = 1
    standard_occupancy: int = 2
    extra_bed_charge: Decimal = Decimal("0.00")
    amenities: List[str] = Field(default_factory=list)
    photos: List[str] = Field(default_factory=list)


class RoomCategoryResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    property_id: UUID
    building_id: Optional[UUID] = None
    name: str
    base_price: Decimal
    max_adults: int
    max_children: int
    standard_occupancy: int
    extra_bed_charge: Decimal
    amenities: List[str] = Field(default_factory=list)
    photos: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RoomCreate(BaseModel):
    tenant_id: UUID
    property_id: UUID
    building_id: UUID
    floor_number: int = 1
    floor_id: UUID  # UUID reference to floor
    category_id: UUID
    room_number: str
    bed_config: str = "Queen"
    amenities: List[str] = Field(default_factory=list)


class FloorCreate(BaseModel):
    tenant_id: UUID
    property_id: UUID
    building_id: UUID
    floor_number: int
    name: Optional[str] = None  # e.g., "Ground Floor", "Mezzanine", "Penthouse"
    description: Optional[str] = None


class FloorUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None


class FloorResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    property_id: UUID
    building_id: UUID
    floor_number: int
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RoomResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    property_id: UUID
    building_id: Optional[UUID] = None
    floor_id: Optional[UUID] = None
    floor_number: int
    category_id: UUID
    room_number: str
    bed_config: str
    status: str
    is_active: bool
    amenities: List[str] = Field(default_factory=list)
    photos: List[str] = Field(default_factory=list)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RoomStatusUpdate(BaseModel):
    status: str


class GuestIDCreate(BaseModel):
    id_type: str
    id_number: str
    document_url: Optional[str] = None
    cform_data: Dict[str, Any] = Field(default_factory=dict)


class GuestCreate(BaseModel):
    property_id: UUID
    full_name: str
    phone: str
    email: Optional[str] = None
    address: Optional[str] = None
    country: str = "India"
    category: str = "Regular"
    dob: Optional[date] = None
    gender: Optional[str] = None
    notes: Optional[str] = None
    preferences: Dict[str, Any] = Field(default_factory=dict)
    id_documents: List[GuestIDCreate] = Field(default_factory=list)


class GuestUpdate(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    country: Optional[str] = None
    category: Optional[str] = None
    dob: Optional[date] = None
    gender: Optional[str] = None
    notes: Optional[str] = None
    preferences: Optional[Dict[str, Any]] = None
    loyalty_points: Optional[int] = Field(default=None, ge=0)


class ReservationRoomInput(BaseModel):
    room_category_id: UUID
    room_id: Optional[UUID] = None
    rate_plan_id: Optional[UUID] = None
    pricing_rule_id: Optional[UUID] = None
    nightly_rate: Optional[Decimal] = None
    accompanying_guests: List[Dict[str, Any]] = Field(default_factory=list)
    is_complimentary: bool = False
    discount_amount: Decimal = Decimal("0.00")
    discount_reason: Optional[str] = None


class ReservationCreate(BaseModel):
    property_id: UUID
    guest_id: UUID
    source: str = "WalkIn"
    status: str = "Confirmed"
    check_in_date: date
    check_out_date: date
    adults: int = Field(default=1, ge=1)
    children: int = Field(default=0, ge=0)
    special_requests: Optional[str] = None
    internal_notes: Optional[str] = None
    advance_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    rooms: List[ReservationRoomInput] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be after check_in_date")
        return self


# ============================================================
# Corporate Reservation Schemas
# ============================================================

class CorporateCreate(BaseModel):
    property_id: UUID
    name: str
    code: str
    gstin: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    credit_limit: Decimal = Decimal("0.00")
    payment_terms: str = "NET_30"  # NET_15, NET_30, NET_45, NET_60
    discount_percentage: Decimal = Decimal("0.00")


class CorporateUpdate(BaseModel):
    name: Optional[str] = None
    gstin: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    credit_limit: Optional[Decimal] = None
    payment_terms: Optional[str] = None
    discount_percentage: Optional[Decimal] = None
    is_active: Optional[bool] = None


class CorporateReservationCreate(ReservationCreate):
    """Corporate reservation with corporate-specific fields"""
    corporate_id: UUID
    corporate_contract_rate: Optional[Decimal] = None
    corporate_voucher_number: Optional[str] = None
    source: str = "Corporate"


# ============================================================
# Travel Agent Reservation Schemas
# ============================================================

class TravelAgentCreate(BaseModel):
    property_id: UUID
    name: str
    code: str
    iata_number: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    commission_percentage: Decimal = Decimal("10.00")
    payment_terms: str = "NET_30"
    credit_limit: Decimal = Decimal("0.00")


class TravelAgentUpdate(BaseModel):
    name: Optional[str] = None
    iata_number: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    commission_percentage: Optional[Decimal] = None
    payment_terms: Optional[str] = None
    credit_limit: Optional[Decimal] = None
    is_active: Optional[bool] = None


class TravelAgentReservationCreate(ReservationCreate):
    """Travel agent reservation with agent-specific fields"""
    travel_agent_id: UUID
    travel_agent_voucher_number: Optional[str] = None
    source: str = "TravelAgent"


# ============================================================
# OTA Reservation Schemas
# ============================================================

class OTACreate(BaseModel):
    property_id: UUID
    name: str
    code: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    commission_percentage: Decimal = Decimal("15.00")
    contract_details: Dict[str, Any] = Field(default_factory=dict)


class OTAUpdate(BaseModel):
    name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    commission_percentage: Optional[Decimal] = None
    contract_details: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class OTAReservationCreate(ReservationCreate):
    """OTA reservation with OTA-specific fields"""
    ota_id: UUID
    ota_booking_id: str  # OTA's booking reference (required for OTA)
    ota_confirmation_number: Optional[str] = None
    source: str = "OTA"


# ============================================================
# Group Booking Schemas
# ============================================================

class GroupBookingCreate(BaseModel):
    property_id: UUID
    group_name: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    total_rooms: int = Field(..., ge=1)
    check_in_date: date
    check_out_date: date
    group_rate: Decimal = Field(..., ge=Decimal("0.00"))
    commission_percentage: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("100.00"))
    release_date: Optional[date] = None
    cutoff_date: Optional[date] = None
    special_requests: Optional[str] = None
    notes: Optional[str] = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be after check_in_date")
        return self


class GroupBookingUpdate(BaseModel):
    group_name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    total_rooms: Optional[int] = None
    check_in_date: Optional[date] = None
    check_out_date: Optional[date] = None
    group_rate: Optional[Decimal] = None
    commission_percentage: Optional[Decimal] = None
    release_date: Optional[date] = None
    cutoff_date: Optional[date] = None
    special_requests: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class GroupReservationCreate(ReservationCreate):
    """Group reservation with group-specific fields"""
    group_booking_id: UUID
    group_room_number: Optional[int] = None  # Room number in group block
    group_rate_override: Optional[Decimal] = None
    source: str = "Group"


# ============================================================
# Phone Reservation Schemas
# ============================================================

class PhoneReservationCreate(ReservationCreate):
    """Phone reservation with call details"""
    caller_name: Optional[str] = None
    caller_phone: Optional[str] = None
    call_reference: Optional[str] = None  # Call recording/reference ID
    source: str = "Phone"


# ============================================================
# Website Reservation Schemas
# ============================================================

class WebsiteReservationCreate(ReservationCreate):
    """Website reservation with web booking details"""
    website_booking_id: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    referrer_url: Optional[str] = None
    source: str = "Website"


# ============================================================
# Repeat Guest Reservation Schemas
# ============================================================

class RepeatGuestReservationCreate(ReservationCreate):
    """Repeat guest reservation with loyalty fields"""
    loyalty_discount: Decimal = Decimal("0.00")
    source: str = "RepeatGuest"


# ============================================================
# Walk-in Reservation (Base)
# ============================================================

class WalkInReservationCreate(ReservationCreate):
    """Walk-in reservation"""
    source: str = "WalkIn"


class FrontDeskBookingCreate(ReservationCreate):
    """Front-desk reservation with payment mode and optional immediate check-in"""
    payment_mode: str = "Cash"
    check_in_now: bool = False


class FrontDeskPaymentRequest(BaseModel):
    """Collect advance or due payment on an existing reservation/folio"""
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    mode: str = "Cash"
    reference_no: Optional[str] = None


class CheckOutRequest(BaseModel):
    payment_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    payment_mode: str = "Cash"
    reference_no: Optional[str] = None
    mark_room_dirty: bool = True


class ReservationUpdate(BaseModel):
    """Update reservation details (dates, guests, room, rate, status, notes)"""
    check_in_date: Optional[date] = None
    check_out_date: Optional[date] = None
    adults: Optional[int] = Field(default=None, ge=1)
    children: Optional[int] = Field(default=None, ge=0)
    status: Optional[str] = None
    special_requests: Optional[str] = None
    internal_notes: Optional[str] = None
    room_id: Optional[UUID] = None
    nightly_rate: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    discount_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    is_complimentary: Optional[bool] = None


# ============================================================
# Response Schemas
# ============================================================

class CorporateResponse(BaseModel):
    id: UUID
    property_id: UUID
    name: str
    code: str
    gstin: Optional[str]
    contact_person: Optional[str]
    phone: Optional[str]
    email: Optional[str]
    credit_limit: Decimal
    payment_terms: str
    discount_percentage: Decimal
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class TravelAgentResponse(BaseModel):
    id: UUID
    property_id: UUID
    name: str
    code: str
    iata_number: Optional[str]
    contact_person: Optional[str]
    phone: Optional[str]
    email: Optional[str]
    commission_percentage: Decimal
    payment_terms: str
    credit_limit: Decimal
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class OTAResponse(BaseModel):
    id: UUID
    property_id: UUID
    name: str
    code: str
    contact_person: Optional[str]
    phone: Optional[str]
    email: Optional[str]
    commission_percentage: Decimal
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class GroupBookingResponse(BaseModel):
    id: UUID
    property_id: UUID
    group_name: str
    group_code: str
    contact_person: Optional[str]
    phone: Optional[str]
    email: Optional[str]
    total_rooms: int
    check_in_date: date
    check_out_date: date
    group_rate: Decimal
    status: str
    release_date: Optional[date]
    cutoff_date: Optional[date]
    created_at: datetime

    class Config:
        from_attributes = True


class CheckInRequest(BaseModel):
    room_id: UUID
    id_document: Optional[GuestIDCreate] = None
    accompanying_guests: List[Dict[str, Any]] = Field(default_factory=list)
    deposit_amount: Decimal = Decimal("0.00")
    payment_mode: str = "Cash"
    early_check_in_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class RoomTransferRequest(BaseModel):
    new_room_id: UUID
    reason: Optional[str] = None


class StayExtensionRequest(BaseModel):
    new_check_out_date: date


class RestaurantRoomPostingRequest(BaseModel):
    property_id: UUID
    room_number: str
    restaurant_order_id: str
    outlet_name: Optional[str] = "Restaurant"
    description: str
    amount: Decimal
    cgst: Decimal = Decimal("0.00")
    sgst: Decimal = Decimal("0.00")


class CheckoutSettlementRequest(BaseModel):
    amount: Decimal
    mode: str = "Cash"
    reference_no: Optional[str] = None


class FolioItemCreate(BaseModel):
    item_type: str = "Other"
    description: str
    quantity: Decimal = Field(default=Decimal("1.0"), gt=Decimal("0"))
    unit_price: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    notes: Optional[str] = None


# Import datetime for response schemas
from datetime import datetime


class AmenityCreate(BaseModel):
    property_id: Optional[UUID] = None
    name: str
    category: str = "General"
    icon: Optional[str] = None
    description: Optional[str] = None
    is_active: bool = True


class AmenityUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    icon: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None


# ============================================================
# Hotel Pricing Rules & Category Price Update Schemas
# ============================================================

class RoomCategoryUpdate(BaseModel):
    name: Optional[str] = None
    base_price: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    max_adults: Optional[int] = Field(default=None, ge=1)
    max_children: Optional[int] = Field(default=None, ge=0)
    standard_occupancy: Optional[int] = Field(default=None, ge=1)
    extra_bed_charge: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    amenities: Optional[List[str]] = None
    reason: Optional[str] = None


class PricingRuleCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    room_category_id: Optional[UUID] = None
    name: str
    reason: Optional[str] = None
    adjustment_type: str = "discount"  # discount | markup | flat_override
    percentage: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("500.00"))
    flat_override: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    days_of_week: List[Any] = Field(default_factory=list)
    priority: int = 10
    is_active: bool = True

    @model_validator(mode="after")
    def validate_rule(self):
        if self.adjustment_type not in ("discount", "markup", "flat_override"):
            raise ValueError("adjustment_type must be 'discount', 'markup', or 'flat_override'")
        if self.adjustment_type == "flat_override" and self.flat_override is None:
            raise ValueError("flat_override is required when adjustment_type is 'flat_override'")
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class PricingRuleUpdate(BaseModel):
    building_id: Optional[UUID] = None
    room_category_id: Optional[UUID] = None
    name: Optional[str] = None
    reason: Optional[str] = None
    adjustment_type: Optional[str] = None
    percentage: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"), le=Decimal("500.00"))
    flat_override: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    days_of_week: Optional[List[Any]] = None
    priority: Optional[int] = None
    is_active: Optional[bool] = None


class PricingRuleResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    property_id: UUID
    building_id: Optional[UUID] = None
    room_category_id: Optional[UUID] = None
    name: str
    reason: Optional[str] = None
    adjustment_type: str
    percentage: Decimal
    flat_override: Optional[Decimal] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    days_of_week: List[Any] = Field(default_factory=list)
    priority: int
    is_active: bool
    created_by: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PricingHistoryResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    property_id: UUID
    room_category_id: Optional[UUID] = None
    pricing_rule_id: Optional[UUID] = None
    action: str
    rule_name: Optional[str] = None
    adjustment_type: Optional[str] = None
    percentage: Optional[Decimal] = None
    flat_override: Optional[Decimal] = None
    previous_base_price: Optional[Decimal] = None
    new_base_price: Optional[Decimal] = None
    notes: Optional[str] = None
    changed_by: Optional[UUID] = None
    changed_by_name: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
