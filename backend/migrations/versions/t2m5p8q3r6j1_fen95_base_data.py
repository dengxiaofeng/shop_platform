"""95分基础数据表（成色 / 品牌 / 类目 ID 与名称）

Revision ID: t2m5p8q3r6j1
Revises: s1k4l7m2n5i0
Create Date: 2026-12-10 17:30:00.000000

95分开放平台未提供类目/成色全量查询接口，基础清单由 95分 对接人提供后
通过 `flask fen95-import-base-data` 导入；品牌可在白名单后按一级类目自动查询。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


# revision identifiers, used by Alembic.
revision = 't2m5p8q3r6j1'
down_revision = 's1k4l7m2n5i0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "fen95_base_data",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("account_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("data_type", sa.String(length=16), nullable=False),
        sa.Column("remote_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("parent_remote_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extra", sa.JSON(), nullable=True),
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
        sa.ForeignKeyConstraint(["account_id"], ["platform_accounts.id"], name="fk_fen95_base_data_account"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "data_type", "remote_id", name="uq_fen95_base_data"),
        sa.CheckConstraint("data_type IN ('category', 'brand', 'quality')", name="chk_fen95_base_data_type"),
    )


def downgrade():
    op.drop_table("fen95_base_data")
