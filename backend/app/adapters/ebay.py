"""eBay 挂售：校验英文刊登稿；凭据可用时验证 OAuth，正式 Inventory API 待对接。"""

from __future__ import annotations

import re

from app.adapters.base import PlatformAdapter
from app.adapters.ebay_open import EbayOpenClient, EbayOpenError

_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")


def contains_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


class EbayAdapter(PlatformAdapter):
    code = "ebay"

    def client_for(self, account=None) -> EbayOpenClient:
        return EbayOpenClient.from_account(account)

    def authorize(self, account) -> dict:
        from app.common.credentials import decrypt_credentials

        refresh_token = None
        if account is not None and account.credentials_ciphertext:
            refresh_token = (decrypt_credentials(account.credentials_ciphertext) or {}).get("user_refresh_token")
        try:
            data = self.client_for(account).verify_credentials(user_refresh_token=str(refresh_token or ""))
        except EbayOpenError as exc:
            return self._fail(str(exc))
        except Exception as exc:  # noqa: BLE001
            return self._fail(str(exc))
        if data.get("user_authorized"):
            message = f"eBay {data.get('environment')} 应用与卖家授权均有效"
        elif data.get("oauth_sign_in_configured"):
            message = f"eBay {data.get('environment')} 应用凭据有效，待完成卖家 OAuth 登录"
        else:
            message = f"eBay {data.get('environment')} 应用凭据校验通过（请配置 RuName）"
        return {
            "success": True,
            "remote_status": "healthy",
            "platform_code": self.code,
            "message": message,
            "external_id": None,
            "request_id": None,
            "retryable": False,
            "data": data,
        }

    def refresh_token(self, account) -> dict:
        from app.common.credentials import decrypt_credentials, encrypt_credentials

        if account is None or not account.credentials_ciphertext:
            return self._fail("未绑定店铺凭据")
        creds = decrypt_credentials(account.credentials_ciphertext) or {}
        refresh = str(creds.get("user_refresh_token") or "").strip()
        if not refresh:
            return self._fail("尚未完成卖家 OAuth 授权")
        try:
            token = self.client_for(account).refresh_user_access_token(refresh)
        except EbayOpenError as exc:
            return self._fail(str(exc))
        creds["user_refresh_token"] = str(token.get("refresh_token") or refresh)
        account.credentials_ciphertext = encrypt_credentials(creds)
        return {
            "success": True,
            "remote_status": "healthy",
            "platform_code": self.code,
            "message": "eBay 用户令牌已刷新",
            "external_id": None,
            "request_id": None,
            "retryable": False,
            "data": {"expires_in": token.get("expires_in")},
        }

    def publish_product(self, account, payload):
        title = str((payload or {}).get("title_en") or "").strip()
        description = str((payload or {}).get("description_en") or "").strip()
        if len(title) < 5:
            return self._fail("eBay 标题须为英文且不少于 5 个字符")
        if contains_cjk(title):
            return self._fail("eBay 标题不能包含中文")
        if len(description) < 20:
            return self._fail("eBay 描述须为英文且不少于 20 个字符")
        if contains_cjk(description):
            return self._fail("eBay 描述不能包含中文")
        external_id = str((payload or {}).get("sku") or (payload or {}).get("externalId") or "").strip() or None
        return {
            "success": True,
            "remote_status": "pending",
            "platform_code": self.code,
            "external_id": external_id,
            "message": "英文挂售稿已保存，待同步 eBay Inventory API",
            "request_id": None,
            "retryable": False,
        }

    def _fail(self, message: str) -> dict:
        return {
            "success": False,
            "remote_status": "failed",
            "platform_code": self.code,
            "message": message,
            "external_id": None,
            "request_id": None,
            "retryable": False,
        }