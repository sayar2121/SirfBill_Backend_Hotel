import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from dependencies import get_current_user, resolve_effective_building_id
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty, HotelRoom, HotelRoomCategory
from utils.hotel_receipt_pdf import generate_reservation_receipt_pdf
from utils.hotel_pricing_helper import calculate_effective_rate, resolve_room_pricing
from utils.hotel_room_helper import mark_room_reserved_if_clean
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
from models.hotel_operations import HotelHousekeepingNote, HotelLostAndFound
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
    ReservationUpdate,
    CheckOutRequest,
    FrontDeskBookingCreate,
    FrontDeskPaymentRequest,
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
    applied_rule_names = []
    for r in rooms:
        item = ReservationRoomInput.model_validate(r) if isinstance(r, dict) else r
        resolved = resolve_room_pricing(db, reservation_data["property_id"], item, reservation_data["check_in_date"], reservation_data["check_out_date"])
        nightly_rate = resolved["nightly_rate"]
        if resolved["pricing_rule_name"]:
            applied_rule_names.append(resolved["pricing_rule_name"])
        rr = HotelReservationRoom(
            reservation_id=res.id,
            room_category_id=item.room_category_id,
            room_id=item.room_id,
            rate_plan_id=item.rate_plan_id,
            nightly_rate=nightly_rate,
            accompanying_guests=item.accompanying_guests,
            is_complimentary=item.is_complimentary,
            discount_amount=item.discount_amount,
            discount_reason=item.discount_reason,
            pricing_rule_id=resolved["pricing_rule_id"],
            pricing_rule_name=resolved["pricing_rule_name"],
            pricing_adjustment_amount=resolved["pricing_adjustment_amount"],
        )
        db.add(rr)
        if item.room_id and res.status in ("Confirmed", "Tentative"):
            rm = db.query(HotelRoom).filter(HotelRoom.id == item.room_id).first()
            mark_room_reserved_if_clean(rm)
        if not item.is_complimentary:
            total_room_charge += max((nightly_rate - item.discount_amount), Decimal("0.00")) * nights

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
        rule_suffix = f" ({', '.join(dict.fromkeys(applied_rule_names))})" if applied_rule_names else ""
        db.add(HotelFolioItem(
            folio_id=folio.id,
            source_module="Room",
            reference_id=str(res.id),
            description=f"Room charges for {nights} night(s){rule_suffix}",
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
    building_id: Optional[UUID] = None,
    q: Optional[str] = None,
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
    """List reservations with filters and server-side q search"""
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    query = db.query(HotelReservation).filter(HotelReservation.property_id == property_id)
    if eff_b_id is not None:
        bldg_res_ids = (
            db.query(HotelReservationRoom.reservation_id)
            .join(HotelRoom, HotelReservationRoom.room_id == HotelRoom.id)
            .filter(HotelRoom.property_id == property_id, HotelRoom.building_id == eff_b_id)
        )
        query = query.filter(HotelReservation.id.in_(bldg_res_ids))

    if q and q.strip():
        term = f"%{q.strip()}%"
        matching_guest_ids = db.query(HotelGuest.id).filter(
            HotelGuest.property_id == property_id,
            or_(HotelGuest.full_name.ilike(term), HotelGuest.phone.ilike(term)),
        )
        matching_room_res_ids = (
            db.query(HotelReservationRoom.reservation_id)
            .join(HotelRoom, HotelReservationRoom.room_id == HotelRoom.id)
            .filter(HotelRoom.property_id == property_id, HotelRoom.room_number.ilike(term))
        )
        query = query.filter(
            or_(
                HotelReservation.booking_code.ilike(term),
                HotelReservation.guest_id.in_(matching_guest_ids),
                HotelReservation.id.in_(matching_room_res_ids),
            )
        )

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

    guest_ids = {r.guest_id for r in reservations if r.guest_id}
    guests_map = {
        g.id: g for g in db.query(HotelGuest).filter(HotelGuest.id.in_(guest_ids)).all()
    } if guest_ids else {}

    res_ids = [r.id for r in reservations]
    res_rooms_map = {}
    assigned_room_ids = set()
    if res_ids:
        for rr in db.query(HotelReservationRoom).filter(HotelReservationRoom.reservation_id.in_(res_ids)).all():
            res_rooms_map.setdefault(rr.reservation_id, []).append(rr)
            if rr.room_id:
                assigned_room_ids.add(rr.room_id)

    assigned_rooms_map = {
        rm.id: rm for rm in db.query(HotelRoom).filter(HotelRoom.id.in_(assigned_room_ids)).all()
    } if assigned_room_ids else {}

    items = []
    for res in reservations:
        guest = guests_map.get(res.guest_id)
        rr_list = res_rooms_map.get(res.id, [])
        primary_rr = rr_list[0] if rr_list else None
        primary_room = assigned_rooms_map.get(primary_rr.room_id) if (primary_rr and primary_rr.room_id) else None
        items.append({
            "id": str(res.id),
            "property_id": str(res.property_id),
            "guest_id": str(res.guest_id),
            "guest_name": guest.full_name if guest else None,
            "guest_phone": guest.phone if guest else None,
            "booking_code": res.booking_code,
            "source": res.source,
            "status": res.status,
            "room_id": str(primary_room.id) if primary_room else (str(primary_rr.room_id) if (primary_rr and primary_rr.room_id) else None),
            "room_number": primary_room.room_number if primary_room else None,
            "check_in_date": str(res.check_in_date),
            "check_out_date": str(res.check_out_date),
            "nights": res.nights,
            "adults": res.adults,
            "children": res.children,
            "advance_amount": float(res.advance_amount or 0),
            "total_estimated_charges": float(res.total_estimated_charges or 0),
            "payment_status": res.payment_status,
            "special_requests": res.special_requests,
            "internal_notes": res.internal_notes,
            "corporate_id": str(res.corporate_id) if res.corporate_id else None,
            "travel_agent_id": str(res.travel_agent_id) if res.travel_agent_id else None,
            "ota_id": str(res.ota_id) if res.ota_id else None,
            "group_booking_id": str(res.group_booking_id) if res.group_booking_id else None,
            "created_at": res.created_at.isoformat() if res.created_at else None,
        })

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "reservations": items,
    }


@router.get("/available-rooms")
def list_available_rooms(
    property_id: UUID,
    check_in_date: date = Query(...),
    check_out_date: date = Query(...),
    building_id: Optional[UUID] = None,
    category_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List active rooms available for the given date range (excluding overlapping bookings & maintenance)."""
    if check_out_date <= check_in_date:
        raise HTTPException(status_code=400, detail="check_out_date must be after check_in_date")

    overlapping_room_ids_q = (
        db.query(HotelReservationRoom.room_id)
        .join(HotelReservation, HotelReservation.id == HotelReservationRoom.reservation_id)
        .filter(
            HotelReservation.property_id == property_id,
            HotelReservation.status.in_(["Confirmed", "Tentative", "CheckedIn"]),
            HotelReservationRoom.room_id.isnot(None),
            HotelReservation.check_in_date < check_out_date,
            HotelReservation.check_out_date > check_in_date,
        )
    )
    occupied_ids = {row[0] for row in overlapping_room_ids_q.all()}

    rooms_q = (
        db.query(HotelRoom, HotelRoomCategory)
        .join(HotelRoomCategory, HotelRoom.category_id == HotelRoomCategory.id)
        .filter(
            HotelRoom.property_id == property_id,
            HotelRoom.is_active == True,
            HotelRoom.status.notin_(["Maintenance", "OutOfOrder"]),
        )
    )
    if building_id:
        rooms_q = rooms_q.filter(HotelRoom.building_id == building_id)
    if category_id:
        rooms_q = rooms_q.filter(HotelRoom.category_id == category_id)
    if occupied_ids:
        rooms_q = rooms_q.filter(~HotelRoom.id.in_(occupied_ids))

    rows = rooms_q.order_by(HotelRoom.floor_number, HotelRoom.room_number).all()
    result = []
    for room, cat in rows:
        rate_info = calculate_effective_rate(
            db,
            property_id=property_id,
            category=cat,
            check_in_date=check_in_date,
            check_out_date=check_out_date,
            building_id=room.building_id,
        )
        result.append({
            "id": room.id,
            "room_number": room.room_number,
            "floor_id": room.floor_id,
            "floor_number": room.floor_number,
            "building_id": room.building_id,
            "category_id": room.category_id,
            "category_name": cat.name,
            "default_base_price": rate_info["default_base_price"],
            "base_price": rate_info["effective_rate"],
            "effective_rate": rate_info["effective_rate"],
            "adjustment_amount": rate_info["adjustment_amount"],
            "applied_pricing_rule": rate_info["applied_rule"],
            "bed_config": room.bed_config,
            "status": room.status,
            "amenities": room.amenities or [],
            "photos": room.photos or [],
        })
    return result


def _build_receipt_bundle(db: Session, res: HotelReservation) -> dict:
    """Build receipt summary dict and generate PDF receipt URL."""
    prop = db.query(HotelProperty).filter(HotelProperty.id == res.property_id).first()
    guest = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
    folio = res.folio
    folio_items = (
        db.query(HotelFolioItem)
        .filter(HotelFolioItem.folio_id == folio.id)
        .order_by(HotelFolioItem.posted_at.asc())
        .all()
        if folio else []
    )
    payments = (
        db.query(HotelPayment)
        .filter(HotelPayment.folio_id == folio.id)
        .order_by(HotelPayment.paid_at.asc())
        .all()
        if folio else []
    )
    room_lines = []
    for rr in res.rooms:
        room_obj = db.query(HotelRoom).filter(HotelRoom.id == rr.room_id).first() if rr.room_id else None
        cat_obj = db.query(HotelRoomCategory).filter(HotelRoomCategory.id == rr.room_category_id).first()
        room_lines.append({
            "room_number": room_obj.room_number if room_obj else "Unassigned",
            "category_name": cat_obj.name if cat_obj else "Room",
            "default_base_price": float(cat_obj.base_price) if cat_obj else float(rr.nightly_rate or 0),
            "nightly_rate": float(rr.nightly_rate),
            "discount_amount": float(rr.discount_amount or 0),
            "is_complimentary": bool(rr.is_complimentary),
            "pricing_rule_id": str(rr.pricing_rule_id) if rr.pricing_rule_id else None,
            "pricing_rule_name": rr.pricing_rule_name,
            "pricing_adjustment_amount": float(rr.pricing_adjustment_amount or 0),
        })

    receipt_url = generate_reservation_receipt_pdf(prop, guest, res, folio, room_lines, payments, folio_items=folio_items)
    return {
        "receipt_url": receipt_url,
        "receipt": {
            "booking_code": res.booking_code,
            "folio_number": folio.folio_number if folio else None,
            "guest_name": guest.full_name if guest else None,
            "guest_phone": guest.phone if guest else None,
            "check_in_date": str(res.check_in_date),
            "check_out_date": str(res.check_out_date),
            "nights": res.nights,
            "rooms": room_lines,
            "folio_items": [
                {
                    "id": str(fi.id),
                    "item_type": fi.item_type or fi.source_module,
                    "description": fi.description,
                    "quantity": float(fi.quantity or 1),
                    "unit_price": float(fi.unit_price or fi.amount or 0),
                    "amount": float(fi.amount or 0),
                    "notes": fi.notes,
                    "posted_at": fi.posted_at.isoformat() if fi.posted_at else None,
                }
                for fi in folio_items
            ],
            "total_charges": float(folio.total_charges) if folio else 0.0,
            "total_taxes": float(folio.total_taxes) if folio else 0.0,
            "total_payments": float(folio.total_payments) if folio else 0.0,
            "balance_due": float(folio.balance_due) if folio else 0.0,
            "payment_status": res.payment_status,
            "payments": [
                {
                    "id": str(p.id),
                    "amount": float(p.amount),
                    "mode": p.mode,
                    "reference_no": p.reference_no,
                    "paid_at": p.paid_at.isoformat() if p.paid_at else None,
                }
                for p in payments
            ],
        },
    }


@router.post("/front-desk-booking", status_code=status.HTTP_201_CREATED)
def create_front_desk_booking(
    payload: FrontDeskBookingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One-step front-desk reservation + advance payment + optional check-in + PDF receipt."""
    _validate_guest_and_property(db, payload.property_id, payload.guest_id, current_user)

    # Guard: post-dated bookings (check_in_date > today) cannot be checked in immediately
    effective_check_in_now = bool(payload.check_in_now) and payload.check_in_date <= date.today()

    # Validate selected rooms are free for the date range
    selected_room_ids = [r.room_id for r in payload.rooms if r.room_id is not None]
    if selected_room_ids:
        rooms_db = db.query(HotelRoom).filter(HotelRoom.id.in_(selected_room_ids)).with_for_update().all()
        if len(rooms_db) != len(set(selected_room_ids)):
            raise HTTPException(status_code=404, detail="One or more selected rooms not found")
        if effective_check_in_now:
            for rm in rooms_db:
                if rm.status not in ("Available", "Reserved", "Clean", "Inspected"):
                    raise HTTPException(status_code=409, detail=f"Room {rm.room_number} is not available for check-in")
        overlap = (
            db.query(HotelReservationRoom)
            .join(HotelReservation, HotelReservation.id == HotelReservationRoom.reservation_id)
            .filter(
                HotelReservationRoom.room_id.in_(selected_room_ids),
                HotelReservation.status.in_(["Confirmed", "Tentative", "CheckedIn"]),
                HotelReservation.check_in_date < payload.check_out_date,
                HotelReservation.check_out_date > payload.check_in_date,
            )
            .first()
        )
        if overlap:
            raise HTTPException(status_code=409, detail="Selected room is already booked for those dates")

    nights = _calculate_nights(payload.check_in_date, payload.check_out_date)
    resolved_rooms = []
    applied_rule_names = []
    total_room_charge = Decimal("0.00")
    for r in payload.rooms:
        resolved = resolve_room_pricing(db, payload.property_id, r, payload.check_in_date, payload.check_out_date)
        resolved_rooms.append(resolved)
        if resolved["pricing_rule_name"]:
            applied_rule_names.append(resolved["pricing_rule_name"])
        if not r.is_complimentary:
            total_room_charge += max((resolved["nightly_rate"] - r.discount_amount), Decimal("0.00")) * nights

    balance_due = total_room_charge - payload.advance_amount
    payment_status = "Paid" if balance_due <= 0 else ("Partial" if payload.advance_amount > 0 else "Pending")
    res_status = "CheckedIn" if effective_check_in_now else ("Confirmed" if payload.check_in_date > date.today() and payload.status == "CheckedIn" else payload.status)

    res = HotelReservation(
        property_id=payload.property_id,
        guest_id=payload.guest_id,
        booking_code=_generate_booking_code(payload.source),
        source=payload.source,
        status=res_status,
        check_in_date=payload.check_in_date,
        check_out_date=payload.check_out_date,
        nights=nights,
        adults=payload.adults,
        children=payload.children,
        special_requests=payload.special_requests,
        internal_notes=payload.internal_notes,
        advance_amount=payload.advance_amount,
        total_estimated_charges=total_room_charge,
        payment_status=payment_status,
        confirmed_at=datetime.utcnow() if res_status in ("Confirmed", "CheckedIn") else None,
        actual_check_in_at=datetime.utcnow() if effective_check_in_now else None,
    )
    db.add(res)
    db.flush()

    for idx, r in enumerate(payload.rooms):
        res_info = resolved_rooms[idx]
        db.add(HotelReservationRoom(
            reservation_id=res.id,
            room_category_id=r.room_category_id,
            room_id=r.room_id,
            rate_plan_id=r.rate_plan_id,
            nightly_rate=res_info["nightly_rate"],
            accompanying_guests=r.accompanying_guests,
            is_complimentary=r.is_complimentary,
            discount_amount=r.discount_amount,
            discount_reason=r.discount_reason,
            pricing_rule_id=res_info["pricing_rule_id"],
            pricing_rule_name=res_info["pricing_rule_name"],
            pricing_adjustment_amount=res_info["pricing_adjustment_amount"],
        ))
        if r.room_id:
            rm = db.query(HotelRoom).filter(HotelRoom.id == r.room_id).first()
            if effective_check_in_now:
                if rm:
                    rm.status = "Occupied"
            elif res_status in ("Confirmed", "Tentative"):
                mark_room_reserved_if_clean(rm)

    folio = HotelFolio(
        property_id=payload.property_id,
        reservation_id=res.id,
        guest_id=payload.guest_id,
        folio_number=f"FOL-{uuid.uuid4().hex[:8].upper()}",
        status="Settled" if balance_due <= 0 else "Open",
        total_charges=total_room_charge,
        total_payments=payload.advance_amount,
        balance_due=balance_due,
    )
    db.add(folio)
    db.flush()

    if total_room_charge > 0:
        rule_suffix = f" ({', '.join(dict.fromkeys(applied_rule_names))})" if applied_rule_names else ""
        db.add(HotelFolioItem(
            folio_id=folio.id,
            source_module="Room",
            reference_id=str(res.id),
            description=f"Room charges for {nights} night(s){rule_suffix}",
            amount=total_room_charge,
            posted_by=current_user.id,
        ))

    if payload.advance_amount > 0:
        db.add(HotelPayment(
            folio_id=folio.id,
            amount=payload.advance_amount,
            mode=payload.payment_mode,
            cashier_id=current_user.id,
        ))

    db.commit()
    db.refresh(res)
    db.refresh(folio)
    bundle = _build_receipt_bundle(db, res)

    return {
        "reservation": res,
        "folio_id": folio.id,
        "folio_number": folio.folio_number,
        "total_charges": float(folio.total_charges),
        "advance_paid": float(folio.total_payments),
        "balance_due": float(folio.balance_due),
        "payment_status": res.payment_status,
        **bundle,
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
    hk_notes = (
        db.query(HotelHousekeepingNote)
        .filter(HotelHousekeepingNote.reservation_id == res.id)
        .order_by(HotelHousekeepingNote.created_at.desc())
        .all()
    )
    lost_items = (
        db.query(HotelLostAndFound)
        .filter(HotelLostAndFound.reservation_id == res.id)
        .order_by(HotelLostAndFound.created_at.desc())
        .all()
    )
    folio_items = list(res.folio.items) if res.folio else []
    folio_payments = list(res.folio.payments) if res.folio else []

    return {
        "reservation": res,
        "guest": guest,
        "corporate": corporate,
        "travel_agent": travel_agent,
        "ota": ota,
        "group_booking": group,
        "rooms": res.rooms,
        "folio": res.folio,
        "folio_items": folio_items,
        "folio_payments": folio_payments,
        "housekeeping_notes": [
            {
                "id": str(n.id),
                "type": n.note_type,
                "note": n.note,
                "amount": float(n.amount or 0),
                "room_number": n.room_number,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in hk_notes
        ],
        "lost_and_found": lost_items,
    }


@router.patch("/{reservation_id}")
def update_reservation(
    reservation_id: UUID,
    payload: ReservationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update reservation details, dates, room assignment, or rates and recalculate folio."""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if res.status in ("CheckedOut", "Cancelled"):
        raise HTTPException(status_code=400, detail=f"Cannot edit reservation in status {res.status}")

    new_check_in = payload.check_in_date or res.check_in_date
    new_check_out = payload.check_out_date or res.check_out_date
    if new_check_out <= new_check_in:
        raise HTTPException(status_code=400, detail="check_out_date must be after check_in_date")

    if payload.room_id is not None and res.rooms:
        room = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).first()
        if not room:
            raise HTTPException(status_code=404, detail="Selected room not found")
        overlap = (
            db.query(HotelReservationRoom)
            .join(HotelReservation, HotelReservation.id == HotelReservationRoom.reservation_id)
            .filter(
                HotelReservation.id != res.id,
                HotelReservationRoom.room_id == payload.room_id,
                HotelReservation.status.in_(["Confirmed", "Tentative", "CheckedIn"]),
                HotelReservation.check_in_date < new_check_out,
                HotelReservation.check_out_date > new_check_in,
            )
            .first()
        )
        if overlap:
            raise HTTPException(status_code=409, detail="Selected room is already booked for those dates")
        res.rooms[0].room_id = payload.room_id

    if res.rooms:
        if payload.nightly_rate is not None:
            res.rooms[0].nightly_rate = payload.nightly_rate
        if payload.discount_amount is not None:
            res.rooms[0].discount_amount = payload.discount_amount
        if payload.is_complimentary is not None:
            res.rooms[0].is_complimentary = payload.is_complimentary

    res.check_in_date = new_check_in
    res.check_out_date = new_check_out
    res.nights = _calculate_nights(new_check_in, new_check_out)

    if payload.adults is not None:
        res.adults = payload.adults
    if payload.children is not None:
        res.children = payload.children
    if payload.status is not None:
        res.status = payload.status
    if payload.special_requests is not None:
        res.special_requests = payload.special_requests
    if payload.internal_notes is not None:
        res.internal_notes = payload.internal_notes

    total_room_charge = Decimal("0.00")
    for rr in res.rooms:
        if not rr.is_complimentary:
            total_room_charge += max((rr.nightly_rate - (rr.discount_amount or Decimal("0.00"))), Decimal("0.00")) * res.nights
    res.total_estimated_charges = total_room_charge

    if res.folio:
        res.folio.total_charges = total_room_charge
        res.folio.balance_due = total_room_charge + (res.folio.total_taxes or Decimal("0.00")) - (res.folio.total_payments or Decimal("0.00"))
        if res.folio.balance_due <= 0:
            res.payment_status = "Paid"
        elif (res.folio.total_payments or Decimal("0.00")) > 0:
            res.payment_status = "Partial"
        else:
            res.payment_status = "Pending"

    db.commit()
    db.refresh(res)
    return {
        "reservation": res,
        "folio_id": res.folio.id if res.folio else None,
        "balance_due": float(res.folio.balance_due) if res.folio else 0.0,
        "rooms": res.rooms,
    }


@router.delete("/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reservation(
    reservation_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a reservation (only before check-in / after cancellation)."""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if res.status in ("CheckedIn", "CheckedOut"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete reservation in status {res.status}. Cancel or check out first.",
        )

    for rr in res.rooms:
        if rr.room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == rr.room_id).first()
            if room and room.status == "Reserved":
                room.status = "Available"

    db.delete(res)
    db.commit()
    return None


@router.post("/{reservation_id}/check-out")
@router.post("/{reservation_id}/checkout", include_in_schema=False)
def check_out_guest(
    reservation_id: UUID,
    payload: CheckOutRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Settle any remaining folio balance, check out guest, update room status, and generate final receipt."""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if res.status != "CheckedIn":
        raise HTTPException(status_code=400, detail=f"Cannot check out reservation in status {res.status}")

    folio = res.folio
    if folio:
        if payload.payment_amount > 0:
            db.add(HotelPayment(
                folio_id=folio.id,
                amount=payload.payment_amount,
                mode=payload.payment_mode,
                reference_no=payload.reference_no,
                cashier_id=current_user.id,
            ))
            folio.total_payments = Decimal(str(folio.total_payments or 0)) + payload.payment_amount

        balance_due = Decimal(str(folio.total_charges or 0)) + Decimal(str(folio.total_taxes or 0)) - Decimal(str(folio.total_payments or 0))
        folio.balance_due = balance_due
        if balance_due > 0:
            db.rollback()
            raise HTTPException(
                status_code=400,
                detail=f"Unpaid balance of {float(balance_due):.2f} remains. Collect full payment before check-out.",
            )
        folio.status = "Settled"
    else:
        balance_due = Decimal("0.00")

    res.status = "CheckedOut"
    res.payment_status = "Paid"
    res.actual_check_out_at = datetime.utcnow()

    next_room_status = "Dirty" if payload.mark_room_dirty else "Available"
    for rr in res.rooms:
        if rr.room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == rr.room_id).first()
            if room:
                room.status = next_room_status

    db.commit()
    db.refresh(res)
    if folio:
        db.refresh(folio)
    bundle = _build_receipt_bundle(db, res)

    return {
        "reservation": res,
        "folio": folio,
        "balance_due": float(balance_due),
        "receipt_url": bundle["receipt_url"],
        "receipt": bundle["receipt"],
    }


@router.post("/{reservation_id}/collect-payment")
def collect_reservation_payment(
    reservation_id: UUID,
    payload: FrontDeskPaymentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Collect advance or due payment on a reservation folio and regenerate receipt."""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if not res.folio:
        raise HTTPException(status_code=404, detail="Folio not found for this reservation")

    folio = res.folio
    db.add(HotelPayment(
        folio_id=folio.id,
        amount=payload.amount,
        mode=payload.mode,
        reference_no=payload.reference_no,
        cashier_id=current_user.id,
    ))
    folio.total_payments += payload.amount
    folio.balance_due = folio.total_charges + folio.total_taxes - folio.total_payments
    if folio.balance_due <= 0:
        folio.status = "Settled"
        res.payment_status = "Paid"
    else:
        res.payment_status = "Partial"

    db.commit()
    db.refresh(res)
    db.refresh(folio)
    bundle = _build_receipt_bundle(db, res)
    return {
        "status": "PaymentRecorded",
        "folio_id": folio.id,
        "folio_number": folio.folio_number,
        "total_charges": float(folio.total_charges),
        "total_payments": float(folio.total_payments),
        "balance_due": float(folio.balance_due),
        "payment_status": res.payment_status,
        **bundle,
    }


@router.get("/{reservation_id}/receipt")
def get_reservation_receipt(
    reservation_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate and return receipt summary + PDF URL for a reservation."""
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    return _build_receipt_bundle(db, res)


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