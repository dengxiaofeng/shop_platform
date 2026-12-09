from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from flask import current_app
from sqlalchemy import func, select

from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    AiRecognitionField,
    AiRecognitionImage,
    AiRecognitionResult,
    AiRecognitionTask,
    Inventory,
    Job,
    Product,
    ProductBrand,
    ProductCategory,
    ProductSku,
    SystemConfig,
    Warehouse,
)

ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES = 20

FIELD_SPECS: list[tuple[str, str, Any, float | None]] = [
    ("title", "vision", "待确认 · 奢侈品箱包", 0.46),
    ("brand", "vision", None, None),
    ("category", "vision", None, None),
    ("series", "vision", None, None),
    ("model_name", "ocr", None, None),
    ("article_no", "ocr", None, None),
    ("color", "vision", None, None),
    ("material", "vision", None, None),
    ("specification", "vision", None, None),
    ("condition_grade", "vision", None, None),
    ("defects", "vision", None, None),
    ("description", "rule", "识别结果需人工确认；视觉模型接入前不自动生成真伪与序列号结论。", 0.9),
]


def recognition_media_root() -> Path:
    root = Path(current_app.config["RECOGNITION_MEDIA_ROOT"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _json_scalar(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _resolve_brand_id(name: str | None) -> int | None:
    if not name:
        return None
    normalized = name.strip().lower()
    if not normalized:
        return None
    brand = db.session.scalar(
        select(ProductBrand).where(ProductBrand.normalized_name == normalized)
    )
    if brand:
        return brand.id
    brand = db.session.scalar(
        select(ProductBrand).where(ProductBrand.name == name.strip())
    )
    return brand.id if brand else None


def _resolve_category_id(category_id: int | None, category_name: str | None) -> int | None:
    if category_id:
        return category_id if db.session.get(ProductCategory, category_id) else None
    if not category_name:
        return None
    category = db.session.scalar(
        select(ProductCategory).where(ProductCategory.name == category_name.strip())
    )
    return category.id if category else None


def store_task_images(task_id: int, files: list[Any]) -> list[AiRecognitionImage]:
    task_dir = recognition_media_root() / str(task_id)
    task_dir.mkdir(parents=True, exist_ok=True)
    images: list[AiRecognitionImage] = []
    for index, file in enumerate(files):
        if file.mimetype not in ALLOWED_MIME:
            raise ValueError("仅支持 JPG、PNG、WebP 图片")
        payload = file.read()
        if not payload:
            raise ValueError("图片文件为空")
        if len(payload) > MAX_IMAGE_BYTES:
            raise ValueError("单张图片不能超过 10 MB")
        digest = hashlib.sha256(payload).hexdigest()
        suffix = {".jpeg": ".jpg", ".jpg": ".jpg", ".png": ".png", ".webp": ".webp"}.get(
            Path(file.filename or "image").suffix.lower(),
            ".jpg",
        )
        object_key = f"{task_id}/{index:02d}-{digest[:12]}{suffix}"
        absolute = recognition_media_root() / object_key
        absolute.parent.mkdir(parents=True, exist_ok=True)
        absolute.write_bytes(payload)
        image = AiRecognitionImage(
            task_id=task_id,
            object_key=object_key,
            sha256=digest,
            mime_type=file.mimetype,
            size_bytes=len(payload),
            sort_order=index,
        )
        db.session.add(image)
        images.append(image)
    db.session.flush()
    return images


def build_mock_normalized(images: list[AiRecognitionImage]) -> dict[str, Any]:
    avg_size = sum(image.size_bytes for image in images) / max(len(images), 1)
    image_quality = "good" if avg_size > 80_000 else "fair"
    fields = {}
    for code, source, value, confidence in FIELD_SPECS:
        fields[code] = {
            "value": value,
            "confidence": confidence,
            "source": source,
            "review_required": True,
            "evidence_image_id": images[0].id if images else None,
        }
    return {
        "fields": fields,
        "defects": [],
        "image_quality": image_quality,
        "similar_products": [],
        "review_required": True,
        "provider_mode": "mock",
    }


def create_recognition_fields(result_id: int, normalized: dict[str, Any]) -> list[AiRecognitionField]:
    rows: list[AiRecognitionField] = []
    for code, payload in (normalized.get("fields") or {}).items():
        row = AiRecognitionField(
            result_id=result_id,
            field_code=code,
            suggested_value=payload.get("value"),
            confidence=payload.get("confidence"),
            source=str(payload.get("source") or "vision"),
            review_required=bool(payload.get("review_required", True)),
        )
        db.session.add(row)
        rows.append(row)
    db.session.flush()
    return rows


def create_product_from_fields(
    fields: dict[str, Any],
    *,
    user_id: int | None,
    submit_review: bool,
    recognition_result_id: int | None = None,
    source_type: str = "ai",
    extra_attributes: dict[str, Any] | None = None,
) -> Product:
    title = str(fields.get("title") or "").strip()
    if not title:
        raise ValueError("请填写商品名称")
    category_id = _resolve_category_id(fields.get("category_id"), fields.get("category"))
    if submit_review and not category_id:
        raise ValueError("提交审核前请选择分类")
    brand_id = fields.get("brand_id") or _resolve_brand_id(
        str(fields.get("brand") or "").strip() or None
    )

    stamp = date.today().strftime("%Y%m%d")
    product_no = None
    for _ in range(12):
        candidate = f"OWN-{stamp}-{secrets.token_hex(3).upper()}"
        if not db.session.scalar(select(Product.id).where(Product.product_no == candidate)):
            product_no = candidate
            break
    if not product_no:
        raise RuntimeError("生成商品编号失败")

    product = Product(
        product_no=product_no,
        title=title[:255],
        brand_id=brand_id,
        category_id=category_id,
        series=(str(fields.get("series") or "").strip() or None),
        article_no=(str(fields.get("article_no") or "").strip() or None),
        model_name=(str(fields.get("model_name") or "").strip() or None),
        color=(str(fields.get("color") or "").strip() or None),
        material=(str(fields.get("material") or "").strip() or None),
        specification=(str(fields.get("specification") or "").strip() or None),
        condition_grade=(str(fields.get("condition_grade") or "").strip() or None),
        defects=(str(fields.get("defects") or "").strip() or None),
        description=(str(fields.get("description") or "").strip() or None),
        review_status="pending_review" if submit_review else "draft",
        lifecycle_status="available",
        source_type=source_type,
        attributes={
            "platform_status": "unknown",
            "recognition_result_id": recognition_result_id,
            **(extra_attributes or {}),
        },
        created_by=user_id,
        updated_by=user_id,
    )
    db.session.add(product)
    db.session.flush()

    cost = Decimal(str(fields.get("cost_price") or 0))
    sale = Decimal(str(fields.get("sale_price") or 0))
    sku = ProductSku(
        product_id=product.id,
        sku_code=product_no,
        cost_price=cost,
        sale_price=sale,
        currency=str(fields.get("currency") or "CNY").upper()[:3],
    )
    db.session.add(sku)
    db.session.flush()

    on_hand = int(fields.get("on_hand") or 1)
    warehouse = db.session.scalar(select(Warehouse).where(Warehouse.code == "MAIN"))
    if warehouse and on_hand > 0:
        db.session.add(
            Inventory(sku_id=sku.id, warehouse_id=warehouse.id, on_hand=on_hand, reserved=0)
        )
    return product


def model_runtime() -> tuple[str, str]:
    """读取系统设置中的模型配置；未启用时回退演示模式。"""
    rows = {
        row.config_key: row.config_value
        for row in db.session.scalars(
            select(SystemConfig).where(SystemConfig.config_key.like("ai.model.%"))
        ).all()
    }
    if rows.get("ai.model.enabled") is True:
        provider = str(rows.get("ai.model.provider") or "").strip() or "custom"
        model_name = str(rows.get("ai.model.name") or "").strip() or "recognition-v0"
        return provider, model_name
    return "mock", "recognition-v0"


def run_recognition_task(task: AiRecognitionTask, images: list[AiRecognitionImage], user_id: int | None) -> AiRecognitionResult:
    task.status = "running"
    db.session.flush()
    normalized = build_mock_normalized(images)
    similar = db.session.execute(
        select(Product.id, Product.title, Product.product_no)
        .where(Product.archived_at.is_(None))
        .order_by(Product.id.desc())
        .limit(3)
    ).all()
    normalized["similar_products"] = [
        {"id": row.id, "title": row.title, "product_no": row.product_no, "score": None}
        for row in similar
    ]

    attempt_no = (
        db.session.scalar(
            select(func.max(AiRecognitionResult.attempt_no)).where(
                AiRecognitionResult.task_id == task.id
            )
        )
        or 0
    ) + 1
    result = AiRecognitionResult(
        task_id=task.id,
        attempt_no=attempt_no,
        raw_result={"mode": "mock"},
        normalized_result=normalized,
        image_quality=normalized["image_quality"],
        cost=Decimal("0"),
        latency_ms=120,
    )
    db.session.add(result)
    db.session.flush()
    create_recognition_fields(result.id, normalized)

    provider, model_name = model_runtime()
    task.status = "succeeded"
    task.provider = provider
    task.model_version = model_name
    task.prompt_version = "prd-v1"
    task.image_count = len(images)
    task.input_hash = hashlib.sha256(
        "".join(image.sha256 for image in images).encode("utf-8")
    ).hexdigest()
    if task.job_id:
        job = db.session.get(Job, task.job_id)
        if job:
            job.status = "succeeded"
            job.finished_at = utcnow()
    db.session.flush()
    return result


def create_task_with_job(user_id: int | None) -> AiRecognitionTask:
    job = Job(
        job_type="recognition",
        status="running",
        idempotency_key=f"ai-rec-{uuid.uuid4().hex}",
        created_by=user_id,
        started_at=utcnow(),
    )
    db.session.add(job)
    db.session.flush()
    task = AiRecognitionTask(
        job_id=job.id,
        status="queued",
        created_by=user_id,
        image_count=0,
    )
    db.session.add(task)
    db.session.flush()
    return task


def serialize_result(result: AiRecognitionResult) -> dict[str, Any]:
    task = db.session.get(AiRecognitionTask, result.task_id)
    images = db.session.scalars(
        select(AiRecognitionImage)
        .where(AiRecognitionImage.task_id == result.task_id)
        .order_by(AiRecognitionImage.sort_order, AiRecognitionImage.id)
    ).all()
    fields = db.session.scalars(
        select(AiRecognitionField)
        .where(AiRecognitionField.result_id == result.id)
        .order_by(AiRecognitionField.id)
    ).all()
    normalized = result.normalized_result or {}
    return {
        "id": result.id,
        "task_id": result.task_id,
        "attempt_no": result.attempt_no,
        "status": task.status if task else "unknown",
        "provider": task.provider if task else None,
        "model_version": task.model_version if task else None,
        "image_quality": result.image_quality,
        "latency_ms": result.latency_ms,
        "review_required": normalized.get("review_required", True),
        "provider_mode": normalized.get("provider_mode", "mock"),
        "images": [
            {
                "id": image.id,
                "sort_order": image.sort_order,
                "mime_type": image.mime_type,
                "size_bytes": image.size_bytes,
            }
            for image in images
        ],
        "fields": [
            {
                "code": field.field_code,
                "suggested_value": field.suggested_value,
                "confirmed_value": field.confirmed_value,
                "confidence": float(field.confidence) if field.confidence is not None else None,
                "source": field.source,
                "review_required": field.review_required,
                "evidence_image_id": (normalized.get("fields") or {})
                .get(field.field_code, {})
                .get("evidence_image_id"),
            }
            for field in fields
        ],
        "defects": normalized.get("defects") or [],
        "similar_products": normalized.get("similar_products") or [],
        "confirmed_product_id": result.confirmed_product_id,
    }