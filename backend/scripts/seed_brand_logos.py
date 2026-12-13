"""为品牌字典自动补全真实 Logo。

数据源优先级：
1. https://logo.uplead.com/{domain}   约 128px 品牌图
2. https://favicon.im/{domain}        32px 站点图标兜底

品牌名按「拉丁字母归一化 → 中文别名」两段解析映射到官网域名；
同一品牌的多种写法（含中文别名、错拼）共用一份域名表。

用法（在 backend 目录）：
    .venv/bin/python scripts/seed_brand_logos.py --dry-run
    .venv/bin/python scripts/seed_brand_logos.py
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from wsgi import app  # noqa: E402

from app.extensions import db  # noqa: E402
from app.models.entities import ProductBrand  # noqa: E402
from app.services import brand_media  # noqa: E402
from sqlalchemy import select  # noqa: E402

# 拉丁归一化键 → 官网域名
DOMAINS: dict[str, str] = {
    "chanel": "chanel.com",
    "louisvuitton": "louisvuitton.com",
    "louisvuittonlv": "louisvuitton.com",
    "lv": "louisvuitton.com",
    "prada": "prada.com",
    "hermes": "hermes.com",
    "dior": "dior.com",
    "gucci": "gucci.com",
    "balenciaga": "balenciaga.com",
    "celine": "celine.com",
    "vancleefarpels": "vancleefarpels.com",
    "vca": "vancleefarpels.com",
    "mcm": "mcmworldwide.com",
    "miumiu": "miumiu.com",
    "givenchy": "givenchy.com",
    "coach": "coach.com",
    "burberry": "burberry.com",
    "bluelabelburberry": "burberry.com",
    "burberrylondon": "burberry.com",
    "burberrybluelabel": "burberry.com",
    "bottegaveneta": "bottegaveneta.com",
    "bv": "bottegaveneta.com",
    "salvatoreferragamo": "ferragamo.com",
    "ferragamo": "ferragamo.com",
    "valentino": "valentino.com",
    "michaelkors": "michaelkors.com",
    "michaelkorsmk": "michaelkors.com",
    "michaelmichaelkors": "michaelkors.com",
    "alexanderwang": "alexanderwang.com",
    "tiffany": "tiffany.com",
    "tiffanyco": "tiffany.com",
    "jimmychoo": "jimmychoo.com",
    "bally": "bally.com",
    "chloe": "chloe.com",
    "bvlgari": "bulgari.com",
    "bulgari": "bulgari.com",
    "versace": "versace.com",
    "vasace": "versace.com",
    "marni": "marni.com",
    "fendi": "fendi.com",
    "delvaux": "delvaux.com",
    "tomford": "tomford.com",
    "loewe": "loewe.com",
    "tods": "tods.com",
    "saintlaurent": "ysl.com",
    "saintlaurentparisysl": "ysl.com",
    "yvessaintlaurent": "ysl.com",
    "ysl": "ysl.com",
    "maxmara": "maxmara.com",
    "alexandermcqueen": "alexandermcqueen.com",
    "dolcegabbana": "dolcegabbana.com",
    "moynat": "moynat.com",
    "ganni": "ganni.com",
    "calvinklein": "calvinklein.com",
    "mido": "mido.com",
    "omega": "omegawatches.com",
    "byfar": "byfar.com",
    "daks": "daks.com",
    "longines": "longines.com",
    "tissot": "tissotwatches.com",
    "maje": "maje.com",
    "ecco": "ecco.com",
    "longchamp": "longchamp.com",
    "fila": "fila.com",
    "titoni": "titoni.com",
    "tudor": "tudorwatch.com",
    "moussy": "moussy.com",
    "jaegerlecoultre": "jaeger-lecoultre.com",
    "emporioarmani": "armani.com",
    "sandro": "sandro-paris.com",
    "thekooples": "thekooples.com",
    "toryburch": "toryburch.com",
    "katespade": "katespade.com",
    "furla": "furla.com",
    "ports": "ports-intl.com",
    "chopard": "chopard.com",
    "viviennewestwood": "viviennewestwood.com",
    "cartier": "cartier.com",
    "chaume": "chaumet.com",
    "debeers": "debeers.com",
    "goyard": "goyard.com",
    "valextra": "valextra.com",
    "montblanc": "montblanc.com",
    "pandora": "pandora.net",
    "mikimoto": "mikimoto.com",
    "isseymiyake": "isseymiyake.com",
    "rogervivier": "rogervivier.com",
    "christianlouboutin": "christianlouboutin.com",
    "rolex": "rolex.com",
    # 运动 / 潮牌
    "adidas": "adidas.com",
    "adidasoriginals": "adidas.com",
    "nike": "nike.com",
    "jordanbrand": "jordan.com",
    "jordan": "jordan.com",
    "reebok": "reebok.com",
    "puma": "puma.com",
    "y3": "y-3.com",
    "vans": "vans.com",
    "converse": "converse.com",
    "lining": "lining.com",
    "underarmour": "underarmour.com",
    "newbalance": "newbalance.com",
    "timberland": "timberland.com",
    "asics": "asics.com",
    "anta": "anta.com",
    "offwhite": "off---white.com",
    "kenzo": "kenzo.com",
    "rickowens": "rickowens.eu",
    "onitsukatiger": "onitsukatiger.com",
    "veja": "veja-store.com",
    "goldengoose": "goldengoose.com",
    "champion": "champion.com",
    "thombrowne": "thombrowne.com",
    "peak": "peaksport.com",
    "skechers": "skechers.com",
    "excelsior": "excelsior.co.kr",
    "saucony": "saucony.com",
    "drmartens": "drmartens.com",
    "pony": "ponyshoes.com",
    "mizuno": "mizuno.com",
    "361": "361sport.com",
    "columbia": "columbia.com",
    "ugg": "ugg.com",
    "xtep": "xtep.com",
    "bape": "bape.com",
    "erke": "erke.com",
    "suicoke": "suicoke.com",
    "kappa": "kappa.com",
    "fearofgod": "fearofgod.com",
    "crocs": "crocs.com",
    "salomon": "salomon.com",
    # 时装 / 配饰
    "moncler": "moncler.com",
    "acnestudios": "acnestudios.com",
    "moschino": "moschino.com",
    "canadagoose": "canadagoose.com",
    "mlb": "mlb.com",
    "xvessel": "xvessel.com",
    "miharayasuhiro": "miharayasuhiro.jp",
    "maisonmargiela": "maisonmargiela.com",
    "mrmrs": "mrandmrsitaly.com",
    "philippplein": "philipp-plein.com",
    "marcjacobs": "marcjacobs.com",
    "boyy": "boyy.com",
    "stuartweitzman": "stuartweitzman.com",
    "cat": "catfootwear.com",
    "guidi": "guidi.com",
    "stellamccartney": "stellamccartney.com",
    "chromehearts": "chromehearts.com",
    "armani": "armani.com",
    "commonprojects": "commonprojects.com",
    "dunhill": "dunhill.com",
    "stdupont": "st-dupont.com",
    "robertocavalli": "robertocavalli.com",
    # 腕表
    "alangesoehne": "alange-soehne.com",
    "breitling": "breitling.com",
    "iwc": "iwc.com",
    "breguet": "breguet.com",
    "blancpain": "blancpain.com",
    "vacheronconstantin": "vacheron-constantin.com",
    "panerai": "panerai.com",
    "hamilton": "hamiltonwatch.com",
    "audemarspiguet": "audemarspiguet.com",
    "patekphilippe": "patek.com",
    "tagheuer": "tagheuer.com",
    "zenith": "zenith-watches.com",
    "glashutteoriginal": "glashuette-original.com",
    "mauricelacroix": "mauricelacroix.com",
    "corum": "corum-watches.com",
    "hublot": "hublot.com",
    "ulyssenardin": "ulysse-nardin.com",
    "franckmuller": "franckmuller.com",
    "rogerdubuis": "rogerdubuis.com",
    "girardperregaux": "girard-perregaux.com",
    "richardmille": "richardmille.com",
    "carlfbucherer": "carl-f-bucherer.com",
    "jaquetedroz": "jaquet-droz.com",
    "parmigiani": "parmigiani.com",
    # 珠宝 / 眼镜 / 其他
    "apmmonaco": "apm.mc",
    "chowtaifook": "chowtaifook.com",
    "chj": "chj-jewelry.com",
    "rayban": "ray-ban.com",
    "qeelin": "qeelin.com",
    "fred": "fred.com",
    "piaget": "piaget.com",
    "tasaki": "tasaki.co.jp",
    "damiani": "damiani.com",
    "goros": "goros.com",
    "trifari": "trifari.com",
    "monet": "monetjewelry.com",
    "joanrivers": "joanrivers.com",
    "kennethjaylane": "kennethjaylane.com",
    "sarahcoventry": "sarahcoventry.com",
    "kjlkennethjaylane": "kennethjaylane.com",
    "equalizer": "equalizer.com.cn",
    "ido": "ido520.com",
    "avon": "avon.com",
    "zeiss": "zeiss.com",
}

# 纯中文名 → 域名（含常见错拼）
CN_DOMAINS: dict[str, str] = {
    "路易威顿": "louisvuitton.com",
    "路易威登": "louisvuitton.com",
    "赛琳": "celine.com",
    "香奈儿": "chanel.com",
    "古琦": "gucci.com",
    "古驰": "gucci.com",
    "缪缪": "miumiu.com",
    "罗意威": "loewe.com",
    "葆蝶家": "bottegaveneta.com",
    "爱马仕": "hermes.com",
    "普拉达": "prada.com",
    "克洛伊": "chloe.com",
    "巴黎世家": "balenciaga.com",
    "戈雅": "goyard.com",
    "蒂芙尼": "tiffany.com",
    "范思哲": "versace.com",
    "巴宝利": "burberry.com",
    "博柏利": "burberry.com",
    "圣罗兰": "ysl.com",
    "菲拉格莫": "ferragamo.com",
    "迪奥": "dior.com",
    "芬蒂": "fendi.com",
    "芬迪": "fendi.com",
    "劳力士": "rolex.com",
    "宝格丽": "bulgari.com",
    "卡地亚": "cartier.com",
    "万宝龙": "montblanc.com",
    "欧米茄": "omegawatches.com",
    "潘多拉": "pandora.net",
    "美度": "midowatches.com",
    "天梭": "tissotwatches.com",
    "帝舵": "tudorwatch.com",
    "梵克雅宝": "vancleefarpels.com",
    "华伦天奴": "valentino.com",
    "汤丽柏琦": "toryburch.com",
    "三宅一生": "isseymiyake.com",
    "罗杰维维亚": "rogervivier.com",
    "吉米周": "jimmychoo.com",
    "麦丝玛拉": "maxmara.com",
    "亚历山大王": "alexanderwang.com",
    "杜嘉班纳": "dolcegabbana.com",
    "托德斯": "tods.com",
    "鲁布托": "christianlouboutin.com",
    "思琳": "celine.com",
    "蔻依": "chloe.com",
    "朗格": "alange-soehne.com",
    "百年灵": "breitling.com",
    "宝玑": "breguet.com",
    "沛纳海": "panerai.com",
    "格拉苏蒂": "glashuette-original.com",
    "艾美": "mauricelacroix.com",
    "昆仑": "corum-watches.com",
    "周大福": "chowtaifook.com",
    "潮宏基": "chj-jewelry.com",
    "雷朋": "ray-ban.com",
    "雅典": "ulysse-nardin.com",
    "罗杰杜彼": "rogerdubuis.com",
    "理查德米勒": "richardmille.com",
    "宝齐莱": "carl-f-bucherer.com",
    "卡沃利": "robertocavalli.com",
    "雅克德罗": "jaquet-droz.com",
    "帕玛强尼": "parmigiani.com",
    "蔡司": "zeiss.com",
    "都彭": "st-dupont.com",
}

SOURCES = (
    "https://logo.uplead.com/{domain}",
    "https://favicon.im/{domain}",
)
TIMEOUT_SECONDS = 12


def latin_key(name: str) -> str:
    """提取名称中的拉丁字母数字，其余（中文、符号、重音）去掉。"""
    normalized = unicodedata.normalize("NFKD", name)
    stripped = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return "".join(ch for ch in stripped.casefold() if ch.isascii() and ch.isalnum())


def resolve_domain(name: str) -> str | None:
    key = latin_key(name)
    if key and key in DOMAINS:
        return DOMAINS[key]
    # "MCM|MCM" 这类重复写法折叠后再查一次
    half = len(key) // 2
    if half and key[:half] == key[half:] and key[:half] in DOMAINS:
        return DOMAINS[key[:half]]
    for cn, domain in CN_DOMAINS.items():
        if cn in name:
            return domain
    return None


def sniff_image(payload: bytes) -> tuple[str, str] | None:
    """返回 (mime, suffix)；不是受支持的位图返回 None。"""
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None


def png_size(payload: bytes) -> tuple[int, int] | None:
    if len(payload) >= 24 and payload.startswith(b"\x89PNG\r\n\x1a\n"):
        width = int.from_bytes(payload[16:20], "big")
        height = int.from_bytes(payload[20:24], "big")
        return width, height
    return None


def download(url: str, attempts: int = 2) -> bytes | None:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                if response.status == 200:
                    return response.read()
                return None
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 >= attempts:
                return None
    return None


def fetch_logo(domain: str) -> tuple[bytes, str, str, str] | None:
    """按源优先级下载，返回 (payload, mime, suffix, source)。"""
    for template in SOURCES:
        url = template.format(domain=domain)
        payload = download(url)
        if not payload:
            continue
        kind = sniff_image(payload)
        if kind is None and payload.startswith(b"\x00\x00\x01\x00"):
            converted = convert_ico(payload)
            if converted is not None:
                return converted[0], converted[1], ".png", url
            continue
        if kind is None:
            continue
        mime, suffix = kind
        return payload, mime, suffix, url
    return None


def convert_ico(payload: bytes) -> tuple[bytes, str] | None:
    """macOS 下用 sips 把 ICO 转成 PNG；其他平台返回 None。"""
    import shutil
    import subprocess
    import tempfile

    sips = shutil.which("sips")
    if sips is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        ico_path = Path(tmp) / "icon.ico"
        png_path = Path(tmp) / "icon.png"
        ico_path.write_bytes(payload)
        result = subprocess.run(
            [sips, "-s", "format", "png", str(ico_path), "--out", str(png_path)],
            capture_output=True,
            timeout=30,
        )
        if result.returncode != 0 or not png_path.is_file():
            return None
        converted = png_path.read_bytes()
    kind = sniff_image(converted)
    if kind is None:
        return None
    return converted, kind[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="为品牌补全真实 Logo")
    parser.add_argument("--dry-run", action="store_true", help="只下载检查，不写库")
    parser.add_argument("--force", action="store_true", help="覆盖已有 Logo")
    args = parser.parse_args()

    with app.app_context():
        brands = db.session.scalars(select(ProductBrand).order_by(ProductBrand.id)).all()
        stats = {"saved": 0, "skipped": 0, "no_domain": 0, "no_image": 0}
        failed: list[str] = []
        for brand in brands:
            if brand.logo_object_key and not args.force:
                stats["skipped"] += 1
                continue
            domain = resolve_domain(brand.name)
            if domain is None:
                stats["no_domain"] += 1
                failed.append(f"{brand.id} {brand.name} → 无域名映射")
                continue
            fetched = fetch_logo(domain)
            if fetched is None:
                stats["no_image"] += 1
                failed.append(f"{brand.id} {brand.name} → {domain} 无可下载图片")
                continue
            payload, mime, suffix, source = fetched
            size = png_size(payload)
            size_text = f"{size[0]}x{size[1]}" if size else f"{len(payload)}B"
            print(f"{brand.id} {brand.name} ← {source} ({size_text})")
            if not args.dry_run:
                brand_media.save_logo(brand, payload, mime, suffix)
            stats["saved"] += 1
        if not args.dry_run:
            db.session.commit()
        print(
            "\n完成：saved={saved} skipped={skipped} no_domain={no_domain} "
            "no_image={no_image}".format(**stats)
        )
        for line in failed:
            print("  ✗", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
