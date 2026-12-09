"""site settings

Revision ID: d5a7c2e8f1b3
Revises: c3e9a1f4d2b7
Create Date: 2026-12-09 10:20:00.000000

补充站点信息相关系统参数，供「系统设置」页面分组维护。
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd5a7c2e8f1b3'
down_revision = 'c3e9a1f4d2b7'
branch_labels = None
depends_on = None


SITE_SETTINGS = [
    ("site.name", "JSON_QUOTE('商城运营')", "站点名称，显示在管理端品牌与登录页"),
    ("site.description", "JSON_QUOTE('跨境商品采购、刊登与订单运营中枢')", "站点一句话描述"),
    ("site.copyright", "JSON_QUOTE('© 2026 商城运营')", "页面底部版权信息"),
    ("site.icp", "JSON_QUOTE('')", "ICP 备案号，留空则不展示"),
]


def upgrade():
    conn = op.get_bind()
    for key, value_expr, description in SITE_SETTINGS:
        conn.execute(
            sa.text(
                "INSERT IGNORE INTO system_configs (config_key, `value`, description) "
                f"VALUES (:key, {value_expr}, :description)"
            ),
            {"key": key, "description": description},
        )


def downgrade():
    conn = op.get_bind()
    keys = [key for key, _, _ in SITE_SETTINGS]
    conn.execute(
        sa.text("DELETE FROM system_configs WHERE config_key IN :keys").bindparams(
            sa.bindparam("keys", expanding=True)
        ),
        {"keys": keys},
    )
