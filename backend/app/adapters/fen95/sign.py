"""95分开放平台 token 签名（与官方 python-sdk / open.95fenapp.com 文档一致）。

签名规则：token = md5(base64(商家密钥 + 平台密钥) + 按 key 升序拼接的参数值)，
其中嵌套对象/数组先递归按 key 排序再紧凑 JSON 序列化，整数值的浮点数归一化为 int。
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
from decimal import Decimal
from typing import Any


def _normalize_integral(value: Any) -> Any:
    """与 Java/Go 对齐：整数值的 float/Decimal 统一转为 int。"""
    if isinstance(value, dict):
        return {key: _normalize_integral(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_integral(item) for item in value]
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        integral = int(value)
        if -(2**63) <= integral <= 2**63 - 1:
            return integral
        return value
    if isinstance(value, Decimal):
        try:
            if value == value.to_integral_value():
                return int(value)
        except (OverflowError, ValueError, ArithmeticError):
            pass
        return value
    return value


def _sort_dict_keys(value: Any) -> Any:
    """递归按 key 升序排列嵌套对象（数组内元素同样处理）。"""
    if isinstance(value, dict):
        return {key: _sort_dict_keys(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return [_sort_dict_keys(item) for item in value]
    return value


def build_sign_payload(params: dict[str, Any]) -> str:
    """将参与签名的参数按 key 升序拼接其值（不含 token）。"""
    filtered: dict[str, Any] = {}
    for key, value in params.items():
        if key == "token" or value is None:
            continue
        filtered[str(key)] = _normalize_integral(value)
    parts: list[str] = []
    for key in sorted(filtered):
        value = filtered[key]
        if isinstance(value, str):
            parts.append(value)
        else:
            parts.append(
                json.dumps(_sort_dict_keys(value), ensure_ascii=False, separators=(",", ":"))
            )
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
