"""多平台挂售：95分等平台商品发布与状态核对。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.adapters import get_adapter
from app.adapters.fen95 import yuan_int
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import Platform, PlatformAccount, PlatformProduct, PlatformProductLog, Product, ProductSku


class PublishingError(Exception):
    pass


def _https_image_urls(product: Product) -> list[str]:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    urls: list[str] = []
    for key in ("fen95_general_imgs", "detail_image_urls", "cover_image_urls"):
        raw = attrs.get(key)
        if isinstance(raw, list):
            for item in raw:
                text = str(item or "").strip()
                if text.startswith("https://") and text not in urls:
                    urls.append(text)
    return urls


def _goods_sn_for_sku(sku: ProductSku, override: str | None = None) -> str:
    candidate = (override or sku.sku_code or f"ERP{sku.id}").strip()
    if len(candidate) < 5:
        candidate = f"ERP{sku.id:0>5}"
    return candidate[:128]


def build_fen95_listing_payload(
    sku: ProductSku,
    product: Product,
    *,
    price_yuan: int,
    fen95_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fields = dict(fen95_fields or {})
    images = fields.get("general_imgs")
    if not isinstance(images, list) or not images:
        images = _https_image_urls(product)
    first_img = str(fields.get("first_img") or (images[0] if images else "")).strip()
    if not first_img or len(images) < 2:
        raise PublishingError("95分上架需要至少 2 张 https 商品图（first_img / general_imgs）")
    brand_id = fields.get("brand_id")
    l1_category_id = fields.get("l1_category_id")
    if brand_id in (None, "") or l1_category_id in (None, ""):
        raise PublishingError("95分上架需要 brand_id 与 l1_category_id（可在请求 fen95 字段中传入）")
    goods_sn = _goods_sn_for_sku(sku, str(fields.get("goods_sn") or "").strip() or None)
    payload: dict[str, Any] = {
        "goods_sn": goods_sn,
        "title": str(fields.get("title") or product.title)[:127],
        "brand_id": int(brand_id),
        "l1_category_id": int(l1_category_id),
        "first_img": first_img,
        "general_imgs": images[:15],
        "price": int(price_yuan),
    }
    if fields.get("l2_category_id") not in (None, ""):
        payload["l2_category_id"] = int(fields["l2_category_id"])
    if fields.get("quality") not in (None, ""):
        payload["quality"] = int(fields["quality"])
    for optional in ("size", "parts", "code", "remark"):
        if fields.get(optional):
            payload[optional] = str(fields[optional])
    return payload


def build_ebay_listing_payload(
    sku: ProductSku,
    product: Product,
    *,
    price: str | Decimal | float,
    fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from app.adapters.ebay import contains_cjk

    extra = dict(fields or {})
    title_en = str(extra.get("title_en") or "").strip()
    description_en = str(extra.get("description_en") or "").strip()
    if len(title_en) < 5:
        raise PublishingError("eBay 标题须为英文且不少于 5 个字符")
    if contains_cjk(title_en):
        raise PublishingError("eBay 标题不能包含中文")
    if len(description_en) < 20:
        raise PublishingError("eBay 描述须为英文且不少于 20 个字符")
    if contains_cjk(description_en):
        raise PublishingError("eBay 描述不能包含中文")
    return {
        "title_en": title_en[:80],
        "description_en": description_en[:5000],
        "price": str(price),
        "currency": str(extra.get("currency") or "USD"),
        "sku": sku.sku_code,
        "externalId": sku.sku_code,
    }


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
        fen95_fields = (platform_payload or {}).get("fen95") if isinstance(platform_payload, dict) else platform_payload
        if not isinstance(fen95_fields, dict):
            fen95_fields = {}
        attrs = product.attributes if isinstance(product.attributes, dict) else {}
        if not fen95_fields and isinstance(attrs.get("fen95_publish"), dict):
            fen95_fields = dict(attrs["fen95_publish"])
        remote_body = {"fen95": build_fen95_listing_payload(sku, product, price_yuan=price_yuan, fen95_fields=fen95_fields)}
    elif platform.code == "wechat_mp":
        payload_in = platform_payload if isinstance(platform_payload, dict) else {}
        title = str(payload_in.get("title") or product.title).strip()
        remote_body = {
            "externalId": sku.sku_code,
            "title": title,
            "price": str(listing.price),
            "stock": available,
        }
        listing.title = title
    elif platform.code == "ebay":
        ebay_fields = (platform_payload or {}).get("ebay") if isinstance(platform_payload, dict) else {}
        if not isinstance(ebay_fields, dict):
            ebay_fields = {}
        remote_body = build_ebay_listing_payload(sku, product, price=listing.price, fields=ebay_fields)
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
        db.session.commit()
        raise PublishingError(log.error or "发布失败")

    external_id = str(result.get("external_id") or "").strip() or None
    listing.external_listing_id = external_id
    listing.external_sku = external_id
    listing.desired_status = "active"
    listing.remote_status = str(result.get("remote_status") or "pending")
    listing.payload = remote_body
    listing.last_synced_at = utcnow()
    log.result = "succeeded"
    listing.remote_stock = available
    db.session.commit()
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
    goods_sn = listing.external_listing_id
    if not goods_sn:
        raise PublishingError("缺少平台刊登 ID，无法下架")

    adapter = get_adapter(platform.code)
    payload = {"goods_sn": goods_sn, "externalId": goods_sn}
    log = PlatformProductLog(
        platform_product_id=listing.id,
        action="unpublish",
        idempotency_key=f"unpublish:{listing.id}:{uuid4().hex}",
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
        db.session.commit()
        raise PublishingError(log.error or "下架失败")
    listing.desired_status = "inactive"
    listing.remote_status = "inactive"
    log.result = "succeeded"
    listing.last_synced_at = utcnow()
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
    result = get_adapter(platform.code).get_product_status(account, listing.external_listing_id)
    if not result.get("success"):
        raise PublishingError(str(result.get("message") or "核对失败"))
    listing.remote_status = str(result.get("remote_status") or listing.remote_status)
    listing.last_synced_at = utcnow()
    db.session.commit()
    return listing