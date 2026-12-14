"""eBay Taxonomy 类目体系：类目树同步、建议搜索、属性缓存与本地类目映射。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select

from app.adapters.ebay import EbayOpenClient, EbayOpenError, _marketplace_id
from app.common.credentials import decrypt_credentials
from app.extensions import db
from app.models.entities import (
    EbayCategory,
    EbayCategoryAspect,
    EbayCategoryMapping,
    PlatformAccount,
    ProductCategory,
)
from app.services.recognition import _post_chat, load_model_settings

ASPECT_CACHE_DAYS = 30
# eBay 挂售只允许选箱包业务类目：按类目路径前缀白名单限定
EBAY_BAG_SCOPE_PATH_PREFIXES: tuple[str, ...] = (
    "Clothing, Shoes & Accessories > Women > Women's Bags & Handbags",
    "Clothing, Shoes & Accessories > Women > Women's Accessories > Wallets",
    "Clothing, Shoes & Accessories > Women > Women's Accessories > Handbag Accessories",
    "Clothing, Shoes & Accessories > Men > Men's Accessories > Bags",
    "Travel > Luggage",
)
_TREE_INSERT_CHUNK = 500
_TRANSLATE_RETRY_SECONDS = 120
# 单次翻译的属性值数量：模型服务串行处理，值越多越容易触到 90 秒接口超时
_ASPECT_VALUE_CHUNK = 30
_translate_failed_at: datetime | None = None


class EbayCategoryError(Exception):
    pass


def _account_context(account: PlatformAccount | None) -> tuple[EbayOpenClient, str, str]:
    """返回 (client, access_token, marketplace_id)。

    Taxonomy 类目/属性属于公开数据接口，应用级 token（client_credentials）即可访问，
    无需卖家 OAuth；仅在应用 token 获取失败时回退到用户 token。
    """
    if account is None:
        raise EbayCategoryError("缺少 eBay 店铺账号")
    config = account.config if isinstance(account.config, dict) else {}
    marketplace_id = _marketplace_id(account, config.get("marketplace_id"))
    client = EbayOpenClient.from_account(account)
    try:
        payload = client.application_access_token()
    except EbayOpenError as exc:
        application_error: Exception = exc
    else:
        access_token = str(payload.get("access_token") or "").strip()
        if access_token:
            return client, access_token, marketplace_id
        application_error = EbayCategoryError("eBay 应用级 access_token 为空")
    refresh = ""
    if account.credentials_ciphertext:
        creds = decrypt_credentials(account.credentials_ciphertext) or {}
        refresh = str(creds.get("user_refresh_token") or "").strip()
    if not refresh:
        detail = str(application_error) if isinstance(application_error, EbayOpenError) else ""
        suffix = f"（{detail[:200]}）" if detail else ""
        raise EbayCategoryError(f"eBay 应用级 token 获取失败且未完成卖家 OAuth 授权{suffix}")
    access_token = client.user_access_token(refresh)
    return client, access_token, marketplace_id


def _flatten_tree(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """把 get_category_tree 的 rootCategoryNode 展开成扁平行（含 path/level/is_leaf）。"""
    root = payload.get("rootCategoryNode")
    if not isinstance(root, dict):
        root = payload.get("categoryTree") if isinstance(payload.get("categoryTree"), dict) else {}
    rows: list[dict[str, Any]] = []

    def children_of(node: dict[str, Any]) -> list[dict[str, Any]]:
        for key in ("childCategoryTreeNodes", "childCategoryNodes"):
            value = node.get(key)
            if isinstance(value, list):
                return [child for child in value if isinstance(child, dict)]
        return []

    def walk(
        node: dict[str, Any],
        parent_id: str | None,
        ancestors: list[str],
        level: int,
        *,
        is_root: bool = False,
    ) -> None:
        category = node.get("category") if isinstance(node.get("category"), dict) else {}
        category_id = str(category.get("categoryId") or "").strip()
        name = str(category.get("categoryName") or "").strip()
        children = children_of(node)
        if is_root or not category_id or not name:
            # 虚拟根节点（categoryId=0）不落库，仅展开子节点
            for child in children:
                walk(child, parent_id, ancestors, level)
            return
        path_parts = ancestors + [name]
        rows.append(
            {
                "category_id": category_id,
                "parent_category_id": parent_id,
                "name": name[:255],
                "path": " > ".join(path_parts)[:768],
                "level": level,
                "is_leaf": not children,
            }
        )
        for child in children:
            walk(child, category_id, path_parts, level + 1)

    walk(root, None, [], 0, is_root=True)
    return rows


def sync_category_tree(account: PlatformAccount) -> dict[str, Any]:
    """拉取默认类目树并整体替换本地缓存（按 marketplace）。"""
    client, access_token, marketplace_id = _account_context(account)
    meta = client.get_default_category_tree(access_token, marketplace_id)
    tree_id = meta["category_tree_id"]
    tree_version = meta["category_tree_version"]
    payload = client.get_category_tree(access_token, tree_id)
    rows = _flatten_tree(payload)
    if not rows:
        raise EbayCategoryError("eBay 类目树为空，未写入缓存")
    remote_version = str(payload.get("categoryTreeVersion") or tree_version or "")

    EbayCategory.query.filter_by(marketplace_id=marketplace_id).delete(synchronize_session=False)
    for start in range(0, len(rows), _TREE_INSERT_CHUNK):
        chunk = rows[start : start + _TREE_INSERT_CHUNK]
        db.session.bulk_insert_mappings(
            EbayCategory,
            [
                {
                    **row,
                    "marketplace_id": marketplace_id,
                    "category_tree_id": tree_id,
                    "tree_version": remote_version,
                }
                for row in chunk
            ],
        )
    db.session.commit()
    leaves = sum(1 for row in rows if row["is_leaf"])
    return {
        "marketplace_id": marketplace_id,
        "category_tree_id": tree_id,
        "tree_version": remote_version,
        "categories": len(rows),
        "leaves": leaves,
    }


def tree_status(marketplace_id: str) -> dict[str, Any]:
    total = EbayCategory.query.filter_by(marketplace_id=marketplace_id).count()
    latest = (
        EbayCategory.query.filter_by(marketplace_id=marketplace_id)
        .order_by(EbayCategory.updated_at.desc())
        .first()
    )
    return {
        "marketplace_id": marketplace_id,
        "synced": total > 0,
        "categories": total,
        "category_tree_id": latest.category_tree_id if latest else "",
        "tree_version": latest.tree_version if latest else "",
        "synced_at": latest.updated_at.isoformat() if latest and latest.updated_at else None,
    }


def check_tree_version(account: PlatformAccount) -> dict[str, Any]:
    """对比远端默认树版本与本地缓存版本（不写库）。"""
    client, access_token, marketplace_id = _account_context(account)
    meta = client.get_default_category_tree(access_token, marketplace_id)
    local = tree_status(marketplace_id)
    return {
        "marketplace_id": marketplace_id,
        "remote_tree_id": meta["category_tree_id"],
        "remote_version": meta["category_tree_version"],
        "local_tree_id": local["category_tree_id"],
        "local_version": local["tree_version"],
        "stale": (not local["synced"]) or (local["tree_version"] != meta["category_tree_version"]),
    }


def search_categories(
    marketplace_id: str,
    query: str,
    limit: int = 30,
    *,
    with_translation: bool = False,
    scope: str | None = None,
) -> list[dict[str, Any]]:
    """本地类目缓存模糊搜索（name / path / name_zh / path_zh / category_id）。

    with_translation=True 时对命中但缺少中文名的类目调用 AI 翻译并落库缓存。
    scope="bags" 时只返回箱包业务分支（女包/钱包/包配饰/男包/行李箱）的类目。
    """
    text = str(query or "").strip()
    stmt = select(EbayCategory).filter_by(marketplace_id=marketplace_id)
    if str(scope or "").lower() == "bags":
        stmt = stmt.filter(
            or_(*(EbayCategory.path.like(f"{prefix}%") for prefix in EBAY_BAG_SCOPE_PATH_PREFIXES))
        )
    if text:
        pattern = f"%{text}%"
        stmt = stmt.filter(
            (EbayCategory.name.like(pattern))
            | (EbayCategory.path.like(pattern))
            | (EbayCategory.name_zh.like(pattern))
            | (EbayCategory.path_zh.like(pattern))
            | (EbayCategory.category_id.like(pattern))
        )
    stmt = stmt.order_by(EbayCategory.is_leaf.desc(), EbayCategory.path.asc()).limit(max(1, min(int(limit), 200)))
    rows = list(db.session.execute(stmt).scalars())
    if with_translation and rows:
        try:
            translate_categories(marketplace_id, [row.category_id for row in rows])
        except Exception:  # noqa: BLE001 - 翻译失败不影响搜索结果
            pass
    return [_category_row_payload(row) for row in rows]


def _category_row_payload(row: EbayCategory) -> dict[str, Any]:
    return {
        "category_id": row.category_id,
        "name": row.name,
        "name_zh": row.name_zh or "",
        "path": row.path,
        "path_zh": row.path_zh or "",
        "level": row.level,
        "is_leaf": bool(row.is_leaf),
        "parent_category_id": row.parent_category_id,
    }


def _last_path_segment(path: str) -> str:
    parts = [part.strip() for part in str(path or "").split(">") if part.strip()]
    return parts[-1] if parts else ""


_TRANSLATION_SYSTEM_PROMPT = (
    "你是 eBay 类目本地化翻译专家，把 eBay 英文类目路径翻译成简体中文，"
    "保留 ' > ' 分隔符且层级数量与输入一致。类目术语使用中国电商与收藏品行业惯用译名"
    "（如 Handbags→手提包，Sneakers→运动鞋，Watches→手表，Antiques→古董）；"
    '只输出 JSON：{"translations": ["...", ...]}，数组长度与输入 paths 一致且顺序一一对应；'
    "不添加解释，不保留英文。"
)


def _extract_translations(payload: dict[str, Any], expected: int) -> list[str]:
    try:
        message = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("模型没有返回翻译内容") from exc
    if isinstance(message, list):
        message = "".join(str(part.get("text") or "") for part in message if isinstance(part, dict))
    try:
        parsed = json.loads(str(message))
    except json.JSONDecodeError as exc:
        raise ValueError("模型翻译结果无法解析") from exc
    rows = parsed.get("translations") if isinstance(parsed, dict) else parsed
    if not isinstance(rows, list) or len(rows) != expected:
        raise ValueError("模型翻译结果数量与输入不一致")
    return [str(row or "").strip() for row in rows]


def _translate_paths_to_zh(paths: list[str]) -> dict[str, str]:
    """批量把英文类目路径翻译为中文，返回 {英文路径: 中文路径}；AI 未启用或失败时抛 ValueError。"""
    unique = list(dict.fromkeys(str(path or "").strip() for path in paths if str(path or "").strip()))
    if not unique:
        return {}
    settings = load_model_settings()
    if not settings["enabled"] or not settings["base_url"] or not settings["api_key"]:
        raise ValueError("AI 模型未启用或未配置")
    body = {
        "model": settings["name"],
        "temperature": 0.1,
        "max_tokens": settings["max_tokens"],
        # 推理型模型（如 qwen3.x）默认输出思考过程，翻译场景关闭以控制耗时
        "enable_thinking": False,
        "messages": [
            {"role": "system", "content": _TRANSLATION_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"paths": unique}, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
    }
    # 类目路径翻译是增强步骤：限定 45s 内完成或失败（调用方降级），避免拖死 gunicorn worker
    try:
        response = _post_chat(settings, body, timeout=45, max_attempts=1)
    except ValueError as exc:
        if "400" not in str(exc):
            raise
        body.pop("response_format", None)
        try:
            response = _post_chat(settings, body, timeout=45, max_attempts=1)
        except ValueError as retry_exc:
            if "400" not in str(retry_exc) or "enable_thinking" not in body:
                raise
            body.pop("enable_thinking", None)
            response = _post_chat(settings, body, timeout=45, max_attempts=1)
    translations = _extract_translations(response, len(unique))
    return {source: target for source, target in zip(unique, translations) if target}


def translate_categories(marketplace_id: str, category_ids: list[str], *, limit: int = 60) -> list[dict[str, Any]]:
    """翻译指定类目的中文名/路径并落库；已有缓存时直接返回，不重复调用 AI。"""
    global _translate_failed_at
    ids = list(dict.fromkeys(str(cid).strip() for cid in category_ids if str(cid).strip()))
    if not ids:
        return []
    ids = ids[: max(1, min(int(limit), 200))]
    rows = list(
        db.session.scalars(
            select(EbayCategory).filter(
                EbayCategory.marketplace_id == marketplace_id, EbayCategory.category_id.in_(ids)
            )
        )
    )
    pending = [row for row in rows if not row.name_zh]
    if not pending:
        return [_category_zh_payload(row) for row in rows]
    if _translate_failed_at is not None and datetime.now() - _translate_failed_at < timedelta(
        seconds=_TRANSLATE_RETRY_SECONDS
    ):
        return [_category_zh_payload(row) for row in rows]
    try:
        translations = _translate_paths_to_zh([row.path or row.name for row in pending])
    except Exception:  # noqa: BLE001 - AI 未启用/失败时降级为仅英文
        _translate_failed_at = datetime.now()
        return [_category_zh_payload(row) for row in rows]
    _translate_failed_at = None
    for row in pending:
        text = translations.get(row.path or row.name, "").strip()
        if not text:
            continue
        if row.path:
            row.path_zh = text[:768]
            row.name_zh = (_last_path_segment(text) or text)[:255]
        else:
            row.name_zh = text[:255]
            row.path_zh = text[:768]
    db.session.commit()
    return [_category_zh_payload(row) for row in rows]


def _category_zh_payload(row: EbayCategory) -> dict[str, Any]:
    return {"category_id": row.category_id, "name_zh": row.name_zh or "", "path_zh": row.path_zh or ""}


def child_categories(marketplace_id: str, parent_category_id: str | None) -> list[dict[str, Any]]:
    stmt = select(EbayCategory).filter_by(marketplace_id=marketplace_id)
    if parent_category_id:
        stmt = stmt.filter_by(parent_category_id=str(parent_category_id))
    else:
        stmt = stmt.filter(EbayCategory.parent_category_id.is_(None))
    stmt = stmt.order_by(EbayCategory.name.asc())
    return [_category_row_payload(row) for row in db.session.execute(stmt).scalars()]


def category_detail(marketplace_id: str, category_id: str) -> dict[str, Any] | None:
    row = EbayCategory.query.filter_by(marketplace_id=marketplace_id, category_id=str(category_id)).first()
    if row is None:
        return None
    return {
        **_category_row_payload(row),
        "tree_version": row.tree_version,
    }


def validate_leaf_category(marketplace_id: str, category_id: str) -> dict[str, Any] | None:
    """校验类目是否存在于本地缓存且为叶子；本地未缓存时返回 None（跳过校验）。"""
    if not str(category_id or "").strip():
        raise EbayCategoryError("eBay category_id 不能为空")
    if EbayCategory.query.filter_by(marketplace_id=marketplace_id).count() == 0:
        return None
    row = EbayCategory.query.filter_by(marketplace_id=marketplace_id, category_id=str(category_id)).first()
    if row is None:
        raise EbayCategoryError(f"eBay 类目 {category_id} 不在本地类目树缓存中，请先同步类目树")
    if not row.is_leaf:
        raise EbayCategoryError(f"eBay 类目 {category_id}（{row.name}）不是叶子类目，不能直接用于刊登")
    return {"category_id": row.category_id, "name": row.name, "path": row.path}


def _normalize_suggestion(row: dict[str, Any]) -> dict[str, Any] | None:
    category = row.get("category") if isinstance(row.get("category"), dict) else {}
    category_id = str(category.get("categoryId") or "").strip()
    if not category_id:
        return None
    name = str(category.get("categoryName") or "").strip()
    ancestors = row.get("categoryTreeNodeAncestors")
    ancestor_pairs: list[tuple[int, str]] = []
    if isinstance(ancestors, list):
        for index, ancestor in enumerate(ancestors):
            if not isinstance(ancestor, dict):
                continue
            parent = ancestor.get("category") if isinstance(ancestor.get("category"), dict) else ancestor
            ancestor_name = str(parent.get("categoryName") or "").strip()
            if ancestor_name:
                try:
                    level = int(parent.get("categoryTreeNodeLevel"))
                except (TypeError, ValueError):
                    level = index
                ancestor_pairs.append((level, ancestor_name))
    # eBay 返回的祖级链顺序不稳定（实测叶→根），按层级升序拼回根→叶
    ancestor_names = [item_name for _, item_name in sorted(ancestor_pairs, key=lambda pair: pair[0])]
    path = " > ".join(ancestor_names + [name]) if name else ""
    return {
        "category_id": category_id,
        "name": name,
        "path": path,
        "relevancy": str(row.get("relevancy") or ""),
    }


def _attach_cached_zh(marketplace_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """为远端建议结果附加本地缓存中的中文名（不触发 AI 翻译）。"""
    ids = [str(row.get("category_id") or "").strip() for row in rows]
    ids = [cid for cid in ids if cid]
    cache: dict[str, EbayCategory] = {}
    if ids:
        cache = {
            row.category_id: row
            for row in db.session.scalars(
                select(EbayCategory).filter(
                    EbayCategory.marketplace_id == marketplace_id, EbayCategory.category_id.in_(ids)
                )
            )
        }
    result: list[dict[str, Any]] = []
    for row in rows:
        cached = cache.get(str(row.get("category_id") or "").strip())
        result.append(
            {
                **row,
                "name_zh": (cached.name_zh if cached else "") or "",
                "path_zh": (cached.path_zh if cached else "") or "",
            }
        )
    return result


def suggest_categories(
    account: PlatformAccount,
    query: str,
    *,
    marketplace_id: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """调用 eBay get_category_suggestions；失败时回退本地缓存搜索。"""
    text = str(query or "").strip()
    if not text:
        raise EbayCategoryError("搜索关键词不能为空")
    try:
        client, access_token, resolved_market = _account_context(account)
        if marketplace_id:
            resolved_market = _marketplace_id(account, marketplace_id)
        tree_id = client.get_default_category_tree_id(access_token, resolved_market)
        raw = client.get_category_suggestions(access_token, tree_id, text)
        rows = [row for item in raw if isinstance(item, dict) and (row := _normalize_suggestion(item))]
        if rows:
            return _attach_cached_zh(resolved_market, rows[: max(1, min(int(limit), 50))])
    except (EbayCategoryError, EbayOpenError):
        pass
    market = marketplace_id or _marketplace_id(account, None)
    return search_categories(market, text, limit=limit)


def _aspect_rows(marketplace_id: str, category_id: str) -> list[EbayCategoryAspect]:
    return list(
        EbayCategoryAspect.query.filter_by(
            marketplace_id=marketplace_id, category_id=str(category_id)
        ).order_by(EbayCategoryAspect.aspect_name.asc())
    )


def _normalize_remote_aspect(aspect: dict[str, Any]) -> dict[str, Any] | None:
    name = str(aspect.get("localizedAspectName") or "").strip()
    if not name:
        return None
    constraint = aspect.get("aspectConstraint") if isinstance(aspect.get("aspectConstraint"), dict) else {}
    values: list[str] = []
    raw_values = aspect.get("aspectValues")
    if isinstance(raw_values, list):
        for item in raw_values:
            if isinstance(item, dict):
                value = str(item.get("localizedValue") or "").strip()
            else:
                value = str(item or "").strip()
            if value:
                values.append(value)
    return {
        "aspect_name": name[:128],
        "aspect_required": bool(constraint.get("aspectRequired")),
        "aspect_usage": str(constraint.get("aspectUsage") or "")[:32],
        "aspect_data_type": str(constraint.get("aspectDataType") or "")[:32],
        "aspect_mode": str(constraint.get("aspectMode") or "")[:32],
        "aspect_values": values or None,
    }


def _serialize_aspect(row: EbayCategoryAspect) -> dict[str, Any]:
    return {
        "name": row.aspect_name,
        "name_zh": row.aspect_name_zh or "",
        "required": bool(row.aspect_required),
        "usage": row.aspect_usage,
        "data_type": row.aspect_data_type,
        "mode": row.aspect_mode,
        "values": row.aspect_values if isinstance(row.aspect_values, list) else [],
        "values_zh": row.aspect_values_zh if isinstance(row.aspect_values_zh, dict) else {},
        "synced_at": row.synced_at.isoformat() if row.synced_at else None,
    }


_ASPECT_TRANSLATION_PROMPT = (
    "你是 eBay item specifics 本地化专家，把英文属性名与属性值翻译成简体中文。"
    "品牌名、型号（如 MPN、SKU）与专有名词保留原文；颜色、材质等使用 eBay 常用中文措辞（如 Black→黑色）；"
    "商品无关的提示句保持原意。只输出 JSON：{\"aspect_names\": [\"...\", ...], \"aspect_values\": [\"...\", ...]}，"
    "两个数组长度分别与输入 aspect_names / aspect_values 一致且顺序一一对应；不添加解释，不保留英文。"
)


def _extract_aspect_translations(
    payload: dict[str, Any], name_count: int, value_count: int
) -> tuple[list[str], list[str]]:
    try:
        message = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("模型没有返回翻译内容") from exc
    if isinstance(message, list):
        message = "".join(str(part.get("text") or "") for part in message if isinstance(part, dict))
    try:
        parsed = json.loads(str(message))
    except json.JSONDecodeError as exc:
        raise ValueError("模型翻译结果无法解析") from exc
    if not isinstance(parsed, dict):
        raise ValueError("模型翻译结果无法解析")
    names = parsed.get("aspect_names") if isinstance(parsed.get("aspect_names"), list) else []
    values = parsed.get("aspect_values") if isinstance(parsed.get("aspect_values"), list) else []
    if len(names) != name_count or len(values) != value_count:
        raise ValueError("模型翻译结果数量与输入不一致")
    return [str(item or "").strip() for item in names], [str(item or "").strip() for item in values]


def _translate_aspects_to_zh(names: list[str], values: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """批量翻译属性名与选项值，返回 ({英文名: 中文名}, {英文值: 中文值})；AI 未启用或失败时抛 ValueError。"""
    unique_names = list(dict.fromkeys(str(name or "").strip() for name in names if str(name or "").strip()))
    # 单次最多翻译 40 个值：模型服务串行处理，长输出会触到 90 秒接口超时，剩余值下次续译
    unique_values = list(
        dict.fromkeys(str(value or "").strip() for value in values if str(value or "").strip())
    )[: _ASPECT_VALUE_CHUNK]
    if not unique_names and not unique_values:
        return {}, {}
    settings = load_model_settings()
    if not settings["enabled"] or not settings["base_url"] or not settings["api_key"]:
        raise ValueError("AI 模型未启用或未配置")
    body = {
        "model": settings["name"],
        "temperature": 0.1,
        "max_tokens": settings["max_tokens"],
        # 推理型模型（如 qwen3.x）默认输出思考过程，翻译场景关闭以控制耗时
        "enable_thinking": False,
        "messages": [
            {"role": "system", "content": _ASPECT_TRANSLATION_PROMPT},
            {
                "role": "user",
                "content": json.dumps({"aspect_names": unique_names, "aspect_values": unique_values}, ensure_ascii=False),
            },
        ],
        "response_format": {"type": "json_object"},
    }
    # 补译是类目表单的增强步骤：限定 45s 内完成或失败（调用方降级为仅英文），
    # 避免拖死 gunicorn worker（默认 30s）导致整个接口 500
    try:
        response = _post_chat(settings, body, timeout=45, max_attempts=1)
    except ValueError as exc:
        if "400" not in str(exc):
            raise
        body.pop("response_format", None)
        try:
            response = _post_chat(settings, body, timeout=45, max_attempts=1)
        except ValueError as retry_exc:
            if "400" not in str(retry_exc) or "enable_thinking" not in body:
                raise
            body.pop("enable_thinking", None)
            response = _post_chat(settings, body, timeout=45, max_attempts=1)
    name_rows, value_rows = _extract_aspect_translations(response, len(unique_names), len(unique_values))
    return (
        {source: target for source, target in zip(unique_names, name_rows) if target},
        {source: target for source, target in zip(unique_values, value_rows) if target},
    )


# 单个属性最多翻译前 600 个选项值：覆盖颜色等长列表（如 Exterior Color 约 520 个值），
# 同时避免更大的巨型列表耗尽补译轮次
_ASPECT_VALUE_TRANSLATION_LIMIT = 600
# 补译顺序：必填属性优先，其次建议，其余最后
_ASPECT_USAGE_PRIORITY = {"REQUIRED": 0, "RECOMMENDED": 1}


def translate_category_aspects(
    marketplace_id: str, category_id: str, *, aspect_name: str | None = None
) -> list[dict[str, Any]]:
    """为类目属性补充中文名与中文值选项（AI 翻译并落库缓存，失败时降级为仅英文）。

    aspect_name 非空时只补译该属性的缺失项（用户展开某个下拉时按需触发）；
    否则按「必填 > 建议 > 其他，值数量少的优先」顺序补译。
    """
    global _translate_failed_at
    rows = _aspect_rows(marketplace_id, str(category_id))
    if not rows:
        return []
    if aspect_name:
        targets = [row for row in rows if row.aspect_name == aspect_name]
    else:
        targets = sorted(
            rows,
            key=lambda row: (
                _ASPECT_USAGE_PRIORITY.get((row.aspect_usage or "").strip(), 2),
                len(row.aspect_values) if isinstance(row.aspect_values, list) else 0,
                row.aspect_name,
            ),
        )
    missing_names: list[str] = []
    missing_values: list[str] = []
    for row in targets:
        if not row.aspect_name_zh and row.aspect_name not in missing_names:
            missing_names.append(row.aspect_name)
        values = row.aspect_values if isinstance(row.aspect_values, list) else []
        zh_map = row.aspect_values_zh if isinstance(row.aspect_values_zh, dict) else {}
        considered = 0
        for value in values:
            if considered >= _ASPECT_VALUE_TRANSLATION_LIMIT:
                break
            text = str(value)
            if not text:
                continue
            considered += 1
            if text not in zh_map and text not in missing_values:
                missing_values.append(text)
    if not missing_names and not missing_values:
        return [_serialize_aspect(row) for row in rows]
    if _translate_failed_at is not None and datetime.now() - _translate_failed_at < timedelta(
        seconds=_TRANSLATE_RETRY_SECONDS
    ):
        return [_serialize_aspect(row) for row in rows]
    try:
        name_zh, value_zh = _translate_aspects_to_zh(missing_names, missing_values)
    except Exception:  # noqa: BLE001 - AI 未启用/失败时降级为仅英文
        _translate_failed_at = datetime.now()
        return [_serialize_aspect(row) for row in rows]
    _translate_failed_at = None
    for row in rows:
        updated = False
        if not row.aspect_name_zh and name_zh.get(row.aspect_name):
            row.aspect_name_zh = name_zh[row.aspect_name][:128]
            updated = True
        values = row.aspect_values if isinstance(row.aspect_values, list) else []
        zh_map = dict(row.aspect_values_zh) if isinstance(row.aspect_values_zh, dict) else {}
        for value in values:
            text = value_zh.get(str(value))
            if text and str(value) not in zh_map:
                zh_map[str(value)] = text
                updated = True
        if updated and zh_map:
            row.aspect_values_zh = zh_map
    db.session.commit()
    return [_serialize_aspect(row) for row in rows]


def cached_category_aspects(
    marketplace_id: str,
    category_id: str,
    *,
    with_translation: bool = False,
    aspect_name: str | None = None,
) -> list[dict[str, Any]]:
    if with_translation:
        return translate_category_aspects(marketplace_id, str(category_id), aspect_name=aspect_name)
    return [_serialize_aspect(row) for row in _aspect_rows(marketplace_id, category_id)]


def save_remote_aspects(
    marketplace_id: str, category_id: str, raw: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """将 get_item_aspects_for_category 原响应规范化后写入缓存（整体替换，保留旧中文翻译）。"""
    cid = str(category_id)
    previous = {row.aspect_name: row for row in _aspect_rows(marketplace_id, cid)}
    normalized = [row for item in raw if isinstance(item, dict) and (row := _normalize_remote_aspect(item))]
    EbayCategoryAspect.query.filter_by(marketplace_id=marketplace_id, category_id=cid).delete(
        synchronize_session=False
    )
    now = datetime.now()
    for row in normalized:
        prior = previous.get(row["aspect_name"])
        if prior is not None:
            row["aspect_name_zh"] = prior.aspect_name_zh or ""
            if isinstance(prior.aspect_values_zh, dict):
                row["aspect_values_zh"] = prior.aspect_values_zh
        db.session.add(EbayCategoryAspect(marketplace_id=marketplace_id, category_id=cid, synced_at=now, **row))
    db.session.commit()
    return cached_category_aspects(marketplace_id, cid)


def get_category_aspects(
    account: PlatformAccount,
    category_id: str,
    *,
    marketplace_id: str | None = None,
    refresh: bool = False,
    with_translation: bool = False,
    aspect_name: str | None = None,
) -> list[dict[str, Any]]:
    """读取类目属性：优先本地缓存（30 天内），过期或强制刷新时回源并写缓存。

    with_translation=True 时为属性名/选项值补充中文（AI 翻译并缓存）；
    aspect_name 非空时只按需补译该属性。
    """
    cid = str(category_id or "").strip()
    if not cid:
        raise EbayCategoryError("eBay category_id 不能为空")
    market = marketplace_id or _marketplace_id(account, None)
    existing = _aspect_rows(market, cid)
    freshest = max((row.synced_at for row in existing if row.synced_at), default=None)
    fresh = freshest is not None and freshest >= datetime.now() - timedelta(days=ASPECT_CACHE_DAYS)
    if existing and fresh and not refresh:
        if with_translation:
            return translate_category_aspects(market, cid, aspect_name=aspect_name)
        return [_serialize_aspect(row) for row in existing]

    try:
        client, access_token, market = _account_context(account)
        if marketplace_id:
            market = _marketplace_id(account, marketplace_id)
        tree_id = client.get_default_category_tree_id(access_token, market)
        raw = client.get_item_aspects_for_category(access_token, tree_id, cid)
    except (EbayCategoryError, EbayOpenError):
        if existing:
            if with_translation:
                return translate_category_aspects(market, cid, aspect_name=aspect_name)
            return [_serialize_aspect(row) for row in existing]
        raise

    result = save_remote_aspects(market, cid, raw)
    if with_translation:
        return translate_category_aspects(market, cid, aspect_name=aspect_name)
    return result


def _mapping_payload(
    row: EbayCategoryMapping,
    local: ProductCategory | None = None,
    *,
    name_zh: str = "",
    path_zh: str = "",
) -> dict[str, Any]:
    return {
        "id": row.id,
        "local_category_id": row.local_category_id,
        "local_category_name": local.name if local else None,
        "local_category_code": local.code if local else None,
        "marketplace_id": row.marketplace_id,
        "ebay_category_id": row.ebay_category_id,
        "ebay_category_name": row.ebay_category_name,
        "ebay_category_name_zh": name_zh or "",
        "ebay_category_path": row.ebay_category_path,
        "ebay_category_path_zh": path_zh or "",
        "is_default": bool(row.is_default),
    }


def list_category_mappings(marketplace_id: str | None = None) -> list[dict[str, Any]]:
    stmt = select(EbayCategoryMapping, ProductCategory).join(
        ProductCategory, ProductCategory.id == EbayCategoryMapping.local_category_id
    )
    if marketplace_id:
        stmt = stmt.filter(EbayCategoryMapping.marketplace_id == str(marketplace_id))
    stmt = stmt.order_by(EbayCategoryMapping.local_category_id.asc())
    mappings = db.session.execute(stmt).all()
    category_ids = {mapping.ebay_category_id for mapping, _ in mappings}
    zh_map: dict[tuple[str, str], EbayCategory] = {}
    if category_ids:
        for cached in db.session.scalars(
            select(EbayCategory).filter(EbayCategory.category_id.in_(category_ids))
        ):
            zh_map[(cached.marketplace_id, cached.category_id)] = cached
    result: list[dict[str, Any]] = []
    for mapping, local in mappings:
        zh = zh_map.get((mapping.marketplace_id, mapping.ebay_category_id))
        result.append(
            _mapping_payload(
                mapping,
                local,
                name_zh=(zh.name_zh or "") if zh else "",
                path_zh=(zh.path_zh or "") if zh else "",
            )
        )
    return result


def resolve_category_mapping(local_category_id: int | None, marketplace_id: str) -> dict[str, Any] | None:
    if not local_category_id:
        return None
    row = EbayCategoryMapping.query.filter_by(
        local_category_id=int(local_category_id), marketplace_id=str(marketplace_id)
    ).first()
    if row is None:
        return None
    return _mapping_payload(row)


def upsert_category_mapping(
    local_category_id: int,
    marketplace_id: str,
    ebay_category_id: str,
    *,
    is_default: bool | None = None,
    ebay_category_name: str | None = None,
    ebay_category_path: str | None = None,
) -> dict[str, Any]:
    local = db.session.get(ProductCategory, int(local_category_id))
    if local is None:
        raise EbayCategoryError(f"本地类目 {local_category_id} 不存在")
    cid = str(ebay_category_id or "").strip()
    if not cid:
        raise EbayCategoryError("eBay 类目 ID 不能为空")
    detail = category_detail(marketplace_id, cid)
    if detail is None and EbayCategory.query.filter_by(marketplace_id=marketplace_id).count() > 0:
        raise EbayCategoryError(f"eBay 类目 {cid} 不在本地类目树缓存中，请先同步类目树")
    if detail is not None and not detail["is_leaf"]:
        raise EbayCategoryError(f"eBay 类目 {cid}（{detail['name']}）不是叶子类目，不能映射")
    row = EbayCategoryMapping.query.filter_by(
        local_category_id=int(local_category_id), marketplace_id=marketplace_id
    ).first()
    if row is None:
        row = EbayCategoryMapping(local_category_id=int(local_category_id), marketplace_id=marketplace_id)
        db.session.add(row)
    row.ebay_category_id = cid
    row.ebay_category_name = ((detail["name"] if detail else (ebay_category_name or "")) or "")[:255]
    row.ebay_category_path = ((detail["path"] if detail else (ebay_category_path or "")) or "")[:768]
    if is_default is not None:
        row.is_default = bool(is_default)
    elif row.is_default is None:
        row.is_default = False
    db.session.commit()
    return _mapping_payload(
        row,
        local,
        name_zh=(detail.get("name_zh") or "") if detail else "",
        path_zh=(detail.get("path_zh") or "") if detail else "",
    )


def delete_category_mapping(mapping_id: int) -> None:
    row = db.session.get(EbayCategoryMapping, int(mapping_id))
    if row is None:
        raise EbayCategoryError(f"映射 {mapping_id} 不存在")
    db.session.delete(row)
    db.session.commit()


def mapped_ebay_category(local_category_id: int | None, marketplace_id: str) -> dict[str, Any] | None:
    """挂售构建器用：返回 {category_id, name, path} 或 None。"""
    mapping = resolve_category_mapping(local_category_id, marketplace_id)
    if mapping is None:
        return None
    return {
        "category_id": mapping["ebay_category_id"],
        "name": mapping["ebay_category_name"],
        "path": mapping["ebay_category_path"],
    }
