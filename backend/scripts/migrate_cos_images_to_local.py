"""把 COS 上的历史商品图片迁移回本地磁盘。

切到本地存储（product_media.driver=local）后，新图片直接写入
backend/media/product-images，生产由站点 nginx 直接 alias 该目录公开访问。
本脚本遍历 product_images.object_key 为 cos: 前缀的记录：下载 COS 对象到
本地 media 目录，并把 object_key 改写为本地键（去掉 cos: 前缀）。

COS 账号欠费/停服（HTTP 451）时下载会全部失败，待恢复后重跑即可；
已有本地副本的记录不受影响，会直接改写 object_key。

用法（在 backend 目录）：
    .venv/bin/python scripts/migrate_cos_images_to_local.py --dry-run
    .venv/bin/python scripts/migrate_cos_images_to_local.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from wsgi import app  # noqa: E402

from app.services.product_media_storage import sync_cos_product_images_to_local  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="把 COS 历史商品图片迁移回本地磁盘")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不下载也不写库")
    args = parser.parse_args()

    with app.app_context():
        stats = sync_cos_product_images_to_local(dry_run=args.dry_run)
    print(json.dumps(stats, ensure_ascii=False))
    if stats["failed"]:
        print("存在下载失败（COS 451/停服时属预期），待 COS 恢复后重跑本脚本。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
