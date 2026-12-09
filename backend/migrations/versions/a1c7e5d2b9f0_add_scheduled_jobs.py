"""add scheduled jobs and logs

Revision ID: a1c7e5d2b9f0
Revises: 584f6bddd778
Create Date: 2026-12-08 22:10:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


# revision identifiers, used by Alembic.
revision = 'a1c7e5d2b9f0'
down_revision = '584f6bddd778'
branch_labels = None
depends_on = None


def _create_scheduled_jobs():
    op.create_table(
        "scheduled_jobs",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("job_group", sa.String(length=32), server_default="default", nullable=False),
        sa.Column("task_key", sa.String(length=64), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=True),
        sa.Column("cron_expression", sa.String(length=64), nullable=False),
        sa.Column("misfire_policy", sa.String(length=16), server_default="immediate", nullable=False),
        sa.Column("concurrent", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="paused", nullable=False),
        sa.Column("last_run_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("next_run_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("last_status", sa.String(length=16), nullable=True),
        sa.Column("remark", sa.String(length=255), nullable=True),
        sa.Column("created_by", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_scheduled_jobs_created_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_scheduled_jobs_name"),
        sa.CheckConstraint("status IN ('running', 'paused')", name="chk_scheduled_jobs_status"),
        sa.CheckConstraint(
            "misfire_policy IN ('immediate', 'skip')", name="chk_scheduled_jobs_misfire"
        ),
    )
    op.create_index("idx_scheduled_jobs_status", "scheduled_jobs", ["status", "next_run_at"])


def _create_scheduled_job_logs():
    op.create_table(
        "scheduled_job_logs",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("scheduled_job_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("job_name", sa.String(length=64), nullable=False),
        sa.Column("job_group", sa.String(length=32), server_default="default", nullable=False),
        sa.Column("task_key", sa.String(length=64), nullable=False),
        sa.Column("trigger_type", sa.String(length=16), server_default="cron", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="running", nullable=False),
        sa.Column("message", sa.String(length=2000), nullable=True),
        sa.Column("error", sa.String(length=1000), nullable=True),
        sa.Column("started_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("finished_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=6), server_default=sa.text("CURRENT_TIMESTAMP(6)"), nullable=False),
        sa.ForeignKeyConstraint(
            ["scheduled_job_id"],
            ["scheduled_jobs.id"],
            name="fk_scheduled_job_logs_job",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_scheduled_job_logs_job", "scheduled_job_logs", ["scheduled_job_id", "id"])
    op.create_index("idx_scheduled_job_logs_status", "scheduled_job_logs", ["status", "created_at"])


def upgrade():
    # Fresh databases import sql/init.sql first, which already creates these tables.
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "scheduled_jobs" not in tables:
        _create_scheduled_jobs()
    if "scheduled_job_logs" not in tables:
        _create_scheduled_job_logs()

    op.execute(
        """
        INSERT IGNORE INTO scheduled_jobs
          (name, job_group, task_key, parameters, cron_expression, misfire_policy, concurrent, status, remark)
        VALUES
          ('小程序订单同步', '订单同步', 'orders.sync_miniprogram', NULL, '*/5 * * * *', 'immediate', 1, 'running',
           '每 5 分钟拉取微信小程序订单增量，游标由同步日志维护')
        """
    )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "scheduled_job_logs" in tables:
        op.drop_table("scheduled_job_logs")
    if "scheduled_jobs" in tables:
        op.drop_table("scheduled_jobs")
