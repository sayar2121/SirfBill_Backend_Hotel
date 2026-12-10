import base64
import os
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status, File, UploadFile, Form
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
    HotelFloor,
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
    FloorCreate,
    FloorUpdate,
    FloorResponse,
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


@router.get("/properties")
def list_properties(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """List all properties for the current tenant"""
    props = db.query(HotelProperty).filter(
        HotelProperty.tenant_id == current_user.tenant_id
    ).all()
    
    result = []
    for prop in props:
        admin = db.query(User).filter(
            User.outlet_id == prop.id,
            User.role == "hotel_admin"
        ).first()
        
        result.append({
            "id": prop.id,
            "name": prop.name,
            "code": prop.code,
            "address": prop.address,
            "city": prop.city,
            "state": prop.state,
            "phone": prop.phone,
            "email": prop.email,
            "is_active": prop.is_active,
            "created_at": prop.created_at,
            "admin_login_id": admin.phone if admin else None,
        })
    
    return result


@router.get("/debug/auth")
def debug_auth(current_user: User = Depends(get_current_user)):
    """Debug endpoint to verify authentication"""
    return {
        "authenticated": True,
        "user_id": str(current_user.id),
        "role": current_user.role,
        "name": current_user.name,
        "phone": current_user.phone,
        "tenant_id": str(current_user.tenant_id) if current_user.tenant_id else None,
        "outlet_id": str(current_user.outlet_id) if current_user.outlet_id else None,
    }


@router.post("/buildings", status_code=status.HTTP_201_CREATED)
def create_building(payload: BuildingCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    print(f"DEBUG: Building creation by user {current_user.id} ({current_user.role}) for property {current_user.outlet_id}")
    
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


def _save_license_file(file: UploadFile, building_id: UUID, license_type: str) -> str:
    """Save license file to uploads/licenses/ folder"""
    # Create directory
    upload_dir = f"uploads/licenses/{building_id}"
    os.makedirs(upload_dir, exist_ok=True)
    
    # Validate file type
    allowed_extensions = {'.pdf', '.jpg', '.jpeg', '.png', '.tiff', '.tif'}
    file_ext = os.path.splitext(file.filename)[1].lower()
    if file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid file type for {license_type}. Allowed: PDF, JPG, PNG, TIFF"
        )
    
    # Generate unique filename
    filename = f"{license_type}_{uuid.uuid4().hex[:8]}{file_ext}"
    file_path = os.path.join(upload_dir, filename)
    
    # Save file
    with open(file_path, "wb") as buffer:
        content = file.file.read()
        buffer.write(content)
    
    # Return relative path for storage
    return f"/uploads/licenses/{building_id}/{filename}"


def _save_room_category_photos(files: list[UploadFile], property_id: UUID, category_id: UUID) -> list[str]:
    """Save room category photos to uploads/room_categories/ folder"""
    # Create directory
    upload_dir = f"uploads/room_categories/{property_id}/{category_id}"
    os.makedirs(upload_dir, exist_ok=True)
    
    saved_paths = []
    allowed_extensions = {'.jpg', '.jpeg', '.png', '.webp'}
    
    for file in files:
        if not file or not file.filename:
            continue
            
        # Validate file type
        file_ext = os.path.splitext(file.filename)[1].lower()
        if file_ext not in allowed_extensions:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid file type for room category photo. Allowed: JPG, PNG, WebP"
            )
        
        # Generate unique filename
        filename = f"photo_{uuid.uuid4().hex[:8]}{file_ext}"
        file_path = os.path.join(upload_dir, filename)
        
        # Save file
        with open(file_path, "wb") as buffer:
            content = file.file.read()
            buffer.write(content)
        
        # Return relative path for storage
        saved_paths.append(f"/uploads/room_categories/{property_id}/{category_id}/{filename}")
    
    return saved_paths


