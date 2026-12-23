from sqlalchemy import func
from sqlalchemy.orm import Session

from models.hotel_property import HotelRoom
from models.hotel_reservation import HotelReservation, HotelReservationRoom


def mark_room_reserved_if_clean(room: HotelRoom) -> None:
    """Set room status to 'Reserved' only if it is clean/available; preserve 'Dirty'/'Cleaning'/'Maintenance'."""
    if room and room.status in ("Available", "Clean", "Inspected"):
        room.status = "Reserved"


def effective_room_status(room_status: str, is_reserved: bool) -> str:
    """Return 'Reserved' for clean/available rooms that have an active Confirmed/Tentative booking."""
    if is_reserved and room_status in ("Available", "Clean", "Inspected"):
        return "Reserved"
    return room_status


def get_room_reservation_flags_map(db: Session, room_ids: list) -> dict:
    """Return {room_id: {'is_reserved': bool, 'next_reservation_date': str | None}} for Confirmed/Tentative bookings."""
    if not room_ids:
        return {}
    flags = {rid: {"is_reserved": False, "next_reservation_date": None} for rid in room_ids}
    rows = (
        db.query(
            HotelReservationRoom.room_id,
            func.min(HotelReservation.check_in_date),
        )
        .join(HotelReservation, HotelReservation.id == HotelReservationRoom.reservation_id)
        .filter(
            HotelReservationRoom.room_id.in_(room_ids),
            HotelReservation.status.in_(["Confirmed", "Tentative"]),
        )
        .group_by(HotelReservationRoom.room_id)
        .all()
    )
    for rid, next_dt in rows:
        flags[rid] = {
            "is_reserved": True,
            "next_reservation_date": str(next_dt) if next_dt else None,
        }
    return flags
