import base64
import os
import secrets
import string
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query, status, UploadFile, File, Form
from typing import Optional, List
from sqlalchemy import func
from sqlalchemy.orm import Session

from dependencies import get_current_user
from utils.timezone import get_current_time
from utils.hotel_pricing_helper import calculate_effective_rate, record_pricing_history, resolve_room_pricing
from utils.hotel_room_helper import effective_room_status, get_room_reservation_flags_map, mark_room_reserved_if_clean
from models.database import get_db
from models.user import User
from models.hotel_property import (
    HotelProperty,
    HotelBuilding,
    HotelRoomCategory,
    HotelRoom,
    HotelFloor,
    HotelPricingRule,
    HotelPricingHistory,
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
    PropertyUpdate,
    BuildingCreate,
    BuildingUpdate,
    RoomCategoryCreate,
    RoomCategoryResponse,
    RoomCreate,
    RoomResponse,
    RoomStatusUpdate,
    GuestCreate,
    GuestUpdate,
    GuestIDCreate,
    ReservationCreate,
    CheckInRequest,
    RoomTransferRequest,
    StayExtensionRequest,
    RestaurantRoomPostingRequest,
    CheckoutSettlementRequest,
    FolioItemCreate,
    FloorCreate,
    FloorUpdate,
    FloorResponse,
    AmenityCreate,
    AmenityUpdate,
    RoomCategoryUpdate,
    PricingRuleCreate,
    PricingRuleUpdate,
    PricingRuleResponse,
    PricingHistoryResponse,
)

router = APIRouter(prefix="/api/hotel", tags=["Hotel PMS"])


