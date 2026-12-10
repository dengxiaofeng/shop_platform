"""95分 4.6 审核结果回调：form-urlencoded 嵌套参数解析与幂等键。"""

from app import create_app
from app.services.fen95_webhook import audit_result_event_id, nest_form_params


def test_nest_form_params_php_array():
    # 95分文档示例（application/x-www-form-urlencoded，PHP 风格数组参数）
    flat = {
        "goods_sn": "BK2034328",
        "_requestId": "1FFD6F0D-0418-55B6-DAA6-D31A03ACB6C1",
        "audit_status": "3",
        "reason": "",
        "retrieve_info[fail_img_info][0][fail_img]": "https://s.example.com/a.jpeg",
        "retrieve_info[fail_img_info][0][examine_remark]": "JIU-正面图",
        "retrieve_info[fail_img_info][1][fail_img]": "https://s.example.com/b.jpeg",
        "retrieve_info[fail_img_info][1][examine_remark]": "请重拍",
        "retrieve_info[fail_flaw_img_info][0][fail_img]": "https://s.example.com/c.jpeg",
        "retrieve_info[fail_flaw_img_info][0][examine_remark]": "图片模糊",
    }
    nested = nest_form_params(flat)
    assert nested["goods_sn"] == "BK2034328"
    assert nested["audit_status"] == "3"
    info = nested["retrieve_info"]
    assert isinstance(info, dict)
    assert [row["examine_remark"] for row in info["fail_img_info"]] == ["JIU-正面图", "请重拍"]
    assert info["fail_img_info"][0]["fail_img"] == "https://s.example.com/a.jpeg"
    assert info["fail_flaw_img_info"][0]["examine_remark"] == "图片模糊"


def test_nest_form_params_keeps_plain_keys():
    nested = nest_form_params({"goods_sn": "G1", "audit_status": "1", "reason": ""})
    assert nested == {"goods_sn": "G1", "audit_status": "1", "reason": ""}


def test_nest_form_params_handles_empty_bracket_append():
    nested = nest_form_params({"a[]": "x", "a[][k]": "y"})
    assert "a" in nested


def test_audit_result_event_id_prefers_request_id():
    body = {"_requestId": "1FFD6F0D-0418-55B6-DAA6-D31A03ACB6C1", "goods_sn": "G1"}
    assert audit_result_event_id(body, {}) == "1FFD6F0D-0418-55B6-DAA6-D31A03ACB6C1"


def test_audit_result_event_id_stable_and_distinct():
    body = {"goods_sn": "G1", "audit_status": 3, "reason": ""}
    assert audit_result_event_id(dict(body), {}) == audit_result_event_id(dict(body), {})
    other = {"goods_sn": "G1", "audit_status": 2, "reason": "平台不支持"}
    assert audit_result_event_id(body, {}) != audit_result_event_id(other, {})


def test_audit_result_route_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/platforms/fen95/callback/audit/result" in rules
