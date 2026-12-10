from app import create_app
from app.services.fen95_webhook import (
    _extract_order_create_fields,
    aftersale_push_event_id,
    order_cancel_event_id,
    order_create_event_id,
    order_paid_event_id,
    order_refund_event_id,
    order_ship_event_id,
    platform_ship_event_id,
)


def test_order_create_event_id_stable_for_same_order():
    # 同一订单重复回调（95分多人同时下单会重复通知）必须得到同一幂等键
    assert order_create_event_id("G1", "2026-12-10 10:00:00", "0") == order_create_event_id(
        "G1", "2026-12-10 10:00:00", "0"
    )


def test_order_create_event_id_distinct_for_different_orders():
    base = order_create_event_id("G1", "2026-12-10 10:00:00", "0")
    assert base != order_create_event_id("G1", "2026-12-10 10:00:01", "0")
    assert base != order_create_event_id("G2", "2026-12-10 10:00:00", "0")
    assert base != order_create_event_id("G1", "2026-12-10 10:00:00", "1")


def test_order_create_event_id_handles_empty_time():
    # order_time 缺失时用占位符，仍保持稳定
    assert order_create_event_id("G1", "", "") == order_create_event_id("G1", "", "")


def test_extract_order_create_fields_supports_colon_key():
    # 文档示例里键名带冒号（"order_type:"），需要兼容
    goods_sn, order_time, order_type = _extract_order_create_fields(
        {"goods_sn": "P221963618", "order_time": "2026-12-10 10:00:00", "order_type:": 1}
    )
    assert (goods_sn, order_time, order_type) == ("P221963618", "2026-12-10 10:00:00", "1")


def test_extract_order_create_fields_prefers_normal_key():
    goods_sn, _order_time, order_type = _extract_order_create_fields(
        {"goods_sn": "G1", "order_type": 2, "order_type:": 0}
    )
    assert goods_sn == "G1"
    assert order_type == "2"


def test_order_create_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/order/create" in rules


def test_order_paid_event_id_prefers_request_id():
    # 95分重试带 requestId 时直接按它去重
    assert order_paid_event_id({"_requestId": "REQ-9"}, {}) == "REQ-9"
    assert order_paid_event_id({"requestId": "REQ-10"}, {}) == "REQ-10"


def test_order_paid_event_id_stable_without_request_id():
    # 无 requestId 时内容相同即同一幂等键（重复回调短路）；内容不同则区分
    body = {"goods_sn": "G1", "order_type": 1}
    assert order_paid_event_id(dict(body), {}) == order_paid_event_id(dict(body), {})
    assert order_paid_event_id(body, {}) != order_paid_event_id({"goods_sn": "G2", "order_type": 1}, {})


def test_order_paid_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/order/paid" in rules


def test_order_cancel_event_id_prefers_request_id():
    assert order_cancel_event_id({"_requestId": "REQ-C1"}, {}) == "REQ-C1"


def test_order_cancel_event_id_distinct_from_paid():
    # 相同内容下，支付与取消回调的幂等键必须不同，避免互相短路
    body = {"goods_sn": "G1", "order_type": 0}
    assert order_cancel_event_id(dict(body), {}) != order_paid_event_id(dict(body), {})
    assert order_cancel_event_id(dict(body), {}) == order_cancel_event_id(dict(body), {})


def test_order_cancel_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/order/cancel" in rules


def test_order_refund_event_id_prefers_request_id():
    assert order_refund_event_id({"_requestId": "REQ-R1"}, {}) == "REQ-R1"


def test_order_refund_event_id_distinct_from_other_callbacks():
    # 取消与退款回调内容可能完全相同，幂等键必须互相区分
    body = {"goods_sn": "G1", "order_type": 1}
    assert order_refund_event_id(dict(body), {}) != order_cancel_event_id(dict(body), {})
    assert order_refund_event_id(dict(body), {}) != order_paid_event_id(dict(body), {})
    assert order_refund_event_id(dict(body), {}) == order_refund_event_id(dict(body), {})


def test_order_refund_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/order/refund" in rules


def test_order_ship_event_id_prefers_request_id():
    assert order_ship_event_id({"_requestId": "REQ-S1"}, {}) == "REQ-S1"


def test_order_ship_event_id_distinct_from_paid():
    # 发货与支付回调参数相同，幂等键必须互相区分
    body = {"goods_sn": "G1", "order_type": 0}
    assert order_ship_event_id(dict(body), {}) != order_paid_event_id(dict(body), {})
    assert order_ship_event_id(dict(body), {}) == order_ship_event_id(dict(body), {})


def test_seller_ship_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/seller/ship" in rules


def test_platform_ship_event_id_prefers_request_id():
    assert platform_ship_event_id({"_requestId": "REQ-P1"}, {}) == "REQ-P1"


def test_platform_ship_event_id_distinct_from_seller_ship():
    # 卖家发货与平台发货参数相同，幂等键必须互相区分
    body = {"goods_sn": "G1", "order_type": 1}
    assert platform_ship_event_id(dict(body), {}) != order_ship_event_id(dict(body), {})
    assert platform_ship_event_id(dict(body), {}) == platform_ship_event_id(dict(body), {})


def test_platform_ship_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/platform/ship" in rules


def test_aftersale_push_event_id_prefers_request_id():
    assert aftersale_push_event_id({"_requestId": "REQ-A1"}, {}) == "REQ-A1"


def test_aftersale_push_event_id_distinct_by_goods_belong():
    # 退货流向不同视为不同事件；同内容稳定
    a = {"goods_sn": "G1", "goods_belong": "转寄售上架"}
    b = {"goods_sn": "G1", "goods_belong": "退寄回"}
    assert aftersale_push_event_id(a, {}) != aftersale_push_event_id(b, {})
    assert aftersale_push_event_id(dict(a), {}) == aftersale_push_event_id(dict(a), {})


def test_aftersale_push_callback_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/aftersale/push" in rules