def _encrypt_sensitive(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("utf-8")


def _decrypt_sensitive(value: str) -> str:
    try:
        return base64.b64decode(value.encode("utf-8")).decode("utf-8")
    except:
        return value


def _guest_crm_metrics_map(db: Session, guest_ids: list) -> dict:
    """Batch-compute total_stays, total_spent, and last_stay_date for a list of guest IDs."""
    if not guest_ids:
        return {}
    metrics = {gid: {"total_stays": 0, "total_spent": 0.0, "last_stay_date": None} for gid in guest_ids}

    stay_rows = (
        db.query(
            HotelReservation.guest_id,
            func.count(HotelReservation.id),
            func.max(HotelReservation.check_in_date),
        )
        .filter(
            HotelReservation.guest_id.in_(guest_ids),
            HotelReservation.status.notin_(["Cancelled", "NoShow"]),
        )
        .group_by(HotelReservation.guest_id)
        .all()
    )
    for gid, cnt, last_dt in stay_rows:
        metrics[gid]["total_stays"] = int(cnt or 0)
        metrics[gid]["last_stay_date"] = str(last_dt) if last_dt else None

    spent_rows = (
        db.query(
            HotelFolio.guest_id,
            func.coalesce(func.sum(HotelFolio.total_payments), 0),
        )
        .filter(HotelFolio.guest_id.in_(guest_ids))
        .group_by(HotelFolio.guest_id)
        .all()
    )
    for gid, paid in spent_rows:
        metrics[gid]["total_spent"] = float(paid or 0)

    return metrics


def _get_guest_with_decrypted_docs(guest: HotelGuest, metrics: Optional[dict] = None, reservations: Optional[list] = None) -> dict:
    """Return guest data with decrypted document info and CRM metrics for display"""
    docs = []
    for doc in (guest.id_documents or []):
        docs.append({
            "id_type": doc.get("id_type"),
            "id_number": _decrypt_sensitive(doc.get("id_number_encrypted", "")) if doc.get("id_number_encrypted") else "",
            "document_url": _decrypt_sensitive(doc.get("document_url_encrypted", "")) if doc.get("document_url_encrypted") else None,
            "custom_details": doc.get("custom_details"),
            "cform_data": doc.get("cform_data", {}),
            "verified_by": doc.get("verified_by"),
            "verified_at": doc.get("verified_at"),
        })

    m = metrics or {"total_stays": 0, "total_spent": float(guest.total_spending or 0), "last_stay_date": None}
    total_spent = m["total_spent"] if m["total_spent"] > 0 else float(guest.total_spending or 0)

    result = {
        "id": guest.id,
        "tenant_id": guest.tenant_id,
        "property_id": guest.property_id,
        "guest_code": guest.guest_code,
        "full_name": guest.full_name,
        "phone": guest.phone,
        "email": guest.email,
        "address": guest.address,
        "country": guest.country,
        "category": guest.category,
        "preferences": guest.preferences or {},
        "id_documents": docs,
        "loyalty_points": guest.loyalty_points or 0,
        "total_spending": total_spent,
        "total_spent": total_spent,
        "total_stays": m["total_stays"],
        "last_stay_date": m["last_stay_date"],
        "outstanding_balance": float(guest.outstanding_balance or 0),
        "dob": str(guest.dob) if guest.dob else None,
        "anniversary": str(guest.anniversary) if guest.anniversary else None,
        "gender": guest.gender,
        "notes": guest.notes,
        "created_at": guest.created_at,
    }
    if reservations is not None:
        result["reservations"] = reservations
    return result


def _generate_property_code(name: str, db: Session) -> str:
    """
    Generate unique, professional property code from name.
    
    Strategy:
    1. Extract meaningful abbreviation from name (first letters of significant words)
    2. Skip common stop words (the, hotel, resort, etc.)
    3. Add 3-digit sequential number for uniqueness
    4. Format: ABC-001 (max 4 letters + hyphen + 3 digits)
    
    Examples:
    - "Grand Hotel" -> GH-001
    - "Taj Mahal Palace" -> TMP-001
    - "The Oberoi" -> OB-001
    - "ITC Grand Chola" -> IGC-001
    - "Holiday Inn Express" -> HIE-001
    - "JW Marriott" -> JWM-001
    - "Radisson Blu" -> RB-001
    """
    # Stop words to skip (common hotel name prefixes/suffixes/connectors)
    stop_words = {
        'the', 'a', 'an', 'and', 'or', 'of', 'at', 'by', 'for', 'in', 'on', 'to',
        'hotel', 'resort', 'inn', 'lodge', 'suites', 'palace', 'grand', 'royal',
        'premier', 'deluxe', 'luxury', 'business', 'express', 'international',
        'and', '&', 'the', 'a', 'an'
    }
    
    # Split and clean words
    words = [w.strip('.,') for w in name.split() if w.strip('.,')]
    
    # Filter meaningful words (not in stop_words)
    meaningful_words = [w for w in words if w.lower() not in stop_words]
    
    # If all words are stop words, use all non-connector words
    if not meaningful_words:
        meaningful_words = [w for w in words if w.lower() not in {'and', 'or', '&', 'the', 'a', 'an'}]
    
    # If still empty, use first word
    if not meaningful_words:
        meaningful_words = [words[0]] if words else ['PROP']
    
    # Build base code: first letter of each meaningful word (max 4)
    base_code = "".join(w[0].upper() for w in meaningful_words[:4] if w[0].isalnum())
    
    # Fallback strategies if base_code is too short
    if len(base_code) < 2:
        # Use first 2-3 letters of first meaningful word
        first_word = meaningful_words[0]
        base_code = first_word[:3].upper()
        # Filter only alphanumeric
        base_code = ''.join(c for c in base_code if c.isalnum())
    
    # Ensure at least 2 chars
    if len(base_code) < 2:
        base_code = 'HT'  # Hotel fallback
    
    # Cap at 4 chars
    base_code = base_code[:4]
    
    # Find next available sequential number for this prefix
    existing = db.query(HotelProperty.code).filter(
        HotelProperty.code.like(f"{base_code}-%")
    ).all()
    
    max_num = 0
    for (code,) in existing:
        try:
            num = int(code.split('-')[-1])
            max_num = max(max_num, num)
        except (ValueError, IndexError):
            continue
    
    next_num = max_num + 1
    return f"{base_code}-{next_num:03d}"


@router.post("/properties", status_code=status.HTTP_201_CREATED)
def create_property(payload: PropertyCreate, db: Session = Depends(get_db)):
    # Auto-generate code from name if not provided
    code = payload.code or _generate_property_code(payload.name, db)
    
    prop = HotelProperty(tenant_id=uuid.uuid4(), **payload.model_dump(), code=code)
    db.add(prop)
    db.flush()

    # Auto-create Hotel Admin login for the Hotel Panel
    login_id = f"HTL-{code}-{uuid.uuid4().hex[:4].upper()}"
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


@router.patch("/properties/{property_id}")
def update_property(
    property_id: UUID,
    payload: PropertyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update property details (hotel_admin only)"""
    # Verify user is hotel_admin for this property
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can update property")
    
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == property_id,
        HotelProperty.tenant_id == current_user.tenant_id
    ).first()
    
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    # Verify the user is admin for this specific property
    if current_user.outlet_id != property_id:
        raise HTTPException(status_code=403, detail="Not authorized for this property")
    
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(prop, field, value)
    
    db.commit()
    db.refresh(prop)
    
    return prop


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


def _generate_building_code(db: Session, property_id: UUID) -> str:
    """Generate a unique 4-character uppercase alphanumeric building code."""
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        candidate = "".join(secrets.choice(alphabet) for _ in range(4))
        exists = db.query(HotelBuilding.id).filter(
            HotelBuilding.property_id == property_id,
            HotelBuilding.code == candidate,
        ).first()
        if not exists:
            return candidate
    return uuid.uuid4().hex[:4].upper()


@router.get("/buildings/{building_id}")
def get_building(building_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    b = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not b:
        raise HTTPException(status_code=404, detail="Building not found")
    users = db.query(User).filter(User.outlet_id == b.id).all()
    logins = [
        {"user_id": u.id, "role": u.role, "login_id": u.phone, "password": u.password, "name": u.name}
        for u in users
    ]
    return {"building": b, "logins": logins}


@router.post("/buildings", status_code=status.HTTP_201_CREATED)
async def create_building(
    name: str = Form(...),
    property_id: Optional[UUID] = Form(None),
    code: Optional[str] = Form(None),
    trade_licence_no: Optional[str] = Form(None),
    gst_no: Optional[str] = Form(None),
    fire_licence_no: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    total_floors: int = Form(1),
    address: Optional[str] = Form(None),
    amenities: Optional[str] = Form(None),
    is_active: bool = Form(True),
    profile_image: Optional[UploadFile] = File(None),
    photos: Optional[List[UploadFile]] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json, os, shutil

    property_id = property_id or current_user.outlet_id
    if not property_id:
        raise HTTPException(status_code=400, detail="property_id is required")

    prop = db.query(HotelProperty).filter(HotelProperty.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")

    amenities_list = []
    if amenities:
        try:
            amenities_list = json.loads(amenities)
        except json.JSONDecodeError:
            amenities_list = [a.strip().strip('"').strip("'") for a in amenities.strip("[]").split(",") if a.strip()]

    raw_code = (code or "").strip().upper()
    final_code = raw_code if raw_code else _generate_building_code(db, property_id)

    b = HotelBuilding(
        tenant_id=prop.tenant_id,
        property_id=property_id,
        name=name,
        code=final_code,
        trade_licence_no=trade_licence_no,
        gst_no=gst_no,
        fire_licence_no=fire_licence_no,
        description=description,
        total_floors=total_floors,
        address=address,
        amenities=amenities_list,
        is_active=is_active,
    )
    db.add(b)
    db.flush()

    # Use absolute path for uploads
    base_upload_dir = os.path.abspath("uploads")
    upload_dir = os.path.join(base_upload_dir, "buildings", str(b.id))
    os.makedirs(upload_dir, exist_ok=True)

    print(f"DEBUG: Upload dir = {upload_dir}")
    print(f"DEBUG: profile_image = {profile_image}")
    print(f"DEBUG: photos = {photos}")

    if profile_image and profile_image.filename:
        print(f"DEBUG: Processing profile_image: {profile_image.filename}, content_type: {profile_image.content_type}")
        # Read file content
        content = await profile_image.read()
        print(f"DEBUG: Profile image size: {len(content)} bytes")
        
        prof_path = os.path.join(upload_dir, f"profile_{profile_image.filename}")
        with open(prof_path, "wb") as f:
            f.write(content)
        b.profile_image_url = f"/uploads/buildings/{b.id}/profile_{profile_image.filename}"
        print(f"DEBUG: Saved profile to {prof_path}")

    photo_urls = []
    if photos:
        print(f"DEBUG: Photos list length: {len(photos)}")
        for idx, img in enumerate(photos):
            print(f"DEBUG: Photo[{idx}] = {img}")
            if img and img.filename:
                print(f"DEBUG: Processing photo: {img.filename}, content_type: {img.content_type}")
                content = await img.read()
                print(f"DEBUG: Photo size: {len(content)} bytes")
                
                img_path = os.path.join(upload_dir, img.filename)
                with open(img_path, "wb") as f:
                    f.write(content)
                photo_urls.append(f"/uploads/buildings/{b.id}/{img.filename}")
                print(f"DEBUG: Saved photo to {img_path}")
    b.photos = photo_urls

    # Auto-create building-level logins for all departments
    building_code = b.code
    logins = {}
    
    # Define all department roles with prefixes
    departments = [
        ("building_manager", "MGR", f"{name} Manager"),
        ("front_desk", "FD", f"{name} Front Desk"),
        ("housekeeping", "HK", f"{name} Housekeeping"),
        ("inventory", "INV", f"{name} Inventory"),
        ("accounts", "ACC", f"{name} Accounts"),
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

    # Auto-create floors based on total_floors
    # total_floors is already available from the Form parameter
    created_floors = []
    for i in range(total_floors):
        if i == 0:
            floor_name = "Ground Floor"
            floor_number = 0
        else:
            floor_name = f"{i}th Floor"
            floor_number = i
        
        floor = HotelFloor(
            tenant_id=prop.tenant_id,
            property_id=property_id,
            building_id=b.id,
            floor_number=floor_number,
            name=floor_name,
            description=f"Auto-created floor {floor_name}",
            is_active=True,
        )
        db.add(floor)
        db.flush()
        created_floors.append({
            "id": floor.id,
            "floor_number": floor.floor_number,
            "name": floor.name,
            "is_active": floor.is_active
        })

    db.commit()

    return {
        "building": b,
        "logins": logins,
        "floors": created_floors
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


def _save_guest_document(file: UploadFile, property_id: UUID, guest_id: UUID) -> str:
    """Save guest document file to uploads/guests/ folder"""
    # Create directory
    upload_dir = f"uploads/guests/{property_id}/{guest_id}"
    os.makedirs(upload_dir, exist_ok=True)
    
    # Validate file type
    allowed_extensions = {'.pdf', '.jpg', '.jpeg', '.png', '.tiff', '.tif', '.webp'}
    file_ext = os.path.splitext(file.filename)[1].lower()
    if file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid file type for guest document. Allowed: PDF, JPG, PNG, TIFF, WebP"
        )
    
    # Validate file size (max 10MB)
    file.file.seek(0, 2)  # Seek to end
    file_size = file.file.tell()
    file.file.seek(0)  # Reset to beginning
    if file_size > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds 10MB limit")
    
    # Generate unique filename
    filename = f"doc_{uuid.uuid4().hex[:8]}{file_ext}"
    file_path = os.path.join(upload_dir, filename)
    
    # Save file
    with open(file_path, "wb") as buffer:
        content = file.file.read()
        buffer.write(content)
    
    # Return relative path for storage
    return f"/uploads/guests/{property_id}/{guest_id}/{filename}"


@router.post("/guests/{guest_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_guest_document(
    guest_id: UUID,
    file: UploadFile = File(..., description="Guest document file (PDF, JPG, PNG, TIFF, WebP)"),
    id_type: str = Form(..., description="Type of ID document (e.g., Aadhaar, PAN, Passport, Driving License, Voter ID, Other)"),
    id_number: str = Form("", description="ID number"),
    custom_details: Optional[str] = Form(None, description="Custom details / notes for this document"),
    cform_data: Optional[str] = Form(None, description="Additional C-form data as JSON string"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a document for a guest"""
    import json
    
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.tenant_id == current_user.tenant_id
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found")
    
    # Save file
    file_path = _save_guest_document(file, guest.property_id, guest_id)
    
    # Parse cform_data if provided
    cform_data_dict = {}
    if cform_data:
        try:
            cform_data_dict = json.loads(cform_data)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON in cform_data")
    
    # Encrypt sensitive data
    doc_entry = {
        "id_type": id_type,
        "id_number_encrypted": _encrypt_sensitive(id_number) if id_number else "",
        "document_url_encrypted": _encrypt_sensitive(file_path),
        "custom_details": custom_details,
        "cform_data": cform_data_dict,
        "verified_by": str(current_user.id),
        "verified_at": datetime.utcnow().isoformat(),
    }
    
    # Append to existing documents
    docs = list(guest.id_documents or [])
    docs.append(doc_entry)
    guest.id_documents = docs
    
    db.commit()
    db.refresh(guest)
    
    return {
        "message": "Document uploaded successfully",
        "document": {
            "id_type": id_type,
            "id_number": id_number,
            "document_url": file_path,
            "custom_details": custom_details,
            "cform_data": cform_data_dict,
            "verified_by": str(current_user.id),
            "verified_at": doc_entry["verified_at"],
        }
    }


@router.post("/guests/{guest_id}/documents/batch", status_code=status.HTTP_201_CREATED)
async def upload_guest_documents_batch(
    guest_id: UUID,
    documents: list[UploadFile] = File(..., description="Multiple guest document files"),
    documents_meta: Optional[str] = Form(None, description="JSON array of {id_type, id_number?, custom_details?, cform_data?}"),
    id_types: Optional[list[str]] = Form(None),
    id_numbers: Optional[list[str]] = Form(None),
    custom_details: Optional[list[str]] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload multiple documents for an existing guest in one request."""
    import json

    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.tenant_id == current_user.tenant_id
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found")

    meta_list = []
    if documents_meta:
        try:
            meta_list = json.loads(documents_meta)
            if not isinstance(meta_list, list):
                raise ValueError("documents_meta must be a JSON array")
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid documents_meta: {exc}")

    docs = list(guest.id_documents or [])
    id_types_list = id_types or []
    id_numbers_list = id_numbers or []
    custom_details_list = custom_details or []

    for i, file in enumerate(documents):
        if not file or not file.filename:
            continue
        meta = meta_list[i] if i < len(meta_list) and isinstance(meta_list[i], dict) else {}
        doc_type = meta.get("id_type") or (id_types_list[i] if i < len(id_types_list) else "Other")
        doc_num = meta.get("id_number") if meta.get("id_number") is not None else (id_numbers_list[i] if i < len(id_numbers_list) else "")
        doc_custom = meta.get("custom_details") if meta.get("custom_details") is not None else (custom_details_list[i] if i < len(custom_details_list) else None)
        doc_cform = meta.get("cform_data") if isinstance(meta.get("cform_data"), dict) else {}

        file_path = _save_guest_document(file, guest.property_id, guest.id)
        docs.append({
            "id_type": doc_type,
            "id_number_encrypted": _encrypt_sensitive(str(doc_num)) if doc_num else "",
            "document_url_encrypted": _encrypt_sensitive(file_path),
            "custom_details": doc_custom,
            "cform_data": doc_cform,
            "verified_by": str(current_user.id),
            "verified_at": datetime.utcnow().isoformat(),
        })

    guest.id_documents = docs
    db.commit()
    db.refresh(guest)
    return _get_guest_with_decrypted_docs(guest)


@router.delete("/guests/{guest_id}/documents/{doc_index}", status_code=status.HTTP_200_OK)
def delete_guest_document(
    guest_id: UUID,
    doc_index: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a guest document by index"""
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.tenant_id == current_user.tenant_id
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found")
    
    docs = list(guest.id_documents or [])
    if doc_index < 0 or doc_index >= len(docs):
        raise HTTPException(status_code=404, detail="Document not found")
    
    # Optionally delete the physical file
    doc = docs[doc_index]
    if doc.get("document_url_encrypted"):
        try:
            # Decrypt to get actual path
            import base64
            file_path = base64.b64decode(doc["document_url_encrypted"]).decode("utf-8")
            full_path = file_path.lstrip("/")
            if os.path.exists(full_path):
                os.remove(full_path)
        except:
            pass  # Ignore file deletion errors
    
    # Remove from list
    docs.pop(doc_index)
    guest.id_documents = docs
    db.commit()
    
    return {"message": "Document deleted successfully"}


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
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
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


@router.delete("/buildings/{building_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_building(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a building and all its associated data (floors, rooms, categories)"""
    
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Check for associated floors
    floors_count = db.query(HotelFloor).filter(HotelFloor.building_id == building_id).count()
    if floors_count > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot delete building with {floors_count} floors. Delete floors first."
        )
    
    # Check for associated rooms
    rooms_count = db.query(HotelRoom).filter(HotelRoom.building_id == building_id).count()
    if rooms_count > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot delete building with {rooms_count} rooms. Delete rooms first."
        )
    
    # Check for building-specific room categories
    categories_count = db.query(HotelRoomCategory).filter(HotelRoomCategory.building_id == building_id).count()
    if categories_count > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot delete building with {categories_count} room categories. Delete or reassign categories first."
        )
    
    # Check for department users assigned to this building
    from models.user import User
    users_count = db.query(User).filter(User.outlet_id == building_id).count()
    if users_count > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"Cannot delete building with {users_count} assigned staff. Reassign or delete staff first."
        )
    
    # Check for license files and clean up uploads directory
    import shutil
    import os
    upload_dir = f"uploads/licenses/{building_id}"
    if os.path.exists(upload_dir):
        shutil.rmtree(upload_dir)
    
    db.delete(building)
    db.commit()
    return None


