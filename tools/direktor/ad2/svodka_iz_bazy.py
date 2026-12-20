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
from nablyudeniya import MASHINY, k5_papka, papka, posl_batch, zadachi  # noqa: E402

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
    k5p = k5_papka(rows)
    k5n = next((posl_nabl(c, z['id'], 'k5_status') for z in zz if papka(z['gde']) == k5p), None)
    if k5n and k5n[0] and k5n[1]:
        vozr = (now - datetime.fromisoformat(k5n[1])).total_seconds() / 3600
        k5 = k5n[0] if vozr <= SVEZHO_CH else \
            f'хода нет с {datetime.fromisoformat(k5n[1]).astimezone(LONDON):%d.%m %H:%M} ({round(vozr)} ч)'   # старое содержимое не выдавать за текущее
    else:
        k5 = 'хода ещё нет'
    k5 = k5 if len(k5) <= 90 else k5[:k5.rfind(' ', 0, 88)] + ' …'
    cyc = c.execute("SELECT snapshot FROM cycles ORDER BY slot_utc DESC LIMIT 1").fetchone()
    src = json.loads(cyc[0])['sources'] if cyc else {}
    chasti, vsego, net = [], 0, False
    for imya, _ in MASHINY:                                 # все машины kto.MASHINY, как в наблюдениях (20.12: было только algor и pakardev)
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


# «кто» говорит, что задача ждёт внешнего (выкладки, пачки, кадров, проверки, владельца) — хода и не должно быть: не ❗, а строка ⏸
# (директор 18.12 14:07: «не прятать: одной строкой ⏸ ждут выкладки/владельца: N (номера)»). Тот же признак — у счётчика ложных ❗.
ZHDYOT = re.compile(r'выклад|в пачке|пачк|в main|жд[её]т|жду|пауз|владел|кадр|проверк|на сайте|приёмк', re.I)
MAKS_STROK = 8          # правило владельца: сводка 5–8 строк одним сообщением (директор 18.12 07:05)
SUT_ZNAKOV = 60


def kratko(sut):
    sut = sut.replace('🔥 ', '').strip()
    return sut if len(sut) <= SUT_ZNAKOV else sut[:sut.rfind(' ', 0, SUT_ZNAKOV - 1)].rstrip(' ,;:—') + ' …'


GOTOVYH_STROK = 3       # завершения с сутью; остальные — номерами одной строкой, чтобы ни одно не пропало в «ещё N»
ESHCHE_GOTOVY = '✅ ещё готовы: '


def gotovye_v_tekste(tekst):
    """Номера задач, чьё завершение названо в тексте сводки: «✅ 53. …» и «✅ ещё готовы: 39, 40» → {'Z53', 'Z39', 'Z40'}."""
    out = set()
    for x in tekst.replace('\\', '').splitlines():
        m = re.match(r'✅ (\d+[а-я]?)\. ', x)
        nom = [m[1]] if m else re.findall(r'\d+[а-я]?', x) if x.startswith(ESHCHE_GOTOVY) else []
        out |= {'Z' + n for n in nom}
    return out


def soobshcheny(c):
    """Завершения, о которых владелец уже знает: список показанных (D04p) и тексты ПОДТВЕРЖДЁННЫХ выпусков (аудит 16 п. 6: 20.12 из 78
    готовых 28 ни разу не были названы в сводке — терялись в «ещё N» и в неотправленных выпусках)."""
    out = {r for (r,) in c.execute("SELECT ref FROM legacy WHERE batch=? AND source='D04p'", (posl_batch(c, 'D04p'),))}
    for (x,) in c.execute("SELECT r.text FROM reports r JOIN deliveries d ON d.report=r.id WHERE d.state='confirmed'"):
        out |= gotovye_v_tekste(x)
    return out


