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


def test_category_subtree_ids_limit_to_bag_tree():
    from sqlalchemy import select

    from app.api import _category_subtree_ids
    from app.extensions import db
    from app.models.entities import ProductCategory

    application = create_app()
    with application.app_context():
        root = db.session.scalar(select(ProductCategory).where(ProductCategory.code == "fen95-25"))
        assert root is not None and root.name == "箱包"
        names = {
            row.name
            for row in db.session.scalars(
                select(ProductCategory).where(ProductCategory.id.in_(_category_subtree_ids(root.id)))
            ).all()
        }
    assert {"箱包", "斜挎包", "手提包"} <= names
    assert "手表" not in names and "鞋类" not in names


def test_category_leaf_condition_excludes_parent_categories():
    from sqlalchemy import select

    from app.api import _category_leaf_condition
    from app.models.entities import ProductCategory

    application = create_app()
    with application.app_context():
        rows = db.session.scalars(select(ProductCategory).where(_category_leaf_condition())).all()
    names = {row.name for row in rows}
    # 仍有子类目的父级被排除，叶子类目保留
    assert "箱包" not in names
    assert {"斜挎包", "手提包", "钱包"} <= names


def test_category_search_matches_child_categories_by_parent_name():
    from sqlalchemy import select

    from app.api import _category_leaf_condition, _category_search_condition
    from app.models.entities import ProductCategory

    application = create_app()
    with application.app_context():
        rows = db.session.scalars(
            select(ProductCategory).where(
                _category_search_condition("箱包"),
                _category_leaf_condition(),
            )
        ).all()
    names = {row.name for row in rows}
    # 搜父类名「箱包」能带出全部子类目，而不只是名字含「箱包」的「其他箱包」
    assert {"斜挎包", "手提包", "钱包", "其他箱包"} <= names


def test_unknown_route(client):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["code"] == 40400


def test_models_match_init_sql():
    create_app()
    sql_path = Path(__file__).resolve().parents[2] / "sql" / "init.sql"
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", sql_path.read_text(encoding="utf-8")))
    assert tables == set(db.metadata.tables)


def test_resolve_brand_id_matches_alias_segments():
    """品牌字典名为「英文|中文」组合，AI 识别出的单一写法也能解析到品牌。"""
    from app.models.entities import ProductBrand
    from app.services.recognition import resolve_brand_id

    application = create_app()
    with application.app_context():
        brand_id = resolve_brand_id("香奈儿")
        assert brand_id is not None
        brand = db.session.get(ProductBrand, brand_id)
        assert brand is not None and brand.name.lower().startswith("chanel")
        assert resolve_brand_id("CHANEL") == brand_id
        assert resolve_brand_id("不存在的品牌XYZ") is None
