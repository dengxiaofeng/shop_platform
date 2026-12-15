"""小程序商品「修改信息」：载荷覆盖、适配器更新与挂售记录写回单元测试。"""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.adapters.miniprogram import MiniProgramAdapter
from app.adapters.miniprogram import adapter as adapter_module
from app.services.publishing import (
    PublishingError,
    _wechat_mp_listing_editable,
    _wechat_mp_listing_fields,
    _wechat_mp_listing_update_payload,
    build_wechat_mp_listing_payload,
    update_platform_product_info,
)


class _FakeSession:
    def __init__(self, rows):
        self._rows = rows

    def get(self, _model, key):
        return self._rows.get(key)


class _FakeClient:
    """替身小程序开放接口客户端：可按用例返回同步结果。"""

    def __init__(self, *, results=None, catalog=None):
        self.base_url = "http://mp.test/api/v1"
        self.token = "pat_test"
        self.results = results
        self.catalog = catalog or {"brands": [], "categories": []}
        self.sync_calls = []

    def catalog_meta(self):
        return self.catalog

    def sync_products(self, products):
        self.sync_calls.append(products)
        results = self.results
        if results is None:
            results = [
                {"externalId": item.get("externalId"), "ok": True, "status": "listed", "reviewStatus": "approved"}
                for item in products
            ]
        return {"created": 0, "updated": len(products), "unchanged": 0, "failed": 0, "results": results}


@pytest.fixture(autouse=True)
def _clear_catalog_cache():
    adapter_module._CATALOG_CACHE.clear()
    yield
    adapter_module._CATALOG_CACHE.clear()


