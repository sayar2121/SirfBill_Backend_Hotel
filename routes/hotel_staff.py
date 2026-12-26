import os
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile, status, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from dependencies import get_current_user, resolve_effective_building_id
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty, HotelBuilding
from models.hotel_staff import (
    HotelStaffMember,
    HotelStaffShift,
    HotelStaffAttendance,
    HotelStaffLeave,
    HotelStaffPayroll,
    HotelStaffAdvance,
    HotelStaffActivityLog,
)
from models.hotel_operations import HotelHousekeepingTask
from schemas.hotel_staff import (
    StaffMemberCreate,
    StaffMemberUpdate,
    ShiftCreate,
    AttendanceCreate,
    LeaveCreate,
    LeaveStatusUpdate,
    PayrollUpdate,
    AdvanceCreate,
    AdvanceStatusUpdate,
)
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


def _log_staff_activity(db: Session, property_id: UUID, action: str, module: str, details: str, current_user: User, staff_id: Optional[UUID] = None):
    db.add(HotelStaffActivityLog(
        property_id=property_id,
        staff_id=staff_id,
        action=action,
        module=module,
        details=details,
        performed_by=current_user.id,
    ))


# --- HR & Staff Management Endpoints ---
@router.get("")
def list_hr_staff(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    department: Optional[str] = None,
    designation: Optional[str] = None,
    work_status: Optional[str] = None,
    search: Optional[str] = Query(None, alias="q"),
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelStaffMember).filter(HotelStaffMember.property_id == property_id)
    if eff_b_id is not None:
        q = q.filter(HotelStaffMember.building_id == eff_b_id)
    if department:
        q = q.filter(func.lower(HotelStaffMember.department) == department.strip().lower())
    if designation:
        q = q.filter(func.lower(HotelStaffMember.designation) == designation.strip().lower())
    if work_status:
        q = q.filter(func.lower(HotelStaffMember.work_status) == work_status.strip().lower())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        q = q.filter(
            or_(
                HotelStaffMember.full_name.ilike(pattern),
                HotelStaffMember.phone.ilike(pattern),
                HotelStaffMember.employee_code.ilike(pattern),
                HotelStaffMember.email.ilike(pattern),
                HotelStaffMember.designation.ilike(pattern),
            )
        )
    if is_active is not None:
        q = q.filter(HotelStaffMember.is_active == is_active)
    return q.order_by(HotelStaffMember.created_at.desc()).all()


