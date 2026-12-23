from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from dependencies import get_current_user
from utils.hotel_room_helper import effective_room_status, get_room_reservation_flags_map
from models.database import get_db
from models.user import User
from models.hotel_property import HotelRoom
from models.hotel_reservation import HotelFolio, HotelFolioItem
from models.hotel_operations import (
    HotelHousekeepingTask,
    HotelLostAndFound,
    HotelRoomServiceOrder,
    HotelMaintenanceTicket,
    HotelHousekeepingLinen,
    HotelHousekeepingMinibar,
    HotelHousekeepingDamageReport,
)
from schemas.hotel_operations import (
    HousekeepingTaskCreate,
    HousekeepingStatusUpdate,
    LostAndFoundCreate,
    LostAndFoundStatusUpdate,
    LinenCreate,
    MinibarCreate,
    DamageReportCreate,
    DamageReportStatusUpdate,
    RoomServiceOrderCreate,
    RoomServiceStatusUpdate,
    MaintenanceTicketCreate,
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
    q = db.query(HotelRoom).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True)
    if building_id is not None:
        q = q.filter(HotelRoom.building_id == building_id)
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
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(HotelHousekeepingTask).filter(HotelHousekeepingTask.property_id == property_id)
    if status_filter:
        q = q.filter(HotelHousekeepingTask.status == status_filter)
    return q.order_by(HotelHousekeepingTask.created_at.desc()).all()


@router.post("/housekeeping/tasks", status_code=status.HTTP_201_CREATED)
def create_housekeeping_task(
    payload: HousekeepingTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    data = payload.model_dump()
    if not data.get("cleaning_type"):
        data["cleaning_type"] = data.get("task_type", "Checkout")
    if not data.get("room_number"):
        rm = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).first()
        if rm:
            data["room_number"] = rm.room_number
    task = HotelHousekeepingTask(**data)
    db.add(task)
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

    room = db.query(HotelRoom).filter(HotelRoom.id == task.room_id).first()
    if room and payload.status in ("Dirty", "Cleaning", "Clean", "Inspected", "Available"):
        room.status = payload.status

    db.commit()
    db.refresh(task)

    await ws_manager.broadcast(
        str(task.property_id),
        {"event": "room.status_updated", "room_id": str(task.room_id), "status": payload.status},
    )
    return task


@router.get("/housekeeping/linen")
def list_housekeeping_linen(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(HotelHousekeepingLinen).filter(HotelHousekeepingLinen.property_id == property_id).order_by(HotelHousekeepingLinen.item_name.asc()).all()


@router.post("/housekeeping/linen", status_code=status.HTTP_201_CREATED)
def create_or_update_housekeeping_linen(payload: LinenCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = HotelHousekeepingLinen(**payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.get("/housekeeping/minibar")
def list_housekeeping_minibar(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(HotelHousekeepingMinibar).filter(HotelHousekeepingMinibar.property_id == property_id).order_by(HotelHousekeepingMinibar.created_at.desc()).all()


@router.post("/housekeeping/minibar", status_code=status.HTTP_201_CREATED)
def create_housekeeping_minibar(payload: MinibarCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    entry = HotelHousekeepingMinibar(**payload.model_dump(), recorded_by=current_user.id)
    db.add(entry)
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
    entry = HotelLostAndFound(**payload.model_dump(), found_by=current_user.id)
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
    return db.query(HotelHousekeepingDamageReport).filter(HotelHousekeepingDamageReport.property_id == property_id).order_by(HotelHousekeepingDamageReport.created_at.desc()).all()


@router.post("/housekeeping/damage-reports", status_code=status.HTTP_201_CREATED)
def create_damage_report(payload: DamageReportCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    report = HotelHousekeepingDamageReport(**payload.model_dump(), reported_by=current_user.id)
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.patch("/housekeeping/damage-reports/{report_id}")
def update_damage_report_status(report_id: UUID, payload: DamageReportStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    report = db.query(HotelHousekeepingDamageReport).filter(HotelHousekeepingDamageReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Damage report not found")
    report.status = payload.status
    db.commit()
    db.refresh(report)
    return report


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
@router.post("/maintenance/tickets", status_code=status.HTTP_201_CREATED)
async def create_maintenance_ticket(
    payload: MaintenanceTicketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ticket = HotelMaintenanceTicket(**payload.model_dump())
    db.add(ticket)

    if payload.blocks_room and payload.room_id:
        room = db.query(HotelRoom).filter(HotelRoom.id == payload.room_id).first()
        if room:
            room.status = "OutOfOrder"

    db.commit()
    db.refresh(ticket)

    if payload.blocks_room and payload.room_id:
        await ws_manager.broadcast(
            str(ticket.property_id),
            {"event": "room.status_updated", "room_id": str(payload.room_id), "status": "OutOfOrder"},
        )
    return ticket


@router.patch("/maintenance/tickets/{ticket_id}/status")
async def update_maintenance_status(
    ticket_id: UUID,
    payload: MaintenanceStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ticket = db.query(HotelMaintenanceTicket).filter(HotelMaintenanceTicket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Maintenance ticket not found")

    ticket.status = payload.status
    if payload.cost is not None:
        ticket.cost = payload.cost
    if payload.assigned_to is not None:
        ticket.assigned_to = payload.assigned_to

    if payload.status == "Approved" and ticket.blocks_room and ticket.room_id:
        room = db.query(HotelRoom).filter(HotelRoom.id == ticket.room_id).first()
        if room and room.status == "OutOfOrder":
            room.status = "Dirty"

    db.commit()
    db.refresh(ticket)
    return ticket
