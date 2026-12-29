from contextlib import asynccontextmanager
from fastapi import FastAPI, APIRouter
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import os

# Create root uploads directories
# os.makedirs("uploads/reports", exist_ok=True)
# os.makedirs("uploads/profiles", exist_ok=True)
# os.makedirs("uploads/prescriptions", exist_ok=True)
# os.makedirs("uploads/banners", exist_ok=True)
# os.makedirs("uploads/doctors", exist_ok=True)
# os.makedirs("uploads/stories", exist_ok=True)

# Import models to ensure they are registered with SQLAlchemy
from models import Base, engine
# from graphql_api.schema import schema

import sqlalchemy as sa


# Create the tables automatically first time
Base.metadata.create_all(bind=engine)

# Auto-apply essential schema columns & performance indexes on startup
try:
    with engine.begin() as conn:
        conn.execute(sa.text("ALTER TABLE shops ADD COLUMN IF NOT EXISTS account_holder_name VARCHAR;"))
        # Enable pg_trgm for high-speed sub-millisecond full-text and pattern search
        conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        
        # High-performance GIN Trigram indexes on millions of rows
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_menu_items_name_trgm ON restaurant_menu_items USING gin (name gin_trgm_ops);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_menu_items_shortcode_trgm ON restaurant_menu_items USING gin (short_code gin_trgm_ops);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_menu_items_outlet_active ON restaurant_menu_items (outlet_id, is_active);"))

        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_customers_name_trgm ON restaurant_customers USING gin (name gin_trgm_ops);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_customers_phone_trgm ON restaurant_customers USING gin (phone gin_trgm_ops);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_customers_outlet_active ON restaurant_customers (outlet_id, is_active);"))

        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_orders_outlet_status ON restaurant_orders (outlet_id, status);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_orders_customer_phone ON restaurant_orders (customer_phone);"))

        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_users_name_trgm ON users USING gin (name gin_trgm_ops);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_users_phone_trgm ON users USING gin (phone gin_trgm_ops);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_users_tenant_role ON users (tenant_id, role);"))

        # Inventory & Ingredient Categories schema assurance
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_ingredient_categories (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                name VARCHAR(100) NOT NULL,
                code VARCHAR(50),
                storage_zone_temp VARCHAR(150),
                color_code VARCHAR(30),
                icon VARCHAR(50),
                description TEXT,
                sort_order INTEGER NOT NULL DEFAULT 0,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS category_id UUID REFERENCES restaurant_ingredient_categories(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS storage_zone VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS storage_location VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS purchase_uom VARCHAR(20) DEFAULT 'KG';"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS recipe_uom VARCHAR(20) DEFAULT 'G';"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS uom_conversion_factor NUMERIC(12, 4) DEFAULT 1.0000;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS min_par_level NUMERIC(12, 3) DEFAULT 0.000;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS ideal_par_level NUMERIC(12, 3) DEFAULT 0.000;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS cost_per_purchase_unit NUMERIC(10, 2) DEFAULT 0.00;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS primary_supplier_id UUID REFERENCES distributors(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS is_perishable BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS shelf_life_days INTEGER;"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS last_restocked_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        conn.execute(sa.text("ALTER TABLE restaurant_ingredients ADD COLUMN IF NOT EXISTS image_url TEXT;"))
        
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_ing_cat_outlet ON restaurant_ingredient_categories (outlet_id, is_active);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_ing_cat_tenant ON restaurant_ingredient_categories (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_ingredients_cat ON restaurant_ingredients (category_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_ingredients_outlet_active ON restaurant_ingredients (outlet_id, is_active);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_ingredients_tenant ON restaurant_ingredients (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_ingredients_primary_supplier ON restaurant_ingredients (primary_supplier_id);"))

        # Procurement & Purchase Order tables schema assurance
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_suppliers (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                name VARCHAR(150) NOT NULL,
                code VARCHAR(50),
                contact_person VARCHAR(100),
                phone VARCHAR(30),
                email VARCHAR(120),
                address TEXT,
                gstin VARCHAR(50),
                fssai VARCHAR(50),
                payment_terms VARCHAR(50) DEFAULT 'NET_15',
                bank_details JSON DEFAULT '{}'::json,
                notes TEXT,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_suppliers_outlet ON restaurant_suppliers (outlet_id, is_active);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_suppliers_tenant ON restaurant_suppliers (tenant_id);"))

        conn.execute(sa.text("""
            INSERT INTO restaurant_suppliers (id, outlet_id, tenant_id, name, code, contact_person, phone, gstin, is_active, created_at, updated_at)
            SELECT 
                d.id, 
                COALESCE(d.shop_id, (SELECT id FROM restaurant_outlets LIMIT 1)), 
                COALESCE(d.tenant_id, (SELECT tenant_id FROM restaurant_outlets LIMIT 1)),
                d.name, 
                'SUP-' || SUBSTRING(UPPER(REGEXP_REPLACE(d.name, '[^a-zA-Z0-9]', '', 'g')) FROM 1 FOR 6),
                d.contact_person, 
                d.phone, 
                d.gstin, 
                TRUE,
                COALESCE(d.created_at, NOW()), 
                NOW()
            FROM distributors d
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                phone = EXCLUDED.phone,
                gstin = EXCLUDED.gstin,
                contact_person = EXCLUDED.contact_person,
                is_active = TRUE;
        """))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_purchase_orders (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                supplier_id UUID NOT NULL REFERENCES restaurant_suppliers(id) ON DELETE RESTRICT,
                po_number VARCHAR(50) NOT NULL,
                status VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
                order_date DATE NOT NULL DEFAULT CURRENT_DATE,
                expected_delivery_date DATE,
                subtotal NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                tax_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                delivery_address TEXT,
                notes TEXT,
                created_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                approved_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_po_outlet_status ON restaurant_purchase_orders (outlet_id, status);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_po_tenant ON restaurant_purchase_orders (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_po_supplier ON restaurant_purchase_orders (supplier_id);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_purchase_order_items (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                po_id UUID NOT NULL REFERENCES restaurant_purchase_orders(id) ON DELETE CASCADE,
                ingredient_id UUID NOT NULL REFERENCES restaurant_ingredients(id) ON DELETE RESTRICT,
                quantity_ordered NUMERIC(12, 3) NOT NULL,
                quantity_received NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                unit VARCHAR(20) NOT NULL,
                unit_price NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
                tax_rate NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
                tax_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
                total_price NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                notes VARCHAR(255)
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_po_items_po ON restaurant_purchase_order_items (po_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_po_items_ingredient ON restaurant_purchase_order_items (ingredient_id);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_grn (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                po_id UUID REFERENCES restaurant_purchase_orders(id) ON DELETE SET NULL,
                supplier_id UUID NOT NULL REFERENCES restaurant_suppliers(id) ON DELETE RESTRICT,
                grn_number VARCHAR(50) NOT NULL,
                supplier_invoice_no VARCHAR(100),
                invoice_date DATE,
                received_date TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                received_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                payment_status VARCHAR(30) NOT NULL DEFAULT 'UNPAID',
                remarks TEXT,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("ALTER TABLE restaurant_grn ADD COLUMN IF NOT EXISTS invoice_document_url VARCHAR(500);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_grn_outlet ON restaurant_grn (outlet_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_grn_po ON restaurant_grn (po_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_grn_supplier ON restaurant_grn (supplier_id);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_grn_items (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                grn_id UUID NOT NULL REFERENCES restaurant_grn(id) ON DELETE CASCADE,
                ingredient_id UUID NOT NULL REFERENCES restaurant_ingredients(id) ON DELETE RESTRICT,
                po_item_id UUID REFERENCES restaurant_purchase_order_items(id) ON DELETE SET NULL,
                quantity_received NUMERIC(12, 3) NOT NULL,
                quantity_rejected NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                rejection_reason VARCHAR(255),
                unit VARCHAR(20) NOT NULL,
                unit_price NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
                tax_rate NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
                tax_amount NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
                total_price NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                batch_number VARCHAR(50),
                expiry_date DATE
            );
        """))
        conn.execute(sa.text("ALTER TABLE restaurant_grn_items ADD COLUMN IF NOT EXISTS quantity_rejected NUMERIC(12, 3) DEFAULT 0.000;"))
        conn.execute(sa.text("ALTER TABLE restaurant_grn_items ADD COLUMN IF NOT EXISTS rejection_reason VARCHAR(255);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_grn_items_grn ON restaurant_grn_items (grn_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_grn_items_ingredient ON restaurant_grn_items (ingredient_id);"))

        # Stock Ledger Cost Snapshots & Immutability Trigger
        conn.execute(sa.text("ALTER TABLE restaurant_stock_ledger ADD COLUMN IF NOT EXISTS unit_cost_at_time NUMERIC(12, 4) DEFAULT 0.0000;"))
        conn.execute(sa.text("ALTER TABLE restaurant_stock_ledger ADD COLUMN IF NOT EXISTS total_cost NUMERIC(12, 2) DEFAULT 0.00;"))
        conn.execute(sa.text("ALTER TABLE restaurant_outlets ADD COLUMN IF NOT EXISTS allow_negative_stock BOOLEAN DEFAULT TRUE;"))

        conn.execute(sa.text("""
            CREATE OR REPLACE FUNCTION trg_prevent_stock_ledger_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'restaurant_stock_ledger is append-only. Updates and deletions are strictly forbidden. Use REVERSAL transactions instead.';
            END;
            $$ LANGUAGE plpgsql;
        """))
        conn.execute(sa.text("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_trigger WHERE tgname = 'trg_stock_ledger_immutable'
                ) THEN
                    CREATE TRIGGER trg_stock_ledger_immutable
                    BEFORE UPDATE OR DELETE ON restaurant_stock_ledger
                    FOR EACH ROW EXECUTE FUNCTION trg_prevent_stock_ledger_mutation();
                END IF;
            END $$;
        """))

        # Stock Transfer tables schema assurance
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_stock_transfers (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                tenant_id UUID NOT NULL,
                transfer_number VARCHAR(50) NOT NULL,
                transfer_type VARCHAR(30) NOT NULL DEFAULT 'INTER_BRANCH',
                from_outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                to_outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                from_station VARCHAR(100),
                to_station VARCHAR(100),
                status VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
                initiated_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                dispatched_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                received_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                dispatched_at TIMESTAMP WITHOUT TIME ZONE,
                received_at TIMESTAMP WITHOUT TIME ZONE,
                vehicle_number VARCHAR(50),
                driver_name VARCHAR(100),
                driver_phone VARCHAR(50),
                total_items INTEGER NOT NULL DEFAULT 0,
                total_valuation NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                notes TEXT,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_transfers_tenant_number ON restaurant_stock_transfers (tenant_id, transfer_number);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_transfers_status ON restaurant_stock_transfers (tenant_id, status);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_transfers_from_outlet ON restaurant_stock_transfers (from_outlet_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_transfers_to_outlet ON restaurant_stock_transfers (to_outlet_id);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_stock_transfer_items (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                transfer_id UUID NOT NULL REFERENCES restaurant_stock_transfers(id) ON DELETE CASCADE,
                ingredient_id UUID NOT NULL REFERENCES restaurant_ingredients(id) ON DELETE RESTRICT,
                destination_ingredient_id UUID REFERENCES restaurant_ingredients(id) ON DELETE SET NULL,
                ingredient_name VARCHAR(150) NOT NULL,
                sku VARCHAR(50),
                unit VARCHAR(20) NOT NULL,
                quantity_requested NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                quantity_dispatched NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                quantity_received NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                quantity_variance NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                unit_cost NUMERIC(12, 4) NOT NULL DEFAULT 0.0000,
                total_cost NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                variance_reason VARCHAR(255),
                batch_number VARCHAR(100),
                expiry_date TIMESTAMP WITHOUT TIME ZONE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_transfer_items_transfer ON restaurant_stock_transfer_items (transfer_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_transfer_items_ing ON restaurant_stock_transfer_items (ingredient_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_transfer_items_dest_ing ON restaurant_stock_transfer_items (destination_ingredient_id);"))

        # Restaurant Recipes (BOM) schema assurance
        conn.execute(sa.text("ALTER TABLE restaurant_recipes ADD COLUMN IF NOT EXISTS outlet_id UUID REFERENCES restaurant_outlets(id) ON DELETE CASCADE;"))
        conn.execute(sa.text("ALTER TABLE restaurant_recipes ADD COLUMN IF NOT EXISTS modifier_option_id UUID REFERENCES restaurant_modifier_options(id) ON DELETE CASCADE;"))
        conn.execute(sa.text("ALTER TABLE restaurant_recipes ADD COLUMN IF NOT EXISTS produced_ingredient_id UUID REFERENCES restaurant_ingredients(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE restaurant_recipes ALTER COLUMN item_id DROP NOT NULL;"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_recipes_outlet ON restaurant_recipes (outlet_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_recipes_modifier ON restaurant_recipes (modifier_option_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_recipes_produced_ing ON restaurant_recipes (produced_ingredient_id);"))

        # Physical Stock Audits schema assurance
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_stock_audits (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                batch_code VARCHAR(100) UNIQUE NOT NULL,
                outlet_id UUID NOT NULL REFERENCES restaurant_outlets(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                auditor_id UUID REFERENCES users(id) ON DELETE SET NULL,
                audit_date DATE NOT NULL DEFAULT CURRENT_DATE,
                audit_started_at TIMESTAMP WITHOUT TIME ZONE,
                notes TEXT,
                total_items_audited INTEGER NOT NULL DEFAULT 0,
                items_adjusted INTEGER NOT NULL DEFAULT 0,
                total_surplus_rupees NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                total_deficit_rupees NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                net_variance_rupees NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_audits_outlet ON restaurant_stock_audits (outlet_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_audits_batch ON restaurant_stock_audits (batch_code);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS restaurant_stock_audit_items (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                audit_id UUID NOT NULL REFERENCES restaurant_stock_audits(id) ON DELETE CASCADE,
                ingredient_id UUID NOT NULL REFERENCES restaurant_ingredients(id) ON DELETE CASCADE,
                ingredient_name VARCHAR(150),
                recipe_uom VARCHAR(20) NOT NULL,
                purchase_uom VARCHAR(20),
                input_uom VARCHAR(20) DEFAULT 'RECIPE',
                previous_stock NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                expected_stock NUMERIC(12, 3),
                physical_count NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                raw_input_count NUMERIC(12, 3),
                variance NUMERIC(12, 3) NOT NULL DEFAULT 0.000,
                unit_cost_at_time NUMERIC(12, 4) NOT NULL DEFAULT 0.0000,
                variance_rupees NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                status VARCHAR(20) NOT NULL DEFAULT 'MATCHED',
                notes TEXT,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_audit_items_audit ON restaurant_stock_audit_items (audit_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_stock_audit_items_ing ON restaurant_stock_audit_items (ingredient_id);"))

        # Subscription System schema assurance
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS subscription_plans (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                plan_code VARCHAR(50) UNIQUE NOT NULL,
                name VARCHAR(100) NOT NULL,
                description TEXT,
                price NUMERIC(10, 2) NOT NULL DEFAULT 299.00,
                currency VARCHAR(10) NOT NULL DEFAULT 'INR',
                billing_cycle VARCHAR(20) NOT NULL DEFAULT 'MONTHLY',
                duration_days INTEGER NOT NULL DEFAULT 30,
                features JSON NOT NULL DEFAULT '[]'::json,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                is_popular BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("ALTER TABLE subscription_plans ALTER COLUMN id SET DEFAULT gen_random_uuid();"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_sub_plans_code ON subscription_plans (plan_code);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS tenant_subscriptions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                tenant_id UUID NOT NULL,
                outlet_id UUID REFERENCES restaurant_outlets(id) ON DELETE SET NULL,
                plan_id UUID NOT NULL REFERENCES subscription_plans(id) ON DELETE RESTRICT,
                status VARCHAR(30) NOT NULL DEFAULT 'ACTIVE',
                price_paid NUMERIC(10, 2) NOT NULL DEFAULT 299.00,
                currency VARCHAR(10) NOT NULL DEFAULT 'INR',
                started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                payment_method VARCHAR(50) DEFAULT 'UPI',
                payment_reference VARCHAR(100),
                invoice_number VARCHAR(100),
                notes TEXT,
                auto_renew BOOLEAN NOT NULL DEFAULT TRUE,
                purchased_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("ALTER TABLE tenant_subscriptions ALTER COLUMN id SET DEFAULT gen_random_uuid();"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_tenant_sub_tenant ON tenant_subscriptions (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_tenant_sub_status ON tenant_subscriptions (status);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_tenant_sub_expires ON tenant_subscriptions (expires_at);"))

        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS subscription_payments (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                subscription_id UUID NOT NULL REFERENCES tenant_subscriptions(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                amount NUMERIC(10, 2) NOT NULL,
                currency VARCHAR(10) NOT NULL DEFAULT 'INR',
                payment_gateway VARCHAR(50) NOT NULL DEFAULT 'MANUAL_UPI',
                gateway_order_id VARCHAR(100),
                gateway_payment_id VARCHAR(100),
                status VARCHAR(30) NOT NULL DEFAULT 'SUCCESS',
                payment_date TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                notes TEXT
            );
        """))
        conn.execute(sa.text("ALTER TABLE subscription_payments ALTER COLUMN id SET DEFAULT gen_random_uuid();"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_sub_payments_sub ON subscription_payments (subscription_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_sub_payments_tenant ON subscription_payments (tenant_id);"))

        # Seed the ₹299/month default plan if not present
        conn.execute(sa.text("""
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

        # Hotel Reservation Source Tables Schema Assurance
        # Hotel Corporates
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS hotel_corporates (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                property_id UUID NOT NULL REFERENCES hotel_properties(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                name VARCHAR(150) NOT NULL,
                code VARCHAR(30) NOT NULL,
                gstin VARCHAR(20),
                contact_person VARCHAR(100),
                phone VARCHAR(30),
                email VARCHAR(150),
                address TEXT,
                credit_limit NUMERIC(14, 2) DEFAULT 0,
                payment_terms VARCHAR(30) DEFAULT 'NET_30',
                discount_percentage NUMERIC(5, 2) DEFAULT 0,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS idx_corporates_property_code ON hotel_corporates (property_id, code);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_corporates_tenant ON hotel_corporates (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_corporates_active ON hotel_corporates (property_id, is_active);"))

        # Hotel Travel Agents
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS hotel_travel_agents (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                property_id UUID NOT NULL REFERENCES hotel_properties(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                name VARCHAR(150) NOT NULL,
                code VARCHAR(30) NOT NULL,
                iata_number VARCHAR(20),
                contact_person VARCHAR(100),
                phone VARCHAR(30),
                email VARCHAR(150),
                address TEXT,
                commission_percentage NUMERIC(5, 2) DEFAULT 10,
                payment_terms VARCHAR(30) DEFAULT 'NET_30',
                credit_limit NUMERIC(14, 2) DEFAULT 0,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS idx_travel_agents_property_code ON hotel_travel_agents (property_id, code);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_travel_agents_tenant ON hotel_travel_agents (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_travel_agents_active ON hotel_travel_agents (property_id, is_active);"))

        # Hotel OTAs
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS hotel_otas (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                property_id UUID NOT NULL REFERENCES hotel_properties(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                name VARCHAR(150) NOT NULL,
                code VARCHAR(30) NOT NULL,
                contact_person VARCHAR(100),
                phone VARCHAR(30),
                email VARCHAR(150),
                commission_percentage NUMERIC(5, 2) DEFAULT 15,
                contract_details JSON DEFAULT '{}'::json,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS idx_otas_property_code ON hotel_otas (property_id, code);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_otas_tenant ON hotel_otas (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_otas_active ON hotel_otas (property_id, is_active);"))

        # Hotel Group Bookings
        conn.execute(sa.text("""
            CREATE TABLE IF NOT EXISTS hotel_group_bookings (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                property_id UUID NOT NULL REFERENCES hotel_properties(id) ON DELETE CASCADE,
                tenant_id UUID NOT NULL,
                group_name VARCHAR(150) NOT NULL,
                group_code VARCHAR(40) UNIQUE NOT NULL,
                contact_person VARCHAR(100),
                phone VARCHAR(30),
                email VARCHAR(150),
                total_rooms INTEGER DEFAULT 0,
                check_in_date DATE,
                check_out_date DATE,
                status VARCHAR(30) DEFAULT 'Enquiry',
                group_rate NUMERIC(12, 2) DEFAULT 0,
                commission_percentage NUMERIC(5, 2) DEFAULT 0,
                release_date DATE,
                cutoff_date DATE,
                special_requests TEXT,
                notes TEXT,
                created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_group_bookings_property ON hotel_group_bookings (property_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_group_bookings_tenant ON hotel_group_bookings (tenant_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_group_bookings_status ON hotel_group_bookings (property_id, status);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_group_bookings_code ON hotel_group_bookings (group_code);"))

        # Hotel Buildings - add missing columns if table exists
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS trade_licence_no VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS gst_no VARCHAR(20);"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS fire_licence_no VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS description TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS total_floors INTEGER DEFAULT 1;"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS address TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS amenities JSONB DEFAULT '[]'::jsonb;"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS has_elevator BOOLEAN DEFAULT TRUE;"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS has_parking BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_buildings ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE;"))

        # Add new columns to hotel_reservations for different reservation types
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS corporate_id UUID REFERENCES hotel_corporates(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS travel_agent_id UUID REFERENCES hotel_travel_agents(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS ota_id UUID REFERENCES hotel_otas(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS group_booking_id UUID REFERENCES hotel_group_bookings(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS ota_booking_id VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS ota_confirmation_number VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS corporate_contract_rate NUMERIC(12, 2);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS corporate_voucher_number VARCHAR(50);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS travel_agent_commission NUMERIC(12, 2);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS travel_agent_voucher_number VARCHAR(50);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS group_room_number INTEGER;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS group_rate_override NUMERIC(12, 2);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS is_repeat_guest BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS previous_stay_count INTEGER DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS loyalty_discount NUMERIC(5, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS internal_notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS total_estimated_charges NUMERIC(14, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS cancellation_reason TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP WITHOUT TIME ZONE;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS cancelled_by UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS cancellation_fee NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMP WITHOUT TIME ZONE;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS actual_check_in_at TIMESTAMP WITHOUT TIME ZONE;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservations ADD COLUMN IF NOT EXISTS actual_check_out_at TIMESTAMP WITHOUT TIME ZONE;"))

        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_reservations_corporate ON hotel_reservations (corporate_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_reservations_travel_agent ON hotel_reservations (travel_agent_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_reservations_ota ON hotel_reservations (ota_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_reservations_group_booking ON hotel_reservations (group_booking_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_reservations_ota_booking ON hotel_reservations (ota_booking_id);"))
        conn.execute(sa.text("CREATE INDEX IF NOT EXISTS idx_reservations_source ON hotel_reservations (source);"))

        # Add new columns to hotel_reservation_rooms
        conn.execute(sa.text("ALTER TABLE hotel_reservation_rooms ADD COLUMN IF NOT EXISTS is_complimentary BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservation_rooms ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservation_rooms ADD COLUMN IF NOT EXISTS discount_reason VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservation_rooms ADD COLUMN IF NOT EXISTS pricing_rule_id UUID REFERENCES hotel_pricing_rules(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_reservation_rooms ADD COLUMN IF NOT EXISTS pricing_rule_name VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_reservation_rooms ADD COLUMN IF NOT EXISTS pricing_adjustment_amount NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_guests ADD COLUMN IF NOT EXISTS gender VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_guests ADD COLUMN IF NOT EXISTS notes TEXT;"))
        # Banquet Halls & Event Bookings extensions
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS building_id UUID REFERENCES hotel_buildings(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS hall_type VARCHAR(60) DEFAULT 'Banquet Hall';"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS floor_number INTEGER;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS pricing_by_event_type JSONB DEFAULT '{}'::jsonb;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS description TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS photos JSONB DEFAULT '[]'::jsonb;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS area_sqft NUMERIC(10, 2);"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS dimensions VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS theater_capacity INTEGER;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS banquet_capacity INTEGER;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS catering_included BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS is_outdoor BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS parking_slots INTEGER;"))
        conn.execute(sa.text("ALTER TABLE hotel_banquet_halls ADD COLUMN IF NOT EXISTS status VARCHAR(30) DEFAULT 'Available';"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS building_id UUID REFERENCES hotel_buildings(id) ON DELETE SET NULL;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS booking_code VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS event_title VARCHAR(200);"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS client_email VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS event_end_date DATE;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS days_count INTEGER DEFAULT 1;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS start_time VARCHAR(10);"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS end_time VARCHAR(10);"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS expected_guests INTEGER DEFAULT 50;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS discount_percentage NUMERIC(6, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS tax_amount NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS balance_due NUMERIC(14, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS payment_status VARCHAR(30) DEFAULT 'Pending';"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS packages JSONB DEFAULT '[]'::jsonb;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS client_documents JSONB DEFAULT '[]'::jsonb;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_event_bookings ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        # Housekeeping extensions
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_tasks ADD COLUMN IF NOT EXISTS room_number VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_tasks ADD COLUMN IF NOT EXISTS cleaning_type VARCHAR(40) DEFAULT 'Checkout';"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_tasks ADD COLUMN IF NOT EXISTS assigned_staff VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_lost_and_found ADD COLUMN IF NOT EXISTS room_number VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_lost_and_found ADD COLUMN IF NOT EXISTS found_location VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_lost_and_found ADD COLUMN IF NOT EXISTS found_by_name VARCHAR(150);"))
        # Maintenance ticket extensions
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS ticket_code VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS room_number VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS area_label VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS issue TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS estimated_cost NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS actual_cost NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS assigned_to_name VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS assigned_staff_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_maintenance_tickets ADD COLUMN IF NOT EXISTS previous_room_status VARCHAR(30);"))
        # Hotel staff extensions
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS profile_photo_url VARCHAR(500);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS joining_date DATE;"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS employment_type VARCHAR(30) DEFAULT 'Full-Time';"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS emergency_contact VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS id_proof_type VARCHAR(60);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS id_proof_number VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS work_status VARCHAR(30) DEFAULT 'Free';"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS current_assignment_type VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS current_assignment_label VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS rating NUMERIC(3, 2);"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS performance_notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_staff_members ADD COLUMN IF NOT EXISTS gender VARCHAR(20) DEFAULT 'Male';"))
        # Multi-Store Inventory & Purchase extensions
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS tenant_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS store_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS item_code VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS unit_cost NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS batch_number VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS expiry_date DATE;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS tenant_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS property_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS store_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS unit_cost NUMERIC(12, 2);"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS reference_no VARCHAR(100);"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS department VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_stock_ledger ADD COLUMN IF NOT EXISTS performed_by UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS tenant_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS vendor_code VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS email VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS address TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS category VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS payment_terms VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS opening_balance NUMERIC(14, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE;"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS tenant_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS requisition_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS store_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS order_date DATE DEFAULT CURRENT_DATE;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS expected_date DATE;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS category VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS pdf_url VARCHAR(500);"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS email_sent BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS email_sent_at TIMESTAMP WITHOUT TIME ZONE;"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS contact_person VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS pan_number VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS bank_name VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS account_number VARCHAR(60);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS ifsc_code VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_vendors ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS vendor_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS reorder_qty NUMERIC(12, 3) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS hsn_code VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS gst_rate NUMERIC(6, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS storage_location VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS photo_url VARCHAR(500);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_items ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS transfer_type VARCHAR(30) DEFAULT 'InterDepartment';"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS request_type VARCHAR(20) DEFAULT 'Transfer';"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS from_building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS to_building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS transport_staff_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS transport_person_name VARCHAR(120);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS transport_person_phone VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS vehicle_no VARCHAR(50);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_transfers ADD COLUMN IF NOT EXISTS status VARCHAR(30) DEFAULT 'Received';"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS invoice_number VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS gstin VARCHAR(30);"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS gst_percentage NUMERIC(6, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS gst_amount NUMERIC(14, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS subtotal NUMERIC(14, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS invoice_file_url VARCHAR(500);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_batches ADD COLUMN IF NOT EXISTS grn_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_batches ADD COLUMN IF NOT EXISTS grn_number VARCHAR(40);"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_wastages ADD COLUMN IF NOT EXISTS batch_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_inventory_wastages ADD COLUMN IF NOT EXISTS batch_number VARCHAR(80);"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_orders ADD COLUMN IF NOT EXISTS building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_requisitions ADD COLUMN IF NOT EXISTS building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_grns ADD COLUMN IF NOT EXISTS building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_invoices ADD COLUMN IF NOT EXISTS building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_supplier_payments ADD COLUMN IF NOT EXISTS building_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_purchase_returns ADD COLUMN IF NOT EXISTS building_id UUID;"))
        # Housekeeping checklist, notes, damage & lost-found extensions
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_tasks ADD COLUMN IF NOT EXISTS notes TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_tasks ADD COLUMN IF NOT EXISTS front_desk_note TEXT;"))
        conn.execute(sa.text("ALTER TABLE hotel_lost_and_found ADD COLUMN IF NOT EXISTS reservation_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_lost_and_found ADD COLUMN IF NOT EXISTS guest_name VARCHAR(150);"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_damage_reports ADD COLUMN IF NOT EXISTS charge_to_guest BOOLEAN DEFAULT TRUE;"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_damage_reports ADD COLUMN IF NOT EXISTS replacement_item_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_damage_reports ADD COLUMN IF NOT EXISTS replacement_qty NUMERIC(12, 3) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_damage_reports ADD COLUMN IF NOT EXISTS posted_to_folio BOOLEAN DEFAULT FALSE;"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_damage_reports ADD COLUMN IF NOT EXISTS reservation_id UUID;"))
        conn.execute(sa.text("ALTER TABLE hotel_housekeeping_damage_reports ADD COLUMN IF NOT EXISTS guest_name VARCHAR(150);"))
        # Optional folio item fields
        conn.execute(sa.text("ALTER TABLE hotel_folio_items ADD COLUMN IF NOT EXISTS item_type VARCHAR(60);"))
        conn.execute(sa.text("ALTER TABLE hotel_folio_items ADD COLUMN IF NOT EXISTS quantity NUMERIC(10, 2) DEFAULT 1;"))
        conn.execute(sa.text("ALTER TABLE hotel_folio_items ADD COLUMN IF NOT EXISTS unit_price NUMERIC(12, 2) DEFAULT 0;"))
        conn.execute(sa.text("ALTER TABLE hotel_folio_items ADD COLUMN IF NOT EXISTS notes TEXT;"))

except Exception as e:
    print(f"Schema startup migration note: {e}")

# Legacy schema migrations note: Handled via Alembic in production
# try:
#     with engine.begin() as conn:
#         conn.execute(sa.text("ALTER TABLE shop_settings ADD COLUMN IF NOT EXISTS cin_number VARCHAR;"))
#         conn.execute(sa.text("ALTER TABLE shop_settings ADD COLUMN IF NOT EXISTS upi_id VARCHAR;"))
#         conn.execute(sa.text("ALTER TABLE inventory_items ALTER COLUMN expiry_date DROP NOT NULL;"))
# except Exception as e:
#     print(f"Schema migration note: {e}")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Setup before app starts (like connecting to DB, handled by sqlalchemy sync here)
    yield
    # Cleanup when app stops

from fastapi.openapi.utils import get_openapi

def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title="SirfBill Hotel Backend",
        version="1.0.0",
        description="Hotel Management API with role-based authentication",
        routes=app.routes,
    )
    # Don't add global security - let each endpoint define its own
    # openapi_schema["security"] = [{"BearerAuth": []}]
    openapi_schema["components"]["securitySchemes"] = {
        "HTTPBearer": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Standard JWT token for all authenticated users"
        },
        "HotelAdminAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Hotel Admin / Property Owner - Full property access"
        },
        "BuildingManagerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Building Manager - Building-level access"
        },
        "FrontDeskAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Front Desk Staff - Reservations, check-in/out, guest services"
        },
        "HousekeepingAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Housekeeping Staff - Room status, cleaning schedules"
        },
        "InventoryAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Inventory Staff - Stock management, supplies"
        },
        "AccountsAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "Accounts Staff - Billing, payments, folios"
        }
    }
    app.openapi_schema = openapi_schema
    return app.openapi_schema

app = FastAPI(title="SirfBill Hotel Backend", lifespan=lifespan)
app.openapi = custom_openapi

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    print(f"⚠️ [422 VALIDATION ERROR] {request.method} {request.url.path} | Errors: {exc.errors()}", flush=True)
    return JSONResponse(status_code=422, content={"detail": exc.errors()})

@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception):
    import traceback
    print(f"❌ [500 UNHANDLED ERROR] {request.method} {request.url.path}: {exc}", flush=True)
    traceback.print_exc()
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {type(exc).__name__}: {exc}"},
        headers={"Access-Control-Allow-Origin": "*"},
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5194", "http://192.168.0.222:5194", "https://sirfapi.vwings247.me", "*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount the static files directory
os.makedirs("uploads", exist_ok=True)
os.makedirs("uploads/inventory", exist_ok=True)
os.makedirs("uploads/shop", exist_ok=True)
os.makedirs("uploads/kots", exist_ok=True)
os.makedirs("uploads/bills", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")

os.makedirs("downloads", exist_ok=True)
app.mount("/downloads", StaticFiles(directory="downloads"), name="downloads")

from routes.user import router as user_router, admin_router as user_admin_router
# from routes.doctor import router as doctor_router
# from routes.appointment import router as appointment_router
# from routes.lab_catalog import router as lab_catalog_router
# from routes.lab_booking import router as lab_booking_router
# from routes.story import router as story_router
from routes.auth import router as auth_router, alias_router as auth_alias_router
# Legacy payment, pos, accounts, and purchase routers retired for consolidated Restaurant platform
# from routes.payment import router as payment_router
# from routes.dashboard import router as dashboard_router
# from routes.banner import router as banner_router
# from routes.settings import router as settings_router
# from routes.shop_admin import router as shop_admin_router
# from routes.shop_settings import router as shop_settings_router
# from routes.pos_admin import router as pos_admin_router
# from routes.documents_admin import router as documents_admin_router
# from routes.search import router as search_router
# from routes.shop_orders import router as shop_orders_router
# from routes.accounts import router as accounts_router
# from routes.transactions import router as transactions_router
# from routes.transaction_categories import router as transaction_categories_router
# from routes.accounting_extended import router as accounting_extended_router
# from routes.lab_category import router as lab_category_router
# from routes.lab_template import router as lab_template_router
# from routes.distributor_admin import router as distributor_admin_router
# from routes.purchase_admin import router as purchase_admin_router

# Mount GraphQL Endpoint (Commented out for clean restaurant backend)
# graphql_app = GraphQLRouter(schema)
# app.include_router(graphql_app, prefix="/graphql")


# Mount REST Routes
app.include_router(user_router)
app.include_router(user_admin_router)
# app.include_router(doctor_router)
# app.include_router(appointment_router)
# app.include_router(lab_catalog_router)
# app.include_router(lab_booking_router)
# app.include_router(story_router)
app.include_router(auth_router)
app.include_router(auth_alias_router)
# app.include_router(payment_router)
# app.include_router(dashboard_router)
# app.include_router(banner_router)

# app.include_router(settings_router)
# app.include_router(shop_admin_router)
# from routes.shop_admin import alias_router as shop_alias_router
# app.include_router(shop_alias_router)
# app.include_router(shop_settings_router)
# app.include_router(pos_admin_router)
# app.include_router(documents_admin_router)
# app.include_router(search_router)
# app.include_router(shop_orders_router)
# app.include_router(accounts_router)
# app.include_router(transactions_router)
# app.include_router(transaction_categories_router)
# app.include_router(accounting_extended_router)
# app.include_router(lab_category_router)
# app.include_router(lab_template_router)
# app.include_router(distributor_admin_router)
# app.include_router(purchase_admin_router)

# Printer Shop Routes (Commented out for Restaurant Backend)
# from routes.print_services import router as print_services_router
# from routes.print_jobs import router as print_jobs_router
# from routes.machines import router as machines_router
from routes.app_version import router as app_version_router

# app.include_router(print_services_router)
# app.include_router(print_jobs_router)
# app.include_router(machines_router)
app.include_router(app_version_router)

# --- Hotel & Core Routers ---
from routes.service_plans import router as service_plans_router
from routes.restaurant_subscriptions import router as restaurant_subscriptions_router
from routes.hardware import router as hardware_router
from routes.hotel_pms import router as hotel_pms_router
from routes.hotel_operations import router as hotel_operations_router
from routes.hotel_finance import router as hotel_finance_router
from routes.hotel_reservations import router as hotel_reservations_router
from routes.hotel_staff import router as hotel_staff_router
from routes.hotel_pricing import router as hotel_pricing_router
from routes.hotel_subscriptions import router as hotel_subscriptions_router
from routes.hotel_inventory import router as hotel_inventory_router
from routes.hotel_purchase import router as hotel_purchase_router

app.include_router(service_plans_router)
app.include_router(restaurant_subscriptions_router)
app.include_router(hardware_router)
app.include_router(hotel_pms_router)
app.include_router(hotel_operations_router)
app.include_router(hotel_finance_router)
app.include_router(hotel_reservations_router)
app.include_router(hotel_staff_router)
app.include_router(hotel_pricing_router)
app.include_router(hotel_subscriptions_router)
app.include_router(hotel_inventory_router)
app.include_router(hotel_purchase_router)

@app.get("/health")
def health_check():
    return {"status": "ok"}

@app.get("/v1/models")
def list_models():
    # OpenAI-compatible models endpoint - returns empty list (no AI models served)
    return {"object": "list", "data": []}

@app.get("/")
def read_root():
    return {"message": "Welcome to SirfBill Hotel Backend"}


