import hashlib
import secrets
from datetime import datetime, timezone

import jwt
from flask import current_app, request
from sqlalchemy import select, update

from app.common.time import utcnow
from app.extensions import db
from app.models.entities import User, UserSession


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": now,
        "exp": now + current_app.config["JWT_ACCESS_TOKEN_EXPIRES"],
    }
    token = jwt.encode(payload, current_app.config["JWT_SECRET_KEY"], algorithm="HS256")
    if isinstance(token, bytes):
        return token.decode("ascii")
    return token


def decode_access_token(token: str):
    try:
        payload = jwt.decode(
            token,
            current_app.config["JWT_SECRET_KEY"],
            algorithms=["HS256"],
        )
    except jwt.ExpiredSignatureError:
        return "expired", None
    except jwt.PyJWTError:
        return "invalid", None
    if payload.get("type") != "access":
        return "invalid", None
    return "ok", payload


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_session(user: User) -> tuple[str, str]:
    access = create_access_token(user.id)
    refresh = secrets.token_urlsafe(48)
    forwarded = request.headers.get("X-Forwarded-For", "")
    ip = (forwarded.split(",")[0].strip() or request.remote_addr or "")[:64] or None
    agent = (request.user_agent.string or "")[:255] or None
    db.session.add(
        UserSession(
            user_id=user.id,
            token_hash=_token_hash(refresh),
            expires_at=utcnow() + current_app.config["JWT_REFRESH_TOKEN_EXPIRES"],
            user_agent=agent,
            ip=ip,
        )
    )
    return access, refresh


def rotate_session(refresh_token: str):
    session = db.session.scalar(
        select(UserSession).where(UserSession.token_hash == _token_hash(refresh_token))
    )
    if session is None:
        return None
    if session.revoked_at is not None:
        db.session.execute(
            update(UserSession)
            .where(UserSession.user_id == session.user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        db.session.commit()
        return None
    if session.expires_at <= utcnow():
        return None
    user = db.session.get(User, session.user_id)
    if user is None or user.status != "active" or user.deleted_at is not None:
        return None
    session.revoked_at = utcnow()
    access, refresh = issue_session(user)
    db.session.commit()
    return access, refresh, user


def revoke_session(refresh_token: str) -> None:
    session = db.session.scalar(
        select(UserSession).where(UserSession.token_hash == _token_hash(refresh_token))
    )
    if session is not None and session.revoked_at is None:
        session.revoked_at = utcnow()
        db.session.commit()
