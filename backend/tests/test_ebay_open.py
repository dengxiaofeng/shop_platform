import json
from unittest.mock import MagicMock, patch

from app.adapters.ebay_open import EbayOpenClient, EbayOpenError


def test_ebay_application_token_parses_response():
    client = EbayOpenClient(
        app_id="sandbox-app",
        cert_id="sandbox-cert",
        environment="sandbox",
    )
    payload = json.dumps({"access_token": "token-abc", "token_type": "Bearer", "expires_in": 7200}).encode()
    response = MagicMock()
    response.read.return_value = payload
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    with patch("urllib.request.urlopen", return_value=response):
        data = client.application_access_token()
    assert data["access_token"] == "token-abc"


def test_ebay_verify_credentials_includes_environment():
    client = EbayOpenClient(app_id="sandbox-app", cert_id="sandbox-cert", dev_id="dev-1", environment="sandbox")
    with patch.object(client, "application_access_token", return_value={"token_type": "Bearer", "expires_in": 100}):
        result = client.verify_credentials()
    assert result["environment"] == "sandbox"
    assert result["dev_id"] == "dev-1"
    assert result["oauth_sign_in_configured"] is False
    assert "api.sandbox.ebay.com" in result["api_base"]


def test_get_offers_for_sku_treats_404_as_empty():
    client = EbayOpenClient(app_id="sandbox-app", cert_id="sandbox-cert", environment="sandbox")
    with patch.object(
        client,
        "_api_request",
        side_effect=EbayOpenError('eBay API 失败 (404) GET /sell/inventory/v1/offer: {"errors":[{"errorId":25713}]}', status=404),
    ):
        rows = client.get_offers_for_sku("tok", "SKU1", "EBAY_US")
    assert rows == []


def test_ebay_put_inventory_item_encodes_sku():
    client = EbayOpenClient(app_id="sandbox-app", cert_id="sandbox-cert", environment="sandbox")
    with patch.object(client, "_api_request") as api_request:
        client.put_inventory_item("tok", "SKU/001", {"product": {"title": "Bag"}})
    api_request.assert_called_once()
    args = api_request.call_args[0]
    assert args[0] == "PUT"
    assert "inventory_item" in args[1]