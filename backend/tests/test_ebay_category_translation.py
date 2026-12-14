"""eBay 类目中英文对照：翻译调用、缓存降级与搜索路由。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app import create_app
from app.services import ebay_categories
from app.services.ebay_categories import (
    _extract_aspect_translations,
    _extract_translations,
    _last_path_segment,
    _serialize_aspect,
    _translate_aspects_to_zh,
    _translate_paths_to_zh,
    translate_categories,
    translate_category_aspects,
)


def _settings(enabled: bool = True) -> dict:
    return {
        "enabled": enabled,
        "provider": "custom",
        "name": "test-model",
        "base_url": "https://api.example.com/v1",
        "api_key": "sk-test",
        "vision": True,
        "temperature": 0.2,
        "max_tokens": 1024,
    }


@pytest.fixture(autouse=True)
def _reset_backoff(monkeypatch):
    monkeypatch.setattr(ebay_categories, "_translate_failed_at", None)


def test_last_path_segment():
    assert _last_path_segment("Antiques > Architectural & Garden > Hardware > Hinges") == "Hinges"
    assert _last_path_segment("Hinges") == "Hinges"
    assert _last_path_segment("") == ""


def test_extract_translations_count_mismatch():
    payload = {"choices": [{"message": {"content": '{"translations": []}'}}]}
    with pytest.raises(ValueError):
        _extract_translations(payload, 2)


def test_translate_paths_dedupes_and_retries_without_response_format():
    payload = {"choices": [{"message": {"content": '{"translations": ["古董 > 五金 > 铰链"]}'}}]}
    calls: list[dict] = []

    def fake_post(_settings, body, **_kwargs):
        calls.append(dict(body))
        if "response_format" in body:
            raise ValueError("模型接口返回 400：response_format 不支持")
        return payload

    with patch("app.services.ebay_categories.load_model_settings", return_value=_settings()), patch(
        "app.services.ebay_categories._post_chat", side_effect=fake_post
    ):
        result = _translate_paths_to_zh(["Antiques > Hardware > Hinges", "Antiques > Hardware > Hinges"])
    assert result == {"Antiques > Hardware > Hinges": "古董 > 五金 > 铰链"}
    assert len(calls) == 2
    assert "response_format" not in calls[1]


def test_translate_paths_disabled_raises():
    with patch("app.services.ebay_categories.load_model_settings", return_value=_settings(enabled=False)):
        with pytest.raises(ValueError):
            _translate_paths_to_zh(["Antiques > Hardware > Hinges"])


def test_translate_categories_skips_ai_when_cached():
    row = SimpleNamespace(
        category_id="162935",
        name="Heating Grates & Vents",
        name_zh="加热格栅与通风口",
        path="Hardware > Heating Grates & Vents",
        path_zh="五金 > 加热格栅与通风口",
    )
    mock_db = MagicMock()
    mock_db.session.scalars.return_value = [row]
    with patch("app.services.ebay_categories.db", mock_db), patch(
        "app.services.ebay_categories._translate_paths_to_zh"
    ) as translator:
        result = translate_categories("EBAY_US", ["162935"])
    translator.assert_not_called()
    mock_db.session.commit.assert_not_called()
    assert result == [{"category_id": "162935", "name_zh": "加热格栅与通风口", "path_zh": "五金 > 加热格栅与通风口"}]


def test_translate_categories_persists_and_derives_name():
    row = SimpleNamespace(
        category_id="184487",
        name="Hinges",
        name_zh="",
        path="Antiques > Hardware > Hinges",
        path_zh="",
    )
    mock_db = MagicMock()
    mock_db.session.scalars.return_value = [row]
    with patch("app.services.ebay_categories.db", mock_db), patch(
        "app.services.ebay_categories._translate_paths_to_zh",
        return_value={"Antiques > Hardware > Hinges": "古董 > 五金 > 铰链"},
    ):
        result = translate_categories("EBAY_US", ["184487"])
    assert row.path_zh == "古董 > 五金 > 铰链"
    assert row.name_zh == "铰链"
    mock_db.session.commit.assert_called_once()
    assert result == [{"category_id": "184487", "name_zh": "铰链", "path_zh": "古董 > 五金 > 铰链"}]


def test_translate_categories_degrades_and_backs_off_on_failure():
    row = SimpleNamespace(
        category_id="37915",
        name="Locks, Latches & Keys",
        name_zh="",
        path="Antiques > Hardware > Locks, Latches & Keys",
        path_zh="",
    )
    mock_db = MagicMock()
    mock_db.session.scalars.return_value = [row]
    with patch("app.services.ebay_categories.db", mock_db), patch(
        "app.services.ebay_categories._translate_paths_to_zh", side_effect=ValueError("AI 模型未启用或未配置")
    ) as translator:
        first = translate_categories("EBAY_US", ["37915"])
        second = translate_categories("EBAY_US", ["37915"])
    assert first == [{"category_id": "37915", "name_zh": "", "path_zh": ""}]
    assert second == first
    assert translator.call_count == 1
    mock_db.session.commit.assert_not_called()


def test_ebay_categories_search_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/ebay/categories/search" in rules
    assert "/api/v1/platforms/ebay/categories/aspects" in rules


def _aspect_row(**overrides):
    base = dict(
        marketplace_id="EBAY_US",
        category_id="163551",
        aspect_name="Color",
        aspect_name_zh="",
        aspect_required=True,
        aspect_usage="REQUIRED",
        aspect_data_type="STRING",
        aspect_mode="SELECTION_ONLY",
        aspect_values=["Black", "White"],
        aspect_values_zh=None,
        synced_at=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_serialize_aspect_includes_zh():
    row = _aspect_row(aspect_name_zh="颜色", aspect_values_zh={"Black": "黑色"})
    payload = _serialize_aspect(row)
    assert payload["name"] == "Color"
    assert payload["name_zh"] == "颜色"
    assert payload["values_zh"] == {"Black": "黑色"}


def test_extract_aspect_translations_count_mismatch():
    payload = {"choices": [{"message": {"content": '{"aspect_names": ["颜色"], "aspect_values": []}'}}]}
    with pytest.raises(ValueError):
        _extract_aspect_translations(payload, 2, 0)


def test_translate_aspects_returns_name_and_value_maps():
    payload = {
        "choices": [
            {
                "message": {
                    "content": '{"aspect_names": ["颜色"], "aspect_values": ["黑色", "白色"]}'
                }
            }
        ]
    }
    with patch("app.services.ebay_categories.load_model_settings", return_value=_settings()), patch(
        "app.services.ebay_categories._post_chat", return_value=payload
    ):
        name_zh, value_zh = _translate_aspects_to_zh(["Color", "Color"], ["Black", "White", "Black"])
    assert name_zh == {"Color": "颜色"}
    assert value_zh == {"Black": "黑色", "White": "白色"}


def test_translate_category_aspects_skips_ai_when_cached():
    row = _aspect_row(aspect_name_zh="颜色", aspect_values_zh={"Black": "黑色", "White": "白色"})
    mock_db = MagicMock()
    with patch("app.services.ebay_categories._aspect_rows", return_value=[row]), patch(
        "app.services.ebay_categories.db", mock_db
    ), patch("app.services.ebay_categories._translate_aspects_to_zh") as translator:
        result = translate_category_aspects("EBAY_US", "163551")
    translator.assert_not_called()
    mock_db.session.commit.assert_not_called()
    assert result[0]["name_zh"] == "颜色"
    assert result[0]["values_zh"] == {"Black": "黑色", "White": "白色"}


def test_translate_category_aspects_persists_names_and_values():
    row = _aspect_row()
    mock_db = MagicMock()
    with patch("app.services.ebay_categories._aspect_rows", return_value=[row]), patch(
        "app.services.ebay_categories.db", mock_db
    ), patch(
        "app.services.ebay_categories._translate_aspects_to_zh",
        return_value=({"Color": "颜色"}, {"Black": "黑色"}),
    ):
        result = translate_category_aspects("EBAY_US", "163551")
    assert row.aspect_name_zh == "颜色"
    assert row.aspect_values_zh == {"Black": "黑色"}
    mock_db.session.commit.assert_called_once()
    assert result[0]["name_zh"] == "颜色"
    assert result[0]["values_zh"] == {"Black": "黑色"}


def test_translate_category_aspects_degrades_and_backs_off_on_failure():
    row = _aspect_row()
    mock_db = MagicMock()
    with patch("app.services.ebay_categories._aspect_rows", return_value=[row]), patch(
        "app.services.ebay_categories.db", mock_db
    ), patch(
        "app.services.ebay_categories._translate_aspects_to_zh", side_effect=ValueError("AI 模型未启用或未配置")
    ) as translator:
        first = translate_category_aspects("EBAY_US", "163551")
        second = translate_category_aspects("EBAY_US", "163551")
    assert first[0]["name_zh"] == ""
    assert second[0]["name_zh"] == ""
    assert translator.call_count == 1
    mock_db.session.commit.assert_not_called()


def test_translate_category_aspects_filters_by_aspect_name():
    color = _aspect_row()
    style = _aspect_row(
        aspect_name="Style",
        aspect_required=False,
        aspect_usage="OPTIONAL",
        aspect_values=["Classic", "Vintage"],
    )
    mock_db = MagicMock()
    with patch("app.services.ebay_categories._aspect_rows", return_value=[color, style]), patch(
        "app.services.ebay_categories.db", mock_db
    ), patch(
        "app.services.ebay_categories._translate_aspects_to_zh",
        return_value=({"Style": "风格"}, {"Classic": "经典"}),
    ) as translator:
        result = translate_category_aspects("EBAY_US", "163551", aspect_name="Style")
    translator.assert_called_once_with(["Style"], ["Classic", "Vintage"])
    assert style.aspect_name_zh == "风格"
    assert style.aspect_values_zh == {"Classic": "经典"}
    assert color.aspect_name_zh == ""
    assert result[0]["name_zh"] == ""
    assert result[0]["values_zh"] == {}
    assert result[1]["values_zh"] == {"Classic": "经典"}


def test_translate_category_aspects_prioritizes_required_and_small():
    color = _aspect_row(aspect_values=["Black", "White", "Red"])
    style = _aspect_row(
        aspect_name="Style", aspect_required=False, aspect_usage="RECOMMENDED", aspect_values=["Classic"]
    )
    decade = _aspect_row(
        aspect_name="Decade", aspect_required=False, aspect_usage="OPTIONAL", aspect_values=["1950s"]
    )
    mock_db = MagicMock()
    with patch("app.services.ebay_categories._aspect_rows", return_value=[color, style, decade]), patch(
        "app.services.ebay_categories.db", mock_db
    ), patch(
        "app.services.ebay_categories._translate_aspects_to_zh", return_value=({}, {})
    ) as translator:
        translate_category_aspects("EBAY_US", "163551")
    translator.assert_called_once_with(
        ["Color", "Style", "Decade"], ["Black", "White", "Red", "Classic", "1950s"]
    )