def _product(**overrides):
    base = dict(
        id=1,
        title="原标题",
        brand_id=7,
        category_id=9,
        material="小牛皮",
        specification="25cm",
        defects=None,
        color=None,
        condition_grade="95新",
        attributes={},
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _listing(**overrides):
    base = dict(
        id=5,
        account_id=2,
        sku_id=11,
        external_listing_id="OWN-1",
        external_sku="SKU-1",
        remote_status="listed",
        desired_status="active",
        title="原标题",
        price=Decimal("1280.00"),
        payload={
            "externalId": "SKU-1",
            "title": "原标题",
            "price": 128000,
            "cover": "https://cdn.example.com/old-cover.jpg",
            "images": [
                {"src": "https://cdn.example.com/old-1.jpg", "tag": "appearance"},
                {"src": "https://cdn.example.com/old-2.jpg", "tag": "detail"},
            ],
            "sync_state": {"fields": ["title"], "marked_at": "2026-01-01T00:00:00"},
        },
        last_synced_at=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _fake_catalog_db():
    return SimpleNamespace(
        session=_FakeSession({7: SimpleNamespace(name="Chanel"), 9: SimpleNamespace(name="包袋")})
    )


def test_build_wechat_mp_payload_overrides_cover_and_images():
    product = _product()
    with patch("app.services.publishing.db", _fake_catalog_db()), patch(
        "app.services.publishing._wechat_mp_image_urls",
        return_value=["https://cdn.example.com/origin.jpg"],
    ):
        payload = build_wechat_mp_listing_payload(
            SimpleNamespace(sku_code="SKU-1"),
            product,
            price_cents=128000,
            stock=1,
            fields={
                "cover": "https://cdn.example.com/cover.jpg",
                "images": [
                    "https://cdn.example.com/2.jpg",
                    "http://insecure.example.com/x.jpg",
                    "https://cdn.example.com/cover.jpg",
                    "https://cdn.example.com/2.jpg",
                ],
            },
        )
    assert payload["cover"] == "https://cdn.example.com/cover.jpg"
    assert payload["images"] == [
        {"src": "https://cdn.example.com/cover.jpg", "tag": "appearance"},
        {"src": "https://cdn.example.com/2.jpg", "tag": "detail"},
    ]


def test_listing_fields_reads_legacy_payload_and_saved_snapshot():
    legacy = _wechat_mp_listing_fields(_listing())
    assert legacy == {
        "title": "原标题",
        "price": "1280.00",
        "cover": "https://cdn.example.com/old-cover.jpg",
        "images": [
            "https://cdn.example.com/old-cover.jpg",
            "https://cdn.example.com/old-1.jpg",
            "https://cdn.example.com/old-2.jpg",
        ],
        "brand_id": None,
        "brand_name": "",
        "category_id": "",
        "category_name": "",
        "series_id": "",
        "series_name": "",
        "condition": "",
        "specs": [],
        "accessories": "",
        "care_note": "",
        "defects": "",
        "material": "",
        "size": "",
        "authenticated": None,
    }
    saved = _wechat_mp_listing_fields(
        _listing(
            payload={
                "wechat_mp": {
                    "title": "新标题",
                    "price": "999.00",
                    "cover": "https://cdn.example.com/c.jpg",
                    "images": ["https://cdn.example.com/a.jpg"],
                }
            }
        )
    )
    assert saved["title"] == "新标题"
    assert saved["price"] == "999.00"
    assert saved["cover"] == "https://cdn.example.com/c.jpg"
    # 封面若不在图集中，回填时置于首位
    assert saved["images"] == ["https://cdn.example.com/c.jpg", "https://cdn.example.com/a.jpg"]


def test_listing_fields_reads_attributes_from_legacy_payload():
    product = _product(
        attributes={"accessories": "属性配件", "care_note": "属性保养", "wechat_mp_series_name": "Classic Flap 中号"}
    )
    fields = _wechat_mp_listing_fields(
        _listing(
            payload={
                "externalId": "SKU-1",
                "title": "原标题",
                "price": 128000,
                "cover": "https://cdn.example.com/old-cover.jpg",
                "images": [{"src": "https://cdn.example.com/old-1.jpg", "tag": "appearance"}],
                "brandName": "Chanel",
                "categoryLabel": "包袋",
                "categoryId": "cat-bags",
                "seriesId": "cf",
                "condition": 9.5,
                "material": "小牛皮",
                "size": "25cm",
                "defects": "轻微磨损",
                "accessories": "防尘袋",
                "careNote": "避免暴晒",
                "specs": [
                    {"label": "颜色", "value": "黑色"},
                    {"label": "颜色", "value": "重复丢弃"},
                ],
                "authenticated": True,
            }
        ),
        product,
    )
    assert fields["brand_id"] == 7
    assert fields["brand_name"] == "Chanel"
    assert fields["category_id"] == "cat-bags"
    assert fields["category_name"] == "包袋"
    assert fields["series_id"] == "cf"
    assert fields["series_name"] == "Classic Flap 中号"
    assert fields["condition"] == "9.5"
    assert fields["material"] == "小牛皮"
    assert fields["size"] == "25cm"
    assert fields["defects"] == "轻微磨损"
    assert fields["accessories"] == "防尘袋"
    assert fields["care_note"] == "避免暴晒"
    assert fields["specs"] == [{"label": "颜色", "value": "黑色"}]
    assert fields["authenticated"] is True


def test_listing_fields_saved_snapshot_overrides_legacy_and_product():
    product = _product()
    fields = _wechat_mp_listing_fields(
        _listing(
            payload={
                "seriesId": "old-series",
                "material": "旧材质",
                "wechat_mp": {
                    "title": "新标题",
                    "price": "999.00",
                    "cover": "https://cdn.example.com/c.jpg",
                    "images": ["https://cdn.example.com/a.jpg"],
                    "brand_id": 7,
                    "brand_name": "Chanel",
                    "category_id": "",
                    "category_name": "包袋",
                    "series_id": "",
                    "series_name": "",
                    "condition": "9.0",
                    "specs": [{"label": "颜色", "value": "黑色"}],
                    "accessories": "防尘袋",
                    "care_note": "避免暴晒",
                    "defects": "轻微磨损",
                    "material": "",
                    "size": "20cm",
                    "authenticated": False,
                },
            }
        ),
        product,
    )
    assert fields["brand_id"] == 7
    assert fields["brand_name"] == "Chanel"
    assert fields["category_id"] == ""
    assert fields["category_name"] == "包袋"
    # 快照中的空值表示用户主动清空，不再回退旧载荷 / 商品资料
    assert fields["series_id"] == ""
    assert fields["material"] == ""
    assert fields["condition"] == "9.0"
    assert fields["specs"] == [{"label": "颜色", "value": "黑色"}]
    assert fields["accessories"] == "防尘袋"
    assert fields["care_note"] == "避免暴晒"
    assert fields["defects"] == "轻微磨损"
    assert fields["size"] == "20cm"
    assert fields["authenticated"] is False


def test_build_wechat_mp_payload_overrides_attributes():
    product = _product(
        attributes={
            "accessories": "旧配件",
            "care_note": "旧保养",
            "authenticated": True,
            "wechat_mp_series_id": "old-series",
        }
    )
    with patch("app.services.publishing.db", _fake_catalog_db()), patch(
        "app.services.publishing._wechat_mp_image_urls",
        return_value=["https://cdn.example.com/origin.jpg"],
    ):
        payload = build_wechat_mp_listing_payload(
            SimpleNamespace(sku_code="SKU-1"),
            product,
            price_cents=128000,
            stock=1,
            fields={
                "material": "羊皮",
                "size": "20cm",
                "defects": "轻微划痕",
                "accessories": "防尘袋,肩带",
                "careNote": "避免暴晒",
                "specs": [
                    {"label": "颜色", "value": "黑色"},
                    {"label": "颜色", "value": "重复丢弃"},
                    {"label": "尺寸", "value": " "},
                ],
                "authenticated": False,
                "seriesId": " new-series ",
                "categoryId": "cat-1",
                "condition": "8.5",
            },
        )
    assert payload["material"] == "羊皮"
    assert payload["size"] == "20cm"
    assert payload["defects"] == "轻微划痕"
    assert payload["accessories"] == "防尘袋,肩带"
    assert payload["careNote"] == "避免暴晒"
    assert payload["specs"] == [{"label": "颜色", "value": "黑色"}]
    assert payload["authenticated"] is False
    assert payload["seriesId"] == "new-series"
    assert payload["categoryId"] == "cat-1"
    assert payload["condition"] == 8.5


def test_build_wechat_mp_payload_clears_attributes_when_explicitly_empty():
    product = _product(
        attributes={
            "accessories": "旧配件",
            "care_note": "旧保养",
            "authenticated": True,
            "wechat_mp_series_id": "old-series",
            "wechat_mp_specs": [{"label": "颜色", "value": "黑色"}],
        }
    )
    with patch("app.services.publishing.db", _fake_catalog_db()), patch(
        "app.services.publishing._wechat_mp_image_urls",
        return_value=["https://cdn.example.com/origin.jpg"],
    ):
        payload = build_wechat_mp_listing_payload(
            SimpleNamespace(sku_code="SKU-1"),
            product,
            price_cents=128000,
            stock=1,
            fields={
                "material": "",
                "size": "",
                "defects": "",
                "accessories": "",
                "careNote": "",
                "specs": [],
                "authenticated": None,
                "seriesId": "",
                "condition": "",
            },
        )
    for key in (
        "material",
        "size",
        "defects",
        "accessories",
        "careNote",
        "specs",
        "authenticated",
        "seriesId",
        "condition",
    ):
        assert key not in payload


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("active", (True, "在售")),
        ("listed", (True, "在售")),
        ("inactive", (True, "已下架")),
        ("delisted", (True, "已下架")),
        ("publishing", (False, "")),
        ("failed", (False, "")),
    ],
)
def test_wechat_mp_listing_editable(remote, expected):
    assert _wechat_mp_listing_editable(SimpleNamespace(remote_status=remote)) == expected


