from typing import Dict, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from dependencies import get_current_user
from models.database import get_db
from models.user import User
from models.hotel_property import HotelRoom
from models.hotel_reservation import HotelFolio, HotelFolioItem
from models.hotel_operations import (
    HotelHousekeepingTask,
    HotelLostAndFound,
    HotelRoomServiceOrder,
    HotelMaintenanceTicket,
)
from schemas.hotel_operations import (
    HousekeepingTaskCreate,
    HousekeepingStatusUpdate,
    LostAndFoundCreate,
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
@router.post("/housekeeping/tasks", status_code=status.HTTP_201_CREATED)
def create_housekeeping_task(
    payload: HousekeepingTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = HotelHousekeepingTask(**payload.model_dump())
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


@router.post("/housekeeping/lost-and-found", status_code=status.HTTP_201_CREATED)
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
