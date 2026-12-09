"""api traces and business events

Revision ID: f7c1d9e4a2b5
Revises: e6b9d3a1c7f2
Create Date: 2026-12-10 09:00:00.000000

API 请求追踪（api_traces）与业务操作链路（business_events），
并登记「接口追踪」菜单权限。
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


# revision identifiers, used by Alembic.
revision = 'f7c1d9e4a2b5'
down_revision = 'e6b9d3a1c7f2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "api_traces",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("username", sa.String(length=64), nullable=True),
        sa.Column("client_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_api_traces_created", "api_traces", ["created_at"])
    op.create_index("idx_api_traces_request", "api_traces", ["request_id"])
    op.create_index("idx_api_traces_path", "api_traces", ["path", "created_at"])

    op.create_table(
        "business_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=True),
        sa.Column("entity_no", sa.String(length=64), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="succeeded"),
        sa.Column("message", sa.String(length=255), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("actor_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_business_events_entity", "business_events", ["entity_type", "entity_id", "created_at"])
    op.create_index("idx_business_events_trace", "business_events", ["trace_id"])
    op.create_index("idx_business_events_action", "business_events", ["action", "created_at"])

    op.execute(
        "INSERT IGNORE INTO permissions (code, name, perm_type, parent_id, sort_order, status, visible, path) "
        "SELECT 'menu.system.traces', '接口追踪', 'menu', id, 95, 'active', 1, '/system/traces' "
        "FROM permissions WHERE code = 'group.system'"
    )
    op.execute(
        "INSERT IGNORE INTO role_permissions (role_id, permission_id) "
        "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'menu.system.traces' "
        "WHERE r.code = 'super_admin'"
    )


def downgrade():
    op.execute(
        "DELETE FROM role_permissions WHERE permission_id IN "
        "(SELECT id FROM permissions WHERE code = 'menu.system.traces')"
    )
    op.execute("DELETE FROM permissions WHERE code = 'menu.system.traces'")
    op.drop_table("business_events")
    op.drop_table("api_traces")
