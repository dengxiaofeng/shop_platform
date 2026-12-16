"""多平台挂售：95分等平台商品发布与状态核对。"""

from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from app.adapters import get_adapter
from app.adapters.fen95 import fen95_audit_status_info, fen95_int_code, fen95_product_status_info, yuan_int
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import Platform, PlatformAccount, PlatformProduct, PlatformProductLog, Product, ProductSku

logger = logging.getLogger(__name__)


class PublishingError(Exception):
    pass


def _commit_publish_result(
    listing: PlatformProduct,
    log: PlatformProductLog,
    *,
    listing_values: dict[str, Any],
    log_values: dict[str, Any],
) -> None:
    """提交刊登结果；数据库连接被服务端断开（MySQL 2006 gone away）时改用新连接重放。

    远端已发布成功时，本地写回因连接断开而失败会留下「远端已发布但本地 failed」
    的脏状态，所以对 disconnect 类错误重放一次幂等写回。
    """
    listing_id = listing.id
    log_row = {
        "platform_product_id": listing_id,
        "action": log.action,
        "request_id": log.request_id,
        "idempotency_key": log.idempotency_key,
        "error_category": log.error_category,
        "attempt": log.attempt or 1,
        "actor_id": log.actor_id,
        "started_at": log.started_at,
        "request_snapshot": log.request_snapshot,
        **log_values,
    }
    try:
        db.session.commit()
        return
    except OperationalError as exc:
        db.session.rollback()
        if not getattr(exc, "connection_invalidated", False):
            raise
        logger.warning("刊登结果写回时数据库连接已断开，改用新连接重放 listing=%s", listing_id, exc_info=True)
        db.session.execute(
            update(PlatformProduct).where(PlatformProduct.id == listing_id).values(**listing_values)
        )
        # 新建的发布日志随断开的事务一起回滚了，重新插入
        db.session.execute(PlatformProductLog.__table__.insert().values(**log_row))
        db.session.commit()


SALES_CHANNELS = ("wechat_mp", "fen95", "ebay", "hongbulin")

_REMOTE_STATUSES = {"draft", "publishing", "active", "unpublishing", "inactive", "sold", "ordered", "failed", "unknown"}

# eBay Inventory API 标准成色（Condition）枚举；Condition Description 仅二手/零件成色支持
EBAY_CONDITION_VALUES = frozenset({
    "NEW",
    "LIKE_NEW",
    "NEW_OTHER",
    "NEW_WITH_DEFECTS",
    "MANUFACTURER_REFURBISHED",
    "CERTIFIED_REFURBISHED",
    "EXCELLENT_REFURBISHED",
    "VERY_GOOD_REFURBISHED",
    "GOOD_REFURBISHED",
    "SELLER_REFURBISHED",
    "USED_EXCELLENT",
    "USED_VERY_GOOD",
    "USED_GOOD",
    "USED_ACCEPTABLE",
    "FOR_PARTS_OR_NOT_WORKING",
})
EBAY_CONDITION_DESCRIPTION_ALLOWED = frozenset({
    "USED_EXCELLENT",
    "USED_VERY_GOOD",
    "USED_GOOD",
    "USED_ACCEPTABLE",
    "FOR_PARTS_OR_NOT_WORKING",
})
# 旧本地成色（N/NS/S/A/AB/B/BC/C）及 AI 识别等级（S/A/B/C/D）→ eBay Condition
_LOCAL_CONDITION_TO_EBAY = {
    "N": "NEW",
    "NS": "LIKE_NEW",
    "S": "USED_EXCELLENT",
    "A": "USED_VERY_GOOD",
    "AB": "USED_GOOD",
    "B": "USED_GOOD",
    "BC": "USED_ACCEPTABLE",
    "C": "USED_ACCEPTABLE",
    "D": "USED_ACCEPTABLE",
}
# eBay Condition → 小程序 0-10 成色分
_EBAY_CONDITION_WECHAT_SCORE = {
    "NEW": 10.0,
    "NEW_OTHER": 10.0,
    "LIKE_NEW": 9.9,
    "NEW_WITH_DEFECTS": 9.5,
    "MANUFACTURER_REFURBISHED": 9.5,
    "CERTIFIED_REFURBISHED": 9.5,
    "EXCELLENT_REFURBISHED": 9.5,
    "VERY_GOOD_REFURBISHED": 9.0,
    "GOOD_REFURBISHED": 8.5,
    "SELLER_REFURBISHED": 8.5,
    "USED_EXCELLENT": 9.5,
    "USED_VERY_GOOD": 9.0,
    "USED_GOOD": 8.5,
    "USED_ACCEPTABLE": 7.5,
    "FOR_PARTS_OR_NOT_WORKING": 5.0,
}


def resolve_ebay_condition(value: Any) -> str | None:
    """把 eBay Condition 枚举或旧本地成色代号归一为 eBay Condition；无法识别返回 None。"""
    text = str(value or "").strip().upper()
    if not text:
        return None
    if text in EBAY_CONDITION_VALUES:
        return text
    return _LOCAL_CONDITION_TO_EBAY.get(text)


def normalize_remote_status(value: Any) -> str:
    """把各平台返回的状态归一化为数据库 remote_status 允许的取值。"""
    status = str(value or "").strip().lower()
    status = {"pending": "publishing", "listed": "active", "delisted": "inactive"}.get(status, status)
    return status if status in _REMOTE_STATUSES else "publishing"


def _listing_sku_product(listing: PlatformProduct) -> tuple[ProductSku | None, Product | None]:
    sku = db.session.get(ProductSku, listing.sku_id)
    product = db.session.get(Product, sku.product_id) if sku is not None else None
    return sku, product


# 商品资料变更后，按平台筛出真正会影响刊登内容的字段，避免无关编辑产生「待同步」噪音。
LISTING_SYNC_FIELDS: dict[str, frozenset[str]] = {
    "wechat_mp": frozenset(
        {
            "title",
            "brand_id",
            "category_id",
            "condition_grade",
            "material",
            "specification",
            "defects",
            "sale_price",
            "wechat_mp_attributes",
        }
    ),
    "ebay": frozenset(
        {
            "title",
            "description",
            "brand_id",
            "category_id",
            "condition_grade",
            "material",
            "specification",
            "defects",
            "sale_price",
            "images",
            "ebay_aspects",
        }
    ),
    "fen95": frozenset({"title", "brand_id", "category_id", "condition_grade", "sale_price", "fen95_properties"}),
    "hongbulin": frozenset({"title", "sale_price"}),
}
_DEFAULT_LISTING_SYNC_FIELDS = frozenset({"title", "brand_id", "category_id", "condition_grade", "sale_price"})
_SYNC_STATE_KEY = "sync_state"
_SYNC_SKIP_REMOTE = frozenset({"failed", "sold", "draft"})
# 排队中的发布任务会用提交时的最新商品资料生成载荷，无需提示待同步
_SYNC_SKIP_DESIRED = frozenset({"failed", "draft", "publishing"})


def listing_sync_fields(platform_code: str | None, changed_fields: Any) -> list[str]:
    """按平台筛出需要同步的变更字段（未知平台用默认集合）。"""
    relevant = LISTING_SYNC_FIELDS.get(str(platform_code or "").strip(), _DEFAULT_LISTING_SYNC_FIELDS)
    changed = {str(field).strip() for field in changed_fields or () if str(field).strip()}
    return sorted(changed & relevant)


def sync_state_from_payload(payload: Any) -> dict[str, Any] | None:
    """读取刊登 payload 中的待同步标记；没有标记或已清除时返回 None。"""
    if not isinstance(payload, dict):
        return None
    state = payload.get(_SYNC_STATE_KEY)
    if not isinstance(state, dict) or not state.get("pending"):
        return None
    fields = [str(field) for field in state.get("fields") or [] if str(field).strip()]
    return {"pending": True, "fields": fields, "marked_at": state.get("marked_at")}


def listing_sync_state(listing: PlatformProduct) -> dict[str, Any] | None:
    return sync_state_from_payload(listing.payload)


def listing_offline(remote_status: str | None, desired_status: str | None) -> bool:
    """刊登已下架（或下架中）时无需提示待同步：重新挂售会使用最新商品资料。"""
    offline = {"inactive", "delisted", "offline"}
    return (remote_status or "").lower() in offline or (desired_status or "").lower() in offline


