"""rename products permission group label to 商品管理

Revision ID: l4d7e0f5g8b3
Revises: k3c6d9e4f7a2
Create Date: 2026-12-09 14:30:00.000000
"""
from alembic import op


revision = "l4d7e0f5g8b3"
down_revision = "k3c6d9e4f7a2"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("UPDATE permissions SET name = '商品管理' WHERE code = 'group.products'")


def downgrade():
    op.execute("UPDATE permissions SET name = '商品中心' WHERE code = 'group.products'")