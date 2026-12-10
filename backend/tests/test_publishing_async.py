"""异步挂售任务单元测试。"""

from unittest.mock import patch

from app.services.publishing import PublishingError
from app.tasks.publishing import _publish_listings


class _FakeListing:
    def __init__(self, listing_id):
        self.id = listing_id


def test_publish_listings_isolates_failures():
    def fake_publish(account_id, sku_id, **kwargs):
        if sku_id == 2:
            raise PublishingError("可售库存不足，不能挂售")
        if sku_id == 3:
            raise RuntimeError("平台网关超时")
        return _FakeListing(900 + sku_id)

    items = [
        {"account_id": 1, "sku_id": 2, "price": "100"},
        {"account_id": 1, "sku_id": 3, "price": "100"},
        {"account_id": 1, "sku_id": 4, "price": "120"},
    ]
    with patch("app.services.publishing.publish_platform_product", side_effect=fake_publish), patch(
        "app.extensions.db"
    ) as mock_db:
        result = _publish_listings(items, actor_id=7)

    assert result["succeeded"] == 1
    assert result["failed"] == 2
    assert result["results"][0] == {"index": 0, "ok": False, "error": "可售库存不足，不能挂售"}
    assert result["results"][1]["ok"] is False
    assert result["results"][1]["error"].startswith("挂售异常")
    assert result["results"][2] == {"index": 2, "ok": True, "listing_id": 904}
    assert mock_db.session.rollback.call_count == 2