@router.post("/buildings/{building_id}/licenses", status_code=status.HTTP_201_CREATED)
async def upload_building_licenses(
    building_id: UUID,
    trade_licence: Optional[UploadFile] = File(None, description="Trade License (PDF/Image) - alphanumeric license number"),
    gst_certificate: Optional[UploadFile] = File(None, description="GST Certificate (PDF/Image) - alphanumeric GST number"),
    fire_licence: Optional[UploadFile] = File(None, description="Fire License (PDF/Image) - alphanumeric license number"),
    trade_licence_no: Optional[str] = Form(None, description="Trade license number (alphanumeric)"),
    gst_no: Optional[str] = Form(None, description="GST number (alphanumeric)"),
    fire_licence_no: Optional[str] = Form(None, description="Fire license number (alphanumeric)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload license documents for a building"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    updates = {}
    
    # Save trade licence
    if trade_licence:
        file_path = _save_license_file(trade_licence, building_id, "trade_licence")
        updates["trade_licence_file"] = file_path
    
    # Save GST certificate
    if gst_certificate:
        file_path = _save_license_file(gst_certificate, building_id, "gst_certificate")
        updates["gst_certificate_file"] = file_path
    
    # Save fire licence
    if fire_licence:
        file_path = _save_license_file(fire_licence, building_id, "fire_licence")
        updates["fire_licence_file"] = file_path
    
    # Update license numbers if provided (all alphanumeric)
    if trade_licence_no is not None:
        updates["trade_licence_no"] = trade_licence_no
    
    if gst_no is not None:
        updates["gst_no"] = gst_no
    
    if fire_licence_no is not None:
        updates["fire_licence_no"] = fire_licence_no
    
    # Apply updates
    for key, value in updates.items():
        setattr(building, key, value)
    
    db.commit()
    db.refresh(building)
    
    return {
        "building_id": building_id,
        "trade_licence_file": building.trade_licence_file,
        "gst_certificate_file": building.gst_certificate_file,
        "fire_licence_file": building.fire_licence_file,
        "trade_licence_no": building.trade_licence_no,
        "gst_no": building.gst_no,
        "fire_licence_no": building.fire_licence_no,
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
            "total_floors": b.total_floors,
            "is_main": b.is_main,
        })

    # Get all rooms for this property (since DB doesn't have building_id in hotel_rooms)
    rooms = db.query(HotelRoom).filter(HotelRoom.property_id == property_id).all()
    rooms_data = []
    for r in rooms:
        rooms_data.append({
            "id": r.id,
            "room_number": r.room_number,
            "floor_id": r.floor_id,
            "category_id": r.category_id,
            "bed_config": r.bed_config,
            "status": r.status,
            "is_active": r.is_active,
        })

    return {
        "property": prop,
        "buildings": buildings_data,
        "rooms": rooms_data,
    }


# ============================================================
# Floor Management
# ============================================================

@router.post("/floors", status_code=status.HTTP_201_CREATED)
async def create_floor(
    tenant_id: UUID = Form(...),
    property_id: UUID = Form(...),
    building_id: UUID = Form(...),
    floor_number: int = Form(...),
    name: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a floor within a building"""
    
    # Verify tenant access
    if current_user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this tenant")
    
    # Verify property exists and belongs to tenant
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == property_id,
        HotelProperty.tenant_id == tenant_id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    # Verify building exists and belongs to property & tenant
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.property_id == property_id,
        HotelBuilding.tenant_id == tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Check for duplicate floor number in same building
    existing = db.query(HotelFloor).filter(
        HotelFloor.building_id == building_id,
        HotelFloor.floor_number == floor_number,
        HotelFloor.tenant_id == tenant_id
    ).first()
    if existing:
        raise HTTPException(
            status_code=400, 
            detail=f"Floor {floor_number} already exists in this building"
        )
    
    floor = HotelFloor(
        tenant_id=tenant_id,
        property_id=property_id,
        building_id=building_id,
        floor_number=floor_number,
        name=name,
        description=description,
    )
    db.add(floor)
    db.commit()
    db.refresh(floor)
    return floor


@router.get("/floors", response_model=List[FloorResponse])
def list_floors(
    building_id: UUID = Query(..., description="Building ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all floors for a building"""
    
    # Verify building access
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    floors = db.query(HotelFloor).filter(
        HotelFloor.building_id == building_id,
        HotelFloor.tenant_id == current_user.tenant_id
    ).order_by(HotelFloor.floor_number).all()
    
    return floors


@router.get("/floors/{floor_id}", response_model=FloorResponse)
def get_floor(
    floor_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get floor by ID"""
    floor = db.query(HotelFloor).filter(
        HotelFloor.id == floor_id,
        HotelFloor.tenant_id == current_user.tenant_id
    ).first()
    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")
    return floor


@router.patch("/floors/{floor_id}", response_model=FloorResponse)
def update_floor(
    floor_id: UUID,
    floor_data: FloorUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update floor"""
    floor = db.query(HotelFloor).filter(
        HotelFloor.id == floor_id,
        HotelFloor.tenant_id == current_user.tenant_id
    ).first()
    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")
    
    update_data = floor_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(floor, field, value)
    
    floor.updated_at = get_current_time()
    db.commit()
    db.refresh(floor)
    return floor


@router.delete("/floors/{floor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_floor(
    floor_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete floor"""
    floor = db.query(HotelFloor).filter(
        HotelFloor.id == floor_id,
        HotelFloor.tenant_id == current_user.tenant_id
    ).first()
    if not floor:
        raise HTTPException(status_code=404, detail="Floor not found")
    
    # Check if floor has rooms
    rooms_count = db.query(HotelRoom).filter(HotelRoom.floor_id == floor_id).count()
    if rooms_count > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot delete floor with {rooms_count} rooms. Move or delete rooms first."
        )
    
    db.delete(floor)
    db.commit()
    return None


@router.post("/room-categories", status_code=status.HTTP_201_CREATED)
async def create_room_category(
    tenant_id: UUID = Form(...),
    property_id: UUID = Form(...),
    building_id: Optional[UUID] = Form(None),
    name: str = Form(...),
    base_price: Decimal = Form(...),
    max_adults: int = Form(2),
    max_children: int = Form(1),
    standard_occupancy: int = Form(2),
    extra_bed_charge: Decimal = Form(Decimal("0.00")),
    amenities: Optional[str] = Form(None),  # JSON string
    photos: Optional[list[UploadFile]] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create room category with optional photo uploads (building-level or property-level)"""
    
    # Verify tenant access
    if current_user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this tenant")
    
    # Verify property exists and belongs to tenant
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == property_id,
        HotelProperty.tenant_id == tenant_id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    # Verify building if provided
    if building_id:
        building = db.query(HotelBuilding).filter(
            HotelBuilding.id == building_id,
            HotelBuilding.property_id == property_id,
            HotelBuilding.tenant_id == tenant_id
        ).first()
        if not building:
            raise HTTPException(status_code=404, detail="Building not found")
    
    # Parse amenities JSON if provided
    amenities_list = []
    if amenities:
        import json
        try:
            amenities_list = json.loads(amenities)
        except json.JSONDecodeError:
            amenities_list = [a.strip().strip('"').strip("'") for a in amenities.strip("[]").split(",") if a.strip()]
    
    # Create category first to get ID
    cat = HotelRoomCategory(
        tenant_id=tenant_id,
        property_id=property_id,
        building_id=building_id,
        name=name,
        base_price=base_price,
        max_adults=max_adults,
        max_children=max_children,
        standard_occupancy=standard_occupancy,
        extra_bed_charge=extra_bed_charge,
        amenities=amenities_list,
        photos=[],  # Will update after photo upload
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    
    # Handle photo uploads
    if photos:
        photo_paths = _save_room_category_photos(photos, property_id, cat.id)
        cat.photos = photo_paths
        db.commit()
        db.refresh(cat)
    
    return cat


def _save_room_photos(files: list[UploadFile], property_id: UUID, room_id: UUID) -> list[str]:
    """Save room photos to uploads/rooms/ folder"""
    upload_dir = f"uploads/rooms/{property_id}/{room_id}"
    os.makedirs(upload_dir, exist_ok=True)
    
    saved_paths = []
    allowed_extensions = {'.jpg', '.jpeg', '.png', '.webp'}
    
    for file in files:
        if not file or not file.filename:
            continue
            
        file_ext = os.path.splitext(file.filename)[1].lower()
        if file_ext not in allowed_extensions:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid file type for room photo. Allowed: JPG, PNG, WebP"
            )
        
        filename = f"room_{uuid.uuid4().hex[:8]}{file_ext}"
        file_path = os.path.join(upload_dir, filename)
        
        with open(file_path, "wb") as buffer:
            content = file.file.read()
            buffer.write(content)
        
        saved_paths.append(f"/uploads/rooms/{property_id}/{room_id}/{filename}")
    
    return saved_paths


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
async def create_room(
    tenant_id: UUID = Form(...),
    property_id: UUID = Form(...),
    building_id: UUID = Form(...),
    floor_number: int = Form(1),
    floor_id: UUID = Form(...),
    category_id: UUID = Form(...),
    room_number: str = Form(...),
    bed_config: str = Form("Queen"),
    amenities: Optional[str] = Form(None),  # JSON string array
    photos: Optional[list[UploadFile]] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create room with category, floor, building, photos, and amenities"""
    
    # Verify tenant access
    if current_user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this tenant")
    
    # Verify property exists and belongs to tenant
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == property_id,
        HotelProperty.tenant_id == tenant_id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    # Verify building exists and belongs to property & tenant
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.property_id == property_id,
        HotelBuilding.tenant_id == tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify category exists and belongs to tenant (and optionally building)
    cat = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.id == category_id,
        HotelRoomCategory.tenant_id == tenant_id,
        HotelRoomCategory.property_id == property_id
    ).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Room category not found")
    
    # If category is building-specific, verify it matches the building
    if cat.building_id and cat.building_id != building_id:
        raise HTTPException(status_code=400, detail="Category belongs to a different building")
    
    # Parse amenities JSON if provided
    amenities_list = []
    if amenities:
        import json
        try:
            amenities_list = json.loads(amenities)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid amenities JSON")
    
    # Check for duplicate room number within same building + floor
    existing = db.query(HotelRoom).filter(
        HotelRoom.building_id == building_id,
        HotelRoom.floor_number == floor_number,
        HotelRoom.room_number == room_number,
        HotelRoom.tenant_id == tenant_id
    ).first()
    if existing:
        raise HTTPException(
            status_code=400, 
            detail=f"Room {room_number} already exists on floor {floor_number} in this building"
        )
    
    # Create room
    room = HotelRoom(
        tenant_id=tenant_id,
        property_id=property_id,
        building_id=building_id,
        floor_id=floor_id,
        floor_number=floor_number,
        category_id=category_id,
        room_number=room_number,
        bed_config=bed_config,
        amenities=amenities_list,
        photos=[],  # Will update after photo upload
    )
    db.add(room)
    db.commit()
    db.refresh(room)
    
    # Handle photo uploads
    if photos:
        photo_paths = _save_room_photos(photos, property_id, room.id)
        room.photos = photo_paths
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