def test_wechat_update_payload_preserves_status_and_uses_listing_external_id():
    listing = _listing()
    sku = SimpleNamespace(id=11, sku_code="SKU-1")
    product = _product()
    with patch("app.services.publishing.db", _fake_catalog_db()), patch(
        "app.services.inventory.available_for_sku", return_value=1
    ):
        snapshot, payload, price = _wechat_mp_listing_update_payload(
            listing,
            sku,
            product,
            {
                "title": " 新标题 ",
                "price": "1888.567",
                "cover": "https://cdn.example.com/new-cover.jpg",
                "images": ["https://cdn.example.com/a.jpg"],
            },
        )
    assert snapshot == {
        "title": "新标题",
        "price": "1888.57",
        "cover": "https://cdn.example.com/new-cover.jpg",
        "images": ["https://cdn.example.com/new-cover.jpg", "https://cdn.example.com/a.jpg"],
        "brand_id": 7,
        "brand_name": "Chanel",
        "category_id": "",
        "category_name": "包袋",
        "series_id": "",
        "series_name": "",
        "condition": "9.5",
        "specs": [],
        "accessories": "",
        "care_note": "",
        "defects": "",
        "material": "小牛皮",
        "size": "25cm",
        "authenticated": None,
    }
    assert price == Decimal("1888.57")
    assert payload["externalId"] == "OWN-1"
    assert "status" not in payload
    assert payload["title"] == "新标题"
    assert payload["price"] == 188857
    assert payload["cover"] == "https://cdn.example.com/new-cover.jpg"
    assert payload["images"] == [
        {"src": "https://cdn.example.com/new-cover.jpg", "tag": "appearance"},
        {"src": "https://cdn.example.com/a.jpg", "tag": "detail"},
    ]


