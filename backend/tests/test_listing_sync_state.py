from types import SimpleNamespace

from app.services.publishing import (
    listing_sync_fields,
    product_sync_changes,
    product_sync_snapshot,
    sync_state_from_payload,
)


def test_listing_sync_fields_filters_by_platform():
    changed = ["title", "sale_price", "images", "description", "cost_price"]
    assert listing_sync_fields("wechat_mp", changed) == ["sale_price", "title"]
    assert listing_sync_fields("fen95", changed) == ["sale_price", "title"]
    assert listing_sync_fields("ebay", changed) == ["description", "images", "sale_price", "title"]
    # 未知平台使用默认集合，不会把图片/描述当作必同步字段
    assert listing_sync_fields("unknown", changed) == ["sale_price", "title"]


def test_sync_state_from_payload_reads_pending_marker():
    assert sync_state_from_payload(None) is None
    assert sync_state_from_payload({}) is None
    assert sync_state_from_payload({"sync_state": {"pending": False}}) is None
    state = sync_state_from_payload(
        {"sync_state": {"pending": True, "fields": ["title", " "], "marked_at": "2026-12-13T00:00:00"}}
    )
    assert state == {"pending": True, "fields": ["title"], "marked_at": "2026-12-13T00:00:00"}


def test_product_sync_snapshot_and_changes_detect_real_edits():
    product = SimpleNamespace(
        id=1,
        title="手提包",
        brand_id=2,
        category_id=3,
        condition_grade="95新",
        material="牛皮",
        specification="中号",
        defects=None,
        description="描述",
        attributes={"ebay_publish": {"aspects": {"Brand": ["Gucci"]}}},
    )
    sku = SimpleNamespace(sale_price="1200.00")
    before = product_sync_snapshot(product, sku)

    # 只改内部字段（如成本价）不应产生任何待同步字段
    assert product_sync_changes(before, product_sync_snapshot(product, sku)) == []

    product.material = "羊皮"
    sku.sale_price = "1500.00"
    after = product_sync_snapshot(product, sku)
    assert product_sync_changes(before, after) == ["material", "sale_price"]

    # 图片变更由调用方通过 extra 传入
    assert product_sync_changes(before, after, extra={"images"}) == ["images", "material", "sale_price"]


def test_product_sync_snapshot_tracks_ebay_aspects():
    product = SimpleNamespace(
        id=1,
        title="包",
        brand_id=None,
        category_id=None,
        condition_grade=None,
        material=None,
        specification=None,
        defects=None,
        description=None,
        attributes={"ebay_publish": {"aspects": {"Brand": ["Prada"]}}},
    )
    sku = SimpleNamespace(sale_price="100.00")
    before = product_sync_snapshot(product, sku)
    product.attributes = {"ebay_publish": {"aspects": {"Brand": ["Prada"], "Style": ["Tote"]}}}
    assert product_sync_changes(before, product_sync_snapshot(product, sku)) == ["ebay_aspects"]


def test_product_sync_snapshot_tracks_wechat_mp_attributes():
    product = SimpleNamespace(
        id=1,
        title="包",
        brand_id=None,
        category_id=None,
        condition_grade=None,
        material=None,
        specification=None,
        defects=None,
        description=None,
        attributes={"accessories": "防尘袋"},
    )
    sku = SimpleNamespace(sale_price="100.00")
    before = product_sync_snapshot(product, sku)
    assert listing_sync_fields("wechat_mp", ["wechat_mp_attributes", "title"]) == ["title", "wechat_mp_attributes"]
    product.attributes = {"accessories": "防尘袋", "care_note": "避免暴晒", "authenticated": True}
    assert product_sync_changes(before, product_sync_snapshot(product, sku)) == ["wechat_mp_attributes"]
    # 商品款式变更同样计入小程序属性同步变化
    before_series = product_sync_snapshot(product, sku)
    product.attributes = {
        **product.attributes,
        "wechat_mp_series_id": "cf-medium",
        "wechat_mp_series_name": "Classic Flap 中号",
    }
    assert product_sync_changes(before_series, product_sync_snapshot(product, sku)) == ["wechat_mp_attributes"]
    # 小程序类目变更同样计入小程序属性同步变化
    before_category = product_sync_snapshot(product, sku)
    product.attributes = {
        **product.attributes,
        "wechat_mp_category_id": "cat-bags",
        "wechat_mp_category_name": "包袋",
    }
    assert product_sync_changes(before_category, product_sync_snapshot(product, sku)) == ["wechat_mp_attributes"]
    # 小程序成色等级变更同样计入小程序属性同步变化
    before_condition = product_sync_snapshot(product, sku)
    product.attributes = {**product.attributes, "wechat_mp_condition": "9.8"}
    assert product_sync_changes(before_condition, product_sync_snapshot(product, sku)) == ["wechat_mp_attributes"]
    # 小程序规格参数变更同样计入小程序属性同步变化
    before_specs = product_sync_snapshot(product, sku)
    product.attributes = {**product.attributes, "wechat_mp_specs": [{"label": "颜色", "value": "黑色"}]}
    assert product_sync_changes(before_specs, product_sync_snapshot(product, sku)) == ["wechat_mp_attributes"]


def test_listing_offline_detects_unpublished_listings():
    from app.services.publishing import listing_offline

    assert listing_offline("inactive", "inactive")
    assert listing_offline("delisted", "active")
    assert listing_offline("active", "inactive")
    assert not listing_offline("active", "active")
    assert not listing_offline(None, "publishing")
    assert not listing_offline("failed", "failed")
