from datetime import date
from decimal import Decimal
from typing import Optional, List, Literal
from uuid import UUID
from pydantic import BaseModel, Field


class VendorCreate(BaseModel):
    property_id: UUID
    name: str
    contact_person: Optional[str] = None
    phone: str
    email: Optional[str] = None
    gstin: Optional[str] = None
    pan_number: Optional[str] = None
    address: Optional[str] = None
    category: Optional[str] = None
    payment_terms: Optional[str] = None
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc_code: Optional[str] = None
    notes: Optional[str] = None
    opening_balance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    is_active: bool = True


class VendorUpdate(BaseModel):
    name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    gstin: Optional[str] = None
    pan_number: Optional[str] = None
    address: Optional[str] = None
    category: Optional[str] = None
    payment_terms: Optional[str] = None
    bank_name: Optional[str] = None
    account_number: Optional[str] = None
    ifsc_code: Optional[str] = None
    notes: Optional[str] = None
    opening_balance: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    is_active: Optional[bool] = None


class RequisitionItemInput(BaseModel):
    item_id: Optional[UUID] = None
    item_name: str
    unit: str = "Pcs"
    quantity: Decimal = Field(..., gt=Decimal("0"))
    estimated_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))


class RequisitionCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    department: str
    store_id: Optional[UUID] = None
    requested_by: Optional[str] = None
    priority: Literal["Low", "Medium", "High", "Urgent"] = "Medium"
    items: List[RequisitionItemInput]
    notes: Optional[str] = None


class RequisitionDecision(BaseModel):
    status: Literal["Approved", "Rejected"]
    remarks: Optional[str] = None


class POItemInput(BaseModel):
    item_id: Optional[UUID] = None
    item_name: str
    unit: str = "Pcs"
    quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_price: Decimal = Field(..., ge=Decimal("0"))
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))


class PurchaseOrderCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    vendor_id: UUID
    requisition_id: Optional[UUID] = None
    store_id: Optional[UUID] = None
    category: Optional[str] = None
    order_date: Optional[date] = None
    expected_date: Optional[date] = None
    items: List[POItemInput]
    total_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    status: Literal["Draft", "Sent", "Partial", "Received", "Cancelled"] = "Draft"
    send_email: bool = False
    notes: Optional[str] = None


class PurchaseOrderUpdate(BaseModel):
    vendor_id: Optional[UUID] = None
    store_id: Optional[UUID] = None
    category: Optional[str] = None
    expected_date: Optional[date] = None
    items: Optional[List[POItemInput]] = None
    total_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    status: Optional[Literal["Draft", "Sent", "Partial", "Received", "Cancelled"]] = None
    notes: Optional[str] = None


class GRNItemInput(BaseModel):
    item_id: UUID
    received_qty: Decimal = Field(..., gt=Decimal("0"))
    batch_number: Optional[str] = None
    expiry_date: Optional[date] = None
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))


class GRNCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    po_id: Optional[UUID] = None
    vendor_id: UUID
    store_id: UUID
    received_date: Optional[date] = None
    invoice_ref: Optional[str] = None
    invoice_number: Optional[str] = None
    gstin: Optional[str] = None
    gst_percentage: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    gst_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    subtotal: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    total_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    items: List[GRNItemInput]
    notes: Optional[str] = None


class PurchaseInvoiceCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    vendor_id: UUID
    po_id: Optional[UUID] = None
    grn_id: Optional[UUID] = None
    invoice_number: str
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    subtotal: Decimal = Field(..., ge=Decimal("0"))
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    total_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    paid_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))


class SupplierPaymentCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    vendor_id: UUID
    invoice_id: Optional[UUID] = None
    amount: Decimal = Field(..., gt=Decimal("0"))
    payment_mode: str = "BankTransfer"
    reference_no: Optional[str] = None
    payment_date: Optional[date] = None
    notes: Optional[str] = None


class ReturnItemInput(BaseModel):
    item_id: UUID
    quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_cost: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    reason: str


class PurchaseReturnCreate(BaseModel):
    property_id: UUID
    building_id: Optional[UUID] = None
    vendor_id: UUID
    grn_id: Optional[UUID] = None
    store_id: UUID
    items: List[ReturnItemInput]
    total_return_amount: Optional[Decimal] = Field(default=None, ge=Decimal("0"))
    notes: Optional[str] = None
