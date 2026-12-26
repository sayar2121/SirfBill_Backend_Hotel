import uuid
from datetime import datetime, date
from sqlalchemy import Column, String, Numeric, Boolean, Date, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB

from .database import Base


class HotelPurchaseRequisition(Base):
    __tablename__ = "hotel_purchase_requisitions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    req_number = Column(String(40), unique=True, nullable=False, index=True)
    department = Column(String(80), nullable=False)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    requested_by = Column(String(120), nullable=True)
    priority = Column(String(20), default="Medium")  # Low, Medium, High, Urgent
    items = Column(JSONB, default=list)
    notes = Column(Text, nullable=True)
    status = Column(String(30), default="Pending", index=True)  # Pending, Approved, Rejected, ConvertedToPO
    remarks = Column(Text, nullable=True)
    decided_by = Column(UUID(as_uuid=True), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelPurchaseGRN(Base):
    __tablename__ = "hotel_purchase_grns"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    grn_number = Column(String(40), unique=True, nullable=False, index=True)
    po_id = Column(UUID(as_uuid=True), ForeignKey("hotel_purchase_orders.id", ondelete="SET NULL"), nullable=True, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="RESTRICT"), nullable=False, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="RESTRICT"), nullable=False, index=True)
    received_date = Column(Date, default=date.today, nullable=False)
    invoice_ref = Column(String(80), nullable=True)
    invoice_number = Column(String(80), nullable=True)
    gstin = Column(String(30), nullable=True)
    gst_percentage = Column(Numeric(6, 2), default=0)
    gst_amount = Column(Numeric(14, 2), default=0)
    subtotal = Column(Numeric(14, 2), default=0)
    items = Column(JSONB, default=list)
    total_amount = Column(Numeric(14, 2), default=0)
    invoice_file_url = Column(String(500), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelPurchaseInvoice(Base):
    __tablename__ = "hotel_purchase_invoices"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="RESTRICT"), nullable=False, index=True)
    po_id = Column(UUID(as_uuid=True), ForeignKey("hotel_purchase_orders.id", ondelete="SET NULL"), nullable=True, index=True)
    grn_id = Column(UUID(as_uuid=True), ForeignKey("hotel_purchase_grns.id", ondelete="SET NULL"), nullable=True, index=True)
    invoice_number = Column(String(80), nullable=False, index=True)
    invoice_date = Column(Date, default=date.today, nullable=False)
    due_date = Column(Date, nullable=True)
    subtotal = Column(Numeric(14, 2), default=0)
    tax_amount = Column(Numeric(14, 2), default=0)
    total_amount = Column(Numeric(14, 2), default=0)
    paid_amount = Column(Numeric(14, 2), default=0)
    balance_due = Column(Numeric(14, 2), default=0)
    payment_status = Column(String(30), default="Unpaid", index=True)  # Unpaid, Partial, Paid
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelSupplierPayment(Base):
    __tablename__ = "hotel_supplier_payments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="RESTRICT"), nullable=False, index=True)
    invoice_id = Column(UUID(as_uuid=True), ForeignKey("hotel_purchase_invoices.id", ondelete="SET NULL"), nullable=True, index=True)
    payment_number = Column(String(40), unique=True, nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    payment_mode = Column(String(40), default="BankTransfer")
    reference_no = Column(String(100), nullable=True)
    payment_date = Column(Date, default=date.today, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelPurchaseReturn(Base):
    __tablename__ = "hotel_purchase_returns"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    return_number = Column(String(40), unique=True, nullable=False, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="RESTRICT"), nullable=False, index=True)
    grn_id = Column(UUID(as_uuid=True), ForeignKey("hotel_purchase_grns.id", ondelete="SET NULL"), nullable=True, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="RESTRICT"), nullable=False, index=True)
    items = Column(JSONB, default=list)
    total_return_amount = Column(Numeric(14, 2), default=0)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