def test_wechat_update_payload_rejects_invalid_inputs():
    listing = _listing()
    sku = SimpleNamespace(id=11, sku_code="SKU-1")
    product = _product()
    with patch("app.services.publishing.db", _fake_catalog_db()), patch(
        "app.services.inventory.available_for_sku", return_value=1
    ):
        with pytest.raises(PublishingError, match="标题"):
            _wechat_mp_listing_update_payload(listing, sku, product, {"title": "   "})
        with pytest.raises(PublishingError, match="https"):
            _wechat_mp_listing_update_payload(listing, sku, product, {"cover": "http://x.jpg"})
        with pytest.raises(PublishingError, match="最多"):
            _wechat_mp_listing_update_payload(
                listing,
                sku,
                product,
                {"images": [f"https://cdn.example.com/{i}.jpg" for i in range(21)]},
            )


def test_wechat_update_payload_merges_attributes_and_validates_condition():
    listing = _listing(
        payload={
            "externalId": "SKU-1",
            "title": "原标题",
            "price": 128000,
            "cover": "https://cdn.example.com/old-cover.jpg",
            "images": [{"src": "https://cdn.example.com/old-1.jpg", "tag": "appearance"}],
            "brandName": "Chanel",
            "categoryLabel": "包袋",
            "categoryId": "cat-bags",
            "seriesId": "old-series",
            "condition": 9.5,
            "material": "小牛皮",
            "size": "25cm",
            "accessories": "旧配件",
            "careNote": "旧保养",
            "specs": [{"label": "颜色", "value": "黑色"}],
            "authenticated": True,
        }
    )
    sku = SimpleNamespace(id=11, sku_code="SKU-1")
    product = _product()
    with patch("app.services.publishing.db", _fake_catalog_db()), patch(
        "app.services.inventory.available_for_sku", return_value=1
    ):
        snapshot, payload, _price = _wechat_mp_listing_update_payload(
            listing,
            sku,
            product,
            {
                "condition": "8.5",
                "material": "羊皮",
                "size": "",
                "defects": "轻微划痕",
                "accessories": "防尘袋",
                "care_note": "避免暴晒",
                "specs": [
                    {"label": "尺寸", "value": "20cm"},
                    {"label": "尺寸", "value": "重复丢弃"},
                ],
                "series_id": "new-series",
                "series_name": "Classic Flap 中号",
            },
        )
        assert payload["condition"] == 8.5
        assert payload["material"] == "羊皮"
        assert "size" not in payload
        assert payload["defects"] == "轻微划痕"
        assert payload["accessories"] == "防尘袋"
        assert payload["careNote"] == "避免暴晒"
        assert payload["specs"] == [{"label": "尺寸", "value": "20cm"}]
        assert payload["seriesId"] == "new-series"
        # 未提交的属性沿用当前快照 / 挂售载荷
        assert payload["categoryId"] == "cat-bags"
        assert payload["categoryLabel"] == "包袋"
        assert payload["authenticated"] is True
        assert snapshot["condition"] == "8.5"
        assert snapshot["material"] == "羊皮"
        assert snapshot["size"] == ""
        assert snapshot["defects"] == "轻微划痕"
        assert snapshot["accessories"] == "防尘袋"
        assert snapshot["care_note"] == "避免暴晒"
        assert snapshot["specs"] == [{"label": "尺寸", "value": "20cm"}]
        assert snapshot["series_id"] == "new-series"
        assert snapshot["series_name"] == "Classic Flap 中号"
        assert snapshot["category_id"] == "cat-bags"
        assert snapshot["category_name"] == "包袋"
        assert snapshot["authenticated"] is True

        # 清空款式：不下发 seriesId，快照名称同步清空
        cleared_snapshot, cleared_payload, _ = _wechat_mp_listing_update_payload(
            _listing(payload={"wechat_mp": snapshot}), sku, product, {"series_id": "", "series_name": ""}
        )
        assert "seriesId" not in cleared_payload
        assert cleared_snapshot["series_id"] == ""
        assert cleared_snapshot["series_name"] == ""

        with pytest.raises(PublishingError, match="成色等级"):
            _wechat_mp_listing_update_payload(listing, sku, product, {"condition": "全新"})


