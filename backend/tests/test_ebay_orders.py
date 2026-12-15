from unittest.mock import MagicMock, patch

from app.adapters.ebay import EbayOpenClient
from app.adapters.ebay.orders import ebay_filter_datetime, map_ebay_order_status, normalize_ebay_order


def test_ebay_filter_datetime_from_unix():
    assert ebay_filter_datetime("1700000000").startswith("2023-11-14T")


def test_normalize_ebay_order_maps_line_items():
    remote = {
        "orderId": "09-12345-67890",
        "legacyOrderId": "123456789012",
        "orderPaymentStatus": "PAID",
        "orderFulfillmentStatus": "NOT_STARTED",
        "creationDate": "2024-01-01T10:00:00.000Z",
        "lastModifiedDate": "2024-01-02T10:00:00.000Z",
        "pricingSummary": {"total": {"value": "199.50", "currency": "USD"}},
        "buyer": {"username": "buyer123"},
        "lineItems": [
            {
                "lineItemId": "line-1",
                "sku": "ERP-SKU-1",
                "title": "Leather Bag",
                "quantity": 2,
                "lineItemCost": {"value": "199.50", "currency": "USD"},
            }
        ],
    }
    order = normalize_ebay_order(remote)
    assert order is not None
    assert order["id"] == "09-12345-67890"
    assert order["currency"] == "USD"
    assert order["payment_status"] == "paid"
    assert order["fulfillment_status"] == "pending_shipment"
    assert order["total"] == 19950
    assert order["items"][0]["skuCode"] == "ERP-SKU-1"
    assert order["items"][0]["quantity"] == 2


def test_map_ebay_order_status_cancelled():
    remote = {"cancelStatus": {"cancelState": "CANCELED"}}
    assert map_ebay_order_status(remote) == ("cancelled", "cancelled")


def test_fulfilled_ebay_order_is_shipped_not_delivered():
    assert map_ebay_order_status({"orderPaymentStatus": "PAID", "orderFulfillmentStatus": "FULFILLED"}) == ("paid", "shipped")


def test_ebay_ship_order_creates_one_package_for_all_lines():
    from app.adapters.ebay.adapter import EbayAdapter

    adapter = EbayAdapter()
    account = MagicMock()
    client = MagicMock()
    client.user_access_token.return_value = "access"
    client.get_order.return_value = {
        "orderPaymentStatus": "PAID",
        "orderFulfillmentStatus": "NOT_STARTED",
        "lineItems": [
            {"lineItemId": "L1", "quantity": 1, "lineItemFulfillmentStatus": "NOT_STARTED"},
            {"lineItemId": "L2", "quantity": 2, "lineItemFulfillmentStatus": "NOT_STARTED"},
        ],
    }
    client.get_shipping_fulfillments.return_value = {"fulfillments": []}
    client.create_shipping_fulfillment.return_value = "F1"
    with patch.object(adapter, "_user_refresh_token", return_value="refresh"), patch.object(adapter, "client_for", return_value=client):
        result = adapter.ship_order(account, {"order_id": "O1", "line_item_ids": ["L1", "L2"], "carrier": "USPS", "tracking_no": "T1"})

    assert result["success"] is True
    assert result["data"]["fulfillment_id"] == "F1"
    client.create_shipping_fulfillment.assert_called_once_with("access", "O1", {
        "lineItems": [{"lineItemId": "L1", "quantity": 1}, {"lineItemId": "L2", "quantity": 2}],
        "shippingCarrierCode": "USPS", "trackingNumber": "T1",
    })


def test_ebay_ship_order_retry_reuses_existing_remote_fulfillment():
    from app.adapters.ebay.adapter import EbayAdapter

    adapter = EbayAdapter()
    client = MagicMock()
    client.get_order.return_value = {
        "orderPaymentStatus": "PAID", "orderFulfillmentStatus": "FULFILLED",
        "lineItems": [{"lineItemId": "L1", "quantity": 1}],
    }
    client.get_shipping_fulfillments.return_value = {
        "fulfillments": [{"fulfillmentId": "F1", "trackingNumber": "T1", "lineItems": [{"lineItemId": "L1"}]}],
    }
    with patch.object(adapter, "_user_refresh_token", return_value="refresh"), patch.object(adapter, "client_for", return_value=client):
        result = adapter.ship_order(MagicMock(), {"order_id": "O1", "line_item_ids": ["L1"], "carrier": "USPS", "tracking_no": "T1"})

    assert result["success"] is True
    assert result["data"]["already_exists"] is True
    client.create_shipping_fulfillment.assert_not_called()


def test_ebay_list_orders_builds_lastmodified_filter():
    client = EbayOpenClient(app_id="sandbox-app", cert_id="sandbox-cert", environment="sandbox")
    with patch.object(client, "_api_request", return_value={"orders": [], "total": 0}) as api_request:
        client.list_orders("tok", updated_since="2024-01-01T00:00:00Z", limit=50, offset=0)
    query = api_request.call_args.kwargs.get("query") or api_request.call_args[1].get("query")
    assert "lastmodifieddate:[2024-01-01T00:00:00.000Z..]" in query["filter"]


def test_ebay_adapter_get_orders_paginates():
    from app.adapters.ebay.adapter import EbayAdapter

    adapter = EbayAdapter()
    account = MagicMock()
    account.credentials_ciphertext = b"cipher"
    account.config = {}
    raw_page = {
        "orders": [
            {
                "orderId": "09-1",
                "orderPaymentStatus": "PAID",
                "orderFulfillmentStatus": "FULFILLED",
                "pricingSummary": {"total": {"value": "10.00", "currency": "USD"}},
                "lineItems": [{"sku": "S1", "title": "Item", "quantity": 1, "lineItemCost": {"value": "10.00", "currency": "USD"}}],
            }
        ],
        "total": 1,
    }
    with patch.object(adapter, "_user_refresh_token", return_value="refresh"), patch.object(
        adapter, "client_for"
    ) as client_for:
        client = MagicMock()
        client.user_access_token.return_value = "access"
        client.list_orders.return_value = raw_page
        client_for.return_value = client
        result = adapter.get_orders(account, page=1, pageSize=50, updatedSince="2024-01-01T00:00:00Z")
    assert result["success"] is True
    data = result["data"]
    assert len(data["list"]) == 1
    assert data["hasMore"] is False
