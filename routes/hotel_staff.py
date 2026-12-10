from datetime import datetime
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from dependencies import get_current_user
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty, HotelBuilding
from pydantic import BaseModel, EmailStr


router = APIRouter(prefix="/api/hotel/staff", tags=["Hotel Staff"])


class StaffAssignRequest(BaseModel):
    """Assign/update staff member for a department login"""
    name: str
    phone: str
    email: Optional[EmailStr] = None
    password: Optional[str] = None  # Optional: if not provided, keeps existing


class StaffResponse(BaseModel):
    id: UUID
    outlet_id: UUID
    role: str
    phone: str
    name: str
    email: Optional[str]
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class StaffListResponse(BaseModel):
    building_id: UUID
    building_name: str
    staff: List[StaffResponse]


@router.get("/buildings/{building_id}", response_model=StaffListResponse)
def get_building_staff(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get all staff for a building"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access: user must be hotel_admin for this property or building_manager of this building
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    staff = db.query(User).filter(User.outlet_id == building_id).all()
    
    return {
        "building_id": building.id,
        "building_name": building.name,
        "staff": staff
    }


@router.patch("/{user_id}", response_model=StaffResponse)
def update_staff(
    user_id: UUID,
    payload: StaffAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update staff member details (assign person to login)"""
    staff = db.query(User).filter(User.id == user_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != staff.outlet_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    # Hotel admin can only edit staff in their property's buildings
    if current_user.role == "hotel_admin":
        building = db.query(HotelBuilding).filter(HotelBuilding.id == staff.outlet_id).first()
        if not building or building.property_id != current_user.outlet_id:
            raise HTTPException(status_code=403, detail="Not authorized for this staff")
    
    # Check if phone is already used by another user
    if payload.phone != staff.phone:
        existing = db.query(User).filter(User.phone == payload.phone, User.id != user_id).first()
        if existing:
            raise HTTPException(status_code=400, detail="Phone number already in use")
    
    # Update fields
    staff.name = payload.name
    staff.phone = payload.phone
    if payload.email is not None:
        staff.email = payload.email
    if payload.password:
        staff.password = payload.password
    
    staff.updated_at = datetime.utcnow()  # Note: User model doesn't have updated_at, but we can add it
    
    db.commit()
    db.refresh(staff)
    return staff


@router.post("/{user_id}/reset-password", response_model=StaffResponse)
def reset_staff_password(
    user_id: UUID,
    new_password: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Reset staff password (auto-generate if not provided)"""
    import uuid
    
    staff = db.query(User).filter(User.id == user_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != staff.outlet_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    password = new_password or uuid.uuid4().hex[:8]
    staff.password = password
    db.commit()
    db.refresh(staff)
    
    return staff


@router.delete("/{user_id}")
def deactivate_staff(
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Deactivate a staff member (soft delete)"""
    staff = db.query(User).filter(User.id == user_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != staff.outlet_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    # Prevent deactivating the last building_manager
    if staff.role == "building_manager":
        managers = db.query(User).filter(
            User.outlet_id == staff.outlet_id,
            User.role == "building_manager",
            User.is_active == True
        ).count()
        if managers <= 1:
            raise HTTPException(status_code=400, detail="Cannot deactivate the last building manager")
    
    staff.is_active = False
    db.commit()
    
    return {"status": "deactivated", "user_id": user_id}


@router.post("/buildings/{building_id}/create-additional", response_model=StaffResponse)
def create_additional_staff(
    building_id: UUID,
    payload: StaffAssignRequest,
    role: str,  # Query parameter: front_desk, housekeeping, inventory, accounts, etc.
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create additional staff for a department (e.g., 2nd front desk person)"""
    import uuid
    
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    # Validate role
    valid_roles = ["front_desk", "housekeeping", "inventory", "accounts", "building_manager", "security", "maintenance", "bell_desk", "concierge"]
    if role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Invalid role. Valid roles: {valid_roles}")
    
    # Check phone uniqueness
    existing = db.query(User).filter(User.phone == payload.phone).first()
    if existing:
        raise HTTPException(status_code=400, detail="Phone number already in use")
    
    # Generate login_id based on building code and role
    building_code = building.code or building.name[:3].upper()
    role_prefixes = {
        "front_desk": "FD",
        "housekeeping": "HK",
        "inventory": "INV",
        "accounts": "ACC",
        "building_manager": "MGR",
        "security": "SEC",
        "maintenance": "MAINT",
        "bell_desk": "BELL",
        "concierge": "CONC",
    }
    prefix = role_prefixes.get(role, role[:3].upper())
    login_id = f"BLD-{building_code}-{prefix}-{uuid.uuid4().hex[:4].upper()}"
    password = payload.password or uuid.uuid4().hex[:8]
    
    staff = User(
        tenant_id=building.tenant_id if hasattr(building, 'tenant_id') else current_user.tenant_id,
        outlet_id=building_id,
        role=role,
        phone=login_id if not payload.phone else payload.phone,  # Use provided phone or generated login_id
        name=payload.name,
        email=payload.email,
        password=password,
        is_active=True,
    )
    db.add(staff)
    db.commit()
    db.refresh(staff)
    
    return staff