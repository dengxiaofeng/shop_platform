"""95分 4.7 卖家发货 / 4.8 平台发货回调：响应格式、幂等与失败处理。"""

from contextlib import ExitStack
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from app import create_app
from app.services import fen95_webhook as wh
from app.services.order_sync import is_new_sale_cycle


def _run_ship_handler(
    handler,
    *,
    body,
    headers=None,
    query=None,
    sync_result=None,
    sync_error=None,
    duplicate=False,
    account_missing=False,
    extra_patches=None,
):
    application = create_app()
    account = SimpleNamespace(id=5, shop_name="三奢集")
    wh_obj = SimpleNamespace(id=11, status="received", error=None, processed_at=None)
    with application.app_context(), ExitStack() as stack:
        stack.enter_context(
            patch.object(wh, "find_fen95_account", return_value=None if account_missing else account)
        )
        load_event = stack.enter_context(
            patch.object(wh, "_load_or_create_webhook_event", return_value=(wh_obj, duplicate))
        )
        sync = stack.enter_context(patch.object(wh, "sync_fen95_orders_for_goods_sn"))
        mock_db = stack.enter_context(patch.object(wh, "db"))
        for extra in extra_patches or []:
            stack.enter_context(extra)
        mock_db.session.get.side_effect = lambda model, ident: wh_obj if model is wh.WebhookEvent else None
        if sync_error:
            sync.side_effect = RuntimeError(sync_error)
        else:
            sync.return_value = sync_result or {"fetched": 1, "created": 0, "updated": 1, "failed": 0}
        response, status = handler(headers=headers or {}, query=query or {}, body=body)
        result = response.get_json()
    return result, status, wh_obj, load_event, sync, mock_db


def test_seller_ship_callback_syncs_and_marks_processed():
    body = {"goods_sn": "G1", "order_type": 0}
    result, status, wh_obj, load_event, sync, mock_db = _run_ship_handler(
        wh.handle_fen95_seller_ship_callback, body=body
    )
    assert status == 200
    assert result == {
        "status": 0,
        "msg": "操作成功",
        "data": {
            "goods_sn": "G1",
            "order_type": "0",
            "sync": {"fetched": 1, "created": 0, "updated": 1, "failed": 0},
        },
    }
    assert load_event.call_args.kwargs["event_type"] == "fen95.seller_ship"
    assert load_event.call_args.kwargs["external_id"] == wh.order_ship_event_id(body, {})
    sync.assert_called_once()
    assert sync.call_args.args[1] == "G1"
    assert wh_obj.status == "processed"
    assert wh_obj.processed_at is not None
    assert mock_db.session.commit.called


def test_platform_ship_callback_syncs_and_marks_processed():
    body = {"goods_sn": "G1", "order_type": 0}
    result, status, wh_obj, load_event, sync, _mock_db = _run_ship_handler(
        wh.handle_fen95_platform_ship_callback, body=body
    )
    assert status == 200
    assert result["status"] == 0
    assert result["msg"] == "操作成功"
    assert result["data"]["goods_sn"] == "G1"
    assert load_event.call_args.kwargs["event_type"] == "fen95.platform_ship"
    assert load_event.call_args.kwargs["external_id"] == wh.platform_ship_event_id(body, {})
    sync.assert_called_once()
    assert wh_obj.status == "processed"


def test_ship_callbacks_accept_colon_order_type_key():
    body = {"goods_sn": "G1", "order_type:": 1}
    result, _status, _wh_obj, _load_event, _sync, _mock_db = _run_ship_handler(
        wh.handle_fen95_seller_ship_callback, body=body
    )
    assert result["status"] == 0
    assert result["data"]["order_type"] == "1"


def test_ship_callback_missing_goods_sn_returns_failure():
    application = create_app()
    account = SimpleNamespace(id=5, shop_name="三奢集")
    with application.app_context(), patch.object(
        wh, "find_fen95_account", return_value=account
    ), patch.object(wh, "_record_rejected_webhook") as rejected, patch.object(
        wh, "sync_fen95_orders_for_goods_sn"
    ) as sync:
        response, status = wh.handle_fen95_platform_ship_callback(
            headers={}, query={}, body={"order_type": 0}
        )
        result = response.get_json()
    assert status == 200
    assert result == {"status": 1, "msg": "缺少 goods_sn", "data": None}
    rejected.assert_called_once()
    assert rejected.call_args.kwargs["event_type"] == "fen95.platform_ship"
    sync.assert_not_called()


