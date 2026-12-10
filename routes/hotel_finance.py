import uuid
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from dependencies import get_current_user
from models.database import get_db
from models.user import User
from models.hotel_property import HotelRoom
from models.hotel_reservation import HotelFolioItem
from models.hotel_finance import (
    HotelChartOfAccounts,
    HotelJournalEntry,
    HotelJournalLine,
    HotelBanquetHall,
    HotelEventBooking,
    HotelInventoryItem,
    HotelStockLedger,
    HotelVendor,
    HotelPurchaseOrder,
)
from schemas.hotel_finance import (
    AccountCreate,
    JournalEntryCreate,
    BanquetHallCreate,
    EventBookingCreate,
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


# --- 2. Banquets & Events (Module 09) ---
@router.post("/banquets/halls", status_code=status.HTTP_201_CREATED)
def create_banquet_hall(payload: BanquetHallCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    hall = HotelBanquetHall(**payload.model_dump())
    db.add(hall)
    db.commit()
    db.refresh(hall)
    return hall


@router.post("/banquets/bookings", status_code=status.HTTP_201_CREATED)
def create_event_booking(payload: EventBookingCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    total = payload.hall_rent + payload.catering_amount + payload.decoration_amount + payload.additional_services
    booking = HotelEventBooking(
        **payload.model_dump(),
        total_quotation=total,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)
    return booking


# --- 3. Inventory & Purchase (Modules 10, 11) ---
@router.post("/inventory/items", status_code=status.HTTP_201_CREATED)
def create_inventory_item(payload: InventoryItemCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = HotelInventoryItem(**payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.post("/inventory/movements", status_code=status.HTTP_201_CREATED)
def record_stock_movement(payload: StockMovementCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == payload.item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")

    if payload.movement_type == "StockIn":
        item.current_stock += payload.quantity
    elif payload.movement_type in ("StockOut", "Wastage"):
        item.current_stock -= payload.quantity

    ledger = HotelStockLedger(**payload.model_dump())
    db.add(ledger)
    db.commit()
    return {"item_id": item.id, "current_stock": item.current_stock}


@router.post("/purchase/vendors", status_code=status.HTTP_201_CREATED)
def create_vendor(payload: VendorCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    v = HotelVendor(**payload.model_dump())
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


@router.post("/purchase/orders", status_code=status.HTTP_201_CREATED)
def create_purchase_order(payload: PurchaseOrderCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    po = HotelPurchaseOrder(
        **payload.model_dump(),
        po_number=f"PO-{uuid.uuid4().hex[:8].upper()}",
    )
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


# --- 4. Reports & Analytics (Module 17) ---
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