def test_adapter_update_product_omits_status_and_maps_fields():
    client = _FakeClient(
        catalog={
            "brands": [{"id": "chanel", "name": "香奈儿", "nameEn": "Chanel"}],
            "categories": [{"id": "bags", "name": "包袋"}],
        }
    )
    adapter = MiniProgramAdapter(client=client)
    result = adapter.update_product(
        None,
        {
            "externalId": "SKU-1",
            "title": "新标题",
            "brandName": "Chanel",
            "categoryLabel": "包袋",
            "price": 128000,
            "stock": 1,
            "status": "listed",
        },
    )
    assert result["success"] is True
    assert result["remote_status"] == "listed"
    sent = client.sync_calls[0][0]
    assert "status" not in sent
    assert sent["brandId"] == "chanel"
    assert sent["categoryId"] == "bags"


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"status": "listed", "reviewStatus": "approved"}, "listed"),
        ({"status": "unlisted", "reviewStatus": "approved"}, "inactive"),
        ({"status": "unlisted", "reviewStatus": "pending"}, "publishing"),
        ({"status": "unlisted", "reviewStatus": "rejected"}, "failed"),
    ],
)
def test_adapter_update_product_maps_review_status(row, expected):
    client = _FakeClient(results=[{"externalId": "SKU-1", "ok": True, **row}])
    adapter = MiniProgramAdapter(client=client)
    result = adapter.update_product(None, {"externalId": "SKU-1", "title": "新标题"})
    assert result["success"] is True
    assert result["remote_status"] == expected


def test_adapter_update_product_requires_external_id_and_reports_failure():
    adapter = MiniProgramAdapter(client=_FakeClient())
    missing = adapter.update_product(None, {"title": "新标题"})
    assert missing["success"] is False
    assert "externalId" in missing["message"]

    failing_client = _FakeClient(results=[{"externalId": "SKU-1", "ok": False, "message": "品牌不存在"}])
    failing = MiniProgramAdapter(client=failing_client).update_product(
        None, {"externalId": "SKU-1", "title": "新标题"}
    )
    assert failing["success"] is False
    assert "品牌不存在" in failing["message"]


def _update_service_subjects(remote_status="listed"):
    listing = _listing(remote_status=remote_status)
    account = SimpleNamespace(id=2, platform_id=3, status="enabled")
    platform = SimpleNamespace(code="wechat_mp")
    sku = SimpleNamespace(id=11, sku_code="SKU-1", product_id=1)
    product = _product()
    brand = SimpleNamespace(name="Chanel")
    category = SimpleNamespace(name="包袋")
    return listing, account, platform, sku, product, brand, category


