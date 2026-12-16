"""Copy django_luxury purchase images into the shop platform media store.

The source media directory must contain the files referenced by PurchaseImage.file.
Run without --apply to verify paths and image metadata first.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
from pathlib import Path

import pymysql
import yaml
from PIL import Image

from sync_django_luxury_products import source_connection, source_settings, target_connection

MIME = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


def source_file(root: Path, name: str) -> Path:
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Unsafe image path: {name}")
    candidate = root / relative
    if not candidate.is_file() and root.name == "procurement" and relative.parts[0] == "procurement":
        candidate = root.joinpath(*relative.parts[1:])
    candidate = candidate.resolve()
    if not candidate.is_relative_to(root.resolve()) or not candidate.is_file():
        raise FileNotFoundError(name)
    return candidate


def read_image_refs(connection) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("START TRANSACTION")
        cursor.execute("""
            SELECT i.id AS item_id, p.file, p.position, p.id AS image_id
            FROM procurement_purchaseimage AS p
            JOIN procurement_purchaseitem AS i ON i.id = p.item_id
            WHERE i.deleted_at IS NULL
            ORDER BY i.id, p.position, p.id
        """)
        rows = cursor.fetchall()
    connection.rollback()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-env", type=Path, required=True)
    parser.add_argument("--target-config", type=Path, required=True)
    parser.add_argument("--source-media-root", type=Path, required=True)
    parser.add_argument("--target-media-root", type=Path, default=Path(__file__).resolve().parents[1] / "media" / "product-images")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source = source_connection(source_settings(args.source_env))
    try:
        refs = read_image_refs(source)
    finally:
        source.close()
    if not refs:
        raise RuntimeError("Source database contains no purchase images")
    prepared = []
    for ref in refs:
        path = source_file(args.source_media_root, ref["file"])
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with Image.open(path) as image:
            if image.format not in MIME:
                raise ValueError(f"Unsupported image format for source image {ref['image_id']}")
            width, height, image_format = image.width, image.height, image.format
        prepared.append((ref, path, digest, width, height, image_format))
    target = target_connection(yaml.safe_load(args.target_config.read_text(encoding="utf-8"))["database"])
    copied = 0
    skipped = 0
    first_by_item: set[int] = set()
    try:
        with target.cursor() as cursor:
            cursor.execute("START TRANSACTION")
            for ref, path, digest, width, height, image_format in prepared:
                source_ref = f"django_luxury:procurement_purchaseitem:{ref['item_id']}"
                cursor.execute("SELECT id FROM ssj_products WHERE source_ref = %s", (source_ref,))
                product = cursor.fetchone()
                if product is None:
                    raise ValueError(f"Missing target product for source item {ref['item_id']}")
                product_id = product["id"]
                cursor.execute("SELECT id FROM ssj_product_images WHERE product_id = %s AND sha256 = %s", (product_id, digest))
                if cursor.fetchone():
                    skipped += 1
                    continue
                key = f"django-luxury/{digest}{EXT[image_format]}"
                if args.apply:
                    destination = args.target_media_root / key
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if not destination.exists():
                        shutil.copy2(path, destination)
                    is_primary = product_id not in first_by_item
                    cursor.execute("""
                        INSERT INTO ssj_product_images
                          (product_id, object_key, sha256, mime_type, width, height, size_bytes, image_role, sort_order, is_primary)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'detail', %s, %s)
                    """, (product_id, key, digest, MIME[image_format], width, height, path.stat().st_size, ref["position"], is_primary))
                copied += 1
                first_by_item.add(product_id)
            if args.apply:
                target.commit()
            else:
                target.rollback()
    except Exception:
        target.rollback()
        raise
    finally:
        target.close()
    print(("APPLIED" if args.apply else "VERIFIED"), {"source_images": len(refs), "new_images": copied, "already_present": skipped})


if __name__ == "__main__":
    main()
