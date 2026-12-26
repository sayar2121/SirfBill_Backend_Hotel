import os
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from dependencies import assert_building_access, get_current_user, resolve_effective_building_id
from utils.hotel_po_pdf import generate_po_pdf, send_po_email_with_pdf
from models.database import get_db
from models.user import User
from models.hotel_property import HotelProperty
from models.hotel_finance import (
    HotelInventoryItem,
    HotelStockLedger,
    HotelVendor,
    HotelPurchaseOrder,
)
from models.hotel_inventory import HotelInventoryStore, HotelInventoryBatch
from models.hotel_purchase import (
    HotelPurchaseRequisition,
    HotelPurchaseGRN,
    HotelPurchaseInvoice,
    HotelSupplierPayment,
    HotelPurchaseReturn,
)
from schemas.hotel_purchase import (
    VendorCreate,
    VendorUpdate,
    RequisitionCreate,
    RequisitionDecision,
    PurchaseOrderCreate,
    PurchaseOrderUpdate,
    GRNCreate,
    PurchaseInvoiceCreate,
    SupplierPaymentCreate,
    PurchaseReturnCreate,
)

router = APIRouter(prefix="/api/hotel/purchase", tags=["Hotel Purchase & Vendor Management"])


def _verify_property(db: Session, property_id: UUID, current_user: User) -> HotelProperty:
    prop = db.query(HotelProperty).filter(HotelProperty.id == property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Property not found")
    if current_user.tenant_id and prop.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this property")
    return prop


def _tenant_id(prop: HotelProperty, current_user: User) -> UUID:
    return current_user.tenant_id or prop.tenant_id


# --- 1. Vendors ---
@router.get("/vendors")
def list_vendors(
    property_id: UUID,
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    q = db.query(HotelVendor).filter(HotelVendor.property_id == property_id)
    if is_active is not None:
        q = q.filter(HotelVendor.is_active == is_active)
    return q.order_by(HotelVendor.created_at.desc()).all()


@router.post("/vendors", status_code=status.HTTP_201_CREATED)
def create_vendor(payload: VendorCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    v = HotelVendor(
        tenant_id=_tenant_id(prop, current_user),
        vendor_code=f"VND-{uuid.uuid4().hex[:6].upper()}",
        outstanding_balance=payload.opening_balance,
        **payload.model_dump(),
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


@router.patch("/vendors/{vendor_id}")
def update_vendor(vendor_id: UUID, payload: VendorUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    v = db.query(HotelVendor).filter(HotelVendor.id == vendor_id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found")
    _verify_property(db, v.property_id, current_user)
    for k, val in payload.model_dump(exclude_unset=True).items():
        setattr(v, k, val)
    db.commit()
    db.refresh(v)
    return v


@router.delete("/vendors/{vendor_id}")
def delete_vendor(vendor_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    v = db.query(HotelVendor).filter(HotelVendor.id == vendor_id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found")
    _verify_property(db, v.property_id, current_user)
    db.delete(v)
    db.commit()
    return {"status": "Deleted", "id": str(vendor_id)}


# --- 2. Purchase Requisitions ---
@router.get("/requisitions")
def list_requisitions(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    status_filter: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelPurchaseRequisition).filter(HotelPurchaseRequisition.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelPurchaseRequisition.building_id == eff_b_id)
    if status_filter:
        q = q.filter(HotelPurchaseRequisition.status == status_filter)
    return q.order_by(HotelPurchaseRequisition.created_at.desc()).all()


@router.post("/requisitions", status_code=status.HTTP_201_CREATED)
def create_requisition(payload: RequisitionCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    items_json = [
        {
            "item_id": str(it.item_id) if it.item_id else None,
            "item_name": it.item_name,
            "unit": it.unit,
            "quantity": float(it.quantity),
            "estimated_rate": float(it.estimated_rate),
        }
        for it in payload.items
    ]
    req = HotelPurchaseRequisition(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        building_id=eff_b_id,
        req_number=f"REQ-{uuid.uuid4().hex[:8].upper()}",
        department=payload.department,
        store_id=payload.store_id,
        requested_by=payload.requested_by,
        priority=payload.priority,
        items=items_json,
        notes=payload.notes,
        status="Pending",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return req


@router.patch("/requisitions/{req_id}/decision")
def decide_requisition(req_id: UUID, payload: RequisitionDecision, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    req = db.query(HotelPurchaseRequisition).filter(HotelPurchaseRequisition.id == req_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Requisition not found")
    _verify_property(db, req.property_id, current_user)
    req.status = payload.status
    req.remarks = payload.remarks
    req.decided_by = current_user.id
    req.decided_at = datetime.utcnow()
    db.commit()
    db.refresh(req)
    return req


# --- 3. Purchase Orders ---
@router.get("/orders")
def list_purchase_orders(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    status_filter: Optional[str] = None,
    vendor_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelPurchaseOrder).filter(HotelPurchaseOrder.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelPurchaseOrder.building_id == eff_b_id)
    if status_filter:
        q = q.filter(HotelPurchaseOrder.status == status_filter)
    if vendor_id:
        q = q.filter(HotelPurchaseOrder.vendor_id == vendor_id)
    return q.order_by(HotelPurchaseOrder.created_at.desc()).all()


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def create_purchase_order(payload: PurchaseOrderCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == payload.vendor_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    items_json = []
    computed_total = Decimal("0.00")
    for it in payload.items:
        line_sub = it.quantity * it.unit_price
        line_tax = line_sub * (it.tax_rate / Decimal("100"))
        computed_total += line_sub + line_tax
        items_json.append({
            "item_id": str(it.item_id) if it.item_id else None,
            "item_name": it.item_name,
            "unit": it.unit,
            "quantity": float(it.quantity),
            "unit_price": float(it.unit_price),
            "tax_rate": float(it.tax_rate),
        })

    po = HotelPurchaseOrder(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        building_id=eff_b_id,
        vendor_id=payload.vendor_id,
        requisition_id=payload.requisition_id,
        store_id=payload.store_id,
        po_number=f"PO-{uuid.uuid4().hex[:8].upper()}",
        category=payload.category,
        order_date=payload.order_date or date.today(),
        expected_date=payload.expected_date,
        items=items_json,
        total_amount=payload.total_amount if payload.total_amount is not None else round(computed_total, 2),
        status=payload.status,
        notes=payload.notes,
    )
    db.add(po)
    db.flush()

    po.pdf_url = generate_po_pdf(prop, vendor, po)

    if payload.send_email and vendor.email:
        sent, _ = send_po_email_with_pdf(vendor.email, prop.name, po.po_number, po.pdf_url)
        if sent:
            po.email_sent = True
            po.email_sent_at = datetime.utcnow()

    if payload.requisition_id:
        req = db.query(HotelPurchaseRequisition).filter(HotelPurchaseRequisition.id == payload.requisition_id).first()
        if req:
            req.status = "ConvertedToPO"

    db.commit()
    db.refresh(po)
    return po


@router.get("/orders/{po_id}/pdf")
def get_purchase_order_pdf(po_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    po = db.query(HotelPurchaseOrder).filter(HotelPurchaseOrder.id == po_id).first()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    prop = _verify_property(db, po.property_id, current_user)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == po.vendor_id).first()
    if not po.pdf_url or not os.path.exists(po.pdf_url.lstrip("/")):
        po.pdf_url = generate_po_pdf(prop, vendor, po)
        db.commit()
    return FileResponse(po.pdf_url.lstrip("/"), media_type="application/pdf", filename=f"{po.po_number}.pdf")


@router.post("/orders/{po_id}/send-email")
def send_purchase_order_email(po_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    po = db.query(HotelPurchaseOrder).filter(HotelPurchaseOrder.id == po_id).first()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    prop = _verify_property(db, po.property_id, current_user)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == po.vendor_id).first()
    if not vendor or not vendor.email:
        raise HTTPException(status_code=400, detail="Vendor email is not configured")

    if not po.pdf_url or not os.path.exists(po.pdf_url.lstrip("/")):
        po.pdf_url = generate_po_pdf(prop, vendor, po)

    sent, _ = send_po_email_with_pdf(vendor.email, prop.name, po.po_number, po.pdf_url)
    if sent:
        po.email_sent = True
        po.email_sent_at = datetime.utcnow()
    db.commit()
    db.refresh(po)
    return po


@router.patch("/orders/{po_id}")
def update_purchase_order(po_id: UUID, payload: PurchaseOrderUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    po = db.query(HotelPurchaseOrder).filter(HotelPurchaseOrder.id == po_id).first()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    _verify_property(db, po.property_id, current_user)
    data = payload.model_dump(exclude_unset=True)
    if "items" in data and payload.items is not None:
        po.items = [
            {
                "item_id": str(it.item_id) if it.item_id else None,
                "item_name": it.item_name,
                "unit": it.unit,
                "quantity": float(it.quantity),
                "unit_price": float(it.unit_price),
                "tax_rate": float(it.tax_rate),
            }
            for it in payload.items
        ]
        del data["items"]
    for k, v in data.items():
        setattr(po, k, v)
    db.commit()
    db.refresh(po)
    return po


# --- 4. Goods Received Note (GRN) ---
@router.get("/grns")
def list_grns(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelPurchaseGRN).filter(HotelPurchaseGRN.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelPurchaseGRN.building_id == eff_b_id)
    return q.order_by(HotelPurchaseGRN.created_at.desc()).all()


@router.post("/grns", status_code=status.HTTP_201_CREATED)
def create_grn(payload: GRNCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    tenant = _tenant_id(prop, current_user)
    store = db.query(HotelInventoryStore).filter(HotelInventoryStore.id == payload.store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    assert_building_access(db, current_user, store.building_id)

    grn_id = uuid.uuid4()
    grn_number = f"GRN-{uuid.uuid4().hex[:8].upper()}"
    total_amount = Decimal("0.00")
    items_json = []

    for entry in payload.items:
        item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == entry.item_id).with_for_update().first()
        if not item:
            raise HTTPException(status_code=404, detail=f"Inventory item {entry.item_id} not found")

        # If the item belongs to a different store, find or create matching item in target store_id
        target_item = item
        if item.store_id != payload.store_id:
            target_item = (
                db.query(HotelInventoryItem)
                .filter(
                    HotelInventoryItem.property_id == payload.property_id,
                    HotelInventoryItem.store_id == payload.store_id,
                    HotelInventoryItem.name == item.name,
                )
                .with_for_update()
                .first()
            )
            if not target_item:
                target_item = HotelInventoryItem(
                    tenant_id=tenant,
                    property_id=payload.property_id,
                    building_id=store.building_id,
                    store_id=store.id,
                    store_name=store.name,
                    department=store.department,
                    item_code=item.item_code,
                    name=item.name,
                    category=item.category,
                    unit=item.unit,
                    current_stock=Decimal("0"),
                    min_stock_alert=item.min_stock_alert,
                    reorder_qty=item.reorder_qty,
                    unit_cost=entry.unit_cost or item.unit_cost,
                    hsn_code=item.hsn_code,
                    gst_rate=item.gst_rate,
                )
                db.add(target_item)
                db.flush()

        target_item.current_stock = Decimal(str(target_item.current_stock or 0)) + entry.received_qty
        if entry.unit_cost > 0:
            target_item.unit_cost = entry.unit_cost
        batch_num = (entry.batch_number or "").strip() or grn_number
        target_item.batch_number = batch_num
        if entry.expiry_date:
            target_item.expiry_date = entry.expiry_date

        db.add(HotelInventoryBatch(
            tenant_id=tenant,
            property_id=payload.property_id,
            item_id=target_item.id,
            store_id=payload.store_id,
            batch_number=batch_num,
            quantity=entry.received_qty,
            unit_cost=entry.unit_cost or target_item.unit_cost or Decimal("0.00"),
            expiry_date=entry.expiry_date,
            received_date=payload.received_date or date.today(),
            grn_id=grn_id,
            grn_number=grn_number,
        ))

        db.add(HotelStockLedger(
            tenant_id=tenant,
            property_id=payload.property_id,
            store_id=payload.store_id,
            item_id=target_item.id,
            movement_type="IN",
            quantity=entry.received_qty,
            unit_cost=entry.unit_cost,
            reference=grn_number,
            reference_no=grn_number,
            notes=payload.notes,
            performed_by=current_user.id,
        ))

        total_amount += entry.received_qty * entry.unit_cost
        items_json.append({
            "item_id": str(entry.item_id),
            "received_qty": float(entry.received_qty),
            "batch_number": batch_num,
            "expiry_date": entry.expiry_date.isoformat() if entry.expiry_date else None,
            "unit_cost": float(entry.unit_cost),
        })

    vendor = db.query(HotelVendor).filter(HotelVendor.id == payload.vendor_id).first()
    items_subtotal = total_amount
    subtotal = payload.subtotal if payload.subtotal is not None else round(items_subtotal, 2)
    if payload.gst_amount is not None:
        gst_amount = payload.gst_amount
    elif payload.gst_percentage > 0:
        gst_amount = (subtotal * payload.gst_percentage / Decimal("100")).quantize(Decimal("0.01"))
    else:
        gst_amount = Decimal("0.00")
    final_total = payload.total_amount if payload.total_amount is not None else round(subtotal + gst_amount, 2)

    grn = HotelPurchaseGRN(
        id=grn_id,
        tenant_id=tenant,
        property_id=payload.property_id,
        building_id=eff_b_id or store.building_id,
        grn_number=grn_number,
        po_id=payload.po_id,
        vendor_id=payload.vendor_id,
        store_id=payload.store_id,
        received_date=payload.received_date or date.today(),
        invoice_ref=payload.invoice_ref or payload.invoice_number,
        invoice_number=payload.invoice_number or payload.invoice_ref,
        gstin=payload.gstin or (vendor.gstin if vendor else None),
        gst_percentage=payload.gst_percentage,
        gst_amount=gst_amount,
        subtotal=subtotal,
        items=items_json,
        total_amount=final_total,
        notes=payload.notes,
    )
    db.add(grn)
    db.flush()

    if payload.po_id:
        po = db.query(HotelPurchaseOrder).filter(HotelPurchaseOrder.id == payload.po_id).first()
        if po:
            all_grns = db.query(HotelPurchaseGRN).filter(HotelPurchaseGRN.po_id == po.id).all()
            received_by_item: dict[str, Decimal] = {}
            for g in all_grns:
                for gi in (g.items or []):
                    iid = str(gi.get("item_id"))
                    received_by_item[iid] = received_by_item.get(iid, Decimal("0")) + Decimal(str(gi.get("received_qty", 0)))
            ordered_items = po.items or []
            all_received = bool(ordered_items) and all(
                received_by_item.get(str(oi.get("item_id")), Decimal("0")) >= Decimal(str(oi.get("quantity", 0)))
                for oi in ordered_items
                if oi.get("item_id")
            )
            po.status = "Received" if all_received else "Partial"

    db.commit()
    db.refresh(grn)
    return grn


@router.post("/grns/{grn_id}/invoice-file")
async def upload_grn_invoice_file(
    grn_id: UUID,
    file: UploadFile = File(..., description="GRN invoice file (.pdf, .jpg, .jpeg, .png, .webp)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    grn = db.query(HotelPurchaseGRN).filter(HotelPurchaseGRN.id == grn_id).first()
    if not grn:
        raise HTTPException(status_code=404, detail="GRN not found")
    _verify_property(db, grn.property_id, current_user)

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".pdf", ".jpg", ".jpeg", ".png", ".webp"}:
        raise HTTPException(status_code=400, detail="Invalid file type. Allowed: .pdf, .jpg, .jpeg, .png, .webp")

    upload_dir = os.path.join("uploads", "inventory", "grns", str(grn_id))
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"invoice_{uuid.uuid4().hex[:8]}{ext}"
    file_path = os.path.join(upload_dir, filename)
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    grn.invoice_file_url = f"/uploads/inventory/grns/{grn_id}/{filename}"
    db.commit()
    db.refresh(grn)
    return grn


# --- 5. Purchase Invoices ---
@router.get("/invoices")
def list_invoices(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    vendor_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelPurchaseInvoice).filter(HotelPurchaseInvoice.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelPurchaseInvoice.building_id == eff_b_id)
    if vendor_id:
        q = q.filter(HotelPurchaseInvoice.vendor_id == vendor_id)
    return q.order_by(HotelPurchaseInvoice.invoice_date.desc(), HotelPurchaseInvoice.created_at.desc()).all()


@router.post("/invoices", status_code=status.HTTP_201_CREATED)
def create_invoice(payload: PurchaseInvoiceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == payload.vendor_id).with_for_update().first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    total = payload.total_amount if payload.total_amount is not None else (payload.subtotal + payload.tax_amount)
    balance_due = max(Decimal("0.00"), total - payload.paid_amount)
    p_status = "Paid" if balance_due == 0 else ("Partial" if payload.paid_amount > 0 else "Unpaid")

    inv = HotelPurchaseInvoice(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        building_id=eff_b_id,
        vendor_id=payload.vendor_id,
        po_id=payload.po_id,
        grn_id=payload.grn_id,
        invoice_number=payload.invoice_number,
        invoice_date=payload.invoice_date or date.today(),
        due_date=payload.due_date,
        subtotal=payload.subtotal,
        tax_amount=payload.tax_amount,
        total_amount=total,
        paid_amount=payload.paid_amount,
        balance_due=balance_due,
        payment_status=p_status,
    )
    db.add(inv)
    vendor.outstanding_balance = Decimal(str(vendor.outstanding_balance or 0)) + balance_due
    db.commit()
    db.refresh(inv)
    return inv


# --- 6. Supplier Payments ---
@router.get("/payments")
def list_supplier_payments(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    vendor_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelSupplierPayment).filter(HotelSupplierPayment.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelSupplierPayment.building_id == eff_b_id)
    if vendor_id:
        q = q.filter(HotelSupplierPayment.vendor_id == vendor_id)
    return q.order_by(HotelSupplierPayment.payment_date.desc(), HotelSupplierPayment.created_at.desc()).all()


@router.post("/payments", status_code=status.HTTP_201_CREATED)
def record_supplier_payment(payload: SupplierPaymentCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == payload.vendor_id).with_for_update().first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    if payload.invoice_id:
        inv = db.query(HotelPurchaseInvoice).filter(HotelPurchaseInvoice.id == payload.invoice_id).with_for_update().first()
        if not inv:
            raise HTTPException(status_code=404, detail="Purchase invoice not found")
        inv.paid_amount = Decimal(str(inv.paid_amount or 0)) + payload.amount
        inv.balance_due = max(Decimal("0.00"), Decimal(str(inv.total_amount or 0)) - inv.paid_amount)
        inv.payment_status = "Paid" if inv.balance_due == 0 else "Partial"

    vendor.outstanding_balance = Decimal(str(vendor.outstanding_balance or 0)) - payload.amount

    pay = HotelSupplierPayment(
        tenant_id=_tenant_id(prop, current_user),
        property_id=payload.property_id,
        building_id=eff_b_id,
        vendor_id=payload.vendor_id,
        invoice_id=payload.invoice_id,
        payment_number=f"PAY-{uuid.uuid4().hex[:8].upper()}",
        amount=payload.amount,
        payment_mode=payload.payment_mode,
        reference_no=payload.reference_no,
        payment_date=payload.payment_date or date.today(),
        notes=payload.notes,
    )
    db.add(pay)
    db.commit()
    db.refresh(pay)
    return pay


# --- 7. Purchase Returns (Debit Note) ---
@router.get("/returns")
def list_returns(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    vendor_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    q = db.query(HotelPurchaseReturn).filter(HotelPurchaseReturn.property_id == property_id)
    if eff_b_id:
        q = q.filter(HotelPurchaseReturn.building_id == eff_b_id)
    if vendor_id:
        q = q.filter(HotelPurchaseReturn.vendor_id == vendor_id)
    return q.order_by(HotelPurchaseReturn.created_at.desc()).all()


@router.post("/returns", status_code=status.HTTP_201_CREATED)
def create_purchase_return(payload: PurchaseReturnCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prop = _verify_property(db, payload.property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, payload.building_id)
    tenant = _tenant_id(prop, current_user)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == payload.vendor_id).with_for_update().first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    ret_number = f"RET-{uuid.uuid4().hex[:8].upper()}"
    computed_total = Decimal("0.00")
    items_json = []
    for entry in payload.items:
        item = db.query(HotelInventoryItem).filter(HotelInventoryItem.id == entry.item_id).with_for_update().first()
        if not item:
            raise HTTPException(status_code=404, detail=f"Inventory item {entry.item_id} not found")
        curr = Decimal(str(item.current_stock or 0))
        if curr < entry.quantity:
            raise HTTPException(status_code=400, detail=f"Insufficient stock to return {item.name} (available: {curr})")
        item.current_stock = curr - entry.quantity

        db.add(HotelStockLedger(
            tenant_id=tenant,
            property_id=payload.property_id,
            store_id=payload.store_id,
            item_id=item.id,
            movement_type="OUT",
            quantity=entry.quantity,
            unit_cost=entry.unit_cost,
            reference=ret_number,
            reference_no=ret_number,
            notes=entry.reason,
            performed_by=current_user.id,
        ))
        computed_total += entry.quantity * entry.unit_cost
        items_json.append({
            "item_id": str(entry.item_id),
            "quantity": float(entry.quantity),
            "unit_cost": float(entry.unit_cost),
            "reason": entry.reason,
        })

    total_ret = payload.total_return_amount if payload.total_return_amount is not None else round(computed_total, 2)
    vendor.outstanding_balance = Decimal(str(vendor.outstanding_balance or 0)) - total_ret

    ret = HotelPurchaseReturn(
        tenant_id=tenant,
        property_id=payload.property_id,
        building_id=eff_b_id,
        return_number=ret_number,
        vendor_id=payload.vendor_id,
        grn_id=payload.grn_id,
        store_id=payload.store_id,
        items=items_json,
        total_return_amount=total_ret,
        notes=payload.notes,
    )
    db.add(ret)
    db.commit()
    db.refresh(ret)
    return ret


# --- 8. Vendor Outstanding & Ledger ---
@router.get("/outstanding")
def get_vendor_outstanding(property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _verify_property(db, property_id, current_user)
    vendors = (
        db.query(HotelVendor)
        .filter(HotelVendor.property_id == property_id)
        .order_by(HotelVendor.outstanding_balance.desc())
        .all()
    )
    return [
        {
            "vendor_id": str(v.id),
            "vendor_code": v.vendor_code,
            "name": v.name,
            "phone": v.phone,
            "gstin": v.gstin,
            "opening_balance": float(v.opening_balance or 0),
            "outstanding_balance": float(v.outstanding_balance or 0),
        }
        for v in vendors
    ]


@router.get("/vendors/{vendor_id}/ledger")
def get_vendor_ledger(vendor_id: UUID, property_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _verify_property(db, property_id, current_user)
    vendor = db.query(HotelVendor).filter(HotelVendor.id == vendor_id, HotelVendor.property_id == property_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    entries = []
    for inv in db.query(HotelPurchaseInvoice).filter(HotelPurchaseInvoice.vendor_id == vendor_id).all():
        entries.append({
            "date": inv.invoice_date.isoformat(),
            "created_at": inv.created_at.isoformat() if inv.created_at else None,
            "type": "Invoice",
            "reference": inv.invoice_number,
            "debit": 0.0,
            "credit": float(inv.total_amount or 0),
            "notes": f"Status: {inv.payment_status}",
        })
    for pay in db.query(HotelSupplierPayment).filter(HotelSupplierPayment.vendor_id == vendor_id).all():
        entries.append({
            "date": pay.payment_date.isoformat(),
            "created_at": pay.created_at.isoformat() if pay.created_at else None,
            "type": "Payment",
            "reference": pay.payment_number,
            "debit": float(pay.amount or 0),
            "credit": 0.0,
            "notes": f"{pay.payment_mode} {pay.reference_no or ''}".strip(),
        })
    for ret in db.query(HotelPurchaseReturn).filter(HotelPurchaseReturn.vendor_id == vendor_id).all():
        entries.append({
            "date": ret.created_at.date().isoformat() if ret.created_at else date.today().isoformat(),
            "created_at": ret.created_at.isoformat() if ret.created_at else None,
            "type": "Return",
            "reference": ret.return_number,
            "debit": float(ret.total_return_amount or 0),
            "credit": 0.0,
            "notes": ret.notes or "Purchase Return",
        })

    entries.sort(key=lambda x: (x["date"], x["created_at"] or ""))
    running = Decimal(str(vendor.opening_balance or 0))
    for e in entries:
        running = running + Decimal(str(e["credit"])) - Decimal(str(e["debit"]))
        e["running_balance"] = float(round(running, 2))

    return {
        "vendor_id": str(vendor.id),
        "vendor_name": vendor.name,
        "opening_balance": float(vendor.opening_balance or 0),
        "current_outstanding": float(vendor.outstanding_balance or 0),
        "entries": entries,
    }


# --- 9. Purchase Analytics ---
@router.get("/analytics")
def get_purchase_analytics(
    property_id: UUID,
    building_id: Optional[UUID] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _verify_property(db, property_id, current_user)
    eff_b_id = resolve_effective_building_id(db, current_user, building_id)
    iq = db.query(HotelPurchaseInvoice).filter(HotelPurchaseInvoice.property_id == property_id)
    if eff_b_id:
        iq = iq.filter(HotelPurchaseInvoice.building_id == eff_b_id)
    if start_date:
        iq = iq.filter(HotelPurchaseInvoice.invoice_date >= start_date)
    if end_date:
        iq = iq.filter(HotelPurchaseInvoice.invoice_date <= end_date)
    invoices = iq.all()

    monthly_map: dict[str, float] = {}
    vendor_spend: dict[UUID, float] = {}
    for inv in invoices:
        m_key = inv.invoice_date.strftime("%Y-%m")
        amt = float(inv.total_amount or 0)
        monthly_map[m_key] = round(monthly_map.get(m_key, 0.0) + amt, 2)
        vendor_spend[inv.vendor_id] = round(vendor_spend.get(inv.vendor_id, 0.0) + amt, 2)

    vendors = {v.id: v for v in db.query(HotelVendor).filter(HotelVendor.property_id == property_id).all()}
    top_vendors = sorted(
        [
            {"vendor_id": str(vid), "vendor_name": vendors[vid].name if vid in vendors else "Unknown", "total_spend": amt}
            for vid, amt in vendor_spend.items()
        ],
        key=lambda x: x["total_spend"],
        reverse=True,
    )[:10]

    category_spend_map: dict[str, float] = {}
    for vid, amt in vendor_spend.items():
        cat = (vendors[vid].category if vid in vendors and vendors[vid].category else "General")
        category_spend_map[cat] = round(category_spend_map.get(cat, 0.0) + amt, 2)

    po_pending_q = db.query(func.count(HotelPurchaseOrder.id)).filter(
        HotelPurchaseOrder.property_id == property_id, HotelPurchaseOrder.status.in_(["Draft", "Sent", "Partial"])
    )
    grn_pending_q = db.query(func.count(HotelPurchaseOrder.id)).filter(
        HotelPurchaseOrder.property_id == property_id, HotelPurchaseOrder.status.in_(["Sent", "Partial"])
    )
    if eff_b_id:
        po_pending_q = po_pending_q.filter(HotelPurchaseOrder.building_id == eff_b_id)
        grn_pending_q = grn_pending_q.filter(HotelPurchaseOrder.building_id == eff_b_id)
    pending_pos = po_pending_q.scalar() or 0
    pending_grns = grn_pending_q.scalar() or 0
    total_payables = (
        db.query(func.coalesce(func.sum(HotelVendor.outstanding_balance), 0))
        .filter(HotelVendor.property_id == property_id)
        .scalar()
        or Decimal("0.00")
    )

    return {
        "monthly_spend": [{"month": m, "amount": a} for m, a in sorted(monthly_map.items())],
        "top_vendors": top_vendors,
        "category_spend": [{"category": c, "amount": a} for c, a in category_spend_map.items()],
        "pending_pos": pending_pos,
        "pending_grns": pending_grns,
        "total_payables": float(round(Decimal(str(total_payables)), 2)),
    }
