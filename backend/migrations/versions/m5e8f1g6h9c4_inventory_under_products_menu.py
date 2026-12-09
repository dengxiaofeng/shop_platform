"""hang inventory menu under products group

Revision ID: m5e8f1g6h9c4
Revises: l4d7e0f5g8b3
Create Date: 2026-12-09 14:40:00.000000
"""
from alembic import op


revision = "m5e8f1g6h9c4"
down_revision = "l4d7e0f5g8b3"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE permissions child "
        "JOIN permissions parent ON parent.code = 'group.products' "
        "SET child.parent_id = parent.id "
        "WHERE child.code = 'menu.inventory'"
    )
    op.execute(
        "DELETE rp FROM role_permissions rp "
        "JOIN permissions p ON rp.permission_id = p.id "
        "WHERE p.code = 'group.inventory'"
    )
    op.execute("DELETE FROM permissions WHERE code = 'group.inventory'")


def downgrade():
    op.execute(
        "INSERT IGNORE INTO permissions (code, name, perm_type, sort_order) "
        "VALUES ('group.inventory', '库存管理', 'menu', 70)"
    )
    op.execute(
        "UPDATE permissions child "
        "JOIN permissions parent ON parent.code = 'group.inventory' "
        "SET child.parent_id = parent.id "
        "WHERE child.code = 'menu.inventory'"
    )