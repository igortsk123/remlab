"""Явные размеры магазина — в копию `products` и в пересчёт отбора Z60 (директор ❓68, 25.12; владелец: подставные не брать, TG 5053).

ЗАЧЕМ. У камина, кашпо и консоли tvoydom в базе стоят размеры «по приору/правдоподобию» (`prior`, `plaus`) — отбор их не берёт. Но у части товаров магазин САМ пишет
число со словом «см» (в названии, описании или на странице товара) и подпись оси: это настоящий размер (`razmer_yavnyj.py`). Здесь такие размеры дописываются в УЖЕ СДЕЛАННУЮ
копию `products_kopiya_1223` (как `kopiya_razmerov.dopisat`: `bylo` пишется один раз, живая `products` не меняется — проверка md5, живую пишет директор после pg_dump), и отбор считается заново по копии.
Торшер не входит (владелец: «см» по правдоподобию не принимаем, ❓66 нет). Консоль tvoydom — правило «большая из Длина/Ширина = ширина, меньшая = глубина» (❓67, `yavnye_razmery_konsoli`).

Чистые функции (`razmery_tovara`, `tekst_stranicy_svoj`, `reshenie`, `svodka`) не знают ни базы, ни сети — их проверяет `tests/test_yavnye_v_kopiyu.py`.
Запуск (pakardev; сухо — только чтение живой таблицы, в копию пишет лишь с --zapisat):
  python -m tools.scout.konveyer.yavnye_v_kopiyu <tipy.json: {"магазин_id": "камин|кашпо|консоль"}> <папка вывода> [--tablica products_kopiya_1223] [--stranicy] [--zapisat]
`--stranicy` — читать страницы tvoydom (не больше 2 запросов в секунду, у кашпо «см» часто только там); без него — только поля из базы."""
from __future__ import annotations

import collections
import html
import json
import re
import sys
import time
import urllib.request

from tools.scout import razmer_yavnyj as RY
from tools.scout.konveyer import kopiya_razmerov as K

TIPY = ('камин', 'кашпо', 'консоль')     # торшер — нет (❓66 нет); остальные виды в этот шаг не входят
OSNOVANIE = 'явный размер магазина: число со словом «см» и подпись оси'
KTO = 'Z60 ❓68'
KOGDA = '2026-12-25'
NASTOYASHCHIE = ('scrape', 'manual')     # уже настоящие — не трогаем


def tekst_stranicy_svoj(razmetka: str) -> str:
    """Только свои поля товара со страницы: title, og:title/description, description, JSON-LD Product (блок «похожие» не берём — у них свои «180 см»)."""
    t = []
    for pat in (r'<title>([^<]*)', r'property="og:title" content="([^"]*)', r'property="og:description" content="([^"]*)', r'name="description" content="([^"]*)'):
        m = re.search(pat, razmetka or '')
        if m:
            t.append(html.unescape(m.group(1)))
    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', razmetka or '', re.S):
        try:
            j = json.loads(m.group(1))
        except ValueError:
            continue
        for o in (j if isinstance(j, list) else [j]):
            if isinstance(o, dict) and o.get('@type') == 'Product':
                t += [str(o.get('name', '')), str(o.get('description', ''))]
    return ' '.join(t)


def razmery_tovara(tip: str, tekst: str, params: dict) -> dict:
    """→ razmer_yavnyj-словарь для вида: консоль — правило max/min, остальные — общее. Вне `TIPY` — пустой (ничего не принимается)."""
    if tip == 'консоль':
        return RY.yavnye_razmery_konsoli(tekst, params)
    if tip in TIPY:
        return RY.yavnye_razmery(tekst, params)
    return {'osi': {}, 'istochnik': {}, 'otkaz': {'tip': f'вид «{tip}» в этот шаг не входит'}, 'polnyj': False}


def reshenie(tip: str, rol: str, ds: str, tekst: str, params: dict) -> tuple:
    """→ ((Ш, Г, В) | None, причина). Не пишем: уже настоящие размеры (scrape/manual), размер не явный, тройка вне правдоподобия роли (`kopiya_razmerov.pravdopodobno`)."""
    if any(s in (ds or '') for s in NASTOYASHCHIE):
        return None, 'уже настоящие размеры (' + ds + ')'
    r = razmery_tovara(tip, tekst, params)
    if not r['polnyj']:
        return None, 'не явный: ' + '; '.join(sorted(set(r['otkaz'].values()))) if r['otkaz'] else 'не явный'
    o = r['osi']
    tro = (o['sh'], o['g'], o['v'])
    if not K.pravdopodobno(rol or tip, *tro):
        return None, 'вне правдоподобия роли ' + (rol or tip)
    return tro, 'явный'


