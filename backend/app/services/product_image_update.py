"""商品图片编辑：上传校验、落库与删除，采购管理与商品库共用。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import func, select

from app.extensions import db
from app.models.entities import Product, ProductImage
from app.services.product_media_storage import (
    StoredProductImage,
    default_storage_driver,
    is_cos_object_key,
    is_minio_object_key,
    local_file_path,
    parse_upload_object_key,
    revert_stored_image,
    stat_upload_image,
    store_product_image,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_DETAIL_IMAGES = 11
ALLOWED_IMAGE_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def read_upload_image(file) -> tuple[bytes, str, str] | str:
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


def read_upload_images(uploads: Any) -> tuple[list[tuple[bytes, str, str]], str | None]:
    """解析多张上传图，跳过空项；错误消息带“第 N 张图片”前缀。"""
    images: list[tuple[bytes, str, str]] = []
    uploads = list(uploads or [])
    for index, upload in enumerate(uploads, start=1):
        if upload is None or not getattr(upload, "filename", ""):
            continue
        parsed = read_upload_image(upload)
        if isinstance(parsed, str):
            prefix = f"第 {index} 张图片：" if len(uploads) > 1 else ""
            return [], f"{prefix}{parsed}"
        images.append(parsed)
    return images, None


def parse_image_id_list(raw: Any) -> tuple[list[int], str | None]:
    """解析图片 id 列表（JSON 数组或表单里的 JSON 字符串），去重且保序。"""
    if raw in (None, ""):
        return [], None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return [], "图片参数格式无效"
    if not isinstance(raw, (list, tuple)):
        return [], "图片参数格式无效"
    ids: list[int] = []
    for item in raw:
        try:
            value = int(item)
        except (TypeError, ValueError):
            return [], "图片参数格式无效"
        if value not in ids:
            ids.append(value)
    return ids, None


def store_primary_image(
    product: Product,
    payload: bytes,
    mime: str,
    suffix: str,
) -> StoredProductImage:
    stored = store_product_image(product.id, payload, mime, suffix)
    driver = default_storage_driver()
    if driver == "cos" and not is_cos_object_key(stored.object_key):
        revert_stored_image(stored)
        raise ValueError("图片未上传到 COS，请重启后端并确认 config.yml 中 COS 桶配置正确")
    if driver == "minio" and not is_minio_object_key(stored.object_key):
        revert_stored_image(stored)
        raise ValueError("图片未上传到 MinIO，请重启后端并确认 config.yml 中 MinIO 配置正确")
    existing_primary = db.session.scalar(
        select(ProductImage.id).where(
            ProductImage.product_id == product.id, ProductImage.is_primary.is_(True)
        )
    )
    max_sort = db.session.scalar(
        select(func.max(ProductImage.sort_order)).where(ProductImage.product_id == product.id)
    )
    is_primary = existing_primary is None
    db.session.add(
        ProductImage(
            product_id=product.id,
            object_key=stored.object_key,
            sha256=hashlib.sha256(payload).hexdigest(),
            mime_type=mime,
            size_bytes=len(payload),
            image_role="primary" if is_primary else "detail",
            sort_order=0 if is_primary else int(max_sort or 0) + 1,
            is_primary=is_primary,
        )
    )
    return stored


def store_detail_images(
    product: Product,
    images: list[tuple[bytes, str, str]],
) -> list[StoredProductImage]:
    """追加细节图：不改变现有主图（商品无主图时第一张自动成为主图）。"""
    written: list[StoredProductImage] = []
    for data, mime, suffix in images:
        written.append(store_primary_image(product, data, mime, suffix))
    return written


def attach_image_by_key(product: Product, object_key: str) -> None:
    """把先上传的草稿图挂为商品图（商品无主图时自动成为主图）。

    与 store_primary_image 的落库规则一致，但不再上传文件；对象不存在或超出限制时抛 ValueError。
    """
    parsed = parse_upload_object_key(object_key)
    if parsed is None:
        raise ValueError("图片引用无效，请重新上传")
    stat = stat_upload_image(object_key)
    if stat is None:
        raise ValueError("图片已失效，请重新上传")
    size, mime = stat
    if size > MAX_IMAGE_BYTES:
        raise ValueError("单张图片不能超过 10 MB")
    duplicate = db.session.scalar(
        select(ProductImage.id).where(
            ProductImage.product_id == product.id, ProductImage.object_key == object_key
        )
    )
    if duplicate is not None:
        return
    digest, _ = parsed
    existing_primary = db.session.scalar(
        select(ProductImage.id).where(
            ProductImage.product_id == product.id, ProductImage.is_primary.is_(True)
        )
    )
    max_sort = db.session.scalar(
        select(func.max(ProductImage.sort_order)).where(ProductImage.product_id == product.id)
    )
    is_primary = existing_primary is None
    db.session.add(
        ProductImage(
            product_id=product.id,
            object_key=object_key,
            sha256=digest,
            mime_type=mime,
            size_bytes=size,
            image_role="primary" if is_primary else "detail",
            sort_order=0 if is_primary else int(max_sort or 0) + 1,
            is_primary=is_primary,
        )
    )
    db.session.flush()


def _demote_primary(images: dict[int, ProductImage]) -> None:
    for item in images.values():
        item.is_primary = False
        if item.image_role == "primary":
            item.image_role = "detail"


def apply_platform_image_changes(
    product: Product,
    *,
    image: tuple[bytes, str, str] | None = None,
    detail_images: list[tuple[bytes, str, str]] | None = None,
    remove_ids: list[int] | None = None,
    promote_id: int | None = None,
    order_ids: list[int] | None = None,
) -> tuple[list[StoredProductImage], list[str]]:
    """调整商品图片：删除、设主图、替换主图、追加细节图与排序。

    返回 (本次新写入的图片, 待清理的 object_key)。新写入的图片在提交失败时需要 revert。
    """
    images = list(
        db.session.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product.id)
            .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)
        ).all()
    )
    by_id = {item.id: item for item in images}
    remove_set = {int(item) for item in remove_ids or []}
    for image_id in remove_set:
        if image_id not in by_id:
            raise ValueError("待删除的图片不存在或已被删除")
    if promote_id is not None and int(promote_id) in remove_set:
        raise ValueError("主图不能与删除操作同时进行")

    deleted_keys: list[str] = []
    for image_id in remove_set:
        target = by_id.pop(image_id)
        deleted_keys.append(target.object_key)
        db.session.delete(target)
    if remove_set:
        db.session.flush()

    # 先排好现有细节图，新追加的图片会自动落在最后
    if order_ids:
        position = 1
        for image_id in order_ids:
            target = by_id.get(int(image_id))
            if target is None or target.is_primary:
                continue
            target.sort_order = position
            position += 1

    if promote_id is not None:
        target = by_id.get(int(promote_id))
        if target is None:
            raise ValueError("设为的图片不存在或已被删除")
        _demote_primary(by_id)
        db.session.flush()
        target.is_primary = True
        target.image_role = "primary"
        target.sort_order = 0

    written: list[StoredProductImage] = []
    if image is not None:
        data, mime, suffix = image
        _demote_primary(by_id)
        db.session.flush()
        written.append(store_primary_image(product, data, mime, suffix))
    if detail_images:
        written.extend(store_detail_images(product, detail_images))

    db.session.flush()
    primary = db.session.scalar(
        select(ProductImage.id).where(
            ProductImage.product_id == product.id, ProductImage.is_primary.is_(True)
        )
    )
    if primary is None:
        candidate = db.session.scalar(
            select(ProductImage)
            .where(ProductImage.product_id == product.id)
            .order_by(ProductImage.sort_order, ProductImage.id)
        )
        if candidate is not None:
            candidate.is_primary = True
            candidate.image_role = "primary"
            candidate.sort_order = 0
    return written, deleted_keys


def delete_image_files_by_keys(object_keys: list[str]) -> None:
    """提交成功后清理图片文件；同一文件仍被其他记录引用时保留。"""
    for object_key in {key for key in object_keys if key}:
        remaining = db.session.scalar(
            select(func.count(ProductImage.id)).where(ProductImage.object_key == object_key)
        )
        if remaining:
            continue
        if is_cos_object_key(object_key):
            revert_stored_image(StoredProductImage(object_key=object_key))
            continue
        path = local_file_path(object_key)
        if path is not None:
            path.unlink(missing_ok=True)
