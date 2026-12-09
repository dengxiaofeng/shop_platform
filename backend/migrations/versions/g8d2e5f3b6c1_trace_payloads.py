"""api trace payloads

Revision ID: g8d2e5f3b6c1
Revises: f7c1d9e4a2b5
Create Date: 2026-12-10 15:20:00.000000

api_traces 增加请求参数（query/body）与返回参数，敏感字段在写入前脱敏。
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'g8d2e5f3b6c1'
down_revision = 'f7c1d9e4a2b5'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("api_traces", sa.Column("request_query", sa.Text(), nullable=True))
    op.add_column("api_traces", sa.Column("request_body", sa.Text(), nullable=True))
    op.add_column("api_traces", sa.Column("response_body", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("api_traces", "response_body")
    op.drop_column("api_traces", "request_body")
    op.drop_column("api_traces", "request_query")
