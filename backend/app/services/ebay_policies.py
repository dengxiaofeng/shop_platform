"""eBay 店铺刊登政策：拉取 Account API 并与本地 config 核对。"""

from __future__ import annotations

from typing import Any

from flask import current_app, has_app_context

from app.adapters.ebay import _marketplace_id
from app.adapters.ebay_open import EbayOpenClient, EbayOpenError
from app.common.credentials import decrypt_credentials
from app.models.entities import PlatformAccount

EBAY_LISTING_CONFIG_KEYS = (
    "category_id",
    "fulfillment_policy_id",
    "payment_policy_id",
    "return_policy_id",
    "fulfillment_policy_name",
    "payment_policy_name",
    "return_policy_name",
    "marketplace_id",
    "merchant_location_key",
    "condition",
)

_POLICY_NAME_KEYS = {
    "fulfillment_policy_id": "fulfillment_policy_name",
    "payment_policy_id": "payment_policy_name",
    "return_policy_id": "return_policy_name",
}

_POLICY_LIST_BUCKETS = {
    "fulfillment_policy_id": "fulfillment",
    "payment_policy_id": "payment",
    "return_policy_id": "return",
}

_CATALOG_LIST_KEYS = {
    "payment": ("paymentPolicies", "paymentPolicyId"),
    "fulfillment": ("fulfillmentPolicies", "fulfillmentPolicyId"),
    "return": ("returnPolicies", "returnPolicyId"),
}

_POLICY_FIELDS = (
    ("fulfillment_policy_id", "fulfillment", "配送（运费）政策"),
    ("payment_policy_id", "payment", "付款政策"),
    ("return_policy_id", "return", "退货政策"),
)


class EbayPolicyError(Exception):
    pass


def fetch_remote_ebay_policy_lists(
    client: EbayOpenClient, access_token: str, marketplace_id: str
) -> dict[str, list[dict[str, str]]]:
    """GET payment / fulfillment / return 三类 Business Policy 列表。"""
    return {
        "fulfillment": client.list_fulfillment_policies(access_token, marketplace_id),
        "payment": client.list_payment_policies(access_token, marketplace_id),
        "return": client.list_return_policies(access_token, marketplace_id),
    }


def policy_catalog_payload(lists: dict[str, list[dict[str, str]]]) -> dict[str, list[dict[str, str]]]:
    """与 eBay Account API 列表响应一致的结构（仅 name + policyId）。"""
    catalog: dict[str, list[dict[str, str]]] = {}
    for bucket, (list_key, id_key) in _CATALOG_LIST_KEYS.items():
        catalog[list_key] = [
            {id_key: row["id"], "name": row["name"]} for row in lists.get(bucket, []) if row.get("id")
        ]
    return catalog


def sync_config_from_remote_policy_lists(
    config: dict[str, Any], lists: dict[str, list[dict[str, str]]]
) -> dict[str, Any]:
    """用 GET 列表核对本地 ID，并写入 policy 名称。"""
    merged = dict(config or {})
    for id_key, name_key in _POLICY_NAME_KEYS.items():
        bucket = _POLICY_LIST_BUCKETS[id_key]
        rows = lists.get(bucket) or []
        by_id = {row["id"]: row for row in rows}
        policy_id = str(merged.get(id_key) or "").strip()
        if policy_id and policy_id in by_id:
            merged[id_key] = policy_id
            merged[name_key] = by_id[policy_id]["name"]
            continue
        if policy_id and rows:
            merged.pop(name_key, None)
            continue
        if not policy_id and rows:
            preferred = next((row for row in rows if row["name"].startswith("Sandbox")), rows[0])
            merged[id_key] = preferred["id"]
            merged[name_key] = preferred["name"]
    return merged


