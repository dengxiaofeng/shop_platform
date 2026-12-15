"""Add Webhook 回调 menu permission.

Revision ID: d3f9e1a0b2c4
Revises: c2f8d9e0a1b3
Create Date: 2026-12-15 13:10:00.000000
"""

from alembic import op


revision = "d3f9e1a0b2c4"
down_revision = "c2f8d9e0a1b3"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "INSERT IGNORE INTO permissions (code, name, perm_type, parent_id, sort_order, status, visible, path) "
        "SELECT 'menu.system.webhooks', 'Webhook 回调', 'menu', "
        "COALESCE("
        "(SELECT id FROM permissions WHERE code = 'group.logs'), "
        "(SELECT id FROM permissions WHERE code = 'group.system')"
        "), 96, 'active', 1, '/system/webhooks'"
    )
    op.execute(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'menu.system.webhooks' "
        "WHERE r.code = 'super_admin'"
    )
    # 已拥有「接口追踪」权限的角色同步授予 Webhook 回调
    op.execute(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT rp.role_id, p_new.id FROM role_permissions rp "
        "JOIN permissions p_old ON p_old.id = rp.permission_id AND p_old.code = 'menu.system.traces' "
        "JOIN permissions p_new ON p_new.code = 'menu.system.webhooks'"
    )


def downgrade():
    op.execute(
        "DELETE FROM role_permissions WHERE permission_id IN "
        "(SELECT id FROM permissions WHERE code = 'menu.system.webhooks')"
    )
    op.execute("DELETE FROM permissions WHERE code = 'menu.system.webhooks'")
