"""95分开放平台 token 签名（与 open.95fenapp.com 文档一致）。"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any


def _encode_complex(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def build_sign_payload(params: dict[str, Any]) -> str:
    """将参与签名的参数按 key 升序拼接其值（不含 token）。"""
    filtered: dict[str, Any] = {}
    for key, value in params.items():
        if key == "token" or value is None:
            continue
        filtered[str(key)] = value
    parts: list[str] = []
    for key in sorted(filtered):
        value = filtered[key]
        if isinstance(value, (dict, list)):
            parts.append(_encode_complex(value))
        else:
            parts.append(str(value))
    return "".join(parts)


def generate_token(
    params: dict[str, Any],
    *,
    merchant_secret: str,
    erp_secret: str,
) -> str:
    merchant = merchant_secret or ""
    erp = erp_secret or ""
    secret_material = f"{merchant}{erp}".encode("utf-8")
    base64_secret = base64.b64encode(secret_material).decode("ascii")
    payload = build_sign_payload(params)
    digest = hashlib.md5(f"{base64_secret}{payload}".encode("utf-8")).hexdigest()
    return digest


def verify_token(
    params: dict[str, Any],
    token: str | None,
    *,
    merchant_secret: str,
    erp_secret: str,
) -> bool:
    """校验开放平台签名（回调 URL 参数与 JSON 体合并后验签）。"""
    expected = str(token or "").strip().lower()
    if not expected:
        return False
    actual = generate_token(params, merchant_secret=merchant_secret, erp_secret=erp_secret).lower()
    return actual == expected