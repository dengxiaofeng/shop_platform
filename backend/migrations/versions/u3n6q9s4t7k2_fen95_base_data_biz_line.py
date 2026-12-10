"""95分基础数据增加业务线维度（成色按业务线区分）

Revision ID: u3n6q9s4t7k2
Revises: t2m5p8q3r6j1
Create Date: 2026-12-10 20:10:00.000000

95分 成色 ID 在不同业务线（鞋服潮玩美妆 / 包表配 / 3c）含义不同，
同一 ID 可重复出现，唯一键扩展为 (account_id, data_type, remote_id, biz_line)。

注意：account_id 上存在外键 fk_fen95_base_data_account，旧唯一键同时承担外键索引，
直接删除会报 1553，需先补建普通索引 ix_fen95_base_data_account。
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'u3n6q9s4t7k2'
down_revision = 't2m5p8q3r6j1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "fen95_base_data",
        sa.Column("biz_line", sa.String(length=16), nullable=False, server_default=""),
    )
    op.create_index("ix_fen95_base_data_account", "fen95_base_data", ["account_id"])
    op.drop_constraint("uq_fen95_base_data", "fen95_base_data", type_="unique")
    op.create_unique_constraint(
        "uq_fen95_base_data",
        "fen95_base_data",
        ["account_id", "data_type", "remote_id", "biz_line"],
    )


def downgrade():
    op.drop_constraint("uq_fen95_base_data", "fen95_base_data", type_="unique")
    op.create_unique_constraint(
        "uq_fen95_base_data",
        "fen95_base_data",
        ["account_id", "data_type", "remote_id"],
    )
    op.drop_index("ix_fen95_base_data_account", table_name="fen95_base_data")
    op.drop_column("fen95_base_data", "biz_line")
