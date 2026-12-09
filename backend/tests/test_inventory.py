from app import create_app
from app.services.inventory import InventoryError, next_counters


def _client():
    application = create_app()
    application.config.update(TESTING=True)
    return application.test_client()


def _raises(fn):
    try:
        fn()
    except InventoryError as exc:
        return exc.message
    raise AssertionError("expected InventoryError")


def test_inbound_increases_on_hand():
    assert next_counters(on_hand=0, reserved=0, movement="inbound", qty=2) == (2, 0, 2)


def test_reserve_requires_available():
    message = _raises(lambda: next_counters(on_hand=1, reserved=1, movement="reserve", qty=1))
    assert message == "可售库存不足"


def test_outbound_consumes_lock():
    assert next_counters(on_hand=1, reserved=1, movement="outbound", qty=1) == (0, 0, -1)


def test_release_returns_available():
    assert next_counters(on_hand=1, reserved=1, movement="release", qty=1) == (1, 0, -1)


def test_adjust_cannot_drop_below_reserved():
    message = _raises(lambda: next_counters(on_hand=2, reserved=1, movement="adjust", qty=-2))
    assert "已锁定" in message


def test_stocktake_sets_counted_quantity():
    assert next_counters(on_hand=3, reserved=1, movement="stocktake", counted=1) == (1, 1, -2)


def test_stocktake_cannot_undercut_reserved():
    message = _raises(lambda: next_counters(on_hand=2, reserved=2, movement="stocktake", counted=1))
    assert "实盘" in message


def test_inventory_routes_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/inventory" in rules
    assert "/api/v1/inventory/logs" in rules
    assert "/api/v1/inventory/alerts" in rules
    assert "/api/v1/inventory/adjust" in rules
    assert "/api/v1/inventory/stocktake" in rules
    assert "/api/v1/inventory/sync" in rules
    assert "/api/v1/orders/<int:order_id>/lock" in rules


def test_inventory_requires_auth():
    response = _client().get("/api/v1/inventory")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100

    logs = _client().get("/api/v1/inventory/logs")
    assert logs.status_code == 401

    alerts = _client().get("/api/v1/inventory/alerts")
    assert alerts.status_code == 401
