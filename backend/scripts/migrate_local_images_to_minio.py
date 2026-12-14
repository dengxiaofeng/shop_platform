"""把本地磁盘上的商品图片迁移到 MinIO。

切到 MinIO 存储（product_media.driver=minio）后，新图片直接上传
MinIO 桶（默认 shop-platform）的 product-images/ 前缀，生产由站点 nginx
把 /media/product-images/ 反代到该桶前缀公开访问。

本脚本遍历 product_images.object_key 为本地键（无 cos:/minio: 前缀）的记录：
把 backend/media/product-images 下的文件上传到 MinIO，并把 object_key 改写为
minio: 前缀。本地文件缺失但 MinIO 已有同键对象时直接改写（重跑幂等）。

用法（在 backend 目录）：
    .venv/bin/python scripts/migrate_local_images_to_minio.py --dry-run
    .venv/bin/python scripts/migrate_local_images_to_minio.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from wsgi import app  # noqa: E402

from app.services.product_media_storage import sync_local_product_images_to_minio  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="把本地商品图片迁移到 MinIO")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不上传也不写库")
    args = parser.parse_args()

    with app.app_context():
        stats = sync_local_product_images_to_minio(dry_run=args.dry_run)
    print(json.dumps(stats, ensure_ascii=False))
    if stats["missing_file"]:
        print("存在本地文件缺失且 MinIO 无同键对象的记录，请检查 media 目录后重跑。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
