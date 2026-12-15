from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.adapters.fen95.adapter import PATH_UPDATE_ORDER_GOODS, Fen95Adapter, Fen95OpenClient
from app.common.time import utcnow
from app.services.publishing import (
    _FEN95_AUDIT_PENDING_KEY,
    _FEN95_AUDIT_PENDING_TTL,
    PublishingError,
    _fen95_audit_pending_at,
    _fen95_listing_editable,
    _fen95_listing_update_payload,
    _fen95_mark_audit_pending,
    reconcile_platform_product,
    republish_platform_product,
    update_platform_product_info,
)


def test_update_order_goods_uses_query_auth():
    client = Fen95OpenClient.__new__(Fen95OpenClient)
    with patch.object(Fen95OpenClient, "_request", return_value={}) as mock_request:
        client.update_order_goods({"goods_sn": "G1", "title": "t"})
    mock_request.assert_called_once_with(
        "POST",
        PATH_UPDATE_ORDER_GOODS,
        payload={"goods_sn": "G1", "title": "t"},
        auth_in_query=True,
    )


def test_adapter_update_product_builds_payload():
    adapter = Fen95Adapter()
    client = MagicMock()
    client.update_order_goods.return_value = {}
    adapter.client_for = MagicMock(return_value=client)

    result = adapter.update_product(
        MagicMock(),
        {
            "goods_sn": "BK2034328",
            "externalId": "BK2034328",
            "title": "标" * 200,
            "brand_id": "1",
            "l1_category_id": 25,
            "l2_category_id": 27,
            "first_img": "https://cdn.example.com/1.jpg",
            "general_imgs": ["https://cdn.example.com/1.jpg", "https://cdn.example.com/2.jpg"],
            "quality": 20,
            "price": "2999",
            "size": "M",
            "parts": "防尘袋",
            "code": "A123",
            "remark": "备注",
            "flaw_imgs": ["https://cdn.example.com/f1.jpg"],
            "support_bargain": 1,
            "fit_id": 9,
        },
    )

    assert result["success"] is True
    assert result["remote_status"] == "pending"
    body = client.update_order_goods.call_args.args[0]
    assert body["goods_sn"] == "BK2034328"
    assert len(body["title"]) == 128
    assert body["brand_id"] == 1
    assert body["price"] == 2999
    assert body["general_imgs"] == ["https://cdn.example.com/1.jpg", "https://cdn.example.com/2.jpg"]
    assert body["flaw_imgs"] == ["https://cdn.example.com/f1.jpg"]
    # updateOrderGoods 支持 support_bargain / fit_id，按整数透传
    assert body["support_bargain"] == 1
    assert body["fit_id"] == 9


def test_adapter_update_product_requires_goods_sn():
    adapter = Fen95Adapter()
    result = adapter.update_product(MagicMock(), {"title": "x"})
    assert result["success"] is False
    assert "goods_sn" in result["message"]


def test_adapter_update_product_invalid_price():
    adapter = Fen95Adapter()
    adapter.client_for = MagicMock()
    result = adapter.update_product(MagicMock(), {"goods_sn": "G1", "price": "abc"})
    assert result["success"] is False
    assert "price" in result["message"]


def _listing(remote_status, audit_status=None):
    listing = MagicMock()
    listing.remote_status = remote_status
    listing.payload = {"fen95_audit": {"status": audit_status}} if audit_status is not None else {}
    return listing


def test_listing_editable_rules():
    assert _fen95_listing_editable(_listing("inactive")) == (True, "已下架")
    assert _fen95_listing_editable(_listing("delisted")) == (True, "已下架")
    assert _fen95_listing_editable(_listing("failed", 3)) == (True, "审核中退回修改")
    assert _fen95_listing_editable(_listing("failed", "3")) == (True, "审核中退回修改")
    # 审核不通过（2）不允许多次编辑重提，正常在售/审核中同样不可改
    assert _fen95_listing_editable(_listing("failed", 2)) == (False, "")
    assert _fen95_listing_editable(_listing("failed")) == (False, "")
    assert _fen95_listing_editable(_listing("active")) == (False, "")
    assert _fen95_listing_editable(_listing("publishing")) == (False, "")


def test_update_info_route_registered():
    application = create_app()
    rules = {
        (str(rule), tuple(sorted(rule.methods)))
        for rule in application.url_map.iter_rules()
        if "update-info" in str(rule)
    }
    assert ("/api/v1/platform-products/update-info", ("OPTIONS", "POST")) in rules


