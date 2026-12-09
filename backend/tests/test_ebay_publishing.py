import pytest

from app.adapters.ebay import EbayAdapter, contains_cjk
from app.services.publishing import PublishingError, build_ebay_listing_payload


def test_contains_cjk():
    assert contains_cjk("Chanel 手提包")
    assert not contains_cjk("Chanel Classic Flap")


def test_build_ebay_listing_payload_rejects_chinese():
    class _Sku:
        sku_code = "SKU001"

    class _Product:
        title = "测试包"

    with pytest.raises(PublishingError):
        build_ebay_listing_payload(_Sku(), _Product(), price="100", fields={"title_en": "手提包", "description_en": "A" * 20})

    payload = build_ebay_listing_payload(
        _Sku(),
        _Product(),
        price="199.99",
        fields={
            "title_en": "Chanel Classic Flap Medium",
            "description_en": "Authentic pre-owned bag in excellent condition with dust bag.",
        },
    )
    assert payload["title_en"].startswith("Chanel")
    assert payload["currency"] == "USD"


def test_ebay_adapter_publish_success():
    adapter = EbayAdapter()
    result = adapter.publish_product(
        None,
        {
            "title_en": "Louis Vuitton Speedy 30",
            "description_en": "Gently used handbag with minor corner wear, includes receipt copy.",
            "sku": "LV001",
        },
    )
    assert result["success"] is True
    assert result["remote_status"] == "pending"