from sqlalchemy import select

from app.extensions import db
from app.models.entities import Permission, Role, RolePermission, User, UserRole, UserShopScope


def get_user_access(user_id: int):
    user = db.session.get(User, user_id)
    if user is None or user.deleted_at is not None or user.status != "active":
        return None

    roles = list(
        db.session.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id)
            .order_by(Role.id)
        ).all()
    )
    permissions_rows = db.session.execute(
        select(Permission.code, Permission.name, Permission.visible, Permission.perm_type)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
    ).all()
    permissions = {code for code, _name, _visible, _perm_type in permissions_rows}
    # 菜单管理里设为「隐藏」的菜单：仅影响左侧导航展示 ，不影响接口鉴权
    hidden_menus = {
        code for code, _name, visible, perm_type in permissions_rows if perm_type == "menu" and not visible
    }
    # 菜单管理里修改过的显示名称：用于覆盖左侧导航的默认文案
    menu_titles = {
        code: name for code, name, _visible, perm_type in permissions_rows if perm_type == "menu" and name
    }
    is_super = any(role.code == "super_admin" for role in roles)
    account_ids = []
    if not is_super:
        account_ids = list(
            db.session.scalars(
                select(UserShopScope.platform_account_id).where(UserShopScope.user_id == user_id)
            ).all()
        )
    return {
        "user": user,
        "roles": roles,
        "permissions": permissions,
        "hidden_menus": hidden_menus,
        "menu_titles": menu_titles,
        "shop_scope": "all" if is_super else "restricted",
        "platform_account_ids": account_ids,
    }


def serialize_access(access: dict) -> dict:
    user = access["user"]
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "must_change_password": bool(user.must_change_password),
        "roles": [{"code": role.code, "name": role.name} for role in access["roles"]],
        "permissions": sorted(access["permissions"]),
        "hidden_menus": sorted(access.get("hidden_menus") or []),
        "menu_titles": access.get("menu_titles") or {},
        "shop_scope": access["shop_scope"],
        "platform_account_ids": access["platform_account_ids"],
    }