def _fen95_republish_subjects(l2_category_id=30):
    sku = MagicMock()
    sku.sku_code = "SKU2334"
    sku.attributes = {}
    product = MagicMock()
    product.title = "三奢集测试商品"
    product.attributes = {}
    product.brand_id = None
    product.category_id = None
    product.condition_grade = None
    listing = MagicMock()
    listing.external_listing_id = "OWN-20261214-5FB58D"
    listing.price = Decimal("18000")
    listing.payload = {
        "fen95": {
            "goods_sn": "OLD-GOODS-SN",
            "title": "三奢集测试商品",
            "brand_id": 968,
            "l1_category_id": 25,
            "l2_category_id": l2_category_id,
            "first_img": "https://cdn.example.com/1.jpg",
            "general_imgs": ["https://cdn.example.com/1.jpg", "https://cdn.example.com/2.jpg"],
            "quality": 1,
            "price": 17999,
        }
    }
    account = MagicMock()
    account.id = None
    return listing, account, sku, product


def test_fen95_update_payload_forces_listing_goods_sn_and_filters_fields():
    listing, account, sku, product = _fen95_republish_subjects()
    fen95_fields, payload, update_payload = _fen95_listing_update_payload(listing, account, sku, product)
    assert fen95_fields["l2_category_id"] == 30
    assert payload["goods_sn"] == "OWN-20261214-5FB58D"
    assert update_payload["goods_sn"] == "OWN-20261214-5FB58D"
    assert update_payload["l2_category_id"] == 30
    assert update_payload["price"] == 17999
    assert "goodsSn" not in update_payload and "goods_sn" in update_payload


def test_fen95_update_payload_requires_l2_category():
    listing, account, sku, product = _fen95_republish_subjects(l2_category_id=None)
    with pytest.raises(PublishingError, match="l2_category_id"):
        _fen95_listing_update_payload(listing, account, sku, product)


def test_mark_audit_pending_clears_old_audit_and_records_time():
    now = utcnow()
    meta = {
        "fen95_audit": {"status": 3, "reason": "图片上传失败"},
        "fen95_remote_status": {"audit_status": 3},
        "other": 1,
    }
    _fen95_mark_audit_pending(meta, now)
    assert "fen95_audit" not in meta
    assert "fen95_remote_status" not in meta
    assert meta["other"] == 1
    assert _fen95_audit_pending_at(meta) == now
    assert _fen95_audit_pending_at({}) is None
    assert _fen95_audit_pending_at({_FEN95_AUDIT_PENDING_KEY: "bad"}) is None


def test_clear_fen95_pending_removes_marker():
    from app.services.fen95_webhook import _clear_fen95_pending

    meta = {_FEN95_AUDIT_PENDING_KEY: "2026-01-01T00:00:00", "keep": 1}
    _clear_fen95_pending(meta)
    assert meta == {"keep": 1}


def _reconcile_subjects(remote_status, payload):
    listing = SimpleNamespace(
        id=1,
        account_id=2,
        external_listing_id="SN1",
        remote_status=remote_status,
        desired_status="active",
        payload=payload,
        last_synced_at=None,
    )
    account = SimpleNamespace(id=2, platform_id=3, config={})
    platform = SimpleNamespace(code="fen95")
    return listing, account, platform


def _run_reconcile(listing, account, platform, adapter, refresh=None):
    with patch("app.services.publishing.db") as mock_db, patch(
        "app.services.publishing.get_adapter", return_value=adapter
    ):
        mock_db.session.get.side_effect = [listing, account, platform]
        if refresh is not None:
            mock_db.session.refresh.side_effect = refresh
        result = reconcile_platform_product(1)
    return result, mock_db


def test_reconcile_skips_when_callback_updated_listing_during_query():
    listing, account, platform = _reconcile_subjects("publishing", {})
    adapter = MagicMock()
    adapter.get_product_status.return_value = {"success": True, "remote_status": "active"}

    def refresh(obj):
        obj.remote_status = "failed"
        obj.payload = {"fen95_audit": {"status": 3, "reason": "退回修改"}}

    result, mock_db = _run_reconcile(listing, account, platform, adapter, refresh=refresh)
    assert result.remote_status == "failed"
    assert result.payload["fen95_audit"]["status"] == 3
    assert mock_db.session.commit.called


