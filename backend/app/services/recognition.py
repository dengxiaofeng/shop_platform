from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
import urllib.error
import urllib.request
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
    Job,
    Product,
    ProductBrand,
    ProductCategory,
    ProductSku,
    SystemConfig,
)

ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES = 20

FIELD_SPECS: list[tuple[str, str, Any, float | None]] = [
    ("title", "vision", None, None),
    ("brand", "vision", None, None),
    ("category", "vision", None, None),
    ("series", "vision", None, None),
    ("model_name", "vision", None, None),
    ("article_no", "ocr", None, None),
    ("color", "vision", None, None),
    ("secondary_color", "vision", None, None),
    ("material", "vision", None, None),
    ("pattern", "vision", None, None),
    ("style", "vision", None, None),
    ("structure", "vision", None, None),
    ("size_mark", "ocr", None, None),
    ("condition_grade", "vision", None, None),
    ("defects", "vision", None, None),
    ("logo_visible", "vision", None, None),
    ("brand_features", "vision", None, None),
    ("description", "vision", None, None),
]

BASIC_FIELD_CODES = [code for code, *_rest in FIELD_SPECS]
FIELD_LIMITS = {
    "title": 255,
    "brand": 128,
    "category": 128,
    "series": 128,
    "model_name": 128,
    "article_no": 128,
    "color": 64,
    "secondary_color": 64,
    "material": 128,
    "pattern": 64,
    "style": 64,
    "structure": 128,
    "size_mark": 64,
    "condition_grade": 32,
    "defects": 1000,
    "logo_visible": 16,
    "brand_features": 255,
    "description": 1000,
}
APPEARANCE_CODES = ("primary_color", "secondary_color", "material", "pattern", "style", "structure", "size_mark")
DEFECT_ITEMS = ("四角磨损", "表面划痕", "污渍", "褪色", "开裂", "变形", "五金氧化", "鞋底磨损", "衣物起球", "线头及破损")
CONDITION_GRADES = {
    "S": "S",
    "A": "A",
    "B": "B",
    "C": "C",
    "D": "D",
    "全新": "S",
    "未使用": "S",
    "全新或未使用": "S",
    "近全新": "A",
    "轻微使用痕迹": "B",
    "明显使用痕迹": "C",
    "严重磨损或损坏": "D",
}
CONFIDENCE_FIELDS = (
    "title",
    "brand",
    "category",
    "series",
    "model_name",
    "article_no",
    "color",
    "secondary_color",
    "material",
    "pattern",
    "style",
    "structure",
    "size_mark",
    "condition_grade",
)
RECOGNITION_PROMPT = """你是一名专业的二手奢侈品及服装鞋包商品识别专家。
根据用户提供的多张商品图片识别同一件商品，并只输出合法 JSON。
不允许输出 Markdown，不允许输出解释性文字，不允许猜测缺失信息。

识别要求：
1. 商品基础信息：识别品牌、商品类目、商品名称，并尽可能识别系列和具体型号。不允许凭空编造品牌、系列或型号。无法确定时返回 UNKNOWN。
2. 商品外观：识别主颜色、辅助颜色、材质、图案、款式、结构。尺寸标识只有在图片中明确可见时才填写。每个外观字段用 basis 区分 visual（图片直接可见）和 inference（推测）。无法确定时 value 返回 UNKNOWN。
3. 成色只允许：S 全新或未使用，A 近全新，B 轻微使用痕迹，C 明显使用痕迹，D 严重磨损或损坏，UNKNOWN 无法判断。
4. 瑕疵只记录图片中能够观察到的问题，检查项固定为：四角磨损、表面划痕、污渍、褪色、开裂、变形、五金氧化、鞋底磨损、衣物起球、线头及破损。status 只允许 观察到、未见、未检查。无法观察的部位必须标记为未检查，不允许写成没有瑕疵。
5. 可以识别可见 Logo 和品牌特征。不允许仅凭外观认定商品为正品，不允许编造防伪编码、生产年份或鉴定结果。authenticity 固定返回 UNKNOWN。
6. title 生成适合二手电商的中文标题，包含品牌、确定时的系列或型号、商品品类，以及有价值的颜色或材质。不得添加图片中没有证据的属性。无法组成标题时返回 UNKNOWN。
7. confidence 为每个关键字段单独给出 0 到 1 的自评置信度：0.90～1.00 视觉证据充分，0.70～0.89 较可信，0.40～0.69 存在不确定性，0.00～0.39 无法可靠识别。置信度是模型自评，不是经过校准的真实准确率。UNKNOWN 字段的置信度不得高于 0.39。
8. description 写面向买家阅读的「商品介绍」中文文案（2～4 句，80～220 字），用于采购建档与挂售展示。应概括品牌、品类、系列或型号、颜色材质款式等卖点，以及成色与可见瑕疵。使用第三人称商品介绍语气，禁止写成「图片展示…」「图中可见…」等识图说明，禁止描述拍摄角度、摆放方式或背景。不得编造图片中没有证据的配件、购入渠道、保卡或真伪结论。信息不足时返回 UNKNOWN。

只返回如下结构的 JSON：
{"title":"UNKNOWN","brand":"UNKNOWN","category":"UNKNOWN","series":"UNKNOWN","model_name":"UNKNOWN","article_no":"UNKNOWN","appearance":{"primary_color":{"value":"UNKNOWN","basis":"visual"},"secondary_color":{"value":"UNKNOWN","basis":"visual"},"material":{"value":"UNKNOWN","basis":"visual"},"pattern":{"value":"UNKNOWN","basis":"visual"},"style":{"value":"UNKNOWN","basis":"visual"},"structure":{"value":"UNKNOWN","basis":"visual"},"size_mark":{"value":"UNKNOWN","basis":"visual"}},"condition_grade":"UNKNOWN","defects":[{"item":"四角磨损","status":"未检查","detail":null}],"brand_evidence":{"logo_visible":false,"features":"UNKNOWN"},"authenticity":"UNKNOWN","description":"UNKNOWN","confidence":{"title":0.0,"brand":0.0,"category":0.0,"series":0.0,"model_name":0.0,"color":0.0,"material":0.0,"condition_grade":0.0}}
defects 必须包含全部 10 个检查项。"""


