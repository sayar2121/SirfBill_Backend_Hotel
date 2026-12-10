import base64
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from dependencies import get_current_user
from models.database import get_db
from models.user import User
from models.hotel_property import (
    HotelProperty,
    HotelBuilding,
    HotelRoomCategory,
    HotelRoom,
)
from models.hotel_guest import HotelGuest
from models.hotel_reservation import (
    HotelReservation,
    HotelReservationRoom,
    HotelFolio,
    HotelFolioItem,
    HotelPayment,
)
from schemas.hotel import (
    PropertyCreate,
    BuildingCreate,
    RoomCategoryCreate,
    RoomCreate,
    RoomStatusUpdate,
    GuestCreate,
    ReservationCreate,
    CheckInRequest,
    RoomTransferRequest,
    StayExtensionRequest,
    RestaurantRoomPostingRequest,
    CheckoutSettlementRequest,
)

router = APIRouter(prefix="/api/hotel", tags=["Hotel PMS"])


def _encrypt_sensitive(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("utf-8")


@router.post("/properties", status_code=status.HTTP_201_CREATED)
def create_property(payload: PropertyCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = HotelProperty(tenant_id=current_user.tenant_id or current_user.id, **payload.model_dump())
    db.add(prop)
    db.flush()

    # Auto-create Hotel Admin login for the Hotel Panel
    login_id = f"HTL-{(payload.code or payload.name[:3]).upper()}-{uuid.uuid4().hex[:4].upper()}"
    raw_password = uuid.uuid4().hex[:8]
    hotel_admin = User(
        tenant_id=prop.tenant_id,
        outlet_id=prop.id,
        role="hotel_admin",
        phone=login_id,
        name=f"{payload.name} Admin",
        password=raw_password,
        is_active=True,
    )
    db.add(hotel_admin)
    db.commit()
    db.refresh(prop)

    return {
        "property": prop,
        "admin_login": {
            "user_id": hotel_admin.id,
            "login_id": login_id,
            "password": raw_password,
            "role": hotel_admin.role,
        },
    }


@router.post("/buildings", status_code=status.HTTP_201_CREATED)
def create_building(payload: BuildingCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    property_id = payload.property_id or current_user.outlet_id
    if not property_id:
        raise HTTPException(status_code=400, detail="property_id is required")

    prop = db.query(HotelProperty).filter(HotelProperty.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")

    data = payload.model_dump()
    data["property_id"] = property_id
    data["tenant_id"] = prop.tenant_id
    b = HotelBuilding(**data)
    db.add(b)
    db.flush()

    # Auto-create building-level logins for all departments
    building_code = (payload.code or payload.name[:3]).upper()
    logins = {}
    
    # Define all department roles with prefixes
    departments = [
        ("building_manager", "MGR", f"{payload.name} Manager"),
        ("front_desk", "FD", f"{payload.name} Front Desk"),
        ("housekeeping", "HK", f"{payload.name} Housekeeping"),
        ("inventory", "INV", f"{payload.name} Inventory"),
        ("accounts", "ACC", f"{payload.name} Accounts"),
    ]
    
    for role, prefix, name in departments:
        login_id = f"BLD-{building_code}-{prefix}-{uuid.uuid4().hex[:4].upper()}"
        raw_password = uuid.uuid4().hex[:8]
        dept_user = User(
            tenant_id=prop.tenant_id,
            outlet_id=b.id,
            role=role,
            phone=login_id,
            name=name,
            password=raw_password,
            is_active=True,
        )
        db.add(dept_user)
        db.flush()
        logins[role] = {
            "user_id": dept_user.id,
            "login_id": login_id,
            "password": raw_password,
            "role": role,
        }

    db.commit()
    db.refresh(b)

    return {
        "building": b,
        "logins": logins,
    }


@router.get("/properties/{property_id}/full-details")
def get_property_full_details(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = db.query(HotelProperty).filter(HotelProperty.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")

    buildings_data = []
    for b in prop.buildings:
        # Get all department users for this building
        dept_users = db.query(User).filter(User.outlet_id == b.id).all()
        logins = {}
        for u in dept_users:
            logins[u.role] = {
                "user_id": u.id,
                "login_id": u.phone,
                "role": u.role,
                "name": u.name,
            }
        
        buildings_data.append({
            "id": b.id,
            "name": b.name,
            "code": b.code,
            "logins": logins,
            "rooms": b.rooms,
        })

    return {
        "property": prop,
        "buildings": buildings_data,
    }


@router.post("/room-categories", status_code=status.HTTP_201_CREATED)
def create_room_category(payload: RoomCategoryCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    cat = HotelRoomCategory(**payload.model_dump())
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
def create_room(payload: RoomCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    room = HotelRoom(**payload.model_dump())
    db.add(room)
    db.commit()
    db.refresh(room)
    return room


@router.patch("/rooms/{room_id}/status")
def update_room_status(room_id: UUID, payload: RoomStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    room = db.query(HotelRoom).filter(HotelRoom.id == room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found")
    room.status = payload.status
    db.commit()
    db.refresh(room)
    return room


@router.post("/guests", status_code=status.HTTP_201_CREATED)
def create_guest(payload: GuestCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    guest = HotelGuest(
        tenant_id=current_user.tenant_id or current_user.id,
        guest_code=f"GST-{uuid.uuid4().hex[:6].upper()}",
        **payload.model_dump(),
    )
    db.add(guest)
    db.commit()
    db.refresh(guest)
    return guest


@router.get("/guests")
def list_guests(property_id: UUID, q: Optional[str] = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    query = db.query(HotelGuest).filter(HotelGuest.property_id == property_id)
    if q:
        query = query.filter(HotelGuest.full_name.ilike(f"%{q}%") | HotelGuest.phone.ilike(f"%{q}%"))
    return query.order_by(HotelGuest.created_at.desc()).limit(50).all()


@router.post("/reservations", status_code=status.HTTP_201_CREATED)
def create_reservation(payload: ReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    nights = max((payload.check_out_date - payload.check_in_date).days, 1)
    res = HotelReservation(
        property_id=payload.property_id,
        guest_id=payload.guest_id,
        booking_code=f"RES-{uuid.uuid4().hex[:8].upper()}",
        source=payload.source,
        status=payload.status,
        check_in_date=payload.check_in_date,
        check_out_date=payload.check_out_date,
        nights=nights,
        adults=payload.adults,
        children=payload.children,
        special_requests=payload.special_requests,
        advance_amount=payload.advance_amount,
        payment_status="Partial" if payload.advance_amount > 0 else "Pending",
    )
    db.add(res)
    db.flush()

    total_room_charge = Decimal("0.00")
    for r in payload.rooms:
        rr = HotelReservationRoom(
            reservation_id=res.id,
            room_category_id=r.room_category_id,
            room_id=r.room_id,
            rate_plan_id=r.rate_plan_id,
            nightly_rate=r.nightly_rate,
            accompanying_guests=r.accompanying_guests,
        )
        db.add(rr)
        total_room_charge += r.nightly_rate * nights

    folio = HotelFolio(
        property_id=payload.property_id,
        reservation_id=res.id,
        guest_id=payload.guest_id,
        folio_number=f"FOL-{uuid.uuid4().hex[:8].upper()}",
        total_charges=total_room_charge,
        total_payments=payload.advance_amount,
        balance_due=total_room_charge - payload.advance_amount,
    )
    db.add(folio)
    db.flush()

    db.add(HotelFolioItem(
        folio_id=folio.id,
        source_module="Room",
        reference_id=str(res.id),
        description=f"Room charges for {nights} night(s)",
        amount=total_room_charge,
        posted_by=current_user.id,
    ))

    db.commit()
    db.refresh(res)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.get("/reservations/calendar")
def get_reservation_calendar(
    property_id: UUID,
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rooms = db.query(HotelRoom).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True).all()
    reservations = (
        db.query(HotelReservation)
        .filter(
            HotelReservation.property_id == property_id,
            HotelReservation.status.notin_(["Cancelled", "NoShow"]),
            HotelReservation.check_in_date <= end_date,
            HotelReservation.check_out_date >= start_date,
        )
        .all()
    )
    return {"rooms": rooms, "reservations": reservations}


@router.post("/reservations/{reservation_id}/check-in")
def check_in_guest(reservation_id: UUID, payload: CheckInRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if res.status not in ("Confirmed", "Tentative"):
        raise HTTPException(status_code=400, detail=f"Cannot check in reservation in status {res.status}")

    room = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).with_for_update().first()
    if not room or room.status not in ("Available", "Reserved", "Clean", "Inspected"):
        raise HTTPException(status_code=409, detail="Selected room is not available for check-in")

    if payload.id_document:
        guest = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
        if guest:
            docs = list(guest.id_documents or [])
            docs.append({
                "id_type": payload.id_document.id_type,
                "id_number_encrypted": _encrypt_sensitive(payload.id_document.id_number),
                "document_url_encrypted": _encrypt_sensitive(payload.id_document.document_url) if payload.id_document.document_url else None,
                "cform_data": payload.id_document.cform_data,
                "verified_by": str(current_user.id),
                "verified_at": datetime.utcnow().isoformat(),
            })
            guest.id_documents = docs

    if res.rooms:
        res.rooms[0].room_id = room.id
        res.rooms[0].accompanying_guests = payload.accompanying_guests

    if payload.deposit_amount > 0 and res.folio:
        db.add(HotelPayment(
            folio_id=res.folio.id,
            amount=payload.deposit_amount,
            mode=payload.payment_mode,
            cashier_id=current_user.id,
        ))
        res.folio.total_payments += payload.deposit_amount
        res.folio.balance_due = res.folio.total_charges + res.folio.total_taxes - res.folio.total_payments

    res.status = "CheckedIn"
    room.status = "Occupied"
    db.commit()
    return {"status": "CheckedIn", "room_number": room.room_number, "folio_id": res.folio.id if res.folio else None}


@router.post("/reservations/{reservation_id}/transfer-room")
def transfer_room(reservation_id: UUID, payload: RoomTransferRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id, HotelReservation.status == "CheckedIn").first()
    if not res or not res.rooms:
        raise HTTPException(status_code=404, detail="Active checked-in reservation not found")

    new_room = db.query(HotelRoom).filter(HotelRoom.id == payload.new_room_id).with_for_update().first()
    if not new_room or new_room.status not in ("Available", "Clean", "Inspected"):
        raise HTTPException(status_code=409, detail="Target room is not available")

    old_room_id = res.rooms[0].room_id
    if old_room_id:
        old_room = db.query(HotelRoom).filter(HotelRoom.id == old_room_id).first()
        if old_room:
            old_room.status = "Dirty"

    res.rooms[0].room_id = new_room.id
    new_room.status = "Occupied"
    db.commit()
    return {"status": "Transferred", "new_room_number": new_room.room_number}


@router.post("/reservations/{reservation_id}/extend-stay")
def extend_stay(reservation_id: UUID, payload: StayExtensionRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    res = db.query(HotelReservation).filter(HotelReservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if payload.new_check_out_date <= res.check_out_date:
        raise HTTPException(status_code=400, detail="New check-out date must be after current check-out date")

    extra_nights = (payload.new_check_out_date - res.check_out_date).days
    res.check_out_date = payload.new_check_out_date
    res.nights += extra_nights

    if res.rooms and res.folio:
        extra_charge = res.rooms[0].nightly_rate * extra_nights
        db.add(HotelFolioItem(
            folio_id=res.folio.id,
            source_module="Room",
            reference_id=f"EXT-{uuid.uuid4().hex[:6]}",
            description=f"Stay extension ({extra_nights} night(s))",
            amount=extra_charge,
            posted_by=current_user.id,
        ))
        res.folio.total_charges += extra_charge
        res.folio.balance_due += extra_charge

    db.commit()
    return {"status": "Extended", "new_check_out_date": res.check_out_date, "nights": res.nights}


@router.get("/rooms/{room_number}/active-stay")
def get_active_stay_by_room(property_id: UUID, room_number: str, db: Session = Depends(get_db)):
    room = db.query(HotelRoom).filter(HotelRoom.property_id == property_id, HotelRoom.room_number == room_number).first()
    if not room or room.status != "Occupied":
        raise HTTPException(status_code=404, detail="No active occupied stay for this room")

    res_room = (
        db.query(HotelReservationRoom)
        .join(HotelReservation, HotelReservation.id == HotelReservationRoom.reservation_id)
        .filter(HotelReservationRoom.room_id == room.id, HotelReservation.status == "CheckedIn")
        .first()
    )
    if not res_room:
        raise HTTPException(status_code=404, detail="Active checked-in reservation not found")

    res = res_room.reservation
    guest = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
    return {
        "room_number": room.room_number,
        "reservation_id": res.id,
        "booking_code": res.booking_code,
        "folio_id": res.folio.id if res.folio else None,
        "guest_name": guest.full_name if guest else None,
        "status": res.status,
    }


@router.post("/folios/room-posting", status_code=status.HTTP_201_CREATED)
def post_restaurant_bill_to_room(payload: RestaurantRoomPostingRequest, db: Session = Depends(get_db)):
    stay = get_active_stay_by_room(property_id=payload.property_id, room_number=payload.room_number, db=db)
    folio_id = stay["folio_id"]
    if not folio_id:
        raise HTTPException(status_code=400, detail="Guest folio not found")

    existing = (
        db.query(HotelFolioItem)
        .filter(
            HotelFolioItem.folio_id == folio_id,
            HotelFolioItem.source_module == "RestaurantPOS",
            HotelFolioItem.reference_id == payload.restaurant_order_id,
        )
        .first()
    )
    if existing:
        return {"status": "AlreadyPosted", "folio_item_id": existing.id}

    total_tax = payload.cgst + payload.sgst
    item = HotelFolioItem(
        folio_id=folio_id,
        source_module="RestaurantPOS",
        reference_id=payload.restaurant_order_id,
        description=f"[{payload.outlet_name}] {payload.description}",
        amount=payload.amount,
        tax_amount=total_tax,
        cgst=payload.cgst,
        sgst=payload.sgst,
    )
    db.add(item)

    folio = db.query(HotelFolio).filter(HotelFolio.id == folio_id).first()
    folio.total_charges += payload.amount
    folio.total_taxes += total_tax
    folio.balance_due = folio.total_charges + folio.total_taxes - folio.total_payments
    db.commit()
    db.refresh(item)
    return {"status": "Posted", "folio_item_id": item.id, "balance_due": folio.balance_due}


@router.post("/folios/{folio_id}/settle-and-checkout")
def settle_and_checkout(folio_id: UUID, payload: CheckoutSettlementRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    folio = db.query(HotelFolio).filter(HotelFolio.id == folio_id).first()
    if not folio:
        raise HTTPException(status_code=404, detail="Folio not found")

    if payload.amount > 0:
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

    res = folio.reservation
    res.status = "CheckedOut"
    res.payment_status = "Paid" if folio.balance_due <= 0 else "Partial"

    for rr in res.rooms:
        if rr.room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == rr.room_id).first()
            if room:
                room.status = "Dirty"

    db.commit()
    return {"status": "CheckedOut", "folio_status": folio.status, "balance_due": folio.balance_due}


@router.get("/dashboard/overview")
def get_dashboard_overview(property_id: Optional[UUID] = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from models.hotel_finance import HotelEventBooking

    property_id = property_id or current_user.outlet_id
    if not property_id:
        raise HTTPException(status_code=400, detail="property_id is required")

    total_rooms = db.query(func.count(HotelRoom.id)).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True).scalar() or 0
    status_counts = dict(
        db.query(HotelRoom.status, func.count(HotelRoom.id))
        .filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True)
        .group_by(HotelRoom.status)
        .all()
    )
    occupied = status_counts.get("Occupied", 0)
    occupancy_pct = round((occupied / total_rooms) * 100, 1) if total_rooms > 0 else 0.0

    today = date.today()
    todays_checkins = db.query(func.count(HotelReservation.id)).filter(
        HotelReservation.property_id == property_id,
        HotelReservation.check_in_date == today,
        HotelReservation.status == "CheckedIn",
    ).scalar() or 0
    todays_checkouts = db.query(func.count(HotelReservation.id)).filter(
        HotelReservation.property_id == property_id,
        HotelReservation.check_out_date == today,
        HotelReservation.status == "CheckedOut",
    ).scalar() or 0
    expected_arrivals = db.query(func.count(HotelReservation.id)).filter(
        HotelReservation.property_id == property_id,
        HotelReservation.check_in_date == today,
        HotelReservation.status.in_(["Confirmed", "Tentative"]),
    ).scalar() or 0
    expected_departures = db.query(func.count(HotelReservation.id)).filter(
        HotelReservation.property_id == property_id,
        HotelReservation.check_out_date == today,
        HotelReservation.status == "CheckedIn",
    ).scalar() or 0

    room_revenue = (
        db.query(func.coalesce(func.sum(HotelFolioItem.amount), 0))
        .join(HotelFolio, HotelFolio.id == HotelFolioItem.folio_id)
        .filter(HotelFolio.property_id == property_id, HotelFolioItem.source_module == "Room")
        .scalar()
        or Decimal("0.00")
    )
    restaurant_revenue = (
        db.query(func.coalesce(func.sum(HotelFolioItem.amount), 0))
        .join(HotelFolio, HotelFolio.id == HotelFolioItem.folio_id)
        .filter(HotelFolio.property_id == property_id, HotelFolioItem.source_module == "RestaurantPOS")
        .scalar()
        or Decimal("0.00")
    )
    banquet_revenue = (
        db.query(func.coalesce(func.sum(HotelEventBooking.total_quotation), 0))
        .filter(HotelEventBooking.property_id == property_id, HotelEventBooking.status != "Cancelled")
        .scalar()
        or Decimal("0.00")
    )
    total_collection = (
        db.query(func.coalesce(func.sum(HotelFolio.total_payments), 0))
        .filter(HotelFolio.property_id == property_id)
        .scalar()
        or Decimal("0.00")
    )
    outstanding_payments = (
        db.query(func.coalesce(func.sum(HotelFolio.balance_due), 0))
        .filter(HotelFolio.property_id == property_id, HotelFolio.balance_due > 0)
        .scalar()
        or Decimal("0.00")
    )

    adr = round(float(room_revenue) / occupied, 2) if occupied > 0 else 0.0
    revpar = round(float(room_revenue) / total_rooms, 2) if total_rooms > 0 else 0.0

    return {
        "total_rooms": total_rooms,
        "available_rooms": status_counts.get("Available", 0),
        "occupied_rooms": occupied,
        "reserved_rooms": status_counts.get("Reserved", 0),
        "dirty_rooms": status_counts.get("Dirty", 0),
        "maintenance_rooms": status_counts.get("OutOfOrder", 0),
        "todays_checkins": todays_checkins,
        "todays_checkouts": todays_checkouts,
        "expected_arrivals": expected_arrivals,
        "expected_departures": expected_departures,
        "room_revenue": float(room_revenue),
        "restaurant_revenue": float(restaurant_revenue),
        "banquet_revenue": float(banquet_revenue),
        "total_collection": float(total_collection),
        "outstanding_payments": float(outstanding_payments),
        "occupancy_percentage": occupancy_pct,
        "adr": adr,
        "revpar": revpar,
    }


@router.get("/dashboard/analytics")
def get_dashboard_analytics(property_id: Optional[UUID] = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from datetime import timedelta
    from models.hotel_finance import HotelEventBooking

    property_id = property_id or current_user.outlet_id
    if not property_id:
        raise HTTPException(status_code=400, detail="property_id is required")

    today = date.today()
    total_rooms = db.query(func.count(HotelRoom.id)).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True).scalar() or 0

    daily_revenue = []
    occupancy_trend = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        day_label = d.strftime("%a")

        folio_rev = (
            db.query(func.coalesce(func.sum(HotelFolioItem.amount), 0))
            .join(HotelFolio, HotelFolio.id == HotelFolioItem.folio_id)
            .filter(HotelFolio.property_id == property_id, func.date(HotelFolioItem.posted_at) == d)
            .scalar()
            or Decimal("0.00")
        )
        banquet_rev = (
            db.query(func.coalesce(func.sum(HotelEventBooking.total_quotation), 0))
            .filter(HotelEventBooking.property_id == property_id, HotelEventBooking.event_date == d, HotelEventBooking.status != "Cancelled")
            .scalar()
            or Decimal("0.00")
        )
        daily_revenue.append({"day": day_label, "date": str(d), "revenue": float(folio_rev + banquet_rev)})

        occ_count = (
            db.query(func.count(HotelReservation.id))
            .filter(
                HotelReservation.property_id == property_id,
                HotelReservation.status.in_(["CheckedIn", "CheckedOut"]),
                HotelReservation.check_in_date <= d,
                HotelReservation.check_out_date > d,
            )
            .scalar()
            or 0
        )
        occ_pct = round((occ_count / total_rooms) * 100, 1) if total_rooms > 0 else 0.0
        occupancy_trend.append({"day": day_label, "date": str(d), "occupancy_percentage": occ_pct})

    source_rows = (
        db.query(HotelReservation.source, func.count(HotelReservation.id))
        .filter(HotelReservation.property_id == property_id, HotelReservation.status != "Cancelled")
        .group_by(HotelReservation.source)
        .all()
    )
    total_bookings = sum(c for _, c in source_rows) or 1
    booking_sources = [
        {"source": src, "count": cnt, "percentage": round((cnt / total_bookings) * 100, 1)}
        for src, cnt in source_rows
    ]

    categories = db.query(HotelRoomCategory).filter(HotelRoomCategory.property_id == property_id).all()
    room_type_performance = []
    for cat in categories:
        cat_total = db.query(func.count(HotelRoom.id)).filter(HotelRoom.category_id == cat.id, HotelRoom.is_active == True).scalar() or 0
        cat_occ = db.query(func.count(HotelRoom.id)).filter(HotelRoom.category_id == cat.id, HotelRoom.status == "Occupied").scalar() or 0
        cat_pct = round((cat_occ / cat_total) * 100, 1) if cat_total > 0 else 0.0
        room_type_performance.append({
            "category": cat.name,
            "base_price": float(cat.base_price),
            "occupancy_percentage": cat_pct,
            "occupied_rooms": cat_occ,
            "total_rooms": cat_total,
        })

    return {
        "daily_revenue": daily_revenue,
        "occupancy_trend": occupancy_trend,
        "booking_sources": booking_sources,
        "room_type_performance": room_type_performance,
    }
