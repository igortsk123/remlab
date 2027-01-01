#!/usr/bin/env python3
"""AD2 · КОНТРОЛЬ ЗАДЕРЖЕК ПАЧЕК (Z180-pachka-p4; решение Астры napr1 31.12 23:09 — «гибрид»: приёмка по одной, в main — пачкой).

Цель — от одобрения (PASS) до main не больше 60 минут. Модуль ничего не делает с задачами и пачками: он смотрит, сколько каждая одобренная задача провела на каждом этапе,
и говорит директору, где она застряла.

Этапы одной задачи: сдана → PASS → пачка собрана → проверена → у c1 → в main. Время берётся так:
  • сдана — последнее событие «sdana» в очереди; PASS — закрытая проверка приёмки с вердиктом PASS по ТЕКУЩЕЙ версии сдачи (как у pachka_podbor);
  • пачка собрана / проверена / у c1 / в main — из журнала `pachka_etapy` (новая таблица, создаётся здесь). Журнал пополняет `sinhronizirovat`: сверяет состояние пачки
    (`pachki.sost`, таблицы pachka_podbor) с последней записью журнала и дописывает новое с временем `izm_t`; вызывать при каждом обходе, повторный вызов ничего не меняет.
    Деления, конфликты и причину ожидания пишут `zapisat_sobytie` / CLI `sobytie` (вид delenie | konflikt | zhdet).
Очередь (zadachi, sobytiya, priemka_proverka) и таблицы пачек (pachki, pachka_z) модуль только ЧИТАЕТ; пишет только в `pachka_etapy`. Нет таблиц пачек — пачек 0, ошибки нет.

    python pachka_kontrol.py kontrol [--db ФАЙЛ] [--now EPOCH] [--json] [--bez-sinhr]     # строка для директора + предупреждения (выход 1, если есть задержки)
    python pachka_kontrol.py sobytie ПАЧКА delenie|konflikt|zhdet [--prichina ТЕКСТ] [--db ФАЙЛ]
"""
import argparse
import json
import os
import sqlite3
import statistics
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

