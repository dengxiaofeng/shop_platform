import hashlib
import hmac
import json

from app.services.miniprogram_webhook import (
    map_refund_status,
    resolve_delivery_id,
    resolve_event_type,
    verify_signature,
)
from app.services.order_sync import AFTERSALE_RANK, PAYMENT_RANK, advance_status, order_shipping_address


def _sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode("utf-8") + body,
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


def test_verify_signature_accepts_matching_hmac():
    body = json.dumps({"id": "whd_1", "event": "order.paid"}, ensure_ascii=False).encode("utf-8")
    signature = _sign("whsec_test", "1700000000", body)
    assert verify_signature(
        secret="whsec_test", timestamp="1700000000", raw_body=body, signature=signature
    )
    # 也接受不带 sha256= 前缀的签名
    assert verify_signature(
        secret="whsec_test",
        timestamp="1700000000",
        raw_body=body,
        signature=signature[len("sha256=") :],
    )


def test_verify_signature_rejects_tampered_body_and_missing_parts():
    body = json.dumps({"id": "whd_1"}, ensure_ascii=False).encode("utf-8")
    signature = _sign("whsec_test", "1700000000", body)
    assert not verify_signature(
        secret="whsec_test", timestamp="1700000000", raw_body=body + b" ", signature=signature
    )
    assert not verify_signature(
        secret="whsec_other", timestamp="1700000000", raw_body=body, signature=signature
    )
    assert not verify_signature(secret="", timestamp="1", raw_body=b"{}", signature="sha256=x")
    assert not verify_signature(secret="s", timestamp="", raw_body=b"{}", signature="sha256=x")
    assert not verify_signature(secret="s", timestamp="1", raw_body=b"{}", signature="")


def test_resolve_event_type_prefers_body_then_header():
    headers = {"x-webhook-event": "order.created"}
    assert resolve_event_type({"event": "order.paid"}, headers) == "order.paid"
    assert resolve_event_type({}, headers) == "order.created"
    assert resolve_event_type({}, {}) == ""


def test_resolve_delivery_id_prefers_payload_then_header():
    assert resolve_delivery_id({"id": "whd_1"}, {"x-webhook-id": "whd_2"}) == "whd_1"
    assert resolve_delivery_id({}, {"x-webhook-id": "whd_2"}) == "whd_2"
    generated = resolve_delivery_id({"event": "order.paid", "data": {"id": "o1"}}, {})
    assert generated == resolve_delivery_id({"event": "order.paid", "data": {"id": "o1"}}, {})
    assert generated.startswith("mp:")


def test_map_refund_status():
    assert map_refund_status("success") == "succeeded"
    assert map_refund_status("pending") == "processing"
    assert map_refund_status("approved") == "processing"
    assert map_refund_status("failed") == "failed"
    assert map_refund_status("rejected") == "rejected"
    assert map_refund_status("") == "requested"


def test_advance_status_never_regresses():
    assert advance_status("paid", "unpaid", PAYMENT_RANK) == "paid"
    assert advance_status("unpaid", "paid", PAYMENT_RANK) == "paid"
    assert advance_status("refunded", "cancelled", PAYMENT_RANK) == "refunded"
    assert advance_status("completed", "none", AFTERSALE_RANK) == "completed"
    assert advance_status(None, "paid", PAYMENT_RANK) == "paid"


def test_order_shipping_address_prefers_shipping_address_then_address():
    # 95分 / eBay 直接用 shipping_address
    assert order_shipping_address({"shipping_address": "上海市浦东新区世纪大道 1 号"}) == "上海市浦东新区世纪大道 1 号"
    # 甄选商城小程序订单对象字段名为 address
    assert (
        order_shipping_address({"address": "湖北省 武汉市 江夏区 万科魅力之城"})
        == "湖北省 武汉市 江夏区 万科魅力之城"
    )
    # shipping_address 为空白时回退 address
    assert order_shipping_address({"shipping_address": "  ", "address": "北京市东城区"}) == "北京市东城区"
    assert order_shipping_address({}) == ""
