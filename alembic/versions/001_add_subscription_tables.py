"""add_subscription_tables

Add subscription_plans, tenant_subscriptions, and subscription_payments tables
for multi-tenant SaaS licensing and payment tracking.

Revision ID: 001_subscription_tables
Revises: b2d4f6h8j0l2
Create Date: 2026-12-10 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '001_subscription_tables'
down_revision: Union[str, Sequence[str], None] = 'b2d4f6h8j0l2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    # --- Table: subscription_plans ---
    if 'subscription_plans' not in existing_tables:
        op.create_table('subscription_plans',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('plan_code', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('gst_applicable', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('discount_pct', sa.Numeric(precision=5, scale=2), server_default='0.00', nullable=False),
        sa.Column('currency', sa.String(length=10), nullable=False),
        sa.Column('billing_cycle', sa.String(length=20), nullable=False),
        sa.Column('duration_days', sa.Integer(), nullable=False),
        sa.Column('features', sa.JSON(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('is_popular', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_subscription_plans_plan_code'), 'subscription_plans', ['plan_code'], unique=True)

    # --- Table: tenant_subscriptions ---
    if 'tenant_subscriptions' not in existing_tables:
        op.create_table('tenant_subscriptions',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('tenant_id', sa.UUID(), nullable=False, index=True),
        sa.Column('outlet_id', sa.UUID(), nullable=True, index=True),
        sa.Column('plan_id', sa.UUID(), nullable=False, index=True),
        sa.Column('status', sa.String(length=30), nullable=False, index=True),
        sa.Column('price_paid', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('currency', sa.String(length=10), nullable=False),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False, index=True),
        sa.Column('payment_method', sa.String(length=50), nullable=True),
        sa.Column('payment_reference', sa.String(length=100), nullable=True),
        sa.Column('invoice_number', sa.String(length=100), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('auto_renew', sa.Boolean(), nullable=False),
        sa.Column('purchased_by_id', sa.UUID(), nullable=True, index=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['outlet_id'], ['restaurant_outlets.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['plan_id'], ['subscription_plans.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['purchased_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_tenant_subscriptions_status'), 'tenant_subscriptions', ['status'], unique=False)
        op.create_index(op.f('ix_tenant_subscriptions_expires_at'), 'tenant_subscriptions', ['expires_at'], unique=False)
        op.create_index(op.f('ix_tenant_subscriptions_plan_id'), 'tenant_subscriptions', ['plan_id'], unique=False)
        op.create_index(op.f('ix_tenant_subscriptions_tenant_id'), 'tenant_subscriptions', ['tenant_id'], unique=False)
        op.create_index(op.f('ix_tenant_subscriptions_outlet_id'), 'tenant_subscriptions', ['outlet_id'], unique=False)

    # --- Table: subscription_payments ---
    if 'subscription_payments' not in existing_tables:
        op.create_table('subscription_payments',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('subscription_id', sa.UUID(), nullable=False, index=True),
        sa.Column('tenant_id', sa.UUID(), nullable=False, index=True),
        sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('currency', sa.String(length=10), nullable=False),
        sa.Column('payment_gateway', sa.String(length=50), nullable=False),
        sa.Column('gateway_order_id', sa.String(length=100), nullable=True),
        sa.Column('gateway_payment_id', sa.String(length=100), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('payment_date', sa.DateTime(), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['subscription_id'], ['tenant_subscriptions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_subscription_payments_tenant_id'), 'subscription_payments', ['tenant_id'], unique=False)
        op.create_index(op.f('ix_subscription_payments_subscription_id'), 'subscription_payments', ['subscription_id'], unique=False)

    # Seed default subscription plan if not exists
    op.execute(sa.text("""
        INSERT INTO subscription_plans (
            id, plan_code, name, description, price, currency, billing_cycle, duration_days, features, is_active, is_popular, created_at, updated_at
        ) VALUES (
            gen_random_uuid(),
            'RESTAURANT_PRO_299',
            'SirfBill Restaurant Pro',
            'Complete all-in-one restaurant management platform for point-of-sale, recipe costing, kitchen display, and perpetual inventory.',
            299.00,
            'INR',
            'MONTHLY',
            30,
            '["Fast Touch POS Billing & Multi-Station KOT Printing", "Complete Recipe Management & Automatic BOM Inventory Deductions", "Multi-Branch Real-Time Inventory & Stock Transfers", "Physical Stock Audit & Variance Reconciliation", "Wastage & Spoilage Loss Tracking with Rupee Costing", "Interactive Table Layout & Live Kitchen Display (KDS)", "Automated Purchase Orders & Vendor GRN Inwarding", "Role-Based Multi-Staff Logins & Daily Shift Closure Reports"]'::json,
            TRUE,
            TRUE,
            NOW(),
            NOW()
        )
        ON CONFLICT (plan_code) DO NOTHING;
    """))


def downgrade() -> None:
    # Drop tables in reverse order due to foreign keys
    op.drop_table('subscription_payments')
    op.drop_table('tenant_subscriptions')
    op.drop_table('subscription_plans')