ETAPY = ('sdana', 'pass', 'sobrana', 'proverena', 'u_c1', 'v_main')
ETAP_RU = {'sdana': 'сдана', 'pass': 'PASS', 'sobrana': 'пачка собрана', 'proverena': 'проверена', 'u_c1': 'у c1', 'v_main': 'в main'}
SOST_V_ETAP = {'proveryaetsya': 'sobrana', 'odobrena': 'proverena', 'u_c1': 'u_c1', 'v_main': 'v_main'}      # zakryta — отдельно (`_dostig_vmain`): закрыта бывает и после влива, и при ОТМЕНЕ; sobiraetsya — пачка ещё не собрана, этапа нет
VIDY_SOBYTIJ = ('delenie', 'konflikt', 'zhdet')
POROG_MIN = 60      # цель: PASS → main не дольше этого (минут)
DB_PO_UMOLCHANIYU = '~/.local/share/remlab/ochered-rabochih.sqlite'
LONDON = ZoneInfo('Europe/London')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS pachka_etapy (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pachka INTEGER NOT NULL, vid TEXT NOT NULL, t INTEGER NOT NULL, prichina TEXT);
CREATE INDEX IF NOT EXISTS i_pachka_etapy_pachka ON pachka_etapy (pachka, id);
'''
PRICHINA_PO_SOSTOYANIYU = {
    None: 'пачка ещё не собрана: ждёт ≥3 одобренных в направлении или 15 мин',
    'sobiraetsya': 'пачка собирается (копия от свежего main)',
    'proveryaetsya': 'идёт общая проверка пачки на cpu1',
    'odobrena': 'пачка проверена, ждёт передачи c1',
    'u_c1': 'у c1: ждёт влива в main',
}


class KontrolError(Exception):
    pass


def otkryt(put=None):
    p = os.path.expanduser(put or os.environ.get('OCHERED_DB') or DB_PO_UMOLCHANIYU)
    c = sqlite3.connect(p, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    return c


def migraciya(c):
    c.executescript(SCHEMA)


def _tablica(c, imya):
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (imya,)).fetchone() is not None


def zapisat_sobytie(c, pachka, vid, prichina='', teper=None):
    """Дописать в журнал деление / конфликт / причину ожидания пачки. Пачки с таким номером нет — KontrolError."""
    if vid not in VIDY_SOBYTIJ:
        raise KontrolError(f'вид {vid}: бывает {", ".join(VIDY_SOBYTIJ)}')
    if not _tablica(c, 'pachki') or not c.execute('SELECT 1 FROM pachki WHERE id=?', (int(pachka),)).fetchone():
        raise KontrolError(f'пачки №{pachka} нет')
    migraciya(c)
    c.execute('INSERT INTO pachka_etapy (pachka, vid, t, prichina) VALUES (?,?,?,?)', (int(pachka), vid, int(teper if teper is not None else time.time()), str(prichina or '')))


def sinhronizirovat(c):
    """Журнал этапов ← текущие состояния пачек. Пачка без записей получает «sobiraetsya» с временем создания; состояние отличается от последней записи состояния — дописывается запись
    с временем `izm_t`. Идемпотентно. → сколько записей добавлено."""
    migraciya(c)
    if not _tablica(c, 'pachki'):
        return 0
    dobavleno = 0
    for p in c.execute('SELECT id, sost, sozd_t, izm_t FROM pachki ORDER BY id').fetchall():
        posl = c.execute("SELECT vid FROM pachka_etapy WHERE pachka=? AND vid NOT IN ('delenie','konflikt','zhdet') ORDER BY id DESC LIMIT 1", (p['id'],)).fetchone()
        if posl is None:
            c.execute('INSERT INTO pachka_etapy (pachka, vid, t, prichina) VALUES (?,?,?,?)', (p['id'], 'sobiraetsya', int(p['sozd_t']), ''))
            dobavleno += 1
            posl = {'vid': 'sobiraetsya'}
        if posl['vid'] != p['sost']:
            c.execute('INSERT INTO pachka_etapy (pachka, vid, t, prichina) VALUES (?,?,?,?)', (p['id'], p['sost'], int(p['izm_t']), ''))
            dobavleno += 1
    return dobavleno


def _odobrennye(c):
    """PASS по ТЕКУЩЕЙ версии сдачи (вердикт по старой версии не считается). Без фильтра «влита»: контроль смотрит и уже влитые → [dict(z, napr, sdana_t, pass_t)]. Только чтение."""
    if not _tablica(c, 'priemka_proverka'):
        return []
    out = {}
    for p in c.execute("SELECT * FROM priemka_proverka WHERE status='zakryta' AND verdikt IS NOT NULL ORDER BY id").fetchall():
        try:
            v = json.loads(p['verdikt'])
        except (TypeError, ValueError):
            continue
        if str(v.get('itog')).upper() != 'PASS':
            continue
        s = c.execute("SELECT id, t FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (p['z'],)).fetchone()
        r = c.execute('SELECT napr FROM zadachi WHERE z=?', (p['z'],)).fetchone()
        if not s or not r or s['id'] != p['versiya']:
            continue
        out[p['z']] = dict(z=p['z'], napr=int(r['napr']), sdana_t=int(s['t'] or 0), pass_t=int(p['zakryta_t'] or p['vzyata_t'] or 0))
    return list(out.values())


def _dostig_vmain(c, p):
    """Пачка (dict строки pachki) дошла до main? v_main — да; zakryta — да ТОЛЬКО если был влив: запись v_main в журнале этапов, либо заполнено `vliv_t` (pachka_uchet, p3),
    либо нет причины отмены в `pachki.prichina`. Иначе это ОТМЕНА (pachka_uchet.otmenit: «закрыта» с причиной, без влива): задача в main не попала. Остальные состояния — нет."""
    if p['sost'] == 'v_main':
        return True
    if p['sost'] != 'zakryta':
        return False
    if _tablica(c, 'pachka_etapy') and c.execute("SELECT 1 FROM pachka_etapy WHERE pachka=? AND vid='v_main' LIMIT 1", (p['id'],)).fetchone():
        return True
    if p.get('vliv_t') is not None:
        return True
    return not str(p.get('prichina') or '').strip()


def _otmenena(c, p):
    """Пачка закрыта без влива (отменена) — её Z снова свободны и ждут новой пачки."""
    return p['sost'] == 'zakryta' and not _dostig_vmain(c, p)


def _pachki_z(c, z):
    """Все пачки, где есть Z (активные и закрытые), новые первыми → [dict(строка pachki)]."""
    if not (_tablica(c, 'pachki') and _tablica(c, 'pachka_z')):
        return []
    return [dict(r) for r in c.execute('SELECT DISTINCT p.* FROM pachka_z pz JOIN pachki p ON p.id=pz.pachka WHERE pz.z=? ORDER BY p.id DESC', (z,))]


def _pachka_z(c, z):
    """(пачка, отменённая): пачка — последняя НЕотменённая с Z (активная или влитая) или None; отменённая — последняя отменённая, только если живой пачки нет."""
    vse = _pachki_z(c, z)
    zhivaya = next((p for p in vse if not _otmenena(c, p)), None)
    otm = next((p for p in vse if _otmenena(c, p)), None)
    if zhivaya:      # есть живая (в работе или влитая) — отмена, даже более новая, задачу не касается
        otm = None
    return zhivaya, otm


def _etapy_pachki(c, n):
    """{этап: время} по журналу для пачки n (последнее вхождение каждого состояния); если журнала нет — по текущему состоянию (izm_t) и sozd_t."""
    res = {}
    zhurnal = _tablica(c, 'pachka_etapy')
    if zhurnal:
        for r in c.execute("SELECT vid, t FROM pachka_etapy WHERE pachka=? AND vid NOT IN ('delenie','konflikt','zhdet') ORDER BY id", (n,)):
            if r['vid'] in SOST_V_ETAP:
                e = SOST_V_ETAP[r['vid']]
                for pozdnyj in ETAPY[ETAPY.index(e) + 1:]:      # этап начался заново (состав сменился, одобрение снято) — прежние поздние этапы не считаются
                    res.pop(pozdnyj, None)
                res[e] = int(r['t'])
    r = c.execute('SELECT * FROM pachki WHERE id=?', (n,)).fetchone()
    p = dict(r) if r else None
    if p and p['sost'] in SOST_V_ETAP:
        res.setdefault(SOST_V_ETAP[p['sost']], int(p['izm_t']))      # журнал не успели пополнить — хотя бы время последнего перехода
    elif p and _dostig_vmain(c, p):      # закрыта после влива, а запись v_main в журнал не попала — время влива (vliv_t), иначе закрытия
        res.setdefault('v_main', int(p.get('vliv_t') or p['izm_t']))
    return res


def _prichina_ozhidaniya(c, pachka, sost, otmenena=None):
    if otmenena and not pachka:
        return (f'пачка №{otmenena["id"]} отменена' + (f' ({str(otmenena.get("prichina") or "").strip()})' if str(otmenena.get("prichina") or "").strip() else '')
                + ': задача ждёт новой пачки')
    if pachka and _tablica(c, 'pachka_etapy'):
        r = c.execute("SELECT prichina FROM pachka_etapy WHERE pachka=? AND vid='zhdet' AND prichina<>'' ORDER BY id DESC LIMIT 1", (pachka,)).fetchone()
        if r:
            return r['prichina']
    return PRICHINA_PO_SOSTOYANIYU.get(sost, f'пачка в состоянии {sost}')


def hronologiya(c, teper=None, napr=None):
    """По каждой одобренной задаче: время каждого этапа, где она сейчас, сколько там, причина ожидания, «долго» (PASS → main > 60 мин). Порядок: долгие, затем по возрасту PASS.
    → [dict(z, napr, pachka, sost_pachki, t={этап: время|None}, etap, na_etape_min, pass_min, v_main, dolgo, otmenena_pachka, prichina)]. Пачка, закрытая ОТМЕНОЙ (без влива), задаче не в счёт: она снова «PASS без пачки». Только чтение."""
    now = int(teper if teper is not None else time.time())
    rows = []
    for x in _odobrennye(c):
        if napr is not None and str(x['napr']) != str(napr):
            continue
        p, otm = _pachka_z(c, x['z'])
        t = {e: None for e in ETAPY}
        t['sdana'], t['pass'] = x['sdana_t'], x['pass_t']
        if p:
            for e, v in _etapy_pachki(c, p['id']).items():
                t[e] = v
        gotovye = [e for e in ETAPY if t[e] is not None]
        etap = gotovye[-1]
        ot = t[etap]
        v_main = t['v_main'] is not None
        konec = t['v_main'] if v_main else now
        pass_min = max(0, int((konec - x['pass_t']) // 60))
        rows.append(dict(z=x['z'], napr=x['napr'], pachka=p['id'] if p else None, sost_pachki=p['sost'] if p else None, t=t, etap=etap, na_etape_min=max(0, int((now - ot) // 60)),
                         pass_min=pass_min, v_main=v_main, dolgo=(not v_main) and pass_min > POROG_MIN, otmenena_pachka=otm['id'] if otm else None,
                         prichina='' if v_main else _prichina_ozhidaniya(c, p['id'] if p else None, p['sost'] if p else None, otm)))
    rows.sort(key=lambda r: (not r['dolgo'], r['v_main'], -r['pass_min'], r['z']))
    return rows


def intervaly(rows):
    """Сколько минут между этапами по уже влитым задачам: {«этап → этап»: dict(n, mediana, max)} и «PASS → main». Чистая функция."""
    par = list(zip(ETAPY, ETAPY[1:])) + [('pass', 'v_main')]
    out = {}
    for a, b in par:
        d = [(r['t'][b] - r['t'][a]) / 60 for r in rows if r['t'][a] is not None and r['t'][b] is not None and r['t'][b] >= r['t'][a]]
        if d:
            out[f'{ETAP_RU[a]} → {ETAP_RU[b]}'] = dict(n=len(d), mediana=round(statistics.median(d), 1), max=round(max(d), 1))
    return out


def svodka(c, teper=None, napr=None):
    """Числа для директора: пачки (всего, по направлениям, по состояниям), задач на пачку, деления, конфликты, повторные проверки, задержки, интервалы. Только чтение."""
    now = int(teper if teper is not None else time.time())
    rows = hronologiya(c, now, napr)
    res = dict(teper=now, pachek=0, po_napr={}, po_sost={}, zadach_na_pachku=dict(min=0, mediana=0, max=0), delenij=0, konfliktov=0, povtornyh_proverok_pachek=0,
               povtornyh_proverok_zadach=0, otmeneno=0, odobrennyh=len(rows), v_main=sum(1 for r in rows if r['v_main']), dolgo=[r['z'] for r in rows if r['dolgo']], intervaly=intervaly(rows))
    if _tablica(c, 'priemka_proverka'):
        for r in rows:      # по каждой Z: проверок приёмки больше одной — это повтор (возврат и новая сдача)
            n = c.execute("SELECT COUNT(*) FROM priemka_proverka WHERE z=? AND status='zakryta'", (r['z'],)).fetchone()[0]
            res['povtornyh_proverok_zadach'] += max(0, n - 1)
    if _tablica(c, 'pachki'):
        usl, arg = ('WHERE napr=?', (int(napr),)) if napr is not None else ('', ())
        pachki = [dict(r) for r in c.execute(f'SELECT * FROM pachki {usl}', arg)]
        res['pachek'] = len(pachki)
        for p in pachki:
            res['po_napr'][p['napr']] = res['po_napr'].get(p['napr'], 0) + 1
            res['po_sost'][p['sost']] = res['po_sost'].get(p['sost'], 0) + 1
            if _otmenena(c, p):      # закрыта без влива — считаем отдельно, в «в main» она не входит
                res['otmeneno'] += 1
        if pachki and _tablica(c, 'pachka_z'):
            razmery = [c.execute('SELECT COUNT(*) FROM pachka_z WHERE pachka=?', (p['id'],)).fetchone()[0] for p in pachki]
            res['zadach_na_pachku'] = dict(min=min(razmery), mediana=statistics.median(razmery), max=max(razmery))
        if _tablica(c, 'pachka_etapy'):
            ids = [p['id'] for p in pachki]
            for i in ids:
                res['delenij'] += c.execute("SELECT COUNT(*) FROM pachka_etapy WHERE pachka=? AND vid='delenie'", (i,)).fetchone()[0]
                res['konfliktov'] += c.execute("SELECT COUNT(*) FROM pachka_etapy WHERE pachka=? AND vid='konflikt'", (i,)).fetchone()[0]
                vh = c.execute("SELECT COUNT(*) FROM pachka_etapy WHERE pachka=? AND vid='proveryaetsya'", (i,)).fetchone()[0]
                res['povtornyh_proverok_pachek'] += max(0, vh - 1)
    return res


def preduprezhdeniya(rows, porog=POROG_MIN):
    """Строки-предупреждения: PASS ждёт влива в main дольше порога. Чистая функция."""
    return [f'⚠ {r["z"]} одобрена {r["pass_min"]} мин назад и ещё не в main (цель — до {porog} мин): сейчас «{ETAP_RU[r["etap"]]}» {r["na_etape_min"]} мин — {r["prichina"]}'
            for r in rows if not r['v_main'] and r['pass_min'] > porog]


def stroka_direktoru(s, rows=None):
    """Одна строка «пачек к ЧЧ:ММ» (время по Лондону). Чистая функция от свёрстки svodka."""
    hm = datetime.fromtimestamp(s['teper'], LONDON).strftime('%H:%M')
    napr = ', '.join(f'напр.{n}: {k}' for n, k in sorted(s['po_napr'].items())) or 'нет'
    z = s['zadach_na_pachku']
    mediana = int(z['mediana']) if float(z['mediana']).is_integer() else z['mediana']
    otm = f', отменено пачек {s["otmeneno"]}' if s['otmeneno'] else ''
    dolgo = f'; ждут влива > {POROG_MIN} мин: {len(s["dolgo"])} ({", ".join(s["dolgo"])})' if s['dolgo'] else f'; дольше {POROG_MIN} мин без влива никого'
    return (f'пачек к {hm}: {s["pachek"]} ({napr}); одобрено задач {s["odobrennyh"]}, в main {s["v_main"]}; задач на пачку {mediana} (от {z["min"]} до {z["max"]}); '
            f'делений {s["delenij"]}, конфликтов {s["konfliktov"]}, повторных проверок пачек {s["povtornyh_proverok_pachek"]}{otm}{dolgo}')


def main(argv=None, pech=print):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sp = ap.add_subparsers(dest='kom', required=True)
    a = sp.add_parser('kontrol')
    a.add_argument('--db')
    a.add_argument('--now', type=int)
    a.add_argument('--napr')
    a.add_argument('--json', action='store_true')
    a.add_argument('--bez-sinhr', action='store_true', help='не пополнять журнал этапов (только чтение)')
    b = sp.add_parser('sobytie')
    b.add_argument('pachka', type=int)
    b.add_argument('vid', choices=VIDY_SOBYTIJ)
    b.add_argument('--prichina', default='')
    b.add_argument('--db')
    o = ap.parse_args(argv)
    c = otkryt(o.db)
    if o.kom == 'sobytie':
        try:
            zapisat_sobytie(c, o.pachka, o.vid, o.prichina)
        except KontrolError as e:
            pech(f'❗ {e}')
            return 4
        pech(f'пачка №{o.pachka}: записано «{o.vid}»')
        return 0
    if not o.bez_sinhr:
        sinhronizirovat(c)
    s = svodka(c, o.now, o.napr)
    rows = hronologiya(c, o.now, o.napr)
    pred = preduprezhdeniya(rows)
    if o.json:
        pech(json.dumps(dict(svodka=s, zadachi=rows, preduprezhdeniya=pred), ensure_ascii=False))
    else:
        pech(stroka_direktoru(s, rows))
        for p in pred:
            pech(p)
        for k, v in s['intervaly'].items():
            pech(f'  {k}: медиана {v["mediana"]} мин, максимум {v["max"]} мин (задач {v["n"]})')
    return 1 if pred else 0


if __name__ == '__main__':
    sys.exit(main())
