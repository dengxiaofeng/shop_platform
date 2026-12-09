"""add task.manage permission

Revision ID: b2d8f6e3c1a4
Revises: a1c7e5d2b9f0
Create Date: 2026-12-08 22:12:00.000000

"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'b2d8f6e3c1a4'
down_revision = 'a1c7e5d2b9f0'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        INSERT IGNORE INTO permissions (code, name, perm_type)
        VALUES ('task.manage', '管理定时任务', 'button')
        """
    )


def downgrade():
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (SELECT id FROM permissions WHERE code = 'task.manage')
        """
    )
    op.execute("DELETE FROM permissions WHERE code = 'task.manage'")
