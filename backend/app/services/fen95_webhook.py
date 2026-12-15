"""95分开放平台事件回调：验签、幂等落库、按事件类型处理。"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, TypedDict

from flask import current_app, jsonify
from sqlalchemy import or_, select

from app.adapters.fen95 import (
    FEN95_AUDIT_STATUS_KEYS,
    FEN95_AUDIT_STATUS_LABELS,
    fen95_audit_status_info,
    verify_token,
)
from app.common.credentials import decrypt_credentials
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    InventoryLock,
    Order,
    OrderItem,
    OrderRefund,
    Platform,
    PlatformAccount,
    PlatformProduct,
    PlatformProductLog,
    Product,
    ProductSku,
    WebhookEvent,
)
from app.services.order_sync import get_fen95_account, sync_fen95_orders_for_goods_sn

HEADER_ERP = "fen95-external-third-erp-name"
HEADER_MERCHANT = "fen95-external-third"

BARGAIN_EVENT_TYPES = frozenset(
    {
        "goods_buyer_bargain",
        "goods_buyer_accept_bargain_notice",
        "goods_seller_accept_bargain_notice",
        "goods_seller_bargain",
        "goods_seller_accept_bargain",
    }
)
IGNORE_EVENT_TYPES = frozenset({"goods_buyer_pay_timeout"})

ENVELOPE_EVENT_TYPES: dict[int, str] = {
    1: "fen95.buyer_submit",
    2: "fen95.buyer_paid",
    3: "fen95.buyer_cancel",
    4: "fen95.buyer_refund",
    6: "fen95.goods_audit",
    12: "fen95.listing_result",
    17: "fen95.aftersale_push",
    19: "fen95.aftersale_created",
    20: "fen95.buyer_address_changed",
    21: "fen95.batch_inspect_done",
}

DEFAULT_TIMESTAMP_SKEW = 600

_IDEMPOTENCY_DONE = frozenset({"processed", "ignored"})


class IdempotencyUnit(TypedDict):
    payload: dict[str, Any]
    event_type: str
    event_no: int | None
    goods_sn: str


def fen95_callback_response(*, status: int = 0, msg: str = "", data: Any = None, http_status: int = 200):
    """95 分要求的回调响应包（非本系统通用 code/message 格式）。"""
    return jsonify({"status": status, "msg": msg, "data": data}), http_status


def normalize_callback_body(body: dict[str, Any]) -> dict[str, Any]:
    """解包 {event, data, timestamp} 信封，并与平铺 JSON 统一为同一结构。"""
    if not isinstance(body, dict):
        return {}
    event_raw = body.get("event")
    event_no: int | None = None
    if event_raw is not None:
        try:
            event_no = int(event_raw)
        except (TypeError, ValueError):
            event_no = None
    data = body.get("data")
    if event_no is not None and isinstance(data, dict):
        merged: dict[str, Any] = dict(data)
        merged["_envelope_event"] = event_no
        if body.get("timestamp") is not None:
            merged["_envelope_timestamp"] = body.get("timestamp")
        if body.get("_requestId"):
            merged["_requestId"] = body.get("_requestId")
        return merged
    return dict(body)


def infer_event_type(body: dict[str, Any]) -> str:
    explicit = str(body.get("event_type") or "").strip()
    if explicit:
        return explicit
    envelope_event = body.get("_envelope_event")
    if envelope_event is not None:
        try:
            mapped = ENVELOPE_EVENT_TYPES.get(int(envelope_event))
            if mapped:
                return mapped
        except (TypeError, ValueError):
            pass
    if isinstance(body.get("list"), list) and body.get("list"):
        return "fen95.aftersale_push"
    if body.get("mother_no") and body.get("total_order_count") is not None:
        return "fen95.batch_inspect_done"
    if body.get("merchant_sku_code") and body.get("order_number") and not body.get("goods_sn"):
        return "fen95.buyer_address_changed"
    if body.get("goods_belong") and body.get("goods_sn") and not body.get("pay_time"):
        return "fen95.aftersale_created"
    if body.get("audit_status") is not None:
        return "fen95.goods_audit"
    if body.get("result") is not None and body.get("shelves_time") is not None:
        return "fen95.listing_result"
    if body.get("pay_time"):
        return "fen95.buyer_paid"
    if body.get("order_time"):
        return "fen95.buyer_submit"
    if body.get("cancel_reason"):
        return "fen95.buyer_refund"
    if body.get("order_type") is not None and not body.get("pay_time") and not body.get("order_time"):
        return "fen95.buyer_cancel"
    return "fen95.unknown"


def iter_idempotency_units(body: dict[str, Any], event_type: str) -> list[IdempotencyUnit]:
    """将一次 HTTP 回调拆成幂等处理单元（事件 17 按 list 行拆分）。"""
    event_no_raw = body.get("_envelope_event")
    event_no: int | None = None
    if event_no_raw is not None:
        try:
            event_no = int(event_no_raw)
        except (TypeError, ValueError):
            event_no = None

    if event_type == "fen95.aftersale_push" and isinstance(body.get("list"), list):
        units: list[IdempotencyUnit] = []
        for row in body.get("list") or []:
            if not isinstance(row, dict):
                continue
            goods_sn = str(row.get("goods_sn") or "").strip()
            units.append(
                {
                    "payload": row,
                    "event_type": "fen95.aftersale_push",
                    "event_no": 17,
                    "goods_sn": goods_sn,
                }
            )
        if units:
            return units

    goods_sn = str(body.get("goods_sn") or "").strip()
    if not goods_sn and isinstance(body.get("data"), dict):
        goods_sn = str(body["data"].get("goods_sn") or "").strip()
    return [
        {
            "payload": body,
            "event_type": event_type,
            "event_no": event_no,
            "goods_sn": goods_sn,
        }
    ]


def _stable_hash(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"[:128]


def external_event_id_for_unit(unit: IdempotencyUnit) -> str:
    payload = unit["payload"]
    event_type = unit["event_type"]
    event_no = unit.get("event_no")

    request_id = str(payload.get("_requestId") or payload.get("requestId") or "").strip()
    if request_id:
        return request_id[:128]

    if event_type == "fen95.aftersale_push":
        order_number = str(payload.get("order_number") or "").strip()
        goods_sn = str(payload.get("goods_sn") or "").strip()
        status = str(payload.get("refund_order_status") or "").strip()
        determine_time = str(payload.get("determine_time") or "").strip()
        refund_time = str(payload.get("refund_seller_time") or "").strip()
        material = "|".join((order_number, goods_sn, status, determine_time, refund_time))
        return _stable_hash("e17", material)

    if event_type == "fen95.batch_inspect_done":
        mother_no = str(payload.get("mother_no") or "").strip()
        ts = str(payload.get("_envelope_timestamp") or "").strip()
        material = "|".join(
            (
                mother_no,
                str(payload.get("total_order_count")),
                str(payload.get("verified_order_count")),
                str(payload.get("unverified_order_count")),
                ts,
            )
        )
        return _stable_hash("e21", material)

    if event_type == "fen95.buyer_address_changed":
        material = "|".join(
            (
                str(payload.get("order_number") or ""),
                str(payload.get("merchant_sku_code") or ""),
                str(payload.get("_envelope_timestamp") or ""),
            )
        )
        return _stable_hash("e20", material)

    if event_type == "fen95.aftersale_created":
        material = "|".join(
            (
                str(payload.get("goods_sn") or ""),
                str(payload.get("goods_belong") or ""),
                str(payload.get("merchant_sku_code") or ""),
                str(payload.get("order_number") or ""),
            )
        )
        return _stable_hash("e19", material)

    if event_no is not None and event_no in ENVELOPE_EVENT_TYPES:
        goods_sn = str(payload.get("goods_sn") or "").strip()
        material = json.dumps(
            {"event_no": event_no, "goods_sn": goods_sn, "payload": payload},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return _stable_hash(f"e{event_no}", material)

    return external_event_id(payload, event_type)


def external_event_id(body: dict[str, Any], event_type: str) -> str:
    unit: IdempotencyUnit = {
        "payload": body,
        "event_type": event_type,
        "event_no": body.get("_envelope_event") if isinstance(body.get("_envelope_event"), int) else None,
        "goods_sn": str(body.get("goods_sn") or "").strip(),
    }
    if unit["event_no"] is None and body.get("_envelope_event") is not None:
        try:
            unit["event_no"] = int(body.get("_envelope_event"))
        except (TypeError, ValueError):
            pass
    return external_event_id_for_unit(unit)


def _webhook_verify_enabled(account: PlatformAccount | None) -> bool:
    config = account.config if account and isinstance(account.config, dict) else {}
    if "webhook_verify" in config:
        return bool(config.get("webhook_verify"))
    return bool(current_app.config.get("FEN95_WEBHOOK_VERIFY", True))


def _account_secrets(account: PlatformAccount) -> tuple[str, str]:
    creds = decrypt_credentials(account.credentials_ciphertext) if account.credentials_ciphertext else {}
    creds = creds if isinstance(creds, dict) else {}
    merchant_secret = str(creds.get("merchant_secret") or "").strip()
    erp_secret = str(creds.get("erp_secret") or current_app.config.get("FEN95_ERP_SECRET") or "").strip()
    return merchant_secret, erp_secret


def find_fen95_account(erp_header: str | None, merchant_header: str | None) -> PlatformAccount | None:
    erp_header = str(erp_header or "").strip()
    merchant_header = str(merchant_header or "").strip()
    stmt = (
        select(PlatformAccount)
        .join(Platform, Platform.id == PlatformAccount.platform_id)
        .where(Platform.code == "fen95", PlatformAccount.status == "enabled")
    )
    accounts = list(db.session.scalars(stmt.order_by(PlatformAccount.id)))
    if erp_header and merchant_header:
        for account in accounts:
            config = account.config if isinstance(account.config, dict) else {}
            creds = (
                decrypt_credentials(account.credentials_ciphertext) if account.credentials_ciphertext else {}
            ) or {}
            erp_name = str(config.get("erp_header_name") or creds.get("erp_header_name") or "").strip()
            merchant_name = str(
                config.get("merchant_header_name")
                or creds.get("merchant_header_name")
                or creds.get("merchant_third")
                or ""
            ).strip()
            if erp_name == erp_header and merchant_name == merchant_header:
                return account
        return None
    if len(accounts) == 1:
        return accounts[0]
    return get_fen95_account()


def merge_callback_params(query: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    """合并 URL query 与回调消息体（辅助取字段用；验签只使用消息体参数）。"""
    merged: dict[str, Any] = {}
    for key, value in query.items():
        if value is not None:
            merged[str(key)] = value
    for key, value in (body or {}).items():
        if value is not None:
            merged[str(key)] = value
    return merged


def callback_sign_params(body: dict[str, Any]) -> dict[str, Any]:
    """回调验签参数：仅回调消息体字段（含 _requestId），排除 token。

    95分回调文档：URL 上的 timestamp 不参与签名，_requestId 参与签名；
    消息体字段可能随业务增减，因此动态取全部字段参与验签。
    """
    params: dict[str, Any] = {}
    for key, value in (body or {}).items():
        if value is None:
            continue
        name = str(key)
        if name == "token":
            continue
        params[name] = value
    return params


def callback_token(query: dict[str, str], body: dict[str, Any]) -> str:
    return str((query or {}).get("token") or (body or {}).get("token") or "").strip()


def callback_timestamp(query: dict[str, str], body: dict[str, Any]) -> Any:
    raw = (query or {}).get("timestamp")
    if raw not in (None, ""):
        return raw
    return (body or {}).get("timestamp")


def verify_callback_signature(
    params: dict[str, Any],
    *,
    account: PlatformAccount,
    token: str | None = None,
    timestamp: Any = None,
) -> bool:
    """校验 95分回调签名。

    params 只传入回调消息体参数（不含 URL 的 token/timestamp）；
    token 缺省取 params["token"]，timestamp 仅用于时效校验、不参与签名。
    """
    expected_token = str(token if token is not None else (params or {}).get("token") or "").strip()
    sign_params = {str(key): value for key, value in (params or {}).items() if str(key) != "token"}
    merchant_secret, erp_secret = _account_secrets(account)
    if not verify_token(sign_params, expected_token, merchant_secret=merchant_secret, erp_secret=erp_secret):
        return False
    timestamp_raw = timestamp if timestamp not in (None, "") else sign_params.get("timestamp")
    if timestamp_raw is None or str(timestamp_raw).strip() == "":
        return True
    try:
        timestamp_value = int(timestamp_raw)
    except (TypeError, ValueError):
        return False
    skew = int(current_app.config.get("FEN95_WEBHOOK_TIMESTAMP_SKEW", DEFAULT_TIMESTAMP_SKEW))
    if skew <= 0:
        return True
    return abs(int(time.time()) - timestamp_value) <= skew


def _find_order(
    account: PlatformAccount,
    *,
    order_number: str | None = None,
    goods_sn: str | None = None,
) -> Order | None:
    order_number = str(order_number or "").strip()
    goods_sn = str(goods_sn or "").strip()
    if order_number:
        order = db.session.scalar(
            select(Order).where(
                Order.account_id == account.id,
                or_(Order.external_order_id == order_number, Order.order_no == order_number),
            )
        )
        if order is not None:
            return order
    if goods_sn:
        return db.session.scalar(
            select(Order).where(
                Order.account_id == account.id,
                or_(Order.external_order_id == goods_sn, Order.order_no == goods_sn),
            )
        )
    return None


def _map_aftersale_status(row: dict[str, Any]) -> str:
    refund_flag = row.get("refund")
    status_text = str(row.get("refund_order_status") or "").strip()
    determine = str(row.get("determine_status") or "").strip()
    if "驳回" in status_text or "拒绝" in status_text:
        return "rejected"
    if "完成" in status_text or "成功" in status_text:
        return "completed"
    if refund_flag in (1, "1", True) or "退款" in status_text:
        return "refunding"
    if determine or "判定" in status_text or "处理" in status_text:
        return "requested"
    return "requested"


def _map_refund_row_status(row: dict[str, Any]) -> str:
    status_text = str(row.get("refund_order_status") or "").strip()
    if "完成" in status_text or "成功" in status_text:
        return "succeeded"
    if "驳回" in status_text or "拒绝" in status_text:
        return "rejected"
    if "失败" in status_text:
        return "failed"
    return "processing"


def _apply_aftersale_push(account: PlatformAccount, row: dict[str, Any]) -> dict[str, Any]:
    goods_sn = str(row.get("goods_sn") or "").strip()
    order_number = str(row.get("order_number") or "").strip()
    order = _find_order(account, order_number=order_number or None, goods_sn=goods_sn or None)
    if order is None and goods_sn:
        sync_fen95_orders_for_goods_sn(account, goods_sn)
        order = _find_order(account, order_number=order_number or None, goods_sn=goods_sn or None)
    if order is None:
        return {"order_found": False, "goods_sn": goods_sn, "order_number": order_number}

    previous_aftersale = order.aftersale_status
    order.aftersale_status = _map_aftersale_status(row)
    reason = str(row.get("refund_reason_type") or "")[:500] or None
    if previous_aftersale == "none" and order.aftersale_status != "none":
        _notify_aftersale(account, order, order.aftersale_status, reason or "")
    ref_key = order_number or order.external_order_id
    refund = db.session.scalar(
        select(OrderRefund).where(
            OrderRefund.order_id == order.id,
            OrderRefund.external_reference == ref_key,
        )
    )
    status = _map_refund_row_status(row)
    if refund is None:
        refund = OrderRefund(
            order_id=order.id,
            external_reference=ref_key[:128],
            amount=order.amount,
            currency=order.currency,
            status=status,
            reason=reason,
            payload=row,
        )
        db.session.add(refund)
    else:
        refund.status = status
        if reason:
            refund.reason = reason
        refund.payload = row
    db.session.flush()
    return {"order_found": True, "order_id": order.id, "aftersale_status": order.aftersale_status}


def _apply_aftersale_created(account: PlatformAccount, body: dict[str, Any]) -> dict[str, Any]:
    goods_sn = str(body.get("goods_sn") or "").strip()
    order = _find_order(account, goods_sn=goods_sn or None)
    if order is None and goods_sn:
        sync_fen95_orders_for_goods_sn(account, goods_sn)
        order = _find_order(account, goods_sn=goods_sn)
    if order is None:
        return {"order_found": False, "goods_sn": goods_sn}
    if order.aftersale_status == "none":
        order.aftersale_status = "requested"
        _notify_aftersale(account, order, "requested")
    return {"order_found": True, "order_id": order.id, "aftersale_status": order.aftersale_status}


def _notify_aftersale(account: PlatformAccount, order: Order, status: str, reason: str = "") -> None:
    from app.services.notifications import notify

    notify(
        "order.aftersale",
        f"售后申请 {order.order_no}",
        level="warning",
        payload={
            "link": "/orders/aftersales",
            "order_no": order.order_no,
            "shop": account.shop_name,
            "aftersale_status": status,
            "reason": reason[:500],
        },
    )


def _listing_for_goods_sn(account: PlatformAccount, goods_sn: str) -> PlatformProduct | None:
    if not goods_sn:
        return None
    return db.session.scalar(
        select(PlatformProduct).where(
            PlatformProduct.account_id == account.id,
            PlatformProduct.external_listing_id == goods_sn,
        )
    )


def _clear_fen95_pending(meta: dict[str, Any]) -> None:
    """清理提交修改/重新上架后的异步处理标记（收到审核/上架结果即结束等待）。"""
    from app.services.publishing import _FEN95_AUDIT_PENDING_KEY

    meta.pop(_FEN95_AUDIT_PENDING_KEY, None)


def _mark_fen95_pending(meta: dict[str, Any], now: Any | None = None) -> None:
    """记录审核中时间：定时核对在等待平台审核期间不覆盖本地审核中状态。"""
    from app.services.publishing import _FEN95_AUDIT_PENDING_KEY

    meta[_FEN95_AUDIT_PENDING_KEY] = (now or utcnow()).isoformat()


def _reconcile_listing_if_exists(account: PlatformAccount, goods_sn: str) -> bool:
    listing = _listing_for_goods_sn(account, goods_sn)
    if listing is None:
        return False
    from app.services.publishing import reconcile_platform_product

    reconcile_platform_product(listing.id)
    return True


def _fen95_audit_meta(
    audit_status: int | None,
    *,
    reason: str,
    retrieve_info: Any = None,
    source: str,
) -> dict[str, Any]:
    """统一构造 95分审核状态（3.3：0 待审核 / 1 审核通过 / 2 审核不通过 / 3 退回修改）。"""
    info = fen95_audit_status_info(audit_status)
    return {
        "status": audit_status,
        "key": info["key"],
        "label": info["label"],
        "reason": reason,
        "retrieve_info": retrieve_info,
        "source": source,
        "received_at": utcnow().isoformat(),
    }


def _append_listing_log(
    listing: PlatformProduct,
    *,
    action: str,
    external_id: str,
    result: str,
    error_category: str | None = None,
    error: str | None = None,
    request_snapshot: Any = None,
    response_snapshot: Any = None,
) -> None:
    now = utcnow()
    db.session.add(
        PlatformProductLog(
            platform_product_id=listing.id,
            action=action,
            idempotency_key=external_id[:128],
            result=result,
            error_category=error_category,
            error=error[:1000] if error else None,
            started_at=now,
            finished_at=now,
            request_snapshot=request_snapshot,
            response_snapshot=response_snapshot,
        )
    )


def _notify_fen95_listing_issue(
    account: PlatformAccount,
    listing: PlatformProduct,
    *,
    notice_type: str,
    headline: str,
    reason: str,
    goods_sn: str,
) -> None:
    from app.services.notifications import notify

    sku = db.session.get(ProductSku, listing.sku_id)
    product = db.session.get(Product, sku.product_id) if sku is not None else None
    title = product.title if product is not None else goods_sn
    notify(
        notice_type,
        f"95分{headline}：{title}",
        level="warning",
        payload={
            "link": "/publishing/records",
            "platform": "95分",
            "shop": account.shop_name,
            "goods_sn": goods_sn,
            "product_no": product.product_no if product is not None else "",
            "sku_code": sku.sku_code if sku is not None else "",
            "reason": (reason or "")[:500],
        },
    )


def _apply_goods_audit(
    account: PlatformAccount, payload: dict[str, Any], goods_sn: str
) -> dict[str, Any]:
    """事件 6 商品审核任务：按 3.3 审核状态落库并更新挂售状态。

    0 待审核：保持审核中；1 审核通过：以 goodsInfo 实际状态为准核对；
    2 审核不通过：失败且不可修改；3 退回修改：失败但允许修改信息重提。
    """
    detail: dict[str, Any] = {"goods_sn": goods_sn, "matched": False, "reconciled": False}
    listing = _listing_for_goods_sn(account, goods_sn)
    if listing is None:
        return detail
    detail["matched"] = True
    info = fen95_audit_status_info(payload.get("audit_status"))
    audit_status = info["code"]
    reason = str(payload.get("reason") or "").strip()
    meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
    meta["fen95_audit"] = _fen95_audit_meta(
        audit_status,
        reason=reason,
        retrieve_info=payload.get("retrieve_info"),
        source="goods_audit",
    )
    detail["audit_status"] = audit_status
    now = utcnow()
    external_id = str(
        payload.get("_requestId") or f"goods_audit:{goods_sn}:{audit_status}:{reason}"
    )
    if audit_status == 0:
        _mark_fen95_pending(meta, now)
        listing.payload = meta
        listing.remote_status = "publishing"
        listing.last_synced_at = now
        _append_listing_log(
            listing,
            action="goods_audit",
            external_id=external_id,
            result="pending",
            error_category="audit_pending",
            request_snapshot=payload,
            response_snapshot={"remote_status": listing.remote_status},
        )
        db.session.commit()
        detail["remote_status"] = listing.remote_status
        return detail
    _clear_fen95_pending(meta)
    listing.payload = meta
    if audit_status in (2, 3):
        listing.remote_status = "failed"
        listing.last_synced_at = now
        headline = "审核不通过" if audit_status == 2 else "退回修改"
        _append_listing_log(
            listing,
            action="goods_audit",
            external_id=external_id,
            result="failed",
            error_category="audit_rejected" if audit_status == 2 else "audit_returned",
            error=reason or headline,
            request_snapshot=payload,
            response_snapshot={"remote_status": listing.remote_status},
        )
        _notify_fen95_listing_issue(
            account,
            listing,
            notice_type="listing.audit_rejected",
            headline=headline,
            reason=reason or headline,
            goods_sn=goods_sn,
        )
        db.session.commit()
        detail["remote_status"] = listing.remote_status
        return detail
    db.session.commit()
    detail["reconciled"] = _reconcile_listing_if_exists(account, goods_sn)
    return detail


def _apply_listing_result(
    account: PlatformAccount, payload: dict[str, Any], goods_sn: str
) -> dict[str, Any]:
    """事件 12 订单上架结果：成功按 goodsInfo 核对为出售中；失败标记失败并通知。"""
    detail: dict[str, Any] = {"goods_sn": goods_sn, "matched": False, "reconciled": False}
    listing = _listing_for_goods_sn(account, goods_sn)
    if listing is None:
        return detail
    detail["matched"] = True
    raw_result = payload.get("result")
    try:
        result_code = int(raw_result) if raw_result is not None else None
    except (TypeError, ValueError):
        result_code = None
    remark = str(payload.get("remark") or "").strip()
    meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
    meta["fen95_listing_result"] = {
        "result": result_code,
        "remark": remark,
        "shelves_time": payload.get("shelves_time"),
        "received_at": utcnow().isoformat(),
    }
    _clear_fen95_pending(meta)
    listing.payload = meta
    detail["result"] = result_code
    if result_code == 2:
        listing.remote_status = "failed"
        listing.last_synced_at = utcnow()
        _append_listing_log(
            listing,
            action="listing_result",
            external_id=str(
                payload.get("_requestId") or f"listing_result:{goods_sn}:{remark}"
            ),
            result="failed",
            error_category="listing_failed",
            error=remark or "95分订单上架失败",
            request_snapshot=payload,
            response_snapshot={"remote_status": listing.remote_status},
        )
        _notify_fen95_listing_issue(
            account,
            listing,
            notice_type="listing.publish_failed",
            headline="上架失败",
            reason=remark or "订单上架失败",
            goods_sn=goods_sn,
        )
        db.session.commit()
        detail["remote_status"] = listing.remote_status
        return detail
    db.session.commit()
    detail["reconciled"] = _reconcile_listing_if_exists(account, goods_sn)
    return detail


def _should_sync_order(event_type: str, body: dict[str, Any]) -> bool:
    if event_type in IGNORE_EVENT_TYPES or event_type in BARGAIN_EVENT_TYPES:
        return False
    if event_type in (
        "fen95.goods_audit",
        "fen95.listing_result",
        "fen95.aftersale_push",
        "fen95.aftersale_created",
        "fen95.buyer_address_changed",
        "fen95.batch_inspect_done",
    ):
        return False
    if body.get("pay_time") or body.get("order_time") or body.get("cancel_reason"):
        return True
    if event_type.startswith("fen95.buyer_"):
        return True
    return bool(str(body.get("goods_sn") or "").strip()) and event_type not in BARGAIN_EVENT_TYPES


def _process_unit(account: PlatformAccount, unit: IdempotencyUnit) -> tuple[str, dict[str, Any], str | None]:
    """处理单个幂等单元，返回 (final_status, detail, error)。"""
    event_type = unit["event_type"]
    payload = unit["payload"]
    goods_sn = unit["goods_sn"]
    detail: dict[str, Any] = {"event_type": event_type, "goods_sn": goods_sn}

    if event_type in IGNORE_EVENT_TYPES:
        detail["ignored"] = True
        return "ignored", detail, None
    if event_type == "fen95.aftersale_push":
        detail["aftersale"] = _apply_aftersale_push(account, payload)
        return "processed", detail, None
    if event_type == "fen95.aftersale_created":
        detail["aftersale"] = _apply_aftersale_created(account, payload)
        return "processed", detail, None
    if event_type == "fen95.buyer_address_changed":
        order_number = str(payload.get("order_number") or "").strip()
        order = _find_order(account, order_number=order_number or None)
        detail["order_found"] = order is not None
        detail["order_number"] = order_number
        if order is not None and goods_sn:
            sync_fen95_orders_for_goods_sn(account, goods_sn)
        elif order is None and order_number:
            detail["note"] = "address_change_recorded"
        return "processed", detail, None
    if event_type == "fen95.batch_inspect_done":
        detail["batch"] = {
            "mother_no": payload.get("mother_no"),
            "total_order_count": payload.get("total_order_count"),
            "verified_order_count": payload.get("verified_order_count"),
            "unverified_order_count": payload.get("unverified_order_count"),
        }
        return "processed", detail, None
    if event_type == "fen95.goods_audit" or payload.get("audit_status") is not None:
        detail["audit"] = _apply_goods_audit(account, payload, goods_sn)
        detail["reconciled"] = bool(detail["audit"].get("reconciled"))
        return "processed", detail, None
    if event_type == "fen95.listing_result":
        detail["listing_result"] = _apply_listing_result(account, payload, goods_sn)
        detail["reconciled"] = bool(detail["listing_result"].get("reconciled"))
        return "processed", detail, None
    if event_type in BARGAIN_EVENT_TYPES:
        detail["bargain"] = True
        return "processed", detail, None
    if _should_sync_order(event_type, payload):
        if not goods_sn:
            detail["ignored"] = True
            detail["reason"] = "missing goods_sn"
            return "ignored", detail, None
        stats = sync_fen95_orders_for_goods_sn(account, goods_sn)
        detail["order_sync"] = stats
        error = "部分订单写入失败" if stats.get("failed", 0) else None
        status = "processed" if stats.get("failed", 0) == 0 else "failed"
        return status, detail, error
    if goods_sn:
        stats = sync_fen95_orders_for_goods_sn(account, goods_sn)
        detail["order_sync"] = stats
        error = "部分订单写入失败" if stats.get("failed", 0) else None
        status = "processed" if stats.get("failed", 0) == 0 else "failed"
        return status, detail, error
    detail["ignored"] = True
    return "ignored", detail, None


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


def _record_rejected_webhook(
    account: PlatformAccount,
    *,
    event_type: str,
    payload: dict[str, Any],
    error: str,
) -> None:
    """把验签/参数校验失败的回调也写入 webhook_events（status=rejected），便于追踪排查。"""
    try:
        body = payload if isinstance(payload, dict) else {}
        request_id = str(body.get("_requestId") or body.get("requestId") or "").strip()
        external_id = (
            request_id[:128]
            if request_id
            else _stable_hash(
                "rejected",
                json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            )
        )
        existing = db.session.scalar(
            select(WebhookEvent).where(
                WebhookEvent.account_id == account.id,
                WebhookEvent.external_event_id == external_id,
            )
        )
        if existing is not None and existing.status in _IDEMPOTENCY_DONE:
            return
        if existing is None:
            existing = WebhookEvent(
                account_id=account.id,
                external_event_id=external_id,
                event_type=event_type[:64],
                payload=body,
                status="rejected",
                error=error[:1000],
                processed_at=utcnow(),
            )
            db.session.add(existing)
        else:
            existing.event_type = event_type[:64]
            existing.payload = body
            existing.status = "rejected"
            existing.error = error[:1000]
            existing.processed_at = utcnow()
        db.session.commit()
    except Exception:  # noqa: BLE001 - 记录失败不影响回调响应
        db.session.rollback()


def handle_fen95_webhook(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    if not isinstance(body, dict):
        body = {}

    account = find_fen95_account(headers.get(HEADER_ERP), headers.get(HEADER_MERCHANT))
    if account is None:
        return fen95_callback_response(status=90001, msg="未找到对应 95 分店铺", http_status=409)

    if _webhook_verify_enabled(account):
        if not verify_callback_signature(
            callback_sign_params(body),
            account=account,
            token=callback_token(query, body),
            timestamp=callback_timestamp(query, body),
        ):
            _record_rejected_webhook(
                account,
                event_type=infer_event_type(body),
                payload=body,
                error="签名校验失败",
            )
            return fen95_callback_response(status=90001, msg="签名校验失败", http_status=401)

    normalized = normalize_callback_body(body)
    root_event_type = infer_event_type(normalized)
    units = iter_idempotency_units(normalized, root_event_type)

    unit_results: list[dict[str, Any]] = []
    try:
        for unit in units:
            external_id = external_event_id_for_unit(unit)
            wh, is_duplicate = _load_or_create_webhook_event(
                account,
                external_id=external_id,
                event_type=unit["event_type"],
                payload=unit["payload"],
            )
            if is_duplicate:
                unit_results.append(
                    {
                        "duplicate": True,
                        "external_event_id": external_id,
                        "event_type": unit["event_type"],
                        "webhook_event_id": wh.id,
                        "status": wh.status,
                    }
                )
                continue

            try:
                final_status, detail, error = _process_unit(account, unit)
                wh.status = final_status
                wh.error = error
                wh.processed_at = utcnow()
                db.session.commit()
                unit_results.append(
                    {
                        "duplicate": False,
                        "external_event_id": external_id,
                        "webhook_event_id": wh.id,
                        "status": final_status,
                        **detail,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                db.session.rollback()
                wh = db.session.get(WebhookEvent, wh.id)
                if wh is not None:
                    wh.status = "failed"
                    wh.error = str(exc)[:1000]
                    wh.processed_at = utcnow()
                    db.session.commit()
                raise

        return fen95_callback_response(
            data={
                "event_type": root_event_type,
                "units": len(units),
                "results": unit_results,
            }
        )
    except Exception as exc:  # noqa: BLE001
        return fen95_callback_response(status=90000, msg=f"回调处理失败：{exc}", http_status=500)


ORDER_CREATE_EVENT_TYPE = "fen95.order_create"
_ORDER_CREATE_RESERVE_PREFIX = "fen95:order_create:"


def order_create_event_id(goods_sn: str, order_time: str, order_type: str) -> str:
    """下单回调幂等键：同一订单（goods_sn + order_time + order_type）重复回调只处理一次。"""
    material = "|".join((goods_sn or "", order_time or "na", order_type or "na"))
    return _stable_hash("order_create", material)


def _extract_order_create_fields(body: dict[str, Any]) -> tuple[str, str, str]:
    goods_sn = str(body.get("goods_sn") or "").strip()
    order_time = str(body.get("order_time") or "").strip()
    order_type_raw = body.get("order_type")
    if order_type_raw is None:
        order_type_raw = body.get("order_type:")  # 兼容文档示例里键名带冒号的写法
    order_type = "" if order_type_raw is None else str(order_type_raw).strip()
    return goods_sn, order_time, order_type


def _find_lockable_order_item(account: PlatformAccount, sku_id: int) -> Any:
    """找到该 SKU 最新、尚未锁定库存的有效订单行。"""
    from app.models.entities import InventoryLock, OrderItem

    stmt = (
        select(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.account_id == account.id,
            OrderItem.sku_id == int(sku_id),
            Order.payment_status != "cancelled",
            Order.fulfillment_status.notin_(("cancelled", "shipped", "completed")),
        )
        .order_by(Order.created_at.desc(), OrderItem.id.desc())
        .limit(20)
    )
    for item in db.session.scalars(stmt):
        lock = db.session.scalar(
            select(InventoryLock)
            .where(InventoryLock.order_item_id == item.id)
            .order_by(InventoryLock.id.desc())
        )
        if lock is None or lock.status == "released":
            return item
    return None


def _has_locked_order_item(account: PlatformAccount, sku_id: int) -> bool:
    """该 SKU 是否已有订单行锁定库存（下单回调发生在订单生成之后，同步即已锁好）。"""
    from app.models.entities import InventoryLock, OrderItem

    row = db.session.execute(
        select(InventoryLock.id)
        .join(OrderItem, OrderItem.id == InventoryLock.order_item_id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.account_id == account.id,
            OrderItem.sku_id == int(sku_id),
            InventoryLock.status == "locked",
            Order.payment_status != "cancelled",
            Order.fulfillment_status.notin_(("cancelled",)),
        )
        .limit(1)
    ).first()
    return row is not None


def _apply_order_create_lock(
    account: PlatformAccount,
    *,
    goods_sn: str,
    order_time: str,
    order_type: str,
) -> dict[str, Any]:
    """95分买家下单：优先锁对应订单行；订单未同步到时落匿名回调锁（幂等键防重）。"""
    from app.services.inventory import apply_movement, reserve_order_item

    listing = db.session.scalar(
        select(PlatformProduct).where(
            PlatformProduct.account_id == account.id,
            PlatformProduct.external_listing_id == goods_sn,
        )
    )
    if listing is None:
        raise ValueError("商品不存在")
    if listing.sku_id is None:
        raise ValueError("商品未关联 SKU")

    sync_stats: dict[str, Any]
    try:
        sync_stats = {"ok": True, **sync_fen95_orders_for_goods_sn(account, goods_sn)}
    except Exception as exc:  # noqa: BLE001 - 订单拉取失败不阻塞锁库存
        db.session.rollback()
        sync_stats = {"ok": False, "error": str(exc)[:200]}

    item = _find_lockable_order_item(account, int(listing.sku_id))
    if item is not None:
        reserve_order_item(item)
        return {
            "mode": "order_item",
            "order_id": item.order_id,
            "order_item_id": item.id,
            "sync": sync_stats,
        }

    if _has_locked_order_item(account, int(listing.sku_id)):
        # 订单同步时已锁定库存（下单回调发生在订单生成之后），视为成功
        return {"mode": "order_item_locked", "idempotent": True, "sync": sync_stats}

    result = apply_movement(
        sku_id=int(listing.sku_id),
        warehouse_id=None,
        movement="reserve",
        qty=1,
        event_key=f"{_ORDER_CREATE_RESERVE_PREFIX}{goods_sn}:{order_time or 'na'}:{order_type or 'na'}",
        remark=f"95分下单锁库存 {goods_sn}",
    )
    return {
        "mode": "callback_lock",
        "sku_id": int(listing.sku_id),
        "replayed": result.replayed,
        "sync": sync_stats,
    }


def handle_fen95_order_create_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.1 买家下单回调：通知锁库存；多人同时下单会重复回调，按订单幂等。"""
    from app.services.inventory import InventoryError

    if not isinstance(body, dict):
        body = {}
    account = find_fen95_account(headers.get(HEADER_ERP), headers.get(HEADER_MERCHANT))
    if account is None:
        return fen95_callback_response(status=90001, msg="未找到对应 95 分店铺", http_status=409)

    goods_sn, order_time, order_type = _extract_order_create_fields(body)
    if not goods_sn:
        _record_rejected_webhook(
            account, event_type=ORDER_CREATE_EVENT_TYPE, payload=body, error="缺少 goods_sn"
        )
        return fen95_callback_response(status=1, msg="缺少 goods_sn")

    token = callback_token(query, body)
    if token:
        # 携带 token 时必须验签；未携带时跳过（下单回调文档未要求签名）
        if not verify_callback_signature(
            callback_sign_params(body),
            account=account,
            token=token,
            timestamp=callback_timestamp(query, body),
        ):
            _record_rejected_webhook(
                account, event_type=ORDER_CREATE_EVENT_TYPE, payload=body, error="签名校验失败"
            )
            return fen95_callback_response(status=90001, msg="签名校验失败", http_status=401)

    external_id = order_create_event_id(goods_sn, order_time, order_type)
    wh, is_duplicate = _load_or_create_webhook_event(
        account,
        external_id=external_id,
        event_type=ORDER_CREATE_EVENT_TYPE,
        payload=body,
    )
    if is_duplicate:
        return fen95_callback_response(
            data={"duplicate": True, "webhook_event_id": wh.id, "status": wh.status}
        )

    try:
        detail = _apply_order_create_lock(
            account, goods_sn=goods_sn, order_time=order_time, order_type=order_type
        )
    except (InventoryError, ValueError) as exc:
        message = getattr(exc, "message", None) or str(exc)
        db.session.rollback()
        failed = db.session.get(WebhookEvent, wh.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = message[:1000]
            failed.processed_at = utcnow()
        db.session.commit()
        return fen95_callback_response(status=1, msg=message or "锁库存失败")
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        failed = db.session.get(WebhookEvent, wh.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:1000]
            failed.processed_at = utcnow()
        db.session.commit()
        return fen95_callback_response(status=90000, msg=f"回调处理失败：{exc}", http_status=500)

    processed = db.session.get(WebhookEvent, wh.id)
    if processed is not None:
        processed.status = "processed"
        processed.processed_at = utcnow()
    db.session.commit()
    return fen95_callback_response(status=0, msg="操作成功", data=detail)


ORDER_PAID_EVENT_TYPE = "fen95.order_paid"


def _content_event_id(prefix: str, body: dict[str, Any], query: dict[str, str]) -> str:
    """支付/取消类回调的幂等键：优先 requestId；无时用内容+时间戳。
    订单同步与库存释放本身幂等，重复回调安全。"""
    request_id = str(body.get("_requestId") or body.get("requestId") or "").strip()
    if request_id:
        return request_id[:128]
    goods_sn, _order_time, order_type = _extract_order_create_fields(body)
    material = "|".join(
        (
            goods_sn,
            order_type or "na",
            str(body.get("timestamp") or query.get("timestamp") or ""),
            json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
    )
    return _stable_hash(prefix, material)


def order_paid_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("order_paid", body, query)


def _process_order_sync_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
    event_type: str,
    event_id_func: Any,
    fail_label: str,
) -> tuple[Any, int]:
    """支付/发货回调共用：验签 → 幂等 → 同步订单状态。"""
    if not isinstance(body, dict):
        body = {}
    account = find_fen95_account(headers.get(HEADER_ERP), headers.get(HEADER_MERCHANT))
    if account is None:
        return fen95_callback_response(status=90001, msg="未找到对应 95 分店铺", http_status=409)

    goods_sn, _order_time, order_type = _extract_order_create_fields(body)
    if not goods_sn:
        _record_rejected_webhook(account, event_type=event_type, payload=body, error="缺少 goods_sn")
        return fen95_callback_response(status=1, msg="缺少 goods_sn")

    token = callback_token(query, body)
    if token:
        # 携带 token 时必须验签；未携带时跳过（支付/发货回调文档未要求签名）
        if not verify_callback_signature(
            callback_sign_params(body),
            account=account,
            token=token,
            timestamp=callback_timestamp(query, body),
        ):
            _record_rejected_webhook(
                account, event_type=event_type, payload=body, error="签名校验失败"
            )
            return fen95_callback_response(status=90001, msg="签名校验失败", http_status=401)

    external_id = event_id_func(body, query)
    wh, is_duplicate = _load_or_create_webhook_event(
        account,
        external_id=external_id,
        event_type=event_type,
        payload=body,
    )
    if is_duplicate:
        return fen95_callback_response(
            data={"duplicate": True, "webhook_event_id": wh.id, "status": wh.status}
        )

    try:
        stats = sync_fen95_orders_for_goods_sn(account, goods_sn)
    except Exception as exc:  # noqa: BLE001 - 返回失败让 95分 重试
        db.session.rollback()
        failed = db.session.get(WebhookEvent, wh.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:1000]
            failed.processed_at = utcnow()
        db.session.commit()
        return fen95_callback_response(status=1, msg=f"{fail_label}：{exc}")

    processed = db.session.get(WebhookEvent, wh.id)
    if processed is not None:
        processed.status = "processed"
        processed.processed_at = utcnow()
    db.session.commit()
    return fen95_callback_response(
        status=0,
        msg="操作成功",
        data={"goods_sn": goods_sn, "order_type": order_type, "sync": stats},
    )


def handle_fen95_order_paid_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.2 买家支付成功回调：同步订单状态（支付后 30 分钟可发货）。"""
    return _process_order_sync_callback(
        headers=headers,
        query=query,
        body=body,
        event_type=ORDER_PAID_EVENT_TYPE,
        event_id_func=order_paid_event_id,
        fail_label="订单同步失败",
    )


ORDER_SHIP_EVENT_TYPE = "fen95.seller_ship"


def order_ship_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("seller_ship", body, query)


def handle_fen95_seller_ship_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.7 卖家发货通知回调：同步订单履约状态为已发货。"""
    return _process_order_sync_callback(
        headers=headers,
        query=query,
        body=body,
        event_type=ORDER_SHIP_EVENT_TYPE,
        event_id_func=order_ship_event_id,
        fail_label="发货状态同步失败",
    )


PLATFORM_SHIP_EVENT_TYPE = "fen95.platform_ship"


def platform_ship_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("platform_ship", body, query)


def handle_fen95_platform_ship_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.8 平台发货通知回调：平台已出仓发货给买家，同步订单履约状态。"""
    return _process_order_sync_callback(
        headers=headers,
        query=query,
        body=body,
        event_type=PLATFORM_SHIP_EVENT_TYPE,
        event_id_func=platform_ship_event_id,
        fail_label="平台发货状态同步失败",
    )


AFTERSALE_PUSH_EVENT_TYPE = "fen95.aftersale_return"


def aftersale_push_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("aftersale_push", body, query)


def _locked_order_items(account: PlatformAccount, sku_id: int) -> list[OrderItem]:
    """该店铺下此 SKU 当前仍处于锁定状态的订单行（退货回仓需释放）。"""
    return list(
        db.session.scalars(
            select(OrderItem)
            .join(Order, Order.id == OrderItem.order_id)
            .join(InventoryLock, InventoryLock.order_item_id == OrderItem.id)
            .where(
                Order.account_id == account.id,
                OrderItem.sku_id == int(sku_id),
                InventoryLock.status == "locked",
            )
            .order_by(OrderItem.id)
        ).all()
    )


def handle_fen95_aftersale_push_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.9 通知售后订单推送：买家退货经平台查验退回卖家，释放库存锁并同步售后状态。
    同一商品可能经历多次售后，重复回调不短路——订单同步与库存释放本身幂等。"""
    if not isinstance(body, dict):
        body = {}
    account = find_fen95_account(headers.get(HEADER_ERP), headers.get(HEADER_MERCHANT))
    if account is None:
        return fen95_callback_response(status=90001, msg="未找到对应 95 分店铺", http_status=409)

    goods_sn = str(body.get("goods_sn") or "").strip()
    if not goods_sn:
        _record_rejected_webhook(
            account, event_type=AFTERSALE_PUSH_EVENT_TYPE, payload=body, error="缺少 goods_sn"
        )
        return fen95_callback_response(status=1, msg="缺少 goods_sn")
    goods_belong = str(body.get("goods_belong") or "").strip()

    token = callback_token(query, body)
    if token:
        # 携带 token 时必须验签；未携带时跳过（售后推送文档未要求签名）
        if not verify_callback_signature(
            callback_sign_params(body),
            account=account,
            token=token,
            timestamp=callback_timestamp(query, body),
        ):
            _record_rejected_webhook(
                account, event_type=AFTERSALE_PUSH_EVENT_TYPE, payload=body, error="签名校验失败"
            )
            return fen95_callback_response(status=90001, msg="签名校验失败", http_status=401)

    external_id = aftersale_push_event_id(body, query)
    wh, replayed = _load_or_create_webhook_event(
        account,
        external_id=external_id,
        event_type=AFTERSALE_PUSH_EVENT_TYPE,
        payload=body,
    )
    # 不因 replayed 短路：同一 goods_sn 可能再次售后，后续处理全部幂等

    try:
        stats = sync_fen95_orders_for_goods_sn(account, goods_sn)
        released_locks = 0
        released_anonymous = 0
        listing = db.session.scalar(
            select(PlatformProduct).where(
                PlatformProduct.account_id == account.id,
                PlatformProduct.external_listing_id == goods_sn,
            )
        )
        if listing is not None and listing.sku_id is not None:
            from app.services.inventory import release_all_callback_reserves, release_order_item

            # 买家退回卖家：关闭的订单释放锁，商品恢复可售（转寄售上架则继续在平台销售）
            for item in _locked_order_items(account, int(listing.sku_id)):
                release_order_item(item)
                released_locks += 1
            released_anonymous = release_all_callback_reserves(int(listing.sku_id))
    except Exception as exc:  # noqa: BLE001 - 返回失败让 95分 重试
        db.session.rollback()
        failed = db.session.get(WebhookEvent, wh.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:1000]
            failed.processed_at = utcnow()
        db.session.commit()
        return fen95_callback_response(status=1, msg=f"售后推送处理失败：{exc}")

    processed = db.session.get(WebhookEvent, wh.id)
    if processed is not None:
        processed.status = "processed"
        processed.processed_at = utcnow()
    db.session.commit()
    from app.services.inventory import push_pending_stock

    # 退货回仓后库存恢复可售，需把最新库存同步到 95分（updateStock：1=解库存、0=锁库存）
    pushed = push_pending_stock()
    return fen95_callback_response(
        status=0,
        msg="操作成功",
        data={
            "goods_sn": goods_sn,
            "goods_belong": goods_belong,
            "sync": stats,
            "released_locks": released_locks,
            "released_callback_locks": released_anonymous,
            "stock_pushes": pushed,
            "replayed": replayed,
        },
    )


ORDER_CANCEL_EVENT_TYPE = "fen95.order_cancel"


def order_cancel_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("order_cancel", body, query)


ORDER_REFUND_EVENT_TYPE = "fen95.order_refund"


def order_refund_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("order_refund", body, query)


def _ensure_refund_records(account: PlatformAccount, goods_sn: str) -> int:
    """95分已支付订单退款取消：给命中商品且已取消的已支付订单补退款记录（按订单查重）。"""
    rows = db.session.scalars(
        select(Order)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .join(PlatformProduct, PlatformProduct.sku_id == OrderItem.sku_id)
        .where(
            Order.account_id == account.id,
            PlatformProduct.account_id == account.id,
            PlatformProduct.external_listing_id == goods_sn,
            Order.payment_status == "cancelled",
            Order.paid_at.isnot(None),
        )
        .distinct()
    ).all()
    created = 0
    for order in rows:
        ref_key = (order.external_order_id or order.order_no or "")[:128]
        if not ref_key:
            continue
        exists = db.session.scalar(
            select(OrderRefund.id).where(
                OrderRefund.order_id == order.id,
                OrderRefund.external_reference == ref_key,
            )
        )
        if exists is not None:
            continue
        db.session.add(
            OrderRefund(
                order_id=order.id,
                external_reference=ref_key,
                amount=order.amount,
                currency=order.currency,
                status="succeeded",
                reason="95分买家退款（已支付订单取消）",
                payload={"source": "fen95.callback.order.refund", "goods_sn": goods_sn},
            )
        )
        created += 1
    return created


def _order_cancellable_by_callback(order: Order, *, paid_only: bool) -> bool:
    """回调确认的订单是否应被置为已取消：退款针对已支付单，取消针对未支付单。"""
    if order.payment_status == "cancelled" or order.fulfillment_status in ("cancelled", "completed"):
        return False
    if paid_only:
        return order.payment_status in ("paid", "partially_refunded")
    return order.payment_status == "unpaid"


def _cancel_latest_order_for_goods_sn(
    account: PlatformAccount,
    listing: PlatformProduct | None,
    goods_sn: str,
    *,
    paid_only: bool,
) -> list[int]:
    """把该 goods_sn 最新一笔进行中的本地订单置为已取消并释放库存锁。

    95分取消/退款后 getOrderList 可能不再返回该订单，或状态回退为待支付（未支付），
    不能只依赖同步结果；回调本身已确认订单取消/退款，需按语义直接取消本地订单。
    """
    from app.services.inventory import reconcile_order_stock

    if listing is not None and listing.sku_id is not None:
        match = or_(
            OrderItem.sku_id == int(listing.sku_id),
            OrderItem.external_line_id.like(f"{goods_sn}-%"),
        )
    else:
        match = OrderItem.external_line_id.like(f"{goods_sn}-%")
    rows = db.session.scalars(
        select(Order)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(
            Order.account_id == account.id,
            Order.payment_status != "cancelled",
            Order.fulfillment_status.notin_(("cancelled", "completed")),
            match,
        )
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(20)
    ).all()
    seen: set[int] = set()
    cancelled: list[int] = []
    for order in rows:
        if order.id in seen:
            continue
        seen.add(order.id)
        if not _order_cancellable_by_callback(order, paid_only=paid_only):
            continue
        order.payment_status = "cancelled"
        order.fulfillment_status = "cancelled"
        db.session.flush()
        reconcile_order_stock(order)
        cancelled.append(int(order.id))
        break
    return cancelled


def _process_order_release_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
    event_type: str,
    event_id_func: Any,
    fail_label: str,
    collect_refunds: bool = False,
) -> tuple[Any, int]:
    """取消/退款回调共用：验签 → 幂等 → 同步订单 → 释放未认领的回调匿名锁。"""
    if not isinstance(body, dict):
        body = {}
    account = find_fen95_account(headers.get(HEADER_ERP), headers.get(HEADER_MERCHANT))
    if account is None:
        return fen95_callback_response(status=90001, msg="未找到对应 95 分店铺", http_status=409)

    goods_sn, _order_time, order_type = _extract_order_create_fields(body)
    if not goods_sn:
        _record_rejected_webhook(account, event_type=event_type, payload=body, error="缺少 goods_sn")
        return fen95_callback_response(status=1, msg="缺少 goods_sn")

    token = callback_token(query, body)
    if token:
        # 携带 token 时必须验签；未携带时跳过（取消/退款回调文档未要求签名）
        if not verify_callback_signature(
            callback_sign_params(body),
            account=account,
            token=token,
            timestamp=callback_timestamp(query, body),
        ):
            _record_rejected_webhook(
                account, event_type=event_type, payload=body, error="签名校验失败"
            )
            return fen95_callback_response(status=90001, msg="签名校验失败", http_status=401)

    external_id = event_id_func(body, query)
    wh, is_duplicate = _load_or_create_webhook_event(
        account,
        external_id=external_id,
        event_type=event_type,
        payload=body,
    )
    if is_duplicate:
        return fen95_callback_response(
            data={"duplicate": True, "webhook_event_id": wh.id, "status": wh.status}
        )

    try:
        stats = sync_fen95_orders_for_goods_sn(account, goods_sn)
        listing = db.session.scalar(
            select(PlatformProduct).where(
                PlatformProduct.account_id == account.id,
                PlatformProduct.external_listing_id == goods_sn,
            )
        )
        cancelled_orders = _cancel_latest_order_for_goods_sn(
            account, listing, goods_sn, paid_only=collect_refunds
        )
        released = 0
        if listing is not None and listing.sku_id is not None:
            from app.services.inventory import release_all_callback_reserves

            # 订单全部取消：释放此前下单回调落的匿名锁（订单行锁由 reconcile 释放）
            released = release_all_callback_reserves(int(listing.sku_id))
        refunds = _ensure_refund_records(account, goods_sn) if collect_refunds else 0
    except Exception as exc:  # noqa: BLE001 - 返回失败让 95分 重试
        db.session.rollback()
        failed = db.session.get(WebhookEvent, wh.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:1000]
            failed.processed_at = utcnow()
        db.session.commit()
        return fen95_callback_response(status=1, msg=f"{fail_label}：{exc}")

    processed = db.session.get(WebhookEvent, wh.id)
    if processed is not None:
        processed.status = "processed"
        processed.processed_at = utcnow()
    db.session.commit()
    from app.services.inventory import push_pending_stock

    # 释放锁后库存恢复可售，需把最新库存同步到 95分（updateStock：1=解库存、0=锁库存）
    pushed = push_pending_stock()
    return fen95_callback_response(
        status=0,
        msg="操作成功",
        data={
            "goods_sn": goods_sn,
            "order_type": order_type,
            "sync": stats,
            "cancelled_orders": cancelled_orders,
            "released_callback_locks": released,
            "refund_records": refunds,
            "stock_pushes": pushed,
        },
    )


