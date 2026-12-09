"""drop reports menu

Revision ID: h9e3f6a4c8d2
Revises: g8d2e5f3b6c1
Create Date: 2026-12-10 16:05:00.000000

移除「经营报表」菜单权限；导出报表按钮改挂到工作台数据概览下。
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'h9e3f6a4c8d2'
down_revision = 'g8d2e5f3b6c1'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "DELETE rp FROM role_permissions rp JOIN permissions p ON rp.permission_id = p.id "
        "WHERE p.code = 'menu.reports'"
    )
    op.execute(
        "UPDATE permissions child JOIN permissions parent ON parent.code = 'menu.dashboard' "
        "SET child.parent_id = parent.id WHERE child.code = 'data.export'"
    )
    op.execute("DELETE FROM permissions WHERE code = 'menu.reports'")


def downgrade():
    op.execute(
        "INSERT IGNORE INTO permissions (code, name, perm_type, parent_id) "
        "SELECT 'menu.reports', '经营报表', 'menu', id FROM permissions WHERE code = 'group.workspace'"
    )
    op.execute(
        "UPDATE permissions child JOIN permissions parent ON parent.code = 'menu.reports' "
        "SET child.parent_id = parent.id WHERE child.code = 'data.export'"
    )
    op.execute(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'menu.reports' "
        "WHERE r.code IN ('super_admin', 'analyst')"
    )
