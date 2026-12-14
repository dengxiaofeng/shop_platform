from datetime import timedelta
from pathlib import Path

from app.settings import BACKEND_ROOT, database_uri, load_settings

_SETTINGS = load_settings()
_APP = _SETTINGS.get("app") or {}
_JWT = _SETTINGS.get("jwt") or {}
_REDIS = _SETTINGS.get("redis") or {}
_CELERY = _SETTINGS.get("celery") or {}
_S3 = _SETTINGS.get("s3") or {}
_CORS = _SETTINGS.get("cors") or {}
_PRODUCT_MEDIA = _SETTINGS.get("product_media") or {}
_COS_MEDIA = _PRODUCT_MEDIA.get("cos") if isinstance(_PRODUCT_MEDIA.get("cos"), dict) else {}
_ADMIN = _SETTINGS.get("admin") or {}
_MINIPROGRAM = _SETTINGS.get("miniprogram") or {}
_FEN95 = _SETTINGS.get("fen95") or {}
_EBAY = _SETTINGS.get("ebay") or {}

_REDIS_URL = str(_REDIS.get("url", "redis://127.0.0.1:6379/0"))


class Config:
    SECRET_KEY = str(_APP.get("secret_key", "dev-change-me"))
    # 店铺凭据加密专用；未配置时与 secret_key 相同（勿在已有凭据后随意更换）
    CREDENTIALS_KEY = str(_APP.get("credentials_key") or _APP.get("secret_key", "dev-change-me"))
    SQLALCHEMY_DATABASE_URI = database_uri(_SETTINGS)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }
    JWT_SECRET_KEY = str(_JWT.get("secret_key", "dev-jwt-change-me"))
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(_JWT.get("access_token_minutes", 30))
    )
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=int(_JWT.get("refresh_token_days", 7)))
    REDIS_URL = _REDIS_URL
    CELERY_BROKER_URL = str(_CELERY.get("broker_url", _REDIS_URL))
    CELERY_RESULT_BACKEND = str(
        _CELERY.get("result_backend", "redis://127.0.0.1:6379/1")
    )
    PRODUCT_MEDIA_ROOT = str(
        _PRODUCT_MEDIA.get("local_root") or _APP.get("product_media_root") or BACKEND_ROOT / "media" / "product-images"
    )
    _pm_driver = str(_PRODUCT_MEDIA.get("driver") or "local").strip().lower()
    PRODUCT_MEDIA_DRIVER = _pm_driver if _pm_driver in {"local", "cos", "minio", "both"} else "local"
    PRODUCT_MEDIA = _PRODUCT_MEDIA
    COS_SECRET_ID = str(_COS_MEDIA.get("secret_id", "")).strip()
    COS_SECRET_KEY = str(_COS_MEDIA.get("secret_key", "")).strip()
    COS_BUCKET = str(_COS_MEDIA.get("bucket", "")).strip()
    COS_REGION = str(_COS_MEDIA.get("region", "")).strip()
    BRAND_MEDIA_ROOT = str(_APP.get("brand_media_root") or BACKEND_ROOT / "media" / "brand-logos")
    RECOGNITION_MEDIA_ROOT = str(
        _APP.get("recognition_media_root") or BACKEND_ROOT / "media" / "recognition"
    )
    S3_ENDPOINT = str(_S3.get("endpoint", "http://127.0.0.1:9000"))
    S3_ACCESS_KEY = str(_S3.get("access_key", "minioadmin"))
    S3_SECRET_KEY = str(_S3.get("secret_key", "minioadmin"))
    S3_BUCKET = str(_S3.get("bucket", "shop-platform"))
    S3_REGION = str(_S3.get("region", "us-east-1"))
    CORS_ORIGINS = [
        str(origin).strip()
        for origin in (
            _CORS.get("origins")
            or [
                "http://localhost:3000",
                "http://localhost:3001",
                "http://127.0.0.1:3000",
                "http://127.0.0.1:3001",
            ]
        )
        if str(origin).strip()
    ]
    ADMIN_USERNAME = str(_ADMIN.get("username", "admin"))
    ADMIN_INITIAL_PASSWORD = str(_ADMIN.get("initial_password", "Admin@123456"))
    # 小程序商城开放接口（PAT 鉴权，调用方为本系统）
    MINIPROGRAM_BASE_URL = str(_MINIPROGRAM.get("base_url", "")).strip()
    MINIPROGRAM_TOKEN = str(_MINIPROGRAM.get("token", "")).strip()
    MINIPROGRAM_TIMEOUT = float(_MINIPROGRAM.get("timeout", 10))
    # 小程序事件回调：验签密钥优先取店铺凭据，缺省回落到 webhook_secret
    MINIPROGRAM_WEBHOOK_VERIFY = bool(_MINIPROGRAM.get("webhook_verify", True))
    MINIPROGRAM_WEBHOOK_SECRET = str(_MINIPROGRAM.get("webhook_secret", "")).strip()
    MINIPROGRAM_WEBHOOK_TIMESTAMP_SKEW = int(_MINIPROGRAM.get("webhook_timestamp_skew", 600))
    # 95分商家挂售开放平台（ERP 签名鉴权）
    FEN95_BASE_URL = str(_FEN95.get("base_url", "")).strip()
    FEN95_ERP_SECRET = str(_FEN95.get("erp_secret", "")).strip()
    FEN95_ERP_HEADER_NAME = str(_FEN95.get("erp_header_name", "")).strip()
    FEN95_TIMEOUT = float(_FEN95.get("timeout", 15))
    FEN95_WEBHOOK_VERIFY = bool(_FEN95.get("webhook_verify", True))
    FEN95_WEBHOOK_TIMESTAMP_SKEW = int(_FEN95.get("webhook_timestamp_skew", 600))
    # eBay Developer Program（Sandbox / Production）
    EBAY_APP_ID = str(_EBAY.get("app_id", "")).strip()
    EBAY_DEV_ID = str(_EBAY.get("dev_id", "")).strip()
    EBAY_CERT_ID = str(_EBAY.get("cert_id", "")).strip()
    EBAY_ENVIRONMENT = str(_EBAY.get("environment", "sandbox")).strip().lower() or "sandbox"
    EBAY_RU_NAME = str(_EBAY.get("ru_name", "")).strip()
    EBAY_OAUTH_SCOPE = str(_EBAY.get("oauth_scope", "https://api.ebay.com/oauth/api_scope")).strip()
    EBAY_TIMEOUT = float(_EBAY.get("timeout", 15))
    EBAY_LISTING_DEFAULTS = {
        key: value
        for key, value in {
            "category_id": str(_EBAY.get("category_id", "")).strip(),
            "fulfillment_policy_id": str(_EBAY.get("fulfillment_policy_id", "")).strip(),
            "payment_policy_id": str(_EBAY.get("payment_policy_id", "")).strip(),
            "return_policy_id": str(_EBAY.get("return_policy_id", "")).strip(),
            "marketplace_id": str(_EBAY.get("marketplace_id", "")).strip(),
            "merchant_location_key": str(_EBAY.get("merchant_location_key", "")).strip(),
            "condition": str(_EBAY.get("condition", "")).strip(),
        }.items()
        if value
    }
    _ebay_location = _EBAY.get("inventory_location")
    EBAY_INVENTORY_LOCATION = _ebay_location if isinstance(_ebay_location, dict) else None
    _cors = [str(origin).strip() for origin in (_SETTINGS.get("cors") or {}).get("origins") or [] if str(origin).strip()]
    EBAY_OAUTH_SUCCESS_URL = str(_EBAY.get("oauth_success_redirect") or (_cors[0] if _cors else "http://localhost:3000")).rstrip("/")
    _TUNNEL = _SETTINGS.get("cloudflare_tunnel") or {}
    PUBLIC_API_BASE_URL = str(_TUNNEL.get("public_api_url") or _APP.get("public_api_url") or "").strip().rstrip("/")