from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import socket
from typing import Any
from urllib.parse import urlparse, urlunparse

from sqlalchemy import func, or_, select

from app.common.time import utcnow
from app.extensions import db
from app.models.entities import (
    CollectionResult,
    CollectionSource,
    CollectionTask,
    Job,
    JobItem,
    Product,
    User,
)
from app.services.crawler_adapters import adapter_meta, discover_crawler_targets
from app.services.recognition import create_product_from_fields

_BLOCKED_HOST_PATTERNS = (
    re.compile(r"^localhost$", re.I),
    re.compile(r"\.local$", re.I),
    re.compile(r"metadata\.google\.internal$", re.I),
)


def _normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("仅支持 http 或 https 链接")
    if not parsed.netloc:
        raise ValueError("链接格式无效")
    netloc = parsed.netloc.lower()
    if parsed.username or parsed.password:
        raise ValueError("链接中不能包含账号信息")
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return urlunparse((parsed.scheme.lower(), netloc, path, "", "", ""))


def _hostname_resolves_to_blocked_ip(hostname: str) -> bool:
    if any(pattern.search(hostname) for pattern in _BLOCKED_HOST_PATTERNS):
        return True
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved:
            return True
        if ip_str == "169.254.169.254":
            return True
    return False


def validate_collection_url(url: str) -> tuple[str, str]:
    normalized = _normalize_url(url)
    parsed = urlparse(normalized)
    host = parsed.hostname or ""
    internal_spider = "/.internal/spider/" in (parsed.path or "")
    if not internal_spider and _hostname_resolves_to_blocked_ip(host):
        raise ValueError("该地址不允许采集（内网、环回或元数据地址）")
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return normalized, digest


def _domain_allowed(hostname: str, allowed_domains: list[str]) -> bool:
    host = hostname.lower()
    for domain in allowed_domains:
        domain = str(domain).lower().strip()
        if not domain:
            continue
        if host == domain or host.endswith(f".{domain}"):
            return True
    return False


def resolve_source_for_url(url: str, sources: list[CollectionSource]) -> CollectionSource | None:
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    enabled = [source for source in sources if source.enabled]
    for source in enabled:
        domains = source.allowed_domains if isinstance(source.allowed_domains, list) else []
        if domains and _domain_allowed(hostname, domains):
            return source
    for source in enabled:
        domains = source.allowed_domains if isinstance(source.allowed_domains, list) else []
        if source.code == "url" and not domains:
            return source
    return None


def mock_collect_payload(url: str, normalized: str) -> dict[str, Any]:
    parsed = urlparse(normalized)
    host = parsed.hostname or "unknown"
    slug = (parsed.path.rstrip("/").split("/")[-1] or "item")[:48]
    title = f"采集商品 · {host.split('.')[0].title()} · {slug.replace('-', ' ')[:40]}"
    return {
        "title": title,
        "brand": host.split(".")[0].upper() if host else None,
        "description": f"爬虫 Job 抓取快照（演示）。原始地址：{url}",
        "source_url": url,
        "reference_price": None,
        "currency": "CNY",
        "specification": None,
        "article_no": slug[:64] if slug else None,
        "images": [],
        "provider_mode": "mock",
    }


def run_collection_task(task: CollectionTask) -> CollectionResult:
    task.status = "running"
    task.error = None
    db.session.flush()
    try:
        normalized, url_hash = validate_collection_url(task.url)
        task.normalized_url = normalized
        task.url_hash = url_hash
        payload = mock_collect_payload(task.url, normalized)
        external_id = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]
        existing = db.session.scalar(
            select(CollectionResult.id)
            .join(CollectionTask, CollectionTask.id == CollectionResult.task_id)
            .where(CollectionResult.external_product_id == external_id)
            .where(CollectionTask.id != task.id)
            .limit(1)
        )
        result = CollectionResult(
            task_id=task.id,
            external_product_id=external_id,
            raw_data={"url": task.url, "normalized_url": normalized, "mock": True},
            normalized_data=payload,
            collected_at=utcnow(),
        )
        db.session.add(result)
        task.status = "needs_review" if existing else "succeeded"
        if existing:
            task.error = "检测到相同外部商品 ID 的历史采集，请人工核对后再入库"
        db.session.flush()
        if task.job_id:
            refresh_collection_job(task.job_id)
        return result
    except ValueError as exc:
        task.status = "failed"
        task.error = str(exc)[:1000]
        db.session.flush()
        if task.job_id:
            refresh_collection_job(task.job_id)
        raise
    except Exception:
        task.status = "failed"
        task.error = "采集执行失败"
        db.session.flush()
        if task.job_id:
            refresh_collection_job(task.job_id)
        raise


def url_allowed_for_source(url: str, source: CollectionSource) -> tuple[str, str]:
    normalized, url_hash = validate_collection_url(url)
    hostname = urlparse(normalized).hostname or ""
    domains = source.allowed_domains if isinstance(source.allowed_domains, list) else []
    if domains:
        if not _domain_allowed(hostname, domains):
            raise ValueError(f"链接域名不在「{source.name}」授权范围内")
    elif source.code != "url":
        raise ValueError(f"爬虫来源「{source.name}」尚未配置授权域名")
    return normalized, url_hash


