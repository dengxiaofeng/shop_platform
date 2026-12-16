"""Import purchased products from a django_luxury read-only database.

Run without --apply to preview. Existing target product numbers are never overwritten.
"""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path

import pymysql
import yaml


def source_settings(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def source_connection(values: dict[str, str]):
    return pymysql.connect(
        host=values["MYSQL_HOST"], port=int(values.get("MYSQL_PORT") or 3306),
        user=values["MYSQL_USER"], password=values["MYSQL_PASSWORD"],
        database=values["MYSQL_DATABASE"], charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor, autocommit=False,
        connect_timeout=5, read_timeout=20,
    )


def target_connection(values: dict):
    return pymysql.connect(
        host=values["host"], port=int(values.get("port") or 3306),
        user=values["user"], password=values["password"],
        database=values["name"], charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor, autocommit=False,
        connect_timeout=5, read_timeout=20,
    )


def read_products(connection) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("START TRANSACTION")
        cursor.execute("""
            SELECT i.id, i.sku, i.title, b.name AS brand_name, i.status,
                   i.material, i.color, i.size, i.measurements, i.flaws,
                   i.accessories, i.condition_text, i.purchase_price,
                   i.source, i.remark, d.description
            FROM procurement_purchaseitem AS i
            LEFT JOIN procurement_purchasebrand AS b ON b.id = i.brand_id
            LEFT JOIN procurement_purchaseitemdetail AS d ON d.item_id = i.id
            WHERE i.deleted_at IS NULL
            ORDER BY i.id
        """)
        rows = cursor.fetchall()
    connection.rollback()
    return rows


def validate(rows: list[dict]) -> None:
    seen: set[str] = set()
    for row in rows:
        sku = row["sku"]
        if not sku or len(sku) > 64 or sku in seen:
            raise ValueError(f"Invalid or duplicate source SKU at source ID {row['id']}")
        seen.add(sku)
        if not row["title"] or len(row["title"]) > 255:
            raise ValueError(f"Missing or oversized title at source ID {row['id']}")
        if row["purchase_price"] is not None and row["purchase_price"] < 0:
            raise ValueError(f"Negative purchase price at source ID {row['id']}")
        if row["status"] not in {"draft", "purchased", "received", "reserved", "sold", "returned", "cancelled"}:
            raise ValueError(f"Unknown status at source ID {row['id']}")


def upsert_brand(cursor, name: str | None) -> int | None:
    if not name:
        return None
    normalized = name.strip().casefold()
    if not normalized or len(normalized) > 128:
        raise ValueError("Invalid brand name")
    cursor.execute("SELECT id FROM ssj_product_brands WHERE normalized_name = %s", (normalized,))
    existing = cursor.fetchone()
    if existing:
        return existing["id"]
    cursor.execute("INSERT INTO ssj_product_brands (name, normalized_name, status) VALUES (%s, %s, 'enabled')", (name.strip(), normalized))
    return cursor.lastrowid


def import_products(connection, rows: list[dict], apply: bool, verify: bool = False) -> dict[str, int]:
    result = {"source": len(rows), "create": 0, "skip_existing": 0, "brands": 0, "sold": 0, "available": 0}
    with connection.cursor() as cursor:
        cursor.execute("START TRANSACTION")
        for row in rows:
            cursor.execute("SELECT id, source_ref FROM ssj_products WHERE product_no = %s", (row["sku"],))
            existing = cursor.fetchone()
            source_ref = f"django_luxury:procurement_purchaseitem:{row['id']}"
            if existing:
                if existing["source_ref"] != source_ref:
                    raise ValueError(f"Target SKU collision: {row['sku']}")
                result["skip_existing"] += 1
                continue
            result["create"] += 1
            lifecycle = "sold" if row["status"] in {"sold", "reserved"} else "available"
            result[lifecycle] += 1
            if not (apply or verify):
                continue
            brand_name = row["brand_name"]
            brand_id = upsert_brand(cursor, brand_name)
            condition = (row["condition_text"] or "").strip()
            attributes = {
                "origin": "django_luxury", "origin_id": row["id"],
                "origin_status": row["status"], "size": row["size"] or "",
                "measurements": row["measurements"] or "",
                "accessories": row["accessories"] or "",
                "condition_text": condition, "purchase_source": row["source"] or "",
                "remark": row["remark"] or "",
            }
            cursor.execute("""
                INSERT INTO ssj_products
                  (product_no, title, brand_id, color, material, specification,
                   condition_grade, defects, review_status, lifecycle_status,
                   description, attributes, source_ref)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'draft', %s, %s, %s, %s)
            """, (
                row["sku"], row["title"], brand_id,
                (row["color"] or "")[:64] or None,
                (row["material"] or "")[:128] or None,
                (row["size"] or "")[:255] or None,
                condition if len(condition) <= 32 else None,
                row["flaws"] or None, lifecycle, row["description"] or None,
                json.dumps(attributes, ensure_ascii=False), source_ref,
            ))
            product_id = cursor.lastrowid
            cursor.execute("""
                INSERT INTO ssj_product_skus (product_id, sku_code, cost_price, sale_price, currency, status)
                VALUES (%s, %s, %s, 0, 'CNY', 'active')
            """, (product_id, row["sku"], row["purchase_price"] or Decimal("0")))
        if apply or verify:
            cursor.execute("SELECT COUNT(*) AS n FROM ssj_product_brands")
            result["brands"] = cursor.fetchone()["n"]
        if apply:
            connection.commit()
        else:
            connection.rollback()
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-env", type=Path, required=True)
    parser.add_argument("--target-config", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--verify", action="store_true", help="执行插入校验后回滚")
    args = parser.parse_args()
    if args.apply and args.verify:
        parser.error("--apply and --verify cannot be used together")
    source = source_connection(source_settings(args.source_env))
    try:
        rows = read_products(source)
    finally:
        source.close()
    validate(rows)
    target = target_connection(yaml.safe_load(args.target_config.read_text(encoding="utf-8"))["database"])
    try:
        result = import_products(target, rows, args.apply, args.verify)
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
    print(("APPLIED" if args.apply else "VERIFIED AND ROLLED BACK" if args.verify else "DRY RUN"), result)


if __name__ == "__main__":
    main()
