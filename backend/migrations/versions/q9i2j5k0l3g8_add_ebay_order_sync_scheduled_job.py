"""register eBay order sync scheduled job

Revision ID: q9i2j5k0l3g8
Revises: p8h1i4j9k2f7
Create Date: 2026-12-09 20:30:00.000000
"""

from alembic import op


revision = "q9i2j5k0l3g8"
down_revision = "p8h1i4j9k2f7"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        INSERT IGNORE INTO scheduled_jobs
          (name, job_group, task_key, parameters, cron_expression, misfire_policy, concurrent, status, remark)
        VALUES
          ('eBay 订单同步', '订单同步', 'orders.sync_ebay', NULL, '*/5 * * * *', 'immediate', 1, 'running',
           '每 5 分钟拉取 eBay Fulfillment 订单增量，游标由 order_sync_logs 维护')
        """
    )


def downgrade():
    op.execute(
        "DELETE FROM scheduled_jobs WHERE task_key = 'orders.sync_ebay' AND name = 'eBay 订单同步'"
    )