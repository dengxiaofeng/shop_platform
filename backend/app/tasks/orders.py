"""订单同步 Celery 任务。"""

from __future__ import annotations

from sqlalchemy import select

from app.celery_app import celery
from app.extensions import db
from app.models.entities import Job, Platform, PlatformAccount
from app.services.order_sync import MAX_PAGES, create_order_sync_job, sync_account_orders
from app.tasks.context import push_app_context


def _enabled_accounts(platform_code: str, account_id) -> list:
    if account_id:
        account = db.session.get(PlatformAccount, int(account_id))
        accounts = [account] if account is not None and account.status == "enabled" else []
    else:
        accounts = list(
            db.session.scalars(
                select(PlatformAccount)
                .join(Platform, Platform.id == PlatformAccount.platform_id)
                .where(Platform.code == platform_code, PlatformAccount.status == "enabled")
                .order_by(PlatformAccount.id)
            )
        )
    return accounts


def _sync_platform_orders(platform_code: str, job_id, account_id, since, max_pages, trigger) -> dict:
    accounts = _enabled_accounts(platform_code, account_id)
    if not accounts:
        return {"accounts": 0, "results": []}

    manual_job = db.session.get(Job, int(job_id)) if job_id else None
    results = []
    for index, account in enumerate(accounts):
        job = manual_job if index == 0 else None
        if job is None:
            job = create_order_sync_job(account, since=since, trigger=trigger)
        try:
            stats = sync_account_orders(
                account, since=since or None, max_pages=max_pages or MAX_PAGES, job=job
            )
        except Exception as exc:  # noqa: BLE001
            if manual_job is not None and index == 0:
                raise
            results.append({"account_id": account.id, "job_id": job.id, "error": str(exc)[:500]})
            continue
        results.append({"account_id": account.id, "job_id": job.id, **stats})
    return {"accounts": len(accounts), "results": results}


@celery.task(name="app.tasks.sync_miniprogram_orders", bind=True)
def sync_miniprogram_orders(self, job_id=None, account_id=None, since=None, max_pages=MAX_PAGES, trigger="schedule"):
    """同步小程序订单；指定 account_id 时只同步该店铺，否则同步全部已启用店铺。

    - API 手动触发：传入已创建的 job_id，任务内复用并更新该任务
    - 定时任务触发：不传参，按店铺逐个创建任务记录
    """
    ctx = push_app_context()
    try:
        return _sync_miniprogram_orders(job_id, account_id, since, max_pages, trigger)
    finally:
        if ctx is not None:
            ctx.pop()


def _sync_miniprogram_orders(job_id, account_id, since, max_pages, trigger) -> dict:
    return _sync_platform_orders("wechat_mp", job_id, account_id, since, max_pages, trigger)


@celery.task(name="app.tasks.sync_fen95_orders", bind=True)
def sync_fen95_orders(self, job_id=None, account_id=None, since=None, max_pages=MAX_PAGES, trigger="schedule"):
    ctx = push_app_context()
    try:
        return _sync_platform_orders("fen95", job_id, account_id, since, max_pages, trigger)
    finally:
        if ctx is not None:
            ctx.pop()


@celery.task(name="app.tasks.sync_ebay_orders", bind=True)
def sync_ebay_orders(self, job_id=None, account_id=None, since=None, max_pages=MAX_PAGES, trigger="schedule"):
    ctx = push_app_context()
    try:
        return _sync_platform_orders("ebay", job_id, account_id, since, max_pages, trigger)
    finally:
        if ctx is not None:
            ctx.pop()
