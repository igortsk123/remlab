#!/usr/bin/env python3
"""Деление e2e/**/*.spec.ts на части CI по ВРЕМЕНИ файлов (T-20261218-z85-vykladka, Z85).

Раньше `pnpm e2e --shard=N/4` делил по ЧИСЛУ тестов: flat3d.spec.ts (одна `serial`-группа, 260 с) и 20 быстрых проверок попадали в разные части, e2e (1) шла 8,4 мин, e2e (4) — 3,6.
Теперь каждая часть запускает `pnpm e2e $(python tools/ops/e2e_shards.py --list N/4)`: файлы раскладываются жадно по весам (секунды файла) в самую лёгкую часть. Файл целиком в одной части.
Файл без веса получает `default_s` — новая спека попадает в какую-то часть сама и не теряется. Функция чистая: те же файлы и веса дают то же деление на каждой части.
Веса — `tools/ops/e2e-shards.json` (секунды файла по логам `pnpm e2e` в CI; пересчёт руками из строк «[k/N] [chromium] › e2e/…» с временем).
  python tools/ops/e2e_shards.py --show           кто в какой части, нагрузка
  python tools/ops/e2e_shards.py --list 2/4       файлы части (по одному в строке; пути от корня репо)
  python tools/ops/e2e_shards.py --check          каждый файл ровно в одной части, пустых частей нет"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WEIGHTS = HERE / 'e2e-shards.json'


def load(path: Path = WEIGHTS) -> dict:
    d = json.loads(path.read_text(encoding='utf-8'))
    return {'files': {k: float(v) for k, v in (d.get('files') or {}).items()},
            'default_s': float(d.get('default_s', 15)), 'parts': int(d.get('parts', 4))}


def assign(files, parts: int, w: dict) -> dict[str, int]:
    """файл → номер части 1..parts (самые тяжёлые первыми — в самую лёгкую часть; тай-брейк по имени)."""
    load_s = [0.0] * parts
    out: dict[str, int] = {}
    for f in sorted(set(files), key=lambda f: (-w['files'].get(f, w['default_s']), f)):
        i = min(range(parts), key=lambda j: (load_s[j], j))
        load_s[i] += w['files'].get(f, w['default_s'])
        out[f] = i + 1
    return out


def parse_spec(spec: str) -> tuple[int, int]:
    m = re.fullmatch(r'(\d+)/(\d+)', spec.strip())
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)):
        raise ValueError('часть должна быть «N/M», 1 ≤ N ≤ M: %r' % spec)
    return int(m.group(1)), int(m.group(2))


def spec_files(root: Path = REPO) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in (root / 'e2e').rglob('*.spec.ts'))   # и в подпапках (e2e/lk/m4/…): Playwright (testDir ./e2e) их находит сам, а деление по маске e2e/*.spec.ts их терял — спека не шла ни в одной части CI (Z3826)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--list', metavar='N/M')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    w = load()
    files = spec_files()
    if a.list:
        n, m = parse_spec(a.list)
        print('\n'.join(f for f, i in sorted(assign(files, m, w).items()) if i == n))
        return 0
    plan = assign(files, w['parts'], w)
    if a.show:
        for i in range(1, w['parts'] + 1):
            fs = [f for f, j in plan.items() if j == i]
            print('часть %d: %2d файлов, оценка %4.0f с: %s' % (i, len(fs), sum(w['files'].get(f, w['default_s']) for f in fs), ' '.join(Path(f).name for f in sorted(fs))))
        return 0
    if a.check:
        bad = []
        if set(plan) != set(files):
            bad.append('деление не покрывает набор файлов')
        for i in range(1, w['parts'] + 1):
            if not [f for f, j in plan.items() if j == i]:
                bad.append('пустая часть %d' % i)
        stale = sorted(set(w['files']) - set(files))
        if stale:
            print('предупреждение: веса про файлы, которых нет (%d): %s' % (len(stale), ', '.join(stale[:5])))
        print('файлов %d, частей %d, ' % (len(files), w['parts']) + ('НЕ СХОДИТСЯ: ' + '; '.join(bad) if bad else 'каждый файл ровно в одной части'))
        return 1 if bad else 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
