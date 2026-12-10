"""rename publishing records menu label to 挂售任务

Revision ID: s1k4l7m2n5i0
Revises: r0j3k6l1m4h9
Create Date: 2026-12-10 14:20:00.000000
"""
from alembic import op


revision = "s1k4l7m2n5i0"
down_revision = "r0j3k6l1m4h9"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE permissions SET name = '挂售任务' WHERE code = 'menu.publishing.records'"
    )


def downgrade():
    op.execute(
        "UPDATE permissions SET name = '挂售记录' WHERE code = 'menu.publishing.records'"
    )
