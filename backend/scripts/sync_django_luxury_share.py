"""Import django_luxury Share catalog rows as external-source products.

The source database is read-only. Re-running skips products already matched by
source_ref, and never overwrites owned procurement products.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import yaml

from sync_django_luxury_products import source_connection, source_settings, target_connection, upsert_brand


def product_no(platform_item_id: str) -> str:
    readable = f"SHARE-{platform_item_id}"
    return readable if len(readable) <= 64 else f"SHARE-{hashlib.sha256(platform_item_id.encode()).hexdigest()[:40]}"


def read_rows(connection) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("START TRANSACTION")
        cursor.execute("""
            SELECT p.id, p.platform_item_id, p.title, p.brand_name, p.category_name,
                   p.series_name, p.degree_name, p.cover_url, p.price, p.market_price,
                   p.sold_price, p.settlement_price, p.normalized_status, p.source_status,
                   p.sku, p.store_product_position_text, p.release_date, p.sold_at,
                   p.off_shelf_at, p.updated_at, p.remark, d.condition_description, d.flaws,
                   d.accessories, d.product_images, d.flaw_images, d.attributes AS detail_attributes
            FROM platform_manage_share_product AS p
            LEFT JOIN platform_manage_share_product_detail AS d ON d.product_id = p.id
            ORDER BY p.id
        """)
        rows = cursor.fetchall()
    connection.rollback()
    return rows


def as_json(value):
    if value is None:
        return None
    return json.loads(value) if isinstance(value, str) else value


def validate(rows: list[dict]) -> None:
    seen: set[str] = set()
    for row in rows:
        number = product_no(row["platform_item_id"])
        if not row["platform_item_id"] or number in seen or not row["title"] or len(row["title"]) > 255:
            raise ValueError(f"Invalid Share product at source ID {row['id']}")
        seen.add(number)
        if row["normalized_status"] not in {"selling", "sold", "offline", "unknown"}:
            raise ValueError(f"Unknown status at source ID {row['id']}")
        if row["price"] is not None and row["price"] < 0:
            raise ValueError(f"Negative price at source ID {row['id']}")


def category_id(cursor, name: str) -> int | None:
    name = name.strip()
    if not name:
        return None
    code = "share-" + hashlib.sha256(name.encode()).hexdigest()[:24]
    cursor.execute("SELECT id FROM ssj_product_categories WHERE code = %s", (code,))
    existing = cursor.fetchone()
    if existing:
        return existing["id"]
    cursor.execute("INSERT INTO ssj_product_categories (name, code, status) VALUES (%s, %s, 'enabled')", (name, code))
    return cursor.lastrowid


def import_rows(connection, rows: list[dict], write: bool, apply: bool) -> dict:
    report = {"source": len(rows), "new": 0, "already_present": 0, "selling": 0, "sold": 0, "offline": 0, "unknown": 0, "brands_total": 0, "categories_total": 0}
    with connection.cursor() as cursor:
        cursor.execute("START TRANSACTION")
        for row in rows:
            ref = f"django_luxury:share:{row['id']}"
            number = product_no(row["platform_item_id"])
            cursor.execute("SELECT id, source_ref FROM ssj_products WHERE product_no = %s OR source_ref = %s", (number, ref))
            existing = cursor.fetchone()
            if existing:
                if existing["source_ref"] != ref:
                    raise ValueError(f"Product number collision at Share ID {row['id']}")
                report["already_present"] += 1
                continue
            report["new"] += 1
            report[row["normalized_status"]] += 1
            if not write:
                continue
            brand = upsert_brand(cursor, row["brand_name"])
            category = category_id(cursor, row["category_name"] or "")
            lifecycle = {"selling": "available", "sold": "sold", "offline": "archived", "unknown": "available"}[row["normalized_status"]]
            condition = row["degree_name"] or ""
            attributes = {
                "origin": "django_luxury_share", "external_catalog": True,
                "origin_id": row["id"], "platform_item_id": row["platform_item_id"],
                "platform_sku": row["sku"], "platform_status": row["normalized_status"],
                "source_status": row["source_status"], "cover_url": row["cover_url"],
                "market_price": row["market_price"], "sold_price": row["sold_price"],
                "settlement_price": row["settlement_price"],
                "estimated_settlement_price": row["price"] * 88 // 100 if row["settlement_price"] is None and row["price"] is not None else None,
                "store": row["store_product_position_text"],
                "release_date": row["release_date"].isoformat() if row["release_date"] else None,
                "sold_at": row["sold_at"].isoformat() if row["sold_at"] else None,
                "condition_text": condition, "remark": row["remark"],
                "accessories": as_json(row["accessories"]),
                "detail_attributes": as_json(row["detail_attributes"]),
                "detail_image_urls": as_json(row["product_images"]),
                "flaw_image_urls": as_json(row["flaw_images"]),
            }
            cursor.execute("""
                INSERT INTO ssj_products
                  (product_no, title, brand_id, category_id, series, condition_grade,
                   defects, review_status, lifecycle_status, description, attributes,
                   source_type, source_ref, archived_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'draft', %s, %s, %s, 'collection', %s, %s)
            """, (
                number, row["title"], brand, category, row["series_name"] or None,
                condition if len(condition) <= 32 else None,
                json.dumps(as_json(row["flaws"]), ensure_ascii=False) if row["flaws"] else None,
                lifecycle, row["condition_description"] or None,
                json.dumps(attributes, ensure_ascii=False), ref,
                (row["off_shelf_at"] or row["updated_at"]) if lifecycle == "archived" else None,
            ))
            cursor.execute("""
                INSERT INTO ssj_product_skus (product_id, sku_code, cost_price, sale_price, currency, status)
                VALUES (%s, %s, 0, %s, 'CNY', 'active')
            """, (cursor.lastrowid, number, row["price"] or 0))
        if write:
            cursor.execute("SELECT COUNT(*) AS n FROM ssj_product_brands")
            report["brands_total"] = cursor.fetchone()["n"]
            cursor.execute("SELECT COUNT(*) AS n FROM ssj_product_categories")
            report["categories_total"] = cursor.fetchone()["n"]
        if apply:
            connection.commit()
        else:
            connection.rollback()
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-env", required=True, type=Path)
    parser.add_argument("--target-config", required=True, type=Path)
    parser.add_argument("--verify", action="store_true", help="Execute inserts then roll back")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.verify and args.apply:
        parser.error("Choose one of --verify and --apply")
    source = source_connection(source_settings(args.source_env))
    try:
        rows = read_rows(source)
    finally:
        source.close()
    validate(rows)
    config = yaml.safe_load(args.target_config.read_text(encoding="utf-8"))["database"]
    target = target_connection(config)
    try:
        report = import_rows(target, rows, args.verify or args.apply, args.apply)
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
    print("APPLIED" if args.apply else "VERIFIED AND ROLLED BACK" if args.verify else "DRY RUN", report)


if __name__ == "__main__":
    main()
