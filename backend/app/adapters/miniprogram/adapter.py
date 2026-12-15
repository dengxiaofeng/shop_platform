"""微信小程序商城开放接口适配器。

对接小程序商城后端提供的开放接口（PAT 鉴权，路径前缀 /open）：

- 商品：元数据映射、按 externalId 幂等同步上架、批量上架 / 下架、商品查询
- 订单：增量拉取（updatedSince 游标）、订单详情

配置见 config.yml：

    miniprogram:
      base_url: http://127.0.0.1:5001/api/v1   # 生产为 https://<api-host>/api/v1
      token: pat_xxx                            # 小程序后台「系统管理 → 开放接口」签发的令牌
      timeout: 10
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from flask import current_app

from app.adapters.base import PlatformAdapter
from app.common.credentials import decrypt_credentials


_CATALOG_TTL_SECONDS = 300
_CATALOG_CACHE: dict[str, tuple[float, dict]] = {}


def _fold_name(value: Any) -> str:
    """品牌 / 类目名称归一：去重音、忽略大小写与空白，保留中文，便于跨系统名称匹配。"""
    text = unicodedata.normalize("NFKD", str(value or "").strip())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return "".join(text.lower().split())


def _name_variants(value: Any) -> list[str]:
    """品牌名常见「CHANEL|香奈儿」「Hermès 爱马仕」写法：整名与拆段都作为匹配候选。"""
    text = str(value or "").strip()
    if not text:
        return []
    keys = [_fold_name(text)]
    for part in re.split(r"[|｜/／,，、]+", text):
        key = _fold_name(part)
        if key and key not in keys:
            keys.append(key)
    return keys


def _catalog_indexes(meta: dict) -> tuple[dict[str, str], dict[str, str]]:
    """小程序品牌 / 类目元数据 → 名称（含英文名）到 ID 的映射。"""
    brands: dict[str, str] = {}
    for row in (meta or {}).get("brands") or []:
        if not isinstance(row, dict):
            continue
        brand_id = str(row.get("id") or "").strip()
        if not brand_id:
            continue
        for name in (row.get("name"), row.get("nameEn")):
            key = _fold_name(name)
            if key:
                brands.setdefault(key, brand_id)
    categories: dict[str, str] = {}
    for row in (meta or {}).get("categories") or []:
        if not isinstance(row, dict):
            continue
        category_id = str(row.get("id") or "").strip()
        key = _fold_name(row.get("name"))
        if category_id and key:
            categories.setdefault(key, category_id)
    return brands, categories


def _safe_catalog_meta(client: "MiniProgramOpenClient") -> dict:
    """读取并缓存品牌 / 类目元数据；接口不可用时返回空对象（仅影响 ID 映射，不阻断挂售）。"""
    now = time.monotonic()
    cached = _CATALOG_CACHE.get(client.base_url)
    if cached is not None and now - cached[0] < _CATALOG_TTL_SECONDS:
        return cached[1]
    try:
        meta = client.catalog_meta() or {}
    except Exception:  # noqa: BLE001 - 元数据只影响 ID 映射，不阻断挂售
        meta = {}
    meta = meta if isinstance(meta, dict) else {}
    _CATALOG_CACHE[client.base_url] = (now, meta)
    return meta


def _safe_catalog_indexes(client: "MiniProgramOpenClient") -> tuple[dict[str, str], dict[str, str]]:
    """品牌 / 类目元数据 → 名称到 ID 的映射（接口不可用时返回空映射，退回按名称同步）。"""
    return _catalog_indexes(_safe_catalog_meta(client))


def _remote_status_from_product(product: dict) -> str:
    """小程序商品状态 → 本系统 remote_status。"""
    review = str(product.get("reviewStatus") or "").strip().lower()
    if review == "rejected":
        return "failed"
    if review == "pending":
        return "publishing"
    status = str(product.get("status") or "").strip().lower()
    return {"listed": "active", "delisted": "inactive", "unlisted": "inactive"}.get(status, "unknown")


class MiniProgramOpenError(Exception):
    """开放接口调用失败：保留 HTTP 状态与业务错误码，供上层判断是否可重试。"""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.retryable = retryable


class MiniProgramOpenClient:
    """小程序开放接口的最小 HTTP 客户端（标准库实现，无额外依赖）。"""

    def __init__(self, base_url: str, token: str, timeout: float = 10) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    @classmethod
    def from_config(cls) -> "MiniProgramOpenClient":
        return cls._resolve(None)

    @classmethod
    def from_account(cls, account) -> "MiniProgramOpenClient":
        return cls._resolve(account)

    @classmethod
    def _resolve(cls, account) -> "MiniProgramOpenClient":
        """店铺凭据优先：account.config.base_url + 加密令牌；缺省回落到全局配置。"""
        settings = current_app.config
        base_url = ""
        if account is not None and isinstance(account.config, dict):
            base_url = str(account.config.get("base_url") or "").strip()
        base_url = base_url or str(settings.get("MINIPROGRAM_BASE_URL") or "").strip()
        token = ""
        if account is not None:
            token = str((decrypt_credentials(account.credentials_ciphertext) or {}).get("token") or "").strip()
        token = token or str(settings.get("MINIPROGRAM_TOKEN") or "").strip()
        if not base_url or not token:
            raise MiniProgramOpenError(
                "未配置小程序开放接口：请绑定店铺令牌（flask miniprogram-bind-shop）"
                "或在 config.yml 填写 miniprogram.base_url 与 miniprogram.token"
            )
        timeout = float(settings.get("MINIPROGRAM_TIMEOUT") or 10)
        return cls(base_url, token, timeout)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        if params:
            query = urllib.parse.urlencode(
                {key: value for key, value in params.items() if value not in (None, "")}
            )
            if query:
                url = f"{url}?{query}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            message, code = self._error_body(exc)
            raise MiniProgramOpenError(
                message or f"开放接口返回 HTTP {exc.code}",
                status=exc.code,
                code=code,
                retryable=exc.code >= 500,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MiniProgramOpenError(f"无法连接小程序开放接口：{exc}", retryable=True)

        try:
            envelope = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise MiniProgramOpenError(f"开放接口响应不是合法 JSON：{exc}") from exc
        if not isinstance(envelope, dict):
            raise MiniProgramOpenError("开放接口响应格式无效")
        if envelope.get("code") != 0:
            raise MiniProgramOpenError(
                str(envelope.get("message") or "开放接口调用失败"),
                code=envelope.get("code"),
            )
        return envelope.get("data")

    @staticmethod
    def _error_body(exc: urllib.error.HTTPError) -> tuple[str, int | None]:
        """从错误响应体中提取 message / code（鉴权失败等场景也返回统一包络）。"""
        try:
            envelope = json.loads(exc.read().decode("utf-8") or "{}")
        except (json.JSONDecodeError, OSError):
            return "", None
        if not isinstance(envelope, dict):
            return "", None
        return str(envelope.get("message") or ""), envelope.get("code")

    # 令牌自检：确认连通性并查看已授予权限点
    def profile(self) -> dict:
        return self._request("GET", "/open/profile")

    # 品牌 / 类目元数据：同步商品前用于 brandId / categoryId 映射
    def catalog_meta(self) -> dict:
        return self._request("GET", "/open/catalog/meta")

    def list_brands(self, **params: Any) -> dict:
        return self._request("GET", "/open/brands", params=params)

    def get_brand(self, brand_id: str) -> dict:
        """品牌详情：附带品牌款式库 series 列表，供外部系统映射 seriesId。"""
        return self._request("GET", f"/open/brands/{urllib.parse.quote(str(brand_id), safe='')}")

    def list_products(self, **params: Any) -> dict:
        return self._request("GET", "/open/products", params=params)

    def sync_products(self, products: list[dict]) -> dict:
        """按 externalId 幂等 upsert（新建默认上架），单次最多 100 件。"""
        if not products:
            raise MiniProgramOpenError("请至少提交一件商品")
        if len(products) > 100:
            raise MiniProgramOpenError("单次最多同步 100 件商品")
        return self._request("POST", "/open/products/sync", payload={"products": products})

    def change_listing(self, external_ids: list[str], *, listed: bool) -> dict:
        """批量上架 / 下架；externalIds 为空时拒绝，避免误操作全量商品。"""
        ids = [str(item).strip() for item in external_ids if str(item).strip()]
        if not ids:
            raise MiniProgramOpenError("请提供待操作商品的 externalIds")
        if len(ids) > 100:
            raise MiniProgramOpenError("单次最多处理 100 件商品")
        path = "/open/products/listing" if listed else "/open/products/delisting"
        return self._request("POST", path, payload={"externalIds": ids})

    def list_orders(self, **params: Any) -> dict:
        return self._request("GET", "/open/orders", params=params)

    def get_order(self, order_id: str) -> dict:
        return self._request("GET", f"/open/orders/{urllib.parse.quote(order_id, safe='')}")


class MiniProgramAdapter(PlatformAdapter):
    """wechat_mp 平台适配器：把上架 / 下架 / 订单拉取映射到小程序开放接口。"""

    code = "wechat_mp"

    def __init__(self, client: MiniProgramOpenClient | None = None) -> None:
        super().__init__(self.code)
        self._client = client

    @property
    def client(self) -> MiniProgramOpenClient:
        # 惰性初始化：配置在应用上下文内读取，避免模块导入期依赖 Flask app
        if self._client is None:
            self._client = MiniProgramOpenClient.from_config()
        return self._client

    def client_for(self, account=None) -> MiniProgramOpenClient:
        """有店铺账号时使用店铺级凭据（加密存储），否则回落到全局配置。"""
        if account is not None:
            return MiniProgramOpenClient.from_account(account)
        return self.client

    def _ok(
        self,
        message: str,
        *,
        remote_status: str = "unknown",
        external_id: str | None = None,
        data: Any = None,
    ) -> dict:
        return {
            "success": True,
            "remote_status": remote_status,
            "platform_code": self.code,
            "message": message,
            "external_id": external_id,
            "request_id": None,
            "retryable": False,
            "data": data,
        }

    def _fail(self, exc: Exception, *, action: str) -> dict:
        if isinstance(exc, MiniProgramOpenError):
            message, retryable = exc.message, exc.retryable
        else:
            message, retryable = str(exc) or f"{action} 失败", False
        return {
            "success": False,
            "remote_status": "unknown",
            "platform_code": self.code,
            "message": message,
            "external_id": None,
            "request_id": None,
            "retryable": retryable,
            "data": None,
        }

    # ---- 连接 / 授权 ----

    def authorize(self, account) -> dict:
        """令牌自检：传入店铺账号时校验该店铺凭据，否则校验全局配置令牌。"""
        try:
            profile = self.client_for(account).profile()
        except Exception as exc:  # noqa: BLE001 - 统一转为明确失败
            return self._fail(exc, action="authorize")
        scopes = profile.get("scopes") if isinstance(profile, dict) else None
        labels = "、".join(str(item.get("label") or item.get("key")) for item in scopes or [])
        return self._ok(f"连接正常（权限：{labels or '未授予'}）", data=profile)

    # ---- 商品 ----

    def get_products(self, account, **kwargs) -> dict:
        try:
            return self._ok("商品查询成功", data=self.client_for(account).list_products(**kwargs))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_products")

    def publish_product(self, account, payload) -> dict:
        """payload 支持 {"products": [...]} / {"items": [...]} / 单个商品对象（需 externalId）。"""
        items = payload.get("products") or payload.get("items") if isinstance(payload, dict) else None
        if not items and isinstance(payload, dict) and payload.get("externalId"):
            items = [payload]
        if not isinstance(items, list):
            return self._fail(RuntimeError("payload 需包含 products 列表或带 externalId 的商品对象"), action="publish_product")
        try:
            client = self.client_for(account)
            items = [self._map_catalog_fields(client, item) for item in items]
            summary = client.sync_products(items)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="publish_product")
        failed = [row for row in summary.get("results") or [] if not row.get("ok")]
        if failed:
            first = failed[0]
            return self._fail(
                MiniProgramOpenError(str(first.get("message") or "部分商品同步失败")), action="publish_product"
            )
        statuses = {str(row.get("status") or "") for row in summary.get("results") or []}
        remote_status = "listed" if statuses == {"listed"} else "unknown"
        return self._ok(
            f"同步完成：新建 {summary.get('created', 0)}，更新 {summary.get('updated', 0)}，"
            f"未变化 {summary.get('unchanged', 0)}",
            remote_status=remote_status,
            external_id=next((str(row.get("externalId")) for row in summary.get("results") or [] if row.get("externalId")), None),
            data=summary,
        )

    @staticmethod
    def _map_catalog_fields(client: MiniProgramOpenClient, item: dict) -> dict:
        """把品牌 / 类目名称解析成小程序本店 ID；对不上时保留名称，交给远端校验。"""
        if not isinstance(item, dict):
            return item
        mapped = dict(item)
        brand_key = item.get("brandName") or item.get("brand")
        category_key = item.get("categoryName") or item.get("categoryLabel") or item.get("category")
        if not brand_key and not category_key:
            return mapped
        brands, categories = _safe_catalog_indexes(client)
        brand_id = next(
            (brands[key] for key in _name_variants(brand_key) if brands.get(key)), None
        ) if brand_key else None
        if brand_id:
            mapped["brandId"] = brand_id
        # 采购单手动选择的小程序类目（显式 categoryId）优先，不被名称匹配覆盖
        if not str(item.get("categoryId") or "").strip():
            category_id = next(
                (categories[key] for key in _name_variants(category_key) if categories.get(key)), None
            ) if category_key else None
            if category_id:
                mapped["categoryId"] = category_id
                mapped.pop("categoryName", None)
            elif "categoryName" in mapped:
                # 分类名对不上时移除 categoryName，避免远端按名称精确匹配直接失败
                mapped.pop("categoryName", None)
        return mapped

    def unpublish_product(self, account, payload) -> dict:
        ids = self._external_ids(payload)
        if not ids:
            return self._fail(RuntimeError("payload 需包含 externalIds / externalId"), action="unpublish_product")
        try:
            summary = self.client_for(account).change_listing(ids, listed=False)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="unpublish_product")
        return self._listing_result(summary, action="下架")

    def publish_listing(self, account, payload) -> dict:
        ids = self._external_ids(payload)
        if not ids:
            return self._fail(RuntimeError("payload 需包含 externalIds / externalId"), action="publish_listing")
        try:
            summary = self.client_for(account).change_listing(ids, listed=True)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="publish_listing")
        return self._listing_result(summary, action="上架")

    def _listing_result(self, summary: dict, *, action: str) -> dict:
        failed = [row for row in summary.get("results") or [] if not row.get("ok")]
        if failed:
            first = failed[0]
            return self._fail(MiniProgramOpenError(str(first.get("message") or f"{action}失败")), action=action)
        succeeded = int(summary.get("succeeded") or 0)
        changed = int(summary.get("changed") or 0)
        return self._ok(
            f"{action}完成：{succeeded} 件处理，{changed} 件状态变更",
            remote_status="delisted" if action == "下架" else "listed",
            data=summary,
        )

    def update_product(self, account, payload) -> dict:
        """修改小程序商品信息：按 externalId 幂等更新，省略 status 以保留原上下架状态。"""
        if not isinstance(payload, dict) or not str(payload.get("externalId") or "").strip():
            return self._fail(RuntimeError("payload 需包含 externalId"), action="update_product")
        item = dict(payload)
        # 修改信息不改变上下架状态：省略 status，由小程序保留原状态
        item.pop("status", None)
        try:
            client = self.client_for(account)
            item = self._map_catalog_fields(client, item)
            summary = client.sync_products([item])
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="update_product")
        rows = [row for row in summary.get("results") or [] if isinstance(row, dict)]
        failed = [row for row in rows if not row.get("ok")]
        if failed:
            return self._fail(
                MiniProgramOpenError(str(failed[0].get("message") or "修改商品信息失败")), action="update_product"
            )
        row = rows[0] if rows else {}
        review = str(row.get("reviewStatus") or "").strip().lower()
        status = str(row.get("status") or "").strip().lower()
        if review == "pending":
            remote_status = "publishing"
        elif review == "rejected":
            remote_status = "failed"
        elif status == "listed":
            remote_status = "listed"
        elif status in ("unlisted", "delisted"):
            remote_status = "inactive"
        else:
            remote_status = "unknown"
        return self._ok(
            str(row.get("message") or "").strip() or "小程序商品信息已更新",
            remote_status=remote_status,
            external_id=str(item.get("externalId") or ""),
            data=summary,
        )

    def update_stock(self, account, payload) -> dict:
        return self._sync_single(account, payload, "stock", "库存更新")

    def update_price(self, account, payload) -> dict:
        return self._sync_single(account, payload, "price", "价格更新")

    def _sync_single(self, account, payload, field: str, action: str) -> dict:
        if not isinstance(payload, dict) or not payload.get("externalId"):
            return self._fail(RuntimeError("payload 需包含 externalId"), action=action)
        if field not in payload:
            return self._fail(RuntimeError(f"payload 需包含 {field}"), action=action)
        item: dict[str, Any] = {"externalId": str(payload["externalId"]), field: payload[field]}
        if field == "price":
            # 本系统价格单位元，小程序开放接口要求分
            try:
                item[field] = int(
                    (Decimal(str(payload[field])) * 100).to_integral_value(rounding=ROUND_HALF_UP)
                )
            except (ArithmeticError, ValueError):
                return self._fail(RuntimeError("price 需为数字（单位元）"), action=action)
        try:
            summary = self.client_for(account).sync_products([item])
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action=action)
        failed = [row for row in summary.get("results") or [] if not row.get("ok")]
        if failed:
            return self._fail(MiniProgramOpenError(str(failed[0].get("message") or f"{action}失败")), action=action)
        return self._ok(f"{action}成功", data=summary)

    @staticmethod
    def _external_ids(payload) -> list[str]:
        if not isinstance(payload, dict):
            return []
        raw = payload.get("externalIds")
        if raw is None and payload.get("externalId") is not None:
            raw = [payload.get("externalId")]
        if raw is None and payload.get("ids") is not None:
            raw = payload.get("ids")
        if not isinstance(raw, list):
            return []
        return [str(item).strip() for item in raw if str(item).strip()]

    # ---- 状态核对 ----

    def get_product_status(self, account, external_listing_id) -> dict:
        """按 externalId 查询商品，映射为在售 / 下架 / 待审核 / 审核未通过。"""
        external = str(external_listing_id or "").strip()
        if not external:
            return self._fail(RuntimeError("缺少小程序商品编号"), action="get_product_status")
        try:
            data = self.client_for(account).list_products(externalId=external, pageSize=20)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_product_status")
        rows = data.get("list") if isinstance(data, dict) else None
        product = next(
            (row for row in rows or [] if str(row.get("externalId") or "").strip() == external),
            None,
        )
        if product is None:
            return self._fail(
                MiniProgramOpenError(f"小程序未找到商品：{external}"), action="get_product_status"
            )
        remote_status = _remote_status_from_product(product)
        label = {
            "active": "在售",
            "inactive": "已下架",
            "failed": "审核未通过",
            "publishing": "待审核",
        }.get(remote_status, "未知")
        return self._ok(
            f"小程序商品状态：{product.get('status') or 'unknown'}（{label}）",
            remote_status=remote_status,
            external_id=external,
            data=product,
        )

    # ---- 订单 ----

    def get_orders(self, account, **kwargs) -> dict:
        try:
            return self._ok("订单拉取成功", data=self.client_for(account).list_orders(**kwargs))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_orders")

    def get_order_detail(self, account, external_order_id) -> dict:
        try:
            return self._ok("订单详情拉取成功", data=self.client_for(account).get_order(str(external_order_id)))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc, action="get_order_detail")