def kratkaya(zz, prezhde, stoit, now, voprosy=(), maks=MAKS_STROK, minimum=5, dop=(), soobshch=None):
    """Короткая сводка (чистая функция). zz — задачи реестра [{id,sut,pr,kto}] (% только отсюда); prezhde — % реестра прошлого обхода
    {Z: %} (None — прошлого нет); soobshch — завершения, уже названные владельцу (None — считать по prezhde); stoit — {Z: часов без хода > SVEZHO_CH}; voprosy — готовые строки ❓ директора (в конце, как есть).
    Порядок: сначала ИЗМЕНИВШЕЕСЯ за обход — ✅ ставшие 100 %, ⏳ «было → стало %» (больший сдвиг выше), 🆕 новые; затем ❗ застрявшие
    (дольше — выше). Шапка + строки + ❓ ≤ maks; не влезло — «ещё N — в /plan». Меньше minimum — добор открытыми по порядку реестра.
    18.12 07:05 (директор): 5–8 строк, % у каждой, ✅ только 100, ❓ в конце, полное — в /plan."""
    otkr = [z['pr'] for z in zz if z['pr'] < 100]
    loc = now.astimezone(LONDON)
    out = [f'*Обход {loc:%H:%M} {DNI[loc.weekday()]} · открыто {len(otkr)}, готовность {round(sum(otkr) / len(otkr)) if otkr else 100} %*']
    po = {z['id']: z for z in zz}
    nom = lambda z: z['id'].lstrip('Zz')                                          # noqa: E731
    izm, zastr = [], []
    if prezhde is not None:
        for z in zz:
            was = prezhde.get(z['id'])
            if z['pr'] == 100:                                                     # ✅ — ниже: по тому, сообщено ли, а не по прошлому обходу
                continue
            if was is None:
                izm.append((2, 0, z['id'], f"🆕 {nom(z)}. {kratko(z['sut'])} — {z['pr']} %"))
            elif z['pr'] != was:
                izm.append((1, -abs(z['pr'] - was), z['id'], f"⏳ {nom(z)}. {kratko(z['sut'])} — {was} → {z['pr']} %"))
    stali = {z['id'] for z in zz if prezhde and z['pr'] == 100 and prezhde.get(z['id'], 0) < 100}   # в т. ч. переоткрытые и снова готовые
    gotovy = [z for z in zz if z['pr'] == 100 and (z['id'] in stali or (soobshch is not None and z['id'] not in soobshch))]
    gotovy.sort(key=lambda z: z['id'] not in stali)                               # свежие — с сутью, прежние несообщённые — номерами
    izm.sort()
    izm = [(0, 0, z['id'], f"✅ {nom(z)}. {kratko(z['sut'])} — 100 %") for z in gotovy[:GOTOVYH_STROK]] + izm
    if len(gotovy) > GOTOVYH_STROK:
        izm.insert(GOTOVYH_STROK, (0, 1, '', ESHCHE_GOTOVY + ', '.join(nom(z) for z in gotovy[GOTOVYH_STROK:])))
    pokazany = {x[2] for x in izm} | {z['id'] for z in gotovy}
    zhdut = []
    for zid, ch in sorted(stoit.items(), key=lambda x: -x[1]):
        z = po.get(zid)
        if z and z['pr'] < 100 and zid not in pokazany:
            if ZHDYOT.search(z.get('kto', '')):
                zhdut.append(nom(z))                                             # ждёт внешнего — в строку ⏸, не ❗
            else:
                zastr.append(f"❗ {nom(z)}. {kratko(z['sut'])} — {z['pr']} % · стоит {round(ch)} ч")
            pokazany.add(zid)
    if zhdut:
        zastr.append(f'⏸ ждут выкладки/владельца: {len(zhdut)} ({", ".join(zhdut)})')
    q = list(dop) + list(voprosy)                                  # dop — строки AD2-5 (❗ сбой шага, 🤖 решений) перед ❓
    mesto = max(0, maks - 1 - len(q))
    stroki = [x[3] for x in izm] + zastr
    if not izm and prezhde is not None:
        stroki = ['за обход без изменений'] + stroki
    if len(gotovy) > 1 and len(stroki) > mesto and mesto - 1 < min(len(gotovy), GOTOVYH_STROK + 1):   # тесно (много ❗/❓) — все готовые одной строкой
        stroki = [ESHCHE_GOTOVY + ', '.join(nom(z) for z in gotovy)] + [x for x in stroki if not x.startswith('✅')]
    if len(stroki) > mesto:
        stroki = stroki[:max(0, mesto - 1)] + [f'… ещё {len(stroki) - max(0, mesto - 1)} — в /plan']
    for z in zz:                                                                  # добор до minimum
        if len(out) + len(stroki) + len(q) >= minimum:
            break
        if z['pr'] < 100 and z['id'] not in pokazany:
            stroki.append(f"⏳ {nom(z)}. {kratko(z['sut'])} — {z['pr']} %")
            pokazany.add(z['id'])
    return out + stroki + q


