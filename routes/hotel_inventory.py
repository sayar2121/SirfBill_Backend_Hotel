import os
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from dependencies import assert_building_access, get_current_user, get_user_assigned_building_id, resolve_effective_building_id
from models.database import get_db
from models.user import User
from models.hotel_property import HotelBuilding, HotelProperty
from models.hotel_finance import HotelInventoryItem, HotelStockLedger, HotelVendor
from models.hotel_inventory import (
    HotelInventoryStore,
    HotelInventoryUnit,
    HotelInventoryCategory,
    HotelInventoryTransfer,
    HotelInventoryAdjustment,
    HotelInventoryBatch,
    HotelInventoryWastage,
    HotelInventoryAudit,
    HotelInventoryConsumption,
)
from schemas.hotel_inventory import (
    StoreCreate,
    StoreUpdate,
    UnitCreate,
    CategoryCreate,
    InventoryItemCreate,
    InventoryItemUpdate,
    StockMovementCreate,
    StockTransferCreate,
    StockTransferStatusUpdate,
    StockAdjustmentCreate,
    BatchCreate,
    WastageCreate,
    StockAuditCreate,
    ConsumptionCreate,
)

router = APIRouter(prefix="/api/hotel/inventory", tags=["Hotel Multi-Store Inventory"])


DEFAULT_STORES = [
    ("Main Store", "MAIN", "General"),
    ("Housekeeping Store", "HK", "Housekeeping"),
    ("Maintenance Store", "MNT", "Maintenance"),
    ("Front Desk Store", "FD", "Front Desk"),
    ("Banquet Store", "BNQ", "Banquet"),
]

DEFAULT_UNITS = [
    ("Pieces", "Pcs"),
    ("Bottle", "Btl"),
    ("Can", "Can"),
    ("Set", "Set"),
    ("Kilogram", "Kg"),
    ("Litre", "Ltr"),
    ("Unit", "Unit"),
    ("Box", "Box"),
]

DEFAULT_CATEGORIES = [
    ("Toiletries", "Guest bath and personal care items"),
    ("Linen", "Bed sheets, towels, pillow covers"),
    ("Housekeeping supplies", "Cleaning chemicals and tools"),
    ("Electrical items", "Bulbs, switches, wiring"),
    ("Furniture", "Room and lobby furniture"),
    ("Maintenance supplies", "Plumbing, hardware, repair items"),
    ("Beverages", "Water, soft drinks, minibar beverages"),
    ("Stationery", "Office, front desk, and guest stationery"),
]


