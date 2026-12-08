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
_ADMIN = _SETTINGS.get("admin") or {}

_REDIS_URL = str(_REDIS.get("url", "redis://127.0.0.1:6379/0"))


class Config:
    SECRET_KEY = str(_APP.get("secret_key", "dev-change-me"))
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
    PRODUCT_MEDIA_ROOT = str(_APP.get("product_media_root") or BACKEND_ROOT / "media" / "product-images")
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
        for origin in (_CORS.get("origins") or ["http://localhost:3000"])
        if str(origin).strip()
    ]
    ADMIN_USERNAME = str(_ADMIN.get("username", "admin"))
    ADMIN_INITIAL_PASSWORD = str(_ADMIN.get("initial_password", "Admin@123456"))