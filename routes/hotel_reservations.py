import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from dependencies import get_current_user
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty
from models.hotel_guest import HotelGuest
from models.hotel_reservation import (
    HotelReservation,
    HotelReservationRoom,
    HotelFolio,
    HotelFolioItem,
    HotelPayment,
)
from models.hotel_reservation_sources import (
    HotelCorporate,
    HotelTravelAgent,
    HotelOTA,
    HotelGroupBooking,
    HotelReservationSourceType,
)
from models.hotel_property import HotelRoom
from schemas.hotel import (
    # Corporate
    CorporateCreate,
    CorporateUpdate,
    CorporateResponse,
    CorporateReservationCreate,
    # Travel Agent
    TravelAgentCreate,
    TravelAgentUpdate,
    TravelAgentResponse,
    TravelAgentReservationCreate,
    # OTA
    OTACreate,
    OTAUpdate,
    OTAResponse,
    OTAReservationCreate,
    # Group Booking
    GroupBookingCreate,
    GroupBookingUpdate,
    GroupBookingResponse,
    GroupReservationCreate,
    # Phone
    PhoneReservationCreate,
    # Website
    WebsiteReservationCreate,
    # Repeat Guest
    RepeatGuestReservationCreate,
    # Walk-in
    WalkInReservationCreate,
    # Base
    ReservationRoomInput,
)

router = APIRouter(prefix="/api/hotel/reservations", tags=["Hotel Reservations"])


# ============================================================
# Helper Functions
# ============================================================

def _generate_booking_code(source: str) -> str:
    """Generate a booking code based on source type"""
    prefix_map = {
        "WalkIn": "WI",
        "Phone": "PH",
        "Website": "WB",
        "OTA": "OTA",
        "Corporate": "CORP",
        "TravelAgent": "TA",
        "Group": "GRP",
        "RepeatGuest": "RG",
    }
    prefix = prefix_map.get(source, "RES")
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _calculate_nights(check_in: date, check_out: date) -> int:
    """Calculate number of nights"""
    return max((check_out - check_in).days, 1)


def _create_reservation_and_folio(
    db: Session,
    reservation_data: dict,
    rooms: List[ReservationRoomInput],
    current_user: User,
) -> tuple:
    """Create reservation with folio and folio items"""
    nights = _calculate_nights(reservation_data["check_in_date"], reservation_data["check_out_date"])
    
    # Create reservation
    res = HotelReservation(
        booking_code=_generate_booking_code(reservation_data["source"]),
        nights=nights,
        confirmed_at=datetime.utcnow() if reservation_data.get("status") == "Confirmed" else None,
        **reservation_data,
    )
    db.add(res)
    db.flush()

    # Calculate total room charge
    total_room_charge = Decimal("0.00")
    for r in rooms:
        item = ReservationRoomInput.model_validate(r) if isinstance(r, dict) else r
        rr = HotelReservationRoom(
            reservation_id=res.id,
            room_category_id=item.room_category_id,
            room_id=item.room_id,
            rate_plan_id=item.rate_plan_id,
            nightly_rate=item.nightly_rate,
            accompanying_guests=item.accompanying_guests,
            is_complimentary=item.is_complimentary,
            discount_amount=item.discount_amount,
            discount_reason=item.discount_reason,
        )
        db.add(rr)
        if not item.is_complimentary:
            total_room_charge += max((item.nightly_rate - item.discount_amount), Decimal("0.00")) * nights

    # Create folio
    advance_amount = reservation_data.get("advance_amount", Decimal("0.00"))
    folio = HotelFolio(
        property_id=reservation_data["property_id"],
        reservation_id=res.id,
        guest_id=reservation_data["guest_id"],
        folio_number=f"FOL-{uuid.uuid4().hex[:8].upper()}",
        total_charges=total_room_charge,
        total_payments=advance_amount,
        balance_due=total_room_charge - advance_amount,
    )
    db.add(folio)
    db.flush()

    # Add initial folio item for room charges
    if total_room_charge > 0:
        db.add(HotelFolioItem(
            folio_id=folio.id,
            source_module="Room",
            reference_id=str(res.id),
            description=f"Room charges for {nights} night(s)",
            amount=total_room_charge,
            posted_by=current_user.id,
        ))

    # Add advance payment if any
    if advance_amount > 0:
        db.add(HotelPayment(
            folio_id=folio.id,
            amount=advance_amount,
            mode="Advance",
            cashier_id=current_user.id,
        ))

    db.commit()
    db.refresh(res)
    return res, folio


