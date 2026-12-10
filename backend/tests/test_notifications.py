import pytest

from app import create_app
from app.models.entities import NotificationRecord
from app.services.notifications import notice_category, serialize_notification


@pytest.fixture()
def app():
    application = create_app()
    application.config.update(TESTING=True)
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def test_notice_category_follows_type_prefix():
    assert notice_category("order.created") == "order"
    assert notice_category("listing.audit_rejected") == "listing"
    assert notice_category("inventory.out_of_stock") == "inventory"
    assert notice_category("unknown.event") == "system"


def test_serialize_notification_maps_display_fields():
    record = NotificationRecord(
        recipient_id=1,
        level="warning",
        notice_type="inventory.conflict",
        title="库存冲突 TEST-1",
        payload={"link": "/inventory/alerts", "order_no": "TEST-1"},
    )
    data = serialize_notification(record)
    assert data["type"] == "inventory.conflict"
    assert data["type_label"] == "库存冲突"
    assert data["category"] == "inventory"
    assert data["category_label"] == "库存消息"
    assert data["level"] == "warning"
    assert data["read"] is False
    assert data["payload"]["link"] == "/inventory/alerts"


def test_notifications_require_auth(client):
    response = client.get("/api/v1/notifications")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100


def test_notification_summary_requires_auth(client):
    response = client.get("/api/v1/notifications/summary")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100
