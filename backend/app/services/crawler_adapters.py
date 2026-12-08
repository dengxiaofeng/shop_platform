from __future__ import annotations

from typing import Any

from app.models.entities import CollectionSource

# 前端只选来源；抓取范围与入口由适配器在 Worker 内决定。
_ADAPTER_META: dict[str, dict[str, Any]] = {
    "url": {
        "description": "按 collection_sources 授权域名同步在售商品（列表分页 + 详情）。",
        "default_batch": 3,
    },
    "official_api": {
        "description": "调用合作方开放 API 增量拉取 SKU 快照。",
        "default_batch": 5,
    },
    "excel": {
        "description": "读取已上传的链接清单文件（需先配置文件任务）。",
        "default_batch": 0,
    },
}


def adapter_meta(source: CollectionSource) -> dict[str, Any]:
    meta = _ADAPTER_META.get(source.code, {})
    return {
        "description": meta.get("description") or f"爬虫适配器 {source.code}",
    }


def discover_crawler_targets(source: CollectionSource, *, job_id: int) -> list[str]:
    """Worker 侧解析抓取计划，返回内部目标列表（非运营手工录入）。"""
    domains = source.allowed_domains if isinstance(source.allowed_domains, list) else []
    if not domains:
        raise ValueError(f"爬虫「{source.name}」尚未配置授权站点")

    meta = _ADAPTER_META.get(source.code)
    if meta is not None and meta.get("default_batch", 3) == 0:
        raise ValueError(f"爬虫「{source.name}」需先完成文件或 API 配置")

    host = domains[0].strip().lower()
    batch = int((meta or {}).get("default_batch") or 3)
    if source.code == "url" and job_id:
        # 演示 Job 固定跑 3 条，便于核对 jobs.progress
        batch = 3
    batch = max(1, min(batch, 20))

    # 演示：每个 Job 独立队列（含 job_id），可重复跑验证进度。
    return [
        f"https://{host}/.internal/spider/{source.code}/job/{job_id}/item/{index}"
        for index in range(1, batch + 1)
    ]


def demo_source_code() -> str:
    return "url"