"""95分商家挂售开放平台适配器（ERP 外部对接）。

接口前缀 `/api_tob/*`，鉴权为 URL 参数 token + timestamp，以及 header：
- fen95-external-third-erp-name（ERP 标识）
- fen95-external-third（商家标识，入驻后下发）

文档：https://open.95fenapp.com/#/docs
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from flask import current_app

from app.adapters.base import PlatformAdapter
from app.adapters.fen95.sign import generate_token
from app.common.credentials import decrypt_credentials

# 挂售订单远程状态 -> (payment_status, fulfillment_status)
FEN95_ORDER_STATUS_MAP: dict[str, tuple[str, str]] = {
    "WAIT_SEND": ("paid", "pending_shipment"),
    "WAIT_DELIVERY": ("paid", "pending_shipment"),
    "SHIPPED": ("paid", "shipped"),
    "DONE": ("paid", "completed"),
    "COMPLETE": ("paid", "completed"),
    "CANCEL": ("cancelled", "cancelled"),
    "CLOSED": ("cancelled", "cancelled"),
}

# 商品 remote_status：goodsInfo.status
FEN95_GOODS_STATUS_MAP = {
    1: "pending",
    2: "active",
    3: "sold",
    4: "inactive",
    5: "ordered",
}

PATH_ADD_GOODS = "/api_tob/addOrderGoods/v1.0"
PATH_UPDATE_ORDER_GOODS = "/api_tob/updateOrderGoods/v1.0"
PATH_GOODS_INFO = "/api_tob/goodsInfo/v1.0"
PATH_UPDATE_PRICE = "/api_tob/updatePrice/v1.0"
PATH_CANCEL_ORDER = "/api_tob/cancelOrder/v1.0"
PATH_UPDATE_STOCK = "/api_tob/updateStock/v1.0"
PATH_GET_ORDER_LIST = "/api_tob/getOrderList/v1.0"
PATH_TOKEN_CHECK = "/api_tob/tokenCheck/v1.0"
PATH_QUERY_PROPERTIES = "/api_tob/query_properties/v1.0"
PATH_MERCHANT_ORDERS = "/api_tob/merchantOrderInfo/v1.0"
BATCH_GOODS_SN_LIMIT = 20


class Fen95OpenError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: int | None = None,
        retryable: bool = False,
        req_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.retryable = retryable
        self.req_id = req_id


class Fen95OpenClient:
    def __init__(
        self,
        base_url: str,
        *,
        erp_secret: str,
        merchant_secret: str,
        erp_header_name: str,
        merchant_header_name: str,
        timeout: float = 15,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.erp_secret = erp_secret
        self.merchant_secret = merchant_secret
        self.erp_header_name = erp_header_name
        self.merchant_header_name = merchant_header_name
        self.timeout = timeout

    @classmethod
    def from_account(cls, account) -> "Fen95OpenClient":
        settings = current_app.config
        config = account.config if account is not None and isinstance(account.config, dict) else {}
        creds = (
            decrypt_credentials(account.credentials_ciphertext)
            if account is not None and account.credentials_ciphertext
            else {}
        ) or {}
        base_url = str(config.get("base_url") or settings.get("FEN95_BASE_URL") or "").strip()
        erp_secret = str(creds.get("erp_secret") or settings.get("FEN95_ERP_SECRET") or "").strip()
        merchant_secret = str(creds.get("merchant_secret") or "").strip()
        erp_header_name = str(
            config.get("erp_header_name") or creds.get("erp_header_name") or settings.get("FEN95_ERP_HEADER_NAME") or ""
        ).strip()
        merchant_header_name = str(
            config.get("merchant_header_name")
            or creds.get("merchant_header_name")
            or creds.get("merchant_third")
            or ""
        ).strip()
        timeout = float(config.get("timeout") or settings.get("FEN95_TIMEOUT") or 15)
        if not base_url or not erp_secret or not erp_header_name or not merchant_header_name:
            raise Fen95OpenError(
                "未配置 95 分接口：请绑定店铺（erp/商家密钥与 header）或在 config.yml 填写 fen95 全局配置"
            )
        return cls(
            base_url,
            erp_secret=erp_secret,
            merchant_secret=merchant_secret,
            erp_header_name=erp_header_name,
            merchant_header_name=merchant_header_name,
            timeout=timeout,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        auth_in_query: bool = False,
    ) -> Any:
        """签名规则与官方 SDK 一致；addOrderGoods 等老接口只从 URL 参数读取 token。

        - 默认（SDK 方式）：timestamp 与 token 放入请求体参与签名。
        - auth_in_query=True：token/timestamp 放 URL query（服务端 PHP 老接口），
          请求体仅业务参数；签名参数集 = 业务参数 + timestamp。
        """
        data: dict[str, Any] = dict(payload or {})
        data["timestamp"] = str(int(time.time()))
        token = generate_token(
            data,
            merchant_secret=self.merchant_secret,
            erp_secret=self.erp_secret,
        )
        if auth_in_query:
            from urllib.parse import urlencode

            query = urlencode({"token": token, "timestamp": data["timestamp"]})
            url = f"{self.base_url}{path}?{query}"
            body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        else:
            data["token"] = token
            url = f"{self.base_url}{path}"
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-request-sign-version": "m1",
            "fen95-external-third-erp-name": self.erp_header_name,
            "fen95-external-third": self.merchant_header_name,
            "fen95-external-third-trace-id": uuid.uuid4().hex[:24],
        }
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            message, code, req_id = self._error_body(exc)
            raise Fen95OpenError(
                message or f"95分接口 HTTP {exc.code}",
                status=exc.code,
                code=code,
                req_id=req_id,
                retryable=exc.code >= 500,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise Fen95OpenError(f"无法连接 95 分接口：{exc}", retryable=True)

        try:
            envelope = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise Fen95OpenError(f"95分响应不是合法 JSON：{exc}") from exc
        if not isinstance(envelope, dict):
            raise Fen95OpenError("95分响应格式无效")
        status = envelope.get("status")
        code = envelope.get("code")
        ok = status in (0, "0") or code in (0, "0")
        if not ok:
            raise Fen95OpenError(
                str(envelope.get("msg") or envelope.get("message") or "95分接口调用失败"),
                code=envelope.get("status") if envelope.get("status") not in (None, 0) else envelope.get("code"),
                req_id=str(envelope.get("req_id") or ""),
                retryable=False,
            )
        return envelope.get("data") if "data" in envelope else envelope

    @staticmethod
    def _error_body(exc: urllib.error.HTTPError) -> tuple[str, int | None, str | None]:
        try:
            envelope = json.loads(exc.read().decode("utf-8") or "{}")
        except (json.JSONDecodeError, OSError):
            return "", None, None
        if not isinstance(envelope, dict):
            return "", None, None
        return (
            str(envelope.get("msg") or envelope.get("message") or ""),
            envelope.get("status") if envelope.get("status") not in (None,) else envelope.get("code"),
            str(envelope.get("req_id") or "") or None,
        )

    def token_check(self) -> dict:
        return self._request("POST", PATH_TOKEN_CHECK, payload={})

    def brand_identify_ability(
        self,
        l1_category_id: int,
        brand_name: str = "",
        l2_category_id: int | None = None,
    ) -> list[dict]:
        """按一级类目 + 品牌名查询 95分 可鉴品牌（返回品牌 ID/名称，最多 100 个）。"""
        payload: dict[str, Any] = {"l1_category_id": int(l1_category_id)}
        if l2_category_id not in (None, ""):
            payload["l2_category_id"] = int(l2_category_id)
        if brand_name.strip():
            payload["brand_name"] = brand_name.strip()
        data = self._request("POST", "/api_tob/get_brand_identify_ability/v1.0", payload=payload)
        return data.get("list") if isinstance(data, dict) else []

    def add_order_goods(self, payload: dict[str, Any]) -> dict:
        # 该接口为 95分 老 PHP 接口：token/timestamp 只认 URL 参数，放 body 会报 6004 token error
        return self._request("POST", PATH_ADD_GOODS, payload=payload, auth_in_query=True)

    def update_order_goods(self, payload: dict[str, Any]) -> dict:
        # 审核模式修改商品信息（仅已下架/审核中退回修改）：同为老 PHP 接口，token 放 URL 参数
        return self._request("POST", PATH_UPDATE_ORDER_GOODS, payload=payload, auth_in_query=True)

    def query_properties(self, child_category_id: int) -> dict:
        """按 95分 叶子类目查询属性定义（该接口走新签名方式，token 在 body）。"""
        data = self._request(
            "POST", PATH_QUERY_PROPERTIES, payload={"child_category_id": int(child_category_id)}
        )
        return data if isinstance(data, dict) else {}

    def goods_info(self, goods_sn: str) -> dict:
        data = self._request("POST", PATH_GOODS_INFO, payload={"goods_sn": goods_sn})
        return data if isinstance(data, dict) else {}

    def update_price(self, goods_sn: str, price_yuan: int) -> dict:
        return self._request("POST", PATH_UPDATE_PRICE, payload={"goods_sn": goods_sn, "price": price_yuan})

    def cancel_order(self, goods_sn: str) -> dict:
        # 老 PHP 接口：token/timestamp 只认 URL 参数（放 body 报 6004 token error）
        return self._request("POST", PATH_CANCEL_ORDER, payload={"goods_sn": goods_sn}, auth_in_query=True)

    def update_stock(self, goods_sn: str, stock: int) -> dict:
        # 老 PHP 接口：token/timestamp 只认 URL 参数（放 body 报 6004 token error）
        return self._request(
            "POST", PATH_UPDATE_STOCK, payload={"goods_sn": goods_sn, "stock": stock}, auth_in_query=True
        )

    def get_order_list(self, goods_sn_list: list[str]) -> list[dict]:
        if not goods_sn_list:
            return []
        data = self._request("POST", PATH_GET_ORDER_LIST, payload={"goods_sn_list": goods_sn_list})
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            rows = data.get("list") or data.get("data")
            if isinstance(rows, list):
                return rows
        return []

    def merchant_orders(self, **params: Any) -> dict:
        return self._request("POST", PATH_MERCHANT_ORDERS, payload=params)


def yuan_int(value) -> int:
    amount = Decimal(str(value or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(amount)


def _fen95_address_text(address: dict) -> str:
    if not isinstance(address, dict):
        return ""
    parts = [
        address.get("province"),
        address.get("city"),
        address.get("county") or address.get("district"),
        address.get("detail") or address.get("address"),
    ]
    return "".join(str(part).strip() for part in parts if part not in (None, ""))


def normalize_hang_sale_order(remote: dict) -> dict | None:
    """将挂售订单条目转为 order_sync 通用结构。"""
    if not isinstance(remote, dict):
        return None
    goods_sn = str(remote.get("goods_sn") or "").strip()
    sell_no = str(remote.get("sell_order_number") or "").strip()
    goods_info = remote.get("goods_info") if isinstance(remote.get("goods_info"), dict) else {}
    buyer_info = remote.get("buyer_info") if isinstance(remote.get("buyer_info"), dict) else {}
    address = remote.get("address_info") if isinstance(remote.get("address_info"), dict) else {}
    if not sell_no and not goods_sn:
        return None
    external_id = sell_no or str(buyer_info.get("buyer_order_number") or goods_sn)
    order_no = sell_no or external_id
    remote_status = str(goods_info.get("order_status") or "").strip().upper()
    if not buyer_info.get("pay_time") and goods_info.get("status") == 1:
        payment, fulfillment = "unpaid", "unfulfilled"
    else:
        payment, fulfillment = FEN95_ORDER_STATUS_MAP.get(remote_status, ("paid", "pending_shipment"))
    try:
        price_yuan = int(str(goods_info.get("price") or "0"))
    except ValueError:
        price_yuan = 0
    title = str(goods_info.get("title") or "").strip()
    return {
        "id": external_id,
        "no": order_no,
        "status": "ship" if fulfillment == "pending_shipment" else ("done" if fulfillment == "completed" else "pay"),
        "payment_status": payment,
        "fulfillment_status": fulfillment,
        "total": price_yuan * 100,
        "paidAt": buyer_info.get("pay_time"),
        "buyer": address.get("name"),
        "phone": address.get("mobile"),
        "remark": goods_info.get("desc") or "",
        "shipping_address": _fen95_address_text(address),
        "items": [
            {
                "skuCode": goods_sn or str(goods_info.get("code") or ""),
                "title": title or goods_sn,
                "quantity": 1,
                "price": price_yuan * 100,
                "cover": "",
                "productId": goods_sn,
            }
        ],
        "fen95": {"goods_sn": goods_sn, "order_status": remote_status},
    }


class Fen95Adapter(PlatformAdapter):
    code = "fen95"

    def _ok(
        self,
        message: str,
        *,
        remote_status: str = "unknown",
        external_id: str | None = None,
        data: Any = None,
        request_id: str | None = None,
    ) -> dict:
        return {
            "success": True,
            "remote_status": remote_status,
            "platform_code": self.code,
            "message": message,
            "external_id": external_id,
            "request_id": request_id,
            "retryable": False,
            "data": data,
        }

    def _fail(self, exc: Exception, *, action: str) -> dict:
        if isinstance(exc, Fen95OpenError):
            message, retryable = exc.message, exc.retryable
            request_id = exc.req_id
        else:
            message, retryable, request_id = str(exc) or f"{action} 失败", False, None
        return {
            "success": False,
            "remote_status": "unknown",
            "platform_code": self.code,
            "message": message,
            "external_id": None,
            "request_id": request_id,
            "retryable": retryable,
            "data": None,
        }

    def client_for(self, account=None) -> Fen95OpenClient:
        return Fen95OpenClient.from_account(account)

    def authorize(self, account) -> dict:
        try:
            data = self.client_for(account).token_check()
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="authorize")
        return self._ok("95分连接正常", data=data if isinstance(data, dict) else {"ok": True})

    def publish_product(self, account, payload) -> dict:
        if not isinstance(payload, dict):
            return self._fail(RuntimeError("payload 需为对象"), action="publish_product")
        remote_body = payload.get("fen95") if isinstance(payload.get("fen95"), dict) else payload
        if not isinstance(remote_body, dict) or not remote_body.get("goods_sn"):
            return self._fail(RuntimeError("95分上架需提供 fen95.goods_sn 及类目/品牌/图片等字段"), action="publish_product")
        try:
            data = self.client_for(account).add_order_goods(remote_body)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="publish_product")
        goods_sn = str(remote_body.get("goods_sn"))
        return self._ok("95分商品已提交", remote_status="pending", external_id=goods_sn, data=data)

    def unpublish_product(self, account, payload) -> dict:
        goods_sn = self._goods_sn(payload)
        if not goods_sn:
            return self._fail(RuntimeError("payload 需包含 goods_sn / externalId"), action="unpublish_product")
        try:
            data = self.client_for(account).cancel_order(goods_sn)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="unpublish_product")
        return self._ok("95分已下架", remote_status="inactive", external_id=goods_sn, data=data)

    def query_category_properties(self, account, child_category_id: int) -> dict:
        """查询 95分 叶子类目属性定义（挂售表单填写 property_list 使用）。"""
        try:
            data = self.client_for(account).query_properties(int(child_category_id))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="query_properties")
        return self._ok("属性列表已获取", data=data)

    def update_product(self, account, payload) -> dict:
        """审核模式修改商品信息：仅【已下架】或【审核中退回修改】状态可用，提交后进内审。"""
        goods_sn = self._goods_sn(payload)
        if not goods_sn:
            return self._fail(RuntimeError("payload 需包含 goods_sn / externalId"), action="update_product")
        body: dict[str, Any] = {"goods_sn": goods_sn}
        for key, limit in (("title", 128), ("size", 128), ("parts", 32), ("code", 64), ("remark", 64)):
            if payload.get(key) not in (None, ""):
                body[key] = str(payload[key])[:limit]
        for key in ("brand_id", "l1_category_id", "l2_category_id", "quality", "price"):
            if payload.get(key) not in (None, ""):
                try:
                    body[key] = int(payload[key])
                except (TypeError, ValueError):
                    return self._fail(RuntimeError(f"{key} 须为整数"), action="update_product")
        if payload.get("first_img"):
            body["first_img"] = str(payload["first_img"]).strip()[:256]
        for key in ("general_imgs", "flaw_imgs"):
            value = payload.get(key)
            if isinstance(value, list) and value:
                body[key] = [str(url).strip() for url in value if str(url).strip()]
        if payload.get("flaw_desc"):
            body["flaw_desc"] = str(payload["flaw_desc"])[:64]
        for key in ("support_bargain", "fit_id"):
            if payload.get(key) not in (None, ""):
                try:
                    body[key] = int(payload[key])
                except (TypeError, ValueError):
                    return self._fail(RuntimeError(f"{key} 须为整数"), action="update_product")
        property_list = payload.get("property_list")
        if isinstance(property_list, list) and property_list:
            body["property_list"] = [row for row in property_list if isinstance(row, dict)]
        try:
            data = self.client_for(account).update_order_goods(body)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="update_product")
        return self._ok("95分商品信息已提交审核", remote_status="pending", external_id=goods_sn, data=data)

    def update_price(self, account, payload) -> dict:
        goods_sn = self._goods_sn(payload)
        if not goods_sn:
            return self._fail(RuntimeError("payload 需包含 goods_sn"), action="update_price")
        price = payload.get("price_yuan")
        if price is None:
            price = yuan_int(payload.get("price"))
        try:
            data = self.client_for(account).update_price(goods_sn, int(price))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="update_price")
        return self._ok("95分改价成功", data=data)

    def update_stock(self, account, payload) -> dict:
        goods_sn = self._goods_sn(payload)
        if goods_sn is None:
            return self._fail(RuntimeError("payload 需包含 goods_sn"), action="update_stock")
        try:
            stock = int(payload.get("stock", 0))
            data = self.client_for(account).update_stock(goods_sn, stock)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="update_stock")
        return self._ok("95分库存已更新", data=data)

    def get_product_status(self, account, external_listing_id) -> dict:
        goods_sn = str(external_listing_id or "").strip()
        if not goods_sn:
            return self._fail(RuntimeError("缺少 goods_sn"), action="get_product_status")
        try:
            data = self.client_for(account).goods_info(goods_sn)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_product_status")
        status_code = data.get("status")
        remote_status = FEN95_GOODS_STATUS_MAP.get(int(status_code), "unknown") if status_code is not None else "unknown"
        return self._ok("查询成功", remote_status=remote_status, external_id=goods_sn, data=data)

    def get_orders(self, account, **kwargs) -> dict:
        goods_sn_list = kwargs.get("goods_sn_list")
        if not isinstance(goods_sn_list, list):
            goods_sn_list = []
        goods_sn_list = [str(item).strip() for item in goods_sn_list if str(item).strip()]
        if not goods_sn_list:
            return self._ok("无待查询商品", data={"list": [], "serverTime": str(int(time.time())), "hasMore": False})
        normalized: list[dict] = []
        try:
            client = self.client_for(account)
            for offset in range(0, len(goods_sn_list), BATCH_GOODS_SN_LIMIT):
                chunk = goods_sn_list[offset : offset + BATCH_GOODS_SN_LIMIT]
                for row in client.get_order_list(chunk):
                    item = normalize_hang_sale_order(row)
                    if item:
                        normalized.append(item)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_orders")
        return self._ok(
            "订单拉取成功",
            data={"list": normalized, "serverTime": str(int(time.time())), "hasMore": False, "total": len(normalized)},
        )

    def get_order_detail(self, account, external_order_id) -> dict:
        goods_sn = str(external_order_id or "").strip()
        try:
            rows = self.client_for(account).get_order_list([goods_sn])
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_order_detail")
        item = normalize_hang_sale_order(rows[0]) if rows else None
        if item is None:
            return self._fail(RuntimeError("未找到订单"), action="get_order_detail")
        return self._ok("订单详情", data=item)

    @staticmethod
    def _goods_sn(payload) -> str | None:
        if not isinstance(payload, dict):
            return None
        for key in ("goods_sn", "externalId", "external_listing_id"):
            text = str(payload.get(key) or "").strip()
            if text:
                return text
        return None