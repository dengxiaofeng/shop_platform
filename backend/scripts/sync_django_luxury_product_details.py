"""Copy source platform detail fields into already imported product attributes."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import yaml

from sync_django_luxury_products import source_connection, source_settings, target_connection

PLATFORMS = ("share", "plums", "zgyp", "huimai", "eco")
FIELDS = ("attributes", "condition_description", "flaws", "accessories", "maintenance",
          "inspection_details", "inspected_at", "product_images", "flaw_images", "size_chart")


def clean(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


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
        with source.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("START TRANSACTION")
            details = {}
            for platform in PLATFORMS:
                cursor.execute(f"SELECT * FROM platform_manage_{platform}_product_detail")
                details[platform] = cursor.fetchall()
        source.rollback()
    finally:
        source.close()
    target = target_connection(yaml.safe_load(args.target_config.read_text(encoding="utf-8"))["database"])
    report = {}
    try:
        with target.cursor() as cursor:
            cursor.execute("START TRANSACTION")
            for platform, rows in details.items():
                updated = missing = 0
                for row in rows:
                    source_ref = f"django_luxury:{platform}:{row['product_id']}"
                    cursor.execute("SELECT id, attributes FROM ssj_products WHERE source_ref = %s", (source_ref,))
                    product = cursor.fetchone()
                    if product is None:
                        missing += 1
                        continue
                    attributes = clean(product["attributes"]) or {}
                    source_detail = {key: clean(row[key]) for key in FIELDS if key in row and row[key] is not None}
                    attributes["source_detail"] = source_detail
                    updated += 1
                    if args.apply or args.verify:
                        cursor.execute("UPDATE ssj_products SET attributes = %s WHERE id = %s", (json.dumps(attributes, ensure_ascii=False), product["id"]))
                report[platform] = {"source_details": len(rows), "matched": updated, "missing": missing}
            if args.apply:
                target.commit()
            else:
                target.rollback()
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
    print("APPLIED" if args.apply else "VERIFIED AND ROLLED BACK" if args.verify else "DRY RUN", report)


if __name__ == "__main__":
    main()
