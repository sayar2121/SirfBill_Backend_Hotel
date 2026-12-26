import os
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from dependencies import get_current_user, resolve_effective_building_id
from models.database import get_db
from models.user import User
from models.hotel_property import HotelBuilding, HotelProperty, HotelRoom
from utils.hotel_receipt_pdf import generate_banquet_receipt_pdf
from models.hotel_reservation import HotelFolioItem
from models.hotel_finance import (
    HotelChartOfAccounts,
    HotelJournalEntry,
    HotelJournalLine,
    HotelBanquetHall,
    HotelBanquetPackage,
    HotelEventBooking,
    HotelEventPayment,
    HotelInventoryItem,
    HotelStockLedger,
    HotelVendor,
    HotelPurchaseOrder,
)
from schemas.hotel_finance import (
    AccountCreate,
    JournalEntryCreate,
    BanquetHallCreate,
    BanquetHallUpdate,
    BanquetHallStatusUpdate,
    BanquetPackageCreate,
    BanquetPackageUpdate,
    EventBookingCreate,
    EventBookingUpdate,
    EventPaymentRequest,
    InventoryItemCreate,
    StockMovementCreate,
    VendorCreate,
    PurchaseOrderCreate,
)

router = APIRouter(prefix="/api/hotel", tags=["Hotel Finance, Banquets & Inventory"])


