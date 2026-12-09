"""supplier management

Revision ID: j2b5c8d3e6f1
Revises: i1a4b7c2d9e5
Create Date: 2026-12-09 12:00:00.000000

新增供应商档案表，并为采购单增加供应商外键；历史采购单保留名称快照。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


# revision identifiers, used by Alembic.
revision = 'j2b5c8d3e6f1'
down_revision = 'i1a4b7c2d9e5'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "suppliers",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("contact", sa.String(length=64), nullable=True),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("remark", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_suppliers_name"),
        sa.CheckConstraint("status IN ('active', 'disabled')", name="chk_suppliers_status"),
    )
    op.create_index("idx_suppliers_status", "suppliers", ["status", "created_at", "id"])

    op.add_column(
        "procurement_orders",
        sa.Column("supplier_id", mysql.BIGINT(unsigned=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_procurement_orders_supplier",
        "procurement_orders",
        "suppliers",
        ["supplier_id"],
        ["id"],
    )
    op.create_index(
        "idx_procurement_orders_supplier_id", "procurement_orders", ["supplier_id"]
    )


def downgrade():
    op.drop_index("idx_procurement_orders_supplier_id", table_name="procurement_orders")
    op.drop_constraint(
        "fk_procurement_orders_supplier", "procurement_orders", type_="foreignkey"
    )
    op.drop_column("procurement_orders", "supplier_id")
    op.drop_index("idx_suppliers_status", table_name="suppliers")
    op.drop_table("suppliers")
