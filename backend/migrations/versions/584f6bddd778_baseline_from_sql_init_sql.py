"""baseline from sql/init.sql

Revision ID: 584f6bddd778
Revises: 
Create Date: 2026-12-08 14:29:51.769182

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '584f6bddd778'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    """Tables are created by sql/init.sql. This revision only marks that baseline."""
    inspector = sa.inspect(op.get_bind())
    if "users" not in inspector.get_table_names():
        raise RuntimeError("基线表尚未创建。请先导入 sql/init.sql，再执行 flask db stamp head。")


def downgrade():
    raise RuntimeError("基线结构由 sql/init.sql 管理，不从这里删除表。")
