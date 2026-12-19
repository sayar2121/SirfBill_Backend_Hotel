"""add profile_image_url and photos to hotel_buildings

Revision ID: 7f3279e95e8a
Revises: b2d4f6h8j0l2
Create Date: 2026-12-19 12:00:15.340399

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '7f3279e95e8a'
down_revision: Union[str, Sequence[str], None] = 'b2d4f6h8j0l2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('hotel_buildings', sa.Column('profile_image_url', sa.Text(), nullable=True))
    op.add_column('hotel_buildings', sa.Column('photos', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.drop_column('hotel_buildings', 'has_parking')
    op.drop_column('hotel_buildings', 'has_elevator')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('hotel_buildings', sa.Column('has_elevator', sa.BOOLEAN(), autoincrement=False, nullable=True))
    op.add_column('hotel_buildings', sa.Column('has_parking', sa.BOOLEAN(), autoincrement=False, nullable=True))
    op.drop_column('hotel_buildings', 'photos')
    op.drop_column('hotel_buildings', 'profile_image_url')
