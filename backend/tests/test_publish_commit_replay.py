"""刊登结果写回：MySQL 连接断开（2006 gone away）时的重放逻辑。"""

from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError

from app.services.publishing import _commit_publish_result


class _Listing:
    id = 21


class _Log:
    action = "publish"
    request_id = None
    idempotency_key = "publish:1:5:abc"
    error_category = None
    attempt = 1
    actor_id = 1
    started_at = None
    request_snapshot = {"sku": "OWN-1"}


def test_commit_publish_result_replays_on_disconnect():
    exc = OperationalError("UPDATE platform_products", {}, Exception("MySQL server has gone away"))
    exc.connection_invalidated = True
    mock_db = MagicMock()
    mock_db.session.commit.side_effect = [exc, None]
    with patch("app.services.publishing.db", mock_db):
        _commit_publish_result(
            _Listing(),
            _Log(),
            listing_values={"desired_status": "active", "external_listing_id": "412143596011"},
            log_values={"result": "succeeded", "finished_at": None, "response_snapshot": {"ok": True}},
        )
    mock_db.session.rollback.assert_called_once()
    # 重放：先 UPDATE 刊登结果，再补插发布日志
    assert mock_db.session.execute.call_count == 2
    assert mock_db.session.commit.call_count == 2


def test_commit_publish_result_raises_non_disconnect():
    exc = OperationalError("UPDATE platform_products", {}, Exception("other error"))
    exc.connection_invalidated = False
    mock_db = MagicMock()
    mock_db.session.commit.side_effect = exc
    with patch("app.services.publishing.db", mock_db):
        try:
            _commit_publish_result(
                _Listing(),
                _Log(),
                listing_values={"desired_status": "active"},
                log_values={"result": "succeeded"},
            )
        except OperationalError:
            pass
        else:
            raise AssertionError("非断连错误应继续抛出")
    mock_db.session.execute.assert_not_called()
