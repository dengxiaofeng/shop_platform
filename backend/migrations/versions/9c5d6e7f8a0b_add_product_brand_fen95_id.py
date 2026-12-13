"""add explicit 95fen brand mapping

Revision ID: 9c5d6e7f8a0b
Revises: 8b4c5d6e7f9a
"""

from alembic import op
import sqlalchemy as sa

revision = "9c5d6e7f8a0b"
down_revision = "8b4c5d6e7f9a"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("product_brands", sa.Column("fen95_brand_id", sa.BigInteger(), nullable=True))
    op.create_unique_constraint("uq_product_brands_fen95_brand_id", "product_brands", ["fen95_brand_id"])


def downgrade():
    op.drop_constraint("uq_product_brands_fen95_brand_id", "product_brands", type_="unique")
    op.drop_column("product_brands", "fen95_brand_id")