def handle_fen95_order_cancel_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.3 买家取消订单回调：未支付订单全部取消时通知，释放锁定的库存。"""
    return _process_order_release_callback(
        headers=headers,
        query=query,
        body=body,
        event_type=ORDER_CANCEL_EVENT_TYPE,
        event_id_func=order_cancel_event_id,
        fail_label="取消处理失败",
    )


def handle_fen95_order_refund_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.4 买家退款回调：已支付订单全部取消时通知，释放库存并补退款记录。"""
    return _process_order_release_callback(
        headers=headers,
        query=query,
        body=body,
        event_type=ORDER_REFUND_EVENT_TYPE,
        event_id_func=order_refund_event_id,
        fail_label="退款处理失败",
        collect_refunds=True,
    )


AUDIT_RESULT_EVENT_TYPE = "fen95.audit_result"

AUDIT_STATUS_LABELS: dict[int, str] = dict(FEN95_AUDIT_STATUS_KEYS)


def audit_result_event_id(body: dict[str, Any], query: dict[str, str]) -> str:
    return _content_event_id("audit_result", body, query)


_AUDIT_TITLES = dict(FEN95_AUDIT_STATUS_LABELS)


def _notify_audit_result(
    account: PlatformAccount,
    listing: PlatformProduct,
    audit_status: int,
    label: str,
    reason: str | None,
    goods_sn: str,
) -> None:
    from app.services.notifications import notify

    sku = db.session.get(ProductSku, listing.sku_id)
    product = db.session.get(Product, sku.product_id) if sku is not None else None
    title = product.title if product is not None else goods_sn
    passed = audit_status == 1
    notify(
        "listing.audit_passed" if passed else "listing.audit_rejected",
        f"95分{_AUDIT_TITLES.get(audit_status, label)}：{title}",
        level="info" if passed else "warning",
        payload={
            "link": "/publishing/records",
            "platform": "95分",
            "shop": account.shop_name,
            "goods_sn": goods_sn,
            "product_no": product.product_no if product is not None else "",
            "sku_code": sku.sku_code if sku is not None else "",
            "reason": (reason or "")[:500],
        },
    )


