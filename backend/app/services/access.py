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
    permissions = set(
        db.session.scalars(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(UserRole, UserRole.role_id == RolePermission.role_id)
            .where(UserRole.user_id == user_id)
        ).all()
    )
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
        "shop_scope": access["shop_scope"],
        "platform_account_ids": access["platform_account_ids"],
    }
