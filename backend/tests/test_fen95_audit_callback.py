"""95分 4.6 审核结果回调：form-urlencoded 嵌套参数解析与幂等键。"""

from types import SimpleNamespace
from unittest.mock import patch

from app import create_app
from app.services.fen95_webhook import audit_result_event_id, nest_form_params
from app.services.publishing import _FEN95_AUDIT_PENDING_KEY, _fen95_listing_editable


def test_nest_form_params_php_array():
    # 95分文档示例（application/x-www-form-urlencoded，PHP 风格数组参数）
    flat = {
        "goods_sn": "BK2034328",
        "_requestId": "1FFD6F0D-0418-55B6-DAA6-D31A03ACB6C1",
        "audit_status": "3",
        "reason": "",
        "retrieve_info[fail_img_info][0][fail_img]": "https://s.example.com/a.jpeg",
        "retrieve_info[fail_img_info][0][examine_remark]": "JIU-正面图",
        "retrieve_info[fail_img_info][1][fail_img]": "https://s.example.com/b.jpeg",
        "retrieve_info[fail_img_info][1][examine_remark]": "请重拍",
        "retrieve_info[fail_flaw_img_info][0][fail_img]": "https://s.example.com/c.jpeg",
        "retrieve_info[fail_flaw_img_info][0][examine_remark]": "图片模糊",
    }
    nested = nest_form_params(flat)
    assert nested["goods_sn"] == "BK2034328"
    assert nested["audit_status"] == "3"
    info = nested["retrieve_info"]
    assert isinstance(info, dict)
    assert [row["examine_remark"] for row in info["fail_img_info"]] == ["JIU-正面图", "请重拍"]
    assert info["fail_img_info"][0]["fail_img"] == "https://s.example.com/a.jpeg"
    assert info["fail_flaw_img_info"][0]["examine_remark"] == "图片模糊"


def test_nest_form_params_keeps_plain_keys():
    nested = nest_form_params({"goods_sn": "G1", "audit_status": "1", "reason": ""})
    assert nested == {"goods_sn": "G1", "audit_status": "1", "reason": ""}


def test_nest_form_params_handles_empty_bracket_append():
    nested = nest_form_params({"a[]": "x", "a[][k]": "y"})
    assert "a" in nested


def test_audit_result_event_id_prefers_request_id():
    body = {"_requestId": "1FFD6F0D-0418-55B6-DAA6-D31A03ACB6C1", "goods_sn": "G1"}
    assert audit_result_event_id(body, {}) == "1FFD6F0D-0418-55B6-DAA6-D31A03ACB6C1"


def test_audit_result_event_id_stable_and_distinct():
    body = {"goods_sn": "G1", "audit_status": 3, "reason": ""}
    assert audit_result_event_id(dict(body), {}) == audit_result_event_id(dict(body), {})
    other = {"goods_sn": "G1", "audit_status": 2, "reason": "平台不支持"}
    assert audit_result_event_id(body, {}) != audit_result_event_id(other, {})


def test_audit_result_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/audit/result" in rules


def _webhook_listing(payload=None, remote_status="publishing"):
    return SimpleNamespace(
        id=1,
        account_id=2,
        sku_id=3,
        external_listing_id="G1",
        payload=dict(payload or {}),
        remote_status=remote_status,
        last_synced_at=None,
    )


def test_apply_goods_audit_status_0_marks_pending():
    from app.services import fen95_webhook as wh

    account = SimpleNamespace(id=2, shop_name="店")
    listing = _webhook_listing()
    with patch.object(wh, "_listing_for_goods_sn", return_value=listing), patch.object(
        wh, "db"
    ) as mock_db, patch.object(wh, "_notify_fen95_listing_issue") as notify:
        detail = wh._apply_goods_audit(account, {"goods_sn": "G1", "audit_status": 0}, "G1")
    assert detail["matched"] is True
    assert detail["remote_status"] == "publishing"
    assert listing.remote_status == "publishing"
    assert _FEN95_AUDIT_PENDING_KEY in listing.payload
    audit = listing.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (0, "pending", "待审核")
    assert audit["source"] == "goods_audit"
    log = mock_db.session.add.call_args.args[0]
    assert log.action == "goods_audit"
    assert log.result == "pending"
    assert log.error_category == "audit_pending"
    assert notify.call_count == 0
    assert mock_db.session.commit.called


def test_apply_goods_audit_status_2_marks_rejected():
    from app.services import fen95_webhook as wh

    account = SimpleNamespace(id=2, shop_name="店")
    listing = _webhook_listing({_FEN95_AUDIT_PENDING_KEY: "2026-01-01T00:00:00"})
    with patch.object(wh, "_listing_for_goods_sn", return_value=listing), patch.object(
        wh, "db"
    ) as mock_db, patch.object(wh, "_notify_fen95_listing_issue") as notify:
        wh._apply_goods_audit(account, {"goods_sn": "G1", "audit_status": 2}, "G1")
    assert listing.remote_status == "failed"
    assert _FEN95_AUDIT_PENDING_KEY not in listing.payload
    audit = listing.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (2, "rejected", "审核不通过")
    log = mock_db.session.add.call_args.args[0]
    assert log.result == "failed"
    assert log.error_category == "audit_rejected"
    assert log.error == "审核不通过"
    assert notify.call_args.kwargs["headline"] == "审核不通过"
    assert _fen95_listing_editable(listing) == (False, "")