def osnovaniya(nov: dict) -> dict:
    """msid → основание записи (`basis` в `dims_evidence`): у всех здесь — явный размер магазина, а не «карточка Габариты»."""
    return {m: OSNOVANIE for m in nov}


def svodka(itogi: list) -> collections.Counter:
    """itogi — [(tip, msid, тройка|None, причина)] → счётчики «вид: можно записать / не явный / вне правдоподобия / уже настоящие»."""
    c: collections.Counter = collections.Counter()
    for tip, _m, tro, prichina in itogi:
        c[(tip, 'всего')] += 1
        c[(tip, 'записать' if tro else prichina.split(':')[0].split(' (')[0])] += 1
    return c


def _fetch(url: str) -> str:
    time.sleep(0.5)
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'remlab-catalog/1.0 (size-check)'}), timeout=40)
        return r.read().decode('utf-8', 'replace')
    except Exception:
        return ''


def main(argv: list) -> int:
    tipy = json.load(open(argv[0], encoding='utf-8'))
    out = argv[1]
    tab = argv[argv.index('--tablica') + 1] if '--tablica' in argv else K.TABLICA
    if not tab.startswith('products_kopiya_'):      # живая `products` (и любая не-копия) — только директор после pg_dump; даже сухой прогон с таким именем не начинаем
        raise SystemExit('пишем только в копию products_kopiya_*, а не в «' + tab + '»')
    ids = ','.join(K.q(i) for i in tipy)
    rows = {}
    for ln in K.psql("select shop_mid||'_'||external_id, shop_mid, coalesce(article,''), coalesce(dims_source,''), coalesce(cat_role,''), coalesce(url,''), "
                     "regexp_replace(name,'[[:space:]]+',' ','g'), regexp_replace(coalesce(description,''),'[[:space:]]+',' ','g'), coalesce(params::text,'{}'), coalesce(w_cm,0), coalesce(d_cm,0), coalesce(h_cm,0) "
                     f"from products where shop_mid||'_'||external_id in ({ids})").splitlines():
        c = ln.split('\t')
        rows[c[0]] = dict(mid=c[1], art=c[2], ds=c[3], rol=c[4], url=c[5], name=c[6], desc=c[7], params=json.loads(c[8] or '{}'), bylo=(float(c[9]), float(c[10]), float(c[11])))
    if set(rows) != set(tipy):
        raise SystemExit(f'в базе нет {len(set(tipy) - set(rows))} товаров из списка')
    itogi, nov, adresa = [], {}, {}
    for msid, tip in tipy.items():
        r = rows[msid]
        tekst = r['name'] + ' ' + r['desc']
        if '--stranicy' in argv and r['mid'] == '99272' and r['art']:
            tekst += ' ' + tekst_stranicy_svoj(_fetch(f'https://tvoydom.ru/catalog/{r["art"]}/'))
        tro, prichina = reshenie(tip, r['rol'], r['ds'], tekst, r['params'])
        itogi.append((tip, msid, tro, prichina))
        if tro:
            nov[msid], adresa[msid] = tro, r['url']
    st = svodka(itogi)
    lines = ['msid\tвид\tназвание\tбыло Ш×Г×В\tисточник было\tстало Ш×Г×В\tрешение'] + [
        '\t'.join([m, t, rows[m]['name'], '%g×%g×%g' % rows[m]['bylo'], rows[m]['ds'], ('%g×%g×%g' % tro) if tro else '—', p]) for t, m, tro, p in itogi]
    open(f'{out}/yavnye-resheniya.tsv', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    itog = [f'кандидатов {len(tipy)}; можно записать {len(nov)}'] + [f'  {k[0]}: {k[1]} = {v}' for k, v in sorted(st.items())]
    if '--zapisat' in argv and nov:
        n = K.dopisat(nov, adresa, osnovaniya(nov), KTO, tab, KOGDA)
        itog.append(f'записано в копию {tab}: {n}; живая products не менялась (md5 до/после совпал)')
    else:
        itog.append('сухой прогон: в базу ничего не писали')
    open(f'{out}/yavnye-itogi.txt', 'w', encoding='utf-8').write('\n'.join(itog) + '\n')
    print('\n'.join(itog))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
