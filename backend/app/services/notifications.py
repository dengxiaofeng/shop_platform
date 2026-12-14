"""站内消息通知：订单、上架、库存事件按人分发并统计未读。

通知只写入 `notification_records`，由调用方随业务事务一起提交；
通知失败不影响主业务（例如订单入库、挂售提交）。
"""

from __future__ import annotations

import time
from typing import Any

from flask import current_app
from sqlalchemy import func, or_, select

from app.extensions import db
from app.models.entities import (
    NotificationRecord,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)

CATEGORY_LABELS = {
    "order": "订单消息",
    "listing": "上架消息",
    "inventory": "库存消息",
    "system": "系统消息",
}
CATEGORIES = tuple(CATEGORY_LABELS)

LEVELS = ("info", "warning", "error")

# 通知类型 -> 展示名 / 分类 / 默认级别。分类由类型前缀决定，前端按分类筛选。
NOTICE_TYPES: dict[str, dict[str, str]] = {
    "order.created": {"label": "新订单", "category": "order", "level": "info"},
    "order.paid": {"label": "订单付款", "category": "order", "level": "info"},
    "order.shipped": {"label": "订单发货", "category": "order", "level": "info"},
    "order.aftersale": {"label": "售后申请", "category": "order", "level": "warning"},
    "listing.published": {"label": "上架成功", "category": "listing", "level": "info"},
    "listing.publish_failed": {"label": "上架失败", "category": "listing", "level": "error"},
    "listing.unpublished": {"label": "下架成功", "category": "listing", "level": "info"},
    "listing.unpublish_failed": {"label": "下架失败", "category": "listing", "level": "warning"},
    "listing.republished": {"label": "重新上架", "category": "listing", "level": "info"},
    "listing.audit_passed": {"label": "审核通过", "category": "listing", "level": "info"},
    "listing.audit_rejected": {"label": "审核未通过", "category": "listing", "level": "warning"},
    "inventory.conflict": {"label": "库存冲突", "category": "inventory", "level": "error"},
    "inventory.out_of_stock": {"label": "库存售罄", "category": "inventory", "level": "warning"},
    "inventory.sync_failed": {"label": "库存同步失败", "category": "inventory", "level": "warning"},
    "system.notice": {"label": "系统消息", "category": "system", "level": "info"},
}

_RECIPIENT_CACHE_KEY = "notification_recipients"
_RECIPIENT_CACHE_TTL = 60.0


def notice_category(notice_type: str) -> str:
    meta = NOTICE_TYPES.get(str(notice_type or ""))
    if meta is not None:
        return meta["category"]
    prefix = str(notice_type or "").split(".", 1)[0]
    return prefix if prefix in CATEGORY_LABELS else "system"


def notification_recipient_ids() -> list[int]:
    """接收人：启用中的管理员，或拥有通知菜单权限的账号。

    全员都没有该权限时退化为全部启用账号，避免通知静默丢失。
    """
    cached = db.session.info.get(_RECIPIENT_CACHE_KEY)
    now = time.monotonic()
    if isinstance(cached, tuple) and len(cached) == 2 and now - cached[0] < _RECIPIENT_CACHE_TTL:
        return cached[1]

    perm_users = (
        select(UserRole.user_id)
        .join(RolePermission, RolePermission.role_id == UserRole.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(Permission.code == "menu.system.notifications")
    )
    admin_users = (
        select(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.code == "super_admin")
    )
    active = (User.status == "active", User.deleted_at.is_(None))
    recipient_ids = [
        int(user_id)
        for user_id in db.session.scalars(
            select(User.id).where(*active, or_(User.id.in_(perm_users), User.id.in_(admin_users)))
        )
    ]
    if not recipient_ids:
        recipient_ids = [int(user_id) for user_id in db.session.scalars(select(User.id).where(*active))]
    db.session.info[_RECIPIENT_CACHE_KEY] = (now, recipient_ids)
    return recipient_ids


def notify(
    notice_type: str,
    title: str,
    *,
    level: str | None = None,
    payload: dict[str, Any] | None = None,
    recipient_ids: list[int] | None = None,
) -> int:
    """写入一条站内通知，返回写入的接收人数量。未知类型直接忽略。"""
    meta = NOTICE_TYPES.get(notice_type)
    if meta is None:
        return 0
    final_level = str(level or meta["level"])
    if final_level not in LEVELS:
        final_level = "info"
    try:
        recipients = recipient_ids if recipient_ids is not None else notification_recipient_ids()
        for user_id in recipients:
            db.session.add(
                NotificationRecord(
                    recipient_id=int(user_id),
                    level=final_level,
                    notice_type=notice_type,
                    title=str(title or meta["label"])[:255],
                    payload=payload or {},
                )
            )
        return len(recipients)
    except Exception:  # noqa: BLE001 - 通知失败不能阻断业务事务
        # 通知写入失败时回滚，避免脏 session 污染调用方的事务（曾导致挂售成功后整单被判失败）
        db.session.rollback()
        current_app.logger.warning("站内通知写入失败：%s", notice_type, exc_info=True)
        return 0


def unread_summary(recipient_id: int) -> dict[str, int]:
    """按分类统计未读数，包含 all 与固定分类键，便于前端直接渲染。"""
    summary = {"all": 0, **{category: 0 for category in CATEGORIES}}
    rows = db.session.execute(
        select(NotificationRecord.notice_type, func.count(NotificationRecord.id))
        .where(
            NotificationRecord.recipient_id == int(recipient_id),
            NotificationRecord.read_at.is_(None),
        )
        .group_by(NotificationRecord.notice_type)
    ).all()
    for notice_type, count in rows:
        category = notice_category(notice_type)
        summary[category] = summary.get(category, 0) + int(count)
        summary["all"] += int(count)
    return summary


def serialize_notification(record: NotificationRecord) -> dict[str, Any]:
    meta = NOTICE_TYPES.get(record.notice_type) or {}
    category = notice_category(record.notice_type)
    return {
        "id": record.id,
        "type": record.notice_type,
        "type_label": meta.get("label") or record.notice_type,
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, category),
        "level": record.level,
        "title": record.title,
        "payload": record.payload if isinstance(record.payload, dict) else {},
        "read": record.read_at is not None,
        "read_at": record.read_at.isoformat() if record.read_at else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }
