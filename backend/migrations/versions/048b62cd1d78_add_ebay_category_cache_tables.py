"""add ebay category cache tables

Revision ID: 048b62cd1d78
Revises: u3n6q9s4t7k2
Create Date: 2026-12-11 11:22:27.608899

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


# revision identifiers, used by Alembic.
revision = '048b62cd1d78'
down_revision = 'u3n6q9s4t7k2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('ebay_categories',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('marketplace_id', sa.String(length=16), nullable=False),
    sa.Column('category_tree_id', sa.String(length=32), nullable=False),
    sa.Column('category_id', sa.String(length=32), nullable=False),
    sa.Column('parent_category_id', sa.String(length=32), nullable=True),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('path', sa.String(length=768), server_default='', nullable=False),
    sa.Column('level', sa.Integer(), server_default='0', nullable=False),
    sa.Column('is_leaf', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('tree_version', sa.String(length=32), server_default='', nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('marketplace_id', 'category_id', name='uq_ebay_categories')
    )
    op.create_table('ebay_category_aspects',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('marketplace_id', sa.String(length=16), nullable=False),
    sa.Column('category_id', sa.String(length=32), nullable=False),
    sa.Column('aspect_name', sa.String(length=128), nullable=False),
    sa.Column('aspect_required', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('aspect_usage', sa.String(length=32), server_default='', nullable=False),
    sa.Column('aspect_data_type', sa.String(length=32), server_default='', nullable=False),
    sa.Column('aspect_mode', sa.String(length=32), server_default='', nullable=False),
    sa.Column('aspect_values', sa.JSON(), nullable=True),
    sa.Column('synced_at', mysql.DATETIME(fsp=6), nullable=True),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('marketplace_id', 'category_id', 'aspect_name', name='uq_ebay_category_aspects')
    )
    op.create_table('ebay_category_mappings',
    sa.Column('id', mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
    sa.Column('local_category_id', mysql.BIGINT(unsigned=True), nullable=False),
    sa.Column('marketplace_id', sa.String(length=16), nullable=False),
    sa.Column('ebay_category_id', sa.String(length=32), nullable=False),
    sa.Column('ebay_category_name', sa.String(length=255), server_default='', nullable=False),
    sa.Column('ebay_category_path', sa.String(length=768), server_default='', nullable=False),
    sa.Column('is_default', sa.Boolean(), server_default='0', nullable=False),
    sa.Column('created_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.Column('updated_at', mysql.DATETIME(fsp=6), server_default=sa.text('CURRENT_TIMESTAMP(6)'), nullable=False),
    sa.ForeignKeyConstraint(['local_category_id'], ['product_categories.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('local_category_id', 'marketplace_id', name='uq_ebay_category_mappings')
    )


def downgrade():
    op.drop_table('ebay_category_mappings')
    op.drop_table('ebay_category_aspects')
    op.drop_table('ebay_categories')