def _validate_guest_and_property(db: Session, property_id: UUID, guest_id: UUID, current_user: User):
    """Validate that guest belongs to the property"""
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.property_id == property_id
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found for this property")
    
    prop = db.query(HotelProperty).filter(HotelProperty.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    return guest, prop


# ============================================================
# CORPORATE MANAGEMENT
# ============================================================

@router.post("/corporates", response_model=CorporateResponse, status_code=status.HTTP_201_CREATED)
def create_corporate(payload: CorporateCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a new corporate client"""
    # Check if property exists
    prop = db.query(HotelProperty).filter(HotelProperty.id == payload.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    # Check for duplicate code
    existing = db.query(HotelCorporate).filter(
        HotelCorporate.property_id == payload.property_id,
        HotelCorporate.code == payload.code
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Corporate code already exists for this property")
    
    corporate = HotelCorporate(
        tenant_id=current_user.tenant_id or current_user.id,
        **payload.model_dump(),
    )
    db.add(corporate)
    db.commit()
    db.refresh(corporate)
    return corporate


@router.get("/corporates", response_model=List[CorporateResponse])
def list_corporates(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """List all corporate clients for a property"""
    return db.query(HotelCorporate).filter(
        HotelCorporate.property_id == property_id,
        HotelCorporate.is_active == True
    ).order_by(HotelCorporate.name).all()


@router.get("/corporates/{corporate_id}", response_model=CorporateResponse)
def get_corporate(corporate_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get corporate details"""
    corporate = db.query(HotelCorporate).filter(HotelCorporate.id == corporate_id).first()
    if not corporate:
        raise HTTPException(status_code=404, detail="Corporate not found")
    return corporate


@router.patch("/corporates/{corporate_id}", response_model=CorporateResponse)
def update_corporate(corporate_id: UUID, payload: CorporateUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Update corporate client"""
    corporate = db.query(HotelCorporate).filter(HotelCorporate.id == corporate_id).first()
    if not corporate:
        raise HTTPException(status_code=404, detail="Corporate not found")
    
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(corporate, field, value)
    
    corporate.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(corporate)
    return corporate


# ============================================================
# TRAVEL AGENT MANAGEMENT
# ============================================================

@router.post("/travel-agents", response_model=TravelAgentResponse, status_code=status.HTTP_201_CREATED)
def create_travel_agent(payload: TravelAgentCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a new travel agent"""
    prop = db.query(HotelProperty).filter(HotelProperty.id == payload.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    existing = db.query(HotelTravelAgent).filter(
        HotelTravelAgent.property_id == payload.property_id,
        HotelTravelAgent.code == payload.code
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Travel agent code already exists for this property")
    
    agent = HotelTravelAgent(
        tenant_id=current_user.tenant_id or current_user.id,
        **payload.model_dump(),
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@router.get("/travel-agents", response_model=List[TravelAgentResponse])
def list_travel_agents(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """List all travel agents for a property"""
    return db.query(HotelTravelAgent).filter(
        HotelTravelAgent.property_id == property_id,
        HotelTravelAgent.is_active == True
    ).order_by(HotelTravelAgent.name).all()


@router.get("/travel-agents/{agent_id}", response_model=TravelAgentResponse)
def get_travel_agent(agent_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get travel agent details"""
    agent = db.query(HotelTravelAgent).filter(HotelTravelAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Travel agent not found")
    return agent


@router.patch("/travel-agents/{agent_id}", response_model=TravelAgentResponse)
def update_travel_agent(agent_id: UUID, payload: TravelAgentUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Update travel agent"""
    agent = db.query(HotelTravelAgent).filter(HotelTravelAgent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Travel agent not found")
    
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(agent, field, value)
    
    agent.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(agent)
    return agent


# ============================================================
# OTA MANAGEMENT
# ============================================================

@router.post("/otas", response_model=OTAResponse, status_code=status.HTTP_201_CREATED)
def create_ota(payload: OTACreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a new OTA partner"""
    prop = db.query(HotelProperty).filter(HotelProperty.id == payload.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    existing = db.query(HotelOTA).filter(
        HotelOTA.property_id == payload.property_id,
        HotelOTA.code == payload.code
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="OTA code already exists for this property")
    
    ota = HotelOTA(
        tenant_id=current_user.tenant_id or current_user.id,
        **payload.model_dump(),
    )
    db.add(ota)
    db.commit()
    db.refresh(ota)
    return ota


@router.get("/otas", response_model=List[OTAResponse])
def list_otas(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """List all OTA partners for a property"""
    return db.query(HotelOTA).filter(
        HotelOTA.property_id == property_id,
        HotelOTA.is_active == True
    ).order_by(HotelOTA.name).all()


@router.get("/otas/{ota_id}", response_model=OTAResponse)
def get_ota(ota_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get OTA details"""
    ota = db.query(HotelOTA).filter(HotelOTA.id == ota_id).first()
    if not ota:
        raise HTTPException(status_code=404, detail="OTA not found")
    return ota


@router.patch("/otas/{ota_id}", response_model=OTAResponse)
def update_ota(ota_id: UUID, payload: OTAUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Update OTA partner"""
    ota = db.query(HotelOTA).filter(HotelOTA.id == ota_id).first()
    if not ota:
        raise HTTPException(status_code=404, detail="OTA not found")
    
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(ota, field, value)
    
    ota.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(ota)
    return ota


# ============================================================
# GROUP BOOKING MANAGEMENT
# ============================================================

@router.post("/group-bookings", response_model=GroupBookingResponse, status_code=status.HTTP_201_CREATED)
def create_group_booking(payload: GroupBookingCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a new group booking"""
    prop = db.query(HotelProperty).filter(HotelProperty.id == payload.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    group_code = f"GRP-{uuid.uuid4().hex[:8].upper()}"
    group = HotelGroupBooking(
        tenant_id=current_user.tenant_id or current_user.id,
        group_code=group_code,
        **payload.model_dump(),
    )
    db.add(group)
    db.commit()
    db.refresh(group)
    return group


@router.get("/group-bookings", response_model=List[GroupBookingResponse])
def list_group_bookings(
    property_id: UUID,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all group bookings for a property"""
    query = db.query(HotelGroupBooking).filter(HotelGroupBooking.property_id == property_id)
    if status:
        query = query.filter(HotelGroupBooking.status == status)
    return query.order_by(HotelGroupBooking.created_at.desc()).all()


@router.get("/group-bookings/{group_id}", response_model=GroupBookingResponse)
def get_group_booking(group_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get group booking details"""
    group = db.query(HotelGroupBooking).filter(HotelGroupBooking.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group booking not found")
    return group


@router.patch("/group-bookings/{group_id}", response_model=GroupBookingResponse)
def update_group_booking(group_id: UUID, payload: GroupBookingUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Update group booking"""
    group = db.query(HotelGroupBooking).filter(HotelGroupBooking.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group booking not found")
    
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(group, field, value)
    
    group.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(group)
    return group


@router.get("/group-bookings/{group_id}/reservations")
def get_group_reservations(group_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get all reservations for a group booking"""
    group = db.query(HotelGroupBooking).filter(HotelGroupBooking.id == group_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group booking not found")
    
    reservations = db.query(HotelReservation).filter(
        HotelReservation.group_booking_id == group_id
    ).all()
    
    return {
        "group_booking": group,
        "reservations": reservations,
        "total_rooms_booked": len(reservations),
        "remaining_rooms": group.total_rooms - len(reservations),
    }


# ============================================================
# RESERVATION CREATION - Different Types
# ============================================================

@router.post("/walk-in", status_code=status.HTTP_201_CREATED)
def create_walk_in_reservation(payload: WalkInReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a walk-in reservation"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    reservation_data = payload.model_dump()
    rooms = reservation_data.pop("rooms")
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.post("/phone", status_code=status.HTTP_201_CREATED)
def create_phone_reservation(payload: PhoneReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a phone reservation"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    reservation_data = payload.model_dump()
    # Remove phone-specific fields that aren't in the model
    caller_name = reservation_data.pop("caller_name", None)
    caller_phone = reservation_data.pop("caller_phone", None)
    call_reference = reservation_data.pop("call_reference", None)
    rooms = reservation_data.pop("rooms")
    
    # Add call details to special requests
    call_details = []
    if caller_name:
        call_details.append(f"Caller: {caller_name}")
    if caller_phone:
        call_details.append(f"Phone: {caller_phone}")
    if call_reference:
        call_details.append(f"Call Ref: {call_reference}")
    if call_details:
        existing_requests = reservation_data.get("special_requests") or ""
        reservation_data["special_requests"] = (existing_requests + "\n" + "\n".join(call_details)).strip()
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.post("/website", status_code=status.HTTP_201_CREATED)
def create_website_reservation(payload: WebsiteReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a website reservation"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    reservation_data = payload.model_dump()
    website_booking_id = reservation_data.pop("website_booking_id", None)
    utm_source = reservation_data.pop("utm_source", None)
    utm_medium = reservation_data.pop("utm_medium", None)
    utm_campaign = reservation_data.pop("utm_campaign", None)
    referrer_url = reservation_data.pop("referrer_url", None)
    rooms = reservation_data.pop("rooms")

    web_meta = []
    if website_booking_id:
        web_meta.append(f"Web Booking ID: {website_booking_id}")
    if utm_source or utm_medium or utm_campaign:
        web_meta.append(f"UTM: {utm_source or '-'}/{utm_medium or '-'}/{utm_campaign or '-'}")
    if referrer_url:
        web_meta.append(f"Referrer: {referrer_url}")
    if web_meta:
        existing_notes = reservation_data.get("internal_notes") or ""
        reservation_data["internal_notes"] = (existing_notes + "\n" + " | ".join(web_meta)).strip()
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.post("/ota", status_code=status.HTTP_201_CREATED)
def create_ota_reservation(payload: OTAReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create an OTA reservation"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    # Validate OTA exists
    ota = db.query(HotelOTA).filter(HotelOTA.id == payload.ota_id).first()
    if not ota:
        raise HTTPException(status_code=404, detail="OTA not found")
    
    # Check for duplicate OTA booking ID
    existing = db.query(HotelReservation).filter(
        HotelReservation.ota_id == payload.ota_id,
        HotelReservation.ota_booking_id == payload.ota_booking_id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="OTA booking ID already exists for this OTA")
    
    reservation_data = payload.model_dump()
    rooms = reservation_data.pop("rooms")
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.post("/corporate", status_code=status.HTTP_201_CREATED)
def create_corporate_reservation(payload: CorporateReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a corporate reservation"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    # Validate corporate exists
    corporate = db.query(HotelCorporate).filter(HotelCorporate.id == payload.corporate_id).first()
    if not corporate:
        raise HTTPException(status_code=404, detail="Corporate not found")
    if not corporate.is_active:
        raise HTTPException(status_code=400, detail="Corporate is not active")
    
    reservation_data = payload.model_dump()
    rooms = reservation_data.pop("rooms")
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.post("/travel-agent", status_code=status.HTTP_201_CREATED)
def create_travel_agent_reservation(payload: TravelAgentReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a travel agent reservation"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    # Validate travel agent exists
    agent = db.query(HotelTravelAgent).filter(HotelTravelAgent.id == payload.travel_agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Travel agent not found")
    if not agent.is_active:
        raise HTTPException(status_code=400, detail="Travel agent is not active")
    
    # Calculate commission
    nights = _calculate_nights(payload.check_in_date, payload.check_out_date)
    total_room_charge = sum((r.nightly_rate - r.discount_amount) * nights for r in payload.rooms if not r.is_complimentary)
    commission = (total_room_charge * agent.commission_percentage) / 100
    
    reservation_data = payload.model_dump()
    rooms = reservation_data.pop("rooms")
    reservation_data["travel_agent_commission"] = commission
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number, "commission": float(commission)}


@router.post("/group", status_code=status.HTTP_201_CREATED)
def create_group_reservation(payload: GroupReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a group reservation (part of a group booking)"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    # Validate group booking exists
    group = db.query(HotelGroupBooking).filter(HotelGroupBooking.id == payload.group_booking_id).first()
    if not group:
        raise HTTPException(status_code=404, detail="Group booking not found")
    
    # Check if group has available rooms
    current_reservations = db.query(HotelReservation).filter(
        HotelReservation.group_booking_id == payload.group_booking_id
    ).count()
    
    if current_reservations >= group.total_rooms:
        raise HTTPException(status_code=400, detail="Group booking is fully booked")
    
    # Validate dates match group booking
    if payload.check_in_date < group.check_in_date or payload.check_out_date > group.check_out_date:
        raise HTTPException(status_code=400, detail="Reservation dates must be within group booking dates")
    
    reservation_data = payload.model_dump()
    rooms = reservation_data.pop("rooms")
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.post("/repeat-guest", status_code=status.HTTP_201_CREATED)
def create_repeat_guest_reservation(payload: RepeatGuestReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Create a repeat guest reservation with loyalty benefits"""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)
    
    # Get guest details for loyalty info
    guest = db.query(HotelGuest).filter(HotelGuest.id == payload.guest_id).first()
    
    reservation_data = payload.model_dump()
    rooms = reservation_data.pop("rooms")
    
    # Set repeat guest flags
    reservation_data["is_repeat_guest"] = True
    reservation_data["previous_stay_count"] = guest.loyalty_points // 100 if guest else 0  # Rough estimate
    
    res, folio = _create_reservation_and_folio(db, reservation_data, rooms, current_user)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


# ============================================================
# RESERVATION LISTING & SEARCH
# ============================================================

@router.get("/")
def list_reservations(
    property_id: UUID,
    source: Optional[str] = None,
    status: Optional[str] = None,
    check_in_from: Optional[date] = None,
    check_in_to: Optional[date] = None,
    guest_id: Optional[UUID] = None,
    corporate_id: Optional[UUID] = None,
    travel_agent_id: Optional[UUID] = None,
    ota_id: Optional[UUID] = None,
    group_booking_id: Optional[UUID] = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List reservations with filters"""
    query = db.query(HotelReservation).filter(HotelReservation.property_id == property_id)
    
    if source:
        query = query.filter(HotelReservation.source == source)
    if status:
        query = query.filter(HotelReservation.status == status)
    if check_in_from:
        query = query.filter(HotelReservation.check_in_date >= check_in_from)
    if check_in_to:
        query = query.filter(HotelReservation.check_in_date <= check_in_to)
    if guest_id:
        query = query.filter(HotelReservation.guest_id == guest_id)
    if corporate_id:
        query = query.filter(HotelReservation.corporate_id == corporate_id)
    if travel_agent_id:
        query = query.filter(HotelReservation.travel_agent_id == travel_agent_id)
    if ota_id:
        query = query.filter(HotelReservation.ota_id == ota_id)
    if group_booking_id:
        query = query.filter(HotelReservation.group_booking_id == group_booking_id)
    
    total = query.count()
    reservations = query.order_by(HotelReservation.created_at.desc()).offset(offset).limit(limit).all()
    
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "reservations": reservations,
    }


@router.get("/{reservation_id}")
def get_reservation(reservation_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get reservation details with all related data"""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    
    # Load related data
    guest = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
    corporate = db.query(HotelCorporate).filter(HotelCorporate.id == res.corporate_id).first() if res.corporate_id else None
    travel_agent = db.query(HotelTravelAgent).filter(HotelTravelAgent.id == res.travel_agent_id).first() if res.travel_agent_id else None
    ota = db.query(HotelOTA).filter(HotelOTA.id == res.ota_id).first() if res.ota_id else None
    group = db.query(HotelGroupBooking).filter(HotelGroupBooking.id == res.group_booking_id).first() if res.group_booking_id else None
    
    return {
        "reservation": res,
        "guest": guest,
        "corporate": corporate,
        "travel_agent": travel_agent,
        "ota": ota,
        "group_booking": group,
        "rooms": res.rooms,
        "folio": res.folio,
    }


@router.patch("/{reservation_id}/cancel")
def cancel_reservation(
    reservation_id: UUID,
    reason: str,
    cancellation_fee: Decimal = Decimal("0.00"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Cancel a reservation"""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    
    if res.status in ["CheckedIn", "CheckedOut", "Cancelled"]:
        raise HTTPException(status_code=400, detail=f"Cannot cancel reservation in status {res.status}")
    
    res.status = "Cancelled"
    res.cancellation_reason = reason
    res.cancelled_at = datetime.utcnow()
    res.cancelled_by = current_user.id
    res.cancellation_fee = cancellation_fee
    
    # Release room if assigned
    for rr in res.rooms:
        if rr.room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == rr.room_id).first()
            if room:
                room.status = "Available"
    
    # Update folio if exists
    if res.folio:
        res.folio.status = "Cancelled"
    
    db.commit()
    return {"status": "Cancelled", "cancellation_fee": float(cancellation_fee)}


@router.get("/analytics/source-breakdown")
def get_source_breakdown(
    property_id: UUID,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get reservation breakdown by source"""
    query = db.query(
        HotelReservation.source,
        func.count(HotelReservation.id).label("count"),
        func.coalesce(func.sum(HotelReservation.total_estimated_charges), 0).label("revenue")
    ).filter(HotelReservation.property_id == property_id)
    
    if start_date:
        query = query.filter(HotelReservation.check_in_date >= start_date)
    if end_date:
        query = query.filter(HotelReservation.check_in_date <= end_date)
    
    results = query.group_by(HotelReservation.source).all()
    
    total_count = sum(r.count for r in results) or 1
    total_revenue = sum(float(r.revenue) for r in results) or 1
    
    breakdown = []
    for source, count, revenue in results:
        breakdown.append({
            "source": source,
            "count": count,
            "percentage": round((count / total_count) * 100, 1),
            "revenue": float(revenue),
            "revenue_percentage": round((float(revenue) / total_revenue) * 100, 1) if total_revenue > 0 else 0,
        })
    
    return {"breakdown": breakdown, "total_reservations": total_count, "total_revenue": total_revenue}