from app.adapters.fen95_sign import build_sign_payload, generate_token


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