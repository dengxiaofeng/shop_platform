"""为所有业务表统一添加 ssj_ 前缀。

Revision ID: b9e4c2a7d6f1
Revises: f4a7c2d9e1b6
Create Date: 2026-12-16 17:35:00.000000
"""

import sqlalchemy as sa
from alembic import op


revision = "b9e4c2a7d6f1"
down_revision = "f4a7c2d9e1b6"
branch_labels = None
depends_on = None

# 56 张业务表的基础名（不含 ssj_ 前缀），alembic_version 保持原名不变
TABLE_NAMES = (
    "ai_recognition_fields",
    "ai_recognition_images",
    "ai_recognition_results",
    "ai_recognition_tasks",
    "api_traces",
    "business_events",
    "collection_images",
    "collection_results",
    "collection_sources",
    "collection_tasks",
    "ebay_categories",
    "ebay_category_aspects",
    "ebay_category_mappings",
    "exchange_rates",
    "fen95_base_data",
    "inventories",
    "inventory_locks",
    "inventory_logs",
    "job_items",
    "jobs",
    "notification_records",
    "operation_logs",
    "order_items",
    "order_refunds",
    "order_shipments",
    "order_sync_logs",
    "orders",
    "outbox_events",
    "permissions",
    "platform_accounts",
    "platform_category_mappings",
    "platform_field_mappings",
    "platform_product_logs",
    "platform_products",
    "platforms",
    "procurement_orders",
    "product_brands",
    "product_categories",
    "product_image_embeddings",
    "product_images",
    "product_reviews",
    "product_skus",
    "products",
    "role_permissions",
    "roles",
    "scheduled_job_logs",
    "scheduled_jobs",
    "suppliers",
    "system_configs",
    "task_execution_logs",
    "user_roles",
    "user_sessions",
    "user_shop_scopes",
    "users",
    "warehouses",
    "webhook_events",
)
PREFIX = "ssj_"


def _rename_pairs(existing: set[str], prefix: str) -> list[tuple[str, str]]:
    pairs = []
    for base in TABLE_NAMES:
        if prefix == "ssj_":
            src, dst = base, f"{PREFIX}{base}"
        else:
            src, dst = f"{PREFIX}{base}", base
        if src in existing and dst not in existing:
            pairs.append((src, dst))
    return pairs


def _rename_tables(pairs: list[tuple[str, str]]) -> None:
    if not pairs:
        return
    # 单条 RENAME TABLE 原子重命名多张表，MySQL 会自动同步外键引用
    clauses = ", ".join(f"`{src}` TO `{dst}`" for src, dst in pairs)
    op.execute(f"RENAME TABLE {clauses}")


def upgrade():
    inspector = sa.inspect(op.get_bind())
    _rename_tables(_rename_pairs(set(inspector.get_table_names()), "ssj_"))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    _rename_tables(_rename_pairs(set(inspector.get_table_names()), ""))
