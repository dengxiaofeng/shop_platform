"""员工、角色权限、操作日志与系统参数。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select
from werkzeug.security import generate_password_hash

from app.common.auth import permission_required
from app.common.response import fail, ok
from app.extensions import db
from app.models.entities import OperationLog, Permission, Role, RolePermission, SystemConfig, User, UserRole

PERM_TYPE_LABEL = {"menu": "菜单", "button": "按钮", "api": "接口", "data": "数据"}


def _actor_id() -> int | None:
    return getattr(g, "current_user_id", None)


def _write_log(action: str, object_type: str, object_id: str | int | None, changes: dict | None, result: str = "succeeded") -> None:
    db.session.add(
        OperationLog(
            actor_id=_actor_id(),
            action=action,
            object_type=object_type,
            object_id=None if object_id is None else str(object_id),
            changes=changes,
            ip=(request.headers.get("X-Forwarded-For") or request.remote_addr or "")[:64] or None,
            request_id=getattr(g, "request_id", None),
            result=result,
        )
    )


def _user_roles(user_ids: list[int]) -> dict[int, list[dict]]:
    if not user_ids:
        return {}
    rows = db.session.execute(
        select(UserRole.user_id, Role.id, Role.code, Role.name)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id.in_(user_ids))
        .order_by(Role.id)
    ).all()
    grouped: dict[int, list[dict]] = {}
    for user_id, role_id, code, name in rows:
        grouped.setdefault(user_id, []).append({"id": role_id, "code": code, "name": name})
    return grouped


def register_system_routes(bp: Blueprint) -> None:
    @bp.get("/users")
    @permission_required("menu.system.users")
    def list_users():
        query = (request.args.get("q") or "").strip()[:100]
        status = (request.args.get("status") or "all").strip()
        if status not in {"all", "active", "disabled"}:
            return fail("员工状态无效", 42201, 422)
        conditions = [User.deleted_at.is_(None)]
        if status != "all":
            conditions.append(User.status == status)
        if query:
            pattern = f"%{query}%"
            conditions.append(or_(User.username.like(pattern), User.display_name.like(pattern), User.email.like(pattern)))
        users = list(db.session.scalars(select(User).where(*conditions).order_by(User.id.desc())).all())
        roles = _user_roles([user.id for user in users])
        active = sum(1 for user in users if user.status == "active")
        return ok(
            {
                "items": [
                    {
                        "id": user.id,
                        "username": user.username,
                        "display_name": user.display_name,
                        "email": user.email,
                        "phone": user.phone,
                        "status": user.status,
                        "must_change_password": user.must_change_password,
                        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
                        "created_at": user.created_at.isoformat() if user.created_at else None,
                        "roles": roles.get(user.id, []),
                    }
                    for user in users
                ],
                "total": len(users),
                "summary": {"total": len(users), "active": active, "disabled": len(users) - active},
            }
        )

    @bp.post("/users")
    @permission_required("user.manage")
    def create_user():
        payload = request.get_json(silent=True) or {}
        username = str(payload.get("username") or "").strip()
        display_name = str(payload.get("display_name") or "").strip()
        password = str(payload.get("password") or "")
        email = str(payload.get("email") or "").strip() or None
        phone = str(payload.get("phone") or "").strip() or None
        role_ids = payload.get("role_ids") or []
        if not re.fullmatch(r"[A-Za-z0-9._-]{2,64}", username):
            return fail("用户名需为 2-64 位字母、数字或 ._- ", 42201, 422)
        if not display_name or len(display_name) > 128:
            return fail("姓名无效", 42201, 422)
        if len(password) < 8:
            return fail("密码至少 8 位", 42201, 422)
        if db.session.scalar(select(User).where(User.username == username, User.deleted_at.is_(None))):
            return fail("用户名已存在", 42202, 422)
        roles = _load_roles(role_ids)
        if roles is None:
            return fail("角色无效", 42201, 422)
        user = User(
            username=username,
            password_hash=generate_password_hash(password),
            display_name=display_name,
            email=email,
            phone=phone,
            status="active",
            must_change_password=True,
        )
        db.session.add(user)
        db.session.flush()
        for role in roles:
            db.session.add(UserRole(user_id=user.id, role_id=role.id))
        _write_log("user.create", "user", user.id, {"username": username, "roles": [role.code for role in roles]})
        db.session.commit()
        return ok({"id": user.id, "username": user.username}, status=201)

    @bp.put("/users/<int:user_id>")
    @permission_required("user.manage")
    def update_user(user_id: int):
        user = db.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return fail("员工不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        display_name = str(payload.get("display_name") or user.display_name).strip()
        if not display_name or len(display_name) > 128:
            return fail("姓名无效", 42201, 422)
        status = str(payload.get("status") or user.status)
        if status not in {"active", "disabled"}:
            return fail("员工状态无效", 42201, 422)
        if status == "disabled" and user.id == _actor_id():
            return fail("不能停用当前登录账号", 42201, 422)
        roles = None
        if "role_ids" in payload:
            roles = _load_roles(payload.get("role_ids") or [])
            if roles is None:
                return fail("角色无效", 42201, 422)
            if user.id == _actor_id() and not any(role.code == "super_admin" for role in roles):
                return fail("不能移除自己的超级管理员角色", 42201, 422)
        user.display_name = display_name
        user.email = str(payload.get("email") or "").strip() or None
        user.phone = str(payload.get("phone") or "").strip() or None
        user.status = status
        if roles is not None:
            db.session.execute(UserRole.__table__.delete().where(UserRole.user_id == user.id))
            for role in roles:
                db.session.add(UserRole(user_id=user.id, role_id=role.id))
        _write_log("user.update", "user", user.id, {"display_name": display_name, "status": status})
        db.session.commit()
        return ok({"id": user.id, "status": user.status})

    @bp.post("/users/<int:user_id>/reset-password")
    @permission_required("user.manage")
    def reset_user_password(user_id: int):
        user = db.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return fail("员工不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        password = str(payload.get("password") or "")
        if len(password) < 8:
            return fail("密码至少 8 位", 42201, 422)
        user.password_hash = generate_password_hash(password)
        user.must_change_password = True
        _write_log("user.reset_password", "user", user.id, {"username": user.username})
        db.session.commit()
        return ok({"id": user.id})

    @bp.get("/roles")
    @permission_required("menu.system.roles", "menu.system.users", "menu.system.permissions", mode="any")
    def list_roles():
        roles = list(db.session.scalars(select(Role).order_by(Role.id)).all())
        user_counts = dict(db.session.execute(select(UserRole.role_id, func.count(UserRole.user_id)).group_by(UserRole.role_id)).all())
        perm_counts = dict(
            db.session.execute(select(RolePermission.role_id, func.count(RolePermission.permission_id)).group_by(RolePermission.role_id)).all()
        )
        return ok(
            {
                "items": [
                    {
                        "id": role.id,
                        "code": role.code,
                        "name": role.name,
                        "description": role.description,
                        "is_system": role.is_system,
                        "user_count": user_counts.get(role.id, 0),
                        "permission_count": perm_counts.get(role.id, 0),
                    }
                    for role in roles
                ],
                "total": len(roles),
            }
        )

    @bp.get("/roles/<int:role_id>")
    @permission_required("menu.system.roles", "menu.system.permissions", mode="any")
    def role_detail(role_id: int):
        role = db.session.get(Role, role_id)
        if role is None:
            return fail("角色不存在", 40400, 404)
        permission_ids = list(
            db.session.scalars(select(RolePermission.permission_id).where(RolePermission.role_id == role_id)).all()
        )
        return ok(
            {
                "id": role.id,
                "code": role.code,
                "name": role.name,
                "description": role.description,
                "is_system": role.is_system,
                "permission_ids": permission_ids,
            }
        )

    @bp.put("/roles/<int:role_id>/permissions")
    @permission_required("role.manage")
    def update_role_permissions(role_id: int):
        role = db.session.get(Role, role_id)
        if role is None:
            return fail("角色不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        raw_ids = payload.get("permission_ids") or []
        if not isinstance(raw_ids, list):
            return fail("权限列表无效", 42201, 422)
        try:
            permission_ids = sorted({int(item) for item in raw_ids})
        except (TypeError, ValueError):
            return fail("权限列表无效", 42201, 422)
        if permission_ids:
            found = set(db.session.scalars(select(Permission.id).where(Permission.id.in_(permission_ids))).all())
            if found != set(permission_ids):
                return fail("包含不存在的权限", 42201, 422)
        db.session.execute(RolePermission.__table__.delete().where(RolePermission.role_id == role.id))
        for permission_id in permission_ids:
            db.session.add(RolePermission(role_id=role.id, permission_id=permission_id))
        _write_log("role.permissions", "role", role.id, {"code": role.code, "count": len(permission_ids)})
        db.session.commit()
        return ok({"id": role.id, "permission_ids": permission_ids})

    @bp.get("/permissions")
    @permission_required("menu.system.permissions", "menu.system.roles", mode="any")
    def list_permissions():
        rows = list(db.session.scalars(select(Permission).order_by(Permission.perm_type, Permission.code)).all())
        return ok(
            {
                "items": [
                    {
                        "id": row.id,
                        "code": row.code,
                        "name": row.name,
                        "perm_type": row.perm_type,
                        "type_label": PERM_TYPE_LABEL.get(row.perm_type, row.perm_type),
                        "parent_id": row.parent_id,
                    }
                    for row in rows
                ],
                "total": len(rows),
            }
        )

    @bp.get("/operation-logs")
    @permission_required("menu.system.logs")
    def list_operation_logs():
        try:
            page = max(1, min(int(request.args.get("page", "1")), 100000))
        except ValueError:
            return fail("页码无效", 42201, 422)
        query = (request.args.get("q") or "").strip()[:100]
        action = (request.args.get("action") or "").strip()[:64]
        created_from = (request.args.get("created_from") or "").strip()[:10]
        created_to = (request.args.get("created_to") or "").strip()[:10]
        conditions = []
        if query:
            pattern = f"%{query}%"
            conditions.append(
                or_(
                    OperationLog.action.like(pattern),
                    OperationLog.object_type.like(pattern),
                    OperationLog.object_id.like(pattern),
                    User.display_name.like(pattern),
                    User.username.like(pattern),
                )
            )
        if action:
            conditions.append(OperationLog.action == action)
        if created_from:
            try:
                conditions.append(OperationLog.created_at >= datetime.strptime(created_from, "%Y-%m-%d"))
            except ValueError:
                return fail("开始日期无效", 42201, 422)
        if created_to:
            try:
                conditions.append(OperationLog.created_at < datetime.strptime(created_to, "%Y-%m-%d") + timedelta(days=1))
            except ValueError:
                return fail("结束日期无效", 42201, 422)
        base = select(OperationLog, User.display_name, User.username).outerjoin(User, User.id == OperationLog.actor_id)
        total = db.session.scalar(select(func.count(OperationLog.id)).select_from(OperationLog).outerjoin(User, User.id == OperationLog.actor_id).where(*conditions)) or 0
        rows = db.session.execute(base.where(*conditions).order_by(OperationLog.id.desc()).limit(20).offset((page - 1) * 20)).all()
        actions = [row for row in db.session.scalars(select(OperationLog.action).distinct().order_by(OperationLog.action)).all()]
        return ok(
            {
                "items": [
                    {
                        "id": log.id,
                        "actor": display_name or username,
                        "action": log.action,
                        "object_type": log.object_type,
                        "object_id": log.object_id,
                        "result": log.result,
                        "ip": log.ip,
                        "changes": log.changes,
                        "created_at": log.created_at.isoformat() if log.created_at else None,
                    }
                    for log, display_name, username in rows
                ],
                "total": total,
                "page": page,
                "page_size": 20,
                "filters": {"actions": actions},
            }
        )

    @bp.get("/settings")
    @permission_required("menu.system.settings")
    def list_settings():
        rows = list(db.session.scalars(select(SystemConfig).order_by(SystemConfig.config_key)).all())
        return ok(
            {
                "items": [
                    {
                        "key": row.config_key,
                        "value": row.config_value,
                        "description": row.description,
                        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                        "readonly": row.config_key == "schema.version",
                    }
                    for row in rows
                ],
                "total": len(rows),
            }
        )

    @bp.put("/settings")
    @permission_required("settings.manage")
    def update_settings():
        payload = request.get_json(silent=True) or {}
        items = payload.get("items")
        if not isinstance(items, list) or not items:
            return fail("请提交要保存的参数", 42201, 422)
        updated = []
        for item in items:
            if not isinstance(item, dict):
                return fail("参数格式无效", 42201, 422)
            key = str(item.get("key") or "").strip()
            if not key or key == "schema.version":
                return fail("该参数不可修改", 42201, 422)
            row = db.session.scalar(select(SystemConfig).where(SystemConfig.config_key == key))
            if row is None:
                return fail(f"未知参数 {key}", 42201, 422)
            if "value" not in item:
                return fail("参数值不能为空", 42201, 422)
            row.config_value = item["value"]
            row.updated_by = _actor_id()
            updated.append(key)
        _write_log("settings.update", "system_config", ",".join(updated), {"keys": updated})
        db.session.commit()
        return ok({"updated": updated})


def _load_roles(role_ids) -> list[Role] | None:
    if not isinstance(role_ids, list):
        return None
    try:
        ids = sorted({int(item) for item in role_ids})
    except (TypeError, ValueError):
        return None
    if not ids:
        return []
    roles = list(db.session.scalars(select(Role).where(Role.id.in_(ids))).all())
    if len(roles) != len(ids):
        return None
    return roles
