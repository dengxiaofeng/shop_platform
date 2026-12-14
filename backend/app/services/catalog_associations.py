"""商品类目/品牌的跨平台自动关联：本地类目 → eBay 类目映射与 95分 类目，品牌 → eBay 品牌名与 95分 品牌。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.entities import EbayCategory, Fen95BaseData, ProductBrand, ProductCategory
from app.services.ebay_categories import (
    _last_path_segment,
    cached_category_aspects,
    get_category_aspects,
    resolve_category_mapping,
    suggest_categories,
    upsert_category_mapping,
)
from app.services.fen95_base_data import fen95_category_biz_line, guess_fen95_brand_ids
from app.services.order_sync import get_ebay_account, get_fen95_account
from app.services.recognition import _post_chat, load_model_settings

DEFAULT_MARKETPLACE = "EBAY_US"
_SUGGEST_RETRY_SECONDS = 120
_suggest_failed_at: dict[tuple[int, str], datetime] = {}

_CJK_PATTERN = re.compile(r"[\u3400-\u9fff]")

# 本地商品字段 → 属性名语义关键词（按优先级；eBay 属性随类目动态变化，按当前类目实际属性动态匹配）
_FIELD_ASPECT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "series": ("product line", "series", "style", "collection"),
    "articleNo": ("mpn", "manufacturer part number", "part number", "article number", "sku"),
    "modelName": ("model", "mpn"),
    "color": ("color", "colour"),
    "material": ("material",),
    "specification": ("size", "dimensions", "capacity", "volume", "length"),
    "conditionGrade": ("condition",),
}

# 属性分配顺序：先分特异性高的字段（避免 model 关键词抢走 MPN/Model）
_FIELD_ASPECT_ORDER: tuple[str, ...] = (
    "articleNo",
    "modelName",
    "series",
    "color",
    "material",
    "specification",
    "conditionGrade",
)

# 本地商品字段 → 中文名（动态属性区展示用）
_LOCAL_FIELD_LABELS: dict[str, str] = {
    "series": "系列",
    "articleNo": "货号",
    "modelName": "型号",
    "color": "颜色",
    "material": "材质",
    "specification": "规格",
    "conditionGrade": "成色等级",
}

# 本地商品字段 → 95分 发布字段（无独立字段时写入标题/描述）
_FEN95_FIELD_TARGETS: dict[str, tuple[str | None, str]] = {
    "series": (None, ""),
    "articleNo": ("code", "编码"),
    "modelName": (None, ""),
    "color": (None, ""),
    "material": (None, ""),
    "specification": ("size", "尺码"),
    "conditionGrade": ("quality", "成色"),
}

_MAPPING_PROMPT = (
    "你是 eBay US 类目匹配专家。根据本地商品类目路径（可能为中文），给出最匹配的 eBay 叶子类目"
    "（is leaf，可直接刊登商品），不要返回大类或中间层级。最多 3 个候选，按置信度降序。"
    "类目对应约定：中文类目『箱包』对应 eBay 的 Travel > Luggage；『手提包』『斜挎包』『单肩包』"
    "『双肩包』『腰包』『手拿包』等包袋类目对应 Clothing, Shoes & Accessories > Women > Women's Bags & Handbags；"
    "『钱包』『卡包』对应 Women's Accessories > Wallets。"
    '只输出 JSON：{"matches": [{"name": "eBay 叶子类目英文名", "path": "英文完整路径，用 \' > \' 分隔", '
    '"path_zh": "与英文层级一一对应的简体中文路径"}]}，不添加解释。'
)


def ebay_brand_name(name: str | None) -> str:
    """本地品牌名（如 CHANEL|香奈儿、Balenciaga/巴黎世家）取英文段作为 eBay Brand 值；无英文段时原样返回。"""
    text = str(name or "").strip()
    if not text:
        return ""
    parts = [part.strip() for part in re.split(r"[|｜/]", text) if part.strip()]
    for part in parts:
        if not _CJK_PATTERN.search(part):
            return part
    return parts[0] if parts else ""


def _fen95_remote_id(category: ProductCategory) -> int | None:
    code = str(category.code or "").strip().lower()
    if not code.startswith("fen95-"):
        return None
    try:
        return int(code.split("-", 1)[1])
    except (IndexError, ValueError):
        return None


def _category_chain(category_id: int) -> list[ProductCategory]:
    chain: list[ProductCategory] = []
    seen: set[int] = set()
    current = db.session.get(ProductCategory, int(category_id))
    while current is not None and current.id not in seen:
        chain.append(current)
        seen.add(current.id)
        current = db.session.get(ProductCategory, current.parent_id) if current.parent_id else None
    return list(reversed(chain))


def _fen95_category_payload(chain: list[ProductCategory]) -> dict[str, Any] | None:
    nodes = [
        {"id": remote_id, "name": category.name}
        for category in chain
        if (remote_id := _fen95_remote_id(category)) is not None
    ]
    if not nodes:
        return None
    return {"nodes": nodes, "biz_line": fen95_category_biz_line(nodes[0]["id"])}


def _fen95_brand_candidates(brand: ProductBrand) -> list[dict[str, Any]]:
    ids = guess_fen95_brand_ids(brand.name)
    if not ids:
        return []
    account = get_fen95_account()
    names: dict[int, str] = {}
    if account is not None:
        rows = db.session.execute(
            select(Fen95BaseData.remote_id, Fen95BaseData.name).where(
                Fen95BaseData.account_id == account.id,
                Fen95BaseData.data_type == "brand",
                Fen95BaseData.remote_id.in_(ids),
            )
        ).all()
        names = {int(remote_id): name for remote_id, name in rows}
    return [{"id": remote_id, "name": names.get(remote_id, "")} for remote_id in ids]


def _request_ebay_matches(chain_names: list[str], marketplace_id: str) -> list[dict[str, str]]:
    """调用 AI 给出 eBay 叶子类目候选（英文名/英文路径/中文路径）；AI 未启用或失败时抛 ValueError。"""
    settings = load_model_settings()
    if not settings["enabled"] or not settings["base_url"] or not settings["api_key"]:
        raise ValueError("AI 模型未启用或未配置")
    body = {
        "model": settings["name"],
        "temperature": 0.1,
        "max_tokens": settings["max_tokens"],
        # 推理型模型（如 qwen3.x）默认输出思考过程，匹配场景关闭以控制耗时
        "enable_thinking": False,
        "messages": [
            {"role": "system", "content": _MAPPING_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {"local_path": " > ".join(chain_names), "marketplace": marketplace_id}, ensure_ascii=False
                ),
            },
        ],
        "response_format": {"type": "json_object"},
    }
    # AI 类目匹配是增强步骤：限定 45s 内完成或失败（调用方降级为提示），避免拖死 gunicorn worker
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
    try:
        message = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("模型没有返回类目匹配结果") from exc
    if isinstance(message, list):
        message = "".join(str(part.get("text") or "") for part in message if isinstance(part, dict))
    try:
        parsed = json.loads(str(message))
    except json.JSONDecodeError as exc:
        raise ValueError("模型类目匹配结果无法解析") from exc
    rows = parsed.get("matches") if isinstance(parsed, dict) else None
    if not isinstance(rows, list):
        raise ValueError("模型类目匹配结果无法解析")
    matches: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        matches.append(
            {
                "name": name,
                "path": str(row.get("path") or "").strip(),
                "path_zh": str(row.get("path_zh") or "").strip(),
            }
        )
    return matches[:3]


def _path_score(candidate_path: str, target_path: str) -> int:
    """候选叶子路径与 AI 目标路径的英文词重合度，用于同名叶子中择优。"""
    target_tokens = {token for token in re.split(r"[^a-z0-9]+", str(target_path or "").lower()) if len(token) >= 3}
    if not target_tokens:
        return 0
    candidate_tokens = {
        token for token in re.split(r"[^a-z0-9]+", str(candidate_path or "").lower()) if len(token) >= 3
    }
    return len(target_tokens & candidate_tokens)


def _find_leaf_by_name(marketplace_id: str, name: str, path: str = "") -> EbayCategory | None:
    text = str(name or "").strip()
    target_path = str(path or "").strip()
    if not text and not target_path:
        return None
    base = select(EbayCategory).where(
        EbayCategory.marketplace_id == marketplace_id, EbayCategory.is_leaf.is_(True)
    )
    if target_path:
        exact_path = db.session.scalars(base.where(func.lower(EbayCategory.path) == target_path.lower())).first()
        if exact_path is not None:
            return exact_path
    candidates: list[EbayCategory] = []
    if text:
        exact = list(db.session.scalars(base.where(func.lower(EbayCategory.name) == text.lower()).limit(20)).all())
        candidates.extend(exact)
        if target_path or not candidates:
            # 有目标路径时把包含匹配也纳入，按路径相似度择优（如 Handbags vs Women's Bags & Handbags）
            contained = list(db.session.scalars(base.where(EbayCategory.name.like(f"%{text}%")).limit(20)).all())
            seen = {row.category_id for row in candidates}
            candidates.extend(row for row in contained if row.category_id not in seen)
        if not candidates:
            # 名称过长时用关键词段再试（如 "Bags, Handbags & Cases" → Bags / Handbags）
            for part in [item.strip() for item in re.split(r"[,&/]", text) if len(item.strip()) >= 5][:2]:
                candidates = list(db.session.scalars(base.where(EbayCategory.name.like(f"%{part}%")).limit(20)).all())
                if candidates:
                    break
    if not candidates:
        return None
    if target_path:
        return max(candidates, key=lambda row: _path_score(row.path or "", target_path))
    return candidates[0]


def _name_tokens(text: str) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", str(text or "").lower()) if len(token) >= 3}


def _pick_remote_suggestion(rows: list[dict[str, Any]], match: dict[str, str]) -> dict[str, Any] | None:
    """从 eBay 官方 suggestions 中挑选与 AI 候选最接近的一条（名称词重合 + 路径相似度）。"""
    text_tokens = _name_tokens(match.get("name", ""))
    target_path = match.get("path", "")

    def rank(row: dict[str, Any]) -> tuple[int, int]:
        name_tokens = _name_tokens(str(row.get("name") or ""))
        overlap = len(text_tokens & name_tokens)
        name_score = 2 if name_tokens and name_tokens == text_tokens else 1 if overlap else 0
        return name_score, _path_score(str(row.get("path") or ""), target_path)

    if not rows:
        return None
    best = max(rows, key=rank)
    name_score, path_score = rank(best)
    if name_score == 0 and path_score == 0:
        return None
    return best


def _cache_suggested_category(marketplace_id: str, suggestion: dict[str, Any]) -> EbayCategory | None:
    """把官方 suggestions 命中的类目补存到本地缓存（已存在则复用），供映射与属性复用。"""
    cid = str(suggestion.get("category_id") or "").strip()
    if not cid:
        return None
    existing = EbayCategory.query.filter_by(marketplace_id=marketplace_id, category_id=cid).first()
    if existing is not None:
        # 本地已有同名但非叶子行时放弃，避免映射校验报错
        return existing if existing.is_leaf else None
    tree_id = db.session.scalar(
        select(EbayCategory.category_tree_id)
        .where(EbayCategory.marketplace_id == marketplace_id)
        .limit(1)
    )
    path = str(suggestion.get("path") or "")
    row = EbayCategory(
        marketplace_id=marketplace_id,
        category_tree_id=str(tree_id or ""),
        category_id=cid,
        parent_category_id=None,
        name=str(suggestion.get("name") or "")[:255],
        path=path[:768],
        name_zh=str(suggestion.get("name_zh") or "")[:255],
        path_zh=str(suggestion.get("path_zh") or "")[:768],
        level=path.count(" > "),
        is_leaf=True,
        tree_version="",
    )
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return EbayCategory.query.filter_by(marketplace_id=marketplace_id, category_id=cid).first()
    return row


def _suggest_leaf_remotely(marketplace_id: str, match: dict[str, str]) -> EbayCategory | None:
    """本地类目树缺叶子时，回退 eBay 官方 get_category_suggestions 并补存缓存。"""
    account = get_ebay_account()
    if account is None:
        return None
    try:
        rows = suggest_categories(account, match.get("name", ""), marketplace_id=marketplace_id, limit=10)
    except Exception:  # noqa: BLE001 - 官方建议失败时保持原有提示
        return None
    best = _pick_remote_suggestion(rows, match)
    if best is None:
        return None
    return _cache_suggested_category(marketplace_id, best)


def _serialize_ebay_category(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "marketplace_id": payload.get("marketplace_id") or DEFAULT_MARKETPLACE,
        "category_id": payload.get("ebay_category_id") or "",
        "name": payload.get("ebay_category_name") or "",
        "name_zh": payload.get("ebay_category_name_zh") or "",
        "path": payload.get("ebay_category_path") or "",
        "path_zh": payload.get("ebay_category_path_zh") or "",
    }


def _ensure_ebay_category(
    local_category_id: int, marketplace_id: str, chain: list[ProductCategory]
) -> tuple[dict[str, Any] | None, str]:
    """返回 (eBay 类目, 提示)；已有映射直接复用，否则 AI 建议叶子类目并落库为映射。"""
    global _suggest_failed_at
    mapping = resolve_category_mapping(local_category_id, marketplace_id)
    if mapping is not None:
        # 映射本身不带中文，复用映射时从类目缓存行补登记
        cached = EbayCategory.query.filter_by(
            marketplace_id=marketplace_id, category_id=str(mapping.get("ebay_category_id") or "")
        ).first()
        if cached is not None:
            mapping["ebay_category_name_zh"] = cached.name_zh or ""
            mapping["ebay_category_path_zh"] = cached.path_zh or ""
        return _serialize_ebay_category(mapping), ""
    if EbayCategory.query.filter_by(marketplace_id=marketplace_id).count() == 0:
        return None, "本地 eBay 类目树为空，请先在「平台管理 → eBay 类目」同步类目树"
    key = (int(local_category_id), marketplace_id)
    failed_at = _suggest_failed_at.get(key)
    if failed_at is not None and datetime.now() - failed_at < timedelta(seconds=_SUGGEST_RETRY_SECONDS):
        return None, "AI 匹配暂时失败，请稍后重新选择类目"
    try:
        matches = _request_ebay_matches([category.name for category in chain], marketplace_id)
    except Exception as exc:  # noqa: BLE001 - AI 未启用/失败时降级为提示
        _suggest_failed_at[key] = datetime.now()
        return None, f"AI 匹配失败：{str(exc)[:80]}"
    attempted: list[str] = []
    for match in matches:
        attempted.append(match["name"])
        leaf = _find_leaf_by_name(marketplace_id, match["name"], match.get("path", ""))
        if leaf is None:
            # 本地树不完整（如 Women's Bags & Handbags 下的细分未同步）时回退 eBay 官方建议
            leaf = _suggest_leaf_remotely(marketplace_id, match)
        if leaf is None:
            continue
        try:
            payload = upsert_category_mapping(local_category_id, marketplace_id, leaf.category_id)
        except IntegrityError:
            # 并发请求已写入同一映射，回读复用
            db.session.rollback()
            payload = resolve_category_mapping(local_category_id, marketplace_id)
            if payload is None:
                continue
        _suggest_failed_at.pop(key, None)
        # 仅当 AI 路径与缓存叶子路径完全一致时才写入中文路径，避免同名叶子被错误汉化
        if (
            match.get("path_zh")
            and not leaf.path_zh
            and str(match.get("path") or "").strip().lower() == str(leaf.path or "").strip().lower()
        ):
            leaf.path_zh = match["path_zh"][:768]
            if not leaf.name_zh:
                leaf.name_zh = _last_path_segment(leaf.path_zh)[:255]
            db.session.commit()
        if leaf.path_zh:
            payload["ebay_category_path_zh"] = leaf.path_zh
            payload["ebay_category_name_zh"] = leaf.name_zh or ""
        return _serialize_ebay_category(payload), ""
    hint = f"未在本地 eBay 类目树找到匹配的叶子类目（候选：{'、'.join(attempted[:2])}）" if attempted else "AI 未返回可用类目"
    return None, hint


def build_catalog_associations(
    category_id: int | None = None,
    brand_id: int | None = None,
    marketplace_id: str | None = None,
) -> dict[str, Any]:
    market = str(marketplace_id or DEFAULT_MARKETPLACE)
    payload: dict[str, Any] = {
        "marketplace_id": market,
        "ebay_category": None,
        "ebay_category_note": "",
        "ebay_brand": "",
        "fen95_category": None,
        "fen95_brand": None,
        "fen95_brand_candidates": [],
    }
    if category_id:
        chain = _category_chain(int(category_id))
        if chain:
            payload["fen95_category"] = _fen95_category_payload(chain)
            ebay_category, note = _ensure_ebay_category(int(category_id), market, chain)
            payload["ebay_category"] = ebay_category
            payload["ebay_category_note"] = note
    if brand_id:
        brand = db.session.get(ProductBrand, int(brand_id))
        if brand is not None and brand.name:
            payload["ebay_brand"] = ebay_brand_name(brand.name)
            candidates = _fen95_brand_candidates(brand)
            if len(candidates) == 1:
                payload["fen95_brand"] = candidates[0]
            else:
                payload["fen95_brand_candidates"] = candidates[:5]
    return payload


def _field_aspect_score(field: str, aspect_name: str, usage: str) -> int:
    """本地字段与类目属性的语义得分（完全同名 > 包含 > 词组包含；必填/推荐属性加权）。"""
    name = str(aspect_name or "").strip().lower()
    if not name:
        return 0
    name_tokens = _name_tokens(name)
    best = 0
    for index, keyword in enumerate(_FIELD_ASPECT_KEYWORDS.get(field, ())):
        if name == keyword:
            base = 100
        elif keyword in name or (name in keyword and len(name) >= 4):
            base = 80
        elif set(keyword.split()) <= name_tokens:
            base = 70
        else:
            continue
        score = base - index * 5
        if usage == "REQUIRED":
            score += 6
        elif usage == "RECOMMENDED":
            score += 4
        # 名称越长匹配越弱（如 Size 优于 US Shoe Size）
        score -= min(len(name) // 20, 3)
        best = max(best, score)
    return best


def _assign_dynamic_aspects(aspects: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """按当前类目的实际属性集合动态分配 本地字段 → aspect（每个 aspect 只归一个字段）。"""
    assigned: dict[str, dict[str, Any]] = {}
    used: set[str] = set()
    for field in _FIELD_ASPECT_ORDER:
        best: dict[str, Any] | None = None
        best_score = 0
        for aspect in aspects:
            key = str(aspect.get("name") or "").strip().lower()
            if not key or key in used:
                continue
            score = _field_aspect_score(field, key, str(aspect.get("usage") or ""))
            if score > best_score:
                best = aspect
                best_score = score
        if best is not None:
            assigned[field] = best
            used.add(str(best.get("name") or "").strip().lower())
    return assigned


def _match_aspect_value(aspect: dict[str, Any], raw: str) -> dict[str, str] | None:
    """把本地字段值匹配到 eBay 属性可选值（英文精确 → 中文对应 → 包含）。"""
    text = str(raw or "").strip()
    if not text:
        return None
    values = [str(value) for value in (aspect.get("values") or [])]
    values_zh = aspect.get("values_zh") if isinstance(aspect.get("values_zh"), dict) else {}
    lowered = text.lower()
    for value in values:
        if value.lower() == lowered:
            return {"value": value, "value_zh": str(values_zh.get(value) or ""), "match": "exact"}
    for value in values:
        if str(values_zh.get(value) or "") == text:
            return {"value": value, "value_zh": text, "match": "zh"}
    contained = [value for value in values if lowered and lowered in value.lower()]
    if contained:
        # 包含匹配取最短候选（如 Neverfull → Neverfull PM 而非整条长描述）
        best = min(contained, key=len)
        return {"value": best, "value_zh": str(values_zh.get(best) or ""), "match": "partial"}
    return None


_MAX_ASPECT_VALUES = 1000


def _aspect_field_payload(aspect: dict[str, Any], raw: str) -> dict[str, Any]:
    values = [str(value) for value in (aspect.get("values") or [])]
    values_zh = aspect.get("values_zh") if isinstance(aspect.get("values_zh"), dict) else {}
    return {
        "aspect_name": str(aspect.get("name") or ""),
        "aspect_name_zh": str(aspect.get("name_zh") or ""),
        "usage": str(aspect.get("usage") or ""),
        "required": bool(aspect.get("required")),
        "mode": str(aspect.get("mode") or ""),
        "value_count": len(values),
        "raw": raw,
        # 下拉候选（限制条数避免响应过大），sample_values 保留前 8 个供提示行展示
        "values": [
            {"value": value, "value_zh": str(values_zh.get(value) or "")}
            for value in values[:_MAX_ASPECT_VALUES]
        ],
        "sample_values": [
            {"value": value, "value_zh": str(values_zh.get(value) or "")} for value in values[:8]
        ],
        "matched": _match_aspect_value(aspect, raw),
    }


def build_attribute_associations(
    category_id: int,
    marketplace_id: str | None = None,
    values: dict[str, str] | None = None,
    translate_aspect: str | None = None,
) -> dict[str, Any]:
    """系列/货号/型号/颜色/材质/规格/成色 → eBay 类目属性与 95分 发布字段的只读关联。"""
    market = str(marketplace_id or DEFAULT_MARKETPLACE)
    provided = values or {}
    payload: dict[str, Any] = {
        "marketplace_id": market,
        "ebay_category_id": "",
        "ebay_category_note": "",
        "fields": [],
    }
    mapping = resolve_category_mapping(int(category_id), market)
    aspects: list[dict[str, Any]] = []
    if mapping is None:
        payload["ebay_category_note"] = "请先选择类目完成 eBay 类目关联"
    else:
        payload["ebay_category_id"] = str(mapping.get("ebay_category_id") or "")
        aspects = cached_category_aspects(
            market, payload["ebay_category_id"],
            with_translation=bool(translate_aspect), aspect_name=translate_aspect,
        )
        if not aspects:
            # 缓存未命中（如映射由官方建议新建）时回源同步类目属性
            account = get_ebay_account()
            if account is not None:
                try:
                    aspects = get_category_aspects(
                        account, payload["ebay_category_id"], marketplace_id=market
                    )
                except Exception:  # noqa: BLE001 - 回源失败时保留提示
                    aspects = []
        if not aspects:
            payload["ebay_category_note"] = "该类目属性尚未缓存，在挂售面板打开一次后可同步"
    assigned = _assign_dynamic_aspects(aspects)
    for field in _FEN95_FIELD_TARGETS:
        raw = str(provided.get(field) or "").strip()
        aspect = assigned.get(field)
        if aspect is not None:
            ebay: dict[str, Any] | None = _aspect_field_payload(aspect, raw)
        elif field == "conditionGrade" and mapping is not None:
            ebay = {
                "aspect_name": "Condition",
                "aspect_name_zh": "成色",
                "usage": "LISTING",
                "required": True,
                "mode": "SELECTION_ONLY",
                "value_count": 0,
                "raw": raw,
                "values": [],
                "sample_values": [],
                "matched": None,
            }
        else:
            ebay = None
        target, label = _FEN95_FIELD_TARGETS.get(field, (None, ""))
        fen95 = {
            "field": target,
            "label": label,
            "note": "" if target else "写入标题/描述",
        }
        payload["fields"].append({"field": field, "ebay": ebay, "fen95": fen95})
    # 动态属性列表：该类目实际配置的属性（排除 Brand/Condition，品牌与成色由独立字段处理）
    assigned_fields = {str(aspect.get("name") or ""): field for field, aspect in assigned.items()}
    dynamic: list[dict[str, Any]] = []
    for aspect in aspects:
        name = str(aspect.get("name") or "").strip()
        if not name or name.lower() in ("brand", "condition"):
            continue
        local_field = assigned_fields.get(name)
        usage = str(aspect.get("usage") or "")
        if usage not in ("REQUIRED", "RECOMMENDED") and local_field is None:
            continue
        values = [str(value) for value in (aspect.get("values") or [])]
        values_zh = aspect.get("values_zh") if isinstance(aspect.get("values_zh"), dict) else {}
        target, label = _FEN95_FIELD_TARGETS.get(local_field or "", (None, ""))
        dynamic.append(
            {
                "name": name,
                "name_zh": str(aspect.get("name_zh") or ""),
                "usage": usage,
                "required": bool(aspect.get("required")),
                "mode": str(aspect.get("mode") or ""),
                "value_count": len(values),
                "values": [
                    {"value": value, "value_zh": str(values_zh.get(value) or "")}
                    for value in values[:_MAX_ASPECT_VALUES]
                ],
                "sample_values": [
                    {"value": value, "value_zh": str(values_zh.get(value) or "")} for value in values[:8]
                ],
                "local_field": local_field,
                "local_field_label": _LOCAL_FIELD_LABELS.get(local_field or "", ""),
                "fen95": (
                    {"field": target, "label": label, "note": "" if target else "写入标题/描述"}
                    if local_field
                    else None
                ),
            }
        )
    dynamic.sort(
        key=lambda row: (
            0 if row["usage"] == "REQUIRED" else 1 if row["usage"] == "RECOMMENDED" else 2,
            0 if row["local_field"] else 1,
            row["name"].lower(),
        )
    )
    payload["attributes"] = dynamic
    return payload
