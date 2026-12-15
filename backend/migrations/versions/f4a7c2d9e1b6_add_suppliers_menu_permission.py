"""Add 供应商 menu permission.

Revision ID: f4a7c2d9e1b6
Revises: e5a8c2b7d1f3
Create Date: 2026-12-15 14:10:00.000000
"""

from alembic import op


revision = "f4a7c2d9e1b6"
down_revision = "e5a8c2b7d1f3"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "INSERT IGNORE INTO permissions (code, name, perm_type, parent_id, sort_order, status, visible, path) "
        "SELECT 'menu.suppliers', '供应商', 'menu', "
        "(SELECT id FROM permissions WHERE code = 'group.products'), 25, 'active', 1, '/products/suppliers'"
    )
    op.execute(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'menu.suppliers' "
        "WHERE r.code = 'super_admin'"
    )
    # 已拥有「采购管理」权限的角色同步授予供应商菜单
    op.execute(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT rp.role_id, p_new.id FROM role_permissions rp "
        "JOIN permissions p_old ON p_old.id = rp.permission_id AND p_old.code = 'menu.procurement' "
        "JOIN permissions p_new ON p_new.code = 'menu.suppliers'"
    )


def downgrade():
    op.execute(
        "DELETE FROM role_permissions WHERE permission_id IN "
        "(SELECT id FROM permissions WHERE code = 'menu.suppliers')"
    )
    op.execute("DELETE FROM permissions WHERE code = 'menu.suppliers'")
