#!/usr/bin/env python3
"""Фид hoff (партнёрка advcake, YML) → `feeds2/hoff.xml.zip` того же вида, что выгрузки Гдеслона (T-20261214, TG 3157).

Дальше его читает `load3` вместе с остальными. Магазин, регион и сеть — `feed-sources.json` (hoff — только Москва, TG 3160);
адрес фида содержит ключ вебмастера: он секрет, в git его нет — ключ `HOFF_FEED_URL` (`env_keys`, `.memory_bank/_secrets/ACCESS.md`).
Что меняется: `merchant_id` — наш номер магазина, имя раздела — полный путь (по нему `category_map.hoff_role`), крупное фото —
первое из списка; все `picture` остаются в файле. Новый фид пустой или вдвое меньше прежнего — прежний остаётся, код 1.
Запуск: шаг `hoff_feed` в refresh_daily.sh; руками: python hoff_feed.py [готовый.xml]
"""
import json
import os
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from xml.sax.saxutils import escape, quoteattr

import env_keys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(HERE, 'feed-sources.json')
OUT = os.path.join(HERE, 'feeds2', 'hoff.xml.zip')
MIN_OFFERS = 1000      # в фиде 44 596 офферов (14.12); меньше тысячи — не фид
MIN_SHARE = 0.5
URL_KEY = 'HOFF_FEED_URL'
TEGI = ('name', 'description', 'url', 'price', 'oldprice', 'categoryId', 'vendor', 'model')


def source() -> dict:
    with open(SOURCES, encoding='utf-8') as f:
        return json.load(f)['hoff']


def _path(cats: dict, cid: str) -> str:
    out, seen = [], set()
    while cid in cats and cid not in seen:
        seen.add(cid)
        name, cid = cats[cid]
        out.append(name)
    return ' / '.join(reversed(out))


def convert(src: str, out: str, mid: int) -> int:
    """YML hoff → zip с XML. → число офферов в наличии."""
    cats, n, head = {}, 0, False
    date = ''
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf, zf.open('hoff.xml', 'w', force_zip64=True) as w:
        def put(s):
            w.write(s.encode('utf-8'))

        for ev, el in ET.iterparse(src, events=('start', 'end')):
            if ev == 'start':
                if el.tag == 'yml_catalog':
                    date = el.get('date') or ''
                continue
            if el.tag == 'category':
                cats[el.get('id')] = ((el.text or '').strip(), el.get('parentId'))
            if el.tag != 'offer':
                continue
            if not head:
                put(f'<?xml version="1.0" encoding="UTF-8"?>\n<yml_catalog date={quoteattr(date)}><shop><categories>\n')
                for cid in cats:
                    put(f'<category id={quoteattr(cid)}>{escape(_path(cats, cid))}</category>\n')
                put('</categories><offers>\n')
                head = True
            if el.get('available') != 'false' and el.get('id'):
                params = {p.get('name'): p.text for p in el.findall('param') if p.get('name') and p.text}
                # ковёр hoff — «Ширина» и «Длина» на полу: вторую сторону отдаём «Глубиной», правила размеров не трогаем
                if '/ Ковры /' in _path(cats, el.findtext('categoryId')) and 'Глубина' not in params and 'Длина' in params:
                    params['Глубина'] = params['Длина']
                n += 1
                put(f'<offer merchant_id="{mid}" id={quoteattr(el.get("id"))}>')
                for t in TEGI:
                    v = el.findtext(t)
                    if v:
                        put(f'<{t}>{escape(v.strip())}</{t}>')
                pics = [p.text.strip() for p in el.findall('picture') if p.text and p.text.strip()]
                if pics:
                    put(f'<original_picture>{escape(pics[0])}</original_picture>')
                for u in pics:
                    put(f'<picture>{escape(u)}</picture>')
                for k, v in params.items():
                    put(f'<param name={quoteattr(k)}>{escape(v)}</param>')
                put('</offer>\n')
            el.clear()
        if head:
            put('</offers></shop></yml_catalog>\n')
    return n


def count(zip_path: str) -> int:
    try:
        with zipfile.ZipFile(zip_path) as z, z.open(z.namelist()[0]) as f:
            return sum(line.count(b'<offer ') for line in f)
    except (OSError, zipfile.BadZipFile, IndexError):
        return 0


def replace_if_sane(new: str, out: str, n: int, min_offers: int = MIN_OFFERS) -> str:
    """'' — заменён; иначе причина, прежний файл не тронут."""
    old = count(out)
    if n < min_offers:
        return f'офферов {n} (< {min_offers})'
    if old and n < old * MIN_SHARE:
        return f'офферов {n} против прежних {old}'
    os.replace(new, out)
    return ''


def main(argv: list) -> int:
    s = source()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(OUT)) as tmp:
        src = argv[1] if len(argv) > 1 else os.path.join(tmp, 'hoff.yml')
        if len(argv) <= 1:
            url = env_keys.get(URL_KEY)
            if not url:
                print(f'WARN:hoff_feed: нет ключа {URL_KEY} (см. .memory_bank/_secrets/ACCESS.md); прежний фид оставлен')
                return 1
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'feed-loader/1.0'})
                with urllib.request.urlopen(req, timeout=300) as r, open(src, 'wb') as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
            except (OSError, ValueError) as e:      # в тексте ошибки может быть адрес с ключом — пишем только её вид
                print(f'WARN:hoff_feed: не скачался — {type(e).__name__} {getattr(e, "code", "")}; прежний фид оставлен')
                return 1
        new = os.path.join(tmp, 'new.zip')
        try:
            n = convert(src, new, s['mid'])
        except ET.ParseError as e:
            print(f'WARN:hoff_feed: не XML — {e}; прежний фид оставлен')
            return 1
        why = replace_if_sane(new, OUT, n)
    if why:
        print(f'WARN:hoff_feed: {why}; прежний фид оставлен')
        return 1
    print(f'фид hoff: {n} офферов в наличии, регион {s["region"]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
