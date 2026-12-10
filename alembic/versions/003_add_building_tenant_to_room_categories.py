"""add_building_tenant_to_room_categories

Add building_id and tenant_id to hotel_room_categories for building-level
category management and multi-tenant isolation.

Revision ID: 003_room_categories_building_tenant
Revises: 002_hardware_tables
Create Date: 2026-12-10 00:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '003_room_categories_building_tenant'
down_revision: Union[str, Sequence[str], None] = '002_hardware_tables'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_columns = [c['name'] for c in inspector.get_columns('hotel_room_categories')]
    existing_indexes = [idx['name'] for idx in inspector.get_indexes('hotel_room_categories')]
    
    # Drop stale index if exists (from partial migration)
    if 'ix_hotel_room_categories_building_id' in existing_indexes:
        op.drop_index('ix_hotel_room_categories_building_id', table_name='hotel_room_categories')
    if 'ix_hotel_room_categories_tenant_id' in existing_indexes:
        op.drop_index('ix_hotel_room_categories_tenant_id', table_name='hotel_room_categories')
    
    # Add building_id column
    if 'building_id' not in existing_columns:
        op.add_column('hotel_room_categories',
            sa.Column('building_id', sa.UUID(), nullable=True, index=True)
        )
        op.create_foreign_key(
            'fk_hotel_room_categories_building_id',
            'hotel_room_categories', 'hotel_buildings',
            ['building_id'], ['id'],
            ondelete='SET NULL'
        )
    
    # Add tenant_id column
    if 'tenant_id' not in existing_columns:
        op.add_column('hotel_room_categories',
            sa.Column('tenant_id', sa.UUID(), nullable=True, index=True)
        )
    
    # Create indexes (with IF NOT EXISTS via checking)
    if 'ix_hotel_room_categories_building_id' not in existing_indexes:
        op.create_index('ix_hotel_room_categories_building_id', 'hotel_room_categories', ['building_id'], unique=False)
    if 'ix_hotel_room_categories_tenant_id' not in existing_indexes:
        op.create_index('ix_hotel_room_categories_tenant_id', 'hotel_room_categories', ['tenant_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_hotel_room_categories_tenant_id', table_name='hotel_room_categories')
    op.drop_index('ix_hotel_room_categories_building_id', table_name='hotel_room_categories')
    op.drop_constraint('fk_hotel_room_categories_building_id', 'hotel_room_categories', type_='foreignkey')
    op.drop_column('hotel_room_categories', 'tenant_id')
    op.drop_column('hotel_room_categories', 'building_id')