#!/usr/bin/env python3
"""ВХОД журнала задач: слово владельца → задача или НЕ-ЗАДАЧА (план советника v2.2 § 2, § 9.1).

Решение сперва пишется в журнал задач (`zadacha novaya Zn --tg машина/бот/номер/ревизия …`, `privyazat`, `ne-zadacha`), и ТОЛЬКО потом закрывается строка журнала
владельца (`zhurnal-vladeltsa zakryt`, у каждой машины он свой) адресом «задача Zn» или «разобрано <причина>». Сверка идёт в обе стороны на каждом проходе будильника:
  • TG стоит в журнале задач, а строка владельца не закрыта → закрыть (команда могла оборваться между записью и закрытием);
  • строка закрыта «задача Zn», а у Zn в журнале этого TG нет → эпизод «адрес без записи»;
  • строка закрыта «разобрано …», а события НЕ-ЗАДАЧА с этим TG нет → эпизод «разобрано без НЕ-ЗАДАЧИ» (закрыть словом «разобрано» без следа — лазейка);
  • строка владельца не закрыта дольше порога (после запуска журнала) → эпизод `vhod` (напоминания 5/10/20 мин, дальше раз в час; срока давности нет).
Ключ строки — машина/бот/номер/ревизия. Журнал владельца ревизий не ведёт, физическая строка — (машина, бот, номер); ревизия хранится в журнале задач и в ключе, но по строке не сверяется.
Читает журналы машин по ssh хвостом (≤ TAIL_BAJT) и сам их не пишет: закрывает только штатной командой `zhurnal-vladeltsa zakryt`. Всё внешнее (ssh, время) подставляется — тесты без сети."""
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kto as KTO  # noqa: E402

ZHURNAL_VLADELTSA = '$HOME/.local/bin/zhurnal-vladeltsa'
FAJL = '$HOME/.local/state/remlab/owner-journal/journal.jsonl'
TAIL_BAJT = 800000
RX_TG = re.compile(r'([\w.-]+)/([\w.-]+)/(\d+)/(\d+)')
RX_ADRES_Z = re.compile(r'^задача\s+(Z\d+)\b')
VHOD_PORYADOK_MIN = (5, 10, 20)            # напоминания, дальше — раз в VHOD_SHAG_MIN
VHOD_SHAG_MIN = 60


def razobrat_tg(tg):
    m = RX_TG.fullmatch(tg or '')
    if not m:
        raise ValueError(f'ключ «{tg}»: нужно машина/бот/номер/ревизия')
    return m[1], m[2], int(m[3]), int(m[4])


def komanda(mashina, sh, mashiny=None):
    host = (mashiny or KTO.MASHINY)[mashina].ssh
    return ['bash', '-c', sh] if host is None else ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', host, sh]


def zakryt_vhod(tg, adres, run=subprocess.run, mashiny=None):
    """Закрыть строку владельца штатной командой на её машине. → '' — закрыта, иначе причина (повторить сверкой)."""
    try:
        m, bot, nomer, rev = razobrat_tg(tg)
        sh = f'{ZHURNAL_VLADELTSA} --bot {shlex.quote(bot)} zakryt {nomer} {shlex.quote(adres)}'
        r = run(komanda(m, sh + f' --rev {rev}', mashiny), capture_output=True, encoding='utf-8', errors='replace', timeout=60)     # именно ту редакцию, что видел директор: пришла правка — команда откажет (код 3), перечитать
        if r.returncode == 2 and rev == 0 and 'unrecognized arguments' in (r.stderr or ''):                                          # старая команда без --rev: правки в журнал ещё не пишутся (плагин без патча), гонке неоткуда взяться
            r = run(komanda(m, sh, mashiny), capture_output=True, encoding='utf-8', errors='replace', timeout=60)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as e:
        return f'{type(e).__name__}: {e}'[:200]
    return '' if r.returncode == 0 else f'код {r.returncode}: {(r.stderr or r.stdout or "").strip()[-160:]}'


def svernut_vladeltsa(tekst):
    """Журнал владельца (jsonl: msg / tekst / zakryt) → {(бот, номер): dict(ts, adres, closed_ts, nachalo)}. Первая строка хвоста может быть оборвана — пропускается."""
    rows = {}
    for ln in tekst.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(e, dict) or not isinstance(e.get('id'), int):
            continue
        k, t = (str(e.get('bot', '')), e['id']), e.get('t')
        if t == 'msg':
            rows.setdefault(k, dict(ts=e.get('ts'), adres=None, closed_ts=None, nachalo=e.get('nachalo', '')))
        elif k in rows and t == 'zakryt':
            rows[k]['adres'], rows[k]['closed_ts'] = e.get('adres'), e.get('ts')
        elif k in rows and t == 'tekst' and e.get('nachalo'):
            rows[k]['nachalo'] = e['nachalo']
    return rows


