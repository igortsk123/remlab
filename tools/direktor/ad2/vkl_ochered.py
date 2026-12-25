#!/usr/bin/env python3
"""ПОДГОТОВКА К ВКЛЮЧЕНИЮ БУДИЛЬНИКА (vkl): расставить открытые Z журнала задач — ОЧЕРЕДЬ или НАЗНАЧЕНА+ПРИНЯЛ по окнам рабочих — до первого прохода.

Зачем: `zadacha import` заводит каждую открытую (< 100 %) Z из zadachi.tsv статусом НОВАЯ, и через 15 мин будильник даст по каждой тревогу «НОВАЯ без решения»
(замечание р8, п. 10: 21 штука одной строкой). Эта команда ставит решение заранее: кто сейчас делает — НАЗНАЧЕНА (окно) + ПРИНЯЛ; остальные — ОЧЕРЕДЬ с номером места.

Три шага (каждый безопасен: plan и proba в боевой журнал НЕ пишут, primenit — единственный, кто пишет, и только с ключом директора):
  plan      читает zadachi.tsv, glavnye-zadachi.txt, снимки окон (rabochie.sqlite, только чтение) → файл-план vkl-plan.tsv + брифы vkl-brify/Zn.md. План правится руками.
  proba     сухой прогон на временном журнале: import → план → настоящий шаг будильника `epizody.shag` (режим ten) минута за минутой до T+65 → сколько тревог какого вида.
            Сравнивает «только import» и «import + план». Код выхода 1, если НОВАЯ после плана ≠ 0.
  primenit  пишет в БОЕВОЙ журнал: import_novaya (только для Z плана) → ОЧЕРЕДЬ (--mesto) / НАЗНАЧЕНА (--okno --brief) + ПРИНЯЛ (kto «директор: окно уже в работе (импорт)»).
            ID событий — vkl-<команда>-<Z>: повторный запуск ничего не дублирует. Ключи поручений nz — в файл 0600 (--nz-файл), в вывод не идут.

Допущения: окно «держит» Z, если в последнем снимке оно живое (не pusto, не uzel), снимок свежий (≤ 15 мин от самого нового) и в нём названа эта Z; одну Z держит ОДНО окно —
то, что держит её подряд дольше (вторые окна журнал не принимает: «одно окно на Z»), остальные перечислены в плане комментарием. Очередь: сперва «срочно» из реестра,
потом темы главных задач владельца по их порядку (glavnye-zadachi.txt, 1–2: /try; покраска к6/конвейер), потом остальные; внутри — по номеру Z. Место правится в плане руками.
Ничего не делает с окнами (вставка — только puls.py), ничего не убивает, ключ директора из командной строки не печатает.

  python3 tools/direktor/ad2/vkl_ochered.py plan   [--papka П] [--tsv …] [--glavnye …] [--baza …]
  python3 tools/direktor/ad2/vkl_ochered.py proba  [--papka П] [--tsv …] [--baza …]
  python3 tools/direktor/ad2/vkl_ochered.py primenit --dt @~/.local/state/remlab/direktor.klyuch [--papka П] [--nz-файл …]
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, 'db'), HERE]
import epizody as E  # noqa: E402
import rabochie as R  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402
import okna_imena  # noqa: E402

PAPKA = os.path.expanduser('~/remlab-logs/T-20261223-zhurnal-budilnik/vkl')
TSV = os.path.expanduser('~/.local/share/remlab/zadachi.tsv')
GLAVNYE = os.path.expanduser('~/.local/share/remlab/glavnye-zadachi.txt')
BAZA = os.path.expanduser('~/.local/state/remlab/ad2/rabochie.sqlite')
NZ_FAJL = os.path.expanduser('~/.local/state/remlab/vkl-nz-okna.tsv')
SVEZHO_SNIMOK_MIN = 15                # снимок окна старше самого нового больше чем на столько — окно не в счёт
ZHIVYE = ('zanyat', 'zhdyot', 'dialog', 'limit', 'ne_vidno')        # окно держит задачу; pusto (очищено) и uzel (машина не отвечает) — нет
OKNO = okna_imena.OKNO_RAB                       # Z127: имена окон — один источник (c3/c6/rab2 pakardev тоже)
RX_Z = re.compile(r'Z\d+')
KTO = 'директор: окно уже в работе (импорт)'
SHAGI_MIN = 65                        # сколько минут вперёд гоним будильник в сухом прогоне (хватает на НОВАЯ 15, ПРИНЯЛ 10, нет хода 30 и их повторы)
TEMY_KONVEJER = ('Меши', 'Модели', 'конвейер')
HEAD = ['Z', 'kak', 'okno', 'mesto', 'pct', 'tema', 'tekst', 'osnovanie']


def utc_now():
    return datetime.now(timezone.utc)


def t_(s):
    return R.dt(s)


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec='seconds')


def nomer(z):
    return int(re.search(r'\d+', z)[0])


# ── источники ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def otkrytye(tsv=TSV):
    """{Z: dict(pct, tema, tekst, sejchas, gde)} для открытых (< 100 %) Z реестра."""
    pct = ZZ.razbor_tsv(tsv)
    out = {}
    for ln in open(tsv, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if f and RX_Z.fullmatch(f[0]) and f[0] in pct and pct[f[0]] < 100:
            g = lambda i: f[i].strip() if len(f) > i else ''           # noqa: E731
            out[f[0]] = dict(pct=pct[f[0]], tema=g(1), tekst=g(2), sejchas=g(4), gde=g(6))
    return out


def glavnye_ranki(path=GLAVNYE):
    """Порядок главных задач владельца (строки «N · …» до «— прежний порядок») → (темы {тема: ранг}, Z {Z: ранг}). «/try» в строке — тема /try; «покраск|к6|конвейер» — темы Меши/Модели/конвейер."""
    temy, zz = {}, {}
    if not path or not os.path.isfile(path):
        return temy, zz
    for ln in open(path, encoding='utf-8'):
        if ln.startswith('# —'):
            break
        m = re.match(r'(\d+) · (.*)', ln)
        if not m:
            continue
        r_, tx = int(m[1]), m[2].lower()
        golova = tx.split('(')[0]                                          # тема — в заголовке строки: в скобках бывает «покраска на втором» из чужого порядка
        if '/try' in golova:
            temy.setdefault('/try', r_)
        if re.search(r'покраск|к6|конвейер', golova):
            for t in TEMY_KONVEJER:
                temy.setdefault(t, r_)
        for a, b in re.findall(r'z(\d+)(?:–z?(\d+))?', tx):
            for n in range(int(a), int(b or a) + 1):
                zz.setdefault(f'Z{n}', r_)
    return temy, zz


def okna_sejchas(c, svezho=SVEZHO_SNIMOK_MIN):
    """{Z: [dict(okno 'М/окно', s_ts, sost)]} — окна рабочих, что держат Z по последнему снимку; s_ts — с какого момента подряд (до суток назад). Первым — то, что держит дольше."""
    mx = c.execute('SELECT max(ts) FROM snimki').fetchone()[0]
    if not mx:
        return {}
    out = {}
    for m, okno, st, z in c.execute('SELECT mashina, okno, sostoyanie, zadacha FROM snimki WHERE ts = (SELECT max(ts) FROM snimki s2 WHERE s2.mashina = snimki.mashina AND s2.okno = snimki.okno)'
                                    ' AND ts >= ? ORDER BY mashina, okno', (iso(t_(mx) - timedelta(minutes=svezho)),)):
        if not OKNO.fullmatch(okno or '') or st not in ZHIVYE or not RX_Z.fullmatch(z or ''):
            continue
        s_ts = mx
        for ts, z2 in c.execute('SELECT ts, zadacha FROM snimki WHERE mashina=? AND okno=? AND ts >= ? ORDER BY ts DESC', (m, okno, iso(t_(mx) - timedelta(days=1)))):
            if z2 != z:
                break
            s_ts = ts
        out.setdefault(z, []).append(dict(okno=f'{m}/{okno}', s_ts=s_ts, sost=st))
    for z in out:
        out[z].sort(key=lambda x: (x['s_ts'], x['okno']))
    return out


# ── план ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def sostavit(otk, okna, temy, zz, reshenie=None):
    """→ (строки плана, вторые окна). Строка: dict(Z, kak 'naznacheno'|'ochered', okno, mesto, pct, tema, tekst, osnovanie).
    reshenie {Z: 'машина/окно'} — выбор директора, какое окно держит Z (когда её держат два): остальные окна Z — «вторые»."""
    rows, vtorye = [], []
    ochered = []
    reshenie = reshenie or {}
    for z in sorted(otk, key=nomer):
        o = otk[z]
        if z in reshenie:
            ok = reshenie[z]
            rest = [r for r in okna.get(z, []) if r['okno'] != ok]
            rows.append(dict(Z=z, kak='naznacheno', okno=ok, mesto='', pct=o['pct'], tema=o['tema'], tekst=o['tekst'], osnovanie=f'окно {ok} держит {z} по решению директора'))
            vtorye += [(r['okno'], z) for r in rest]
        elif z in okna:
            h, *rest = okna[z]
            rows.append(dict(Z=z, kak='naznacheno', okno=h['okno'], mesto='', pct=o['pct'], tema=o['tema'], tekst=o['tekst'],
                             osnovanie=f"окно {h['okno']} ({h['sost']}) держит {z} с {h['s_ts'][5:16].replace('T', ' ')} UTC"))
            vtorye += [(r['okno'], z) for r in rest]
        else:
            ochered.append(z)

    def klyuch(z):
        o = otk[z]
        r_ = 0 if 'срочно' in o['tekst'].lower() or 'срочно' in o['sejchas'].lower() else zz.get(z) or temy.get(o['tema']) or 9
        return (r_, nomer(z))
    for i, z in enumerate(sorted(ochered, key=klyuch), 1):
        r_ = klyuch(z)[0]
        osn = 'срочно в реестре' if r_ == 0 else f'главная владельца № {r_}' if r_ < 9 else 'по номеру'
        rows.append(dict(Z=z, kak='ochered', okno='', mesto=i, pct=otk[z]['pct'], tema=otk[z]['tema'], tekst=otk[z]['tekst'], osnovanie=f'{osn}; окна нет'))
    return rows, vtorye


def brif(row, gde):
    return (f"[импорт при включении журнала] {row['Z']} · {row['tema']} · {row['pct']} %\n\n"
            f"Окно {row['okno']} уже делает эту задачу (по снимкам окон). Запись приводит журнал к тому, что есть; нового задания это не меняет.\n"
            f"Суть: {row['tekst']}\n"
            f"Где бриф и ход: {gde or '—'}\n"
            f"Ход пиши командой `zadacha hod {row['Z']} «что → дальше»` (ключ поручения выдаёт директор отдельно).\n")


def zapisat_plan(rows, vtorye, papka, otk):
    os.makedirs(os.path.join(papka, 'vkl-brify'), exist_ok=True)
    p = os.path.join(papka, 'vkl-plan.tsv')
    with open(p, 'w', encoding='utf-8') as f:
        f.write('# План расстановки открытых Z перед vkl (python3 tools/direktor/ad2/vkl_ochered.py plan). Правится руками: kak = naznacheno|ochered; okno — «машина/окно»; mesto — место в очереди.\n')
        f.write('# Столбцы: ' + '\t'.join(HEAD) + '\n')
        for r in rows:
            f.write('\t'.join(str(r[k]).replace('\t', ' ').replace('\n', ' ') for k in HEAD) + '\n')
        for okno, z in vtorye:
            f.write(f'# вторая окно той же Z, в журнал не идёт: {okno} — {z}\n')
    for r in rows:
        if r['kak'] == 'naznacheno':
            with open(os.path.join(papka, 'vkl-brify', f"{r['Z']}.md"), 'w', encoding='utf-8') as f:
                f.write(brif(r, otk[r['Z']]['gde']))
    return p


def chitat_plan(p):
    rows = []
    for ln in open(p, encoding='utf-8'):
        if ln.startswith('#') or not ln.strip():
            continue
        f = ln.rstrip('\n').split('\t')
        f += [''] * (len(HEAD) - len(f))
        r = dict(zip(HEAD, f))
        if not RX_Z.fullmatch(r['Z']) or r['kak'] not in ('naznacheno', 'ochered'):
            raise ValueError(f'план: строка не читается: {ln.strip()[:80]}')
        if r['kak'] == 'naznacheno' and not re.fullmatch(r'[\w.-]+/' + okna_imena.RAB, r['okno']):
            raise ValueError(f"план: у {r['Z']} окно «{r['okno']}» — нужно «машина/окно»")
        if r['kak'] == 'ochered' and not re.fullmatch(r'\d+', r['mesto']):
            raise ValueError(f"план: у {r['Z']} нет места в очереди")
        rows.append(r)
    zs = [r['Z'] for r in rows]
    if len(set(zs)) != len(zs):
        raise ValueError('план: Z повторяется')
    oc = [r['okno'] for r in rows if r['kak'] == 'naznacheno']
    if len(set(oc)) != len(oc):
        raise ValueError('план: одно окно назначено двум Z')
    return rows


# ── применение (боевой и временный журнал — один код) ─────────────────────────────────────────────────────────────────────────────────────

def priglasit(rows, dt, d, papka, now, nz_fajl=None, tsv_pct=None):
    """Строки плана → команды журнала `d`. → список (команда, Z, итог); итог: ok | повтор | ОТКАЗ: …. Ключи nz → nz_fajl (0600)."""
    itog, nzs = [], []

    def D(cmd, z, id_=None, **kw):
        st, _ = ZZ.sostoyanie(d)
        zs = st['z'].get(z)
        a = dict(Z=z, dt=dt, ver=zs['ver'] if zs else 0, id=id_ or f'vkl-{cmd}-{z}', **kw)
        try:
            o = ZZ.vypolnit(cmd, a, d, now, otkuda='vkl_ochered')
            itog.append((cmd, z, 'повтор' if o.get('povtor') else 'ok'))
            return o
        except ZZ.Otkaz as ex:
            itog.append((cmd, z, f'ОТКАЗ: {str(ex)[:140]}'))
            return None
    for r in rows:
        z = r['Z']
        if (ZZ.sostoyanie(d)[0]['z'].get(z) or {}).get('status') is None:
            D('import_novaya', z, id_=f'import-{z}', tekst='импорт из zadachi.tsv')                  # тот же ID и состав, что у `zadacha import`: настоящий import потом ничего не дублирует
        else:
            itog.append(('import_novaya', z, 'уже в журнале'))
        if r['kak'] == 'ochered':
            D('ochered', z, mesto=int(r['mesto']), tekst='расстановка перед vkl')
            continue
        b = os.path.join(papka, 'vkl-brify', f'{z}.md')
        o = D('naznacheno', z, okno=r['okno'], brief=b)
        if not o:
            continue
        por, nz = o['poruchenie'], o['nz']
        try:
            p = ZZ.vypolnit('prinyal', dict(Z=z, nz=nz, poruchenie=por, otpechatok=o['otpechatok'][:12], kto=KTO, id=f'vkl-prinyal-{z}'), d, now, otkuda='vkl_ochered')
            itog.append(('prinyal', z, 'повтор' if p.get('povtor') else 'ok'))
        except ZZ.Otkaz as ex:
            itog.append(('prinyal', z, f'ОТКАЗ: {str(ex)[:140]}'))
        nzs.append((r['okno'], z, por, nz))
    if nz_fajl and nzs:
        os.makedirs(os.path.dirname(nz_fajl), exist_ok=True)
        fd = os.open(nz_fajl, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write('# окно\tZ\tпоручение\tключ поручения nz (--nz) — рабочему вставляет директор; в чат не копировать\n')
            for x in nzs:
                f.write('\t'.join(x) + '\n')
    return itog


# ── сухой прогон ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def kopiya_baza(src, dst):
    a = sqlite3.connect(f'file:{src}?mode=ro', uri=True)
    b = sqlite3.connect(dst)
    a.backup(b)
    a.close()
    return b


def idti(rab, d, now0, minut_vsego=SHAGI_MIN):
    """Гонит шаг будильника (ten) минута за минутой, окна рабочих не меняются (последний снимок повторяется). → {вид: (сколько эпизодов, первая минута)}."""
    ved = R.vedomost(rab)
    ten = os.path.join(os.path.dirname(d), 'ten.jsonl')
    pervye, itogo = {}, {}
    for m in range(minut_vsego + 1):
        now = now0 + timedelta(minutes=m)
        for v in ved:
            rab.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (iso(now), v['mashina'], v['panel'], v['okno'], v['sessiya'], v['sostoyanie'], v['zadacha'], v['osnovanie'], v['zhdyot_s']))
        v2 = [dict(v, ts=iso(now)) for v in ved]
        with rab:
            E.shag(rab, d, v2, now, 'ten', ten_log=ten)
        itogo = dict(rab.execute('SELECT vid, count(*) FROM epizody GROUP BY vid').fetchall())
        for vid in itogo:
            pervye.setdefault(vid, m)
    return {vid: (n, pervye[vid]) for vid, n in itogo.items()}


def proba(rows, papka, baza=BAZA, now0=None, minut_vsego=SHAGI_MIN):
    """Сухой прогон: два временных журнала (только import | import + план), общая копия базы рабочих. Боевые файлы не пишутся."""
    now0 = now0 or utc_now()
    otv = {}
    with tempfile.TemporaryDirectory(prefix='vkl-proba-') as tmp:
        for kak in ('import', 'plan'):
            d = os.path.join(tmp, kak, 'zz')
            os.makedirs(d)
            ZZ.vypolnit('nachat', dict(dt='proba', novyj='proba', id='nachalo'), d, now0 - timedelta(minutes=1))
            if kak == 'import':
                for r in rows:
                    ZZ.vypolnit('import_novaya', dict(Z=r['Z'], dt='proba', ver=0, id=f"import-{r['Z']}", tekst='импорт из zadachi.tsv'), d, now0)
            else:
                priglasit(rows, 'proba', d, papka, now0)
            rab = kopiya_baza(baza, os.path.join(tmp, kak, 'rabochie.sqlite'))
            E.zagruzit(rab)
            otv[kak] = idti(rab, d, now0, minut_vsego)
            st = ZZ.sostoyanie(d)[0]['z']
            otv[kak + '_statusy'] = {s: sum(1 for z in st.values() if z['status'] == s) for s in sorted({z['status'] for z in st.values()})}
            rab.close()
    return otv


def otchet(rows, vtorye, o, minut_vsego=SHAGI_MIN):
    L = []
    nz = sum(1 for r in rows if r['kak'] == 'naznacheno')
    L.append(f'Строк плана: {len(rows)} (НАЗНАЧЕНА+ПРИНЯЛ по окнам: {nz}; ОЧЕРЕДЬ: {len(rows) - nz}).')
    L.append('Статусы после плана: ' + ', '.join(f'{k} {v}' for k, v in o['plan_statusy'].items()))
    L.append(f'Тревоги будильника за {minut_vsego} мин после включения (режим ten, окна не меняются; «вид: сколько / с какой минуты»):')
    for kak, imya in (('import', 'только import (как сейчас)'), ('plan', 'import + план')):
        L.append(f'  {imya}: ' + ('; '.join(f'{v} {n}/с {p} мин' for v, (n, p) in sorted(o[kak].items())) or 'нет'))
    novaya = o['plan'].get('novaya', (0, None))[0]
    L.append(f"НОВАЯ после плана: {novaya} — {'✔' if novaya == 0 else '✘'}")
    if vtorye:
        L.append('Вторые окна той же Z (в журнал не идут): ' + '; '.join(f'{z} — {okno}' for okno, z in vtorye))
    return '\n'.join(L), novaya == 0


# ── командная строка ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def klyuch_iz(v):
    if v and v.startswith('@'):
        return open(os.path.expanduser(v[1:]), encoding='utf-8').read().strip()
    return v


def main(argv=None, out=None, now=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog='vkl_ochered')
    ap.add_argument('cmd', choices=('plan', 'proba', 'primenit'))
    ap.add_argument('--papka', default=PAPKA)
    ap.add_argument('--tsv', default=TSV)
    ap.add_argument('--glavnye', default=GLAVNYE)
    ap.add_argument('--baza', default=BAZA)
    ap.add_argument('--dt')
    ap.add_argument('--zhurnal', default=None, help='каталог боевого журнала (по умолчанию ZHURNAL_ZADACH_DIR или ~/.local/state/remlab/zhurnal-zadach)')
    ap.add_argument('--nz-fajl', default=NZ_FAJL)
    ap.add_argument('--okno', action='append', default=[], metavar='Z=машина/окно', help='plan: решение директора — какое окно держит Z (можно несколько раз)')
    x = ap.parse_args(argv)
    now = now or utc_now()
    plan_p = os.path.join(x.papka, 'vkl-plan.tsv')
    if x.cmd == 'plan':
        c = sqlite3.connect(f'file:{x.baza}?mode=ro', uri=True)
        otk = otkrytye(x.tsv)
        temy, zz = glavnye_ranki(x.glavnye)
        reshenie = {}
        for s in x.okno:
            m = re.fullmatch(r'(Z\d+)=([\w.-]+/' + okna_imena.RAB + ')', s)
            if not m or m[1] not in otk:
                print(f'ОТКАЗ: --okno «{s}»: нужно Zn=машина/окно, и Z открыта в реестре', file=sys.stderr)
                return 2
            reshenie[m[1]] = m[2]
        rows, vtorye = sostavit(otk, okna_sejchas(c), temy, zz, reshenie)
        p = zapisat_plan(rows, vtorye, x.papka, otk)
        print(f'план: {p} — {len(rows)} строк (НАЗНАЧЕНА {sum(1 for r in rows if r["kak"] == "naznacheno")}, ОЧЕРЕДЬ {sum(1 for r in rows if r["kak"] == "ochered")}); брифы — {x.papka}/vkl-brify', file=out)
        return 0
    try:
        rows = chitat_plan(plan_p)
    except (OSError, ValueError) as ex:
        print(f'ОТКАЗ: {ex}', file=sys.stderr)
        return 2
    if x.cmd == 'proba':
        o = proba(rows, x.papka, x.baza, now)
        vtorye = []
        for ln in open(plan_p, encoding='utf-8'):
            m = re.match(r'# вторая окно той же Z, в журнал не идёт: (\S.*) — (Z\d+)$', ln.strip())
            if m:
                vtorye.append((m[1], m[2]))
        t, ok = otchet(rows, vtorye, o)
        print(t, file=out)
        return 0 if ok else 1
    try:
        dt = klyuch_iz(x.dt)
    except OSError as ex:
        print(f'ОТКАЗ: ключ из файла не прочитан: {ex}', file=sys.stderr)
        return 2
    if not dt:
        print('ОТКАЗ: нужен --dt @путь_к_ключу_директора', file=sys.stderr)
        return 2
    d = x.zhurnal
    st, plohoj = ZZ.sostoyanie(d)
    if plohoj or not st['dt_h']:
        print('ОТКАЗ: журнал не начат или повреждён (сначала zadacha nachat / pochinit)', file=sys.stderr)
        return 2
    try:
        raznica = sorted(set(otkrytye(x.tsv)) - {r['Z'] for r in rows}, key=nomer)
    except OSError:
        raznica = []
    if raznica:
        print('внимание: в реестре открыты, а в плане нет (останутся без решения, через 15 мин после vkl — тревога «НОВАЯ»): ' + ', '.join(raznica), file=out)
    itog = priglasit(rows, dt, d, x.papka, now, x.nz_fajl)
    otk =[i for i in itog if i[2].startswith('ОТКАЗ')]
    print(f'записано: {sum(1 for i in itog if i[2] == "ok")}, повторов: {sum(1 for i in itog if i[2] == "повтор")}, уже в журнале: {sum(1 for i in itog if i[2] == "уже в журнале")}, отказов: {len(otk)}', file=out)
    for i in otk:
        print(f'  ОТКАЗ {i[0]} {i[1]}: {i[2][7:]}', file=out)
    if os.path.isfile(x.nz_fajl):
        print(f'ключи поручений окон — {x.nz_fajl} (0600; рабочим вставляешь ты, в чат не копировать)', file=out)
    return 1 if otk else 0


if __name__ == '__main__':
    sys.exit(main())
