"""eBay 挂售：Inventory API（inventory item → offer → publish）。"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from flask import current_app, has_app_context

from app.adapters.base import PlatformAdapter
from app.adapters.ebay.open import EbayOpenClient, EbayOpenError
from app.adapters.ebay.orders import normalize_ebay_order

_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")
_MARKETPLACE_BY_MARKET = {
    "US": "EBAY_US",
    "UK": "EBAY_GB",
    "DE": "EBAY_DE",
    "AU": "EBAY_AU",
    "CA": "EBAY_CA",
    "FR": "EBAY_FR",
    "IT": "EBAY_IT",
    "ES": "EBAY_ES",
}
_OFFER_STATUS_MAP = {
    "PUBLISHED": "active",
    "UNPUBLISHED": "inactive",
    "ENDED": "inactive",
    "NOT_STARTED": "pending",
}
_OFFER_INACTIVE_STATUSES = frozenset({"UNPUBLISHED", "ENDED"})
_ASPECT_DEFAULTS = {
    "Department": "Women",
    "Exterior Material": "Leather",
    "Exterior Color": "Beige",
    "Style": "Shoulder Bag",
    "Size": "Medium",
    "Type": "Handbag",
}
_CATEGORY_ASPECTS_CACHE: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
# eBay Condition Description 仅支持二手/零件成色
_CONDITION_DESCRIPTION_CONDITIONS = frozenset({
    "USED_EXCELLENT",
    "USED_VERY_GOOD",
    "USED_GOOD",
    "USED_ACCEPTABLE",
    "FOR_PARTS_OR_NOT_WORKING",
})


def contains_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


def _withdraw_error_idempotent(message: str) -> bool:
    lowered = str(message or "").lower()
    markers = (
        "already",
        "withdrawn",
        "unpublished",
        "not published",
        "not active",
        "ended",
        "no published offer",
    )
    return any(marker in lowered for marker in markers)


def _inventory_item_quantity(item: dict[str, Any]) -> int | None:
    availability = item.get("availability") if isinstance(item.get("availability"), dict) else {}
    ship = (
        availability.get("shipToLocationAvailability")
        if isinstance(availability.get("shipToLocationAvailability"), dict)
        else {}
    )
    try:
        return int(ship.get("quantity"))
    except (TypeError, ValueError):
        return None


def _ebay_inventory_sku(raw: str, fallback: str) -> str:
    candidate = (raw or fallback).strip()
    candidate = re.sub(r"[^A-Za-z0-9_\-]", "-", candidate)
    candidate = re.sub(r"-{2,}", "-", candidate).strip("-")
    if len(candidate) < 1:
        candidate = fallback
    return candidate[:50]


def ebay_view_item_url(environment: str, listing_id: str | None) -> str | None:
    lid = str(listing_id or "").strip()
    if not lid:
        return None
    host = "www.ebay.com" if (environment or "").strip().lower() == "production" else "www.sandbox.ebay.com"
    return f"https://{host}/itm/{lid}"


def _marketplace_id(account, explicit: str | None) -> str:
    if explicit and str(explicit).strip():
        text = str(explicit).strip().upper()
        if text.startswith("EBAY_"):
            return text
    market = str(getattr(account, "market", None) or "US").strip().upper()
    return _MARKETPLACE_BY_MARKET.get(market, f"EBAY_{market}" if market else "EBAY_US")


def _setting(payload: dict[str, Any], config: dict[str, Any], key: str, app_key: str | None = None) -> Any:
    for source in (payload, config):
        if isinstance(source, dict) and source.get(key) not in (None, ""):
            return source.get(key)
    if has_app_context():
        settings = current_app.config
        env_key = app_key or f"EBAY_{key.upper()}"
        value = settings.get(env_key)
        if value not in (None, ""):
            return value
        ebay_defaults = settings.get("EBAY_LISTING_DEFAULTS")
        if isinstance(ebay_defaults, dict) and ebay_defaults.get(key) not in (None, ""):
            return ebay_defaults.get(key)
    return None


class EbayAdapter(PlatformAdapter):
    code = "ebay"

    def client_for(self, account=None) -> EbayOpenClient:
        return EbayOpenClient.from_account(account)

    def _user_refresh_token(self, account) -> str:
        from app.common.credentials import decrypt_credentials

        if account is None or not account.credentials_ciphertext:
            return ""
        creds = decrypt_credentials(account.credentials_ciphertext) or {}
        return str(creds.get("user_refresh_token") or "").strip()

    def authorize(self, account) -> dict:
        refresh_token = self._user_refresh_token(account)
        try:
            data = self.client_for(account).verify_credentials(user_refresh_token=refresh_token)
        except EbayOpenError as exc:
            return self._fail(str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._fail(str(exc))
        if data.get("user_authorized"):
            message = f"eBay {data.get('environment')} 应用与卖家授权均有效"
        elif data.get("oauth_sign_in_configured"):
            message = f"eBay {data.get('environment')} 应用凭据有效，待完成卖家 OAuth 登录"
        else:
            message = f"eBay {data.get('environment')} 应用凭据校验通过（请配置 RuName）"
        return {
            "success": True,
            "remote_status": "healthy",
            "platform_code": self.code,
            "message": message,
            "external_id": None,
            "request_id": None,
            "retryable": False,
            "data": data,
        }

    def refresh_token(self, account) -> dict:
        from app.common.credentials import decrypt_credentials, encrypt_credentials

        if account is None or not account.credentials_ciphertext:
            return self._fail("未绑定店铺凭据")
        creds = decrypt_credentials(account.credentials_ciphertext) or {}
        refresh = str(creds.get("user_refresh_token") or "").strip()
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            token = self.client_for(account).refresh_user_access_token(refresh)
        except EbayOpenError as exc:
            return self._fail(str(exc))
        new_refresh = str(token.get("refresh_token") or refresh)
        creds["user_refresh_token"] = new_refresh
        # 卖家 token 与环境绑定，同步刷新当前环境的凭据快照
        config = account.config if isinstance(account.config, dict) else {}
        environment = str(config.get("environment") or "sandbox").strip().lower()
        snapshots = creds.get("environment_snapshots")
        snapshots = dict(snapshots) if isinstance(snapshots, dict) else {}
        snapshot = snapshots.get(environment)
        snapshot = dict(snapshot) if isinstance(snapshot, dict) else {}
        snapshot["user_refresh_token"] = new_refresh
        snapshots[environment] = snapshot
        creds["environment_snapshots"] = snapshots
        account.credentials_ciphertext = encrypt_credentials(creds)
        return {
            "success": True,
            "remote_status": "healthy",
            "platform_code": self.code,
            "message": "eBay 用户令牌已刷新",
            "external_id": None,
            "request_id": None,
            "retryable": False,
            "data": {"expires_in": token.get("expires_in")},
        }

    def _pick_aspect_value(self, aspect: dict[str, Any], preferred: str | None) -> str | None:
        allowed = [
            str(row.get("localizedValue") or "").strip()
            for row in aspect.get("aspectValues") or []
            if isinstance(row, dict) and str(row.get("localizedValue") or "").strip()
        ]
        if preferred:
            if not allowed:
                return preferred
            for value in allowed:
                if value.lower() == preferred.lower():
                    return value
            for value in allowed:
                if preferred.lower() in value.lower():
                    return value
        if allowed:
            return allowed[0]
        if preferred:
            return preferred
        default_name = str(aspect.get("localizedAspectName") or "").strip()
        return _ASPECT_DEFAULTS.get(default_name)

    def _cached_aspects_from_db(self, marketplace_id: str, category_id: str) -> list[dict[str, Any]]:
        """读取本地类目属性缓存并转换成 Taxonomy 原响应结构（供必填属性补齐）。"""
        try:
            from app.services.ebay_categories import cached_category_aspects

            rows = cached_category_aspects(marketplace_id, category_id)
        except Exception:  # noqa: BLE001 - 缓存不可用时不阻断刊登
            return []
        if not rows:
            return []
        return [
            {
                "localizedAspectName": row.get("name"),
                "aspectConstraint": {
                    "aspectRequired": bool(row.get("required")),
                    "aspectUsage": row.get("usage") or None,
                    "aspectDataType": row.get("data_type") or None,
                    "aspectMode": row.get("mode") or None,
                },
                "aspectValues": [{"localizedValue": value} for value in row.get("values") or []],
            }
            for row in rows
        ]

    def _complete_required_aspects(
        self,
        client: EbayOpenClient,
        access_token: str,
        marketplace_id: str,
        category_id: str,
        aspects: dict[str, list[str]],
        body: dict[str, Any],
    ) -> tuple[dict[str, list[str]], list[str]]:
        """补齐必填属性：表单值优先，其次 override → 默认值 → 可选值首值；返回 (aspects, 缺失属性)。

        属性定义优先用本地 DB 缓存（类目管理页同步过才写入）；无缓存时回源并顺带写缓存。
        """
        merged = {key: list(values) for key, values in aspects.items() if values}
        cached = self._cached_aspects_from_db(marketplace_id, category_id)
        if not cached:
            cache_key = (client.environment, marketplace_id, category_id)
            cached = _CATEGORY_ASPECTS_CACHE.get(cache_key)
            if cached is None:
                try:
                    tree_id = client.get_default_category_tree_id(access_token, marketplace_id)
                    cached = client.get_item_aspects_for_category(access_token, tree_id, category_id)
                except EbayOpenError:
                    cached = []
                _CATEGORY_ASPECTS_CACHE[cache_key] = cached
                if cached:
                    try:
                        from app.services.ebay_categories import save_remote_aspects

                        save_remote_aspects(marketplace_id, category_id, cached)
                    except Exception:  # noqa: BLE001 - 写缓存失败不影响刊登
                        pass
        overrides = body.get("aspect_overrides")
        override_map = overrides if isinstance(overrides, dict) else {}
        missing: list[str] = []
        for aspect in cached:
            if not isinstance(aspect, dict):
                continue
            constraint = aspect.get("aspectConstraint") if isinstance(aspect.get("aspectConstraint"), dict) else {}
            if not constraint.get("aspectRequired"):
                continue
            name = str(aspect.get("localizedAspectName") or "").strip()
            if not name or merged.get(name):
                continue
            preferred = str(override_map.get(name) or _ASPECT_DEFAULTS.get(name) or "").strip() or None
            value = self._pick_aspect_value(aspect, preferred)
            if value:
                merged[name] = [value]
            else:
                missing.append(name)
        return merged, missing

    def _ensure_inventory_location(self, client: EbayOpenClient, access_token: str, config: dict[str, Any], payload: dict[str, Any]) -> str:
        merchant_key = str(_setting(payload, config, "merchant_location_key") or "default").strip()
        location_body = payload.get("inventory_location")
        if not isinstance(location_body, dict):
            location_body = config.get("inventory_location")
        if not isinstance(location_body, dict) and has_app_context():
            location_body = current_app.config.get("EBAY_INVENTORY_LOCATION")
        if not isinstance(location_body, dict):
            return merchant_key
        client.ensure_inventory_location(access_token, merchant_key, location_body)
        return merchant_key

    def publish_product(self, account, payload):
        body = payload if isinstance(payload, dict) else {}
        title = str(body.get("title_en") or "").strip()
        from app.services.listing_description_template import (
            EBAY_DESCRIPTION_HTML_LIMIT,
            compact_ebay_description,
            strip_html_text,
        )

        description = str(body.get("description_html") or body.get("description_en") or "").strip()
        # Inventory API product.description 上限 4000 字符（含 HTML），超长时按优先级裁剪
        description = compact_ebay_description(description, EBAY_DESCRIPTION_HTML_LIMIT)
        description_plain = strip_html_text(description)
        if len(title) < 5:
            return self._fail("eBay 标题须为英文且不少于 5 个字符")
        if contains_cjk(title):
            return self._fail("eBay 标题不能包含中文")
        if len(description_plain) < 20:
            return self._fail("eBay 描述须为英文且不少于 20 个字符")
        if contains_cjk(description_plain):
            return self._fail("eBay 描述不能包含中文")

        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权，请先在店铺页完成授权")

        config = account.config if account is not None and isinstance(account.config, dict) else {}
        category_id = str(_setting(body, config, "category_id") or "").strip()
        fulfillment_policy_id = str(_setting(body, config, "fulfillment_policy_id") or "").strip()
        payment_policy_id = str(_setting(body, config, "payment_policy_id") or "").strip()
        return_policy_id = str(_setting(body, config, "return_policy_id") or "").strip()
        if not category_id:
            return self._fail("eBay 上架需要 category_id（写在店铺 config 或请求 ebay.category_id）")
        if not fulfillment_policy_id or not payment_policy_id or not return_policy_id:
            return self._fail("eBay 上架需要 fulfillment_policy_id、payment_policy_id、return_policy_id")

        image_urls = body.get("image_urls")
        if not isinstance(image_urls, list):
            image_urls = []
        image_urls = [str(url).strip() for url in image_urls if str(url).strip().startswith("https://")]
        if not image_urls:
            return self._fail("eBay 上架需要至少 1 张 https 商品图（image_urls）")

        sku = _ebay_inventory_sku(
            str(body.get("sku") or body.get("externalId") or ""),
            f"erp-sku-{body.get('sku_id') or 'item'}",
        )
        currency = str(body.get("currency") or getattr(account, "currency", None) or "USD").strip().upper()
        try:
            price_value = str(Decimal(str(body.get("price") or "0")).quantize(Decimal("0.01")))
        except (InvalidOperation, TypeError):
            return self._fail("售价格式无效")

        quantity = body.get("quantity")
        try:
            qty = int(quantity) if quantity is not None else 1
        except (TypeError, ValueError):
            qty = 1
        if qty < 1:
            return self._fail("可售数量须大于 0")

        condition = str(_setting(body, config, "condition") or "USED_EXCELLENT").strip().upper()
        condition_description = str(body.get("condition_description") or "").strip()[:1000]
        marketplace_id = _marketplace_id(account, str(body.get("marketplace_id") or _setting(body, config, "marketplace_id")))

        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            merchant_location_key = self._ensure_inventory_location(client, access_token, config, body)

            aspects_in = body.get("aspects") if isinstance(body.get("aspects"), dict) else {}
            aspects_completed, missing_aspects = self._complete_required_aspects(
                client,
                access_token,
                marketplace_id,
                category_id,
                aspects_in,
                body,
            )
            if missing_aspects:
                return self._fail(
                    "eBay 类目必填属性缺失：" + "、".join(missing_aspects) + "（请在挂售表单填写或先在类目管理同步属性）"
                )
            body["aspects"] = aspects_completed

            product_block: dict[str, Any] = {
                "title": title[:80],
                "description": description[:EBAY_DESCRIPTION_HTML_LIMIT],
                "imageUrls": image_urls[:12],
            }
            aspects = body.get("aspects")
            if isinstance(aspects, dict) and aspects:
                normalized_aspects: dict[str, list[str]] = {}
                for key, value in aspects.items():
                    aspect_name = str(key or "").strip()
                    if not aspect_name:
                        continue
                    if isinstance(value, list):
                        values = [str(item).strip() for item in value if str(item).strip()]
                    else:
                        values = [str(value).strip()] if str(value).strip() else []
                    if values:
                        normalized_aspects[aspect_name] = values
                if normalized_aspects:
                    product_block["aspects"] = normalized_aspects
            item_payload: dict[str, Any] = {
                "product": product_block,
                "condition": condition,
                "availability": {"shipToLocationAvailability": {"quantity": qty}},
            }
            if condition_description and condition in _CONDITION_DESCRIPTION_CONDITIONS:
                item_payload["conditionDescription"] = condition_description
            client.put_inventory_item(access_token, sku, item_payload)

            existing = client.get_offers_for_sku(access_token, sku, marketplace_id)
            offer_id = None
            for row in existing:
                if isinstance(row, dict) and row.get("offerId"):
                    offer_id = str(row["offerId"])
                    break

            offer_body: dict[str, Any] = {
                "sku": sku,
                "marketplaceId": marketplace_id,
                "format": "FIXED_PRICE",
                "categoryId": category_id,
                "merchantLocationKey": merchant_location_key,
                "listingPolicies": {
                    "fulfillmentPolicyId": fulfillment_policy_id,
                    "paymentPolicyId": payment_policy_id,
                    "returnPolicyId": return_policy_id,
                },
                "pricingSummary": {"price": {"value": price_value, "currency": currency}},
                "availableQuantity": qty,
            }

            if offer_id:
                client.update_offer(access_token, offer_id, offer_body)
            else:
                created = client.create_offer(access_token, offer_body)
                offer_id = str(created["offerId"])

            try:
                publish_result = client.publish_offer(access_token, offer_id)
            except EbayOpenError as exc:
                if exc.status not in (400, 409):
                    raise
                lowered = exc.message.lower()
                if "published" not in lowered and "already" not in lowered:
                    raise
                publish_result = {}
            offer_snapshot = client.get_offer(access_token, offer_id)
            listing_block = offer_snapshot.get("listing") if isinstance(offer_snapshot.get("listing"), dict) else {}
            listing_id = str(
                publish_result.get("listingId")
                or listing_block.get("listingId")
                or ""
            ).strip() or None
            offer_status = str(offer_snapshot.get("status") or "").upper()
            listing_status = str(listing_block.get("listingStatus") or "").upper()
            if listing_id and listing_status in ("ACTIVE", "OUT_OF_STOCK", ""):
                remote_status = "active"
            elif offer_status == "PUBLISHED":
                remote_status = "active"
            else:
                remote_status = "pending"
            env = client.environment
            view_url = ebay_view_item_url(env, listing_id)
            message = f"eBay 刊登已发布（Item {listing_id}）" if listing_id else "eBay offer 已提交，待确认 listingId"
            return {
                "success": True,
                "remote_status": remote_status,
                "platform_code": self.code,
                "external_id": offer_id,
                "message": message,
                "request_id": None,
                "retryable": False,
                "data": {
                    "offer_id": offer_id,
                    "listing_id": listing_id,
                    "view_item_url": view_url,
                    "offer_status": offer_status,
                    "listing_status": listing_status,
                    "sku": sku,
                    "publish": publish_result,
                },
            }
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)

    def republish_product(self, account, payload):
        """重新上架：对已存在的 Offer 再次 publish（下架后 relist）。"""
        body = payload if isinstance(payload, dict) else {}
        offer_id = str(body.get("offer_id") or "").strip()
        if not offer_id:
            return self._fail("payload 需包含 offer_id（平台刊登 ID）")
        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            data = client.publish_offer(access_token, offer_id)
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)
        return self._ok(
            "eBay 已重新上架",
            remote_status="active",
            external_id=offer_id,
            data={**(data if isinstance(data, dict) else {}), "offer_id": offer_id},
        )

    def unpublish_product(self, account, payload):
        body = payload if isinstance(payload, dict) else {}
        offer_id = str(body.get("offer_id") or body.get("externalId") or "").strip()
        if not offer_id:
            return self._fail("payload 需包含 offer_id（平台刊登 ID）")
        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            offer = client.get_offer(access_token, offer_id)
            status = str(offer.get("status") or "").upper()
            if status in _OFFER_INACTIVE_STATUSES:
                return self._ok(
                    "eBay 刊登已下架（幂等跳过）",
                    remote_status="inactive",
                    external_id=offer_id,
                    data={"idempotent": True, "offer_id": offer_id, "offer_status": status, "offer": offer},
                )
            data = client.withdraw_offer(access_token, offer_id)
        except EbayOpenError as exc:
            if exc.status in (400, 404, 409) and _withdraw_error_idempotent(exc.message):
                return self._ok(
                    "eBay 刊登已下架（幂等跳过）",
                    remote_status="inactive",
                    external_id=offer_id,
                    data={"idempotent": True, "offer_id": offer_id},
                )
            return self._fail(str(exc), retryable=exc.retryable)
        return self._ok(
            "eBay 刊登已下架",
            remote_status="inactive",
            external_id=offer_id,
            data={**(data if isinstance(data, dict) else {}), "idempotent": False, "offer_id": offer_id},
        )

    def update_stock(self, account, payload) -> dict:
        body = payload if isinstance(payload, dict) else {}
        raw_sku = str(body.get("sku") or body.get("externalId") or "").strip()
        sku = _ebay_inventory_sku(raw_sku, "")
        if not sku:
            return self._fail("payload 需包含 sku / externalId（inventory SKU）")
        try:
            quantity = int(body.get("stock"))
        except (TypeError, ValueError):
            return self._fail("payload 需包含有效 stock")
        if quantity < 0:
            return self._fail("库存不能为负数")
        offer_id = str(body.get("offer_id") or body.get("external_listing_id") or "").strip() or None

        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            item = client.get_inventory_item(access_token, sku)
            if item is None:
                return self._fail(f"eBay 未找到 inventory item：{sku}")
            current_qty = _inventory_item_quantity(item)
            offer_qty: int | None = None
            if offer_id:
                offer = client.get_offer(access_token, offer_id)
                try:
                    offer_qty = int(offer.get("availableQuantity"))
                except (TypeError, ValueError):
                    offer_qty = None
            if current_qty == quantity and (offer_id is None or offer_qty == quantity):
                return self._ok(
                    "库存未变化（幂等跳过）",
                    data={"idempotent": True, "sku": sku, "stock": quantity, "offer_id": offer_id},
                )
            data = client.bulk_update_price_quantity(
                access_token,
                sku=sku,
                quantity=quantity,
                offer_id=offer_id,
            )
            responses = data.get("responses") if isinstance(data, dict) and isinstance(data.get("responses"), list) else []
            for row in responses:
                if not isinstance(row, dict):
                    continue
                errors = row.get("errors")
                if isinstance(errors, list) and errors:
                    first = errors[0] if isinstance(errors[0], dict) else {}
                    message = str(first.get("message") or first.get("longMessage") or "bulk_update_price_quantity 失败")
                    return self._fail(message)
                status = str(row.get("statusCode") or row.get("status") or "").upper()
                if status and status not in {"200", "201", "SUCCESS", "ACCEPTED"}:
                    return self._fail(f"eBay 库存同步失败（{status}）")
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)
        except Exception as exc:  # noqa: BLE001
            return self._fail(str(exc))
        return self._ok(
            "eBay 库存已同步",
            data={"idempotent": False, "sku": sku, "stock": quantity, "offer_id": offer_id, "response": data},
        )

    def get_product_status(self, account, external_listing_id):
        offer_id = str(external_listing_id or "").strip()
        if not offer_id:
            return self._fail("缺少 offer_id")
        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            offer = client.get_offer(access_token, offer_id)
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)
        status = str(offer.get("status") or "").upper()
        remote_status = _OFFER_STATUS_MAP.get(status, "unknown")
        return {
            "success": True,
            "remote_status": remote_status,
            "platform_code": self.code,
            "external_id": offer_id,
            "message": "查询成功",
            "request_id": None,
            "retryable": False,
            "data": offer,
        }

    def get_orders(self, account, **kwargs) -> dict:
        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            page = max(1, int(kwargs.get("page") or 1))
            page_size = min(max(int(kwargs.get("pageSize") or 50), 1), 200)
        except (TypeError, ValueError):
            page, page_size = 1, 50
        updated_since = kwargs.get("updatedSince")
        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            raw = client.list_orders(
                access_token,
                updated_since=str(updated_since).strip() if updated_since not in (None, "") else None,
                limit=page_size,
                offset=(page - 1) * page_size,
            )
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)
        except Exception as exc:  # noqa: BLE001
            return self._fail(str(exc))

        normalized: list[dict] = []
        server_time = str(updated_since or "").strip()
        for row in raw.get("orders") or []:
            item = normalize_ebay_order(row if isinstance(row, dict) else {})
            if not item:
                continue
            normalized.append(item)
            modified = str((item.get("ebay") or {}).get("last_modified_date") or "").strip()
            if modified and modified > server_time:
                server_time = modified
        total = int(raw.get("total") or 0)
        has_more = bool(raw.get("next")) or (page * page_size < total)
        return self._ok(
            "订单拉取成功",
            data={
                "list": normalized,
                "serverTime": server_time,
                "hasMore": has_more,
                "total": total or len(normalized),
                "page": page,
                "pageSize": page_size,
            },
        )

    def get_order_detail(self, account, external_order_id) -> dict:
        order_id = str(external_order_id or "").strip()
        if not order_id:
            return self._fail("缺少 order_id")
        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            client = self.client_for(account)
            access_token = client.user_access_token(refresh)
            remote = client.get_order(access_token, order_id)
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)
        except Exception as exc:  # noqa: BLE001
            return self._fail(str(exc))
        item = normalize_ebay_order(remote)
        if item is None:
            return self._fail("未找到订单")
        return {
            "success": True,
            "remote_status": "unknown",
            "platform_code": self.code,
            "message": "订单详情",
            "external_id": order_id,
            "request_id": None,
            "retryable": False,
            "data": item,
        }

    def ship_order(self, account, payload: dict) -> dict:
        order_id = str(payload.get("order_id") or "").strip()
        carrier = str(payload.get("carrier") or "").strip()
        tracking = str(payload.get("tracking_no") or "").strip()
        expected_ids = {str(value) for value in payload.get("line_item_ids") or []}
        if not order_id or not carrier or not tracking or not expected_ids:
            return self._fail("eBay 发货缺少订单、商品行、承运商或运单号")
        refresh = self._user_refresh_token(account)
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            client = self.client_for(account)
            token = client.user_access_token(refresh)
            remote = client.get_order(token, order_id)
            if str(remote.get("orderPaymentStatus") or "").upper() != "PAID":
                return self._fail("eBay 订单尚未付款")
            cancel = remote.get("cancelStatus") if isinstance(remote.get("cancelStatus"), dict) else {}
            if str(cancel.get("cancelState") or "").upper() not in {"", "NONE_REQUESTED"}:
                return self._fail("eBay 订单存在取消状态，请先核对")
            lines = remote.get("lineItems") or []
            actual_ids = {str(line.get("lineItemId") or "") for line in lines if isinstance(line, dict)}
            if not actual_ids or actual_ids != expected_ids:
                return self._fail("eBay 商品行与本地订单不一致，请先同步订单")
            fulfillments = client.get_shipping_fulfillments(token, order_id)
            existing = fulfillments.get("fulfillments") or []
            for row in existing:
                if not isinstance(row, dict) or str(row.get("trackingNumber") or "").strip() != tracking:
                    continue
                row_ids = {str(line.get("lineItemId") or "") for line in row.get("lineItems") or [] if isinstance(line, dict)}
                if row_ids == expected_ids:
                    return self._ok("eBay 发货记录已存在", data={"fulfillment_id": str(row.get("fulfillmentId") or ""), "already_exists": True})
            if str(remote.get("orderFulfillmentStatus") or "").upper() != "NOT_STARTED" or any(
                str(line.get("lineItemFulfillmentStatus") or "NOT_STARTED").upper() != "NOT_STARTED"
                for line in lines if isinstance(line, dict)
            ):
                return self._fail("eBay 订单已有发货记录，请先在平台核对包裹")
            body = {
                "lineItems": [{"lineItemId": str(line["lineItemId"]), "quantity": int(line["quantity"])} for line in lines],
                "shippingCarrierCode": carrier,
                "trackingNumber": tracking,
            }
            fulfillment_id = client.create_shipping_fulfillment(token, order_id, body)
            return self._ok("eBay 发货成功", data={"fulfillment_id": fulfillment_id, "already_exists": False})
        except EbayOpenError as exc:
            return self._fail(str(exc), retryable=exc.retryable)
        except (KeyError, TypeError, ValueError) as exc:
            return self._fail(f"eBay 订单商品行无效：{exc}")

    def _ok(
        self,
        message: str,
        *,
        data: Any = None,
        remote_status: str = "unknown",
        external_id: str | None = None,
    ) -> dict:
        return {
            "success": True,
            "remote_status": remote_status,
            "platform_code": self.code,
            "message": message,
            "external_id": external_id,
            "request_id": None,
            "retryable": False,
            "data": data,
        }

    def _fail(self, message: str, *, retryable: bool = False) -> dict:
        return {
            "success": False,
            "remote_status": "failed",
            "platform_code": self.code,
            "message": message,
            "external_id": None,
            "request_id": None,
            "retryable": retryable,
        }
