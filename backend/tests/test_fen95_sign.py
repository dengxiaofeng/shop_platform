from app.adapters.fen95 import build_sign_payload, generate_token


def test_sign_payload_sorts_and_concatenates_values():
    payload = build_sign_payload({"b": "2", "a": "1"})
    assert payload == "12"


def test_sign_payload_json_encodes_list_without_ascii_escape():
    payload = build_sign_payload({"items": ["中文", "b"], "a": "1"})
    assert payload.startswith("1")
    assert "中文" in payload


def test_generate_token_matches_documented_flow():
    params = {"b": "2", "a": "1", "timestamp": 1700000000}
    token = generate_token(params, merchant_secret="m", erp_secret="e")
    assert len(token) == 32
    assert token == generate_token(params, merchant_secret="m", erp_secret="e")


def test_generate_token_matches_official_sdk_for_nested_params():
    """与官方 python-sdk SignatureUtil 的输出对齐（嵌套对象递归排序、数组保序）。"""
    params = {"nested": {"y": 1, "x": [3, 2.0]}, "a": "中文", "timestamp": "1700000000"}
    assert generate_token(params, merchant_secret="merchant", erp_secret="erp") == (
        "d06585157f465de9be9685ffbed867e9"
    )


def test_generate_token_normalizes_integral_numbers():
    """整数值的 float/Decimal 归一化为 int，bool 使用 json 的 true 拼写。"""
    from decimal import Decimal

    params = {"price": 199.0, "qty": Decimal("5"), "flag": True, "timestamp": "1700000000"}
    assert generate_token(params, merchant_secret="merchant", erp_secret="erp") == (
        "114f95b05b9e72c6fb4eccaf16b1f310"
    )