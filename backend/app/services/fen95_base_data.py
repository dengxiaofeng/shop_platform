"""95分开放平台基础数据（成色 / 品牌 / 类目）解析、导入与查询。

95分未提供类目/成色全量查询接口，清单以 CSV/JSON 由对接人提供后导入，
挂售时按远端 ID 选择类目与成色；品牌可在接口可用后按一级类目自动查询。
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from typing import Any

from sqlalchemy import select

from app.extensions import db
from app.models.entities import Fen95BaseData

DATA_TYPES = ("category", "brand", "quality")

# CSV/JSON 字段别名（兼容 95分 清单里常见的中英文表头）
_FIELD_ALIASES = {
    "id": "remote_id",
    "remote_id": "remote_id",
    "ID": "remote_id",
    "类目id": "remote_id",
    "类目ID": "remote_id",
    "品牌id": "remote_id",
    "品牌ID": "remote_id",
    "成色id": "remote_id",
    "成色ID": "remote_id",
    "name": "name",
    "名称": "name",
    "类目名称": "name",
    "品牌名称": "name",
    "成色名称": "name",
    "parent_id": "parent_remote_id",
    "parent_remote_id": "parent_remote_id",
    "父级id": "parent_remote_id",
    "父级ID": "parent_remote_id",
    "父类目ID": "parent_remote_id",
    "level": "level",
    "层级": "level",
    "sort_order": "sort_order",
    "排序": "sort_order",
    "categories": "categories",
    "类目": "categories",
    "适用类目": "categories",
    "biz_line": "biz_line",
    "业务线": "biz_line",
    "external": "external",
    "外部成色": "external",
    "外部成色对应": "external",
}

# 成色业务线：95分 同一成色 ID 在不同业务线含义不同（如 20：未使用 / 基本未使用 / 99新）
QUALITY_BIZ_LINES = {
    "shoes_apparel": "鞋、服、潮玩、美妆",
    "bags_watches": "包表配",
    "3c": "3c",
}
_BIZ_LINE_ALIASES = {
    "shoes_apparel": "shoes_apparel",
    "鞋服": "shoes_apparel",
    "鞋服潮玩美妆": "shoes_apparel",
    "鞋、服、潮玩、美妆": "shoes_apparel",
    "bags_watches": "bags_watches",
    "包表配": "bags_watches",
    "3c": "3c",
}
# 一级类目 ID → 业务线（挂售时按商品类目定位成色清单）
_CATEGORY_BIZ_LINE = {
    1: "shoes_apparel",  # 鞋类
    2: "shoes_apparel",  # 服饰
    1853: "shoes_apparel",  # 童装
    25: "bags_watches",  # 箱包
    26: "bags_watches",  # 手表
    70: "bags_watches",  # 配件
}


def _normalize_biz_line(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    return _BIZ_LINE_ALIASES.get(raw, _BIZ_LINE_ALIASES.get(raw.lower(), raw.lower()))


def fen95_category_biz_line(category_remote_id: int | None) -> str:
    """一级类目 ID → 成色业务线（未知返回空串）。"""
    if not category_remote_id:
        return ""
    return _CATEGORY_BIZ_LINE.get(int(category_remote_id), "")


# 本地识别成色等级（S/A/B/C/D）与 eBay Condition 枚举 → 95分 成色 ID
_FEN95_GRADE_QUALITY = {
    "shoes_apparel": {
        "S": 20, "A": 80, "B": 80, "C": 80, "D": 80,
        "NEW": 20, "LIKE_NEW": 20, "NEW_OTHER": 20, "NEW_WITH_DEFECTS": 80,
        "MANUFACTURER_REFURBISHED": 80, "CERTIFIED_REFURBISHED": 80, "EXCELLENT_REFURBISHED": 80,
        "VERY_GOOD_REFURBISHED": 80, "GOOD_REFURBISHED": 80, "SELLER_REFURBISHED": 80,
        "USED_EXCELLENT": 80, "USED_VERY_GOOD": 80, "USED_GOOD": 80,
        "USED_ACCEPTABLE": 80, "FOR_PARTS_OR_NOT_WORKING": 80,
    },
    "bags_watches": {
        "S": 20, "A": 20, "B": 50, "C": 60, "D": 60,
        "NEW": 20, "LIKE_NEW": 20, "NEW_OTHER": 20, "NEW_WITH_DEFECTS": 50,
        "MANUFACTURER_REFURBISHED": 50, "CERTIFIED_REFURBISHED": 50, "EXCELLENT_REFURBISHED": 50,
        "VERY_GOOD_REFURBISHED": 50, "GOOD_REFURBISHED": 50, "SELLER_REFURBISHED": 50,
        "USED_EXCELLENT": 50, "USED_VERY_GOOD": 50, "USED_GOOD": 60,
        "USED_ACCEPTABLE": 60, "FOR_PARTS_OR_NOT_WORKING": 60,
    },
    "3c": {
        "S": 10, "A": 20, "B": 40, "C": 60, "D": 80,
        "NEW": 10, "LIKE_NEW": 20, "NEW_OTHER": 10, "NEW_WITH_DEFECTS": 40,
        "MANUFACTURER_REFURBISHED": 40, "CERTIFIED_REFURBISHED": 40, "EXCELLENT_REFURBISHED": 40,
        "VERY_GOOD_REFURBISHED": 40, "GOOD_REFURBISHED": 40, "SELLER_REFURBISHED": 40,
        "USED_EXCELLENT": 20, "USED_VERY_GOOD": 40, "USED_GOOD": 40,
        "USED_ACCEPTABLE": 60, "FOR_PARTS_OR_NOT_WORKING": 80,
    },
}
# 本地成色文本（如「9.5新」）→ 95分 成色 ID（按业务线）
_FEN95_TEXT_QUALITY = {
    "bags_watches": (
        ("9.9新", 20),
        ("9.8新", 20),
        ("99新", 20),
        ("98新", 20),
        ("全新", 20),
        ("未使用", 20),
        ("9.5新", 50),
        ("9.0新", 50),
        ("95新", 50),
        ("90新", 50),
        ("8.5新", 60),
        ("85新", 60),
        ("已使用", 60),
    ),
    "shoes_apparel": (
        ("全新", 20),
        ("未使用", 20),
        ("已使用", 80),
        ("9.5新", 80),
        ("9.0新", 80),
        ("95新", 80),
        ("90新", 80),
        ("8.5新", 80),
        ("85新", 80),
    ),
    "3c": (
        ("全新", 10),
        ("99新", 20),
        ("98新", 20),
        ("95新", 40),
        ("9成新", 60),
        ("90新", 60),
        ("8成新", 80),
        ("80新", 80),
        ("7成新", 100),
        ("70新", 100),
    ),
}


def fen95_quality_ids(account_id: int | None, biz_line: str) -> set[int]:
    """95分 成色表中某业务线的成色 ID 集合（未导入返回空集）。"""
    if not account_id or not biz_line:
        return set()
    rows = db.session.scalars(
        select(Fen95BaseData.remote_id).where(
            Fen95BaseData.account_id == account_id,
            Fen95BaseData.data_type == "quality",
            Fen95BaseData.biz_line == biz_line,
        )
    )
    return {int(remote_id) for remote_id in rows}


def fen95_quality_options(
    account_id: int | None,
    l1_remote_id: int | None = None,
    child_remote_id: int | None = None,
) -> list[dict[str, Any]]:
    """某业务线的 95分 成色候选 [{id, name}]（按一级类目推导，未知时用叶子类目反查/直接匹配）。"""
    if not account_id:
        return []
    l1 = l1_remote_id
    if l1 in (None, "") and child_remote_id not in (None, ""):
        l1 = db.session.scalar(
            select(Fen95BaseData.parent_remote_id).where(
                Fen95BaseData.account_id == account_id,
                Fen95BaseData.data_type == "category",
                Fen95BaseData.remote_id == int(child_remote_id),
            )
        )
    biz_line = fen95_category_biz_line(l1) or fen95_category_biz_line(child_remote_id)
    if not biz_line:
        return []
    rows = db.session.scalars(
        select(Fen95BaseData)
        .where(
            Fen95BaseData.account_id == account_id,
            Fen95BaseData.data_type == "quality",
            Fen95BaseData.biz_line == biz_line,
        )
        .order_by(Fen95BaseData.sort_order, Fen95BaseData.remote_id)
    )
    return [{"id": int(item.remote_id), "name": item.name} for item in rows]


def match_quality_from_condition(biz_line: str, value: Any) -> int | None:
    """本地成色（S/A/B/C/D 等级或「9.5新」等文本）→ 95分 成色 ID。"""
    if not biz_line or value in (None, ""):
        return None
    text = str(value).strip()
    if not text:
        return None
    grade = text.upper()
    table = _FEN95_GRADE_QUALITY.get(biz_line, {})
    if grade in table:
        return table[grade]
    compact = text.replace(" ", "").replace("　", "").replace("．", ".")
    for pattern, quality_id in _FEN95_TEXT_QUALITY.get(biz_line, ()):
        if pattern in compact:
            return quality_id
    return None


class BaseDataError(ValueError):
    """基础数据清单格式错误。"""


def _to_int(value: Any, *, field: str, index: int, required: bool) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise BaseDataError(f"第 {index} 行缺少 {field}")
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise BaseDataError(f"第 {index} 行 {field} 不是整数：{value!r}") from None
    if field == "remote_id" and number <= 0:
        raise BaseDataError(f"第 {index} 行 id 必须为正整数：{value!r}")
    return number


def _normalize_row(data_type: str, raw: dict[str, Any], index: int) -> dict[str, Any]:
    mapped: dict[str, Any] = {}
    for key, value in raw.items():
        if key is None:
            continue
        target = _FIELD_ALIASES.get(str(key).strip()) or _FIELD_ALIASES.get(str(key).strip().lower())
        if target:
            mapped[target] = value
    remote_id = _to_int(mapped.get("remote_id"), field="remote_id", index=index, required=True)
    name = str(mapped.get("name") or "").strip()
    if not name:
        raise BaseDataError(f"第 {index} 行缺少名称")
    row = {
        "data_type": data_type,
        "remote_id": remote_id,
        "biz_line": _normalize_biz_line(mapped.get("biz_line")),
        "name": name[:128],
        "parent_remote_id": _to_int(
            mapped.get("parent_remote_id"), field="parent_id", index=index, required=False
        ),
        "level": _to_int(mapped.get("level"), field="level", index=index, required=False) or 0,
        "sort_order": _to_int(
            mapped.get("sort_order"), field="sort_order", index=index, required=False
        )
        or 0,
    }
    categories = str(mapped.get("categories") or "").strip()
    external = str(mapped.get("external") or "").strip()
    extra: dict[str, str] = {}
    if categories:
        extra["categories"] = categories
    if external:
        extra["external"] = external
    row["extra"] = extra or None
    if data_type == "category" and not 1 <= row["level"] <= 3:
        raise BaseDataError(f"第 {index} 行类目层级 level 须为 1/2/3（当前 {row['level']}）")
    if data_type == "quality":
        biz_line = row["biz_line"]
        if biz_line and biz_line not in QUALITY_BIZ_LINES:
            raise BaseDataError(
                f"第 {index} 行业务线须为 {'/'.join(QUALITY_BIZ_LINES)}（当前 {biz_line}）"
            )
    return row


def parse_rows(data_type: str, raw_text: str) -> list[dict[str, Any]]:
    """解析 CSV 或 JSON 清单文本，返回规范化行列表（同 id 后者覆盖前者）。"""
    if data_type not in DATA_TYPES:
        raise BaseDataError(f"不支持的数据类型：{data_type}（可选 category/brand/quality）")
    text = (raw_text or "").lstrip("\ufeff").strip()
    if not text:
        raise BaseDataError("清单内容为空")
    records: list[dict[str, Any]]
    if text.startswith("[") or text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BaseDataError(f"JSON 解析失败：{exc}") from None
        if isinstance(payload, dict):
            payload = payload.get("list") or payload.get("data") or []
        if not isinstance(payload, list):
            raise BaseDataError("JSON 清单须为数组（或含 list/data 数组的对象）")
        records = [item for item in payload if isinstance(item, dict)]
    else:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise BaseDataError("CSV 缺少表头（需包含 id/name 列）")
        records = [dict(item) for item in reader]
    rows: dict[tuple[int, str], dict[str, Any]] = {}
    for index, record in enumerate(records, start=2 if not text.startswith(("[", "{")) else 1):
        row = _normalize_row(data_type, record, index)
        rows[(row["remote_id"], row["biz_line"])] = row
    if not rows:
        raise BaseDataError("清单没有有效数据行")
    return list(rows.values())


def import_rows(
    account_id: int, data_type: str, rows: list[dict[str, Any]], *, replace: bool = False
) -> dict[str, int]:
    """按 (店铺, 类型, 远端 ID, 业务线) 批量 upsert；replace 时先清空该类型现有数据。"""
    if replace:
        db.session.execute(
            db.delete(Fen95BaseData).where(
                Fen95BaseData.account_id == account_id,
                Fen95BaseData.data_type == data_type,
            )
        )
    created = updated = 0
    if rows:
        ids = [row["remote_id"] for row in rows]
        existing = {
            (item.remote_id, item.biz_line): item
            for item in db.session.scalars(
                select(Fen95BaseData).where(
                    Fen95BaseData.account_id == account_id,
                    Fen95BaseData.data_type == data_type,
                    Fen95BaseData.remote_id.in_(ids),
                )
            )
        }
        for row in rows:
            item = existing.get((row["remote_id"], row["biz_line"]))
            if item is None:
                db.session.add(Fen95BaseData(account_id=account_id, **row))
                created += 1
            else:
                item.name = row["name"]
                item.parent_remote_id = row["parent_remote_id"]
                item.level = row["level"]
                item.sort_order = row["sort_order"]
                item.extra = row.get("extra")
                updated += 1
    db.session.commit()
    return {"created": created, "updated": updated, "total": len(rows)}


def serialize_row(item: Fen95BaseData) -> dict[str, Any]:
    extra = item.extra if isinstance(item.extra, dict) else {}
    return {
        "id": item.remote_id,
        "biz_line": item.biz_line or "",
        "biz_line_label": QUALITY_BIZ_LINES.get(item.biz_line or "", ""),
        "name": item.name,
        "parent_id": item.parent_remote_id,
        "level": item.level,
        "sort_order": item.sort_order,
        "categories": extra.get("categories", ""),
        "external": extra.get("external", ""),
    }


def fen95_brand_categories(account_id: int | None) -> dict[int, str]:
    """95分 品牌 ID → 适用类目提示（如「服、配、包、鞋」）。"""
    if not account_id:
        return {}
    rows = db.session.execute(
        select(Fen95BaseData.remote_id, Fen95BaseData.extra).where(
            Fen95BaseData.account_id == account_id,
            Fen95BaseData.data_type == "brand",
        )
    ).all()
    result: dict[int, str] = {}
    for remote_id, extra in rows:
        categories = extra.get("categories", "") if isinstance(extra, dict) else ""
        if categories:
            result[int(remote_id)] = categories
    return result


def list_rows(
    account_id: int,
    *,
    data_type: str | None = None,
    parent_remote_id: int | None = None,
    biz_line: str | None = None,
    keyword: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    stmt = select(Fen95BaseData).where(Fen95BaseData.account_id == account_id)
    if data_type:
        if data_type not in DATA_TYPES:
            raise BaseDataError(f"不支持的数据类型：{data_type}")
        stmt = stmt.where(Fen95BaseData.data_type == data_type)
    if parent_remote_id is not None:
        stmt = stmt.where(Fen95BaseData.parent_remote_id == parent_remote_id)
    if biz_line is not None:
        stmt = stmt.where(Fen95BaseData.biz_line == biz_line)
    keyword = (keyword or "").strip()
    if keyword:
        from sqlalchemy import or_
        conditions = [Fen95BaseData.name.like(f"%{keyword}%")]
        if keyword.isdecimal():
            conditions.append(Fen95BaseData.remote_id == int(keyword))
        stmt = stmt.where(or_(*conditions))
    stmt = stmt.order_by(Fen95BaseData.sort_order, Fen95BaseData.remote_id).limit(max(1, min(limit, 2000)))
    return [serialize_row(item) for item in db.session.scalars(stmt)]


def _strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def _normalize_alias(value: str) -> str:
    return re.sub(r"[\s\-_.·•°]+", "", value).lower()


# 品牌同义词：本地品牌（缩写/旧译名/拼写变体）→ 95分 品牌常用别名
BRAND_ALIAS_SYNONYMS = {
    "bv": ("bottega veneta", "葆蝶家"),
    "ysl": ("yves saint laurent", "圣罗兰"),
    "saintlaurent": ("yves saint laurent", "圣罗兰"),
    "saintlaurentparis": ("yves saint laurent", "圣罗兰"),
    "tiffany": ("tiffany&co",),
    "vca": ("van cleef & arpels",),
    "calvinklein": ("ck",),
    "ck": ("calvin klein",),
    "michaelmichaelkors": ("michaelkors",),
    "dolcegabbana": ("dolce&gabbana",),
    "chaume": ("chaumet",),
    "路易威顿": ("路易威登",),
    "古琦": ("古驰",),
    "戈雅": ("高雅德", "goyard"),
    "巴宝利": ("博柏利", "burberry"),
    "芬蒂": ("芬迪", "fendi"),
    "菲拉格莫": ("ferragamo",),
}


def brand_aliases(name: str) -> set[str]:
    """把品牌名拆成可用于匹配的别名集合。

    支持 `中文|英文`（本地品牌）与 `英文/中文`（95分 品牌：Chloé/克洛伊、
    路易威登（LV））两种写法，括号内容也作为独立别名（如 LV、Kenneth Jay Lane）；
    缩写与旧译名通过 BRAND_ALIAS_SYNONYMS 扩展（BV→Bottega Veneta、古琦→古驰）。
    """
    text = _strip_accents(str(name or "")).replace("｜", "|")
    aliases: set[str] = set()
    for part in re.split(r"[|/]", text):
        clean = re.sub(r"[（(][^）)]*[）)]", "", part).strip()
        if clean:
            alias = _normalize_alias(clean)
            if alias:
                aliases.add(alias)
        for inner in re.findall(r"[（(]([^）)]+)[）)]", part):
            alias = _normalize_alias(inner)
            if alias:
                aliases.add(alias)
    expanded = set(aliases)
    for alias in aliases:
        for synonym in BRAND_ALIAS_SYNONYMS.get(alias, ()):
            normalized = _normalize_alias(synonym)
            if normalized:
                expanded.add(normalized)
    return expanded


def match_fen95_brand_ids(
    local_name: str, remote_brands: list[tuple[int, str]]
) -> list[int]:
    """按别名交集匹配 95分 品牌 ID（同一品牌在不同类目下可能有多个 ID）。"""
    local_aliases = brand_aliases(local_name)
    if not local_aliases:
        return []
    matched: list[int] = []
    for remote_id, remote_name in remote_brands:
        if local_aliases & brand_aliases(remote_name):
            matched.append(remote_id)
    return sorted(set(matched))


def fen95_brand_directory(account_id: int | None) -> dict[str, list[int]]:
    """构建本地品牌别名 → 95分品牌 ID 的索引（无 95分 店铺时返回空）。"""
    if not account_id:
        return {}
    rows = db.session.execute(
        select(Fen95BaseData.remote_id, Fen95BaseData.name).where(
            Fen95BaseData.account_id == account_id,
            Fen95BaseData.data_type == "brand",
        )
    ).all()
    directory: dict[str, list[int]] = {}
    for remote_id, name in rows:
        for alias in brand_aliases(name):
            ids = directory.setdefault(alias, [])
            if remote_id not in ids:
                ids.append(remote_id)
    return directory


def match_ids_in_directory(local_name: str, directory: dict[str, list[int]]) -> list[int]:
    matched: set[int] = set()
    for alias in brand_aliases(local_name):
        for remote_id in directory.get(alias) or []:
            matched.add(remote_id)
    return sorted(matched)


def guess_fen95_brand_ids(local_name: str) -> list[int]:
    """按本地品牌名匹配 95分 品牌 ID（取已启用的 95分 店铺清单）。"""
    from app.services.order_sync import get_fen95_account

    account = get_fen95_account()
    if account is None or not (local_name or "").strip():
        return []
    directory = fen95_brand_directory(account.id)
    return match_ids_in_directory(local_name, directory)
