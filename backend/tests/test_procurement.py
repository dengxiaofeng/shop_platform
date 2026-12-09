from app import create_app


def _client():
    application = create_app()
    application.config.update(TESTING=True)
    return application.test_client()


def test_procurement_requires_auth():
    response = _client().get("/api/v1/procurements")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100


def test_procurement_routes_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/procurements" in rules
    assert "/api/v1/procurements/<int:order_id>" in rules
    assert "/api/v1/procurements/<int:order_id>/receive" in rules
    assert "/api/v1/procurements/<int:order_id>/cancel" in rules
    assert "/api/v1/procurements/product-options" in rules
    assert "/api/v1/procurements/batch" in rules
