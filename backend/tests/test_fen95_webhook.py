import time
from unittest.mock import MagicMock, patch

from app import create_app
from app.adapters.fen95 import generate_token, verify_token
from app.services.fen95_webhook import (
    callback_sign_params,
    callback_timestamp,
    callback_token,
    external_event_id,
    external_event_id_for_unit,
    infer_event_type,
    iter_idempotency_units,
    merge_callback_params,
    normalize_callback_body,
    parse_callback_body,
    verify_callback_signature,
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


def test_infer_envelope_goods_audit_and_listing_result():
    audit = normalize_callback_body(
        {"event": 6, "data": {"goods_sn": "G1", "audit_status": 1}, "timestamp": 1}
    )
    assert infer_event_type(audit) == "fen95.goods_audit"
    result = normalize_callback_body(
        {"event": 12, "data": {"goods_sn": "G1", "result": 1}, "timestamp": 2}
    )
    assert infer_event_type(result) == "fen95.listing_result"
    assert infer_event_type({"goods_sn": "G1", "result": 2, "shelves_time": "2026-12-15 10:00:00"}) == (
        "fen95.listing_result"
    )


def test_listing_result_unit_id_stable_by_envelope():
    body = normalize_callback_body(
        {"event": 12, "data": {"goods_sn": "G1", "result": 1}, "timestamp": 10}
    )
    units = iter_idempotency_units(body, infer_event_type(body))
    assert len(units) == 1
    assert units[0]["event_no"] == 12
    assert external_event_id_for_unit(units[0]) == external_event_id_for_unit(units[0])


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


def test_normalize_hang_sale_order_unpaid_when_buyer_info_empty():
    from app.adapters.fen95.adapter import normalize_hang_sale_order

    remote = {
        "goods_sn": "G1",
        "sell_order_number": "SO1",
        "goods_info": {
            "goods_sn": "G1",
            "title": "Burberry 包",
            "price": "17999.00",
            "status": 0,
            "order_status": "0",
        },
        "buyer_info": {"order_number": "", "buyer_order_number": "", "pay_time": ""},
        "address_info": {},
    }
    order = normalize_hang_sale_order(remote)
    assert order is not None
    assert order["payment_status"] == "unpaid"
    assert order["fulfillment_status"] == "unfulfilled"
    assert order["paidAt"] is None
    assert order["total"] == 1799900

    cancelled = normalize_hang_sale_order({**remote, "goods_info": {**remote["goods_info"], "order_status": "CANCEL"}})
    assert cancelled["payment_status"] == "cancelled"
    assert cancelled["fulfillment_status"] == "cancelled"


def test_normalize_hang_sale_order_status_codes():
    from app.adapters.fen95.adapter import normalize_hang_sale_order

    def build(code, pay_time=""):
        return normalize_hang_sale_order(
            {
                "goods_sn": "G1",
                "sell_order_number": "SO1",
                "goods_info": {"goods_sn": "G1", "price": "100", "order_status": code},
                "buyer_info": {
                    "order_number": "SO1" if pay_time else "",
                    "buyer_order_number": "BO1" if pay_time else "",
                    "pay_time": pay_time,
                },
            }
        )

    assert build("0")["payment_status"] == "unpaid"
    assert build("2002")["payment_status"] == "unpaid"
    assert build("3002", "2026-12-15 13:05:00")["fulfillment_status"] == "pending_shipment"
    assert build("3001")["payment_status"] == "paid"
    assert build("4004")["fulfillment_status"] == "shipped"
    assert build("5001")["fulfillment_status"] == "completed"
    assert build("6004")["payment_status"] == "cancelled"
    assert build("6001")["fulfillment_status"] == "cancelled"
    # 支付后部分环境 order_status 仍返回 "1"，buyer_info 已带支付信息时应为已付款待发货
    paid_code_one = build("1", "2026-12-15 13:16:40")
    assert paid_code_one["payment_status"] == "paid"
    assert paid_code_one["fulfillment_status"] == "pending_shipment"
    assert paid_code_one["paidAt"] == "2026-12-15 13:16:40"
    assert build("1")["payment_status"] == "unpaid"


def test_normalize_hang_sale_order_includes_fen95_32_33_status():
    from app.adapters.fen95.adapter import normalize_hang_sale_order

    remote = {
        "goods_sn": "G1",
        "sell_order_number": "SO1",
        "goods_info": {"goods_sn": "G1", "price": "100", "status": 0, "audit_status": 3},
        "buyer_info": {},
    }
    order = normalize_hang_sale_order(remote)
    meta = order["fen95"]
    assert meta["goods_status"] == 0
    assert meta["product_status_code"] == 0
    assert meta["product_status"] == "active"
    assert meta["product_status_label"] == "已上架"
    assert meta["audit_status"] == 3
    assert meta["audit_status_key"] == "returned"
    assert meta["audit_status_label"] == "退回修改"
    for code, key, label in [
        (0, "pending", "待审核"),
        (1, "approved", "审核通过"),
        (2, "rejected", "审核不通过"),
        (3, "returned", "退回修改"),
    ]:
        meta = normalize_hang_sale_order(
            {**remote, "goods_info": {**remote["goods_info"], "audit_status": code}}
        )["fen95"]
        assert (meta["audit_status"], meta["audit_status_key"], meta["audit_status_label"]) == (code, key, label)


def test_normalize_hang_sale_order_paid_when_pay_time_present():
    from app.adapters.fen95.adapter import normalize_hang_sale_order

    remote = {
        "goods_sn": "G1",
        "sell_order_number": "SO1",
        "goods_info": {"goods_sn": "G1", "price": "17999.00", "status": 1, "order_status": "WAIT_SEND"},
        "buyer_info": {
            "order_number": "SO1",
            "buyer_order_number": "BO1",
            "pay_time": "2026-12-15 13:05:00",
        },
    }
    order = normalize_hang_sale_order(remote)
    assert order["payment_status"] == "paid"
    assert order["fulfillment_status"] == "pending_shipment"
    assert order["paidAt"] == "2026-12-15 13:05:00"


def test_normalize_hang_sale_order_includes_street_address():
    from app.adapters.fen95.adapter import normalize_hang_sale_order

    order = normalize_hang_sale_order(
        {
            "goods_sn": "G1",
            "sell_order_number": "SO1",
            "goods_info": {"goods_sn": "G1", "price": "100", "order_status": "3"},
            "buyer_info": {"order_number": "SO1", "pay_time": "2026-12-15 13:05:00"},
            "address_info": {
                "name": "张三",
                "mobile": "13800000000",
                "province": "上海市",
                "city": "上海市",
                "county": "浦东新区",
                "street": "世纪大道 100 号",
            },
        }
    )
    assert order["shipping_address"] == "上海市浦东新区世纪大道 100 号"
    assert order["buyer"] == "张三"
    assert order["phone"] == "13800000000"

    region_only = normalize_hang_sale_order(
        {
            "goods_sn": "G2",
            "sell_order_number": "SO2",
            "goods_info": {"goods_sn": "G2", "price": "100", "order_status": "3"},
            "address_info": {"region": "内蒙古自治区 呼和浩特市 土默特左旗", "street": "察素齐镇 1 号"},
        }
    )
    assert region_only["shipping_address"] == "内蒙古自治区 呼和浩特市 土默特左旗 察素齐镇 1 号"


def _encrypt_fen95_address(text: str, secret: str) -> str:
    import base64

    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    padder = padding.PKCS7(128).padder()
    padded = padder.update(text.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(secret.encode("utf-8")), modes.ECB()).encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(encrypted).decode("ascii")


def test_decrypt_fen95_buyer_address_json_and_text():
    import json

    from app.adapters.fen95.adapter import decrypt_fen95_buyer_address, parse_fen95_buyer_address

    secret = "0123456789abcdef0123456789abcdef"
    payload = {
        "name": "李四",
        "mobile": "13900000000",
        "province": "浙江省",
        "city": "杭州市",
        "district": "西湖区",
        "detailAddress": "文三路 2 号",
    }
    cipher = _encrypt_fen95_address(json.dumps(payload, ensure_ascii=False), secret)
    parsed = decrypt_fen95_buyer_address(cipher, secret)
    assert parsed["name"] == "李四"
    assert parsed["province"] == "浙江省"
    assert parsed["street"] == "文三路 2 号"
    assert parse_fen95_buyer_address("上海市浦东新区世纪大道 100 号") == {"street": "上海市浦东新区世纪大道 100 号"}


def test_fen95_adapter_get_orders_enriches_missing_address():
    import json

    from app.adapters.fen95.adapter import Fen95Adapter

    secret = "0123456789abcdef0123456789abcdef"
    cipher = _encrypt_fen95_address(
        json.dumps(
            {
                "name": "王五",
                "mobile": "13700000000",
                "province": "上海市",
                "city": "上海市",
                "county": "浦东新区",
                "street": "世纪大道 100 号",
            },
            ensure_ascii=False,
        ),
        secret,
    )
    raw = {
        "goods_sn": "G1",
        "sell_order_number": "SO1",
        "goods_info": {"goods_sn": "G1", "title": "包", "price": "100", "order_status": "3"},
        "buyer_info": {"order_number": "SO1", "pay_time": "2026-12-15 13:05:00"},
        "address_info": {},
    }
    adapter = Fen95Adapter()
    client = MagicMock()
    client.merchant_secret = secret
    client.get_order_list.return_value = [raw]
    client.buyer_address.return_value = cipher
    with patch.object(Fen95Adapter, "client_for", return_value=client):
        result = adapter.get_orders(MagicMock(), goods_sn_list=["G1"])
    assert result["success"] is True
    client.buyer_address.assert_called_once_with("SO1")
    order = result["data"]["list"][0]
    assert order["shipping_address"] == "上海市浦东新区世纪大道 100 号"
    assert order["buyer"] == "王五"
    assert order["phone"] == "13700000000"


def test_fen95_client_save_express_number_payload():
    from app.adapters.fen95.adapter import Fen95OpenClient

    client = Fen95OpenClient(
        "http://t1.95fenapp.com",
        erp_secret="erp",
        merchant_secret="merchant",
        erp_header_name="erp-name",
        merchant_header_name="merchant-name",
    )
    with patch.object(Fen95OpenClient, "_request", return_value={}) as request:
        client.save_express_number(
            "OWN-1",
            "SF1234567890",
            address={
                "province": "浙江省",
                "city": "杭州市",
                "county": "西湖区",
                "street": "文三路 1 号",
                "name": "张三",
                "mobile": "13012345678",
            },
        )
    request.assert_called_once_with(
        "POST",
        "/api_tob/saveExpressNumber/v1.0",
        payload={
            "goods_sn": "OWN-1",
            "express_number": "SF1234567890",
            "express_type": 1,
            "address": {
                "province": "浙江省",
                "city": "杭州市",
                "county": "西湖区",
                "street": "文三路 1 号",
                "name": "张三",
                "mobile": "13012345678",
                "region": "浙江省 杭州市 西湖区",
            },
        },
    )


def test_fen95_adapter_ship_order_calls_save_express_number():
    from app.adapters.fen95.adapter import Fen95Adapter

    adapter = Fen95Adapter()
    client = MagicMock()
    client.save_express_number.return_value = {}
    with patch.object(Fen95Adapter, "client_for", return_value=client):
        with_address = adapter.ship_order(
            MagicMock(),
            {
                "goods_sn": "G1",
                "carrier": "顺丰速运",
                "tracking_no": "SF1234567890",
                "address": {"province": "浙江省", "city": "杭州市", "county": "西湖区"},
            },
        )
        without_address = adapter.ship_order(
            MagicMock(),
            {"goods_sn": "G2", "tracking_no": "SF1234567891"},
        )
    assert with_address["success"] is True
    assert with_address["remote_status"] == "shipped"
    assert client.save_express_number.call_args_list[0].kwargs == {
        "express_type": 1,
        "address": {"province": "浙江省", "city": "杭州市", "county": "西湖区", "region": "浙江省 杭州市 西湖区"},
    }
    assert without_address["success"] is True
    assert client.save_express_number.call_args_list[1].kwargs == {"express_type": 1, "address": None}


def test_fen95_adapter_ship_order_rejects_non_sf_and_missing_tracking():
    from app.adapters.fen95.adapter import Fen95Adapter

    adapter = Fen95Adapter()
    client = MagicMock()
    with patch.object(Fen95Adapter, "client_for", return_value=client):
        bad_carrier = adapter.ship_order(MagicMock(), {"goods_sn": "G1", "carrier": "中通", "tracking_no": "ZT1"})
        missing_tracking = adapter.ship_order(MagicMock(), {"goods_sn": "G1", "tracking_no": ""})
        bad_type = adapter.ship_order(MagicMock(), {"goods_sn": "G1", "tracking_no": "SF1", "express_type": 2})
    assert bad_carrier["success"] is False and "顺丰" in bad_carrier["message"]
    assert missing_tracking["success"] is False and "运单号" in missing_tracking["message"]
    assert bad_type["success"] is False and "顺丰" in bad_type["message"]
    client.save_express_number.assert_not_called()


def test_order_cancellable_by_callback_semantics():
    from app.models.entities import Order
    from app.services.fen95_webhook import _order_cancellable_by_callback

    paid = Order(payment_status="paid", fulfillment_status="pending_shipment")
    unpaid = Order(payment_status="unpaid", fulfillment_status="unfulfilled")
    cancelled = Order(payment_status="cancelled", fulfillment_status="cancelled")
    completed = Order(payment_status="paid", fulfillment_status="completed")
    assert _order_cancellable_by_callback(paid, paid_only=True) is True
    assert _order_cancellable_by_callback(paid, paid_only=False) is False
    assert _order_cancellable_by_callback(unpaid, paid_only=False) is True
    assert _order_cancellable_by_callback(unpaid, paid_only=True) is False
    assert _order_cancellable_by_callback(cancelled, paid_only=True) is False
    assert _order_cancellable_by_callback(completed, paid_only=True) is False


def test_normalize_remote_status_keeps_ordered():
    from app.services.publishing import normalize_remote_status

    assert normalize_remote_status("ordered") == "ordered"
    assert normalize_remote_status("pending") == "publishing"
    assert normalize_remote_status("active") == "active"


def test_scheduler_registers_fen95_reconcile_task():
    from app.services.scheduler import TASK_REGISTRY

    spec = TASK_REGISTRY.get("publishing.reconcile_fen95")
    assert spec is not None
    assert spec["group"] == "挂售"
    assert callable(spec["runner"])


def test_callback_sign_params_excludes_token_and_keeps_request_id():
    body = {"goods_sn": "G1", "_requestId": "RID-1", "audit_status": "1", "extra": "x", "token": "t"}
    params = callback_sign_params(body)
    assert "token" not in params
    assert params["_requestId"] == "RID-1"
    assert params["extra"] == "x"
    assert callback_token({"token": "q-token"}, body) == "q-token"
    assert callback_token({}, body) == "t"
    assert callback_timestamp({"timestamp": "1797308714"}, body) == "1797308714"


def test_verify_callback_signature_ignores_url_timestamp_and_accepts_extra_fields():
    application = create_app()
    body = {"goods_sn": "G1", "audit_status": "1", "_requestId": "RID-1", "new_biz_field": "v"}
    token = generate_token(callback_sign_params(body), merchant_secret="m", erp_secret="e")
    account = MagicMock()
    account.credentials_ciphertext = "cipher"
    with application.app_context(), patch(
        "app.services.fen95_webhook.decrypt_credentials",
        return_value={"merchant_secret": "m", "erp_secret": "e"},
    ):
        # URL timestamp 只做时效校验、不参与签名，当前时间可通过
        assert verify_callback_signature(
            callback_sign_params(body), account=account, token=token, timestamp=int(time.time())
        ) is True
        # 过期的 URL timestamp 会被拒绝
        assert verify_callback_signature(
            callback_sign_params(body), account=account, token=token, timestamp=1
        ) is False
        # 把 URL timestamp 混入签名体算出的 token 不符合新规则
        legacy_token = generate_token(
            {**callback_sign_params(body), "timestamp": 1700000000}, merchant_secret="m", erp_secret="e"
        )
        assert verify_callback_signature(
            callback_sign_params(body), account=account, token=legacy_token, timestamp=int(time.time())
        ) is False


def test_parse_callback_body_nests_form_fields_and_ignores_non_dict():
    body = parse_callback_body(
        {
            "goods_sn": "G1",
            "_requestId": "R1",
            "retrieve_info[fail_img_info][0][examine_remark]": "请重拍",
        }
    )
    assert body["goods_sn"] == "G1"
    assert body["_requestId"] == "R1"
    assert body["retrieve_info"]["fail_img_info"][0]["examine_remark"] == "请重拍"
    assert parse_callback_body("raw-string") == {}
    assert parse_callback_body(None) == {}