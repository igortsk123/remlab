#!/usr/bin/env python3
"""Z2533 (p19; п.0 плана Астры `T-20261231-prostoj/astra-1/otvet.md`, §1 и §6): ЗАМЕР ЗАДЕРЖЕК ПРОСТОЯ рабочих окон. Отдельный модуль статистики — выдачу и очередь НЕ меняет, ничего не пишет.

Что считает (по журналу очереди `sobytiya`, снимкам окон `snimki` и кругам пула `pul-zhurnal.jsonl`), для каждого рабочего окна за последние `--chas` часов:
  • ЗАДЕРЖКА = от сдачи/освобождения (`sdana`, `priemka-verdikt`, `osvobozhdena`) до следующего взятия (`vzyata`, `priemka-vzyata`) тем же окном, секунды; последняя сдача окна
    без следующего взятия до конца замера — отдельно («не взяла»), в P50/P95 не входит; считается самая поздняя сдача перед взятием;
  • ИСТОЧНИК выдачи по `tekst` события `vzyata`: «vydacha» — пул; «ruchnaya»/«vruchnuyu…»/прочий текст ведущего — ручная; пусто и ≤ DALSHE_S с после своей сдачи — `sdat --dalshe`;
    пусто иначе — окно само (`vzyat`); приёмка — `priemka-vzyata`. АВТОПИНОК в журнале очереди следа не оставляет — как отдельный источник не отличим (в таблице колонки нет, об этом сноска);
  • «ГОТОВАЯ РАБОТА»: на момент сдачи в очереди была хоть одна готовая (`gotova`/`vozvrashchena`) задача направления окна (направление — из последнего снимка окна; не определено — любая).
    Автор и Фигма НЕ проверяются, поэтому P95 «при готовой» может быть выше, чем у выдачи с этими защитами;
  • ДОЛЯ РАБОТЫ окна — по снимкам обхода: работа = `zanyat` + `fon`; простой = `prostoj`, `dialog`, `vvod`, `mesto`, `hook`, `szhatie`, `sudo` (окно открыто и не работает);
    `zhdet`/неизвестный вид — «простой не измерен»; `zakryt` — окно закрыто (в знаменатель не идёт). Снимок живёт до следующего (не дольше SNIMOK_DT_MAX_S: пропущенные обходы не додумываем);
  • ОСТАНОВКА С АКТИВНОЙ ЗАДАЧЕЙ — окно в простое (`prostoj`), а за ним взятая задача без «жду» или взятая приёмка (по журналу событий на момент снимка); эпизод — подряд идущие такие снимки;
    снимки идут раз в ≈5 мин, поэтому «продолжение ≤90 с» этим журналом можно только опровергнуть (два снимка подряд), но не доказать (§6 Астры: нужен замер каждые 30 с);
  • ПУЛ: выдано / назначено по кругам журнала пула (критерий ≥95 %), дубли, вторые активные, назначения ведущим.
Окна, у которых снимков меньше половины периода (в т.ч. c5: пропадает из части снимков), — отдельной строкой «нет данных», в общую долю НЕ входят (иначе исчезновение окна «улучшало» бы цифру).

Запуск без побочных эффектов (БД открывается `mode=ro` + `query_only`; ничего не создаёт и не пишет; только stdlib):
    python3 -I tools/direktor/zamer_prostoya.py --chas 3
    ssh common@192.168.0.195 python3 -I - --chas 1 < tools/direktor/zamer_prostoya.py        # боевая база лежит на router; скрипт читается со стандартного ввода
  --db ПУТЬ  --zhurnal ПУТЬ  --do UNIX_ВРЕМЯ (конец замера, по умолчанию сейчас)  --json (то же словарём)
Коды: 0 — посчитано; 2 — нет базы очереди (запускать на router или задать --db); 3 — за период нет ни одного события/снимка.
Последняя строка вывода — «доля работы %: …»."""
import argparse
import bisect
import datetime
import json
import math
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from urllib.parse import quote
from zoneinfo import ZoneInfo

DB_PO_UMOLCHANIYU = '/home/common/.local/share/remlab/ochered-rabochih.sqlite'      # как ochered_rabochih.DB; здесь продублирован, чтобы модуль работал под `python3 -I` без соседних файлов
ZHURNAL_PULA_PO_UMOLCHANIYU = '~/.local/state/remlab/pul-zhurnal.jsonl'      # как pul_merilo.ZHURNAL

