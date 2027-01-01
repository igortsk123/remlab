#!/usr/bin/env python3
"""kopii_ochered.py — Z4340 («№1 копии ↔ очередь», план Астры napr6 01.01, TG 2296 владельца): связь уборщика копий Z4339 (`tools/ops/uborka_kopij_v3.py`) с очередью и окнами.

Что даёт (уборщик решает «снять ли», эта связка отвечает «чья копия, нужна ли она, занято ли окно, можно ли создать новую»):
  tablica    [--ochered F] [--json]   какие копии чьи: копия · окно · задача · состояние в очереди · SHA сдачи · нужна ли · можно ли использовать заново
  zanyatost  [--ochered F] [--json]   по окнам: взято / ждёт / на приёмке, сколько копий из 3, занято ли окно, какая копия свободна для новой задачи
  vzyat OKNO Z [--ochered F] [--json] окно берёт задачу: можно ли создать новую копию; свободно < 20 ГБ — НЕТ, пока не станет ≥ 30 ГБ (гистерезис, то же состояние, что у
                                      `sozdat` уборщика), задача берётся БЕЗ новой копии — работа в свободной копии окна; печатает «строка в ХОД: …» и пишет событие в журнал

Связь с очередью — тот же `ochered-rabochih spisok --json`, что у уборщика (файл или ssh). Копия = папка `<окно>-<Z…>` с `.git` в `~/remlab-wt` (имя и разбор — из уборщика, одно место правды).
Состояния задач очереди (`ochered_rabochih.py`): gotova → vzyata → na_priemke → prinyata | vozvrashchena; snyata. Копия нужна, пока задача в работе / ждёт / на приёмке / возвращена;
свободна — у принятой и снятой задачи (и чистая, иначе её архивирует уборщик); поезд c1, незнакомое имя и задача вне очереди — не трогать и не отдавать под новую работу.
Без rm, без --force; ничего не снимает и не создаёт (создаёт только `sozdat` уборщика)."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'ops'))
import uborka_kopij_v3 as U  # noqa: E402

# категория копии → нужна ли она сейчас (снимать и отдавать под новую задачу нельзя) и можно ли её использовать заново (если чистая)
NUZHNA = ('v-rabote', 'zhdet', 'na-priemke', 'vozvrat', 'poezd', 'neizvestnaya', 'net-v-ocheredi', 'gotova', 'neizvestnoe-sost')
SVOBODNA = ('prinyata', 'snyata')
ZHURNAL = 'kopii-ochered.jsonl'


PAKARDEV_SSH = os.environ.get('KOPII_PAKARDEV_SSH') or 'pakar@192.168.0.44'      # Z4368: флаг запрета читает выдача очереди (router) на pakardev, где живёт уборщик Z4339
SOST_UDALENNO = '~/.local/state/uborka-kopij-v3/sost.json'
TAJMAUT_SSH_S = 5
ZAPRET_POMETKA = 'без новой копии: работать в своей существующей (место < 20 ГБ)'


def zapret_udalenno(zapusk=subprocess.run, host=None, tajmaut=TAJMAUT_SSH_S):
    """Z4368: флаг «новые копии запрещены» (sost.json уборщика) с pakardev — ОДНО место ssh (BatchMode, ConnectTimeout, общий предел tajmaut с).
    → (True|False|None, причина): None — не проверен (ssh не ответил/ошибка/ответ не разобран); файла ещё нет — запрета нет (как у chitat_sost)."""
    try:
        r = zapusk(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=4', host or PAKARDEV_SSH, 'cat %s 2>/dev/null || echo {}' % SOST_UDALENNO],
                   capture_output=True, text=True, timeout=tajmaut)
    except subprocess.TimeoutExpired:
        return None, 'pakardev не ответил за %d с' % tajmaut
    except OSError as e:
        return None, 'ssh не запустился: %s' % str(e)[:80]
    if r.returncode != 0:
        return None, 'ssh до pakardev: код %s' % r.returncode
    try:
        s = json.loads(r.stdout or '{}')
    except ValueError:
        return None, 'ответ pakardev не разобран'
    return (bool(s.get('zapret')) if isinstance(s, dict) else False), ''


def zapisi_ochered(spisok):
    """`spisok --json` (список или {'zadachi'|'spisok': [...]}) → {'Z4310': запись}. Записи «-priemka» — отдельные задачи со своим номером, копий не имеют."""
    if isinstance(spisok, dict):
        spisok = spisok.get('zadachi') or spisok.get('spisok') or []
    r = {}
    for x in spisok:
        if isinstance(x, dict) and x.get('z'):
            r[str(x['z'])] = x
    return r


def _zz(ochered):
    """очередь в любом виде (список, {'zadachi'|'spisok': […]}, уже по номерам) → {'Z…': запись}"""
    if isinstance(ochered, dict) and 'zadachi' not in ochered and 'spisok' not in ochered and all(isinstance(v, dict) for v in ochered.values()):
        return ochered
    return zapisi_ochered(ochered)


def kategoriya(imya, zapis, poezd=U.POEZD_OKNA):
    """Что это за копия по очереди: poezd | neizvestnaya | net-v-ocheredi | v-rabote | zhdet | na-priemke | vozvrat | prinyata | gotova | snyata | neizvestnoe-sost."""
    okno, z = U.razobrat_imya(imya)
    if U.okno_imeni(imya) in poezd:
        return 'poezd'
    if okno is None:
        return 'neizvestnaya'
    if zapis is None:
        return 'net-v-ocheredi'
    s = zapis.get('sost')
    if s == 'vzyata':
        return 'zhdet' if zapis.get('zhdet_prichina') else 'v-rabote'
    return {'na_priemke': 'na-priemke', 'vozvrashchena': 'vozvrat', 'prinyata': 'prinyata', 'gotova': 'gotova', 'snyata': 'snyata'}.get(s, 'neizvestnoe-sost')


def tablica_kopij(korn, ochered, poezd=U.POEZD_OKNA, chistota=True):
    """[{kopiya, put, okno, z, kategoriya, sost, ispolnitel, chuzhaya, sha_sdachi, nuzhna, chistaya, mozhno_zanovo}] — одна строка на копию; порядок — по имени.
    `chuzhaya`: задачу в очереди ведёт другое окно (копия создана одним, задача ушла другому) — копия остаётся за окном по имени, но её владельца стоит уточнить.
    `mozhno_zanovo`: задача принята/снята и копия чистая (без правок, неотслеживаемого и ценного игнорируемого) — в ней можно начать новую задачу без новой копии."""
    zz = _zz(ochered)
    rows = []
    for imya, put in U.kopii(korn):
        okno, z = U.razobrat_imya(imya)
        zap = zz.get(z) if z else None
        kat = kategoriya(imya, zap, poezd)
        ispoln = (zap or {}).get('ispolnitel')
        chistaya = None
        if chistota and kat in SVOBODNA:
            st = U.sostoyanie_kopii(put)
            chistaya = not (st['otsl'] or st['neotsl'] or st['cennoe'])
        rows.append({
            'kopiya': imya, 'put': put, 'okno': okno or U.okno_imeni(imya), 'z': z, 'kategoriya': kat,
            'sost': (zap or {}).get('sost'), 'ispolnitel': ispoln,
            'chuzhaya': bool(ispoln and okno and ispoln != okno and kat not in ('poezd', 'neizvestnaya')),
            'sha_sdachi': U.sha_sdachi((zap or {}).get('rezultat')),
            'nuzhna': kat in NUZHNA, 'chistaya': chistaya, 'mozhno_zanovo': bool(kat in SVOBODNA and chistaya),
        })
    return rows


def zanyatost_okon(kopii_tab, ochered, pr=U.PRAVILA):
    """{окно: {vzyato: [Z], zhdet: [Z], na_priemke: [Z], priemki: [Z], zanyato, kopij, predel, mest, kopii: [имя], svobodnye: [имя]}}.
    `zanyato` — у окна есть взятая задача без пометки «жду» (ровно то, что запрещает вторую взятую: уникальный индекс очереди). Задачи «<Z>-priemka…» — проверки пула, копий не требуют."""
    zz = _zz(ochered)
    okna = {}

    def okno(o):
        return okna.setdefault(o, {'vzyato': [], 'zhdet': [], 'na_priemke': [], 'priemki': [], 'zanyato': False, 'kopij': 0, 'predel': pr['max_na_okno'],
                                   'mest': pr['max_na_okno'], 'kopii': [], 'svobodnye': []})
    for z, x in sorted(zz.items()):
        o = x.get('ispolnitel')
        if not o or not U.IMYA.match('%s-Z1' % o):
            continue
        if '-priemka' in z:
            if x.get('sost') == 'vzyata':
                okno(o)['priemki'].append(z)
            continue
        if x.get('sost') == 'vzyata':
            (okno(o)['zhdet'] if x.get('zhdet_prichina') else okno(o)['vzyato']).append(z)
        elif x.get('sost') == 'na_priemke':
            okno(o)['na_priemke'].append(z)
    for k in kopii_tab:
        if not k['okno'] or k['kategoriya'] in ('poezd', 'neizvestnaya'):
            continue
        r = okno(k['okno'])
        r['kopij'] += 1
        r['kopii'].append(k['kopiya'])
        if k['mozhno_zanovo']:
            r['svobodnye'].append(k['kopiya'])
    for r in okna.values():
        r['zanyato'] = bool(r['vzyato'])
        r['mest'] = max(0, r['predel'] - r['kopij'])
    return okna


def _zhurnal(papka, obj):
    U.dobavit_strokoj(os.path.join(papka, ZHURNAL), dict(obj, t=int(time.time())))


def reshenie_vzyat(okno, z, korn, ochered, papka=None, svobodno=None, pr=U.PRAVILA, poezd=U.POEZD_OKNA, zhdat_s=20, zapisat=True):
    """Окно берёт задачу. → {'novaya_kopiya': bool, 'kod': 0|3|4|7, 'prichina', 'svobodno_gb', 'zapret', 'ispolzovat': имя копии | None, 'stroka_hod'}.
    Пока свободно < gb_zapret (20 ГБ) — новая копия НЕЛЬЗЯ, до возврата gb_vosstanovit (30 ГБ): состояние запрета то же, что у `sozdat` (под тем же замком, гистерезис общий);
    задача берётся без новой копии — работа в свободной (принятая/снятая задача, чистая) копии окна; такой нет — ждать уборщика, копии не плодить.
    Код: 0 новую копию создавать можно (создаёт `uborka_kopij_v3 sozdat`); 4 запрет по диску; 3 у окна предел копий; 7 замок занят — осторожно: без новой копии."""
    papka = papka or U.sostoyanie_put()
    svobodno = svobodno or U.svobodno_gb
    if not re.fullmatch(r'[a-z]\d{1,2}', okno or '') or not re.fullmatch(r'Z\d+', z or ''):
        raise ValueError('окно вида p12 и задача вида Z4340')
    try:
        with U.Zamok(papka, zhdat_s=zhdat_s):
            sv = svobodno(korn)
            s = U.chitat_sost(papka)
            zapret = U.zapret_novyh(sv, s.get('zapret'), pr)
            if zapisat:
                s['zapret'] = zapret
                U.pisat_sost(papka, s)
            zamok = False
    except TimeoutError:
        sv, zapret, zamok = svobodno(korn), True, True
    tab = tablica_kopij(korn, ochered, poezd)
    svoi = [k for k in tab if k['okno'] == okno and k['kategoriya'] not in ('poezd', 'neizvestnaya')]
    svobodnye = [k['kopiya'] for k in svoi if k['mozhno_zanovo']]
    ispolzovat = svobodnye[0] if svobodnye else None
    if zamok:
        kod, novaya, prichina = 7, False, 'замок копий занят дольше %d с — новую копию не создаю, повторите' % zhdat_s
    elif zapret:
        kod, novaya = 4, False
        prichina = 'свободно %.1f ГБ — новые копии запрещены, пока не станет ≥ %d ГБ' % (sv, pr['gb_vosstanovit'])
    elif len(svoi) >= pr['max_na_okno']:
        kod, novaya = 3, False
        prichina = 'у окна %s уже %d копии (%s) — предел %d' % (okno, len(svoi), ', '.join(k['kopiya'] for k in svoi), pr['max_na_okno'])
    else:
        kod, novaya, prichina = 0, True, 'свободно %.1f ГБ, у окна %d из %d копий — новую копию создать можно' % (sv, len(svoi), pr['max_na_okno'])
    if novaya:
        hod = '%s → %s взята: новая копия разрешена (свободно %.1f ГБ, у окна %d из %d)' % (okno, z, sv, len(svoi), pr['max_na_okno'])
    elif ispolzovat:
        hod = '%s → %s взята БЕЗ новой копии: %s; работа в свободной копии %s' % (okno, z, prichina, ispolzovat)
    else:
        hod = '%s → %s взята БЕЗ новой копии: %s; свободной копии у окна нет — править не начинать, ждать уборщика (принятые копии снимет сам)' % (okno, z, prichina)
    r = {'okno': okno, 'z': z, 'novaya_kopiya': novaya, 'kod': kod, 'prichina': prichina, 'svobodno_gb': round(sv, 2), 'zapret': bool(zapret),
         'ispolzovat': None if novaya else ispolzovat, 'svobodnye_kopii': svobodnye, 'kopij_u_okna': len(svoi), 'stroka_hod': hod}
    if zapisat:
        _zhurnal(papka, {'dejstvie': 'vzyat', 'okno': okno, 'z': z, 'novaya': novaya, 'kod': kod, 'svobodno_gb': r['svobodno_gb'], 'ispolzovat': r['ispolzovat']})
    return r


def _tekst_tablicy(tab):
    return '\n'.join('%-22s %-4s %-7s %-14s %-9s %s%s' % (k['kopiya'], k['okno'] or '-', k['z'] or '-', k['sost'] or k['kategoriya'], (k['sha_sdachi'] or '-')[:9],
                                                           'нужна' if k['nuzhna'] else ('можно заново' if k['mozhno_zanovo'] else 'свободна, но есть правки'),
                                                           ' · задача у %s' % k['ispolnitel'] if k['chuzhaya'] else '') for k in tab)


def _tekst_okon(okna):
    r = []
    for o, v in sorted(okna.items()):
        r.append('%-4s %s · взято %s · жду %s · на приёмке %s · копий %d из %d%s' % (o, 'ЗАНЯТО' if v['zanyato'] else 'свободно', ','.join(v['vzyato']) or '-', ','.join(v['zhdet']) or '-',
                                                                                  ','.join(v['na_priemke']) or '-', v['kopij'], v['predel'], (' · свободные копии: ' + ','.join(v['svobodnye'])) if v['svobodnye'] else ''))
    return '\n'.join(r)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--korn', default=os.environ.get('UBORKA_V3_KORN') or os.path.expanduser('~/remlab-wt'))
    ap.add_argument('--papka', default=None, help='папка состояния уборщика (замок, sost.json, журнал)')
    sp = ap.add_subparsers(dest='cmd', required=True)
    for n in ('tablica', 'zanyatost', 'vzyat'):
        a = sp.add_parser(n)
        a.add_argument('--ochered', default=None, help='файл json из `ochered-rabochih spisok --json` (без него — по ssh)')
        a.add_argument('--json', action='store_true')
        if n == 'vzyat':
            a.add_argument('okno')
            a.add_argument('z')
    ns = ap.parse_args(argv)
    try:
        och = U.zagruzit_ochered(ns.ochered)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
        if ns.cmd != 'vzyat':
            print('kopii-ochered: очередь недоступна (%s)' % e)
            return 2
        och = []          # очередь не ответила: запрет по диску всё равно действует; свободной копии без очереди не угадываем
        print('kopii-ochered: очередь недоступна (%s) — свободных копий без неё не назову' % e, file=sys.stderr)
    if ns.cmd == 'vzyat':
        try:
            r = reshenie_vzyat(ns.okno, ns.z, ns.korn, och, ns.papka)
        except ValueError as e:
            print(e)
            return 5
        print(json.dumps(r, ensure_ascii=False, indent=1) if ns.json else r['prichina'])
        print('строка в ХОД: ' + r['stroka_hod'])
        return 0
    tab = tablica_kopij(ns.korn, och)
    if ns.cmd == 'tablica':
        print(json.dumps(tab, ensure_ascii=False, indent=1) if ns.json else _tekst_tablicy(tab))
        return 0
    okna = zanyatost_okon(tab, och)
    print(json.dumps(okna, ensure_ascii=False, indent=1) if ns.json else _tekst_okon(okna))
    return 0


if __name__ == '__main__':
    sys.exit(main())
