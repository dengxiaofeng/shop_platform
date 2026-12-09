from unittest.mock import MagicMock, patch

from app.services.listing_description_template import (
    build_listing_description_template,
    ensure_minimum_gallery_urls,
    strip_html_text,
)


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
    assert "Brand" in data["html"] or "Condition" in data["html"]
    assert len(data["plain_text"]) >= 20