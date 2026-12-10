import pytest

from app.services.fen95_base_data import BaseDataError, parse_rows


def test_parse_csv_with_english_headers():
    raw = "id,name,parent_id,level,sort_order\n1,箱包,,1,1\n101,手提包,1,2,2\n"
    rows = parse_rows("category", raw)
    assert rows == [
        {
            "data_type": "category",
            "remote_id": 1,
            "biz_line": "",
            "name": "箱包",
            "parent_remote_id": None,
            "level": 1,
            "sort_order": 1,
            "extra": None,
        },
        {
            "data_type": "category",
            "remote_id": 101,
            "biz_line": "",
            "name": "手提包",
            "parent_remote_id": 1,
            "level": 2,
            "sort_order": 2,
            "extra": None,
        },
    ]


def test_parse_csv_with_chinese_headers_and_bom():
    raw = "\ufeff类目ID,类目名称,父类目ID,层级\n1,服饰, ,1\n"
    rows = parse_rows("category", raw)
    assert rows[0]["remote_id"] == 1
    assert rows[0]["name"] == "服饰"
    assert rows[0]["parent_remote_id"] is None


def test_parse_json_list_and_dedupe():
    raw = '[{"id": 10, "name": "全新"}, {"id": 10, "name": "全新未使用"}, {"id": 20, "name": "99新"}]'
    rows = parse_rows("quality", raw)
    assert len(rows) == 2
    assert rows[0] == {
        "data_type": "quality",
        "remote_id": 10,
        "biz_line": "",
        "name": "全新未使用",
        "parent_remote_id": None,
        "level": 0,
        "sort_order": 0,
        "extra": None,
    }


def test_parse_quality_biz_lines():
    raw = (
        "biz_line,id,name,external\n"
        "shoes_apparel,20,未使用,\n"
        "bags_watches,20,基本未使用,9.9新、9.8新\n"
        "包表配,50,偶尔使用,9.5新、9.0新\n"
    )
    rows = parse_rows("quality", raw)
    assert len(rows) == 3
    by_key = {(row["remote_id"], row["biz_line"]): row for row in rows}
    assert by_key[(20, "shoes_apparel")]["extra"] is None
    assert by_key[(20, "bags_watches")]["extra"] == {"external": "9.9新、9.8新"}
    assert by_key[(50, "bags_watches")]["name"] == "偶尔使用"


def test_parse_quality_rejects_unknown_biz_line():
    with pytest.raises(BaseDataError, match="业务线"):
        parse_rows("quality", "biz_line,id,name\nunknown,10,全新\n")


def test_category_biz_line_mapping():
    from app.services.fen95_base_data import fen95_category_biz_line

    assert fen95_category_biz_line(1) == "shoes_apparel"
    assert fen95_category_biz_line(1853) == "shoes_apparel"
    assert fen95_category_biz_line(25) == "bags_watches"
    assert fen95_category_biz_line(999) == ""
    assert fen95_category_biz_line(None) == ""


def test_parse_brand_categories_column():
    raw = "id,name,categories\n51,Balenciaga/巴黎世家,服、配、包、鞋\n8985,BOYY,包\n"
    rows = parse_rows("brand", raw)
    assert rows[0]["extra"] == {"categories": "服、配、包、鞋"}
    assert rows[1]["extra"] == {"categories": "包"}

    raw_json = '[{"id": 51, "name": "Balenciaga", "类目": "服、鞋"}]'
    rows_json = parse_rows("brand", raw_json)
    assert rows_json[0]["extra"] == {"categories": "服、鞋"}


def test_parse_rejects_invalid_category_level():
    with pytest.raises(BaseDataError, match="层级"):
        parse_rows("category", 'id,name,level\n1,箱包,4\n')


def test_parse_rejects_missing_name_and_bad_id():
    with pytest.raises(BaseDataError, match="名称"):
        parse_rows("brand", 'id,name\n1, \n')
    with pytest.raises(BaseDataError, match="正整数"):
        parse_rows("brand", 'id,name\n0,Nike\n')


def test_parse_rejects_unknown_type_and_empty_text():
    with pytest.raises(BaseDataError, match="数据类型"):
        parse_rows("color", "id,name\n1,红\n")
    with pytest.raises(BaseDataError, match="为空"):
        parse_rows("quality", "  ")
