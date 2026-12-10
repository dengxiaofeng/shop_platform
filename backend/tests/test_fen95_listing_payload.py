import pytest

from app.services.fen95_base_data import match_quality_from_condition
from app.services.publishing import (
    PublishingError,
    _fen95_price_ending_nine,
    _fen95_property_list,
    build_fen95_listing_payload,
)


class _Sku:
    id = 1
    sku_code = "SKU00001"
    attributes = {}


class _Product:
    id = 1
    title = "Ophidia系列GG小号托特包 老花"
    category_id = None
    brand_id = None
    attributes = {}


def _base_images():
    return ["https://cdn.example.com/1.jpg", "https://cdn.example.com/2.jpg"]


def test_price_ending_nine_adjustment():
    assert _fen95_price_ending_nine(2999) == 2999
    assert _fen95_price_ending_nine(3000) == 2999
    assert _fen95_price_ending_nine(2995) == 2989
    assert _fen95_price_ending_nine(9) == 9
    with pytest.raises(PublishingError):
        _fen95_price_ending_nine(0)


def test_property_list_cleaning():
    cleaned = _fen95_property_list(
        [
            {"id": 776, "name": "尺码", "property_type": 0, "value": "M,L,XL"},
            {"id": "884", "name": "颜色", "value": "黑色,白色"},
            {"id": "bad", "name": "x", "value": "y"},
            {"id": 1, "name": "", "value": "z"},
            "invalid",
        ]
    )
    assert cleaned == [
        {"id": 776, "name": "尺码", "property_type": 0, "value": "M,L,XL"},
        {"id": 884, "name": "颜色", "property_type": 0, "value": "黑色,白色"},
    ]


def test_condition_quality_mapping():
    assert match_quality_from_condition("bags_watches", "9.9新") == 20
    assert match_quality_from_condition("bags_watches", "9.5新") == 50
    assert match_quality_from_condition("bags_watches", "8.5新") == 60
    assert match_quality_from_condition("bags_watches", "B") == 50
    assert match_quality_from_condition("shoes_apparel", "S") == 20
    assert match_quality_from_condition("shoes_apparel", "A") == 80
    assert match_quality_from_condition("3c", "95新") == 40
    assert match_quality_from_condition("3c", "7成新") == 100
    assert match_quality_from_condition("", "全新") is None
    assert match_quality_from_condition("bags_watches", None) is None


def test_build_fen95_payload_full_fields():
    payload = build_fen95_listing_payload(
        _Sku(),
        _Product(),
        price_yuan=3000,
        fen95_fields={
            "brand_id": 1,
            "l1_category_id": 25,
            "l2_category_id": 27,
            "general_imgs": _base_images(),
            "quality": 20,
            "size": "M",
            "parts": "防尘袋、保卡",
            "code": "A123",
            "remark": "专柜购入",
            "support_bargain": 0,
            "fit_id": 9,
            "flaw_imgs": ["https://cdn.example.com/f1.jpg"],
            "property_list": [{"id": 776, "name": "尺码", "property_type": 0, "value": "M,L,XL"}],
        },
    )
    assert payload["goods_sn"] == "SKU00001"
    assert payload["brand_id"] == 1
    assert payload["l1_category_id"] == 25
    assert payload["l2_category_id"] == 27
    assert payload["quality"] == 20
    assert payload["price"] == 2999
    assert payload["support_bargain"] == 0
    assert payload["fit_id"] == 9
    assert payload["size"] == "M"
    assert payload["parts"] == "防尘袋、保卡"
    assert payload["flaw_imgs"] == ["https://cdn.example.com/f1.jpg"]
    assert payload["property_list"] == [{"id": 776, "name": "尺码", "property_type": 0, "value": "M,L,XL"}]
    assert payload["general_imgs"] == _base_images()


def test_build_fen95_payload_derives_quality_from_grade():
    class _SkuWithGrade:
        id = 2
        sku_code = "SKU00002"
        attributes = {"condition_grade": "B"}

    payload = build_fen95_listing_payload(
        _SkuWithGrade(),
        _Product(),
        price_yuan=1999,
        fen95_fields={"brand_id": 5, "l1_category_id": 25, "general_imgs": _base_images()},
    )
    assert payload["quality"] == 50  # 包表配 B 级 → 偶尔使用(50)
    assert payload["support_bargain"] == 1


def test_build_fen95_payload_derives_quality_from_product_condition_grade():
    class _ProductWithGrade(_Product):
        condition_grade = "S"  # 采购建档成色存产品列

    payload = build_fen95_listing_payload(
        _Sku(),
        _ProductWithGrade(),
        price_yuan=1999,
        fen95_fields={"brand_id": 5, "l1_category_id": 25, "general_imgs": _base_images()},
    )
    assert payload["quality"] == 20  # 包表配 S 级 → 基本未使用(20)


def test_build_fen95_payload_requires_quality_and_categories():
    with pytest.raises(PublishingError, match="成色"):
        build_fen95_listing_payload(
            _Sku(),
            _Product(),
            price_yuan=1999,
            fen95_fields={"brand_id": 5, "l1_category_id": 25, "general_imgs": _base_images()},
        )
    with pytest.raises(PublishingError, match="l1_category_id"):
        build_fen95_listing_payload(
            _Sku(),
            _Product(),
            price_yuan=1999,
            fen95_fields={"brand_id": 5, "quality": 20, "general_imgs": _base_images()},
        )
    with pytest.raises(PublishingError, match="https"):
        build_fen95_listing_payload(
            _Sku(),
            _Product(),
            price_yuan=1999,
            fen95_fields={"brand_id": 5, "l1_category_id": 25, "quality": 20, "general_imgs": ["http://a.jpg"]},
        )
