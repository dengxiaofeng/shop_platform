"""采购管理：采购单登记、编辑、到货入库与取消。"""

from __future__ import annotations

import json
import secrets
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.services.product_image_update import (
    attach_image_by_key as _attach_image_by_key,
    delete_image_files_by_keys as _delete_image_files_by_keys,
    parse_image_id_list as _parse_image_id_list,
    read_upload_image as _read_upload_image,
    read_upload_images as _read_upload_images,
    store_detail_images as _store_detail_images,
    store_primary_image as _store_primary_image,
)
from app.services.product_media_storage import (
    StoredProductImage,
    local_public_image_url,
    parse_upload_object_key,
    public_image_url,
    revert_stored_image,
    store_upload_image,
)
from app.services.publishing import (
    mark_product_listings_stale,
    product_sync_changes,
    product_sync_snapshot,
)

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.common.auth import permission_required
from app.common.response import fail, ok
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    ProcurementOrder,
    Product,
    ProductBrand,
    ProductCategory,
    ProductImage,
    ProductSku,
    Supplier,
    Warehouse,
)
from app.services.recognition import _clip_text, apply_product_profile
from app.services.tracing import record_event

PROCUREMENT_STATUS_LABELS = {
    "draft": "草稿",
    "ordered": "采购中",
    "received": "已入库",
    "cancelled": "已取消",
}

# 95分 类目属性在进程内缓存 10 分钟：属性定义很少变化，避免每次打开采购弹窗都调远程接口
_FEN95_PROPERTY_CACHE: dict[int, tuple[float, list[dict[str, Any]]]] = {}
_FEN95_PROPERTY_TTL = 600
EDITABLE_STATUSES = {"draft", "ordered"}
CREATE_STATUSES = {"draft", "ordered"}
PAGE_SIZE = 20
MAX_QUANTITY = 1_000_000
MAX_UNIT_COST = Decimal("99999999999999")
MAX_BATCH_ITEMS = 50


def _actor_id() -> int | None:
    return getattr(g, "current_user_id", None)


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _money_text(value: Any) -> str:
    try:
        return str(_money(Decimal(str(value))))
    except (InvalidOperation, ValueError, TypeError):
        return "0.0000"


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw in (None, ""):
        return None
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value < 0 or value > MAX_UNIT_COST:
        return None
    return _money(value)


