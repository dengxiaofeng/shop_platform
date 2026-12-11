"""add ebay category aspect zh columns

Revision ID: 7a2b3c4d5e6f
Revises: 6f1a2b3c4d5e
Create Date: 2026-12-11 16:20:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7a2b3c4d5e6f'
down_revision = '6f1a2b3c4d5e'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'ebay_category_aspects',
        sa.Column('aspect_name_zh', sa.String(length=128), server_default='', nullable=False),
    )
    op.add_column('ebay_category_aspects', sa.Column('aspect_values_zh', sa.JSON(), nullable=True))


def downgrade():
    op.drop_column('ebay_category_aspects', 'aspect_values_zh')
    op.drop_column('ebay_category_aspects', 'aspect_name_zh')
