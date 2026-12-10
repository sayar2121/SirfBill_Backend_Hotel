import uuid
from sqlalchemy import Column, String, DateTime, Boolean, Numeric, Text, JSON, UUID as SQLUUID, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from .database import Base
from utils.timezone import get_current_time


class RestaurantOutlet(Base):
    """
    Restaurant outlet/branch. Represents a physical location of a restaurant.
    """
    __tablename__ = "restaurant_outlets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid())
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    shop_id = Column(UUID(as_uuid=True), ForeignKey('shops.id', ondelete='SET NULL'), nullable=True, index=True)
    name = Column(String(150), nullable=False)
    code = Column(String(50), nullable=True, index=True)
    timezone = Column(String(50), nullable=False, default='Asia/Kolkata')
    currency = Column(String(10), nullable=False, default='INR')
    service_settings = Column(JSON, nullable=True)
    allow_negative_stock = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    address = Column(Text, nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    pin_code = Column(String(20), nullable=True)
    country = Column(String(100), nullable=True, default='India')
    phone = Column(String(50), nullable=True)
    email = Column(String(120), nullable=True)
    outlet_type = Column(String(100), nullable=True)
    gstin = Column(String(50), nullable=True)
    fssai = Column(String(50), nullable=True)
    invoice_prefix = Column(String(50), nullable=True)
    tax_rate = Column(Numeric(5, 2), nullable=True, default=5.0)
    opening_time = Column(String(20), nullable=True)
    closing_time = Column(String(20), nullable=True)
    weekly_closing = Column(String(50), nullable=True)
    description = Column(Text, nullable=True)
    logo_url = Column(String, nullable=True)
    upi_id = Column(String(100), nullable=True)
    bank_name = Column(String(100), nullable=True)
    bank_account_no = Column(String(50), nullable=True)
    bank_ifsc = Column(String(30), nullable=True)
    bank_branch = Column(String(100), nullable=True)
    bank_account_name = Column(String(150), nullable=True)

    created_at = Column(DateTime, default=get_current_time, nullable=False)
    updated_at = Column(DateTime, default=get_current_time, onupdate=get_current_time, nullable=False)

    # Relationships
    shop = relationship("Shop", backref="outlets")