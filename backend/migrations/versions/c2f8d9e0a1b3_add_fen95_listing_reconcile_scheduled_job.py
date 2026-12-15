"""Add scheduled job to reconcile fen95 listing statuses.

Revision ID: c2f8d9e0a1b3
Revises: b1e7c8d9f0a2
Create Date: 2026-12-15 12:35:00.000000
"""

from alembic import op


revision = "c2f8d9e0a1b3"
down_revision = "b1e7c8d9f0a2"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        INSERT IGNORE INTO scheduled_jobs
          (name, job_group, task_key, parameters, cron_expression, misfire_policy, concurrent, status, remark)
        VALUES
          ('95分挂售状态核对', '挂售', 'publishing.reconcile_fen95', NULL, '*/2 * * * *', 'skip', 1, 'running',
           '每 2 分钟调用 95 分 goodsInfo 核对挂售中记录，兜底回调未到达导致的状态滞留')
        """
    )


def downgrade():
    op.execute(
        "DELETE FROM scheduled_jobs WHERE task_key = 'publishing.reconcile_fen95' AND name = '95分挂售状态核对'"
    )
