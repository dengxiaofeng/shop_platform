"""eBay REST OAuth 与沙箱/生产环境基址。"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from flask import current_app

from app.adapters.ebay.orders import ebay_filter_datetime
from app.common.credentials import CredentialError, decrypt_credentials

DEFAULT_SCOPE = "https://api.ebay.com/oauth/api_scope"
DEFAULT_USER_SCOPES = " ".join(
    [
        "https://api.ebay.com/oauth/api_scope",
        "https://api.ebay.com/oauth/api_scope/sell.inventory",
        "https://api.ebay.com/oauth/api_scope/sell.inventory.readonly",
        "https://api.ebay.com/oauth/api_scope/sell.account",
        "https://api.ebay.com/oauth/api_scope/sell.account.readonly",
        "https://api.ebay.com/oauth/api_scope/sell.fulfillment",
        "https://api.ebay.com/oauth/api_scope/sell.fulfillment.readonly",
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
        creds: dict[str, Any] = {}
        if account is not None and account.credentials_ciphertext:
            try:
                creds = decrypt_credentials(account.credentials_ciphertext) or {}
            except CredentialError as exc:
                raise EbayOpenError(str(exc)) from exc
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

    def user_access_token(self, refresh_token: str) -> str:
        payload = self.refresh_user_access_token(refresh_token)
        token = str(payload.get("access_token") or "").strip()
        if not token:
            raise EbayOpenError("eBay 用户 access_token 为空")
        return token

    def _api_request(
        self,
        method: str,
        path: str,
        access_token: str,
        *,
        json_body: dict[str, Any] | list[Any] | None = None,
        query: dict[str, str] | None = None,
        return_location: bool = False,
    ) -> dict[str, Any] | list[Any] | None:
        path = path if path.startswith("/") else f"/{path}"
        url = f"{self.api_base}{path}"
        if query:
            clean = {key: value for key, value in query.items() if value not in (None, "")}
            if clean:
                url = f"{url}?{urllib.parse.urlencode(clean)}"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "Content-Language": "en-US",
        }
        data: bytes | None = None
        if json_body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(json_body).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if return_location:
                    return {"location": response.headers.get("Location", ""), "status": response.status}
                raw = response.read().decode()
                if not raw.strip():
                    return None
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, (dict, list)) else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            retryable = exc.code >= 500
            raise EbayOpenError(
                f"eBay API 失败 ({exc.code}) {method.upper()} {path}: {detail[:800]}",
                status=exc.code,
                retryable=retryable,
            ) from exc
        except urllib.error.URLError as exc:
            raise EbayOpenError(f"无法连接 eBay：{exc.reason}", retryable=True) from exc
        except json.JSONDecodeError as exc:
            raise EbayOpenError("eBay API 响应不是合法 JSON") from exc

    def get_inventory_item(self, access_token: str, sku: str) -> dict[str, Any] | None:
        encoded = urllib.parse.quote(str(sku or "").strip(), safe="")
        if not encoded:
            raise EbayOpenError("sku 不能为空")
        try:
            payload = self._api_request("GET", f"/sell/inventory/v1/inventory_item/{encoded}", access_token)
        except EbayOpenError as exc:
            if exc.status == 404:
                return None
            raise
        return payload if isinstance(payload, dict) else {}

    def bulk_update_price_quantity(
        self,
        access_token: str,
        *,
        sku: str,
        quantity: int,
        offer_id: str | None = None,
    ) -> dict[str, Any]:
        sku_value = str(sku or "").strip()
        if not sku_value:
            raise EbayOpenError("sku 不能为空")
        qty = max(0, int(quantity))
        request: dict[str, Any] = {
            "sku": sku_value,
            "shipToLocationAvailability": {"quantity": qty},
        }
        offer = str(offer_id or "").strip()
        if offer:
            request["offers"] = [{"offerId": offer, "availableQuantity": qty}]
        payload = self._api_request(
            "POST",
            "/sell/inventory/v1/bulk_update_price_quantity",
            access_token,
            json_body={"requests": [request]},
        )
        return payload if isinstance(payload, dict) else {}

    def get_inventory_location(self, access_token: str, merchant_location_key: str) -> dict[str, Any] | None:
        key = urllib.parse.quote(merchant_location_key.strip(), safe="")
        try:
            payload = self._api_request(
                "GET",
                f"/sell/inventory/v1/location/{key}",
                access_token,
            )
        except EbayOpenError as exc:
            if exc.status == 404:
                return None
            raise
        return payload if isinstance(payload, dict) else {}

    def create_inventory_location(
        self,
        access_token: str,
        merchant_location_key: str,
        location_body: dict[str, Any],
    ) -> None:
        """POST 创建发货仓（eBay 要求 POST；PUT 仅用于部分更新且地址不可改）。"""
        key = urllib.parse.quote(merchant_location_key.strip(), safe="")
        body = dict(location_body)
        body.pop("merchantLocationStatus", None)
        self._api_request(
            "POST",
            f"/sell/inventory/v1/location/{key}",
            access_token,
            json_body=body,
        )

    def put_inventory_location(
        self,
        access_token: str,
        merchant_location_key: str,
        location_body: dict[str, Any],
    ) -> None:
        key = urllib.parse.quote(merchant_location_key.strip(), safe="")
        self._api_request(
            "PUT",
            f"/sell/inventory/v1/location/{key}",
            access_token,
            json_body=location_body,
        )

    def get_default_category_tree_id(self, access_token: str, marketplace_id: str) -> str:
        payload = self._api_request(
            "GET",
            "/commerce/taxonomy/v1/get_default_category_tree_id",
            access_token,
            query={"marketplace_id": marketplace_id},
        )
        if not isinstance(payload, dict) or not payload.get("categoryTreeId"):
            raise EbayOpenError("eBay taxonomy 未返回 categoryTreeId")
        return str(payload["categoryTreeId"])

    def get_default_category_tree(self, access_token: str, marketplace_id: str) -> dict[str, Any]:
        """返回默认类目树标识（含 categoryTreeVersion 用于版本检查）。"""
        payload = self._api_request(
            "GET",
            "/commerce/taxonomy/v1/get_default_category_tree_id",
            access_token,
            query={"marketplace_id": marketplace_id},
        )
        if not isinstance(payload, dict) or not payload.get("categoryTreeId"):
            raise EbayOpenError("eBay taxonomy 未返回 categoryTreeId")
        return {
            "category_tree_id": str(payload["categoryTreeId"]),
            "category_tree_version": str(payload.get("categoryTreeVersion") or ""),
        }

    def get_category_tree(self, access_token: str, category_tree_id: str) -> dict[str, Any]:
        """GET /commerce/taxonomy/v1/category_tree/{category_tree_id}（完整类目树，体积较大）。"""
        tree = urllib.parse.quote(str(category_tree_id).strip(), safe="")
        payload = self._api_request(
            "GET",
            f"/commerce/taxonomy/v1/category_tree/{tree}",
            access_token,
        )
        return payload if isinstance(payload, dict) else {}

    def get_category_suggestions(
        self,
        access_token: str,
        category_tree_id: str,
        query: str,
    ) -> list[dict[str, Any]]:
        """GET /commerce/taxonomy/v1/category_tree/{category_tree_id}/get_category_suggestions。"""
        tree = urllib.parse.quote(str(category_tree_id).strip(), safe="")
        payload = self._api_request(
            "GET",
            f"/commerce/taxonomy/v1/category_tree/{tree}/get_category_suggestions",
            access_token,
            query={"q": str(query or "").strip()},
        )
        if not isinstance(payload, dict):
            return []
        rows = payload.get("categorySuggestions")
        return rows if isinstance(rows, list) else []

    def get_expired_categories(self, access_token: str, category_tree_id: str) -> list[str]:
        """GET /commerce/taxonomy/v1/category_tree/{category_tree_id}/get_expired_categories。"""
        tree = urllib.parse.quote(str(category_tree_id).strip(), safe="")
        try:
            payload = self._api_request(
                "GET",
                f"/commerce/taxonomy/v1/category_tree/{tree}/get_expired_categories",
                access_token,
            )
        except EbayOpenError as exc:
            if exc.status == 404:
                return []
            raise
        if not isinstance(payload, dict):
            return []
        rows = payload.get("expiredCategories") or payload.get("categoryIds")
        if not isinstance(rows, list):
            return []
        result: list[str] = []
        for row in rows:
            if isinstance(row, dict):
                value = str(row.get("categoryId") or "").strip()
            else:
                value = str(row or "").strip()
            if value:
                result.append(value)
        return result

    def get_item_aspects_for_category(
        self,
        access_token: str,
        category_tree_id: str,
        category_id: str,
    ) -> list[dict[str, Any]]:
        tree = urllib.parse.quote(category_tree_id.strip(), safe="")
        payload = self._api_request(
            "GET",
            f"/commerce/taxonomy/v1/category_tree/{tree}/get_item_aspects_for_category",
            access_token,
            query={"category_id": str(category_id).strip()},
        )
        if not isinstance(payload, dict):
            return []
        aspects = payload.get("aspects")
        return aspects if isinstance(aspects, list) else []

    def ensure_inventory_location(
        self,
        access_token: str,
        merchant_location_key: str,
        location_body: dict[str, Any],
    ) -> None:
        key = merchant_location_key.strip()
        if not key:
            raise EbayOpenError("merchant_location_key 不能为空")
        if self.get_inventory_location(access_token, key) is not None:
            return
        try:
            self.create_inventory_location(access_token, key, location_body)
        except EbayOpenError as exc:
            if exc.status in (400, 409):
                if self.get_inventory_location(access_token, key) is not None:
                    return
            raise

    def put_inventory_item(self, access_token: str, sku: str, item_body: dict[str, Any]) -> None:
        encoded = urllib.parse.quote(sku.strip(), safe="")
        self._api_request(
            "PUT",
            f"/sell/inventory/v1/inventory_item/{encoded}",
            access_token,
            json_body=item_body,
        )

    def get_offers_for_sku(self, access_token: str, sku: str, marketplace_id: str) -> list[dict[str, Any]]:
        try:
            payload = self._api_request(
                "GET",
                "/sell/inventory/v1/offer",
                access_token,
                query={"sku": sku.strip(), "marketplace_id": marketplace_id},
            )
        except EbayOpenError as exc:
            # 无 offer 时 eBay 常返回 404/25713，按空列表处理以便创建新 offer
            if exc.status == 404:
                return []
            lowered = exc.message.lower()
            if "not available" in lowered or "25713" in exc.message:
                return []
            raise
        if not isinstance(payload, dict):
            return []
        offers = payload.get("offers")
        return offers if isinstance(offers, list) else []

    def create_offer(self, access_token: str, offer_body: dict[str, Any]) -> dict[str, Any]:
        payload = self._api_request("POST", "/sell/inventory/v1/offer", access_token, json_body=offer_body)
        if not isinstance(payload, dict) or not payload.get("offerId"):
            raise EbayOpenError("eBay createOffer 未返回 offerId")
        return payload

    def update_offer(self, access_token: str, offer_id: str, offer_body: dict[str, Any]) -> dict[str, Any]:
        encoded = urllib.parse.quote(offer_id.strip(), safe="")
        payload = self._api_request(
            "PUT",
            f"/sell/inventory/v1/offer/{encoded}",
            access_token,
            json_body=offer_body,
        )
        return payload if isinstance(payload, dict) else {}

    def publish_offer(self, access_token: str, offer_id: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(offer_id.strip(), safe="")
        payload = self._api_request(
            "POST",
            f"/sell/inventory/v1/offer/{encoded}/publish",
            access_token,
            json_body={},
        )
        return payload if isinstance(payload, dict) else {}

    def withdraw_offer(self, access_token: str, offer_id: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(offer_id.strip(), safe="")
        payload = self._api_request(
            "POST",
            f"/sell/inventory/v1/offer/{encoded}/withdraw",
            access_token,
            json_body={},
        )
        return payload if isinstance(payload, dict) else {}

    def get_offer(self, access_token: str, offer_id: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(offer_id.strip(), safe="")
        payload = self._api_request("GET", f"/sell/inventory/v1/offer/{encoded}", access_token)
        if not isinstance(payload, dict):
            raise EbayOpenError("eBay getOffer 响应无效")
        return payload

    def _policy_rows(self, payload: dict[str, Any] | list[Any] | None, list_key: str, id_key: str) -> list[dict[str, str]]:
        if not isinstance(payload, dict):
            return []
        rows = payload.get(list_key)
        if not isinstance(rows, list):
            return []
        normalized: list[dict[str, str]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            policy_id = str(row.get(id_key) or "").strip()
            if not policy_id:
                continue
            normalized.append({"id": policy_id, "name": str(row.get("name") or policy_id).strip()})
        return normalized

    def list_fulfillment_policies(self, access_token: str, marketplace_id: str) -> list[dict[str, str]]:
        payload = self._api_request(
            "GET",
            "/sell/account/v1/fulfillment_policy",
            access_token,
            query={"marketplace_id": marketplace_id},
        )
        return self._policy_rows(payload, "fulfillmentPolicies", "fulfillmentPolicyId")

    def list_payment_policies(self, access_token: str, marketplace_id: str) -> list[dict[str, str]]:
        payload = self._api_request(
            "GET",
            "/sell/account/v1/payment_policy",
            access_token,
            query={"marketplace_id": marketplace_id},
        )
        return self._policy_rows(payload, "paymentPolicies", "paymentPolicyId")

    def list_return_policies(self, access_token: str, marketplace_id: str) -> list[dict[str, str]]:
        payload = self._api_request(
            "GET",
            "/sell/account/v1/return_policy",
            access_token,
            query={"marketplace_id": marketplace_id},
        )
        return self._policy_rows(payload, "returnPolicies", "returnPolicyId")

    def create_payment_policy(self, access_token: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = self._api_request("POST", "/sell/account/v1/payment_policy", access_token, json_body=body)
        if not isinstance(payload, dict):
            raise EbayOpenError("eBay createPaymentPolicy 响应无效")
        return payload

    def create_fulfillment_policy(self, access_token: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = self._api_request("POST", "/sell/account/v1/fulfillment_policy", access_token, json_body=body)
        if not isinstance(payload, dict):
            raise EbayOpenError("eBay createFulfillmentPolicy 响应无效")
        return payload

    def create_return_policy(self, access_token: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = self._api_request("POST", "/sell/account/v1/return_policy", access_token, json_body=body)
        if not isinstance(payload, dict):
            raise EbayOpenError("eBay createReturnPolicy 响应无效")
        return payload

    def get_opted_in_programs(self, access_token: str) -> list[str]:
        payload = self._api_request("GET", "/sell/account/v1/program/get_opted_in_programs", access_token)
        if not isinstance(payload, dict):
            return []
        programs = payload.get("programs")
        if not isinstance(programs, list):
            return []
        types: list[str] = []
        for item in programs:
            if isinstance(item, dict):
                value = str(item.get("programType") or "").strip()
                if value:
                    types.append(value)
        return types

    def opt_in_to_program(self, access_token: str, program_type: str) -> dict[str, Any]:
        payload = self._api_request(
            "POST",
            "/sell/account/v1/program/opt_in",
            access_token,
            json_body={"programType": program_type},
        )
        return payload if isinstance(payload, dict) else {}

    def list_orders(
        self,
        access_token: str,
        *,
        updated_since: str | None = None,
        limit: int = 50,
        offset: int = 0,
        extra_filter: str | None = None,
    ) -> dict[str, Any]:
        """GET /sell/fulfillment/v1/order（分页与 lastmodifieddate 增量）。"""
        page_size = min(max(int(limit), 1), 200)
        query: dict[str, str] = {
            "limit": str(page_size),
            "offset": str(max(int(offset), 0)),
        }
        filters: list[str] = []
        since = ebay_filter_datetime(updated_since)
        if since:
            filters.append(f"lastmodifieddate:[{since}..]")
        extra = str(extra_filter or "").strip()
        if extra:
            filters.append(extra)
        if filters:
            query["filter"] = ",".join(filters)
        payload = self._api_request("GET", "/sell/fulfillment/v1/order", access_token, query=query)
        if not isinstance(payload, dict):
            return {"orders": [], "total": 0}
        orders = payload.get("orders")
        if not isinstance(orders, list):
            payload["orders"] = []
        return payload

    def get_order(self, access_token: str, order_id: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(str(order_id or "").strip(), safe="")
        if not encoded:
            raise EbayOpenError("order_id 不能为空")
        payload = self._api_request("GET", f"/sell/fulfillment/v1/order/{encoded}", access_token)
        return payload if isinstance(payload, dict) else {}

    def get_shipping_fulfillments(self, access_token: str, order_id: str) -> dict[str, Any]:
        encoded = urllib.parse.quote(str(order_id or "").strip(), safe="")
        if not encoded:
            raise EbayOpenError("order_id 不能为空")
        payload = self._api_request("GET", f"/sell/fulfillment/v1/order/{encoded}/shipping_fulfillment", access_token)
        return payload if isinstance(payload, dict) else {}

    def create_shipping_fulfillment(self, access_token: str, order_id: str, body: dict[str, Any]) -> str:
        encoded = urllib.parse.quote(str(order_id or "").strip(), safe="")
        if not encoded:
            raise EbayOpenError("order_id 不能为空")
        result = self._api_request(
            "POST", f"/sell/fulfillment/v1/order/{encoded}/shipping_fulfillment",
            access_token, json_body=body, return_location=True,
        )
        if not isinstance(result, dict) or result.get("status") != 201:
            raise EbayOpenError("eBay 未确认发货记录创建成功")
        location = str(result.get("location") or "").rstrip("/")
        if not location:
            raise EbayOpenError("eBay 已接受发货请求但未返回履约 ID，请先查询平台记录再重试")
        return location.rsplit("/", 1)[-1]
