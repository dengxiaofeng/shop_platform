"""挂售商品详情图文模版（HTML + 纯文本）。"""

from __future__ import annotations

import html
import re
from typing import Any

from flask import current_app, has_app_context

from app.models.entities import Product, ProductImage
from sqlalchemy import select

from app.extensions import db

_TAG_RE = re.compile(r"<[^>]+>")
MIN_GALLERY_IMAGES = 5
MAX_LISTING_IMAGES = 12


def _public_base_url() -> str:
    if not has_app_context():
        return ""
    return str(current_app.config.get("PUBLIC_API_BASE_URL") or "").strip().rstrip("/")


def public_product_image_url(product_id: int, image_id: int) -> str | None:
    base = _public_base_url()
    if not base:
        return None
    return f"{base}/api/v1/public/product-images/{product_id}/{image_id}.jpg"


def collect_listing_image_urls(product_id: int, extra_urls: list[str] | None = None) -> list[str]:
    urls: list[str] = []
    for url in extra_urls or []:
        text = str(url).strip()
        if text.startswith("https://") and text not in urls:
            urls.append(text)
    rows = db.session.scalars(
        select(ProductImage)
        .where(ProductImage.product_id == product_id)
        .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)
    ).all()
    for row in rows:
        public_url = public_product_image_url(product_id, row.id)
        if public_url and public_url not in urls:
            urls.append(public_url)
    attrs = {}
    product = db.session.get(Product, product_id)
    if product and isinstance(product.attributes, dict):
        attrs = product.attributes
    source_detail = attrs.get("source_detail") if isinstance(attrs.get("source_detail"), dict) else {}
    for key in (
        "detail_image_urls",
        "flaw_image_urls",
        "fen95_general_imgs",
        "cover_image_urls",
    ):
        raw = attrs.get(key)
        if not isinstance(raw, list):
            raw = source_detail.get("product_images") if key == "detail_image_urls" else None
        if key == "flaw_image_urls" and not isinstance(raw, list):
            raw = source_detail.get("flaw_images")
        if not isinstance(raw, list):
            continue
        for item in raw:
            text = str(item.get("url") if isinstance(item, dict) else item.get("image_url") if isinstance(item, dict) else item or "").strip()
            if text.startswith("https://") and text not in urls:
                urls.append(text)
    return urls[:MAX_LISTING_IMAGES]


def ensure_minimum_gallery_urls(urls: list[str], minimum: int = MIN_GALLERY_IMAGES) -> list[str]:
    """图文详情至少展示 minimum 张图（不足时用已有图轮换补齐）。"""
    unique = list(dict.fromkeys(url for url in urls if url))
    if not unique:
        return []
    if len(unique) >= minimum:
        return unique[:MAX_LISTING_IMAGES]
    expanded = list(unique)
    index = 0
    while len(expanded) < minimum:
        expanded.append(unique[index % len(unique)])
        index += 1
    return expanded[:MAX_LISTING_IMAGES]


def strip_html_text(value: str) -> str:
    text = _TAG_RE.sub(" ", value or "")
    return re.sub(r"\s+", " ", text).strip()


def _spec_rows(product: Product, *, lang: str) -> list[tuple[str, str]]:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    en = lang == "en"

    def label(zh: str, en_l: str) -> str:
        return en_l if en else zh

    def val(*candidates: Any) -> str:
        for item in candidates:
            text = str(item or "").strip()
            if text:
                return text
        return ""

    rows: list[tuple[str, str]] = []
    mapping = [
        (label("品牌", "Brand"), val(product.brand_id and _brand_name(product.brand_id), attrs.get("brand_text"))),
        (label("系列", "Series"), val(product.series)),
        (label("型号", "Model"), val(product.model_name, product.article_no)),
        (label("成色", "Condition"), val(product.condition_grade, attrs.get("condition_text"))),
        (label("颜色", "Color"), val(product.color)),
        (label("材质", "Material"), val(product.material)),
        (label("规格", "Size / Spec"), val(product.specification)),
    ]
    for name, value in mapping:
        if value:
            rows.append((name, value))
    return rows