def chitat_vhody(mashiny_spisok, run=subprocess.run, mashiny=None):
    """→ ({(машина, бот, номер): строка}, {машина: причина}) — по каждой названной машине. Не прочиталась — в «недоступных»: по ней вывода «нет» не делаем."""
    out, nedostupno = {}, {}
    for m in mashiny_spisok:
        try:
            r = run(komanda(m, f'tail -c {TAIL_BAJT} {FAJL}', mashiny), capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        except (KeyError, OSError, subprocess.SubprocessError) as e:
            nedostupno[m] = f'{type(e).__name__}: {e}'[:120]
            continue
        if r.returncode != 0:
            nedostupno[m] = f'код {r.returncode}: {(r.stderr or "").strip()[-100:]}'
            continue
        for (bot, nomer), row in svernut_vladeltsa(r.stdout).items():
            out[(m, bot, nomer)] = row
    return out, nedostupno


def _klyuchi(tg_spisok):
    out = set()
    for tg in tg_spisok:
        try:
            m, bot, nomer, _ = razobrat_tg(tg)
        except ValueError:
            continue
        out.add((m, bot, nomer))
    return out


def dt_(s):
    d = datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def sverka(zst, vhody, s_ts, now):
    """zst — состояние журнала задач; vhody — chitat_vhody (машина, которая не прочиталась, строк не даёт — по ней ни закрытия, ни вывода «нет»); s_ts — начало журнала задач (старее — историческое, не трогаем).
    → dict(zakryt=[(tg, адрес)], rashozhdeniya=[dict(vid, klyuch, chto)], ne_razobrano=[dict(klyuch, vozrast_min, nachalo)])."""
    zakryt, rash, neraz = [], [], []
    tg_z, tg_nz = {}, {}
    for z, zs in zst['z'].items():
        for tg in zs['tg']:
            try:
                m, bot, nomer, _ = razobrat_tg(tg)
            except ValueError:
                continue
            tg_z[(m, bot, nomer)] = (z, tg)
    otmeneny = {k for k, (z, _) in tg_z.items() if zst['z'][z]['status'] == 'OTMENENA'}            # слово владельца → отмена задачи: тоже законное «разобрано»
    for tg, prichina in zst['ne_zadacha'].items():
        try:
            m, bot, nomer, _ = razobrat_tg(tg)
        except ValueError:
            continue
        tg_nz[(m, bot, nomer)] = (tg, prichina)
    for k, (z, tg) in sorted(tg_z.items()):                                              # журнал → строка: закрыть незакрытое
        row = vhody.get(k)
        if not row or row['adres']:
            continue
        zakryt.append((tg, f'задача {z}'))
    for k, (tg, prichina) in sorted(tg_nz.items()):
        row = vhody.get(k)
        if not row or row['adres']:
            continue
        zakryt.append((tg, f'разобрано {prichina}'))
    for k, row in sorted(vhody.items()):
        kl = '/'.join(str(x) for x in k)
        ad = row['adres'] or ''
        zakr = row.get('closed_ts')
        poslezhe = bool(zakr) and dt_(zakr) >= dt_(s_ts)
        mz = RX_ADRES_Z.match(ad)
        if mz and poslezhe and not (k in tg_z and tg_z[k][0] == mz[1]):                 # строка → журнал: адрес без записи
            rash.append(dict(vid='adres_bez_zapisi', klyuch=kl, chto=f'строка закрыта «{ad}», а у {mz[1]} в журнале задач этого TG нет'))
        elif ad.startswith('разобрано') and poslezhe and k not in tg_nz and k not in otmeneny:
            rash.append(dict(vid='razobrano_bez_ne_zadachi', klyuch=kl, chto='строка закрыта «разобрано …», а события НЕ-ЗАДАЧА с этим TG в журнале нет'))
        elif not ad and row.get('ts') and dt_(row['ts']) >= dt_(s_ts) and k not in tg_z and k not in tg_nz:
            neraz.append(dict(klyuch=kl, vozrast_min=int((now - dt_(row['ts'])).total_seconds() // 60), nachalo=row.get('nachalo', '')[:80]))
    return dict(zakryt=zakryt, rashozhdeniya=rash, ne_razobrano=neraz)


def porog_vhoda(mn):
    """Какой порог напоминания пройден строкой, ждущей mn минут: 5/10/20, дальше каждый час (срока давности нет). → число (ключ порога) | None."""
    kand = [p for p in VHOD_PORYADOK_MIN if mn >= p]
    if mn >= VHOD_PORYADOK_MIN[-1] + VHOD_SHAG_MIN:
        kand.append(VHOD_PORYADOK_MIN[-1] + VHOD_SHAG_MIN * ((mn - VHOD_PORYADOK_MIN[-1]) // VHOD_SHAG_MIN))
    return kand[-1] if kand else None


def primenit(zst, s_ts, now, nuzhno_zakryt=True, run=subprocess.run, mashiny=None, mashiny_spisok=('pakardev', 'common', 'algor')):
    """Один проход: прочитать, закрыть что можно, вернуть сверку. → dict(sverka, zakryto=[…], ne_zakryto=[(tg, причина)], nedostupno)."""
    vhody, ned = chitat_vhody(mashiny_spisok, run, mashiny)
    sv = sverka(zst, vhody, s_ts, now)
    zakryto, ne_zakryto = [], []
    if nuzhno_zakryt:
        for tg, adres in sv['zakryt']:
            pr = zakryt_vhod(tg, adres, run, mashiny)
            (ne_zakryto.append((tg, pr)) if pr else zakryto.append(tg))
    return dict(sverka=sv, zakryto=zakryto, ne_zakryto=ne_zakryto, nedostupno=ned)