# --- 1. Double-Entry Accounting (Module 12) ---
@router.post("/accounting/accounts", status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    acc = HotelChartOfAccounts(**payload.model_dump())
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return acc


@router.post("/accounting/journal-entries", status_code=status.HTTP_201_CREATED)
def create_journal_entry(payload: JournalEntryCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    entry = HotelJournalEntry(
        property_id=payload.property_id,
        entry_date=payload.entry_date or date.today(),
        reference_type=payload.reference_type,
        reference_id=payload.reference_id,
        narration=payload.narration,
        created_by=current_user.id,
    )
    db.add(entry)
    db.flush()

    for line in payload.lines:
        db.add(HotelJournalLine(
            journal_entry_id=entry.id,
            account_id=line.account_id,
            cost_centre=line.cost_centre,
            debit=line.debit,
            credit=line.credit,
        ))
    db.commit()
    db.refresh(entry)
    return entry


@router.get("/accounting/trial-balance")
def get_trial_balance(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = (
        db.query(
            HotelChartOfAccounts.code,
            HotelChartOfAccounts.name,
            HotelChartOfAccounts.account_type,
            func.coalesce(func.sum(HotelJournalLine.debit), 0).label("total_debit"),
            func.coalesce(func.sum(HotelJournalLine.credit), 0).label("total_credit"),
        )
        .outerjoin(HotelJournalLine, HotelJournalLine.account_id == HotelChartOfAccounts.id)
        .filter(HotelChartOfAccounts.property_id == property_id)
        .group_by(HotelChartOfAccounts.id)
        .all()
    )
    return [
        {
            "code": r.code,
            "name": r.name,
            "account_type": r.account_type,
            "total_debit": r.total_debit,
            "total_credit": r.total_credit,
        }
        for r in rows
    ]


BLOCKED_SAME_DAY_HALL_STATUSES = ("Dirty", "Assigned", "Cleaning", "Inspection", "Maintenance", "Inactive")
HOUSEKEEPING_HOLD_STATUSES = ("Dirty", "Assigned", "Cleaning", "Inspection")


def _sync_post_event_hall_statuses(db: Session, property_id: Optional[UUID] = None) -> None:
    """Transition expired Confirmed bookings to Completed and mark their halls Dirty (never Available)."""
    today = date.today()
    eff_end = func.coalesce(HotelEventBooking.event_end_date, HotelEventBooking.event_date)
    q = db.query(HotelEventBooking).filter(
        HotelEventBooking.status == "Confirmed",
        eff_end < today,
    )
    if property_id is not None:
        q = q.filter(HotelEventBooking.property_id == property_id)
    expired = q.all()
    if not expired:
        return
    hall_ids = {b.hall_id for b in expired if b.hall_id}
    halls = {
        h.id: h
        for h in db.query(HotelBanquetHall).filter(HotelBanquetHall.id.in_(hall_ids)).all()
    } if hall_ids else {}
    for b in expired:
        b.status = "Completed"
        hall = halls.get(b.hall_id)
        if hall and hall.status not in ("Maintenance", "Inactive"):
            hall.status = "Dirty"
    db.commit()


# --- 2. Banquets & Events (Module 09) ---
def _serialize_hall(
    hall: HotelBanquetHall,
    building_name: Optional[str] = None,
    current_status: Optional[str] = None,
    next_booking_date: Optional[date] = None,
) -> dict:
    manual_status = hall.status or "Available"
    if not hall.is_active:
        final_status = "Inactive"
    elif manual_status in BLOCKED_SAME_DAY_HALL_STATUSES:
        final_status = manual_status
    elif manual_status == "Clean" and (current_status in (None, "Available")):
        final_status = "Clean"
    else:
        final_status = current_status or "Available"

    return {
        "id": str(hall.id),
        "property_id": str(hall.property_id),
        "building_id": str(hall.building_id) if hall.building_id else None,
        "building_name": building_name,
        "name": hall.name,
        "hall_type": hall.hall_type or "Banquet Hall",
        "floor_number": hall.floor_number,
        "capacity": hall.capacity,
        "base_rent": float(hall.base_rent or 0),
        "pricing_by_event_type": hall.pricing_by_event_type or {},
        "amenities": hall.amenities or [],
        "photos": hall.photos or [],
        "area_sqft": float(hall.area_sqft) if hall.area_sqft is not None else None,
        "dimensions": hall.dimensions,
        "theater_capacity": hall.theater_capacity,
        "banquet_capacity": hall.banquet_capacity,
        "catering_included": bool(hall.catering_included) if hall.catering_included is not None else False,
        "is_outdoor": bool(hall.is_outdoor) if hall.is_outdoor is not None else False,
        "parking_slots": hall.parking_slots,
        "description": hall.description,
        "is_active": hall.is_active if hall.is_active is not None else True,
        "status": final_status,  # "Available" | "Booked" | "Quoted" | "Maintenance" | "Inactive"
        "manual_status": manual_status,  # The persisted manual override value
        "next_booking_date": next_booking_date.isoformat() if next_booking_date else None,
        "created_at": hall.created_at.isoformat() if hall.created_at else None,
    }


def _calc_days_count(start_date: date, end_date: Optional[date]) -> int:
    end = end_date or start_date
    return max((end - start_date).days + 1, 1)


def _has_hall_overlap(
    db: Session,
    hall_id: UUID,
    start_date: date,
    end_date: date,
    exclude_booking_id: Optional[UUID] = None,
) -> bool:
    eff_end = func.coalesce(HotelEventBooking.event_end_date, HotelEventBooking.event_date)
    q = db.query(HotelEventBooking.id).filter(
        HotelEventBooking.hall_id == hall_id,
        HotelEventBooking.status.in_(["Confirmed", "Quoted"]),
        HotelEventBooking.event_date <= end_date,
        eff_end >= start_date,
    )
    if exclude_booking_id is not None:
        q = q.filter(HotelEventBooking.id != exclude_booking_id)
    return q.first() is not None


def _recalc_event_totals(booking: HotelEventBooking) -> None:
    subtotal = (
        Decimal(str(booking.hall_rent or 0))
        + Decimal(str(booking.catering_amount or 0))
        + Decimal(str(booking.decoration_amount or 0))
        + Decimal(str(booking.additional_services or 0))
    )
    disc_pct = Decimal(str(booking.discount_percentage or 0))
    discount = Decimal(str(booking.discount_amount or 0))
    if disc_pct > 0 and discount == 0:
        discount = (subtotal * disc_pct / Decimal("100")).quantize(Decimal("0.01"))
        booking.discount_amount = discount
    tax = Decimal(str(booking.tax_amount or 0))
    total = max(subtotal - discount + tax, Decimal("0.00"))
    advance = Decimal(str(booking.advance_paid or 0))
    balance = total - advance
    booking.total_quotation = total
    booking.balance_due = balance
    if balance <= 0 and total > 0:
        booking.payment_status = "Paid"
    elif advance > 0:
        booking.payment_status = "Partial"
    else:
        booking.payment_status = "Pending"


def _build_banquet_receipt_bundle(db: Session, booking: HotelEventBooking, hall: Optional[HotelBanquetHall] = None, payments: Optional[list] = None) -> dict:
    prop = db.query(HotelProperty).filter(HotelProperty.id == booking.property_id).first()
    if hall is None:
        hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == booking.hall_id).first()
    if payments is None:
        payments = db.query(HotelEventPayment).filter(HotelEventPayment.booking_id == booking.id).order_by(HotelEventPayment.paid_at.asc()).all()
    receipt_url = generate_banquet_receipt_pdf(prop, hall, booking, payments)
    return {
        "receipt_url": receipt_url,
        "receipt": {
            "booking_code": booking.booking_code,
            "event_title": booking.event_title or f"{booking.client_name} ({booking.event_type})",
            "event_type": booking.event_type,
            "event_date": str(booking.event_date),
            "event_end_date": str(booking.event_end_date or booking.event_date),
            "days_count": booking.days_count or _calc_days_count(booking.event_date, booking.event_end_date),
            "hall_name": hall.name if hall else None,
            "client_name": booking.client_name,
            "client_phone": booking.client_phone,
            "hall_rent": float(booking.hall_rent or 0),
            "catering_amount": float(booking.catering_amount or 0),
            "decoration_amount": float(booking.decoration_amount or 0),
            "additional_services": float(booking.additional_services or 0),
            "discount_amount": float(booking.discount_amount or 0),
            "discount_percentage": float(booking.discount_percentage or 0),
            "tax_amount": float(booking.tax_amount or 0),
            "total_quotation": float(booking.total_quotation or 0),
            "advance_paid": float(booking.advance_paid or 0),
            "balance_due": float(booking.balance_due or 0),
            "payment_status": booking.payment_status or "Pending",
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


def _serialize_event_booking(
    booking: HotelEventBooking,
    hall: Optional[HotelBanquetHall] = None,
    building_name: Optional[str] = None,
    payments: Optional[list] = None,
    receipt_bundle: Optional[dict] = None,
) -> dict:
    total = float(booking.total_quotation or 0)
    advance = float(booking.advance_paid or 0)
    balance = float(booking.balance_due) if booking.balance_due is not None else max(total - advance, 0.0)
    data = {
        "id": str(booking.id),
        "property_id": str(booking.property_id),
        "building_id": str(booking.building_id) if booking.building_id else (str(hall.building_id) if hall and hall.building_id else None),
        "building_name": building_name,
        "hall_id": str(booking.hall_id),
        "hall_name": hall.name if hall else None,
        "booking_code": booking.booking_code,
        "event_title": booking.event_title or f"{booking.client_name} ({booking.event_type})",
        "client_name": booking.client_name,
        "client_phone": booking.client_phone,
        "client_email": booking.client_email,
        "event_type": booking.event_type,
        "event_date": str(booking.event_date),
        "event_end_date": str(booking.event_end_date or booking.event_date),
        "days_count": booking.days_count or _calc_days_count(booking.event_date, booking.event_end_date),
        "start_time": booking.start_time,
        "end_time": booking.end_time,
        "expected_guests": booking.expected_guests or 50,
        "hall_rent": float(booking.hall_rent or 0),
        "catering_amount": float(booking.catering_amount or 0),
        "decoration_amount": float(booking.decoration_amount or 0),
        "additional_services": float(booking.additional_services or 0),
        "discount_amount": float(booking.discount_amount or 0),
        "discount_percentage": float(booking.discount_percentage or 0),
        "tax_amount": float(booking.tax_amount or 0),
        "total_quotation": total,
        "advance_paid": advance,
        "balance_due": balance,
        "payment_status": booking.payment_status or "Pending",
        "packages": booking.packages or [],
        "client_documents": booking.client_documents or [],
        "notes": booking.notes,
        "status": booking.status,
        "created_at": booking.created_at.isoformat() if booking.created_at else None,
        "updated_at": booking.updated_at.isoformat() if booking.updated_at else None,
    }
    if payments is not None:
        data["payments"] = [
            {
                "id": str(p.id),
                "amount": float(p.amount),
                "mode": p.mode,
                "reference_no": p.reference_no,
                "paid_at": p.paid_at.isoformat() if p.paid_at else None,
            }
            for p in payments
        ]
    if receipt_bundle is not None:
        data["receipt_url"] = receipt_bundle["receipt_url"]
        data["receipt"] = receipt_bundle["receipt"]
    return data


@router.get("/banquets/halls")
def list_banquet_halls(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _sync_post_event_hall_statuses(db, property_id)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelBanquetHall).filter(HotelBanquetHall.property_id == property_id)
    if eff_b_id is not None:
        q = q.filter(HotelBanquetHall.building_id == eff_b_id)
    if is_active is not None:
        q = q.filter(HotelBanquetHall.is_active == is_active)
    halls = q.order_by(HotelBanquetHall.name.asc()).all()

    hall_ids = [h.id for h in halls]
    today = date.today()
    eff_end = func.coalesce(HotelEventBooking.event_end_date, HotelEventBooking.event_date)

    bookings = db.query(HotelEventBooking).filter(
        HotelEventBooking.hall_id.in_(hall_ids),
        eff_end >= today,
        HotelEventBooking.status.in_(["Enquiry", "Quoted", "Confirmed"]),
    ).order_by(HotelEventBooking.event_date.asc()).all() if hall_ids else []
    
    # Group bookings by hall_id
    from collections import defaultdict
    bookings_by_hall = defaultdict(list)
    for b in bookings:
        bookings_by_hall[b.hall_id].append(b)
    
    b_ids = {h.building_id for h in halls if h.building_id}
    b_map = {b.id: b.name for b in db.query(HotelBuilding).filter(HotelBuilding.id.in_(b_ids)).all()} if b_ids else {}
    
    result = []
    for h in halls:
        hall_bookings = bookings_by_hall.get(h.id, [])
        # Determine computed status from bookings
        computed_status = "Available"
        next_bk_date = None
        if hall_bookings:
            # Earliest upcoming booking
            earliest = hall_bookings[0]
            next_bk_date = earliest.event_date
            if earliest.status == "Confirmed":
                computed_status = "Booked"
            elif earliest.status in ("Enquiry", "Quoted"):
                computed_status = "Quoted"
        result.append(_serialize_hall(h, b_map.get(h.building_id), computed_status, next_bk_date))
    
    return result


@router.get("/banquets/halls/available")
def list_available_banquet_halls(
    property_id: UUID,
    event_date: date = Query(...),
    event_end_date: Optional[date] = Query(None),
    building_id: Optional[UUID] = None,
    event_type: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _sync_post_event_hall_statuses(db, property_id)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    end_dt = event_end_date or event_date
    if end_dt < event_date:
        raise HTTPException(status_code=400, detail="event_end_date must be on or after event_date")
    today = date.today()
    eff_end = func.coalesce(HotelEventBooking.event_end_date, HotelEventBooking.event_date)
    booked_hall_ids = {
        row[0]
        for row in db.query(HotelEventBooking.hall_id).filter(
            HotelEventBooking.property_id == property_id,
            HotelEventBooking.event_date <= end_dt,
            eff_end >= event_date,
            HotelEventBooking.status.in_(["Confirmed", "Quoted"]),
        ).all()
    }
    q = db.query(HotelBanquetHall).filter(
        HotelBanquetHall.property_id == property_id,
        HotelBanquetHall.is_active == True,
        ~HotelBanquetHall.status.in_(["Maintenance", "Inactive"]),
    )
    if event_date <= today:
        q = q.filter(~HotelBanquetHall.status.in_(HOUSEKEEPING_HOLD_STATUSES))
    if eff_b_id is not None:
        q = q.filter(HotelBanquetHall.building_id == eff_b_id)
    if booked_hall_ids:
        q = q.filter(~HotelBanquetHall.id.in_(booked_hall_ids))

    halls = q.order_by(HotelBanquetHall.name.asc()).all()
    hall_ids = [h.id for h in halls]

    next_bookings = db.query(HotelEventBooking).filter(
        HotelEventBooking.hall_id.in_(hall_ids),
        HotelEventBooking.event_date > end_dt,
        HotelEventBooking.status.in_(["Enquiry", "Quoted", "Confirmed"]),
    ).order_by(HotelEventBooking.hall_id.asc(), HotelEventBooking.event_date.asc()).all() if hall_ids else []
    
    from collections import defaultdict
    next_booking_by_hall = defaultdict(list)
    for b in next_bookings:
        next_booking_by_hall[b.hall_id].append(b)
    
    b_ids = {h.building_id for h in halls if h.building_id}
    b_map = {b.id: b.name for b in db.query(HotelBuilding).filter(HotelBuilding.id.in_(b_ids)).all()} if b_ids else {}

    out = []
    for h in halls:
        # For available halls on the requested date, status is "Available"
        # But we still show next_booking_date if there are future bookings
        next_bks = next_booking_by_hall.get(h.id, [])
        next_bk_date = next_bks[0].event_date if next_bks else None
        
        item = _serialize_hall(h, b_map.get(h.building_id), "Available", next_bk_date)
        pricing_map = h.pricing_by_event_type or {}
        if event_type and event_type in pricing_map and isinstance(pricing_map[event_type], dict):
            item["suggested_pricing"] = pricing_map[event_type]
        else:
            item["suggested_pricing"] = {"hall_rent": float(h.base_rent or 0)}
        out.append(item)
    return out


@router.post("/banquets/halls", status_code=status.HTTP_201_CREATED)
def create_banquet_hall(payload: BanquetHallCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    hall = HotelBanquetHall(**payload.model_dump())
    db.add(hall)
    db.commit()
    db.refresh(hall)
    b_name = None
    if hall.building_id:
        b = db.query(HotelBuilding).filter(HotelBuilding.id == hall.building_id).first()
        b_name = b.name if b else None
    return _serialize_hall(hall, b_name)


@router.patch("/banquets/halls/{hall_id}")
def update_banquet_hall(
    hall_id: UUID,
    payload: BanquetHallUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == hall_id).first()
    if not hall:
        raise HTTPException(status_code=404, detail="Banquet hall not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(hall, k, v)
    db.commit()
    db.refresh(hall)
    b_name = None
    if hall.building_id:
        b = db.query(HotelBuilding).filter(HotelBuilding.id == hall.building_id).first()
        b_name = b.name if b else None
    return _serialize_hall(hall, b_name)


@router.patch("/banquets/halls/{hall_id}/status")
def update_banquet_hall_status(
    hall_id: UUID,
    payload: BanquetHallStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Manually set a hall's status override.
    Valid values: "Available", "Maintenance", "Inactive"
    - "Available": Hall is available for booking (clears maintenance/inactive)
    - "Maintenance": Hall is under maintenance, not bookable
    - "Inactive": Hall is deactivated (same effect as is_active=False but preserved for audit)
    
    This overrides the computed status from bookings.
    """
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == hall_id).first()
    if not hall:
        raise HTTPException(status_code=404, detail="Banquet hall not found")
    
    hall.status = payload.status
    if payload.status == "Inactive":
        hall.is_active = False
    elif payload.status in ("Clean", "Available"):
        hall.is_active = True
    
    db.commit()
    db.refresh(hall)
    b_name = None
    if hall.building_id:
        b = db.query(HotelBuilding).filter(HotelBuilding.id == hall.building_id).first()
        b_name = b.name if b else None
    # Recompute status from bookings for the response
    today = date.today()
    next_booking = db.query(HotelEventBooking).filter(
        HotelEventBooking.hall_id == hall_id,
        HotelEventBooking.event_date >= today,
        HotelEventBooking.status.in_(["Enquiry", "Quoted", "Confirmed"]),
    ).order_by(HotelEventBooking.event_date.asc()).first()
    
    computed_status = "Available"
    next_bk_date = None
    if next_booking:
        next_bk_date = next_booking.event_date
        if next_booking.status == "Confirmed":
            computed_status = "Booked"
        elif next_booking.status in ("Enquiry", "Quoted"):
            computed_status = "Quoted"
    
    return _serialize_hall(hall, b_name, computed_status, next_bk_date)


@router.delete("/banquets/halls/{hall_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_banquet_hall(hall_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == hall_id).first()
    if not hall:
        raise HTTPException(status_code=404, detail="Banquet hall not found")
    active_bookings = db.query(HotelEventBooking).filter(
        HotelEventBooking.hall_id == hall_id,
        HotelEventBooking.status.in_(["Confirmed", "Enquiry", "Quoted"]),
    ).count()
    if active_bookings > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete hall with {active_bookings} active/upcoming booking(s)")
    db.delete(hall)
    db.commit()
    return None


@router.post("/banquets/halls/{hall_id}/photos")
async def upload_banquet_hall_photos(
    hall_id: UUID,
    photos: list[UploadFile] = File(..., description="Hall photos (.jpg, .jpeg, .png, .webp)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == hall_id).first()
    if not hall:
        raise HTTPException(status_code=404, detail="Banquet hall not found")

    upload_dir = os.path.join("uploads", "banquets", str(hall_id))
    os.makedirs(upload_dir, exist_ok=True)
    allowed_extensions = {".jpg", ".jpeg", ".png", ".webp"}
    current_photos = list(hall.photos or [])

    for file in photos:
        if not file or not file.filename:
            continue
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in allowed_extensions:
            raise HTTPException(status_code=400, detail="Invalid file type. Allowed: .jpg, .jpeg, .png, .webp")
        filename = f"hall_{uuid.uuid4().hex[:8]}{ext}"
        file_path = os.path.join(upload_dir, filename)
        content = await file.read()
        with open(file_path, "wb") as f:
            f.write(content)
        current_photos.append(f"/uploads/banquets/{hall_id}/{filename}")

    hall.photos = current_photos
    db.commit()
    db.refresh(hall)
    b_name = db.query(HotelBuilding.name).filter(HotelBuilding.id == hall.building_id).scalar() if hall.building_id else None
    return _serialize_hall(hall, b_name)


@router.delete("/banquets/halls/{hall_id}/photos")
def delete_banquet_hall_photo(
    hall_id: UUID,
    photo_url: str = Query(..., description="Exact photo URL to remove"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == hall_id).first()
    if not hall:
        raise HTTPException(status_code=404, detail="Banquet hall not found")

    current_photos = list(hall.photos or [])
    if photo_url not in current_photos:
        raise HTTPException(status_code=404, detail="Photo not found on this hall")

    current_photos.remove(photo_url)
    hall.photos = current_photos
    local_path = photo_url.lstrip("/")
    if local_path.startswith("uploads/banquets/") and os.path.exists(local_path):
        os.remove(local_path)

    db.commit()
    db.refresh(hall)
    b_name = db.query(HotelBuilding.name).filter(HotelBuilding.id == hall.building_id).scalar() if hall.building_id else None
    return _serialize_hall(hall, b_name)


# --- Banquet Packages & Rentals CRUD ---
@router.get("/banquets/packages")
def list_banquet_packages(
    property_id: UUID,
    category: Optional[str] = None,
    event_type: Optional[str] = None,
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(HotelBanquetPackage).filter(HotelBanquetPackage.property_id == property_id)
    if category:
        q = q.filter(func.lower(HotelBanquetPackage.category) == category.strip().lower())
    if event_type:
        q = q.filter(or_(HotelBanquetPackage.event_type == event_type, HotelBanquetPackage.event_type.is_(None)))
    if is_active is not None:
        q = q.filter(HotelBanquetPackage.is_active == is_active)
    return q.order_by(HotelBanquetPackage.category.asc(), HotelBanquetPackage.name.asc()).all()


@router.post("/banquets/packages", status_code=status.HTTP_201_CREATED)
def create_banquet_package(payload: BanquetPackageCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    pkg = HotelBanquetPackage(**payload.model_dump())
    db.add(pkg)
    db.commit()
    db.refresh(pkg)
    return pkg


@router.patch("/banquets/packages/{package_id}")
def update_banquet_package(
    package_id: UUID,
    payload: BanquetPackageUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    pkg = db.query(HotelBanquetPackage).filter(HotelBanquetPackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Banquet package not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(pkg, k, v)
    db.commit()
    db.refresh(pkg)
    return pkg


@router.delete("/banquets/packages/{package_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_banquet_package(package_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    pkg = db.query(HotelBanquetPackage).filter(HotelBanquetPackage.id == package_id).first()
    if not pkg:
        raise HTTPException(status_code=404, detail="Banquet package not found")
    db.delete(pkg)
    db.commit()
    return None


# --- Event Bookings KPIs, CRUD & Settlement ---
@router.get("/banquets/stats")
def get_banquet_stats(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    halls_q = db.query(HotelBanquetHall).filter(HotelBanquetHall.property_id == property_id, HotelBanquetHall.is_active == True)
    bookings_q = db.query(HotelEventBooking).filter(HotelEventBooking.property_id == property_id)
    if building_id is not None:
        halls_q = halls_q.filter(HotelBanquetHall.building_id == building_id)
        bookings_q = bookings_q.filter(HotelEventBooking.building_id == building_id)

    eff_end = func.coalesce(HotelEventBooking.event_end_date, HotelEventBooking.event_date)
    total_halls = halls_q.count()
    upcoming_events = bookings_q.filter(
        eff_end >= date.today(),
        HotelEventBooking.status.notin_(["Cancelled", "Completed"]),
    ).count()
    advance_collected = bookings_q.filter(HotelEventBooking.status != "Cancelled").with_entities(
        func.coalesce(func.sum(HotelEventBooking.advance_paid), 0)
    ).scalar() or 0
    pending_settlement = bookings_q.filter(HotelEventBooking.status.notin_(["Cancelled"])).with_entities(
        func.coalesce(func.sum(HotelEventBooking.balance_due), 0)
    ).scalar() or 0

    return {
        "total_halls": int(total_halls),
        "upcoming_events": int(upcoming_events),
        "advance_collected": float(advance_collected),
        "pending_settlement": float(max(Decimal(str(pending_settlement)), Decimal("0.00"))),
    }


@router.get("/banquets/bookings")
def list_event_bookings(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    hall_id: Optional[UUID] = None,
    event_type: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    q: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _sync_post_event_hall_statuses(db, property_id)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    query = db.query(HotelEventBooking).filter(HotelEventBooking.property_id == property_id)
    if eff_b_id is not None:
        query = query.filter(HotelEventBooking.building_id == eff_b_id)
    if hall_id is not None:
        query = query.filter(HotelEventBooking.hall_id == hall_id)
    if event_type and event_type.strip().lower() != "all":
        query = query.filter(func.lower(HotelEventBooking.event_type) == event_type.strip().lower())
    if status_filter:
        query = query.filter(HotelEventBooking.status == status_filter)
    eff_end = func.coalesce(HotelEventBooking.event_end_date, HotelEventBooking.event_date)
    if start_date:
        query = query.filter(eff_end >= start_date)
    if end_date:
        query = query.filter(HotelEventBooking.event_date <= end_date)
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                HotelEventBooking.booking_code.ilike(term),
                HotelEventBooking.event_title.ilike(term),
                HotelEventBooking.client_name.ilike(term),
                HotelEventBooking.client_phone.ilike(term),
            )
        )

    total = query.count()
    rows = query.order_by(HotelEventBooking.event_date.desc(), HotelEventBooking.created_at.desc()).offset(offset).limit(limit).all()

    hall_ids = {r.hall_id for r in rows}
    halls_map = {h.id: h for h in db.query(HotelBanquetHall).filter(HotelBanquetHall.id.in_(hall_ids)).all()} if hall_ids else {}
    b_ids = {r.building_id for r in rows if r.building_id} | {h.building_id for h in halls_map.values() if h.building_id}
    b_map = {b.id: b.name for b in db.query(HotelBuilding).filter(HotelBuilding.id.in_(b_ids)).all()} if b_ids else {}

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "bookings": [
            _serialize_event_booking(
                r,
                hall=halls_map.get(r.hall_id),
                building_name=b_map.get(r.building_id or (halls_map[r.hall_id].building_id if r.hall_id in halls_map else None)),
            )
            for r in rows
        ],
    }


@router.get("/banquets/bookings/{booking_id}")
def get_event_booking(booking_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == booking.hall_id).first()
    b_id = booking.building_id or (hall.building_id if hall else None)
    b_name = db.query(HotelBuilding.name).filter(HotelBuilding.id == b_id).scalar() if b_id else None
    payments = db.query(HotelEventPayment).filter(HotelEventPayment.booking_id == booking.id).order_by(HotelEventPayment.paid_at.asc()).all()
    return _serialize_event_booking(booking, hall=hall, building_name=b_name, payments=payments)


@router.post("/banquets/bookings", status_code=status.HTTP_201_CREATED)
def create_event_booking(payload: EventBookingCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _sync_post_event_hall_statuses(db, payload.property_id)
    hall = db.query(HotelBanquetHall).filter(
        HotelBanquetHall.id == payload.hall_id,
        HotelBanquetHall.property_id == payload.property_id,
    ).first()
    if not hall:
        raise HTTPException(status_code=404, detail="Banquet hall not found for this property")

    if hall.status in ("Maintenance", "Inactive") or not hall.is_active:
        raise HTTPException(status_code=400, detail=f"Hall is currently {hall.status or 'Inactive'} and unavailable for booking")

    end_dt = payload.event_end_date or payload.event_date
    days_count = _calc_days_count(payload.event_date, end_dt)
    today = date.today()

    if payload.event_date <= today and hall.status in HOUSEKEEPING_HOLD_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Hall is currently {hall.status} and must be cleaned before same-day booking",
        )

    if payload.status in ("Confirmed", "Quoted"):
        if _has_hall_overlap(db, payload.hall_id, payload.event_date, end_dt):
            raise HTTPException(status_code=400, detail=f"Hall '{hall.name}' is already booked between {payload.event_date} and {end_dt}")

    hall_rent = payload.hall_rent
    if hall_rent is None:
        pricing_map = hall.pricing_by_event_type or {}
        type_cfg = pricing_map.get(payload.event_type) if isinstance(pricing_map, dict) else None
        if isinstance(type_cfg, dict) and type_cfg.get("hall_rent") is not None:
            per_day_rent = Decimal(str(type_cfg["hall_rent"]))
        else:
            per_day_rent = Decimal(str(hall.base_rent or 0))
        hall_rent = per_day_rent * days_count

    additional_services = payload.additional_services
    if additional_services == Decimal("0.00") and payload.packages:
        pkg_total = Decimal("0.00")
        for pkg in payload.packages:
            if not isinstance(pkg, dict):
                continue
            unit = str(pkg.get("unit") or "flat").lower()
            price = Decimal(str(pkg.get("price") or 0))
            qty = Decimal(str(pkg.get("quantity") or 1))
            if unit == "per_day":
                pkg_total += price * qty * days_count
            elif unit == "flat":
                pkg_total += price * qty
        additional_services = pkg_total

    data = payload.model_dump(exclude={"payment_mode", "hall_rent", "additional_services", "event_end_date"})
    if not data.get("building_id") and hall.building_id:
        data["building_id"] = hall.building_id

    booking = HotelEventBooking(
        **data,
        event_end_date=end_dt,
        days_count=days_count,
        booking_code=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        hall_rent=hall_rent,
        additional_services=additional_services,
    )
    _recalc_event_totals(booking)
    db.add(booking)
    db.flush()

    if payload.advance_paid > 0:
        db.add(HotelEventPayment(
            booking_id=booking.id,
            amount=payload.advance_paid,
            mode=payload.payment_mode,
            cashier_id=current_user.id,
        ))

    db.commit()
    db.refresh(booking)
    b_name = db.query(HotelBuilding.name).filter(HotelBuilding.id == booking.building_id).scalar() if booking.building_id else None
    payments = db.query(HotelEventPayment).filter(HotelEventPayment.booking_id == booking.id).order_by(HotelEventPayment.paid_at.asc()).all()
    bundle = _build_banquet_receipt_bundle(db, booking, hall=hall, payments=payments)
    return _serialize_event_booking(booking, hall=hall, building_name=b_name, payments=payments, receipt_bundle=bundle)


@router.patch("/banquets/bookings/{booking_id}")
def update_event_booking(
    booking_id: UUID,
    payload: EventBookingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")

    updates = payload.model_dump(exclude_unset=True)
    new_hall_id = updates.get("hall_id", booking.hall_id)
    new_start = updates.get("event_date", booking.event_date)
    new_end = updates.get("event_end_date", booking.event_end_date or new_start)
    if new_end < new_start:
        raise HTTPException(status_code=400, detail="event_end_date must be on or after event_date")
    new_status = updates.get("status", booking.status)
    if new_status in ("Confirmed", "Quoted"):
        if _has_hall_overlap(db, new_hall_id, new_start, new_end, exclude_booking_id=booking.id):
            raise HTTPException(status_code=400, detail=f"Selected hall is already booked between {new_start} and {new_end}")

    prev_status = booking.status
    for k, v in updates.items():
        setattr(booking, k, v)
    booking.event_end_date = new_end
    booking.days_count = _calc_days_count(new_start, new_end)
    _recalc_event_totals(booking)
    if booking.status == "Completed" and prev_status != "Completed":
        h = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == booking.hall_id).first()
        if h and h.status not in ("Maintenance", "Inactive"):
            h.status = "Dirty"
    db.commit()
    db.refresh(booking)
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == booking.hall_id).first()
    b_name = db.query(HotelBuilding.name).filter(HotelBuilding.id == booking.building_id).scalar() if booking.building_id else None
    payments = db.query(HotelEventPayment).filter(HotelEventPayment.booking_id == booking.id).order_by(HotelEventPayment.paid_at.asc()).all()
    bundle = _build_banquet_receipt_bundle(db, booking, hall=hall, payments=payments)
    return _serialize_event_booking(booking, hall=hall, building_name=b_name, payments=payments, receipt_bundle=bundle)


@router.get("/banquets/bookings/{booking_id}/receipt")
def get_event_booking_receipt(booking_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")
    return _build_banquet_receipt_bundle(db, booking)


@router.post("/banquets/bookings/{booking_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_event_booking_documents(
    booking_id: UUID,
    documents: list[UploadFile] = File(..., description="Client documents (.pdf, .jpg, .jpeg, .png, .webp)"),
    documents_meta: Optional[str] = Form(None, description="JSON array of {id_type, id_number?, custom_details?}"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json

    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")

    meta_list = []
    if documents_meta:
        try:
            meta_list = json.loads(documents_meta)
            if not isinstance(meta_list, list):
                raise ValueError("documents_meta must be a JSON array")
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid documents_meta: {exc}")

    upload_dir = os.path.join("uploads", "banquets", "documents", str(booking_id))
    os.makedirs(upload_dir, exist_ok=True)
    allowed_extensions = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
    docs = list(booking.client_documents or [])

    for i, file in enumerate(documents):
        if not file or not file.filename:
            continue
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in allowed_extensions:
            raise HTTPException(status_code=400, detail="Invalid file type. Allowed: .pdf, .jpg, .jpeg, .png, .webp")
        filename = f"doc_{uuid.uuid4().hex[:8]}{ext}"
        file_path = os.path.join(upload_dir, filename)
        content = await file.read()
        with open(file_path, "wb") as f:
            f.write(content)

        meta = meta_list[i] if i < len(meta_list) and isinstance(meta_list[i], dict) else {}
        docs.append({
            "id_type": meta.get("id_type") or "Other",
            "id_number": meta.get("id_number") or "",
            "custom_details": meta.get("custom_details"),
            "document_url": f"/uploads/banquets/documents/{booking_id}/{filename}",
            "verified_by": str(current_user.id),
            "verified_at": datetime.utcnow().isoformat(),
        })

    booking.client_documents = docs
    db.commit()
    db.refresh(booking)
    return {"booking_id": str(booking.id), "client_documents": booking.client_documents}


@router.delete("/banquets/bookings/{booking_id}/documents/{doc_index}")
def delete_event_booking_document(
    booking_id: UUID,
    doc_index: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")

    docs = list(booking.client_documents or [])
    if doc_index < 0 or doc_index >= len(docs):
        raise HTTPException(status_code=404, detail="Document index out of range")

    removed = docs.pop(doc_index)
    local_path = (removed.get("document_url") or "").lstrip("/")
    if local_path.startswith("uploads/banquets/documents/") and os.path.exists(local_path):
        os.remove(local_path)

    booking.client_documents = docs
    db.commit()
    return {"booking_id": str(booking.id), "client_documents": booking.client_documents}


@router.post("/banquets/bookings/{booking_id}/collect-payment")
def collect_event_payment(
    booking_id: UUID,
    payload: EventPaymentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")
    if booking.status == "Cancelled":
        raise HTTPException(status_code=400, detail="Cannot collect payment for a cancelled event")

    db.add(HotelEventPayment(
        booking_id=booking.id,
        amount=payload.amount,
        mode=payload.mode,
        reference_no=payload.reference_no,
        cashier_id=current_user.id,
    ))
    booking.advance_paid = Decimal(str(booking.advance_paid or 0)) + payload.amount
    _recalc_event_totals(booking)
    if payload.settle_and_complete and Decimal(str(booking.balance_due or 0)) <= 0:
        booking.status = "Completed"
        h = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == booking.hall_id).first()
        if h and h.status not in ("Maintenance", "Inactive"):
            h.status = "Dirty"

    db.commit()
    db.refresh(booking)
    hall = db.query(HotelBanquetHall).filter(HotelBanquetHall.id == booking.hall_id).first()
    b_name = db.query(HotelBuilding.name).filter(HotelBuilding.id == booking.building_id).scalar() if booking.building_id else None
    payments = db.query(HotelEventPayment).filter(HotelEventPayment.booking_id == booking.id).order_by(HotelEventPayment.paid_at.asc()).all()
    bundle = _build_banquet_receipt_bundle(db, booking, hall=hall, payments=payments)
    return _serialize_event_booking(booking, hall=hall, building_name=b_name, payments=payments, receipt_bundle=bundle)


@router.get("/banquets/bookings/{booking_id}/receipt")
def get_event_booking_receipt(booking_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")
    return _build_banquet_receipt_bundle(db, booking)


@router.post("/banquets/bookings/{booking_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_event_booking_documents(
    booking_id: UUID,
    documents: list[UploadFile] = File(..., description="Client documents (.pdf, .jpg, .jpeg, .png, .webp)"),
    documents_meta: Optional[str] = Form(None, description="JSON array of {id_type, id_number?, custom_details?}"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json

    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")

    meta_list = []
    if documents_meta:
        try:
            meta_list = json.loads(documents_meta)
            if not isinstance(meta_list, list):
                raise ValueError("documents_meta must be a JSON array")
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid documents_meta: {exc}")

    upload_dir = os.path.join("uploads", "banquets", "documents", str(booking_id))
    os.makedirs(upload_dir, exist_ok=True)
    allowed_extensions = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
    docs = list(booking.client_documents or [])

    for i, file in enumerate(documents):
        if not file or not file.filename:
            continue
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in allowed_extensions:
            raise HTTPException(status_code=400, detail="Invalid file type. Allowed: .pdf, .jpg, .jpeg, .png, .webp")
        filename = f"doc_{uuid.uuid4().hex[:8]}{ext}"
        file_path = os.path.join(upload_dir, filename)
        content = await file.read()
        with open(file_path, "wb") as f:
            f.write(content)

        meta = meta_list[i] if i < len(meta_list) and isinstance(meta_list[i], dict) else {}
        docs.append({
            "id_type": meta.get("id_type") or "Other",
            "id_number": meta.get("id_number") or "",
            "custom_details": meta.get("custom_details"),
            "document_url": f"/uploads/banquets/documents/{booking_id}/{filename}",
            "verified_by": str(current_user.id),
            "verified_at": datetime.utcnow().isoformat(),
        })

    booking.client_documents = docs
    db.commit()
    db.refresh(booking)
    return {"booking_id": str(booking.id), "client_documents": booking.client_documents}


@router.delete("/banquets/bookings/{booking_id}/documents/{doc_index}")
def delete_event_booking_document(
    booking_id: UUID,
    doc_index: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")

    docs = list(booking.client_documents or [])
    if doc_index < 0 or doc_index >= len(docs):
        raise HTTPException(status_code=404, detail="Document index out of range")

    removed = docs.pop(doc_index)
    local_path = (removed.get("document_url") or "").lstrip("/")
    if local_path.startswith("uploads/banquets/documents/") and os.path.exists(local_path):
        os.remove(local_path)

    booking.client_documents = docs
    db.commit()
    return {"booking_id": str(booking.id), "client_documents": booking.client_documents}


@router.patch("/banquets/bookings/{booking_id}/cancel")
def cancel_event_booking(booking_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")
    if booking.status == "Completed":
        raise HTTPException(status_code=400, detail="Cannot cancel a completed event")
    booking.status = "Cancelled"
    db.commit()
    return {"status": "Cancelled", "id": str(booking.id)}


@router.delete("/banquets/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event_booking(booking_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    booking = db.query(HotelEventBooking).filter(HotelEventBooking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Event booking not found")
    if booking.status == "Completed":
        raise HTTPException(status_code=400, detail="Cannot delete a completed event")
    db.delete(booking)
    db.commit()
    return None


# --- 3. Reports & Analytics (Module 17) ---
@router.get("/reports/summary")
def get_hotel_reports_summary(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    total_rooms = db.query(func.count(HotelRoom.id)).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True).scalar() or 0
    occupied_rooms = db.query(func.count(HotelRoom.id)).filter(HotelRoom.property_id == property_id, HotelRoom.status == "Occupied").scalar() or 0

    room_revenue = (
        db.query(func.coalesce(func.sum(HotelFolioItem.amount), 0))
        .filter(HotelFolioItem.source_module == "Room")
        .scalar()
        or Decimal("0.00")
    )
    restaurant_revenue = (
        db.query(func.coalesce(func.sum(HotelFolioItem.amount), 0))
        .filter(HotelFolioItem.source_module == "RestaurantPOS")
        .scalar()
        or Decimal("0.00")
    )
    banquet_revenue = (
        db.query(func.coalesce(func.sum(HotelEventBooking.total_quotation), 0))
        .filter(HotelEventBooking.property_id == property_id, HotelEventBooking.status != "Cancelled")
        .scalar()
        or Decimal("0.00")
    )

    adr = round(float(room_revenue) / occupied_rooms, 2) if occupied_rooms > 0 else 0.0
    revpar = round(float(room_revenue) / total_rooms, 2) if total_rooms > 0 else 0.0

    return {
        "total_rooms": total_rooms,
        "occupied_rooms": occupied_rooms,
        "room_revenue": room_revenue,
        "restaurant_revenue": restaurant_revenue,
        "banquet_revenue": banquet_revenue,
        "adr": adr,
        "revpar": revpar,
    }


# --- 5. Extended Double-Entry Accounting & Finance (Module 12) ---
@router.get("/accounting/pnl")
def get_profit_and_loss(
    property_id: UUID,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = (
        db.query(
            HotelChartOfAccounts.code,
            HotelChartOfAccounts.name,
            HotelChartOfAccounts.account_type,
            func.coalesce(func.sum(HotelJournalLine.debit), 0).label("debit"),
            func.coalesce(func.sum(HotelJournalLine.credit), 0).label("credit"),
        )
        .join(HotelJournalLine, HotelJournalLine.account_id == HotelChartOfAccounts.id)
        .join(HotelJournalEntry, HotelJournalEntry.id == HotelJournalLine.journal_entry_id)
        .filter(
            HotelChartOfAccounts.property_id == property_id,
            HotelChartOfAccounts.account_type.in_(["Revenue", "Expense"]),
        )
    )
    if start_date:
        q = q.filter(HotelJournalEntry.entry_date >= start_date)
    if end_date:
        q = q.filter(HotelJournalEntry.entry_date <= end_date)

    rows = q.group_by(HotelChartOfAccounts.id).all()
    revenues = []
    expenses = []
    total_revenue = Decimal("0.00")
    total_expense = Decimal("0.00")

    for r in rows:
        if r.account_type == "Revenue":
            amt = Decimal(str(r.credit)) - Decimal(str(r.debit))
            revenues.append({"code": r.code, "name": r.name, "amount": float(amt)})
            total_revenue += amt
        else:
            amt = Decimal(str(r.debit)) - Decimal(str(r.credit))
            expenses.append({"code": r.code, "name": r.name, "amount": float(amt)})
            total_expense += amt

    return {
        "revenues": revenues,
        "expenses": expenses,
        "total_revenue": float(total_revenue),
        "total_expense": float(total_expense),
        "net_profit": float(total_revenue - total_expense),
    }


@router.get("/accounting/balance-sheet")
def get_balance_sheet(
    property_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(
            HotelChartOfAccounts.code,
            HotelChartOfAccounts.name,
            HotelChartOfAccounts.account_type,
            func.coalesce(func.sum(HotelJournalLine.debit), 0).label("debit"),
            func.coalesce(func.sum(HotelJournalLine.credit), 0).label("credit"),
        )
        .outerjoin(HotelJournalLine, HotelJournalLine.account_id == HotelChartOfAccounts.id)
        .filter(
            HotelChartOfAccounts.property_id == property_id,
            HotelChartOfAccounts.account_type.in_(["Asset", "Liability", "Equity"]),
        )
        .group_by(HotelChartOfAccounts.id)
        .all()
    )
    assets, liabilities, equity = [], [], []
    for r in rows:
        if r.account_type == "Asset":
            assets.append({"code": r.code, "name": r.name, "balance": float(Decimal(str(r.debit)) - Decimal(str(r.credit)))})
        elif r.account_type == "Liability":
            liabilities.append({"code": r.code, "name": r.name, "balance": float(Decimal(str(r.credit)) - Decimal(str(r.debit)))})
        else:
            equity.append({"code": r.code, "name": r.name, "balance": float(Decimal(str(r.credit)) - Decimal(str(r.debit)))})
    return {"assets": assets, "liabilities": liabilities, "equity": equity}


@router.get("/accounting/general-ledger")
def get_general_ledger(
    property_id: UUID,
    account_id: Optional[UUID] = None,
    cost_centre: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = (
        db.query(
            HotelJournalEntry.entry_date,
            HotelJournalEntry.reference_type,
            HotelJournalEntry.reference_id,
            HotelJournalEntry.narration,
            HotelChartOfAccounts.code.label("account_code"),
            HotelChartOfAccounts.name.label("account_name"),
            HotelJournalLine.cost_centre,
            HotelJournalLine.debit,
            HotelJournalLine.credit,
        )
        .join(HotelJournalLine, HotelJournalLine.journal_entry_id == HotelJournalEntry.id)
        .join(HotelChartOfAccounts, HotelChartOfAccounts.id == HotelJournalLine.account_id)
        .filter(HotelJournalEntry.property_id == property_id)
    )
    if account_id:
        q = q.filter(HotelJournalLine.account_id == account_id)
    if cost_centre:
        q = q.filter(HotelJournalLine.cost_centre == cost_centre)

    rows = q.order_by(HotelJournalEntry.entry_date.desc(), HotelJournalEntry.created_at.desc()).limit(200).all()
    return [dict(r._mapping) for r in rows]


@router.get("/accounting/guest-ledger")
def get_guest_ledger(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from models.hotel_reservation import HotelFolio
    folios = (
        db.query(HotelFolio)
        .filter(HotelFolio.property_id == property_id, HotelFolio.balance_due > 0)
        .order_by(HotelFolio.created_at.desc())
        .all()
    )
    return folios


@router.get("/accounting/supplier-ledger")
def get_supplier_ledger(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(HotelVendor).filter(HotelVendor.property_id == property_id).all()


@router.get("/accounting/tax-report")
def get_tax_report(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from models.hotel_reservation import HotelFolio
    rows = (
        db.query(
            HotelFolioItem.source_module,
            func.coalesce(func.sum(HotelFolioItem.amount), 0).label("taxable_amount"),
            func.coalesce(func.sum(HotelFolioItem.cgst), 0).label("cgst"),
            func.coalesce(func.sum(HotelFolioItem.sgst), 0).label("sgst"),
            func.coalesce(func.sum(HotelFolioItem.tax_amount), 0).label("total_tax"),
        )
        .join(HotelFolio, HotelFolio.id == HotelFolioItem.folio_id)
        .filter(HotelFolio.property_id == property_id)
        .group_by(HotelFolioItem.source_module)
        .all()
    )
    return [dict(r._mapping) for r in rows]


@router.post("/accounting/day-close")
def run_day_close(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from models.hotel_reservation import HotelFolio, HotelPayment
    today = date.today()
    collections = (
        db.query(HotelPayment.mode, func.coalesce(func.sum(HotelPayment.amount), 0).label("total"))
        .join(HotelFolio, HotelFolio.id == HotelPayment.folio_id)
        .filter(HotelFolio.property_id == property_id, func.date(HotelPayment.paid_at) == today)
        .group_by(HotelPayment.mode)
        .all()
    )
    return {
        "date": str(today),
        "property_id": str(property_id),
        "collections_by_mode": [{"mode": m, "total": float(t)} for m, t in collections],
        "status": "Closed",
    }
