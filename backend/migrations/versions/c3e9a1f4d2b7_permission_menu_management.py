"""permission menu management

Revision ID: c3e9a1f4d2b7
Revises: b2d8f6e3c1a4
Create Date: 2026-12-08 23:10:00.000000

扩展 permissions 为可维护的菜单/按钮树：排序、状态、可见、路由与图标，
并补充目录节点与菜单管理相关权限。
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3e9a1f4d2b7'
down_revision = 'b2d8f6e3c1a4'
branch_labels = None
depends_on = None


MENU_GROUPS = [
    ("group.workspace", "工作台", 10),
    ("group.products", "商品中心", 20),
    ("group.ai", "AI 与采集", 30),
    ("group.publishing", "发布中心", 40),
    ("group.platforms", "平台管理", 50),
    ("group.orders", "订单中心", 60),
    ("group.inventory", "库存管理", 70),
    ("group.tasks", "任务中心", 80),
    ("group.system", "系统管理", 90),
]

NEW_PERMISSIONS = [
    ("menu.system.menus", "菜单管理", "menu", 60),
    ("menu.manage", "管理菜单", "button", 10),
]

PARENT_BY_CODE = {
    # 一级目录
    "menu.dashboard": "group.workspace",
    "menu.reports": "group.workspace",
    "menu.products": "group.products",
    "menu.products.create": "group.products",
    "menu.categories": "group.products",
    "menu.brands": "group.products",
    "menu.reviews": "group.products",
    "menu.products.archived": "group.products",
    "menu.import": "group.products",
    "menu.ai.recognition": "group.ai",
    "menu.ai.records": "group.ai",
    "menu.collection": "group.ai",
    "menu.collection.records": "group.ai",
    "menu.publishing": "group.publishing",
    "menu.publishing.batch": "group.publishing",
    "menu.publishing.unpublish": "group.publishing",
    "menu.publishing.store_unpublish": "group.publishing",
    "menu.publishing.records": "group.publishing",
    "menu.platforms": "group.platforms",
    "menu.platforms.wechat": "group.platforms",
    "menu.platforms.fen95": "group.platforms",
    "menu.platforms.ebay": "group.platforms",
    "menu.platforms.hongbulin": "group.platforms",
    "menu.platforms.mappings": "group.platforms",
    "menu.platforms.auth": "group.platforms",
    "menu.orders": "group.orders",
    "menu.inventory": "group.inventory",
    "menu.tasks": "group.tasks",
    "menu.system.users": "group.system",
    "menu.system.roles": "group.system",
    "menu.system.permissions": "group.system",
    "menu.system.menus": "group.system",
    "menu.system.logs": "group.system",
    "menu.system.settings": "group.system",
    "menu.system.notifications": "group.system",
    # 按钮挂在对应菜单下
    "product.create": "menu.products",
    "product.update": "menu.products",
    "product.archive": "menu.products",
    "product.review": "menu.products",
    "product.price.batch": "menu.products",
    "product.cost.view": "menu.products",
    "product.export": "menu.products",
    "product.import": "menu.products",
    "publishing.publish": "menu.publishing",
    "publishing.unpublish": "menu.publishing",
    "publishing.store_unpublish": "menu.publishing",
    "order.ship": "menu.orders",
    "order.refund": "menu.orders",
    "order.export": "menu.orders",
    "inventory.adjust": "menu.inventory",
    "inventory.stocktake": "menu.inventory",
    "account.authorize": "menu.platforms.auth",
    "data.export": "menu.reports",
    "user.manage": "menu.system.users",
    "role.manage": "menu.system.roles",
    "settings.manage": "menu.system.settings",
    "menu.manage": "menu.system.menus",
    "task.manage": "menu.tasks",
}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("permissions")}

    additions = [
        ("sort_order", sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0")),
        ("status", sa.Column("status", sa.String(length=16), nullable=False, server_default="active")),
        ("visible", sa.Column("visible", sa.Boolean(), nullable=False, server_default="1")),
        ("path", sa.Column("path", sa.String(length=255), nullable=True)),
        ("icon", sa.Column("icon", sa.String(length=64), nullable=True)),
    ]
    for name, column in additions:
        if name not in columns:
            op.add_column("permissions", column)

    check_names = {item.get("name") for item in inspector.get_check_constraints("permissions")}
    if "chk_permissions_status" not in check_names:
        op.create_check_constraint("chk_permissions_status", "permissions", "status IN ('active', 'disabled')")

    for code, name, sort_order in MENU_GROUPS:
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO permissions (code, name, perm_type, sort_order) "
                "VALUES (:code, :name, 'menu', :sort_order)"
            ),
            {"code": code, "name": name, "sort_order": sort_order},
        )
    for code, name, perm_type, sort_order in NEW_PERMISSIONS:
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO permissions (code, name, perm_type, sort_order) "
                "VALUES (:code, :name, :perm_type, :sort_order)"
            ),
            {"code": code, "name": name, "perm_type": perm_type, "sort_order": sort_order},
        )

    rows = bind.execute(sa.text("SELECT id, code FROM permissions")).all()
    code_to_id = {row.code: row.id for row in rows}
    for child_code, parent_code in PARENT_BY_CODE.items():
        child_id = code_to_id.get(child_code)
        parent_id = code_to_id.get(parent_code)
        if child_id is None or parent_id is None:
            continue
        bind.execute(
            sa.text("UPDATE permissions SET parent_id = :parent_id WHERE id = :child_id AND parent_id IS NULL"),
            {"parent_id": parent_id, "child_id": child_id},
        )

    granted_codes = [code for code, _name, _sort in MENU_GROUPS] + [code for code, _n, _t, _s in NEW_PERMISSIONS]
    for code in granted_codes:
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
                "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = :code WHERE r.code = 'super_admin'"
            ),
            {"code": code},
        )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE rp FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id "
            "WHERE p.code LIKE 'group.%' OR p.code IN ('menu.system.menus', 'menu.manage')"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE permissions child JOIN permissions parent ON parent.id = child.parent_id "
            "SET child.parent_id = NULL WHERE parent.code LIKE 'group.%'"
        )
    )
    bind.execute(sa.text("DELETE FROM permissions WHERE code LIKE 'group.%'"))
    bind.execute(sa.text("DELETE FROM permissions WHERE code IN ('menu.system.menus', 'menu.manage')"))

    inspector = sa.inspect(bind)
    check_names = {item.get("name") for item in inspector.get_check_constraints("permissions")}
    if "chk_permissions_status" in check_names:
        op.drop_constraint("chk_permissions_status", "permissions", type_="check")
    columns = {column["name"] for column in inspector.get_columns("permissions")}
    for name in ("icon", "path", "visible", "status", "sort_order"):
        if name in columns:
            op.drop_column("permissions", name)
