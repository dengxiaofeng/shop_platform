"""add brand logo columns

Revision ID: o7g0h3i8j1e6
Revises: n6f9g2h7i0d5
Create Date: 2026-12-09 15:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "o7g0h3i8j1e6"
down_revision = "n6f9g2h7i0d5"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("product_brands", sa.Column("logo_object_key", sa.String(length=512), nullable=True))
    op.add_column("product_brands", sa.Column("logo_mime_type", sa.String(length=64), nullable=True))
    op.add_column("product_brands", sa.Column("logo_sha256", sa.String(length=64), nullable=True))
    op.add_column("product_brands", sa.Column("logo_size_bytes", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("product_brands", "logo_size_bytes")
    op.drop_column("product_brands", "logo_sha256")
    op.drop_column("product_brands", "logo_mime_type")
    op.drop_column("product_brands", "logo_object_key")