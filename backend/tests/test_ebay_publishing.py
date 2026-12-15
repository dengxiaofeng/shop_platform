from unittest.mock import MagicMock, patch

import pytest

from app.adapters.ebay import EbayAdapter, contains_cjk
from app.services.publishing import PublishingError, build_ebay_listing_payload


def test_contains_cjk():
    assert contains_cjk("Chanel 手提包")
    assert not contains_cjk("Chanel Classic Flap")


def test_build_ebay_listing_payload_rejects_chinese():
    class _Sku:
        id = 1
        sku_code = "SKU001"

    class _Product:
        title = "测试包"
        attributes = {}

    with pytest.raises(PublishingError):
        build_ebay_listing_payload(_Sku(), _Product(), price="100", fields={"title_en": "手提包", "description_en": "A" * 20})

    with pytest.raises(PublishingError):
        build_ebay_listing_payload(
            _Sku(),
            _Product(),
            price="100",
            fields={
                "title_en": "Chanel Classic Flap Medium",
                "description_en": "Authentic pre-owned bag in excellent condition with dust bag.",
            },
            account_config={"category_id": "169291", "fulfillment_policy_id": "f", "payment_policy_id": "p", "return_policy_id": "r"},
        )

    payload = build_ebay_listing_payload(
        _Sku(),
        _Product(),
        price="199.99",
        fields={
            "title_en": "Chanel Classic Flap Medium",
            "description_en": "Authentic pre-owned bag in excellent condition with dust bag.",
            "image_urls": ["https://cdn.example.com/a.jpg"],
            "brand": "Chanel",
        },
        account_config={
            "category_id": "169291",
            "fulfillment_policy_id": "6110000000",
            "payment_policy_id": "6110000001",
            "return_policy_id": "6110000002",
        },
    )
    assert payload["title_en"].startswith("Chanel")
    assert payload["currency"] == "USD"
    assert payload["image_urls"][0].startswith("https://")
    assert payload["aspects"]["Brand"] == ["Chanel"]


def test_build_ebay_listing_payload_condition_and_description():
    class _Sku:
        id = 1
        sku_code = "SKU001"

    class _Product:
        title = "测试包"
        attributes = {}
        condition_grade = "USED_GOOD"
        defects = "Minor corner wear on bottom edge."

    base_fields = {
        "title_en": "Chanel Classic Flap Medium",
        "description_en": "Authentic pre-owned bag in excellent condition with dust bag.",
        "image_urls": ["https://cdn.example.com/a.jpg"],
        "brand": "Chanel",
    }
    account_config = {
        "category_id": "169291",
        "fulfillment_policy_id": "6110000000",
        "payment_policy_id": "6110000001",
        "return_policy_id": "6110000002",
        "condition": "USED_EXCELLENT",
    }

    payload = build_ebay_listing_payload(
        _Sku(), _Product(), price="199.99", fields=base_fields, account_config=account_config
    )
    # 商品成色优先于店铺默认 condition，瑕疵说明映射为 condition_description
    assert payload["condition"] == "USED_GOOD"
    assert payload["condition_description"] == "Minor corner wear on bottom edge."

    # 显式传入的 condition 优先于商品成色，且支持旧本地成色代号
    override = build_ebay_listing_payload(
        _Sku(),
        _Product(),
        price="199.99",
        fields={**base_fields, "condition": "USED_ACCEPTABLE"},
        account_config=account_config,
    )
    assert override["condition"] == "USED_ACCEPTABLE"

    _Product.condition_grade = "N"
    legacy = build_ebay_listing_payload(
        _Sku(), _Product(), price="199.99", fields=base_fields, account_config=account_config
    )
    assert legacy["condition"] == "NEW"
    # 全新成色不支持 Condition Description
    assert legacy["condition_description"] is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("used_good", "USED_GOOD"),
        ("USED_EXCELLENT", "USED_EXCELLENT"),
        ("N", "NEW"),
        ("NS", "LIKE_NEW"),
        ("AB", "USED_GOOD"),
        ("C", "USED_ACCEPTABLE"),
        ("", None),
        ("UNKNOWN", None),
    ],
)
def test_resolve_ebay_condition(raw, expected):
    from app.services.publishing import resolve_ebay_condition

    assert resolve_ebay_condition(raw) == expected


