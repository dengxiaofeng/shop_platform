"""定时任务调度服务。

模型与交互参考 mars-admin 的 sys_job / sys_job_log：
- cron 表达式、任务分组、暂停/恢复、立即执行、执行日志
- 错过后策略（immediate 补执行一次 / skip 跳过）
- 并发控制（同一任务未结束时是否允许再次触发）
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from croniter import croniter
from sqlalchemy import func, select, update

from app.extensions import db
from app.models.entities import ScheduledJob, ScheduledJobLog

# 超过该秒数才视为“错过”（beat 每 30 秒扫描一次，留出抖动空间）
MISFIRE_GRACE_SECONDS = 120
# running 日志超过该时长仍未结束，视为 worker 异常退出
STALE_RUNNING_SECONDS = 2 * 60 * 60
JOB_STATUSES = ("running", "paused")
LOG_STATUSES = ("running", "succeeded", "failed", "skipped")
MISFIRE_POLICIES = (
    {"value": "immediate", "label": "错过后立即补执行一次"},
    {"value": "skip", "label": "错过后跳过本次"},
)
TRIGGER_TYPES = {"cron": "定时触发", "manual": "手动触发"}


_ORDER_SYNC_PARAMS: list[dict[str, Any]] = [
    {
        "key": "account_id",
        "label": "店铺 ID",
        "type": "number",
        "placeholder": "留空同步全部已启用店铺",
    },
    {
        "key": "since",
        "label": "增量起点",
        "type": "text",
        "placeholder": "2026-12-01T00:00:00，留空用游标",
    },
    {
        "key": "max_pages",
        "label": "最大页数",
        "type": "number",
        "placeholder": "默认 20",
    },
]

_ORDER_SYNC_TASK_DEFS: dict[str, tuple[str, str, str]] = {
    "orders.sync_miniprogram": (
        "wechat_mp",
        "同步小程序订单",
        "拉取微信小程序增量订单写入本地订单表；参数留空时按店铺游标继续。",
    ),
    "orders.sync_fen95": (
        "fen95",
        "同步 95 分订单",
        "按已上架 goods_sn 拉取 95 分订单；参数留空时同步全部已启用店铺。",
    ),
    "orders.sync_ebay": (
        "ebay",
        "同步 eBay 订单",
        "拉取 eBay Fulfillment 增量订单（sell.fulfillment）；参数留空时按 order_sync_logs 游标继续。",
    ),
}

ORDER_SYNC_TASK_KEYS = frozenset(_ORDER_SYNC_TASK_DEFS)


def _parse_order_sync_parameters(parameters: dict[str, Any]) -> tuple[int | None, str | None, int]:
    from app.services.order_sync import MAX_PAGES

    account_id = parameters.get("account_id") or None
    since = str(parameters.get("since") or "").strip() or None
    try:
        max_pages = int(parameters.get("max_pages") or MAX_PAGES)
    except (TypeError, ValueError):
        max_pages = MAX_PAGES
    try:
        account_id = int(account_id) if account_id else None
    except (TypeError, ValueError) as exc:
        raise ValueError("店铺 ID 必须是数字") from exc
    return account_id, since, max_pages


def _run_platform_order_sync(platform_code: str, parameters: dict[str, Any]) -> dict[str, Any]:
    from app.tasks.orders import _sync_platform_orders

    account_id, since, max_pages = _parse_order_sync_parameters(parameters)
    return _sync_platform_orders(
        platform_code, None, account_id, since, max_pages, trigger="schedule"
    )


def _order_sync_task_spec(platform_code: str, *, label: str, description: str) -> dict[str, Any]:
    return {
        "label": label,
        "group": "订单同步",
        "description": description,
        "params": _ORDER_SYNC_PARAMS,
        "runner": lambda parameters, pc=platform_code: _run_platform_order_sync(pc, parameters),
    }


def _run_ping(_parameters: dict[str, Any]) -> dict[str, Any]:
    return {"pong": True, "at": datetime.now().isoformat(timespec="seconds")}


def _run_reconcile_fen95_listing_statuses(_parameters: dict[str, Any]) -> dict[str, Any]:
    from app.tasks.publishing import _reconcile_fen95_listing_statuses

    return _reconcile_fen95_listing_statuses()


def ensure_task_registered(task_key: str) -> dict[str, Any] | None:
    """按 task_key 取注册项；订单同步类任务若缺失则惰性补注册（便于 worker 热更新后自愈）。"""
    key = str(task_key or "").strip()
    if not key:
        return None
    spec = TASK_REGISTRY.get(key)
    if spec is not None:
        return spec
    meta = _ORDER_SYNC_TASK_DEFS.get(key)
    if meta is None:
        return None
    platform_code, label, description = meta
    spec = _order_sync_task_spec(platform_code, label=label, description=description)
    TASK_REGISTRY[key] = spec
    return spec


def _build_task_registry() -> dict[str, dict[str, Any]]:
    registry: dict[str, dict[str, Any]] = {
        key: _order_sync_task_spec(platform_code, label=label, description=description)
        for key, (platform_code, label, description) in _ORDER_SYNC_TASK_DEFS.items()
    }
    registry["system.ping"] = {
        "label": "系统心跳",
        "group": "系统",
        "description": "仅用于验证调度链路是否正常，不访问外部服务。",
        "params": [],
        "runner": _run_ping,
    }
    registry["publishing.reconcile_fen95"] = {
        "label": "核对 95 分挂售状态",
        "group": "挂售",
        "description": "调用 95 分 goodsInfo 核对挂售中/待核对商品的实际状态，修正回调未到达导致的状态滞留。",
        "params": [],
        "runner": _run_reconcile_fen95_listing_statuses,
    }
    return registry


TASK_REGISTRY: dict[str, dict[str, Any]] = _build_task_registry()


def task_definitions() -> list[dict[str, Any]]:
    return [
        {
            "key": key,
            "label": spec["label"],
            "group": spec["group"],
            "description": spec["description"],
            "params": spec["params"],
        }
        for key, spec in TASK_REGISTRY.items()
    ]


def cron_presets() -> list[dict[str, str]]:
    return [
        {"label": "每 5 分钟", "value": "*/5 * * * *"},
        {"label": "每 30 分钟", "value": "0,30 * * * *"},
        {"label": "每小时整点", "value": "0 * * * *"},
        {"label": "每天 02:00", "value": "0 2 * * *"},
        {"label": "每周一 09:00", "value": "0 9 * * 1"},
    ]


def _cron_iter(expression: str, base: datetime) -> croniter:
    fields = expression.split()
    if len(fields) == 6:
        # 兼容 Quartz 风格：秒 分 时 日 月 周
        return croniter(expression, base, second_at_beginning=True)
    return croniter(expression, base)


def validate_cron(expression: str) -> str:
    expression = " ".join(str(expression or "").split())
    if not expression:
        raise ValueError("cron 表达式不能为空")
    if len(expression) > 64:
        raise ValueError("cron 表达式过长")
    if len(expression.split()) not in (5, 6):
        raise ValueError("cron 需为 5 段（分 时 日 月 周）或 6 段（秒 分 时 日 月 周）")
    try:
        _cron_iter(expression, datetime.now())
    except (KeyError, ValueError) as exc:
        raise ValueError(f"cron 表达式无效：{expression}") from exc
    return expression


def next_fire(expression: str, base: datetime | None = None) -> datetime:
    base = base or datetime.now()
    return _cron_iter(expression, base).get_next(datetime).replace(microsecond=0)


def next_fire_or_none(expression: str, base: datetime | None = None) -> datetime | None:
    try:
        return next_fire(expression, base)
    except (KeyError, ValueError):
        return None


def normalize_job_payload(
    payload: dict[str, Any], current: ScheduledJob | None = None
) -> dict[str, Any]:
    """校验并归一化新增/编辑任务的入参。"""
    name = str(payload.get("name", current.name if current else "") or "").strip()
    if not name:
        raise ValueError("任务名称不能为空")
    if len(name) > 64:
        raise ValueError("任务名称不能超过 64 个字符")

    task_key = str(payload.get("task_key", current.task_key if current else "") or "").strip()
    if ensure_task_registered(task_key) is None:
        raise ValueError("调用目标未注册")

    raw_parameters = payload.get("parameters", current.parameters if current else None) or {}
    if not isinstance(raw_parameters, dict):
        raise ValueError("任务参数必须是 JSON 对象")
    parameters: dict[str, Any] = {}
    for key, value in raw_parameters.items():
        if not isinstance(key, str) or not key.strip() or len(key) > 32:
            raise ValueError("参数名无效")
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if isinstance(value, (dict, list, bool)):
            raise ValueError(f"参数 {key} 只支持字符串或数字")
        if isinstance(value, (int, float)) or isinstance(value, str):
            parameters[key.strip()] = value
        else:
            raise ValueError(f"参数 {key} 只支持字符串或数字")

    cron_expression = validate_cron(
        payload.get("cron_expression", current.cron_expression if current else "")
    )

    misfire_policy = str(
        payload.get("misfire_policy", current.misfire_policy if current else "immediate")
    )
    if misfire_policy not in {item["value"] for item in MISFIRE_POLICIES}:
        raise ValueError("错过策略无效")

    concurrent_raw = payload.get("concurrent", current.concurrent if current else 0)
    concurrent = 1 if concurrent_raw in (1, "1", True, "true", "True") else 0

    status = str(payload.get("status", current.status if current else "running"))
    if status not in JOB_STATUSES:
        raise ValueError("任务状态无效")

    job_group = str(
        payload.get("job_group", current.job_group if current else "") or TASK_REGISTRY[task_key]["group"]
    ).strip()
    if not job_group:
        job_group = "default"
    if len(job_group) > 32:
        raise ValueError("任务分组不能超过 32 个字符")

    remark = str(payload.get("remark", current.remark if current else "") or "").strip()
    if len(remark) > 255:
        raise ValueError("备注不能超过 255 个字符")

    return {
        "name": name,
        "job_group": job_group,
        "task_key": task_key,
        "parameters": parameters,
        "cron_expression": cron_expression,
        "misfire_policy": misfire_policy,
        "concurrent": concurrent,
        "status": status,
        "remark": remark or None,
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def serialize_job(job: ScheduledJob) -> dict[str, Any]:
    spec = TASK_REGISTRY.get(job.task_key, {})
    return {
        "id": job.id,
        "name": job.name,
        "job_group": job.job_group,
        "task_key": job.task_key,
        "task_label": spec.get("label", job.task_key),
        "parameters": job.parameters or {},
        "cron_expression": job.cron_expression,
        "misfire_policy": job.misfire_policy,
        "concurrent": job.concurrent,
        "status": job.status,
        "remark": job.remark,
        "last_run_at": _iso(job.last_run_at),
        "next_run_at": _iso(job.next_run_at),
        "last_status": job.last_status,
        "created_at": _iso(job.created_at),
        "updated_at": _iso(job.updated_at),
    }


def serialize_log(log: ScheduledJobLog) -> dict[str, Any]:
    return {
        "id": log.id,
        "scheduled_job_id": log.scheduled_job_id,
        "job_name": log.job_name,
        "job_group": log.job_group,
        "task_key": log.task_key,
        "trigger_type": log.trigger_type,
        "trigger_label": TRIGGER_TYPES.get(log.trigger_type, log.trigger_type),
        "status": log.status,
        "message": log.message,
        "error": log.error,
        "started_at": _iso(log.started_at),
        "finished_at": _iso(log.finished_at),
        "duration_ms": log.duration_ms,
        "created_at": _iso(log.created_at),
    }


def summarize_result(task_key: str, result: Any) -> str:
    if task_key in ORDER_SYNC_TASK_KEYS and isinstance(result, dict):
        results = result.get("results") or []
        created = sum(int(item.get("created") or 0) for item in results if isinstance(item, dict))
        updated = sum(int(item.get("updated") or 0) for item in results if isinstance(item, dict))
        row_failed = sum(int(item.get("failed") or 0) for item in results if isinstance(item, dict))
        errors = [item for item in results if isinstance(item, dict) and item.get("error")]
        failed = row_failed + len(errors)
        message = (
            f"同步 {result.get('accounts', 0)} 个店铺：新增 {created}，更新 {updated}，失败 {failed}"
        )
        if errors:
            message += f"；首个错误：{str(errors[0]['error'])[:200]}"
        return message
    if result is None:
        return "执行完成"
    if isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)[:1000]
    return str(result)[:1000]


def has_running_log(job_id: int) -> bool:
    return (
        db.session.scalar(
            select(func.count(ScheduledJobLog.id)).where(
                ScheduledJobLog.scheduled_job_id == job_id,
                ScheduledJobLog.status == "running",
            )
        )
        or 0
    ) > 0


def execute_scheduled_job(job_id: int, log_id: int) -> dict[str, Any]:
    """同步执行一次任务并回写日志；由 Celery 任务或同步兜底调用。"""
    job = db.session.get(ScheduledJob, int(job_id))
    log = db.session.get(ScheduledJobLog, int(log_id))
    if log is None:
        return {"status": "missing", "message": "执行日志不存在"}
    if log.status != "running":
        return {"status": log.status, "message": "该次执行已结束"}

    started_at = log.started_at or datetime.now()
    log.started_at = started_at
    status = "succeeded"
    message = "执行完成"
    error: str | None = None
    try:
        if job is None:
            raise ValueError("任务已删除")
        task_key = str(job.task_key or "").strip()
        if task_key != job.task_key:
            job.task_key = task_key
        spec = ensure_task_registered(task_key)
        if spec is None:
            raise ValueError(f"调用目标 {task_key} 未注册")
        parameters = job.parameters if isinstance(job.parameters, dict) else {}
        result = spec["runner"](parameters)
        message = summarize_result(task_key, result)
    except Exception as exc:  # noqa: BLE001 - 单次执行失败要落日志而不是抛出
        db.session.rollback()
        job = db.session.get(ScheduledJob, int(job_id))
        log = db.session.get(ScheduledJobLog, int(log_id))
        if log is None:
            return {"status": "missing", "message": "执行日志不存在"}
        log.started_at = started_at
        status = "failed"
        message = "执行失败"
        error = f"{type(exc).__name__}: {exc}"[:1000]

    finished_at = datetime.now()
    log.status = status
    log.message = message[:2000]
    log.error = error
    log.finished_at = finished_at
    log.duration_ms = max(0, int((finished_at - started_at).total_seconds() * 1000))
    if job is not None:
        job.last_run_at = started_at
        job.last_status = status
    db.session.commit()
    return {"status": status, "message": message, "error": error}


def trigger_job(
    job: ScheduledJob,
    trigger_type: str = "manual",
    allow_inline: bool = True,
    *,
    sync: bool = False,
) -> ScheduledJobLog:
    """立即执行一次（不影响 cron 计划），返回执行日志。

    sync=True 时在 API 进程内同步跑完（适合任务中心「立即执行」，无 worker 也能看到结果）。
    """
    if trigger_type not in TRIGGER_TYPES:
        trigger_type = "manual"
    if job.concurrent and has_running_log(job.id):
        raise RuntimeError("任务正在执行中，请稍后再试")
    log = ScheduledJobLog(
        scheduled_job_id=job.id,
        job_name=job.name,
        job_group=job.job_group,
        task_key=job.task_key,
        trigger_type=trigger_type,
        status="running",
        message="已提交执行",
        started_at=datetime.now(),
    )
    db.session.add(log)
    db.session.commit()

    if sync:
        execute_scheduled_job(job.id, log.id)
        db.session.refresh(log)
        return log

    from app.tasks.scheduler import run_scheduled_job

    try:
        run_scheduled_job.delay(job.id, log.id)
    except Exception as exc:  # noqa: BLE001 - broker 不可用时同步兜底
        if not allow_inline:
            log.status = "failed"
            log.error = f"无法提交到 Celery：{exc}"[:1000]
            log.finished_at = datetime.now()
            job.last_status = "failed"
            db.session.commit()
            raise
        execute_scheduled_job(job.id, log.id)
        db.session.refresh(log)
    return log


def _claim_due_jobs(now: datetime) -> list[tuple[int, datetime]]:
    """推进到期任务的 next_run_at，返回成功抢占到的 (任务 ID, 计划时间)。"""
    jobs = list(
        db.session.scalars(
            select(ScheduledJob)
            .where(ScheduledJob.status == "running")
            .order_by(ScheduledJob.id)
        )
    )
    claimed: list[tuple[int, datetime]] = []
    for job in jobs:
        if job.next_run_at is None:
            upcoming = next_fire_or_none(job.cron_expression, now)
            if upcoming is None:
                job.status = "paused"
                job.last_status = "failed"
                db.session.add(
                    ScheduledJobLog(
                        scheduled_job_id=job.id,
                        job_name=job.name,
                        job_group=job.job_group,
                        task_key=job.task_key,
                        trigger_type="cron",
                        status="failed",
                        message="cron 表达式无效，任务已自动暂停",
                        error=f"无效表达式：{job.cron_expression}"[:1000],
                        started_at=now,
                        finished_at=now,
                    )
                )
            else:
                job.next_run_at = upcoming
            continue
        if job.next_run_at > now:
            continue
        scheduled_for = job.next_run_at
        upcoming = next_fire_or_none(job.cron_expression, now)
        if upcoming is None:
            continue
        # 原子推进 next_run_at，多个 beat 实例同时扫描时只有一个能抢到
        changed = db.session.execute(
            update(ScheduledJob)
            .where(
                ScheduledJob.id == job.id,
                ScheduledJob.status == "running",
                ScheduledJob.next_run_at == scheduled_for,
            )
            .values(next_run_at=upcoming)
        ).rowcount
        if changed == 1:
            claimed.append((job.id, scheduled_for))
    db.session.commit()
    return claimed


def _dispatch_claimed(job_id: int, now: datetime) -> str:
    job = db.session.get(ScheduledJob, job_id)
    if job is None:
        return "skipped"
    if job.concurrent and has_running_log(job.id):
        db.session.add(
            ScheduledJobLog(
                scheduled_job_id=job.id,
                job_name=job.name,
                job_group=job.job_group,
                task_key=job.task_key,
                trigger_type="cron",
                status="skipped",
                message="上一次执行尚未结束，本次跳过",
                started_at=now,
                finished_at=now,
                duration_ms=0,
            )
        )
        db.session.commit()
        return "skipped"

    log = ScheduledJobLog(
        scheduled_job_id=job.id,
        job_name=job.name,
        job_group=job.job_group,
        task_key=job.task_key,
        trigger_type="cron",
        status="running",
        message="已提交执行",
        started_at=now,
    )
    db.session.add(log)
    db.session.commit()

    from app.tasks.scheduler import run_scheduled_job

    try:
        run_scheduled_job.delay(job.id, log.id)
    except Exception as exc:  # noqa: BLE001 - broker 异常要落日志，避免任务挂着 running
        log.status = "failed"
        log.error = f"无法提交到 Celery：{exc}"[:1000]
        log.finished_at = datetime.now()
        job.last_status = "failed"
        db.session.commit()
        return "failed"
    return "dispatched"


def _fail_stale_logs(now: datetime) -> int:
    """把长时间停留在 running 的日志标记失败，避免任务被永久判定为执行中。"""
    threshold = now - timedelta(seconds=STALE_RUNNING_SECONDS)
    logs = list(
        db.session.scalars(
            select(ScheduledJobLog).where(
                ScheduledJobLog.status == "running",
                ScheduledJobLog.started_at.is_not(None),
                ScheduledJobLog.started_at < threshold,
            )
        )
    )
    if not logs:
        return 0
    for log in logs:
        log.status = "failed"
        log.message = "执行超时，已自动标记失败"
        log.error = log.error or "running 状态超过 2 小时未结束"
        log.finished_at = now
        if log.started_at is not None:
            log.duration_ms = int((now - log.started_at).total_seconds() * 1000)
        if log.scheduled_job_id is not None:
            job = db.session.get(ScheduledJob, log.scheduled_job_id)
            if job is not None:
                job.last_status = "failed"
    db.session.commit()
    return len(logs)


def dispatch_due_jobs(now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now()
    _fail_stale_logs(now)
    claimed = _claim_due_jobs(now)
    summary = {"scanned": len(claimed), "dispatched": 0, "skipped": 0, "failed": 0}
    for job_id, scheduled_for in claimed:
        job = db.session.get(ScheduledJob, job_id)
        if job is None:
            summary["skipped"] += 1
            continue
        late = (now - scheduled_for).total_seconds()
        if late > MISFIRE_GRACE_SECONDS and job.misfire_policy == "skip":
            summary["skipped"] += 1
            continue
        outcome = _dispatch_claimed(job_id, now)
        summary[outcome] = summary.get(outcome, 0) + 1
    return summary


def job_summary() -> dict[str, int]:
    total = db.session.scalar(select(func.count(ScheduledJob.id))) or 0
    active = (
        db.session.scalar(
            select(func.count(ScheduledJob.id)).where(ScheduledJob.status == "running")
        )
        or 0
    )
    today = date.today()
    today_total = (
        db.session.scalar(
            select(func.count(ScheduledJobLog.id)).where(
                func.date(ScheduledJobLog.created_at) == today
            )
        )
        or 0
    )
    today_failed = (
        db.session.scalar(
            select(func.count(ScheduledJobLog.id)).where(
                func.date(ScheduledJobLog.created_at) == today,
                ScheduledJobLog.status == "failed",
            )
        )
        or 0
    )
    return {
        "total": total,
        "active": active,
        "paused": total - active,
        "today_runs": today_total,
        "today_failed": today_failed,
    }
