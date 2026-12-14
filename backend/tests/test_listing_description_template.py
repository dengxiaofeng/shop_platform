import re
from unittest.mock import MagicMock, patch

from app.services.listing_description_template import (
    EBAY_DESCRIPTION_HTML_LIMIT,
    build_listing_description_template,
    collect_listing_image_urls,
    compact_ebay_description,
    ensure_minimum_gallery_urls,
    strip_html_text,
)


def test_collect_listing_image_urls_reads_source_detail_images():
    product = MagicMock()
    product.attributes = {
        "source_detail": {
            "product_images": [
                {"label": "主 图", "image_url": "https://cdn.example.com/a.jpg"},
                {"label": "详情图 2", "image_url": "https://cdn.example.com/b.jpg"},
                {"label": "详情图 3", "url": "https://cdn.example.com/c.jpg"},
            ]
        }
    }
    with patch("app.services.listing_description_template.db") as mock_db:
        mock_db.session.scalars.return_value.all.return_value = []
        mock_db.session.get.return_value = product
        urls = collect_listing_image_urls(1)
    assert urls == [
        "https://cdn.example.com/a.jpg",
        "https://cdn.example.com/b.jpg",
        "https://cdn.example.com/c.jpg",
    ]


def test_compact_ebay_description_keeps_images_when_budget_allows():
    gallery = "".join(
        f"<img src='https://cdn.example.com/photo-{i}.jpg' alt='photo'/>" for i in range(12)
    )
    policies = "".join(f"<li>{'policy clause text ' * 4}</li>" for _ in range(7))
    spec_rows = "".join(f"<tr><th>Key {i}</th><td>{'value ' * 10}</td></tr>" for i in range(22))
    html_doc = (
        "<div id='wrapper'><header><h1>Brand</h1></header>"
        "<h2 id='watch_name'>Listing Title</h2>"
        f"<table>{spec_rows}</table>"
        f"<h2>Picture</h2><div>{gallery}</div>"
        "<h2>Read Before Order</h2><ul>" + policies + "</ul>"
        "<h2>Payment &amp; Shipping</h2><ul>" + policies + "</ul></div>"
    )
    assert len(html_doc) > EBAY_DESCRIPTION_HTML_LIMIT

    compacted = compact_ebay_description(html_doc)
    assert len(compacted) <= EBAY_DESCRIPTION_HTML_LIMIT
    # 条款优先被裁（含 &amp; 转义标题），图片墙完整保留
    assert compacted.count("<img") == 12
    assert "Read Before Order" not in compacted
    assert "Payment &amp; Shipping" not in compacted
    assert "Picture" in compacted
    assert compacted.count("<div") == compacted.count("</div>")


def test_compact_ebay_description_trims_from_tail_when_still_too_long():
    gallery = "".join(
        f"<img src='https://cdn.example.com/photo-{i}.jpg' alt='photo' style='max-width:100%'/>"
        for i in range(12)
    )
    rank_rows = "".join(
        f"<tr><th>R{i}</th><td>[Rank] Some fairly long description text for rank {i}.</td></tr>"
        for i in range(9)
    )
    spec_rows = "".join(f"<tr><th>Key {i}</th><td>{'value ' * 12}</td></tr>" for i in range(40))
    html_doc = (
        "<div id='wrapper'><header><h1>Brand</h1></header>"
        "<h2 id='watch_name'>Listing Title</h2>"
        f"<table>{spec_rows}</table>"
        f"<h2>Condition Rank</h2><table>{rank_rows}</table>"
        f"<h2>Picture</h2><div>{gallery}</div>"
        "<h2>Payment &amp; Shipping</h2><ul><li>policy item</li></ul></div>"
    )
    assert len(html_doc) > EBAY_DESCRIPTION_HTML_LIMIT

    compacted = compact_ebay_description(html_doc)
    assert len(compacted) <= EBAY_DESCRIPTION_HTML_LIMIT
    assert "id='watch_name'" in compacted and "Listing Title" in compacted
    assert "Condition Rank" not in compacted
    assert compacted.count("<div") == compacted.count("</div>")


def test_compact_ebay_description_keeps_short_html_unchanged():
    short = "<div id='wrapper'><h2>Title</h2><p>ok</p></div>"
    assert compact_ebay_description(short) == short


def test_ensure_minimum_gallery_urls_pads_to_five():
    padded = ensure_minimum_gallery_urls(["https://cdn.example.com/a.jpg"], minimum=5)
    assert len(padded) == 5
    assert all(url == "https://cdn.example.com/a.jpg" for url in padded)


def test_strip_html_text():
    assert "hello" in strip_html_text("<p>hello</p> world")


