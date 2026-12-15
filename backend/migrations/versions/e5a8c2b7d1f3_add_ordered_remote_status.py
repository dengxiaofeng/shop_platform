"""Allow ordered remote_status on platform_products.

Revision ID: e5a8c2b7d1f3
Revises: d3f9e1a0b2c4
Create Date: 2026-12-15 13:20:00.000000
"""

from alembic import op


revision = "e5a8c2b7d1f3"
down_revision = "d3f9e1a0b2c4"
branch_labels = None
depends_on = None

_OLD_REMOTE_CHECK = (
    "remote_status IN ('draft', 'publishing', 'active', 'unpublishing', "
    "'inactive', 'sold', 'failed', 'unknown')"
)
_NEW_REMOTE_CHECK = (
    "remote_status IN ('draft', 'publishing', 'active', 'unpublishing', "
    "'inactive', 'sold', 'ordered', 'failed', 'unknown')"
)


def upgrade():
    op.execute("ALTER TABLE platform_products DROP CHECK chk_platform_products_remote")
    op.execute(
        f"ALTER TABLE platform_products ADD CONSTRAINT chk_platform_products_remote CHECK ({_NEW_REMOTE_CHECK})"
    )


def downgrade():
    op.execute("ALTER TABLE platform_products DROP CHECK chk_platform_products_remote")
    op.execute(
        f"ALTER TABLE platform_products ADD CONSTRAINT chk_platform_products_remote CHECK ({_OLD_REMOTE_CHECK})"
    )
