"""rename publishing records menu label to 挂售记录

Revision ID: p8h1i4j9k2f7
Revises: o7g0h3i8j1e6
Create Date: 2026-12-09 16:00:00.000000
"""
from alembic import op


revision = "p8h1i4j9k2f7"
down_revision = "o7g0h3i8j1e6"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE permissions SET name = '挂售记录' WHERE code = 'menu.publishing.records'"
    )


def downgrade():
    op.execute(
        "UPDATE permissions SET name = '发布记录' WHERE code = 'menu.publishing.records'"
    )