"""挂售 Celery 任务：异步执行平台刊登。"""

from __future__ import annotations

import logging

from app.celery_app import celery
from app.tasks.context import push_app_context

logger = logging.getLogger(__name__)


@celery.task(name="app.tasks.publish_listings", bind=True)
def publish_listings(self, items, actor_id=None):
    """异步执行一批挂售：逐条调用平台刊登接口，单条失败不影响其它条目。"""
    ctx = push_app_context()
    try:
        return _publish_listings(items, actor_id)
    finally:
        if ctx is not None:
            ctx.pop()


def _publish_listings(items, actor_id=None) -> dict:
    from app.extensions import db
    from app.services.publishing import PublishingError, publish_platform_product

    results = []
    for index, item in enumerate(items or []):
        try:
            listing = publish_platform_product(
                int(item["account_id"]),
                int(item["sku_id"]),
                price=item.get("price") or "0",
                platform_payload=item,
                actor_id=actor_id,
            )
            results.append({"index": index, "ok": True, "listing_id": listing.id})
        except (PublishingError, ValueError, TypeError, KeyError) as exc:
            db.session.rollback()
            _mark_listing_failed(item, str(exc))
            results.append({"index": index, "ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - 单条失败不影响整批
            # 记录完整堆栈到 worker 日志，便于定位底层异常（数据库里只保留摘要）
            logger.exception(
                "挂售任务单条失败 account=%s sku=%s", item.get("account_id"), item.get("sku_id")
            )
            db.session.rollback()
            _mark_listing_failed(item, f"挂售异常：{str(exc)[:300]}")
            results.append({"index": index, "ok": False, "error": f"挂售异常：{str(exc)[:300]}"})
    succeeded = sum(1 for row in results if row.get("ok"))
    return {"results": results, "succeeded": succeeded, "failed": len(results) - succeeded}


def _mark_listing_failed(item, message: str) -> None:
    """挂售在调用平台前就失败时（如库存不足），把占位记录标记为失败，避免一直显示处理中。"""
    from uuid import uuid4

    from sqlalchemy import select

    from app.common.time import utcnow
    from app.extensions import db
    from app.models.entities import PlatformProduct, PlatformProductLog

    try:
        account_id = int(item.get("account_id"))
        sku_id = int(item.get("sku_id"))
    except (AttributeError, TypeError, ValueError):
        return
    listing = db.session.scalar(
        select(PlatformProduct).where(
            PlatformProduct.account_id == account_id,
            PlatformProduct.sku_id == sku_id,
        )
    )
    if listing is None:
        return
    if listing.desired_status == "failed" and listing.remote_status == "failed":
        return
    listing.desired_status = "failed"
    listing.remote_status = "failed"
    now = utcnow()
    db.session.add(
        PlatformProductLog(
            platform_product_id=listing.id,
            action="publish",
            idempotency_key=f"publish-failed:{account_id}:{sku_id}:{uuid4().hex}",
            result="failed",
            error=message[:1000],
            started_at=now,
            finished_at=now,
        )
    )
    db.session.commit()
