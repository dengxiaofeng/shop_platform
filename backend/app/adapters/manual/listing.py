"""人工同步平台：接受挂售稿并标记为待远端核对。"""

from __future__ import annotations

from uuid import uuid4

from app.adapters.base import PlatformAdapter


class ManualListingAdapter(PlatformAdapter):
    """红布林等尚未接入自动发布的平台。"""

    code = "manual_listing"

    def publish_product(self, account, payload):
        payload = payload or {}
        external_id = str(payload.get("sku") or payload.get("externalId") or "").strip() or f"draft-{uuid4().hex[:12]}"
        return {
            "success": True,
            "remote_status": "pending",
            "platform_code": getattr(self, "code", "manual"),
            "external_id": external_id,
            "message": "挂售稿已保存，待平台同步",
            "request_id": None,
            "retryable": False,
        }


class HongbulinAdapter(ManualListingAdapter):
    code = "hongbulin"