def test_reconcile_keeps_audit_returned_status_even_if_remote_active():
    listing, account, platform = _reconcile_subjects(
        "failed", {"fen95_audit": {"status": 3, "reason": "图片失败"}}
    )
    adapter = MagicMock()
    adapter.get_product_status.return_value = {"success": True, "remote_status": "active"}
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "failed"
    assert _fen95_listing_editable(result) == (True, "审核中退回修改")


def test_reconcile_keeps_publishing_during_pending_window():
    pending_meta = {_FEN95_AUDIT_PENDING_KEY: utcnow().isoformat()}
    listing, account, platform = _reconcile_subjects("publishing", dict(pending_meta))
    adapter = MagicMock()
    adapter.get_product_status.return_value = {"success": True, "remote_status": "inactive"}
    result, mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "publishing"
    assert result.payload.get(_FEN95_AUDIT_PENDING_KEY) == pending_meta[_FEN95_AUDIT_PENDING_KEY]
    assert mock_db.session.commit.called
    # 未超时不会写回下架状态
    assert mock_db.session.add.call_count == 0


def test_reconcile_keeps_publishing_in_pending_window_even_if_remote_active():
    pending_meta = {_FEN95_AUDIT_PENDING_KEY: utcnow().isoformat()}
    listing, account, platform = _reconcile_subjects("publishing", dict(pending_meta))
    adapter = MagicMock()
    adapter.get_product_status.return_value = {"success": True, "remote_status": "active"}
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    # 审核约 24 小时，收到审核通过（审核状态=1 或回调）前不因 goodsInfo 出售中提前变为已上架
    assert result.remote_status == "publishing"
    assert result.payload.get(_FEN95_AUDIT_PENDING_KEY) == pending_meta[_FEN95_AUDIT_PENDING_KEY]


def test_reconcile_expired_pending_accepts_remote_inactive():
    stale = (utcnow() - _FEN95_AUDIT_PENDING_TTL - timedelta(minutes=1)).isoformat()
    listing, account, platform = _reconcile_subjects("publishing", {_FEN95_AUDIT_PENDING_KEY: stale})
    adapter = MagicMock()
    adapter.get_product_status.return_value = {"success": True, "remote_status": "inactive"}
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "inactive"
    assert _FEN95_AUDIT_PENDING_KEY not in result.payload


def test_republish_fen95_rejects_non_editable_status():
    listing = MagicMock()
    listing.id = 9
    listing.sku_id = 1
    listing.account_id = 2
    listing.remote_status = "active"
    listing.payload = {}
    account = MagicMock()
    account.status = "enabled"
    platform = MagicMock()
    platform.code = "fen95"
    platform.name = "95分"
    with patch("app.services.publishing.db") as mock_db, patch(
        "app.services.publishing._listing_sku_product", return_value=(MagicMock(), MagicMock())
    ), patch("app.services.publishing.get_adapter"), patch(
        "app.services.inventory.available_for_sku", return_value=3
    ):
        mock_db.session.get.side_effect = [listing, account, platform]
        with pytest.raises(PublishingError, match="仅「已下架」"):
            republish_platform_product(9)


def test_republish_fen95_success_clears_audit_and_marks_pending():
    listing, account, sku, product = _fen95_republish_subjects()
    listing.id = 5
    listing.sku_id = 1
    listing.account_id = 2
    listing.remote_status = "inactive"
    listing.desired_status = "inactive"
    listing.title = "old title"
    listing.price = Decimal("18000")
    listing.payload["fen95_audit"] = {"status": 3, "reason": "退回修改"}
    account.status = "enabled"
    platform = MagicMock()
    platform.code = "fen95"
    platform.name = "95分"
    adapter = MagicMock()
    adapter.update_product.return_value = {"success": True, "remote_status": "pending", "message": "ok"}
    with patch("app.services.publishing.db") as mock_db, patch(
        "app.services.publishing._listing_sku_product", return_value=(sku, product)
    ), patch("app.services.publishing.get_adapter", return_value=adapter), patch(
        "app.services.publishing._notify_listing"
    ), patch("app.services.inventory.available_for_sku", return_value=5):
        mock_db.session.get.side_effect = [listing, account, platform]
        result = republish_platform_product(5)
    assert result.remote_status == "publishing"
    assert result.desired_status == "active"
    assert "fen95_audit" not in result.payload
    assert _FEN95_AUDIT_PENDING_KEY in result.payload
    assert result.payload["fen95"]["goods_sn"] == "OWN-20261214-5FB58D"
    assert result.payload["fen95"]["price"] == 17999
    assert mock_db.session.commit.called


