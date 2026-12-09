"""品牌 Logo 本地存储。"""

from __future__ import annotations

import hashlib
from pathlib import Path

from flask import current_app, send_file

from app.extensions import db
from app.models.entities import ProductBrand

ALLOWED_IMAGE_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024


def media_root() -> Path:
    return Path(current_app.config["BRAND_MEDIA_ROOT"]).resolve()


def read_upload(file) -> tuple[bytes, str, str] | str:
    mime = str(getattr(file, "mimetype", "") or "").split(";")[0].strip().lower()
    suffix = ALLOWED_IMAGE_MIME.get(mime)
    if suffix is None:
        filename = str(getattr(file, "filename", "") or "").lower()
        if filename.endswith(".png"):
            mime, suffix = "image/png", ".png"
        elif filename.endswith(".webp"):
            mime, suffix = "image/webp", ".webp"
        elif filename.endswith(".jpg") or filename.endswith(".jpeg"):
            mime, suffix = "image/jpeg", ".jpg"
        else:
            return "仅支持 JPG、PNG、WebP 图片"
    payload = file.read()
    if not payload:
        return "图片文件为空"
    if len(payload) > MAX_IMAGE_BYTES:
        return "单张图片不能超过 10 MB"
    return payload, mime, suffix


def _delete_file(object_key: str | None) -> None:
    if not object_key:
        return
    root = media_root()
    path = (root / object_key).resolve()
    if path.is_relative_to(root) and path.is_file():
        path.unlink(missing_ok=True)


def clear_logo(brand: ProductBrand) -> None:
    _delete_file(brand.logo_object_key)
    brand.logo_object_key = None
    brand.logo_mime_type = None
    brand.logo_sha256 = None
    brand.logo_size_bytes = None


def save_logo(brand: ProductBrand, payload: bytes, mime: str, suffix: str) -> None:
    digest = hashlib.sha256(payload).hexdigest()
    object_key = f"{brand.id}/{digest[:16]}{suffix}"
    root = media_root()
    absolute = (root / object_key).resolve()
    if not absolute.is_relative_to(root):
        raise ValueError("Logo 路径无效")
    if brand.logo_object_key and brand.logo_object_key != object_key:
        _delete_file(brand.logo_object_key)
    absolute.parent.mkdir(parents=True, exist_ok=True)
    absolute.write_bytes(payload)
    brand.logo_object_key = object_key
    brand.logo_mime_type = mime
    brand.logo_sha256 = digest
    brand.logo_size_bytes = len(payload)


def apply_logo_upload(brand: ProductBrand, file) -> str | None:
    if file is None or not getattr(file, "filename", ""):
        return None
    parsed = read_upload(file)
    if isinstance(parsed, str):
        return parsed
    payload, mime, suffix = parsed
    try:
        save_logo(brand, payload, mime, suffix)
    except ValueError as exc:
        return str(exc)
    return None


def serve_brand_logo(brand: ProductBrand):
    if not brand.logo_object_key or not brand.logo_mime_type:
        from app.common.response import fail

        return fail("品牌 Logo 不存在", 40400, 404)
    root = media_root()
    file_path = (root / brand.logo_object_key).resolve()
    if not file_path.is_relative_to(root) or not file_path.is_file():
        from app.common.response import fail

        return fail("品牌 Logo 文件不存在", 40400, 404)
    response = send_file(file_path, mimetype=brand.logo_mime_type, conditional=True)
    response.headers["Cache-Control"] = "private, max-age=300"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def delete_brand_files(brand: ProductBrand) -> None:
    clear_logo(brand)
    db.session.flush()