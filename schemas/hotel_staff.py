from datetime import date
from decimal import Decimal
from typing import Literal, Optional, List
from uuid import UUID
from pydantic import BaseModel, Field


class StaffMemberCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    full_name: str
    gender: Optional[Literal["Male", "Female", "Other"]] = "Male"
    phone: str
    email: Optional[str] = None
    department: str
    designation: Optional[str] = None
    base_salary: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    permissions: List[str] = Field(default_factory=list)
    profile_photo_url: Optional[str] = None
    joining_date: Optional[date] = None
    employment_type: str = "Full-Time"
    emergency_contact: Optional[str] = None
    id_proof_type: Optional[str] = None
    id_proof_number: Optional[str] = None
    work_status: str = "Free"
    current_assignment_type: Optional[str] = None
    current_assignment_label: Optional[str] = None
    rating: Optional[float] = Field(default=None, ge=0.0, le=5.0)
    performance_notes: Optional[str] = None
    is_active: bool = True


class StaffMemberUpdate(BaseModel):
    building_id: Optional[UUID] = None
    full_name: Optional[str] = None
    gender: Optional[Literal["Male", "Female", "Other"]] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    department: Optional[str] = None
    designation: Optional[str] = None
    base_salary: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    permissions: Optional[List[str]] = None
    profile_photo_url: Optional[str] = None
    joining_date: Optional[date] = None
    employment_type: Optional[str] = None
    emergency_contact: Optional[str] = None
    id_proof_type: Optional[str] = None
    id_proof_number: Optional[str] = None
    work_status: Optional[str] = None
    current_assignment_type: Optional[str] = None
    current_assignment_label: Optional[str] = None
    rating: Optional[float] = Field(default=None, ge=0.0, le=5.0)
    performance_notes: Optional[str] = None
    is_active: Optional[bool] = None


class ShiftCreate(BaseModel):
    property_id: UUID
    staff_id: UUID
    shift_name: str
    shift_date: date
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    notes: Optional[str] = None


class AttendanceCreate(BaseModel):
    property_id: UUID
    staff_id: UUID
    date: date
    status: str = "Present"  # Present, Absent, HalfDay, Late, OnLeave
    check_in_time: Optional[str] = None
    check_out_time: Optional[str] = None
    notes: Optional[str] = None


class LeaveCreate(BaseModel):
    property_id: UUID
    staff_id: UUID
    leave_type: str = "Casual"
    start_date: date
    end_date: date
    reason: Optional[str] = None


class LeaveStatusUpdate(BaseModel):
    status: str  # Approved, Rejected, Pending


class PayrollUpdate(BaseModel):
    overtime_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    bonus_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    deductions: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    advance_deducted: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    status: Optional[str] = None  # Draft, Processed, Paid


class AdvanceCreate(BaseModel):
    property_id: UUID
    staff_id: UUID
    amount: Decimal = Field(..., gt=Decimal("0.00"))
    reason: Optional[str] = None


class AdvanceStatusUpdate(BaseModel):
    status: str  # Approved, Rejected, Repaid
