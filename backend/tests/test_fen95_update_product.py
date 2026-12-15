from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.adapters.fen95.adapter import PATH_UPDATE_ORDER_GOODS, Fen95Adapter, Fen95OpenClient
from app.services.publishing import PublishingError, _fen95_listing_editable, _fen95_listing_update_payload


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