def test_build_template_includes_specs_and_images():
    product = MagicMock()
    product.id = 99
    product.title = "Test Bag"
    product.product_no = "P001"
    product.brand_id = None
    product.series = "Classic"
    product.model_name = "Medium"
    product.article_no = None
    product.condition_grade = "Excellent"
    product.color = "Black"
    product.material = "Leather"
    product.specification = "25cm"
    product.description = None
    product.attributes = {}

    with patch(
        "app.services.listing_description_template.collect_listing_image_urls",
        return_value=["https://cdn.example.com/a.jpg"],
    ):
        data = build_listing_description_template(product, lang="en")

    assert "<img" in data["html"]
    assert "https://cdn.example.com/a.jpg" in data["html"]
    assert "THE THREE" in data["html"]
    assert "Curated Luxury Bags" in data["html"]
    assert "alt='Curated luxury bag'" in data["html"]
    # 头部主图不得裁剪（object-fit:cover 会把图截断）
    assert "object-fit:cover" not in data["html"]
    assert "Brand" in data["html"] or "Condition" in data["html"]
    assert len(data["plain_text"]) >= 20


def test_build_template_en_omits_cjk_spec_values():
    product = MagicMock()
    product.id = 100
    product.title = "米色荔枝纹皮革手提包"
    product.product_no = "OWN-001"
    product.brand_id = 1
    product.series = None
    product.model_name = None
    product.article_no = None
    product.condition_grade = "S"
    product.color = "米色"
    product.material = "荔枝纹皮革"
    product.specification = "单手柄翻盖结构"
    product.description = None
    product.attributes = {}

    with patch(
        "app.services.listing_description_template.collect_listing_image_urls",
        return_value=["https://cdn.example.com/a.jpg"],
    ), patch(
        "app.services.listing_description_template._brand_name",
        return_value="Alexander Wang",
    ):
        data = build_listing_description_template(product, lang="en")

    assert not re.search(r"[\u4e00-\u9fff]", data["html"])
    assert "Alexander Wang" in data["html"]
    assert data["contains_cjk"] is False
    assert "Color" in data["en_fields_omitted"]
    assert data["suggested_title_en"] == "Alexander Wang"


def _cjk_product() -> MagicMock:
    product = MagicMock()
    product.id = 101
    product.title = "米色荔枝纹皮革手提包"
    product.product_no = "OWN-002"
    product.brand_id = 1
    product.series = None
    product.model_name = None
    product.article_no = None
    product.condition_grade = "S"
    product.color = "米色"
    product.material = "荔枝纹皮革"
    product.specification = "单手柄翻盖结构"
    product.description = "成色很好，五金轻微使用痕迹。"
    product.attributes = {}
    return product


def test_build_template_en_translates_cjk_with_ai():
    product = _cjk_product()
    translations = {
        "米色荔枝纹皮革手提包": "Beige Pebbled Leather Handbag",
        "米色": "Beige",
        "荔枝纹皮革": "Pebbled Leather",
        "单手柄翻盖结构": "Single Handle Flap",
        "成色很好，五金轻微使用痕迹。": "Great condition with light wear on hardware.",
    }

    with patch(
        "app.services.listing_description_template.collect_listing_image_urls",
        return_value=["https://cdn.example.com/a.jpg"],
    ), patch(
        "app.services.listing_description_template._brand_name",
        return_value="Alexander Wang",
    ), patch(
        "app.services.listing_translation.translate_texts",
        return_value=translations,
    ) as translate_mock:
        data = build_listing_description_template(product, lang="en", translate=True)

    translate_mock.assert_called_once()
    assert not re.search(r"[\u4e00-\u9fff]", data["html"])
    assert "id='watch_name'" in data["html"]
    assert ">Beige Pebbled Leather Handbag</h2>" in data["html"]
    assert "Beige" in data["html"]
    assert "Pebbled Leather" in data["html"]
    assert "Single Handle Flap" in data["html"]
    assert "Great condition with light wear on hardware." in data["html"]
    assert data["contains_cjk"] is False
    assert data["en_fields_omitted"] == []
    assert set(data["ai_translated"]) >= {"Title", "Color", "Material", "Size / Spec", "Description"}
    assert "Beige" in data["suggested_title_en"]
    assert data["translation_error"] == ""


def test_build_template_en_translation_failure_falls_back():
    product = _cjk_product()

    with patch(
        "app.services.listing_description_template.collect_listing_image_urls",
        return_value=["https://cdn.example.com/a.jpg"],
    ), patch(
        "app.services.listing_description_template._brand_name",
        return_value="Alexander Wang",
    ), patch(
        "app.services.listing_translation.translate_texts",
        side_effect=ValueError("AI 模型未启用或未配置"),
    ):
        data = build_listing_description_template(product, lang="en", translate=True)

    assert not re.search(r"[\u4e00-\u9fff]", data["html"])
    assert "AI 模型未启用或未配置" in data["translation_error"]
    assert "Color" in data["en_fields_omitted"]
    assert data["ai_translated"] == []
    assert data["translation_error"] != ""


def test_build_template_en_rejects_chinese_translation_and_item_number():
    product = _cjk_product()
    product.product_no = "中文编号"
    with patch(
        "app.services.listing_description_template.collect_listing_image_urls",
        return_value=["https://cdn.example.com/a.jpg"],
    ), patch(
        "app.services.listing_description_template._brand_name",
        return_value="CHANEL",
    ), patch(
        "app.services.listing_translation.translate_texts",
        return_value={"米色": "米色 Beige", "中文编号": "Item 123"},
    ):
        data = build_listing_description_template(product, lang="en", translate=True)

    assert not re.search(r"[\u4e00-\u9fff]", data["html"])
    assert "Item 123" in data["html"]