def test_ebay_condition_description_skips_chinese_when_translation_unavailable():
    from unittest.mock import patch

    class _Sku:
        id = 1
        sku_code = "SKU001"

    class _Product:
        title = "测试包"
        attributes = {}
        condition_grade = "USED_GOOD"
        defects = "内袋边缘轻微磨损"

    fields = {
        "title_en": "Chanel Classic Flap Medium",
        "description_en": "Authentic pre-owned bag in excellent condition with dust bag.",
        "image_urls": ["https://cdn.example.com/a.jpg"],
        "brand": "Chanel",
    }
    account_config = {
        "category_id": "169291",
        "fulfillment_policy_id": "6110000000",
        "payment_policy_id": "6110000001",
        "return_policy_id": "6110000002",
    }
    with patch("app.services.listing_translation.translate_texts", side_effect=ValueError("AI 模型未启用")):
        payload = build_ebay_listing_payload(
            _Sku(), _Product(), price="199.99", fields=fields, account_config=account_config
        )
    assert payload["condition"] == "USED_GOOD"
    assert payload["condition_description"] is None

    with patch(
        "app.services.listing_translation.translate_texts",
        return_value={"内袋边缘轻微磨损": "Minor wear along the inner pocket edge."},
    ):
        translated = build_ebay_listing_payload(
            _Sku(), _Product(), price="199.99", fields=fields, account_config=account_config
        )
    assert translated["condition_description"] == "Minor wear along the inner pocket edge."


def test_ebay_adapter_publish_calls_inventory_api():
    adapter = EbayAdapter()
    account = MagicMock()
    account.currency = "USD"
    account.market = "US"
    account.config = {
        "category_id": "169291",
        "fulfillment_policy_id": "f1",
        "payment_policy_id": "p1",
        "return_policy_id": "r1",
    }
    account.credentials_ciphertext = b"cipher"

    client = MagicMock()
    client.user_access_token.return_value = "user-token"
    client.get_offers_for_sku.return_value = []
    client.create_offer.return_value = {"offerId": "offer-123"}
    client.publish_offer.return_value = {"listingId": "listing-456"}

    with patch.object(adapter, "client_for", return_value=client), patch(
        "app.common.credentials.decrypt_credentials",
        return_value={"user_refresh_token": "refresh-abc"},
    ):
        result = adapter.publish_product(
            account,
            {
                "title_en": "Louis Vuitton Speedy 30",
                "description_en": "Gently used handbag with minor corner wear, includes receipt copy.",
                "sku": "LV001",
                "price": "120.00",
                "currency": "USD",
                "quantity": 1,
                "image_urls": ["https://img.example.com/lv.jpg"],
                "category_id": "169291",
                "fulfillment_policy_id": "f1",
                "payment_policy_id": "p1",
                "return_policy_id": "r1",
            },
        )
    assert result["success"] is True
    assert result["remote_status"] == "active"
    assert result["external_id"] == "offer-123"
    client.put_inventory_item.assert_called_once()
    client.create_offer.assert_called_once()
    client.publish_offer.assert_called_once_with("user-token", "offer-123")


def test_ebay_adapter_publish_includes_condition_description_only_for_used():
    adapter = EbayAdapter()
    account = MagicMock()
    account.currency = "USD"
    account.market = "US"
    account.config = {
        "category_id": "169291",
        "fulfillment_policy_id": "f1",
        "payment_policy_id": "p1",
        "return_policy_id": "r1",
    }
    account.credentials_ciphertext = b"cipher"

    def _run(body: dict):
        client = MagicMock()
        client.user_access_token.return_value = "user-token"
        client.get_offers_for_sku.return_value = []
        client.create_offer.return_value = {"offerId": "offer-123"}
        client.publish_offer.return_value = {"listingId": "listing-456"}
        with patch.object(adapter, "client_for", return_value=client), patch(
            "app.common.credentials.decrypt_credentials",
            return_value={"user_refresh_token": "refresh-abc"},
        ):
            result = adapter.publish_product(
                account,
                {
                    "title_en": "Louis Vuitton Speedy 30",
                    "description_en": "Gently used handbag with minor corner wear, includes receipt copy.",
                    "sku": "LV001",
                    "price": "120.00",
                    "currency": "USD",
                    "quantity": 1,
                    "image_urls": ["https://img.example.com/lv.jpg"],
                    "category_id": "169291",
                    "fulfillment_policy_id": "f1",
                    "payment_policy_id": "p1",
                    "return_policy_id": "r1",
                    **body,
                },
            )
        assert result["success"] is True
        return client.put_inventory_item.call_args[0][2]

    used_item = _run({"condition": "USED_GOOD", "condition_description": "Minor corner wear on bottom edge."})
    assert used_item["condition"] == "USED_GOOD"
    assert used_item["conditionDescription"] == "Minor corner wear on bottom edge."

    new_item = _run({"condition": "NEW", "condition_description": "Minor corner wear on bottom edge."})
    assert new_item["condition"] == "NEW"
    assert "conditionDescription" not in new_item


