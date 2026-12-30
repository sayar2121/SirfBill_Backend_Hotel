import uuid
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from dependencies import assert_building_access, get_current_user, resolve_effective_building_id
from utils.hotel_po_pdf import send_plain_email
from utils.hotel_room_helper import effective_room_status, get_room_reservation_flags_map
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty, HotelRoom
from models.hotel_guest import HotelGuest
from models.hotel_reservation import HotelFolio, HotelFolioItem, HotelReservation, HotelReservationRoom
from models.hotel_finance import HotelInventoryItem, HotelStockLedger
from models.hotel_inventory import HotelInventoryStore, HotelInventoryConsumption
from models.hotel_staff import HotelStaffMember
from models.hotel_operations import (
    HotelHousekeepingTask,
    HotelLostAndFound,
    HotelRoomServiceOrder,
    HotelMaintenanceTicket,
    HotelHousekeepingLinen,
    HotelHousekeepingMinibar,
    HotelHousekeepingDamageReport,
    HotelHousekeepingNote,
)
from schemas.hotel_operations import (
    HousekeepingTaskCreate,
    HousekeepingStatusUpdate,
    HousekeepingConsumablesCreate,
    LostAndFoundCreate,
    LostAndFoundStatusUpdate,
    LinenCreate,
    LinenUpdate,
    MinibarCreate,
    DamageReportCreate,
    DamageReportStatusUpdate,
    DamageNoticeEmailRequest,
    RoomServiceOrderCreate,
    RoomServiceStatusUpdate,
    MaintenanceTicketCreate,
    MaintenanceTicketUpdate,
    MaintenanceStatusUpdate,
)

router = APIRouter(prefix="/api/hotel", tags=["Hotel Operations"])


class HotelWSManager:
    def __init__(self):
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, property_id: str, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.setdefault(property_id, []).append(websocket)

    def disconnect(self, property_id: str, websocket: WebSocket):
        conns = self.active_connections.get(property_id, [])
        if websocket in conns:
            conns.remove(websocket)

    async def broadcast(self, property_id: str, event: dict):
        for ws in list(self.active_connections.get(property_id, [])):
            try:
                await ws.send_json(event)
            except Exception:
                self.disconnect(property_id, ws)


ws_manager = HotelWSManager()