def recognition_media_root() -> Path:
    root = Path(current_app.config["RECOGNITION_MEDIA_ROOT"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _json_scalar(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def resolve_brand_id(name: str | None) -> int | None:
    """按品牌字典解析品牌 ID。

    字典名称是「英文|中文」组合（如 CHANEL|香奈儿），模型只会返回单一写法，
    因此先精确匹配，再按 brand_aliases 拆出的别名段匹配（含括号缩写与同义词）。
    """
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
    if brand:
        return brand.id
    from app.services.fen95_base_data import brand_aliases

    target_aliases = brand_aliases(name)
    if not target_aliases:
        return None
    for candidate in db.session.scalars(
        select(ProductBrand).where(ProductBrand.status == "enabled")
    ).all():
        if brand_aliases(candidate.name) & target_aliases:
            return candidate.id
    return None


def _resolve_category_id(category_id: int | None, category_name: str | None, *hints: str | None) -> int | None:
    """按类目名匹配字典。名称不完全一致时，用标题和外观里出现的最具体类目。"""
    try:
        category_id = int(category_id) if category_id not in (None, "") else None
    except (TypeError, ValueError):
        category_id = None
    if category_id and db.session.get(ProductCategory, category_id):
        return category_id
    categories = db.session.scalars(
        select(ProductCategory).where(ProductCategory.status == "enabled")
    ).all()
    primary = (category_name or "").strip()
    for category in categories:
        if category.name == primary:
            return category.id
    haystack = " ".join(part.strip() for part in (primary, *hints) if part and str(part).strip())
    contained = [category for category in categories if category.name and category.name in haystack]
    if not contained:
        return None
    contained.sort(key=lambda category: len(category.name), reverse=True)
    return contained[0].id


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
    category_id = _resolve_category_id(
        fields.get("category_id"),
        _clip_text(fields.get("category"), 128),
        title,
        _clip_text(fields.get("style"), 128),
        _clip_text(fields.get("structure"), 255),
    )
    if submit_review and not category_id:
        raise ValueError("提交审核前请选择类目")
    brand_id = fields.get("brand_id") or resolve_brand_id(_clip_text(fields.get("brand"), 128))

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
        series=_clip_text(fields.get("series"), 128),
        article_no=_clip_text(fields.get("article_no"), 128),
        model_name=_clip_text(fields.get("model_name"), 128),
        color=_clip_text(fields.get("color"), 64),
        material=_clip_text(fields.get("material"), 128),
        specification=_clip_text(fields.get("specification") or fields.get("size_mark"), 255),
        condition_grade=_condition_grade(fields.get("condition_grade")),
        defects=_clip_text(fields.get("defects"), 1000),
        description=_clip_text(fields.get("description"), 1000),
        review_status="pending_review" if submit_review else "draft",
        lifecycle_status="available",
        source_type=source_type,
        attributes={
            "platform_status": "unknown",
            "recognition_result_id": recognition_result_id,
            "authenticity": "UNKNOWN",
            **(
                {
                    "appearance": {
                        code: text
                        for code in ("secondary_color", "pattern", "style", "structure", "size_mark")
                        if (text := _clip_text(fields.get(code), 128))
                    }
                }
            ),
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

    raw_on_hand = fields.get("on_hand")
    try:
        on_hand = int(1 if raw_on_hand in (None, "") else raw_on_hand)
    except (TypeError, ValueError):
        raise ValueError("库存数量无效") from None
    from app.services.inventory import InventoryError, ensure_opening_stock

    try:
        ensure_opening_stock(
            sku.id,
            on_hand,
            event_key=f"inbound:product:{product.product_no}",
            operator_id=user_id,
            remark="识别确认入库",
        )
    except InventoryError as exc:
        raise ValueError(exc.message) from exc
    return product


def _clip_text(value: Any, limit: int) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "unknown", "未知", "无法判断", "不详", "n/a"}:
        return None
    return text[:limit]


def _confidence(value: Any, *, unknown: bool) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return 0.2 if unknown else None
    number = round(float(value), 4)
    if number < 0 or number > 1:
        return None
    if unknown:
        return min(number, 0.39)
    return number


def _appearance_value(raw: Any) -> tuple[str | None, str]:
    if isinstance(raw, dict):
        basis = "inference" if str(raw.get("basis") or "").strip().lower() == "inference" else "visual"
        return _clip_text(raw.get("value"), 255), basis
    return _clip_text(raw, 255), "visual"


def _condition_grade(value: Any) -> str | None:
    text = _clip_text(value, 32)
    if text is None:
        return None
    return CONDITION_GRADES.get(text) or CONDITION_GRADES.get(text.upper())


def _normalize_defects(raw: Any) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    if isinstance(raw, list):
        for row in raw:
            if not isinstance(row, dict):
                continue
            item = str(row.get("item") or row.get("type") or "").strip()
            if item not in DEFECT_ITEMS:
                continue
            status = str(row.get("status") or "").strip()
            if status not in {"观察到", "未见", "未检查"}:
                status = "未检查"
            detail = _clip_text(row.get("detail"), 200) if status == "观察到" else None
            found[item] = {"item": item, "status": status, "detail": detail}
    return [found.get(item) or {"item": item, "status": "未检查", "detail": None} for item in DEFECT_ITEMS]


DESCRIPTION_CAPTION_MARKERS = (
    "图片展示",
    "图中",
    "照片显示",
    "图像中",
    "从图片",
    "如图所示",
    "画面展示",
    "图片中",
    "照片中",
    "可见一条",
    "可见一只",
    "可见一款",
)

CONDITION_INTRO = {
    "S": "成色接近全新，整体状态优秀。",
    "A": "成色近新，使用痕迹较少。",
    "B": "成色良好，有轻微使用痕迹。",
    "C": "有明显使用痕迹，适合日常搭配。",
    "D": "磨损较重，细节请结合实拍图确认。",
}


def _is_image_caption_description(text: str | None) -> bool:
    stripped = (text or "").strip()
    if not stripped:
        return True
    head = stripped[:32]
    return any(marker in head for marker in DESCRIPTION_CAPTION_MARKERS)


def compose_product_description(values: dict[str, Any]) -> str | None:
    """根据已识别字段拼装二手商品介绍，避免识图式描述。"""
    parts: list[str] = []
    identity: list[str] = []
    for key in ("brand", "series", "model_name", "category"):
        value = values.get(key)
        if value and value not in identity:
            identity.append(str(value))
    title = values.get("title")
    if identity:
        parts.append(f"{' '.join(identity)}。")
    elif title:
        parts.append(f"{title}。")

    traits: list[str] = []
    if values.get("color"):
        traits.append(f"{values['color']}配色")
    if values.get("material"):
        traits.append(str(values["material"]))
    if values.get("pattern"):
        traits.append(str(values["pattern"]))
    if values.get("structure"):
        traits.append(str(values["structure"]))
    if values.get("style"):
        traits.append(str(values["style"]))
    if values.get("size_mark"):
        traits.append(f"规格 {values['size_mark']}")
    if traits:
        parts.append("采用" + "、".join(traits) + "。" if len(traits) > 1 else f"{traits[0]}。")

    grade = values.get("condition_grade")
    if grade in CONDITION_INTRO:
        parts.append(CONDITION_INTRO[grade])
    defects = values.get("defects")
    if defects:
        parts.append(f"瑕疵情况：{defects}。")
    elif parts:
        parts.append("更多细节请参考实拍图。")

    text = "".join(parts).strip()
    return _clip_text(text, FIELD_LIMITS["description"]) if text else None


def _finalize_product_description(values: dict[str, Any]) -> str | None:
    raw = values.get("description")
    if raw and not _is_image_caption_description(raw):
        return _clip_text(raw, FIELD_LIMITS["description"])
    composed = compose_product_description(values)
    if composed:
        return composed
    if raw and str(raw).strip().upper() != "UNKNOWN":
        return _clip_text(raw, FIELD_LIMITS["description"])
    return None


def _defect_text(defects: list[dict[str, Any]]) -> str | None:
    observed = []
    for row in defects:
        if row["status"] != "观察到":
            continue
        observed.append(f"{row['item']}：{row['detail']}" if row["detail"] else row["item"])
    if not observed:
        return None
    return "；".join(observed)[:1000]


def _normalize_aspect_meta(aspects: list[Any] | None) -> list[dict[str, Any]]:
    """把前端传来的类目属性整理成 {name, name_zh, values} 列表。

    values 支持字符串或 {value, value_zh} 两种写法（后者用于把模型输出对齐到
eBay 属性可选值），并限制条数避免提示词过长。
    """
    meta: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in aspects or []:
        if isinstance(item, str):
            name, name_zh, raw_values = item.strip()[:64], "", []
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()[:64]
            name_zh = str(item.get("name_zh") or "").strip()[:64]
            raw_values = item.get("values") if isinstance(item.get("values"), list) else []
        else:
            continue
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        values: list[dict[str, str]] = []
        for entry in raw_values[:200]:
            if isinstance(entry, dict):
                value = str(entry.get("value") or "").strip()[:128]
                value_zh = str(entry.get("value_zh") or "").strip()[:128]
            else:
                value, value_zh = str(entry).strip()[:128], ""
            if value:
                values.append({"value": value, "value_zh": value_zh})
        meta.append({"name": name, "name_zh": name_zh, "values": values})
    return meta


def _snap_aspect_value(text: str, values: list[dict[str, str]]) -> str | None:
    """把模型给出的自由文本对齐到 eBay 属性可选值。

    属性有可选值时，对不上任何枚举的自由文本一律丢弃（模型常把整段描述句
    误填给 Size 等枚举属性）；属性本身没有可选值时才保留原文。
    """
    if not values:
        return text
    lowered = text.lower()
    for entry in values:
        if entry["value"].lower() == lowered:
            return entry["value"]
    for entry in values:
        value_zh = str(entry.get("value_zh") or "")
        if value_zh and value_zh == text:
            return entry["value"]
    # 描述性长文本不做包含匹配，避免整段描述碰巧命中枚举子串
    if len(text) <= 40:
        for entry in values:
            value = entry["value"]
            if lowered and (lowered in value.lower() or value.lower() in lowered):
                return value
    return None


def _chinese_platform_text(text: str) -> str | None:
    """95分/小程序自由文本只回填中文；尺寸数字保留并转换常用英文单位。"""
    normalized = re.sub(r"(?i)(?<=\d)\s*cm\b", " 厘米", text)
    normalized = re.sub(r"(?i)(?<=\d)\s*mm\b", " 毫米", normalized)
    return normalized if not re.search(r"[A-Za-z]", normalized) else None


def parse_recognition_payload(
    text: str,
    evidence_image_id: int | None = None,
    aspects: list[Any] | None = None,
) -> dict[str, Any]:
    """把模型返回的 JSON 整理成可审核字段。不确定的值记为空，不补造商品信息。

    aspects 非空时为当前类目的动态属性（支持名称字符串或带可选值的对象）：
    只保留模型返回的对应键值，键名大小写不敏感并兼容中文属性名，
    有可选值时把模型输出对齐到 eBay 枚举值；UNKNOWN 或缺省不写入。
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError("模型返回无法解析") from exc
    if not isinstance(payload, dict):
        raise ValueError("模型返回无法解析")

    appearance = payload.get("appearance") if isinstance(payload.get("appearance"), dict) else {}
    brand_evidence = payload.get("brand_evidence") if isinstance(payload.get("brand_evidence"), dict) else {}
    confidence_map = payload.get("confidence") if isinstance(payload.get("confidence"), dict) else {}
    defects = _normalize_defects(payload.get("defects"))
    values: dict[str, Any] = {
        "title": _clip_text(payload.get("title"), FIELD_LIMITS["title"]),
        "brand": _clip_text(payload.get("brand"), FIELD_LIMITS["brand"]),
        "category": _clip_text(payload.get("category"), FIELD_LIMITS["category"]),
        "series": _clip_text(payload.get("series"), FIELD_LIMITS["series"]),
        "model_name": _clip_text(payload.get("model_name"), FIELD_LIMITS["model_name"]),
        "article_no": _clip_text(payload.get("article_no"), FIELD_LIMITS["article_no"]),
        "condition_grade": _condition_grade(payload.get("condition_grade")),
        "defects": _defect_text(defects),
        "description": _clip_text(payload.get("description"), FIELD_LIMITS["description"]),
        "logo_visible": "可见" if brand_evidence.get("logo_visible") is True else ("未见" if brand_evidence.get("logo_visible") is False else None),
        "brand_features": _clip_text(brand_evidence.get("features"), FIELD_LIMITS["brand_features"]),
    }
    bases = {code: "vision" for code in BASIC_FIELD_CODES}
    bases["article_no"] = "ocr"
    bases["size_mark"] = "ocr"
    for code in APPEARANCE_CODES:
        value, basis = _appearance_value(appearance.get(code))
        target = "color" if code == "primary_color" else code
        values[target] = _clip_text(value, FIELD_LIMITS[target])
        bases[target] = "inference" if basis == "inference" else bases[target]
        if code == "primary_color" and "color" not in confidence_map and "primary_color" in confidence_map:
            confidence_map["color"] = confidence_map["primary_color"]

    # 尺寸标识只接受短标记（如 25cm、30 x 20 cm）；描述性长文本/含标点的内容视为无效，
    # 避免被当成「规格」写入尺寸属性
    size_mark = values.get("size_mark")
    if size_mark and (len(size_mark) > 40 or re.search(r"[，。；、]", size_mark)):
        values["size_mark"] = None

    values["description"] = _finalize_product_description(values)

    fields: dict[str, Any] = {}
    for code in BASIC_FIELD_CODES:
        value = values.get(code)
        fields[code] = {
            "value": value,
            "confidence": _confidence(confidence_map.get(code), unknown=value is None),
            "source": bases.get(code, "vision"),
            "review_required": True,
            "evidence_image_id": evidence_image_id,
        }
    extra_raw = payload.get("extra_aspects") if isinstance(payload.get("extra_aspects"), dict) else {}
    extra_lookup = {
        str(key).strip().lower(): value for key, value in extra_raw.items() if str(key).strip()
    }
    extra_aspects: dict[str, str] = {}
    for aspect in _normalize_aspect_meta(aspects):
        name = aspect["name"]
        candidates = [extra_raw.get(name), extra_lookup.get(name.lower())]
        if aspect["name_zh"]:
            candidates.append(extra_lookup.get(aspect["name_zh"].lower()))
        text_value = None
        for candidate in candidates:
            text_value = _clip_text(candidate, 128)
            if text_value:
                break
        if not text_value or text_value.upper() == "UNKNOWN":
            continue
        if name.startswith(("fen95:", "wechat_mp:")) and not aspect["values"]:
            text_value = _chinese_platform_text(text_value)
            if not text_value:
                continue
        snapped = _snap_aspect_value(text_value, aspect["values"])
        if snapped:
            extra_aspects[name] = snapped
    return {
        "fields": fields,
        "extra_aspects": extra_aspects,
        "defects": defects,
        "authenticity": "UNKNOWN",
        "image_quality": "good",
        "similar_products": [],
        "review_required": True,
        "provider_mode": "model",
    }


# 枚举属性的识别提示：补充字段语义与判断依据，避免模型对可推断的字段一律返回 UNKNOWN
_ASPECT_NAME_HINTS: dict[str, str] = {
    "size": (
        "尺寸等级而非具体厘米数，按包体大小选择最接近的等级：Nano/Micro 约 15cm 以下、"
        "Mini 约 15-20cm、Small 约 20-26cm、Medium 约 26-31cm、Large 约 31-38cm、"
        "Extra Large 约 38cm 以上；可结合识别出的型号常见尺寸与图片比例推断，"
        "不要因为无法精确测量就返回 UNKNOWN"
    ),
    "bag height": "包身高度，按图片比例估算厘米数值（如 20 cm）",
    "bag width": "包身宽度，按图片比例估算厘米数值（如 25 cm）",
    "bag depth": "包身厚度，按图片比例估算厘米数值（如 10 cm）",
    "handle style": "手柄/肩带样式，按可见设计选择",
    "hardware color": "五金颜色，按可见金属件颜色选择",
    "closure": "闭合方式，按可见开口与五金件选择",
    "department": "适用人群，按商品定位选择",
    "pattern": "图案纹样，按可见表面选择",
    "style": "款式风格，按包型选择最接近的一项",
}


def _aspect_prompt_labels(aspect_meta: list[dict[str, Any]]) -> list[str]:
    """把类目属性拼成提示词条目：名称 + 语义提示 + 可选值。"""
    labels = []
    for item in aspect_meta:
        label = f"{item['name']}（{item['name_zh']}）" if item["name_zh"] else item["name"]
        hint = _ASPECT_NAME_HINTS.get(item["name"].strip().lower())
        if hint:
            label += "，" + hint
        if item["values"]:
            allowed = "、".join(
                entry["value"] + (f"（{entry['value_zh']}）" if entry.get("value_zh") else "")
                for entry in item["values"]
            )
            label += f"，可选值：{allowed}"
        labels.append(label)
    return labels


def load_model_settings() -> dict[str, Any]:
    """读取系统设置中的模型配置。未启用时识别任务回退演示模式。"""
    rows = {
        row.config_key: row.config_value
        for row in db.session.scalars(
            select(SystemConfig).where(SystemConfig.config_key.like("ai.model.%"))
        ).all()
    }
    enabled = rows.get("ai.model.enabled") is True
    try:
        temperature = float(rows.get("ai.model.temperature") if rows.get("ai.model.temperature") is not None else 0.2)
    except (TypeError, ValueError):
        temperature = 0.2
    try:
        max_tokens = int(rows.get("ai.model.max_tokens") or 2048)
    except (TypeError, ValueError):
        max_tokens = 2048
    return {
        "enabled": enabled,
        "provider": str(rows.get("ai.model.provider") or "").strip() or "custom",
        "name": str(rows.get("ai.model.name") or "").strip() or "recognition-v0",
        "base_url": str(rows.get("ai.model.base_url") or "").strip().rstrip("/"),
        "api_key": str(rows.get("ai.model.api_key") or "").strip(),
        "vision": rows.get("ai.model.vision") is not False,
        "temperature": min(max(temperature, 0), 2),
        "max_tokens": min(max(max_tokens, 256), 8192),
    }


def model_runtime() -> tuple[str, str]:
    settings = load_model_settings()
    if settings["enabled"]:
        return settings["provider"], settings["name"]
    return "mock", "recognition-v0"


def _model_request_summary(body: dict[str, Any]) -> dict[str, Any]:
    """模型请求摘要：不落完整提示词与图片 base64，仅记录关键参数与规模。"""
    messages = body.get("messages") or []
    images = 0
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            images += sum(1 for part in content if isinstance(part, dict) and part.get("type") == "image_url")
    response_format = body.get("response_format")
    return {
        "model": body.get("model"),
        "temperature": body.get("temperature"),
        "max_tokens": body.get("max_tokens"),
        "messages": len(messages),
        "images": images,
        "response_format": response_format.get("type") if isinstance(response_format, dict) else None,
    }


def _model_response_summary(parsed: dict[str, Any]) -> dict[str, Any]:
    """模型响应摘要：用量令牌数与输出内容预览（截断）。"""
    usage = parsed.get("usage") if isinstance(parsed.get("usage"), dict) else {}
    content: Any = ""
    try:
        content = parsed["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        content = ""
    if isinstance(content, list):
        content = "".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return {
        "usage": {key: usage.get(key) for key in ("prompt_tokens", "completion_tokens", "total_tokens") if key in usage},
        "content": str(content)[:800],
    }


def _post_chat(
    settings: dict[str, Any],
    body: dict[str, Any],
    *,
    timeout: float = 90,
    max_attempts: int = 3,
) -> dict[str, Any]:
    url = f"{settings['base_url']}/chat/completions"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {settings['api_key']}",
        "Content-Type": "application/json",
    }
    # 接口追踪：模型调用同样落 api_traces（path 以 model:// 开头），成功与失败都记
    from app.services.tracing import record_model_call

    started = time.perf_counter()
    provider = str(settings.get("provider") or "custom")
    model_name = str(settings.get("name") or "")
    request_summary = _model_request_summary(body)

    def trace_call(
        status: str,
        status_code: int,
        *,
        error: str | None = None,
        parsed: dict[str, Any] | None = None,
    ) -> None:
        record_model_call(
            provider=provider,
            model=model_name,
            status=status,
            status_code=status_code,
            duration_ms=int((time.perf_counter() - started) * 1000),
            request_summary=request_summary,
            response_summary=_model_response_summary(parsed) if parsed is not None else None,
            error=error,
        )

    # 视觉识别请求耗时长，网络层偶发 TLS 断连（如 SSL EOF）或网关 5xx，自动退避重试
    attempts = max(1, max_attempts)
    raw: bytes | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(2_000_000)
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read(500).decode("utf-8", errors="replace")
            if exc.code >= 500 and attempt < attempts - 1:
                time.sleep(2 * (attempt + 1))
                continue
            trace_call("failed", exc.code, error=f"模型接口返回 {exc.code}：{detail[:180]}")
            raise ValueError(f"模型接口返回 {exc.code}：{detail[:180]}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt < attempts - 1:
                time.sleep(2 * (attempt + 1))
                continue
            reason = getattr(exc, "reason", None) or exc
            detail = " ".join(str(reason).split())
            secret = settings.get("api_key") or ""
            if secret:
                detail = detail.replace(secret, "")
            detail = detail[:160]
            message = f"模型识别超时或无法连接（已重试 {attempts - 1} 次）"
            if detail:
                message = f"{message}：{detail}"
            trace_call("failed", 504, error=message)
            raise ValueError(message) from exc
    if raw is None:
        trace_call("failed", 504, error="模型识别超时或无法连接")
        raise ValueError("模型识别超时或无法连接")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        trace_call("failed", 502, error="模型接口返回无法解析")
        raise ValueError("模型接口返回无法解析") from exc
    if not isinstance(parsed, dict):
        trace_call("failed", 502, error="模型接口返回无法解析")
        raise ValueError("模型接口返回无法解析")
    trace_call("succeeded", 200, parsed=parsed)
    return parsed


def recognize_with_model(
    settings: dict[str, Any],
    images: list[AiRecognitionImage],
    aspects: list[dict[str, str]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not settings["base_url"] or not settings["api_key"]:
        raise ValueError("模型已启用，但未配置 API 地址或密钥")
    if not settings["vision"]:
        raise ValueError("模型未开启图片视觉输入")
    category_names = db.session.scalars(
        select(ProductCategory.name)
        .where(ProductCategory.status == "enabled")
        .order_by(ProductCategory.name)
    ).all()
    brand_names = db.session.scalars(
        select(ProductBrand.name)
        .where(ProductBrand.status == "enabled")
        .order_by(ProductBrand.name)
    ).all()
    instruction = "这些图片属于同一件商品。只根据可见内容识别，无法确定的字段返回 UNKNOWN。"
    if category_names:
        instruction += " 商品类目必须从以下已有类目中选择最具体的一项，不要自造名称：" + "、".join(category_names) + "。"
    if brand_names:
        instruction += " 品牌优先从以下已有品牌中选择，沿用字典名称（「英文|中文」）：" + "、".join(brand_names) + "。"
    instruction += (
        " 判断品牌可结合可见 Logo、五金刻字、拉链头与铭牌标识，以及品牌的经典设计元素"
        "（如 Delvaux 的 D 形扣、Gucci 马衔扣、Chanel 双 C 扣、Hermès H 扣、Bottega Veneta 编织工艺）；"
        "只要图片证据足以支持某一品牌，就必须给出品牌名，不要因过度谨慎而一律返回 UNKNOWN；"
        "仅当完全无品牌线索时才返回 UNKNOWN。"
    )
    aspect_meta = _normalize_aspect_meta(aspects)
    if aspect_meta:
        labels = _aspect_prompt_labels(aspect_meta)
        instruction += (
            " 当前平台类目还要求以下属性，请逐项从图片中提取："
            + "；".join(labels)
            + "。在返回 JSON 中增加 extra_aspects 对象，键必须使用给出的属性名原样（含平台前缀）；"
            "有可选值的属性，值必须从给出的可选值中选择，不得输出描述性文字；"
            "95分和小程序属性的自由文本值必须使用中文（数字、尺寸可保留），不得输出英文单词；"
            "若候选值同时有中文和英文，95分和小程序优先选择中文候选；枚举 ID 和平台要求的原值保持不变；"
            "确实无法从图片判断时才返回 UNKNOWN，不要无故留空。"
        )
    content: list[dict[str, Any]] = [{"type": "text", "text": instruction}]
    for image in images[:8]:
        payload = (recognition_media_root() / image.object_key).read_bytes()
        encoded = base64.b64encode(payload).decode("ascii")
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{image.mime_type};base64,{encoded}"},
        })
    body = {
        "model": settings["name"],
        "temperature": settings["temperature"],
        "max_tokens": settings["max_tokens"],
        "enable_thinking": False,
        "messages": [
            {"role": "system", "content": RECOGNITION_PROMPT},
            {"role": "user", "content": content},
        ],
        "response_format": {"type": "json_object"},
    }
    try:
        response = _post_chat(settings, body)
    except ValueError as exc:
        if "400" not in str(exc):
            raise
        body.pop("response_format", None)
        response = _post_chat(settings, body)
    try:
        message = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("模型没有返回识别内容") from exc
    if isinstance(message, list):
        message = "".join(str(part.get("text") or "") for part in message if isinstance(part, dict))
    normalized = parse_recognition_payload(str(message), images[0].id if images else None, aspect_meta)
    usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
    raw = {
        "mode": "model",
        "model": settings["name"],
        "content": str(message)[:4000],
        "usage": {key: usage.get(key) for key in ("prompt_tokens", "completion_tokens", "total_tokens") if key in usage},
    }
    return normalized, raw


def apply_product_profile(product: Product, profile: dict[str, Any] | None) -> None:
    """把识别出的基本信息写到商品上。字典里没有的品牌和类目保留原文，不新建字典项。"""
    if not profile:
        return
    brand_name = _clip_text(profile.get("brand"), 128)
    category_name = _clip_text(profile.get("category"), 128)
    attributes = dict(product.attributes or {})
    brand_id = profile.get("brand_id")
    try:
        brand_id = int(brand_id) if brand_id not in (None, "") else None
    except (TypeError, ValueError):
        brand_id = None
    if brand_id and db.session.get(ProductBrand, brand_id):
        product.brand_id = brand_id
    elif brand_name:
        matched_brand = resolve_brand_id(brand_name)
        if matched_brand:
            product.brand_id = matched_brand
        else:
            attributes["brand_text"] = brand_name
    category_id = profile.get("category_id")
    try:
        category_id = int(category_id) if category_id not in (None, "") else None
    except (TypeError, ValueError):
        category_id = None
    if category_id and db.session.get(ProductCategory, category_id):
        product.category_id = category_id
    elif category_name:
        matched_category = _resolve_category_id(
            None,
            category_name,
            product.title,
            profile.get("style"),
            profile.get("structure"),
        )
        if matched_category:
            product.category_id = matched_category
        else:
            attributes["category_text"] = category_name
    for code, limit in (
        ("series", 128),
        ("article_no", 128),
        ("model_name", 128),
        ("color", 64),
        ("material", 128),
        ("specification", 255),
        ("condition_grade", 32),
    ):
        value = _clip_text(profile.get(code), limit)
        if value:
            setattr(product, code, value)
    size_mark = _clip_text(profile.get("size_mark"), 64)
    structure = _clip_text(profile.get("structure"), 255)
    if not product.specification and size_mark:
        product.specification = size_mark
    appearance = {
        code: text
        for code in ("secondary_color", "pattern", "style", "structure", "size_mark")
        if (text := _clip_text(profile.get(code), 128))
    }
    if appearance:
        attributes["appearance"] = appearance
    defect_checks = profile.get("defect_checks")
    if isinstance(defect_checks, list):
        attributes["defect_checks"] = defect_checks
    defects = _clip_text(profile.get("defects"), 1000)
    description = _clip_text(profile.get("description"), 1000)
    if defects:
        product.defects = defects
    if description:
        product.description = description
    if profile.get("recognized"):
        attributes["recognized"] = True
        attributes["authenticity"] = "UNKNOWN"
        product.source_type = "ai"
    product.attributes = attributes


def run_recognition_task(
    task: AiRecognitionTask,
    images: list[AiRecognitionImage],
    user_id: int | None,
    aspects: list[dict[str, str]] | None = None,
) -> AiRecognitionResult:
    task.status = "running"
    db.session.flush()
    settings = load_model_settings()
    started = time.perf_counter()
    error = None
    if settings["enabled"]:
        try:
            normalized, raw = recognize_with_model(settings, images, aspects)
            provider, model_name = settings["provider"], settings["name"]
            status = "succeeded"
        except ValueError as exc:
            error = str(exc)[:1000]
            normalized = build_mock_normalized(images)
            normalized["provider_mode"] = "error"
            normalized["fields"]["title"]["value"] = None
            raw = {"mode": "error", "error": error}
            provider, model_name = settings["provider"], settings["name"]
            status = "failed"
    else:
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
        raw = {"mode": "mock"}
        provider, model_name = "mock", "recognition-v0"
        status = "succeeded"
    latency_ms = max(int((time.perf_counter() - started) * 1000), 1)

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
        raw_result=raw,
        normalized_result=normalized,
        image_quality=normalized["image_quality"],
        cost=Decimal("0"),
        latency_ms=120 if raw.get("mode") == "mock" else latency_ms,
    )
    db.session.add(result)
    db.session.flush()
    create_recognition_fields(result.id, normalized)

    task.status = status
    task.provider = provider
    task.model_version = model_name
    task.prompt_version = "prd-v2"
    task.image_count = len(images)
    task.error = error
    task.input_hash = hashlib.sha256(
        "".join(image.sha256 for image in images).encode("utf-8")
    ).hexdigest()
    if task.job_id:
        job = db.session.get(Job, task.job_id)
        if job:
            job.status = status
            job.error = error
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
        "error": task.error if task else None,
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
        "extra_aspects": normalized.get("extra_aspects") or {},
        "similar_products": normalized.get("similar_products") or [],
        "confirmed_product_id": result.confirmed_product_id,
    }
