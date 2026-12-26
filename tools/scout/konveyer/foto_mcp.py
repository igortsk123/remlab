"""Фото товара для страницы конвейеров — ОРИГИНАЛ из MCP-сервера каталога в полном размере (владелец TG 5432: «всё брать с MCP-сервера»).

Оригинал — адрес картинки без преобразований (`…/img/v1/<метка>.png`): любые `rs:fit:…` уменьшают. Какой кадр: тот же, что главный в каталоге (метка `image_url_hd`),
иначе главный из MCP (`image`), иначе первый из `images`. Магазин без MCP (`rules/views-gate.json` `mcp_shops`) — фото `image_url_hd` из его фида.
Байты кладутся в кэш как есть, без перекодирования; откуда и какого размера — `otkuda.json`. Один товар не скачался — строка в вывод, остальные идут дальше.
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if SCOUT not in sys.path:
    sys.path.insert(0, SCOUT)

URL_MCP = 'https://mcp.divan.ru/mcp'
AGENT = 'remlab-photo-check/1'
REGION = 1
PAUZA = 1.0
KARTINKA = re.compile(r'(https://[^/]+/@wmp-core/img/v1/)(?:[^/]+/)*?([A-Za-z0-9_-]+)\.(?:jpg|jpeg|png|webp)$')
_bylo = [0.0]


def _pauza() -> None:
    zhdat = PAUZA - (time.time() - _bylo[0])
    if zhdat > 0:
        time.sleep(zhdat)
    _bylo[0] = time.time()


def mcp_tovar(slug: str) -> dict:
    telo = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'divan_get_product', 'arguments': {'slug': slug, 'regionId': REGION}}}
    req = urllib.request.Request(URL_MCP, data=json.dumps(telo).encode(),
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'User-Agent': AGENT})
    _pauza()
    with urllib.request.urlopen(req, timeout=60) as r:
        txt = r.read().decode()
    d = json.loads(next((ln[6:] for ln in txt.splitlines() if ln.startswith('data: ')), txt))
    res = d['result']
    if res.get('isError'):
        raise RuntimeError('MCP: ' + res['content'][0]['text'][:150])
    return json.loads(res['content'][0]['text'])


def skachat(url: str) -> bytes:
    _pauza()
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=90) as r:
        return r.read()


def slug_iz(url: str) -> str:
    goto = (urllib.parse.parse_qs(urllib.parse.urlparse(url or '').query).get('goto') or [''])[0]
    return urllib.parse.urlparse(goto or url or '').path.rstrip('/').split('/')[-1]


def adres_originala(tovar: dict, foto_kataloga: str | None) -> str | None:
    """Адрес оригинала главного кадра по ответу MCP: без преобразований."""
    def razbor(u):
        return KARTINKA.match(u or '')

    kadry = [m for m in (razbor(u) for u in tovar.get('images') or []) if m]
    for obrazec in (foto_kataloga, tovar.get('image')):
        m = razbor(obrazec)
        nashli = next((k for k in kadry if m and k.group(2) == m.group(2)), None)
        if nashli:
            return f'{nashli.group(1)}{nashli.group(2)}.png'
    return f'{kadry[0].group(1)}{kadry[0].group(2)}.png' if kadry else None


def adresa_kadrov(tovar: dict, predel: int = 8) -> list:
    """Адреса оригиналов всех кадров MCP по порядку, без повторов (одна метка — один кадр)."""
    out, vidno = [], set()
    for u in tovar.get('images') or []:
        m = KARTINKA.match(u or '')
        if m and m.group(2) not in vidno:
            vidno.add(m.group(2))
            out.append(f'{m.group(1)}{m.group(2)}.png')
    return out[:predel]


def vybrat_kadr(tovar: dict, foto_kataloga: str | None, kachat=skachat, pravila: dict | None = None) -> tuple:
    """Правило владельца Z99 к6-10 (`rules/foto-krupnoe.json`): самый крупный кадр MCP с родной прозрачностью или чистым фоном, длинная сторона не меньше порога.
    → (адрес, байты или None, пояснение). Правило выключено — прежний выбор (`adres_originala`), байты не качаются. Годного кадра нет — прежний выбор + причина
    (`foto_melkoe` / `net_chistogo_kadra` / `net_foto`) в пояснении: дальше решает ворота товара, а не тихая подмена."""
    from PIL import Image

    from . import foto_krupnoe as FK
    from . import klass_foto as KF
    r = pravila or FK.pravila()
    staryj = adres_originala(tovar, foto_kataloga)
    if not r['enabled']:
        return staryj, None, {'pravilo': 'выключено'}
    adresa = adresa_kadrov(tovar)
    skachano, kadry = {}, []
    for i, u in enumerate(adresa):
        try:
            b = kachat(u)
            with Image.open(io.BytesIO(b)) as im:
                im.load()
                kl, pochemu, _ = KF.klass(im, im)
                kadry.append({'i': i, 'size': im.size, 'klass': kl, 'pochemu': pochemu})
            skachano[u] = b
        except Exception as e:  # noqa: BLE001  один кадр не открылся — остальные идут дальше
            print('кадр не прочитан:', u[-40:], repr(e)[:100], flush=True)
    v = FK.vybrat(kadry, r)
    info = {'pravilo': 'крупное фото', 'prichina': v['prichina'], 'tekst': v['tekst'], 'staryj': staryj}
    if v['i'] is None:
        return staryj, skachano.get(staryj), info
    return adresa[v['i']], skachano[adresa[v['i']]], info


def iz_kataloga(nomera: list) -> dict:
    """{номер: (ссылка на товар в магазине, главное фото каталога)} — только чтение базы DEV."""
    import catalog_items as CI

    nomer = "shop_mid::text||':'||external_id"                                     # номер товара проекта — магазин:его ключ, колонки id в таблицах нет
    spisok = ','.join(CI._lit(n) for n in nomera)
    goto = "coalesce(direct_url, replace(replace(replace(substring(url from 'goto=([^&]+)'),'%3A',':'),'%2F','/'),'%3F','?'), url)"
    out = {}
    for tablica, ssylka in (('products', goto), ('room_catalog', 'url')):
        try:
            for r in CI.fetch(f'select {nomer}, {ssylka}, image_url_hd from {tablica} where {nomer} in ({spisok})'):
                out.setdefault(r[0], (r[1], r[2]))
        except RuntimeError as e:
            print('каталог', tablica, 'не читается:', str(e)[:150], flush=True)
    return out


def magaziny_mcp() -> set:
    with open(os.path.join(SCOUT, 'rules', 'views-gate.json'), encoding='utf-8') as f:
        return {str(x) for x in json.load(f)['mcp_shops']}


def klyuch(nomer: str) -> str:
    return nomer.replace(':', '_', 1)


def original(nomer: str, kesh: str) -> str | None:
    """Путь скачанного оригинала или None."""
    est = [p for p in glob.glob(os.path.join(kesh, glob.escape(klyuch(nomer)) + '.*')) if not p.endswith('.tmp')]
    return sorted(est)[0] if est else None


def dokachat(nomera: list, kesh: str, katalog=iz_kataloga, mcp=mcp_tovar, kachat=skachat) -> int:
    """Скачивает оригиналы тех товаров, которых в кэше ещё нет. → сколько скачано."""
    from PIL import Image

    nuzhno = sorted(n for n in set(nomera) if not original(n, kesh))
    if not nuzhno:
        return 0
    os.makedirs(kesh, exist_ok=True)
    stroki, mcp_shops, skolko = katalog(nuzhno), magaziny_mcp(), 0
    jurnal = os.path.join(kesh, 'otkuda.json')
    try:
        with open(jurnal, encoding='utf-8') as f:
            otkuda = json.load(f)
    except (OSError, ValueError):
        otkuda = {}
    for n in nuzhno:
        try:
            if n not in stroki:
                raise LookupError('нет в каталоге')
            ssylka, foto = stroki[n]
            iz_mcp = n.split(':', 1)[0] in mcp_shops
            pravilo, b = {}, None
            if iz_mcp:
                url, b, pravilo = vybrat_kadr(mcp(slug_iz(ssylka)), foto, kachat)
            else:
                url = foto
            if not url:
                raise LookupError('нет адреса фото')
            b = b or kachat(url)
            im = Image.open(io.BytesIO(b))
            im.verify()
            ext = {'PNG': 'png', 'JPEG': 'jpg', 'WEBP': 'webp'}[im.format]
            dst = os.path.join(kesh, f'{klyuch(n)}.{ext}')
            with open(dst + '.tmp', 'wb') as f:
                f.write(b)
            os.replace(dst + '.tmp', dst)
            otkuda[n] = {'url': url, 'istochnik': 'MCP' if iz_mcp else 'фид магазина', 'razmer': list(Image.open(dst).size), 'bajt': len(b), **({'foto_pravilo': pravilo} if pravilo else {})}
            skolko += 1
        except Exception as e:  # noqa: BLE001  один товар не должен ронять страницу
            print('оригинал фото не скачан:', n, repr(e)[:150], flush=True)
    with open(jurnal + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(otkuda, f, ensure_ascii=False, indent=1)
    os.replace(jurnal + '.tmp', jurnal)
    return skolko