@router.patch("/buildings/{building_id}")
async def update_building(
    building_id: UUID,
    # Form fields for building details
    name: Optional[str] = Form(None),
    code: Optional[str] = Form(None),
    trade_licence_no: Optional[str] = Form(None),
    gst_no: Optional[str] = Form(None),
    fire_licence_no: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    total_floors: Optional[int] = Form(None),
    address: Optional[str] = Form(None),
    amenities: Optional[str] = Form(None),  # JSON string array
    is_active: Optional[bool] = Form(None),
    is_main: Optional[bool] = Form(None),
    # File uploads for licenses
    trade_licence: Optional[UploadFile] = File(None, description="Trade License (PDF/Image)"),
    gst_certificate: Optional[UploadFile] = File(None, description="GST Certificate (PDF/Image)"),
    fire_licence: Optional[UploadFile] = File(None, description="Fire License (PDF/Image)"),
    # File uploads for building images
    profile_image: Optional[UploadFile] = File(None, description="Building profile image"),
    photos: Optional[List[UploadFile]] = File(None, description="Building photos"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update building details including license files"""
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")

    # Collect updates from form fields
    update_data = {}
    if name is not None:
        update_data["name"] = name
    if code is not None:
        update_data["code"] = code.strip().upper()
    if trade_licence_no is not None:
        update_data["trade_licence_no"] = trade_licence_no
    if gst_no is not None:
        update_data["gst_no"] = gst_no
    if fire_licence_no is not None:
        update_data["fire_licence_no"] = fire_licence_no
    if description is not None:
        update_data["description"] = description
    if total_floors is not None:
        update_data["total_floors"] = total_floors
    if address is not None:
        update_data["address"] = address
    if amenities is not None:
        import json
        try:
            update_data["amenities"] = json.loads(amenities)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON in amenities")
    if is_active is not None:
        update_data["is_active"] = is_active
    if is_main is not None:
        update_data["is_main"] = is_main

    # Validate building code uniqueness if being updated
    if "code" in update_data and update_data["code"]:
        existing = db.query(HotelBuilding).filter(
            HotelBuilding.property_id == building.property_id,
            HotelBuilding.code == update_data["code"],
            HotelBuilding.id != building_id
        ).first()
        if existing:
            raise HTTPException(status_code=400, detail="Building code already exists in this property")

    # If is_main is being set to True, unset other main buildings in the same property
    if update_data.get("is_main") is True:
        db.query(HotelBuilding).filter(
            HotelBuilding.property_id == building.property_id,
            HotelBuilding.id != building_id,
            HotelBuilding.is_main == True
        ).update({"is_main": False})

    # Apply form field updates
    for field, value in update_data.items():
        setattr(building, field, value)

    # Handle floor auto-creation/removal when total_floors changes
    if "total_floors" in update_data:
        new_total_floors = update_data["total_floors"]
        current_floors = db.query(HotelFloor).filter(
            HotelFloor.building_id == building_id,
            HotelFloor.tenant_id == current_user.tenant_id
        ).order_by(HotelFloor.floor_number).all()
        
        current_floor_count = len(current_floors)
        
        if new_total_floors > current_floor_count:
            # Add new floors
            for i in range(current_floor_count, new_total_floors):
                if i == 0:
                    floor_name = "Ground Floor"
                    floor_number = 0
                else:
                    floor_name = f"{i}th Floor"
                    floor_number = i
                
                floor = HotelFloor(
                    tenant_id=building.tenant_id,
                    property_id=building.property_id,
                    building_id=building_id,
                    floor_number=floor_number,
                    name=floor_name,
                    description=f"Auto-created floor {floor_name}",
                    is_active=True,
                )
                db.add(floor)
        elif new_total_floors < current_floor_count:
            # Remove excess floors (only if they have no rooms)
            floors_to_remove = current_floors[new_total_floors:]
            for floor in floors_to_remove:
                # Check if floor has rooms
                rooms_count = db.query(HotelRoom).filter(HotelRoom.floor_id == floor.id).count()
                if rooms_count > 0:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot remove floor {floor.floor_number} ({floor.name}) - it has {rooms_count} rooms. Move or delete rooms first."
                    )
                db.delete(floor)

    # Handle license file uploads
    if trade_licence:
        file_path = _save_license_file(trade_licence, building_id, "trade_licence")
        building.trade_licence_file = file_path

    if gst_certificate:
        file_path = _save_license_file(gst_certificate, building_id, "gst_certificate")
        building.gst_certificate_file = file_path

    if fire_licence:
        file_path = _save_license_file(fire_licence, building_id, "fire_licence")
        building.fire_licence_file = file_path

    # Handle profile image upload
    if profile_image and profile_image.filename:
        import os
        base_upload_dir = os.path.abspath("uploads")
        upload_dir = os.path.join(base_upload_dir, "buildings", str(building_id))
        os.makedirs(upload_dir, exist_ok=True)
        
        content = await profile_image.read()
        prof_path = os.path.join(upload_dir, f"profile_{profile_image.filename}")
        with open(prof_path, "wb") as f:
            f.write(content)
        building.profile_image_url = f"/uploads/buildings/{building_id}/profile_{profile_image.filename}"

    # Handle photos upload
    if photos:
        import os
        base_upload_dir = os.path.abspath("uploads")
        upload_dir = os.path.join(base_upload_dir, "buildings", str(building_id))
        os.makedirs(upload_dir, exist_ok=True)
        
        photo_urls = list(building.photos or [])
        for img in photos:
            if img and img.filename:
                content = await img.read()
                img_path = os.path.join(upload_dir, img.filename)
                with open(img_path, "wb") as f:
                    f.write(content)
                photo_urls.append(f"/uploads/buildings/{building_id}/{img.filename}")
        building.photos = photo_urls

    db.commit()
    db.refresh(building)
    
    return building


# ============================================================
# Building Department Users (Auto-created Logins) Management
# ============================================================

DEPARTMENT_ROLES = [
    ("building_manager", "MGR", "Manager"),
    ("front_desk", "FD", "Front Desk"),
    ("housekeeping", "HK", "Housekeeping"),
    ("inventory", "INV", "Inventory"),
    ("accounts", "ACC", "Accounts"),
]

def _generate_login_id(building_code: str, prefix: str) -> str:
    """Generate a unique login ID for department user"""
    return f"BLD-{building_code}-{prefix}-{uuid.uuid4().hex[:4].upper()}"

def _generate_password() -> str:
    """Generate a random password"""
    return uuid.uuid4().hex[:8]


@router.get("/buildings/{building_id}/department-users")
def list_building_department_users(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all department users for a building"""
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")

    dept_users = db.query(User).filter(User.outlet_id == building_id).all()
    
    result = {}
    for u in dept_users:
        result[u.role] = {
            "user_id": u.id,
            "login_id": u.phone,
            "role": u.role,
            "name": u.name,
            "is_active": u.is_active,
            "created_at": u.created_at,
        }
    
    # Include missing roles with null info
    for role, prefix, label in DEPARTMENT_ROLES:
        if role not in result:
            result[role] = {
                "user_id": None,
                "login_id": None,
                "role": role,
                "name": None,
                "is_active": False,
                "created_at": None,
                "status": "not_created"
            }
        else:
            result[role]["status"] = "active" if result[role]["is_active"] else "inactive"
    
    return {
        "building_id": building_id,
        "building_code": building.code,
        "department_users": result
    }


@router.get("/buildings/{building_id}/department-users/{role}")
def get_building_department_user(
    building_id: UUID,
    role: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific department user for a building"""
    valid_roles = [r[0] for r in DEPARTMENT_ROLES]
    if role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid roles: {valid_roles}")

    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")

    dept_user = db.query(User).filter(
        User.outlet_id == building_id,
        User.role == role
    ).first()

    if not dept_user:
        raise HTTPException(status_code=404, detail=f"{role} user not found for this building")

    return {
        "user_id": dept_user.id,
        "login_id": dept_user.phone,
        "role": dept_user.role,
        "name": dept_user.name,
        "is_active": dept_user.is_active,
        "created_at": dept_user.created_at,
    }


class DepartmentUserUpdate(BaseModel):
    name: Optional[str] = None
    password: Optional[str] = None  # New password (optional)
    is_active: Optional[bool] = None


@router.patch("/buildings/{building_id}/department-users/{role}")
def update_building_department_user(
    building_id: UUID,
    role: str,
    payload: DepartmentUserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a department user (name, password, is_active)"""
    valid_roles = [r[0] for r in DEPARTMENT_ROLES]
    if role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid roles: {valid_roles}")

    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")

    dept_user = db.query(User).filter(
        User.outlet_id == building_id,
        User.role == role
    ).first()

    if not dept_user:
        raise HTTPException(status_code=404, detail=f"{role} user not found for this building")

    update_data = payload.model_dump(exclude_unset=True)
    
    for field, value in update_data.items():
        if field == "password" and value:
            # Hash the password if needed (currently storing plain text as per existing pattern)
            setattr(dept_user, field, value)
        else:
            setattr(dept_user, field, value)

    db.commit()
    db.refresh(dept_user)

    return {
        "user_id": dept_user.id,
        "login_id": dept_user.phone,
        "role": dept_user.role,
        "name": dept_user.name,
        "is_active": dept_user.is_active,
        "message": "Department user updated successfully"
    }


@router.post("/buildings/{building_id}/department-users/{role}/reset-password")
def reset_department_user_password(
    building_id: UUID,
    role: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reset password for a department user"""
    valid_roles = [r[0] for r in DEPARTMENT_ROLES]
    if role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid roles: {valid_roles}")

    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")

    dept_user = db.query(User).filter(
        User.outlet_id == building_id,
        User.role == role
    ).first()

    if not dept_user:
        raise HTTPException(status_code=404, detail=f"{role} user not found for this building")

    new_password = uuid.uuid4().hex[:8]
    dept_user.password = new_password
    db.commit()
    db.refresh(dept_user)

    return {
        "user_id": dept_user.id,
        "login_id": dept_user.phone,
        "role": dept_user.role,
        "name": dept_user.name,
        "new_password": new_password,
        "message": "Password reset successfully"
    }


@router.delete("/buildings/{building_id}/department-users/{role}")
def delete_building_department_user(
    building_id: UUID,
    role: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a department user"""
    valid_roles = [r[0] for r in DEPARTMENT_ROLES]
    if role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid roles: {valid_roles}")

    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access - only hotel_admin can delete
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can delete department users")

    dept_user = db.query(User).filter(
        User.outlet_id == building_id,
        User.role == role
    ).first()

    if not dept_user:
        raise HTTPException(status_code=404, detail=f"{role} user not found for this building")

    db.delete(dept_user)
    db.commit()

    return {
        "message": f"{role} user deleted successfully",
        "role": role
    }


@router.post("/buildings/{building_id}/department-users/recreate")
def recreate_building_department_users(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Recreate all missing department users for a building"""
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access - only hotel_admin can recreate
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can recreate department users")

    # Get existing users
    existing_users = db.query(User).filter(User.outlet_id == building_id).all()
    existing_roles = {u.role for u in existing_users}

    created_logins = {}
    building_code = building.code

    for role, prefix, label in DEPARTMENT_ROLES:
        if role in existing_roles:
            # Skip if already exists
            existing = next(u for u in existing_users if u.role == role)
            created_logins[role] = {
                "user_id": existing.id,
                "login_id": existing.phone,
                "role": role,
                "name": existing.name,
                "status": "already_exists"
            }
            continue

        # Create new user
        login_id = _generate_login_id(building_code, prefix)
        raw_password = uuid.uuid4().hex[:8]
        name = f"{building.name} {label}"
        
        dept_user = User(
            tenant_id=building.tenant_id,
            outlet_id=building.id,
            role=role,
            phone=login_id,
            name=name,
            password=raw_password,
            is_active=True,
        )
        db.add(dept_user)
        db.flush()
        
        created_logins[role] = {
            "user_id": dept_user.id,
            "login_id": login_id,
            "password": raw_password,
            "role": role,
            "name": name,
            "status": "created"
        }

    db.commit()

    return {
        "building_id": building_id,
        "building_code": building_code,
        "department_users": created_logins,
        "message": "Missing department users recreated successfully"
    }


@router.post("/buildings/{building_id}/department-users/{role}/recreate")
def recreate_single_department_user(
    building_id: UUID,
    role: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Recreate a single department user (deletes existing and creates new)"""
    valid_roles = [r[0] for r in DEPARTMENT_ROLES]
    if role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid roles: {valid_roles}")

    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")

    # Verify access - only hotel_admin can recreate
    if current_user.role != "hotel_admin":
        raise HTTPException(status_code=403, detail="Only hotel_admin can recreate department users")

    # Find role config
    role_config = next((r for r in DEPARTMENT_ROLES if r[0] == role), None)
    prefix = role_config[1]
    label = role_config[2]

    # Delete existing if any
    existing = db.query(User).filter(
        User.outlet_id == building_id,
        User.role == role
    ).first()
    
    if existing:
        db.delete(existing)
        db.flush()

    # Create new user
    login_id = _generate_login_id(building.code, prefix)
    raw_password = uuid.uuid4().hex[:8]
    name = f"{building.name} {label}"
    
    dept_user = User(
        tenant_id=building.tenant_id,
        outlet_id=building.id,
        role=role,
        phone=login_id,
        name=name,
        password=raw_password,
        is_active=True,
    )
    db.add(dept_user)
    db.commit()
    db.refresh(dept_user)

    return {
        "user_id": dept_user.id,
        "login_id": login_id,
        "password": raw_password,
        "role": role,
        "name": name,
        "message": f"{role} user recreated successfully"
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
                "password": u.password,
                "role": u.role,
                "name": u.name,
            }
        
        buildings_data.append({
            "id": b.id,
            "name": b.name,
            "code": b.code,
            "address": b.address,
            "description": b.description,
            "trade_licence_no": b.trade_licence_no,
            "gst_no": b.gst_no,
            "fire_licence_no": b.fire_licence_no,
            "trade_licence_file": getattr(b, "trade_licence_file", None),
            "gst_certificate_file": getattr(b, "gst_certificate_file", None),
            "fire_licence_file": getattr(b, "fire_licence_file", None),
            "amenities": b.amenities,
            "profile_image_url": b.profile_image_url,
            "photos": b.photos,
            "is_active": b.is_active,
            "logins": logins,
            "total_floors": b.total_floors,
            "is_main": b.is_main,
        })

    # Get all rooms for this property (since DB doesn't have building_id in hotel_rooms)
    rooms = db.query(HotelRoom).filter(HotelRoom.property_id == property_id).all()
    room_flags = get_room_reservation_flags_map(db, [r.id for r in rooms])
    rooms_data = []
    for r in rooms:
        rf = room_flags.get(r.id, {"is_reserved": False, "next_reservation_date": None})
        rooms_data.append({
            "id": r.id,
            "room_number": r.room_number,
            "floor_id": r.floor_id,
            "category_id": r.category_id,
            "bed_config": r.bed_config,
            "status": effective_room_status(r.status, rf["is_reserved"]),
            "is_active": r.is_active,
            "is_reserved": rf["is_reserved"],
            "next_reservation_date": rf["next_reservation_date"],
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


@router.get("/buildings/{building_id}/floors-with-rooms")
def get_building_floors_with_rooms(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all floors for a building with room counts"""
    building = db.query(HotelBuilding).filter(
        HotelBuilding.id == building_id,
        HotelBuilding.tenant_id == current_user.tenant_id
    ).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    allowed_floor_roles = ["hotel_admin", "building_manager", "front_desk", "reception", "FRONT_DESK", "RECEPTION", "housekeeping", "maintenance"]
    if current_user.role not in allowed_floor_roles:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role != "hotel_admin" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    floors = db.query(HotelFloor).filter(
        HotelFloor.building_id == building_id,
        HotelFloor.tenant_id == current_user.tenant_id
    ).order_by(HotelFloor.floor_number).all()

    all_building_rooms = db.query(HotelRoom).filter(HotelRoom.floor_id.in_([f.id for f in floors])).all() if floors else []
    room_flags = get_room_reservation_flags_map(db, [rm.id for rm in all_building_rooms])
    rooms_by_floor = {}
    for rm in all_building_rooms:
        rooms_by_floor.setdefault(rm.floor_id, []).append(rm)

    result = []
    for floor in floors:
        rooms = rooms_by_floor.get(floor.id, [])
        rooms_count = len(rooms)

        room_list = []
        for room in rooms:
            rf = room_flags.get(room.id, {"is_reserved": False, "next_reservation_date": None})
            room_list.append({
                "id": room.id,
                "room_number": room.room_number,
                "category_id": room.category_id,
                "status": effective_room_status(room.status, rf["is_reserved"]),
                "is_active": room.is_active,
                "is_reserved": rf["is_reserved"],
                "next_reservation_date": rf["next_reservation_date"],
                "bed_config": room.bed_config,
                "floor_number": room.floor_number,
                "amenities": room.amenities or [],
                "photos": room.photos or [],
            })
        
        result.append({
            "id": floor.id,
            "floor_number": floor.floor_number,
            "name": floor.name,
            "description": floor.description,
            "is_active": floor.is_active,
            "rooms_count": rooms_count,
            "rooms": room_list,
            "created_at": floor.created_at,
            "updated_at": floor.updated_at,
        })
    
    return {
        "building_id": building_id,
        "building_name": building.name,
        "total_floors": building.total_floors,
        "floors": result
    }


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


@router.get("/room-categories", response_model=List[RoomCategoryResponse])
def list_room_categories(
    property_id: UUID = Query(..., description="Property ID"),
    building_id: Optional[UUID] = Query(None, description="Filter by building (omit for property-level)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List room categories for a property (optionally filtered by building)"""
    
    # Verify property access
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == property_id,
        HotelProperty.tenant_id == current_user.tenant_id
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    
    # If building_id provided, verify it belongs to property
    if building_id:
        building = db.query(HotelBuilding).filter(
            HotelBuilding.id == building_id,
            HotelBuilding.property_id == property_id,
            HotelBuilding.tenant_id == current_user.tenant_id
        ).first()
        if not building:
            raise HTTPException(status_code=404, detail="Building not found")
    
    query = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.property_id == property_id,
        HotelRoomCategory.tenant_id == current_user.tenant_id
    )
    
    if building_id:
        query = query.filter(HotelRoomCategory.building_id == building_id)
    else:
        query = query.filter(HotelRoomCategory.building_id.is_(None))
    
    categories = query.order_by(HotelRoomCategory.name).all()
    return categories


@router.get("/room-categories/{category_id}", response_model=RoomCategoryResponse)
def get_room_category(
    category_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get room category by ID"""
    
    category = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.id == category_id,
        HotelRoomCategory.tenant_id == current_user.tenant_id
    ).first()
    if not category:
        raise HTTPException(status_code=404, detail="Room category not found")
    
    return category


@router.put("/room-categories/{category_id}", response_model=RoomCategoryResponse)
@router.patch("/room-categories/{category_id}", response_model=RoomCategoryResponse)
async def update_room_category(
    category_id: UUID,
    name: Optional[str] = Form(None),
    base_price: Optional[Decimal] = Form(None),
    max_adults: Optional[int] = Form(None),
    max_children: Optional[int] = Form(None),
    standard_occupancy: Optional[int] = Form(None),
    extra_bed_charge: Optional[Decimal] = Form(None),
    amenities: Optional[str] = Form(None),
    photos: Optional[List[UploadFile]] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json, os, shutil

    category = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.id == category_id,
        HotelRoomCategory.tenant_id == current_user.tenant_id,
    ).first()
    if not category:
        raise HTTPException(status_code=404, detail="Room category not found")

    if name is not None:
        category.name = name
    if base_price is not None and base_price != category.base_price:
        prev_price = category.base_price
        category.base_price = base_price
        record_pricing_history(
            db,
            tenant_id=category.tenant_id,
            property_id=category.property_id,
            room_category_id=category.id,
            action="DEFAULT_PRICE_UPDATED",
            previous_base_price=prev_price,
            new_base_price=base_price,
            notes=f"Default base_price updated for category '{category.name}'",
            current_user=current_user,
        )
    if max_adults is not None:
        category.max_adults = max_adults
    if max_children is not None:
        category.max_children = max_children
    if standard_occupancy is not None:
        category.standard_occupancy = standard_occupancy
    if extra_bed_charge is not None:
        category.extra_bed_charge = extra_bed_charge
    if amenities is not None:
        try:
            category.amenities = json.loads(amenities)
        except json.JSONDecodeError:
            category.amenities = [a.strip().strip('"').strip("'") for a in amenities.strip("[]").split(",") if a.strip()]

    if photos:
        upload_dir = os.path.join("uploads", "room_categories", str(category.id))
        os.makedirs(upload_dir, exist_ok=True)
        photo_urls = list(category.photos or [])
        for img in photos:
            if img and img.filename:
                img_path = os.path.join(upload_dir, img.filename)
                with open(img_path, "wb") as f:
                    shutil.copyfileobj(img.file, f)
                photo_urls.append(f"/uploads/room_categories/{category.id}/{img.filename}")
        category.photos = photo_urls

    db.commit()
    db.refresh(category)
    return category


@router.delete("/room-categories/{category_id}")
def delete_room_category(
    category_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    category = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.id == category_id,
        HotelRoomCategory.tenant_id == current_user.tenant_id,
    ).first()
    if not category:
        raise HTTPException(status_code=404, detail="Room category not found")

    db.delete(category)
    db.commit()
    return {"status": "Deleted", "id": str(category_id)}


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


_ALLOWED_ROOM_STATUSES = {
    "Dirty", "Assigned", "Cleaning", "Inspection", "Clean", "Available", "Reserved", "Occupied", "Maintenance"
}


@router.patch("/rooms/{room_id}/status")
def update_room_status(room_id: UUID, payload: RoomStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    room = db.query(HotelRoom).filter(HotelRoom.id == room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found")
    if payload.status not in _ALLOWED_ROOM_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid room status '{payload.status}'. Allowed: {sorted(_ALLOWED_ROOM_STATUSES)}",
        )
    room.status = payload.status
    db.commit()
    db.refresh(room)
    return room


@router.post("/guests", status_code=status.HTTP_201_CREATED)
def create_guest(payload: GuestCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Extract id_documents from payload before creating guest
    id_documents = payload.id_documents or []
    
    # Prepare guest data (excluding id_documents)
    guest_data = payload.model_dump(exclude={"id_documents"})
    
    guest = HotelGuest(
        tenant_id=current_user.tenant_id or current_user.id,
        guest_code=f"GST-{uuid.uuid4().hex[:6].upper()}",
        **guest_data,
    )
    
    # Process and encrypt id_documents if provided
    if id_documents:
        docs = []
        for doc in id_documents:
            docs.append({
                "id_type": doc.id_type,
                "id_number_encrypted": _encrypt_sensitive(doc.id_number),
                "document_url_encrypted": _encrypt_sensitive(doc.document_url) if doc.document_url else None,
                "cform_data": doc.cform_data,
                "verified_by": str(current_user.id),
                "verified_at": datetime.utcnow().isoformat(),
            })
        guest.id_documents = docs
    
    db.add(guest)
    db.commit()
    db.refresh(guest)
    return guest


def _parse_form_list(value: Optional[str | list[str]]) -> list[str]:
    """Parse form field that may be comma-separated string or list"""
    if value is None:
        return []
    if isinstance(value, list):
        # If list has single element with commas, split it
        if len(value) == 1 and isinstance(value[0], str) and "," in value[0]:
            return [v.strip() for v in value[0].split(",") if v.strip()]
        return value
    if isinstance(value, str):
        # Split by comma, strip whitespace, filter empty
        return [v.strip() for v in value.split(",") if v.strip()]
    return []


@router.post("/guests/with-documents", status_code=status.HTTP_201_CREATED)
async def create_guest_with_documents(
    property_id: UUID = Form(...),
    full_name: str = Form(...),
    phone: str = Form(...),
    email: Optional[str] = Form(None),
    address: Optional[str] = Form(None),
    country: str = Form("India"),
    category: str = Form("Regular"),
    dob: Optional[date] = Form(None),
    gender: Optional[str] = Form(None),
    notes: Optional[str] = Form(None),
    preferences: Optional[str] = Form(None),  # JSON string
    documents: Optional[list[UploadFile]] = File(None, description="Guest document files"),
    documents_meta: Optional[str] = Form(None, description="JSON array of {id_type, id_number?, custom_details?, cform_data?}"),
    id_types: Optional[str | list[str]] = Form(None, description="ID types for each document (comma-separated or multiple fields)"),
    id_numbers: Optional[str | list[str]] = Form(None, description="ID numbers for each document (comma-separated or multiple fields)"),
    custom_details: Optional[str | list[str]] = Form(None, description="Custom details for each document (multiple fields or JSON array)"),
    cform_datas: Optional[str | list[str]] = Form(None, description="C-form data as JSON strings for each document"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a guest and upload multiple documents in a single multipart request."""
    import json
    
    # Parse preferences if provided
    prefs = {}
    if preferences:
        try:
            prefs = json.loads(preferences)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON in preferences")
    
    meta_list = []
    if documents_meta:
        try:
            meta_list = json.loads(documents_meta)
            if not isinstance(meta_list, list):
                raise ValueError("documents_meta must be a JSON array")
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid documents_meta: {exc}")

    # Parse comma-separated or list fields
    id_types_list = _parse_form_list(id_types)
    id_numbers_list = _parse_form_list(id_numbers)
    if isinstance(custom_details, str) and custom_details.strip().startswith("["):
        try:
            custom_details_list = json.loads(custom_details)
        except json.JSONDecodeError:
            custom_details_list = [custom_details]
    elif isinstance(custom_details, list):
        custom_details_list = custom_details
    elif isinstance(custom_details, str):
        custom_details_list = [custom_details]
    else:
        custom_details_list = []
    cform_datas_list = cform_datas if isinstance(cform_datas, list) else ([cform_datas] if cform_datas else [])
    
    # Create guest
    guest = HotelGuest(
        tenant_id=current_user.tenant_id or current_user.id,
        property_id=property_id,
        guest_code=f"GST-{uuid.uuid4().hex[:6].upper()}",
        full_name=full_name,
        phone=phone,
        email=email,
        address=address,
        country=country,
        category=category,
        dob=dob,
        gender=gender,
        notes=notes,
        preferences=prefs,
    )
    
    db.add(guest)
    db.flush()  # Get guest.id before commit
    
    # Process uploaded documents
    if documents:
        doc_entries = []
        for i, file in enumerate(documents):
            if not file or not file.filename:
                continue
            
            meta = meta_list[i] if i < len(meta_list) and isinstance(meta_list[i], dict) else {}
            id_type = meta.get("id_type") or (id_types_list[i] if i < len(id_types_list) else "Other")
            id_number = meta.get("id_number") if meta.get("id_number") is not None else (id_numbers_list[i] if i < len(id_numbers_list) else "")
            doc_custom = meta.get("custom_details") if meta.get("custom_details") is not None else (custom_details_list[i] if i < len(custom_details_list) else None)
            
            if isinstance(meta.get("cform_data"), dict):
                cform_data = meta["cform_data"]
            else:
                cform_data_str = cform_datas_list[i] if i < len(cform_datas_list) else "{}"
                try:
                    cform_data = json.loads(cform_data_str)
                except json.JSONDecodeError:
                    raise HTTPException(status_code=400, detail=f"Invalid JSON in cform_data for document {i+1}")
            
            # Save file
            file_path = _save_guest_document(file, property_id, guest.id)
            
            # Create encrypted document entry
            doc_entries.append({
                "id_type": id_type,
                "id_number_encrypted": _encrypt_sensitive(str(id_number)) if id_number else "",
                "document_url_encrypted": _encrypt_sensitive(file_path),
                "custom_details": doc_custom,
                "cform_data": cform_data,
                "verified_by": str(current_user.id),
                "verified_at": datetime.utcnow().isoformat(),
            })
        
        guest.id_documents = doc_entries
    
    db.commit()
    db.refresh(guest)
    
    # Return with decrypted documents
    return _get_guest_with_decrypted_docs(guest)


@router.get("/guests/stats")
def get_guest_crm_stats(
    property_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get Guest CRM KPI counts for a property."""
    base_q = db.query(HotelGuest).filter(
        HotelGuest.property_id == property_id,
        HotelGuest.tenant_id == current_user.tenant_id,
    )
    total_guests = base_q.count()
    vip_count = base_q.filter(func.lower(HotelGuest.category) == "vip").count()
    loyal_count = base_q.filter(func.lower(HotelGuest.category) == "loyal").count()
    corporate_count = base_q.filter(func.lower(HotelGuest.category) == "corporate").count()

    now = datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)
    new_this_month = base_q.filter(HotelGuest.created_at >= month_start).count()

    repeat_guest_count = (
        db.query(HotelReservation.guest_id)
        .filter(
            HotelReservation.property_id == property_id,
            HotelReservation.status.notin_(["Cancelled", "NoShow"]),
        )
        .group_by(HotelReservation.guest_id)
        .having(func.count(HotelReservation.id) >= 2)
        .count()
    )
    repeat_guests_percentage = round((repeat_guest_count / total_guests) * 100, 1) if total_guests > 0 else 0.0

    return {
        "total_guests": total_guests,
        "vip_count": vip_count,
        "loyal_count": loyal_count,
        "corporate_count": corporate_count,
        "repeat_guests_percentage": repeat_guests_percentage,
        "new_this_month": new_this_month,
    }


@router.get("/guests")
def list_guests(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    q: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from sqlalchemy import or_

    query = db.query(HotelGuest).filter(HotelGuest.property_id == property_id)

    if building_id:
        query = (
            query.join(HotelReservation, HotelGuest.id == HotelReservation.guest_id)
            .join(HotelReservationRoom, HotelReservation.id == HotelReservationRoom.reservation_id)
            .join(HotelRoom, HotelReservationRoom.room_id == HotelRoom.id)
            .filter(HotelRoom.building_id == building_id)
            .distinct()
        )

    if category and category.strip():
        query = query.filter(func.lower(HotelGuest.category) == category.strip().lower())

    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                HotelGuest.full_name.ilike(term),
                HotelGuest.phone.ilike(term),
                HotelGuest.email.ilike(term),
                HotelGuest.guest_code.ilike(term),
            )
        )

    guests = query.order_by(HotelGuest.created_at.desc()).offset(offset).limit(limit).all()
    metrics_map = _guest_crm_metrics_map(db, [g.id for g in guests])

    return [
        {
            "id": g.id,
            "guest_code": g.guest_code,
            "full_name": g.full_name,
            "phone": g.phone,
            "email": g.email,
            "address": g.address,
            "country": g.country,
            "category": g.category,
            "dob": str(g.dob) if g.dob else None,
            "gender": g.gender,
            "notes": g.notes,
            "loyalty_points": g.loyalty_points or 0,
            "total_stays": metrics_map[g.id]["total_stays"],
            "total_spent": metrics_map[g.id]["total_spent"] if metrics_map[g.id]["total_spent"] > 0 else float(g.total_spending or 0),
            "last_stay_date": metrics_map[g.id]["last_stay_date"],
            "preferences": g.preferences or {},
            "created_at": g.created_at,
        }
        for g in guests
    ]


@router.get("/guests/{guest_id}")
def get_guest(
    guest_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single guest full CRM profile with decrypted documents and recent reservations"""
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.tenant_id == current_user.tenant_id,
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found")

    metrics = _guest_crm_metrics_map(db, [guest.id]).get(guest.id)
    recent_res = (
        db.query(HotelReservation)
        .filter(HotelReservation.guest_id == guest.id)
        .order_by(HotelReservation.check_in_date.desc())
        .limit(20)
        .all()
    )
    reservations_data = [
        {
            "id": str(r.id),
            "booking_code": r.booking_code,
            "source": r.source,
            "status": r.status,
            "check_in_date": str(r.check_in_date),
            "check_out_date": str(r.check_out_date),
            "nights": r.nights,
            "total_estimated_charges": float(r.total_estimated_charges or 0),
            "payment_status": r.payment_status,
        }
        for r in recent_res
    ]
    res_map = {r.id: r for r in recent_res}
    res_ids = list(res_map.keys())
    damage_reports_data = []
    pending_damage_dues = 0.0
    if res_ids:
        from models.hotel_operations import HotelHousekeepingDamageReport
        folios_map = {
            f.reservation_id: f
            for f in db.query(HotelFolio).filter(HotelFolio.reservation_id.in_(res_ids)).all()
        }
        dmg_rows = (
            db.query(HotelHousekeepingDamageReport)
            .filter(HotelHousekeepingDamageReport.reservation_id.in_(res_ids))
            .order_by(HotelHousekeepingDamageReport.created_at.desc())
            .all()
        )
        for d in dmg_rows:
            f = folios_map.get(d.reservation_id)
            bal = float(f.balance_due or 0) if f is not None else (0.0 if d.status == "Resolved" else float(d.estimated_cost or 0))
            is_res = d.status == "Resolved" or (f is not None and Decimal(str(f.balance_due or 0)) <= 0)
            p_status = "Resolved" if is_res else "Due"
            if p_status == "Due":
                pending_damage_dues += float(d.estimated_cost or 0)
            res_obj = res_map.get(d.reservation_id)
            damage_reports_data.append({
                "id": str(d.id),
                "reservation_id": str(d.reservation_id),
                "booking_code": res_obj.booking_code if res_obj else "",
                "room_number": d.room_number,
                "item_name": d.item_name,
                "description": d.description,
                "estimated_cost": float(d.estimated_cost or 0),
                "severity": d.severity,
                "status": d.status,
                "payment_status": p_status,
                "balance_due": bal,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            })

    profile = _get_guest_with_decrypted_docs(guest, metrics=metrics, reservations=reservations_data)
    profile["damage_reports"] = damage_reports_data
    profile["pending_damage_dues"] = round(pending_damage_dues, 2)
    return profile


@router.patch("/guests/{guest_id}")
def update_guest(
    guest_id: UUID,
    payload: GuestUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a guest's CRM profile fields."""
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.tenant_id == current_user.tenant_id,
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(guest, k, v)

    db.commit()
    db.refresh(guest)
    metrics = _guest_crm_metrics_map(db, [guest.id]).get(guest.id)
    return _get_guest_with_decrypted_docs(guest, metrics=metrics)


@router.delete("/guests/{guest_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_guest(
    guest_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Safely delete a guest (blocks with 400 if guest has active or linked reservations)."""
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == guest_id,
        HotelGuest.tenant_id == current_user.tenant_id,
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found")

    active_count = db.query(HotelReservation).filter(
        HotelReservation.guest_id == guest.id,
        HotelReservation.status.in_(["CheckedIn", "Confirmed", "Tentative"]),
    ).count()
    if active_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete guest with {active_count} active/upcoming reservation(s).",
        )

    any_res_count = db.query(HotelReservation).filter(HotelReservation.guest_id == guest.id).count()
    if any_res_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete guest with {any_res_count} historical reservation(s) linked to folios.",
        )

    db.delete(guest)
    db.commit()
    return None


@router.post("/reservations", status_code=status.HTTP_201_CREATED)
def create_reservation(payload: ReservationCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = db.query(HotelProperty).filter(HotelProperty.id == payload.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    guest = db.query(HotelGuest).filter(
        HotelGuest.id == payload.guest_id,
        HotelGuest.property_id == payload.property_id,
    ).first()
    if not guest:
        raise HTTPException(status_code=404, detail="Guest not found for this property")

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
        internal_notes=payload.internal_notes,
        advance_amount=payload.advance_amount,
        payment_status="Partial" if payload.advance_amount > 0 else "Pending",
    )
    db.add(res)
    db.flush()

    total_room_charge = Decimal("0.00")
    applied_rule_names = []
    for r in payload.rooms:
        resolved = resolve_room_pricing(db, payload.property_id, r, payload.check_in_date, payload.check_out_date)
        rate = resolved["nightly_rate"]
        if resolved["pricing_rule_name"]:
            applied_rule_names.append(resolved["pricing_rule_name"])
        rr = HotelReservationRoom(
            reservation_id=res.id,
            room_category_id=r.room_category_id,
            room_id=r.room_id,
            rate_plan_id=r.rate_plan_id,
            nightly_rate=rate,
            accompanying_guests=r.accompanying_guests,
            is_complimentary=r.is_complimentary,
            discount_amount=r.discount_amount,
            discount_reason=r.discount_reason,
            pricing_rule_id=resolved["pricing_rule_id"],
            pricing_rule_name=resolved["pricing_rule_name"],
            pricing_adjustment_amount=resolved["pricing_adjustment_amount"],
        )
        db.add(rr)
        if r.room_id and res.status in ("Confirmed", "Tentative"):
            rm = db.query(HotelRoom).filter(HotelRoom.id == r.room_id).first()
            mark_room_reserved_if_clean(rm)
        if not r.is_complimentary:
            total_room_charge += max((rate - r.discount_amount), Decimal("0.00")) * nights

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

    if total_room_charge > 0:
        rule_suffix = f" ({', '.join(dict.fromkeys(applied_rule_names))})" if applied_rule_names else ""
        db.add(HotelFolioItem(
            folio_id=folio.id,
            source_module="Room",
            reference_id=str(res.id),
            description=f"Room charges for {nights} night(s){rule_suffix}",
            amount=total_room_charge,
            posted_by=current_user.id,
        ))

    if payload.advance_amount > 0:
        db.add(HotelPayment(
            folio_id=folio.id,
            amount=payload.advance_amount,
            mode="Advance",
            cashier_id=current_user.id,
        ))

    db.commit()
    db.refresh(res)
    return {"reservation": res, "folio_id": folio.id, "folio_number": folio.folio_number}


@router.get("/reservations")
def list_reservations(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    status: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List reservations, optionally filtered by building"""
    query = db.query(HotelReservation).filter(HotelReservation.property_id == property_id)
    
    # Filter by building_id if provided
    if building_id:
        query = query.join(HotelReservationRoom, HotelReservation.id == HotelReservationRoom.reservation_id) \
                     .join(HotelRoom, HotelReservationRoom.room_id == HotelRoom.id) \
                     .filter(HotelRoom.building_id == building_id)
        query = query.distinct()
    
    if status:
        query = query.filter(HotelReservation.status == status)
    if start_date:
        query = query.filter(HotelReservation.check_in_date >= start_date)
    if end_date:
        query = query.filter(HotelReservation.check_out_date <= end_date)
    
    return query.order_by(HotelReservation.created_at.desc()).limit(100).all()


@router.get("/reservations/calendar", response_model=dict)
def get_reservation_calendar(
    property_id: UUID,
    start_date: date = Query(...),
    end_date: date = Query(...),
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Filter rooms by building if specified
    rooms_query = db.query(HotelRoom).filter(HotelRoom.property_id == property_id, HotelRoom.is_active == True)
    if building_id:
        rooms_query = rooms_query.filter(HotelRoom.building_id == building_id)
    rooms = rooms_query.order_by(HotelRoom.floor_number, HotelRoom.room_number).all()

    # Filter reservations by building if specified (via subquery to avoid JOIN + DISTINCT issues)
    reservations_query = (
        db.query(HotelReservation)
        .filter(
            HotelReservation.property_id == property_id,
            HotelReservation.status.notin_(["Cancelled", "NoShow"]),
            HotelReservation.check_in_date <= end_date,
            HotelReservation.check_out_date >= start_date,
        )
    )
    if building_id:
        building_res_ids = (
            db.query(HotelReservationRoom.reservation_id)
            .join(HotelRoom, HotelReservationRoom.room_id == HotelRoom.id)
            .filter(HotelRoom.building_id == building_id)
        )
        reservations_query = reservations_query.filter(HotelReservation.id.in_(building_res_ids))

    reservations = reservations_query.order_by(HotelReservation.check_in_date.asc()).all()

    # Preload guests and rooms for clean serialization
    guest_ids = {r.guest_id for r in reservations if r.guest_id}
    guests_map = {
        g.id: g for g in db.query(HotelGuest).filter(HotelGuest.id.in_(guest_ids)).all()
    } if guest_ids else {}

    res_ids = [r.id for r in reservations]
    res_rooms_map = {}
    assigned_room_ids = set()
    if res_ids:
        for rr in db.query(HotelReservationRoom).filter(HotelReservationRoom.reservation_id.in_(res_ids)).all():
            res_rooms_map.setdefault(rr.reservation_id, []).append(rr)
            if rr.room_id:
                assigned_room_ids.add(rr.room_id)

    assigned_rooms_map = {
        rm.id: rm for rm in db.query(HotelRoom).filter(HotelRoom.id.in_(assigned_room_ids)).all()
    } if assigned_room_ids else {}

    cal_room_flags = get_room_reservation_flags_map(db, [room.id for room in rooms])
    rooms_data = [
        {
            "id": str(room.id),
            "tenant_id": str(room.tenant_id),
            "property_id": str(room.property_id) if room.property_id else None,
            "building_id": str(room.building_id) if room.building_id else None,
            "floor_id": str(room.floor_id) if room.floor_id else None,
            "floor_number": room.floor_number,
            "category_id": str(room.category_id),
            "room_number": room.room_number,
            "bed_config": room.bed_config,
            "status": effective_room_status(room.status, cal_room_flags.get(room.id, {}).get("is_reserved", False)),
            "is_active": room.is_active,
            "is_reserved": cal_room_flags.get(room.id, {}).get("is_reserved", False),
            "next_reservation_date": cal_room_flags.get(room.id, {}).get("next_reservation_date"),
            "amenities": room.amenities or [],
            "photos": room.photos or [],
            "created_at": room.created_at.isoformat() if room.created_at else None,
        }
        for room in rooms
    ]

    reservations_data = []
    for res in reservations:
        guest = guests_map.get(res.guest_id)
        rr_list = res_rooms_map.get(res.id, [])
        primary_rr = rr_list[0] if rr_list else None
        primary_room = assigned_rooms_map.get(primary_rr.room_id) if (primary_rr and primary_rr.room_id) else None
        reservations_data.append({
            "id": str(res.id),
            "property_id": str(res.property_id),
            "guest_id": str(res.guest_id),
            "guest_name": guest.full_name if guest else None,
            "guest_phone": guest.phone if guest else None,
            "booking_code": res.booking_code,
            "source": res.source,
            "status": res.status,
            "room_id": str(primary_room.id) if primary_room else (str(primary_rr.room_id) if (primary_rr and primary_rr.room_id) else None),
            "room_number": primary_room.room_number if primary_room else None,
            "check_in_date": str(res.check_in_date),
            "check_out_date": str(res.check_out_date),
            "nights": res.nights,
            "adults": res.adults,
            "children": res.children,
            "advance_amount": float(res.advance_amount or 0),
            "total_estimated_charges": float(res.total_estimated_charges or 0),
            "payment_status": res.payment_status,
            "special_requests": res.special_requests,
            "rooms": [
                {
                    "room_id": str(rr.room_id) if rr.room_id else None,
                    "room_number": assigned_rooms_map[rr.room_id].room_number if (rr.room_id and rr.room_id in assigned_rooms_map) else None,
                    "room_category_id": str(rr.room_category_id),
                    "nightly_rate": float(rr.nightly_rate or 0),
                }
                for rr in rr_list
            ],
            "created_at": res.created_at.isoformat() if res.created_at else None,
        })

    return {"rooms": rooms_data, "reservations": reservations_data}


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

    if payload.early_check_in_fee > 0 and res.folio:
        db.add(HotelFolioItem(
            folio_id=res.folio.id,
            source_module="Room",
            reference_id=f"ECI-{uuid.uuid4().hex[:6]}",
            description="Early check-in fee",
            amount=payload.early_check_in_fee,
            posted_by=current_user.id,
        ))
        res.folio.total_charges = Decimal(str(res.folio.total_charges or 0)) + payload.early_check_in_fee
        res.folio.balance_due = res.folio.total_charges + Decimal(str(res.folio.total_taxes or 0)) - Decimal(str(res.folio.total_payments or 0))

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
    res.actual_check_in_at = datetime.utcnow()
    room.status = "Occupied"
    db.commit()
    return {
        "status": "CheckedIn",
        "room_number": room.room_number,
        "folio_id": res.folio.id if res.folio else None,
        "actual_check_in_at": res.actual_check_in_at.isoformat(),
        "early_check_in_fee": float(payload.early_check_in_fee),
        "balance_due": float(res.folio.balance_due) if res.folio else 0.0,
    }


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


@router.post("/folios/{folio_id}/items", status_code=status.HTTP_201_CREATED)
def add_folio_item(
    folio_id: UUID,
    payload: FolioItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add an optional charge to a guest folio and recalculate folio totals."""
    folio = db.query(HotelFolio).filter(HotelFolio.id == folio_id).first()
    if not folio:
        raise HTTPException(status_code=404, detail="Folio not found")

    prop = db.query(HotelProperty).filter(HotelProperty.id == folio.property_id).first()
    if current_user.tenant_id and prop and prop.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this folio")

    amount = payload.amount if payload.amount is not None else round(payload.quantity * payload.unit_price, 2)
    unit_price = payload.unit_price if payload.unit_price > 0 else (
        (amount / payload.quantity).quantize(Decimal("0.01")) if payload.quantity > 0 else amount
    )

    item = HotelFolioItem(
        folio_id=folio.id,
        source_module=payload.item_type,
        item_type=payload.item_type,
        reference_id=f"OPT-{uuid.uuid4().hex[:8].upper()}",
        description=payload.description,
        quantity=payload.quantity,
        unit_price=unit_price,
        amount=amount,
        notes=payload.notes,
        posted_by=current_user.id,
    )
    db.add(item)
    db.flush()

    total_charges = (
        db.query(func.coalesce(func.sum(HotelFolioItem.amount), 0))
        .filter(HotelFolioItem.folio_id == folio.id)
        .scalar()
    )
    folio.total_charges = Decimal(str(total_charges or 0))
    folio.balance_due = max(
        Decimal("0.00"),
        folio.total_charges + Decimal(str(folio.total_taxes or 0)) - Decimal(str(folio.total_payments or 0)),
    )
    if folio.balance_due > 0:
        folio.status = "Open"
        if folio.reservation:
            folio.reservation.payment_status = "Partial" if Decimal(str(folio.total_payments or 0)) > 0 else "Pending"

    db.commit()
    db.refresh(item)
    db.refresh(folio)
    return {
        "item": {
            "id": str(item.id),
            "folio_id": str(item.folio_id),
            "item_type": item.item_type,
            "source_module": item.source_module,
            "description": item.description,
            "quantity": float(item.quantity or 1),
            "unit_price": float(item.unit_price or 0),
            "amount": float(item.amount),
            "notes": item.notes,
            "posted_at": item.posted_at.isoformat() if item.posted_at else None,
        },
        "folio": {
            "id": str(folio.id),
            "folio_number": folio.folio_number,
            "status": folio.status,
            "total_charges": float(folio.total_charges or 0),
            "total_taxes": float(folio.total_taxes or 0),
            "total_payments": float(folio.total_payments or 0),
            "balance_due": float(folio.balance_due or 0),
        },
    }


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


# --- Amenities CRUD ---
@router.get("/amenities")
def list_amenities(
    property_id: Optional[UUID] = None,
    category: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from models.hotel_property import HotelAmenity

    tenant_id = current_user.tenant_id or current_user.id
    query = db.query(HotelAmenity).filter(HotelAmenity.tenant_id == tenant_id)
    if property_id:
        query = query.filter(HotelAmenity.property_id == property_id)
    if category:
        query = query.filter(HotelAmenity.category == category)
    return query.order_by(HotelAmenity.created_at.desc()).all()


from schemas.hotel import AmenityCreate, AmenityUpdate


@router.post("/amenities", status_code=status.HTTP_201_CREATED)
def create_amenity(
    payload: AmenityCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from models.hotel_property import HotelAmenity

    data = payload.model_dump()
    data["property_id"] = payload.property_id or current_user.outlet_id
    data["tenant_id"] = current_user.tenant_id or current_user.id
    amenity = HotelAmenity(**data)
    db.add(amenity)
    db.commit()
    db.refresh(amenity)
    return amenity


@router.put("/amenities/{amenity_id}")
@router.patch("/amenities/{amenity_id}")
def update_amenity(
    amenity_id: UUID,
    payload: AmenityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from models.hotel_property import HotelAmenity

    amenity = db.query(HotelAmenity).filter(HotelAmenity.id == amenity_id).first()
    if not amenity:
        raise HTTPException(status_code=404, detail="Amenity not found")

    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(amenity, k, v)
    db.commit()
    db.refresh(amenity)
    return amenity


@router.delete("/amenities/{amenity_id}")
def delete_amenity(
    amenity_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from models.hotel_property import HotelAmenity

    amenity = db.query(HotelAmenity).filter(HotelAmenity.id == amenity_id).first()
    if not amenity:
        raise HTTPException(status_code=404, detail="Amenity not found")

    db.delete(amenity)
    db.commit()
    return {"status": "Deleted", "id": str(amenity_id)}


# ============================================================
# Hotel Pricing Rules & Default Price History
# ============================================================

@router.patch("/room-categories/{category_id}/base-price", response_model=RoomCategoryResponse)
def update_category_base_price(
    category_id: UUID,
    payload: RoomCategoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a room category's default base_price (JSON) and log to pricing history."""
    category = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.id == category_id,
        HotelRoomCategory.tenant_id == current_user.tenant_id,
    ).first()
    if not category:
        raise HTTPException(status_code=404, detail="Room category not found")

    if payload.base_price is None:
        raise HTTPException(status_code=400, detail="base_price is required")

    prev_price = category.base_price
    category.base_price = payload.base_price
    if prev_price != payload.base_price:
        record_pricing_history(
            db,
            tenant_id=category.tenant_id,
            property_id=category.property_id,
            room_category_id=category.id,
            action="DEFAULT_PRICE_UPDATED",
            previous_base_price=prev_price,
            new_base_price=payload.base_price,
            notes=payload.reason or f"Default base_price updated for '{category.name}'",
            current_user=current_user,
        )

    db.commit()
    db.refresh(category)
    return category


@router.get("/pricing-rules", response_model=List[PricingRuleResponse])
def list_pricing_rules(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    room_category_id: Optional[UUID] = None,
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List pricing rules scoped to property_id (and optional building/category/active filters)."""
    q = db.query(HotelPricingRule).filter(
        HotelPricingRule.property_id == property_id,
        HotelPricingRule.tenant_id == current_user.tenant_id,
    )
    if building_id is not None:
        q = q.filter(HotelPricingRule.building_id == building_id)
    if room_category_id is not None:
        q = q.filter(HotelPricingRule.room_category_id == room_category_id)
    if is_active is not None:
        q = q.filter(HotelPricingRule.is_active == is_active)
    return q.order_by(HotelPricingRule.priority.desc(), HotelPricingRule.created_at.desc()).all()


@router.post("/pricing-rules", response_model=PricingRuleResponse, status_code=status.HTTP_201_CREATED)
def create_pricing_rule(
    payload: PricingRuleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a pricing rule (discount / markup / flat override) and record audit history."""
    prop = db.query(HotelProperty).filter(
        HotelProperty.id == payload.property_id,
        HotelProperty.tenant_id == current_user.tenant_id,
    ).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")

    if payload.room_category_id:
        cat = db.query(HotelRoomCategory).filter(
            HotelRoomCategory.id == payload.room_category_id,
            HotelRoomCategory.property_id == payload.property_id,
        ).first()
        if not cat:
            raise HTTPException(status_code=404, detail="Room category not found for this property")

    rule = HotelPricingRule(
        tenant_id=prop.tenant_id,
        created_by=current_user.id,
        **payload.model_dump(),
    )
    db.add(rule)
    db.flush()

    record_pricing_history(
        db,
        tenant_id=prop.tenant_id,
        property_id=prop.id,
        room_category_id=rule.room_category_id,
        pricing_rule_id=rule.id,
        action="RULE_CREATED",
        rule_name=rule.name,
        adjustment_type=rule.adjustment_type,
        percentage=rule.percentage,
        flat_override=rule.flat_override,
        notes=rule.reason,
        current_user=current_user,
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.get("/pricing-rules/calculate")
def preview_effective_rate(
    property_id: UUID,
    category_id: UUID,
    check_in_date: Optional[date] = None,
    check_out_date: Optional[date] = None,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Preview effective nightly rate for a category + dates after applying active pricing rules."""
    cat = db.query(HotelRoomCategory).filter(
        HotelRoomCategory.id == category_id,
        HotelRoomCategory.property_id == property_id,
        HotelRoomCategory.tenant_id == current_user.tenant_id,
    ).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Room category not found")

    result = calculate_effective_rate(
        db,
        property_id=property_id,
        category=cat,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        building_id=building_id,
    )
    return {
        "property_id": str(property_id),
        "category_id": str(cat.id),
        "category_name": cat.name,
        **result,
    }


@router.get("/pricing-rules/history", response_model=List[PricingHistoryResponse])
def get_pricing_history(
    property_id: UUID,
    room_category_id: Optional[UUID] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch pricing rule & default base_price change audit history."""
    q = db.query(HotelPricingHistory).filter(
        HotelPricingHistory.property_id == property_id,
        HotelPricingHistory.tenant_id == current_user.tenant_id,
    )
    if room_category_id is not None:
        q = q.filter(HotelPricingHistory.room_category_id == room_category_id)
    return q.order_by(HotelPricingHistory.created_at.desc()).offset(offset).limit(limit).all()


@router.patch("/pricing-rules/{rule_id}", response_model=PricingRuleResponse)
def update_pricing_rule(
    rule_id: UUID,
    payload: PricingRuleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a pricing rule and record audit history."""
    rule = db.query(HotelPricingRule).filter(
        HotelPricingRule.id == rule_id,
        HotelPricingRule.tenant_id == current_user.tenant_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Pricing rule not found")

    updates = payload.model_dump(exclude_unset=True)
    new_start = updates.get("start_date", rule.start_date)
    new_end = updates.get("end_date", rule.end_date)
    if new_start and new_end and new_end < new_start:
        raise HTTPException(status_code=400, detail="end_date must be on or after start_date")

    for k, v in updates.items():
        setattr(rule, k, v)

    record_pricing_history(
        db,
        tenant_id=rule.tenant_id,
        property_id=rule.property_id,
        room_category_id=rule.room_category_id,
        pricing_rule_id=rule.id,
        action="RULE_UPDATED",
        rule_name=rule.name,
        adjustment_type=rule.adjustment_type,
        percentage=rule.percentage,
        flat_override=rule.flat_override,
        notes=rule.reason,
        current_user=current_user,
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.patch("/pricing-rules/{rule_id}/toggle", response_model=PricingRuleResponse)
def toggle_pricing_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle a pricing rule's is_active flag and record audit history."""
    rule = db.query(HotelPricingRule).filter(
        HotelPricingRule.id == rule_id,
        HotelPricingRule.tenant_id == current_user.tenant_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Pricing rule not found")

    rule.is_active = not rule.is_active
    record_pricing_history(
        db,
        tenant_id=rule.tenant_id,
        property_id=rule.property_id,
        room_category_id=rule.room_category_id,
        pricing_rule_id=rule.id,
        action="RULE_TOGGLED",
        rule_name=rule.name,
        adjustment_type=rule.adjustment_type,
        percentage=rule.percentage,
        flat_override=rule.flat_override,
        notes=f"Rule {'activated' if rule.is_active else 'deactivated'}",
        current_user=current_user,
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/pricing-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pricing_rule(
    rule_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a pricing rule and record audit history."""
    rule = db.query(HotelPricingRule).filter(
        HotelPricingRule.id == rule_id,
        HotelPricingRule.tenant_id == current_user.tenant_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Pricing rule not found")

    record_pricing_history(
        db,
        tenant_id=rule.tenant_id,
        property_id=rule.property_id,
        room_category_id=rule.room_category_id,
        pricing_rule_id=rule.id,
        action="RULE_DELETED",
        rule_name=rule.name,
        adjustment_type=rule.adjustment_type,
        percentage=rule.percentage,
        flat_override=rule.flat_override,
        notes=rule.reason,
        current_user=current_user,
    )
    db.delete(rule)
    db.commit()
    return None