def test_ebay_adapter_unpublish_idempotent_when_already_unpublished():
    adapter = EbayAdapter()
    account = MagicMock()
    account.credentials_ciphertext = b"cipher"
    client = MagicMock()
    client.user_access_token.return_value = "user-token"
    client.get_offer.return_value = {"offerId": "offer-1", "status": "UNPUBLISHED"}
    with patch.object(adapter, "client_for", return_value=client), patch(
        "app.common.credentials.decrypt_credentials",
        return_value={"user_refresh_token": "refresh-abc"},
    ):
        result = adapter.unpublish_product(account, {"offer_id": "offer-1"})
    assert result["success"] is True
    assert result["data"]["idempotent"] is True
    client.withdraw_offer.assert_not_called()


def test_ebay_adapter_update_stock_skips_when_quantity_unchanged():
    adapter = EbayAdapter()
    account = MagicMock()
    account.credentials_ciphertext = b"cipher"
    client = MagicMock()
    client.user_access_token.return_value = "user-token"
    client.get_inventory_item.return_value = {
        "availability": {"shipToLocationAvailability": {"quantity": 3}},
    }
    client.get_offer.return_value = {"offerId": "offer-9", "availableQuantity": 3}
    with patch.object(adapter, "client_for", return_value=client), patch(
        "app.common.credentials.decrypt_credentials",
        return_value={"user_refresh_token": "refresh-abc"},
    ):
        result = adapter.update_stock(account, {"sku": "SKU001", "offer_id": "offer-9", "stock": 3})
    assert result["success"] is True
    assert result["data"]["idempotent"] is True
    client.bulk_update_price_quantity.assert_not_called()


def test_ebay_adapter_update_stock_calls_bulk_update():
    adapter = EbayAdapter()
    account = MagicMock()
    account.credentials_ciphertext = b"cipher"
    client = MagicMock()
    client.user_access_token.return_value = "user-token"
    client.get_inventory_item.return_value = {
        "availability": {"shipToLocationAvailability": {"quantity": 1}},
    }
    client.get_offer.return_value = {"offerId": "offer-9", "availableQuantity": 1}
    client.bulk_update_price_quantity.return_value = {"responses": [{"statusCode": "200"}]}
    with patch.object(adapter, "client_for", return_value=client), patch(
        "app.common.credentials.decrypt_credentials",
        return_value={"user_refresh_token": "refresh-abc"},
    ):
        result = adapter.update_stock(account, {"sku": "SKU001", "offer_id": "offer-9", "stock": 5})
    assert result["success"] is True
    assert result["data"]["idempotent"] is False
    client.bulk_update_price_quantity.assert_called_once()


def test_ebay_adapter_publish_requires_oauth():
    adapter = EbayAdapter()
    account = MagicMock()
    account.config = {}
    account.credentials_ciphertext = None
    result = adapter.publish_product(
        account,
        {
            "title_en": "Louis Vuitton Speedy 30",
            "description_en": "Gently used handbag with minor corner wear, includes receipt copy.",
            "sku": "LV001",
            "image_urls": ["https://img.example.com/lv.jpg"],
            "category_id": "1",
            "fulfillment_policy_id": "f",
            "payment_policy_id": "p",
            "return_policy_id": "r",
        },
    )
    assert result["success"] is False
    assert "OAuth" in result["message"]


def test_ebay_adapter_republish_calls_publish_offer():
    adapter = EbayAdapter()
    account = MagicMock()
    account.credentials_ciphertext = b"cipher"
    client = MagicMock()
    client.user_access_token.return_value = "user-token"
    client.publish_offer.return_value = {"listingId": "listing-789"}
    with patch.object(adapter, "client_for", return_value=client), patch(
        "app.common.credentials.decrypt_credentials",
        return_value={"user_refresh_token": "refresh-abc"},
    ):
        result = adapter.republish_product(account, {"offer_id": "offer-123"})
    assert result["success"] is True
    assert result["remote_status"] == "active"
    assert result["external_id"] == "offer-123"
    assert result["data"]["listingId"] == "listing-789"
    client.publish_offer.assert_called_once_with("user-token", "offer-123")


def test_ebay_adapter_republish_requires_offer_id():
    adapter = EbayAdapter()
    result = adapter.republish_product(MagicMock(), {})
    assert result["success"] is False
    assert "offer_id" in result["message"]