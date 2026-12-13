"""Apply reviewed mappings to SHOP_PLATFORM_CONFIG's database, matching by name.

PYTHONPATH=. python scripts/apply_brand_mapping_report.py REPORT [--apply]
Defaults to a read-only preview. Existing conflicting mappings abort the run.
"""
import argparse
import json
from pathlib import Path

from sqlalchemy import select

from app import create_app
from app.extensions import db
from app.models.entities import ProductBrand


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    mappings = json.loads(Path(args.report).read_text())['mapped']
    with create_app().app_context():
        query = select(ProductBrand)
        if args.apply:
            query = query.with_for_update()
        brands = db.session.scalars(query).all()
        changes, unchanged, conflicts = [], [], []
        for source in mappings:
            matches = [brand for brand in brands if brand.name == source['name']]
            target = source['miniprogram_brand_id']
            if len(matches) != 1:
                conflicts.append({'name': source['name'], 'reason': '品牌名称不存在或不唯一'})
                continue
            brand = matches[0]
            if brand.miniprogram_brand_id == target:
                unchanged.append(brand.name)
                continue
            if brand.miniprogram_brand_id or any(b.miniprogram_brand_id == target for b in brands):
                conflicts.append({'name': brand.name, 'reason': '已有映射冲突'})
                continue
            changes.append({'id': brand.id, 'name': brand.name, 'before': brand.miniprogram_brand_id, 'after': target})
        print(json.dumps({'changes': changes, 'unchanged': unchanged, 'conflicts': conflicts}, ensure_ascii=False, indent=2))
        if conflicts:
            db.session.rollback()
            raise SystemExit('存在冲突，未写入任何映射')
        if not args.apply:
            db.session.rollback()
            return
        for row in changes:
            db.session.get(ProductBrand, row['id']).miniprogram_brand_id = row['after']
        db.session.commit()
        db.session.expire_all()
        for row in changes:
            assert db.session.get(ProductBrand, row['id']).miniprogram_brand_id == row['after']
        print(f'已写入并验证 {len(changes)} 条，已一致 {len(unchanged)} 条')


if __name__ == '__main__':
    main()
