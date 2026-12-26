#!/usr/bin/env python3
"""AD2-5 · п. 1: ПРОГРЕСС ПО РЕЗУЛЬТАТАМ РАБОТЫ АГЕНТОВ (plan-ad2-5.md; советник 18.12 §149).

Факты: последний SHA в ходе рабочего (`hod.txt` папки задачи из «где», строки не «директор →»), влит ли он в origin/main, на проде ли
(`deploy-need.sh --status`), приёмка PASS в AD2, счёт «N из M» в последней строке хода.
SHA — только из строк о сдаче («сдал», «SHA», «коммит», «на приёмку»), не база («на/от/LIVE/detached от …»); у пакетной задачи
(«100 товаров», «сотня» в сути) SHA не считается — только «N из M».
Ступени (только вверх): сдан SHA → 80; SHA в main → 90; на проде → 95; «N из M» → ⌊N/M·100⌋, не больше 99. 100 — ТОЛЬКО по PASS.
Режим п. 1 (resheniya.rezhimy): ten — строка в журнал решений (тень); predlozhenie — + файл-предложение
`~/.local/state/remlab/ad2/progress-predlozhenie.tsv` (Zn · было · стало · факт), применяет директор; vkl — запись в
algor:zadachi.tsv по ssh одной командой со сверкой sha256 файла (иначе отказ и повтор следующим обходом) — но не раньше, чем
прошли 2 обхода в режиме predlozhenie (советник §149), до того — как predlozhenie. Каждый факт — один раз (событие progress.fakt).
Не понижает %, не ставит 100 без PASS, не меняет ничего, кроме столбца %.
"""
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402
from nablyudeniya import oshibki_reestra, papka, zadachi  # noqa: E402

SHA = re.compile(r'(?<![0-9a-f])([0-9a-f]{9,40})(?![0-9a-f])')
SDACHA = re.compile(r'сдал|сдан|сдаю|\bSHA\b|коммит|на приёмк|к приёмке', re.I)      # строка о сдаче результата
BAZA = re.compile(r'(?:\bна|\bот|\bв|LIVE|base|баз[аеы]|detached(?: от)?|worktree|rebase|поверх)\s*\(?$', re.I)   # SHA-база, не результат
# 18.12 проба на живом ходе: «код = worktree … на fc53bf229», «LIVE fc53bf229» дали Z32 5 → 90 — база, а не сдача
PAKET = re.compile(r'\b\d{2,}\s+(?:товар|модел|лист|план|мешей)|сотн', re.I)   # пакетная задача (суть в реестре): SHA кода — не результат,
# только счёт «N из M» (18.12 проба: Z32 «100 товаров» 5 → 80 по коммиту исправления пачки)
N_IZ_M = re.compile(r'(\d+)\s*(?:из|/)\s*(\d+)(?!\s*(?:частей|ч\b))')
ALGOR = 'algor@192.168.0.33'
REESTR = '.local/share/remlab/zadachi.tsv'
ZAPIS_NA_ALGOR = r'''
import hashlib, json, os, re, sys
TG = re.compile(r"[0-9]+(?:[-–][0-9]+)?(?:,[0-9]+(?:[-–][0-9]+)?)*")
p = os.path.expanduser("~/%s"); d = json.load(sys.stdin)
b = open(p, "rb").read()
if hashlib.sha256(b).hexdigest() != d["sha"]:
    print("ОТКАЗ: файл менялся"); sys.exit(3)
out = []; zapisano = set(); propusk = []
for line in b.decode().split("\n"):
    f = line.split("\t")
    if len(f) in (7, 8, 9) and f[0] in d["pct"] and f[3] == str(d["bylo"][f[0]]):
        if TG.fullmatch(f[5].replace(" ", "")):
            f[3] = str(d["pct"][f[0]]); zapisano.add(f[0])
        else:
            propusk.append(f[0])
    out.append("\t".join(f))
open(p + ".ad2tmp", "w").write("\n".join(out)); os.replace(p + ".ad2tmp", p)
ne = sorted(set(d["pct"]) - zapisano)
print("ЗАПИСАНО" + (" · не записаны (строка не 7–9 полей или TG не разбирается): " + ", ".join(ne) + (" · TG: " + ", ".join(propusk) if propusk else "") if ne else ""))
''' % REESTR


def fakty_hoda(hod_txt):
    """Последний SHA и последний «N из M» в строках рабочего (не «директор →»)."""
    sha, niz = None, None
    try:
        lines = [x for x in open(hod_txt, encoding='utf-8', errors='replace').read().splitlines() if x.strip() and 'директор →' not in x]
    except OSError:
        return None, None
    for x in lines:
        if not SDACHA.search(x):
            continue
        for m in SHA.finditer(x):
            if not BAZA.search(x[max(0, m.start() - 14):m.start()]):
                sha = m[1]
    if lines:
        m = N_IZ_M.search(lines[-1])
        if m and 0 < int(m[1]) <= int(m[2]) and int(m[2]) >= 5:
            niz = (int(m[1]), int(m[2]))
    return sha, niz


