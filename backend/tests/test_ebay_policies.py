from unittest.mock import MagicMock, patch

from app.services.ebay_policies import (
    inspect_ebay_listing_setup,
    merge_ebay_listing_config,
    policy_catalog_payload,
    sync_config_from_remote_policy_lists,
)


def test_merge_ebay_listing_config():
    merged = merge_ebay_listing_config({"ru_name": "x"}, {"payment_policy_id": "pay-1", "category_id": ""})
    assert merged["payment_policy_id"] == "pay-1"
    assert "category_id" not in merged
    assert merged["ru_name"] == "x"


def test_sync_config_from_remote_policy_lists_sets_names():
    config = {
        "payment_policy_id": "pay-1",
        "fulfillment_policy_id": "ship-1",
        "return_policy_id": "ret-1",
    }
    lists = {
        "payment": [{"id": "pay-1", "name": "Sandbox Payment Policy"}],
        "fulfillment": [{"id": "ship-1", "name": "Sandbox Shipping Policy"}],
        "return": [{"id": "ret-1", "name": "Sandbox Return Policy"}],
    }
    merged = sync_config_from_remote_policy_lists(config, lists)
    assert merged["payment_policy_name"] == "Sandbox Payment Policy"
    catalog = policy_catalog_payload(lists)
    assert catalog["paymentPolicies"] == [{"paymentPolicyId": "pay-1", "name": "Sandbox Payment Policy"}]


def test_inspect_ebay_listing_setup_validates_policy_ids():
    account = MagicMock()
    account.market = "US"
    account.config = {
        "fulfillment_policy_id": "ship-1",
        "payment_policy_id": "pay-1",
        "return_policy_id": "ret-1",
        "category_id": "169291",
    }
    account.credentials_ciphertext = b"cipher"

    client = MagicMock()
    client.user_access_token.return_value = "token"
    client.list_fulfillment_policies.return_value = [{"id": "ship-1", "name": "Standard"}]
    client.list_payment_policies.return_value = [{"id": "pay-1", "name": "PayPal"}]
    client.list_return_policies.return_value = [{"id": "ret-1", "name": "30 Days"}]

    with patch("app.services.ebay_policies.decrypt_credentials", return_value={"user_refresh_token": "r"}), patch(
        "app.services.ebay_policies.EbayOpenClient.from_account",
        return_value=client,
    ):
        result = inspect_ebay_listing_setup(account)

    assert result["ready_for_listing"] is True
    assert result["checks"]["payment_policy_id"]["valid"] is True
    assert result["checks"]["payment_policy_id"]["name"] == "PayPal"
    assert result["policy_catalog"]["paymentPolicies"][0]["paymentPolicyId"] == "pay-1"