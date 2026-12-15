from app import create_app
from app.api.procurement import _apply_ebay_aspects, _apply_fen95_properties, _read_upload_images
from app.models.entities import Product


class FakeUpload:
    def __init__(self, data: bytes | None, mimetype: str = "image/jpeg", filename: str = "a.jpg"):
        self._data = data or b""
        self.mimetype = mimetype
        self.filename = filename

    def read(self) -> bytes:
        return self._data


def test_read_upload_images_collects_valid_images():
    uploads = [FakeUpload(b"img-1"), FakeUpload(None, filename=""), FakeUpload(b"img-2", filename="b.png")]
    images, error = _read_upload_images(uploads)
    assert error is None
    assert len(images) == 2
    assert all(payload for payload, _mime, _suffix in images)


def test_read_upload_images_reports_invalid_with_index():
    uploads = [FakeUpload(b"ok"), FakeUpload(b"bad", mimetype="text/plain", filename="note.txt")]
    images, error = _read_upload_images(uploads)
    assert images == []
    assert error is not None and error.startswith("第 2 张图片")


def _client():
    application = create_app()
    application.config.update(TESTING=True)
    return application.test_client()


def test_procurement_requires_auth():
    response = _client().get("/api/v1/procurements")
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100


def test_procurement_routes_registered():
    application = create_app()
    rules = {rule.rule for rule in application.url_map.iter_rules()}
    assert "/api/v1/procurements" in rules
    assert "/api/v1/procurements/<int:order_id>" in rules
    assert "/api/v1/procurements/<int:order_id>/receive" in rules
    assert "/api/v1/procurements/<int:order_id>/cancel" in rules
    assert "/api/v1/procurements/product-options" in rules
    assert "/api/v1/procurements/batch" in rules


def test_apply_ebay_aspects_merges_and_clears():
    product = Product()
    product.attributes = {"ebay_publish": {"fulfillment_policy_id": "f1"}}
    _apply_ebay_aspects(
        product,
        {"ebay_aspects": {"Dial Color": " Black ", "Band Material": "   ", "  ": "x"}},
    )
    publish = product.attributes["ebay_publish"]
    assert publish["aspects"] == {"Dial Color": ["Black"]}
    assert publish["fulfillment_policy_id"] == "f1"

    _apply_ebay_aspects(product, {"ebay_aspects": {}})
    assert "aspects" not in product.attributes["ebay_publish"]
    assert product.attributes["ebay_publish"]["fulfillment_policy_id"] == "f1"


def test_apply_fen95_properties_saves_public_fields():
    product = Product()
    product.attributes = {"fen95_publish": {"properties": {"776": "M"}}}
    _apply_fen95_properties(
        product,
        {
            "fen95_public": {
                "quality": "50",
                "size": "38.5",
                "fit_id": "3",
                "support_bargain": "0",
                "flaw_imgs": ["https://cdn.example.com/f.jpg"],
            }
        },
    )
    publish = product.attributes["fen95_publish"]
    assert publish["properties"] == {"776": "M"}
    assert publish["quality"] == 50
    assert publish["size"] == "38.5"
    assert publish["fit_id"] == 3
    assert publish["support_bargain"] == 0
    assert publish["flaw_imgs"] == ["https://cdn.example.com/f.jpg"]
    # 再次保存空对象：清空公共属性，保留类目属性
    _apply_fen95_properties(product, {"fen95_public": {}})
    assert product.attributes["fen95_publish"] == {"properties": {"776": "M"}}
    # 只传类目属性时不动公共属性
    _apply_fen95_properties(product, {"fen95_properties": {"884": "黑色"}})
    assert product.attributes["fen95_publish"]["properties"] == {"884": "黑色"}


def test_apply_ebay_aspects_ignores_missing_payload():
    product = Product()
    product.attributes = {}
    _apply_ebay_aspects(product, {})
    assert product.attributes == {}
