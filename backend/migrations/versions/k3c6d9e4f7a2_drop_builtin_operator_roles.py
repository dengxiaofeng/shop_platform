"""drop builtin operator roles

Revision ID: k3c6d9e4f7a2
Revises: j2b5c8d3e6f1
Create Date: 2026-12-09 14:05:00.000000

移除未使用的内置业务角色，只保留超级管理员。
"""
from alembic import op
import sqlalchemy as sa


revision = "k3c6d9e4f7a2"
down_revision = "j2b5c8d3e6f1"
branch_labels = None
depends_on = None

ROLE_CODES = (
    "product_operator",
    "product_reviewer",
    "platform_operator",
    "order_clerk",
    "warehouse_clerk",
    "analyst",
)

ROLE_ROWS = (
    ("product_operator", "商品运营", "新增、编辑、图片识别、采集、审核申请、商品库"),
    ("product_reviewer", "商品审核员", "审核、驳回、确认关键字段"),
    ("platform_operator", "平台运营", "授权店铺范围内发布、上下架、同步、重试"),
    ("order_clerk", "订单人员", "订单查询、发货、售后、订单导出"),
    ("warehouse_clerk", "仓库人员", "入库、出库、盘点、库存调整"),
    ("analyst", "数据分析人员", "授权报表查询及导出"),
)

ROLE_GRANTS = {
    "product_operator": (
        "menu.dashboard", "menu.products", "menu.products.create", "menu.categories", "menu.brands",
        "menu.products.archived", "menu.ai.recognition", "menu.ai.records", "menu.collection",
        "menu.collection.records", "menu.import", "menu.tasks", "menu.procurement",
        "product.create", "product.update", "product.archive", "product.cost.view", "product.export", "product.import",
        "procurement.create", "procurement.update",
    ),
    "product_reviewer": (
        "menu.dashboard", "menu.products", "menu.reviews", "product.review", "product.cost.view",
    ),
    "platform_operator": (
        "menu.dashboard", "menu.publishing", "menu.publishing.batch", "menu.publishing.unpublish",
        "menu.publishing.store_unpublish", "menu.publishing.records", "menu.platforms",
        "menu.platforms.wechat", "menu.platforms.fen95", "menu.platforms.ebay", "menu.platforms.hongbulin",
        "menu.platforms.mappings", "menu.platforms.auth", "menu.tasks",
        "publishing.publish", "publishing.unpublish", "publishing.store_unpublish", "account.authorize",
    ),
    "order_clerk": (
        "menu.dashboard", "menu.orders", "menu.tasks", "order.ship", "order.export",
    ),
    "warehouse_clerk": (
        "menu.dashboard", "menu.inventory", "menu.tasks", "menu.procurement",
        "inventory.adjust", "inventory.stocktake", "procurement.receive",
    ),
    "analyst": ("menu.dashboard", "data.export"),
}


def upgrade():
    bind = op.get_bind()
    codes = ", ".join(f"'{code}'" for code in ROLE_CODES)
    bind.execute(sa.text(
        "DELETE ur FROM user_roles ur "
        "JOIN roles r ON r.id = ur.role_id "
        f"WHERE r.code IN ({codes})"
    ))
    bind.execute(sa.text(
        "DELETE rp FROM role_permissions rp "
        "JOIN roles r ON r.id = rp.role_id "
        f"WHERE r.code IN ({codes})"
    ))
    bind.execute(sa.text(f"DELETE FROM roles WHERE code IN ({codes})"))


def downgrade():
    bind = op.get_bind()
    for code, name, description in ROLE_ROWS:
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO roles (code, name, description, is_system) "
                "VALUES (:code, :name, :description, 1)"
            ),
            {"code": code, "name": name, "description": description},
        )
    for role_code, permissions in ROLE_GRANTS.items():
        for code in permissions:
            bind.execute(
                sa.text(
                    "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = :code "
                    "WHERE r.code = :role_code"
                ),
                {"role_code": role_code, "code": code},
            )
