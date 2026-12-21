import uuid
from datetime import datetime
from sqlalchemy import Column, String, Integer, Numeric, Date, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from .database import Base


class HotelGuest(Base):
    __tablename__ = "hotel_guests"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    property_id = Column(UUID(as_uuid=True), ForeignKey("hotel_properties.id", ondelete="CASCADE"), nullable=False, index=True)
    guest_code = Column(String(40), index=True)
    full_name = Column(String(150), nullable=False, index=True)
    phone = Column(String(30), nullable=False, index=True)
    email = Column(String(150), index=True)
    address = Column(Text)
    country = Column(String(80), default="India")
    category = Column(String(30), default="Regular")
    preferences = Column(JSONB, default=dict)
    id_documents = Column(JSONB, default=list)
    loyalty_points = Column(Integer, default=0)
    total_spending = Column(Numeric(14, 2), default=0)
    outstanding_balance = Column(Numeric(14, 2), default=0)
    dob = Column(Date, nullable=True)
    anniversary = Column(Date, nullable=True)
    gender = Column(String(30), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