def test_update_platform_product_info_wechat_mp_syncs_snapshot():
    listing, account, platform, sku, product, brand, category = _update_service_subjects()
    adapter = MagicMock()
    adapter.update_product.return_value = {"success": True, "remote_status": "listed", "message": "ok"}
    with patch("app.services.publishing.db") as mock_db, patch(
        "app.services.publishing.get_adapter", return_value=adapter
    ), patch("app.services.inventory.available_for_sku", return_value=1):
        mock_db.session.get.side_effect = [listing, account, platform, sku, product, brand, category]
        result = update_platform_product_info(
            5,
            {
                "title": "新标题",
                "price": 1888.5,
                "cover": "https://cdn.example.com/new.jpg",
                "images": ["https://cdn.example.com/a.jpg"],
            },
            actor_id=1,
        )
    update_payload = adapter.update_product.call_args.args[1]
    assert update_payload["externalId"] == "OWN-1"
    assert "status" not in update_payload
    assert result.remote_status == "active"
    assert result.title == "新标题"
    assert result.price == Decimal("1888.50")
    assert result.payload["wechat_mp"] == {
        "title": "新标题",
        "price": "1888.50",
        "cover": "https://cdn.example.com/new.jpg",
        "images": ["https://cdn.example.com/new.jpg", "https://cdn.example.com/a.jpg"],
        "brand_id": 7,
        "brand_name": "Chanel",
        "category_id": "",
        "category_name": "包袋",
        "series_id": "",
        "series_name": "",
        "condition": "9.5",
        "specs": [],
        "accessories": "",
        "care_note": "",
        "defects": "",
        "material": "小牛皮",
        "size": "25cm",
        "authenticated": None,
    }
    assert result.payload["title"] == "新标题"
    assert result.payload["price"] == 188850
    assert result.payload["cover"] == "https://cdn.example.com/new.jpg"
    assert result.payload["images"] == [
        {"src": "https://cdn.example.com/new.jpg", "tag": "appearance"},
        {"src": "https://cdn.example.com/a.jpg", "tag": "detail"},
    ]
    assert "sync_state" not in result.payload
    log = mock_db.session.add.call_args.args[0]
    assert log.action == "update_product"
    assert log.result == "succeeded"
    assert mock_db.session.commit.called


def test_update_platform_product_info_wechat_mp_failure_logs_and_raises():
    listing, account, platform, sku, product, brand, category = _update_service_subjects()
    adapter = MagicMock()
    adapter.update_product.return_value = {
        "success": False,
        "remote_status": "unknown",
        "message": "小程序品牌不存在",
    }
    with patch("app.services.publishing.db") as mock_db, patch(
        "app.services.publishing.get_adapter", return_value=adapter
    ), patch("app.services.inventory.available_for_sku", return_value=1):
        mock_db.session.get.side_effect = [listing, account, platform, sku, product, brand, category]
        with pytest.raises(PublishingError, match="小程序品牌不存在"):
            update_platform_product_info(
                5,
                {"title": "新标题", "price": 1888, "cover": "https://cdn.example.com/new.jpg"},
                actor_id=1,
            )
    assert listing.title == "原标题"
    assert listing.payload["cover"] == "https://cdn.example.com/old-cover.jpg"
    log = mock_db.session.add.call_args.args[0]
    assert log.result == "failed"
    assert "小程序品牌不存在" in (log.error or "")
    assert mock_db.session.commit.called


def test_update_platform_product_info_wechat_mp_rejects_non_editable():
    listing, account, platform, *_rest = _update_service_subjects(remote_status="publishing")
    with patch("app.services.publishing.db") as mock_db, patch("app.services.publishing.get_adapter"):
        mock_db.session.get.side_effect = [listing, account, platform]
        with pytest.raises(PublishingError, match="仅「在售」或「已下架」"):
            update_platform_product_info(5, {"title": "新标题"})