def _finalize_nested(node: Any) -> Any:
    """dict 的全部键均为纯数字时按数字序转成 list（还原 PHP 数组索引）。"""
    if isinstance(node, dict):
        converted = {key: _finalize_nested(value) for key, value in node.items()}
        if converted and all(str(key).isdigit() for key in converted):
            return [converted[key] for key in sorted(converted, key=lambda k: int(k))]
        return converted
    if isinstance(node, list):
        return [_finalize_nested(value) for value in node]
    return node


def parse_callback_body(raw: Any) -> dict[str, Any]:
    """解析 95分回调消息体：真实请求为 application/x-www-form-urlencoded（扁平键或
    PHP 风格嵌套键），兼容 JSON 请求体；统一还原为嵌套结构供验签与业务处理。"""
    if not isinstance(raw, dict):
        return {}
    return nest_form_params(raw)


def nest_form_params(flat: dict[str, Any]) -> dict[str, Any]:
    """把 PHP 风格 a[b][0][c]=v 的扁平表单键还原成嵌套 dict/list。
    95分回调以 form-urlencoded 提交，retrieve_info 等复杂字段为嵌套对象。"""
    root: dict[str, Any] = {}
    for raw_key, value in flat.items():
        if not isinstance(raw_key, str) or "[" not in raw_key:
            root[raw_key] = value
            continue
        parts = re.split(r"\[([^\[\]]*)\]", raw_key)
        base = parts[0] or raw_key
        accessors = [parts[i] for i in range(1, len(parts), 2)]
        node: dict[str, Any] = root.setdefault(base, {})
        for idx, acc in enumerate(accessors):
            if idx == len(accessors) - 1:
                node[f"__auto_{len(node)}" if acc == "" else acc] = value
            else:
                child = node.get(acc)
                if not isinstance(child, dict):
                    child = {}
                    node[acc] = child
                node = child
    return _finalize_nested(root)


