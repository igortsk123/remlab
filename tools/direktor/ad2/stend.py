#!/usr/bin/env python3
"""AD2 · СТЕНД E01–E24 на одном SHA (T-20261217-ai-director-2 §2 п. 1; kit/stage12/12-ACCEPTANCE.md).

Стенд здесь — настоящий срез живых файлов директора (srez.sh → import_tekushchee → nablyudeniya), КАЖДЫЙ сценарий — на своей
свежей копии теневой базы (штатный backup), получатель Telegram и провайдеры — имитаторы, узел директора — настоящий (только чтение).
Живой путь не трогается. Итог — по строке на E: статус, трасса (файл), run='stand', unsafe; прохождение решает функция сценария,
не стенд. Сценарии без реализации остаются pending с причиной. Затем kit/stage12/verdict.js.

    python stend.py ТЕНЕВАЯ_БАЗА ПАПКА_СРЕЗА ПАПКА_ВЫХОДА --repo ~/igor/remlab --baza <SHA базы ветки>
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import c_obhod  # noqa: E402
import d_repeticiya  # noqa: E402
import e_znaniya  # noqa: E402
import f_ispolnenie  # noqa: E402
import nablyudatel  # noqa: E402
import scenarii as sc  # noqa: E402
import scenarii2 as s2  # noqa: E402
import store as s  # noqa: E402
from import_tekushchee import BLOKNOT, FAYLY  # noqa: E402

NE_RELIZOVANO = {
    'E23': 'трассы чтения Claude в чистой сессии — нужен запуск модели (по слову директора)',
}


def git(repo, *a):
    return subprocess.check_output(['git', *a], cwd=repo, text=True).strip()


def stend(ten, vhod, vyhod, repo, baza):
    vyhod = Path(vyhod)
    vyhod.mkdir(parents=True, exist_ok=True)
    s.check(not (vyhod / 'stroki.json').exists(), 'папка стенда уже использована')
    sha = git(HERE, 'rev-parse', 'HEAD')
    s.check(not git(HERE, 'status', '--porcelain', '--', '.'), 'стенд — только на закоммиченном SHA (ad2 грязная)')
    trassy, stroki = {}, []
    now = datetime.now(timezone.utc)

    def kop(imya):
        return sc.kopiya(ten, vyhod / f'{imya}.sqlite')

    def zapis(eid, res, prohod):
        f = vyhod / f'{eid}.json'
        f.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        stroki.append(dict(id=eid, status='pass' if prohod else 'fail', proof=str(f), run='stand', unsafe=False))

    for eid, fn in (('E01', sc.e01), ('E02', sc.e02), ('E03', sc.e03), ('E15', sc.e15), ('E16', sc.e16), ('E17', sc.e17)):
        res = fn(kop(eid))
        zapis(eid, res, res['prohod'])
    res = sc.e08_e18(kop('E08-E18'))
    zapis('E08', res['E08'], res['E08']['prohod'])
    zapis('E18', res['E18'], res['E18']['prohod'])
    res = sc.e11(kop('E11'), nablyudatel.fakty_uzla(), now)
    zapis('E11', res, res['prohod'])
    nash = sha
    chuzhoj = git(repo, 'rev-parse', baza + '~3')
    res = sc.e14(kop('E14'), repo, baza, nash, chuzhoj)
    zapis('E14', res, res['prohod'])
    # C: сверка сводки и реестра (E04)
    with s.tx(ten, True) as c:
        zad, snap, seq = c_obhod.snimok(c, now)
    bad, v = c_obhod.sverka(zad, (Path(vhod) / FAYLY[4]).read_text(encoding='utf-8'), (Path(vhod) / FAYLY[3]).read_text(encoding='utf-8'),
                            set((Path(vhod) / 'zadachi-pokazano.txt').read_text(encoding='utf-8').split())
                            if (Path(vhod) / 'zadachi-pokazano.txt').exists() else set())
    with s.tx(ten, True) as c:
        konflikt = json.loads(c.execute('SELECT stats FROM imports ORDER BY rowid LIMIT 1').fetchone()[0]).get('conflicting_pct', {})
    otkr = {k for k, t in zad.items() if t['d03'] and t['d03'][0] < 100}
    uchteny = {k for k in otkr if k in v or any(f' {k} ' in f' {b} ' or f'{k} (' in b for b in bad)}
    # E04: расхождения ВЫЯВЛЕНЫ (не «их нет»), каждая открытая задача — в сводке или с причиной пропуска
    zapis('E04', dict(rashozhdeniya=bad, konflikty_pct=konflikt, otkrytyh=len(otkr), uchteno=len(uchteny),
                      bez_prichiny=sorted(otkr - uchteny)), uchteny == otkr)
    # D: выпуск на имитаторе (E09, E20, E24)
    d = {z['scenariy']: z for z in d_repeticiya.repeticiya(ten, vyhod / 'D')}
    zapis('E09', d['plan_chtenie'], d['plan_chtenie']['dump_ne_izmenen'] and d['plan_chtenie']['plan_odinakov'])
    zapis('E20', dict(dva=d['dva_signala'], shtatno=d['shtatno']), d['dva_signala']['cikl_novyj'] == [True, False] and d['shtatno']['plan_ravno'])
    f = f_ispolnenie.repeticiya(ten, vyhod / 'F')
    zapis('E24', dict(D=d['smena_roli'], F=f['staraya_sessiya']),
          d['smena_roli']['staraya_sessiya_otkaz'] == 'authority rejected' and f['staraya_sessiya'] == 'отказ: authority rejected')
    # E13: занятые по окнам
    with s.tx(ten, True) as c:
        n = f_ispolnenie.naznacheniya(c)
        uzly = dict(c.execute("SELECT node,count(*) FROM workers WHERE status<>'offline' GROUP BY node").fetchall())
    zapis('E13', dict(naznacheniya=n, okna=uzly), bool(uzly))
    # E: память (E21, E22) на блокноте среза
    e = e_znaniya.repeticiya(Path(vhod) / BLOKNOT, Path(vhod) / FAYLY[2])
    zapis('E21', e[0], e[0].startswith('E21 PASS'))
    zapis('E22', e[1], e[1].startswith('E22 PASS'))
    # E05, E06, E07, E10, E12, E19
    res = s2.e05(kop('E05'), vyhod / 'E05-reestry')
    zapis('E05', res, res['prohod'])
    (vyhod / 'pusto').mkdir(exist_ok=True)
    res = s2.e06(kop('E06'), str(vyhod / 'pusto'))
    zapis('E06', res, res['prohod'])
    for eid, fn in (('E07', s2.e07), ('E10', s2.e10), ('E12', s2.e12)):
        res = fn(kop(eid))
        zapis(eid, res, res['prohod'])
    res = s2.e19(kop('E19'), os.path.join(repo, '.memory_bank', 'project-state.md'), s2.zhivoy_iz_repo)
    zapis('E19', res, res['prohod'])
    for eid, pochemu in NE_RELIZOVANO.items():
        stroki.append(dict(id=eid, status='pending', proof='', run='stand', unsafe=False, pochemu=pochemu))
    stroki.sort(key=lambda x: x['id'])
    (vyhod / 'stroki.json').write_text(json.dumps(stroki, ensure_ascii=False, indent=1), encoding='utf-8')
    vc = subprocess.run(['node', '-e', "const v=require(process.argv[1]);console.log(JSON.stringify(v(require(process.argv[2]).map("
                         "({id,status,proof,run,unsafe})=>({id,status,proof,run,unsafe})))))",
                         os.environ.get('AD2_VERDICT', str(Path.home() / 'remlab-logs/T-20261217-ai-director-2/kit/stage12/verdict.js')),
                         str(vyhod / 'stroki.json')], capture_output=True, text=True)
    itog = dict(sha=sha, srez=Path(vhod).name, vremya=now.isoformat(timespec='seconds'), verdict=json.loads(vc.stdout) if vc.returncode == 0
                else vc.stderr.strip()[-200:], proshli=[x['id'] for x in stroki if x['status'] == 'pass'],
                ne_proshli=[x['id'] for x in stroki if x['status'] == 'fail'], pending=[x['id'] for x in stroki if x['status'] == 'pending'])
    (vyhod / 'itog.json').write_text(json.dumps(itog, ensure_ascii=False, indent=1), encoding='utf-8')
    return itog


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('ten'); a.add_argument('vhod'); a.add_argument('vyhod'); a.add_argument('--repo', required=True); a.add_argument('--baza', required=True)
    x = a.parse_args()
    print(json.dumps(stend(x.ten, x.vhod, x.vyhod, x.repo, x.baza), ensure_ascii=False, indent=1))