def test_update_info_success_clears_audit_and_marks_pending():
    listing, account, sku, product = _fen95_republish_subjects()
    listing.id = 5
    listing.sku_id = 1
    listing.account_id = 2
    listing.remote_status = "inactive"
    listing.desired_status = "inactive"
    listing.title = "old title"
    listing.price = Decimal("18000")
    listing.payload["fen95_audit"] = {"status": 3, "reason": "退回修改"}
    account.status = "enabled"
    platform = MagicMock()
    platform.code = "fen95"
    platform.name = "95分"
    adapter = MagicMock()
    adapter.update_product.return_value = {"success": True, "remote_status": "pending", "message": "ok"}
    with patch("app.services.publishing.db") as mock_db, patch(
        "app.services.publishing.get_adapter", return_value=adapter
    ):
        mock_db.session.get.side_effect = [listing, account, platform, sku, product]
        result = update_platform_product_info(5, {"title": "修改后的标题", "price": 18888}, actor_id=1)
    assert result.remote_status == "publishing"
    assert result.desired_status == "active"
    assert "fen95_audit" not in result.payload
    assert _FEN95_AUDIT_PENDING_KEY in result.payload
    assert result.payload["fen95"]["title"] == "修改后的标题"
    assert result.title == "修改后的标题"
    assert int(result.price) == 18879
    assert mock_db.session.commit.called


def test_adapter_get_product_status_enriches_32_33_states():
    adapter = Fen95Adapter()
    client = MagicMock()
    client.goods_info.return_value = {"goods_sn": "G1", "status": 2}
    client.get_order_list.return_value = [
        {"goods_sn": "G1", "goods_info": {"status": 0, "audit_status": 1}}
    ]
    adapter.client_for = MagicMock(return_value=client)

    result = adapter.get_product_status(MagicMock(), "G1")

    assert result["success"] is True
    # goodsInfo 的 1-based 状态仍作为主来源
    assert result["remote_status"] == "active"
    data = result["data"]
    assert data["goods_info_status"] == 2
    assert data["goods_info_status_label"] == "出售中"
    assert data["product_status"] == 0
    assert data["product_status_key"] == "active"
    assert data["product_status_label"] == "已上架"
    assert data["audit_status"] == 1
    assert data["audit_status_key"] == "approved"
    assert data["audit_status_label"] == "审核通过"
    assert data["order_goods_info"] == {"status": 0, "audit_status": 1}


def test_adapter_get_product_status_falls_back_to_32_when_goods_info_unknown():
    adapter = Fen95Adapter()
    client = MagicMock()
    client.goods_info.return_value = {"goods_sn": "G1"}
    client.get_order_list.return_value = [
        {"goods_sn": "G1", "goods_info": {"status": 2, "audit_status": 3}}
    ]
    adapter.client_for = MagicMock(return_value=client)

    result = adapter.get_product_status(MagicMock(), "G1")

    assert result["success"] is True
    assert result["remote_status"] == "inactive"
    assert result["data"]["audit_status"] == 3
    assert result["data"]["audit_status_key"] == "returned"
    assert result["data"]["audit_status_label"] == "退回修改"


def test_adapter_get_product_status_tolerates_order_list_failure():
    adapter = Fen95Adapter()
    client = MagicMock()
    client.goods_info.return_value = {"goods_sn": "G1", "status": 4}
    client.get_order_list.side_effect = RuntimeError("timeout")
    adapter.client_for = MagicMock(return_value=client)

    result = adapter.get_product_status(MagicMock(), "G1")

    assert result["success"] is True
    assert result["remote_status"] == "inactive"
    assert result["data"]["product_status"] is None
    assert result["data"]["product_status_key"] == "unknown"
    assert result["data"]["audit_status"] is None


def test_reconcile_records_fen95_remote_status_snapshot():
    listing, account, platform = _reconcile_subjects("publishing", {})
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "active",
        "data": {
            "goods_info_status": 2,
            "goods_info_status_label": "出售中",
            "product_status": 0,
            "audit_status": 1,
        },
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "active"
    snapshot = result.payload["fen95_remote_status"]
    assert snapshot["goods_info_status"] == 2
    assert snapshot["product_status"] == 0
    assert snapshot["product_status_key"] == "active"
    assert snapshot["product_status_label"] == "已上架"
    assert snapshot["audit_status"] == 1
    assert snapshot["audit_status_key"] == "approved"
    assert snapshot["audit_status_label"] == "审核通过"
    assert snapshot["synced_at"]


