#!/usr/bin/env python3
"""УДАЛЕНИЕ ПО СПИСКУ — только через защиту blok1.protected (директор 14.12).

ЗАЧЕМ. 13.12 ручное `xargs rm` по двум спискам опустошило foto75 и raw в T-20261210-p-divanmcp: фильтр знал только hunyuan|vladelec|konveyer-75 и не смотрел
ни README «хранить», ни реестр файлов владельца, ни входы наборов. Любое ручное удаление по списку — этим скриптом.

  python3 tools/ops/udalit_spisok.py СПИСОК.tsv            # сухо: что удалил бы и что отказано
  python3 tools/ops/udalit_spisok.py СПИСОК.tsv --apply    # удалить прошедшее проверки

СПИСОК: абсолютный путь в первом столбце (после табуляции — что угодно); строки без «/» в начале (заголовок) пропускаются.
ОТКАЗ: Hunyuan, vladelec*, реестр vladelec-fajl (не читается — отказ всему), README «хранить»/.hranit, защита blok1 (эталоны, remlab-inputs, «75», к1–к4,
незакрытые задачи планов), входы наборов и конвейера (VHODY), копии кода, ссылки, пути вне KORNI, то, что держит живой процесс. Каталог уходит только
целиком и только если внутри нет ни одного отказного. Отказанные печатаются по причинам и пишутся в СПИСОК.otkazano.tsv."""
from __future__ import annotations

import argparse
import fnmatch
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import blok1 as B  # noqa: E402 — защита файлов владельца и наборов (одна на все чистки)

VHODY = ('raw', 'raw_*', 'raw-*', '*_raw', 'foto', 'foto*', '*_foto', 'vhod*', 'input*', 'vyrezki*', 'mv_vhody*')   # имя любой части пути ниже корня
KORNI = ('~/remlab-logs', '~/remlab-scratch', '~/tmp', '/mnt/hdd/remlab-logs', '/mnt/hdd/remlab-logs-arhiv')         # удалять можно только внутри
LOG = '~/.local/state/udalit-spisok.log'


def koren_dlya(p: str):
    for k in KORNI:
        kk = os.path.expanduser(k)
        for v in (kk, os.path.realpath(kk)):
            if p == v or p.startswith(v + os.sep):
                return v
    return None


def prichina(path: str, plan: set, live) -> str | None:
    """Почему этот путь удалять нельзя; None — можно."""
    if '..' in path.split(os.sep):
        return 'путь с «..»'
    if os.path.islink(path):
        return 'ссылка'
    rp = os.path.realpath(path)
    for p in (path, rp):
        k = koren_dlya(p)
        if k is None:
            return 'вне разрешённых корней'
        chasti = os.path.relpath(p, k).split(os.sep)
        if chasti == ['.']:
            return 'сам корень'
        if any(fnmatch.fnmatch(x.lower(), m) for x in chasti for m in VHODY):
            return 'входы набора / конвейера'
        d = p if os.path.isdir(p) else os.path.dirname(p)
        while d.startswith(k + os.sep):
            if os.path.exists(os.path.join(d, '.git')):
                return 'копия кода'
            d = os.path.dirname(d)
    why = B.protected(path, plan)
    if why:
        return why
    if live.holds(path) or live.holds(rp):
        return 'держит живой процесс'
    return None


def proverit(path: str, plan: set, live) -> tuple[str | None, int]:
    """(причина отказа | None, байт). Каталог проверяется весь: одно отказное внутри — отказ всему каталогу."""
    why = prichina(path, plan, live)
    if why:
        return why, 0
    if not os.path.isdir(path):
        return None, os.lstat(path).st_size

    def ne_chitaetsya(e):
        raise e

    bait = 0
    try:
        for r, dirs, files in os.walk(path, followlinks=False, onerror=ne_chitaetsya):
            if '.git' in dirs or '.git' in files:
                return f'внутри копия кода: {r}', 0
            for n in dirs + files:
                p = os.path.join(r, n)
                if os.path.islink(p):          # ссылка внутри каталога: удалится она сама, не цель
                    continue
                why = prichina(p, plan, live)
                if why:
                    return f'внутри — {why}: {p}', 0
                if n in files:
                    bait += os.lstat(p).st_size
    except OSError as e:
        return f'каталог не читается целиком: {e}', 0
    return None, bait


def chitat(spisok: str) -> tuple[list, int]:
    """(пути без повторов, сколько строк пропущено)."""
    puti, propushcheno = {}, 0
    with open(spisok, encoding='utf-8') as f:
        for ln in f:
            p = ln.rstrip('\n').split('\t')[0]
            if p.startswith('/'):
                puti[p.rstrip('/') or '/'] = None
            elif p.strip():
                propushcheno += 1
    return list(puti), propushcheno


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='удаление по списку через blok1.protected')
    ap.add_argument('spisok')
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args(argv)
    try:
        puti, propushcheno = chitat(a.spisok)
    except (OSError, UnicodeDecodeError) as e:
        print(f'❗ список не прочитан: {e}', file=sys.stderr)
        return 2
    live, plan = B.Live(), B.active_plan_names()
    udal, otkaz, net, bait, sboi = 0, [], 0, 0, []
    for p in puti:
        if not os.path.lexists(p):
            net += 1
            continue
        why, n = proverit(p, plan, live)
        if why:
            otkaz.append((p, why))
            continue
        if a.apply:
            try:
                B.rm_path(p)
            except (OSError, RuntimeError) as e:
                sboi.append(f'{p}: {e}')
                continue
        udal += 1
        bait += n
    gruppy = {}
    for p, why in otkaz:
        gruppy.setdefault(why.split(':')[0] if why.startswith(('внутри', 'каталог')) else why, []).append(p)
    for why, items in sorted(gruppy.items(), key=lambda x: -len(x[1])):
        print(f'отказ — {why}: {len(items)}; напр. ' + '; '.join(items[:3]))
    if otkaz:
        fail = a.spisok + '.otkazano.tsv'
        try:
            with open(fail, 'w', encoding='utf-8') as f:
                f.write(''.join(f'{p}\t{why}\n' for p, why in otkaz))
            print(f'все отказанные: {fail}')
        except OSError as e:
            print(f'❗ список отказанных не записан: {e}')
    for s in sboi:
        print(f'❗ не удалено: {s}')
    itog = (f'{"УДАЛЕНО" if a.apply else "сухо — удалил бы"}: {udal} ({bait / 1024 ** 3:.2f} ГБ); отказано: {len(otkaz)}; нет на диске: {net}; '
            f'пропущено строк без пути: {propushcheno}; сбоев: {len(sboi)}')
    print(itog)
    if a.apply:
        log = os.path.expanduser(LOG)
        try:
            os.makedirs(os.path.dirname(log), exist_ok=True)
            with open(log, 'a', encoding='utf-8') as f:
                f.write(f'{time.strftime("%F %T")} {os.path.abspath(a.spisok)} · {itog}\n')
        except OSError as e:
            print(f'❗ журнал не записан: {e}')
    return 1 if sboi else 0


if __name__ == '__main__':
    sys.exit(main())
