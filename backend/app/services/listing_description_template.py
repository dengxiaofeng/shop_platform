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
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_H2_SPLIT_RE = re.compile(r"(?=<h2\b)", re.IGNORECASE)
MIN_GALLERY_IMAGES = 5
MAX_LISTING_IMAGES = 12
# eBay Inventory API product.description 字符上限（含 HTML）
EBAY_DESCRIPTION_HTML_LIMIT = 4000


def _public_base_url() -> str:
    if not has_app_context():
        return ""
    return str(current_app.config.get("PUBLIC_API_BASE_URL") or "").strip().rstrip("/")


def public_product_image_url(product_id: int, image_id: int, *, object_key: str | None = None) -> str | None:
    if object_key:
        from app.services.product_media_storage import public_image_url

        cos_url = public_image_url(object_key)
        if cos_url:
            return cos_url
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
        public_url = public_product_image_url(product_id, row.id, object_key=row.object_key)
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
            if isinstance(item, dict):
                text = str(item.get("image_url") or item.get("url") or "").strip()
            else:
                text = str(item or "").strip()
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


def contains_cjk(value: str) -> bool:
    return bool(_CJK_RE.search(value or ""))


def _drop_h2_blocks(html_doc: str, headings: tuple[str, ...]) -> str:
    """删除指定标题（h2）起始的整块内容（到下一个 h2 前）。"""
    parts = _H2_SPLIT_RE.split(html_doc)
    lowered = tuple(head.lower() for head in headings)
    kept: list[str] = []
    for part in parts:
        head = part[:300].lower()
        if part.lstrip().lower().startswith("<h2") and any(text in head for text in lowered):
            continue
        kept.append(part)
    return "".join(kept)


def _balance_divs(html_doc: str) -> str:
    opens = len(re.findall(r"<div\b", html_doc, re.IGNORECASE))
    closes = len(re.findall(r"</div>", html_doc, re.IGNORECASE))
    if opens > closes:
        html_doc += "</div>" * (opens - closes)
    return html_doc


def compact_ebay_description(html_doc: str, limit: int = EBAY_DESCRIPTION_HTML_LIMIT) -> str:
    """把描述 HTML 压缩到 eBay Inventory API 上限（4000 字符）。

    裁剪优先级：条款区 → 成色等级图例 → 成色状态小表 → 品牌横幅 → 最后逐张移除图片（从尾部）→ 硬截断。
    图片墙是买家查看细节的主要入口，尽量完整保留（此前从尾部删图导致只显示 3 张）。
    """
    doc = str(html_doc or "").strip()
    if len(doc) <= limit:
        return doc
    # 1) 移除条款区（eBay listing 本身展示物流/支付政策，冗余度最高）
    # 标题在 HTML 中经过实体转义（Payment &amp; Shipping），两种写法都要匹配
    doc = _drop_h2_blocks(
        doc,
        ("Read Before Order", "Payment &amp; Shipping", "Payment & Shipping", "下单须知", "支付与物流"),
    )
    if len(doc) <= limit:
        return _balance_divs(doc)
    # 2) 移除成色等级图例（买家只需看当前等级）
    doc = _drop_h2_blocks(doc, ("Condition Rank", "成色等级说明"))
    if len(doc) <= limit:
        return _balance_divs(doc)
    # 3) 移除成色状态小表（规格表已有 Condition 行）
    doc = _drop_h2_blocks(doc, ("Condition Status", "成色状态"))
    if len(doc) <= limit:
        return _balance_divs(doc)
    # 4) 移除品牌横幅（其中主图与图片墙首图重复）
    doc = re.sub(r"<header\b.*?</header>", "", doc, flags=re.DOTALL | re.IGNORECASE)
    if len(doc) <= limit:
        return _balance_divs(doc)
    # 5) 兜底：逐张移除图片（从最后一张开始），保证不超过上限
    while len(doc) > limit:
        imgs = list(_IMG_TAG_RE.finditer(doc))
        if not imgs:
            break
        last = imgs[-1]
        doc = doc[: last.start()] + doc[last.end():]
    if len(doc) <= limit:
        return _balance_divs(doc)
    # 6) 兜底：硬截断，避免切断标签
    cut = doc[: limit - 8]
    last_lt = cut.rfind("<")
    if last_lt > cut.rfind(">"):
        cut = cut[:last_lt]
    return _balance_divs(cut)


def _ascii_listing_text(*candidates: Any) -> str:
    """英文挂售模版用：取首个非空且不含 CJK 的文本。"""
    for item in candidates:
        text = str(item or "").strip()
        if text and not contains_cjk(text):
            return text
    return ""


