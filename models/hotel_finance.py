import uuid
from datetime import datetime, date
from sqlalchemy import Column, String, Integer, Numeric, Boolean, Date, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from .database import Base


# --- Module 12: Double-Entry Accounting ---
class HotelChartOfAccounts(Base):
    __tablename__ = "hotel_chart_of_accounts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    code = Column(String(30), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    account_type = Column(String(30), nullable=False)  # Asset, Liability, Equity, Revenue, Expense
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelJournalEntry(Base):
    __tablename__ = "hotel_journal_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    entry_date = Column(Date, default=date.today, index=True)
    reference_type = Column(String(50), nullable=True)  # Folio, Banquet, Purchase, DayClose
    reference_id = Column(String(100), nullable=True)
    narration = Column(Text, nullable=True)
    created_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    lines = relationship("HotelJournalLine", back_populates="entry", cascade="all, delete-orphan")


class HotelJournalLine(Base):
    __tablename__ = "hotel_journal_lines"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    journal_entry_id = Column(UUID(as_uuid=True), ForeignKey("hotel_journal_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(UUID(as_uuid=True), ForeignKey("hotel_chart_of_accounts.id", ondelete="RESTRICT"), nullable=False, index=True)
    cost_centre = Column(String(60), nullable=True)
    debit = Column(Numeric(14, 2), default=0, nullable=False)
    credit = Column(Numeric(14, 2), default=0, nullable=False)

    entry = relationship("HotelJournalEntry", back_populates="lines")


# --- Module 09: Banquet & Events ---
class HotelBanquetHall(Base):
    __tablename__ = "hotel_banquet_halls"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    capacity = Column(Integer, nullable=False, default=100)
    base_rent = Column(Numeric(12, 2), default=0)
    amenities = Column(JSONB, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelEventBooking(Base):
    __tablename__ = "hotel_event_bookings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    hall_id = Column(UUID(as_uuid=True), ForeignKey("hotel_banquet_halls.id", ondelete="RESTRICT"), nullable=False, index=True)
    client_name = Column(String(150), nullable=False)
    client_phone = Column(String(30), nullable=False)
    event_type = Column(String(50), nullable=False)  # Wedding, Corporate, Birthday
    event_date = Column(Date, nullable=False, index=True)
    hall_rent = Column(Numeric(12, 2), default=0)
    catering_amount = Column(Numeric(12, 2), default=0)
    decoration_amount = Column(Numeric(12, 2), default=0)
    additional_services = Column(Numeric(12, 2), default=0)
    total_quotation = Column(Numeric(14, 2), default=0)
    advance_paid = Column(Numeric(14, 2), default=0)
    status = Column(String(30), default="Confirmed")  # Enquiry, Quoted, Confirmed, Completed, Cancelled
    created_at = Column(DateTime, default=datetime.utcnow)


# --- Modules 10 & 11: Inventory & Purchase ---
class HotelInventoryItem(Base):
    __tablename__ = "hotel_inventory_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    store_name = Column(String(120), nullable=False, default="Main Store")
    department = Column(String(60), nullable=False, default="General")
    name = Column(String(150), nullable=False)
    category = Column(String(60), nullable=False)  # Linen, Toiletries, Food, Beverage, Maintenance
    unit = Column(String(20), default="pcs")
    current_stock = Column(Numeric(12, 3), default=0)
    min_stock_alert = Column(Numeric(12, 3), default=0)


class HotelStockLedger(Base):
    __tablename__ = "hotel_stock_ledger"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    movement_type = Column(String(30), nullable=False)  # StockIn, StockOut, Transfer, Wastage, Audit
    quantity = Column(Numeric(12, 3), nullable=False)
    reference = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelVendor(Base):
    __tablename__ = "hotel_vendors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    phone = Column(String(30))
    gstin = Column(String(20))
    outstanding_balance = Column(Numeric(14, 2), default=0)


class HotelPurchaseOrder(Base):
    __tablename__ = "hotel_purchase_orders"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="RESTRICT"), nullable=False, index=True)
    po_number = Column(String(40), unique=True, nullable=False)
    total_amount = Column(Numeric(14, 2), default=0)
    status = Column(String(30), default="Requisition")  # Requisition, Approved, Ordered, GRNReceived, Invoiced, Paid
    items = Column(JSONB, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)
