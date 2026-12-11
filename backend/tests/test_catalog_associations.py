"""商品类目/品牌跨平台关联：品牌英文名、95分 类目链、eBay 类目建议与映射缓存。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.services import catalog_associations
from app.services.catalog_associations import (
    _assign_dynamic_aspects,
    _fen95_category_payload,
    _match_aspect_value,
    _path_score,
    _pick_remote_suggestion,
    build_attribute_associations,
    build_catalog_associations,
    ebay_brand_name,
)
from app.services.ebay_categories import _normalize_suggestion


@pytest.fixture(autouse=True)
def _reset_suggest_backoff(monkeypatch):
    monkeypatch.setattr(catalog_associations, "_suggest_failed_at", {})


def _category(category_id, *, parent_id=None, code=None, name=""):
    return SimpleNamespace(id=category_id, parent_id=parent_id, code=code, name=name)


def _chain():
    return [
        _category(151, code="fen95-25", name="箱包"),
        _category(153, parent_id=151, code="fen95-28", name="手提包"),
    ]


def _mapping(**overrides):
    payload = {
        "marketplace_id": "EBAY_US",
        "ebay_category_id": "169291",
        "ebay_category_name": "Handbags",
        "ebay_category_name_zh": "手提包",
        "ebay_category_path": "Clothing, Shoes & Accessories > Women > Bags & Handbags",
        "ebay_category_path_zh": "服饰 > 女装 > 箱包与手提包",
    }
    payload.update(overrides)
    return payload


def test_ebay_brand_name_takes_english_segment():
    assert ebay_brand_name("CHANEL|香奈儿") == "CHANEL"
    assert ebay_brand_name("Balenciaga/巴黎世家") == "Balenciaga"
    assert ebay_brand_name("LOUIS VUITTON｜路易威登") == "LOUIS VUITTON"
    assert ebay_brand_name("香奈儿") == "香奈儿"
    assert ebay_brand_name("") == ""
    assert ebay_brand_name(None) == ""


def test_fen95_category_payload_keeps_fen95_nodes_only():
    payload = _fen95_category_payload(_chain())
    assert payload == {
        "nodes": [{"id": 25, "name": "箱包"}, {"id": 28, "name": "手提包"}],
        "biz_line": "bags_watches",
    }


def test_fen95_category_payload_none_without_fen95_codes():
    assert _fen95_category_payload([_category(1, code="local-1", name="本地")]) is None


def test_path_score_prefers_same_category_tree():
    target = "Clothing, Shoes & Accessories > Women > Bags & Handbags"
    women = "Clothing, Shoes & Accessories > Women > Women's Bags & Handbags"
    disney = "Collectibles > Disneyana > Contemporary (1968-Now) > Bags, Cases & Wallets > Handbags"
    assert _path_score(women, target) > _path_score(disney, target)
    assert _path_score(disney, "") == 0


def test_pick_remote_suggestion_prefers_name_and_path_overlap():
    rows = [
        {"category_id": "52357", "name": "Bags", "path": "Men's Accessories > Men > Clothing, Shoes & Accessories > Bags"},
        {
            "category_id": "169291",
            "name": "Women's Bags & Handbags",
            "path": "Clothing, Shoes & Accessories > Women > Women's Bags & Handbags",
        },
    ]
    match = {
        "name": "Crossbody Bags",
        "path": "Clothing, Shoes & Accessories > Women > Women's Bags & Handbags > Crossbody Bags",
    }
    best = _pick_remote_suggestion(rows, match)
    assert best is not None and best["category_id"] == "169291"
    assert _pick_remote_suggestion([], match) is None
    unrelated = [{"category_id": "1", "name": "Refrigerators", "path": "Home & Garden"}]
    assert _pick_remote_suggestion(unrelated, match) is None


def test_normalize_suggestion_orders_ancestors_root_to_leaf():
    row = {
        "category": {"categoryId": "169291", "categoryName": "Women's Bags & Handbags"},
        "categoryTreeNodeAncestors": [
            {"category": {"categoryId": "3000", "categoryName": "Women", "categoryTreeNodeLevel": 2}},
            {
                "category": {
                    "categoryId": "11450",
                    "categoryName": "Clothing, Shoes & Accessories",
                    "categoryTreeNodeLevel": 1,
                }
            },
        ],
    }
    payload = _normalize_suggestion(row)
    assert payload["path"] == "Clothing, Shoes & Accessories > Women > Women's Bags & Handbags"


def test_build_associations_reuses_existing_mapping():
    cached = SimpleNamespace(name_zh="手提包", path_zh="服饰 > 女装 > 箱包与手提包")
    with patch.object(catalog_associations, "_category_chain", return_value=_chain()), patch.object(
        catalog_associations, "resolve_category_mapping", return_value=_mapping(name_zh="", path_zh="")
    ), patch.object(catalog_associations, "EbayCategory") as ebay_model, patch.object(
        catalog_associations, "_request_ebay_matches"
    ) as ai:
        ebay_model.query.filter_by.return_value.first.return_value = cached
        payload = build_catalog_associations(category_id=153)
    ai.assert_not_called()
    assert payload["ebay_category"] == {
        "marketplace_id": "EBAY_US",
        "category_id": "169291",
        "name": "Handbags",
        "name_zh": "手提包",
        "path": "Clothing, Shoes & Accessories > Women > Bags & Handbags",
        "path_zh": "服饰 > 女装 > 箱包与手提包",
    }
    assert payload["ebay_category_note"] == ""
    assert payload["fen95_category"]["nodes"][-1] == {"id": 28, "name": "手提包"}


def test_build_associations_suggests_and_caches_mapping():
    leaf = SimpleNamespace(
        category_id="169291",
        name="Handbags",
        name_zh="",
        path="Clothing, Shoes & Accessories > Women > Bags & Handbags",
        path_zh="",
    )
    mock_db = MagicMock()
    with patch.object(catalog_associations, "_category_chain", return_value=_chain()), patch.object(
        catalog_associations, "resolve_category_mapping", return_value=None
    ), patch.object(catalog_associations, "EbayCategory") as ebay_model, patch.object(
        catalog_associations,
        "_request_ebay_matches",
        return_value=[{"name": "Handbags", "path": leaf.path, "path_zh": "服饰 > 女装 > 箱包与手提包"}],
    ) as ai, patch.object(catalog_associations, "_find_leaf_by_name", return_value=leaf) as finder, patch.object(
        catalog_associations, "upsert_category_mapping", return_value=_mapping(path_zh="")
    ) as upsert, patch.object(catalog_associations, "db", mock_db):
        ebay_model.query.filter_by.return_value.count.return_value = 3
        payload = build_catalog_associations(category_id=153)
    ai.assert_called_once_with(["箱包", "手提包"], "EBAY_US")
    finder.assert_called_once_with("EBAY_US", "Handbags", leaf.path)
    upsert.assert_called_once_with(153, "EBAY_US", "169291")
    assert leaf.path_zh == "服饰 > 女装 > 箱包与手提包"
    assert leaf.name_zh == "箱包与手提包"
    assert payload["ebay_category"]["path_zh"] == "服饰 > 女装 > 箱包与手提包"
    assert payload["ebay_category"]["name_zh"] == "箱包与手提包"
    mock_db.session.commit.assert_called_once()


def test_build_associations_handles_concurrent_mapping_insert():
    leaf = SimpleNamespace(
        category_id="169291",
        name="Handbags",
        name_zh="",
        path="Clothing, Shoes & Accessories > Women > Bags & Handbags",
        path_zh="",
    )
    mock_db = MagicMock()
    with patch.object(catalog_associations, "_category_chain", return_value=_chain()), patch.object(
        catalog_associations,
        "resolve_category_mapping",
        side_effect=[None, _mapping(name_zh="", path_zh="")],
    ), patch.object(catalog_associations, "EbayCategory") as ebay_model, patch.object(
        catalog_associations,
        "_request_ebay_matches",
        return_value=[{"name": "Handbags", "path": leaf.path, "path_zh": ""}],
    ), patch.object(catalog_associations, "_find_leaf_by_name", return_value=leaf), patch.object(
        catalog_associations, "upsert_category_mapping", side_effect=IntegrityError("stmt", {}, Exception("dup"))
    ), patch.object(catalog_associations, "db", mock_db):
        ebay_model.query.filter_by.return_value.count.return_value = 3
        payload = build_catalog_associations(category_id=153)
    mock_db.session.rollback.assert_called_once()
    assert payload["ebay_category"] is not None
    assert payload["ebay_category"]["category_id"] == "169291"


def test_build_associations_backs_off_after_ai_failure():
    with patch.object(catalog_associations, "_category_chain", return_value=_chain()), patch.object(
        catalog_associations, "resolve_category_mapping", return_value=None
    ), patch.object(catalog_associations, "EbayCategory") as ebay_model, patch.object(
        catalog_associations, "_request_ebay_matches", side_effect=ValueError("AI 模型未启用或未配置")
    ) as ai:
        ebay_model.query.filter_by.return_value.count.return_value = 3
        first = build_catalog_associations(category_id=153)
        second = build_catalog_associations(category_id=153)
    assert first["ebay_category"] is None
    assert "AI 匹配失败" in first["ebay_category_note"]
    assert second["ebay_category"] is None
    assert "稍后" in second["ebay_category_note"]
    assert ai.call_count == 1


def test_build_associations_notes_when_ebay_tree_missing():
    with patch.object(catalog_associations, "_category_chain", return_value=_chain()), patch.object(
        catalog_associations, "resolve_category_mapping", return_value=None
    ), patch.object(catalog_associations, "EbayCategory") as ebay_model:
        ebay_model.query.filter_by.return_value.count.return_value = 0
        payload = build_catalog_associations(category_id=153)
    assert payload["ebay_category"] is None
    assert "同步类目树" in payload["ebay_category_note"]


def test_build_associations_matches_unique_brand():
    brand = SimpleNamespace(id=7, name="CHANEL|香奈儿")
    mock_db = MagicMock()
    mock_db.session.get.return_value = brand
    mock_db.session.execute.return_value.all.return_value = [(19016, "Chanel/香奈儿")]
    with patch.object(catalog_associations, "db", mock_db), patch.object(
        catalog_associations, "get_fen95_account", return_value=SimpleNamespace(id=3)
    ), patch.object(catalog_associations, "guess_fen95_brand_ids", return_value=[19016]):
        payload = build_catalog_associations(brand_id=7)
    assert payload["ebay_brand"] == "CHANEL"
    assert payload["fen95_brand"] == {"id": 19016, "name": "Chanel/香奈儿"}
    assert payload["fen95_brand_candidates"] == []


def test_build_associations_lists_ambiguous_brand_candidates():
    brand = SimpleNamespace(id=7, name="Nike/耐克")
    mock_db = MagicMock()
    mock_db.session.get.return_value = brand
    mock_db.session.execute.return_value.all.return_value = [(2, "Nike/耐克"), (551, "Nike")]
    with patch.object(catalog_associations, "db", mock_db), patch.object(
        catalog_associations, "get_fen95_account", return_value=SimpleNamespace(id=3)
    ), patch.object(catalog_associations, "guess_fen95_brand_ids", return_value=[2, 551]):
        payload = build_catalog_associations(brand_id=7)
    assert payload["ebay_brand"] == "Nike"
    assert payload["fen95_brand"] is None
    assert payload["fen95_brand_candidates"] == [{"id": 2, "name": "Nike/耐克"}, {"id": 551, "name": "Nike"}]


def test_build_associations_reports_unmatched_brand():
    brand = SimpleNamespace(id=7, name="UnknownBrand")
    mock_db = MagicMock()
    mock_db.session.get.return_value = brand
    with patch.object(catalog_associations, "db", mock_db), patch.object(
        catalog_associations, "guess_fen95_brand_ids", return_value=[]
    ):
        payload = build_catalog_associations(brand_id=7)
    assert payload["ebay_brand"] == "UnknownBrand"
    assert payload["fen95_brand"] is None
    assert payload["fen95_brand_candidates"] == []


def test_build_associations_falls_back_to_remote_suggestions():
    leaf = SimpleNamespace(
        category_id="169291",
        name="Women's Bags & Handbags",
        name_zh="女士包袋与手提包",
        path="Clothing, Shoes & Accessories > Women > Women's Bags & Handbags",
        path_zh="",
    )
    mock_db = MagicMock()
    with patch.object(catalog_associations, "_category_chain", return_value=_chain()), patch.object(
        catalog_associations, "resolve_category_mapping", return_value=None
    ), patch.object(catalog_associations, "EbayCategory") as ebay_model, patch.object(
        catalog_associations,
        "_request_ebay_matches",
        return_value=[
            {
                "name": "Crossbody Bags",
                "path": "Clothing, Shoes & Accessories > Women > Women's Bags & Handbags > Crossbody Bags",
                "path_zh": "",
            }
        ],
    ), patch.object(catalog_associations, "_find_leaf_by_name", return_value=None), patch.object(
        catalog_associations, "_suggest_leaf_remotely", return_value=leaf
    ) as remote, patch.object(
        catalog_associations, "upsert_category_mapping", return_value=_mapping()
    ) as upsert, patch.object(catalog_associations, "db", mock_db):
        ebay_model.query.filter_by.return_value.count.return_value = 3
        payload = build_catalog_associations(category_id=153)
    remote.assert_called_once()
    upsert.assert_called_once_with(153, "EBAY_US", "169291")
    assert payload["ebay_category"]["category_id"] == "169291"
    assert payload["ebay_category_note"] == ""


def test_match_aspect_value_partial_prefers_shortest():
    aspect = {
        "values": ["Louis Vuitton Kabuki Neverfull MM Monogram Canvas", "Neverfull PM", "Neverfull GM"],
        "values_zh": {},
    }
    assert _match_aspect_value(aspect, "Neverfull") == {"value": "Neverfull PM", "value_zh": "", "match": "partial"}


def test_dynamic_field_aspect_assignment_follows_category():
    """eBay 属性随类目动态变化：手表类目的属性名与应用到本地字段的映射。"""
    aspects = [
        {"name": "MPN", "usage": "OPTIONAL", "values": []},
        {"name": "Model", "usage": "RECOMMENDED", "values": []},
        {"name": "Style", "usage": "RECOMMENDED", "values": []},
        {"name": "Dial Color", "usage": "RECOMMENDED", "values": []},
        {"name": "Case Material", "usage": "RECOMMENDED", "values": []},
        {"name": "Case Size", "usage": "RECOMMENDED", "values": []},
    ]
    assigned = _assign_dynamic_aspects(aspects)
    assert assigned["articleNo"]["name"] == "MPN"
    assert assigned["modelName"]["name"] == "Model"
    assert assigned["series"]["name"] == "Style"
    assert assigned["color"]["name"] == "Dial Color"
    assert assigned["material"]["name"] == "Case Material"
    assert assigned["specification"]["name"] == "Case Size"
    assert "conditionGrade" not in assigned


def test_dynamic_assignment_prefers_exact_and_excludes_used_aspects():
    aspects = [
        {"name": "Model", "usage": "OPTIONAL", "values": []},
        {"name": "Compatible Model", "usage": "OPTIONAL", "values": []},
        {"name": "Size", "usage": "RECOMMENDED", "values": []},
        {"name": "Size Type", "usage": "RECOMMENDED", "values": []},
    ]
    assigned = _assign_dynamic_aspects(aspects)
    assert assigned["modelName"]["name"] == "Model"
    assert assigned["specification"]["name"] == "Size"
    # 已分配的 Model / Size 不再重复分配给其他字段
    assert len({row["name"] for row in assigned.values()}) == len(assigned)


def test_build_attribute_associations_syncs_aspects_when_cache_missing():
    aspects = [
        {
            "name": "Size",
            "name_zh": "尺码",
            "usage": "RECOMMENDED",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["Medium"],
            "values_zh": {},
        }
    ]
    account = SimpleNamespace(id=2)
    with patch.object(catalog_associations, "resolve_category_mapping", return_value=_mapping()), patch.object(
        catalog_associations, "cached_category_aspects", return_value=[]
    ), patch.object(catalog_associations, "get_ebay_account", return_value=account), patch.object(
        catalog_associations, "get_category_aspects", return_value=aspects
    ) as sync:
        payload = build_attribute_associations(153, values={"specification": "Medium"})
    sync.assert_called_once_with(account, "169291", marketplace_id="EBAY_US")
    fields = {row["field"]: row for row in payload["fields"]}
    assert payload["ebay_category_note"] == ""
    assert fields["specification"]["ebay"]["matched"]["value"] == "Medium"
    assert fields["specification"]["ebay"]["values"] == [{"value": "Medium", "value_zh": ""}]


def test_catalog_associations_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/procurements/catalog-associations" in rules
    assert "/api/v1/procurements/catalog-attributes" in rules


def test_match_aspect_value_by_zh_and_partial():
    aspect = {
        "values": ["Black", "Brown", "Beige"],
        "values_zh": {"Black": "黑色", "Brown": "棕色"},
    }
    assert _match_aspect_value(aspect, "Black") == {"value": "Black", "value_zh": "黑色", "match": "exact"}
    assert _match_aspect_value(aspect, "棕色") == {"value": "Brown", "value_zh": "棕色", "match": "zh"}
    assert _match_aspect_value(aspect, "blac") == {"value": "Black", "value_zh": "黑色", "match": "partial"}
    assert _match_aspect_value(aspect, "红色") is None
    assert _match_aspect_value(aspect, "") is None


def test_build_attribute_associations_maps_fields_and_values():
    aspects = [
        {
            "name": "Product Line",
            "name_zh": "产品线",
            "usage": "OPTIONAL",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["Neverfull", "Speedy"],
            "values_zh": {},
        },
        {
            "name": "MPN",
            "name_zh": "制造商零件号",
            "usage": "OPTIONAL",
            "required": False,
            "mode": "FREE_TEXT",
            "values": [],
            "values_zh": {},
        },
        {
            "name": "Model",
            "name_zh": "型号",
            "usage": "OPTIONAL",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["M41177"],
            "values_zh": {},
        },
        {
            "name": "Exterior Color",
            "name_zh": "外观颜色",
            "usage": "RECOMMENDED",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["Black", "Brown", "Beige"],
            "values_zh": {"Black": "黑色", "Brown": "棕色"},
        },
        {
            "name": "Exterior Material",
            "name_zh": "外观材质",
            "usage": "RECOMMENDED",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["Leather"],
            "values_zh": {"Leather": "皮革"},
        },
        {
            "name": "Size",
            "name_zh": "尺码",
            "usage": "RECOMMENDED",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["Small", "Medium"],
            "values_zh": {},
        },
    ]
    with patch.object(catalog_associations, "resolve_category_mapping", return_value=_mapping()), patch.object(
        catalog_associations, "cached_category_aspects", return_value=aspects
    ):
        payload = build_attribute_associations(
            153,
            values={
                "series": "Neverfull",
                "articleNo": "M41177",
                "color": "棕色",
                "material": "皮革",
                "specification": "Medium",
                "conditionGrade": "A",
            },
        )
    fields = {row["field"]: row for row in payload["fields"]}
    assert payload["ebay_category_id"] == "169291"
    assert fields["series"]["ebay"]["aspect_name"] == "Product Line"
    assert fields["series"]["ebay"]["matched"]["value"] == "Neverfull"
    assert fields["articleNo"]["ebay"]["aspect_name"] == "MPN"
    assert fields["modelName"]["ebay"]["aspect_name"] == "Model"
    assert fields["color"]["ebay"]["matched"] == {"value": "Brown", "value_zh": "棕色", "match": "zh"}
    assert fields["material"]["ebay"]["matched"]["value"] == "Leather"
    assert fields["specification"]["ebay"]["aspect_name"] == "Size"
    assert fields["conditionGrade"]["ebay"]["usage"] == "LISTING"
    assert fields["articleNo"]["fen95"]["field"] == "code"
    assert fields["specification"]["fen95"]["field"] == "size"
    assert fields["conditionGrade"]["fen95"]["field"] == "quality"
    assert fields["color"]["fen95"]["field"] is None


def test_build_attribute_associations_without_mapping():
    with patch.object(catalog_associations, "resolve_category_mapping", return_value=None):
        payload = build_attribute_associations(153)
    assert "完成 eBay 类目关联" in payload["ebay_category_note"]
    assert all(row["ebay"] is None for row in payload["fields"])


def test_build_attribute_associations_returns_dynamic_attribute_list():
    aspects = [
        {
            "name": "Band Material",
            "name_zh": "表带材质",
            "usage": "RECOMMENDED",
            "required": False,
            "mode": "FREE_TEXT",
            "values": [],
            "values_zh": {},
        },
        {
            "name": "Vintage",
            "name_zh": "中古款",
            "usage": "OPTIONAL",
            "required": False,
            "mode": "FREE_TEXT",
            "values": ["Yes"],
            "values_zh": {},
        },
        {
            "name": "Dial Color",
            "name_zh": "表盘颜色",
            "usage": "REQUIRED",
            "required": True,
            "mode": "SELECTION_ONLY",
            "values": ["Black", "Silver"],
            "values_zh": {"Black": "黑色"},
        },
        {
            "name": "Condition",
            "name_zh": "成色",
            "usage": "REQUIRED",
            "required": True,
            "mode": "SELECTION_ONLY",
            "values": ["New"],
            "values_zh": {},
        },
        {
            "name": "Brand",
            "name_zh": "品牌",
            "usage": "REQUIRED",
            "required": True,
            "mode": "SELECTION_ONLY",
            "values": [],
            "values_zh": {},
        },
    ]
    with patch.object(catalog_associations, "resolve_category_mapping", return_value=_mapping()), patch.object(
        catalog_associations, "cached_category_aspects", return_value=aspects
    ):
        payload = build_attribute_associations(153, values={"color": "黑色"})
    rows = {row["name"]: row for row in payload["attributes"]}
    # Brand/Condition 由独立字段处理；OPTIONAL 且未映射的属性不展示
    assert "Brand" not in rows and "Condition" not in rows and "Vintage" not in rows
    assert set(rows) == {"Dial Color", "Band Material"}
    # REQUIRED 属性排在最前
    assert payload["attributes"][0]["name"] == "Dial Color"
    assert rows["Dial Color"]["local_field"] == "color"
    assert rows["Dial Color"]["local_field_label"] == "颜色"
    assert rows["Dial Color"]["fen95"] == {"field": None, "label": "", "note": "写入标题/描述"}
    assert rows["Dial Color"]["values"] == [
        {"value": "Black", "value_zh": "黑色"},
        {"value": "Silver", "value_zh": ""},
    ]
    assert rows["Dial Color"]["sample_values"][0] == {"value": "Black", "value_zh": "黑色"}
    assert rows["Band Material"]["local_field"] == "material"
    assert rows["Band Material"]["fen95"]["field"] is None


def test_search_categories_scope_bags_limits_to_bag_branches():
    from app.services.ebay_categories import EBAY_BAG_SCOPE_PATH_PREFIXES, search_categories

    application = create_app()
    with application.app_context():
        rows = search_categories("EBAY_US", "", limit=200, scope="bags")
        watch = search_categories("EBAY_US", "watch", limit=200, scope="bags")
        handbag = search_categories("EBAY_US", "handbag", limit=200, scope="bags")
        unlimited = search_categories("EBAY_US", "watch", limit=200)
    ids = {row["category_id"] for row in rows}
    assert {"169291", "45258", "52357", "16080"} <= ids
    # 结果全部落在箱包业务分支（女包/钱包/包配饰/男包/行李箱）白名单内
    assert all(
        any(
            row["path"] == prefix
            or row["path"].startswith(f"{prefix} ")
            or row["path"].startswith(f"{prefix} > ")
            for prefix in EBAY_BAG_SCOPE_PATH_PREFIXES
        )
        for row in rows
    )
    # 不带 scope 时能搜到手表类目，带 scope 后被过滤
    assert unlimited and any("Watches" in row["path"] for row in unlimited)
    assert watch == []
    assert "169291" in {row["category_id"] for row in handbag}
