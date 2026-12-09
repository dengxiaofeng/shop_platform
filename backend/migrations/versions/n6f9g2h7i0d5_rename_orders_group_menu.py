"""rename orders permission group and menu label to 订单管理

Revision ID: n6f9g2h7i0d5
Revises: m5e8f1g6h9c4
Create Date: 2026-12-09 14:45:00.000000
"""
from alembic import op


revision = "n6f9g2h7i0d5"
down_revision = "m5e8f1g6h9c4"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE permissions SET name = '订单管理' "
        "WHERE code IN ('group.orders', 'menu.orders')"
    )


def downgrade():
    op.execute(
        "UPDATE permissions SET name = '订单中心' WHERE code = 'group.orders'"
    )
    op.execute(
        "UPDATE permissions SET name = '订单中心' WHERE code = 'menu.orders'"
    )