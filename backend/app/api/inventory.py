"""库存查询、调整、盘点与向渠道同步可售数量。"""

from __future__ import annotations

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select

from app.common.auth import permission_required
from app.common.response import fail, ok
from app.extensions import db
from app.models.entities import (
    Inventory,
    InventoryLog,
    Order,
    Platform,
    PlatformAccount,
    PlatformProduct,
    Product,
    ProductSku,
    Warehouse,
)
from app.services.inventory import (
    InventoryError,
    apply_movement,
    available_for_sku,
    empty_stock,
    movement_timestamp,
    push_sku_stock,
    resolve_warehouse,
    stock_totals,
)

PAGE_SIZE = 20
TYPE_LABELS = {
    "inbound": "入库",
    "outbound": "出库",
    "adjust": "调整",
    "stocktake": "盘点",
    "reserve": "锁定",
    "release": "释放",
}


def register_inventory_routes(bp: Blueprint) -> None:
    @bp.get("/inventory")
    @permission_required("menu.inventory")
    def list_inventory():
        page, page_error = _page()
        if page_error is not None:
            return page_error
        query = request.args.get("q", "").strip()[:100]
        stock = request.args.get("stock", "all")
        if stock not in {"all", "available", "zero"}:
            return fail("库存筛选无效", 42201, 422)
        available_expr = Inventory.on_hand - Inventory.reserved
        conditions = []
        if stock == "available":
            conditions.append(available_expr > 0)
        elif stock == "zero":
            conditions.append(available_expr <= 0)
        if query:
            like = f"%{query}%"
            conditions.append(
                or_(
                    Product.title.like(like),
                    Product.product_no.like(like),
                    ProductSku.sku_code.like(like),
                )
            )
        base = (
            select(Inventory, ProductSku, Product, Warehouse)
            .join(ProductSku, ProductSku.id == Inventory.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .join(Warehouse, Warehouse.id == Inventory.warehouse_id)
        )
        total = db.session.scalar(select(func.count()).select_from(base.where(*conditions).subquery())) or 0
        rows = db.session.execute(
            base.where(*conditions)
            .order_by(Inventory.updated_at.desc(), Inventory.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).all()
        from app.services.product_media_storage import primary_images_by_product, product_image_access_url

        images = primary_images_by_product(list({product.id for _, _, product, _ in rows}))
        sums = db.session.execute(
            select(
                func.coalesce(func.sum(Inventory.on_hand), 0),
                func.coalesce(func.sum(Inventory.reserved), 0),
                func.count(Inventory.id),
            ).select_from(Inventory)
        ).one()
        on_hand = int(sums[0] or 0)
        reserved = int(sums[1] or 0)
        zero = db.session.scalar(
            select(func.count(Inventory.id)).where(Inventory.on_hand - Inventory.reserved <= 0)
        ) or 0
        return ok(
            {
                "items": [
                    {
                        **_inventory_row(inventory, sku, product, warehouse),
                        "has_image": product.id in images,
                        "image_url": product_image_access_url(product.id, images.get(product.id)),
                    }
                    for inventory, sku, product, warehouse in rows
                ],
                "total": int(total),
                "page": page,
                "page_size": PAGE_SIZE,
                "summary": {
                    "rows": int(sums[2] or 0),
                    "on_hand": on_hand,
                    "reserved": reserved,
                    "available": on_hand - reserved,
                    "zero": int(zero),
                },
            }
        )

    @bp.get("/inventory/logs")
    @permission_required("menu.inventory")
    def list_inventory_logs():
        page, page_error = _page()
        if page_error is not None:
            return page_error
        query = request.args.get("q", "").strip()[:100]
        conditions = []
        if query:
            like = f"%{query}%"
            conditions.append(
                or_(
                    Product.title.like(like),
                    Product.product_no.like(like),
                    ProductSku.sku_code.like(like),
                    InventoryLog.event_key.like(like),
                    InventoryLog.remark.like(like),
                )
            )
        base = (
            select(InventoryLog, Inventory, ProductSku, Product, Warehouse)
            .join(Inventory, Inventory.id == InventoryLog.inventory_id)
            .join(ProductSku, ProductSku.id == Inventory.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .join(Warehouse, Warehouse.id == Inventory.warehouse_id)
        )
        total = db.session.scalar(select(func.count()).select_from(base.where(*conditions).subquery())) or 0
        rows = db.session.execute(
            base.where(*conditions)
            .order_by(InventoryLog.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).all()
        return ok(
            {
                "items": [
                    {
                        "id": log.id,
                        "type": log.log_type,
                        "type_label": TYPE_LABELS.get(log.log_type, log.log_type),
                        "qty": int(log.qty),
                        "before_on_hand": int(log.before_on_hand),
                        "after_on_hand": int(log.after_on_hand),
                        "before_reserved": int(log.before_reserved),
                        "after_reserved": int(log.after_reserved),
                        "event_key": log.event_key,
                        "remark": log.remark,
                        "sku_id": sku.id,
                        "sku_code": sku.sku_code,
                        "product_id": product.id,
                        "product_no": product.product_no,
                        "title": product.title,
                        "warehouse_name": warehouse.name,
                        "created_at": movement_timestamp(log.created_at),
                    }
                    for log, _inventory, sku, product, warehouse in rows
                ],
                "total": int(total),
                "page": page,
                "page_size": PAGE_SIZE,
            }
        )

    @bp.get("/inventory/alerts")
    @permission_required("menu.inventory")
    def inventory_alerts():
        conflicts = db.session.execute(
            select(Order, Platform.name, PlatformAccount.shop_name)
            .join(PlatformAccount, PlatformAccount.id == Order.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(Order.fulfillment_status == "inventory_conflict")
            .order_by(Order.id.desc())
            .limit(50)
        ).all()
        stock_sq = (
            select(
                Inventory.sku_id.label("sku_id"),
                func.coalesce(func.sum(Inventory.on_hand - Inventory.reserved), 0).label("available"),
            )
            .group_by(Inventory.sku_id)
            .subquery()
        )
        oversell = db.session.execute(
            select(PlatformProduct, Product, ProductSku, Platform.name, func.coalesce(stock_sq.c.available, 0))
            .join(ProductSku, ProductSku.id == PlatformProduct.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .outerjoin(stock_sq, stock_sq.c.sku_id == PlatformProduct.sku_id)
            .where(
                or_(
                    PlatformProduct.desired_status == "active",
                    PlatformProduct.remote_status.in_(("active", "pending", "ordered")),
                ),
                func.coalesce(stock_sq.c.available, 0) <= 0,
            )
            .order_by(PlatformProduct.id.desc())
            .limit(50)
        ).all()
        return ok(
            {
                "conflicts": [
                    {
                        "order_id": order.id,
                        "order_no": order.order_no,
                        "platform": platform_name,
                        "shop": shop_name,
                        "payment_status": order.payment_status,
                        "fulfillment_status": order.fulfillment_status,
                    }
                    for order, platform_name, shop_name in conflicts
                ],
                "oversell": [
                    {
                        "listing_id": listing.id,
                        "sku_id": sku.id,
                        "sku_code": sku.sku_code,
                        "product_id": product.id,
                        "product_no": product.product_no,
                        "title": product.title,
                        "platform": platform_name,
                        "remote_stock": int(listing.remote_stock or 0),
                        "available": int(available or 0),
                        "remote_status": listing.remote_status,
                        "desired_status": listing.desired_status,
                    }
                    for listing, product, sku, platform_name, available in oversell
                ],
            }
        )

    @bp.post("/inventory/adjust")
    @permission_required("inventory.adjust")
    def adjust_inventory():
        payload = request.get_json(silent=True) or {}
        remark = str(payload.get("remark") or "").strip()
        if not remark:
            return fail("请填写调整原因", 42201, 422)
        try:
            delta = _required_int(payload.get("delta"), signed=True)
        except InventoryError as exc:
            return fail(exc.message, 42201, 422)
        return _mutate(payload, movement="adjust", qty=delta, remark=remark, counted=None)

    @bp.post("/inventory/stocktake")
    @permission_required("inventory.stocktake")
    def stocktake_inventory():
        payload = request.get_json(silent=True) or {}
        remark = str(payload.get("remark") or "").strip()
        if not remark:
            return fail("请填写盘点说明", 42201, 422)
        try:
            counted = _required_int(payload.get("counted"), signed=False)
        except InventoryError as exc:
            return fail(exc.message, 42201, 422)
        return _mutate(payload, movement="stocktake", qty=None, remark=remark, counted=counted)

    @bp.post("/inventory/sync")
    @permission_required("menu.inventory")
    def sync_inventory():
        payload = request.get_json(silent=True) or {}
        try:
            sku, _warehouse = _resolve_target(payload, warehouse_required=False)
        except InventoryError as exc:
            return fail(exc.message, 42201, 422)
        try:
            results = push_sku_stock(sku.id)
        except InventoryError as exc:
            return fail(exc.message, 42201, 422)
        except Exception:  # noqa: BLE001
            db.session.rollback()
            return fail("库存同步失败", 50000, 500)
        return ok(
            {
                "sku_id": sku.id,
                "available": available_for_sku(sku.id),
                "results": results,
            }
        )


def _page() -> tuple[int, object | None]:
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        return 1, fail("页码无效", 42201, 422)
    return min(page, 100000), None


def _required_int(value, *, signed: bool) -> int:
    if isinstance(value, bool) or value in (None, ""):
        raise InventoryError("库存数量无效")
    if isinstance(value, float):
        if not value.is_integer():
            raise InventoryError("库存数量无效")
        number = int(value)
    else:
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            raise InventoryError("库存数量无效") from None
    if signed:
        if number == 0:
            raise InventoryError("调整数量不能为 0")
    elif number < 0:
        raise InventoryError("库存数量无效")
    if abs(number) > 1_000_000:
        raise InventoryError("库存数量无效")
    return number


def _resolve_target(payload: dict, *, warehouse_required: bool) -> tuple[ProductSku, Warehouse | None]:
    sku = None
    if payload.get("sku_id") not in (None, ""):
        try:
            sku = db.session.get(ProductSku, int(payload.get("sku_id")))
        except (TypeError, ValueError):
            raise InventoryError("SKU 无效") from None
    elif str(payload.get("sku_code") or "").strip():
        code = str(payload.get("sku_code")).strip()
        sku = db.session.scalar(select(ProductSku).where(ProductSku.sku_code == code))
    if sku is None:
        raise InventoryError("SKU 不存在")
    warehouse_id = payload.get("warehouse_id")
    if warehouse_id in (None, ""):
        if warehouse_required:
            warehouse = resolve_warehouse(None)
            return sku, warehouse
        return sku, None
    try:
        warehouse = resolve_warehouse(int(warehouse_id))
    except (TypeError, ValueError):
        raise InventoryError("仓库无效") from None
    return sku, warehouse


def _mutate(payload: dict, *, movement: str, qty: int | None, remark: str, counted: int | None):
    from uuid import uuid4

    try:
        sku, warehouse = _resolve_target(payload, warehouse_required=True)
    except InventoryError as exc:
        return fail(exc.message, 42201, 422)
    event_key = str(payload.get("event_key") or "").strip()
    if not event_key:
        event_key = f"{movement}:{sku.id}:{warehouse.id}:{uuid4().hex}"
    try:
        result = apply_movement(
            sku_id=sku.id,
            warehouse_id=warehouse.id,
            movement=movement,
            qty=qty,
            counted=counted,
            event_key=event_key,
            operator_id=getattr(g, "current_user_id", None),
            remark=remark,
        )
        db.session.commit()
    except InventoryError as exc:
        db.session.rollback()
        return fail(exc.message, 42201, 422)
    except Exception:
        db.session.rollback()
        return fail("库存写入失败", 50000, 500)
    totals = stock_totals([sku.id]).get(sku.id, empty_stock())
    return ok(
        {
            "sku_id": sku.id,
            "warehouse_id": warehouse.id,
            "replayed": result.replayed,
            "on_hand": result.after_on_hand,
            "reserved": result.after_reserved,
            "available": result.available,
            "totals": totals,
        }
    )


def _inventory_row(inventory: Inventory, sku: ProductSku, product: Product, warehouse: Warehouse) -> dict:
    on_hand = int(inventory.on_hand)
    reserved = int(inventory.reserved)
    return {
        "id": inventory.id,
        "sku_id": sku.id,
        "sku_code": sku.sku_code,
        "product_id": product.id,
        "product_no": product.product_no,
        "title": product.title,
        "lifecycle_status": product.lifecycle_status,
        "warehouse_id": warehouse.id,
        "warehouse_name": warehouse.name,
        "on_hand": on_hand,
        "reserved": reserved,
        "available": on_hand - reserved,
        "updated_at": movement_timestamp(inventory.updated_at),
    }
