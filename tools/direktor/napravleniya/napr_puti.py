#!/usr/bin/env python3
"""napr-puti — какому направлению принадлежит файл (Z180-n2 К5). Таблица `puti.tsv` рядом (NAPR_PUTI): строка «N<TAB>маска».

  napr-puti ПУТЬ…                     — направление каждого файла
  napr-puti --git ДИАПАЗОН [--napr N] — файлы диапазона (git diff --name-only; по умолчанию origin/main..HEAD) и их направления;
                                        с --napr N — что в диапазоне чужое для направления N (общее «0» не считается чужим)
  napr-puti --pokrytie ДИАПАЗОН       — сколько файлов диапазона без направления и спорных (проверка масок по git log: `--pokrytie origin/main` за всё)

Маска: оканчивается на «/» — папка; со «*» — шаблон (звёздочка берёт и «/»); иначе — один файл. Побеждает самая конкретная (больше букв без «*»);
одинаковая конкретность у двух направлений — «спор». Код возврата: 0 — всё в порядке, 1 — есть чужое (--napr), 3 — есть «ничьё» или «спор», 2 — неверный вызов."""
import argparse
import fnmatch
import os
import subprocess
import sys

PAPKA = os.path.dirname(os.path.realpath(__file__))


def put_tablicy():
    return os.environ.get('NAPR_PUTI') or os.path.join(PAPKA, 'puti.tsv')


def zagruzit(put=None):
    """→ [(N, маска)]. Битая строка — ValueError (молча пропускать нельзя: файл остался бы «ничьим»)."""
    pravila = []
    videli = {}
    for nomer, line in enumerate(open(put or put_tablicy(), encoding='utf-8'), 1):
        line = line.rstrip('\n')
        if not line.strip() or line.startswith('#'):
            continue
        p = line.split('\t')
        if len(p) != 2 or not p[0].isdigit() or not 0 <= int(p[0]) <= 7 or not p[1].strip() or p[1] != p[1].strip():
            raise ValueError(f'{put or put_tablicy()}:{nomer}: нужно «N<TAB>маска», N от 0 до 7: {line[:60]!r}')
        n, maska = int(p[0]), p[1]
        if maska in videli and videli[maska] != n:
            raise ValueError(f'{put or put_tablicy()}:{nomer}: маска {maska} уже отдана направлению {videli[maska]}')
        videli[maska] = n
        pravila.append((n, maska))
    return pravila


def podhodit(maska, put):
    if '*' in maska:
        return fnmatch.fnmatchcase(put, maska)
    if maska.endswith('/'):
        return put.startswith(maska)
    return put == maska


def konkretnost(maska):
    return len(maska.replace('*', ''))


def opredelit(put, pravila):
    """→ (N или None, 'ok' | 'nichej' | 'spor', [(N, маска) лучших])."""
    while put.startswith('./'):
        put = put[2:]
    est = [(konkretnost(m), n, m) for n, m in pravila if podhodit(m, put)]
    if not est:
        return None, 'nichej', []
    luchshaya = max(k for k, _, _ in est)
    top = sorted({(n, m) for k, n, m in est if k == luchshaya})
    if len({n for n, _ in top}) > 1:
        return None, 'spor', top
    return top[0][0], 'ok', top


def fajly_diapazona(diapazon, repo=None):
    r = subprocess.run(['git', *(['-C', repo] if repo else []), 'diff', '--name-only', diapazon], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'git diff --name-only {diapazon}: {r.stderr.strip()[:200]}')
    return [x for x in r.stdout.splitlines() if x]


def fajly_vsego(vetka, repo=None):
    r = subprocess.run(['git', *(['-C', repo] if repo else []), 'ls-tree', '-r', '--name-only', vetka], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'git ls-tree {vetka}: {r.stderr.strip()[:200]}')
    return [x for x in r.stdout.splitlines() if x]


def main(argv=None, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog='napr-puti', description='направление файла по puti.tsv')
    ap.add_argument('puti', nargs='*')
    ap.add_argument('--git', dest='git_', nargs='?', const='origin/main..HEAD')
    ap.add_argument('--napr', type=int)
    ap.add_argument('--pokrytie')
    ap.add_argument('--tablica')
    x = ap.parse_args(argv)
    try:
        pravila = zagruzit(x.tablica)
        if x.pokrytie:
            fajly = fajly_diapazona(x.pokrytie) if '..' in x.pokrytie else fajly_vsego(x.pokrytie)
        elif x.git_ is not None:
            fajly = fajly_diapazona(x.git_)
        else:
            fajly = x.puti
    except (ValueError, RuntimeError, OSError) as ex:
        print(f'ОТКАЗ: {ex}', file=sys.stderr)
        return 2
    if x.napr is not None and not 1 <= x.napr <= 7:
        print('ОТКАЗ: --napr от 1 до 7', file=sys.stderr)
        return 2
    if not fajly:
        print('файлов нет', file=out)
        return 0
    itog = {}
    nichej, spory, chuzhie = [], [], []
    for f in fajly:
        n, status, top = opredelit(f, pravila)
        if status == 'nichej':
            nichej.append(f)
        elif status == 'spor':
            spory.append((f, top))
        else:
            itog.setdefault(n, []).append(f)
            if x.napr is not None and n not in (0, x.napr):
                chuzhie.append((f, n))
    if x.pokrytie:
        print(f'файлов {len(fajly)} · с направлением {sum(len(v) for v in itog.values())} · ничьих {len(nichej)} · спорных {len(spory)}', file=out)
    else:
        for f in fajly:
            n, status, top = opredelit(f, pravila)
            print(f'{f}\t' + (str(n) if status == "ok" else status + (' ' + '/'.join(str(a) for a, _ in top) if top else '')), file=out)
        print('— ' + ' · '.join(f'№{n}: {len(v)}' for n, v in sorted(itog.items())) + (f' · ничьих {len(nichej)}' if nichej else '') + (f' · спорных {len(spory)}' if spory else ''), file=out)
    if x.pokrytie:                                                         # самые крупные папки без направления — куда смотреть при правке масок
        papki = {}
        for f in nichej:
            k = '/'.join(f.split('/')[:2]) + '/' if f.count('/') > 1 else f
            papki[k] = papki.get(k, 0) + 1
        for k, c in sorted(papki.items(), key=lambda kv: -kv[1])[:15]:
            print(f'  ничьё {c:5d}  {k}', file=out)
    if chuzhie:
        print(f'❗ чужое для №{x.napr}: ' + ', '.join(f'{f} (№{n})' for f, n in chuzhie[:20]) + (' …' if len(chuzhie) > 20 else ''), file=out)
    if nichej or spory:
        return 3
    return 1 if chuzhie else 0


if __name__ == '__main__':
    sys.exit(main())
