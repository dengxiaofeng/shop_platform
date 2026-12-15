"""员工、角色权限、操作日志与系统参数。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from flask import Blueprint, g, request
from sqlalchemy import String, cast, func, or_, select
from werkzeug.security import generate_password_hash

from app.common.auth import permission_required
from app.common.response import fail, ok
from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    ApiTrace,
    BusinessEvent,
    OperationLog,
    Permission,
    Platform,
    PlatformAccount,
    Role,
    RolePermission,
    SystemConfig,
    User,
    UserRole,
    WebhookEvent,
)
from app.services.tracing import serialize_event

PERM_TYPE_LABEL = {"menu": "菜单", "button": "按钮", "api": "接口", "data": "数据"}
WEBHOOK_STATUS_LABELS = {
    "received": "已接收",
    "processed": "已处理",
    "ignored": "已忽略",
    "failed": "处理失败",
    "rejected": "验签/参数拒绝",
}
PERM_TYPES = set(PERM_TYPE_LABEL)
PERM_STATUSES = {"active", "disabled"}


def _actor_id() -> int | None:
    return getattr(g, "current_user_id", None)


def _write_log(action: str, object_type: str, object_id: str | int | None, changes: dict | None, result: str = "succeeded") -> None:
    db.session.add(
        OperationLog(
            actor_id=_actor_id(),
            action=action,
            object_type=object_type,
            object_id=None if object_id is None else str(object_id)[:64],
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


def _other_active_super_admin(exclude_user_id: int) -> bool:
    row = db.session.execute(
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            Role.code == "super_admin",
            User.id != exclude_user_id,
            User.status == "active",
            User.deleted_at.is_(None),
        )
        .limit(1)
    ).first()
    return row is not None


def _serialize_permission(row: Permission) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "perm_type": row.perm_type,
        "type_label": PERM_TYPE_LABEL.get(row.perm_type, row.perm_type),
        "parent_id": row.parent_id,
        "sort_order": row.sort_order,
        "status": row.status,
        "visible": bool(row.visible),
        "path": row.path,
        "icon": row.icon,
    }


def _permission_tree(rows: list[Permission]) -> list[dict]:
    nodes = {row.id: {**_serialize_permission(row), "children": []} for row in rows}
    roots: list[dict] = []
    for row in rows:
        node = nodes[row.id]
        parent = nodes.get(row.parent_id) if row.parent_id else None
        if parent is None:
            roots.append(node)
        else:
            parent["children"].append(node)

    def sort_nodes(items: list[dict]) -> None:
        items.sort(key=lambda item: (item["sort_order"], item["id"]))
        for item in items:
            sort_nodes(item["children"])

    sort_nodes(roots)
    return roots


def _permission_payload(payload: dict) -> tuple[dict | None, str | None]:
    name = str(payload.get("name") or "").strip()
    if not name or len(name) > 128:
        return None, "菜单名称无效"
    code = str(payload.get("code") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._:-]{2,128}", code):
        return None, "权限标识需为 2-128 位字母、数字或 ._-:"
    perm_type = str(payload.get("perm_type") or "menu").strip()
    if perm_type not in PERM_TYPES:
        return None, "菜单类型无效"
    raw_parent = payload.get("parent_id")
    parent_id = None
    if raw_parent not in (None, "", 0, "0"):
        try:
            parent_id = int(raw_parent)
        except (TypeError, ValueError):
            return None, "上级菜单无效"
    try:
        sort_order = int(payload.get("sort_order") or 0)
    except (TypeError, ValueError):
        return None, "排序值无效"
    if not -9999 <= sort_order <= 9999:
        return None, "排序值需在 -9999 到 9999 之间"
    status = str(payload.get("status") or "active").strip()
    if status not in PERM_STATUSES:
        return None, "状态无效"
    path = str(payload.get("path") or "").strip()[:255] or None
    icon = str(payload.get("icon") or "").strip()[:64] or None
    visible = bool(payload.get("visible", True))
    if perm_type != "menu":
        path = None
    return (
        {
            "name": name,
            "code": code,
            "perm_type": perm_type,
            "parent_id": parent_id,
            "sort_order": sort_order,
            "status": status,
            "visible": visible,
            "path": path,
            "icon": icon,
        },
        None,
    )


def _parent_error(parent_id: int | None, permission_id: int | None, rows_by_id: dict[int, Permission]) -> str | None:
    if parent_id is None:
        return None
    if permission_id is not None and parent_id == permission_id:
        return "上级菜单不能是自己"
    parent = rows_by_id.get(parent_id)
    if parent is None:
        return "上级菜单不存在"
    if parent.perm_type != "menu":
        return "只有目录或菜单可以作为上级"
    cursor: Permission | None = parent
    while cursor is not None:
        if permission_id is not None and cursor.id == permission_id:
            return "上级菜单不能是自己的下级"
        cursor = rows_by_id.get(cursor.parent_id) if cursor.parent_id else None
    return None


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

    @bp.post("/users/<int:user_id>/status")
    @permission_required("user.manage")
    def update_user_status(user_id: int):
        user = db.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return fail("账号不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        status = str(payload.get("status") or "").strip()
        if status not in {"active", "disabled"}:
            return fail("账号状态无效", 42201, 422)
        if status == "disabled" and user.id == _actor_id():
            return fail("不能停用当前登录账号", 42201, 422)
        role_codes = set(
            db.session.scalars(
                select(Role.code).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
            ).all()
        )
        if status == "disabled" and "super_admin" in role_codes and not _other_active_super_admin(user.id):
            return fail("至少保留一个启用的超级管理员账号", 42201, 422)
        user.status = status
        _write_log("user.status", "user", user.id, {"username": user.username, "status": status})
        db.session.commit()
        return ok({"id": user.id, "status": user.status})

    @bp.delete("/users/<int:user_id>")
    @permission_required("user.manage")
    def delete_user(user_id: int):
        user = db.session.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return fail("账号不存在", 40400, 404)
        if user.id == _actor_id():
            return fail("不能删除当前登录账号", 42201, 422)
        role_codes = set(
            db.session.scalars(
                select(Role.code).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user.id)
            ).all()
        )
        if "super_admin" in role_codes and not _other_active_super_admin(user.id):
            return fail("至少保留一个超级管理员账号", 42201, 422)
        user.status = "disabled"
        user.deleted_at = utcnow()
        db.session.execute(UserRole.__table__.delete().where(UserRole.user_id == user.id))
        _write_log("user.delete", "user", user.id, {"username": user.username, "status": "deleted"})
        db.session.commit()
        return ok({"id": user.id})

    @bp.get("/roles")
    @permission_required("menu.system.roles", "menu.system.users", "menu.system.permissions", mode="any")
    def list_roles():
        query = (request.args.get("q") or "").strip()[:100]
        statement = select(Role).order_by(Role.id)
        if query:
            pattern = f"%{query}%"
            statement = statement.where(or_(Role.code.like(pattern), Role.name.like(pattern)))
        roles = list(db.session.scalars(statement).all())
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

    @bp.post("/roles")
    @permission_required("role.manage")
    def create_role():
        payload = request.get_json(silent=True) or {}
        code = str(payload.get("code") or "").strip()
        name = str(payload.get("name") or "").strip()
        description = str(payload.get("description") or "").strip()[:255] or None
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", code):
            return fail("角色编码需为 2-64 位小写字母、数字或下划线", 42201, 422)
        if not name or len(name) > 128:
            return fail("角色名称无效", 42201, 422)
        if db.session.scalar(select(Role).where(Role.code == code)):
            return fail("角色编码已存在", 42202, 409)
        role = Role(code=code, name=name, description=description, is_system=False)
        db.session.add(role)
        db.session.flush()
        _write_log("role.create", "role", role.id, {"code": role.code, "name": role.name})
        db.session.commit()
        return ok({"id": role.id, "code": role.code}, status=201)

    @bp.put("/roles/<int:role_id>")
    @permission_required("role.manage")
    def update_role(role_id: int):
        role = db.session.get(Role, role_id)
        if role is None:
            return fail("角色不存在", 40400, 404)
        payload = request.get_json(silent=True) or {}
        code = str(payload.get("code") or role.code).strip()
        if code != role.code:
            return fail("角色编码不可修改", 42201, 422)
        name = str(payload.get("name") or "").strip()
        if not name or len(name) > 128:
            return fail("角色名称无效", 42201, 422)
        role.name = name
        role.description = str(payload.get("description") or "").strip()[:255] or None
        _write_log("role.update", "role", role.id, {"code": role.code, "name": role.name})
        db.session.commit()
        return ok({"id": role.id})

    @bp.delete("/roles/<int:role_id>")
    @permission_required("role.manage")
    def delete_role(role_id: int):
        role = db.session.get(Role, role_id)
        if role is None:
            return fail("角色不存在", 40400, 404)
        if role.is_system:
            return fail("系统内置角色不可删除", 42201, 422)
        user_count = db.session.scalar(select(func.count(UserRole.user_id)).where(UserRole.role_id == role.id)) or 0
        if user_count:
            return fail("该角色仍有账号在使用，请先调整账号角色", 42201, 422)
        db.session.execute(RolePermission.__table__.delete().where(RolePermission.role_id == role.id))
        _write_log("role.delete", "role", role.id, {"code": role.code, "name": role.name})
        db.session.delete(role)
        db.session.commit()
        return ok({"id": role_id})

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
        query = (request.args.get("q") or "").strip()[:100]
        statement = select(Permission).order_by(Permission.perm_type, Permission.code)
        if query:
            pattern = f"%{query}%"
            statement = statement.where(or_(Permission.code.like(pattern), Permission.name.like(pattern)))
        rows = list(db.session.scalars(statement).all())
        return ok({"items": [_serialize_permission(row) for row in rows], "total": len(rows)})

    @bp.get("/permissions/tree")
    @permission_required("menu.system.permissions", "menu.system.roles", "menu.system.menus", mode="any")
    def permission_tree():
        query = (request.args.get("q") or "").strip()[:100]
        status = (request.args.get("status") or "all").strip()
        if status not in {"all", "active", "disabled"}:
            return fail("状态无效", 42201, 422)
        rows = list(db.session.scalars(select(Permission).order_by(Permission.sort_order, Permission.id)).all())
        if status != "all":
            rows = [row for row in rows if row.status == status]
        if query:
            pattern = query.lower()
            by_id = {row.id: row for row in rows}
            keep = {
                row.id
                for row in rows
                if pattern in row.name.lower() or pattern in row.code.lower() or pattern in (row.path or "").lower()
            }
            cursor_ids = list(keep)
            for row_id in cursor_ids:
                cursor = by_id.get(row_id)
                while cursor is not None and cursor.parent_id:
                    keep.add(cursor.parent_id)
                    cursor = by_id.get(cursor.parent_id)
            rows = [row for row in rows if row.id in keep]
        return ok({"items": _permission_tree(rows), "total": len(rows)})

    @bp.post("/permissions")
    @permission_required("menu.manage")
    def create_permission():
        data, error = _permission_payload(request.get_json(silent=True) or {})
        if error:
            return fail(error, 42201, 422)
        rows = list(db.session.scalars(select(Permission)).all())
        rows_by_id = {row.id: row for row in rows}
        parent_error = _parent_error(data["parent_id"], None, rows_by_id)
        if parent_error:
            return fail(parent_error, 42201, 422)
        if db.session.scalar(select(Permission).where(Permission.code == data["code"])):
            return fail("权限标识已存在", 42202, 409)
        row = Permission(**data)
        db.session.add(row)
        db.session.flush()
        _write_log("permission.create", "permission", row.id, {"code": row.code, "name": row.name})
        db.session.commit()
        return ok({"id": row.id, "code": row.code}, status=201)

    @bp.put("/permissions/<int:permission_id>")
    @permission_required("menu.manage")
    def update_permission(permission_id: int):
        row = db.session.get(Permission, permission_id)
        if row is None:
            return fail("菜单不存在", 40400, 404)
        data, error = _permission_payload(request.get_json(silent=True) or {})
        if error:
            return fail(error, 42201, 422)
        rows = list(db.session.scalars(select(Permission)).all())
        rows_by_id = {item.id: item for item in rows}
        parent_error = _parent_error(data["parent_id"], permission_id, rows_by_id)
        if parent_error:
            return fail(parent_error, 42201, 422)
        if data["perm_type"] != "menu" and any(item.parent_id == permission_id for item in rows):
            return fail("该节点存在下级，不能改为按钮、接口或数据权限", 42201, 422)
        duplicate = db.session.scalar(
            select(Permission).where(Permission.code == data["code"], Permission.id != permission_id)
        )
        if duplicate:
            return fail("权限标识已存在", 42202, 409)
        for field, value in data.items():
            setattr(row, field, value)
        _write_log("permission.update", "permission", row.id, {"code": row.code, "name": row.name})
        db.session.commit()
        return ok({"id": row.id})

    @bp.delete("/permissions/<int:permission_id>")
    @permission_required("menu.manage")
    def delete_permission(permission_id: int):
        row = db.session.get(Permission, permission_id)
        if row is None:
            return fail("菜单不存在", 40400, 404)
        child_count = db.session.scalar(select(func.count(Permission.id)).where(Permission.parent_id == permission_id)) or 0
        if child_count:
            return fail("请先删除下级菜单或按钮", 42201, 422)
        db.session.execute(RolePermission.__table__.delete().where(RolePermission.permission_id == permission_id))
        _write_log("permission.delete", "permission", row.id, {"code": row.code, "name": row.name})
        db.session.delete(row)
        db.session.commit()
        return ok({"id": permission_id})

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

    @bp.get("/system/traces")
    @permission_required("menu.system.traces")
    def list_api_traces():
        range_key = (request.args.get("range") or "24h").strip()
        windows = {"1h": 1, "24h": 24, "7d": 24 * 7, "30d": 24 * 30}
        if range_key not in windows:
            return fail("时间范围无效", 42201, 422)
        start = utcnow() - timedelta(hours=windows[range_key])
        method = (request.args.get("method") or "").strip().upper()[:10]
        status = (request.args.get("status") or "all").strip()
        source = (request.args.get("source") or "all").strip()
        path_keyword = (request.args.get("path") or "").strip()[:100]
        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)

        conditions = [ApiTrace.created_at >= start]
        if method:
            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                return fail("请求方法无效", 42201, 422)
            conditions.append(ApiTrace.method == method)
        if status == "error":
            conditions.append(ApiTrace.status_code >= 400)
        elif status == "slow":
            conditions.append(ApiTrace.duration_ms >= 500)
        elif status not in {"all", ""}:
            return fail("状态筛选无效", 42201, 422)
        # 来源：入口 API 请求 / 模型调用（出站，path 为 model:// 前缀）
        if source == "model":
            conditions.append(ApiTrace.path.like("model://%"))
        elif source == "api":
            conditions.append(~ApiTrace.path.like("model://%"))
        elif source not in {"all", ""}:
            return fail("来源筛选无效", 42201, 422)
        if path_keyword:
            conditions.append(ApiTrace.path.like(f"%{path_keyword}%"))

        total = db.session.scalar(select(func.count(ApiTrace.id)).where(*conditions)) or 0
        rows = db.session.scalars(
            select(ApiTrace)
            .where(*conditions)
            .order_by(ApiTrace.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        ).all()
        request_ids = [row.request_id for row in rows]
        event_counts: dict[str, int] = {}
        if request_ids:
            event_counts = {
                trace_id: count
                for trace_id, count in db.session.execute(
                    select(BusinessEvent.trace_id, func.count(BusinessEvent.id))
                    .where(BusinessEvent.trace_id.in_(request_ids))
                    .group_by(BusinessEvent.trace_id)
                ).all()
            }

        window = ApiTrace.created_at >= start
        requests_total = db.session.scalar(select(func.count(ApiTrace.id)).where(window)) or 0
        errors_total = db.session.scalar(
            select(func.count(ApiTrace.id)).where(window, ApiTrace.status_code >= 400)
        ) or 0
        slow_total = db.session.scalar(
            select(func.count(ApiTrace.id)).where(window, ApiTrace.duration_ms >= 500)
        ) or 0
        avg_duration = db.session.scalar(select(func.avg(ApiTrace.duration_ms)).where(window)) or 0
        p95_offset = max(int(requests_total * 0.05) - 1, 0)
        p95 = db.session.scalar(
            select(ApiTrace.duration_ms)
            .where(window)
            .order_by(ApiTrace.duration_ms.desc())
            .offset(p95_offset)
            .limit(1)
        ) or 0
        slow_paths = [
            {"path": path, "calls": int(calls), "avg_ms": int(avg or 0)}
            for path, calls, avg in db.session.execute(
                select(ApiTrace.path, func.count(ApiTrace.id), func.avg(ApiTrace.duration_ms))
                .where(window)
                .group_by(ApiTrace.path)
                .order_by(func.avg(ApiTrace.duration_ms).desc())
                .limit(5)
            ).all()
        ]
        return ok(
            {
                "items": [
                    {
                        "id": row.id,
                        "request_id": row.request_id,
                        "method": row.method,
                        "path": row.path,
                        "status_code": row.status_code,
                        "duration_ms": row.duration_ms,
                        "user_id": row.user_id,
                        "username": row.username,
                        "client_ip": row.client_ip,
                        "event_count": int(event_counts.get(row.request_id, 0)),
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                    }
                    for row in rows
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
                "range": range_key,
                "source": source or "all",
                "summary": {
                    "requests": requests_total,
                    "errors": errors_total,
                    "error_rate": round(errors_total / requests_total * 100, 2) if requests_total else 0.0,
                    "slow": slow_total,
                    "avg_ms": int(avg_duration or 0),
                    "p95_ms": int(p95 or 0),
                    "slow_paths": slow_paths,
                },
            }
        )

    @bp.get("/system/traces/<int:trace_id>")
    @permission_required("menu.system.traces")
    def api_trace_detail(trace_id: int):
        trace = db.session.get(ApiTrace, trace_id)
        if trace is None:
            return fail("追踪记录不存在", 40400, 404)
        events = db.session.scalars(
            select(BusinessEvent).where(BusinessEvent.trace_id == trace.request_id).order_by(BusinessEvent.id)
        ).all()
        return ok(
            {
                "id": trace.id,
                "request_id": trace.request_id,
                "method": trace.method,
                "path": trace.path,
                "status_code": trace.status_code,
                "duration_ms": trace.duration_ms,
                "username": trace.username,
                "client_ip": trace.client_ip,
                "request_query": trace.request_query,
                "request_body": trace.request_body,
                "response_body": trace.response_body,
                "created_at": trace.created_at.isoformat() if trace.created_at else None,
                "items": [serialize_event(event) for event in events],
            }
        )

    @bp.get("/system/webhooks")
    @permission_required("menu.system.webhooks")
    def list_webhook_events():
        range_key = (request.args.get("range") or "7d").strip()
        windows = {"1h": 1, "24h": 24, "7d": 24 * 7, "30d": 24 * 30}
        if range_key not in windows:
            return fail("时间范围无效", 42201, 422)
        start = utcnow() - timedelta(hours=windows[range_key])
        platform_code = (request.args.get("platform") or "").strip()[:32]
        status = (request.args.get("status") or "all").strip()
        if status not in {"all", "", *WEBHOOK_STATUS_LABELS}:
            return fail("状态筛选无效", 42201, 422)
        event_type = (request.args.get("event_type") or "").strip()[:64]
        keyword = (request.args.get("q") or "").strip()[:100]
        page = max(request.args.get("page", 1, type=int), 1)
        page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)

        joined = (
            select(WebhookEvent, PlatformAccount.shop_name, Platform.code)
            .join(PlatformAccount, PlatformAccount.id == WebhookEvent.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
        )
        conditions = [WebhookEvent.created_at >= start]
        if platform_code:
            conditions.append(Platform.code == platform_code)
        if status not in {"all", ""}:
            conditions.append(WebhookEvent.status == status)
        if event_type:
            conditions.append(WebhookEvent.event_type == event_type)
        if keyword:
            pattern = f"%{keyword}%"
            conditions.append(
                or_(
                    WebhookEvent.external_event_id.like(pattern),
                    WebhookEvent.event_type.like(pattern),
                    WebhookEvent.error.like(pattern),
                    cast(WebhookEvent.payload, String).like(pattern),
                )
            )
        count_stmt = (
            select(func.count(WebhookEvent.id))
            .select_from(WebhookEvent)
            .join(PlatformAccount, PlatformAccount.id == WebhookEvent.account_id)
            .join(Platform, Platform.id == PlatformAccount.platform_id)
            .where(*conditions)
        )
        total = db.session.scalar(count_stmt) or 0
        rows = db.session.execute(
            joined.where(*conditions)
            .order_by(WebhookEvent.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        ).all()

        window_conditions = [WebhookEvent.created_at >= start]
        if platform_code:
            window_conditions.append(Platform.code == platform_code)
        status_counts = dict(
            db.session.execute(
                select(WebhookEvent.status, func.count(WebhookEvent.id))
                .select_from(WebhookEvent)
                .join(PlatformAccount, PlatformAccount.id == WebhookEvent.account_id)
                .join(Platform, Platform.id == PlatformAccount.platform_id)
                .where(*window_conditions)
                .group_by(WebhookEvent.status)
            ).all()
        )
        event_type_rows = db.session.scalars(
            select(WebhookEvent.event_type).distinct().order_by(WebhookEvent.event_type)
        ).all()
        return ok(
            {
                "items": [
                    {
                        "id": event.id,
                        "account_id": event.account_id,
                        "shop_name": shop_name,
                        "platform_code": code,
                        "external_event_id": event.external_event_id,
                        "event_type": event.event_type,
                        "status": event.status,
                        "status_label": WEBHOOK_STATUS_LABELS.get(event.status, event.status),
                        "error": event.error,
                        "payload": event.payload,
                        "created_at": event.created_at.isoformat() if event.created_at else None,
                        "processed_at": event.processed_at.isoformat() if event.processed_at else None,
                    }
                    for event, shop_name, code in rows
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
                "range": range_key,
                "filters": {
                    "event_types": [row for row in event_type_rows],
                    "status_labels": WEBHOOK_STATUS_LABELS,
                },
                "summary": {
                    "total": sum(int(count) for count in status_counts.values()),
                    "processed": int(status_counts.get("processed", 0)),
                    "ignored": int(status_counts.get("ignored", 0)),
                    "failed": int(status_counts.get("failed", 0)),
                    "rejected": int(status_counts.get("rejected", 0)),
                    "received": int(status_counts.get("received", 0)),
                },
            }
        )

    @bp.get("/settings")
    @permission_required("menu.system.settings")
    def list_settings():
        rows = db.session.execute(
            select(SystemConfig, User.display_name)
            .outerjoin(User, SystemConfig.updated_by == User.id)
            .order_by(SystemConfig.config_key)
        ).all()
        return ok(
            {
                "items": [
                    {
                        "key": row.config_key,
                        "value": row.config_value,
                        "description": row.description,
                        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                        "updated_by": display_name,
                        "readonly": row.config_key == "schema.version",
                        "secret": row.config_key.endswith("api_key"),
                    }
                    for row, display_name in rows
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
            if key == "upload.product_storage":
                from app.services.product_media_storage import (
                    _normalize_driver,
                    cos_is_configured,
                    enabled_storage_drivers,
                    resolve_storage_driver,
                )

                mode = _normalize_driver(item.get("value"))
                if mode is None:
                    return fail("商品图存储方式无效，请选择 local、cos 或 both", 42201, 422)
                if mode in {"cos", "both"} and not cos_is_configured():
                    return fail("未配置腾讯云 COS（config.yml product_media.cos），无法选择 COS 相关存储", 42201, 422)
                if mode not in enabled_storage_drivers():
                    return fail("当前环境不支持该存储方式", 42201, 422)
                item["value"] = resolve_storage_driver(mode)
            row.config_value = item["value"]
            row.updated_by = _actor_id()
            updated.append(key)
        _write_log("settings.update", "system_config", None, {"keys": updated})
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