def test_ship_callback_duplicate_short_circuits():
    for handler in (wh.handle_fen95_seller_ship_callback, wh.handle_fen95_platform_ship_callback):
        result, status, _wh_obj, _load_event, sync, _mock_db = _run_ship_handler(
            handler, body={"goods_sn": "G1", "order_type": 0}, duplicate=True
        )
        assert status == 200
        assert result["status"] == 0
        assert result["data"] == {"duplicate": True, "webhook_event_id": 11, "status": "received"}
        sync.assert_not_called()


def test_seller_ship_sync_failure_returns_status_1():
    result, status, wh_obj, _load_event, _sync, mock_db = _run_ship_handler(
        wh.handle_fen95_seller_ship_callback,
        body={"goods_sn": "G1", "order_type": 0},
        sync_error="boom",
    )
    assert status == 200
    assert result == {"status": 1, "msg": "发货状态同步失败：boom", "data": None}
    assert wh_obj.status == "failed"
    assert wh_obj.error == "boom"
    assert wh_obj.processed_at is not None
    assert mock_db.session.rollback.called
    assert mock_db.session.commit.called


def test_platform_ship_sync_failure_returns_status_1():
    result, status, wh_obj, _load_event, _sync, _mock_db = _run_ship_handler(
        wh.handle_fen95_platform_ship_callback,
        body={"goods_sn": "G1", "order_type": 0},
        sync_error="timeout",
    )
    assert status == 200
    assert result["status"] == 1
    assert result["msg"] == "平台发货状态同步失败：timeout"
    assert wh_obj.status == "failed"


def test_ship_callback_unknown_account_returns_409():
    result, status, _wh_obj, _load_event, sync, _mock_db = _run_ship_handler(
        wh.handle_fen95_seller_ship_callback,
        body={"goods_sn": "G1", "order_type": 0},
        account_missing=True,
    )
    assert status == 409
    assert result["status"] == 90001
    assert result["msg"] == "未找到对应 95 分店铺"
    sync.assert_not_called()


def _order(**overrides):
    values = {
        "payment_status": "cancelled",
        "fulfillment_status": "cancelled",
        "paid_at": datetime(2026, 12, 15, 13, 16, 40),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_is_new_sale_cycle_detects_new_payment_after_cancel():
    assert is_new_sale_cycle(
        _order(),
        incoming_payment="paid",
        incoming_fulfillment="pending_shipment",
        incoming_paid_at=datetime(2026, 12, 15, 14, 48, 47),
    )
    assert is_new_sale_cycle(
        _order(paid_at=None),
        incoming_payment="paid",
        incoming_fulfillment="shipped",
        incoming_paid_at=datetime(2026, 12, 15, 14, 48, 47),
    )


def test_is_new_sale_cycle_ignores_stale_or_unpaid_sync():
    # 取消回调里 buyer_info 被清空（无 paidAt / 未支付）不能把订单重新激活
    assert not is_new_sale_cycle(
        _order(),
        incoming_payment="unpaid",
        incoming_fulfillment="unfulfilled",
        incoming_paid_at=None,
    )
    # 仍是旧支付时间（重复同步旧成交）不能激活
    assert not is_new_sale_cycle(
        _order(),
        incoming_payment="paid",
        incoming_fulfillment="pending_shipment",
        incoming_paid_at=datetime(2026, 12, 15, 13, 16, 40),
    )
    # 正常进行中的订单不走新周期逻辑（交给单调推进）
    assert not is_new_sale_cycle(
        _order(payment_status="paid", fulfillment_status="pending_shipment"),
        incoming_payment="paid",
        incoming_fulfillment="shipped",
        incoming_paid_at=datetime(2026, 12, 15, 14, 48, 47),
    )
