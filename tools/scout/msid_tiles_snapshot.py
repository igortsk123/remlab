#!/usr/bin/env python3
"""СНИМОК «msid → плитка» для перевыпуска тура там, где каталога нет (Z1703; разбор Z1702 `otchet-m4-plitki-razbor.md`).

Воркер стенда не читает БД каталога (нет docker и доступа к `remlab-devdb`), поэтому `carried_tiles` по `pid` ничего не находит и миниатюры перевыпущенного тура
пусты. Этот скрипт запускают ТАМ, где каталог есть (pakardev): по предметам тура — файл `{msid: "img/<16hex>.jpg"}`; путь к нему воркеру — env `TRIAL_MSID_TILES`
(`trial_bundle.msid_tiles_file`). В снимок попадает плитка, только если её файл уже лежит в папке витрины (`flat215_demo.OUT/img`).

  python3 msid_tiles_snapshot.py --tour-json m4-data.json --out msid-tiles.json [--img-dir <родитель img/>] [--dry]

Только чтение каталога и папки витрины; пишет один файл `--out` (права 644, секретов нет). `--dry` — только счёт."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def tile_name(url: str) -> str:
    """Плитка товара `img/<md5 адреса>.jpg` — как у `demo_img` и `catalog_tiles()`."""
    return 'img/' + hashlib.md5(url.encode()).hexdigest()[:16] + '.jpg'


def snapshot(variants: list, media_of, queue: dict | None, img_dir: str, urls_of) -> tuple[dict, dict]:
    """→ ({msid: плитка}, счёт {'msid': n, 'найдено': n, 'нет_товара': n, 'нет_файла': n}). `media_of(mid, eid)` — запись каталога или None;
    `urls_of(None, media)` — адреса фото по порядку (`trial_bundle.goods_img_urls`); `queue` — очередь картинок {msid: [адреса]}."""
    seen: dict = {}
    for v in variants:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sk = it.get('sku') if isinstance(it, dict) else None
            if isinstance(sk, dict) and sk.get('msid') and not sk.get('img'):
                seen[str(sk['msid'])] = 1
    out: dict = {}
    st = {'msid': len(seen), 'найдено': 0, 'нет_товара': 0, 'нет_файла': 0}
    for m in seen:
        parts = m.split('_', 1)
        media = media_of(*parts) if len(parts) == 2 else None
        urls = list(urls_of(None, media)) if media else []
        urls += [u for u in ((queue or {}).get(m) or []) if u not in urls]
        if not urls:
            st['нет_товара'] += 1
            continue
        for u in urls:
            n = tile_name(u)
            if os.path.isfile(os.path.join(img_dir, n)):
                out[m] = n
                st['найдено'] += 1
                break
        else:
            st['нет_файла'] += 1
    return out, st


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--tour-json', required=True, help='JSON с ключом variants (данные тура)')
    ap.add_argument('--out', required=True)
    ap.add_argument('--img-dir', default=None, help='папка, в которой лежит img/ (родитель плиток; по умолчанию flat215_demo.OUT), а не сама img/')
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args(argv)
    import catalog_media as CM
    import flat215_demo as FD
    import trial_bundle as TB
    CM._load()
    with open(a.tour_json, encoding='utf-8') as f:
        variants = json.load(f).get('variants') or []
    try:
        with open(TB.IMG_QUEUE, encoding='utf-8') as f:
            queue = json.load(f)
    except (OSError, ValueError):
        queue = {}
    out, st = snapshot(variants, CM.media, queue if isinstance(queue, dict) else {}, a.img_dir or os.path.join(FD.OUT, ''), TB.goods_img_urls)
    print('msid_tiles_snapshot:', json.dumps(st, ensure_ascii=False), flush=True)
    if not a.dry:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write('\n')
        print('записано:', a.out, len(out), 'записей', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
