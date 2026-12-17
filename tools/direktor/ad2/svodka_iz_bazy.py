#!/usr/bin/env python3
"""AD2 · D: СВОДКА ВЛАДЕЛЬЦУ ИЗ БАЗЫ в формате действующей (T-20261217-ai-director-2 D; директор 17.12 22:35:
«сводка из базы = моей без ручных строк»).

Те же правила, что `tools/direktor/bin/svodka-zadachi` (шапка «Обход ЧЧ:ММ день · открыто N, готовность P %», 🎨 к5, 👷 рабочие,
разделы реестра, «⏳/🕓/✅ N. суть — P %», «❗ стоит N ч» при ходе старше 3 ч, ✅ один раз), но каждый факт — из теневой базы:
реестр и «показанные» — legacy последнего импорта, ход и к5 — observations, рабочие — workers, Salad/Clore — источник operations
последнего цикла. Нет факта — «?» (как сводка при недоступной машине), не выдумывается.
`sravnit` — построчно с `svodka-obhoda.md` того же момента: расхождения списком.

    python svodka_iz_bazy.py БАЗА [--seychas ISO] [--md] [--sravnit svodka-obhoda.md]
"""
import argparse
import json
import re
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
from nablyudeniya import K5_PAPKA, papka, posl_batch, zadachi  # noqa: E402

LONDON = ZoneInfo('Europe/London')
SPEC = '_*[]()~`>#+-=|{}.!\\'
SVEZHO_CH = 3
DNI = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс']


def esc(t, md):
    return ''.join('\\' + ch if md and ch in SPEC else ch for ch in t)


def posl_nabl(c, task, metric):
    return c.execute("""SELECT value,observed,status FROM observations WHERE task=? AND metric=? ORDER BY rowid DESC LIMIT 1""",
                     (task, metric)).fetchone()


def sobrat(c, now, md=True):
    batch, rows = zadachi(c)
    bp = posl_batch(c, 'D04p')
    pok = {r for (r,) in c.execute("SELECT ref FROM legacy WHERE batch=? AND source='D04p'", (bp,))}
    zz = [dict(id=z, razdel=f[1], sut=f[2], pr=int(f[3]), kto=f[4], gde=f[6]) for z, f, _ in rows]
    nezakr = [z['pr'] for z in zz if z['pr'] < 100]
    gotov = round(sum(nezakr) / len(nezakr)) if nezakr else 100
    loc = now.astimezone(LONDON)
    z0 = f'Обход {loc:%H:%M} {DNI[loc.weekday()]} · открыто задач {len(nezakr)}, готовность {gotov} %'
    out = [('*' + esc(z0, md) + '*') if md else z0]
    k5 = next((posl_nabl(c, z['id'], 'k5_status') for z in zz if papka(z['gde']) == K5_PAPKA), None)
    k5 = k5[0] if k5 and k5[0] else 'хода ещё нет'
    k5 = k5 if len(k5) <= 90 else k5[:k5.rfind(' ', 0, 88)] + ' …'
    cyc = c.execute("SELECT snapshot FROM cycles ORDER BY slot_utc DESC LIMIT 1").fetchone()
    src = json.loads(cyc[0])['sources'] if cyc else {}
    chasti, vsego, net = [], 0, False
    for imya in ('algor', 'pakardev'):
        n = c.execute("SELECT count(*) FROM workers WHERE node=? AND status<>'offline' AND session GLOB 'рабочий*'", (imya,)).fetchone()[0]
        if f'{imya} ?' in src.get('workers', '') or not cyc:
            net = True
            chasti.append(f'{imya} ?')
            continue
        vsego += n
        if n:
            chasti.append(f'{imya} {n}')
    rab = f'{vsego}+?' if net else vsego
    salad = '?'                                             # Salad не читается без слова директора
    m = re.search(r'Clore заказов (\d+)', src.get('operations', ''))
    clore = m[1] if m else '?'
    out += [esc(f'🎨 к5 · 100 товаров под этажи: {k5}', md),
            esc(f'👷 Рабочих {rab}: {" · ".join(chasti) or "нет"} · 🖥 Salad {salad} машин · Clore {clore}', md)]
    razdely = {}
    for z in zz:
        if z['pr'] >= 100 and z['id'] in pok:
            continue
        razdely.setdefault(z['razdel'], []).append(z)
    for r, spis in razdely.items():
        out.append(('*' + esc(r, md) + '*') if md else r)
        for z in spis:
            znak = '✅' if z['pr'] >= 100 else ('🕓' if z['kto'].startswith('очередь') else '⏳')
            stroka = f"{znak} {z['id'].lstrip('Zz')}. {z['sut']} — {z['pr']} %"
            h = posl_nabl(c, z['id'], 'hod_last') if z['pr'] < 100 else None
            if h and h[2] == 'measured':
                vozrast = (now - datetime.fromisoformat(h[1])).total_seconds() / 3600
                if vozrast > SVEZHO_CH:
                    stroka += f' · ❗ стоит {round(vozrast)} ч'
            out.append(esc(stroka, md))
    return out


def sravnit(nashe, ego):
    """Построчно. → список «строка N: база … | директор …»."""
    bad = []
    for n in range(max(len(nashe), len(ego))):
        a = nashe[n] if n < len(nashe) else '—'
        b = ego[n] if n < len(ego) else '—'
        if a != b:
            bad.append(f'строка {n + 1}: база «{a}» | директор «{b}»')
    return bad


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--seychas'); a.add_argument('--md', action='store_true'); a.add_argument('--sravnit')
    x = a.parse_args(argv)
    now = datetime.fromisoformat(x.seychas) if x.seychas else datetime.now(timezone.utc)
    with s.tx(x.db, True) as c:
        nashe = sobrat(c, now, md=x.md or bool(x.sravnit))
    print('\n'.join(nashe))
    if x.sravnit:
        with open(x.sravnit, encoding='utf-8') as f:
            ego = f.read().rstrip('\n').split('\n')
        bad = sravnit(nashe, ego)
        print(f'\nсверка с {x.sravnit}: ' + ('совпало построчно' if not bad else f'расхождений {len(bad)}'))
        for b in bad:
            print('  ❗ ' + b)
        return 1 if bad else 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