def test_apply_goods_audit_status_3_marks_returned_editable():
    from app.services import fen95_webhook as wh

    account = SimpleNamespace(id=2, shop_name="店")
    listing = _webhook_listing()
    with patch.object(wh, "_listing_for_goods_sn", return_value=listing), patch.object(
        wh, "db"
    ) as mock_db, patch.object(wh, "_notify_fen95_listing_issue") as notify:
        wh._apply_goods_audit(
            account, {"goods_sn": "G1", "audit_status": 3, "reason": "图片不清晰"}, "G1"
        )
    assert listing.remote_status == "failed"
    audit = listing.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (3, "returned", "退回修改")
    assert audit["reason"] == "图片不清晰"
    log = mock_db.session.add.call_args.args[0]
    assert log.error_category == "audit_returned"
    assert log.error == "图片不清晰"
    assert notify.call_args.kwargs["headline"] == "退回修改"
    assert _fen95_listing_editable(listing) == (True, "审核中退回修改")


def test_apply_goods_audit_status_1_clears_pending_and_reconciles():
    from app.services import fen95_webhook as wh

    account = SimpleNamespace(id=2, shop_name="店")
    listing = _webhook_listing({_FEN95_AUDIT_PENDING_KEY: "2026-01-01T00:00:00"})
    with patch.object(wh, "_listing_for_goods_sn", return_value=listing), patch.object(
        wh, "db"
    ), patch.object(wh, "_reconcile_listing_if_exists", return_value=True) as reconcile:
        detail = wh._apply_goods_audit(account, {"goods_sn": "G1", "audit_status": "1"}, "G1")
    assert _FEN95_AUDIT_PENDING_KEY not in listing.payload
    audit = listing.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (1, "approved", "审核通过")
    assert detail["reconciled"] is True
    reconcile.assert_called_once_with(account, "G1")


def test_audit_result_callback_status_0_keeps_publishing_pending():
    from app.services import fen95_webhook as wh

    application = create_app()
    account = SimpleNamespace(id=2, shop_name="店")
    listing = _webhook_listing(remote_status="active")
    wh_obj = SimpleNamespace(id=7, status="received", error=None, processed_at=None)
    body = {"goods_sn": "G1", "audit_status": "0", "_requestId": "req-0"}
    with application.app_context(), patch.object(
        wh, "find_fen95_account", return_value=account
    ), patch.object(wh, "_load_or_create_webhook_event", return_value=(wh_obj, False)), patch.object(
        wh, "db"
    ) as mock_db, patch.object(wh, "_notify_audit_result") as notify:
        mock_db.session.scalar.return_value = listing
        mock_db.session.get.side_effect = lambda model, ident: wh_obj if model is wh.WebhookEvent else None
        response, status = wh.handle_fen95_audit_result_callback(headers={}, query={}, body=body)
        result = response.get_json()
    assert status == 200
    assert result["status"] == 0
    data = result["data"]
    assert data["audit_status"] == 0
    assert data["audit_key"] == "pending"
    assert data["audit_label"] == "待审核"
    assert data["remote_status"] == "publishing"
    assert listing.remote_status == "publishing"
    assert _FEN95_AUDIT_PENDING_KEY in listing.payload
    audit = listing.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (0, "pending", "待审核")
    assert audit["source"] == "audit_result"
    log = mock_db.session.add.call_args.args[0]
    assert log.action == "audit_result"
    assert log.result == "pending"
    assert log.error_category == "audit_pending"
    assert notify.call_count == 0
    assert wh_obj.status == "processed"


def test_audit_result_callback_status_3_marks_returned_and_notifies():
    from app.services import fen95_webhook as wh

    application = create_app()
    account = SimpleNamespace(id=2, shop_name="店")
    listing = _webhook_listing({_FEN95_AUDIT_PENDING_KEY: "2026-01-01T00:00:00"})
    wh_obj = SimpleNamespace(id=8, status="received", error=None, processed_at=None)
    body = {
        "goods_sn": "G1",
        "audit_status": "3",
        "reason": "请重拍正面图",
        "_requestId": "req-3",
    }
    with application.app_context(), patch.object(
        wh, "find_fen95_account", return_value=account
    ), patch.object(wh, "_load_or_create_webhook_event", return_value=(wh_obj, False)), patch.object(
        wh, "db"
    ) as mock_db, patch.object(wh, "_notify_audit_result") as notify:
        mock_db.session.scalar.return_value = listing
        mock_db.session.get.side_effect = lambda model, ident: wh_obj if model is wh.WebhookEvent else None
        response, status = wh.handle_fen95_audit_result_callback(headers={}, query={}, body=body)
        result = response.get_json()
    assert status == 200
    data = result["data"]
    assert data["audit_status"] == 3
    assert data["audit_key"] == "returned"
    assert data["audit_label"] == "退回修改"
    assert data["remote_status"] == "failed"
    assert listing.remote_status == "failed"
    assert _FEN95_AUDIT_PENDING_KEY not in listing.payload
    audit = listing.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (3, "returned", "退回修改")
    assert audit["reason"] == "请重拍正面图"
    log = mock_db.session.add.call_args.args[0]
    assert log.result == "failed"
    assert log.error_category == "returned"
    assert log.error == "请重拍正面图"
    assert notify.call_count == 1
    assert notify.call_args.args[2] == 3
    assert _fen95_listing_editable(listing) == (True, "审核中退回修改")