def test_reconcile_marks_failed_for_remote_returned_modify():
    listing, account, platform = _reconcile_subjects(
        "publishing", {_FEN95_AUDIT_PENDING_KEY: utcnow().isoformat()}
    )
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "pending",
        "data": {"goods_info_status": 1, "product_status": 1, "audit_status": 3},
    }
    result, mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "failed"
    audit = result.payload["fen95_audit"]
    assert audit["status"] == 3
    assert audit["key"] == "returned"
    assert audit["label"] == "退回修改"
    assert audit["source"] == "order_list"
    assert _FEN95_AUDIT_PENDING_KEY not in result.payload
    assert _fen95_listing_editable(result) == (True, "审核中退回修改")
    assert mock_db.session.commit.called


def test_reconcile_keeps_publishing_for_remote_audit_pending():
    listing, account, platform = _reconcile_subjects("publishing", {})
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "inactive",
        "data": {"goods_info_status": 4, "product_status": 2, "audit_status": 0},
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "publishing"
    audit = result.payload["fen95_audit"]
    assert audit["status"] == 0
    assert audit["key"] == "pending"
    assert audit["label"] == "待审核"


def test_reconcile_keeps_publishing_when_audit_pending_even_if_remote_active():
    # 95分提交后 App 显示「待上架」：审核通过前即使 goodsInfo 返回出售中也不能标为已上架
    listing, account, platform = _reconcile_subjects(
        "publishing", {_FEN95_AUDIT_PENDING_KEY: utcnow().isoformat()}
    )
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "active",
        "data": {"goods_info_status": 2, "product_status": 0, "audit_status": 0},
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "publishing"
    audit = result.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (0, "pending", "待审核")
    assert _FEN95_AUDIT_PENDING_KEY not in result.payload
    snapshot = result.payload["fen95_remote_status"]
    assert snapshot["goods_info_status"] == 2
    assert snapshot["audit_status"] == 0


def test_reconcile_promotes_active_after_audit_approved():
    listing, account, platform = _reconcile_subjects(
        "publishing",
        {
            _FEN95_AUDIT_PENDING_KEY: utcnow().isoformat(),
            "fen95_audit": {"status": 0, "key": "pending", "label": "待审核", "source": "order_list"},
        },
    )
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "active",
        "data": {"goods_info_status": 2, "product_status": 0, "audit_status": 1},
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "active"
    assert "fen95_audit" not in result.payload
    assert _FEN95_AUDIT_PENDING_KEY not in result.payload
    assert result.payload["fen95_remote_status"]["audit_status"] == 1


def test_reconcile_promotes_publishing_after_webhook_approved_with_stale_audit_zero():
    # webhook 已通知审核通过，但远端 getOrderList 仍返回旧的 audit_status=0，不能被回退为待审核
    listing, account, platform = _reconcile_subjects(
        "publishing",
        {"fen95_audit": {"status": 1, "key": "approved", "label": "审核通过", "source": "goods_audit"}},
    )
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "active",
        "data": {"goods_info_status": 2, "product_status": 0, "audit_status": 0},
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "active"
    audit = result.payload["fen95_audit"]
    assert (audit["status"], audit["key"], audit["label"]) == (1, "approved", "审核通过")


def test_reconcile_keeps_inactive_when_desired_inactive_and_audit_pending():
    listing, account, platform = _reconcile_subjects("inactive", {})
    listing.desired_status = "inactive"
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "inactive",
        "data": {"goods_info_status": 4, "product_status": 2, "audit_status": 0},
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    assert result.remote_status == "inactive"
    assert _fen95_listing_editable(result) == (True, "已下架")


def test_reconcile_keeps_inactive_when_remote_delisted_with_audit_rejected():
    listing, account, platform = _reconcile_subjects("inactive", {})
    adapter = MagicMock()
    adapter.get_product_status.return_value = {
        "success": True,
        "remote_status": "inactive",
        "data": {"goods_info_status": 4, "product_status": 2, "audit_status": 2},
    }
    result, _mock_db = _run_reconcile(listing, account, platform, adapter)
    # 已下架商品保持可编辑入口，不被远端审核不通过覆盖为不可编辑的 failed
    assert result.remote_status == "inactive"
    assert _fen95_listing_editable(result) == (True, "已下架")
    assert "fen95_audit" not in result.payload