def _brand_name(brand_id: int) -> str:
    from app.models.entities import ProductBrand

    row = db.session.get(ProductBrand, brand_id)
    return str(row.name).strip() if row and row.name else ""


def _paragraphs(product: Product, *, lang: str) -> list[str]:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    en = lang == "en"
    paragraphs: list[str] = []
    if en:
        paragraphs.append(
            "Authentic pre-owned luxury item from our curated inventory. "
            "Please review all photos for condition and details."
        )
        if product.description and not re.search(r"[\u4e00-\u9fff]", product.description):
            paragraphs.append(product.description.strip())
        elif attrs.get("condition_description") and not re.search(
            r"[\u4e00-\u9fff]", str(attrs.get("condition_description"))
        ):
            paragraphs.append(str(attrs["condition_description"]).strip())
        accessories = attrs.get("accessories")
        if accessories:
            paragraphs.append(f"Includes: {accessories}")
    else:
        paragraphs.append("商品为二手奢侈品，实物照片已展示细节，请仔细查看成色与配件说明。")
        if product.description:
            paragraphs.append(str(product.description).strip())
        elif attrs.get("condition_description"):
            paragraphs.append(str(attrs["condition_description"]).strip())
        accessories = attrs.get("accessories")
        if accessories:
            paragraphs.append(f"配件：{accessories}")
    return [row for row in paragraphs if row]


def build_listing_description_template(
    product: Product,
    *,
    lang: str = "en",
    image_urls: list[str] | None = None,
) -> dict[str, Any]:
    """生成挂售用图文详情。"""
    lang_key = "en" if str(lang).lower().startswith("en") else "zh"
    raw_urls = collect_listing_image_urls(product.id, image_urls)
    urls = ensure_minimum_gallery_urls(raw_urls)
    specs = _spec_rows(product, lang=lang_key)
    paragraphs = _paragraphs(product, lang=lang_key)

    title = product.title or product.product_no or f"Product #{product.id}"
    heading = html.escape(title)

    spec_html = "".join(
        f"<tr><th style='text-align:left;padding:6px 10px;border-bottom:1px solid #eee;width:28%'>{html.escape(k)}</th>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #eee'>{html.escape(v)}</td></tr>"
        for k, v in specs
    )
    spec_block = (
        f"<table style='width:100%;border-collapse:collapse;font-size:14px;margin:16px 0'>{spec_html}</table>"
        if spec_html
        else ""
    )
    body_html = "".join(f"<p style='margin:12px 0;line-height:1.6'>{html.escape(p)}</p>" for p in paragraphs)
    gallery = "".join(
        f"<figure style='margin:16px 0'><img src='{html.escape(url)}' alt='{heading} — Photo {index + 1}' "
        f"style='max-width:100%;height:auto;border-radius:8px' loading='lazy'/>"
        f"<figcaption style='font-size:12px;color:#666;margin-top:6px'>Photo {index + 1}</figcaption></figure>"
        for index, url in enumerate(urls)
    )
    document = (
        f"<div style='font-family:Georgia,serif;color:#111;max-width:720px'>"
        f"<h2 style='font-size:20px;margin:0 0 8px'>{heading}</h2>"
        f"{spec_block}{body_html}"
        f"<section style='margin-top:20px'>{gallery}</section></div>"
    )

    plain_parts = [strip_html_text(document)]
    if urls:
        plain_parts.append("Images: " + ", ".join(urls))
    plain_text = "\n\n".join(part for part in plain_parts if part)

    suggested_title_en = ""
    if lang_key == "en":
        brand = next((v for k, v in specs if k == "Brand"), "")
        parts = [part for part in (brand, product.model_name, product.color, product.material) if part]
        if parts:
            suggested_title_en = " ".join(parts)[:80]
        else:
            suggested_title_en = strip_html_text(title)[:80]

    return {
        "lang": lang_key,
        "html": document,
        "plain_text": plain_text,
        "image_urls": urls,
        "suggested_title_en": suggested_title_en,
        "needs_public_images": bool(not urls and product.id),
        "image_count": len(urls),
        "unique_image_count": len(dict.fromkeys(raw_urls)),
    }