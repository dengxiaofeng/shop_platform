"""procurement management

Revision ID: i1a4b7c2d9e5
Revises: h9e3f6a4c8d2
Create Date: 2026-12-09 10:00:00.000000

新增采购单表与「采购管理」菜单权限；采购入库复用库存流水，人工调整不影响采购单据。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


# revision identifiers, used by Alembic.
revision = 'i1a4b7c2d9e5'
down_revision = 'h9e3f6a4c8d2'
branch_labels = None
depends_on = None


PERMISSIONS = [
    ("menu.procurement", "采购管理", "menu", "group.products", 25),
    ("procurement.create", "新建采购单", "button", "menu.procurement", 10),
    ("procurement.update", "编辑采购单", "button", "menu.procurement", 20),
    ("procurement.receive", "采购入库", "button", "menu.procurement", 30),
    ("procurement.cancel", "取消采购单", "button", "menu.procurement", 40),
]

ROLE_GRANTS = {
    "super_admin": [code for code, _name, _type, _parent, _sort in PERMISSIONS],
    "product_operator": ["menu.procurement", "procurement.create", "procurement.update"],
    "warehouse_clerk": ["menu.procurement", "procurement.receive"],
}


def upgrade():
    op.create_table(
        "procurement_orders",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("procurement_no", sa.String(length=64), nullable=False),
        sa.Column("product_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("sku_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("supplier_name", sa.String(length=128), nullable=False),
        sa.Column("supplier_contact", sa.String(length=128), nullable=True),
        sa.Column("quantity", mysql.INTEGER(unsigned=True), nullable=False, server_default="1"),
        sa.Column("unit_cost", sa.Numeric(precision=18, scale=4), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Numeric(precision=18, scale=4), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="CNY"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("warehouse_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("expected_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("received_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("remark", sa.String(length=1000), nullable=True),
        sa.Column("created_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("updated_by", mysql.BIGINT(unsigned=True), nullable=True),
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
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name="fk_procurement_orders_product"),
        sa.ForeignKeyConstraint(["sku_id"], ["product_skus.id"], name="fk_procurement_orders_sku"),
        sa.ForeignKeyConstraint(["warehouse_id"], ["warehouses.id"], name="fk_procurement_orders_warehouse"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_procurement_orders_created_by"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], name="fk_procurement_orders_updated_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("procurement_no", name="uq_procurement_orders_no"),
        sa.CheckConstraint(
            "status IN ('draft', 'ordered', 'received', 'cancelled')",
            name="chk_procurement_orders_status",
        ),
        sa.CheckConstraint("quantity > 0", name="chk_procurement_orders_quantity"),
        sa.CheckConstraint("unit_cost >= 0 AND total_cost >= 0", name="chk_procurement_orders_cost"),
    )
    op.create_index(
        "idx_procurement_orders_status", "procurement_orders", ["status", "created_at", "id"]
    )
    op.create_index("idx_procurement_orders_product", "procurement_orders", ["product_id"])
    op.create_index("idx_procurement_orders_supplier", "procurement_orders", ["supplier_name"])

    bind = op.get_bind()
    for code, name, perm_type, parent_code, sort_order in PERMISSIONS:
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO permissions "
                "(code, name, perm_type, parent_id, sort_order, status, visible, path) "
                "SELECT :code, :name, :perm_type, id, :sort_order, 'active', 1, :path "
                "FROM permissions WHERE code = :parent_code"
            ),
            {
                "code": code,
                "name": name,
                "perm_type": perm_type,
                "parent_code": parent_code,
                "sort_order": sort_order,
                "path": "/products/procurement" if code == "menu.procurement" else None,
            },
        )

    for role_code, codes in ROLE_GRANTS.items():
        for code in codes:
            bind.execute(
                sa.text(
                    "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = :code "
                    "WHERE r.code = :role_code"
                ),
                {"role_code": role_code, "code": code},
            )


def downgrade():
    op.execute(
        "DELETE rp FROM role_permissions rp JOIN permissions p ON rp.permission_id = p.id "
        "WHERE p.code IN ('menu.procurement', 'procurement.create', 'procurement.update', "
        "'procurement.receive', 'procurement.cancel')"
    )
    op.execute(
        "DELETE FROM permissions WHERE code IN "
        "('procurement.create', 'procurement.update', 'procurement.receive', 'procurement.cancel')"
    )
    op.execute("DELETE FROM permissions WHERE code = 'menu.procurement'")
    op.drop_index("idx_procurement_orders_supplier", table_name="procurement_orders")
    op.drop_index("idx_procurement_orders_product", table_name="procurement_orders")
    op.drop_index("idx_procurement_orders_status", table_name="procurement_orders")
    op.drop_table("procurement_orders")