def refresh_collection_job(job_id: int) -> None:
    job = db.session.get(Job, job_id)
    if job is None:
        return
    tasks = db.session.scalars(select(CollectionTask).where(CollectionTask.job_id == job_id)).all()
    total = len(tasks)
    counts: dict[str, int] = {}
    for task in tasks:
        counts[task.status] = counts.get(task.status, 0) + 1
    succeeded = counts.get("succeeded", 0)
    needs_review = counts.get("needs_review", 0)
    failed = counts.get("failed", 0)
    running = counts.get("running", 0) + counts.get("queued", 0) + counts.get("retrying", 0)
    job.progress = {
        "total": total,
        "succeeded": succeeded,
        "needs_review": needs_review,
        "failed": failed,
        "running": running,
    }
    if total == 0:
        job.status = "failed"
        job.error = job.error or "没有可执行的子任务"
    elif running > 0:
        job.status = "running"
        if job.started_at is None:
            job.started_at = utcnow()
    elif failed and (succeeded or needs_review):
        job.status = "partially_succeeded"
        job.finished_at = utcnow()
    elif failed == total:
        job.status = "failed"
        job.finished_at = utcnow()
    elif needs_review:
        job.status = "needs_review"
        job.finished_at = utcnow()
    else:
        job.status = "succeeded"
        job.finished_at = utcnow()
    db.session.flush()