DALSHE_S = 5                  # «взяла сама сразу после своей сдачи» (`sdat --dalshe` пишет оба события в одну секунду)
SNIMOK_DT_MAX_S = 600         # один снимок обхода (≈5 мин) живёт не дольше 10 мин — пропуск обходов не додумываем (как svodka_prostoev.SP_DT_MAX_MIN)
MIN_POKRYTIE = 0.5            # окно с меньшей долей периода под снимками — «нет данных»
SUTKI_S = 86400               # окна, которые были в снимках за сутки до конца замера, считаются ожидаемыми (так c5 виден, даже если из части снимков выпал)
ORDINARY_OSTANOVKA_S = 90     # критерий Астры §6: остановка с активной задачей → продолжение ≤90 с
CEL_ZADERZHKA_P95_S = 60      # критерий Астры §6: P95 «сдана → следующая взята» ≤60 с при готовой работе
CEL_VYDANO = 0.95             # критерий Астры §6: выдано ≥95 % назначенного
CEL_DOLYA_RABOTY = 80.0       # цель владельца: доля работы окон ≥80 % при наличии готовых (TG 1602)

VID_RABOTA = ('zanyat', 'fon')
VID_PROSTOJ = ('prostoj', 'dialog', 'vvod', 'mesto', 'hook', 'szhatie', 'sudo')
VID_ZAKRYT = ('zakryt',)
SDACHA_DEJSTVIYA = ('sdana', 'priemka-verdikt', 'osvobozhdena')
VZYATIE_DEJSTVIYA = ('vzyata', 'priemka-vzyata')
GOTOVA_SOBYTIYA = ('dobavlena', 'osvobozhdena', 'vozvrashchena')       # после них задача готова к выдаче
ZAKRYVAYUT_SOBYTIYA = ('sdana', 'snyata', 'prinyata')                  # после них — не готова и ни у кого не взята
ISTOCHNIKI = ('pul', 'dalshe', 'sam', 'ruch', 'priem', 'sluzh')
ISTOCHNIK_TXT = {'pul': 'пул', 'dalshe': 'sdat --dalshe', 'sam': 'окно само (vzyat)', 'ruch': 'ручная', 'priem': 'приёмка', 'sluzh': 'служебная (пауза/сдача)'}
LONDON = ZoneInfo('Europe/London')
DNI = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')


def norm_okno(s):
    """«rabochie:p19», «common:remlab-c4», «router рабочие:r4», «p19» → p19 / c4 / r4."""
    k = str(s or '').strip().lower().rsplit(' ', 1)[-1].rsplit(':', 1)[-1]
    return k[7:] if k.startswith('remlab-') else k


def protsentil(znacheniya, p):
    """Ближайший ранг (nearest-rank): P50 из [10, 20] — 10, P95 из 20 значений — 19-е по порядку. Пусто — None."""
    v = sorted(znacheniya)
    if not v:
        return None
    return v[max(0, math.ceil(p / 100 * len(v)) - 1)]