def _parse_quantity(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if value < 1 or value > MAX_QUANTITY:
        return None
    return value


def _valid_currency(raw: Any) -> str | None:
    currency = str(raw or "").strip().upper()
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        return None
    return currency


def _parse_expected_at(raw: Any) -> datetime | None:
    if raw in (None, ""):
        return None
    text = str(raw).strip()
    try:
        if len(text) == 10:
            parsed = datetime.strptime(text, "%Y-%m-%d")
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("预计到货日期格式无效") from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _resolve_product_sku(
    product_id: int | None, sku_id: int | None = None
) -> tuple[Product | None, ProductSku | None, str | None]:
    if product_id is None:
        return None, None, "请选择采购商品"
    product = db.session.get(Product, product_id)
    if product is None or product.archived_at is not None:
        return None, None, "商品不存在或已归档"
    if sku_id is not None:
        sku = db.session.get(ProductSku, sku_id)
        if sku is None or sku.product_id != product.id:
            return None, None, "SKU 不属于该商品"
    else:
        sku = db.session.scalar(
            select(ProductSku)
            .where(ProductSku.product_id == product.id)
            .order_by(ProductSku.id)
        )
    if sku is None:
        return None, None, "商品缺少 SKU，请先补全商品资料"
    return product, sku, None


def _resolve_warehouse(warehouse_id: int | None) -> tuple[Warehouse | None, str | None]:
    if warehouse_id is None:
        warehouse = db.session.scalar(select(Warehouse).where(Warehouse.code == "MAIN"))
        if warehouse is None or warehouse.status != "enabled":
            return None, "默认仓不存在或已停用"
        return warehouse, None
    warehouse = db.session.get(Warehouse, warehouse_id)
    if warehouse is None or warehouse.status != "enabled":
        return None, "仓库不存在或已停用"
    return warehouse, None


def _product_profile(payload: dict) -> dict | None:
    profile = payload.get("profile")
    return profile if isinstance(profile, dict) else None


def _apply_ebay_aspects(product: Product, profile: dict) -> None:
    """把采购表单的动态 eBay 属性写入 attributes.ebay_publish.aspects，上架时直接复用。"""
    raw = profile.get("ebay_aspects")
    if not isinstance(raw, dict):
        return
    cleaned: dict[str, list[str]] = {}
    for name, value in raw.items():
        key = str(name or "").strip()[:128]
        text = str(value or "").strip()[:512]
        if key and text:
            cleaned[key] = [text]
    attrs = dict(product.attributes or {})
    publish = attrs.get("ebay_publish")
    publish = dict(publish) if isinstance(publish, dict) else {}
    if cleaned:
        publish["aspects"] = cleaned
    else:
        publish.pop("aspects", None)
    if publish:
        attrs["ebay_publish"] = publish
    else:
        attrs.pop("ebay_publish", None)
    product.attributes = attrs


def _apply_fen95_properties(product: Product, profile: dict) -> None:
    """把采购表单填写的 95分 类目属性与公共属性写入 attributes.fen95_publish，挂售时默认带出。"""
    raw = profile.get("fen95_properties")
    raw_public = profile.get("fen95_public")
    if not isinstance(raw, dict) and not isinstance(raw_public, dict):
        return
    cleaned: dict[str, str] = {}
    if isinstance(raw, dict):
        for property_id, value in raw.items():
            try:
                key = str(int(property_id))
            except (TypeError, ValueError):
                continue
            text = str(value or "").strip()[:512]
            if key and text:
                cleaned[key] = text
    attrs = dict(product.attributes or {})
    publish = attrs.get("fen95_publish")
    publish = dict(publish) if isinstance(publish, dict) else {}
    if isinstance(raw, dict):
        if cleaned:
            publish["properties"] = cleaned
        else:
            publish.pop("properties", None)
    if isinstance(raw_public, dict):
        from app.services.publishing import FEN95_PUBLIC_KEYS, clean_fen95_public

        # 整体替换公共属性：未填的字段从 fen95_publish 移除
        for key in FEN95_PUBLIC_KEYS:
            publish.pop(key, None)
        publish.update(clean_fen95_public(raw_public))
    if publish:
        attrs["fen95_publish"] = publish
    else:
        attrs.pop("fen95_publish", None)
    product.attributes = attrs


def _apply_wechat_mp_attributes(product: Product, profile: dict) -> None:
    """把采购表单填写的小程序挂售属性写入 attributes（成色/规格参数/配件/保养说明/款式/类目），挂售时直接复用。"""
    raw = profile.get("wechat_mp_attributes")
    if not isinstance(raw, dict):
        return
    attrs = dict(product.attributes or {})
    for key, limit in (
        ("condition", 16),
        ("accessories", 1000),
        ("care_note", 1000),
        ("series_id", 64),
        ("series_name", 128),
        ("category_id", 64),
        ("category_name", 128),
    ):
        if key not in raw:
            continue
        target = f"wechat_mp_{key}" if key.startswith(("series_", "category_")) or key == "condition" else key
        text = str(raw.get(key) or "").strip()[:limit]
        if text:
            attrs[target] = text
        else:
            attrs.pop(target, None)
    if "specs" in raw:
        specs = raw.get("specs")
        entries: list[dict[str, str]] = []
        if isinstance(specs, list):
            for item in specs:
                if not isinstance(item, dict):
                    continue
                label = str(item.get("label") or "").strip()[:64]
                value = str(item.get("value") or "").strip()[:512]
                if label and value and not any(entry["label"] == label for entry in entries):
                    entries.append({"label": label, "value": value})
        if entries:
            attrs["wechat_mp_specs"] = entries[:30]
        else:
            attrs.pop("wechat_mp_specs", None)
    if "authenticated" in raw:
        value = raw.get("authenticated")
        if isinstance(value, bool):
            attrs["authenticated"] = value
        else:
            attrs.pop("authenticated", None)
    product.attributes = attrs


def _parse_image_keys(raw: Any) -> tuple[list[str], str | None]:
    """解析先上传图片的对象键列表（数组或 JSON 字符串），去重且保序。"""
    if raw in (None, ""):
        return [], None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return [], "图片参数格式无效"
    if not isinstance(raw, (list, tuple)):
        return [], "图片参数格式无效"
    keys: list[str] = []
    for item in raw:
        key = str(item or "").strip()
        if not key:
            continue
        if parse_upload_object_key(key) is None:
            return [], "图片引用无效，请重新上传"
        if key not in keys:
            keys.append(key)
    return keys, None


def _sync_procurement_product(
    order: ProcurementOrder,
    payload: dict,
    image: tuple[bytes, str, str] | None,
    detail_images: list[tuple[bytes, str, str]] | None = None,
    *,
    image_key: str | None = None,
    image_keys: list[str] | None = None,
    remove_ids: list[int] | None = None,
) -> tuple[list[StoredProductImage], list[str]]:
    """编辑采购单时，把同一套商品资料写回商品。空字段会清掉，不再保留旧值。

    返回本次新写入的图片（用于失败回滚）和已删除图片的对象键（提交成功后清理文件）。
    image/image_key 替换主图，detail_images/image_keys 追加细节图，remove_ids 删除指定图片。
    """
    product = db.session.get(Product, order.product_id)
    if product is None:
        raise ValueError("采购商品不存在")
    title = str(payload.get("title") or "").strip()
    if title:
        if len(title) > 255:
            raise ValueError("商品名称过长")
        product.title = title
    profile = _product_profile(payload)
    if profile:
        apply_product_profile(product, profile)
        for code, limit in (
            ("series", 128),
            ("article_no", 128),
            ("model_name", 128),
            ("color", 64),
            ("material", 128),
            ("specification", 255),
            ("condition_grade", 32),
            ("defects", 1000),
            ("description", 1000),
        ):
            if code in profile:
                setattr(product, code, _clip_text(profile.get(code), limit))
        if profile.get("brand_id") in (None, "") and not _clip_text(profile.get("brand"), 128):
            product.brand_id = None
        if profile.get("category_id") in (None, "") and not _clip_text(profile.get("category"), 128):
            product.category_id = None
        _apply_ebay_aspects(product, profile)
        _apply_fen95_properties(product, profile)
        _apply_wechat_mp_attributes(product, profile)
    sku = db.session.get(ProductSku, order.sku_id) if order.sku_id else None
    if sku is not None:
        sku.cost_price = order.unit_cost
        sku.currency = order.currency
        if profile and "sale_price" in profile:
            raw_sale = profile.get("sale_price")
            if raw_sale in (None, ""):
                sku.sale_price = Decimal("0")
            else:
                sale_price = _parse_decimal(raw_sale)
                if sale_price is None:
                    raise ValueError("参考售价必须为非负数字")
                sku.sale_price = sale_price
    removed_keys: list[str] = []
    if remove_ids:
        rows = db.session.scalars(
            select(ProductImage).where(
                ProductImage.product_id == product.id, ProductImage.id.in_(remove_ids)
            )
        ).all()
        found = {row.id for row in rows}
        if any(target not in found for target in remove_ids):
            raise ValueError("待删除的图片不存在或已被删除")
        removed_primary = any(row.is_primary for row in rows)
        for row in rows:
            if row.object_key:
                removed_keys.append(row.object_key)
            db.session.delete(row)
        db.session.flush()
        # 删除主图且本次没有上传新主图时，自动把剩余图片中排序最前的一张提升为主图
        if removed_primary and image is None and not image_key:
            candidate = db.session.scalar(
                select(ProductImage)
                .where(ProductImage.product_id == product.id)
                .order_by(ProductImage.sort_order, ProductImage.id)
            )
            if candidate is not None:
                candidate.is_primary = True
                candidate.image_role = "primary"
                candidate.sort_order = 0
                db.session.flush()
    written: list[StoredProductImage] = []
    if image is not None:
        data, mime, suffix = image
        for current in db.session.scalars(
            select(ProductImage).where(ProductImage.product_id == product.id, ProductImage.is_primary.is_(True))
        ).all():
            current.is_primary = False
        db.session.flush()
        written.append(_store_primary_image(product, data, mime, suffix))
    elif image_key:
        for current in db.session.scalars(
            select(ProductImage).where(ProductImage.product_id == product.id, ProductImage.is_primary.is_(True))
        ).all():
            current.is_primary = False
        db.session.flush()
        _attach_image_by_key(product, image_key)
    if detail_images:
        written.extend(_store_detail_images(product, detail_images))
    elif image_keys:
        for key in image_keys:
            _attach_image_by_key(product, key)
    product.updated_by = _actor_id()
    return written, removed_keys


def _create_product_from_image(
    title: str,
    *,
    unit_cost: Decimal,
    currency: str,
    user_id: int | None,
    profile: dict | None = None,
) -> tuple[Product | None, ProductSku | None, str | None]:
    title = title.strip()
    if not title:
        return None, None, "请填写商品名称"
    if len(title) > 255:
        return None, None, "商品名称过长"
    stamp = date.today().strftime("%Y%m%d")
    product_no = None
    for _ in range(12):
        candidate = f"OWN-{stamp}-{secrets.token_hex(3).upper()}"
        exists = db.session.scalar(select(Product.id).where(Product.product_no == candidate))
        if not exists:
            product_no = candidate
            break
    if product_no is None:
        return None, None, "生成商品编号失败，请重试"
    product = Product(
        product_no=product_no,
        title=title,
        review_status="draft",
        lifecycle_status="available",
        source_type="manual",
        attributes={"platform_status": "unknown", "origin": "procurement_image"},
        created_by=user_id,
        updated_by=user_id,
    )
    db.session.add(product)
    db.session.flush()
    sku = ProductSku(
        product_id=product.id,
        sku_code=product_no,
        cost_price=unit_cost,
        sale_price=Decimal("0"),
        currency=currency,
    )
    if profile and profile.get("sale_price") not in (None, ""):
        sale_price = _parse_decimal(profile.get("sale_price"))
        if sale_price is None:
            return None, None, "参考售价必须为非负数字"
        sku.sale_price = sale_price
    db.session.add(sku)
    db.session.flush()
    apply_product_profile(product, profile)
    if profile:
        _apply_ebay_aspects(product, profile)
        _apply_fen95_properties(product, profile)
        _apply_wechat_mp_attributes(product, profile)
    return product, sku, None


def _generate_procurement_no() -> str | None:
    stamp = date.today().strftime("%Y%m%d")
    for _ in range(12):
        candidate = f"CG{stamp}{secrets.token_hex(3).upper()}"
        exists = db.session.scalar(
            select(ProcurementOrder.id).where(ProcurementOrder.procurement_no == candidate)
        )
        if not exists:
            return candidate
    return None


def _serialize_order(
    order: ProcurementOrder,
    product: Product,
    sku: ProductSku | None,
    warehouse: Warehouse | None,
    *,
    has_image: bool = False,
    image_url: str | None = None,
    brand_name: str | None = None,
    category_name: str | None = None,
) -> dict:
    return {
        "id": order.id,
        "procurement_no": order.procurement_no,
        "product_id": order.product_id,
        "product_no": product.product_no,
        "product_title": product.title,
        "has_image": has_image,
        "image_url": image_url,
        "category_name": category_name,
        "brand_name": brand_name,
        "series": product.series,
        "color": product.color,
        "material": product.material,
        "specification": product.specification,
        "condition_grade": product.condition_grade,
        "sale_price": _money_text(sku.sale_price) if sku is not None else None,
        "sku_id": order.sku_id,
        "sku_code": sku.sku_code if sku else None,
        "supplier_id": order.supplier_id,
        "supplier_name": order.supplier_name,
        "supplier_contact": order.supplier_contact,
        "quantity": order.quantity,
        "unit_cost": _money_text(order.unit_cost),
        "total_cost": _money_text(order.total_cost),
        "currency": order.currency,
        "status": order.status,
        "status_label": PROCUREMENT_STATUS_LABELS.get(order.status, order.status),
        "warehouse_name": warehouse.name if warehouse else None,
        "expected_at": order.expected_at.isoformat() if order.expected_at else None,
        "received_at": order.received_at.isoformat() if order.received_at else None,
        "remark": order.remark,
        "created_at": order.created_at.isoformat() if order.created_at else None,
    }


def _load_order_snapshot(order_id: int) -> dict | None:
    row = db.session.execute(
        select(ProcurementOrder, Product, ProductSku, Warehouse, ProductBrand.name, ProductCategory.name)
        .join(Product, Product.id == ProcurementOrder.product_id)
        .outerjoin(ProductSku, ProductSku.id == ProcurementOrder.sku_id)
        .outerjoin(Warehouse, Warehouse.id == ProcurementOrder.warehouse_id)
        .outerjoin(ProductBrand, ProductBrand.id == Product.brand_id)
        .outerjoin(ProductCategory, ProductCategory.id == Product.category_id)
        .where(ProcurementOrder.id == order_id)
    ).first()
    if row is None:
        return None
    from app.services.product_media_storage import primary_images_by_product, product_image_access_url

    primary = primary_images_by_product([row[1].id]).get(row[1].id)
    has_image = primary is not None
    image_url = product_image_access_url(row[1].id, primary) if primary else None
    return _serialize_order(
        row[0],
        row[1],
        row[2],
        row[3],
        has_image=has_image,
        image_url=image_url,
        brand_name=row[4],
        category_name=row[5],
    )


def register_procurement_routes(bp: Blueprint) -> None:
    @bp.get("/procurements/catalog-associations")
    @permission_required("menu.procurement", "product.create", mode="any")
    def procurement_catalog_associations():
        from app.services.catalog_associations import build_catalog_associations

        category_id = request.args.get("category_id", type=int)
        brand_id = request.args.get("brand_id", type=int)
        if not category_id and not brand_id:
            return fail("category_id 与 brand_id 至少传一个", 42201, 422)
        payload = build_catalog_associations(
            category_id=category_id,
            brand_id=brand_id,
            marketplace_id=(request.args.get("marketplace_id") or "").strip() or None,
        )
        return ok(payload)

    @bp.get("/procurements/catalog-attributes")
    @permission_required("menu.procurement", "product.create", "menu.products", mode="any")
    def procurement_catalog_attributes():
        from app.services.catalog_associations import build_attribute_associations

        category_id = request.args.get("category_id", type=int)
        if not category_id:
            return fail("category_id 必填", 42201, 422)
        values = {
            "series": request.args.get("series", ""),
            "articleNo": request.args.get("article_no", ""),
            "modelName": request.args.get("model", ""),
            "color": request.args.get("color", ""),
            "material": request.args.get("material", ""),
            "specification": request.args.get("specification", ""),
            "conditionGrade": request.args.get("condition", ""),
        }
        payload = build_attribute_associations(
            category_id,
            marketplace_id=(request.args.get("marketplace_id") or "").strip() or None,
            values=values,
            translate_aspect=(request.args.get("translate_aspect") or "").strip()[:128] or None,
        )
        return ok(payload)

    @bp.get("/procurements/miniprogram-series")
    @permission_required("menu.procurement", "product.create", "product.update", "publishing.publish", mode="any")
    def procurement_miniprogram_series():
        """按本地品牌加载小程序品牌款式库，供采购表单选择商品款式（seriesId）。"""
        from app.services.catalog_associations import miniprogram_brand_series

        brand_id = request.args.get("brand_id", type=int)
        if not brand_id:
            return fail("brand_id 必填", 42201, 422)
        brand = db.session.get(ProductBrand, brand_id)
        if brand is None:
            return fail("品牌不存在", 40400, 404)
        return ok(miniprogram_brand_series(brand))

    @bp.get("/procurements/miniprogram-categories")
    @permission_required("menu.procurement", "product.create", "product.update", mode="any")
    def procurement_miniprogram_categories():
        """加载小程序启用分类，供采购表单关联小程序类目（categoryId）。"""
        from app.services.catalog_associations import miniprogram_categories

        return ok(miniprogram_categories())

    @bp.get("/procurements/fen95-attributes")
    @permission_required("menu.procurement", "product.create", mode="any")
    def procurement_fen95_attributes():
        """按本地类目（code=fen95-<id>）加载 95分 叶子类目属性，供采购表单录入 property_list。"""
        from app.adapters import get_adapter
        from app.services.fen95_base_data import fen95_quality_options
        from app.services.order_sync import get_fen95_account

        category_id = request.args.get("category_id", type=int)
        if not category_id:
            return fail("category_id 必填", 42201, 422)
        category = db.session.get(ProductCategory, category_id)
        if category is None:
            return fail("类目不存在", 40400, 404)

        def _fen95_remote_id(cat: ProductCategory | None) -> int | None:
            code = str(cat.code or "") if cat is not None else ""
            if not code.startswith("fen95-"):
                return None
            try:
                return int(code[6:])
            except ValueError:
                return None

        # 本地类目本身即 95分 叶子类目（二级）；只选到一级类目时退到父级
        child_id = _fen95_remote_id(category)
        if child_id is None and category.parent_id:
            child_id = _fen95_remote_id(db.session.get(ProductCategory, category.parent_id))
        if child_id is None:
            return ok(
                {
                    "child_category_id": None,
                    "list": [],
                    "qualities": [],
                    "warning": "当前类目未映射 95分类目，无法加载 95分属性",
                }
            )

        account = get_fen95_account()
        qualities = fen95_quality_options(account.id if account is not None else None, None, child_id)
        cached = _FEN95_PROPERTY_CACHE.get(child_id)
        if cached is not None and (time.monotonic() - cached[0]) < _FEN95_PROPERTY_TTL:
            return ok({"child_category_id": child_id, "list": cached[1], "qualities": qualities, "warning": None})

        if account is None:
            return ok(
                {
                    "child_category_id": child_id,
                    "list": [],
                    "qualities": qualities,
                    "warning": "没有可用的 95分 店铺，无法加载 95分属性",
                }
            )
        result = get_adapter("fen95").query_category_properties(account, child_id)
        if not result.get("success"):
            return ok(
                {
                    "child_category_id": child_id,
                    "list": [],
                    "qualities": qualities,
                    "warning": str(result.get("message") or "95分属性加载失败"),
                }
            )
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        raw_list = data.get("list") if isinstance(data.get("list"), list) else []
        rows: list[dict[str, Any]] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            try:
                property_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            try:
                property_type = int(item.get("property_type") or 0)
            except (TypeError, ValueError):
                property_type = 0
            try:
                is_required = int(item.get("is_required") or 0)
            except (TypeError, ValueError):
                is_required = 0
            # value_options 为英文逗号分割（兼容中文逗号），拆成数组供前端直接渲染候选值
            options = [part.strip() for part in str(item.get("value_options") or "").replace("，", ",").split(",") if part.strip()]
            rows.append(
                {
                    "id": property_id,
                    "name": str(item.get("name") or "").strip(),
                    "property_type": property_type,
                    "value_options": options,
                    "is_required": 1 if is_required == 1 else 0,
                }
            )
        _FEN95_PROPERTY_CACHE[child_id] = (time.monotonic(), rows)
        return ok({"child_category_id": child_id, "list": rows, "qualities": qualities, "warning": None})

    @bp.get("/procurements")
    @permission_required("menu.procurement")
    def list_procurements():
        try:
            page = max(1, int(request.args.get("page", "1")))
        except ValueError:
            return fail("页码无效", 42201, 422)
        page = min(page, 100000)
        query = request.args.get("q", "").strip()[:100]
        status = request.args.get("status", "all")
        if status not in {"all", *PROCUREMENT_STATUS_LABELS}:
            return fail("采购单状态无效", 42201, 422)

        conditions = []
        if status != "all":
            conditions.append(ProcurementOrder.status == status)
        if query:
            conditions.append(
                or_(
                    ProcurementOrder.procurement_no.like(f"%{query}%"),
                    ProcurementOrder.supplier_name.like(f"%{query}%"),
                    Product.product_no.like(f"%{query}%"),
                    Product.title.like(f"%{query}%"),
                )
            )
        total = db.session.scalar(
            select(func.count(ProcurementOrder.id))
            .join(Product, Product.id == ProcurementOrder.product_id)
            .where(*conditions)
        ) or 0
        rows = db.session.execute(
            select(ProcurementOrder, Product, ProductSku, Warehouse, ProductBrand.name, ProductCategory.name)
            .join(Product, Product.id == ProcurementOrder.product_id)
            .outerjoin(ProductSku, ProductSku.id == ProcurementOrder.sku_id)
            .outerjoin(Warehouse, Warehouse.id == ProcurementOrder.warehouse_id)
            .outerjoin(ProductBrand, ProductBrand.id == Product.brand_id)
            .outerjoin(ProductCategory, ProductCategory.id == Product.category_id)
            .where(*conditions)
            .order_by(ProcurementOrder.created_at.desc(), ProcurementOrder.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).all()

        product_ids = [row[1].id for row in rows]
        from app.services.product_media_storage import primary_images_by_product, product_image_access_url

        primary_images = primary_images_by_product(product_ids)

        summary = {
            "total": db.session.scalar(select(func.count(ProcurementOrder.id))) or 0,
            "draft": db.session.scalar(
                select(func.count(ProcurementOrder.id)).where(ProcurementOrder.status == "draft")
            ) or 0,
            "ordered": db.session.scalar(
                select(func.count(ProcurementOrder.id)).where(ProcurementOrder.status == "ordered")
            ) or 0,
            "received": db.session.scalar(
                select(func.count(ProcurementOrder.id)).where(ProcurementOrder.status == "received")
            ) or 0,
            "cancelled": db.session.scalar(
                select(func.count(ProcurementOrder.id)).where(ProcurementOrder.status == "cancelled")
            ) or 0,
            "ordered_amount": _money_text(
                db.session.scalar(
                    select(func.sum(ProcurementOrder.total_cost)).where(
                        ProcurementOrder.status == "ordered",
                        ProcurementOrder.currency == "CNY",
                    )
                )
                or 0
            ),
            "received_amount": _money_text(
                db.session.scalar(
                    select(func.sum(ProcurementOrder.total_cost)).where(
                        ProcurementOrder.status == "received",
                        ProcurementOrder.currency == "CNY",
                    )
                )
                or 0
            ),
        }
        return ok(
            {
                "items": [
                    _serialize_order(
                        row[0], row[1], row[2], row[3],
                        has_image=row[1].id in primary_images,
                        image_url=product_image_access_url(row[1].id, primary_images.get(row[1].id)),
                        brand_name=row[4],
                        category_name=row[5],
                    ) for row in rows
                ],
                "total": total,
                "page": page,
                "page_size": PAGE_SIZE,
                "summary": summary,
            }
        )

    @bp.get("/procurements/product-options")
    @permission_required("menu.procurement")
    def procurement_product_options():
        """采购单商品选择器：只返回未归档且有 SKU 的商品。"""
        query = request.args.get("q", "").strip()[:100]
        first_sku = (
            select(
                ProductSku.product_id.label("product_id"),
                func.min(ProductSku.id).label("sku_id"),
            )
            .group_by(ProductSku.product_id)
            .subquery()
        )
        conditions = [Product.archived_at.is_(None)]
        if query:
            conditions.append(
                or_(Product.product_no.like(f"%{query}%"), Product.title.like(f"%{query}%"))
            )
        rows = db.session.execute(
            select(Product, ProductSku)
            .join(first_sku, first_sku.c.product_id == Product.id)
            .join(ProductSku, ProductSku.id == first_sku.c.sku_id)
            .where(*conditions)
            .order_by(Product.created_at.desc(), Product.id.desc())
            .limit(20)
        ).all()
        return ok(
            {
                "items": [
                    {
                        "id": product.id,
                        "product_no": product.product_no,
                        "title": product.title,
                        "sku_id": sku.id,
                        "sku_code": sku.sku_code,
                        "cost_price": _money_text(sku.cost_price),
                        "currency": sku.currency,
                    }
                    for product, sku in rows
                ]
            }
        )

    @bp.post("/media/images")
    @permission_required("menu.procurement", "menu.products", "menu.publishing", "publishing.publish", mode="any")
    def upload_media_image():
        """先上传图片拿对象键，再在采购/商品提交里用 image_key / image_keys 引用。"""
        upload = request.files.get("image")
        if upload is None or not getattr(upload, "filename", ""):
            return fail("请选择图片", 42201, 422)
        parsed = _read_upload_image(upload)
        if isinstance(parsed, str):
            return fail(parsed, 42201, 422)
        data, mime, suffix = parsed
        try:
            stored = store_upload_image(data, mime, suffix)
        except ValueError as exc:
            return fail(str(exc), 42201, 422)
        return ok(
            {
                "key": stored.object_key,
                # 草稿图给绝对直链（MinIO 公开地址 / 站点直链）；未配置时退回同源相对路径
                "url": public_image_url(stored.object_key) or local_public_image_url(stored.object_key, absolute=False),
                "mime": mime,
                "size": len(data),
            }
        )

    @bp.delete("/media/images")
    @permission_required("menu.procurement", "menu.products", "menu.publishing", "publishing.publish", mode="any")
    def delete_media_image():
        """删除未被引用的草稿图（前端移除已选图片时清理远端对象）。"""
        payload = request.get_json(silent=True) or {}
        key = str(payload.get("key") or request.args.get("key") or "").strip()
        if parse_upload_object_key(key) is None:
            return fail("图片引用无效", 42201, 422)
        referenced = db.session.scalar(
            select(ProductImage.id).where(ProductImage.object_key == key)
        )
        if referenced is not None:
            return ok({"deleted": False})  # 已挂到商品上的图片不清理
        try:
            revert_stored_image(StoredProductImage(object_key=key))
        except Exception:
            return fail("图片删除失败，请稍后重试", 50001, 500)
        return ok({"deleted": True})

    @bp.post("/procurements")
    @permission_required("procurement.create")
    def create_procurement():
        upload = None
        detail_uploads: list[Any] = []
        if request.content_type and "multipart/form-data" in request.content_type:
            try:
                payload = json.loads(request.form.get("payload") or "{}")
            except json.JSONDecodeError:
                return fail("采购单数据格式无效", 42201, 422)
            upload = request.files.get("image")
            detail_uploads = request.files.getlist("images")
        else:
            payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return fail("采购单数据格式无效", 42201, 422)

        image = None
        if upload is not None and getattr(upload, "filename", ""):
            parsed = _read_upload_image(upload)
            if isinstance(parsed, str):
                return fail(parsed, 42201, 422)
            image = parsed
        detail_images, error = _read_upload_images(detail_uploads)
        if error is not None:
            return fail(error, 42201, 422)
        # 未单独上传主图时，第一张细节图兜底为主图
        if image is None and detail_images:
            image, detail_images = detail_images[0], detail_images[1:]
        image_key = str(payload.get("image_key") or "").strip() or None
        if image_key is not None and parse_upload_object_key(image_key) is None:
            return fail("图片引用无效，请重新上传", 42201, 422)
        image_keys, error = _parse_image_keys(payload.get("image_keys"))
        if error is not None:
            return fail(error, 42201, 422)
        # 未指定主图时，第一张先上传的草稿图兜底为主图
        if image is None and image_key is None and image_keys:
            image_key, image_keys = image_keys[0], image_keys[1:]

        product = None
        sku = None
        create_title = None
        if payload.get("product_id") not in (None, ""):
            try:
                product_id = int(payload.get("product_id"))
            except (TypeError, ValueError):
                return fail("请选择采购商品", 42201, 422)
            sku_id = None
            if payload.get("sku_id") not in (None, ""):
                try:
                    sku_id = int(payload.get("sku_id"))
                except (TypeError, ValueError):
                    return fail("SKU 无效", 42201, 422)
            product, sku, error = _resolve_product_sku(product_id, sku_id)
            if error is not None:
                return fail(error, 42201, 422)
        else:
            create_title = str(payload.get("title") or "").strip()
            if image is None and image_key is None:
                return fail("请上传商品图片，或选择已有商品", 42201, 422)
            if not create_title:
                return fail("请填写商品名称", 42201, 422)

        supplier_id = None
        supplier_name = str(payload.get("supplier_name") or "").strip()
        supplier_contact = str(payload.get("supplier_contact") or "").strip() or None
        if payload.get("supplier_id") not in (None, ""):
            try:
                supplier_id = int(payload.get("supplier_id"))
            except (TypeError, ValueError):
                return fail("供应商无效", 42201, 422)
            supplier = db.session.get(Supplier, supplier_id)
            if supplier is None:
                return fail("供应商不存在", 42201, 422)
            if supplier.status != "active":
                return fail("供应商已停用", 42201, 422)
            supplier_name = supplier.name
            if supplier_contact is None:
                supplier_contact = supplier.contact
        if not supplier_name:
            return fail("请选择供应商", 42201, 422)
        if len(supplier_name) > 128:
            return fail("供应商名称过长", 42201, 422)
        if supplier_contact is not None and len(supplier_contact) > 128:
            return fail("供应商联系人过长", 42201, 422)

        quantity = _parse_quantity(payload.get("quantity", 1))
        if quantity is None:
            return fail("采购数量必须为 1 到 1000000 的整数", 42201, 422)
        default_cost = sku.cost_price if sku is not None else 0
        unit_cost = _parse_decimal(payload.get("unit_cost", default_cost))
        if unit_cost is None:
            return fail("采购单价必须为非负数字", 42201, 422)
        currency = _valid_currency(payload.get("currency") or (sku.currency if sku is not None else None) or "CNY")
        if currency not in {"CNY", "USD"}:
            return fail("采购单仅支持 CNY 和 USD", 42201, 422)
        status = str(payload.get("status") or "ordered").strip()
        if status not in CREATE_STATUSES:
            return fail("采购单状态无效", 42201, 422)

        warehouse_id = None
        if payload.get("warehouse_id") not in (None, ""):
            try:
                warehouse_id = int(payload.get("warehouse_id"))
            except (TypeError, ValueError):
                return fail("仓库无效", 42201, 422)
        warehouse, error = _resolve_warehouse(warehouse_id)
        if error is not None:
            return fail(error, 42201, 422)

        try:
            expected_at = _parse_expected_at(payload.get("expected_at"))
        except ValueError as exc:
            return fail(str(exc), 42201, 422)
        remark = str(payload.get("remark") or "").strip() or None
        if remark is not None and len(remark) > 1000:
            return fail("备注不能超过 1000 字", 42201, 422)

        user_id = _actor_id()
        written_images: list[StoredProductImage] = []
        try:
            if product is None or sku is None:
                product, sku, error = _create_product_from_image(
                    create_title or "",
                    unit_cost=unit_cost,
                    currency=currency,
                    user_id=user_id,
                    profile=_product_profile(payload),
                )
                if error is not None or product is None or sku is None:
                    raise ValueError(error or "创建商品失败")
            if image is not None:
                data, mime, suffix = image
                written_images.append(_store_primary_image(product, data, mime, suffix))
            elif image_key:
                _attach_image_by_key(product, image_key)
            if detail_images:
                written_images.extend(_store_detail_images(product, detail_images))
            elif image_keys:
                for key in image_keys:
                    _attach_image_by_key(product, key)
            procurement_no = _generate_procurement_no()
            if procurement_no is None:
                raise ValueError("生成采购单号失败，请重试")
            order = ProcurementOrder(
                procurement_no=procurement_no,
                product_id=product.id,
                sku_id=sku.id,
                supplier_id=supplier_id,
                supplier_name=supplier_name,
                supplier_contact=supplier_contact,
                quantity=quantity,
                unit_cost=unit_cost,
                total_cost=_money(unit_cost * quantity),
                currency=currency,
                status=status,
                warehouse_id=warehouse.id,
                expected_at=expected_at,
                remark=remark,
                created_by=user_id,
                updated_by=user_id,
            )
            db.session.add(order)
            db.session.flush()
            record_event(
                "procurement",
                order.id,
                "procurement.created",
                entity_no=order.procurement_no,
                message=f"采购单登记：{product.title}",
                detail={
                    "product_no": product.product_no,
                    "supplier_name": supplier_name,
                    "quantity": quantity,
                    "unit_cost": _money_text(unit_cost),
                    "status": status,
                },
            )
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail(str(exc), 42201, 422)
        except IntegrityError:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail("采购单号冲突，请重试", 40901, 409)
        return ok(_load_order_snapshot(order.id))

    @bp.post("/procurements/batch")
    @permission_required("procurement.create")
    def create_procurements_batch():
        """一次登记多件商品：共用供应商、到货与状态，每件商品生成一张采购单。

        可上传多张商品图，一张图对应一件商品。未选择已有商品时，按图片新建草稿商品并写入主图。
        """
        uploads: list[Any] = []
        if request.content_type and "multipart/form-data" in request.content_type:
            try:
                payload = json.loads(request.form.get("payload") or "{}")
            except json.JSONDecodeError:
                return fail("批量采购数据格式无效", 42201, 422)
            uploads = request.files.getlist("images")
        else:
            payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return fail("批量采购数据格式无效", 42201, 422)
        items = payload.get("items")
        if not isinstance(items, list) or not items:
            return fail("请至少添加一件采购商品", 42201, 422)
        if len(items) > MAX_BATCH_ITEMS:
            return fail(f"一次最多登记 {MAX_BATCH_ITEMS} 件商品", 42201, 422)

        try:
            category_id = int(payload.get("category_id"))
        except (TypeError, ValueError):
            return fail("请先选择商品类目", 42201, 422)
        category = db.session.get(ProductCategory, category_id)
        if category is None or category.status != "enabled":
            return fail("商品类目不存在或已停用", 42201, 422)

        supplier_id = None
        supplier_name = str(payload.get("supplier_name") or "").strip()
        supplier_contact = str(payload.get("supplier_contact") or "").strip() or None
        if payload.get("supplier_id") not in (None, ""):
            try:
                supplier_id = int(payload.get("supplier_id"))
            except (TypeError, ValueError):
                return fail("供应商无效", 42201, 422)
            supplier = db.session.get(Supplier, supplier_id)
            if supplier is None:
                return fail("供应商不存在", 42201, 422)
            if supplier.status != "active":
                return fail("供应商已停用", 42201, 422)
            supplier_name = supplier.name
            if supplier_contact is None:
                supplier_contact = supplier.contact
        if not supplier_name:
            return fail("请选择供应商", 42201, 422)
        if len(supplier_name) > 128:
            return fail("供应商名称过长", 42201, 422)
        if supplier_contact is not None and len(supplier_contact) > 128:
            return fail("供应商联系人过长", 42201, 422)

        status = str(payload.get("status") or "ordered").strip()
        if status not in CREATE_STATUSES:
            return fail("采购单状态无效", 42201, 422)
        currency = _valid_currency(payload.get("currency") or "CNY")
        if currency not in {"CNY", "USD"}:
            return fail("批量采购仅支持 CNY 和 USD", 42201, 422)

        warehouse_id = None
        if payload.get("warehouse_id") not in (None, ""):
            try:
                warehouse_id = int(payload.get("warehouse_id"))
            except (TypeError, ValueError):
                return fail("仓库无效", 42201, 422)
        warehouse, error = _resolve_warehouse(warehouse_id)
        if error is not None:
            return fail(error, 42201, 422)

        try:
            expected_at = _parse_expected_at(payload.get("expected_at"))
        except ValueError as exc:
            return fail(str(exc), 42201, 422)
        remark = str(payload.get("remark") or "").strip() or None
        if remark is not None and len(remark) > 1000:
            return fail("备注不能超过 1000 字", 42201, 422)

        image_payloads: list[tuple[bytes, str, str]] = []
        for index, upload in enumerate(uploads, start=1):
            if upload is None or not getattr(upload, "filename", ""):
                continue
            parsed = _read_upload_image(upload)
            if isinstance(parsed, str):
                return fail(f"第 {index} 张图片：{parsed}", 42201, 422)
            image_payloads.append(parsed)

        seen_products: set[int] = set()
        prepared: list[dict[str, Any]] = []
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                return fail(f"第 {index} 行商品无效", 42201, 422)
            image = None
            if item.get("image_index") not in (None, ""):
                try:
                    image_index = int(item.get("image_index"))
                except (TypeError, ValueError):
                    return fail(f"第 {index} 行图片序号无效", 42201, 422)
                if image_index < 0 or image_index >= len(image_payloads):
                    return fail(f"第 {index} 行缺少对应商品图", 42201, 422)
                image = image_payloads[image_index]
            image_key = str(item.get("image_key") or "").strip() or None
            if image_key is not None and parse_upload_object_key(image_key) is None:
                return fail(f"第 {index} 行图片引用无效，请重新上传", 42201, 422)

            product = None
            sku = None
            create_title = None
            if item.get("product_id") not in (None, ""):
                try:
                    product_id = int(item.get("product_id"))
                except (TypeError, ValueError):
                    return fail(f"第 {index} 行请选择采购商品", 42201, 422)
                sku_id = None
                if item.get("sku_id") not in (None, ""):
                    try:
                        sku_id = int(item.get("sku_id"))
                    except (TypeError, ValueError):
                        return fail(f"第 {index} 行 SKU 无效", 42201, 422)
                product, sku, error = _resolve_product_sku(product_id, sku_id)
                if error is not None:
                    return fail(f"第 {index} 行：{error}", 42201, 422)
                if product.id in seen_products:
                    return fail(f"商品「{product.title}」重复，请合并数量后提交", 42201, 422)
                seen_products.add(product.id)
            else:
                create_title = str(item.get("title") or "").strip()
                if image is None and image_key is None:
                    return fail(f"第 {index} 行请选择已有商品，或上传一张商品图", 42201, 422)
                if not create_title:
                    return fail(f"第 {index} 行请填写商品名称", 42201, 422)
            quantity = _parse_quantity(item.get("quantity", 1))
            if quantity is None:
                return fail(f"第 {index} 行采购数量必须为 1 到 1000000 的整数", 42201, 422)
            default_cost = sku.cost_price if sku is not None else 0
            unit_cost = _parse_decimal(item.get("unit_cost", default_cost))
            if unit_cost is None:
                return fail(f"第 {index} 行采购单价必须为非负数字", 42201, 422)
            prepared.append(
                {
                    "product": product,
                    "sku": sku,
                    "create_title": create_title,
                    "profile": {**(_product_profile(item) or {}), "category_id": category_id},
                    "quantity": quantity,
                    "unit_cost": unit_cost,
                    "image": image,
                    "image_key": image_key,
                }
            )

        user_id = _actor_id()
        created_ids: list[int] = []
        written_images: list[StoredProductImage] = []
        try:
            for row in prepared:
                product = row["product"]
                sku = row["sku"]
                quantity = row["quantity"]
                unit_cost = row["unit_cost"]
                if product is None:
                    product, sku, error = _create_product_from_image(
                        row["create_title"],
                        unit_cost=unit_cost,
                        currency=currency,
                        user_id=user_id,
                        profile=row["profile"],
                    )
                    if error is not None or product is None or sku is None:
                        raise ValueError(error or "创建商品失败")
                if row["image"] is not None:
                    data, mime, suffix = row["image"]
                    written_images.append(_store_primary_image(product, data, mime, suffix))
                elif row["image_key"]:
                    _attach_image_by_key(product, row["image_key"])
                procurement_no = _generate_procurement_no()
                if procurement_no is None:
                    raise ValueError("生成采购单号失败，请重试")
                order = ProcurementOrder(
                    procurement_no=procurement_no,
                    product_id=product.id,
                    sku_id=sku.id,
                    supplier_id=supplier_id,
                    supplier_name=supplier_name,
                    supplier_contact=supplier_contact,
                    quantity=quantity,
                    unit_cost=unit_cost,
                    total_cost=_money(unit_cost * quantity),
                    currency=currency,
                    status=status,
                    warehouse_id=warehouse.id,
                    expected_at=expected_at,
                    remark=remark,
                    created_by=user_id,
                    updated_by=user_id,
                )
                db.session.add(order)
                db.session.flush()
                record_event(
                    "procurement",
                    order.id,
                    "procurement.created",
                    entity_no=order.procurement_no,
                    message=f"批量采购登记：{product.title}",
                    detail={
                        "product_no": product.product_no,
                        "supplier_name": supplier_name,
                        "quantity": quantity,
                        "unit_cost": _money_text(unit_cost),
                        "status": status,
                        "batch": True,
                    },
                )
                created_ids.append(order.id)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail(str(exc), 42201, 422)
        except IntegrityError:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail("采购单号冲突，请重试", 40901, 409)

        snapshots = [snapshot for order_id in created_ids if (snapshot := _load_order_snapshot(order_id))]
        return ok({"created": len(snapshots), "items": snapshots})

    @bp.put("/procurements/<int:order_id>")
    @permission_required("procurement.update")
    def update_procurement(order_id: int):
        order = db.session.scalar(
            select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update()
        )
        if order is None:
            return fail("采购单不存在", 40400, 404)
        if order.status not in EDITABLE_STATUSES:
            return fail("已入库或已取消的采购单不能修改", 42201, 422)

        upload = None
        detail_uploads: list[Any] = []
        if request.content_type and "multipart/form-data" in request.content_type:
            try:
                payload = json.loads(request.form.get("payload") or "{}")
            except json.JSONDecodeError:
                return fail("采购单数据格式无效", 42201, 422)
            upload = request.files.get("image")
            detail_uploads = request.files.getlist("images")
        else:
            payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return fail("采购单数据格式无效", 42201, 422)
        image = None
        if upload is not None and getattr(upload, "filename", ""):
            parsed_image = _read_upload_image(upload)
            if isinstance(parsed_image, str):
                return fail(parsed_image, 42201, 422)
            image = parsed_image
        detail_images, error = _read_upload_images(detail_uploads)
        if error is not None:
            return fail(error, 42201, 422)
        image_key = str(payload.get("image_key") or "").strip() or None
        if image_key is not None and parse_upload_object_key(image_key) is None:
            return fail("图片引用无效，请重新上传", 42201, 422)
        image_keys, error = _parse_image_keys(payload.get("image_keys"))
        if error is not None:
            return fail(error, 42201, 422)
        remove_image_ids, error = _parse_image_id_list(payload.get("remove_image_ids"))
        if error is not None:
            return fail(error, 42201, 422)
        changes: dict[str, Any] = {}

        if "product_id" in payload:
            try:
                product_id = int(payload.get("product_id"))
            except (TypeError, ValueError):
                return fail("请选择采购商品", 42201, 422)
            sku_id = None
            if payload.get("sku_id") not in (None, ""):
                try:
                    sku_id = int(payload.get("sku_id"))
                except (TypeError, ValueError):
                    return fail("SKU 无效", 42201, 422)
            product, sku, error = _resolve_product_sku(product_id, sku_id)
            if error is not None:
                return fail(error, 42201, 422)
            order.product_id = product.id
            order.sku_id = sku.id
            changes["product_id"] = product.id

        if "supplier_id" in payload:
            raw_supplier_id = payload.get("supplier_id")
            if raw_supplier_id in (None, ""):
                if order.supplier_id is not None:
                    order.supplier_id = None
                    changes["supplier_id"] = None
            else:
                try:
                    supplier_id = int(raw_supplier_id)
                except (TypeError, ValueError):
                    return fail("供应商无效", 42201, 422)
                supplier = db.session.get(Supplier, supplier_id)
                if supplier is None:
                    return fail("供应商不存在", 42201, 422)
                if supplier.status != "active" and supplier.id != order.supplier_id:
                    return fail("供应商已停用", 42201, 422)
                if order.supplier_id != supplier.id:
                    changes["supplier_id"] = supplier.id
                order.supplier_id = supplier.id
                if order.supplier_name != supplier.name:
                    changes["supplier_name"] = supplier.name
                order.supplier_name = supplier.name
                if "supplier_contact" not in payload and supplier.contact:
                    if order.supplier_contact != supplier.contact:
                        changes["supplier_contact"] = supplier.contact
                    order.supplier_contact = supplier.contact

        if "supplier_name" in payload and payload.get("supplier_id") in (None, ""):
            supplier_name = str(payload.get("supplier_name") or "").strip()
            if not supplier_name:
                return fail("请填写供应商名称", 42201, 422)
            if len(supplier_name) > 128:
                return fail("供应商名称过长", 42201, 422)
            if supplier_name != order.supplier_name:
                changes["supplier_name"] = supplier_name
            order.supplier_name = supplier_name

        if "supplier_contact" in payload:
            supplier_contact = str(payload.get("supplier_contact") or "").strip() or None
            if supplier_contact is not None and len(supplier_contact) > 128:
                return fail("供应商联系人过长", 42201, 422)
            if supplier_contact != order.supplier_contact:
                changes["supplier_contact"] = supplier_contact
            order.supplier_contact = supplier_contact

        if "quantity" in payload:
            quantity = _parse_quantity(payload.get("quantity"))
            if quantity is None:
                return fail("采购数量必须为 1 到 1000000 的整数", 42201, 422)
            if quantity != order.quantity:
                changes["quantity"] = quantity
            order.quantity = quantity

        if "unit_cost" in payload:
            unit_cost = _parse_decimal(payload.get("unit_cost"))
            if unit_cost is None:
                return fail("采购单价必须为非负数字", 42201, 422)
            if unit_cost != order.unit_cost:
                changes["unit_cost"] = _money_text(unit_cost)
            order.unit_cost = unit_cost

        if "currency" in payload:
            currency = _valid_currency(payload.get("currency"))
            if currency not in {"CNY", "USD"}:
                return fail("采购单仅支持 CNY 和 USD", 42201, 422)
            if currency != order.currency:
                changes["currency"] = currency
            order.currency = currency

        if "warehouse_id" in payload:
            warehouse_id = None
            if payload.get("warehouse_id") not in (None, ""):
                try:
                    warehouse_id = int(payload.get("warehouse_id"))
                except (TypeError, ValueError):
                    return fail("仓库无效", 42201, 422)
            warehouse, error = _resolve_warehouse(warehouse_id)
            if error is not None:
                return fail(error, 42201, 422)
            if order.warehouse_id != warehouse.id:
                changes["warehouse_id"] = warehouse.id
            order.warehouse_id = warehouse.id

        if "expected_at" in payload:
            try:
                expected_at = _parse_expected_at(payload.get("expected_at"))
            except ValueError as exc:
                return fail(str(exc), 42201, 422)
            changes["expected_at"] = expected_at.isoformat() if expected_at else None
            order.expected_at = expected_at

        if "remark" in payload:
            remark = str(payload.get("remark") or "").strip() or None
            if remark is not None and len(remark) > 1000:
                return fail("备注不能超过 1000 字", 42201, 422)
            changes["remark"] = remark
            order.remark = remark

        if "status" in payload:
            status = str(payload.get("status") or "").strip()
            if status not in CREATE_STATUSES:
                return fail("采购单状态无效", 42201, 422)
            if status != order.status:
                changes["status"] = status
            order.status = status

        order.total_cost = _money(order.unit_cost * order.quantity)
        order.updated_by = _actor_id()
        written_images: list[StoredProductImage] = []
        deleted_image_keys: list[str] = []
        sync_product = db.session.get(Product, order.product_id)
        sync_sku = db.session.get(ProductSku, order.sku_id) if order.sku_id else None
        sync_before = product_sync_snapshot(sync_product, sync_sku) if sync_product is not None else None
        try:
            written_images, deleted_image_keys = _sync_procurement_product(
                order,
                payload,
                image,
                detail_images,
                image_key=image_key,
                image_keys=image_keys,
                remove_ids=remove_image_ids,
            )
            if sync_before is not None and sync_product is not None:
                images_changed = bool(image or detail_images or image_key or image_keys or remove_image_ids)
                sync_changed = product_sync_changes(
                    sync_before,
                    product_sync_snapshot(sync_product, sync_sku),
                    extra={"images"} if images_changed else None,
                )
                if sync_changed:
                    # 采购单编辑也会写回商品库，同样标记已上架渠道待同步
                    mark_product_listings_stale(
                        sync_product.id,
                        sync_changed,
                        actor_id=_actor_id(),
                        commit=False,
                    )
            if (
                changes
                or payload.get("title")
                or _product_profile(payload)
                or image is not None
                or detail_images
                or image_key
                or image_keys
                or remove_image_ids
            ):
                record_event(
                    "procurement",
                    order.id,
                    "procurement.updated",
                    entity_no=order.procurement_no,
                    message="采购单已更新",
                    detail=changes or {"product_id": order.product_id},
                )
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail(str(exc), 42201, 422)
        except IntegrityError:
            db.session.rollback()
            for stored in written_images:
                revert_stored_image(stored)
            return fail("保存采购单失败", 40901, 409)
        if deleted_image_keys:
            try:
                _delete_image_files_by_keys(deleted_image_keys)
            except Exception:  # 文件清理失败不影响本次修改
                pass
        return ok(_load_order_snapshot(order.id))

    @bp.post("/procurements/<int:order_id>/receive")
    @permission_required("procurement.receive")
    def receive_procurement(order_id: int):
        order = db.session.scalar(
            select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update()
        )
        if order is None:
            return fail("采购单不存在", 40400, 404)
        if order.status == "received":
            return fail("采购单已入库，请勿重复操作", 42201, 422)
        if order.status == "cancelled":
            return fail("已取消的采购单不能入库", 42201, 422)
        if order.status == "draft":
            return fail("请先确认下单再入库", 42201, 422)

        product, sku, error = _resolve_product_sku(order.product_id, order.sku_id)
        if error is not None:
            return fail(error, 42201, 422)
        warehouse, error = _resolve_warehouse(order.warehouse_id)
        if error is not None:
            return fail(error, 42201, 422)

        from app.services.inventory import InventoryError, apply_movement

        try:
            movement = apply_movement(
                sku_id=sku.id,
                warehouse_id=warehouse.id,
                movement="inbound",
                qty=order.quantity,
                event_key=f"inbound:procurement:{order.procurement_no}",
                operator_id=_actor_id(),
                remark=f"采购入库 {order.supplier_name}",
            )
        except InventoryError as exc:
            db.session.rollback()
            return fail(exc.message, 42201, 422)
        before_on_hand = movement.before_on_hand
        inventory = movement.inventory
        if order.unit_cost > 0:
            sku.cost_price = order.unit_cost
        order.sku_id = sku.id
        order.warehouse_id = warehouse.id
        order.status = "received"
        order.received_at = utcnow()
        order.updated_by = _actor_id()
        record_event(
            "procurement",
            order.id,
            "procurement.received",
            entity_no=order.procurement_no,
            message=f"采购入库：{product.title}",
            detail={
                "product_no": product.product_no,
                "sku_code": sku.sku_code,
                "quantity": order.quantity,
                "warehouse": warehouse.code,
                "before_on_hand": before_on_hand,
                "after_on_hand": inventory.on_hand,
            },
        )
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return fail("库存写入冲突，请重试", 40901, 409)
        snapshot = _load_order_snapshot(order.id) or {}
        snapshot["inventory_on_hand"] = inventory.on_hand
        return ok(snapshot)

    @bp.post("/procurements/<int:order_id>/cancel")
    @permission_required("procurement.cancel")
    def cancel_procurement(order_id: int):
        order = db.session.scalar(
            select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update()
        )
        if order is None:
            return fail("采购单不存在", 40400, 404)
        if order.status == "received":
            return fail("已入库的采购单不能取消", 42201, 422)
        if order.status == "cancelled":
            return fail("采购单已取消", 42201, 422)

        previous_status = order.status
        order.status = "cancelled"
        order.updated_by = _actor_id()
        record_event(
            "procurement",
            order.id,
            "procurement.cancelled",
            entity_no=order.procurement_no,
            message="采购单已取消",
            detail={"previous_status": previous_status},
        )
        db.session.commit()
        return ok(_load_order_snapshot(order.id))

    @bp.delete("/procurements/<int:order_id>")
    @permission_required("procurement.cancel")
    def delete_procurement(order_id: int):
        order = db.session.scalar(
            select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update()
        )
        if order is None:
            return fail("采购单不存在", 40400, 404)
        if order.status != "cancelled":
            return fail("只能删除已取消的采购单", 42201, 422)
        procurement_no = order.procurement_no
        record_event(
            "procurement",
            order.id,
            "procurement.deleted",
            entity_no=procurement_no,
            message="已取消的采购单已删除",
        )
        db.session.delete(order)
        db.session.commit()
        return ok({"id": order_id, "procurement_no": procurement_no})