def _sync_aspects_fingerprint(product: Product) -> str:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    publish = attrs.get("ebay_publish") if isinstance(attrs.get("ebay_publish"), dict) else {}
    aspects = publish.get("aspects") if isinstance(publish.get("aspects"), dict) else {}
    try:
        return json.dumps(aspects, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(aspects)


def _sync_fen95_properties_fingerprint(product: Product) -> str:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    publish = attrs.get("fen95_publish") if isinstance(attrs.get("fen95_publish"), dict) else {}
    properties = publish.get("properties") if isinstance(publish.get("properties"), dict) else {}
    try:
        return json.dumps(properties, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(properties)


def _sync_wechat_mp_attributes_fingerprint(product: Product) -> str:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    payload = {
        key: attrs.get(key)
        for key in (
            "accessories",
            "care_note",
            "authenticated",
            "wechat_mp_series_id",
            "wechat_mp_series_name",
            "wechat_mp_category_id",
            "wechat_mp_category_name",
            "wechat_mp_condition",
            "wechat_mp_specs",
        )
        if attrs.get(key) not in (None, "")
    }
    try:
        return json.dumps(payload, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(payload)


def product_sync_snapshot(product: Product, sku: ProductSku | None = None) -> dict[str, Any]:
    """商品上架相关字段快照，用于编辑前后对比出真实发生变化的字段。"""
    if sku is None:
        sku = db.session.scalar(
            select(ProductSku).where(ProductSku.product_id == product.id).order_by(ProductSku.id).limit(1)
        )
    return {
        "title": str(product.title or "").strip(),
        "brand_id": product.brand_id,
        "category_id": product.category_id,
        "condition_grade": product.condition_grade,
        "material": product.material,
        "specification": product.specification,
        "defects": product.defects,
        "description": product.description,
        "ebay_aspects": _sync_aspects_fingerprint(product),
        "fen95_properties": _sync_fen95_properties_fingerprint(product),
        "wechat_mp_attributes": _sync_wechat_mp_attributes_fingerprint(product),
        "sale_price": str(sku.sale_price) if sku is not None else None,
    }


def product_sync_changes(before: dict[str, Any], after: dict[str, Any], *, extra: Any = None) -> list[str]:
    """比较编辑前后快照，返回变化字段；extra 用于图片等快照之外检测到的变更。"""
    changed = {key for key in after if before.get(key) != after.get(key)}
    changed |= {str(field).strip() for field in extra or () if str(field).strip()}
    return sorted(changed)


def mark_product_listings_stale(
    product_id: int,
    changed_fields: Any,
    *,
    actor_id: int | None = None,
    commit: bool = True,
) -> int:
    """商品资料修改后，把该商品在各渠道的刊登标记为「待同步」。

    只写标记、不覆盖远端；失败/已售/草稿状态的刊登跳过。标记会保留到该刊登
    重新成功发布（重新挂售）或 95分「修改商品信息」成功后自动清除。
    """
    fields = {str(field).strip() for field in changed_fields or () if str(field).strip()}
    if not fields:
        return 0
    sku_ids = list(db.session.scalars(select(ProductSku.id).where(ProductSku.product_id == product_id)).all())
    if not sku_ids:
        return 0
    rows = db.session.execute(
        select(PlatformProduct, Platform.code)
        .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
        .join(Platform, Platform.id == PlatformAccount.platform_id)
        .where(PlatformProduct.sku_id.in_(sku_ids))
    ).all()
    marked = 0
    marked_at = utcnow().isoformat()
    for listing, platform_code in rows:
        if (listing.remote_status or "").lower() in _SYNC_SKIP_REMOTE:
            continue
        if (listing.desired_status or "").lower() in _SYNC_SKIP_DESIRED:
            continue
        if listing_offline(listing.remote_status, listing.desired_status):
            continue
        relevant = listing_sync_fields(platform_code, fields)
        if not relevant:
            continue
        payload = dict(listing.payload) if isinstance(listing.payload, dict) else {}
        previous = sync_state_from_payload(payload)
        merged = set(relevant)
        if previous is not None:
            merged |= set(previous.get("fields") or [])
        payload[_SYNC_STATE_KEY] = {
            "pending": True,
            "fields": sorted(merged),
            "marked_at": marked_at,
            "actor_id": actor_id,
        }
        listing.payload = payload
        marked += 1
    if marked and commit:
        db.session.commit()
    return marked


def _notify_listing(
    notice_type: str,
    title: str,
    *,
    level: str | None = None,
    account: PlatformAccount | None = None,
    platform: Platform | None = None,
    sku: ProductSku | None = None,
    product: Product | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """上架/下架结果写入站内消息；通知失败不影响挂售主流程。"""
    from app.services.notifications import notify

    payload: dict[str, Any] = {"link": "/publishing/records"}
    if platform is not None:
        payload["platform"] = platform.name
    if account is not None:
        payload["shop"] = account.shop_name
    if product is not None:
        payload["product_id"] = product.id
        payload["product_no"] = product.product_no
    if sku is not None:
        payload["sku_code"] = sku.sku_code
    if extra:
        payload.update({key: value for key, value in extra.items() if value not in (None, "")})
    notify(notice_type, title, level=level, payload=payload)


def _https_image_urls(product: Product) -> list[str]:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    source_detail = attrs.get("source_detail") if isinstance(attrs.get("source_detail"), dict) else {}
    urls: list[str] = []
    for raw in (
        attrs.get("fen95_general_imgs"),
        attrs.get("detail_image_urls") or source_detail.get("product_images"),
        attrs.get("flaw_image_urls") or source_detail.get("flaw_images"),
        attrs.get("cover_image_urls"),
    ):
        if not isinstance(raw, list):
            continue
        for item in raw:
            if isinstance(item, dict):
                text = str(item.get("image_url") or item.get("url") or "").strip()
            else:
                text = str(item or "").strip()
            if text.startswith("https://") and text not in urls:
                urls.append(text)
    if len(urls) < 2:
        # 属性未配置图片时补充商品图片表（COS 公网 URL，主图优先）
        from flask import has_app_context

        if has_app_context():
            from sqlalchemy import select

            from app.models.entities import ProductImage
            from app.services.product_media_storage import public_image_url

            images = db.session.scalars(
                select(ProductImage)
                .where(ProductImage.product_id == product.id)
                .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)
            )
            for image in images:
                url = public_image_url(image.object_key)
                if url and url.startswith("https://") and url not in urls:
                    urls.append(url)
    return urls


_WECHAT_MP_MAX_IMAGES = 20


def _yuan_to_cents(value: Any) -> int:
    """元金额 → 分：小程序开放接口价格单位为分，四舍五入到整数。"""
    try:
        amount = Decimal(str(value if value not in (None, "") else 0))
    except (ArithmeticError, ValueError):
        raise PublishingError("价格格式无效") from None
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _wechat_mp_image_urls(product: Product, *, limit: int = _WECHAT_MP_MAX_IMAGES) -> list[str]:
    """商品图：自有 COS 公网 https 地址优先，缺省回落到属性里的外链图片。"""
    urls: list[str] = []
    from flask import has_app_context

    if has_app_context():
        from app.models.entities import ProductImage
        from app.services.product_media_storage import public_image_url

        images = db.session.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product.id)
            .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)
        )
        for image in images:
            url = public_image_url(image.object_key)
            if url and url.startswith("https://") and url not in urls:
                urls.append(url)
            if len(urls) >= limit:
                break
    for url in _https_image_urls(product):
        if len(urls) >= limit:
            break
        if url not in urls:
            urls.append(url)
    return urls


def _wechat_mp_condition(product: Product, override: Any = None) -> float | None:
    """成色文本 → 小程序 0-10 成色分；无法识别时返回 None（远端保持默认）。"""
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    raw = override if override not in (None, "") else (
        attrs.get("wechat_mp_condition")
        or product.condition_grade
        or attrs.get("condition_text")
        or attrs.get("condition")
    )
    text = str(raw or "").strip()
    if not text:
        return None
    upper = text.upper()
    if upper in EBAY_CONDITION_VALUES:
        return _EBAY_CONDITION_WECHAT_SCORE.get(upper)
    legacy = _LOCAL_CONDITION_TO_EBAY.get(upper)
    if legacy:
        return _EBAY_CONDITION_WECHAT_SCORE.get(legacy)
    matched = re.search(r"\d+(?:\.\d+)?", text)
    if matched is None:
        return None
    try:
        value = float(matched.group())
    except ValueError:
        return None
    if "新" in text and 10 < value <= 100:
        # 「95新」「99成新」→ 9.5 / 9.9
        value = value / 10
    if not 0 <= value <= 10:
        return None
    return round(value, 2)


def _normalize_wechat_mp_specs(raw: Any) -> list[dict[str, str]]:
    """小程序规格参数规范化：仅保留 label/value 均有值的项，按 label 去重，最多 30 条。"""
    entries: list[dict[str, str]] = []
    if not isinstance(raw, list):
        return entries
    for item in raw:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()[:64]
        value = str(item.get("value") or "").strip()[:512]
        if label and value and not any(entry["label"] == label for entry in entries):
            entries.append({"label": label, "value": value})
    return entries[:30]


def _format_wechat_mp_condition(value: Any) -> str:
    """0-10 成色分 → 选项文本（如 9.5 / 9.0）；非数字原样截断保留。"""
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    try:
        score = float(text)
    except (TypeError, ValueError):
        return text[:16]
    if 0 <= score <= 10:
        return f"{score:.1f}"
    return text[:16]