@router.post("", status_code=status.HTTP_201_CREATED)
def create_hr_staff(payload: StaffMemberCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    data = payload.model_dump()
    data["building_id"] = eff_b_id
    member = HotelStaffMember(
        tenant_id=current_user.tenant_id or current_user.id,
        employee_code=f"EMP-{uuid.uuid4().hex[:6].upper()}",
        **data,
    )
    db.add(member)
    db.flush()
    _log_staff_activity(db, payload.property_id, "STAFF_CREATED", "Staff", f"Created {member.full_name} ({member.employee_code})", current_user, member.id)
    db.commit()
    db.refresh(member)
    return member


@router.post("/{staff_id}/photo")
async def upload_staff_photo(
    staff_id: UUID,
    file: UploadFile = File(..., description="Staff profile photo (.jpg, .jpeg, .png, .webp)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload or replace a staff member's profile photo."""
    member = db.query(HotelStaffMember).filter(HotelStaffMember.id == staff_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Staff member not found")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise HTTPException(status_code=400, detail="Invalid file type. Allowed: .jpg, .jpeg, .png, .webp")

    upload_dir = os.path.join("uploads", "staff", str(staff_id))
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"profile_{uuid.uuid4().hex[:8]}{ext}"
    file_path = os.path.join(upload_dir, filename)
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    member.profile_photo_url = f"/uploads/staff/{staff_id}/{filename}"
    _log_staff_activity(db, member.property_id, "STAFF_PHOTO_UPDATED", "Staff", f"Updated profile photo for {member.full_name}", current_user, member.id)
    db.commit()
    db.refresh(member)
    return member


@router.get("/shifts")
def list_staff_shifts(
    property_id: UUID,
    staff_id: Optional[UUID] = None,
    shift_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(HotelStaffShift).filter(HotelStaffShift.property_id == property_id)
    if staff_id:
        q = q.filter(HotelStaffShift.staff_id == staff_id)
    if shift_date:
        q = q.filter(HotelStaffShift.shift_date == shift_date)
    return q.order_by(HotelStaffShift.shift_date.desc(), HotelStaffShift.start_time.asc()).all()


_SHIFT_TIME_DEFAULTS = {
    "morning": ("08:00", "16:00"),
    "afternoon": ("14:00", "22:00"),
    "evening": ("16:00", "00:00"),
    "night": ("00:00", "08:00"),
}


@router.post("/shifts", status_code=status.HTTP_201_CREATED)
def create_staff_shift(payload: ShiftCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    data = payload.model_dump()
    default_start, default_end = _SHIFT_TIME_DEFAULTS.get(payload.shift_name.strip().lower(), ("09:00", "17:00"))
    if not data.get("start_time"):
        data["start_time"] = default_start
    if not data.get("end_time"):
        data["end_time"] = default_end
    shift = HotelStaffShift(**data)
    db.add(shift)
    _log_staff_activity(db, payload.property_id, "SHIFT_ASSIGNED", "Shifts", f"{payload.shift_name} on {payload.shift_date}", current_user, payload.staff_id)
    db.commit()
    db.refresh(shift)
    return shift


@router.get("/attendance")
def list_staff_attendance(
    property_id: UUID,
    staff_id: Optional[UUID] = None,
    attendance_date: Optional[date] = Query(None, alias="date"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(HotelStaffAttendance).filter(HotelStaffAttendance.property_id == property_id)
    if staff_id:
        q = q.filter(HotelStaffAttendance.staff_id == staff_id)
    if attendance_date:
        q = q.filter(HotelStaffAttendance.date == attendance_date)
    return q.order_by(HotelStaffAttendance.date.desc()).all()


@router.post("/attendance", status_code=status.HTTP_201_CREATED)
def record_staff_attendance(payload: AttendanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    existing = db.query(HotelStaffAttendance).filter(
        HotelStaffAttendance.property_id == payload.property_id,
        HotelStaffAttendance.staff_id == payload.staff_id,
        HotelStaffAttendance.date == payload.date,
    ).first()
    if existing:
        existing.status = payload.status
        existing.check_in_time = payload.check_in_time
        existing.check_out_time = payload.check_out_time
        existing.notes = payload.notes
        att = existing
    else:
        att = HotelStaffAttendance(**payload.model_dump())
        db.add(att)
    _log_staff_activity(db, payload.property_id, "ATTENDANCE_MARKED", "Attendance", f"{payload.date}: {payload.status}", current_user, payload.staff_id)
    db.commit()
    db.refresh(att)
    return att


@router.get("/leaves")
def list_staff_leaves(
    property_id: UUID,
    staff_id: Optional[UUID] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(HotelStaffLeave).filter(HotelStaffLeave.property_id == property_id)
    if staff_id:
        q = q.filter(HotelStaffLeave.staff_id == staff_id)
    if status_filter:
        q = q.filter(HotelStaffLeave.status == status_filter)
    return q.order_by(HotelStaffLeave.created_at.desc()).all()


@router.post("/leaves", status_code=status.HTTP_201_CREATED)
def create_staff_leave(payload: LeaveCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=400, detail="end_date must be on or after start_date")
    leave = HotelStaffLeave(**payload.model_dump())
    db.add(leave)
    _log_staff_activity(db, payload.property_id, "LEAVE_REQUESTED", "Leaves", f"{payload.leave_type} ({payload.start_date} to {payload.end_date})", current_user, payload.staff_id)
    db.commit()
    db.refresh(leave)
    return leave


@router.patch("/leaves/{leave_id}")
def update_leave_status(leave_id: UUID, payload: LeaveStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    leave = db.query(HotelStaffLeave).filter(HotelStaffLeave.id == leave_id).first()
    if not leave:
        raise HTTPException(status_code=404, detail="Leave request not found")
    if payload.status not in ("Pending", "Approved", "Rejected"):
        raise HTTPException(status_code=400, detail="status must be Pending, Approved, or Rejected")
    leave.status = payload.status
    leave.approved_by = current_user.id
    _log_staff_activity(db, leave.property_id, f"LEAVE_{payload.status.upper()}", "Leaves", f"Leave {leave.id} -> {payload.status}", current_user, leave.staff_id)
    db.commit()
    db.refresh(leave)
    return leave


@router.get("/payroll")
def list_staff_payroll(
    property_id: UUID,
    month: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    target_month = month or datetime.utcnow().strftime("%Y-%m")
    rows = db.query(HotelStaffPayroll).filter(
        HotelStaffPayroll.property_id == property_id,
        HotelStaffPayroll.month == target_month,
    ).all()
    if not rows:
        active_staff = db.query(HotelStaffMember).filter(
            HotelStaffMember.property_id == property_id,
            HotelStaffMember.is_active == True,
        ).all()
        for st in active_staff:
            p = HotelStaffPayroll(
                property_id=property_id,
                staff_id=st.id,
                month=target_month,
                base_salary=st.base_salary,
                net_salary=st.base_salary,
            )
            db.add(p)
        if active_staff:
            db.commit()
            rows = db.query(HotelStaffPayroll).filter(
                HotelStaffPayroll.property_id == property_id,
                HotelStaffPayroll.month == target_month,
            ).all()
    return rows


@router.patch("/payroll/{payroll_id}")
def update_staff_payroll(payroll_id: UUID, payload: PayrollUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    p = db.query(HotelStaffPayroll).filter(HotelStaffPayroll.id == payroll_id).first()
    if not p:
        raise HTTPException(status_code=404, detail="Payroll record not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    p.net_salary = max(
        Decimal(str(p.base_salary or 0))
        + Decimal(str(p.overtime_amount or 0))
        + Decimal(str(p.bonus_amount or 0))
        - Decimal(str(p.deductions or 0))
        - Decimal(str(p.advance_deducted or 0)),
        Decimal("0.00"),
    )
    if payload.status == "Paid" and p.paid_at is None:
        p.paid_at = datetime.utcnow()
    _log_staff_activity(db, p.property_id, "PAYROLL_UPDATED", "Payroll", f"Month {p.month}: net={p.net_salary}, status={p.status}", current_user, p.staff_id)
    db.commit()
    db.refresh(p)
    return p


@router.get("/advances")
def list_staff_advances(property_id: UUID, staff_id: Optional[UUID] = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    q = db.query(HotelStaffAdvance).filter(HotelStaffAdvance.property_id == property_id)
    if staff_id:
        q = q.filter(HotelStaffAdvance.staff_id == staff_id)
    return q.order_by(HotelStaffAdvance.created_at.desc()).all()


@router.post("/advances", status_code=status.HTTP_201_CREATED)
def create_staff_advance(payload: AdvanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    adv = HotelStaffAdvance(**payload.model_dump())
    db.add(adv)
    _log_staff_activity(db, payload.property_id, "ADVANCE_REQUESTED", "Advances", f"Amount: {payload.amount}", current_user, payload.staff_id)
    db.commit()
    db.refresh(adv)
    return adv


@router.patch("/advances/{advance_id}")
def update_staff_advance(advance_id: UUID, payload: AdvanceStatusUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    adv = db.query(HotelStaffAdvance).filter(HotelStaffAdvance.id == advance_id).first()
    if not adv:
        raise HTTPException(status_code=404, detail="Advance record not found")
    adv.status = payload.status
    adv.approved_by = current_user.id
    _log_staff_activity(db, adv.property_id, f"ADVANCE_{payload.status.upper()}", "Advances", f"Advance {adv.id} -> {payload.status}", current_user, adv.staff_id)
    db.commit()
    db.refresh(adv)
    return adv


@router.get("/performance")
def get_staff_performance(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    staff_list = db.query(HotelStaffMember).filter(HotelStaffMember.property_id == property_id).all()
    results = []
    for st in staff_list:
        total_att = db.query(HotelStaffAttendance).filter(HotelStaffAttendance.staff_id == st.id).count()
        present_att = db.query(HotelStaffAttendance).filter(
            HotelStaffAttendance.staff_id == st.id,
            HotelStaffAttendance.status.in_(["Present", "HalfDay"]),
        ).count()
        shifts_count = db.query(HotelStaffShift).filter(HotelStaffShift.staff_id == st.id).count()
        tasks_completed = db.query(HotelHousekeepingTask).filter(
            HotelHousekeepingTask.property_id == property_id,
            HotelHousekeepingTask.assigned_to == st.id,
            HotelHousekeepingTask.status.in_(["Clean", "Available", "Inspected"]),
        ).count()
        results.append({
            "staff_id": str(st.id),
            "employee_code": st.employee_code,
            "full_name": st.full_name,
            "department": st.department,
            "total_attendance_days": total_att,
            "present_days": present_att,
            "attendance_rate": round((present_att / total_att) * 100, 1) if total_att > 0 else 0.0,
            "shifts_assigned": shifts_count,
            "tasks_completed": tasks_completed,
        })
    return results


@router.get("/activity-logs")
def get_staff_activity_logs(
    property_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return (
        db.query(HotelStaffActivityLog)
        .filter(HotelStaffActivityLog.property_id == property_id)
        .order_by(HotelStaffActivityLog.created_at.desc())
        .limit(limit)
        .all()
    )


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


@router.patch("/{user_id}")
def update_staff(
    user_id: UUID,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update HR staff member OR building department login."""
    hr_member = db.query(HotelStaffMember).filter(HotelStaffMember.id == user_id).first()
    if hr_member:
        parsed = StaffMemberUpdate.model_validate(payload)
        for k, v in parsed.model_dump(exclude_unset=True).items():
            setattr(hr_member, k, v)
        _log_staff_activity(db, hr_member.property_id, "STAFF_UPDATED", "Staff", f"Updated {hr_member.full_name}", current_user, hr_member.id)
        db.commit()
        db.refresh(hr_member)
        return hr_member

    assign_req = StaffAssignRequest.model_validate(payload)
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
    if assign_req.phone != staff.phone:
        existing = db.query(User).filter(User.phone == assign_req.phone, User.id != user_id).first()
        if existing:
            raise HTTPException(status_code=400, detail="Phone number already in use")
    
    # Update fields
    staff.name = assign_req.name
    staff.phone = assign_req.phone
    if assign_req.email is not None:
        staff.email = assign_req.email
    if assign_req.password:
        staff.password = assign_req.password
    
    staff.updated_at = datetime.utcnow()
    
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
    """Delete HR staff member OR deactivate building department login."""
    hr_member = db.query(HotelStaffMember).filter(HotelStaffMember.id == user_id).first()
    if hr_member:
        _log_staff_activity(db, hr_member.property_id, "STAFF_DELETED", "Staff", f"Deleted {hr_member.full_name}", current_user, hr_member.id)
        db.delete(hr_member)
        db.commit()
        return {"status": "Deleted", "id": str(user_id)}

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


# ============================================================
# Simplified Staff Management with User-Friendly Roles
# ============================================================

# Map user-friendly role names to system roles
ROLE_MAPPING = {
    "manager": "building_manager",
    "receptionist": "front_desk",
    "front_desk": "front_desk",
    "housekeeping": "housekeeping",
    "accounts": "accounts",
    "storekeeper": "inventory",
    "inventory": "inventory",
    "security": "security",
    "maintenance": "maintenance",
    "bell_desk": "bell_desk",
    "concierge": "concierge",
}

REVERSE_ROLE_MAPPING = {v: k for k, v in ROLE_MAPPING.items()}

SYSTEM_ROLES = list(set(ROLE_MAPPING.values()))
USER_FRIENDLY_ROLES = list(ROLE_MAPPING.keys())


class StaffCreateRequest(BaseModel):
    """Create staff with user-friendly role names"""
    name: str
    phone: Optional[str] = None  # Optional: if not provided, auto-generates login ID
    email: Optional[EmailStr] = None
    password: Optional[str] = None  # Optional: if not provided, auto-generates
    role: str  # User-friendly role: manager, receptionist, housekeeping, accounts, storekeeper, etc.
    is_active: bool = True


class StaffCreateMultipleRequest(BaseModel):
    """Create multiple staff at once"""
    staff_list: List[StaffCreateRequest]


class StaffResponseExtended(BaseModel):
    """Extended staff response with user-friendly role"""
    id: UUID
    outlet_id: UUID
    role: str  # System role
    role_display: str  # User-friendly role
    phone: str
    name: str
    email: Optional[str]
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


def _get_role_display(system_role: str) -> str:
    """Convert system role to user-friendly display name"""
    return REVERSE_ROLE_MAPPING.get(system_role, system_role)


def _validate_and_map_role(user_friendly_role: str) -> str:
    """Validate and map user-friendly role to system role"""
    role_lower = user_friendly_role.lower().strip()
    if role_lower not in ROLE_MAPPING:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid role '{user_friendly_role}'. Valid roles: {USER_FRIENDLY_ROLES}"
        )
    return ROLE_MAPPING[role_lower]


def _generate_login_id(building_code: str, role: str) -> str:
    """Generate a unique login ID for staff"""
    role_prefixes = {
        "building_manager": "MGR",
        "front_desk": "FD",
        "housekeeping": "HK",
        "inventory": "INV",
        "accounts": "ACC",
        "security": "SEC",
        "maintenance": "MAINT",
        "bell_desk": "BELL",
        "concierge": "CONC",
    }
    prefix = role_prefixes.get(role, role[:3].upper())
    return f"BLD-{building_code}-{prefix}-{uuid.uuid4().hex[:4].upper()}"


@router.get("/buildings/{building_id}/roles")
def get_available_roles(
    building_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get available roles for staff creation"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    # Get current staff count per role
    staff_counts = {}
    staff = db.query(User).filter(User.outlet_id == building_id).all()
    for s in staff:
        display_role = _get_role_display(s.role)
        staff_counts[display_role] = staff_counts.get(display_role, 0) + 1
    
    return {
        "building_id": building_id,
        "available_roles": USER_FRIENDLY_ROLES,
        "role_descriptions": {
            "manager": "Building Manager - Overall building operations",
            "receptionist": "Front Desk Receptionist - Check-in/out, reservations",
            "housekeeping": "Housekeeping Staff - Room cleaning, maintenance",
            "accounts": "Accounts Staff - Billing, payments, folios",
            "storekeeper": "Storekeeper/Inventory - Stock management, supplies",
            "security": "Security Staff - Building security",
            "maintenance": "Maintenance Staff - Repairs, upkeep",
            "bell_desk": "Bell Desk - Luggage, guest assistance",
            "concierge": "Concierge - Guest services, bookings",
        },
        "current_staff_counts": staff_counts
    }


@router.get("/buildings/{building_id}/staff-by-role")
def get_staff_by_role(
    building_id: UUID,
    role: Optional[str] = Query(None, description="Filter by user-friendly role"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get staff for a building, optionally filtered by role"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    query = db.query(User).filter(User.outlet_id == building_id)
    
    if role:
        system_role = _validate_and_map_role(role)
        query = query.filter(User.role == system_role)
    
    staff = query.all()
    
    # Convert to extended response with user-friendly roles
    result = []
    for s in staff:
        result.append(StaffResponseExtended(
            id=s.id,
            outlet_id=s.outlet_id,
            role=s.role,
            role_display=_get_role_display(s.role),
            phone=s.phone,
            name=s.name,
            email=s.email,
            is_active=s.is_active,
            created_at=s.created_at
        ))
    
    return {
        "building_id": building_id,
        "building_name": building.name,
        "total_staff": len(result),
        "staff": result
    }


@router.get("/buildings/{building_id}/staff/{user_id}", response_model=StaffResponseExtended)
def get_staff_by_id(
    building_id: UUID,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a specific staff member"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    staff = db.query(User).filter(User.id == user_id, User.outlet_id == building_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    return StaffResponseExtended(
        id=staff.id,
        outlet_id=staff.outlet_id,
        role=staff.role,
        role_display=_get_role_display(staff.role),
        phone=staff.phone,
        name=staff.name,
        email=staff.email,
        is_active=staff.is_active,
        created_at=staff.created_at
    )


@router.post("/buildings/{building_id}/staff", response_model=StaffResponseExtended, status_code=status.HTTP_201_CREATED)
def create_staff(
    building_id: UUID,
    payload: StaffCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new staff member with user-friendly role"""
    import uuid
    
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    # Validate and map role
    system_role = _validate_and_map_role(payload.role)
    
    # Check phone uniqueness if provided
    if payload.phone:
        existing = db.query(User).filter(User.phone == payload.phone).first()
        if existing:
            raise HTTPException(status_code=400, detail="Phone number already in use")
    
    # Generate login_id based on building code and role
    building_code = building.code or building.name[:3].upper()
    login_id = payload.phone or _generate_login_id(building_code, system_role)
    password = payload.password or uuid.uuid4().hex[:8]
    
    # Check if generated login_id is unique
    existing_login = db.query(User).filter(User.phone == login_id).first()
    if existing_login:
        # Try with a different random suffix
        login_id = _generate_login_id(building_code, system_role)
    
    staff = User(
        tenant_id=building.tenant_id if hasattr(building, 'tenant_id') else current_user.tenant_id,
        outlet_id=building_id,
        role=system_role,
        phone=login_id,
        name=payload.name,
        email=payload.email,
        password=password,
        is_active=payload.is_active,
    )
    db.add(staff)
    db.commit()
    db.refresh(staff)
    
    return StaffResponseExtended(
        id=staff.id,
        outlet_id=staff.outlet_id,
        role=staff.role,
        role_display=_get_role_display(staff.role),
        phone=staff.phone,
        name=staff.name,
        email=staff.email,
        is_active=staff.is_active,
        created_at=staff.created_at
    )


@router.post("/buildings/{building_id}/staff/bulk", status_code=status.HTTP_201_CREATED)
def create_multiple_staff(
    building_id: UUID,
    payload: StaffCreateMultipleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create multiple staff members at once"""
    import uuid
    
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    if len(payload.staff_list) > 20:
        raise HTTPException(status_code=400, detail="Cannot create more than 20 staff at once")
    
    building_code = building.code or building.name[:3].upper()
    created_staff = []
    errors = []
    
    for idx, staff_req in enumerate(payload.staff_list):
        try:
            system_role = _validate_and_map_role(staff_req.role)
            
            # Check phone uniqueness if provided
            if staff_req.phone:
                existing = db.query(User).filter(User.phone == staff_req.phone).first()
                if existing:
                    errors.append({"index": idx, "error": f"Phone {staff_req.phone} already in use"})
                    continue
            
            login_id = staff_req.phone or _generate_login_id(building_code, system_role)
            password = staff_req.password or uuid.uuid4().hex[:8]
            
            # Ensure unique login_id
            existing_login = db.query(User).filter(User.phone == login_id).first()
            if existing_login:
                login_id = _generate_login_id(building_code, system_role)
            
            staff = User(
                tenant_id=building.tenant_id if hasattr(building, 'tenant_id') else current_user.tenant_id,
                outlet_id=building_id,
                role=system_role,
                phone=login_id,
                name=staff_req.name,
                email=staff_req.email,
                password=password,
                is_active=staff_req.is_active,
            )
            db.add(staff)
            db.flush()
            
            created_staff.append(StaffResponseExtended(
                id=staff.id,
                outlet_id=staff.outlet_id,
                role=staff.role,
                role_display=_get_role_display(staff.role),
                phone=staff.phone,
                name=staff.name,
                email=staff.email,
                is_active=staff.is_active,
                created_at=staff.created_at
            ))
        except Exception as e:
            errors.append({"index": idx, "error": str(e)})
    
    db.commit()
    
    return {
        "building_id": building_id,
        "created_count": len(created_staff),
        "errors_count": len(errors),
        "created_staff": created_staff,
        "errors": errors
    }


@router.patch("/buildings/{building_id}/staff/{user_id}", response_model=StaffResponseExtended)
def update_staff_details(
    building_id: UUID,
    user_id: UUID,
    payload: StaffCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update staff member details"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    staff = db.query(User).filter(User.id == user_id, User.outlet_id == building_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    # Validate and map role
    system_role = _validate_and_map_role(payload.role)
    
    # Check phone uniqueness if changed
    if payload.phone and payload.phone != staff.phone:
        existing = db.query(User).filter(User.phone == payload.phone, User.id != user_id).first()
        if existing:
            raise HTTPException(status_code=400, detail="Phone number already in use")
    
    # Update fields
    staff.role = system_role
    if payload.phone:
        staff.phone = payload.phone
    staff.name = payload.name
    if payload.email is not None:
        staff.email = payload.email
    if payload.password:
        staff.password = payload.password
    staff.is_active = payload.is_active
    
    db.commit()
    db.refresh(staff)
    
    return StaffResponseExtended(
        id=staff.id,
        outlet_id=staff.outlet_id,
        role=staff.role,
        role_display=_get_role_display(staff.role),
        phone=staff.phone,
        name=staff.name,
        email=staff.email,
        is_active=staff.is_active,
        created_at=staff.created_at
    )


@router.post("/buildings/{building_id}/staff/{user_id}/reset-password")
def reset_staff_password_simple(
    building_id: UUID,
    user_id: UUID,
    new_password: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Reset staff password (auto-generate if not provided)"""
    
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    staff = db.query(User).filter(User.id == user_id, User.outlet_id == building_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    import uuid
    password = new_password or uuid.uuid4().hex[:8]
    staff.password = password
    db.commit()
    db.refresh(staff)
    
    return {
        "user_id": staff.id,
        "name": staff.name,
        "role_display": _get_role_display(staff.role),
        "new_password": password,
        "message": "Password reset successfully"
    }


@router.delete("/buildings/{building_id}/staff/{user_id}")
def deactivate_staff_member(
    building_id: UUID,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Deactivate a staff member (soft delete)"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    staff = db.query(User).filter(User.id == user_id, User.outlet_id == building_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    # Prevent deactivating the last building_manager
    if staff.role == "building_manager":
        managers = db.query(User).filter(
            User.outlet_id == building_id,
            User.role == "building_manager",
            User.is_active == True
        ).count()
        if managers <= 1:
            raise HTTPException(status_code=400, detail="Cannot deactivate the last building manager")
    
    staff.is_active = False
    db.commit()
    
    return {
        "status": "deactivated",
        "user_id": user_id,
        "name": staff.name,
        "role_display": _get_role_display(staff.role),
        "message": f"{staff.name} ({_get_role_display(staff.role)}) deactivated successfully"
    }


@router.patch("/buildings/{building_id}/staff/{user_id}/activate")
def activate_staff_member(
    building_id: UUID,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Activate a previously deactivated staff member"""
    building = db.query(HotelBuilding).filter(HotelBuilding.id == building_id).first()
    if not building:
        raise HTTPException(status_code=404, detail="Building not found")
    
    # Verify access
    if current_user.role not in ["hotel_admin", "building_manager"]:
        raise HTTPException(status_code=403, detail="Not authorized")
    
    if current_user.role == "building_manager" and current_user.outlet_id != building_id:
        raise HTTPException(status_code=403, detail="Not authorized for this building")
    
    staff = db.query(User).filter(User.id == user_id, User.outlet_id == building_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff not found")
    
    staff.is_active = True
    db.commit()
    db.refresh(staff)
    
    return {
        "status": "activated",
        "user_id": staff.id,
        "name": staff.name,
        "role_display": _get_role_display(staff.role),
        "message": f"{staff.name} ({_get_role_display(staff.role)}) activated successfully"
    }


# ============================================================
# Self-Service Endpoints (Staff can update their own credentials)
# ============================================================

class SelfPasswordUpdate(BaseModel):
    """Staff self-service password update"""
    current_password: str
    new_password: str


class SelfLoginIdUpdate(BaseModel):
    """Staff self-service login ID (phone) update"""
    current_password: str
    new_login_id: str


class SelfProfileUpdate(BaseModel):
    """Staff self-service profile update"""
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    current_password: Optional[str] = None  # Required if changing email


# Staff roles that can use self-service endpoints
STAFF_ROLES = [
    "front_desk", "housekeeping", "inventory", "accounts", 
    "security", "maintenance", "bell_desk", "concierge"
]

ADMIN_ROLES = ["hotel_admin", "building_manager"]

def _verify_staff_role(current_user: User):
    """Verify the current user is a staff member (not admin)"""
    if current_user.role in ADMIN_ROLES:
        raise HTTPException(
            status_code=403, 
            detail="Admins and managers should use the admin endpoints (/api/hotel/staff/buildings/{building_id}/staff/{user_id}) to manage staff credentials"
        )
    if current_user.role not in STAFF_ROLES:
        raise HTTPException(
            status_code=403, 
            detail=f"Role '{current_user.role}' cannot use self-service endpoints"
        )


@router.post("/me/change-password")
def change_own_password(
    payload: SelfPasswordUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Staff can change their own password (requires current password)
    
    Note: hotel_admin and building_manager should use the admin endpoint 
    PATCH /api/hotel/staff/buildings/{building_id}/staff/{user_id} with password field
    """
    # Verify this is a staff role (not admin/manager)
    _verify_staff_role(current_user)
    
    # Verify current password (plain text comparison)
    if current_user.password != payload.current_password:
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    
    # Validate new password
    if len(payload.new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters")
    
    if payload.new_password == current_user.password:
        raise HTTPException(status_code=400, detail="New password must be different from current password")
    
    current_user.password = payload.new_password
    db.commit()
    db.refresh(current_user)
    
    return {
        "message": "Password changed successfully",
        "user_id": current_user.id,
        "name": current_user.name,
        "role_display": _get_role_display(current_user.role)
    }


@router.post("/me/change-login-id")
def change_own_login_id(
    payload: SelfLoginIdUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Staff can change their own login ID (phone field) - requires current password
    
    Note: hotel_admin and building_manager should use the admin endpoint 
    PATCH /api/hotel/staff/buildings/{building_id}/staff/{user_id} with phone field
    """
    # Verify this is a staff role (not admin/manager)
    _verify_staff_role(current_user)
    
    # Verify current password (plain text comparison)
    if current_user.password != payload.current_password:
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    
    # Validate new login ID
    new_login_id = payload.new_login_id.strip()
    if not new_login_id:
        raise HTTPException(status_code=400, detail="New login ID cannot be empty")
    
    if len(new_login_id) < 4:
        raise HTTPException(status_code=400, detail="Login ID must be at least 4 characters")
    
    # Check if login ID is already in use by another user
    existing = db.query(User).filter(User.phone == new_login_id, User.id != current_user.id).first()
    if existing:
        raise HTTPException(status_code=400, detail="This login ID is already in use")
    
    # Check if it's the same as current
    if new_login_id == current_user.phone:
        raise HTTPException(status_code=400, detail="New login ID must be different from current")
    
    old_login_id = current_user.phone
    current_user.phone = new_login_id
    db.commit()
    db.refresh(current_user)
    
    return {
        "message": "Login ID changed successfully",
        "user_id": current_user.id,
        "name": current_user.name,
        "role_display": _get_role_display(current_user.role),
        "old_login_id": old_login_id,
        "new_login_id": new_login_id
    }


@router.patch("/me/profile")
def update_own_profile(
    payload: SelfProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Staff can update their own profile (name, email)
    
    Note: hotel_admin and building_manager should use the admin endpoint 
    PATCH /api/hotel/staff/buildings/{building_id}/staff/{user_id}
    """
    # Verify this is a staff role (not admin/manager)
    _verify_staff_role(current_user)
    
    # If changing email, require current password for verification
    if payload.email is not None and payload.email != current_user.email:
        if not payload.current_password:
            raise HTTPException(status_code=400, detail="Current password required to change email")
        if current_user.password != payload.current_password:
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        
        # Check if email is already in use
        existing = db.query(User).filter(User.email == payload.email, User.id != current_user.id).first()
        if existing:
            raise HTTPException(status_code=400, detail="Email already in use")
    
    update_data = payload.model_dump(exclude_unset=True, exclude={"current_password"})
    
    for field, value in update_data.items():
        setattr(current_user, field, value)
    
    db.commit()
    db.refresh(current_user)
    
    return {
        "message": "Profile updated successfully",
        "user_id": current_user.id,
        "name": current_user.name,
        "email": current_user.email,
        "role_display": _get_role_display(current_user.role),
        "login_id": current_user.phone
    }


@router.get("/me")
def get_own_profile(
    current_user: User = Depends(get_current_user)
):
    """Get current staff member's own profile
    
    Note: hotel_admin and building_manager should use the admin endpoint 
    GET /api/hotel/staff/buildings/{building_id}/staff/{user_id}
    """
    # Verify this is a staff role (not admin/manager)
    _verify_staff_role(current_user)
    
    return {
        "user_id": current_user.id,
        "building_id": current_user.outlet_id,
        "role": current_user.role,
        "role_display": _get_role_display(current_user.role),
        "login_id": current_user.phone,
        "name": current_user.name,
        "email": current_user.email,
        "is_active": current_user.is_active,
        "created_at": current_user.created_at
    }