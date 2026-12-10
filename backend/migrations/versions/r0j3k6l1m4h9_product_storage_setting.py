"""product image storage system setting

Revision ID: r0j3k6l1m4h9
Revises: q9i2j5k0l3g8
Create Date: 2026-12-10 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "r0j3k6l1m4h9"
down_revision = "q9i2j5k0l3g8"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT IGNORE INTO system_configs (config_key, `value`, description) "
            "VALUES (:key, JSON_QUOTE('both'), :description)"
        ),
        {
            "key": "upload.product_storage",
            "description": "商品主图默认存储：local 仅本地、cos 仅腾讯云 COS、both 本地与 COS 双写",
        },
    )


def downgrade():
    conn = op.get_bind()
    conn.execute(
        sa.text("DELETE FROM system_configs WHERE config_key = :key"),
        {"key": "upload.product_storage"},
    )