def otkryt_ro(put):
    """Соединение ТОЛЬКО ДЛЯ ЧТЕНИЯ: нет базы — OperationalError, а не пустая новая база; запись упадёт «readonly»."""
    c = sqlite3.connect('file:' + quote(put) + '?mode=ro', uri=True, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    c.execute('PRAGMA query_only=1')
    return c


class Sostoyanie:
    """Состояние очереди, восстановленное повтором событий: что готово к выдаче (по направлениям), кто держит взятую задачу, у кого взята приёмка."""

    def __init__(self):
        self.gotova = {}       # z -> направление (или None)
        self.napr = {}         # z -> последнее известное направление
        self.derzhit = {}      # z -> [окно, на_паузе (zhdet)]
        self.priemka = {}      # окно -> z взятой приёмки (priemka-vzyata до priemka-verdikt)

    def primenit(self, e):
        z, d, kto = e['z'], e['dejstvie'], norm_okno(e['kto'])
        if e['napr']:
            self.napr[z] = e['napr']
        if d in GOTOVA_SOBYTIYA:
            self.gotova[z] = self.napr.get(z)
            self.derzhit.pop(z, None)
        elif d == 'vzyata':
            self.gotova.pop(z, None)
            self.derzhit[z] = [kto, False]
        elif d in ZAKRYVAYUT_SOBYTIYA:
            self.gotova.pop(z, None)
            self.derzhit.pop(z, None)
        elif d == 'zhdet' and z in self.derzhit:
            self.derzhit[z][1] = True
        elif d in ('shag', 'razbudil') and z in self.derzhit:
            self.derzhit[z][1] = False
        elif d == 'priemka-vzyata':
            self.priemka[kto] = z
        elif d == 'priemka-verdikt':
            self.priemka.pop(kto, None)
        elif d in ('priemka-zakryta', 'priemka-perenaznachena'):
            for k in [k for k, v in self.priemka.items() if v == z]:
                del self.priemka[k]

    def gotovo(self, napr=None):
        """(готовых в направлении окна, готовых всего). Направление не определено — оба числа равны общему."""
        vsego = len(self.gotova)
        if not napr:
            return vsego, vsego
        return sum(1 for v in self.gotova.values() if v == napr), vsego

    def aktivnye(self):
        """Окна, за которыми сейчас активная работа: взятая задача без «жду» или взятая приёмка."""
        return {v[0] for v in self.derzhit.values() if not v[1]} | set(self.priemka)


def istochnik(e, posl_sdacha_t):
    """Источник выдачи по событию взятия. posl_sdacha_t — время последней сдачи этого окна (или None)."""
    d, tx = e['dejstvie'], str(e['tekst'] or '').strip()
    if d == 'priemka-vzyata' or tx == 'priemka':
        return 'priem'
    if tx == 'vydacha':
        return 'pul'
    if tx in ('pauza', 'sdacha'):
        return 'sluzh'
    if tx:
        return 'ruch'
    return 'dalshe' if posl_sdacha_t is not None and 0 <= e['t'] - posl_sdacha_t <= DALSHE_S else 'sam'


def napravlenie_okna(snimki_okna, t):
    """Направление окна на момент t — из ближайшего снимка не позже t (0/None — не определено)."""
    ts = [s[0] for s in snimki_okna]
    i = bisect.bisect_right(ts, t) - 1
    return (snimki_okna[i][1] or 0) if i >= 0 else 0


def zaderzhki(sobytiya, okna, snimki_po_oknu, t0, t1):
    """Пары «сдача → следующее взятие» по окнам из `okna` в [t0, t1]. Возвращает (пары, не_взяла, взято_без_сдачи, источники_по_окнам).
    Событие обрабатывается по порядку; готовое состояние очереди снимается ПОСЛЕ применения события (после сдачи задача уже не готова)."""
    st = Sostoyanie()
    otkr = {}                                  # окно -> открытая сдача
    posl_sdacha = {}                           # окно -> t последней сдачи
    pary, bez_sdachi, ist = [], Counter(), defaultdict(Counter)
    for e in sobytiya:
        st.primenit(e)
        if e['t'] > t1:
            break
        w = norm_okno(e['kto'])
        if w not in okna or e['t'] < t0:
            continue
        d = e['dejstvie']
        if d in SDACHA_DEJSTVIYA:
            napr = napravlenie_okna(snimki_po_oknu.get(w, []), e['t'])
            g_napr, g_vsego = st.gotovo(napr)
            otkr[w] = {'t': e['t'], 'dejstvie': d, 'z': e['z'], 'napr': napr, 'gotovo_napr': g_napr, 'gotovo_vsego': g_vsego}
            posl_sdacha[w] = e['t']
        elif d in VZYATIE_DEJSTVIYA:
            src = istochnik(e, posl_sdacha.get(w))
            ist[w][src] += 1
            o = otkr.pop(w, None)
            if o is None:
                bez_sdachi[w] += 1
                continue
            pary.append(dict(o, okno=w, vzyata_t=e['t'], zad_s=e['t'] - o['t'], istochnik=src, vzyala=e['z']))
    ne_vzyala = [dict(o, okno=w, zhdala_s=t1 - o['t']) for w, o in otkr.items()]
    return pary, ne_vzyala, bez_sdachi, ist


def dolya_po_snimkam(snimki_po_oknu, okna, t0, t1):
    """Секунды по видам и покрытие периода снимками на каждое окно. Снимок действует до следующего, но не дольше SNIMOK_DT_MAX_S, и не за пределы [t0, t1]."""
    itog = {}
    for w in okna:
        s = snimki_po_oknu.get(w, [])
        sek = Counter()
        for i, (t, _n, vid) in enumerate(s):
            konec = min(s[i + 1][0] if i + 1 < len(s) else t + SNIMOK_DT_MAX_S, t + SNIMOK_DT_MAX_S, t1)
            nach = max(t, t0)
            if konec <= nach:
                continue
            kat = 'rabota' if vid in VID_RABOTA else 'prostoj' if vid in VID_PROSTOJ else 'zakryt' if vid in VID_ZAKRYT else 'net'
            sek[kat] += konec - nach
        sek['pokrytie'] = sum(sek[k] for k in ('rabota', 'prostoj', 'zakryt', 'net'))
        itog[w] = sek
    return itog


def ostanovki(sobytiya, snimki_po_oknu, okna, t0, t1):
    """Эпизоды «окно в простое при активной задаче» по снимкам. Возвращает список эпизодов {okno, n, ot, do, nizhnyaya_s, verhnyaya_s|None}."""
    vremena = sorted({t for w in okna for t, _n, _v in snimki_po_oknu.get(w, []) if t0 - SNIMOK_DT_MAX_S <= t <= t1})
    st, i, uslovie = Sostoyanie(), 0, {}
    for T in vremena:
        while i < len(sobytiya) and sobytiya[i]['t'] <= T:
            st.primenit(sobytiya[i])
            i += 1
        akt = st.aktivnye()
        for w in okna:
            for t, _n, vid in snimki_po_oknu.get(w, []):
                if t == T:
                    uslovie[(w, T)] = (vid == 'prostoj' and w in akt)
    epizody = []
    for w in okna:
        s = [(t, vid) for t, _n, vid in snimki_po_oknu.get(w, []) if t0 - SNIMOK_DT_MAX_S <= t <= t1]
        j = 0
        while j < len(s):
            if not uslovie.get((w, s[j][0])):
                j += 1
                continue
            k = j
            while k + 1 < len(s) and uslovie.get((w, s[k + 1][0])):
                k += 1
            sled = s[k + 1][0] if k + 1 < len(s) else None
            epizody.append({'okno': w, 'n': k - j + 1, 'ot': s[j][0], 'do': s[k][0], 'nizhnyaya_s': s[k][0] - s[j][0], 'verhnyaya_s': (sled - s[j][0]) if sled else None})
            j = k + 1
    return epizody


def zhurnal_pula(put, t0, t1):
    """Круги пула за период из jsonl: выдано/назначено и защиты. Битые строки и записи «otkat» пропускаются. Нет файла — None."""
    p = os.path.expanduser(put)
    if not os.path.exists(p):
        return None
    r = {'krugov': 0, 'nazn': 0, 'vydano': 0, 'dubli': 0, 'vtoraya': 0, 'ved': 0, 'otkazy': 0}
    with open(p, encoding='utf-8') as f:
        for line in f:
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if not isinstance(x, dict) or 'nazn' not in x or not t0 <= int(x.get('t') or 0) <= t1:
                continue
            r['krugov'] += 1
            r['nazn'] += int(x.get('nazn') or 0)
            r['vydano'] += int(x.get('vydano') or 0)
            for k in ('dubli', 'vtoraya', 'ved', 'otkazy'):
                r[k] += len(x.get(k) or [])
    r['dolya'] = (r['vydano'] / r['nazn']) if r['nazn'] else None
    return r


def zamer(c, t0, t1, put_zhurnala=ZHURNAL_PULA_PO_UMOLCHANIYU):
    """Весь замер за [t0, t1] по открытому соединению c (только чтение). Возвращает словарь результата."""
    sob = [dict(r) for r in c.execute('SELECT id, t, z, napr, kto, dejstvie, tekst FROM sobytiya ORDER BY t, id')]
    sn_rows = c.execute('SELECT t, okno, napr, rol, vid FROM snimki WHERE t>=? AND t<=? ORDER BY t', (t0 - SUTKI_S, t1)).fetchall()
    snimki, rab_t, ved = defaultdict(list), defaultdict(set), set()
    for r in sn_rows:
        w = norm_okno(r['okno'])
        if r['rol'] == 'vedushchij':
            ved.add(w)
            continue
        snimki[w].append((r['t'], r['napr'], r['vid']))
        rab_t[w].add(r['t'])
    okna = sorted(w for w in snimki if w not in ved)
    sob_period = [e for e in sob if t0 <= e['t'] <= t1]
    snimok_period = [t for w in okna for t, _n, _v in snimki[w] if t0 <= t <= t1]
    pary, ne_vzyala, bez_sdachi, ist = zaderzhki(sob, set(okna), snimki, t0, t1)
    doli = dolya_po_snimkam(snimki, okna, t0, t1)
    epizody = ostanovki(sob, snimki, okna, t0, t1)
    period_s = max(1, t1 - t0)
    stroki, nd = {}, []
    for w in okna:
        d = doli[w]
        net_dannyh = d['pokrytie'] < MIN_POKRYTIE * period_s
        zs = [p['zad_s'] for p in pary if p['okno'] == w]
        zg = [p['zad_s'] for p in pary if p['okno'] == w and (p['gotovo_napr'] if p['napr'] else p['gotovo_vsego']) > 0]
        znam = d['rabota'] + d['prostoj']
        stroki[w] = {'okno': w, 'sdach': len(zs) + sum(1 for x in ne_vzyala if x['okno'] == w), 'vzyato': sum(ist[w].values()), 'zad_p50': protsentil(zs, 50), 'zad_p95': protsentil(zs, 95),
                     'zad_max': max(zs) if zs else None, 'ne_vzyala': sum(1 for x in ne_vzyala if x['okno'] == w), 'istochniki': {k: ist[w][k] for k in ISTOCHNIKI if ist[w][k]},
                     'ostanovok': sum(1 for e in epizody if e['okno'] == w), 'rabota_pct': round(100 * d['rabota'] / znam, 1) if znam else None,
                     'prostoj_pct': round(100 * d['prostoj'] / znam, 1) if znam else None, 'pokrytie_pct': round(100 * d['pokrytie'] / period_s, 1), 'net_dannyh': net_dannyh,
                     'zad_gotovo_n': len(zg)}
        if net_dannyh:
            nd.append(w)
    uchteny = [w for w in okna if not stroki[w]['net_dannyh']]
    rab = sum(doli[w]['rabota'] for w in uchteny)
    znam = rab + sum(doli[w]['prostoj'] for w in uchteny)
    vse = [p['zad_s'] for p in pary]
    gotovo = [p['zad_s'] for p in pary if (p['gotovo_napr'] if p['napr'] else p['gotovo_vsego']) > 0]
    istochniki = Counter()
    for w in okna:
        istochniki.update(ist[w])
    dolshe90 = [e for e in epizody if e['n'] >= 2 and e['nizhnyaya_s'] > ORDINARY_OSTANOVKA_S]
    odinochnye = [e for e in epizody if e['n'] == 1]
    shagi = sorted({b - a for w in okna for a, b in zip([x[0] for x in snimki[w]], [x[0] for x in snimki[w]][1:]) if 0 < b - a <= SNIMOK_DT_MAX_S})
    shag = protsentil(shagi, 50) if shagi else None
    return {
        't0': t0, 't1': t1, 'chas': round((t1 - t0) / 3600, 2), 'sobytij': len(sob_period), 'snimkov': len(set(snimok_period)), 'okna': okna, 'ne_ozhidaemye_ved': sorted(ved),
        'po_oknam': stroki, 'net_dannyh': nd, 'uchteno_okon': len(uchteny),
        'dolya_raboty_pct': round(100 * rab / znam, 1) if znam else None,
        'zaderzhka': {'par': len(vse), 'p50': protsentil(vse, 50), 'p95': protsentil(vse, 95), 'max': max(vse) if vse else None,
                      'pri_gotovoj_par': len(gotovo), 'pri_gotovoj_p50': protsentil(gotovo, 50), 'pri_gotovoj_p95': protsentil(gotovo, 95),
                      'ne_vzyala': len(ne_vzyala), 'bez_sdachi': sum(bez_sdachi.values())},
        'istochniki': {k: istochniki[k] for k in ISTOCHNIKI if istochniki[k]},
        'ostanovki': {'epizodov': len(epizody), 'dolshe_90s_podtverzhdeno': len(dolshe90), 'odinochnyh_snimkov': len(odinochnye), 'p95_nizhnej_granitsy_s': protsentil([e['nizhnyaya_s'] for e in epizody], 95),
                      'shag_snimkov_s': shag},
        'pul': zhurnal_pula(put_zhurnala, t0, t1),
        'ne_vzyala': ne_vzyala,
    }


def kriterii(r):
    """Строки «критерий → достигнут / нет / не доказано» по §6 Астры (для контрольного замера ДО и часового ПОСЛЕ)."""
    z, o, p, out = r['zaderzhka'], r['ostanovki'], r['pul'], []
    p95 = z['pri_gotovoj_p95']
    out.append(('P95 «сдана → следующая взята» ≤ %d с при готовой работе' % CEL_ZADERZHKA_P95_S, 'нет пар с готовой работой' if p95 is None else ('достигнуто' if p95 <= CEL_ZADERZHKA_P95_S else 'НЕ достигнуто'),
                'P95 = %s с, пар %d' % (p95, z['pri_gotovoj_par'])))
    if o['dolshe_90s_podtverzhdeno']:
        v, tx = 'НЕ достигнуто', 'эпизодов дольше %d с (два снимка подряд и больше): %d из %d' % (ORDINARY_OSTANOVKA_S, o['dolshe_90s_podtverzhdeno'], o['epizodov'])
    elif not o['epizodov']:
        v, tx = 'достигнуто', 'остановок с активной задачей в снимках нет'
    else:
        v, tx = 'не доказано', 'шаг снимков %s с больше %d с, одиночных остановок %d (нужен замер каждые 30 с)' % (o['shag_snimkov_s'], ORDINARY_OSTANOVKA_S, o['odinochnyh_snimkov'])
    out.append(('остановка с активной задачей → продолжение ≤ %d с' % ORDINARY_OSTANOVKA_S, v, tx))
    if p is None:
        out.append(('выдано ≥ %d %% назначенного' % round(CEL_VYDANO * 100), 'нет данных', 'нет журнала кругов пула'))
    elif p['dolya'] is None:
        out.append(('выдано ≥ %d %% назначенного' % round(CEL_VYDANO * 100), 'нет данных', 'кругов пула за период: %d, назначений нет' % p['krugov']))
    else:
        out.append(('выдано ≥ %d %% назначенного' % round(CEL_VYDANO * 100), 'достигнуто' if p['dolya'] >= CEL_VYDANO else 'НЕ достигнуто',
                    '%d из %d (%.1f %%), кругов %d, дублей %d, вторых активных %d, назначено ведущим %d' % (p['vydano'], p['nazn'], 100 * p['dolya'], p['krugov'], p['dubli'], p['vtoraya'], p['ved'])))
    d = r['dolya_raboty_pct']
    out.append(('доля работы окон ≥ %d %%' % CEL_DOLYA_RABOTY, 'нет данных' if d is None else ('достигнуто' if d >= CEL_DOLYA_RABOTY else 'НЕ достигнуто'), 'сейчас %s %%' % d))
    return out


def vremya(t):
    d = datetime.datetime.fromtimestamp(t, LONDON)
    return '%s %s' % (DNI[d.weekday()], d.strftime('%H:%M'))


def sek(x):
    return '—' if x is None else str(int(x))


def pechat(r):
    """Таблица + критерии + последняя строка «доля работы %»."""
    L = ['ЗАМЕР ЗАДЕРЖЕК ПРОСТОЯ (Z2533) · период %s – %s Лондон (%s ч) · событий %d, снимков обхода %d, рабочих окон %d' % (vremya(r['t0']), vremya(r['t1']), r['chas'], r['sobytij'], r['snimkov'], len(r['okna'])), '']
    L.append('%-6s %5s %6s %6s %6s %6s %6s  %-34s %5s %7s %7s' % ('окно', 'сдач', 'взято', 'P50 с', 'P95 с', 'макс с', 'не взя', 'источники выдачи', 'остан', 'работа%', 'простой%'))
    uchtennye = [s for s in r['po_oknam'].values() if not s['net_dannyh']]
    zakryty = sorted(s['okno'] for s in uchtennye if s['rabota_pct'] is None and not s['sdach'] and not s['vzyato'])      # окно было закрыто весь период: ни работы, ни простоя
    stroki = sorted((s for s in uchtennye if s['okno'] not in zakryty), key=lambda s: (-(s['zad_p95'] or 0), s['okno']))
    for s in stroki:
        ist = ' '.join('%s:%d' % (k, v) for k, v in s['istochniki'].items())
        L.append('%-6s %5d %6d %6s %6s %6s %6d  %-34s %5d %7s %7s' % (s['okno'], s['sdach'], s['vzyato'], sek(s['zad_p50']), sek(s['zad_p95']), sek(s['zad_max']), s['ne_vzyala'], ist, s['ostanovok'],
                                                                      s['rabota_pct'] if s['rabota_pct'] is not None else '—', s['prostoj_pct'] if s['prostoj_pct'] is not None else '—'))
    if zakryty:
        L.append('закрыты весь период (в знаменатель не входят): ' + ', '.join(zakryty))
    for w in r['net_dannyh']:
        s = r['po_oknam'][w]
        L.append('%-6s НЕТ ДАННЫХ: снимками покрыто %.0f %% периода (меньше %d %%) — в общую долю не входит, это не улучшение · сдач %d, взято %d' % (w, s['pokrytie_pct'], MIN_POKRYTIE * 100, s['sdach'], s['vzyato']))
    z = r['zaderzhka']
    L += ['', 'Задержка «сдана/вердикт/освобождена → следующая взята»: пар %d, P50 %s с, P95 %s с, макс %s с · не взяла до конца замера %d · взято без предыдущей сдачи %d' % (z['par'], sek(z['p50']), sek(z['p95']), sek(z['max']), z['ne_vzyala'], z['bez_sdachi']),
          'Только при готовой работе в очереди (направление окна; автор и Фигма не проверяются): пар %d, P50 %s с, P95 %s с' % (z['pri_gotovoj_par'], sek(z['pri_gotovoj_p50']), sek(z['pri_gotovoj_p95'])),
          'Источники выдачи: ' + (', '.join('%s %d' % (ISTOCHNIK_TXT[k], v) for k, v in r['istochniki'].items()) or 'нет') + ' · автопинок в журнале очереди следа не оставляет — как источник не виден',
          '', 'Критерии (§6 Астры):']
    for nm, v, tx in kriterii(r):
        L.append('  • %s — %s (%s)' % (nm, v, tx))
    if r['ne_vzyala']:
        L += ['', 'Не взяли следующую до конца замера (дольше всех ждут): ' + '; '.join('%s %s с' % (x['okno'], x['zhdala_s']) for x in sorted(r['ne_vzyala'], key=lambda x: -x['zhdala_s'])[:8])]
    L += ['', 'доля работы %%: %s · окон учтено %d из %d%s · цель ≥ %d %%' % (r['dolya_raboty_pct'] if r['dolya_raboty_pct'] is not None else '—', r['uchteno_okon'], len(r['okna']),
                                                                         (' · нет данных: ' + ', '.join(r['net_dannyh'])) if r['net_dannyh'] else '', CEL_DOLYA_RABOTY)]
    return '\n'.join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Замер задержек простоя рабочих окон (только чтение)')
    ap.add_argument('--chas', type=float, default=3.0, help='сколько часов назад считать (по умолчанию 3)')
    ap.add_argument('--do', type=int, default=None, help='конец замера, UNIX-время (по умолчанию сейчас)')
    ap.add_argument('--db', default=os.environ.get('OCHERED_DB') or DB_PO_UMOLCHANIYU)
    ap.add_argument('--zhurnal', default=os.environ.get('PUL_ZHURNAL') or ZHURNAL_PULA_PO_UMOLCHANIYU)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    t1 = a.do if a.do is not None else int(time.time())
    t0 = t1 - int(a.chas * 3600)
    try:
        c = otkryt_ro(a.db)
        r = zamer(c, t0, t1, a.zhurnal)
        c.close()
    except sqlite3.OperationalError as e:
        print('очередь недоступна: %s (%s) — запускать на router или задать --db' % (a.db, e), file=sys.stderr)
        return 2
    if not r['sobytij'] and not r['snimkov']:
        print('за период нет ни событий, ни снимков', file=sys.stderr)
        return 3
    print(json.dumps(r, ensure_ascii=False, indent=1) if a.json else pechat(r))
    return 0


if __name__ == '__main__':
    sys.exit(main())