def _first_wechat_mp_text(*values: Any) -> str:
    for value in values:
        if value in (None, ""):
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _wechat_mp_field_value(extra: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """优先返回 ``fields`` 中显式传入的值（含空值，表示清空），否则回退默认值。"""
    for key in keys:
        if key in extra:
            return extra[key]
    return default


def build_wechat_mp_listing_payload(
    sku: ProductSku,
    product: Product,
    *,
    price_cents: int,
    stock: int,
    title: str | None = None,
    fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """小程序开放接口商品同步载荷（POST /open/products/sync）。

    - ``externalId`` 为幂等键（SKU 编码），价格单位为分，``status=listed`` 即挂售上架
    - 品牌必填：小程序按品牌名称匹配本店品牌，商品未维护品牌时直接失败
    - 类目以 ``categoryLabel`` 自由文本下发，``categoryId`` 由适配器按名称解析
    - 图片仅接受 https 公网地址，小程序侧会下载后转存到自己的存储
    - ``fields`` 中显式传入的属性键优先于商品资料 / 已保存属性（修改信息时提交表单改动）
    """
    from app.models.entities import ProductBrand, ProductCategory

    extra = dict(fields or {})
    brand = db.session.get(ProductBrand, product.brand_id) if product.brand_id else None
    brand_name = str(brand.name or "").strip() if brand is not None else ""
    if not brand_name:
        brand_name = _first_wechat_mp_text(extra.get("brandName"), extra.get("brand_name"))[:128]
    if not brand_name:
        raise PublishingError("小程序挂售需要商品品牌（小程序按品牌名称精确匹配，请先完善商品品牌）")
    price = int(price_cents or 0)
    if price <= 0:
        raise PublishingError("小程序挂售价格须大于 0")

    payload: dict[str, Any] = {
        "externalId": sku.sku_code,
        "skuCode": sku.sku_code,
        "title": str(title or product.title).strip()[:255] or product.title[:255],
        "brandName": brand_name[:128],
        "price": price,
        "stock": max(0, int(stock)),
        "status": "listed",
    }
    category_label = ""
    if product.category_id:
        category = db.session.get(ProductCategory, product.category_id)
        if category is not None and str(category.name or "").strip():
            category_label = str(category.name).strip()
    if not category_label:
        category_label = _first_wechat_mp_text(
            extra.get("categoryLabel"), extra.get("category_name"), extra.get("categoryName")
        )
    if category_label:
        payload["categoryLabel"] = category_label[:128]
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    specs_raw = _wechat_mp_field_value(extra, "specs", default=attrs.get("wechat_mp_specs"))
    spec_entries = _normalize_wechat_mp_specs(specs_raw)
    spec_defaults = {entry["label"]: entry["value"] for entry in spec_entries}
    for target, value, keys, limit in (
        # 小程序详情页顶部卡片展示材质 / 尺寸：默认优先取规格参数里的中文值，
        # 避免 AI 识别建档的英文商品资料（如 Leather / Medium）直接展示给买家
        ("material", spec_defaults.get("材质") or product.material, ("material",), 128),
        ("size", spec_defaults.get("尺寸") or product.specification, ("size",), 128),
        ("defects", product.defects, ("defects",), 1000),
    ):
        raw = _wechat_mp_field_value(extra, *keys, default=value)
        text = str(raw or "").strip()
        if text:
            payload[target] = text[:limit]

    for target, keys, fallback in (
        ("accessories", ("accessories",), attrs.get("accessories")),
        ("careNote", ("careNote", "care_note"), attrs.get("care_note")),
    ):
        raw = _wechat_mp_field_value(extra, *keys, default=fallback)
        text = str(raw or "").strip()
        if text:
            payload[target] = text[:1000]
    if spec_entries:
        payload["specs"] = spec_entries
    auth_raw = _wechat_mp_field_value(extra, "authenticated", default=attrs.get("authenticated"))
    if isinstance(auth_raw, bool):
        payload["authenticated"] = auth_raw
    series_raw = _wechat_mp_field_value(
        extra, "seriesId", "series_id", default=attrs.get("wechat_mp_series_id")
    )
    series_id = str(series_raw or "").strip()
    if series_id:
        payload["seriesId"] = series_id[:64]
    mp_category_raw = _wechat_mp_field_value(
        extra, "categoryId", "category_id", default=attrs.get("wechat_mp_category_id")
    )
    mp_category_id = str(mp_category_raw or "").strip()
    if mp_category_id:
        # 采购单手动关联的小程序类目优先，适配器不再按类目名覆盖
        payload["categoryId"] = mp_category_id[:64]

    if "condition" in extra:
        raw_condition = str(extra.get("condition") or "").strip()
        condition = _wechat_mp_condition(product, raw_condition) if raw_condition else None
    else:
        condition = _wechat_mp_condition(product)
    if condition is not None:
        payload["condition"] = condition

    override_images: list[str] = []
    raw_images = extra.get("images")
    if isinstance(raw_images, list):
        for item in raw_images:
            if isinstance(item, dict):
                url = str(item.get("src") or item.get("url") or "").strip()
            else:
                url = str(item or "").strip()
            if url.startswith("https://") and url not in override_images:
                override_images.append(url)
    images = override_images[:_WECHAT_MP_MAX_IMAGES] if override_images else _wechat_mp_image_urls(product)
    cover_override = str(extra.get("cover") or "").strip()
    if cover_override.startswith("https://"):
        images = [cover_override, *[url for url in images if url != cover_override]][:_WECHAT_MP_MAX_IMAGES]
    if images:
        payload["cover"] = images[0]
        # cover 是独立封面字段；商品图分组从 images 的 appearance 标签读取。
        payload["images"] = [
            {"src": url, "tag": "appearance" if index == 0 else "detail"}
            for index, url in enumerate(images)
        ]

    return payload


_WECHAT_MP_EDITABLE_REMOTE = frozenset({"active", "inactive", "delisted", "listed"})


def _wechat_mp_listing_fields(
    listing: PlatformProduct, product: Product | None = None
) -> dict[str, Any]:
    """小程序刊登可编辑字段快照（修改信息表单回填，含完整商品属性）。

    优先读取上次修改保存的 ``meta["wechat_mp"]``，其次回退到挂售载荷 ``meta`` 顶层，
    最后回退到商品资料 / 属性，兼容修改功能上线前发布的旧记录。
    """
    meta = listing.payload if isinstance(listing.payload, dict) else {}
    saved = meta.get("wechat_mp") if isinstance(meta.get("wechat_mp"), dict) else {}
    attrs = (
        product.attributes
        if product is not None and isinstance(product.attributes, dict)
        else {}
    )
    raw_images = saved.get("images") if isinstance(saved.get("images"), list) else meta.get("images")
    images: list[str] = []
    if isinstance(raw_images, list):
        for item in raw_images:
            if isinstance(item, dict):
                url = str(item.get("src") or item.get("url") or "").strip()
            else:
                url = str(item or "").strip()
            if url.startswith("https://") and url not in images:
                images.append(url)
    cover = str(saved.get("cover") or meta.get("cover") or "").strip()
    if cover.startswith("https://") and cover not in images:
        images.insert(0, cover)
    if not cover and images:
        cover = images[0]
    price_raw = saved.get("price")
    if price_raw in (None, ""):
        price_raw = str(listing.price) if listing.price is not None else ""

    def _pick(*keys: str) -> Any:
        for source in (saved, meta):
            for key in keys:
                if key in source:
                    return source.get(key)
        return None

    def _has(*keys: str) -> bool:
        return any(key in saved for key in keys) or any(key in meta for key in keys)

    brand_id_raw = _pick("brand_id", "brandId")
    if brand_id_raw in (None, "") and product is not None:
        brand_id_raw = product.brand_id
    try:
        brand_id = int(brand_id_raw) if brand_id_raw not in (None, "") else None
    except (TypeError, ValueError):
        brand_id = None

    condition = ""
    if "condition" in saved:
        condition = _format_wechat_mp_condition(saved.get("condition"))
    elif "condition" in meta:
        condition = _format_wechat_mp_condition(meta.get("condition"))
    elif product is not None:
        score = _wechat_mp_condition(product, attrs.get("wechat_mp_condition"))
        condition = _format_wechat_mp_condition(score) if score is not None else ""

    specs_raw = _pick("specs") if _has("specs") else attrs.get("wechat_mp_specs")
    specs = _normalize_wechat_mp_specs(specs_raw)
    spec_defaults = {entry["label"]: entry["value"] for entry in specs}
    material = (
        _first_wechat_mp_text(_pick("material"))
        if _has("material")
        else _first_wechat_mp_text(
            spec_defaults.get("材质"), product.material if product is not None else ""
        )
    )
    size = (
        _first_wechat_mp_text(_pick("size"))
        if _has("size")
        else _first_wechat_mp_text(
            spec_defaults.get("尺寸"), product.specification if product is not None else ""
        )
    )
    defects = (
        _first_wechat_mp_text(_pick("defects"))
        if _has("defects")
        else _first_wechat_mp_text(product.defects if product is not None else "")
    )
    accessories = (
        _first_wechat_mp_text(_pick("accessories"))
        if _has("accessories")
        else _first_wechat_mp_text(attrs.get("accessories"))
    )
    care_note = (
        _first_wechat_mp_text(_pick("care_note", "careNote"))
        if _has("care_note", "careNote")
        else _first_wechat_mp_text(attrs.get("care_note"))
    )
    series_id = (
        _first_wechat_mp_text(_pick("series_id", "seriesId"))
        if _has("series_id", "seriesId")
        else _first_wechat_mp_text(attrs.get("wechat_mp_series_id"))
    )
    series_name = (
        _first_wechat_mp_text(_pick("series_name", "seriesName"))
        if _has("series_name", "seriesName")
        else _first_wechat_mp_text(attrs.get("wechat_mp_series_name"))
    )
    category_id = (
        _first_wechat_mp_text(_pick("category_id", "categoryId"))
        if _has("category_id", "categoryId")
        else _first_wechat_mp_text(attrs.get("wechat_mp_category_id"))
    )
    category_name = (
        _first_wechat_mp_text(_pick("category_name", "categoryLabel", "categoryName"))
        if _has("category_name", "categoryLabel", "categoryName")
        else _first_wechat_mp_text(attrs.get("wechat_mp_category_name"))
    )
    auth_raw = _pick("authenticated") if _has("authenticated") else attrs.get("authenticated")
    authenticated = auth_raw if isinstance(auth_raw, bool) else None

    return {
        "title": str(saved.get("title") or meta.get("title") or listing.title or "").strip(),
        "price": str(price_raw),
        "cover": cover,
        "images": images,
        "brand_id": brand_id,
        "brand_name": _first_wechat_mp_text(_pick("brand_name", "brandName")),
        "category_id": category_id,
        "category_name": category_name,
        "series_id": series_id,
        "series_name": series_name,
        "condition": condition,
        "specs": specs,
        "accessories": accessories,
        "care_note": care_note,
        "defects": defects,
        "material": material,
        "size": size,
        "authenticated": authenticated,
    }


def _wechat_mp_listing_editable(listing: PlatformProduct) -> tuple[bool, str]:
    """小程序刊登可编辑判定：在售或已下架状态允许修改信息。"""
    remote = str(listing.remote_status or "").lower()
    if remote in _WECHAT_MP_EDITABLE_REMOTE:
        return True, "已下架" if remote in {"inactive", "delisted"} else "在售"
    return False, ""


def _wechat_mp_listing_update_payload(
    listing: PlatformProduct,
    sku: ProductSku,
    product: Product,
    incoming_fields: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Decimal]:
    """构造小程序商品修改载荷：保留商品上下架状态，更新标题/售价/图片/商品属性。"""
    from app.services.inventory import available_for_sku

    current = _wechat_mp_listing_fields(listing, product)
    incoming = dict(incoming_fields or {})
    title = str(incoming.get("title") if incoming.get("title") not in (None, "") else current.get("title") or product.title or "").strip()
    if not title:
        raise PublishingError("请填写挂售标题")
    title = title[:255]
    price_raw = incoming.get("price") if incoming.get("price") not in (None, "") else current.get("price")
    try:
        price = Decimal(str(price_raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (ArithmeticError, ValueError):
        raise PublishingError("价格格式无效") from None
    if not price.is_finite() or price <= 0:
        raise PublishingError("小程序挂售价格须大于 0")

    if isinstance(incoming.get("images"), list):
        images: list[str] = []
        for entry in incoming["images"]:
            if isinstance(entry, dict):
                url = str(entry.get("src") or entry.get("url") or "").strip()
            else:
                url = str(entry or "").strip()
            if not url:
                continue
            if not url.startswith("https://"):
                raise PublishingError("商品图须为 https:// 开头")
            if url not in images:
                images.append(url)
    else:
        images = list(current.get("images") or [])

    cover_in = str(incoming.get("cover") or "").strip()
    cover = cover_in or str(current.get("cover") or "").strip()
    if not cover and images:
        cover = images[0]
    if not cover:
        raise PublishingError("请设置主图")
    if not cover.startswith("https://"):
        raise PublishingError("主图须为 https:// 开头")
    ordered_images: list[str] = []
    for url in [cover, *images]:
        if url and url not in ordered_images:
            ordered_images.append(url)
    if len(ordered_images) > _WECHAT_MP_MAX_IMAGES:
        raise PublishingError(f"商品图最多 {_WECHAT_MP_MAX_IMAGES} 张")

    def _merged_text(keys: tuple[str, ...], current_key: str, limit: int) -> str:
        for key in keys:
            if key in incoming:
                return str(incoming.get(key) or "").strip()[:limit]
        return str(current.get(current_key) or "").strip()[:limit]

    material = _merged_text(("material",), "material", 128)
    size = _merged_text(("size",), "size", 128)
    defects = _merged_text(("defects",), "defects", 1000)
    accessories = _merged_text(("accessories",), "accessories", 1000)
    care_note = _merged_text(("care_note", "careNote"), "care_note", 1000)
    series_id = _merged_text(("series_id", "seriesId"), "series_id", 64)
    series_name = _merged_text(("series_name", "seriesName"), "series_name", 128)
    category_id = _merged_text(("category_id", "categoryId"), "category_id", 64)
    category_name = _merged_text(
        ("category_name", "categoryLabel", "categoryName"), "category_name", 128
    )
    condition = _merged_text(("condition",), "condition", 16)
    if condition and _wechat_mp_condition(product, condition) is None:
        raise PublishingError("成色等级格式无效，请选择 9.8 / 9.5 / 9.0 / 8.5")
    if "specs" in incoming:
        specs = _normalize_wechat_mp_specs(incoming.get("specs"))
    else:
        specs = _normalize_wechat_mp_specs(current.get("specs"))
    if "authenticated" in incoming:
        auth_raw = incoming.get("authenticated")
    else:
        auth_raw = current.get("authenticated")
    authenticated = auth_raw if isinstance(auth_raw, bool) else None

    payload = build_wechat_mp_listing_payload(
        sku,
        product,
        price_cents=_yuan_to_cents(price),
        stock=max(0, available_for_sku(sku.id)),
        title=title,
        fields={
            "cover": cover,
            "images": ordered_images,
            "material": material,
            "size": size,
            "defects": defects,
            "accessories": accessories,
            "careNote": care_note,
            "specs": specs,
            "authenticated": authenticated,
            "seriesId": series_id,
            "categoryId": category_id,
            "categoryLabel": category_name,
            "condition": condition,
        },
    )
    external = str(listing.external_listing_id or "").strip() or sku.sku_code
    payload["externalId"] = external
    # 修改信息不改变商品上下架状态：省略 status，由小程序保留当前状态
    payload.pop("status", None)
    payload_images = [
        str(item.get("src") or "").strip()
        for item in (payload.get("images") or [])
        if isinstance(item, dict) and str(item.get("src") or "").strip()
    ]
    payload_specs = payload.get("specs") if isinstance(payload.get("specs"), list) else []
    snapshot = {
        "title": str(payload.get("title") or title),
        "price": str(price),
        "cover": str(payload.get("cover") or cover),
        "images": payload_images or ordered_images,
        "brand_id": product.brand_id if product is not None else None,
        "brand_name": str(payload.get("brandName") or ""),
        "category_id": str(payload.get("categoryId") or ""),
        "category_name": str(payload.get("categoryLabel") or ""),
        "series_id": str(payload.get("seriesId") or ""),
        "series_name": series_name if payload.get("seriesId") else "",
        "condition": (
            _format_wechat_mp_condition(payload.get("condition")) if "condition" in payload else ""
        ),
        "specs": payload_specs,
        "accessories": str(payload.get("accessories") or ""),
        "care_note": str(payload.get("careNote") or ""),
        "defects": str(payload.get("defects") or ""),
        "material": str(payload.get("material") or ""),
        "size": str(payload.get("size") or ""),
        "authenticated": (
            payload.get("authenticated") if isinstance(payload.get("authenticated"), bool) else None
        ),
    }
    return snapshot, payload, price


def _goods_sn_for_sku(sku: ProductSku, override: str | None = None) -> str:
    candidate = (override or sku.sku_code or f"ERP{sku.id}").strip()
    if len(candidate) < 5:
        candidate = f"ERP{sku.id:0>5}"
    return candidate[:128]


def _auto_fen95_brand_id(product_brand_id: int) -> int | None:
    """按商品品牌名匹配 95分 品牌 ID；仅在唯一匹配时自动使用。"""
    from app.models.entities import ProductBrand

    brand = db.session.get(ProductBrand, product_brand_id)
    if brand is None or not brand.name:
        return None
    if brand.fen95_brand_id is not None:
        return brand.fen95_brand_id
    from app.services.fen95_base_data import guess_fen95_brand_ids

    matched = guess_fen95_brand_ids(brand.name)
    return matched[0] if len(matched) == 1 else None


def _fen95_category_remote_ids(product: Product) -> tuple[int | None, int | None]:
    """商品本地类目（code=fen95-<id>）→ (一级类目 ID, 二级类目 ID)。"""
    from app.models.entities import ProductCategory

    if not product.category_id:
        return None, None
    category = db.session.get(ProductCategory, product.category_id)
    if category is None:
        return None, None

    def _remote(cat: ProductCategory | None) -> int | None:
        if cat is None:
            return None
        code = str(cat.code or "")
        if code.startswith("fen95-"):
            try:
                return int(code[6:])
            except ValueError:
                return None
        return None

    if category.parent_id:
        parent = db.session.get(ProductCategory, category.parent_id)
        return _remote(parent), _remote(category)
    return _remote(category), None


def _fen95_price_ending_nine(price_yuan: int) -> int:
    """95分 挂售价格必须以 9 结尾；非 9 结尾时向下调整为不超过原价的最近 xx9。"""
    value = int(price_yuan or 0)
    if value <= 0:
        raise PublishingError("95分上架价格须大于 0")
    return max(value - ((value + 1) % 10), 9)


# 95分 公共属性（挂售接口固定字段，不随类目变化）文本长度上限
FEN95_PUBLIC_TEXT_LIMITS: dict[str, int] = {"size": 128, "parts": 32, "code": 64, "remark": 64, "flaw_desc": 64}
# 适合人群：1通用 2男 3女 4儿童 5婴童 6中童 7大童
FEN95_FIT_IDS = frozenset({1, 2, 3, 4, 5, 6, 7})
FEN95_PUBLIC_KEYS: tuple[str, ...] = (*FEN95_PUBLIC_TEXT_LIMITS, "quality", "flaw_imgs", "fit_id", "support_bargain")


def clean_fen95_public(raw: Any) -> dict[str, Any]:
    """规范化 95分 公共属性（成色/尺码/配件/货号/备注/瑕疵/适合人群/还价），非法值直接丢弃。"""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for key, limit in FEN95_PUBLIC_TEXT_LIMITS.items():
        value = raw.get(key)
        if value in (None, ""):
            continue
        text = str(value).strip()
        if text:
            cleaned[key] = text[:limit]
    for key, allowed in (("quality", None), ("fit_id", FEN95_FIT_IDS), ("support_bargain", frozenset({0, 1}))):
        value = raw.get(key)
        if value in (None, ""):
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if allowed is not None and number not in allowed:
            continue
        cleaned[key] = number
    flaw_imgs = raw.get("flaw_imgs")
    if isinstance(flaw_imgs, list):
        urls = [str(url).strip() for url in flaw_imgs if str(url).strip().startswith("https://")]
        if urls:
            cleaned["flaw_imgs"] = list(dict.fromkeys(urls))[:15]
    return cleaned


def fen95_public_from_publish(publish: Any) -> dict[str, Any]:
    """从 attributes.fen95_publish 取出公共属性（不含类目属性 properties）。"""
    if not isinstance(publish, dict):
        return {}
    return {key: publish[key] for key in FEN95_PUBLIC_KEYS if publish.get(key) not in (None, "", [])}


def _fen95_auto_code() -> str:
    """95分货号自动生成（N 开头：N + 日期 + 6 位随机数字），未填写时兜底。"""
    return f"N{date.today():%Y%m%d}{secrets.randbelow(1_000_000):06d}"


def _fen95_property_list(raw: Any) -> list[dict[str, Any]]:
    """规范化 95分 property_list：[{id, name, property_type, value}]。"""
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            property_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        name = str(item.get("name") or "").strip()
        value = str(item.get("value") or "").strip()
        if not name or not value:
            continue
        try:
            property_type = int(item.get("property_type") or 0)
        except (TypeError, ValueError):
            property_type = 0
        cleaned.append(
            {"id": property_id, "name": name[:32], "property_type": property_type, "value": value[:128]}
        )
    return cleaned


def _fen95_flaw_images(fields: dict[str, Any], product: Product) -> list[str]:
    raw = fields.get("flaw_imgs")
    if not isinstance(raw, list) or not raw:
        attrs = product.attributes if isinstance(product.attributes, dict) else {}
        source_detail = attrs.get("source_detail") if isinstance(attrs.get("source_detail"), dict) else {}
        raw = attrs.get("flaw_image_urls") or source_detail.get("flaw_images") or []
    urls: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                text = str(item.get("image_url") or item.get("url") or "").strip()
            else:
                text = str(item or "").strip()
            if text.startswith("https://") and text not in urls:
                urls.append(text)
    return urls[:15]


def build_fen95_listing_payload(
    sku: ProductSku,
    product: Product,
    *,
    price_yuan: int,
    fen95_fields: dict[str, Any] | None = None,
    account_id: int | None = None,
) -> dict[str, Any]:
    from app.services.fen95_base_data import (
        QUALITY_BIZ_LINES,
        fen95_category_biz_line,
        fen95_quality_ids,
        match_quality_from_condition,
    )

    fields = dict(fen95_fields or {})
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    sku_attrs = sku.attributes if isinstance(sku.attributes, dict) else {}
    images = fields.get("general_imgs")
    if not isinstance(images, list) or not images:
        images = _https_image_urls(product)
    images = [str(url).strip() for url in images if str(url).strip().startswith("https://")][:15]
    first_img = str(fields.get("first_img") or (images[0] if images else "")).strip()
    if not first_img.startswith("https://") or len(images) < 2:
        raise PublishingError("95分上架需要至少 2 张 https 商品图（first_img / general_imgs）")
    brand_id = fields.get("brand_id")
    if brand_id in (None, "") and product.brand_id:
        brand_id = _auto_fen95_brand_id(product.brand_id)
    l1_category_id = fields.get("l1_category_id")
    l2_category_id = fields.get("l2_category_id")
    if l1_category_id in (None, "") or l2_category_id in (None, ""):
        auto_l1, auto_l2 = _fen95_category_remote_ids(product)
        if l1_category_id in (None, ""):
            l1_category_id = auto_l1
        if l2_category_id in (None, "") and auto_l2 is not None:
            l2_category_id = auto_l2
    if brand_id in (None, ""):
        raise PublishingError("95分上架需要 brand_id（商品未匹配 95分 品牌时请在 fen95 字段中传入）")
    if l1_category_id in (None, ""):
        raise PublishingError("95分上架需要 l1_category_id（请在商品上维护 95分 类目或在 fen95 字段中传入）")

    biz_line = fen95_category_biz_line(int(l1_category_id))
    quality = fields.get("quality")
    if quality in (None, ""):
        condition = (
            fields.get("condition")
            or getattr(product, "condition_grade", None)  # 采购建档成色存产品列
            or attrs.get("condition_grade")
            or sku_attrs.get("condition_grade")
            or attrs.get("condition")
            or sku_attrs.get("condition")
        )
        quality = match_quality_from_condition(biz_line, condition)
    if quality in (None, ""):
        raise PublishingError("95分上架需要成色 quality（可在 fen95 字段传入，或维护商品成色 condition_grade）")
    quality = int(quality)
    if account_id and biz_line:
        allowed = fen95_quality_ids(account_id, biz_line)
        if allowed and quality not in allowed:
            raise PublishingError(
                f"成色 {quality} 不属于「{QUALITY_BIZ_LINES.get(biz_line, biz_line)}」业务线可选成色：{sorted(allowed)}"
            )

    goods_sn = _goods_sn_for_sku(sku, str(fields.get("goods_sn") or "").strip() or None)
    payload: dict[str, Any] = {
        "goods_sn": goods_sn,
        "title": str(fields.get("title") or product.title)[:128],
        "brand_id": int(brand_id),
        "l1_category_id": int(l1_category_id),
        "first_img": first_img[:256],
        "general_imgs": images,
        "quality": quality,
        "price": _fen95_price_ending_nine(price_yuan),
        # 未设置时默认不开启还价（仅显式 1/true 才开启）
        "support_bargain": 1 if str(fields.get("support_bargain", 0)).strip().lower() in ("1", "true") else 0,
    }
    if l2_category_id not in (None, ""):
        payload["l2_category_id"] = int(l2_category_id)
    limits = {"size": 128, "parts": 32, "code": 64, "remark": 64, "flaw_desc": 64}
    for optional, limit in limits.items():
        if fields.get(optional):
            payload[optional] = str(fields[optional])[:limit]
    if not payload.get("code"):
        # 95分货号在平台侧为自动生成的 N 开头编号，本地为空时兜底生成
        payload["code"] = _fen95_auto_code()
    flaw_imgs = _fen95_flaw_images(fields, product)
    if flaw_imgs:
        payload["flaw_imgs"] = flaw_imgs
    if fields.get("fit_id") not in (None, ""):
        try:
            payload["fit_id"] = int(fields["fit_id"])
        except (TypeError, ValueError):
            raise PublishingError("fen95.fit_id 须为整数") from None
    property_list = _fen95_property_list(fields.get("property_list"))
    if property_list:
        payload["property_list"] = property_list
    return payload


def _ebay_listing_image_urls(product: Product, extra: dict[str, Any]) -> list[str]:
    urls = extra.get("image_urls")
    if isinstance(urls, list) and urls:
        cleaned = [str(url).strip() for url in urls if str(url).strip().startswith("https://")]
        if cleaned:
            return cleaned
    urls = _https_image_urls(product)
    if urls:
        return urls
    from flask import has_app_context, current_app

    if not has_app_context():
        return []
    public_base = str(current_app.config.get("PUBLIC_API_BASE_URL") or "").strip().rstrip("/")
    if not public_base or not current_app.config.get("EBAY_PUBLIC_PRODUCT_IMAGES", True):
        return []
    from sqlalchemy import select

    from app.models.entities import ProductImage

    image = db.session.scalar(
        select(ProductImage)
        .where(ProductImage.product_id == product.id)
        .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)
    )
    if image is None:
        return []
    from app.services.product_media_storage import public_image_url

    cos_url = public_image_url(image.object_key)
    if cos_url:
        return [cos_url]
    return [f"{public_base}/api/v1/public/product-images/{product.id}/primary.jpg"]


def _ebay_item_aspects(product: Product, extra: dict[str, Any]) -> dict[str, list[str]]:
    from app.adapters.ebay import contains_cjk
    from app.models.entities import ProductBrand

    aspects: dict[str, list[str]] = {}
    raw = extra.get("aspects")
    if isinstance(raw, dict):
        for key, value in raw.items():
            name = str(key or "").strip()
            if not name:
                continue
            if isinstance(value, list):
                values = [str(item).strip() for item in value if str(item).strip()]
            else:
                values = [str(value).strip()] if str(value).strip() else []
            if values:
                aspects[name] = values

    # Brand 只允许拉丁文本：剥离中文段（如「CHANEL | 香奈儿」→ CHANEL），避免中文进入 item specific
    brand_values = aspects.get("Brand")
    if brand_values:
        cleaned: list[str] = []
        for value in brand_values:
            if not contains_cjk(value):
                cleaned.append(value)
                continue
            parts = [part.strip() for part in re.split(r"[|｜/／、,，;；]+", value)]
            english = next((part for part in parts if part and not contains_cjk(part)), "")
            if not english:
                english = re.sub(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+", " ", value)
                english = re.sub(r"\s+", " ", english).strip(" |｜/／、,，;；")
            if english:
                cleaned.append(english)
        if cleaned:
            aspects["Brand"] = cleaned
        else:
            aspects.pop("Brand", None)

    brand = str(extra.get("brand") or extra.get("brand_name") or "").strip()
    if not brand and product.brand_id:
        row = db.session.get(ProductBrand, product.brand_id)
        if row and row.name:
            brand = str(row.name).strip()
    if not brand:
        attrs = product.attributes if isinstance(product.attributes, dict) else {}
        brand = str(attrs.get("brand_text") or "").strip()
    if brand and not contains_cjk(brand):
        aspects.setdefault("Brand", [brand])
    if not aspects.get("Brand"):
        title_en = str(extra.get("title_en") or "").strip()
        token = title_en.split()[0] if title_en else ""
        if token and not contains_cjk(token):
            aspects["Brand"] = [token]
    if not aspects.get("Brand"):
        raise PublishingError("eBay 刊登需要 Brand（请填写 ebay.brand 或绑定商品品牌）")
    return aspects


def _merge_ebay_fields(fields: dict[str, Any] | None, product: Product) -> dict[str, Any]:
    extra = dict(fields or {})
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    stored = attrs.get("ebay_publish")
    if isinstance(stored, dict):
        merged = dict(stored)
        merged.update(extra)
        extra = merged
    return extra


def _ebay_condition_description(product: Product, extra: dict[str, Any], condition: str) -> str | None:
    """瑕疵说明 → eBay Condition Description（仅二手/零件成色适用；中文用 AI 翻译为英文）。"""
    if condition not in EBAY_CONDITION_DESCRIPTION_ALLOWED:
        return None
    raw = extra.get("condition_description")
    text = str(raw if raw not in (None, "") else (getattr(product, "defects", None) or "")).strip()
    if not text:
        return None
    from app.adapters.ebay import contains_cjk
    from app.services.listing_description_template import strip_html_text

    if contains_cjk(text):
        try:
            from app.services.listing_translation import translate_texts

            text = translate_texts([text]).get(text) or ""
        except Exception:  # noqa: BLE001 - AI 未启用或翻译失败时不下发中文 conditionDescription
            logger.info("eBay Condition Description 翻译失败，已跳过下发", exc_info=True)
            text = ""
    text = strip_html_text(text).strip()
    return text[:1000] or None


def _ebay_category_from_mapping(product: Product, marketplace_id: str) -> dict[str, Any] | None:
    """本地类目映射表 → eBay 类目（本地类目映射在类目管理页维护）。"""
    if not product.category_id or not marketplace_id:
        return None
    try:
        from app.services.ebay_categories import mapped_ebay_category

        return mapped_ebay_category(product.category_id, marketplace_id)
    except Exception:  # noqa: BLE001 - 映射表不可用时退回店铺 config
        return None


def _validate_ebay_category(marketplace_id: str, category_id: str) -> None:
    """叶子类目校验：本地类目树已同步时强制校验，未同步时跳过（不阻断既有流程）。"""
    if not marketplace_id:
        return
    from app.services.ebay_categories import EbayCategoryError, validate_leaf_category

    try:
        validate_leaf_category(marketplace_id, category_id)
    except EbayCategoryError as exc:
        raise PublishingError(str(exc)) from exc


def _validate_ebay_required_aspects(
    marketplace_id: str, category_id: str, aspects: dict[str, list[str]]
) -> None:
    """用本地属性缓存校验必填 aspects（无缓存时跳过，由 adapter 远端补齐）。"""
    if not marketplace_id:
        return
    try:
        from app.adapters.ebay.adapter import _ASPECT_DEFAULTS
        from app.services.ebay_categories import cached_category_aspects

        rows = cached_category_aspects(marketplace_id, category_id)
    except Exception:  # noqa: BLE001
        return
    if not rows:
        return
    missing = [
        row["name"]
        for row in rows
        if row.get("required") and not aspects.get(row.get("name") or "") and not _ASPECT_DEFAULTS.get(row.get("name") or "")
    ]
    if missing:
        raise PublishingError("eBay 类目必填属性缺失：" + "、".join(missing) + "（请在挂售表单填写）")


def build_ebay_listing_payload(
    sku: ProductSku,
    product: Product,
    *,
    price: str | Decimal | float,
    fields: dict[str, Any] | None = None,
    quantity: int = 1,
    account_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from app.adapters.ebay import contains_cjk

    from app.services.listing_description_template import (
        EBAY_DESCRIPTION_HTML_LIMIT,
        compact_ebay_description,
        strip_html_text,
    )

    extra = _merge_ebay_fields(fields, product)
    config = dict(account_config or {})
    title_en = str(extra.get("title_en") or "").strip()
    description_html = str(extra.get("description_html") or "").strip()
    description_en = str(extra.get("description_en") or "").strip()
    if not description_en and description_html:
        description_en = description_html
    description_plain = strip_html_text(description_en)
    if len(title_en) < 5:
        raise PublishingError("eBay 标题须为英文且不少于 5 个字符")
    if contains_cjk(title_en):
        raise PublishingError("eBay 标题不能包含中文")
    if len(description_plain) < 20:
        raise PublishingError("eBay 描述须为英文且不少于 20 个字符")
    if contains_cjk(description_plain):
        raise PublishingError("eBay 描述不能包含中文")

    image_urls = _ebay_listing_image_urls(product, extra)
    if not image_urls:
        raise PublishingError(
            "eBay 上架需要至少 1 张 https 商品图（ebay.image_urls、商品 attributes，或配置 public_api_url 以使用公网主图）"
        )
    aspects = _ebay_item_aspects(product, extra)

    def _cfg(key: str) -> Any:
        for source in (extra, config):
            if isinstance(source, dict) and source.get(key) not in (None, ""):
                return source.get(key)
        return None

    marketplace_id = str(_cfg("marketplace_id") or "").strip()
    category_id = str(_cfg("category_id") or "").strip()
    if not category_id:
        mapped = _ebay_category_from_mapping(product, marketplace_id)
        if mapped:
            category_id = str(mapped.get("category_id") or "")
    if not category_id:
        raise PublishingError("eBay 上架需要 category_id（挂售表单选择、本地类目映射或店铺 config）")
    _validate_ebay_category(marketplace_id, category_id)
    _validate_ebay_required_aspects(marketplace_id, category_id, aspects)
    for policy_key in ("fulfillment_policy_id", "payment_policy_id", "return_policy_id"):
        if _cfg(policy_key) in (None, ""):
            raise PublishingError(f"eBay 上架需要 {policy_key}（店铺 config 或 ebay 字段）")

    condition = (
        resolve_ebay_condition(extra.get("condition"))
        or resolve_ebay_condition(getattr(product, "condition_grade", None))
        or resolve_ebay_condition(config.get("condition"))
        or "USED_EXCELLENT"
    )
    condition_description = _ebay_condition_description(product, extra, condition)

    return {
        "title_en": title_en[:80],
        "description_en": description_en[:5000],
        "description_html": (
            compact_ebay_description(description_html, EBAY_DESCRIPTION_HTML_LIMIT)
            if description_html
            else description_en[: EBAY_DESCRIPTION_HTML_LIMIT // 2]
        ),
        "price": str(price),
        "currency": str(extra.get("currency") or "USD"),
        "sku": sku.sku_code,
        "sku_id": sku.id,
        "externalId": sku.sku_code,
        "quantity": max(1, int(quantity)),
        "image_urls": image_urls[:12],
        "category_id": str(category_id),
        "fulfillment_policy_id": str(_cfg("fulfillment_policy_id")),
        "payment_policy_id": str(_cfg("payment_policy_id")),
        "return_policy_id": str(_cfg("return_policy_id")),
        "condition": condition,
        "condition_description": condition_description,
        "marketplace_id": marketplace_id or None,
        "merchant_location_key": _cfg("merchant_location_key"),
        "inventory_location": extra.get("inventory_location") or config.get("inventory_location"),
        "aspects": aspects,
    }


def create_pending_listings(items: list[dict], *, actor_id: int | None = None) -> list[dict]:
    """挂售任务入队前创建/更新占位记录（desired=publishing）。

    这样提交后挂售任务页可立即看到排队中的记录；异步任务执行时会复用同一条记录。
    """
    normalized: list[dict] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise PublishingError(f"第 {index + 1} 条数据格式无效")
        try:
            account_id = int(item.get("account_id"))
            sku_id = int(item.get("sku_id"))
        except (TypeError, ValueError):
            raise PublishingError(f"第 {index + 1} 条缺少有效的店铺或 SKU") from None
        account = db.session.get(PlatformAccount, account_id)
        if account is None or account.status != "enabled":
            raise PublishingError(f"第 {index + 1} 条：店铺不存在或未启用")
        sku = db.session.get(ProductSku, sku_id)
        if sku is None:
            raise PublishingError(f"第 {index + 1} 条：SKU 不存在")
        product = db.session.get(Product, sku.product_id)
        if product is None:
            raise PublishingError(f"第 {index + 1} 条：商品不存在")
        try:
            price = Decimal(str(item.get("price") or sku.sale_price or 0))
        except (ArithmeticError, ValueError):
            raise PublishingError(f"第 {index + 1} 条：价格无效") from None
        listing = db.session.scalar(
            select(PlatformProduct).where(
                PlatformProduct.account_id == account_id,
                PlatformProduct.sku_id == sku_id,
            )
        )
        if listing is None:
            db.session.add(
                PlatformProduct(
                    sku_id=sku_id,
                    account_id=account_id,
                    desired_status="publishing",
                    remote_status="publishing",
                    title=product.title,
                    price=price,
                    currency=sku.currency or "CNY",
                )
            )
        else:
            # 已有记录重挂时保留真实远端状态，仅标记期望状态为挂售中
            listing.desired_status = "publishing"
            listing.price = price
        normalized.append({**item, "account_id": account_id, "sku_id": sku_id})
    db.session.commit()
    return normalized


def publish_platform_product(
    account_id: int,
    sku_id: int,
    *,
    price: str | Decimal | float,
    platform_payload: dict[str, Any] | None = None,
    actor_id: int | None = None,
) -> PlatformProduct:
    account = db.session.get(PlatformAccount, account_id)
    if account is None or account.status != "enabled":
        raise PublishingError("店铺不存在或未启用")
    platform = db.session.get(Platform, account.platform_id)
    if platform is None:
        raise PublishingError("平台不存在")
    sku = db.session.get(ProductSku, sku_id)
    if sku is None:
        raise PublishingError("SKU 不存在")
    product = db.session.get(Product, sku.product_id)
    if product is None:
        raise PublishingError("商品不存在")
    from app.services.inventory import available_for_sku

    available = available_for_sku(sku.id)
    if available <= 0:
        raise PublishingError("可售库存不足，不能挂售")

    listing = db.session.scalar(
        select(PlatformProduct).where(PlatformProduct.account_id == account_id, PlatformProduct.sku_id == sku_id)
    )
    created = listing is None
    if listing is None:
        listing = PlatformProduct(
            sku_id=sku_id,
            account_id=account_id,
            desired_status="publishing",
            remote_status="unknown",
            title=product.title,
            price=Decimal(str(price or sku.sale_price or 0)),
            currency=sku.currency or "CNY",
        )
        db.session.add(listing)
    else:
        listing.desired_status = "publishing"
        listing.price = Decimal(str(price or listing.price or 0))

    adapter = get_adapter(platform.code)
    remote_body: dict[str, Any]
    if platform.code == "fen95":
        price_yuan = yuan_int(price or listing.price)
        payload_in = platform_payload if isinstance(platform_payload, dict) else {}
        fen95_fields = payload_in.get("fen95")
        if not isinstance(fen95_fields, dict):
            fen95_fields = {}
        if not fen95_fields:
            attrs = product.attributes if isinstance(product.attributes, dict) else {}
            if isinstance(attrs.get("fen95_publish"), dict):
                fen95_fields = dict(attrs["fen95_publish"])
        # 挂售表单填写的中文标题优先；95分 不使用商品详情（图文 HTML）
        title_in = str(payload_in.get("title") or "").strip()
        if title_in:
            fen95_fields.setdefault("title", title_in)
        remote_body = {
            "fen95": build_fen95_listing_payload(
                sku, product, price_yuan=price_yuan, fen95_fields=fen95_fields, account_id=account.id
            )
        }
    elif platform.code == "wechat_mp":
        payload_in = platform_payload if isinstance(platform_payload, dict) else {}
        title = str(payload_in.get("title") or product.title).strip()
        remote_body = build_wechat_mp_listing_payload(
            sku,
            product,
            price_cents=_yuan_to_cents(listing.price),
            stock=available,
            title=title,
            fields=payload_in,
        )
        listing.title = remote_body["title"]
    elif platform.code == "ebay":
        ebay_fields = (platform_payload or {}).get("ebay") if isinstance(platform_payload, dict) else {}
        if not isinstance(ebay_fields, dict):
            ebay_fields = {}
        account_config = account.config if isinstance(account.config, dict) else {}
        remote_body = build_ebay_listing_payload(
            sku,
            product,
            price=listing.price,
            fields=ebay_fields,
            quantity=available,
            account_config=account_config,
        )
        listing.title = remote_body["title_en"]
        listing.currency = remote_body.get("currency") or account.currency or "USD"
    elif platform.code == "hongbulin":
        payload_in = platform_payload if isinstance(platform_payload, dict) else {}
        title = str(payload_in.get("title") or product.title).strip()
        if not title:
            raise PublishingError("红布林挂售标题不能为空")
        remote_body = {
            "title": title,
            "price": str(listing.price),
            "sku": sku.sku_code,
            "externalId": sku.sku_code,
        }
        listing.title = title
    else:
        raise PublishingError(f"平台 {platform.code} 尚未接入自动挂售")

    db.session.flush()
    log = PlatformProductLog(
        platform_product_id=listing.id,
        action="publish",
        idempotency_key=f"publish:{account_id}:{sku_id}:{uuid4().hex}",
        result="running",
        actor_id=actor_id,
        started_at=utcnow(),
        request_snapshot=remote_body,
    )
    db.session.add(log)

    result = adapter.publish_product(account, remote_body)
    log.finished_at = utcnow()
    log.response_snapshot = result
    if not result.get("success"):
        listing.desired_status = "failed"
        listing.remote_status = "failed"
        log.result = "failed"
        log.error = str(result.get("message") or "发布失败")[:1000]
        # 先提交失败结果再发通知：通知写入异常不能把已记录的失败状态一起回滚
        _commit_publish_result(
            listing,
            log,
            listing_values={
                "desired_status": "failed",
                "remote_status": "failed",
                "title": listing.title,
                "price": listing.price,
                "currency": listing.currency,
            },
            log_values={
                "result": "failed",
                "error": log.error,
                "finished_at": log.finished_at,
                "response_snapshot": result,
            },
        )
        _notify_listing(
            "listing.publish_failed",
            f"{platform.name}上架失败：{product.title}",
            account=account,
            platform=platform,
            sku=sku,
            product=product,
            extra={"reason": log.error},
        )
        raise PublishingError(log.error or "发布失败")

    external_id = str(result.get("external_id") or "").strip() or None
    listing.external_listing_id = external_id
    inventory_sku = str(remote_body.get("sku") or remote_body.get("externalId") or "").strip() or external_id
    listing.external_sku = inventory_sku
    listing.desired_status = "active"
    listing.remote_status = normalize_remote_status(result.get("remote_status"))
    payload_meta = dict(remote_body) if isinstance(remote_body, dict) else {}
    result_data = result.get("data") if isinstance(result.get("data"), dict) else {}
    if platform.code == "ebay" and result_data:
        payload_meta["ebay_offer_id"] = result_data.get("offer_id") or external_id
        payload_meta["ebay_listing_id"] = result_data.get("listing_id")
        payload_meta["ebay_view_item_url"] = result_data.get("view_item_url")
    if platform.code == "fen95":
        # 提交成功后进入 95分 异步处理/内审窗口：清除旧审核结果并标记 pending，避免定时核对覆盖
        _fen95_mark_audit_pending(payload_meta, utcnow())
    listing.payload = payload_meta
    listing.last_synced_at = utcnow()
    log.result = "succeeded"
    listing.remote_stock = available
    # 先提交刊登结果再发通知：通知写入异常不能把已成功的刊登一起回滚（曾导致
    # eBay 已发布但本地记录停在 failed、丢失刊登 ID）
    _commit_publish_result(
        listing,
        log,
        listing_values={
            "external_listing_id": external_id,
            "external_sku": inventory_sku,
            "desired_status": "active",
            "remote_status": listing.remote_status,
            "payload": payload_meta,
            "last_synced_at": listing.last_synced_at,
            "remote_stock": available,
            "title": listing.title,
            "price": listing.price,
            "currency": listing.currency,
        },
        log_values={
            "result": "succeeded",
            "finished_at": log.finished_at,
            "response_snapshot": result,
        },
    )
    _notify_listing(
        "listing.published",
        f"{platform.name}上架成功：{product.title}",
        account=account,
        platform=platform,
        sku=sku,
        product=product,
        extra={"external_listing_id": external_id},
    )
    try:
        from app.services.inventory import push_sku_stock

        push_sku_stock(sku.id)
    except Exception:
        db.session.rollback()
    return listing


def unpublish_platform_product(listing_id: int, *, actor_id: int | None = None) -> PlatformProduct:
    listing = db.session.get(PlatformProduct, listing_id)
    if listing is None:
        raise PublishingError("刊登记录不存在")
    account = db.session.get(PlatformAccount, listing.account_id)
    platform = db.session.get(Platform, account.platform_id) if account else None
    if account is None or platform is None:
        raise PublishingError("店铺或平台无效")
    external_id = (listing.external_listing_id or "").strip()
    if not external_id:
        raise PublishingError("缺少平台刊登 ID，无法下架")
    if listing.desired_status == "inactive" and listing.remote_status == "inactive":
        return listing
    sku, product = _listing_sku_product(listing)
    listing_title = product.title if product is not None else f"刊登 #{listing.id}"

    adapter = get_adapter(platform.code)
    if platform.code == "ebay":
        payload_meta = listing.payload if isinstance(listing.payload, dict) else {}
        offer_id = external_id or str(payload_meta.get("ebay_offer_id") or "").strip()
        inventory_sku = (listing.external_sku or str(payload_meta.get("sku") or "")).strip()
        payload = {"offer_id": offer_id, "externalId": offer_id, "sku": inventory_sku}
    else:
        payload = {"goods_sn": external_id, "externalId": external_id}
    log = PlatformProductLog(
        platform_product_id=listing.id,
        action="unpublish",
        idempotency_key=f"unpublish:{listing.id}",
        result="running",
        actor_id=actor_id,
        started_at=utcnow(),
        request_snapshot=payload,
    )
    db.session.add(log)
    result = adapter.unpublish_product(account, payload)
    log.finished_at = utcnow()
    log.response_snapshot = result
    if not result.get("success"):
        log.result = "failed"
        log.error = str(result.get("message") or "下架失败")[:1000]
        _notify_listing(
            "listing.unpublish_failed",
            f"{platform.name}下架失败：{listing_title}",
            level="warning",
            account=account,
            platform=platform,
            sku=sku,
            product=product,
            extra={"reason": log.error},
        )
        db.session.commit()
        raise PublishingError(log.error or "下架失败")
    listing.desired_status = "inactive"
    listing.remote_status = "inactive"
    payload_meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
    changed = payload_meta.pop(_SYNC_STATE_KEY, None) is not None
    if platform.code == "fen95":
        # 已下架：清理提交中标记与旧审核结果，后续可修改商品信息并重新上架
        changed = payload_meta.pop(_FEN95_AUDIT_PENDING_KEY, None) is not None or changed
        changed = payload_meta.pop("fen95_audit", None) is not None or changed
    if changed:
        # 已下架的刊登不再需要「待同步」标记，重新挂售会使用最新资料
        listing.payload = payload_meta
    log.result = "succeeded"
    listing.last_synced_at = utcnow()
    _notify_listing(
        "listing.unpublished",
        f"{platform.name}下架成功：{listing_title}",
        account=account,
        platform=platform,
        sku=sku,
        product=product,
    )
    db.session.commit()
    return listing


_FEN95_EDITABLE_REMOTE = {"inactive", "delisted"}
# 95分提交/修改后进入「待上架」审核（约 24 小时）：期间定时核对不得覆盖本地状态
_FEN95_AUDIT_PENDING_KEY = "fen95_audit_pending_at"
_FEN95_AUDIT_PENDING_TTL = timedelta(hours=24)


def _fen95_mark_audit_pending(meta: dict[str, Any], now: datetime) -> None:
    """提交成功：清除旧审核结果与远端状态快照，并记录异步处理/内审开始时间。"""
    meta.pop("fen95_audit", None)
    meta.pop("fen95_remote_status", None)
    meta[_FEN95_AUDIT_PENDING_KEY] = now.isoformat()


def _fen95_audit_pending_at(meta: dict[str, Any]) -> datetime | None:
    raw = meta.get(_FEN95_AUDIT_PENDING_KEY)
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    if value.tzinfo is not None:
        value = value.replace(tzinfo=None)
    return value


_FEN95_UPDATE_FIELDS = (
    "goods_sn",
    "title",
    "brand_id",
    "l1_category_id",
    "l2_category_id",
    "first_img",
    "general_imgs",
    "quality",
    "price",
    "size",
    "parts",
    "code",
    "remark",
    "flaw_imgs",
    "flaw_desc",
    "fit_id",
    "support_bargain",
    "property_list",
)


def _fen95_listing_editable(listing: PlatformProduct) -> tuple[bool, str]:
    """95分审核模式可编辑判定：【已下架】或【审核中退回修改】。"""
    if listing.remote_status in _FEN95_EDITABLE_REMOTE:
        return True, "已下架"
    meta = listing.payload if isinstance(listing.payload, dict) else {}
    audit = meta.get("fen95_audit") if isinstance(meta.get("fen95_audit"), dict) else {}
    if listing.remote_status == "failed" and str(audit.get("status") or "") == "3":
        return True, "审核中退回修改"
    return False, ""


def _fen95_listing_update_payload(
    listing: PlatformProduct,
    account: PlatformAccount,
    sku: ProductSku,
    product: Product,
    *,
    incoming_fields: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """构造 95分 updateOrderGoods 请求（修改商品信息与已下架重新上架共用）。

    返回 (合并后的 fen95 字段快照, 完整上架 payload, updateOrderGoods body)。
    """
    meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
    fen95_fields = dict(meta.get("fen95") or {}) if isinstance(meta.get("fen95"), dict) else {}
    for key, value in (incoming_fields or {}).items():
        if value in (None, "", []):
            continue
        fen95_fields[key] = value
    # 价格：未传入时沿用最近一次挂售价（单位元，必须以 9 结尾由构建器自动调整）
    try:
        price_yuan = int(fen95_fields.get("price") or yuan_int(listing.price))
    except (TypeError, ValueError):
        raise PublishingError("价格须为整数（单位元）") from None

    payload = build_fen95_listing_payload(
        sku, product, price_yuan=price_yuan, fen95_fields=fen95_fields, account_id=account.id
    )
    payload["goods_sn"] = str(listing.external_listing_id or payload.get("goods_sn") or "").strip()
    if not payload["goods_sn"]:
        raise PublishingError("刊登记录缺少 95分 商品编号 goods_sn")
    if payload.get("l2_category_id") in (None, ""):
        # updateOrderGoods 平台强制要求二级类目（实测报「必须提供二级类目id」）
        raise PublishingError("修改商品信息需要 l2_category_id（95分两级类目，可在 fen95 字段传入）")
    update_payload = {key: payload[key] for key in _FEN95_UPDATE_FIELDS if key in payload}
    return fen95_fields, payload, update_payload


def update_platform_product_info(
    listing_id: int,
    fields: dict[str, Any] | None,
    *,
    actor_id: int | None = None,
) -> PlatformProduct:
    """审核模式修改商品信息（95分 updateOrderGoods）：提交后商品重新进入内审。

    仅【已下架】（商品已下架且订单已关闭）或【审核中退回修改】
    （商品待审核、订单出售中、已缴纳保证金）状态允许修改；正常在售商品会被拒绝。
    """
    listing = db.session.get(PlatformProduct, listing_id)
    if listing is None:
        raise PublishingError("刊登记录不存在")
    account = db.session.get(PlatformAccount, listing.account_id)
    platform = db.session.get(Platform, account.platform_id) if account is not None else None
    if account is None or platform is None or account.status != "enabled":
        raise PublishingError("店铺未启用，无法修改商品信息")
    if platform.code not in ("fen95", "wechat_mp"):
        raise PublishingError("当前平台暂不支持在线修改商品信息")
    if platform.code == "fen95":
        editable, _label = _fen95_listing_editable(listing)
        if not editable:
            raise PublishingError("仅「已下架」或「审核中退回修改」状态的商品可修改信息")
    else:
        editable, _label = _wechat_mp_listing_editable(listing)
        if not editable:
            raise PublishingError("仅「在售」或「已下架」状态的小程序商品可修改信息")
    sku = db.session.get(ProductSku, listing.sku_id)
    product = db.session.get(Product, sku.product_id) if sku is not None else None
    if sku is None or product is None:
        raise PublishingError("刊登记录缺少商品信息")

    meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
    if platform.code == "wechat_mp":
        snapshot, update_payload, price = _wechat_mp_listing_update_payload(
            listing,
            sku,
            product,
            incoming_fields=fields if isinstance(fields, dict) else None,
        )
        adapter = get_adapter(platform.code)
        result = adapter.update_product(account, update_payload)
        now = utcnow()
        log = PlatformProductLog(
            platform_product_id=listing.id,
            action="update_product",
            idempotency_key=f"update-product:{listing.id}:{uuid4().hex}",
            result="succeeded" if result.get("success") else "failed",
            actor_id=actor_id,
            error=None if result.get("success") else str(result.get("message") or "修改商品信息失败")[:1000],
            request_snapshot=update_payload,
            response_snapshot=result if isinstance(result, dict) else {"message": str(result)},
            started_at=now,
            finished_at=now,
        )
        db.session.add(log)
        if not result.get("success"):
            db.session.commit()
            raise PublishingError(log.error or "修改商品信息失败")

        meta["wechat_mp"] = snapshot
        meta["title"] = snapshot["title"]
        meta["price"] = _yuan_to_cents(price)
        meta["cover"] = snapshot["cover"]
        meta["images"] = [
            {"src": url, "tag": "appearance" if index == 0 else "detail"}
            for index, url in enumerate(snapshot["images"])
        ]
        # 同步旧版载荷顶层字段，便于列表 / 回填优先读到最新属性；已清空的字段移除
        for legacy_key in (
            "brandName",
            "categoryLabel",
            "categoryId",
            "seriesId",
            "condition",
            "material",
            "size",
            "defects",
            "accessories",
            "careNote",
            "specs",
            "authenticated",
        ):
            if legacy_key in update_payload:
                meta[legacy_key] = update_payload[legacy_key]
            else:
                meta.pop(legacy_key, None)
        meta.pop(_SYNC_STATE_KEY, None)
        listing.payload = meta
        listing.title = str(snapshot["title"])[:255]
        listing.price = price
        listing.last_synced_at = now
        remote_status = str(result.get("remote_status") or "").strip()
        if remote_status and remote_status != "unknown":
            listing.remote_status = normalize_remote_status(remote_status)
        db.session.commit()
        return listing

    fen95_fields, _payload, update_payload = _fen95_listing_update_payload(
        listing,
        account,
        sku,
        product,
        incoming_fields=fields if isinstance(fields, dict) else None,
    )

    adapter = get_adapter(platform.code)
    result = adapter.update_product(account, update_payload)
    now = utcnow()
    log = PlatformProductLog(
        platform_product_id=listing.id,
        action="update_product",
        idempotency_key=f"update-product:{listing.id}:{uuid4().hex}",
        result="succeeded" if result.get("success") else "failed",
        actor_id=actor_id,
        error=None if result.get("success") else str(result.get("message") or "修改商品信息失败")[:1000],
        request_snapshot=update_payload,
        response_snapshot=result if isinstance(result, dict) else {"message": str(result)},
        started_at=now,
        finished_at=now,
    )
    db.session.add(log)
    if not result.get("success"):
        db.session.commit()
        raise PublishingError(log.error or "修改商品信息失败")

    # 提交成功：刷新挂售快照，商品重新进入内审/异步处理，并清除「待同步」标记与旧审核结果
    meta["fen95"] = {**fen95_fields, "goods_sn": update_payload["goods_sn"], "price": update_payload.get("price")}
    meta["fen95_update_snapshot"] = update_payload
    _fen95_mark_audit_pending(meta, now)
    meta.pop(_SYNC_STATE_KEY, None)
    listing.payload = meta
    listing.title = str(update_payload.get("title") or listing.title or "")[:255]
    listing.price = Decimal(str(update_payload.get("price") or listing.price or 0))
    listing.desired_status = "active"
    listing.remote_status = "publishing"
    listing.last_synced_at = now
    db.session.commit()
    return listing


def republish_platform_product(listing_id: int, *, actor_id: int | None = None) -> PlatformProduct:
    """已下架的刊登重新上架：eBay 重发 Offer，小程序重新上架，95分走 updateOrderGoods 重提审核。"""
    listing = db.session.get(PlatformProduct, listing_id)
    if listing is None:
        raise PublishingError("刊登记录不存在")
    account = db.session.get(PlatformAccount, listing.account_id)
    platform = db.session.get(Platform, account.platform_id) if account else None
    if account is None or platform is None:
        raise PublishingError("店铺或平台无效")
    if account.status != "enabled":
        raise PublishingError("店铺未启用，无法重新上架")
    from app.services.inventory import available_for_sku

    if available_for_sku(listing.sku_id) <= 0:
        raise PublishingError("可售库存不足，不能重新上架")

    sku, product = _listing_sku_product(listing)
    listing_title = product.title if product is not None else f"刊登 #{listing.id}"
    payload_meta = listing.payload if isinstance(listing.payload, dict) else {}
    adapter = get_adapter(platform.code)
    fen95_fields: dict[str, Any] = {}
    fen95_update_payload: dict[str, Any] | None = None
    if platform.code == "ebay":
        offer_id = (listing.external_listing_id or str(payload_meta.get("ebay_offer_id") or "")).strip()
        if not offer_id:
            raise PublishingError("缺少 eBay Offer ID，无法重新上架")
        remote_body: dict[str, Any] = {"offer_id": offer_id, "sku": listing.external_sku or ""}
    elif platform.code == "wechat_mp":
        external = (listing.external_listing_id or "").strip()
        if not external:
            raise PublishingError("缺少小程序商品编号，无法重新上架")
        remote_body = {"externalIds": [external]}
    elif platform.code == "fen95":
        # 95分审核模式：已下架商品重新上架需走 updateOrderGoods 重提审核，
        # addOrderGoods（新增商品）对已存在的 goods_sn 不会恢复展示。
        editable, _edit_label = _fen95_listing_editable(listing)
        if not editable:
            raise PublishingError("仅「已下架」或「审核中退回修改」状态的商品可重新上架或修改信息")
        goods_sn = (listing.external_listing_id or "").strip()
        if not goods_sn:
            raise PublishingError("缺少 95分商品编号 goods_sn，无法重新上架")
        if sku is None or product is None:
            raise PublishingError("刊登记录缺少商品信息，无法重新上架")
        fen95_fields, _fen95_payload, fen95_update_payload = _fen95_listing_update_payload(
            listing, account, sku, product
        )
        remote_body = {"fen95": fen95_update_payload}
    else:
        raise PublishingError(f"{platform.name} 为人工渠道，暂不支持一键重新上架")

    log = PlatformProductLog(
        platform_product_id=listing.id,
        action="republish",
        idempotency_key=f"republish:{listing.id}:{uuid4().hex}",
        result="running",
        actor_id=actor_id,
        started_at=utcnow(),
        request_snapshot=fen95_update_payload if platform.code == "fen95" else remote_body,
    )
    db.session.add(log)
    if platform.code == "fen95" and fen95_update_payload is not None:
        result = adapter.update_product(account, fen95_update_payload)
    elif platform.code == "wechat_mp":
        result = adapter.publish_listing(account, remote_body)
    else:
        result = adapter.publish_product(account, remote_body)
    log.finished_at = utcnow()
    log.response_snapshot = result
    if not result.get("success"):
        log.result = "failed"
        log.error = str(result.get("message") or "重新上架失败")[:1000]
        _notify_listing(
            "listing.publish_failed",
            f"{platform.name}重新上架失败：{listing_title}",
            account=account,
            platform=platform,
            sku=sku,
            product=product,
            extra={"reason": log.error},
        )
        db.session.commit()
        raise PublishingError(log.error or "重新上架失败")
    listing.desired_status = "active"
    listing.remote_status = normalize_remote_status(result.get("remote_status"))
    if platform.code == "ebay":
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        new_listing_id = str(data.get("listingId") or data.get("listing_id") or "").strip()
        updated = dict(payload_meta)
        updated["ebay_offer_id"] = listing.external_listing_id or str(payload_meta.get("ebay_offer_id") or "")
        if new_listing_id:
            from app.adapters.ebay import ebay_view_item_url

            env = "sandbox"
            account_cfg = account.config if isinstance(account.config, dict) else {}
            if str(account_cfg.get("environment") or "").strip().lower() == "production":
                env = "production"
            updated["ebay_listing_id"] = new_listing_id
            updated["ebay_view_item_url"] = ebay_view_item_url(env, new_listing_id)
        listing.payload = updated
    elif platform.code == "fen95" and fen95_update_payload is not None:
        updated = dict(payload_meta)
        updated["fen95"] = {
            **fen95_fields,
            "goods_sn": fen95_update_payload["goods_sn"],
            "price": fen95_update_payload.get("price"),
        }
        updated["fen95_update_snapshot"] = fen95_update_payload
        _fen95_mark_audit_pending(updated, utcnow())
        updated.pop(_SYNC_STATE_KEY, None)
        listing.payload = updated
        listing.title = str(fen95_update_payload.get("title") or listing.title or "")[:255]
        listing.price = Decimal(str(fen95_update_payload.get("price") or listing.price or 0))
    listing.last_synced_at = utcnow()
    log.result = "succeeded"
    _notify_listing(
        "listing.republished",
        f"{platform.name}{'重新上架已提交审核' if platform.code == 'fen95' else '重新上架成功'}：{listing_title}",
        account=account,
        platform=platform,
        sku=sku,
        product=product,
    )
    db.session.commit()
    return listing


def reconcile_platform_product(listing_id: int) -> PlatformProduct:
    listing = db.session.get(PlatformProduct, listing_id)
    if listing is None:
        raise PublishingError("刊登记录不存在")
    if not listing.external_listing_id:
        raise PublishingError("缺少平台刊登 ID")
    account = db.session.get(PlatformAccount, listing.account_id)
    platform = db.session.get(Platform, account.platform_id) if account else None
    if account is None or platform is None:
        raise PublishingError("店铺或平台无效")
    before_status = listing.remote_status
    before_payload = listing.payload if isinstance(listing.payload, dict) else {}
    before_audit = before_payload.get("fen95_audit") if platform.code == "fen95" else None
    before_pending = before_payload.get(_FEN95_AUDIT_PENDING_KEY) if platform.code == "fen95" else None
    result = get_adapter(platform.code).get_product_status(account, listing.external_listing_id)
    if not result.get("success"):
        raise PublishingError(str(result.get("message") or "核对失败"))
    if platform.code == "fen95":
        # 远端查询期间可能有回调/人工操作写入了新状态（如审核退回），重新读取后再决定是否覆盖
        db.session.refresh(listing)
        meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
        if (
            listing.remote_status != before_status
            or meta.get("fen95_audit") != before_audit
            or meta.get(_FEN95_AUDIT_PENDING_KEY) != before_pending
        ):
            db.session.commit()
            return listing
        now = utcnow()
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        remote_status = normalize_remote_status(result.get("remote_status") or listing.remote_status)
        product_info = fen95_product_status_info(data.get("product_status"))
        audit_info = fen95_audit_status_info(data.get("audit_status"))
        if data:
            # 记录 95分 3.2 产品状态 / 3.3 审核状态最近一次核对快照（供列表展示）
            meta["fen95_remote_status"] = {
                "goods_info_status": data.get("goods_info_status"),
                "goods_info_status_label": data.get("goods_info_status_label") or "",
                "product_status": product_info["code"],
                "product_status_key": product_info["key"],
                "product_status_label": product_info["label"],
                "audit_status": audit_info["code"],
                "audit_status_key": audit_info["key"],
                "audit_status_label": audit_info["label"],
                "synced_at": now.isoformat(),
            }
            listing.payload = meta
        audit = meta.get("fen95_audit") if isinstance(meta.get("fen95_audit"), dict) else {}
        local_approved = audit.get("status") in (1, "1")
        if listing.remote_status == "failed" and str(audit.get("status") or "") in {"2", "3"}:
            # 审核不通过/退回修改：95分 goodsInfo 可能仍显示在售，不能被定时核对覆盖为 active
            listing.last_synced_at = now
            db.session.commit()
            return listing
        audit_code = fen95_int_code(data.get("audit_status"))
        if audit_code in (2, 3) and remote_status not in {"active", "sold", "ordered", "inactive", "delisted"}:
            # 3.3 远端审核不通过/退回修改且商品未在售（待定/失败等）：置为失败（退回修改可改信息并重新上架）；
            # 已下架/在售/已售状态保持远端状态语义，避免误伤「已下架」可编辑入口
            meta["fen95_audit"] = {
                "status": audit_code,
                "key": audit_info["key"],
                "label": audit_info["label"],
                "reason": "",
                "retrieve_info": None,
                "source": "order_list",
                "received_at": now.isoformat(),
            }
            meta.pop(_FEN95_AUDIT_PENDING_KEY, None)
            listing.payload = meta
            listing.remote_status = "failed"
            listing.last_synced_at = now
            db.session.commit()
            return listing
        if (
            audit_code == 0
            and not local_approved
            and remote_status not in ("sold", "ordered")
            and str(listing.desired_status or "active").lower() != "inactive"
        ):
            # 3.3 待审核：95分 App 显示待上架，审核通过前保持挂售中（待审核）；
            # 期间 goodsInfo 可能返回待上架/出售中/已下架，均不能提前标为已上架。
            # 若 webhook 已通知审核通过（local_approved），忽略远端旧值 0，避免回退为待审核
            meta["fen95_audit"] = {
                "status": 0,
                "key": audit_info["key"],
                "label": audit_info["label"],
                "reason": "",
                "retrieve_info": None,
                "source": "order_list",
                "received_at": now.isoformat(),
            }
            meta.pop(_FEN95_AUDIT_PENDING_KEY, None)
            listing.payload = meta
            listing.remote_status = "publishing"
            listing.last_synced_at = now
            db.session.commit()
            return listing
        if audit_code == 1:
            # 3.3 审核通过：清除待审核快照与 pending 标记，按远端商品状态（出售中）更新
            pending_audit = meta.get("fen95_audit")
            if isinstance(pending_audit, dict) and pending_audit.get("status") in (0, "0"):
                meta.pop("fen95_audit", None)
            meta.pop(_FEN95_AUDIT_PENDING_KEY, None)
            listing.payload = meta
        pending_at = _fen95_audit_pending_at(meta)
        if pending_at is not None:
            if remote_status not in ("sold", "ordered") and now - pending_at <= _FEN95_AUDIT_PENDING_TTL:
                # 提交后 95分 App 显示待上架，约 24 小时审核通过前保持提交后的状态，
                # 即使 goodsInfo 返回出售中也不能提前标为已上架
                listing.last_synced_at = now
                db.session.commit()
                return listing
            meta.pop(_FEN95_AUDIT_PENDING_KEY, None)
            listing.payload = meta
        listing.remote_status = remote_status
    else:
        listing.remote_status = normalize_remote_status(result.get("remote_status") or listing.remote_status)
    if platform.code == "ebay":
        offer = result.get("data") if isinstance(result.get("data"), dict) else {}
        listing_block = offer.get("listing") if isinstance(offer.get("listing"), dict) else {}
        listing_id = str(listing_block.get("listingId") or "").strip() or None
        payload_meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
        if listing_id:
            payload_meta["ebay_listing_id"] = listing_id
            from app.adapters.ebay import ebay_view_item_url

            env = "sandbox"
            account_cfg = account.config if isinstance(account.config, dict) else {}
            if str(account_cfg.get("environment") or "").strip().lower() == "production":
                env = "production"
            payload_meta["ebay_view_item_url"] = ebay_view_item_url(env, listing_id)
            payload_meta["ebay_offer_id"] = listing.external_listing_id
        listing.payload = payload_meta
    listing.last_synced_at = utcnow()
    db.session.commit()
    return listing


def _listing_unpublishable(listing: PlatformProduct, platform_code: str) -> bool:
    remote = (listing.remote_status or "unknown").lower()
    desired = (listing.desired_status or "draft").lower()
    if remote == "inactive" and desired == "inactive":
        return False
    external = (listing.external_listing_id or "").strip()
    if platform_code == "ebay":
        payload = listing.payload if isinstance(listing.payload, dict) else {}
        offer_id = external or str(payload.get("ebay_offer_id") or "").strip()
        return bool(offer_id) and remote in {"active", "pending", "failed", "unknown"}
    if not external:
        return False
    return remote in {"active", "pending", "failed", "unknown"} or desired in {"active", "pending"}


def unpublish_product_listings(
    product_id: int,
    platform_codes: list[str] | None,
    *,
    actor_id: int | None = None,
) -> list[dict[str, Any]]:
    """按平台下架商品在各渠道的刊登；platform_codes 为 None 表示全部渠道。"""
    sku_ids = list(
        db.session.scalars(select(ProductSku.id).where(ProductSku.product_id == product_id)).all()
    )
    if not sku_ids:
        return []
    allowed = set(SALES_CHANNELS)
    if platform_codes:
        codes = {str(code).strip() for code in platform_codes if str(code).strip() in allowed}
        if not codes:
            raise PublishingError("未选择有效的下架平台")
    else:
        codes = set(allowed)
    rows = db.session.execute(
        select(PlatformProduct, Platform.code)
        .join(PlatformAccount, PlatformAccount.id == PlatformProduct.account_id)
        .join(Platform, Platform.id == PlatformAccount.platform_id)
        .where(PlatformProduct.sku_id.in_(sku_ids), Platform.code.in_(codes))
    ).all()
    results: list[dict[str, Any]] = []
    for listing, platform_code in rows:
        if not _listing_unpublishable(listing, platform_code):
            continue
        try:
            unpublish_platform_product(listing.id, actor_id=actor_id)
            results.append({"listing_id": listing.id, "platform": platform_code, "ok": True})
        except PublishingError as exc:
            results.append(
                {"listing_id": listing.id, "platform": platform_code, "ok": False, "error": str(exc)}
            )
    return results

def product_shelf_actions(product: Product, platform_status: str | None) -> tuple[bool, bool]:
    if product.lifecycle_status == "sold":
        return False, False
    offline = (
        product.archived_at is not None
        or product.lifecycle_status == "archived"
        or platform_status == "offline"
    )
    if offline:
        return True, False
    if platform_status == "selling":
        # 上架只影响当前渠道，不占用其他渠道的挂售资格。
        return True, True
    if platform_status in {None, "unknown"} and product.lifecycle_status == "available":
        return True, False
    return False, False
