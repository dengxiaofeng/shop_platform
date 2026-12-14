"""商品图片：本地目录、腾讯云 COS 与 MinIO。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

from flask import Response, current_app, has_app_context, has_request_context, redirect, request, send_file

COS_OBJECT_KEY_PREFIX = "cos:"
MINIO_OBJECT_KEY_PREFIX = "minio:"
UPLOAD_OBJECT_DIR = "drafts"
_ALLOWED_DRIVERS = frozenset({"local", "cos", "minio", "both"})


@dataclass(frozen=True)
class StoredProductImage:
    object_key: str
    local_path: Path | None = None
    cos_key: str | None = None
    minio_key: str | None = None


def _settings_block() -> dict[str, Any]:
    if not has_app_context():
        return {}
    raw = current_app.config.get("PRODUCT_MEDIA") or {}
    return raw if isinstance(raw, dict) else {}


def _normalize_driver(value: object | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip().strip('"').strip("'").lower()
    return text if text in _ALLOWED_DRIVERS else None


def _driver_from_db() -> str | None:
    if not has_app_context():
        return None
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import SystemConfig

    row = db.session.scalar(select(SystemConfig).where(SystemConfig.config_key == "upload.product_storage"))
    if row is None:
        return None
    return _normalize_driver(row.config_value)


def _driver_from_config_file() -> str:
    driver = str(_settings_block().get("driver") or current_app.config.get("PRODUCT_MEDIA_DRIVER") or "local").strip().lower()
    return driver if driver in _ALLOWED_DRIVERS else "local"


def default_storage_driver() -> str:
    return resolve_storage_driver(_driver_from_db() or _driver_from_config_file())


def resolve_storage_driver(mode: str) -> str:
    normalized = _normalize_driver(mode) or "local"
    if normalized in enabled_storage_drivers():
        return normalized
    if normalized in ("cos", "both") and not _cos_configured():
        raise ValueError("系统已选择腾讯云 COS 存储，但 config.yml 中 product_media.cos 未配置或无效，请配置后重启后端")
    if normalized == "minio" and not _minio_configured():
        raise ValueError("系统已选择 MinIO 存储，但 config.yml 中 product_media.minio 未配置或无效，请配置后重启后端")
    if normalized != "local":
        raise ValueError(f"存储方式「{normalized}」当前不可用")
    return "local"


def enabled_storage_drivers() -> list[str]:
    block = _settings_block()
    raw = block.get("enabled_drivers")
    if isinstance(raw, list) and raw:
        drivers = [str(item).strip().lower() for item in raw if str(item).strip()]
        filtered = [item for item in drivers if item in _ALLOWED_DRIVERS]
        if filtered:
            return filtered
    drivers = ["local"]
    cos = block.get("cos") if isinstance(block.get("cos"), dict) else {}
    if _cos_configured(cos):
        drivers += ["cos", "both"]
    minio = block.get("minio") if isinstance(block.get("minio"), dict) else {}
    if _minio_configured(minio):
        drivers.append("minio")
    return drivers


def parse_storage_mode(value: object | None) -> str:
    normalized = _normalize_driver(value)
    if normalized is None:
        return default_storage_driver()
    return resolve_storage_driver(normalized)


def _cos_block() -> dict[str, Any]:
    block = _settings_block().get("cos")
    return block if isinstance(block, dict) else {}


def cos_is_configured() -> bool:
    return _cos_configured()


def _cos_configured(cos: dict[str, Any] | None = None) -> bool:
    block = cos if cos is not None else _cos_block()
    return bool(
        str(block.get("secret_id") or "").strip()
        and str(block.get("secret_key") or "").strip()
        and str(block.get("bucket") or "").strip()
        and str(block.get("region") or "").strip()
    )


def _minio_block() -> dict[str, Any]:
    block = _settings_block().get("minio")
    return block if isinstance(block, dict) else {}


def minio_is_configured() -> bool:
    return _minio_configured()


def _minio_configured(minio: dict[str, Any] | None = None) -> bool:
    block = minio if minio is not None else _minio_block()
    return bool(
        str(block.get("endpoint") or "").strip()
        and str(block.get("access_key") or "").strip()
        and str(block.get("secret_key") or "").strip()
        and str(block.get("bucket") or "").strip()
    )


def _minio_endpoint() -> str:
    return str(_minio_block().get("endpoint") or "").strip().rstrip("/")


def _minio_key_prefix() -> str:
    prefix = str(_minio_block().get("key_prefix") or "product-images/").strip()
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return prefix


def _key_prefix() -> str:
    prefix = str(_cos_block().get("key_prefix") or "product-images/").strip()
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return prefix


def _cos_endpoint() -> str | None:
    block = _cos_block()
    endpoint = str(block.get("endpoint") or "").strip()
    if endpoint:
        return endpoint.replace("https://", "").replace("http://", "").strip("/")
    region = str(block.get("region") or "").strip()
    if region:
        return f"cos.{region}.myqcloud.com"
    return None


def _cos_public_base() -> str:
    block = _cos_block()
    custom = str(block.get("public_base_url") or "").strip().rstrip("/")
    if custom:
        return custom
    bucket = str(block.get("bucket") or "").strip()
    endpoint = _cos_endpoint()
    if bucket and endpoint:
        return f"https://{bucket}.{endpoint}"
    region = str(block.get("region") or "").strip()
    if bucket and region:
        return f"https://{bucket}.cos.{region}.myqcloud.com"
    return ""


def _api_public_base() -> str:
    for origin in current_app.config.get("CORS_ORIGINS") or []:
        text = str(origin).strip().rstrip("/")
        if text and ":3001" in text:
            return text
    for origin in current_app.config.get("CORS_ORIGINS") or []:
        text = str(origin).strip().rstrip("/")
        if text and (":3000" in text or ":3001" in text):
            return text
    if has_request_context():
        forwarded_host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or "").strip()
        if forwarded_host and forwarded_host not in {"localhost", "127.0.0.1"}:
            scheme = (request.headers.get("X-Forwarded-Proto") or request.scheme or "http").split(",")[0].strip()
            return f"{scheme}://{forwarded_host}".rstrip("/")
    base = str(current_app.config.get("PUBLIC_API_BASE_URL") or "").strip().rstrip("/")
    if base:
        return base
    for origin in current_app.config.get("CORS_ORIGINS") or []:
        text = str(origin).strip().rstrip("/")
        if text:
            return text
    return ""


def is_cos_object_key(object_key: str) -> bool:
    return str(object_key or "").startswith(COS_OBJECT_KEY_PREFIX)


def is_minio_object_key(object_key: str) -> bool:
    return str(object_key or "").startswith(MINIO_OBJECT_KEY_PREFIX)


def local_relative_key(object_key: str) -> str:
    key = str(object_key or "")
    if key.startswith(COS_OBJECT_KEY_PREFIX):
        prefixed = key[len(COS_OBJECT_KEY_PREFIX) :]
        prefix = _key_prefix()
        if prefix and prefixed.startswith(prefix):
            return prefixed[len(prefix) :]
        return prefixed
    if key.startswith(MINIO_OBJECT_KEY_PREFIX):
        prefixed = key[len(MINIO_OBJECT_KEY_PREFIX) :]
        prefix = _minio_key_prefix()
        if prefix and prefixed.startswith(prefix):
            return prefixed[len(prefix) :]
        return prefixed
    return key


def cos_object_key_for(object_key: str) -> str | None:
    key = str(object_key or "")
    if key.startswith(COS_OBJECT_KEY_PREFIX):
        return key[len(COS_OBJECT_KEY_PREFIX) :]
    if _cos_configured():
        return f"{_key_prefix()}{key}"
    return None


def minio_object_key_for(object_key: str) -> str | None:
    key = str(object_key or "")
    if not key.startswith(MINIO_OBJECT_KEY_PREFIX):
        return None
    return key[len(MINIO_OBJECT_KEY_PREFIX) :]


def local_public_base() -> str:
    """本地图片经站点 nginx 直出的公开基址（product_media.local_public_base_url）。"""
    return str(_settings_block().get("local_public_base_url") or "").strip().rstrip("/")


def local_public_image_url(object_key: str, *, absolute: bool = True) -> str | None:
    """本地/MinIO 对象键 → /media/product-images/<relative> 站点直链。

    absolute=False 返回同源相对路径；absolute=True 前缀
    product_media.local_public_base_url（生产 nginx 反代到 MinIO / alias 本地目录）。
    仅纯本地键（无 cos: 前缀）走该 URL；minio: 键的对外直链见 minio_public_image_url。
    """
    if is_cos_object_key(object_key) or is_minio_object_key(object_key):
        return None
    rel = local_relative_key(object_key)
    if not rel:
        return None
    parts = [quote(segment, safe="") for segment in rel.split("/")]
    path = f"/media/product-images/{'/'.join(parts)}"
    if not absolute:
        return path
    base = local_public_base()
    return f"{base}/{'/'.join(parts)}" if base else None


def minio_public_image_url(object_key: str) -> str | None:
    """MinIO 对象 → 公开直链。

    配置 public_base_url（生产为 https://www.usedluxury.cn/media/product-images，
    nginx 反代到 MinIO 桶前缀 product-images/）时返回对外绝对地址；否则回落到
    MinIO 直连 endpoint/bucket（本地开发 http://127.0.0.1:9000/shop-platform/...）。
    """
    if not is_minio_object_key(object_key):
        return None
    block = _minio_block()
    if not _minio_configured(block):
        return None
    rel = local_relative_key(object_key)
    if not rel:
        return None
    parts = [quote(segment, safe="") for segment in rel.split("/")]
    custom = str(block.get("public_base_url") or "").strip().rstrip("/")
    if custom:
        return f"{custom}/{'/'.join(parts)}"
    key = minio_object_key_for(object_key)
    endpoint = _minio_endpoint()
    bucket = str(block.get("bucket") or "").strip()
    if key and endpoint and bucket:
        key_parts = [quote(segment, safe="") for segment in key.split("/")]
        return f"{endpoint}/{bucket}/{'/'.join(key_parts)}"
    return None


def public_image_url(object_key: str) -> str | None:
    """公开图片直链：cos:/minio: 对象走对象存储公开域名；本地对象走站点静态路径。"""
    if is_minio_object_key(object_key):
        return minio_public_image_url(object_key)
    if not is_cos_object_key(object_key):
        return local_public_image_url(object_key)
    cos_key = cos_object_key_for(object_key)
    base = _cos_public_base()
    if not cos_key or not base:
        return None
    parts = [quote(segment, safe="") for segment in cos_key.split("/")]
    return f"{base}/{'/'.join(parts)}"


def cos_public_read_enabled() -> bool:
    return bool(_cos_block().get("public_read"))


def cos_presigned_get_url(cos_key: str) -> str:
    block = _cos_block()
    expires = int(block.get("presigned_expires") or 7200)
    client = _cos_client()
    bucket = str(block["bucket"]).strip()
    return str(
        client.get_presigned_url(
            Method="GET",
            Bucket=bucket,
            Key=cos_key,
            Expired=expires,
        )
    )


def _with_access_token(url: str) -> str:
    """给需要登录的图片接口拼上当前请求的访问令牌，供 <img src> 直接加载。"""
    if not has_request_context():
        return url
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return url
    token = header[7:].strip()
    if not token:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}access_token={quote(token, safe='')}"


def product_image_access_url(product_id: int, image, *, absolute: bool = True) -> str | None:
    """管理端图片地址：对象存储返回公开/签名绝对 URL；本地对象返回站点绝对直链。

    仅凭 cos:/minio: 对象键前缀判断真实存储位置：无前缀的本地图片即使已配置
    对象存储也不能生成对象地址，否则会指向不存在的对象导致裂图。
    """
    if image is None:
        return None
    if is_minio_object_key(image.object_key) and _minio_configured():
        mode = str(_minio_block().get("admin_url_mode") or "public").strip().lower()
        if mode == "public":
            public_url = minio_public_image_url(image.object_key)
            if public_url:
                return public_url
        if mode == "presigned":
            return minio_presigned_get_url(image.object_key)
    elif is_cos_object_key(image.object_key) and _cos_configured():
        cos_key = cos_object_key_for(image.object_key)
        mode = str(_cos_block().get("admin_url_mode") or "presigned").strip().lower()
        if cos_key:
            if mode == "public" and cos_public_read_enabled():
                public_url = public_image_url(image.object_key)
                if public_url:
                    return public_url
            if mode != "api":
                return cos_presigned_get_url(cos_key)
    else:
        # 管理端 <img> 用站点绝对直链（生产 nginx 反代 MinIO / 本地直连），未配置时落 API 代理
        local_url = local_public_image_url(image.object_key, absolute=True)
        if local_url:
            return local_url
    image_id = getattr(image, "id", None)
    if image_id is None:
        path = f"/api/v1/products/{product_id}/image"
    else:
        # 细节图不能复用 /image（该接口固定返回主图），按图片 id 精确取图
        path = f"/api/v1/products/{product_id}/images/{image_id}"
    path = _with_access_token(path)
    if not absolute:
        return path
    base = _api_public_base()
    return f"{base}{path}" if base else path


def primary_images_by_product(product_ids: list[int]) -> dict[int, Any]:
    if not product_ids:
        return {}
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import ProductImage

    rows = db.session.scalars(
        select(ProductImage)
        .where(ProductImage.product_id.in_(product_ids))
        .order_by(
            ProductImage.product_id,
            ProductImage.is_primary.desc(),
            ProductImage.sort_order,
            ProductImage.id,
        )
    ).all()
    picked: dict[int, Any] = {}
    for row in rows:
        if row.product_id not in picked:
            picked[row.product_id] = row
    return picked


def local_media_root() -> Path:
    return Path(current_app.config["PRODUCT_MEDIA_ROOT"]).resolve()


def local_file_path(object_key: str) -> Path | None:
    rel = local_relative_key(object_key)
    if not rel or is_cos_object_key(object_key):
        return None
    root = local_media_root()
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        return None
    return path


@lru_cache(maxsize=1)
def _cos_client_class():
    from qcloud_cos import CosConfig, CosS3Client  # type: ignore import-not-found

    return CosConfig, CosS3Client


def _cos_client():
    block = _cos_block()
    if not _cos_configured(block):
        raise RuntimeError("COS 未配置")
    CosConfig, CosS3Client = _cos_client_class()
    kwargs: dict[str, Any] = {
        "Region": str(block["region"]).strip(),
        "SecretId": str(block["secret_id"]).strip(),
        "SecretKey": str(block["secret_key"]).strip(),
        "Scheme": "https",
    }
    endpoint = _cos_endpoint()
    if endpoint:
        kwargs["Endpoint"] = endpoint
    config = CosConfig(**kwargs)
    return CosS3Client(config)


def _upload_cos(cos_key: str, payload: bytes, mime: str) -> None:
    client = _cos_client()
    bucket = str(_cos_block()["bucket"]).strip()
    try:
        client.put_object(Bucket=bucket, Body=payload, Key=cos_key, ContentType=mime)
    except Exception as exc:
        current_app.logger.exception("COS put_object 失败 bucket=%s key=%s", bucket, cos_key)
        raise ValueError(f"上传到 COS 失败：{exc}") from exc


def _download_cos(cos_key: str) -> bytes | None:
    try:
        client = _cos_client()
        bucket = str(_cos_block()["bucket"]).strip()
        response = client.get_object(Bucket=bucket, Key=cos_key)
        body = response["Body"].get_raw_stream().read()
        return bytes(body) if body else None
    except Exception:
        return None


def _delete_cos(cos_key: str) -> None:
    try:
        client = _cos_client()
        bucket = str(_cos_block()["bucket"]).strip()
        client.delete_object(Bucket=bucket, Key=cos_key)
    except Exception:
        pass


@lru_cache(maxsize=1)
def _minio_client_class():
    import boto3  # type: ignore import-not-found
    from botocore.config import Config as BotoConfig  # type: ignore import-not-found

    return boto3, BotoConfig


def _minio_client():
    block = _minio_block()
    if not _minio_configured(block):
        raise RuntimeError("MinIO 未配置")
    boto3, BotoConfig = _minio_client_class()
    return boto3.client(
        "s3",
        endpoint_url=_minio_endpoint(),
        aws_access_key_id=str(block["access_key"]).strip(),
        aws_secret_access_key=str(block["secret_key"]).strip(),
        region_name=str(block.get("region") or "us-east-1").strip(),
        # MinIO 单机/容器场景必须用 path-style（bucket 不拼到域名上）
        config=BotoConfig(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )


def _upload_minio(minio_key: str, payload: bytes, mime: str) -> None:
    client = _minio_client()
    bucket = str(_minio_block()["bucket"]).strip()
    try:
        client.put_object(Bucket=bucket, Key=minio_key, Body=payload, ContentType=mime)
    except Exception as exc:
        current_app.logger.exception("MinIO put_object 失败 bucket=%s key=%s", bucket, minio_key)
        raise ValueError(f"上传到 MinIO 失败：{exc}") from exc


def _download_minio(minio_key: str) -> bytes | None:
    try:
        client = _minio_client()
        bucket = str(_minio_block()["bucket"]).strip()
        response = client.get_object(Bucket=bucket, Key=minio_key)
        body = response["Body"].read()
        return bytes(body) if body else None
    except Exception:
        return None


def _head_minio(minio_key: str) -> int | None:
    try:
        client = _minio_client()
        bucket = str(_minio_block()["bucket"]).strip()
        response = client.head_object(Bucket=bucket, Key=minio_key)
        return int(response["ContentLength"])
    except Exception:
        return None


def _delete_minio(minio_key: str) -> None:
    try:
        client = _minio_client()
        bucket = str(_minio_block()["bucket"]).strip()
        client.delete_object(Bucket=bucket, Key=minio_key)
    except Exception:
        pass


def minio_presigned_get_url(object_key: str) -> str:
    block = _minio_block()
    expires = int(block.get("presigned_expires") or 7200)
    client = _minio_client()
    bucket = str(block["bucket"]).strip()
    key = minio_object_key_for(object_key)
    return str(
        client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=expires,
        )
    )


def store_product_image(
    product_id: int,
    payload: bytes,
    mime: str,
    suffix: str,
    *,
    mode: str | None = None,
) -> StoredProductImage:
    driver = resolve_storage_driver(mode) if mode is not None else default_storage_driver()
    current_app.logger.info(
        "product_image.store driver=%s product_id=%s cos_configured=%s",
        driver,
        product_id,
        _cos_configured(),
    )
    digest = hashlib.sha256(payload).hexdigest()
    relative = f"{product_id}/{digest[:16]}{suffix}"
    local_path: Path | None = None
    cos_key: str | None = None
    minio_key: str | None = None
    object_key = relative

    if driver in ("local", "both"):
        root = local_media_root()
        local_path = (root / relative).resolve()
        if not local_path.is_relative_to(root):
            raise ValueError("图片路径无效")
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(payload)

    if driver in ("cos", "both"):
        if not _cos_configured():
            if driver == "cos":
                raise ValueError("COS 未配置，无法上传到对象存储")
        else:
            cos_key = f"{_key_prefix()}{relative}"
            _upload_cos(cos_key, payload, mime)
            if driver == "cos":
                object_key = f"{COS_OBJECT_KEY_PREFIX}{cos_key}"

    if driver == "minio":
        if not _minio_configured():
            raise ValueError("MinIO 未配置，无法上传到对象存储")
        minio_key = f"{_minio_key_prefix()}{relative}"
        _upload_minio(minio_key, payload, mime)
        object_key = f"{MINIO_OBJECT_KEY_PREFIX}{minio_key}"

    if driver == "cos" and not is_cos_object_key(object_key):
        raise ValueError("COS 存储未生成对象键，请检查 COS 配置与后端是否已重启")

    return StoredProductImage(object_key=object_key, local_path=local_path, cos_key=cos_key, minio_key=minio_key)


def store_upload_image(payload: bytes, mime: str, suffix: str) -> StoredProductImage:
    """先上传后引用：按内容寻址存入 drafts/，提交采购单时再传对象键引用。"""
    driver = default_storage_driver()
    digest = hashlib.sha256(payload).hexdigest()
    relative = f"{UPLOAD_OBJECT_DIR}/{digest}{suffix}"
    local_path: Path | None = None
    cos_key: str | None = None
    minio_key: str | None = None
    object_key = relative

    if driver in ("local", "both"):
        root = local_media_root()
        local_path = (root / relative).resolve()
        if not local_path.is_relative_to(root):
            raise ValueError("图片路径无效")
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(payload)

    if driver in ("cos", "both"):
        if not _cos_configured():
            if driver == "cos":
                raise ValueError("COS 未配置，无法上传到对象存储")
        else:
            cos_key = f"{_key_prefix()}{relative}"
            _upload_cos(cos_key, payload, mime)
            if driver == "cos":
                object_key = f"{COS_OBJECT_KEY_PREFIX}{cos_key}"

    if driver == "minio":
        if not _minio_configured():
            raise ValueError("MinIO 未配置，无法上传到对象存储")
        minio_key = f"{_minio_key_prefix()}{relative}"
        _upload_minio(minio_key, payload, mime)
        object_key = f"{MINIO_OBJECT_KEY_PREFIX}{minio_key}"

    if driver == "cos" and not is_cos_object_key(object_key):
        raise ValueError("COS 存储未生成对象键，请检查 COS 配置与后端是否已重启")

    return StoredProductImage(object_key=object_key, local_path=local_path, cos_key=cos_key, minio_key=minio_key)


def parse_upload_object_key(object_key: str) -> tuple[str, str] | None:
    """草稿图对象键 → (sha256, 后缀)；不是 drafts/ 下的键返回 None。"""
    relative = local_relative_key(object_key)
    prefix = f"{UPLOAD_OBJECT_DIR}/"
    if not relative.startswith(prefix):
        return None
    name = relative[len(prefix):]
    stem, dot, suffix = name.rpartition(".")
    if not dot or suffix not in {"jpg", "png", "webp"} or len(stem) != 64:
        return None
    try:
        int(stem, 16)
    except ValueError:
        return None
    return stem, f".{suffix}"


def stat_upload_image(object_key: str) -> tuple[int, str] | None:
    """草稿图的 (字节数, MIME)；不存在或不是草稿键时返回 None。"""
    parsed = parse_upload_object_key(object_key)
    if parsed is None:
        return None
    _, suffix = parsed
    mime = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}[suffix]
    path = local_file_path(object_key)
    if path is not None and path.is_file():
        return path.stat().st_size, mime
    minio_key = minio_object_key_for(object_key)
    if minio_key and _minio_configured():
        size = _head_minio(minio_key)
        if size is not None and size > 0:
            return size, mime
    cos_key = cos_object_key_for(object_key)
    if cos_key and _cos_configured():
        try:
            client = _cos_client()
            bucket = str(_cos_block()["bucket"]).strip()
            head = client.head_object(Bucket=bucket, Key=cos_key)
            size = int(head.get("Content-Length") or 0)
        except Exception:
            return None
        if size <= 0:
            return None
        return size, mime
    return None


def sync_local_product_images_to_cos(*, dry_run: bool = False) -> dict[str, int]:
    """将仍是本地 object_key 的主图/详情图上传到 COS 并改写为 cos: 前缀。"""
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import ProductImage

    if not _cos_configured():
        raise ValueError("COS 未配置")

    rows = db.session.scalars(select(ProductImage).order_by(ProductImage.id)).all()
    stats = {"scanned": 0, "uploaded": 0, "skipped": 0, "missing_file": 0}
    for image in rows:
        stats["scanned"] += 1
        if is_cos_object_key(image.object_key):
            stats["skipped"] += 1
            continue
        path = local_file_path(image.object_key)
        if path is None or not path.is_file():
            stats["missing_file"] += 1
            continue
        cos_key = f"{_key_prefix()}{image.object_key}"
        payload = path.read_bytes()
        if dry_run:
            stats["uploaded"] += 1
            continue
        _upload_cos(cos_key, payload, image.mime_type or "image/jpeg")
        image.object_key = f"{COS_OBJECT_KEY_PREFIX}{cos_key}"
        stats["uploaded"] += 1
        if stats["uploaded"] % 20 == 0:
            db.session.commit()
    if not dry_run and stats["uploaded"]:
        db.session.commit()
    return stats


def sync_cos_product_images_to_local(*, dry_run: bool = False) -> dict[str, int]:
    """把 cos: 前缀的主图/详情图下载回本地 media 并改写为本地 object_key。

    已有本地副本的记录直接改写（dry_run 只统计）；COS 停服（HTTP 451）时下载失败的
    记录保留原键，待恢复后重跑即可。
    """
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import ProductImage

    rows = db.session.scalars(
        select(ProductImage)
        .where(ProductImage.object_key.like(f"{COS_OBJECT_KEY_PREFIX}%"))
        .order_by(ProductImage.id)
    ).all()
    root = local_media_root()
    stats = {"scanned": 0, "migrated": 0, "pending_download": 0, "failed": 0}
    for image in rows:
        stats["scanned"] += 1
        relative = local_relative_key(image.object_key)
        target = (root / relative).resolve()
        if not relative or not target.is_relative_to(root):
            stats["failed"] += 1
            continue
        if target.is_file() and target.stat().st_size > 0:
            if not dry_run:
                image.object_key = relative
            stats["migrated"] += 1
            continue
        stats["pending_download"] += 1
        if dry_run:
            continue
        payload = _download_cos(image.object_key[len(COS_OBJECT_KEY_PREFIX):])
        if not payload:
            stats["failed"] += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        image.object_key = relative
        stats["migrated"] += 1
        if stats["migrated"] % 20 == 0:
            db.session.commit()
    if not dry_run and stats["migrated"]:
        db.session.commit()
    return stats


def sync_local_product_images_to_minio(*, dry_run: bool = False) -> dict[str, int]:
    """把本地磁盘 object_key 的主图/详情图上传到 MinIO 并改写为 minio: 前缀。

    本地文件缺失但 MinIO 已有同键对象时直接改写（重跑幂等，nginx 切换后可用
    本脚本修复漏改的库记录）。
    """
    from sqlalchemy import select

    from app.extensions import db
    from app.models.entities import ProductImage

    if not _minio_configured():
        raise ValueError("MinIO 未配置")

    rows = db.session.scalars(select(ProductImage).order_by(ProductImage.id)).all()
    stats = {"scanned": 0, "uploaded": 0, "rewritten": 0, "skipped": 0, "missing_file": 0}
    for image in rows:
        stats["scanned"] += 1
        if is_minio_object_key(image.object_key) or is_cos_object_key(image.object_key):
            stats["skipped"] += 1
            continue
        minio_key = f"{_minio_key_prefix()}{image.object_key}"
        path = local_file_path(image.object_key)
        if path is None or not path.is_file():
            size = _head_minio(minio_key)
            if size is None:
                stats["missing_file"] += 1
                continue
            if not dry_run:
                image.object_key = f"{MINIO_OBJECT_KEY_PREFIX}{minio_key}"
            stats["rewritten"] += 1
            continue
        if dry_run:
            stats["uploaded"] += 1
            continue
        _upload_minio(minio_key, path.read_bytes(), image.mime_type or "image/jpeg")
        image.object_key = f"{MINIO_OBJECT_KEY_PREFIX}{minio_key}"
        stats["uploaded"] += 1
        if stats["uploaded"] % 20 == 0:
            db.session.commit()
    if not dry_run and (stats["uploaded"] or stats["rewritten"]):
        db.session.commit()
    return stats


def revert_stored_image(stored: StoredProductImage | None) -> None:
    if stored is None:
        return
    if stored.local_path is not None:
        stored.local_path.unlink(missing_ok=True)
    if stored.minio_key:
        _delete_minio(stored.minio_key)
    elif is_minio_object_key(stored.object_key):
        minio_key = minio_object_key_for(stored.object_key)
        if minio_key:
            _delete_minio(minio_key)
    if stored.cos_key:
        _delete_cos(stored.cos_key)
    elif is_cos_object_key(stored.object_key):
        cos_key = cos_object_key_for(stored.object_key)
        if cos_key:
            _delete_cos(cos_key)


def make_product_image_response(image, *, cache_control: str, public: bool = False):
    """返回 Flask 响应；失败时返回 None。"""
    if image is None:
        return None
    mime = image.mime_type or "image/jpeg"
    if public and (is_cos_object_key(image.object_key) or is_minio_object_key(image.object_key)):
        public_url = public_image_url(image.object_key)
        if public_url:
            response = redirect(public_url, 302)
            response.headers["Cache-Control"] = cache_control
            return response

    path = local_file_path(image.object_key)
    if path is not None and path.is_file():
        response = send_file(path, mimetype=mime, conditional=True)
        response.headers["Cache-Control"] = cache_control
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    minio_key = minio_object_key_for(image.object_key)
    if minio_key and _minio_configured():
        payload = _download_minio(minio_key)
        if payload:
            response = Response(payload, mimetype=mime)
            response.headers["Cache-Control"] = cache_control
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response

    cos_key = cos_object_key_for(image.object_key)
    if cos_key and _cos_configured():
        payload = _download_cos(cos_key)
        if payload:
            response = Response(payload, mimetype=mime)
            response.headers["Cache-Control"] = cache_control
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
    return None