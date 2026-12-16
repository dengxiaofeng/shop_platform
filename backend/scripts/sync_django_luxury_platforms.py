"""Import the four remaining django_luxury platform catalogs.

The source connection is read-only. A verify run inserts then rolls back;
an apply run is idempotent and does not modify previously imported products.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from sync_django_luxury_products import source_connection, source_settings, target_connection, upsert_brand
from sync_django_luxury_share import category_id

PLATFORMS = ("plums", "zgyp", "huimai", "eco")
STATUS = {"selling": "available", "sold": "sold", "offline": "archived", "unknown": "available"}


def json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def product_number(platform: str, item_id: str) -> str:
    number = f"{platform.upper()}-{item_id}"
    return number if len(number) <= 64 else f"{platform.upper()}-{hashlib.sha256(item_id.encode()).hexdigest()[:40]}"


def read_source(connection) -> dict[str, list[dict]]:
    result = {}
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("START TRANSACTION")
        for platform in PLATFORMS:
            cursor.execute(f"SELECT * FROM platform_manage_{platform}_product ORDER BY id")
            rows = cursor.fetchall()
            seen = set()
            for row in rows:
                number = product_number(platform, row["platform_item_id"] or "")
                if not row["platform_item_id"] or number in seen or not row["title"] or len(row["title"]) > 255:
                    raise ValueError(f"Invalid {platform} row {row['id']}")
                if row["normalized_status"] not in STATUS:
                    raise ValueError(f"Unknown {platform} status {row['normalized_status']}")
                seen.add(number)
            result[platform] = rows
    connection.rollback()
    return result


def price_for(platform: str, row: dict) -> Decimal:
    value = row.get("price_cny") if platform == "eco" else row.get("retain_price") if platform == "zgyp" else row.get("price")
    value = Decimal(value or 0)
    if value < 0:
        raise ValueError(f"Negative price at {platform} {row['id']}")
    return value


def import_all(connection, source: dict[str, list[dict]], apply: bool, verify: bool) -> dict:
    report = {}
    with connection.cursor() as cursor:
        cursor.execute("START TRANSACTION")
        for platform, rows in source.items():
            added = skipped = 0
            for row in rows:
                number = product_number(platform, row["platform_item_id"])
                ref = f"django_luxury:{platform}:{row['id']}"
                cursor.execute("SELECT id, source_ref FROM ssj_products WHERE product_no = %s OR source_ref = %s", (number, ref))
                existing = cursor.fetchone()
                if existing:
                    if existing["source_ref"] != ref:
                        raise ValueError(f"Product number collision: {number}")
                    skipped += 1
                    continue
                added += 1
                if not (apply or verify):
                    continue
                brand = upsert_brand(cursor, row.get("brand_name"))
                category = category_id(cursor, row.get("category_name") or "")
                condition = (row.get("degree_name") or "").strip()
                lifecycle = STATUS[row["normalized_status"]]
                attributes = {"origin": "django_luxury_platform", "external_catalog": True,
                              "platform": platform, "origin_id": row["id"],
                              "platform_item_id": row["platform_item_id"],
                              "platform_status": row["normalized_status"],
                              "cover_url": row.get("cover_url"),
                              "source_record": {key: json_value(value) for key, value in row.items()}}
                cursor.execute("""
                    INSERT INTO ssj_products
                      (product_no, title, brand_id, category_id, series, condition_grade,
                       review_status, lifecycle_status, attributes, source_type, source_ref, archived_at)
                    VALUES (%s, %s, %s, %s, %s, %s, 'draft', %s, %s, 'collection', %s, %s)
                """, (number, row["title"], brand, category, row.get("series_name"),
                      condition if len(condition) <= 32 else None, lifecycle,
                      json.dumps(attributes, ensure_ascii=False), ref,
                      row.get("off_shelf_at") or row.get("updated_at") if lifecycle == "archived" else None))
                cursor.execute("""
                    INSERT INTO ssj_product_skus (product_id, sku_code, cost_price, sale_price, currency, status)
                    VALUES (%s, %s, 0, %s, 'CNY', 'active')
                """, (cursor.lastrowid, number, price_for(platform, row)))
            report[platform] = {"source": len(rows), "new": added, "already_present": skipped}
        if apply:
            connection.commit()
        else:
            connection.rollback()
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-env", required=True, type=Path)
    parser.add_argument("--target-config", required=True, type=Path)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.verify and args.apply:
        parser.error("Choose one of --verify and --apply")
    source = source_connection(source_settings(args.source_env))
    try:
        rows = read_source(source)
    finally:
        source.close()
    target = target_connection(yaml.safe_load(args.target_config.read_text(encoding="utf-8"))["database"])
    try:
        report = import_all(target, rows, args.apply, args.verify)
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
    print("APPLIED" if args.apply else "VERIFIED AND ROLLED BACK" if args.verify else "DRY RUN", report)


if __name__ == "__main__":
    main()