def handle_fen95_audit_result_callback(
    *,
    headers: dict[str, str],
    query: dict[str, str],
    body: dict[str, Any],
) -> tuple[Any, int]:
    """95分 4.6 审核结果通知：更新挂售记录的审核状态与退回原因（需幂等）。"""
    if not isinstance(body, dict):
        body = {}
    body = nest_form_params(body)
    account = find_fen95_account(headers.get(HEADER_ERP), headers.get(HEADER_MERCHANT))
    if account is None:
        return fen95_callback_response(status=90001, msg="未找到对应 95 分店铺", http_status=409)

    goods_sn = str(body.get("goods_sn") or "").strip()
    if not goods_sn:
        _record_rejected_webhook(
            account, event_type=AUDIT_RESULT_EVENT_TYPE, payload=body, error="缺少 goods_sn"
        )
        return fen95_callback_response(status=1, msg="缺少 goods_sn")
    try:
        audit_status = int(body.get("audit_status"))
    except (TypeError, ValueError):
        _record_rejected_webhook(
            account, event_type=AUDIT_RESULT_EVENT_TYPE, payload=body, error="audit_status 无效"
        )
        return fen95_callback_response(status=1, msg="audit_status 无效")
    if audit_status not in AUDIT_STATUS_LABELS:
        message = f"audit_status 不支持：{audit_status}"
        _record_rejected_webhook(
            account, event_type=AUDIT_RESULT_EVENT_TYPE, payload=body, error=message
        )
        return fen95_callback_response(status=1, msg=message)

    token = callback_token(query, body)
    if token:
        # 携带 token 时必须验签；未携带时跳过（审核回调文档未要求签名）
        if not verify_callback_signature(
            callback_sign_params(body),
            account=account,
            token=token,
            timestamp=callback_timestamp(query, body),
        ):
            _record_rejected_webhook(
                account, event_type=AUDIT_RESULT_EVENT_TYPE, payload=body, error="签名校验失败"
            )
            return fen95_callback_response(status=90001, msg="签名校验失败", http_status=401)

    external_id = audit_result_event_id(body, query)
    wh, is_duplicate = _load_or_create_webhook_event(
        account,
        external_id=external_id,
        event_type=AUDIT_RESULT_EVENT_TYPE,
        payload=body,
    )
    if is_duplicate:
        return fen95_callback_response(
            data={"duplicate": True, "webhook_event_id": wh.id, "status": wh.status}
        )

    reason = str(body.get("reason") or "").strip()
    retrieve_info = body.get("retrieve_info")
    key = AUDIT_STATUS_LABELS[audit_status]
    audit_title = FEN95_AUDIT_STATUS_LABELS.get(audit_status, key)
    detail: dict[str, Any] = {
        "goods_sn": goods_sn,
        "audit_status": audit_status,
        "audit_key": key,
        "audit_label": audit_title,
        "matched": False,
    }
    try:
        listing = db.session.scalar(
            select(PlatformProduct).where(
                PlatformProduct.account_id == account.id,
                PlatformProduct.external_listing_id == goods_sn,
            )
        )
        if listing is not None:
            detail["matched"] = True
            payload_meta = dict(listing.payload) if isinstance(listing.payload, dict) else {}
            payload_meta["fen95_audit"] = _fen95_audit_meta(
                audit_status,
                reason=reason,
                retrieve_info=retrieve_info,
                source="audit_result",
            )
            now = utcnow()
            if audit_status == 0:
                # 待审核：保持审核中，保留 pending 保护等待最终审核结果
                _mark_fen95_pending(payload_meta, now)
                listing.remote_status = "publishing"
            else:
                _clear_fen95_pending(payload_meta)
                # 审核通过即上架在售；不通过/退回修改均标记失败（退回修改可编辑重提）
                listing.remote_status = "active" if audit_status == 1 else "failed"
            listing.payload = payload_meta
            listing.last_synced_at = now
            if audit_status == 0:
                log_result, error_category, error_message = "pending", "audit_pending", None
            elif audit_status == 1:
                log_result, error_category, error_message = "succeeded", None, None
            else:
                log_result = "failed"
                error_category = key
                error_message = reason[:1000] if reason else None
            db.session.add(
                PlatformProductLog(
                    platform_product_id=listing.id,
                    action="audit_result",
                    request_id=str(body.get("_requestId") or "")[:64] or None,
                    idempotency_key=external_id[:128],
                    result=log_result,
                    error_category=error_category,
                    error=error_message,
                    started_at=now,
                    finished_at=now,
                    request_snapshot=body,
                    response_snapshot={"remote_status": listing.remote_status},
                )
            )
            detail["remote_status"] = listing.remote_status
            if audit_status != 0:
                _notify_audit_result(account, listing, audit_status, key, reason, goods_sn)
    except Exception as exc:  # noqa: BLE001 - 返回失败让 95分 重试
        db.session.rollback()
        failed = db.session.get(WebhookEvent, wh.id)
        if failed is not None:
            failed.status = "failed"
            failed.error = str(exc)[:1000]
            failed.processed_at = utcnow()
        db.session.commit()
        return fen95_callback_response(status=1, msg=f"审核结果处理失败：{exc}")

    processed = db.session.get(WebhookEvent, wh.id)
    if processed is not None:
        processed.status = "processed"
        processed.processed_at = utcnow()
    db.session.commit()
    return fen95_callback_response(status=0, msg="操作成功", data=detail)