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

    from app.services.listing_description_template import strip_html_text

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

    category_id = _cfg("category_id")
    if category_id in (None, ""):
        raise PublishingError("eBay 上架需要 category_id（店铺 config 或 ebay.category_id）")
    for policy_key in ("fulfillment_policy_id", "payment_policy_id", "return_policy_id"):
        if _cfg(policy_key) in (None, ""):
            raise PublishingError(f"eBay 上架需要 {policy_key}（店铺 config 或 ebay 字段）")

    return {
        "title_en": title_en[:80],
        "description_en": description_en[:5000],
        "description_html": description_html[:12000] if description_html else description_en[:5000],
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
        "condition": str(_cfg("condition") or "USED_EXCELLENT"),
        "marketplace_id": _cfg("marketplace_id"),
        "merchant_location_key": _cfg("merchant_location_key"),
        "inventory_location": extra.get("inventory_location") or config.get("inventory_location"),
        "aspects": aspects,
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
        db.session.commit()
        raise PublishingError(log.error or "发布失败")

    external_id = str(result.get("external_id") or "").strip() or None
    listing.external_listing_id = external_id
    inventory_sku = str(remote_body.get("sku") or remote_body.get("externalId") or "").strip() or external_id
    listing.external_sku = inventory_sku
    listing.desired_status = "active"
    listing.remote_status = str(result.get("remote_status") or "pending")
    payload_meta = dict(remote_body) if isinstance(remote_body, dict) else {}
    result_data = result.get("data") if isinstance(result.get("data"), dict) else {}
    if platform.code == "ebay" and result_data:
        payload_meta["ebay_offer_id"] = result_data.get("offer_id") or external_id
        payload_meta["ebay_listing_id"] = result_data.get("listing_id")
        payload_meta["ebay_view_item_url"] = result_data.get("view_item_url")
    listing.payload = payload_meta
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
    external_id = (listing.external_listing_id or "").strip()
    if not external_id:
        raise PublishingError("缺少平台刊登 ID，无法下架")
    if listing.desired_status == "inactive" and listing.remote_status == "inactive":
        return listing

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