def _translated_en(text: str, translations: dict[str, str] | None) -> str:
    translated = str((translations or {}).get(text) or "").strip()
    return translated if translated and not contains_cjk(translated) else ""


def _resolve_en_text(candidates: tuple[Any, ...], translations: dict[str, str] | None) -> str:
    """英文取值：优先非中文候选（原逻辑），全部为中文时使用 AI 译文。"""
    plain = _ascii_listing_text(*candidates)
    if plain:
        return plain
    if translations:
        for item in candidates:
            text = str(item or "").strip()
            if text and contains_cjk(text):
                translated = _translated_en(text, translations)
                if translated:
                    return translated
                return ""
    return ""


def _spec_entries(product: Product) -> list[tuple[str, str, tuple[Any, ...]]]:
    """规格表字段：(中文标签, 英文标签, 取值候选)。"""
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    listing_en = attrs.get("listing_en") if isinstance(attrs.get("listing_en"), dict) else {}
    brand_from_db = _brand_name(product.brand_id) if product.brand_id else ""
    return [
        ("品牌", "Brand", (listing_en.get("brand"), brand_from_db, attrs.get("brand_text"))),
        ("系列", "Series", (listing_en.get("series"), product.series)),
        ("型号", "Model", (listing_en.get("model"), product.model_name, product.article_no)),
        ("成色", "Condition", (listing_en.get("condition"), product.condition_grade, attrs.get("condition_text"))),
        ("颜色", "Color", (listing_en.get("color"), product.color)),
        ("材质", "Material", (listing_en.get("material"), product.material)),
        ("规格", "Size / Spec", (listing_en.get("specification"), product.specification)),
    ]


