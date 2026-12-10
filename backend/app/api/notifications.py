"""站内通知：分类列表、未读统计与已读操作。"""

from __future__ import annotations

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select, update

from app.common.auth import permission_required
from app.common.response import fail, ok
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import NotificationRecord
from app.services.notifications import (
    CATEGORIES,
    serialize_notification,
    unread_summary,
)

PAGE_SIZE = 20


def _current_user_id() -> int | None:
    value = getattr(g, "current_user_id", None)
    return int(value) if value is not None else None


def _category_filter(category: str):
    return NotificationRecord.notice_type.like(f"{category}.%")


def register_notification_routes(bp: Blueprint) -> None:
    @bp.get("/notifications")
    @permission_required("menu.system.notifications")
    def list_notifications():
        user_id = _current_user_id()
        if user_id is None:
            return fail("未认证", 40100, 401)
        try:
            page = max(1, int(request.args.get("page", "1")))
        except ValueError:
            return fail("页码无效", 42201, 422)
        category = request.args.get("category", "all").strip() or "all"
        if category != "all" and category not in CATEGORIES:
            return fail("消息分类无效", 42201, 422)
        unread_only = request.args.get("unread", "") in {"1", "true"}
        query = request.args.get("q", "").strip()[:100]

        conditions = [NotificationRecord.recipient_id == user_id]
        if category != "all":
            conditions.append(_category_filter(category))
        if unread_only:
            conditions.append(NotificationRecord.read_at.is_(None))
        if query:
            like = f"%{query}%"
            conditions.append(or_(NotificationRecord.title.like(like), NotificationRecord.notice_type.like(like)))

        total = db.session.scalar(select(func.count(NotificationRecord.id)).where(*conditions)) or 0
        rows = db.session.scalars(
            select(NotificationRecord)
            .where(*conditions)
            .order_by(NotificationRecord.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).all()
        return ok(
            {
                "items": [serialize_notification(record) for record in rows],
                "total": int(total),
                "page": page,
                "page_size": PAGE_SIZE,
                "unread": unread_summary(user_id),
            }
        )

    @bp.get("/notifications/summary")
    @permission_required("menu.system.notifications")
    def notification_summary():
        user_id = _current_user_id()
        if user_id is None:
            return fail("未认证", 40100, 401)
        return ok({"unread": unread_summary(user_id)})

    @bp.post("/notifications/<int:notification_id>/read")
    @permission_required("menu.system.notifications")
    def read_notification(notification_id: int):
        user_id = _current_user_id()
        if user_id is None:
            return fail("未认证", 40100, 401)
        record = db.session.scalar(
            select(NotificationRecord).where(
                NotificationRecord.id == notification_id,
                NotificationRecord.recipient_id == user_id,
            )
        )
        if record is None:
            return fail("通知不存在", 40400, 404)
        if record.read_at is None:
            record.read_at = utcnow()
            db.session.commit()
        return ok(
            {
                "id": record.id,
                "read_at": record.read_at.isoformat() if record.read_at else None,
                "unread": unread_summary(user_id),
            }
        )

    @bp.post("/notifications/read-all")
    @permission_required("menu.system.notifications")
    def read_all_notifications():
        user_id = _current_user_id()
        if user_id is None:
            return fail("未认证", 40100, 401)
        payload = request.get_json(silent=True) or {}
        category = str(payload.get("category") or "all").strip() or "all"
        if category != "all" and category not in CATEGORIES:
            return fail("消息分类无效", 42201, 422)
        statement = update(NotificationRecord).where(
            NotificationRecord.recipient_id == user_id,
            NotificationRecord.read_at.is_(None),
        )
        if category != "all":
            statement = statement.where(_category_filter(category))
        result = db.session.execute(statement.values(read_at=utcnow()))
        db.session.commit()
        return ok({"updated": int(result.rowcount or 0), "unread": unread_summary(user_id)})
