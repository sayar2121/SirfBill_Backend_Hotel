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
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    hall_type = Column(String(60), default="Banquet Hall")  # Banquet Hall, Conference Room, Lawn & Hall, Boardroom
    floor_number = Column(Integer, nullable=True)
    capacity = Column(Integer, nullable=False, default=100)
    base_rent = Column(Numeric(12, 2), default=0)
    pricing_by_event_type = Column(JSONB, default=dict)  # e.g. {"Wedding": {"hall_rent": 80000, "per_plate": 1200}, ...}
    amenities = Column(JSONB, default=list)
    photos = Column(JSONB, default=list)
    area_sqft = Column(Numeric(10, 2), nullable=True)
    dimensions = Column(String(100), nullable=True)
    theater_capacity = Column(Integer, nullable=True)
    banquet_capacity = Column(Integer, nullable=True)
    catering_included = Column(Boolean, default=False)
    is_outdoor = Column(Boolean, default=False)
    parking_slots = Column(Integer, nullable=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    # Manual status override: "Available", "Maintenance", "Inactive"
    # When set, this overrides computed status from bookings
    status = Column(String(30), default="Available", index=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    @property
    def current_status(self) -> str:
        """
        Computed live status based on bookings and manual override.
        Priority: manual status override > booking-derived status.
        Returns: "Available" | "Booked" | "Quoted" | "Maintenance" | "Inactive"
        """
        # Manual override takes precedence
        if self.status in ("Dirty", "Assigned", "Cleaning", "Inspection", "Maintenance", "Inactive"):
            return self.status
        if not self.is_active:
            return "Inactive"
        
        # This will be computed in the query/serialization layer using bookings
        # Default fallback
        return "Available"

    @property
    def next_booking_date(self):
        """
        Returns the next booking date (date object) or None.
        Computed in serialization layer from active bookings.
        """
        return None


class HotelBanquetPackage(Base):
    __tablename__ = "hotel_banquet_packages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    category = Column(String(50), default="Catering")  # Catering, Decoration, Rental, AV, Additional
    event_type = Column(String(50), nullable=True)  # Optional: Wedding, Corporate, Birthday, or null for all
    price = Column(Numeric(12, 2), nullable=False, default=0)
    unit = Column(String(30), default="flat")  # flat, per_plate, per_day, per_hour
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelEventBooking(Base):
    __tablename__ = "hotel_event_bookings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    hall_id = Column(UUID(as_uuid=True), ForeignKey("hotel_banquet_halls.id", ondelete="RESTRICT"), nullable=False, index=True)
    booking_code = Column(String(40), unique=True, nullable=True, index=True)
    event_title = Column(String(200), nullable=True)
    client_name = Column(String(150), nullable=False)
    client_phone = Column(String(30), nullable=False)
    client_email = Column(String(150), nullable=True)
    event_type = Column(String(50), nullable=False)  # Wedding, Corporate, Birthday, etc.
    event_date = Column(Date, nullable=False, index=True)
    event_end_date = Column(Date, nullable=True, index=True)
    days_count = Column(Integer, default=1, nullable=False)
    start_time = Column(String(10), nullable=True)
    end_time = Column(String(10), nullable=True)
    expected_guests = Column(Integer, default=50)
    hall_rent = Column(Numeric(12, 2), default=0)
    catering_amount = Column(Numeric(12, 2), default=0)
    decoration_amount = Column(Numeric(12, 2), default=0)
    additional_services = Column(Numeric(12, 2), default=0)
    discount_amount = Column(Numeric(12, 2), default=0)
    discount_percentage = Column(Numeric(6, 2), default=0)
    tax_amount = Column(Numeric(12, 2), default=0)
    total_quotation = Column(Numeric(14, 2), default=0)
    advance_paid = Column(Numeric(14, 2), default=0)
    balance_due = Column(Numeric(14, 2), default=0)
    payment_status = Column(String(30), default="Pending")  # Pending, Partial, Paid
    packages = Column(JSONB, default=list)
    client_documents = Column(JSONB, default=list)
    notes = Column(Text, nullable=True)
    status = Column(String(30), default="Confirmed")  # Enquiry, Quoted, Confirmed, Completed, Cancelled
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HotelEventPayment(Base):
    __tablename__ = "hotel_event_payments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    booking_id = Column(UUID(as_uuid=True), ForeignKey("hotel_event_bookings.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = Column(Numeric(14, 2), nullable=False)
    mode = Column(String(30), default="Cash")
    reference_no = Column(String(100), nullable=True)
    cashier_id = Column(UUID(as_uuid=True), nullable=True)
    paid_at = Column(DateTime, default=datetime.utcnow)


# --- Modules 10 & 11: Inventory & Purchase ---
class HotelInventoryItem(Base):
    __tablename__ = "hotel_inventory_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="SET NULL"), nullable=True, index=True)
    store_name = Column(String(120), nullable=False, default="Main Store")
    department = Column(String(60), nullable=False, default="General")
    item_code = Column(String(40), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    category = Column(String(60), nullable=False)  # Linen, Toiletries, Food, Beverage, Maintenance
    unit = Column(String(20), default="pcs")
    current_stock = Column(Numeric(12, 3), default=0)
    min_stock_alert = Column(Numeric(12, 3), default=0)
    reorder_qty = Column(Numeric(12, 3), default=0)
    unit_cost = Column(Numeric(12, 2), default=0)
    hsn_code = Column(String(40), nullable=True)
    gst_rate = Column(Numeric(6, 2), default=0)
    storage_location = Column(String(150), nullable=True)
    photo_url = Column(String(500), nullable=True)
    notes = Column(Text, nullable=True)
    batch_number = Column(String(80), nullable=True)
    expiry_date = Column(Date, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HotelStockLedger(Base):
    __tablename__ = "hotel_stock_ledger"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=True, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    item_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    movement_type = Column(String(30), nullable=False)  # IN, OUT, StockIn, StockOut, Transfer, Wastage, Audit, Adjustment, Consumption
    quantity = Column(Numeric(12, 3), nullable=False)
    unit_cost = Column(Numeric(12, 2), nullable=True)
    reference = Column(String(100), nullable=True)
    reference_no = Column(String(100), nullable=True)
    department = Column(String(80), nullable=True)
    notes = Column(Text, nullable=True)
    performed_by = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class HotelVendor(Base):
    __tablename__ = "hotel_vendors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    vendor_code = Column(String(40), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    contact_person = Column(String(150), nullable=True)
    phone = Column(String(30))
    email = Column(String(150), nullable=True)
    gstin = Column(String(20))
    pan_number = Column(String(30), nullable=True)
    address = Column(Text, nullable=True)
    category = Column(String(80), nullable=True)
    payment_terms = Column(String(80), nullable=True)
    bank_name = Column(String(150), nullable=True)
    account_number = Column(String(60), nullable=True)
    ifsc_code = Column(String(30), nullable=True)
    notes = Column(Text, nullable=True)
    opening_balance = Column(Numeric(14, 2), default=0)
    outstanding_balance = Column(Numeric(14, 2), default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class HotelPurchaseOrder(Base):
    __tablename__ = "hotel_purchase_orders"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = Column(UUID(as_uuid=True), ForeignKey("hotel_buildings.id", ondelete="SET NULL"), nullable=True, index=True)
    vendor_id = Column(UUID(as_uuid=True), ForeignKey("hotel_vendors.id", ondelete="RESTRICT"), nullable=False, index=True)
    requisition_id = Column(UUID(as_uuid=True), ForeignKey("hotel_purchase_requisitions.id", ondelete="SET NULL"), nullable=True, index=True)
    store_id = Column(UUID(as_uuid=True), ForeignKey("hotel_inventory_stores.id", ondelete="SET NULL"), nullable=True, index=True)
    po_number = Column(String(40), unique=True, nullable=False)
    category = Column(String(80), nullable=True)
    order_date = Column(Date, default=date.today)
    expected_date = Column(Date, nullable=True)
    total_amount = Column(Numeric(14, 2), default=0)
    status = Column(String(30), default="Draft")  # Draft, Sent, Partial, Received, Cancelled
    items = Column(JSONB, default=list)
    notes = Column(Text, nullable=True)
    pdf_url = Column(String(500), nullable=True)
    email_sent = Column(Boolean, default=False)
    email_sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
