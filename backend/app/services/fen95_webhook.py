"""95分开放平台事件回调：验签、幂等落库、按事件类型处理。"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, TypedDict

from flask import current_app, jsonify
from sqlalchemy import or_, select

from app.adapters.fen95_sign import verify_token
from app.common.credentials import decrypt_credentials
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import Order, OrderRefund, Platform, PlatformAccount, PlatformProduct, WebhookEvent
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
    merged: dict[str, Any] = {}
    for key, value in query.items():
        if value is not None:
            merged[str(key)] = value
    for key, value in (body or {}).items():
        if value is not None:
            merged[str(key)] = value
    return merged


def verify_callback_signature(
    params: dict[str, Any],
    *,
    account: PlatformAccount,
) -> bool:
    token = str(params.get("token") or "").strip()
    merchant_secret, erp_secret = _account_secrets(account)
    if not verify_token(params, token, merchant_secret=merchant_secret, erp_secret=erp_secret):
        return False
    timestamp_raw = params.get("timestamp")
    if timestamp_raw is None or str(timestamp_raw).strip() == "":
        return True
    try:
        timestamp = int(timestamp_raw)
    except (TypeError, ValueError):
        return False
    skew = int(current_app.config.get("FEN95_WEBHOOK_TIMESTAMP_SKEW", DEFAULT_TIMESTAMP_SKEW))
    if skew <= 0:
        return True
    return abs(int(time.time()) - timestamp) <= skew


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

    order.aftersale_status = _map_aftersale_status(row)
    ref_key = order_number or order.external_order_id
    refund = db.session.scalar(
        select(OrderRefund).where(
            OrderRefund.order_id == order.id,
            OrderRefund.external_reference == ref_key,
        )
    )
    reason = str(row.get("refund_reason_type") or "")[:500] or None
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
    return {"order_found": True, "order_id": order.id, "aftersale_status": order.aftersale_status}


def _reconcile_listing_if_exists(account: PlatformAccount, goods_sn: str) -> bool:
    if not goods_sn:
        return False
    listing = db.session.scalar(
        select(PlatformProduct).where(
            PlatformProduct.account_id == account.id,
            PlatformProduct.external_listing_id == goods_sn,
        )
    )
    if listing is None:
        return False
    from app.services.publishing import reconcile_platform_product

    reconcile_platform_product(listing.id)
    return True


def _should_sync_order(event_type: str, body: dict[str, Any]) -> bool:
    if event_type in IGNORE_EVENT_TYPES or event_type in BARGAIN_EVENT_TYPES:
        return False
    if event_type in (
        "fen95.goods_audit",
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
        detail["reconciled"] = _reconcile_listing_if_exists(account, goods_sn)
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

    params = merge_callback_params(query, body)
    if _webhook_verify_enabled(account):
        if not verify_callback_signature(params, account=account):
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