from functools import wraps

from flask import g, request

from app.common.response import fail
from app.services.access import get_user_access
from app.services.tokens import decode_access_token


def _request_access_token() -> str:
    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        return header[7:].strip()
    # <img src> 与下载链接无法自定义请求头，允许用查询参数携带访问令牌
    return (request.args.get("access_token") or "").strip()


def ensure_access():
    if getattr(g, "access_checked", False):
        return g.access, g.access_error

    token = _request_access_token()
    if not token:
        error = fail("未认证", 40100, 401)
        g.access_checked = True
        g.access = None
        g.access_error = error
        return None, error

    status, payload = decode_access_token(token)
    if status == "expired":
        error = fail("登录已过期", 40100, 401)
    elif status != "ok" or payload is None:
        error = fail("未认证", 40100, 401)
    else:
        access = get_user_access(int(payload["sub"]))
        error = None if access is not None else fail("未认证", 40100, 401)
        if access is not None:
            g.current_user_id = access["user"].id
        g.access_checked = True
        g.access = access
        g.access_error = error
        return access, error

    g.access_checked = True
    g.access = None
    g.access_error = error
    return None, error


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        _access, error = ensure_access()
        if error is not None:
            return error
        return fn(*args, **kwargs)

    return wrapper


def permission_required(*codes, mode="all"):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            access, error = ensure_access()
            if error is not None:
                return error
            role_codes = {role.code for role in access["roles"]}
            if "super_admin" in role_codes:
                return fn(*args, **kwargs)
            owned = access["permissions"]
            if mode == "any":
                allowed = any(code in owned for code in codes)
            else:
                allowed = all(code in owned for code in codes)
            if not allowed:
                return fail("无权限", 40300, 403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
