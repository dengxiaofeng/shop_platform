"""add product brand miniprogram brand id

Revision ID: 8b4c5d6e7f9a
Revises: 7a2b3c4d5e6f
Create Date: 2026-12-11 18:05:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '8b4c5d6e7f9a'
down_revision = '7a2b3c4d5e6f'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if 'miniprogram_brand_id' not in {column['name'] for column in inspector.get_columns('product_brands')}:
        op.add_column('product_brands', sa.Column('miniprogram_brand_id', sa.String(length=64), nullable=True))
    if not any(constraint['column_names'] == ['miniprogram_brand_id'] for constraint in inspector.get_unique_constraints('product_brands')):
        op.create_unique_constraint('uq_product_brands_miniprogram_brand_id', 'product_brands', ['miniprogram_brand_id'])


def downgrade():
    op.drop_constraint('uq_product_brands_miniprogram_brand_id', 'product_brands', type_='unique')
    op.drop_column('product_brands', 'miniprogram_brand_id')