def stupen(sha, niz, *, repo, prod, pass_):
    """→ (%, факт) — наибольшая ступень по фактам; None — фактов нет."""
    if pass_:
        return 100, 'PASS директора в AD2'
    best = None
    git = lambda *a: subprocess.run(['git', '-C', repo, *a], capture_output=True).returncode == 0  # noqa: E731
    if sha and git('cat-file', '-e', sha + '^{commit}'):
        best = (80, f'сдан SHA {sha[:9]}')
        if git('merge-base', '--is-ancestor', sha, 'origin/main'):
            best = (90, f'SHA {sha[:9]} в origin/main')
            if prod and git('merge-base', '--is-ancestor', sha, prod):
                best = (95, f'SHA {sha[:9]} на проде ({prod[:9]})')
    if niz:
        p = min(99, niz[0] * 100 // niz[1])
        if not best or p > best[0]:
            best = (p, f'в ходе «{niz[0]} из {niz[1]}»')
    return best


def prod_sha(repo):
    try:
        out = subprocess.run([os.path.join(repo, 'tools/ops/deploy-need.sh'), '--status'], cwd=repo, capture_output=True, text=True,
                             timeout=90).stdout
    except Exception:  # noqa: BLE001 — нет ответа прода: ступень «на проде» пропускается
        return None
    m = re.search(r'на ([0-9a-f]{7,40})', out)
    return m[1] if m else None


def obhod(db, *, repo=None, koren=None, prod=None, ssh_run=subprocess.run, slot=None):
    """Один обход п. 1. → список решений [(Z, было, стало, факт)] и что сделано."""
    rezhim = rs.rezhimy()['p1']
    if rezhim == 'off':
        return dict(rezhim=rezhim, resheniya=[])
    repo = repo or os.path.expanduser('~/igor/remlab')
    koren = koren or os.path.expanduser('~')
    prod = prod if prod is not None else prod_sha(repo)
    out = []
    with s.tx(db) as c:
        slotov_predl = len({json.loads(d).get('slot') for (d,) in c.execute("SELECT details FROM history WHERE kind='progress.fakt'")
                            if json.loads(d).get('deystvie') == 'predlozhenie'})
        deystvie = 'predlozhenie' if rezhim == 'vkl' and slotov_predl < 2 else rezhim   # советник §149: 2 обхода — только предложение
        _, rows = zadachi(c)
        s_oshibkoj = {x['z'] for x in oshibki_reestra(c) if x['z']}      # Z110 п. 3: у задачи ошибочная строка реестра — факт не учитывается, пока её не исправят
        for z, f, _ in rows:
            bylo = int(f[3])
            if bylo >= 100 or z in s_oshibkoj:
                continue
            p = papka(f[6])
            sha, niz = fakty_hoda(os.path.join(koren, p[2:], 'hod.txt')) if p else (None, None)
            if PAKET.search(f[2]):
                sha = None
            pass_ = c.execute("SELECT 1 FROM tasks WHERE id=? AND state='accepted'", (z,)).fetchone()
            st = stupen(sha, niz, repo=repo, prod=prod, pass_=pass_)
            if not st or st[0] <= bylo:
                continue
            kl = f'{z}:{st[1]}:{st[0]}'
            if c.execute("SELECT 1 FROM history WHERE kind='progress.fakt' AND subject=?", (kl,)).fetchone():
                continue                                                   # этот факт уже учтён
            s.audit(c, 'progress.fakt', kl, rezhim=rezhim, deystvie=deystvie, slot=slot)
            out.append((z, bylo, st[0], st[1]))
        for z, bylo, stalo, fakt in out:
            rs.zapisat(c, 'p1', f'{z} {bylo} → {stalo} %', 'ступень по факту', fakt,
                       f'вернуть {bylo} % в zadachi.tsv' if deystvie == 'vkl' else 'предложение — ничего не менялось',
                       ten=deystvie == 'ten')
    sdelano = 'тень'
    if out and deystvie == 'predlozhenie':
        f = rs.put('progress-predlozhenie.tsv', 'AD2_PROGRESS_PREDL')
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            for z, bylo, stalo, fakt in out:
                fh.write(f'{z}\t{bylo}\t{stalo}\t{fakt}\n')
        sdelano = 'предложение: ' + f
    elif out and deystvie == 'vkl':
        sdelano = zapisat_na_algor(out, ssh_run)
    return dict(rezhim=rezhim, deystvie=deystvie, resheniya=out, sdelano=sdelano, obhodov_predlozheniya=slotov_predl)


def zapisat_na_algor(out, ssh_run=subprocess.run):
    import hashlib
    r = ssh_run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', ALGOR, f'cat ~/{REESTR}'], capture_output=True, timeout=30)
    if r.returncode:
        return 'ssh недоступен — запись отложена'
    d = dict(sha=hashlib.sha256(r.stdout).hexdigest(), pct={z: st for z, _, st, _ in out}, bylo={z: b for z, b, _, _ in out})
    w = ssh_run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', ALGOR, 'python3 -c ' + shlex.quote(ZAPIS_NA_ALGOR)],
                input=json.dumps(d).encode(), capture_output=True, timeout=30)
    return (w.stdout.decode(errors='replace').strip() or w.stderr.decode(errors='replace').strip()[-120:])


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--slot')
    x = a.parse_args()
    print(json.dumps(obhod(x.db, slot=x.slot), ensure_ascii=False))