def serialize_job_row(job: Job, *, creator: User | None, source: CollectionSource | None = None) -> dict[str, Any]:
    progress = job.progress if isinstance(job.progress, dict) else {}
    payload = job.payload if isinstance(job.payload, dict) else {}
    total = int(progress.get("total") or 0)
    done = int(progress.get("succeeded") or 0) + int(progress.get("needs_review") or 0) + int(progress.get("failed") or 0)
    return {
        "id": job.id,
        "name": payload.get("name") or f"爬虫 Job #{job.id}",
        "status": job.status,
        "error": job.error,
        "source": (
            {"id": source.id, "code": source.code, "name": source.name}
            if source
            else (
                {"id": payload.get("source_id"), "name": payload.get("source_name")}
                if payload.get("source_id")
                else None
            )
        ),
        "progress": progress,
        "percent": 0 if total == 0 else min(100, round(done / total * 100)),
        "created_by": creator.username if creator else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def create_collection_crawler_job(
    *,
    name: str,
    source_id: int,
    user_id: int | None,
) -> tuple[Job, list[CollectionTask], list[dict[str, str]]]:
    title = name.strip()
    if not title:
        raise ValueError("请填写 Job 名称")
    source = db.session.get(CollectionSource, source_id)
    if source is None or not source.enabled:
        raise ValueError("请选择已启用的爬虫来源")

    meta = adapter_meta(source)

    job = Job(
        job_type="collection",
        status="queued",
        idempotency_key=f"collection-{secrets.token_hex(16)}",
        created_by=user_id,
        started_at=utcnow(),
        payload={
            "name": title[:128],
            "source_id": source.id,
            "source_name": source.name,
            "source_code": source.code,
            "mode": "crawler",
            "adapter": meta,
            "demo": source.code == "url",
        },
        progress={"total": 0, "succeeded": 0, "needs_review": 0, "failed": 0, "running": 0},
    )
    db.session.add(job)
    db.session.flush()

    crawl_targets = discover_crawler_targets(source, job_id=job.id)
    job.payload = {**(job.payload or {}), "planned_targets": len(crawl_targets)}
    job.progress = {
        "total": len(crawl_targets),
        "succeeded": 0,
        "needs_review": 0,
        "failed": 0,
        "running": len(crawl_targets),
    }
    db.session.flush()

    created_tasks: list[CollectionTask] = []
    errors: list[dict[str, str]] = []
    for raw in crawl_targets:
        try:
            normalized, url_hash = url_allowed_for_source(raw, source)
            duplicate = db.session.scalar(
                select(CollectionTask.id)
                .where(CollectionTask.url_hash == url_hash, CollectionTask.job_id == job.id)
                .limit(1)
            )
            if duplicate:
                errors.append({"url": raw, "message": "Job 内重复的抓取目标"})
                continue
            task = CollectionTask(
                job_id=job.id,
                source_id=source.id,
                url=raw[:2048],
                normalized_url=normalized[:768],
                url_hash=url_hash,
                status="queued",
                created_by=user_id,
            )
            db.session.add(task)
            db.session.flush()
            db.session.add(
                JobItem(
                    job_id=job.id,
                    target_type="collection_task",
                    target_id=task.id,
                    status="queued",
                )
            )
            try:
                run_collection_task(task)
                item = db.session.scalar(
                    select(JobItem)
                    .where(JobItem.job_id == job.id, JobItem.target_id == task.id, JobItem.target_type == "collection_task")
                    .order_by(JobItem.id.desc())
                )
                if item:
                    item.status = task.status
                    if task.status == "failed":
                        item.error = task.error
            except ValueError as exc:
                errors.append({"url": raw, "message": str(exc)})
            created_tasks.append(task)
        except ValueError as exc:
            errors.append({"url": raw, "message": str(exc)})

    refresh_collection_job(job.id)
    if not created_tasks:
        job.status = "failed"
        job.error = errors[0]["message"] if errors else "未创建任何子任务"
        job.finished_at = utcnow()
    db.session.flush()
    return job, created_tasks, errors


def run_demo_crawler_job(*, user_id: int | None) -> tuple[Job, list[CollectionTask], list[dict[str, str]]]:
    """演示用：选默认来源并创建可验证的 collection Job。"""
    from datetime import datetime

    from app.services.crawler_adapters import demo_source_code

    source = db.session.scalar(select(CollectionSource).where(CollectionSource.code == demo_source_code()))
    if source is None:
        raise ValueError("未找到演示爬虫来源，请导入 sql/init.sql")
    domains = source.allowed_domains if isinstance(source.allowed_domains, list) else []
    if not domains:
        source.allowed_domains = ["95fen.com"]
    if not source.enabled:
        source.enabled = True
    source.name = source.name or "通用站点爬虫"
    db.session.flush()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return create_collection_crawler_job(
        name=f"演示验证 {stamp}",
        source_id=source.id,
        user_id=user_id,
    )


def serialize_task_row(
    task: CollectionTask,
    *,
    source: CollectionSource | None,
    creator: User | None,
    result: CollectionResult | None,
) -> dict[str, Any]:
    normalized = result.normalized_data if result and isinstance(result.normalized_data, dict) else {}
    display = normalized.get("title") if normalized else None
    if not display:
        display = f"抓取项 #{task.id}"
    return {
        "id": task.id,
        "job_id": task.job_id,
        "label": display,
        "url": task.url,
        "normalized_url": task.normalized_url,
        "status": task.status,
        "error": task.error,
        "source": {"id": source.id, "code": source.code, "name": source.name} if source else None,
        "created_by": creator.username if creator else None,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
        "result": {
            "id": result.id,
            "external_product_id": result.external_product_id,
            "collected_at": result.collected_at.isoformat() if result.collected_at else None,
            "confirmed_product_id": result.confirmed_product_id,
            "title": normalized.get("title"),
            "reference_price": normalized.get("reference_price"),
            "currency": normalized.get("currency"),
        }
        if result
        else None,
    }


def serialize_task_detail(task: CollectionTask) -> dict[str, Any]:
    source = db.session.get(CollectionSource, task.source_id)
    creator = db.session.get(User, task.created_by) if task.created_by else None
    result = db.session.scalar(
        select(CollectionResult).where(CollectionResult.task_id == task.id).order_by(CollectionResult.id.desc())
    )
    payload = serialize_task_row(task, source=source, creator=creator, result=result)
    similar: list[dict[str, Any]] = []
    if result and result.external_product_id:
        duplicates = db.session.scalars(
            select(CollectionResult)
            .where(CollectionResult.external_product_id == result.external_product_id)
            .where(CollectionResult.id != result.id)
            .limit(5)
        ).all()
        for row in duplicates:
            other_task = db.session.get(CollectionTask, row.task_id)
            similar.append(
                {
                    "result_id": row.id,
                    "task_id": row.task_id,
                    "url": other_task.url if other_task else None,
                    "confirmed_product_id": row.confirmed_product_id,
                }
            )
    normalized = result.normalized_data if result and isinstance(result.normalized_data, dict) else {}
    payload["normalized_data"] = normalized
    payload["raw_data"] = result.raw_data if result else None
    payload["similar_collections"] = similar
    if result:
        payload["result"] = {
            **(payload.get("result") or {}),
            "id": result.id,
            "normalized_data": normalized,
            "raw_data": result.raw_data,
        }
    return payload


def find_similar_products(title: str | None, limit: int = 5) -> list[dict[str, Any]]:
    if not title:
        return []
    pattern = f"%{title[:32]}%"
    rows = db.session.scalars(
        select(Product).where(Product.title.ilike(pattern)).order_by(Product.id.desc()).limit(limit)
    ).all()
    return [{"id": row.id, "title": row.title, "product_no": row.product_no} for row in rows]


def confirm_collection_result(
    result: CollectionResult,
    fields: dict[str, Any],
    *,
    user_id: int | None,
    submit_review: bool,
) -> Product:
    if result.confirmed_product_id:
        raise ValueError("采集结果已生成商品")
    task = db.session.get(CollectionTask, result.task_id)
    product = create_product_from_fields(
        fields,
        user_id=user_id,
        submit_review=submit_review,
        source_type="collection",
        extra_attributes={
            "collection_result_id": result.id,
            "collection_task_id": result.task_id,
            "source_url": task.url if task else fields.get("source_url"),
        },
    )
    result.confirmed_product_id = product.id
    if task and task.status == "needs_review":
        task.status = "succeeded"
        if task.job_id:
            refresh_collection_job(task.job_id)
    return product