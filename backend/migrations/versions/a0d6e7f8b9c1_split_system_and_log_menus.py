"""split system and log menu groups

Revision ID: a0d6e7f8b9c1
Revises: 9c5d6e7f8a0b
"""

from alembic import op
import sqlalchemy as sa


revision = "a0d6e7f8b9c1"
down_revision = "9c5d6e7f8a0b"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    bind.execute(sa.text(
        "INSERT IGNORE INTO permissions (code, name, perm_type, sort_order, status, visible) "
        "VALUES ('group.logs', '日志管理', 'menu', 95, 'active', 1)"
    ))
    group_id = bind.execute(sa.text("SELECT id FROM permissions WHERE code = 'group.logs'")).scalar_one()
    bind.execute(sa.text(
        "UPDATE permissions SET parent_id = :parent_id "
        "WHERE code IN ('menu.system.logs', 'menu.system.traces')"
    ), {"parent_id": group_id})
    bind.execute(sa.text(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, :permission_id FROM roles r WHERE r.code = 'super_admin'"
    ), {"permission_id": group_id})


def downgrade():
    bind = op.get_bind()
    system_id = bind.execute(sa.text("SELECT id FROM permissions WHERE code = 'group.system'")).scalar_one()
    logs_id = bind.execute(sa.text("SELECT id FROM permissions WHERE code = 'group.logs'")).scalar_one_or_none()
    bind.execute(sa.text(
        "UPDATE permissions SET parent_id = :parent_id "
        "WHERE code IN ('menu.system.logs', 'menu.system.traces')"
    ), {"parent_id": system_id})
    if logs_id is not None:
        bind.execute(sa.text("DELETE FROM role_permissions WHERE permission_id = :permission_id"), {"permission_id": logs_id})
        bind.execute(sa.text("DELETE FROM permissions WHERE id = :permission_id"), {"permission_id": logs_id})
