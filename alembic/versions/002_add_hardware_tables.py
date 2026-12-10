"""add_hardware_tables

Add hardware_products and hardware_orders tables for hardware catalog and purchase orders.

Revision ID: 002_hardware_tables
Revises: 001_subscription_tables
Create Date: 2026-12-10 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '002_hardware_tables'
down_revision: Union[str, Sequence[str], None] = '001_subscription_tables'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    # --- Table: hardware_products ---
    if 'hardware_products' not in existing_tables:
        op.create_table('hardware_products',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('sku', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('brand', sa.String(length=100), nullable=False),
        sa.Column('model_number', sa.String(length=100), nullable=True),
        sa.Column('short_description', sa.Text(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('specifications', sa.JSON(), nullable=False),
        sa.Column('features', sa.JSON(), nullable=False),
        sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('offer_price', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('mrp', sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column('discount_pct', sa.Numeric(precision=5, scale=2), nullable=False, server_default='0.00'),
        sa.Column('tax_rate', sa.Numeric(precision=5, scale=2), nullable=False, server_default='18.00'),
        sa.Column('primary_image_url', sa.Text(), nullable=True),
        sa.Column('images', sa.JSON(), nullable=False),
        sa.Column('stock_quantity', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('in_stock', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('warranty_months', sa.Integer(), nullable=False, server_default='12'),
        sa.Column('is_popular', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('is_featured', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_hardware_products_name'), 'hardware_products', ['name'], unique=False)
        op.create_index(op.f('ix_hardware_products_category'), 'hardware_products', ['category'], unique=False)
        op.create_index(op.f('ix_hardware_products_sku'), 'hardware_products', ['sku'], unique=True)

    # --- Table: hardware_orders ---
    if 'hardware_orders' not in existing_tables:
        op.create_table('hardware_orders',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False, index=True),
        sa.Column('outlet_id', sa.UUID(), nullable=True, index=True),
        sa.Column('product_id', sa.UUID(), nullable=True, index=True),
        sa.Column('order_number', sa.String(length=50), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('unit_price', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('total_price', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('plan_id', sa.String(length=100), nullable=True),
        sa.Column('plan_name', sa.String(length=150), nullable=True),
        sa.Column('plan_price', sa.Numeric(precision=10, scale=2), nullable=False, server_default='0.00'),
        sa.Column('order_type', sa.String(length=30), nullable=False, server_default='HARDWARE'),
        sa.Column('order_source', sa.String(length=30), nullable=False, server_default='DASHBOARD'),
        sa.Column('contact_name', sa.String(length=150), nullable=False),
        sa.Column('contact_phone', sa.String(length=30), nullable=False),
        sa.Column('contact_email', sa.String(length=120), nullable=True),
        sa.Column('shipping_address', sa.Text(), nullable=True),
        sa.Column('city', sa.String(length=100), nullable=True),
        sa.Column('state', sa.String(length=100), nullable=True),
        sa.Column('pincode', sa.String(length=20), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False, index=True),
        sa.Column('payment_status', sa.String(length=30), nullable=False, index=True),
        sa.Column('payment_method', sa.String(length=50), nullable=True),
        sa.Column('payment_reference', sa.String(length=100), nullable=True),
        sa.Column('tracking_number', sa.String(length=100), nullable=True),
        sa.Column('courier_partner', sa.String(length=100), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['outlet_id'], ['restaurant_outlets.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['product_id'], ['hardware_products.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_hardware_orders_product_id'), 'hardware_orders', ['product_id'], unique=False)
        op.create_index(op.f('ix_hardware_orders_order_number'), 'hardware_orders', ['order_number'], unique=True)
        op.create_index(op.f('ix_hardware_orders_outlet_id'), 'hardware_orders', ['outlet_id'], unique=False)
        op.create_index(op.f('ix_hardware_orders_status'), 'hardware_orders', ['status'], unique=False)
        op.create_index(op.f('ix_hardware_orders_tenant_id'), 'hardware_orders', ['tenant_id'], unique=False)


def downgrade() -> None:
    op.drop_table('hardware_orders')
    op.drop_table('hardware_products')