@router.websocket("/ws/{property_id}")
async def hotel_realtime_ws(websocket: WebSocket, property_id: str):
    await ws_manager.connect(property_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(property_id, websocket)


# --- 1. Housekeeping ---
@router.get("/housekeeping/rooms")
def list_housekeeping_rooms(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List rooms for housekeeping with status, is_reserved, and next_reservation_date."""
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelRoom).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True)
    if eff_b_id is not None:
        q = q.filter(HotelRoom.building_id == eff_b_id)
    rooms = q.order_by(HotelRoom.floor_number, HotelRoom.room_number).all()
    room_flags = get_room_reservation_flags_map(db, [r.id for r in rooms])
    return [
        {
            "id": str(r.id),
            "property_id": str(r.property_id) if r.property_id else None,
            "building_id": str(r.building_id) if r.building_id else None,
            "floor_id": str(r.floor_id) if r.floor_id else None,
            "floor_number": r.floor_number,
            "category_id": str(r.category_id),
            "room_number": r.room_number,
            "bed_config": r.bed_config,
            "status": effective_room_status(r.status, room_flags.get(r.id, {}).get("is_reserved", False)),
            "is_active": r.is_active,
            "is_reserved": room_flags.get(r.id, {}).get("is_reserved", False),
            "next_reservation_date": room_flags.get(r.id, {}).get("next_reservation_date"),
        }
        for r in rooms
    ]
@router.get("/housekeeping/tasks")
def list_housekeeping_tasks(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelHousekeepingTask).filter(HotelHousekeepingTask.property_id == property_id)
    if eff_b_id is not None:
        bldg_room_ids = db.query(HotelRoom.id).filter(HotelRoom.property_id == property_id, HotelRoom.building_id == eff_b_id)
        q = q.filter(HotelHousekeepingTask.room_id.in_(bldg_room_ids))
    if status_filter:
        q = q.filter(HotelHousekeepingTask.status == status_filter)
    return q.order_by(HotelHousekeepingTask.created_at.desc()).all()


def _sync_staff_housekeeping_status(
    db: Session,
    staff_id: Optional[UUID],
    task_status: str,
    room_number: Optional[str],
) -> None:
    if not staff_id:
        return
    staff = db.query(HotelStaffMember).filter(HotelStaffMember.id == staff_id).first()
    if not staff:
        return
    room_label = f"Room {room_number}" if room_number else "Room"
    if task_status == "Assigned":
        staff.work_status = "Assigned"
        staff.current_assignment_type = "Room"
        staff.current_assignment_label = room_label
    elif task_status in ("Cleaning", "Inspection"):
        staff.work_status = "Working"
        if not staff.current_assignment_type:
            staff.current_assignment_type = "Room"
            staff.current_assignment_label = room_label
    elif task_status in ("Clean", "Available", "Reserved"):
        staff.work_status = "Free"
        staff.current_assignment_type = None
        staff.current_assignment_label = None


def _find_active_checked_in_reservation(
    db: Session,
    property_id: UUID,
    room_id: Optional[UUID] = None,
    room_number: Optional[str] = None,
) -> tuple[Optional[HotelReservation], Optional[HotelRoom]]:
    room = None
    if room_id:
        room = db.query(HotelRoom).filter(HotelRoom.id == room_id).first()
    elif room_number:
        room = db.query(HotelRoom).filter(HotelRoom.property_id == property_id, HotelRoom.room_number == room_number).first()
    if not room:
        return None, None
    res = (
        db.query(HotelReservation)
        .join(HotelReservationRoom, HotelReservationRoom.reservation_id == HotelReservation.id)
        .filter(
            HotelReservation.property_id == property_id,
            HotelReservation.status == "CheckedIn",
            HotelReservationRoom.room_id == room.id,
        )
        .order_by(HotelReservation.actual_check_in_at.desc().nullslast(), HotelReservation.created_at.desc())
        .first()
    )
    return res, room


def _deduct_inventory_stock(
    db: Session,
    property_id: UUID,
    item_id: UUID,
    qty: Decimal,
    store_id: Optional[UUID],
    reference_type: str,
    reference_id: str,
    notes: Optional[str],
    current_user: User,
) -> HotelInventoryItem:
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")
    target_store_id = store_id or item.store_id
    if store_id and item.store_id != store_id:
        match = (
            db.query(HotelInventoryItem)
            .filter(
                HotelInventoryItem.property_id == property_id,
                HotelInventoryItem.store_id == store_id,
                HotelInventoryItem.name == item.name,
            )
            .with_for_update()
            .first()
        )
        if match:
            item = match

    curr = Decimal(str(item.current_stock or 0))
    if curr < qty:
        raise HTTPException(status_code=400, detail=f"Insufficient stock for {item.name} (available: {curr})")
    item.current_stock = curr - qty

    tenant_id = current_user.tenant_id or item.tenant_id
    db.add(HotelStockLedger(
        tenant_id=tenant_id,
        property_id=property_id,
        store_id=target_store_id,
        item_id=item.id,
        movement_type="OUT",
        quantity=qty,
        unit_cost=item.unit_cost,
        reference=reference_type,
        reference_no=reference_id,
        department="Housekeeping",
        notes=notes,
        performed_by=current_user.id,
    ))
    db.add(HotelInventoryConsumption(
        tenant_id=tenant_id,
        property_id=property_id,
        store_id=target_store_id,
        item_id=item.id,
        department="Housekeeping",
        quantity=qty,
        reference_type=reference_type,
        reference_id=reference_id,
        notes=notes,
        performed_by=current_user.id,
    ))
    return item


def _post_housekeeping_charge_to_folio(
    db: Session,
    property_id: UUID,
    reservation: Optional[HotelReservation],
    room: Optional[HotelRoom],
    note_type: str,
    description: str,
    amount: Decimal,
    reference_id: str,
    current_user: User,
) -> None:
    if not reservation:
        return
    db.add(HotelHousekeepingNote(
        property_id=property_id,
        reservation_id=reservation.id,
        room_id=room.id if room else None,
        room_number=room.room_number if room else None,
        note_type=note_type,
        note=description,
        amount=amount,
        created_by=current_user.id,
    ))
    if amount > 0:
        folio = db.query(HotelFolio).filter(HotelFolio.reservation_id == reservation.id).first()
        if folio:
            db.add(HotelFolioItem(
                folio_id=folio.id,
                source_module=f"Housekeeping{note_type}",
                reference_id=reference_id,
                description=description,
                amount=amount,
                posted_by=current_user.id,
            ))
            folio.total_charges = Decimal(str(folio.total_charges or 0)) + amount
            folio.balance_due = folio.total_charges + Decimal(str(folio.total_taxes or 0)) - Decimal(str(folio.total_payments or 0))


@router.post("/housekeeping/tasks", status_code=status.HTTP_201_CREATED)
def create_housekeeping_task(
    payload: HousekeepingTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    data = payload.model_dump()
    if not data.get("cleaning_type"):
        data["cleaning_type"] = data.get("task_type", "Checkout")
    if data.get("checklist") is None:
        data["checklist"] = {}
    if not data.get("room_number"):
        rm = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).first()
        if rm:
            data["room_number"] = rm.room_number
    task = HotelHousekeepingTask(**data)
    db.add(task)
    db.flush()
    _sync_staff_housekeeping_status(db, task.assigned_to, task.status, task.room_number)

    fd_note = payload.front_desk_note or payload.notes
    if fd_note:
        res, room = _find_active_checked_in_reservation(db, payload.property_id, room_id=payload.room_id)
        if res:
            _post_housekeeping_charge_to_folio(
                db, payload.property_id, res, room, "Checklist", fd_note, Decimal("0.00"), str(task.id), current_user
            )

    db.commit()
    db.refresh(task)
    return task


@router.patch("/housekeeping/tasks/{task_id}/status")
async def update_housekeeping_status(
    task_id: UUID,
    payload: HousekeepingStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = db.query(HotelHousekeepingTask).filter(HotelHousekeepingTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Housekeeping task not found")

    task.status = payload.status
    if payload.assigned_to is not None:
        task.assigned_to = payload.assigned_to
    if payload.checklist is not None:
        task.checklist = payload.checklist
    if payload.minibar_items is not None:
        task.minibar_items = payload.minibar_items
    if payload.damage_notes is not None:
        task.damage_notes = payload.damage_notes
    if payload.notes is not None:
        task.notes = payload.notes
    if payload.front_desk_note is not None:
        task.front_desk_note = payload.front_desk_note

    room = db.query(HotelRoom).filter(HotelRoom.id == task.room_id).first()
    if room and payload.status in ("Dirty", "Cleaning", "Clean", "Inspected", "Available"):
        room.status = payload.status

    room_number = task.room_number or (room.room_number if room else None)
    _sync_staff_housekeeping_status(db, task.assigned_to, payload.status, room_number)

    fd_note = payload.front_desk_note or payload.notes
    if fd_note:
        res, rm = _find_active_checked_in_reservation(db, task.property_id, room_id=task.room_id)
        if res:
            _post_housekeeping_charge_to_folio(
                db, task.property_id, res, rm, "Checklist", fd_note, Decimal("0.00"), str(task.id), current_user
            )

    db.commit()
    db.refresh(task)

    await ws_manager.broadcast(
        str(task.property_id),
        {"event": "room.status_updated", "room_id": str(task.room_id), "status": payload.status},
    )
    return task


@router.post("/housekeeping/consumables", status_code=status.HTTP_201_CREATED)
def record_housekeeping_consumables(
    payload: HousekeepingConsumablesCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res, room = _find_active_checked_in_reservation(db, payload.property_id, room_id=payload.room_id, room_number=payload.room_number)
    ref_id = f"HK-REFILL-{uuid.uuid4().hex[:6].upper()}"
    results = []
    total_charged = Decimal("0.00")

    for entry in payload.items:
        item = _deduct_inventory_stock(
            db,
            payload.property_id,
            entry.item_id,
            entry.quantity,
            payload.store_id,
            "HousekeepingRefill",
            ref_id,
            payload.notes or f"Room {payload.room_number or (room.room_number if room else '')} refill",
            current_user,
        )
        line_charge = Decimal("0.00")
        if entry.charge_to_guest and entry.unit_price > 0:
            line_charge = round(entry.quantity * entry.unit_price, 2)
            total_charged += line_charge
            if res:
                _post_housekeeping_charge_to_folio(
                    db,
                    payload.property_id,
                    res,
                    room,
                    "Consumable",
                    f"Room Consumable: {item.name} x{entry.quantity}",
                    line_charge,
                    f"{ref_id}-{item.id}",
                    current_user,
                )
        results.append({
            "item_id": str(item.id),
            "item_name": item.name,
            "quantity": float(entry.quantity),
            "remaining_stock": float(item.current_stock),
            "charged_amount": float(line_charge),
        })

    db.commit()
    return {
        "reference_id": ref_id,
        "room_id": str(payload.room_id),
        "reservation_id": str(res.id) if res else None,
        "total_charged": float(total_charged),
        "items": results,
    }


@router.post("/housekeeping/tasks/{task_id}/refill", status_code=status.HTTP_201_CREATED)
def record_task_refill(
    task_id: UUID,
    payload: HousekeepingConsumablesCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return record_housekeeping_consumables(payload, db, current_user)


@router.get("/housekeeping/linen")
def list_housekeeping_linen(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(HotelHousekeepingLinen).filter(HotelHousekeepingLinen.property_id == property_id).order_by(HotelHousekeepingLinen.item_name.asc()).all()


@router.post("/housekeeping/linen", status_code=status.HTTP_201_CREATED)
def create_or_update_housekeeping_linen(payload: LinenCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    data = payload.model_dump(exclude={"inventory_item_id", "deduct_qty", "store_id"})
    item = HotelHousekeepingLinen(**data)
    db.add(item)
    db.flush()
    if payload.inventory_item_id and payload.deduct_qty and payload.deduct_qty > 0:
        _deduct_inventory_stock(
            db,
            payload.property_id,
            payload.inventory_item_id,
            Decimal(str(payload.deduct_qty)),
            payload.store_id,
            "HousekeepingLinen",
            str(item.id),
            payload.notes or f"Linen issue/damage: {payload.item_name}",
            current_user,
        )
    db.commit()
    db.refresh(item)
    return item


@router.patch("/housekeeping/linen/{linen_id}")
def update_housekeeping_linen(
    linen_id: UUID,
    payload: LinenUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    linen = db.query(HotelHousekeepingLinen).filter(HotelHousekeepingLinen.id == linen_id).first()
    if not linen:
        raise HTTPException(status_code=404, detail="Linen record not found")
    for k, v in payload.model_dump(exclude_unset=True, exclude={"inventory_item_id", "deduct_qty", "store_id"}).items():
        setattr(linen, k, v)
    if payload.inventory_item_id and payload.deduct_qty and payload.deduct_qty > 0:
        _deduct_inventory_stock(
            db,
            linen.property_id,
            payload.inventory_item_id,
            Decimal(str(payload.deduct_qty)),
            payload.store_id,
            "HousekeepingLinen",
            str(linen.id),
            payload.notes or f"Linen update: {linen.item_name}",
            current_user,
        )
    db.commit()
    db.refresh(linen)
    return linen


@router.get("/housekeeping/minibar")
def list_housekeeping_minibar(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(HotelHousekeepingMinibar).filter(HotelHousekeepingMinibar.property_id == property_id).order_by(HotelHousekeepingMinibar.created_at.desc()).all()


@router.post("/housekeeping/minibar", status_code=status.HTTP_201_CREATED)
def create_housekeeping_minibar(payload: MinibarCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    computed_amt = Decimal(str(payload.amount or 0))
    entry_id = uuid.uuid4()
    if payload.items:
        item_total = Decimal("0.00")
        for it in payload.items:
            qty = Decimal(str(it.get("quantity", 1)))
            price = Decimal(str(it.get("unit_price", 0)))
            item_total += qty * price
            if it.get("item_id"):
                _deduct_inventory_stock(
                    db,
                    payload.property_id,
                    UUID(str(it["item_id"])),
                    qty,
                    payload.store_id,
                    "HousekeepingMinibar",
                    str(entry_id),
                    f"Minibar room {payload.room_number}: {it.get('name', '')}",
                    current_user,
                )
        if computed_amt == 0 and item_total > 0:
            computed_amt = round(item_total, 2)

    entry = HotelHousekeepingMinibar(
        id=entry_id,
        property_id=payload.property_id,
        room_id=payload.room_id,
        room_number=payload.room_number,
        items_summary=payload.items_summary,
        amount=computed_amt,
        recorded_by=current_user.id,
    )
    db.add(entry)

    if payload.charge_to_guest and computed_amt > 0:
        res, room = _find_active_checked_in_reservation(db, payload.property_id, room_id=payload.room_id, room_number=payload.room_number)
        if res:
            _post_housekeeping_charge_to_folio(
                db,
                payload.property_id,
                res,
                room,
                "Minibar",
                f"Minibar: {payload.items_summary}",
                computed_amt,
                str(entry.id),
                current_user,
            )

    db.commit()
    db.refresh(entry)
    return entry


@router.get("/housekeeping/lost-found")
def list_lost_and_found(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(HotelLostAndFound).filter(HotelLostAndFound.property_id == property_id).order_by(HotelLostAndFound.created_at.desc()).all()


@router.post("/housekeeping/lost-found", status_code=status.HTTP_201_CREATED)
def log_lost_and_found(
    payload: LostAndFoundCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    reservation_id = None
    guest_name = None
    if payload.room_id:
        res = (
            db.query(HotelReservation)
            .join(HotelReservationRoom, HotelReservationRoom.reservation_id == HotelReservation.id)
            .filter(
                HotelReservation.property_id == payload.property_id,
                HotelReservation.status.in_(["CheckedIn", "CheckedOut"]),
                HotelReservationRoom.room_id == payload.room_id,
            )
            .order_by(HotelReservation.actual_check_in_at.desc().nullslast(), HotelReservation.created_at.desc())
            .first()
        )
        if res:
            reservation_id = res.id
            g = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
            guest_name = g.full_name if g else None

    entry = HotelLostAndFound(
        **payload.model_dump(),
        reservation_id=reservation_id,
        guest_name=guest_name,
        found_by=current_user.id,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


@router.patch("/housekeeping/lost-found/{item_id}")
def update_lost_and_found_status(item_id: UUID, payload: LostAndFoundStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = db.query(HotelLostAndFound).filter(HotelLostAndFound.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Lost & found item not found")
    item.status = payload.status
    db.commit()
    db.refresh(item)
    return item


@router.get("/housekeeping/damage-reports")
def list_damage_reports(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    reports = (
        db.query(HotelHousekeepingDamageReport)
        .filter(HotelHousekeepingDamageReport.property_id == property_id)
        .order_by(HotelHousekeepingDamageReport.created_at.desc())
        .all()
    )
    if not reports:
        return []

    res_ids = {r.reservation_id for r in reports if r.reservation_id}
    res_map = (
        {res.id: res for res in db.query(HotelReservation).filter(HotelReservation.id.in_(res_ids)).all()}
        if res_ids else {}
    )

    # Fallback lookup for unlinked reports via room_id / room_number
    room_res_cache: dict[tuple, Optional[HotelReservation]] = {}
    for r in reports:
        if not r.reservation_id and (r.room_id or r.room_number):
            key = (r.room_id, r.room_number)
            if key not in room_res_cache:
                found_res, _ = _find_active_checked_in_reservation(db, property_id, room_id=r.room_id, room_number=r.room_number)
                room_res_cache[key] = found_res
                if found_res:
                    res_map[found_res.id] = found_res

    all_res_ids = set(res_map.keys())
    folio_map = (
        {f.reservation_id: f for f in db.query(HotelFolio).filter(HotelFolio.reservation_id.in_(all_res_ids)).all()}
        if all_res_ids else {}
    )
    guest_ids = {res.guest_id for res in res_map.values() if res.guest_id}
    guest_map = (
        {g.id: g for g in db.query(HotelGuest).filter(HotelGuest.id.in_(guest_ids)).all()}
        if guest_ids else {}
    )

    out = []
    for r in reports:
        res = res_map.get(r.reservation_id) if r.reservation_id else room_res_cache.get((r.room_id, r.room_number))
        res_id = res.id if res else r.reservation_id
        folio = folio_map.get(res_id) if res_id else None
        guest = guest_map.get(res.guest_id) if res and res.guest_id else None

        if folio is not None:
            balance_due = float(folio.balance_due or 0)
        elif r.status == "Resolved":
            balance_due = 0.0
        else:
            balance_due = float(r.estimated_cost or 0)

        is_resolved = r.status == "Resolved" or (folio is not None and Decimal(str(folio.balance_due or 0)) <= 0)
        payment_status = "Resolved" if is_resolved else "Due"

        out.append({
            "id": str(r.id),
            "property_id": str(r.property_id),
            "room_id": str(r.room_id) if r.room_id else None,
            "room_number": r.room_number,
            "reservation_id": str(res_id) if res_id else None,
            "booking_code": res.booking_code if res else "",
            "guest_name": r.guest_name or (guest.full_name if guest else ""),
            "item_name": r.item_name,
            "description": r.description,
            "estimated_cost": float(r.estimated_cost or 0),
            "severity": r.severity,
            "status": r.status,
            "charge_to_guest": bool(r.charge_to_guest),
            "replacement_item_id": str(r.replacement_item_id) if r.replacement_item_id else None,
            "replacement_qty": float(r.replacement_qty or 0),
            "posted_to_folio": bool(r.posted_to_folio),
            "balance_due": balance_due,
            "payment_status": payment_status,
            "reported_by": str(r.reported_by) if r.reported_by else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        })
    return out


@router.post("/housekeeping/damage-reports", status_code=status.HTTP_201_CREATED)
def create_damage_report(payload: DamageReportCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    report_id = uuid.uuid4()
    if payload.replacement_item_id and payload.replacement_qty and payload.replacement_qty > 0:
        _deduct_inventory_stock(
            db,
            payload.property_id,
            payload.replacement_item_id,
            payload.replacement_qty,
            None,
            "HousekeepingDamage",
            str(report_id),
            f"Damage replacement: {payload.item_name}",
            current_user,
        )

    report = HotelHousekeepingDamageReport(
        id=report_id,
        property_id=payload.property_id,
        room_id=payload.room_id,
        room_number=payload.room_number,
        item_name=payload.item_name,
        description=payload.description,
        estimated_cost=payload.estimated_cost,
        severity=payload.severity,
        charge_to_guest=payload.charge_to_guest,
        replacement_item_id=payload.replacement_item_id,
        replacement_qty=payload.replacement_qty or Decimal("0"),
        posted_to_folio=False,
        reported_by=current_user.id,
    )

    res = None
    room = None
    if payload.reservation_id:
        res = db.query(HotelReservation).filter(
            HotelReservation.id == payload.reservation_id,
            HotelReservation.property_id == payload.property_id,
        ).first()
        if not res:
            raise HTTPException(status_code=404, detail="Reservation not found")
        if payload.room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).first()
        elif res.rooms and res.rooms[0].room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == res.rooms[0].room_id).first()
        report.reservation_id = res.id
        g = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
        report.guest_name = g.full_name if g else None
    elif payload.charge_to_guest and payload.estimated_cost > 0:
        res, room = _find_active_checked_in_reservation(db, payload.property_id, room_id=payload.room_id, room_number=payload.room_number)
        if res:
            report.reservation_id = res.id
            g = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
            report.guest_name = g.full_name if g else None

    if payload.charge_to_guest and payload.estimated_cost > 0 and res:
        desc = f"Damage / Missing: {payload.item_name}" + (f" ({payload.description})" if payload.description else "")
        _post_housekeeping_charge_to_folio(
            db,
            payload.property_id,
            res,
            room,
            "Damage",
            desc,
            payload.estimated_cost,
            str(report_id),
            current_user,
        )
        report.posted_to_folio = True
        report.status = "ChargedToGuest"

    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.post("/housekeeping/damage-notice-email")
def send_damage_notice_email(
    payload: DamageNoticeEmailRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    prop = db.query(HotelProperty).filter(HotelProperty.id == payload.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if current_user.tenant_id and prop.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this property")

    body = (
        f"Dear {payload.guest_name},\n\n"
        f"{payload.message}\n\n"
        f"Property: {prop.name}\n"
        f"Room: {payload.room_number or 'N/A'}\n"
        f"Item Details: {payload.item_details}\n"
        f"Payable Amount: INR {float(payload.amount):.2f}\n\n"
        f"Notice: Failure to settle the above damage / missing item charges promptly may result in formal legal action / police complaint.\n\n"
        f"Regards,\n{prop.name}"
    )
    try:
        send_plain_email(str(payload.guest_email), payload.subject, body)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to send email: {exc}")

    res = db.query(HotelReservation).filter(HotelReservation.id == payload.reservation_id).first()
    if res:
        db.add(HotelHousekeepingNote(
            property_id=payload.property_id,
            reservation_id=res.id,
            room_number=payload.room_number,
            note_type="Damage",
            note=f"Warning email sent to {payload.guest_email}: {payload.item_details} (INR {float(payload.amount):.2f})",
            amount=Decimal("0.00"),
            created_by=current_user.id,
        ))
        db.commit()

    return {"status": "Sent", "guest_email": str(payload.guest_email)}


@router.patch("/housekeeping/damage-reports/{report_id}")
def update_damage_report_status(report_id: UUID, payload: DamageReportStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    report = db.query(HotelHousekeepingDamageReport).filter(HotelHousekeepingDamageReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Damage report not found")

    normalized_status = "ChargedToGuest" if payload.status == "Due" else payload.status
    report.status = normalized_status

    res = None
    room = None
    if report.reservation_id:
        res = db.query(HotelReservation).filter(HotelReservation.id == report.reservation_id).first()
        if report.room_id:
            room = db.query(HotelRoom).filter(HotelRoom.id == report.room_id).first()
    else:
        res, room = _find_active_checked_in_reservation(db, report.property_id, room_id=report.room_id, room_number=report.room_number)
        if res:
            report.reservation_id = res.id
            g = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first()
            report.guest_name = g.full_name if g else None

    if normalized_status == "ChargedToGuest" and not report.posted_to_folio and Decimal(str(report.estimated_cost or 0)) > 0 and res:
        desc = f"Damage / Missing: {report.item_name}" + (f" ({report.description})" if report.description else "")
        _post_housekeeping_charge_to_folio(
            db,
            report.property_id,
            res,
            room,
            "Damage",
            desc,
            Decimal(str(report.estimated_cost)),
            str(report.id),
            current_user,
        )
        report.posted_to_folio = True

    if payload.payment_amount and payload.payment_amount > 0 and res:
        from models.hotel_reservation import HotelPayment
        folio = db.query(HotelFolio).filter(HotelFolio.reservation_id == res.id).first()
        if folio:
            db.add(HotelPayment(
                folio_id=folio.id,
                amount=payload.payment_amount,
                mode=payload.payment_mode,
                reference_no=payload.reference_no,
                cashier_id=current_user.id,
            ))
            folio.total_payments = Decimal(str(folio.total_payments or 0)) + payload.payment_amount
            folio.balance_due = max(
                Decimal("0.00"),
                Decimal(str(folio.total_charges or 0)) + Decimal(str(folio.total_taxes or 0)) - folio.total_payments,
            )
            if folio.balance_due <= 0:
                folio.status = "Settled"
                res.payment_status = "Paid"

    db.commit()
    db.refresh(report)

    folio = db.query(HotelFolio).filter(HotelFolio.reservation_id == res.id).first() if res else None
    guest = db.query(HotelGuest).filter(HotelGuest.id == res.guest_id).first() if res and res.guest_id else None
    if folio is not None:
        balance_due = float(folio.balance_due or 0)
    elif report.status == "Resolved":
        balance_due = 0.0
    else:
        balance_due = float(report.estimated_cost or 0)
    is_resolved = report.status == "Resolved" or (folio is not None and Decimal(str(folio.balance_due or 0)) <= 0)

    return {
        "id": str(report.id),
        "property_id": str(report.property_id),
        "room_id": str(report.room_id) if report.room_id else None,
        "room_number": report.room_number,
        "reservation_id": str(res.id) if res else (str(report.reservation_id) if report.reservation_id else None),
        "booking_code": res.booking_code if res else "",
        "guest_name": report.guest_name or (guest.full_name if guest else ""),
        "item_name": report.item_name,
        "description": report.description,
        "estimated_cost": float(report.estimated_cost or 0),
        "severity": report.severity,
        "status": report.status,
        "charge_to_guest": bool(report.charge_to_guest),
        "replacement_item_id": str(report.replacement_item_id) if report.replacement_item_id else None,
        "replacement_qty": float(report.replacement_qty or 0),
        "posted_to_folio": bool(report.posted_to_folio),
        "balance_due": balance_due,
        "payment_status": "Resolved" if is_resolved else "Due",
        "reported_by": str(report.reported_by) if report.reported_by else None,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "updated_at": report.updated_at.isoformat() if report.updated_at else None,
    }


# --- 2. Room Service ---
@router.post("/room-service/orders", status_code=status.HTTP_201_CREATED)
def create_room_service_order(
    payload: RoomServiceOrderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    order = HotelRoomServiceOrder(**payload.model_dump())
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


@router.patch("/room-service/orders/{order_id}/status")
async def update_room_service_status(
    order_id: UUID,
    payload: RoomServiceStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    order = db.query(HotelRoomServiceOrder).filter(HotelRoomServiceOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Room service order not found")

    order.status = payload.status
    if payload.assigned_to is not None:
        order.assigned_to = payload.assigned_to

    if payload.status == "Delivered" and not order.posted_to_folio and order.total_amount > 0:
        folio = db.query(HotelFolio).filter(HotelFolio.id == order.folio_id).first()
        if folio:
            db.add(HotelFolioItem(
                folio_id=folio.id,
                source_module="RoomService",
                reference_id=str(order.id),
                description=f"Room Service ({order.service_type})",
                amount=order.total_amount,
                posted_by=current_user.id,
            ))
            folio.total_charges += order.total_amount
            folio.balance_due = folio.total_charges + folio.total_taxes - folio.total_payments
            order.posted_to_folio = True

    db.commit()
    db.refresh(order)

    await ws_manager.broadcast(
        str(order.property_id),
        {"event": "room_service.updated", "order_id": str(order.id), "status": order.status},
    )
    return order


# --- 3. Maintenance ---
def _serialize_maintenance_ticket(t: HotelMaintenanceTicket) -> dict:
    return {
        "id": str(t.id),
        "ticket_code": t.ticket_code,
        "property_id": str(t.property_id),
        "room_id": str(t.room_id) if t.room_id else None,
        "room_number": t.room_number,
        "area_label": t.area_label,
        "category": t.category,
        "issue": t.issue or t.description,
        "priority": t.priority,
        "assigned_to": t.assigned_to_name or (str(t.assigned_to) if t.assigned_to else None),
        "assigned_staff_id": str(t.assigned_staff_id) if t.assigned_staff_id else (str(t.assigned_to) if t.assigned_to else None),
        "block_room": bool(t.blocks_room),
        "previous_room_status": t.previous_room_status,
        "estimated_cost": float(t.estimated_cost or 0),
        "actual_cost": float(t.actual_cost or t.cost or 0),
        "status": t.status,
        "notes": t.notes,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _parse_assigned_fields(assigned_to_val) -> tuple[Optional[UUID], Optional[str]]:
    if assigned_to_val is None:
        return None, None
    if isinstance(assigned_to_val, UUID):
        return assigned_to_val, None
    s = str(assigned_to_val).strip()
    if not s:
        return None, None
    try:
        return UUID(s), None
    except ValueError:
        return None, s


@router.get("/maintenance/tickets")
def list_maintenance_tickets(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelMaintenanceTicket).filter(HotelMaintenanceTicket.property_id == property_id)
    if eff_b_id is not None:
        bldg_room_ids = db.query(HotelRoom.id).filter(HotelRoom.property_id == property_id, HotelRoom.building_id == eff_b_id)
        q = q.filter(HotelMaintenanceTicket.room_id.in_(bldg_room_ids))
    if status_filter:
        q = q.filter(HotelMaintenanceTicket.status == status_filter)
    rows = q.order_by(HotelMaintenanceTicket.created_at.desc()).all()
    return [_serialize_maintenance_ticket(t) for t in rows]


@router.post("/maintenance/tickets", status_code=status.HTTP_201_CREATED)
async def create_maintenance_ticket(
    payload: MaintenanceTicketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    block_room = payload.block_room if payload.block_room is not None else payload.blocks_room
    assigned_uuid, assigned_name = _parse_assigned_fields(payload.assigned_to)
    staff_uuid = payload.assigned_staff_id or assigned_uuid

    room_number = payload.room_number
    room = None
    if payload.room_id:
        room = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).first()
        if room:
            assert_building_access(db, current_user, room.building_id)
            if not room_number:
                room_number = room.room_number

    issue_text = payload.issue or payload.description or payload.category
    previous_room_status = room.status if (block_room and room is not None) else None
    ticket = HotelMaintenanceTicket(
        ticket_code=f"MNT-{uuid.uuid4().hex[:6].upper()}",
        property_id=payload.property_id,
        room_id=payload.room_id,
        room_number=room_number,
        area_label=payload.area_label,
        category=payload.category,
        issue=issue_text,
        description=payload.description or issue_text,
        priority=payload.priority,
        status=payload.status,
        blocks_room=block_room,
        previous_room_status=previous_room_status,
        estimated_cost=payload.estimated_cost,
        assigned_to=staff_uuid,
        assigned_to_name=assigned_name,
        assigned_staff_id=staff_uuid,
        notes=payload.notes,
    )
    db.add(ticket)

    if block_room and room is not None:
        room.status = "Maintenance"

    db.commit()
    db.refresh(ticket)

    if block_room and payload.room_id:
        await ws_manager.broadcast(
            str(ticket.property_id),
            {"event": "room.status_updated", "room_id": str(payload.room_id), "status": "Maintenance"},
        )
    return _serialize_maintenance_ticket(ticket)


@router.patch("/maintenance/tickets/{ticket_id}")
async def update_maintenance_ticket(
    ticket_id: UUID,
    payload: MaintenanceTicketUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ticket = db.query(HotelMaintenanceTicket).filter(HotelMaintenanceTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Maintenance ticket not found")

    if payload.status is not None:
        ticket.status = payload.status
    if payload.actual_cost is not None:
        ticket.actual_cost = payload.actual_cost
        ticket.cost = payload.actual_cost
    elif payload.cost is not None:
        ticket.actual_cost = payload.cost
        ticket.cost = payload.cost
    if payload.estimated_cost is not None:
        ticket.estimated_cost = payload.estimated_cost
    if payload.notes is not None:
        ticket.notes = payload.notes
    if payload.priority is not None:
        ticket.priority = payload.priority
    if payload.block_room is not None:
        ticket.blocks_room = payload.block_room
    if payload.assigned_to is not None:
        assigned_uuid, assigned_name = _parse_assigned_fields(payload.assigned_to)
        if assigned_uuid is not None:
            ticket.assigned_to = assigned_uuid
            ticket.assigned_staff_id = assigned_uuid
        if assigned_name is not None:
            ticket.assigned_to_name = assigned_name
    if payload.assigned_staff_id is not None:
        ticket.assigned_staff_id = payload.assigned_staff_id
        ticket.assigned_to = payload.assigned_staff_id

    ws_room_update = None
    if ticket.status == "Completed" and ticket.blocks_room and ticket.room_id:
        room = db.query(HotelRoom).filter(HotelRoom.id == ticket.room_id).first()
        if room:
            has_checked_in = (
                db.query(HotelReservationRoom.id)
                .join(HotelReservation, HotelReservation.id == HotelReservationRoom.reservation_id)
                .filter(
                    HotelReservationRoom.room_id == room.id,
                    HotelReservation.status == "CheckedIn",
                )
                .first()
                is not None
            )
            if has_checked_in:
                room.status = "Occupied"
            elif ticket.previous_room_status in ("Dirty", "Cleaning"):
                room.status = ticket.previous_room_status
            else:
                rf = get_room_reservation_flags_map(db, [room.id]).get(room.id, {"is_reserved": False})
                room.status = "Reserved" if rf["is_reserved"] else "Available"
            ws_room_update = (str(ticket.property_id), str(room.id), room.status)

    db.commit()
    db.refresh(ticket)
    if ws_room_update:
        await ws_manager.broadcast(
            ws_room_update[0],
            {"event": "room.status_updated", "room_id": ws_room_update[1], "status": ws_room_update[2]},
        )
    return _serialize_maintenance_ticket(ticket)


@router.patch("/maintenance/tickets/{ticket_id}/status")
async def update_maintenance_status(
    ticket_id: UUID,
    payload: MaintenanceStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await update_maintenance_ticket(
        ticket_id,
        MaintenanceTicketUpdate(
            status=payload.status,
            actual_cost=payload.actual_cost if payload.actual_cost is not None else payload.cost,
            notes=payload.notes,
            assigned_to=payload.assigned_to,
        ),
        db=db,
        current_user=current_user,
    )


@router.delete("/maintenance/tickets/{ticket_id}")
def delete_maintenance_ticket(
    ticket_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ticket = db.query(HotelMaintenanceTicket).filter(HotelMaintenanceTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Maintenance ticket not found")
    db.delete(ticket)
    db.commit()
    return {"status": "Deleted", "id": str(ticket_id)}
