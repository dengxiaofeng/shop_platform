"""多平台订单同步：增量拉取、幂等落库、游标与同步日志。

- 小程序：`GET /open/orders`，`updatedSince` 游标
- 95分挂售：`POST /api_tob/getOrderList/v1.0`，按已上架 goods_sn 批量查询（≤20）
- eBay：`GET /sell/fulfillment/v1/order`，`lastmodifieddate` 增量（游标存于 `order_sync_logs.sync_cursor`）
- 落库：`orders` 按 `(account_id, external_order_id)` 唯一；`order_items` 按行号幂等更新
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.adapters import get_adapter
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    Job,
    Order,
    OrderItem,
    OrderSyncLog,
    Platform,
    PlatformAccount,
    PlatformProduct,
    ProductSku,
)

PAGE_SIZE = 200
MAX_PAGES = 20

# 远端状态 -> (payment_status, fulfillment_status)
REMOTE_STATUS_MAP = {
    "pay": ("unpaid", "unfulfilled"),
    "ship": ("paid", "pending_shipment"),
    "recv": ("paid", "shipped"),
    "done": ("paid", "completed"),
    "cancel": ("cancelled", "cancelled"),
}

REMOTE_REFUND_MAP = {
    "requested": "requested",
    "approved": "refunding",
    "rejected": "rejected",
}

# 状态推进等级：数值越大越“新”。乱序事件（如 order.created 晚于 order.paid 到达）
# 不得把订单状态回退到更早阶段；同级事件允许覆盖（例如取消与退款都发生在已支付后）。
PAYMENT_RANK = {
    "unpaid": 0,
    "paid": 1,
    "cancelled": 2,
    "partially_refunded": 2,
    "refunded": 3,
}
FULFILLMENT_RANK = {
    "unfulfilled": 0,
    "inventory_conflict": 0,
    "pending_shipment": 1,
    "shipped": 2,
    "cancelled": 2,
    "completed": 3,
}
AFTERSALE_RANK = {
    "none": 0,
    "requested": 1,
    "returning": 2,
    "refunding": 3,
    "rejected": 4,
    "completed": 5,
}


def advance_status(current: str | None, incoming: str, ranks: dict[str, int]) -> str:
    """按等级推进状态；未知取值保持原状态，避免脏数据覆盖。"""
    current = str(current or "").strip()
    incoming = str(incoming or "").strip()
    if incoming not in ranks:
        return current or incoming
    if current in ranks and ranks[incoming] < ranks[current]:
        return current
    return incoming


def is_new_sale_cycle(
    order: Order,
    *,
    incoming_payment: str,
    incoming_fulfillment: str,
    incoming_paid_at: datetime | None,
) -> bool:
    """95分同一卖家订单号在取消/退回后再次售出时复用，判断是否进入新的成交周期。

    仅当原订单已取消且远端出现新的支付时间时重新激活；取消回调清空买家信息
    （无 paidAt）或仍为旧支付时间时不会误触发。
    """
    cancelled = str(order.payment_status or "") == "cancelled" or str(order.fulfillment_status or "") == "cancelled"
    if not cancelled:
        return False
    if incoming_payment != "paid" or incoming_fulfillment not in {"pending_shipment", "shipped", "completed"}:
        return False
    if incoming_paid_at is None:
        return False
    return order.paid_at is None or order.paid_at != incoming_paid_at


def get_wechat_mp_account(account_id: int | None = None) -> PlatformAccount | None:
    return get_platform_account("wechat_mp", account_id)


def get_fen95_account(account_id: int | None = None) -> PlatformAccount | None:
    return get_platform_account("fen95", account_id)


def get_ebay_account(account_id: int | None = None) -> PlatformAccount | None:
    return get_platform_account("ebay", account_id)


def get_platform_account(platform_code: str, account_id: int | None = None) -> PlatformAccount | None:
    """取已启用的指定平台店铺。"""
    stmt = (
        select(PlatformAccount)
        .join(Platform, Platform.id == PlatformAccount.platform_id)
        .where(Platform.code == platform_code, PlatformAccount.status == "enabled")
    )
    if account_id:
        stmt = stmt.where(PlatformAccount.id == account_id)
    return db.session.scalar(stmt.order_by(PlatformAccount.id))


def create_order_sync_job(
    account: PlatformAccount,
    *,
    created_by: int | None = None,
    since: str | None = None,
    trigger: str = "manual",
) -> Job:
    """创建一条订单同步任务记录（queued），由调用方决定异步或同步执行。"""
    platform_code = db.session.scalar(select(Platform.code).where(Platform.id == account.platform_id)) or "unknown"
    job = Job(
        job_type="order_sync",
        status="queued",
        idempotency_key=f"order-sync:{account.id}:{uuid4().hex}",
        created_by=created_by,
        payload={
            "account_id": account.id,
            "platform": platform_code,
            "since": since or "",
            "trigger": trigger,
        },
    )
    db.session.add(job)
    db.session.commit()
    return job


def _money(cents) -> Decimal:
    try:
        value = Decimal(int(cents)) / Decimal(100)
    except (TypeError, ValueError):
        return Decimal("0")
    return value.quantize(Decimal("0.0001"))


def order_shipping_address(remote: dict) -> str:
    """提取订单收货地址：优先 shipping_address（95分 / eBay），回退小程序订单的 address 字段。"""
    for key in ("shipping_address", "address"):
        value = str(remote.get(key) or "").strip()
        if value:
            return value
    return ""


def _parse_dt(value) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=None)


def _mask_name(value) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return f"{text[:1]}**"


def _mask_phone(value) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) < 8:
        return f"{text[:1]}***"
    return f"{text[:3]}****{text[-4:]}"


def _last_cursor(account_id: int) -> str | None:
    return db.session.scalar(
        select(OrderSyncLog.sync_cursor)
        .where(
            OrderSyncLog.account_id == account_id,
            OrderSyncLog.sync_cursor.is_not(None),
            OrderSyncLog.status.in_(("succeeded", "partially_succeeded")),
        )
        .order_by(OrderSyncLog.id.desc())
    )


def _sku_id_by_code(
    code: str | None,
    cache: dict[str, int | None],
    account_id: int | None = None,
) -> int | None:
    if not code:
        return None
    if code in cache:
        return cache[code]
    sku_id = db.session.scalar(select(ProductSku.id).where(ProductSku.sku_code == code))
    if sku_id is None and account_id is not None:
        # 95分挂售的 goods_sn 可能与 SKU 编码不同（如自定义 goods_sn），按刊登记录反查 SKU
        sku_id = db.session.scalar(
            select(PlatformProduct.sku_id)
            .where(
                PlatformProduct.account_id == account_id,
                PlatformProduct.external_listing_id == code,
            )
            .order_by(PlatformProduct.id.desc())
        )
    cache[code] = sku_id
    return sku_id


def _upsert_order(
    account: PlatformAccount,
    remote: dict,
    sku_cache: dict[str, int | None],
    *,
    monotonic: bool = False,
) -> str:
    """写入或更新单条订单及明细，返回 created / updated。

    ``monotonic=True`` 时按状态等级推进，乱序回调不会把订单回退到更早阶段。
    """
    external_id = str(remote.get("id") or "").strip()
    order_no = str(remote.get("no") or "").strip()
    if not external_id or not order_no:
        raise ValueError("远端订单缺少 id 或 no")

    order = db.session.scalar(
        select(Order).where(Order.account_id == account.id, Order.external_order_id == external_id)
    )
    created = order is None
    if order is None:
        order = db.session.scalar(select(Order).where(Order.order_no == order_no))
        if order is not None and order.account_id != account.id:
            raise ValueError(f"订单号 {order_no} 已被其他店铺占用")
    if order is None:
        order = Order(account_id=account.id, external_order_id=external_id, order_no=order_no)
        order.created_at = _parse_dt(remote.get("createdAt")) or utcnow()
        db.session.add(order)
    else:
        order.external_order_id = external_id
        order.order_no = order_no

    # 记录推进前的状态，跨阶段时给站内通知去重（每次同步都会走进这里）。
    prior_payment = str(order.payment_status or "unpaid")
    prior_fulfillment = str(order.fulfillment_status or "unfulfilled")
    prior_aftersale = str(order.aftersale_status or "none")

    if remote.get("payment_status") and remote.get("fulfillment_status"):
        payment = str(remote.get("payment_status"))
        fulfillment = str(remote.get("fulfillment_status"))
    else:
        remote_status = str(remote.get("status") or "pay")
        payment, fulfillment = REMOTE_STATUS_MAP.get(remote_status, ("unpaid", "unfulfilled"))
    aftersale = REMOTE_REFUND_MAP.get(str(remote.get("refundStatus") or ""), "none")
    paid_at = _parse_dt(remote.get("paidAt"))
    if monotonic:
        if is_new_sale_cycle(
            order,
            incoming_payment=payment,
            incoming_fulfillment=fulfillment,
            incoming_paid_at=paid_at,
        ):
            # 取消后同一 goods_sn 再次成交：按新支付周期重置状态
            pass
        else:
            payment = advance_status(order.payment_status, payment, PAYMENT_RANK)
            fulfillment = advance_status(order.fulfillment_status, fulfillment, FULFILLMENT_RANK)
            aftersale = advance_status(order.aftersale_status, aftersale, AFTERSALE_RANK)
    order.payment_status = payment
    order.fulfillment_status = fulfillment
    order.aftersale_status = aftersale
    order.amount = _money(remote.get("total"))
    order.currency = str(remote.get("currency") or "CNY").strip().upper() or "CNY"
    # 95分取消/退款后 buyer_info 会清空，保留已同步的买家信息
    buyer_name = _mask_name(remote.get("buyer"))
    if buyer_name:
        order.buyer_name_masked = buyer_name
    buyer_contact = _mask_phone(remote.get("phone"))
    if buyer_contact:
        order.buyer_contact_masked = buyer_contact
    if paid_at is not None:
        order.paid_at = paid_at
    elif payment == "unpaid":
        order.paid_at = None

    db.session.flush()

    existing = {
        item.external_line_id: item
        for item in db.session.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
    }
    for index, line in enumerate(remote.get("items") or []):
        code = str(line.get("skuCode") or "").strip()
        line_id = f"{code or line.get('productId') or 'line'}-{index + 1}"
        item = existing.get(line_id)
        if item is None:
            item = OrderItem(order_id=order.id, external_line_id=line_id, snapshot={})
            db.session.add(item)
        item.quantity = max(1, int(line.get("quantity") or 1))
        item.unit_price = _money(line.get("price"))
        item.currency = order.currency
        item.sku_id = _sku_id_by_code(code or None, sku_cache, account.id)
        ship_addr = order_shipping_address(remote)
        previous_snap = item.snapshot if isinstance(item.snapshot, dict) else {}
        if not ship_addr:
            ship_addr = str(previous_snap.get("shipping_address") or "").strip()
        item.snapshot = {
            "title": str(line.get("title") or "").strip() or code or "商品行",
            "sku_code": code,
            "cover": line.get("cover") or "",
            "product_id": line.get("productId") or "",
            "remote_price": line.get("price"),
            "order_remark": str(remote.get("remark") or ""),
            "shipping_address": ship_addr,
        }

    db.session.flush()
    from app.services.inventory import reconcile_order_stock

    reconcile_order_stock(order)

    if created:
        from app.services.tracing import record_event

        record_event(
            "order",
            order.id,
            "order.synced",
            entity_no=order.order_no,
            message=f"订单同步入库：{order.order_no}",
            detail={
                "account_id": account.id,
                "external_order_id": external_id,
                "amount": str(order.amount),
                "payment_status": order.payment_status,
            },
        )
    _notify_order_changes(
        account,
        order,
        created=created,
        prior_payment=prior_payment,
        prior_fulfillment=prior_fulfillment,
        prior_aftersale=prior_aftersale,
    )
    return "created" if created else "updated"


def _notify_order_changes(
    account: PlatformAccount,
    order: Order,
    *,
    created: bool,
    prior_payment: str,
    prior_fulfillment: str,
    prior_aftersale: str,
) -> None:
    """订单状态真正跨阶段时写站内消息，重复同步不会重复提醒。"""
    from app.services.notifications import notify

    payload = {
        "link": "/orders",
        "order_no": order.order_no,
        "shop": account.shop_name,
        "amount": str(order.amount or "0"),
        "currency": order.currency or "CNY",
    }
    if created:
        notify("order.created", f"新订单 {order.order_no}（{account.shop_name}）", payload=payload)
        return
    if prior_payment != "paid" and order.payment_status == "paid":
        notify("order.paid", f"订单已付款 {order.order_no}", payload=payload)
    if prior_fulfillment not in {"shipped", "completed"} and order.fulfillment_status == "shipped":
        notify("order.shipped", f"订单已发货 {order.order_no}", payload=payload)
    if prior_aftersale == "none" and str(order.aftersale_status or "none") != "none":
        notify(
            "order.aftersale",
            f"售后申请 {order.order_no}",
            level="warning",
            payload={**payload, "aftersale_status": order.aftersale_status},
        )


def sync_fen95_orders_for_goods_sn(account: PlatformAccount, goods_sn: str) -> dict:
    """按单个 goods_sn 拉取并落库订单（用于 95 分事件回调）。"""
    goods_sn = str(goods_sn or "").strip()
    if not goods_sn:
        return {"fetched": 0, "created": 0, "updated": 0, "failed": 0}

    adapter = get_adapter("fen95")
    stats = {"fetched": 0, "created": 0, "updated": 0, "failed": 0}
    sku_cache: dict[str, int | None] = {}
    result = adapter.get_orders(account, goods_sn_list=[goods_sn])
    if not result.get("success"):
        raise RuntimeError(str(result.get("message") or "订单拉取失败"))
    rows = (result.get("data") or {}).get("list") or []
    for remote in rows:
        try:
            with db.session.begin_nested():
                outcome = _upsert_order(account, remote, sku_cache, monotonic=True)
            stats[outcome] += 1
        except Exception:  # noqa: BLE001
            stats["failed"] += 1
    db.session.commit()
    from app.services.inventory import push_pending_stock

    push_pending_stock()
    stats["fetched"] = len(rows)
    return stats


def sync_account_orders(
    account: PlatformAccount,
    *,
    since: str | None = None,
    page_size: int = PAGE_SIZE,
    max_pages: int = MAX_PAGES,
    job: Job | None = None,
) -> dict:
    """同步指定店铺的订单，返回统计；异常时写失败日志并抛出。"""
    started = utcnow()
    cursor = (since or "").strip() or _last_cursor(account.id)
    log = OrderSyncLog(
        account_id=account.id,
        job_id=job.id if job else None,
        sync_cursor=cursor,
        status="running",
        started_at=started,
    )
    db.session.add(log)
    db.session.commit()
    log_id = log.id

    if job is not None:
        job.status = "running"
        job.started_at = started
        job.error = None
        db.session.commit()

    platform_code = db.session.scalar(select(Platform.code).where(Platform.id == account.platform_id)) or ""
    adapter = get_adapter(platform_code)
    stats = {"fetched": 0, "created": 0, "updated": 0, "failed": 0, "pages": 0}
    server_time = cursor
    sku_cache: dict[str, int | None] = {}
    try:
        if platform_code == "fen95":
            goods_sn_list = [
                str(row[0])
                for row in db.session.execute(
                    select(PlatformProduct.external_listing_id).where(
                        PlatformProduct.account_id == account.id,
                        PlatformProduct.external_listing_id.is_not(None),
                    )
                )
                if row[0]
            ]
            stats["pages"] = 1
            if goods_sn_list:
                result = adapter.get_orders(account, goods_sn_list=goods_sn_list)
                if not result.get("success"):
                    raise RuntimeError(str(result.get("message") or "订单拉取失败"))
                data = result.get("data") or {}
                rows = data.get("list") or []
                server_time = str(data.get("serverTime") or server_time or "")
                for remote in rows:
                    try:
                        with db.session.begin_nested():
                            outcome = _upsert_order(account, remote, sku_cache, monotonic=True)
                        stats[outcome] += 1
                    except Exception:  # noqa: BLE001
                        stats["failed"] += 1
                db.session.commit()
                from app.services.inventory import push_pending_stock

                push_pending_stock()
                stats["fetched"] += len(rows)
        else:
            page = 1
            while page <= max(1, max_pages):
                params = {"page": page, "pageSize": page_size}
                if cursor:
                    params["updatedSince"] = cursor
                result = adapter.get_orders(account, **params)
                if not result.get("success"):
                    raise RuntimeError(str(result.get("message") or "订单拉取失败"))
                data = result.get("data") or {}
                rows = data.get("list") or []
                server_time = str(data.get("serverTime") or server_time or "")
                for remote in rows:
                    try:
                        with db.session.begin_nested():
                            outcome = _upsert_order(account, remote, sku_cache)
                        stats[outcome] += 1
                    except Exception:  # noqa: BLE001 - 单条失败不影响整批
                        stats["failed"] += 1
                db.session.commit()
                from app.services.inventory import push_pending_stock

                push_pending_stock()
                stats["fetched"] += len(rows)
                stats["pages"] += 1
                if not data.get("hasMore"):
                    break
                page += 1

        final_status = "succeeded" if stats["failed"] == 0 else "partially_succeeded"
        log = db.session.get(OrderSyncLog, log_id)
        log.status = final_status
        log.sync_cursor = server_time
        log.finished_at = utcnow()
        account.last_synced_at = utcnow()
        account.health_status = "healthy"
        if job is not None:
            job = db.session.get(Job, job.id)
            job.status = final_status
            job.progress = stats
            job.finished_at = utcnow()
        from app.services.tracing import record_event

        record_event(
            "order_sync",
            log.id,
            "order.sync",
            entity_no=account.shop_name,
            status=final_status,
            message=f"同步 {stats['fetched']} 条，新增 {stats['created']}，更新 {stats['updated']}",
            detail={**stats, "cursor": server_time, "account_id": account.id},
        )
        db.session.commit()
        return {**stats, "cursor": server_time, "status": final_status}
    except Exception as exc:  # noqa: BLE001 - 统一回写失败状态
        db.session.rollback()
        message = str(exc)[:1000]
        log = db.session.get(OrderSyncLog, log_id)
        if log is not None:
            log.status = "failed"
            log.error = message
            log.finished_at = utcnow()
        account.health_status = "down"
        if job is not None:
            job = db.session.get(Job, job.id)
            job.status = "failed"
            job.error = message
            job.finished_at = utcnow()
        from app.services.tracing import record_event

        record_event(
            "order_sync",
            log_id,
            "order.sync",
            entity_no=account.shop_name,
            status="failed",
            message=f"订单同步失败：{message}",
            detail={"account_id": account.id, "error": message},
        )
        db.session.commit()
        raise