def kratkaya_iz_bazy(c, now, voprosy=(), md=True):
    """voprosy — готовые строки ❓ директора. Короткая сводка из базы: реестр — последняя версия; прошлый обход — % из предыдущего цикла; застрявшие — ход > SVEZHO_CH."""
    _, rows = zadachi(c)
    zz = [dict(id=z, razdel=f[1], sut=f[2], pr=int(f[3]), kto=f[4], gde=f[6]) for z, f, _ in rows]
    cikly = c.execute('SELECT snapshot,slot_utc FROM cycles ORDER BY slot_utc DESC LIMIT 2').fetchall()
    prezhde = None
    for (rid,) in c.execute("""SELECT d.report FROM deliveries d JOIN history h ON h.subject=d.report AND h.kind='delivered'
                               WHERE d.state='confirmed' ORDER BY h.seq DESC LIMIT 1""").fetchall():   # «было» — из последней ДОШЕДШЕЙ сводки
        p = c.execute('SELECT snapshot FROM cycles WHERE slot_utc=?', (rid.split('/')[1],)).fetchone()
        prezhde = json.loads(p[0]).get('reestr') if p else None
    if prezhde is None and len(cikly) == 2:
        prezhde = json.loads(cikly[1][0]).get('reestr')
    if prezhde is None and len(cikly) == 2:                        # прошлый цикл старый (до 2e703a7e8, без % реестра) —
        b_now = posl_batch(c, 'D03')                                # «прежде» = предыдущая версия реестра (18.12: первый живой
        b_prev = c.execute("""SELECT i.digest FROM imports i WHERE i.rowid < (SELECT rowid FROM imports WHERE digest=?) AND EXISTS
                             (SELECT 1 FROM legacy l WHERE l.batch=i.digest AND l.source='D03') ORDER BY i.rowid DESC LIMIT 1""",
                           (b_now,)).fetchone()                     # выпуск 13:38 вышел без строк «изменилось»)
        if b_prev:
            prezhde = {ref: int(raw.split('\t')[3]) for ref, raw in c.execute(
                "SELECT ref,raw FROM legacy WHERE batch=? AND source='D03' AND ref GLOB 'Z[0-9]*'", (b_prev[0],))}
    stoit = {}
    for z in zz:
        h = posl_nabl(c, z['id'], 'hod_last') if z['pr'] < 100 else None
        if h and h[2] == 'measured':
            ch = (now - datetime.fromisoformat(h[1])).total_seconds() / 3600
            if ch > SVEZHO_CH:
                stoit[z['id']] = ch
    try:                                                           # AD2-5: сводка не падает из-за строк пп. 1–5
        import vosstanovlenie
        dop = vosstanovlenie.stroki_svodki(c, cikly[0][1]) if cikly else []
    except Exception as e:  # noqa: BLE001
        dop = [f'❗ AD2: строки сбоев не собраны ({type(e).__name__})']      # молчать нельзя: так 20.12 потерялся NameError
    t = kratkaya(zz, prezhde, stoit, now, voprosy, dop=dop, soobshch=soobshcheny(c))
    return [esc(x, md) if not (x.startswith('*') and x.endswith('*')) else ('*' + esc(x[1:-1], md) + '*' if md else x) for x in t]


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
