import re
from pathlib import Path

import pytest

from app import create_app
from app.extensions import db


@pytest.fixture()
def app():
    application = create_app()
    application.config.update(TESTING=True)
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def test_health(client):
    response = client.get("/api/v1/health")
    body = response.get_json()
    assert response.status_code == 200
    assert body["code"] == 0
    assert body["data"]["status"] == "up"
    assert body["data"]["capabilities"]["ebay_policy_detect"] is True
    assert body["request_id"]
    assert response.headers["X-Request-Id"] == body["request_id"]


def test_login_requires_fields(client):
    response = client.post("/api/v1/auth/login", json={})
    body = response.get_json()
    assert response.status_code == 422
    assert body["code"] == 42201
    assert "用户名" in body["message"]


def test_products_require_auth(client):
    response = client.get("/api/v1/products")
    body = response.get_json()
    assert response.status_code == 401
    assert body["code"] == 40100
    assert body["message"] == "未认证"


def test_collection_demo_job_requires_auth(client):
    response = client.post("/api/v1/collection/jobs/demo", json={})
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100


def test_webhook_is_disabled(client):
    response = client.post("/api/v1/webhooks/ebay", json={})
    assert response.status_code == 401
    assert response.get_json()["message"] == "平台回调未启用"


def test_unknown_route(client):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["code"] == 40400


def test_models_match_init_sql():
    create_app()
    sql_path = Path(__file__).resolve().parents[2] / "sql" / "init.sql"
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", sql_path.read_text(encoding="utf-8")))
    assert tables == set(db.metadata.tables)
