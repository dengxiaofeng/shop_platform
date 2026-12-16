"""Cache public platform catalog covers and attach them to imported products.

Re-running skips products that already have a primary image. Failed downloads
are reported so the command can be retried without duplicating images.
"""
from __future__ import annotations

import argparse
import hashlib
import io
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import yaml
from PIL import Image

from sync_django_luxury_products import target_connection

MIME = {"JPEG": ("image/jpeg", ".jpg"), "PNG": ("image/png", ".png"), "WEBP": ("image/webp", ".webp")}
HOSTS = {"share": {"img.goshare2.com"}, "plums": {"imgcdn.aplum.com"},
         "zgyp": {"file.jiuzhuan.online", "f.sheshouduo.cn"},
         "huimai": {"qiniu.huimaihuishou.com"}, "eco": {"assets.ecoauc.com"}}


def download(row: dict) -> tuple[dict, bytes, str, str, int, int]:
    url = row["cover_url"]
    parsed = urlparse(url)
    platform = row["source_ref"].split(":")[1]
    if parsed.scheme != "https" or parsed.hostname not in HOSTS[platform]:
        raise ValueError(f"Unexpected cover host for product {row['id']}")
    request = Request(url, headers={"User-Agent": "shop-platform-share-import/1.0"})
    with urlopen(request, timeout=20) as response:
        data = response.read(8_000_001)
    if not data or len(data) > 8_000_000:
        raise ValueError(f"Invalid image size for product {row['id']}")
    with Image.open(io.BytesIO(data)) as image:
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in MIME:
            raise ValueError(f"Unsupported image format for product {row['id']}")
        mime, extension = MIME[image.format]
        width, height = image.size
    return row, data, mime, extension, width, height


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-config", required=True, type=Path)
    parser.add_argument("--media-root", type=Path, default=Path(__file__).resolve().parents[1] / "media" / "product-images")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    config = yaml.safe_load(args.target_config.read_text(encoding="utf-8"))["database"]
    target = target_connection(config)
    try:
        with target.cursor() as cursor:
            cursor.execute("""
                SELECT p.id, p.source_ref, JSON_UNQUOTE(JSON_EXTRACT(p.attributes, '$.cover_url')) AS cover_url
                FROM ssj_products p LEFT JOIN ssj_product_images i ON i.product_id = p.id AND i.is_primary = 1
                WHERE (p.source_ref LIKE 'django_luxury:share:%'
                    OR p.source_ref LIKE 'django_luxury:plums:%'
                    OR p.source_ref LIKE 'django_luxury:zgyp:%'
                    OR p.source_ref LIKE 'django_luxury:huimai:%'
                    OR p.source_ref LIKE 'django_luxury:eco:%') AND i.id IS NULL
                ORDER BY p.id
            """)
            rows = cursor.fetchall()
        saved = 0
        failed = []
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 16))) as pool:
            futures = {pool.submit(download, row): row for row in rows}
            for future in as_completed(futures):
                row = futures[future]
                try:
                    _, data, mime, extension, width, height = future.result()
                    digest = hashlib.sha256(data).hexdigest()
                    platform = row["source_ref"].split(":")[1]
                    key = f"{platform}/{digest}{extension}"
                    destination = args.media_root / key
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if not destination.exists():
                        destination.write_bytes(data)
                    with target.cursor() as cursor:
                        cursor.execute("SELECT id FROM ssj_product_images WHERE product_id = %s AND is_primary = 1", (row["id"],))
                        if cursor.fetchone():
                            continue
                        cursor.execute("""
                            INSERT INTO ssj_product_images
                              (product_id, object_key, sha256, mime_type, width, height, size_bytes, image_role, sort_order, is_primary)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, 'detail', 0, 1)
                        """, (row["id"], key, digest, mime, width, height, len(data)))
                    target.commit()
                    saved += 1
                except Exception as error:
                    target.rollback()
                    failed.append((row["id"], str(error)))
        print({"missing_before": len(rows), "saved": saved, "failed": len(failed)})
        for product_id, reason in failed[:20]:
            print(f"FAILED {product_id}: {reason}")
        if failed:
            raise SystemExit(1)
    finally:
        target.close()


if __name__ == "__main__":
    main()