def _policy_id_from_create(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = str(payload.get(key) or "").strip()
        if value:
            return value
    return ""


def sandbox_business_policy_templates(marketplace_id: str = "EBAY_US") -> dict[str, dict[str, Any]]:
    category_types = [{"name": "ALL_EXCLUDING_MOTORS_VEHICLES"}]
    return {
        "payment": {
            "name": "Sandbox Payment Policy",
            "description": "Default sandbox payment policy",
            "marketplaceId": marketplace_id,
            "categoryTypes": category_types,
        },
        "fulfillment": {
            "name": "Sandbox Shipping Policy",
            "description": "Default sandbox shipping policy",
            "marketplaceId": marketplace_id,
            "categoryTypes": category_types,
            "handlingTime": {"value": 1, "unit": "DAY"},
            "shippingOptions": [
                {
                    "optionType": "DOMESTIC",
                    "costType": "FLAT_RATE",
                    "shippingServices": [
                        {
                            "shippingServiceCode": "USPSPriority",
                            "shippingCost": {"value": "8.99", "currency": "USD"},
                            "additionalShippingCost": {"value": "0.00", "currency": "USD"},
                            "freeShipping": False,
                        }
                    ],
                }
            ],
        },
        "return": {
            "name": "Sandbox Return Policy",
            "description": "Default sandbox return policy",
            "marketplaceId": marketplace_id,
            "categoryTypes": category_types,
            "returnsAccepted": True,
            "returnPeriod": {"value": 30, "unit": "DAY"},
            "returnShippingCostPayer": "BUYER",
        },
    }


def ensure_selling_policy_management(client: EbayOpenClient, access_token: str) -> dict[str, Any]:
    """加入 SELLING_POLICY_MANAGEMENT（创建 Business Policy 的前置条件）。"""
    program = "SELLING_POLICY_MANAGEMENT"
    opted = client.get_opted_in_programs(access_token)
    if program in opted:
        return {"opted_in": True, "already_enrolled": True, "programs": opted}
    client.opt_in_to_program(access_token, program)
    opted_after = client.get_opted_in_programs(access_token)
    return {
        "opted_in": program in opted_after,
        "already_enrolled": False,
        "programs": opted_after,
        "note": "eBay 处理 opt-in 可能需要数分钟至 24 小时；若仍 20403 请稍后再试",
    }


def bootstrap_ebay_business_policies(account: PlatformAccount, *, persist: bool = True) -> dict[str, Any]:
    """沙箱/生产：若账号尚无 Business Policy，则创建并写入店铺 config。"""
    from app.extensions import db

    if account.credentials_ciphertext is None:
        raise EbayPolicyError("店铺未保存凭据")

    creds = decrypt_credentials(account.credentials_ciphertext) or {}
    refresh_token = str(creds.get("user_refresh_token") or "").strip()
    if not refresh_token:
        raise EbayPolicyError("需要先完成卖家 OAuth 授权")

    config = dict(account.config or {}) if isinstance(account.config, dict) else {}
    marketplace_id = _marketplace_id(account, config.get("marketplace_id"))
    client = EbayOpenClient.from_account(account)
    access_token = client.user_access_token(refresh_token)
    templates = sandbox_business_policy_templates(marketplace_id)

    created: dict[str, Any] = {"marketplace_id": marketplace_id, "policies": {}}
    created["program"] = ensure_selling_policy_management(client, access_token)
    mapping = {
        "payment_policy_id": ("payment", client.list_payment_policies, client.create_payment_policy, "paymentPolicyId"),
        "fulfillment_policy_id": (
            "fulfillment",
            client.list_fulfillment_policies,
            client.create_fulfillment_policy,
            "fulfillmentPolicyId",
        ),
        "return_policy_id": ("return", client.list_return_policies, client.create_return_policy, "returnPolicyId"),
    }

    for config_key, (kind, list_fn, create_fn, id_field) in mapping.items():
        existing_id = str(config.get(config_key) or "").strip()
        try:
            rows = list_fn(access_token, marketplace_id)
        except EbayOpenError:
            rows = []
        chosen = None
        if existing_id and any(row["id"] == existing_id for row in rows):
            chosen = next(row for row in rows if row["id"] == existing_id)
        elif rows:
            preferred = next((row for row in rows if row["name"].startswith("Sandbox")), rows[0])
            chosen = preferred
        else:
            try:
                payload = create_fn(access_token, templates[kind])
                policy_id = _policy_id_from_create(payload, id_field)
                if not policy_id:
                    raise EbayPolicyError(f"创建 {kind} 政策未返回 ID")
                chosen = {"id": policy_id, "name": templates[kind]["name"]}
                created["policies"][kind] = {"created": True, **chosen}
            except EbayOpenError as exc:
                try:
                    rows = list_fn(access_token, marketplace_id)
                except EbayOpenError:
                    rows = []
                if rows:
                    chosen = rows[0]
                    created["policies"][kind] = {"created": False, "recovered_after_error": str(exc), **chosen}
                else:
                    raise EbayPolicyError(f"创建 {kind} 政策失败：{exc}") from exc
        if chosen is None:
            raise EbayPolicyError(f"无法获取 {kind} 政策")
        config[config_key] = chosen["id"]
        if kind not in created["policies"]:
            created["policies"][kind] = {"created": False, **chosen}

    remote_lists = fetch_remote_ebay_policy_lists(client, access_token, marketplace_id)
    config = sync_config_from_remote_policy_lists(config, remote_lists)
    created["policy_catalog"] = policy_catalog_payload(remote_lists)
    for config_key, (kind, _list_fn, _create_fn, _id_field) in mapping.items():
        policy_id = str(config.get(config_key) or "").strip()
        name_key = _POLICY_NAME_KEYS[config_key]
        policy_name = str(config.get(name_key) or "").strip()
        if policy_id:
            row = {"id": policy_id, "name": policy_name or policy_id}
            if kind in created["policies"]:
                created["policies"][kind] = {**created["policies"][kind], **row}
            else:
                created["policies"][kind] = {"created": False, **row}

    if persist:
        account.config = {key: value for key, value in config.items() if value not in (None, "")}
        db.session.commit()

    created["config"] = {
        "payment_policy_id": config.get("payment_policy_id"),
        "fulfillment_policy_id": config.get("fulfillment_policy_id"),
        "return_policy_id": config.get("return_policy_id"),
        "payment_policy_name": config.get("payment_policy_name"),
        "fulfillment_policy_name": config.get("fulfillment_policy_name"),
        "return_policy_name": config.get("return_policy_name"),
    }
    return created


def empty_ebay_listing_setup(*, message: str, marketplace_id: str = "EBAY_US", user_authorized: bool = False) -> dict[str, Any]:
    checks: dict[str, dict[str, Any]] = {}
    for config_key, _policy_key, label in _POLICY_FIELDS:
        checks[config_key] = {
            "label": label,
            "configured": False,
            "valid": False,
            "name": None,
            "policy_id": None,
        }
    checks["category_id"] = {
        "label": "刊登类目",
        "configured": False,
        "valid": False,
        "name": None,
        "policy_id": None,
    }
    return {
        "marketplace_id": marketplace_id,
        "user_authorized": user_authorized,
        "configured": {key: "" for key in EBAY_LISTING_CONFIG_KEYS},
        "checks": checks,
        "policies": {"fulfillment": [], "payment": [], "return": []},
        "fetch_error": message,
        "ready_for_listing": False,
    }


def _config_value(config: dict[str, Any], key: str) -> str:
    value = config.get(key) if isinstance(config, dict) else None
    if value not in (None, ""):
        return str(value).strip()
    if has_app_context():
        defaults = current_app.config.get("EBAY_LISTING_DEFAULTS")
        if isinstance(defaults, dict) and defaults.get(key) not in (None, ""):
            return str(defaults.get(key)).strip()
    return ""


def merge_ebay_listing_config(config: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    merged = dict(config or {})
    for key in EBAY_LISTING_CONFIG_KEYS:
        if key not in body:
            continue
        value = str(body.get(key) or "").strip()
        if value:
            merged[key] = value
        else:
            merged.pop(key, None)
    return merged


def configured_ebay_listing_fields(account: PlatformAccount) -> dict[str, str]:
    config = account.config if isinstance(account.config, dict) else {}
    return {key: _config_value(config, key) for key in EBAY_LISTING_CONFIG_KEYS}


def detect_ebay_listing_setup(account: PlatformAccount, *, persist: bool = False) -> dict[str, Any]:
    try:
        return inspect_ebay_listing_setup(account, persist=persist)
    except Exception as exc:  # noqa: BLE001
        return empty_ebay_listing_setup(message=str(exc))


def verify_ebay_listing_policies(account: PlatformAccount, *, persist: bool = True) -> dict[str, Any]:
    """POST 检测：GET 三类政策列表，核对 ID 并可选写入店铺 config（含名称）。"""
    return inspect_ebay_listing_setup(account, persist=persist)


def _listing_setup_payload(
    *,
    configured: dict[str, str],
    marketplace_id: str,
    refresh_token: str,
    policies: dict[str, list[dict[str, str]]],
    fetch_error: str | None,
    config_for_names: dict[str, Any] | None = None,
) -> dict[str, Any]:
    config_for_names = config_for_names or {}
    checks: dict[str, dict[str, Any]] = {}
    for config_key, _policy_key, label in _POLICY_FIELDS:
        policy_id = configured.get(config_key, "")
        name_key = _POLICY_NAME_KEYS[config_key]
        bucket_key = _POLICY_LIST_BUCKETS[config_key]
        bucket = {
            "label": label,
            "configured": bool(policy_id),
            "valid": None,
            "name": None,
            "policy_id": policy_id or None,
        }
        checks[config_key] = bucket
        if not policy_id:
            bucket["valid"] = False
            continue
        rows = policies.get(bucket_key, [])
        id_to_name = {row["id"]: row["name"] for row in rows}
        if id_to_name:
            bucket["valid"] = policy_id in id_to_name
            bucket["name"] = id_to_name.get(policy_id)
        elif fetch_error:
            stored_name = str(config_for_names.get(name_key) or _config_value(config_for_names, name_key) or "").strip()
            if stored_name:
                bucket["valid"] = True
                bucket["name"] = stored_name
            else:
                bucket["valid"] = False
        else:
            bucket["valid"] = False

    category_id = configured.get("category_id", "")
    checks["category_id"] = {
        "label": "刊登类目",
        "configured": bool(category_id),
        "valid": bool(category_id),
        "name": category_id or None,
        "policy_id": category_id or None,
    }

    policy_configured = all(checks[key]["configured"] for key, _, _ in _POLICY_FIELDS)
    category_ready = bool(category_id)
    if fetch_error is None and refresh_token:
        policies_valid = all(checks[key]["valid"] is True for key, _, _ in _POLICY_FIELDS)
        ready = policy_configured and category_ready and policies_valid
    else:
        ready = policy_configured and category_ready

    return {
        "marketplace_id": marketplace_id,
        "user_authorized": bool(refresh_token),
        "configured": configured,
        "checks": checks,
        "policies": policies,
        "fetch_error": fetch_error,
        "ready_for_listing": ready,
        "policy_catalog": policy_catalog_payload(policies),
    }


def inspect_ebay_listing_setup(account: PlatformAccount, *, persist: bool = False) -> dict[str, Any]:
    config = account.config if isinstance(account.config, dict) else {}
    configured = configured_ebay_listing_fields(account)
    marketplace_id = _marketplace_id(account, configured.get("marketplace_id"))

    refresh_token = ""
    if account.credentials_ciphertext:
        creds = decrypt_credentials(account.credentials_ciphertext) or {}
        refresh_token = str(creds.get("user_refresh_token") or "").strip()

    policies: dict[str, list[dict[str, str]]] = {"fulfillment": [], "payment": [], "return": []}
    fetch_error: str | None = None
    raw_config = dict(config)

    if not refresh_token:
        fetch_error = "需要先完成卖家 OAuth 授权，才能从 eBay 拉取政策列表"
    else:
        try:
            client = EbayOpenClient.from_account(account)
            access_token = client.user_access_token(refresh_token)
            policies = fetch_remote_ebay_policy_lists(client, access_token, marketplace_id)
            raw_config = sync_config_from_remote_policy_lists(raw_config, policies)
            configured = {key: _config_value(raw_config, key) for key in EBAY_LISTING_CONFIG_KEYS}
            if persist:
                from app.extensions import db

                account.config = {key: value for key, value in raw_config.items() if value not in (None, "")}
                db.session.commit()
                configured = configured_ebay_listing_fields(account)
        except EbayOpenError as exc:
            fetch_error = str(exc)
        except Exception as exc:  # noqa: BLE001
            fetch_error = str(exc)

    return _listing_setup_payload(
        configured=configured,
        marketplace_id=marketplace_id,
        refresh_token=refresh_token,
        policies=policies,
        fetch_error=fetch_error,
        config_for_names=raw_config,
    )