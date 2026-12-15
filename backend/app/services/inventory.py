"""库存账本。

可售数量以 SKU × 仓库为准：available = on_hand - reserved。
建档、采购、订单和盘点都从这里改库存，并用 event_key 保证同一次变动只记一笔。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from flask import has_request_context
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    Inventory,
    InventoryLock,
    InventoryLog,
    Order,
    OrderItem,
    Platform,
    PlatformAccount,
    PlatformProduct,
    PlatformProductLog,
    Product,
    ProductSku,
    Warehouse,
)

MAX_QTY = 1_000_000
MOVEMENTS = {"inbound", "outbound", "adjust", "stocktake", "reserve", "release"}
_PUSH_KEY = "inventory_push_skus"
# 仍可能在渠道售卖的刊登。下架后的 inactive 不推。
_CHANNEL_DESIRED = ("active",)
_CHANNEL_REMOTE = ("active", "pending", "ordered")


class InventoryError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class MovementResult:
    inventory: Inventory
    replayed: bool
    before_on_hand: int
    after_on_hand: int
    before_reserved: int
    after_reserved: int

    @property
    def available(self) -> int:
        return self.after_on_hand - self.after_reserved


def next_counters(
    *,
    on_hand: int,
    reserved: int,
    movement: str,
    qty: int | None = None,
    counted: int | None = None,
) -> tuple[int, int, int]:
    """计算变动后的在库、锁定，以及流水里的带符号数量。"""
    if movement not in MOVEMENTS:
        raise InventoryError("库存变动类型无效")
    on_hand = int(on_hand)
    reserved = int(reserved)
    if movement == "stocktake":
        if counted is None or isinstance(counted, bool) or int(counted) < 0 or int(counted) > MAX_QTY:
            raise InventoryError("实盘数量无效")
        counted = int(counted)
        if counted < reserved:
            raise InventoryError("实盘数不能小于已锁定数量")
        return counted, reserved, counted - on_hand

    if qty is None or isinstance(qty, bool):
        raise InventoryError("库存数量无效")
    qty = int(qty)
    if qty > MAX_QTY or qty < -MAX_QTY:
        raise InventoryError("库存数量无效")

    if movement == "inbound":
        if qty <= 0:
            raise InventoryError("入库数量必须大于 0")
        return on_hand + qty, reserved, qty
    if movement == "reserve":
        if qty <= 0:
            raise InventoryError("锁定数量必须大于 0")
        if on_hand - reserved < qty:
            raise InventoryError("可售库存不足")
        return on_hand, reserved + qty, qty
    if movement == "release":
        if qty <= 0:
            raise InventoryError("释放数量必须大于 0")
        if reserved < qty:
            raise InventoryError("锁定数量不足")
        return on_hand, reserved - qty, -qty
    if movement == "outbound":
        if qty <= 0:
            raise InventoryError("出库数量必须大于 0")
        if reserved < qty or on_hand < qty:
            raise InventoryError("出库数量超过已锁定库存")
        return on_hand - qty, reserved - qty, -qty
    if movement == "adjust":
        if qty == 0:
            raise InventoryError("调整数量不能为 0")
        updated = on_hand + qty
        if updated < 0 or updated < reserved:
            raise InventoryError("调整后库存不能小于已锁定数量")
        return updated, reserved, qty
    raise InventoryError("库存变动类型无效")


def main_warehouse() -> Warehouse | None:
    return db.session.scalar(
        select(Warehouse).where(Warehouse.code == "MAIN", Warehouse.status == "enabled")
    )


def resolve_warehouse(warehouse_id: int | None) -> Warehouse:
    if warehouse_id is None:
        warehouse = main_warehouse()
    else:
        warehouse = db.session.get(Warehouse, int(warehouse_id))
        if warehouse is not None and warehouse.status != "enabled":
            warehouse = None
    if warehouse is None:
        raise InventoryError("仓库不存在或已停用")
    return warehouse


def stock_totals(sku_ids: list[int]) -> dict[int, dict[str, int]]:
    if not sku_ids:
        return {}
    rows = db.session.execute(
        select(
            Inventory.sku_id,
            func.coalesce(func.sum(Inventory.on_hand), 0),
            func.coalesce(func.sum(Inventory.reserved), 0),
        )
        .where(Inventory.sku_id.in_(sku_ids))
        .group_by(Inventory.sku_id)
    ).all()
    totals: dict[int, dict[str, int]] = {}
    for sku_id, on_hand, reserved in rows:
        on_hand_i = int(on_hand or 0)
        reserved_i = int(reserved or 0)
        totals[int(sku_id)] = {
            "on_hand": on_hand_i,
            "reserved": reserved_i,
            "available": on_hand_i - reserved_i,
        }
    return totals


def available_for_sku(sku_id: int) -> int:
    totals = stock_totals([sku_id])
    return totals.get(int(sku_id), {}).get("available", 0)


def available_for_product(product_id: int) -> int:
    sku_ids = list(
        db.session.scalars(select(ProductSku.id).where(ProductSku.product_id == product_id)).all()
    )
    return sum(row["available"] for row in stock_totals(sku_ids).values())


def empty_stock() -> dict[str, int]:
    return {"on_hand": 0, "reserved": 0, "available": 0}


def _movement_result(inventory: Inventory, *, replayed: bool, before_on_hand: int, before_reserved: int) -> MovementResult:
    return MovementResult(
        inventory=inventory,
        replayed=replayed,
        before_on_hand=before_on_hand,
        after_on_hand=int(inventory.on_hand),
        before_reserved=before_reserved,
        after_reserved=int(inventory.reserved),
    )


def _get_or_create_inventory(sku_id: int, warehouse_id: int) -> Inventory:
    stmt = select(Inventory).where(Inventory.sku_id == sku_id, Inventory.warehouse_id == warehouse_id)
    row = db.session.scalar(stmt.with_for_update())
    if row is not None:
        return row
    row = Inventory(sku_id=sku_id, warehouse_id=warehouse_id, on_hand=0, reserved=0, version=0)
    try:
        with db.session.begin_nested():
            db.session.add(row)
            db.session.flush()
    except IntegrityError:
        row = db.session.scalar(stmt.with_for_update())
        if row is None:
            raise InventoryError("库存写入冲突，请重试") from None
    return row


def apply_movement(
    *,
    sku_id: int,
    warehouse_id: int | None,
    movement: str,
    event_key: str,
    operator_id: int | None = None,
    remark: str | None = None,
    qty: int | None = None,
    counted: int | None = None,
) -> MovementResult:
    key = str(event_key or "").strip()
    if not key:
        raise InventoryError("缺少库存事件键")
    key = key[:128]
    existing = db.session.scalar(select(InventoryLog).where(InventoryLog.event_key == key))
    if existing is not None:
        inventory = db.session.get(Inventory, existing.inventory_id)
        if inventory is None:
            raise InventoryError("库存记录不存在")
        return _movement_result(
            inventory,
            replayed=True,
            before_on_hand=int(existing.before_on_hand),
            before_reserved=int(existing.before_reserved),
        )

    warehouse = resolve_warehouse(warehouse_id)
    inventory = _get_or_create_inventory(int(sku_id), warehouse.id)
    before_on_hand = int(inventory.on_hand)
    before_reserved = int(inventory.reserved)
    new_on_hand, new_reserved, signed_qty = next_counters(
        on_hand=before_on_hand,
        reserved=before_reserved,
        movement=movement,
        qty=qty,
        counted=counted,
    )
    note = (str(remark).strip()[:500] or None) if remark else None
    try:
        with db.session.begin_nested():
            inventory.on_hand = new_on_hand
            inventory.reserved = new_reserved
            inventory.version = int(inventory.version or 0) + 1
            db.session.add(
                InventoryLog(
                    inventory_id=inventory.id,
                    event_key=key,
                    log_type=movement,
                    qty=signed_qty,
                    before_on_hand=before_on_hand,
                    after_on_hand=new_on_hand,
                    before_reserved=before_reserved,
                    after_reserved=new_reserved,
                    operator_id=operator_id,
                    remark=note,
                )
            )
            db.session.flush()
    except IntegrityError:
        db.session.refresh(inventory)
        existing = db.session.scalar(select(InventoryLog).where(InventoryLog.event_key == key))
        if existing is None:
            raise InventoryError("库存写入冲突，请重试") from None
        replay = db.session.get(Inventory, existing.inventory_id)
        if replay is None:
            raise InventoryError("库存写入冲突，请重试") from None
        return _movement_result(
            replay,
            replayed=True,
            before_on_hand=int(existing.before_on_hand),
            before_reserved=int(existing.before_reserved),
        )
    if movement in {"outbound", "adjust", "stocktake"}:
        if before_on_hand - before_reserved > 0 and new_on_hand - new_reserved <= 0:
            _notify_out_of_stock(int(sku_id))
    return _movement_result(
        inventory,
        replayed=False,
        before_on_hand=before_on_hand,
        before_reserved=before_reserved,
    )


def _notify_inventory_conflict(order: Order, reason: str | None) -> None:
    from app.services.notifications import notify

    account = db.session.get(PlatformAccount, order.account_id)
    notify(
        "inventory.conflict",
        f"库存冲突 {order.order_no}",
        payload={
            "link": "/inventory/alerts",
            "order_no": order.order_no,
            "shop": account.shop_name if account is not None else "",
            "reason": reason or "订单行缺货或未匹配到商品",
        },
    )


def _notify_out_of_stock(sku_id: int) -> None:
    from app.services.notifications import notify

    sku = db.session.get(ProductSku, int(sku_id))
    product = db.session.get(Product, sku.product_id) if sku is not None else None
    title = product.title if product is not None else (sku.sku_code if sku is not None else f"SKU {sku_id}")
    notify(
        "inventory.out_of_stock",
        f"库存售罄：{title}",
        payload={
            "link": "/inventory",
            "sku_id": int(sku_id),
            "sku_code": sku.sku_code if sku is not None else "",
            "product_id": product.id if product is not None else None,
            "product_no": product.product_no if product is not None else "",
            "title": title,
        },
    )


def _last_stock_push(listing_id: int) -> tuple[str, int | None] | None:
    """最近一次渠道库存推送的结果，用于避免同一失败反复提醒。"""
    row = db.session.execute(
        select(PlatformProductLog.result, PlatformProductLog.request_snapshot)
        .where(
            PlatformProductLog.platform_product_id == listing_id,
            PlatformProductLog.action == "update_stock",
        )
        .order_by(PlatformProductLog.id.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    snapshot = row[1] if isinstance(row[1], dict) else {}
    try:
        stock = int(snapshot.get("stock"))
    except (TypeError, ValueError):
        stock = None
    return str(row[0]), stock


def _notify_stock_sync_failed(listing: PlatformProduct, account: PlatformAccount, platform: Platform, stock: int, message: str) -> None:
    from app.services.notifications import notify

    sku = db.session.get(ProductSku, listing.sku_id)
    product = db.session.get(Product, sku.product_id) if sku is not None else None
    title = product.title if product is not None else (sku.sku_code if sku is not None else f"刊登 #{listing.id}")
    notify(
        "inventory.sync_failed",
        f"{platform.name}库存同步失败：{title}",
        payload={
            "link": "/inventory",
            "listing_id": listing.id,
            "platform": platform.name,
            "shop": account.shop_name,
            "sku_code": sku.sku_code if sku is not None else "",
            "product_no": product.product_no if product is not None else "",
            "stock": stock,
            "reason": message[:500],
        },
    )


def ensure_opening_stock(
    sku_id: int,
    quantity: int,
    *,
    event_key: str,
    operator_id: int | None,
    remark: str,
) -> Inventory | None:
    """建档期初。数量为 0 也留下库存行；没有默认仓时不阻断建档。"""
    if isinstance(quantity, bool) or int(quantity) < 0 or int(quantity) > MAX_QTY:
        raise InventoryError("库存数量无效")
    quantity = int(quantity)
    warehouse = main_warehouse()
    if warehouse is None:
        return None
    if quantity == 0:
        return _get_or_create_inventory(sku_id, warehouse.id)
    result = apply_movement(
        sku_id=sku_id,
        warehouse_id=warehouse.id,
        movement="inbound",
        qty=quantity,
        event_key=event_key,
        operator_id=operator_id,
        remark=remark,
    )
    return result.inventory


def _cycle_key(prefix: str, item_id: int, inventory: Inventory) -> str:
    # 版本号让「锁定 → 释放 → 再锁定」各自有独立事件键，同一次提交仍可重放。
    return f"{prefix}:order_item:{item_id}:v{int(inventory.version or 0)}"[:128]


def _lock_for_item(order_item_id: int) -> InventoryLock | None:
    return db.session.scalar(
        select(InventoryLock)
        .where(InventoryLock.order_item_id == order_item_id)
        .order_by(InventoryLock.id.desc())
    )


def _warehouse_id_for_lock(lock: InventoryLock | None) -> int | None:
    if lock is None:
        return None
    inventory = db.session.get(Inventory, lock.inventory_id)
    return inventory.warehouse_id if inventory is not None else None


def note_stock_push(sku_id: int) -> None:
    pending = db.session.info.setdefault(_PUSH_KEY, set())
    pending.add(int(sku_id))


_CALLBACK_RESERVE_PREFIX = "fen95:order_create:"


def _unclaimed_callback_reserve_logs(sku_id: int) -> list[tuple[InventoryLog, Inventory]]:
    """该 SKU 上尚未被订单锁认领 / 尚未取消释放的 95分下单回调匿名锁。"""
    rows = db.session.execute(
        select(InventoryLog, Inventory)
        .join(Inventory, Inventory.id == InventoryLog.inventory_id)
        .where(
            Inventory.sku_id == int(sku_id),
            InventoryLog.log_type == "reserve",
            InventoryLog.event_key.like(f"{_CALLBACK_RESERVE_PREFIX}%"),
        )
        .order_by(InventoryLog.id)
    ).all()
    pending: list[tuple[InventoryLog, Inventory]] = []
    for log, inventory in rows:
        settled = db.session.scalar(
            select(InventoryLog.id).where(
                InventoryLog.event_key.in_((f"reclaim:{log.event_key}"[:128], f"cancel:{log.event_key}"[:128]))
            )
        )
        if settled is None:
            pending.append((log, inventory))
    return pending


def _reclaim_callback_reserve(sku_id: int) -> None:
    """订单行锁库存前，释放一笔 95分下单回调落的匿名锁（订单当时未同步到），
    避免同一件商品同时被回调锁和订单锁占用。每笔订单行锁只回收一笔。"""
    pending = _unclaimed_callback_reserve_logs(sku_id)
    if not pending:
        return
    log, inventory = pending[0]
    apply_movement(
        sku_id=int(sku_id),
        warehouse_id=inventory.warehouse_id,
        movement="release",
        qty=int(log.qty),
        event_key=(f"reclaim:{log.event_key}")[:128],
        remark="95分下单回调锁转为订单锁",
    )


def release_all_callback_reserves(sku_id: int) -> int:
    """95分未支付订单全部取消（4.3 回调）：释放该 SKU 所有未认领的下单回调匿名锁。"""
    pending = _unclaimed_callback_reserve_logs(sku_id)
    released = 0
    for log, inventory in pending:
        result = apply_movement(
            sku_id=int(sku_id),
            warehouse_id=inventory.warehouse_id,
            movement="release",
            qty=int(log.qty),
            event_key=(f"cancel:{log.event_key}")[:128],
            remark="95分买家取消订单释放回调锁",
        )
        released += 1
        if not result.replayed:
            note_stock_push(int(sku_id))
    return released


def reserve_order_item(item: OrderItem, *, operator_id: int | None = None) -> None:
    if item.id is None:
        db.session.flush()
    if item.sku_id is None:
        raise InventoryError("订单行未匹配到商品")
    lock = _lock_for_item(item.id)
    if lock is not None and lock.status == "locked":
        return
    if lock is not None and lock.status == "consumed":
        raise InventoryError("订单行库存已出库")
    qty = int(item.quantity or 0)
    if qty <= 0:
        raise InventoryError("订单数量无效")
    warehouse = resolve_warehouse(_warehouse_id_for_lock(lock))
    inventory = _get_or_create_inventory(int(item.sku_id), warehouse.id)
    _reclaim_callback_reserve(int(item.sku_id))
    result = apply_movement(
        sku_id=int(item.sku_id),
        warehouse_id=warehouse.id,
        movement="reserve",
        qty=qty,
        event_key=_cycle_key("reserve", item.id, inventory),
        operator_id=operator_id,
        remark=f"订单锁定 #{item.order_id}",
    )
    if lock is None:
        db.session.add(
            InventoryLock(
                order_item_id=item.id,
                inventory_id=result.inventory.id,
                qty=qty,
                status="locked",
            )
        )
        db.session.flush()
    elif lock.status == "released":
        lock.status = "locked"
        lock.qty = qty
        lock.inventory_id = result.inventory.id
        lock.released_at = None
    if not result.replayed:
        note_stock_push(int(item.sku_id))


def release_order_item(item: OrderItem, *, operator_id: int | None = None) -> None:
    lock = _lock_for_item(item.id) if item.id is not None else None
    if lock is None or lock.status != "locked":
        return
    inventory = db.session.scalar(select(Inventory).where(Inventory.id == lock.inventory_id).with_for_update())
    if inventory is None:
        raise InventoryError("库存记录不存在")
    result = apply_movement(
        sku_id=inventory.sku_id,
        warehouse_id=inventory.warehouse_id,
        movement="release",
        qty=int(lock.qty),
        event_key=_cycle_key("release", item.id, inventory),
        operator_id=operator_id,
        remark=f"订单取消释放 #{item.order_id}",
    )
    lock.status = "released"
    lock.released_at = utcnow()
    if not result.replayed:
        note_stock_push(inventory.sku_id)


def consume_order_item(item: OrderItem, *, operator_id: int | None = None) -> None:
    if item.id is None:
        db.session.flush()
    lock = _lock_for_item(item.id)
    if lock is not None and lock.status == "consumed":
        return
    if lock is None or lock.status != "locked":
        raise InventoryError("订单尚未锁定库存")
    inventory = db.session.scalar(select(Inventory).where(Inventory.id == lock.inventory_id).with_for_update())
    if inventory is None:
        raise InventoryError("库存记录不存在")
    result = apply_movement(
        sku_id=inventory.sku_id,
        warehouse_id=inventory.warehouse_id,
        movement="outbound",
        qty=int(lock.qty),
        event_key=_cycle_key("outbound", item.id, inventory),
        operator_id=operator_id,
        remark=f"订单发货出库 #{item.order_id}",
    )
    lock.status = "consumed"
    lock.released_at = utcnow()
    if not result.replayed:
        _mark_sold_if_depleted(inventory.sku_id)
        note_stock_push(inventory.sku_id)


def _mark_sold_if_depleted(sku_id: int) -> None:
    sku = db.session.get(ProductSku, sku_id)
    if sku is None:
        return
    product = db.session.get(Product, sku.product_id)
    if product is None or product.lifecycle_status == "sold":
        return
    total = db.session.scalar(
        select(func.coalesce(func.sum(Inventory.on_hand), 0))
        .join(ProductSku, ProductSku.id == Inventory.sku_id)
        .where(ProductSku.product_id == product.id)
    )
    if int(total or 0) == 0:
        product.lifecycle_status = "sold"


def _order_items(order: Order) -> list[OrderItem]:
    return list(
        db.session.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)).all()
    )


def reconcile_order_stock(order: Order, *, operator_id: int | None = None) -> str | None:
    """按订单当前状态对齐锁定。已发货的历史订单如果没有锁，不追溯扣库存。"""
    items = _order_items(order)
    payment = order.payment_status
    fulfillment = order.fulfillment_status
    reason: str | None = None
    conflict = False
    for item in items:
        if payment == "cancelled" or fulfillment == "cancelled":
            release_order_item(item, operator_id=operator_id)
            continue
        if fulfillment in {"shipped", "completed"}:
            lock = _lock_for_item(item.id) if item.id is not None else None
            if lock is not None and lock.status == "locked":
                consume_order_item(item, operator_id=operator_id)
            continue
        if payment != "paid" or fulfillment not in {"unfulfilled", "pending_shipment", "inventory_conflict"}:
            continue
        if item.sku_id is None:
            conflict = True
            reason = "订单行未匹配到商品"
            continue
        try:
            reserve_order_item(item, operator_id=operator_id)
        except InventoryError as exc:
            conflict = True
            reason = exc.message
    if payment == "paid" and fulfillment in {"unfulfilled", "pending_shipment", "inventory_conflict"}:
        if conflict:
            order.fulfillment_status = "inventory_conflict"
            if fulfillment != "inventory_conflict":
                _notify_inventory_conflict(order, reason)
        elif fulfillment in {"unfulfilled", "inventory_conflict"}:
            order.fulfillment_status = "pending_shipment"
    return reason


def ship_order_stock(order: Order, *, operator_id: int | None = None) -> None:
    items = _order_items(order)
    if not items:
        raise InventoryError("订单没有商品行")
    for item in items:
        if item.sku_id is None:
            raise InventoryError("订单行未匹配到商品")
        lock = _lock_for_item(item.id) if item.id is not None else None
        if lock is not None and lock.status == "consumed":
            continue
        if lock is None or lock.status != "locked":
            reserve_order_item(item, operator_id=operator_id)
        consume_order_item(item, operator_id=operator_id)


def push_pending_stock() -> list[dict[str, Any]]:
    pending = db.session.info.pop(_PUSH_KEY, None) or set()
    results: list[dict[str, Any]] = []
    for sku_id in list(pending):
        try:
            results.extend(push_sku_stock(int(sku_id), commit=False))
        except Exception as exc:  # noqa: BLE001 - 渠道失败不回滚已经记下的库存
            results.append({"sku_id": int(sku_id), "success": False, "message": str(exc)[:200]})
    if results:
        try:
            db.session.commit()
        except Exception:  # noqa: BLE001
            db.session.rollback()
    return results


def push_sku_stock(sku_id: int, *, commit: bool = True) -> list[dict[str, Any]]:
    """把本地可售推到仍在售的刊登。失败只记在刊登日志上。"""
    from app.adapters import get_adapter

    available = max(0, available_for_sku(sku_id))
    listings = db.session.scalars(
        select(PlatformProduct).where(
            PlatformProduct.sku_id == sku_id,
            or_(
                PlatformProduct.desired_status.in_(_CHANNEL_DESIRED),
                PlatformProduct.remote_status.in_(_CHANNEL_REMOTE),
            ),
        )
    ).all()
    results: list[dict[str, Any]] = []
    for listing in listings:
        external = (listing.external_listing_id or listing.external_sku or "").strip()
        if not external:
            results.append({"sku_id": sku_id, "listing_id": listing.id, "success": False, "message": "缺少平台商品编号"})
            continue
        account = db.session.get(PlatformAccount, listing.account_id)
        platform = db.session.get(Platform, account.platform_id) if account is not None else None
        if account is None or platform is None or account.status != "enabled":
            results.append({"sku_id": sku_id, "listing_id": listing.id, "success": False, "message": "店铺未启用"})
            continue
        # 95分挂售为单件二手商品，库存接口只接受 0/1
        desired_stock = min(available, 1) if platform.code == "fen95" else available
        if int(listing.remote_stock or -1) == desired_stock:
            results.append(
                {
                    "sku_id": sku_id,
                    "listing_id": listing.id,
                    "platform": platform.code,
                    "success": True,
                    "stock": desired_stock,
                    "skipped": True,
                    "message": "库存未变化，已跳过",
                }
            )
            continue
        if platform.code == "wechat_mp":
            payload = {"externalId": listing.external_sku or external, "stock": desired_stock}
        elif platform.code == "ebay":
            payload_meta = listing.payload if isinstance(listing.payload, dict) else {}
            inventory_sku = (listing.external_sku or str(payload_meta.get("sku") or "")).strip()
            if not inventory_sku:
                inventory_sku = external
            payload = {
                "sku": inventory_sku,
                "offer_id": listing.external_listing_id,
                "stock": desired_stock,
                "externalId": inventory_sku,
            }
        else:
            payload = {"goods_sn": external, "stock": desired_stock, "externalId": listing.external_sku or external}
        try:
            result = get_adapter(platform.code).update_stock(account, payload)
        except Exception as exc:  # noqa: BLE001
            result = {"success": False, "message": str(exc)}
        success = bool(result.get("success"))
        failure_repeat = False
        if not success:
            previous = _last_stock_push(listing.id)
            failure_repeat = previous is not None and previous[0] == "failed" and previous[1] == desired_stock
        if success:
            listing.remote_stock = desired_stock
            listing.last_synced_at = utcnow()
        db.session.add(
            PlatformProductLog(
                platform_product_id=listing.id,
                action="update_stock",
                idempotency_key=f"stock:{listing.id}:{desired_stock}",
                result="succeeded" if success else "failed",
                error=None if success else str(result.get("message") or "库存同步失败")[:1000],
                request_snapshot=payload,
                response_snapshot=result if isinstance(result, dict) else {"message": str(result)},
                started_at=utcnow(),
                finished_at=utcnow(),
            )
        )
        if not success and not failure_repeat:
            _notify_stock_sync_failed(
                listing,
                account,
                platform,
                desired_stock,
                str(result.get("message") or "库存同步失败"),
            )
        results.append(
            {
                "sku_id": sku_id,
                "listing_id": listing.id,
                "platform": platform.code,
                "success": success,
                "stock": desired_stock,
                "message": str(result.get("message") or ("已同步" if success else "库存同步失败")),
            }
        )
    if commit:
        db.session.commit()
    return results


def clear_pending_stock_push() -> None:
    if has_request_context() or _PUSH_KEY in db.session.info:
        db.session.info.pop(_PUSH_KEY, None)


def movement_timestamp(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
