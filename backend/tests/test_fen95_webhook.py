from app.adapters.fen95_sign import generate_token, verify_token
from app.services.fen95_webhook import (
    external_event_id,
    external_event_id_for_unit,
    infer_event_type,
    iter_idempotency_units,
    merge_callback_params,
    normalize_callback_body,
)


def test_infer_event_type_from_body_fields():
    assert infer_event_type({"event_type": "goods_buyer_bargain"}) == "goods_buyer_bargain"
    assert infer_event_type({"goods_sn": "x", "pay_time": "2024-01-01"}) == "fen95.buyer_paid"
    assert infer_event_type({"goods_sn": "x", "order_time": "2024-01-01"}) == "fen95.buyer_submit"
    assert infer_event_type({"goods_sn": "x", "audit_status": 1}) == "fen95.goods_audit"


def test_infer_envelope_and_special_events():
    body = normalize_callback_body(
        {"event": 17, "data": {"list": [{"goods_sn": "G1", "order_number": "O1"}]}, "timestamp": 1}
    )
    assert infer_event_type(body) == "fen95.aftersale_push"
    assert infer_event_type(normalize_callback_body({"event": 21, "data": {"mother_no": "M1"}, "timestamp": 2})) == (
        "fen95.batch_inspect_done"
    )


def test_external_event_id_uses_request_id():
    body = {"_requestId": "REQ-1", "goods_sn": "G1"}
    assert external_event_id(body, "fen95.buyer_paid") == "REQ-1"


def test_aftersale_push_splits_list_and_row_ids_differ():
    body = {
        "list": [
            {"goods_sn": "G1", "order_number": "O1", "refund_order_status": "处理中"},
            {"goods_sn": "G2", "order_number": "O2", "refund_order_status": "处理中"},
        ]
    }
    units = iter_idempotency_units(body, "fen95.aftersale_push")
    assert len(units) == 2
    id1 = external_event_id_for_unit(units[0])
    id2 = external_event_id_for_unit(units[1])
    assert id1 != id2
    id1b = external_event_id_for_unit(units[0])
    assert id1 == id1b


def test_aftersale_push_same_state_same_id():
    row = {
        "goods_sn": "G1",
        "order_number": "O1",
        "refund_order_status": "处理中",
        "determine_time": "2024-01-01",
    }
    unit = {"payload": row, "event_type": "fen95.aftersale_push", "event_no": 17, "goods_sn": "G1"}
    assert external_event_id_for_unit(unit) == external_event_id_for_unit(unit)


def test_aftersale_push_status_change_new_id():
    base = {"goods_sn": "G1", "order_number": "O1", "determine_time": "t1"}
    u1 = {
        "payload": {**base, "refund_order_status": "处理中"},
        "event_type": "fen95.aftersale_push",
        "event_no": 17,
        "goods_sn": "G1",
    }
    u2 = {
        "payload": {**base, "refund_order_status": "已完成"},
        "event_type": "fen95.aftersale_push",
        "event_no": 17,
        "goods_sn": "G1",
    }
    assert external_event_id_for_unit(u1) != external_event_id_for_unit(u2)


def test_merge_callback_params():
    merged = merge_callback_params({"token": "abc", "timestamp": "1"}, {"goods_sn": "G1", "order_type": 1})
    assert merged["token"] == "abc"
    assert merged["goods_sn"] == "G1"
    assert merged["order_type"] == 1


def test_verify_token_accepts_signed_callback():
    params = {"goods_sn": "G1", "timestamp": 1700000000, "order_type": 1}
    token = generate_token(params, merchant_secret="m", erp_secret="e")
    signed = {**params, "token": token}
    assert verify_token(signed, token, merchant_secret="m", erp_secret="e")