"""eBay REST OAuth 与沙箱/生产环境基址。"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from flask import current_app

from app.common.credentials import decrypt_credentials

DEFAULT_SCOPE = "https://api.ebay.com/oauth/api_scope"
DEFAULT_USER_SCOPES = " ".join(
    [
        "https://api.ebay.com/oauth/api_scope",
        "https://api.ebay.com/oauth/api_scope/sell.inventory",
        "https://api.ebay.com/oauth/api_scope/sell.inventory.readonly",
        "https://api.ebay.com/oauth/api_scope/sell.account",
        "https://api.ebay.com/oauth/api_scope/sell.account.readonly",
    ]
)


class EbayOpenError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = retryable


class EbayOpenClient:
    def __init__(
        self,
        *,
        app_id: str,
        cert_id: str,
        dev_id: str = "",
        environment: str = "sandbox",
        ru_name: str = "",
        timeout: float = 15,
        oauth_scope: str = DEFAULT_SCOPE,
        user_oauth_scope: str = DEFAULT_USER_SCOPES,
    ) -> None:
        self.app_id = app_id.strip()
        self.cert_id = cert_id.strip()
        self.dev_id = dev_id.strip()
        self.environment = (environment or "sandbox").strip().lower()
        self.ru_name = ru_name.strip()
        self.timeout = timeout
        self.oauth_scope = oauth_scope.strip() or DEFAULT_SCOPE
        self.user_oauth_scope = user_oauth_scope.strip() or DEFAULT_USER_SCOPES
        if self.environment not in {"sandbox", "production"}:
            raise EbayOpenError("environment 须为 sandbox 或 production")

    @property
    def api_base(self) -> str:
        if self.environment == "production":
            return "https://api.ebay.com"
        return "https://api.sandbox.ebay.com"

    @property
    def auth_base(self) -> str:
        if self.environment == "production":
            return "https://auth.ebay.com"
        return "https://auth.sandbox.ebay.com"

    @classmethod
    def from_account(cls, account) -> "EbayOpenClient":
        settings = current_app.config
        config = account.config if account is not None and isinstance(account.config, dict) else {}
        creds = (
            decrypt_credentials(account.credentials_ciphertext)
            if account is not None and account.credentials_ciphertext
            else {}
        ) or {}
        app_id = str(creds.get("app_id") or settings.get("EBAY_APP_ID") or "").strip()
        cert_id = str(creds.get("cert_id") or settings.get("EBAY_CERT_ID") or "").strip()
        dev_id = str(creds.get("dev_id") or config.get("dev_id") or settings.get("EBAY_DEV_ID") or "").strip()
        environment = str(config.get("environment") or settings.get("EBAY_ENVIRONMENT") or "sandbox").strip()
        ru_name = str(config.get("ru_name") or settings.get("EBAY_RU_NAME") or "").strip()
        timeout = float(config.get("timeout") or settings.get("EBAY_TIMEOUT") or 15)
        oauth_scope = str(config.get("oauth_scope") or settings.get("EBAY_OAUTH_SCOPE") or DEFAULT_SCOPE)
        user_oauth_scope = str(
            config.get("user_oauth_scope") or settings.get("EBAY_USER_OAUTH_SCOPE") or DEFAULT_USER_SCOPES
        )
        if not app_id or not cert_id:
            raise EbayOpenError(
                "未配置 eBay：请绑定店铺（App ID / Cert ID）或在 config.yml 填写 ebay 全局配置"
            )
        return cls(
            app_id=app_id,
            cert_id=cert_id,
            dev_id=dev_id,
            environment=environment,
            ru_name=ru_name,
            timeout=timeout,
            oauth_scope=oauth_scope,
            user_oauth_scope=user_oauth_scope,
        )

    def build_user_authorize_url(self, *, state: str) -> str:
        if not self.ru_name:
            raise EbayOpenError("未配置 RuName：请在 eBay 开发者中心创建 eBay Sign-in 并写入 ru_name")
        params = {
            "client_id": self.app_id,
            "response_type": "code",
            "redirect_uri": self.ru_name,
            "scope": self.user_oauth_scope,
            "state": state,
        }
        return f"{self.auth_base}/oauth2/authorize?{urllib.parse.urlencode(params)}"

    def _post_token(self, form: dict[str, str]) -> dict[str, Any]:
        body = urllib.parse.urlencode(form).encode()
        url = f"{self.api_base}/identity/v1/oauth2/token"
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": self._basic_auth(),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            raise EbayOpenError(
                f"eBay OAuth 失败 ({exc.code})：{detail[:500]}",
                status=exc.code,
                retryable=exc.code >= 500,
            ) from exc
        except urllib.error.URLError as exc:
            raise EbayOpenError(f"无法连接 eBay：{exc.reason}", retryable=True) from exc
        if not isinstance(payload, dict) or not payload.get("access_token"):
            raise EbayOpenError("eBay OAuth 响应无效")
        return payload

    def exchange_authorization_code(self, code: str) -> dict[str, Any]:
        if not self.ru_name:
            raise EbayOpenError("未配置 RuName")
        return self._post_token(
            {
                "grant_type": "authorization_code",
                "code": code.strip(),
                "redirect_uri": self.ru_name,
            }
        )

    def refresh_user_access_token(self, refresh_token: str) -> dict[str, Any]:
        return self._post_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token.strip(),
                "scope": self.user_oauth_scope,
            }
        )

    def _basic_auth(self) -> str:
        token = base64.b64encode(f"{self.app_id}:{self.cert_id}".encode()).decode("ascii")
        return f"Basic {token}"

    def application_access_token(self) -> dict[str, Any]:
        return self._post_token({"grant_type": "client_credentials", "scope": self.oauth_scope})

    def verify_credentials(self, *, user_refresh_token: str | None = None) -> dict[str, Any]:
        token_payload = self.application_access_token()
        result = {
            "environment": self.environment,
            "api_base": self.api_base,
            "app_id_hint": f"{self.app_id[:8]}…{self.app_id[-6:]}" if len(self.app_id) > 16 else self.app_id,
            "dev_id": self.dev_id or None,
            "ru_name": self.ru_name or None,
            "oauth_sign_in_configured": bool(self.ru_name),
            "application_token_type": token_payload.get("token_type"),
            "application_expires_in": token_payload.get("expires_in"),
            "user_authorized": False,
        }
        refresh = (user_refresh_token or "").strip()
        if refresh:
            user_token = self.refresh_user_access_token(refresh)
            result["user_authorized"] = True
            result["user_token_type"] = user_token.get("token_type")
            result["user_expires_in"] = user_token.get("expires_in")
        return result