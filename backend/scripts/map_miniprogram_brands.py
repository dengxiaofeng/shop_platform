"""Backfill unique name matches; run with --apply to persist."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import select

from app import create_app
from app.extensions import db
from app.models.entities import Platform, PlatformAccount, ProductBrand
from app.adapters.miniprogram.adapter import MiniProgramOpenClient, _name_variants


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with create_app().app_context():
        account = db.session.scalar(select(PlatformAccount).join(Platform, Platform.id == PlatformAccount.platform_id).where(Platform.code == 'wechat_mp', PlatformAccount.status == 'enabled').order_by(PlatformAccount.id))
        client = MiniProgramOpenClient.from_account(account)
        index = defaultdict(set)
        page = 1
        while True:
            data = client.list_brands(page=page, pageSize=200, enabled='all')
            for row in data['list']:
                for name in (row['name'], row.get('nameEn')):
                    for key in _name_variants(name):
                        index[key].add(str(row['id']))
            if not data.get('hasMore'):
                break
            page += 1
        brands = db.session.scalars(select(ProductBrand).order_by(ProductBrand.id)).all()
        used = {b.miniprogram_brand_id for b in brands if b.miniprogram_brand_id}
        candidates = {}
        for brand in brands:
            if brand.miniprogram_brand_id:
                continue
            matches = set().union(*(index.get(key, set()) for key in _name_variants(brand.name)))
            candidates[brand.id] = matches
        counts = Counter(next(iter(v)) for v in candidates.values() if len(v) == 1)
        mapped, unresolved = [], []
        for brand in brands:
            if brand.miniprogram_brand_id:
                continue
            matches = candidates[brand.id]
            target = next(iter(matches)) if len(matches) == 1 else None
            if target and target not in used and counts[target] == 1:
                mapped.append({'id': brand.id, 'name': brand.name, 'miniprogram_brand_id': target})
                if args.apply:
                    brand.miniprogram_brand_id = target
            else:
                unresolved.append({'id': brand.id, 'name': brand.name, 'candidates': sorted(matches)})
        if args.apply:
            db.session.commit()
            db.session.expire_all()
            for row in mapped:
                assert db.session.get(ProductBrand, row['id']).miniprogram_brand_id == row['miniprogram_brand_id']
        report = {'applied': args.apply, 'total': len(brands), 'mapped_count': len(mapped), 'unresolved_count': len(unresolved), 'mapped': mapped, 'unresolved': unresolved}
        Path('miniprogram-brand-mapping-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