def _english_listing_heading(
    product: Product,
    specs: list[tuple[str, str]],
    translations: dict[str, str] | None = None,
) -> str:
    def tr(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        if not contains_cjk(text):
            return text
        return _translated_en(text, translations)

    # 优先使用商品名称（含中文时用 AI 译文），避免出现品牌+编号样式
    title_en = tr(product.title)
    if title_en:
        return title_en[:120]

    brand = next((value for label, value in specs if label == "Brand"), "")
    parts = [
        text
        for text in (
            brand,
            tr(product.model_name),
            tr(product.article_no),
            tr(product.series),
            tr(product.product_no),
        )
        if text
    ]
    if parts:
        return " ".join(parts)[:120]
    return f"Product #{product.id}"


def _spec_rows(
    product: Product,
    *,
    lang: str,
    translations: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    en = lang == "en"

    def val(*candidates: Any) -> str:
        for item in candidates:
            text = str(item or "").strip()
            if text:
                return text
        return ""

    rows: list[tuple[str, str]] = []
    for zh_label, en_label, candidates in _spec_entries(product):
        value = _resolve_en_text(candidates, translations) if en else val(*candidates)
        if value:
            rows.append((en_label if en else zh_label, value))
    return rows


def _brand_name(brand_id: int) -> str:
    from app.models.entities import ProductBrand

    row = db.session.get(ProductBrand, brand_id)
    return str(row.name).strip() if row and row.name else ""


def _paragraphs(
    product: Product,
    *,
    lang: str,
    translations: dict[str, str] | None = None,
) -> list[str]:
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    en = lang == "en"
    paragraphs: list[str] = []
    if en:
        paragraphs.append(
            "Authentic pre-owned luxury item from our curated inventory. "
            "Please review all photos for condition and details."
        )

        def tr(value: Any) -> str:
            text = str(value or "").strip()
            if not text:
                return ""
            if not contains_cjk(text):
                return text
            return _translated_en(text, translations)

        description_en = tr(product.description)
        condition_en = ""
        if not description_en:
            condition_en = tr(attrs.get("condition_description"))
        if description_en:
            paragraphs.append(description_en)
        elif condition_en:
            paragraphs.append(condition_en)
        accessories = _resolve_en_text(
            (attrs.get("listing_en", {}).get("accessories") if isinstance(attrs.get("listing_en"), dict) else None, attrs.get("accessories")),
            translations,
        )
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


# 参照 eBay 大卖家详情页实际渲染版式（其外链 CSS 未生效）：纯语义排版，
# 标题粗体无底色、表格无边框、内容垂直堆叠、图片单列全宽、成色列表无色块
_CONDITION_RANKS: list[tuple[str, str, str, str]] = [
    ("N", "new", "全新，带吊牌。", "[New] Brand new with tags."),
    ("S", "unused", "近全新 / 未使用，状态如新。", "[New / Unused] Item is as good as new."),
    ("SA", "mint", "几乎全新，可能有极轻微划痕或污渍。", "[Mint] Unused or barely used, may have some insignificant scratches or stains."),
    ("A", "excellent", "优秀，轻微使用痕迹。", "[Excellent] Used item, may have insignificant scratches and signs of usage."),
    ("AB", "very-good", "很好，少量轻微划痕及使用痕迹。", "[Very Good] Used item, has some insignificant scratches and other signs of usage."),
    ("B", "good", "良好，有刮痕、污渍和明显使用痕迹。", "[Good] Used item, has some scratches, stains and obvious signs of usage."),
    ("BC", "decent", "一般，有划痕、变色等可见使用痕迹。", "[Decent] Item has scratches, discoloration and other noticeable signs of usage."),
    ("C", "usable", "可用，有明显划痕、变色及重度使用痕迹。", "[Usable] Item has scratches, discoloration and other heavy signs of usage."),
    ("J", "junk", "废品，有需要修复的重度损伤。", "[Junk] Item has heavy damages that would require repair."),
]

def _policy_lists(lang_key: str) -> tuple[list[str], list[str]]:
    """(支付与物流条款, 下单须知)，全英文/中文通用文案。"""
    if lang_key == "en":
        shipping = [
            "We ship within 3 business days after payment is confirmed.",
            "A tracking number will be provided once the item is shipped.",
            "Import duties, taxes and charges are the buyer's responsibility.",
            "Please make sure your shipping address is correct before payment.",
        ]
        notice = [
            "This is a pre-owned item; please review all photos carefully before purchasing.",
            "Colors may appear slightly different depending on your screen settings.",
            "Feel free to contact us if you have any questions about the item.",
        ]
        return shipping, notice
    shipping = [
        "付款确认后 3 个工作日内发货。",
        "发货后将提供物流单号。",
        "进口关税及税费由买家承担。",
        "付款前请确认收货地址准确无误。",
    ]
    notice = [
        "商品为二手物品，下单前请仔细查看全部图片。",
        "受屏幕设置影响，实物颜色可能与图片存在轻微差异。",
        "如有疑问，欢迎随时联系我们。",
    ]
    return shipping, notice



def _collect_translation_inputs(product: Product) -> list[str]:
    """en 模版缺英文的中文取值，供 AI 批量翻译。"""
    texts: list[str] = []
    for _zh_label, _en_label, candidates in _spec_entries(product):
        normalized = [str(item or "").strip() for item in candidates]
        if any(text and not contains_cjk(text) for text in normalized):
            continue
        first_cjk = next((text for text in normalized if text and contains_cjk(text)), "")
        if first_cjk:
            texts.append(first_cjk)
    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    for value in (product.title, product.description, attrs.get("condition_description")):
        text = str(value or "").strip()
        if text and contains_cjk(text):
            texts.append(text)
    accessories_raw = (
        attrs.get("listing_en", {}).get("accessories") if isinstance(attrs.get("listing_en"), dict) else None,
        attrs.get("accessories"),
    )
    if not _ascii_listing_text(*accessories_raw):
        first_cjk = next(
            (str(item or "").strip() for item in accessories_raw if str(item or "").strip() and contains_cjk(str(item))),
            "",
        )
        if first_cjk:
            texts.append(first_cjk)
    for value in (product.model_name, product.article_no, product.series, product.product_no):
        text = str(value or "").strip()
        if text and contains_cjk(text):
            texts.append(text)
    return list(dict.fromkeys(texts))


def build_listing_description_template(
    product: Product,
    *,
    lang: str = "en",
    image_urls: list[str] | None = None,
    translate: bool = False,
) -> dict[str, Any]:
    """生成挂售用图文详情。translate=True 时用 AI 把中文规格/描述翻译为英文。"""
    lang_key = "en" if str(lang).lower().startswith("en") else "zh"
    raw_urls = collect_listing_image_urls(product.id, image_urls)
    urls = ensure_minimum_gallery_urls(raw_urls)
    translations: dict[str, str] = {}
    translation_error = ""
    ai_translated: list[str] = []
    if lang_key == "en" and translate:
        from app.services.listing_translation import translate_texts

        sources = _collect_translation_inputs(product)
        if sources:
            try:
                translations = translate_texts(sources)
            except Exception as exc:  # noqa: BLE001 - AI 翻译失败时回退为省略中文，HTML 仍需返回
                translation_error = " ".join(str(exc).split())[:180]
    specs = _spec_rows(product, lang=lang_key, translations=translations)
    en = lang_key == "en"

    def tr(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        if not contains_cjk(text):
            return text
        return _translated_en(text, translations)

    attrs = product.attributes if isinstance(product.attributes, dict) else {}
    listing_en_attrs = attrs.get("listing_en") if isinstance(attrs.get("listing_en"), dict) else {}

    def val(*candidates: Any) -> str:
        for item in candidates:
            text = str(item or "").strip()
            if text:
                return text
        return ""

    # 规格表：编号 + 现有规格 + 配件 + 商品描述（参照目标页的规格明细表）
    table_rows: list[tuple[str, str]] = []
    item_no = _resolve_en_text((product.product_no, product.article_no), translations) if en else val(product.product_no, product.article_no)
    if item_no:
        table_rows.append(("Item No" if en else "编号", item_no))
    table_rows.extend(specs)
    if en:
        accessories_text = _resolve_en_text(
            (listing_en_attrs.get("accessories"), attrs.get("accessories")), translations
        )
        desc_text = tr(product.description) or tr(attrs.get("condition_description"))
        rank_value = _resolve_en_text(
            (listing_en_attrs.get("condition"), product.condition_grade, attrs.get("condition_text")),
            translations,
        ) or "—"
    else:
        accessories_text = val(attrs.get("accessories"))
        desc_text = val(product.description, attrs.get("condition_description"))
        rank_value = val(product.condition_grade, attrs.get("condition_text")) or "—"
    if accessories_text:
        table_rows.append(("Accessory" if en else "配件", accessories_text))
    if desc_text:
        table_rows.append(("Item Description" if en else "商品描述", desc_text))

    brand_label = next((v for k, v in specs if k in ("Brand", "品牌")), "")
    if not brand_label:
        brand_label = "Premium Selection" if en else "精选二手奢侈品"

    if translations:
        for _zh_label, en_label, candidates in _spec_entries(product):
            normalized = [str(item or "").strip() for item in candidates]
            if any(text and not contains_cjk(text) for text in normalized):
                continue
            first_cjk = next((text for text in normalized if text and contains_cjk(text)), "")
            if first_cjk and translations.get(first_cjk):
                ai_translated.append(en_label)
        attrs = product.attributes if isinstance(product.attributes, dict) else {}
        if translations.get(str(product.title or "").strip()):
            ai_translated.append("Title")
        if any(
            translations.get(str(value or "").strip())
            for value in (product.description, attrs.get("condition_description"))
        ):
            ai_translated.append("Description")

    if lang_key == "en":
        heading = html.escape(_english_listing_heading(product, specs, translations))
    else:
        title = product.title or product.product_no or f"Product #{product.id}"
        heading = html.escape(title)

    def rank_cell(desc: str) -> str:
        match = re.match(r"\[([^\]]+)\]\s*(.+)", desc)
        if match:
            return f"[{html.escape(match.group(1))}]<br>{html.escape(match.group(2))}"
        return html.escape(desc)

    table_html = "".join(
        f"<tr><th>{html.escape(k)}</th><td>{html.escape(v).replace(chr(10), '<br/>')}</td></tr>"
        for k, v in table_rows
    )
    rank_rows_html = "".join(
        f"<tr><th>{code}</th><td>{rank_cell(en_desc if en else zh_desc)}</td></tr>"
        for code, _css, zh_desc, en_desc in _CONDITION_RANKS
    )
    # 图片墙不带 alt：标题会重复 N 次挤占 4000 字符预算，导致细节图被裁掉
    gallery_html = "".join(
        f"<img src='{html.escape(url)}' "
        f"style='max-width:100%;height:auto;display:block;margin:0 0 10px'/>"
        for url in urls
    )
    shipping_items, notice_items = _policy_lists(lang_key)
    shipping_html = "".join(f"<li>{html.escape(item)}</li>" for item in shipping_items)
    notice_html = "".join(f"<li>{html.escape(item)}</li>" for item in notice_items)
    title_style = "font-size:22px;margin:20px 0"
    section_style = "font-size:18px;margin:28px 0 12px"
    if en:
        hero_image = (
            f"<td width='42%' style='padding:14px 14px 14px 0;vertical-align:middle'>"
            f"<img src='{html.escape(urls[0], quote=True)}' alt='Curated luxury bag' "
            f"style='display:block;width:100%;height:auto;border:0'/></td>"
            if urls else ""
        )
        header_html = (
            "<header style='background:#35170f;color:#f8e6c7;margin-bottom:8px'>"
            "<table role='presentation' style='width:100%;border-collapse:collapse'><tbody><tr>"
            "<td style='padding:30px 24px;vertical-align:middle'>"
            "<div style='font-family:Georgia,serif;font-size:18px;letter-spacing:2px'>THE THREE</div>"
            "<div style='font-family:Georgia,serif;font-size:36px;line-height:1.12;"
            "font-weight:bold;margin:18px 0 12px'>Curated Luxury Bags</div>"
            "<div style='font-family:Georgia,serif;font-size:18px;line-height:1.35'>"
            "Find the one made for you</div>"
            "</td>" + hero_image + "</tr></tbody></table></header>"
        )
    else:
        header_html = (
            "<header style='text-align:center;padding:24px 10px;background:#f7f5f4;margin-bottom:8px'>"
            "<span style='font-size:26px;letter-spacing:3px;font-weight:bold;color:#333;text-transform:uppercase'>"
            f"{html.escape(brand_label)}</span></header>"
        )
    document = (
        f"<div id='wrapper' style='font-family:Arial,Helvetica,sans-serif;font-size:14px;"
        f"line-height:1.7;color:#222'>"
        f"{header_html}"
        f"<h2 id='watch_name' style='{title_style}'>{heading}</h2>"
        f"<table class='detail' style='border-collapse:collapse'><tbody>{table_html}</tbody></table>"
        f"<h2 style='{section_style}'>{'Condition Status' if en else '成色状态'}</h2>"
        f"<table class='detail' style='border-collapse:collapse'><tbody><tr><th>{'Rank' if en else '等级'}</th>"
        f"<td>{html.escape(rank_value)}</td></tr></tbody></table>"
        f"<h2 style='{section_style}'>{'Condition Rank' if en else '成色等级说明'}</h2>"
        f"<table class='detail' style='border-collapse:collapse'><tbody>{rank_rows_html}</tbody></table>"
        f"<h2 style='{section_style}'>{'Picture' if en else '商品图片'}</h2>"
        f"<div class='image'>{gallery_html}</div>"
        f"<h2 style='{section_style}'>{'Read Before Order' if en else '下单须知'}</h2><ul>{notice_html}</ul>"
        f"<h2 style='{section_style}'>{'Payment &amp; Shipping' if en else '支付与物流'}</h2>"
        f"<p style='margin:0 0 6px'><b>{'Shipping' if en else '物流'}</b></p><ul>{shipping_html}</ul>"
        f"</div>"
    )

    plain_parts = [strip_html_text(document)]
    if urls:
        plain_parts.append("Images: " + ", ".join(urls))
    plain_text = "\n\n".join(part for part in plain_parts if part)

    suggested_title_en = ""
    en_fields_omitted: list[str] = []
    if lang_key == "en":
        brand = next((v for k, v in specs if k == "Brand"), "")
        parts = [
            text
            for text in (
                brand,
                _resolve_en_text((product.model_name, product.article_no), translations),
                _resolve_en_text((product.color,), translations),
                _resolve_en_text((product.material,), translations),
            )
            if text
        ]
        if parts:
            suggested_title_en = " ".join(parts)[:80]
        else:
            suggested_title_en = _english_listing_heading(product, specs, translations)[:80]
        present = {label for label, _ in specs}
        en_attrs = product.attributes.get("listing_en") if isinstance(product.attributes, dict) else None
        optional_fields: list[tuple[str, Any, str]] = [
            ("Series", product.series, "series"),
            ("Model", product.model_name or product.article_no, "model"),
            ("Color", product.color, "color"),
            ("Material", product.material, "material"),
            ("Size / Spec", product.specification, "specification"),
        ]
        for label, raw, en_key in optional_fields:
            if label in present or not raw:
                continue
            if not contains_cjk(str(raw)):
                continue
            if isinstance(en_attrs, dict) and _ascii_listing_text(en_attrs.get(en_key)):
                continue
            en_fields_omitted.append(label)

    return {
        "lang": lang_key,
        "html": document,
        "plain_text": plain_text,
        "image_urls": urls,
        "suggested_title_en": suggested_title_en,
        "en_fields_omitted": en_fields_omitted,
        "ai_translated": ai_translated,
        "translation_error": translation_error,
        "contains_cjk": contains_cjk(plain_text) if lang_key == "en" else False,
        "needs_public_images": bool(not urls and product.id),
        "image_count": len(urls),
        "unique_image_count": len(dict.fromkeys(raw_urls)),
    }
