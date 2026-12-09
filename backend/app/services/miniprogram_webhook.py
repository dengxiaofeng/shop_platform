"""微信小程序商城开放接口事件回调：验签、幂等落库、按事件类型处理。

小程序商城（甄选商城后端）以 ``POST`` 推送事件，请求头：

- ``X-Webhook-Id``：投递 ID，接收方以它做幂等
- ``X-Webhook-Event``：事件名
- ``X-Webhook-Timestamp``：Unix 秒
- ``X-Webhook-Signature``：``sha256=HMAC_SHA256(secret, f"{timestamp}.{raw_body}")``

事件与载荷：

- ``order.created`` / ``order.paid`` / ``order.cancelled`` / ``order.refunded`` / ``order.shipped``：
  ``data`` 即小程序订单对象（与 ``GET /open/orders`` 行一致），按
  ``(account_id, external_order_id)`` 幂等 upsert；乱序事件不回退订单状态
- ``product.reviewed``：``data = {product, result, reason, reviewedAt}``，更新
  ``platform_products.remote_status``（approved→active，rejected→failed）

签名密钥由小程序后台「系统管理 → 开放接口」配置回调时生成（``whsec_`` 前缀），
通过 ``flask --app wsgi miniprogram-bind-webhook --secret <whsec_...>`` 加密保存到店铺凭据。

处理失败返回 HTTP 500，小程序按 60s / 5m / 30m / 2h / 6h 退避重试；验签失败直接 401。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime
from decimal import Decimal
from typing import Any

from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.common.credentials import CredentialError, decrypt_credentials
from app.common.response import fail, ok
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    Order,
    OrderRefund,
    OrderShipment,
    Platform,
    PlatformAccount,
    PlatformProduct,
    WebhookEvent,
)
from app.services.order_sync import _upsert_order

HEADER_ID = "x-webhook-id"
HEADER_EVENT = "x-webhook-event"
HEADER_TIMESTAMP = "x-webhook-timestamp"
HEADER_SIGNATURE = "x-webhook-signature"

ORDER_EVENTS = frozenset(
    {"order.created", "order.paid", "order.cancelled", "order.refunded", "order.shipped"}
)
KNOWN_EVENTS = ORDER_EVENTS | {"product.reviewed"}

DEFAULT_TIMESTAMP_SKEW = 600
_IDEMPOTENCY_DONE = frozenset({"processed", "ignored"})

# 退款单状态映射：小程序 refund.status -> order_refunds.status
_REFUND_STATUS_MAP = {
    "success": "succeeded",
    "succeeded": "succeeded",
    "completed": "succeeded",
    "pending": "processing",
    "processing": "processing",
    "refunding": "processing",
    "approved": "processing",
    "failed": "failed",
    "failure": "failed",
    "rejected": "rejected",
    "reject": "rejected",
    "requested": "requested",
}


def normalize_headers(headers) -> dict[str, str]:
    """统一小写 header 键，兼容 dict 与 Werkzeug Headers。"""
    return {str(key).lower(): str(value) for key, value in dict(headers or {}).items()}


def verify_signature(*, secret: str, timestamp: str, raw_body: bytes, signature: str) -> bool:
    """校验 ``sha256=HMAC_SHA256(secret, f"{timestamp}.{raw_body}")``。"""
    secret = str(secret or "")
    timestamp = str(timestamp or "")
    signature = str(signature or "").strip()
    if not secret or not timestamp or not signature:
        return False
    if signature.startswith("sha256="):
        signature = signature[len("sha256=") :]
    message = f"{timestamp}.".encode("utf-8") + (raw_body or b"")
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    # 用 bytes 比较：防止请求头带非 ASCII 字符时 compare_digest 抛 TypeError
    return hmac.compare_digest(digest.encode("ascii"), signature.encode("utf-8"))


def resolve_event_type(body: dict[str, Any], headers: dict[str, str]) -> str:
    """事件名优先取请求体 event，其次取 X-Webhook-Event。"""
    for candidate in ((body or {}).get("event"), (headers or {}).get(HEADER_EVENT)):
        text = str(candidate or "").strip()
        if text:
            return text[:64]
    return ""


def resolve_delivery_id(body: dict[str, Any], headers: dict[str, str]) -> str:
    """投递 ID 优先取请求体 id，其次取 X-Webhook-Id；缺失时用载荷哈希兜底。"""
    for candidate in ((body or {}).get("id"), (headers or {}).get(HEADER_ID)):
        text = str(candidate or "").strip()
        if text:
            return text[:128]
    material = json.dumps(body or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"mp:{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


def map_refund_status(raw: Any) -> str:
    """小程序退款状态映射到 order_refunds.status。"""
    text = str(raw or "").strip().lower()
    return _REFUND_STATUS_MAP.get(text, "requested")


def _parse_body(raw_body: bytes) -> dict[str, Any] | None:
    try:
        body = json.loads((raw_body or b"").decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return body if isinstance(body, dict) else None


def _parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=None)


def _cents_to_yuan(raw: Any) -> Decimal | None:
    try:
        return (Decimal(int(raw)) / Decimal(100)).quantize(Decimal("0.0001"))
    except (TypeError, ValueError):
        return None


def _enabled_accounts() -> list[PlatformAccount]:
    stmt = (
        select(PlatformAccount)
        .join(Platform, Platform.id == PlatformAccount.platform_id)
        .where(Platform.code == "wechat_mp", PlatformAccount.status == "enabled")
        .order_by(PlatformAccount.id)
    )
    return list(db.session.scalars(stmt))


def _account_secret(account: PlatformAccount) -> str:
    """店铺回调密钥：凭据 webhook_secret 优先，其次店铺 config.webhook_secret。"""
    creds: dict[str, Any] = {}
    if account.credentials_ciphertext:
        try:
            creds = decrypt_credentials(account.credentials_ciphertext) or {}
        except CredentialError:
            return ""
    config = account.config if isinstance(account.config, dict) else {}
    return str(creds.get("webhook_secret") or config.get("webhook_secret") or "").strip()


def _global_secret() -> str:
    return str(current_app.config.get("MINIPROGRAM_WEBHOOK_SECRET") or "").strip()


def _verify_required() -> bool:
    return bool(current_app.config.get("MINIPROGRAM_WEBHOOK_VERIFY", True))


def _timestamp_acceptable(timestamp: str) -> bool:
    skew = int(
        current_app.config.get("MINIPROGRAM_WEBHOOK_TIMESTAMP_SKEW", DEFAULT_TIMESTAMP_SKEW)
    )
    if skew <= 0:
        return True
    try:
        value = int(str(timestamp or "").strip())
    except (TypeError, ValueError):
        return False
    return abs(int(time.time()) - value) <= skew


def match_account(
    accounts: list[PlatformAccount],
    *,
    timestamp: str,
    raw_body: bytes,
    signature: str,
) -> PlatformAccount | None:
    """按签名匹配店铺：逐店校验加密保存的密钥，其次回落到全局密钥。"""
    for account in accounts:
        secret = _account_secret(account)
        if secret and verify_signature(
            secret=secret, timestamp=timestamp, raw_body=raw_body, signature=signature
        ):
            return account
    global_secret = _global_secret()
    if global_secret and verify_signature(
        secret=global_secret, timestamp=timestamp, raw_body=raw_body, signature=signature
    ):
        # 全局密钥无法区分多店铺，归属第一个已启用店铺；多店铺请使用店铺级密钥
        return accounts[0]
    return None


def _load_or_create_webhook_event(
    account: PlatformAccount,
    *,
    external_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> tuple[WebhookEvent, bool]:
    existing = db.session.scalar(
        select(WebhookEvent).where(
            WebhookEvent.account_id == account.id,
            WebhookEvent.external_event_id == external_id,
        )
    )
    if existing is not None and existing.status in _IDEMPOTENCY_DONE:
        return existing, True
    if existing is not None:
        existing.event_type = event_type[:64]
        existing.payload = payload
        existing.status = "received"
        existing.error = None
        existing.processed_at = None
        db.session.commit()
        return existing, False
    event = WebhookEvent(
        account_id=account.id,
        external_event_id=external_id,
        event_type=event_type[:64],
        payload=payload,
        status="received",
    )
    db.session.add(event)
    db.session.commit()
    return event, False


def _apply_order_event(account: PlatformAccount, event_type: str, data: dict[str, Any]) -> dict:
    """订单事件：幂等 upsert 订单，发货 / 退款事件补写物流与退款记录。"""
    outcome = _upsert_order(account, data, {}, monotonic=True)
    external_id = str(data.get("id") or "").strip()
    order = db.session.scalar(
        select(Order).where(
            Order.account_id == account.id,
            Order.external_order_id == external_id,
        )
    )
    detail: dict[str, Any] = {"outcome": outcome, "order_no": order.order_no if order else None}
    if order is None:
        return detail
    detail["order_id"] = order.id
    if event_type == "order.shipped":
        detail["shipment"] = _apply_shipment(order, data)
    elif event_type == "order.refunded":
        detail["refund"] = _apply_refund(order, data)
    return detail


def _apply_shipment(order: Order, data: dict[str, Any]) -> dict:
    tracking = str(data.get("trackingNo") or "").strip()
    carrier = str(data.get("shippingCompany") or "").strip()
    if not tracking and not carrier:
        return {"skipped": True}
    reference = (tracking or f"ship:{order.id}")[:128]
    shipment = db.session.scalar(
        select(OrderShipment).where(
            OrderShipment.order_id == order.id,
            OrderShipment.external_reference == reference,
        )
    )
    if shipment is None:
        shipment = OrderShipment(order_id=order.id, external_reference=reference, status="pending")
        db.session.add(shipment)
    if carrier:
        shipment.carrier = carrier[:64]
    if tracking:
        shipment.tracking_no = tracking[:128]
    shipment.status = "shipped" if tracking else "pending"
    shipped_at = _parse_iso(data.get("shippedAt"))
    if shipped_at is not None:
        shipment.shipped_at = shipped_at
    elif tracking and shipment.shipped_at is None:
        shipment.shipped_at = utcnow()
    shipment.payload = {
        "shippingCompany": carrier,
        "trackingNo": tracking,
        "shippedAt": data.get("shippedAt"),
    }
    db.session.flush()
    return {"reference": reference, "status": shipment.status, "tracking_no": tracking or None}


def _apply_refund(order: Order, data: dict[str, Any]) -> dict:
    refund_data = data.get("refund") if isinstance(data.get("refund"), dict) else {}
    reference = (str(refund_data.get("id") or "").strip() or f"{order.order_no}:refund")[:128]
    status = map_refund_status(refund_data.get("status") or data.get("refundStatus"))
    amount = _cents_to_yuan(refund_data.get("amount"))
    if amount is None:
        amount = order.amount
    reason = str(refund_data.get("reason") or data.get("refundReason") or "").strip()[:500] or None
    refund = db.session.scalar(
        select(OrderRefund).where(
            OrderRefund.order_id == order.id,
            OrderRefund.external_reference == reference,
        )
    )
    if refund is None:
        refund = OrderRefund(
            order_id=order.id,
            external_reference=reference,
            amount=amount,
            currency=order.currency or "CNY",
            status=status,
            reason=reason,
            payload=data,
        )
        db.session.add(refund)
    else:
        refund.status = status
        refund.amount = amount
        if reason:
            refund.reason = reason
        refund.payload = data

    if status == "succeeded":
        order.aftersale_status = "completed"
    elif status == "rejected":
        order.aftersale_status = "rejected"
    elif status == "failed" and order.aftersale_status != "completed":
        # 退款失败仍待人工处理，回到 requested 而非 completed
        order.aftersale_status = "requested"
    elif status == "processing" and order.aftersale_status in ("none", "requested"):
        order.aftersale_status = "refunding"
    db.session.flush()
    return {"reference": reference, "status": status, "amount": str(amount)}


def _apply_product_review(account: PlatformAccount, data: dict[str, Any]) -> dict:
    """商品审核结果：按 externalId 更新刊登远端状态与快照。"""
    product = data.get("product") if isinstance(data.get("product"), dict) else {}
    external_id = str(product.get("externalId") or "").strip()
    result = str(data.get("result") or product.get("reviewStatus") or "").strip().lower()
    detail: dict[str, Any] = {"external_id": external_id, "result": result, "listing_found": False}
    if not external_id:
        detail["reason"] = "缺少 product.externalId"
        return detail
    listing = db.session.scalar(
        select(PlatformProduct).where(
            PlatformProduct.account_id == account.id,
            PlatformProduct.external_listing_id == external_id,
        )
    )
    if listing is None:
        listing = db.session.scalar(
            select(PlatformProduct).where(
                PlatformProduct.account_id == account.id,
                PlatformProduct.external_sku == external_id,
            )
        )
    if listing is None:
        return detail
    detail["listing_found"] = True
    detail["listing_id"] = listing.id

    status = str(product.get("status") or "").strip()
    if result == "approved":
        listing.remote_status = "active" if status == "listed" else "inactive"
    elif result == "rejected":
        listing.remote_status = "failed"
    title = str(product.get("title") or "").strip()
    if title:
        listing.title = title[:255]
    price = _cents_to_yuan(product.get("price"))
    if price is not None:
        listing.price = price
    try:
        listing.remote_stock = max(0, int(product.get("stock")))
    except (TypeError, ValueError):
        pass
    payload = dict(listing.payload) if isinstance(listing.payload, dict) else {}
    payload["review"] = {
        "result": result,
        "reason": str(data.get("reason") or "")[:500],
        "reviewedAt": data.get("reviewedAt"),
    }
    listing.payload = payload
    listing.last_synced_at = utcnow()

    from app.services.tracing import record_event

    record_event(
        "listing",
        listing.id,
        "listing.reviewed",
        entity_no=external_id,
        status="succeeded" if result == "approved" else "failed",
        message=f"小程序商品审核结果：{result or 'unknown'}",
        detail=detail,
    )
    return detail


def _process_event(
    account: PlatformAccount, event_type: str, body: dict[str, Any]
) -> tuple[str, dict]:
    if event_type not in KNOWN_EVENTS:
        return "ignored", {"reason": f"未处理事件：{event_type or 'unknown'}"}
    data = body.get("data")
    if not isinstance(data, dict):
        return "ignored", {"reason": "data 缺失或不是对象"}
    if event_type in ORDER_EVENTS:
        return "processed", _apply_order_event(account, event_type, data)
    return "processed", _apply_product_review(account, data)


def handle_miniprogram_webhook(*, headers, raw_body: bytes) -> tuple[Any, int]:
    """处理小程序回调：验签 → 幂等落库 → 事件处理；返回响应与 HTTP 状态。"""
    normalized = normalize_headers(headers)
    body = _parse_body(raw_body)
    if body is None:
        return fail("请求体不是合法 JSON", 40001, 400)
    raw_body = raw_body or b""

    accounts = _enabled_accounts()
    if not accounts:
        return fail("未找到已启用的微信小程序店铺，请先绑定令牌", 40901, 409)

    timestamp = normalized.get(HEADER_TIMESTAMP, "")
    signature = normalized.get(HEADER_SIGNATURE, "")
    verify_required = _verify_required()
    account = match_account(
        accounts, timestamp=timestamp, raw_body=raw_body, signature=signature
    )
    if account is not None and verify_required and not _timestamp_acceptable(timestamp):
        return fail("回调时间戳超出允许范围", 40100, 401)
    if account is None:
        if verify_required:
            configured = bool(_global_secret()) or any(_account_secret(item) for item in accounts)
            message = "回调签名校验失败" if configured else (
                "未配置小程序回调签名密钥，请先执行 miniprogram-bind-webhook"
            )
            return fail(message, 40100, 401)
        if len(accounts) > 1:
            return fail("存在多个小程序店铺，未配置回调密钥时无法确定归属", 40901, 409)
        account = accounts[0]

    event_type = resolve_event_type(body, normalized) or "unknown"
    external_id = resolve_delivery_id(body, normalized)
    try:
        event, duplicate = _load_or_create_webhook_event(
            account,
            external_id=external_id,
            event_type=event_type,
            payload=body,
        )
    except IntegrityError:
        # 并发投递同一事件时依赖 (account_id, external_event_id) 唯一键兜底
        db.session.rollback()
        event, duplicate = _load_or_create_webhook_event(
            account,
            external_id=external_id,
            event_type=event_type,
            payload=body,
        )
    if duplicate:
        return ok(
            {
                "duplicate": True,
                "external_event_id": external_id,
                "event": event_type,
                "status": event.status,
            },
            message="重复回调已跳过",
        )

    try:
        final_status, detail = _process_event(account, event_type, body)
        event = db.session.get(WebhookEvent, event.id)
        event.status = final_status
        event.error = None
        event.processed_at = utcnow()
        db.session.commit()
        from app.services.inventory import push_pending_stock

        push_pending_stock()
    except Exception as exc:  # noqa: BLE001 - 统一回写失败状态，让小程序退避重试
        from app.services.inventory import clear_pending_stock_push

        clear_pending_stock_push()
        db.session.rollback()
        event = db.session.get(WebhookEvent, event.id)
        if event is not None:
            event.status = "failed"
            event.error = str(exc)[:1000]
            event.processed_at = utcnow()
            db.session.commit()
        return fail(f"回调处理失败：{exc}", 50001, 500)

    return ok(
        {
            "duplicate": False,
            "external_event_id": external_id,
            "event": event_type,
            "status": final_status,
            **detail,
        }
    )
