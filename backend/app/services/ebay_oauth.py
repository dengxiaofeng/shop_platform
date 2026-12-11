"""eBay 卖家 OAuth 换票与店铺凭据写入。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.adapters.ebay import EbayOpenClient, EbayOpenError
from app.common.credentials import decrypt_credentials, encrypt_credentials
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import Platform, PlatformAccount


class EbayOAuthError(Exception):
    pass


def _ebay_account_query(account_id: int | None = None):
    stmt = (
        select(PlatformAccount)
        .join(Platform, Platform.id == PlatformAccount.platform_id)
        .where(Platform.code == "ebay", PlatformAccount.status == "enabled")
    )
    if account_id is not None:
        stmt = stmt.where(PlatformAccount.id == account_id)
    return stmt.order_by(PlatformAccount.id)


def find_ebay_account_by_oauth_state(state: str) -> PlatformAccount | None:
    state = (state or "").strip()
    if not state:
        return None
    rows = db.session.scalars(_ebay_account_query()).all()
    for account in rows:
        config = account.config if isinstance(account.config, dict) else {}
        if str(config.get("oauth_state") or "") == state:
            return account
    return None


def complete_ebay_user_oauth(
    *,
    code: str,
    state: str = "",
    account_id: int | None = None,
) -> dict[str, Any]:
    code = (code or "").strip()
    if not code:
        raise EbayOAuthError("code 必填")
    account = None
    if account_id is not None:
        account = db.session.scalar(_ebay_account_query(account_id))
    elif state.strip():
        account = find_ebay_account_by_oauth_state(state)
    if account is None:
        account = db.session.scalar(_ebay_account_query())
    if account is None:
        raise EbayOAuthError("未找到 eBay 店铺")

    config = dict(account.config or {}) if isinstance(account.config, dict) else {}
    expected_state = str(config.get("oauth_state") or "")
    if expected_state and state.strip() and expected_state != state.strip():
        raise EbayOAuthError("state 不匹配，请重新获取授权链接")

    try:
        client = EbayOpenClient.from_account(account)
        token_payload = client.exchange_authorization_code(code)
    except EbayOpenError as exc:
        raise EbayOAuthError(str(exc)) from exc

    creds = dict(decrypt_credentials(account.credentials_ciphertext) or {}) if account.credentials_ciphertext else {}
    creds["user_refresh_token"] = str(token_payload.get("refresh_token") or "")
    if not creds["user_refresh_token"]:
        raise EbayOAuthError("eBay 未返回 refresh_token，请检查 OAuth Scope")
    # 卖家 token 与环境绑定，同步更新当前环境的凭据快照
    environment = str(config.get("environment") or "sandbox").strip().lower()
    snapshots = creds.get("environment_snapshots")
    snapshots = dict(snapshots) if isinstance(snapshots, dict) else {}
    snapshot = snapshots.get(environment)
    snapshot = dict(snapshot) if isinstance(snapshot, dict) else {}
    snapshot["user_refresh_token"] = creds["user_refresh_token"]
    snapshots[environment] = snapshot
    creds["environment_snapshots"] = snapshots

    account.credentials_ciphertext = encrypt_credentials(creds)
    expires_in = int(token_payload.get("expires_in") or 7200)
    account.token_expires_at = utcnow() + timedelta(seconds=expires_in)
    account.health_status = "healthy"
    config.pop("oauth_state", None)
    account.config = config
    db.session.commit()
    return {
        "account_id": account.id,
        "shop_name": account.shop_name,
        "user_authorized": True,
        "expires_in": expires_in,
        "token_expires_at": account.token_expires_at.isoformat() if account.token_expires_at else None,
    }