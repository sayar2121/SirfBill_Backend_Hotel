from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models.hotel_property import HotelPricingHistory, HotelPricingRule, HotelRoomCategory

_WEEKDAY_NAMES = {
    "mon": 0, "monday": 0,
    "tue": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}


def _matches_weekday(days_of_week: list, target_date: date) -> bool:
    if not days_of_week:
        return True
    wd = target_date.weekday()
    for d in days_of_week:
        if isinstance(d, int) and d == wd:
            return True
        if isinstance(d, str):
            norm = d.strip().lower()
            if norm.isdigit() and int(norm) == wd:
                return True
            if _WEEKDAY_NAMES.get(norm) == wd:
                return True
    return False


def _apply_rule_to_price(default_price: Decimal, rule: HotelPricingRule) -> tuple[Decimal, Decimal]:
    if rule.adjustment_type == "flat_override" and rule.flat_override is not None:
        effective = Decimal(str(rule.flat_override))
    elif rule.adjustment_type == "markup":
        pct = Decimal(str(rule.percentage or 0))
        effective = (default_price * (Decimal("1") + pct / Decimal("100"))).quantize(Decimal("0.01"))
    else:
        pct = Decimal(str(rule.percentage or 0))
        effective = max((default_price * (Decimal("1") - pct / Decimal("100"))).quantize(Decimal("0.01")), Decimal("0.00"))
    adjustment = (effective - default_price).quantize(Decimal("0.01"))
    return effective, adjustment


def calculate_effective_rate(
    db: Session,
    property_id: UUID,
    category: HotelRoomCategory,
    check_in_date: Optional[date] = None,
    check_out_date: Optional[date] = None,
    building_id: Optional[UUID] = None,
) -> dict:
    """Compute effective nightly rate for a room category using highest-priority active rule."""
    target_date = check_in_date or date.today()
    default_price = Decimal(str(category.base_price or 0))

    q = db.query(HotelPricingRule).filter(
        HotelPricingRule.property_id == property_id,
        HotelPricingRule.is_active == True,
        or_(HotelPricingRule.room_category_id == category.id, HotelPricingRule.room_category_id.is_(None)),
    )
    if building_id:
        q = q.filter(or_(HotelPricingRule.building_id == building_id, HotelPricingRule.building_id.is_(None)))
    else:
        q = q.filter(HotelPricingRule.building_id.is_(None))

    candidates = q.all()
    matching = []
    for rule in candidates:
        if rule.start_date and target_date < rule.start_date:
            continue
        if rule.end_date and target_date > rule.end_date:
            continue
        if not _matches_weekday(rule.days_of_week or [], target_date):
            continue
        specificity = (1 if rule.room_category_id == category.id else 0) + (1 if (building_id and rule.building_id == building_id) else 0)
        matching.append((rule.priority, specificity, rule.created_at, rule))

    if not matching:
        return {
            "default_base_price": float(default_price),
            "effective_rate": float(default_price),
            "adjustment_amount": 0.0,
            "applied_rule": None,
        }

    matching.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    best = matching[0][3]
    effective, adjustment = _apply_rule_to_price(default_price, best)

    return {
        "default_base_price": float(default_price),
        "effective_rate": float(effective),
        "adjustment_amount": float(adjustment),
        "applied_rule": {
            "id": str(best.id),
            "name": best.name,
            "reason": best.reason,
            "adjustment_type": best.adjustment_type,
            "percentage": float(best.percentage or 0),
            "flat_override": float(best.flat_override) if best.flat_override is not None else None,
            "priority": best.priority,
        },
    }


def resolve_room_pricing(
    db: Session,
    property_id: UUID,
    room_input,
    check_in_date: date,
    check_out_date: date,
) -> dict:
    """Resolve final nightly_rate and pricing rule metadata for a ReservationRoomInput."""
    from fastapi import HTTPException

    cat = db.query(HotelRoomCategory).filter(HotelRoomCategory.id == room_input.room_category_id).first()
    default_price = Decimal(str(cat.base_price or 0)) if cat else Decimal("0.00")

    rule_id = getattr(room_input, "pricing_rule_id", None)
    if rule_id is not None:
        rule = db.query(HotelPricingRule).filter(
            HotelPricingRule.id == rule_id,
            HotelPricingRule.property_id == property_id,
        ).first()
        if not rule:
            raise HTTPException(status_code=404, detail="Pricing rule not found for this property")
        effective, adjustment = _apply_rule_to_price(default_price, rule)
        final_rate = Decimal(str(room_input.nightly_rate)) if room_input.nightly_rate is not None else effective
        return {
            "nightly_rate": final_rate,
            "pricing_rule_id": rule.id,
            "pricing_rule_name": rule.name,
            "pricing_adjustment_amount": (final_rate - default_price).quantize(Decimal("0.01")),
        }

    if room_input.nightly_rate is None:
        if cat:
            rate_info = calculate_effective_rate(db, property_id, cat, check_in_date, check_out_date)
            applied = rate_info["applied_rule"]
            return {
                "nightly_rate": Decimal(str(rate_info["effective_rate"])),
                "pricing_rule_id": UUID(applied["id"]) if applied else None,
                "pricing_rule_name": applied["name"] if applied else None,
                "pricing_adjustment_amount": Decimal(str(rate_info["adjustment_amount"])),
            }
        return {
            "nightly_rate": Decimal("0.00"),
            "pricing_rule_id": None,
            "pricing_rule_name": None,
            "pricing_adjustment_amount": Decimal("0.00"),
        }

    return {
        "nightly_rate": Decimal(str(room_input.nightly_rate)),
        "pricing_rule_id": None,
        "pricing_rule_name": None,
        "pricing_adjustment_amount": Decimal("0.00"),
    }


def record_pricing_history(
    db: Session,
    *,
    tenant_id: UUID,
    property_id: UUID,
    action: str,
    current_user=None,
    room_category_id: Optional[UUID] = None,
    pricing_rule_id: Optional[UUID] = None,
    rule_name: Optional[str] = None,
    adjustment_type: Optional[str] = None,
    percentage: Optional[Decimal] = None,
    flat_override: Optional[Decimal] = None,
    previous_base_price: Optional[Decimal] = None,
    new_base_price: Optional[Decimal] = None,
    notes: Optional[str] = None,
) -> HotelPricingHistory:
    entry = HotelPricingHistory(
        tenant_id=tenant_id,
        property_id=property_id,
        room_category_id=room_category_id,
        pricing_rule_id=pricing_rule_id,
        action=action,
        rule_name=rule_name,
        adjustment_type=adjustment_type,
        percentage=percentage,
        flat_override=flat_override,
        previous_base_price=previous_base_price,
        new_base_price=new_base_price,
        notes=notes,
        changed_by=getattr(current_user, "id", None),
        changed_by_name=getattr(current_user, "name", None),
    )
    db.add(entry)
    return entry
