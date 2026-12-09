"""合并重复的商品分类。

按「保留分类 ← 被合并分类」把商品与子分类重挂到保留分类，然后删除重复行。
platform_category_mappings 以文本 local_key 存储且当前为空，不涉及外键重挂。

用法（在 backend 目录）：
    .venv/bin/python scripts/dedupe_categories.py --dry-run
    .venv/bin/python scripts/dedupe_categories.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from wsgi import app  # noqa: E402

from app.extensions import db  # noqa: E402
from app.models.entities import Product, ProductCategory  # noqa: E402
from sqlalchemy import func, select, update  # noqa: E402

# 保留分类 ← 被合并的重复分类
MERGE_GROUPS: list[tuple[str, list[str]]] = [
    ("手表", ["腕表", "女士腕表"]),
    ("箱包", ["包"]),
    ("钱包", ["钱夹"]),
    ("腰包", ["腰包胸包"]),
    ("耳环耳饰", ["耳环", "耳钉"]),
    ("手镯手链", ["手镯", "手链"]),
    ("眼镜墨镜", ["墨镜"]),
    ("首饰", ["饰品"]),
    ("鞋服", ["鞋"]),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="合并重复的商品分类")
    parser.add_argument("--dry-run", action="store_true", help="只打印影响面，不写库")
    args = parser.parse_args()

    with app.app_context():
        by_name = {
            c.name: c
            for c in db.session.scalars(select(ProductCategory)).all()
        }
        missing = [
            name
            for keep, dups in MERGE_GROUPS
            for name in [keep, *dups]
            if name not in by_name
        ]
        if missing:
            print("以下分类不存在，终止：", "、".join(missing))
            return 1

        total_moved = 0
        total_deleted = 0
        for keep_name, dup_names in MERGE_GROUPS:
            keep = by_name[keep_name]
            dup_ids = [by_name[name].id for name in dup_names]
            moved = db.session.scalar(
                select(func.count(Product.id)).where(Product.category_id.in_(dup_ids))
            ) or 0
            children = db.session.scalar(
                select(func.count(ProductCategory.id)).where(
                    ProductCategory.parent_id.in_(dup_ids)
                )
            ) or 0
            dup_products = {
                row[0]: row[1]
                for row in db.session.execute(
                    select(ProductCategory.id, func.count(Product.id))
                    .outerjoin(Product, Product.category_id == ProductCategory.id)
                    .where(ProductCategory.id.in_(dup_ids))
                    .group_by(ProductCategory.id)
                ).all()
            }
            detail = "、".join(
                f"{name}({dup_products.get(by_name[name].id, 0)} 个商品)"
                for name in dup_names
            )
            print(
                f"{keep_name}(id={keep.id}) ← {detail}；"
                f"重挂商品 {moved} 个、子分类 {children} 个"
            )
            total_moved += moved
            total_deleted += len(dup_ids)
            if args.dry_run:
                continue
            db.session.execute(
                update(Product)
                .where(Product.category_id.in_(dup_ids))
                .values(category_id=keep.id)
            )
            db.session.execute(
                update(ProductCategory)
                .where(ProductCategory.parent_id.in_(dup_ids))
                .values(parent_id=keep.id)
            )
            db.session.execute(
                ProductCategory.__table__.delete().where(
                    ProductCategory.id.in_(dup_ids)
                )
            )

        if not args.dry_run:
            db.session.commit()
        remaining = db.session.scalar(select(func.count(ProductCategory.id))) or 0
        action = "将删除" if args.dry_run else "已删除"
        print(
            f"\n完成：{action} {total_deleted} 个重复分类，重挂商品 {total_moved} 个；"
            f"当前分类总数 {remaining - (total_deleted if args.dry_run else 0) if args.dry_run else remaining}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
