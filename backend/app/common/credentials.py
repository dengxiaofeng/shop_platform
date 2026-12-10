"""平台店铺凭据的对称加密。

凭据只存 ``platform_accounts.credentials_ciphertext``，密钥由 ``CREDENTIALS_KEY``
（config.yml ``app.credentials_key``，缺省同 ``app.secret_key``）派生（SHA-256 → Fernet），
不落库、不下发前端；列表只展示 ``credentials_hint``。更换加密密钥会导致历史凭据
无法解密，需要重新绑定。
"""

from __future__ import annotations

import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app


class CredentialError(Exception):
    """凭据加解密失败。"""


def _fernet() -> Fernet:
    secret = str(
        current_app.config.get("CREDENTIALS_KEY") or current_app.config["SECRET_KEY"]
    ).encode("utf-8")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret).digest())
    return Fernet(key)


def encrypt_credentials(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return _fernet().encrypt(raw).decode("ascii")


def decrypt_credentials(ciphertext: str | None) -> dict:
    if not ciphertext:
        return {}
    try:
        raw = _fernet().decrypt(ciphertext.encode("ascii"))
    except (InvalidToken, ValueError) as exc:
        raise CredentialError(
            "店铺凭据无法解密，可能 app.secret_key / app.credentials_key 已更换，请重新绑定令牌"
        ) from exc
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def mask_secret(value: str, keep: int = 4) -> str:
    """展示用掩码：保留前缀与末尾少数位，中间省略。"""
    value = (value or "").strip()
    if len(value) <= keep * 2:
        return value
    return f"{value[: keep + 4]}...{value[-keep:]}"
