#!/usr/bin/env python3
"""АДРЕС ТОВАРА divan.ru В MCP (владелец TG 5540, директор 12.12): ссылка из фида устаревает — MCP по старому адресу отвечает «Нет данных о товаре», а товар живёт под новым.

Правило (без номеров товаров):
  1. Старый адрес — последний кусок ссылки фида (`goto`). Отдаёт товар с фото → 'staryj'.
  2. Пуст → поиск по названию после «divan.ru». Кандидат: то же название целиком (цвет и размер входят в название) И тот же вид товара (начало нашего названия).
  3. Размеры подтверждают: у кандидата (`characteristics`) и у нашей карточки общие меры расходятся не больше чем на 1 см. Ровно один кандидат → 'novyj'.
  4. Никого → 'net' (снят с продажи); несколько → 'neodnoznachno'. Похожее название, другой цвет или размер НЕ берём — не угадываем.

`najti()` без сети: вызов MCP передаётся снаружи. CLI: python -m tools.scout.konveyer.mcp_adres --tovary T.json --out R.json  (T: [{id, nazvanie, ssylka, razmery}])
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from urllib.parse import parse_qs, urlparse

from .vhod_mcp import OSI, razmery_iz_mcp

DOPUSK_SM = 1.0
URL = 'https://mcp.divan.ru/mcp'


def slug_iz_ssylki(url: str) -> str:
    u = str(url or '')
    u = (parse_qs(urlparse(u).query).get('goto') or [''])[0] or u
    return urlparse(u).path.rstrip('/').split('/')[-1]


def _slova(s) -> str:
    return ' '.join(re.sub(r'[^0-9a-zа-я/\-]+', ' ', str(s or '').lower().replace('ё', 'е')).split())


def chasti(nazvanie: str) -> tuple[str, str]:
    """«Комод divan.ru Изи 80x91 Оливковый» → ('комод', 'изи 80x91 оливковый'); без «divan.ru» вид пустой."""
    vid, sep, imya = str(nazvanie or '').partition('divan.ru')
    return (_slova(vid), _slova(imya)) if sep else ('', _slova(nazvanie))


def _tovar(call, slug: str) -> dict | None:
    if not slug:
        return None
    p = call('divan_get_product', {'slug': slug, 'regionId': 1}) or {}
    p = p.get('product') or p
    return p if p.get('images') else None


def _razmery_ne_sporyat(nashi: dict | None, p: dict, nazvanie: str = '') -> bool:
    ih = razmery_iz_mcp(p.get('characteristics'), nazvanie)
    return all(abs(float(nashi[x]) - ih[x]) <= DOPUSK_SM for x in OSI if (nashi or {}).get(x) and ih.get(x))


def najti(call, nazvanie: str, ssylka: str, razmery: dict | None = None) -> dict:
    """→ {'sostoyanie': staryj|novyj|net|neodnoznachno, 'slug', 'staryj_slug', 'kandidaty': [slug…]}."""
    staryj = slug_iz_ssylki(ssylka)
    out = {'sostoyanie': 'net', 'slug': '', 'staryj_slug': staryj, 'kandidaty': []}
    if _tovar(call, staryj):
        return {**out, 'sostoyanie': 'staryj', 'slug': staryj}
    vid, imya = chasti(nazvanie)
    if not imya:
        return out
    naideno = (call('divan_search_products', {'query': imya, 'regionId': 1, 'perPage': 50}) or {}).get('products') or []
    godnye = []
    for k in naideno:
        ih_vid = _slova(k.get('type'))
        if _slova(k.get('name')) != imya or (vid and ih_vid and not (vid.startswith(ih_vid) or ih_vid.startswith(vid))):
            continue
        p = _tovar(call, k.get('slug'))
        if p and _razmery_ne_sporyat(razmery, p, nazvanie):
            godnye.append(k['slug'])
    out['kandidaty'] = godnye
    if len(godnye) == 1:
        return {**out, 'sostoyanie': 'novyj', 'slug': godnye[0]}
    return {**out, 'sostoyanie': 'neodnoznachno' if godnye else 'net'}


def klient(pauza: float = 1.0):
    """Живой MCP: не чаще 1 запроса в `pauza` секунд. «Нет данных о товаре» → {} (не сбой); сетевой сбой — исключением, чтобы не записать товар «снятым»."""
    posl = [0.0]

    def call(name: str, args: dict) -> dict:
        time.sleep(max(0.0, pauza - (time.time() - posl[0])))
        posl[0] = time.time()
        body = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'User-Agent': 'photo-check/1'})
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = r.read().decode()
        d = next((json.loads(x[6:]) for x in txt.splitlines() if x.startswith('data: ')), None) or json.loads(txt)
        t = d['result']['content'][0]['text']
        try:
            j = json.loads(t)
        except ValueError:
            raise RuntimeError(f'MCP {name}: не JSON: {t[:120]}') from None
        if j.get('error') and 'нет данных' not in str(j['error']).lower():
            raise RuntimeError(f'MCP {name}: {j["error"]}')
        return {} if j.get('error') else j

    return call


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--tovary', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    with open(a.tovary, encoding='utf-8') as f:
        tovary = json.load(f)
    call = klient()
    res = {t['id']: {**najti(call, t['nazvanie'], t.get('ssylka') or '', t.get('razmery')), 'nazvanie': t['nazvanie']} for t in tovary}
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    s = [r['sostoyanie'] for r in res.values()]
    print(json.dumps({x: s.count(x) for x in ('staryj', 'novyj', 'net', 'neodnoznachno')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
