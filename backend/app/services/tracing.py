"""API 与业务链路追踪。

- api_traces：每个 /api/v1 请求的耗时、状态、操作人，请求结束后以独立连接落库，
  与业务事务解耦，写入失败不影响响应。
- business_events：上架/下架、订单同步/发货/售后等业务动作，与业务数据同事务提交，
  通过 trace_id（即请求的 X-Request-Id）关联到入口请求。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any
from uuid import uuid4

from flask import g, has_request_context, request
from sqlalchemy import text

from app.common.time import utcnow
from app.extensions import db
from app.models.entities import BusinessEvent

# 不记录：健康检查、追踪查询自身（避免自激），以及图片二进制响应
_EXCLUDED_PREFIXES = ("/api/v1/health", "/api/v1/system/traces")
_IMAGE_PATH = re.compile(r"^/api/v1/products/\d+/(image|images/\d+)$")

# 请求/响应参数落库前脱敏与截断
_SENSITIVE_KEYS = {
    "password",
    "passwd",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
}
_PAYLOAD_LIMIT = 8000
_QUERY_LIMIT = 2000

ACTION_LABELS = {
    "product.shelf_up": "商品上架",
    "product.shelf_down": "商品下架",
    "order.synced": "订单入库",
    "order.shipped": "订单发货",
    "order.refund_requested": "售后申请",
    "order.sync": "订单同步",
    "listing.publish": "刊登发布",
    "listing.unpublish": "刊登下架",
    "listing.reviewed": "平台审核结果",
    "procurement.created": "采购单登记",
    "procurement.updated": "采购单更新",
    "procurement.received": "采购入库",
    "procurement.cancelled": "采购单取消",
    "supplier.created": "供应商创建",
    "supplier.updated": "供应商更新",
}

STATUS_LABELS = {"succeeded": "成功", "failed": "失败", "partially_succeeded": "部分成功"}


def start_request_trace() -> None:
    g.trace_started_at = time.perf_counter()


def _current_actor() -> tuple[int | None, str | None]:
    access = getattr(g, "access", None)
    if isinstance(access, dict):
        user = access.get("user")
        if user is not None:
            return user.id, user.username
    return getattr(g, "current_user_id", None), None


def _request_id() -> str | None:
    if not has_request_context():
        return None
    return getattr(g, "request_id", None)


def record_event(
    entity_type: str,
    entity_id: int | None,
    action: str,
    *,
    entity_no: str | None = None,
    status: str = "succeeded",
    message: str | None = None,
    detail: Any | None = None,
    trace_id: str | None = None,
    actor_id: int | None = None,
) -> BusinessEvent:
    """写一条业务事件；由调用方在业务事务中 commit，回滚时事件一并丢弃。"""
    if actor_id is None and has_request_context():
        actor_id = _current_actor()[0]
    event = BusinessEvent(
        trace_id=(trace_id or _request_id() or None),
        entity_type=entity_type[:32],
        entity_id=entity_id,
        entity_no=str(entity_no)[:64] if entity_no else None,
        action=action[:64],
        status=status[:16],
        message=str(message)[:255] if message else None,
        detail=detail,
        actor_id=actor_id,
    )
    db.session.add(event)
    return event


def _sanitize(value: Any, depth: int = 0) -> Any:
    """递归脱敏敏感字段并限制长度，避免把密钥/令牌写入追踪。"""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {
            str(key): "***" if str(key).lower() in _SENSITIVE_KEYS else _sanitize(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize(item, depth + 1) for item in value[:50]]
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000] + "…"
    return value


def _truncate(value: str, limit: int = _PAYLOAD_LIMIT) -> str:
    return value if len(value) <= limit else value[:limit] + "…(truncated)"


def _request_payload() -> tuple[str | None, str | None]:
    """采集请求 query 与 body（JSON/form/原始文本），敏感字段脱敏。"""
    query = request.query_string.decode("utf-8", "ignore").strip()
    body: str | None = None
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.is_json:
            parsed = request.get_json(silent=True)
            if parsed is not None:
                body = _truncate(json.dumps(_sanitize(parsed), ensure_ascii=False))
        elif request.mimetype == "multipart/form-data":
            form = {key: value for key, value in request.form.items()}
            if form or request.files:
                body = _truncate(
                    json.dumps(
                        {**_sanitize(form), "_files": [file.filename for file in request.files.values()]},
                        ensure_ascii=False,
                    )
                )
        elif request.form:
            body = _truncate(json.dumps(_sanitize(request.form.to_dict()), ensure_ascii=False))
        else:
            raw = request.get_data(cache=True, as_text=True)
            if raw and raw.strip():
                body = _truncate(raw.strip())
    return (query[:_QUERY_LIMIT] or None), body


def _response_payload(response) -> str | None:
    """采集 JSON 响应体；流式/文件响应不读取，敏感字段脱敏。"""
    if response.direct_passthrough or response.is_streamed or response.mimetype != "application/json":
        return None
    try:
        raw = response.get_data(as_text=True)
    except Exception:  # noqa: BLE001 - 响应体读取失败不影响业务
        return None
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return _truncate(raw)
    return _truncate(json.dumps(_sanitize(parsed), ensure_ascii=False))


def record_model_call(
    *,
    provider: str,
    model: str,
    status: str,
    duration_ms: int,
    status_code: int = 200,
    request_summary: Any | None = None,
    response_summary: Any | None = None,
    error: str | None = None,
) -> None:
    """记录一次模型接口调用（出站请求）到 api_traces，独立连接，失败静默。

    path 以 model:// 开头与入口 API 请求区分：model://{provider}/{model}；
    调用发生在某次 API 请求内时，request_id 与该请求（X-Request-Id）关联，
    便于在接口追踪里把“请求 → 模型调用”串起来。
    """
    try:
        request_id = _request_id() or f"model-{uuid4().hex[:16]}"
        user_id, username = _current_actor()
        request_text = None
        if request_summary is not None:
            request_text = _truncate(json.dumps(_sanitize(request_summary), ensure_ascii=False))
        response_text = None
        if response_summary is not None:
            response_text = _truncate(json.dumps(_sanitize(response_summary), ensure_ascii=False))
        elif error:
            response_text = _truncate(json.dumps({"error": str(error)[:800]}, ensure_ascii=False))
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ssj_api_traces "
                    "(request_id, method, path, status_code, duration_ms, user_id, username, client_ip, "
                    "request_query, request_body, response_body, created_at) "
                    "VALUES (:request_id, :method, :path, :status_code, :duration_ms, :user_id, :username, :client_ip, "
                    ":request_query, :request_body, :response_body, :created_at)"
                ),
                {
                    "request_id": request_id[:64],
                    "method": "POST",
                    "path": f"model://{provider}/{model}"[:255],
                    "status_code": int(status_code),
                    "duration_ms": max(int(duration_ms), 0),
                    "user_id": user_id,
                    "username": username[:64] if username else None,
                    "client_ip": None,
                    "request_query": None,
                    "request_body": request_text,
                    "response_body": response_text,
                    "created_at": utcnow(),
                },
            )
    except Exception:  # noqa: BLE001 - 追踪写入失败不能影响业务
        pass


def persist_api_trace(response) -> None:
    """after_request：把当前 API 请求写入 api_traces（独立连接，失败静默）。"""
    if not has_request_context():
        return
    path = request.path
    if not path.startswith("/api/v1/"):
        return
    if request.method.upper() == "OPTIONS":
        return
    if any(path.startswith(prefix) for prefix in _EXCLUDED_PREFIXES):
        return
    if _IMAGE_PATH.match(path):
        return

    started = getattr(g, "trace_started_at", None)
    duration_ms = int((time.perf_counter() - started) * 1000) if started else 0
    user_id, username = _current_actor()
    forwarded = request.headers.get("X-Forwarded-For") or ""
    client_ip = (forwarded.split(",")[0].strip() or request.remote_addr or "")[:64] or None
    try:
        request_query, request_body = _request_payload()
        response_body = _response_payload(response)
    except Exception:  # noqa: BLE001 - 参数采集失败不影响追踪主体
        request_query = request_body = response_body = None
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ssj_api_traces "
                    "(request_id, method, path, status_code, duration_ms, user_id, username, client_ip, "
                    "request_query, request_body, response_body, created_at) "
                    "VALUES (:request_id, :method, :path, :status_code, :duration_ms, :user_id, :username, :client_ip, "
                    ":request_query, :request_body, :response_body, :created_at)"
                ),
                {
                    "request_id": getattr(g, "request_id", "")[:64],
                    "method": request.method.upper()[:10],
                    "path": path[:255],
                    "status_code": response.status_code,
                    "duration_ms": max(duration_ms, 0),
                    "user_id": user_id,
                    "username": username[:64] if username else None,
                    "client_ip": client_ip,
                    "request_query": request_query,
                    "request_body": request_body,
                    "response_body": response_body,
                    "created_at": utcnow(),
                },
            )
    except Exception:  # noqa: BLE001 - 追踪写入失败不能影响业务响应
        pass


def serialize_event(event: BusinessEvent) -> dict:
    return {
        "id": event.id,
        "trace_id": event.trace_id,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "entity_no": event.entity_no,
        "action": event.action,
        "action_label": ACTION_LABELS.get(event.action, event.action),
        "status": event.status,
        "status_label": STATUS_LABELS.get(event.status, event.status),
        "message": event.message,
        "detail": event.detail,
        "actor_id": event.actor_id,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }
