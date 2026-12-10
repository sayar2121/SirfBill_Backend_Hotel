"""
Hardware Product & Order Routes
Handles hardware catalog management and purchase orders (including service plan orders).
"""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, desc

from models.database import get_db
from models import (
    HardwareProduct,
    HardwareOrder,
    RestaurantOutlet,
    User,
)
from schemas import (
    HardwareProductBase,
    HardwareProductCreate,
    HardwareProductUpdate,
    HardwareProductResponse,
    HardwareOrderBase,
    HardwareOrderCreate,
    HardwareOrderUpdate,
    HardwareOrderResponse,
    OrderStatus,
    PaymentStatus,
    OrderType,
    OrderSource,
    HardwareCategory,
)
from dependencies import get_current_user, get_admin_user, get_optional_admin_user
from utils.timezone import get_current_time

router = APIRouter(prefix="/api/hardware", tags=["Hardware"])


# ============================================================
# Helper Functions
# ============================================================

def generate_order_number() -> str:
    """Generate unique order number."""
    now = get_current_time()
    return f"HW-{now.strftime('%Y%m%d')}-{uuid4().hex[:8].upper()}"


# ============================================================
# Hardware Product Catalog (Public + Admin)
# ============================================================

@router.get("/products", response_model=List[HardwareProductResponse])
def list_hardware_products(
    category: Optional[str] = Query(None, description="Filter by category"),
    brand: Optional[str] = Query(None, description="Filter by brand"),
    in_stock_only: bool = Query(False, description="Show only in-stock items"),
    featured_only: bool = Query(False, description="Show only featured items"),
    popular_only: bool = Query(False, description="Show only popular items"),
    search: Optional[str] = Query(None, description="Search in name, SKU, model"),
    active_only: bool = Query(True, description="Show only active products"),
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """List hardware products with filters."""
    query = db.query(HardwareProduct)
    
    if active_only:
        query = query.filter(HardwareProduct.is_active == True)
    if category:
        query = query.filter(HardwareProduct.category == category)
    if brand:
        query = query.filter(HardwareProduct.brand == brand)
    if in_stock_only:
        query = query.filter(HardwareProduct.in_stock == True, HardwareProduct.stock_quantity > 0)
    if featured_only:
        query = query.filter(HardwareProduct.is_featured == True)
    if popular_only:
        query = query.filter(HardwareProduct.is_popular == True)
    if search:
        search_term = f"%{search}%"
        query = query.filter(
            or_(
                HardwareProduct.name.ilike(search_term),
                HardwareProduct.sku.ilike(search_term),
                HardwareProduct.model_number.ilike(search_term),
            )
        )
    
    products = query.order_by(
        HardwareProduct.is_featured.desc(),
        HardwareProduct.is_popular.desc(),
        HardwareProduct.sort_order,
        HardwareProduct.name
    ).offset(offset).limit(limit).all()
    
    return products


@router.get("/products/categories")
def list_hardware_categories():
    """List all hardware categories."""
    return {"categories": HardwareCategory.ALL}


@router.get("/products/{product_id}", response_model=HardwareProductResponse)
def get_hardware_product(
    product_id: UUID,
    db: Session = Depends(get_db),
):
    """Get hardware product by ID."""
    product = db.query(HardwareProduct).filter(HardwareProduct.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@router.get("/products/sku/{sku}", response_model=HardwareProductResponse)
def get_hardware_product_by_sku(
    sku: str,
    db: Session = Depends(get_db),
):
    """Get hardware product by SKU."""
    product = db.query(HardwareProduct).filter(HardwareProduct.sku == sku).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


# ============================================================
# Hardware Product Management (Admin only)
# ============================================================

@router.post("/products", response_model=HardwareProductResponse, status_code=status.HTTP_201_CREATED)
def create_hardware_product(
    product_data: HardwareProductCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Create new hardware product (Admin only)."""
    # Check for duplicate SKU
    existing = db.query(HardwareProduct).filter(HardwareProduct.sku == product_data.sku).first()
    if existing:
        raise HTTPException(status_code=400, detail="SKU already exists")
    
    product = HardwareProduct(**product_data.model_dump())
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


@router.patch("/products/{product_id}", response_model=HardwareProductResponse)
def update_hardware_product(
    product_id: UUID,
    product_data: HardwareProductUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Update hardware product (Admin only)."""
    product = db.query(HardwareProduct).filter(HardwareProduct.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    update_data = product_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(product, field, value)
    
    product.updated_at = get_current_time()
    db.commit()
    db.refresh(product)
    return product


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_hardware_product(
    product_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Delete hardware product (Admin only)."""
    product = db.query(HardwareProduct).filter(HardwareProduct.id == product_id).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    # Check if product has orders
    orders_count = db.query(HardwareOrder).filter(HardwareOrder.product_id == product_id).count()
    if orders_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete product with {orders_count} existing orders"
        )
    
    db.delete(product)
    db.commit()


# ============================================================
# Hardware Orders
# ============================================================

@router.get("/orders", response_model=List[HardwareOrderResponse])
def list_hardware_orders(
    outlet_id: Optional[UUID] = Query(None, description="Filter by outlet"),
    order_type: Optional[str] = Query(None, description="Filter by order type"),
    status: Optional[str] = Query(None, description="Filter by order status"),
    payment_status: Optional[str] = Query(None, description="Filter by payment status"),
    start_date: Optional[datetime] = Query(None, description="Filter by start date"),
    end_date: Optional[datetime] = Query(None, description="Filter by end date"),
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List hardware orders for the current tenant."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    query = db.query(HardwareOrder).filter(HardwareOrder.tenant_id == tenant_id)
    
    if outlet_id:
        query = query.filter(HardwareOrder.outlet_id == outlet_id)
    if order_type:
        query = query.filter(HardwareOrder.order_type == order_type)
    if status:
        query = query.filter(HardwareOrder.status == status)
    if payment_status:
        query = query.filter(HardwareOrder.payment_status == payment_status)
    if start_date:
        query = query.filter(HardwareOrder.created_at >= start_date)
    if end_date:
        query = query.filter(HardwareOrder.created_at <= end_date)
    
    orders = query.order_by(desc(HardwareOrder.created_at)).offset(offset).limit(limit).all()
    return orders


@router.get("/orders/stats")
def get_order_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get order statistics for the current tenant."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    total_orders = db.query(HardwareOrder).filter(HardwareOrder.tenant_id == tenant_id).count()
    pending_orders = db.query(HardwareOrder).filter(
        HardwareOrder.tenant_id == tenant_id,
        HardwareOrder.status.in_([OrderStatus.PENDING, OrderStatus.CONFIRMED, OrderStatus.PROCESSING])
    ).count()
    delivered_orders = db.query(HardwareOrder).filter(
        HardwareOrder.tenant_id == tenant_id,
        HardwareOrder.status == OrderStatus.DELIVERED
    ).count()
    
    total_revenue = db.query(func.coalesce(func.sum(HardwareOrder.total_price), 0)).filter(
        HardwareOrder.tenant_id == tenant_id,
        HardwareOrder.payment_status == PaymentStatus.PAID
    ).scalar()
    
    pending_payments = db.query(func.coalesce(func.sum(HardwareOrder.total_price), 0)).filter(
        HardwareOrder.tenant_id == tenant_id,
        HardwareOrder.payment_status.in_([PaymentStatus.PENDING, PaymentStatus.PARTIAL])
    ).scalar()
    
    return {
        "total_orders": total_orders,
        "pending_orders": pending_orders,
        "delivered_orders": delivered_orders,
        "total_revenue": float(total_revenue) if total_revenue else 0.0,
        "pending_payments": float(pending_payments) if pending_payments else 0.0,
    }


@router.get("/orders/{order_id}", response_model=HardwareOrderResponse)
def get_hardware_order(
    order_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get hardware order by ID."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    order = db.query(HardwareOrder).filter(
        HardwareOrder.id == order_id,
        HardwareOrder.tenant_id == tenant_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    return order


@router.get("/orders/number/{order_number}", response_model=HardwareOrderResponse)
def get_hardware_order_by_number(
    order_number: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get hardware order by order number."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    order = db.query(HardwareOrder).filter(
        HardwareOrder.order_number == order_number,
        HardwareOrder.tenant_id == tenant_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    return order


# ============================================================
# Create Hardware Order (User)
# ============================================================

@router.post("/orders", response_model=HardwareOrderResponse, status_code=status.HTTP_201_CREATED)
def create_hardware_order(
    order_data: HardwareOrderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create a new hardware or service plan order.
    
    For HARDWARE orders:
    - product_id is required
    - plan_id, plan_name, plan_price are optional
    
    For SERVICE_PLAN orders:
    - product_id is optional (can be None)
    - plan_id, plan_name, plan_price are required
    """
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    # Validate outlet
    if order_data.outlet_id:
        outlet = db.query(RestaurantOutlet).filter(
            RestaurantOutlet.id == order_data.outlet_id,
            RestaurantOutlet.tenant_id == tenant_id
        ).first()
        if not outlet:
            raise HTTPException(status_code=404, detail="Outlet not found")
    else:
        # Use user's default outlet
        order_data.outlet_id = current_user.outlet_id
    
    # Validate based on order type
    if order_data.order_type == OrderType.HARDWARE:
        if not order_data.product_id:
            raise HTTPException(status_code=400, detail="product_id is required for HARDWARE orders")
        
        product = db.query(HardwareProduct).filter(
            HardwareProduct.id == order_data.product_id,
            HardwareProduct.is_active == True
        ).first()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found or inactive")
        
        # Validate stock
        if product.in_stock and product.stock_quantity < order_data.quantity:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock. Available: {product.stock_quantity}"
            )
        
        # Auto-calculate prices if not provided
        if order_data.unit_price == 0:
            order_data.unit_price = product.offer_price if product.offer_price else product.price
        if order_data.total_price == 0:
            order_data.total_price = order_data.unit_price * order_data.quantity
    
    elif order_data.order_type == OrderType.SERVICE_PLAN:
        if not order_data.plan_id or not order_data.plan_name:
            raise HTTPException(
                status_code=400,
                detail="plan_id and plan_name are required for SERVICE_PLAN orders"
            )
        # For service plans, product_id can be None
        if order_data.total_price == 0:
            order_data.total_price = order_data.plan_price * order_data.quantity
    
    else:
        raise HTTPException(status_code=400, detail=f"Invalid order_type. Must be one of: {OrderType.ALL}")
    
    # Validate status values
    if order_data.status not in OrderStatus.ALL:
        order_data.status = OrderStatus.PENDING
    if order_data.payment_status not in PaymentStatus.ALL:
        order_data.payment_status = PaymentStatus.PENDING
    if order_data.order_source not in OrderSource.ALL:
        order_data.order_source = OrderSource.DASHBOARD
    
    # Generate order number if not provided
    if not order_data.order_number:
        order_data.order_number = generate_order_number()
    else:
        # Check uniqueness
        existing = db.query(HardwareOrder).filter(
            HardwareOrder.order_number == order_data.order_number,
            HardwareOrder.tenant_id == tenant_id
        ).first()
        if existing:
            raise HTTPException(status_code=400, detail="Order number already exists")
    
    # Create order
    order = HardwareOrder(
        **order_data.model_dump(),
        tenant_id=tenant_id,
    )
    db.add(order)
    
    # Update stock for hardware orders
    if order_data.order_type == OrderType.HARDWARE and order_data.product_id:
        product = db.query(HardwareProduct).filter(
            HardwareProduct.id == order_data.product_id
        ).first()
        if product:
            product.stock_quantity -= order_data.quantity
            if product.stock_quantity <= 0:
                product.in_stock = False
                product.stock_quantity = 0
    
    db.commit()
    db.refresh(order)
    
    return order


# ============================================================
# Update Hardware Order (Admin + limited User updates)
# ============================================================

@router.patch("/orders/{order_id}", response_model=HardwareOrderResponse)
def update_hardware_order(
    order_id: UUID,
    order_data: HardwareOrderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update hardware order."""
    tenant_id = current_user.tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User not associated with a tenant")
    
    order = db.query(HardwareOrder).filter(
        HardwareOrder.id == order_id,
        HardwareOrder.tenant_id == tenant_id
    ).first()
    
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    # Check permissions: admin can update anything, users can only update certain fields
    is_admin = current_user.role in ["SUPER_ADMIN", "ADMIN", "MANAGER"]
    
    update_data = order_data.model_dump(exclude_unset=True)
    
    # Non-admin users can only update: contact info, shipping address, notes
    if not is_admin:
        allowed_fields = {
            "contact_name", "contact_phone", "contact_email",
            "shipping_address", "city", "state", "pincode", "notes"
        }
        update_data = {k: v for k, v in update_data.items() if k in allowed_fields}
    
    # Validate status transitions
    if "status" in update_data:
        new_status = update_data["status"]
        if new_status not in OrderStatus.ALL:
            raise HTTPException(status_code=400, detail=f"Invalid status: {new_status}")
        # Prevent invalid transitions
        if order.status == OrderStatus.CANCELLED and new_status != OrderStatus.CANCELLED:
            raise HTTPException(status_code=400, detail="Cannot change status of cancelled order")
        if order.status == OrderStatus.DELIVERED and new_status not in [OrderStatus.DELIVERED, OrderStatus.RETURNED]:
            raise HTTPException(status_code=400, detail="Cannot change status of delivered order")
    
    if "payment_status" in update_data:
        new_payment_status = update_data["payment_status"]
        if new_payment_status not in PaymentStatus.ALL:
            raise HTTPException(status_code=400, detail=f"Invalid payment status: {new_payment_status}")
    
    for field, value in update_data.items():
        setattr(order, field, value)
    
    order.updated_at = get_current_time()
    db.commit()
    db.refresh(order)
    
    return order


@router.patch("/orders/{order_id}/status")
def update_order_status(
    order_id: UUID,
    status: str = Query(..., description="New order status"),
    tracking_number: Optional[str] = Query(None, description="Tracking number for shipped orders"),
    courier_partner: Optional[str] = Query(None, description="Courier partner"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Update order status (Admin only)."""
    order = db.query(HardwareOrder).filter(HardwareOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    if status not in OrderStatus.ALL:
        raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
    
    order.status = status
    if tracking_number:
        order.tracking_number = tracking_number
    if courier_partner:
        order.courier_partner = courier_partner
    order.updated_at = get_current_time()
    
    db.commit()
    return {"message": f"Order status updated to {status}", "order_id": str(order.id)}


@router.patch("/orders/{order_id}/payment-status")
def update_payment_status(
    order_id: UUID,
    payment_status: str = Query(..., description="New payment status"),
    payment_method: Optional[str] = Query(None, description="Payment method"),
    payment_reference: Optional[str] = Query(None, description="Payment reference/transaction ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """Update payment status (Admin only)."""
    order = db.query(HardwareOrder).filter(HardwareOrder.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    if payment_status not in PaymentStatus.ALL:
        raise HTTPException(status_code=400, detail=f"Invalid payment status: {payment_status}")
    
    order.payment_status = payment_status
    if payment_method:
        order.payment_method = payment_method
    if payment_reference:
        order.payment_reference = payment_reference
    order.updated_at = get_current_time()
    
    db.commit()
    return {"message": f"Payment status updated to {payment_status}", "order_id": str(order.id)}


# ============================================================
# Admin: All Orders Management
# ============================================================

@router.get("/admin/orders", response_model=List[HardwareOrderResponse])
def admin_list_all_orders(
    tenant_id: Optional[UUID] = Query(None, description="Filter by tenant"),
    outlet_id: Optional[UUID] = Query(None, description="Filter by outlet"),
    order_type: Optional[str] = Query(None, description="Filter by order type"),
    status: Optional[str] = Query(None, description="Filter by status"),
    payment_status: Optional[str] = Query(None, description="Filter by payment status"),
    limit: int = Query(50, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
):
    """List all hardware orders across tenants (Admin only)."""
    query = db.query(HardwareOrder)
    
    if tenant_id:
        query = query.filter(HardwareOrder.tenant_id == tenant_id)
    if outlet_id:
        query = query.filter(HardwareOrder.outlet_id == outlet_id)
    if order_type:
        query = query.filter(HardwareOrder.order_type == order_type)
    if status:
        query = query.filter(HardwareOrder.status == status)
    if payment_status:
        query = query.filter(HardwareOrder.payment_status == payment_status)
    
    orders = query.order_by(desc(HardwareOrder.created_at)).offset(offset).limit(limit).all()
    return orders