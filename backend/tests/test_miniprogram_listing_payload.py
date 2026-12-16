"""小程序挂售载荷：价格单位、品牌 / 类目映射与状态核对单元测试。"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.adapters.miniprogram import MiniProgramAdapter
from app.adapters.miniprogram import adapter as adapter_module
from app.services.publishing import (
    PublishingError,
    _wechat_mp_condition,
    _yuan_to_cents,
    build_wechat_mp_listing_payload,
)


class _FakeSession:
    def __init__(self, rows):
        self._rows = rows

    def get(self, _model, key):
        return self._rows.get(key)


class _FakeClient:
    """替身小程序开放接口客户端：记录推送的商品载荷。"""

    def __init__(self, *, products=None, catalog=None):
        self.base_url = "http://mp.test/api/v1"
        self.token = "pat_test"
        self.products = products or []
        self.catalog = catalog or {"brands": [], "categories": []}
        self.sync_calls = []

    def catalog_meta(self):
        return self.catalog

    def list_products(self, **params):
        external = str(params.get("externalId") or "")
        rows = [row for row in self.products if str(row.get("externalId") or "") == external]
        return {"list": rows, "total": len(rows)}

    def sync_products(self, products):
        self.sync_calls.append(products)
        return {
            "created": 0,
            "updated": len(products),
            "unchanged": 0,
            "failed": 0,
            "results": [
                {"externalId": item.get("externalId"), "ok": True, "status": "listed"} for item in products
            ],
        }


@pytest.fixture(autouse=True)
def _clear_catalog_cache():
    adapter_module._CATALOG_CACHE.clear()
    yield
    adapter_module._CATALOG_CACHE.clear()


def _product(**overrides):
    base = dict(
        id=1,
        title="Chanel Classic Flap 中号",
        brand_id=7,
        category_id=9,
        material="小牛皮",
        specification="25cm",
        defects=None,
        color=None,
        condition_grade="95新",
        attributes={"accessories": "防尘袋"},
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _build_payload(product, *, price_cents=1280000, stock=1, fields=None):
    fake_db = SimpleNamespace(
        session=_FakeSession(
            {7: SimpleNamespace(name="Chanel"), 9: SimpleNamespace(name="包袋")}
        )
    )
    with patch("app.services.publishing.db", fake_db), patch(
        "app.services.publishing._wechat_mp_image_urls",
        return_value=["https://cdn.example.com/1.jpg", "https://cdn.example.com/2.jpg"],
    ):
        return build_wechat_mp_listing_payload(
            SimpleNamespace(sku_code="SKU-1"),
            product,
            price_cents=price_cents,
            stock=stock,
            fields=fields,
        )


def test_build_wechat_mp_payload_maps_listing_fields():
    payload = _build_payload(_product())
    assert payload["externalId"] == "SKU-1"
    assert payload["title"] == "Chanel Classic Flap 中号"
    assert payload["brandName"] == "Chanel"
    assert payload["price"] == 1280000
    assert payload["stock"] == 1
    assert payload["status"] == "listed"
    assert payload["categoryLabel"] == "包袋"
    assert payload["condition"] == 9.5
    assert payload["cover"] == "https://cdn.example.com/1.jpg"
    assert payload["images"] == [
        {"src": "https://cdn.example.com/1.jpg", "tag": "appearance"},
        {"src": "https://cdn.example.com/2.jpg", "tag": "detail"},
    ]
    assert payload["accessories"] == "防尘袋"


def test_build_wechat_mp_payload_maps_extra_attributes():
    product = _product(
        attributes={"accessories": "防尘袋", "care_note": "避免暴晒", "authenticated": True}
    )
    payload = _build_payload(product)
    assert payload["accessories"] == "防尘袋"
    assert payload["careNote"] == "避免暴晒"
    assert payload["authenticated"] is True


def test_build_wechat_mp_payload_maps_specs():
    product = _product(
        attributes={
            "wechat_mp_specs": [
                {"label": "颜色", "value": "黑色"},
                {"label": "尺寸", "value": "25cm"},
                {"label": "颜色", "value": "重复丢弃"},
                {"label": "材质", "value": " "},
            ]
        }
    )
    payload = _build_payload(product)
    assert payload["specs"] == [
        {"label": "颜色", "value": "黑色"},
        {"label": "尺寸", "value": "25cm"},
    ]


def test_build_wechat_mp_payload_prefers_specs_material_and_size():
    # AI 识别建档的商品资料可能是英文（Leather / Medium），小程序材质 / 尺寸默认取规格参数里的中文值
    product = _product(
        material="Leather",
        specification="Medium",
        attributes={
            "wechat_mp_specs": [
                {"label": "颜色", "value": "黑色"},
                {"label": "材质", "value": "皮革"},
                {"label": "尺寸", "value": "中号"},
            ]
        },
    )
    payload = _build_payload(product)
    assert payload["material"] == "皮革"
    assert payload["size"] == "中号"


def test_build_wechat_mp_payload_explicit_fields_override_specs():
    product = _product(
        material="Leather",
        specification="Medium",
        attributes={
            "wechat_mp_specs": [{"label": "材质", "value": "皮革"}, {"label": "尺寸", "value": "中号"}]
        },
    )
    payload = _build_payload(product, fields={"material": "小羊皮", "size": "小号"})
    assert payload["material"] == "小羊皮"
    assert payload["size"] == "小号"


def test_wechat_mp_listing_fields_falls_back_to_specs_material_and_size():
    from app.services.publishing import _wechat_mp_listing_fields

    listing = SimpleNamespace(payload={"title": "Chanel 口盖包", "price": 12800}, price=12800, title="Chanel 口盖包")
    product = _product(
        material="Leather",
        specification="Medium",
        attributes={
            "wechat_mp_specs": [{"label": "材质", "value": "皮革"}, {"label": "尺寸", "value": "中号"}]
        },
    )
    fields = _wechat_mp_listing_fields(listing, product)
    assert fields["material"] == "皮革"
    assert fields["size"] == "中号"


def test_build_wechat_mp_payload_maps_series_id():
    product = _product(
        attributes={"wechat_mp_series_id": " cf-medium ", "wechat_mp_series_name": "Classic Flap 中号"}
    )
    payload = _build_payload(product)
    assert payload["seriesId"] == "cf-medium"
    # 未选择款式时不下发 seriesId，避免远端清空已有款式
    assert "seriesId" not in _build_payload(_product(attributes={}))


def test_build_wechat_mp_payload_maps_category_id():
    product = _product(
        attributes={"wechat_mp_category_id": " cat-bags ", "wechat_mp_category_name": "包袋"}
    )
    payload = _build_payload(product)
    assert payload["categoryId"] == "cat-bags"
    # 未手动关联小程序类目时不下发 categoryId，由适配器按类目名自动匹配
    assert "categoryId" not in _build_payload(_product(attributes={}))


def test_get_brand_requests_encoded_brand_detail():
    client = adapter_module.MiniProgramOpenClient("http://mp.test/api/v1", "pat_test")
    with patch.object(
        adapter_module.MiniProgramOpenClient,
        "_request",
        return_value={"id": "chanel", "name": "香奈儿", "series": [{"id": "cf", "name": "Classic Flap"}]},
    ) as request:
        detail = client.get_brand("a b/c")
    request.assert_called_once_with("GET", "/open/brands/a%20b%2Fc")
    assert detail["series"][0]["id"] == "cf"


def test_build_wechat_mp_payload_requires_brand():
    with pytest.raises(PublishingError):
        _build_payload(_product(brand_id=None))


def test_build_wechat_mp_payload_rejects_zero_price():
    with pytest.raises(PublishingError):
        _build_payload(_product(), price_cents=0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("95新", 9.5),
        ("9.5成新", 9.5),
        ("99成新", 9.9),
        ("9", 9.0),
        ("USED_EXCELLENT", 9.5),
        ("USED_GOOD", 8.5),
        ("NEW", 10.0),
        ("B", 8.5),
        ("A级", None),
        ("", None),
    ],
)
def test_wechat_mp_condition_parsing(text, expected):
    product = SimpleNamespace(condition_grade=text, attributes={})
    assert _wechat_mp_condition(product) == expected


def test_wechat_mp_condition_prefers_saved_rank():
    # 小程序页签保存的成色等级（9.8/9.5/9.0/8.5）优先于商品 eBay 成色换算
    product = _product(condition_grade="USED_EXCELLENT", attributes={"wechat_mp_condition": "9.8"})
    assert _wechat_mp_condition(product) == 9.8
    payload = _build_payload(product)
    assert payload["condition"] == 9.8


def test_yuan_to_cents_rounds_half_up():
    assert _yuan_to_cents("128.00") == 12800
    assert _yuan_to_cents(128.567) == 12857
    with pytest.raises(PublishingError):
        _yuan_to_cents("abc")


def test_update_price_sends_cents_to_open_api():
    client = _FakeClient()
    adapter = MiniProgramAdapter(client=client)
    result = adapter.update_price(None, {"externalId": "SKU-1", "price": "128.00"})
    assert result["success"] is True
    assert client.sync_calls[0][0]["price"] == 12800


def test_publish_maps_brand_and_category_by_name():
    client = _FakeClient(
        catalog={
            "brands": [{"id": "chanel", "name": "香奈儿", "nameEn": "Chanel"}],
            "categories": [{"id": "bags", "name": "包袋"}],
        }
    )
    adapter = MiniProgramAdapter(client=client)
    result = adapter.publish_product(
        None,
        {
            "externalId": "SKU-1",
            "title": "Chanel 口盖包",
            "brandName": "Chanel",
            "categoryLabel": "包袋",
            "price": 100,
            "stock": 1,
            "status": "listed",
        },
    )
    assert result["success"] is True
    sent = client.sync_calls[0][0]
    assert sent["brandId"] == "chanel"
    assert sent["categoryId"] == "bags"


def test_publish_prefers_explicit_category_id():
    """采购单手动关联的小程序类目（显式 categoryId）优先，不被类目名匹配覆盖。"""
    client = _FakeClient(
        catalog={
            "brands": [{"id": "chanel", "name": "香奈儿", "nameEn": "Chanel"}],
            "categories": [{"id": "bags", "name": "包袋"}],
        }
    )
    adapter = MiniProgramAdapter(client=client)
    result = adapter.publish_product(
        None,
        {
            "externalId": "SKU-1",
            "title": "Chanel 口盖包",
            "brandName": "Chanel",
            "categoryLabel": "包袋",
            "categoryId": "cat-4335",
            "price": 100,
            "stock": 1,
            "status": "listed",
        },
    )
    assert result["success"] is True
    sent = client.sync_calls[0][0]
    assert sent["categoryId"] == "cat-4335"
    assert sent["categoryLabel"] == "包袋"


def test_publish_maps_brand_in_english_pipe_chinese_form():
    """ERP 品牌名「CHANEL|香奈儿」需拆段匹配小程序的 brandId。"""
    client = _FakeClient(
        catalog={
            "brands": [{"id": "chanel", "name": "香奈儿", "nameEn": "Chanel"}],
            "categories": [],
        }
    )
    adapter = MiniProgramAdapter(client=client)
    result = adapter.publish_product(
        None, {"externalId": "SKU-1", "title": "x", "brandName": "CHANEL|香奈儿", "price": 100, "stock": 1}
    )
    assert result["success"] is True
    assert client.sync_calls[0][0]["brandId"] == "chanel"


def test_publish_keeps_brand_name_when_catalog_unavailable():
    client = _FakeClient()
    adapter = MiniProgramAdapter(client=client)
    result = adapter.publish_product(
        None, {"externalId": "SKU-1", "title": "x", "brandName": "Chanel", "price": 100, "stock": 1}
    )
    assert result["success"] is True
    sent = client.sync_calls[0][0]
    assert "brandId" not in sent
    assert sent["brandName"] == "Chanel"


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"status": "listed", "reviewStatus": ""}, "active"),
        ({"status": "delisted", "reviewStatus": ""}, "inactive"),
        ({"status": "unlisted", "reviewStatus": "approved"}, "inactive"),
        ({"status": "unlisted", "reviewStatus": "pending"}, "publishing"),
        ({"status": "unlisted", "reviewStatus": "rejected"}, "failed"),
    ],
)
def test_get_product_status_maps_remote_state(row, expected):
    client = _FakeClient(products=[{"externalId": "SKU-1", **row}])
    adapter = MiniProgramAdapter(client=client)
    result = adapter.get_product_status(None, "SKU-1")
    assert result["success"] is True
    assert result["remote_status"] == expected


def test_get_product_status_reports_missing_product():
    adapter = MiniProgramAdapter(client=_FakeClient())
    result = adapter.get_product_status(None, "SKU-404")
    assert result["success"] is False
    assert "未找到商品" in result["message"]


@pytest.mark.parametrize("urls", [[], ["https://cdn.example.com/cover.jpg"]])
def test_single_cover_is_also_in_product_gallery(urls):
    fake_db = SimpleNamespace(session=_FakeSession({7: SimpleNamespace(name="Chanel")}))
    with patch("app.services.publishing.db", fake_db), patch(
        "app.services.publishing._wechat_mp_image_urls", return_value=urls,
    ):
        payload = build_wechat_mp_listing_payload(
            SimpleNamespace(sku_code="SKU-1"), _product(category_id=None), price_cents=100, stock=1,
        )
    if urls:
        assert payload["cover"] == urls[0]
        assert payload["images"] == [{"src": urls[0], "tag": "appearance"}]
    else:
        assert "images" not in payload
        assert "cover" not in payload
