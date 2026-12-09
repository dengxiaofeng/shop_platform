from app import create_app


def _client():
    application = create_app()
    application.config.update(TESTING=True)
    return application.test_client()


def test_suppliers_require_auth():
    response = _client().get("/api/v1/suppliers")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100


def test_supplier_routes_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/suppliers" in rules
    assert "/api/v1/suppliers/options" in rules
    assert "/api/v1/suppliers/<int:supplier_id>" in rules
