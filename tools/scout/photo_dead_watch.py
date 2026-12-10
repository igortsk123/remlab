#!/usr/bin/env python3
"""СТОРОЖ МЁРТВЫХ ФОТО по магазинам (совет 299 п.3(5), T-20261210). Только чтение.

Зачем: 29.11 магазин сменил адреса картинок, 95,7 % его фото умерли и десять дней это никто не видел — упала сборка демо.
Раз в сутки по каждому крупному магазину берётся выборка товаров в наличии (каждый день другая) и проверяется, открывается ли
фото. Доля мёртвых выше порога — строка `DIGEST:!` в сводку. Пороги — `rules/page-photo.json → dead_watch`.
«Не смог проверить» (сеть, 429, 5xx, 403) в долю не входит; если проверить удалось слишком мало — это тоже пишется.

  photo_dead_watch.py
"""
from __future__ import annotations

import sys
import time

import page_photo as PP


def shops_sql(min_products: int) -> str:
    return ("select shop, count(*) from products where in_stock and coalesce(shop,'') <> '' "
            f"group by shop having count(*) >= {int(min_products)} order by shop")


def sample_sql(shop: str, seed: str, n: int) -> str:
    return ("select coalesce(nullif(image_url_hd,''), image_url) from products "
            f"where in_stock and shop = {PP.lit(shop)} and coalesce(nullif(image_url_hd,''), image_url, '') <> '' "
            f"order by md5(external_id || {PP.lit(seed)}) limit {int(n)}")


def check(shop: str, urls: list[str], f: PP.Fetcher, rules: dict) -> dict:
    cfg = rules['dead_watch']
    by = {}
    for u in urls:
        s = PP.probe_image(f, PP.absolute(u).strip(), rules.get('dead_status') or [404, 410])
        by[s] = by.get(s, 0) + 1
    dead = by.get('dead', 0) + by.get('not_picture', 0)
    known = dead + by.get('alive', 0)
    share = dead / known if known else 0.0
    return {'shop': shop, 'sample': len(urls), 'known': known, 'dead': dead, 'share': share,
            'blind': known < min(cfg['min_known'], len(urls)),
            'alarm': known >= min(cfg['min_known'], len(urls)) and known > 0 and share > cfg['max_dead_share']}


def line(r: dict) -> str:
    if r['alarm']:
        return (f"DIGEST:!фото: «{r['shop']}» — мёртвых {r['dead']} из {r['known']} проверенных ({100 * r['share']:.0f} %): "
                'магазин сменил адреса картинок? сборка наборов из его товаров встанет — разбор: page_photo.py')
    if r['blind']:
        return f"DIGEST:фото: «{r['shop']}» — проверить удалось {r['known']} из {r['sample']} (сеть/запрет) — доля мёртвых неизвестна"
    return f"фото «{r['shop']}»: мёртвых {r['dead']} из {r['known']}"


def main() -> int:
    rules = PP.load_rules()
    cfg = rules['dead_watch']
    f = PP.Fetcher(rules, None)   # без кэша: сторожу нужен сегодняшний ответ
    seed = time.strftime('%Y-%m-%d')
    for row in PP.psql(shops_sql(cfg['min_products'])):
        shop = row[0]
        urls = [r[0] for r in PP.psql(sample_sql(shop, seed, cfg['sample'])) if r and r[0]]
        print(line(check(shop, urls, f, rules)), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