def _verify_property(db: Session, property_id: UUID, current_user: User) -> HotelProperty:
    prop = db.query(HotelProperty).filter(HotelProperty.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if current_user.tenant_id and prop.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this property")
    return prop


def _tenant_id(prop: HotelProperty, current_user: User) -> UUID:
    return current_user.tenant_id or prop.tenant_id


def _ensure_default_stores(db: Session, property_id: UUID, tenant_id: UUID) -> None:
    count = db.query(func.count(HotelInventoryStore.id)).filter(HotelInventoryStore.property_id == property_id).scalar() or 0
    if count == 0:
        for name, code, dept in DEFAULT_STORES:
            db.add(HotelInventoryStore(
                tenant_id=tenant_id,
                property_id=property_id,
                name=name,
                code=code,
                department=dept,
                is_active=True,
            ))
        db.commit()


def _ensure_default_units(db: Session, property_id: UUID, tenant_id: UUID) -> None:
    count = db.query(func.count(HotelInventoryUnit.id)).filter(HotelInventoryUnit.property_id == property_id).scalar() or 0
    if count == 0:
        for name, short_code in DEFAULT_UNITS:
            db.add(HotelInventoryUnit(tenant_id=tenant_id, property_id=property_id, name=name, short_code=short_code))
        db.commit()


def _ensure_default_categories(db: Session, property_id: UUID, tenant_id: UUID) -> None:
    count = db.query(func.count(HotelInventoryCategory.id)).filter(HotelInventoryCategory.property_id == property_id).scalar() or 0
    if count == 0:
        for name, desc in DEFAULT_CATEGORIES:
            db.add(HotelInventoryCategory(tenant_id=tenant_id, property_id=property_id, name=name, description=desc))
        db.commit()


def _item_status(current_stock: Decimal, min_stock: Decimal) -> str:
    if current_stock <= 0:
        return "Out of Stock"
    if current_stock <= min_stock:
        return "Low Stock"
    return "In Stock"


def _serialize_item(
    item: HotelInventoryItem,
    store_map: dict[UUID, str] | None = None,
    building_map: dict[UUID, str] | None = None,
    vendor_map: dict[UUID, str] | None = None,
) -> dict:
    stock = Decimal(str(item.current_stock or 0))
    min_s = Decimal(str(item.min_stock_alert or 0))
    cost = Decimal(str(item.unit_cost or 0))
    store_name = item.store_name
    if item.store_id and store_map and item.store_id in store_map:
        store_name = store_map[item.store_id]
    return {
        "id": str(item.id),
        "property_id": str(item.property_id),
        "building_id": str(item.building_id) if item.building_id else None,
        "building_name": building_map.get(item.building_id) if (item.building_id and building_map) else None,
        "store_id": str(item.store_id) if item.store_id else None,
        "store_name": store_name,
        "vendor_id": str(item.vendor_id) if item.vendor_id else None,
        "vendor_name": vendor_map.get(item.vendor_id) if (item.vendor_id and vendor_map) else None,
        "department": item.department,
        "item_code": item.item_code,
        "name": item.name,
        "category": item.category,
        "unit": item.unit,
        "current_stock": float(stock),
        "min_stock": float(min_s),
        "reorder_qty": float(item.reorder_qty or 0),
        "unit_cost": float(cost),
        "valuation": float(round(stock * cost, 2)),
        "hsn_code": item.hsn_code,
        "gst_rate": float(item.gst_rate or 0),
        "storage_location": item.storage_location,
        "photo_url": item.photo_url,
        "notes": item.notes,
        "batch_number": item.batch_number,
        "expiry_date": item.expiry_date.isoformat() if item.expiry_date else None,
        "status": _item_status(stock, min_s),
        "is_active": bool(item.is_active if item.is_active is not None else True),
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def _store_map(db: Session, property_id: UUID) -> dict[UUID, str]:
    stores = db.query(HotelInventoryStore.id, HotelInventoryStore.name).filter(HotelInventoryStore.property_id == property_id).all()
    return {s.id: s.name for s in stores}


def _building_map(db: Session, property_id: UUID) -> dict[UUID, str]:
    bldgs = db.query(HotelBuilding.id, HotelBuilding.name).filter(HotelBuilding.property_id == property_id).all()
    return {b.id: b.name for b in bldgs}


def _vendor_map(db: Session, property_id: UUID) -> dict[UUID, str]:
    vends = db.query(HotelVendor.id, HotelVendor.name).filter(HotelVendor.property_id == property_id).all()
    return {v.id: v.name for v in vends}


def _building_store_ids(db: Session, property_id: UUID, building_id: UUID) -> list[UUID]:
    return [
        s[0]
        for s in db.query(HotelInventoryStore.id)
        .filter(HotelInventoryStore.property_id == property_id, HotelInventoryStore.building_id == building_id)
        .all()
    ]


def _filter_items_by_building(iq, db: Session, property_id: UUID, eff_b_id: Optional[UUID]):
    if not eff_b_id:
        return iq
    s_ids = _building_store_ids(db, property_id, eff_b_id)
    if s_ids:
        return iq.filter(or_(HotelInventoryItem.building_id == eff_b_id, HotelInventoryItem.store_id.in_(s_ids)))
    return iq.filter(HotelInventoryItem.building_id == eff_b_id)


# --- 1. KPIs ---
@router.get("/stats")
def get_inventory_stats(
    property_id: UUID,
    store_id: Optional[UUID] = None,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    prop = _verify_property(db, property_id, current_user)
    _ensure_default_stores(db, property_id, _tenant_id(prop, current_user))
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)

    iq = db.query(HotelInventoryItem).filter(
        HotelInventoryItem.property_id == property_id,
        or_(HotelInventoryItem.is_active == True, HotelInventoryItem.is_active.is_(None)),
    )
    iq = _filter_items_by_building(iq, db, property_id, eff_b_id)
    if store_id:
        iq = iq.filter(HotelInventoryItem.store_id == store_id)
    items = iq.all()

    total_items = len(items)
    low_stock_alerts = 0
    total_valuation = Decimal("0.00")
    for it in items:
        stock = Decimal(str(it.current_stock or 0))
        min_s = Decimal(str(it.min_stock_alert or 0))
        cost = Decimal(str(it.unit_cost or 0))
        if stock <= min_s:
            low_stock_alerts += 1
        total_valuation += stock * cost

    sq = db.query(func.count(HotelInventoryStore.id)).filter(
        HotelInventoryStore.property_id == property_id, HotelInventoryStore.is_active == True
    )
    if eff_b_id:
        sq = sq.filter(HotelInventoryStore.building_id == eff_b_id)
    active_stores = sq.scalar() or 0

    soon_cutoff = date.today() + timedelta(days=30)
    b_store_ids = _building_store_ids(db, property_id, eff_b_id) if eff_b_id else None
    bq = db.query(func.count(HotelInventoryBatch.id)).filter(
        HotelInventoryBatch.property_id == property_id,
        HotelInventoryBatch.expiry_date.isnot(None),
        HotelInventoryBatch.expiry_date <= soon_cutoff,
        HotelInventoryBatch.quantity > 0,
    )
    if eff_b_id:
        bq = bq.filter(HotelInventoryBatch.store_id.in_(b_store_ids or []))
    if store_id:
        bq = bq.filter(HotelInventoryBatch.store_id == store_id)
    expiring_batches = bq.scalar() or 0

    item_exp_q = db.query(func.count(HotelInventoryItem.id)).filter(
        HotelInventoryItem.property_id == property_id,
        HotelInventoryItem.expiry_date.isnot(None),
        HotelInventoryItem.expiry_date <= soon_cutoff,
        HotelInventoryItem.current_stock > 0,
    )
    item_exp_q = _filter_items_by_building(item_exp_q, db, property_id, eff_b_id)
    if store_id:
        item_exp_q = item_exp_q.filter(HotelInventoryItem.store_id == store_id)
    expiring_items = item_exp_q.scalar() or 0

    return {
        "total_items": total_items,
        "low_stock_alerts": low_stock_alerts,
        "active_stores": active_stores,
        "total_valuation": float(round(total_valuation, 2)),
        "expiring_soon_count": int(expiring_batches or expiring_items),
    }


# --- 2. Stores ---
@router.get("/stores")
def list_stores(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    prop = _verify_property(db, property_id, current_user)
    _ensure_default_stores(db, property_id, _tenant_id(prop, current_user))
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryStore).filter(HotelInventoryStore.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelInventoryStore.building_id == eff_b_id)
    return q.order_by(HotelInventoryStore.created_at.asc()).all()


@router.post("/stores", status_code=status.HTTP_201_CREATED)
def create_store(payload: StoreCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    data = payload.model_dump()
    data["building_id"] = eff_b_id
    store = HotelInventoryStore(tenant_id=_tenant_id(prop, current_user), **data)
    db.add(store)
    db.commit()
    db.refresh(store)
    return store


@router.patch("/stores/{store_id}")
def update_store(store_id: UUID, payload: StoreUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    store = db.query(HotelInventoryStore).filter(HotelInventoryStore.id == store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    _verify_property(db, store.property_id, current_user)
    assert_building_access(db, current_user, store.building_id)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(store, k, v)
    db.commit()
    db.refresh(store)
    return store


@router.delete("/stores/{store_id}")
def delete_store(store_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    store = db.query(HotelInventoryStore).filter(HotelInventoryStore.id == store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    _verify_property(db, store.property_id, current_user)
    assert_building_access(db, current_user, store.building_id)
    db.delete(store)
    db.commit()
    return {"status": "Deleted", "id": str(store_id)}


# --- 3. Units & Categories ---
@router.get("/units")
def list_units(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, property_id, current_user)
    _ensure_default_units(db, property_id, _tenant_id(prop, current_user))
    return db.query(HotelInventoryUnit).filter(HotelInventoryUnit.property_id == property_id).order_by(HotelInventoryUnit.name.asc()).all()


@router.post("/units", status_code=status.HTTP_201_CREATED)
def create_unit(payload: UnitCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    unit = HotelInventoryUnit(tenant_id=_tenant_id(prop, current_user), **payload.model_dump())
    db.add(unit)
    db.commit()
    db.refresh(unit)
    return unit


@router.delete("/units/{unit_id}")
def delete_unit(unit_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    unit = db.query(HotelInventoryUnit).filter(HotelInventoryUnit.id == unit_id).first()
    if not unit:
        raise HTTPException(status_code=404, detail="Unit not found")
    _verify_property(db, unit.property_id, current_user)
    db.delete(unit)
    db.commit()
    return {"status": "Deleted", "id": str(unit_id)}


@router.get("/categories")
def list_categories(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, property_id, current_user)
    _ensure_default_categories(db, property_id, _tenant_id(prop, current_user))
    return db.query(HotelInventoryCategory).filter(HotelInventoryCategory.property_id == property_id).order_by(HotelInventoryCategory.name.asc()).all()


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def create_category(payload: CategoryCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    cat = HotelInventoryCategory(tenant_id=_tenant_id(prop, current_user), **payload.model_dump())
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


@router.delete("/categories/{category_id}")
def delete_category(category_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    cat = db.query(HotelInventoryCategory).filter(HotelInventoryCategory.id == category_id).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    _verify_property(db, cat.property_id, current_user)
    db.delete(cat)
    db.commit()
    return {"status": "Deleted", "id": str(category_id)}


# --- 4. Item Master ---
@router.get("/items")
def list_items(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    store_id: Optional[UUID] = None,
    category: Optional[str] = None,
    q: Optional[str] = None,
    low_stock_only: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    query = db.query(HotelInventoryItem).filter(HotelInventoryItem.property_id == property_id)
    query = _filter_items_by_building(query, db, property_id, eff_b_id)
    if store_id:
        query = query.filter(HotelInventoryItem.store_id == store_id)
    if category:
        query = query.filter(func.lower(HotelInventoryItem.category) == category.strip().lower())
    if q and q.strip():
        pat = f"%{q.strip()}%"
        query = query.filter(or_(HotelInventoryItem.name.ilike(pat), HotelInventoryItem.item_code.ilike(pat), HotelInventoryItem.category.ilike(pat)))
    if low_stock_only:
        query = query.filter(HotelInventoryItem.current_stock <= HotelInventoryItem.min_stock_alert)
    items = query.order_by(HotelInventoryItem.created_at.desc()).all()
    smap = _store_map(db, property_id)
    bmap = _building_map(db, property_id)
    vmap = _vendor_map(db, property_id)
    return [_serialize_item(it, smap, bmap, vmap) for it in items]


@router.post("/items", status_code=status.HTTP_201_CREATED)
def create_item(payload: InventoryItemCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    store_name = payload.store_name or "Main Store"
    if payload.store_id:
        st = db.query(HotelInventoryStore).filter(HotelInventoryStore.id == payload.store_id).first()
        if not st:
            raise HTTPException(status_code=404, detail="Store not found")
        assert_building_access(db, current_user, st.building_id)
        store_name = st.name
    item = HotelInventoryItem(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        building_id=eff_b_id,
        store_id=payload.store_id,
        vendor_id=payload.vendor_id,
        store_name=store_name,
        department=payload.department,
        item_code=payload.item_code or f"ITM-{uuid.uuid4().hex[:6].upper()}",
        name=payload.name,
        category=payload.category,
        unit=payload.unit,
        current_stock=payload.current_stock,
        min_stock_alert=payload.min_stock,
        reorder_qty=payload.reorder_qty,
        unit_cost=payload.unit_cost,
        hsn_code=payload.hsn_code,
        gst_rate=payload.gst_rate,
        storage_location=payload.storage_location,
        photo_url=payload.photo_url,
        notes=payload.notes,
        batch_number=payload.batch_number,
        expiry_date=payload.expiry_date,
        is_active=payload.is_active,
    )
    db.add(item)
    db.flush()
    if (payload.batch_number or payload.expiry_date) and payload.current_stock > 0:
        db.add(HotelInventoryBatch(
            tenant_id=_tenant_id(prop, current_user),
            property_id=payload.property_id,
            item_id=item.id,
            store_id=payload.store_id,
            batch_number=payload.batch_number or item.item_code,
            quantity=payload.current_stock,
            unit_cost=payload.unit_cost,
            expiry_date=payload.expiry_date,
            received_date=date.today(),
        ))
    db.commit()
    db.refresh(item)
    return _serialize_item(item, _store_map(db, payload.property_id), _building_map(db, payload.property_id), _vendor_map(db, payload.property_id))


@router.patch("/items/{item_id}")
def update_item(item_id: UUID, payload: InventoryItemUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    _verify_property(db, item.property_id, current_user)
    assert_building_access(db, current_user, item.building_id)
    data = payload.model_dump(exclude_unset=True)
    if "min_stock" in data:
        item.min_stock_alert = data.pop("min_stock")
    if "store_id" in data and data["store_id"]:
        st = db.query(HotelInventoryStore).filter(HotelInventoryStore.id == data["store_id"]).first()
        if st:
            item.store_name = st.name
    for k, v in data.items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    return _serialize_item(item, _store_map(db, item.property_id), _building_map(db, item.property_id), _vendor_map(db, item.property_id))


@router.post("/items/{item_id}/photo")
async def upload_item_photo(
    item_id: UUID,
    file: UploadFile = File(..., description="Item photo (.jpg, .jpeg, .png, .webp)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    _verify_property(db, item.property_id, current_user)
    assert_building_access(db, current_user, item.building_id)

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise HTTPException(status_code=400, detail="Invalid file type. Allowed: .jpg, .jpeg, .png, .webp")

    upload_dir = os.path.join("uploads", "inventory", "items", str(item_id))
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"item_{uuid.uuid4().hex[:8]}{ext}"
    file_path = os.path.join(upload_dir, filename)
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    item.photo_url = f"/uploads/inventory/items/{item_id}/{filename}"
    db.commit()
    db.refresh(item)
    return _serialize_item(item, _store_map(db, item.property_id), _building_map(db, item.property_id), _vendor_map(db, item.property_id))


@router.delete("/items/{item_id}")
def delete_item(item_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    _verify_property(db, item.property_id, current_user)
    assert_building_access(db, current_user, item.building_id)
    db.delete(item)
    db.commit()
    return {"status": "Deleted", "id": str(item_id)}


# --- 5. Stock In / Out ---
@router.get("/stock-movements")
def list_stock_movements(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    store_id: Optional[UUID] = None,
    item_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelStockLedger).filter(HotelStockLedger.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelStockLedger.store_id.in_(_building_store_ids(db, property_id, eff_b_id)))
    if store_id:
        q = q.filter(HotelStockLedger.store_id == store_id)
    if item_id:
        q = q.filter(HotelStockLedger.item_id == item_id)
    return q.order_by(HotelStockLedger.created_at.desc()).limit(200).all()


@router.post("/stock-movements", status_code=status.HTTP_201_CREATED)
def record_stock_movement(payload: StockMovementCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == payload.item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    assert_building_access(db, current_user, item.building_id)

    if payload.movement_type == "IN":
        item.current_stock = Decimal(str(item.current_stock or 0)) + payload.quantity
        if payload.unit_cost is not None:
            item.unit_cost = payload.unit_cost
    else:
        curr = Decimal(str(item.current_stock or 0))
        if curr < payload.quantity:
            raise HTTPException(status_code=400, detail=f"Insufficient stock for {item.name} (available: {curr})")
        item.current_stock = curr - payload.quantity

    ledger = HotelStockLedger(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        store_id=payload.store_id or item.store_id,
        item_id=item.id,
        movement_type=payload.movement_type,
        quantity=payload.quantity,
        unit_cost=payload.unit_cost or item.unit_cost,
        reference=payload.reference_no,
        reference_no=payload.reference_no,
        department=payload.department,
        notes=payload.notes,
        performed_by=current_user.id,
    )
    db.add(ledger)
    db.commit()
    db.refresh(ledger)
    return {
        "id": str(ledger.id),
        "item_id": str(item.id),
        "movement_type": ledger.movement_type,
        "quantity": float(ledger.quantity),
        "current_stock": float(item.current_stock),
        "created_at": ledger.created_at.isoformat() if ledger.created_at else None,
    }


# --- 6. Inter-Store Transfers & Inter-Building Requests ---
def _serialize_transfer(
    t: HotelInventoryTransfer,
    smap: dict[UUID, str],
    bmap: dict[UUID, str],
    imap: dict[UUID, str],
) -> dict:
    return {
        "id": str(t.id),
        "property_id": str(t.property_id),
        "item_id": str(t.item_id),
        "item_name": imap.get(t.item_id),
        "from_store_id": str(t.from_store_id),
        "from_store_name": smap.get(t.from_store_id),
        "to_store_id": str(t.to_store_id),
        "to_store_name": smap.get(t.to_store_id),
        "transfer_type": t.transfer_type or "InterDepartment",
        "request_type": t.request_type or "Transfer",
        "from_building_id": str(t.from_building_id) if t.from_building_id else None,
        "from_building_name": bmap.get(t.from_building_id) if t.from_building_id else None,
        "to_building_id": str(t.to_building_id) if t.to_building_id else None,
        "to_building_name": bmap.get(t.to_building_id) if t.to_building_id else None,
        "transport_staff_id": str(t.transport_staff_id) if t.transport_staff_id else None,
        "transport_person_name": t.transport_person_name,
        "transport_person_phone": t.transport_person_phone,
        "vehicle_no": t.vehicle_no,
        "status": t.status or "Received",
        "quantity": float(t.quantity or 0),
        "notes": t.notes,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _execute_transfer_stock_movement(db: Session, t: HotelInventoryTransfer, prop: HotelProperty, current_user: User) -> None:
    src_item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == t.item_id).with_for_update().first()
    if not src_item:
        raise HTTPException(status_code=404, detail="Source inventory item not found")
    src_stock = Decimal(str(src_item.current_stock or 0))
    qty = Decimal(str(t.quantity))
    if src_stock < qty:
        raise HTTPException(status_code=400, detail=f"Insufficient stock in source store (available: {src_stock})")

    to_store = db.query(HotelInventoryStore).filter(HotelInventoryStore.id == t.to_store_id).first()
    if not to_store:
        raise HTTPException(status_code=404, detail="Destination store not found")

    src_item.current_stock = src_stock - qty
    dest_q = db.query(HotelInventoryItem).filter(
        HotelInventoryItem.property_id == t.property_id,
        HotelInventoryItem.store_id == t.to_store_id,
        HotelInventoryItem.name == src_item.name,
    )
    if t.to_building_id is not None:
        dest_q = dest_q.filter(HotelInventoryItem.building_id == t.to_building_id)
    dest_item = dest_q.with_for_update().first()
    if dest_item:
        dest_item.current_stock = Decimal(str(dest_item.current_stock or 0)) + qty
    else:
        dest_item = HotelInventoryItem(
            tenant_id=_tenant_id(prop, current_user),
            property_id=t.property_id,
            building_id=t.to_building_id or to_store.building_id,
            store_id=to_store.id,
            store_name=to_store.name,
            department=to_store.department,
            item_code=src_item.item_code,
            name=src_item.name,
            category=src_item.category,
            unit=src_item.unit,
            current_stock=qty,
            min_stock_alert=src_item.min_stock_alert,
            reorder_qty=src_item.reorder_qty,
            unit_cost=src_item.unit_cost,
            hsn_code=src_item.hsn_code,
            gst_rate=src_item.gst_rate,
        )
        db.add(dest_item)
        db.flush()

    db.add(HotelStockLedger(
        tenant_id=_tenant_id(prop, current_user),
        property_id=t.property_id,
        store_id=t.from_store_id,
        item_id=src_item.id,
        movement_type="Transfer",
        quantity=-qty,
        notes=t.notes,
        performed_by=current_user.id,
    ))
    db.add(HotelStockLedger(
        tenant_id=_tenant_id(prop, current_user),
        property_id=t.property_id,
        store_id=t.to_store_id,
        item_id=dest_item.id,
        movement_type="Transfer",
        quantity=qty,
        notes=t.notes,
        performed_by=current_user.id,
    ))


@router.get("/transfers")
def list_transfers(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryTransfer).filter(HotelInventoryTransfer.property_id == property_id)
    if eff_b_id:
        q = q.filter(or_(HotelInventoryTransfer.from_building_id == eff_b_id, HotelInventoryTransfer.to_building_id == eff_b_id))
    rows = q.order_by(HotelInventoryTransfer.created_at.desc()).all()
    smap = _store_map(db, property_id)
    bmap = _building_map(db, property_id)
    imap = {it.id: it.name for it in db.query(HotelInventoryItem.id, HotelInventoryItem.name).filter(HotelInventoryItem.property_id == property_id).all()}
    return [_serialize_transfer(t, smap, bmap, imap) for t in rows]


@router.post("/transfers", status_code=status.HTTP_201_CREATED)
def create_transfer(payload: StockTransferCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    is_cross_building_same_store = (
        payload.transfer_type == "InterBuilding"
        and payload.from_building_id is not None
        and payload.to_building_id is not None
        and payload.from_building_id != payload.to_building_id
    )
    if payload.from_store_id == payload.to_store_id and not is_cross_building_same_store:
        raise HTTPException(status_code=400, detail="Source and destination stores must be different")

    if payload.status:
        final_status = payload.status
    elif payload.request_type == "Request":
        final_status = "Requested"
    elif payload.transfer_type == "InterBuilding":
        final_status = "Initiated"
    else:
        final_status = "Received"
    transfer = HotelInventoryTransfer(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        item_id=payload.item_id,
        from_store_id=payload.from_store_id,
        to_store_id=payload.to_store_id,
        transfer_type=payload.transfer_type,
        request_type=payload.request_type,
        from_building_id=payload.from_building_id,
        to_building_id=payload.to_building_id,
        transport_staff_id=payload.transport_staff_id,
        transport_person_name=payload.transport_person_name,
        transport_person_phone=payload.transport_person_phone,
        vehicle_no=payload.vehicle_no,
        status=final_status,
        quantity=payload.quantity,
        notes=payload.notes,
        performed_by=current_user.id,
    )
    db.add(transfer)
    db.flush()

    if final_status == "Received":
        _execute_transfer_stock_movement(db, transfer, prop, current_user)

    db.commit()
    db.refresh(transfer)
    smap = _store_map(db, payload.property_id)
    bmap = _building_map(db, payload.property_id)
    imap = {it.id: it.name for it in db.query(HotelInventoryItem.id, HotelInventoryItem.name).filter(HotelInventoryItem.id == transfer.item_id).all()}
    return _serialize_transfer(transfer, smap, bmap, imap)


@router.patch("/transfers/{transfer_id}/status")
def update_transfer_status(
    transfer_id: UUID,
    payload: StockTransferStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    transfer = db.query(HotelInventoryTransfer).filter(HotelInventoryTransfer.id == transfer_id).first()
    if not transfer:
        raise HTTPException(status_code=404, detail="Stock transfer not found")
    prop = _verify_property(db, transfer.property_id, current_user)
    assigned = get_user_assigned_building_id(db, current_user)
    if assigned is not None and assigned not in (transfer.from_building_id, transfer.to_building_id):
        raise HTTPException(status_code=403, detail="Access forbidden: transfer does not belong to your assigned building")

    prev_status = transfer.status
    transfer.status = payload.status
    if payload.transport_staff_id is not None:
        transfer.transport_staff_id = payload.transport_staff_id
    if payload.transport_person_name is not None:
        transfer.transport_person_name = payload.transport_person_name
    if payload.transport_person_phone is not None:
        transfer.transport_person_phone = payload.transport_person_phone
    if payload.vehicle_no is not None:
        transfer.vehicle_no = payload.vehicle_no
    if payload.notes is not None:
        transfer.notes = payload.notes

    if payload.status == "Received" and prev_status != "Received":
        _execute_transfer_stock_movement(db, transfer, prop, current_user)

    db.commit()
    db.refresh(transfer)
    smap = _store_map(db, transfer.property_id)
    bmap = _building_map(db, transfer.property_id)
    imap = {it.id: it.name for it in db.query(HotelInventoryItem.id, HotelInventoryItem.name).filter(HotelInventoryItem.id == transfer.item_id).all()}
    return _serialize_transfer(transfer, smap, bmap, imap)


# --- 7. Stock Adjustments ---
@router.get("/adjustments")
def list_adjustments(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryAdjustment).filter(HotelInventoryAdjustment.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelInventoryAdjustment.store_id.in_(_building_store_ids(db, property_id, eff_b_id)))
    return q.order_by(HotelInventoryAdjustment.created_at.desc()).all()


@router.post("/adjustments", status_code=status.HTTP_201_CREATED)
def create_adjustment(payload: StockAdjustmentCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == payload.item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    assert_building_access(db, current_user, item.building_id)

    prev = Decimal(str(item.current_stock or 0))
    variance = payload.adjusted_qty - prev
    item.current_stock = payload.adjusted_qty

    adj = HotelInventoryAdjustment(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        item_id=item.id,
        store_id=payload.store_id or item.store_id,
        previous_qty=prev,
        adjusted_qty=payload.adjusted_qty,
        variance=variance,
        reason=payload.reason,
        notes=payload.notes,
        performed_by=current_user.id,
    )
    db.add(adj)
    db.add(HotelStockLedger(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        store_id=payload.store_id or item.store_id,
        item_id=item.id,
        movement_type="Adjustment",
        quantity=variance,
        notes=f"{payload.reason}: {payload.notes or ''}".strip(),
        performed_by=current_user.id,
    ))
    db.commit()
    db.refresh(adj)
    return adj


# --- 8. Batch & Expiry Tracking ---
def _serialize_batch(
    b: HotelInventoryBatch,
    item_map: dict[UUID, HotelInventoryItem],
    smap: dict[UUID, str],
) -> dict:
    it = item_map.get(b.item_id)
    today = date.today()
    days_left = (b.expiry_date - today).days if b.expiry_date else None
    if days_left is not None and days_left < 0:
        b_status = "Expired"
    elif days_left is not None and days_left <= 30:
        b_status = "Expiring Soon"
    else:
        b_status = "Valid"
    return {
        "id": str(b.id),
        "property_id": str(b.property_id),
        "item_id": str(b.item_id),
        "item_name": it.name if it else None,
        "item_code": it.item_code if it else None,
        "category": it.category if it else None,
        "unit": it.unit if it else None,
        "store_id": str(b.store_id) if b.store_id else None,
        "store_name": smap.get(b.store_id) if b.store_id else (it.store_name if it else None),
        "batch_number": b.batch_number,
        "quantity": float(b.quantity or 0),
        "unit_cost": float(b.unit_cost or 0),
        "expiry_date": b.expiry_date.isoformat() if b.expiry_date else None,
        "received_date": b.received_date.isoformat() if b.received_date else None,
        "grn_id": str(b.grn_id) if b.grn_id else None,
        "grn_number": b.grn_number,
        "days_to_expiry": days_left,
        "is_expired": bool(days_left is not None and days_left < 0),
        "status": b_status,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


@router.get("/batches")
def list_batches(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    store_id: Optional[UUID] = None,
    expiring_within_days: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryBatch).filter(HotelInventoryBatch.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelInventoryBatch.store_id.in_(_building_store_ids(db, property_id, eff_b_id)))
    if store_id:
        q = q.filter(HotelInventoryBatch.store_id == store_id)
    if expiring_within_days is not None:
        cutoff = date.today() + timedelta(days=expiring_within_days)
        q = q.filter(HotelInventoryBatch.expiry_date.isnot(None), HotelInventoryBatch.expiry_date <= cutoff)
    batches = q.order_by(HotelInventoryBatch.expiry_date.asc().nullslast(), HotelInventoryBatch.created_at.desc()).all()
    item_ids = {b.item_id for b in batches}
    imap = {it.id: it for it in db.query(HotelInventoryItem).filter(HotelInventoryItem.id.in_(item_ids)).all()} if item_ids else {}
    smap = _store_map(db, property_id)
    return [_serialize_batch(b, imap, smap) for b in batches]


@router.post("/batches", status_code=status.HTTP_201_CREATED)
def create_batch(payload: BatchCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == payload.item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    batch = HotelInventoryBatch(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        item_id=payload.item_id,
        store_id=payload.store_id or item.store_id,
        batch_number=payload.batch_number,
        quantity=payload.quantity,
        unit_cost=payload.unit_cost,
        expiry_date=payload.expiry_date,
        received_date=payload.received_date or date.today(),
    )
    db.add(batch)
    if not item.batch_number:
        item.batch_number = payload.batch_number
    if payload.expiry_date and not item.expiry_date:
        item.expiry_date = payload.expiry_date
    db.commit()
    db.refresh(batch)
    return _serialize_batch(batch, {item.id: item}, _store_map(db, payload.property_id))


# --- 9. Low Stock Alerts ---
@router.get("/alerts/low-stock")
def list_low_stock_alerts(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    store_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryItem).filter(
        HotelInventoryItem.property_id == property_id,
        HotelInventoryItem.current_stock <= HotelInventoryItem.min_stock_alert,
    )
    q = _filter_items_by_building(q, db, property_id, eff_b_id)
    if store_id:
        q = q.filter(HotelInventoryItem.store_id == store_id)
    items = q.order_by(HotelInventoryItem.current_stock.asc()).all()
    return [_serialize_item(it, _store_map(db, property_id)) for it in items]


# --- 10. Wastage Tracking ---
def _serialize_wastage(
    w: HotelInventoryWastage,
    item_map: dict[UUID, HotelInventoryItem],
    smap: dict[UUID, str],
) -> dict:
    it = item_map.get(w.item_id)
    return {
        "id": str(w.id),
        "property_id": str(w.property_id),
        "item_id": str(w.item_id),
        "item_name": it.name if it else None,
        "item_code": it.item_code if it else None,
        "unit": it.unit if it else None,
        "store_id": str(w.store_id) if w.store_id else None,
        "store_name": smap.get(w.store_id) if w.store_id else (it.store_name if it else None),
        "batch_id": str(w.batch_id) if w.batch_id else None,
        "batch_number": w.batch_number,
        "quantity": float(w.quantity or 0),
        "reason": w.reason,
        "wastage_cost": float(w.wastage_cost or 0),
        "reported_by": w.reported_by,
        "notes": w.notes,
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


@router.get("/wastage")
def list_wastage(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryWastage).filter(HotelInventoryWastage.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelInventoryWastage.store_id.in_(_building_store_ids(db, property_id, eff_b_id)))
    rows = q.order_by(HotelInventoryWastage.created_at.desc()).all()
    item_ids = {w.item_id for w in rows}
    imap = {it.id: it for it in db.query(HotelInventoryItem).filter(HotelInventoryItem.id.in_(item_ids)).all()} if item_ids else {}
    smap = _store_map(db, property_id)
    return [_serialize_wastage(w, imap, smap) for w in rows]


@router.post("/wastage", status_code=status.HTTP_201_CREATED)
def record_wastage(payload: WastageCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == payload.item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    assert_building_access(db, current_user, item.building_id)
    curr = Decimal(str(item.current_stock or 0))
    if curr < payload.quantity:
        raise HTTPException(status_code=400, detail=f"Insufficient stock for wastage deduction (available: {curr})")
    item.current_stock = curr - payload.quantity

    batch_num = payload.batch_number
    if payload.batch_id:
        batch = db.query(HotelInventoryBatch).filter(HotelInventoryBatch.id == payload.batch_id).with_for_update().first()
        if batch:
            batch.quantity = max(Decimal("0"), Decimal(str(batch.quantity or 0)) - payload.quantity)
            batch_num = batch_num or batch.batch_number

    computed_cost = (
        payload.wastage_cost
        if payload.wastage_cost is not None and payload.wastage_cost > 0
        else round(payload.quantity * Decimal(str(item.unit_cost or 0)), 2)
    )

    w = HotelInventoryWastage(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        item_id=item.id,
        store_id=payload.store_id or item.store_id,
        batch_id=payload.batch_id,
        batch_number=batch_num or item.batch_number,
        quantity=payload.quantity,
        reason=payload.reason,
        wastage_cost=computed_cost,
        reported_by=payload.reported_by,
        notes=payload.notes,
    )
    db.add(w)
    db.add(HotelStockLedger(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        store_id=payload.store_id or item.store_id,
        item_id=item.id,
        movement_type="Wastage",
        quantity=-payload.quantity,
        unit_cost=item.unit_cost,
        notes=payload.reason,
        performed_by=current_user.id,
    ))
    db.commit()
    db.refresh(w)
    return _serialize_wastage(w, {item.id: item}, _store_map(db, payload.property_id))


# --- 11. Physical Stock Audit ---
@router.get("/audits")
def list_audits(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryAudit).filter(HotelInventoryAudit.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelInventoryAudit.store_id.in_(_building_store_ids(db, property_id, eff_b_id)))
    return q.order_by(HotelInventoryAudit.created_at.desc()).all()


@router.post("/audits", status_code=status.HTTP_201_CREATED)
def create_audit(payload: StockAuditCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    serialized_items = []
    for entry in payload.items:
        variance = entry.variance if entry.variance is not None else (entry.physical_qty - entry.system_qty)
        serialized_items.append({
            "item_id": str(entry.item_id),
            "system_qty": float(entry.system_qty),
            "physical_qty": float(entry.physical_qty),
            "variance": float(variance),
            "notes": entry.notes,
        })
        if payload.auto_adjust:
            item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == entry.item_id).with_for_update().first()
            if item:
                item.current_stock = entry.physical_qty
                db.add(HotelStockLedger(
                    tenant_id=_tenant_id(prop, current_user),
                    property_id=payload.property_id,
                    store_id=payload.store_id or item.store_id,
                    item_id=item.id,
                    movement_type="Audit",
                    quantity=variance,
                    notes=entry.notes or "Physical audit auto-adjust",
                    performed_by=current_user.id,
                ))

    audit = HotelInventoryAudit(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        store_id=payload.store_id,
        audit_date=payload.audit_date or date.today(),
        items=serialized_items,
        auto_adjust=payload.auto_adjust,
        performed_by=current_user.id,
    )
    db.add(audit)
    db.commit()
    db.refresh(audit)
    return audit


# --- 12. Stock Valuation ---
@router.get("/valuation")
def get_stock_valuation(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    store_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryItem).filter(HotelInventoryItem.property_id == property_id)
    q = _filter_items_by_building(q, db, property_id, eff_b_id)
    if store_id:
        q = q.filter(HotelInventoryItem.store_id == store_id)
    items = q.all()
    smap = _store_map(db, property_id)

    total_val = Decimal("0.00")
    by_store: dict[str, dict] = {}
    by_category: dict[str, dict] = {}
    for it in items:
        stock = Decimal(str(it.current_stock or 0))
        cost = Decimal(str(it.unit_cost or 0))
        val = stock * cost
        total_val += val

        sname = smap.get(it.store_id, it.store_name or "Main Store") if it.store_id else (it.store_name or "Main Store")
        s_key = str(it.store_id) if it.store_id else sname
        if s_key not in by_store:
            by_store[s_key] = {"store_id": str(it.store_id) if it.store_id else None, "store_name": sname, "item_count": 0, "valuation": 0.0}
        by_store[s_key]["item_count"] += 1
        by_store[s_key]["valuation"] = round(by_store[s_key]["valuation"] + float(val), 2)

        cat = it.category or "Uncategorized"
        if cat not in by_category:
            by_category[cat] = {"category": cat, "item_count": 0, "valuation": 0.0}
        by_category[cat]["item_count"] += 1
        by_category[cat]["valuation"] = round(by_category[cat]["valuation"] + float(val), 2)

    return {
        "total_valuation": float(round(total_val, 2)),
        "by_store": list(by_store.values()),
        "by_category": list(by_category.values()),
    }


# --- 13. Department-Wise Consumption ---
@router.get("/consumption")
def list_consumption(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    store_id: Optional[UUID] = None,
    department: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelInventoryConsumption).filter(HotelInventoryConsumption.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelInventoryConsumption.store_id.in_(_building_store_ids(db, property_id, eff_b_id)))
    if store_id:
        q = q.filter(HotelInventoryConsumption.store_id == store_id)
    if department:
        q = q.filter(func.lower(HotelInventoryConsumption.department) == department.strip().lower())
    return q.order_by(HotelInventoryConsumption.created_at.desc()).all()


@router.post("/consumption", status_code=status.HTTP_201_CREATED)
def record_consumption(payload: ConsumptionCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == payload.item_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    assert_building_access(db, current_user, item.building_id)
    curr = Decimal(str(item.current_stock or 0))
    if curr < payload.quantity:
        raise HTTPException(status_code=400, detail=f"Insufficient stock for consumption (available: {curr})")
    item.current_stock = curr - payload.quantity

    c = HotelInventoryConsumption(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        store_id=payload.store_id or item.store_id,
        item_id=item.id,
        department=payload.department,
        quantity=payload.quantity,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id,
        notes=payload.notes,
        performed_by=current_user.id,
    )
    db.add(c)
    db.add(HotelStockLedger(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        store_id=payload.store_id or item.store_id,
        item_id=item.id,
        movement_type="Consumption",
        quantity=-payload.quantity,
        department=payload.department,
        reference_no=payload.reference_id,
        notes=payload.notes,
        performed_by=current_user.id,
    ))
    db.commit()
    db.refresh(c)
    return c
