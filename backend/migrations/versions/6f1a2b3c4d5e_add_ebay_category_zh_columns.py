"""add ebay category zh columns

Revision ID: 6f1a2b3c4d5e
Revises: 048b62cd1d78
Create Date: 2026-12-11 15:40:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '6f1a2b3c4d5e'
down_revision = '048b62cd1d78'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('ebay_categories', sa.Column('name_zh', sa.String(length=255), server_default='', nullable=False))
    op.add_column('ebay_categories', sa.Column('path_zh', sa.String(length=768), server_default='', nullable=False))


def downgrade():
    op.drop_column('ebay_categories', 'path_zh')
    op.drop_column('ebay_categories', 'name_zh')
