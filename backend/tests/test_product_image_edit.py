from app import create_app
from app.services.product_image_update import (
    MAX_IMAGE_BYTES,
    parse_image_id_list,
    read_upload_image,
    read_upload_images,
)


class FakeUpload:
    def __init__(self, data: bytes | None, mimetype: str = "image/jpeg", filename: str = "a.jpg"):
        self._data = data or b""
        self.mimetype = mimetype
        self.filename = filename

    def read(self) -> bytes:
        return self._data


def test_read_upload_image_accepts_supported_types():
    payload, mime, suffix = read_upload_image(FakeUpload(b"img", mimetype="image/png", filename="a.png"))
    assert (payload, mime, suffix) == (b"img", "image/png", ".png")


def test_read_upload_image_falls_back_to_filename_suffix():
    _payload, mime, suffix = read_upload_image(
        FakeUpload(b"img", mimetype="application/octet-stream", filename="photo.webp")
    )
    assert (mime, suffix) == ("image/webp", ".webp")


def test_read_upload_image_rejects_unknown_type():
    assert read_upload_image(FakeUpload(b"x", mimetype="text/plain", filename="a.txt")) == "仅支持 JPG、PNG、WebP 图片"


def test_read_upload_image_rejects_empty_and_oversize():
    assert read_upload_image(FakeUpload(b"")) == "图片文件为空"
    oversized = FakeUpload(b"x" * (MAX_IMAGE_BYTES + 1))
    assert "10 MB" in read_upload_image(oversized)


def test_read_upload_images_skips_empty_and_reports_index():
    images, error = read_upload_images(
        [FakeUpload(b"img-1"), FakeUpload(None, filename=""), FakeUpload(b"img-2", mimetype="image/webp", filename="b.webp")]
    )
    assert error is None
    assert len(images) == 2
    images, error = read_upload_images([FakeUpload(b"ok"), FakeUpload(b"bad", mimetype="text/plain", filename="note.txt")])
    assert images == []
    assert error is not None and error.startswith("第 2 张图片")


def test_parse_image_id_list():
    assert parse_image_id_list(None) == ([], None)
    assert parse_image_id_list("") == ([], None)
    assert parse_image_id_list('[3, "5", 3]') == ([3, 5], None)
    assert parse_image_id_list([1, 2, 2]) == ([1, 2], None)
    ids, error = parse_image_id_list("not-json")
    assert ids == [] and error is not None
    ids, error = parse_image_id_list(["abc"])
    assert ids == [] and error is not None


def test_product_update_requires_auth():
    application = create_app()
    application.config.update(TESTING=True)
    response = application.test_client().put("/api/v1/products/1", json={"title": "x"})
    assert response.status_code == 401
    assert response.get_json()["code"] == 40100


def test_product_update_route_registered():
    application = create_app()
    rules = {(rule.rule, tuple(sorted(rule.methods))) for rule in application.url_map.iter_rules()}
    assert ("/api/v1/products/<int:product_id>", ("OPTIONS", "PUT")) in rules
    # 采购管理继续复用同一套图片工具
    from app.api import procurement

    assert callable(procurement._read_upload_images)
