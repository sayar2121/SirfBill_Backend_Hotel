import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Boolean, Date, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB

from .database import Base


class HotelStaffMember(Base):
    __tablename__ = "hotel_staff_members"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    employee_code = Column(String(40), unique=True, nullable=False, index=True)
    full_name = Column(String(150), nullable=False)
    gender = Column(String(20), default="Male", nullable=True)
    phone = Column(String(30), nullable=False)
    email = Column(String(150), nullable=True)
    department = Column(String(60), nullable=False, index=True)
    designation = Column(String(80), nullable=True)
    base_salary = Column(Numeric(12, 2), default=0, nullable=False)
    permissions = Column(JSONB, default=list, nullable=False)
    profile_photo_url = Column(String(500), nullable=True)
    joining_date = Column(Date, nullable=True)
    employment_type = Column(String(30), default="Full-Time", nullable=False)
    emergency_contact = Column(String(100), nullable=True)
    id_proof_type = Column(String(60), nullable=True)
    id_proof_number = Column(String(100), nullable=True)
    work_status = Column(String(30), default="Free", nullable=False)
    current_assignment_type = Column(String(30), nullable=True)
    current_assignment_label = Column(String(150), nullable=True)
    rating = Column(Numeric(3, 2), nullable=True)
    performance_notes = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class HotelStaffShift(Base):
    __tablename__ = "hotel_staff_shifts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(UUID(as_uuid=True), ForeignKey("hotel_staff_members.id", ondelete="CASCADE"), nullable=False, index=True)
    shift_name = Column(String(80), nullable=False)
    shift_date = Column(Date, nullable=False, index=True)
    start_time = Column(String(15), nullable=False)
    end_time = Column(String(15), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class HotelStaffAttendance(Base):
    __tablename__ = "hotel_staff_attendance"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(UUID(as_uuid=True), ForeignKey("hotel_staff_members.id", ondelete="CASCADE"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    status = Column(String(30), nullable=False, default="Present")  # Present, Absent, HalfDay, Late, OnLeave
    check_in_time = Column(String(15), nullable=True)
    check_out_time = Column(String(15), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class HotelStaffLeave(Base):
    __tablename__ = "hotel_staff_leaves"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(UUID(as_uuid=True), ForeignKey("hotel_staff_members.id", ondelete="CASCADE"), nullable=False, index=True)
    leave_type = Column(String(50), default="Casual")  # Casual, Sick, Earned, Unpaid
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    status = Column(String(30), default="Pending", nullable=False, index=True)  # Pending, Approved, Rejected
    approved_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class HotelStaffPayroll(Base):
    __tablename__ = "hotel_staff_payroll"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(UUID(as_uuid=True), ForeignKey("hotel_staff_members.id", ondelete="CASCADE"), nullable=False, index=True)
    month = Column(String(7), nullable=False, index=True)  # YYYY-MM
    base_salary = Column(Numeric(12, 2), default=0, nullable=False)
    overtime_amount = Column(Numeric(12, 2), default=0, nullable=False)
    bonus_amount = Column(Numeric(12, 2), default=0, nullable=False)
    deductions = Column(Numeric(12, 2), default=0, nullable=False)
    advance_deducted = Column(Numeric(12, 2), default=0, nullable=False)
    net_salary = Column(Numeric(12, 2), default=0, nullable=False)
    status = Column(String(30), default="Draft", nullable=False)  # Draft, Processed, Paid
    paid_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class HotelStaffAdvance(Base):
    __tablename__ = "hotel_staff_advances"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(UUID(as_uuid=True), ForeignKey("hotel_staff_members.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    reason = Column(Text, nullable=True)
    status = Column(String(30), default="Pending", nullable=False, index=True)  # Pending, Approved, Rejected, Repaid
    approved_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class HotelStaffActivityLog(Base):
    __tablename__ = "hotel_staff_activity_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    action = Column(String(80), nullable=False)
    module = Column(String(50), default="Staff")
    details = Column(Text, nullable=True)
    performed_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
