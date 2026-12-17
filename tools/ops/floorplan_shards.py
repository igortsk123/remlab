#!/usr/bin/env python3
"""Деление tests/floorplan на шарды CI (T-20261217-ci-uskorenie, владелец TG 7004/7006/7007).

Job `floorplan` в ci.yml идёт matrix из 5 шардов + части 6 (хвост одиночных шагов); каждый запускает ТУ ЖЕ команду `pytest tests/floorplan … $PYTEST_POTOKI`, а доля тестов берётся из
переменной `FLOORPLAN_SHARD=<N>/<M>` (tests/floorplan/conftest.py → `pytest_collection_modifyitems` → `select()` отсюда). Нет переменной (крюк prepush, разработчик) — весь набор, как было.
Делим ПО ФАЙЛАМ тестов (файл целиком в одном шарде: модульные фикстуры и порядок внутри файла не рвём). Функция чистая: тот же набор файлов и те же веса дают то же деление
в каждом шарде и в каждом xdist-воркере. Файл без веса получает `default_s`, поэтому новый тест попадает в какой-то шард сам и не теряется.

Веса — `tools/ops/floorplan-shards.json`: секунды файла (сумма setup+call+teardown из `pytest --durations=0`), `tail_wall_s` — сколько стеной занимают шаги job ПОСЛЕ главного
pytest (с 5 шардами их выполняет отдельная часть 6 job, в деление они не входят: tail_wall_s = 0; раньше — шард 1) и `workers` — потоков xdist на раннере: нагрузка шарда = Σ секунд файлов / workers (+ хвост у шарда 1).
  python tools/ops/floorplan_shards.py --show                  кто в каком шарде, нагрузка (оценка стеной)
  python tools/ops/floorplan_shards.py --list 2/3              файлы шарда (по одному в строке)
  python tools/ops/floorplan_shards.py --check                 каждый файл ровно в одном шарде, веса не про несуществующие файлы (предупреждение)
  python tools/ops/floorplan_shards.py --from-durations LOG    пересчитать веса из вывода `pytest --durations=0` (пишет floorplan-shards.json)"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WEIGHTS = HERE / 'floorplan-shards.json'
SUITE = 'tests/floorplan'


def load(path: Path = WEIGHTS) -> dict:
    d = json.loads(path.read_text(encoding='utf-8'))
    return {'files': {k: float(v) for k, v in (d.get('files') or {}).items()},
            'default_s': float(d.get('default_s', 5)), 'workers': int(d.get('workers', 4)),
            'tail_wall_s': float(d.get('tail_wall_s', 0)), 'shards': int(d.get('shards', 3)), '_raw': d}


def assign(files, shards: int, w: dict) -> dict[str, int]:
    """файл → номер шарда 1..shards (жадно: самые тяжёлые первыми — в самый лёгкий шард; тай-брейк по имени, всё детерминировано)."""
    load_s = [0.0] * shards
    load_s[0] += w['tail_wall_s'] * w['workers']
    out: dict[str, int] = {}
    for f in sorted(set(files), key=lambda f: (-w['files'].get(f, w['default_s']), f)):
        i = min(range(shards), key=lambda j: (load_s[j], j))
        load_s[i] += w['files'].get(f, w['default_s'])
        out[f] = i + 1
    return out


def parse_spec(spec: str) -> tuple[int, int]:
    m = re.fullmatch(r'(\d+)/(\d+)', spec.strip())
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)):
        raise ValueError('FLOORPLAN_SHARD должен быть «N/M», 1 ≤ N ≤ M: %r' % spec)
    return int(m.group(1)), int(m.group(2))


def select(items, spec: str, w: dict | None = None):
    """(оставить, снять): items — элементы pytest (по `nodeid`); не из tests/floorplan не трогаем."""
    n, m = parse_spec(spec)
    w = w or load()
    mine = [it for it in items if it.nodeid.split('::')[0].startswith(SUITE + '/')]
    plan = assign({it.nodeid.split('::')[0] for it in mine}, m, w)
    keep, drop = [], []
    for it in items:
        f = it.nodeid.split('::')[0]
        (keep if f not in plan or plan[f] == n else drop).append(it)
    return keep, drop


def suite_files(root: Path = REPO) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in (root / SUITE).rglob('test_*.py'))


def loads_of(files, w: dict) -> list[float]:
    plan = assign(files, w['shards'], w)
    t = [0.0] * w['shards']
    for f, i in plan.items():
        t[i - 1] += w['files'].get(f, w['default_s']) / w['workers']
    t[0] += w['tail_wall_s']
    return t


def from_durations(log: str, w: dict) -> dict:
    per: dict[str, float] = {}
    for line in log.splitlines():
        m = re.match(r'\s*([\d.]+)s\s+(?:setup|call|teardown)\s+(tests/floorplan/\S+?)::', line)
        if m:
            per[m.group(2)] = per.get(m.group(2), 0.0) + float(m.group(1))
    raw = dict(w['_raw'])
    raw['files'] = {k: round(v, 1) for k, v in sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))}
    return raw


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--list', metavar='N/M')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--from-durations', metavar='LOG')
    a = ap.parse_args(argv)
    w = load()
    files = suite_files()
    if a.from_durations:
        raw = from_durations(Path(a.from_durations).read_text(encoding='utf-8', errors='replace'), w)
        WEIGHTS.write_text(json.dumps(raw, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print('весов: %d файлов, сумма %.0f с' % (len(raw['files']), sum(raw['files'].values())))
        return 0
    if a.list:
        n, m = parse_spec(a.list)
        print('\n'.join(f for f, i in sorted(assign(files, m, w).items()) if i == n))
        return 0
    if a.show:
        plan = assign(files, w['shards'], w)
        for i, t in enumerate(loads_of(files, w), 1):
            fs = [f for f, j in plan.items() if j == i]
            print('шард %d: %3d файлов, оценка стеной %5.0f с (%.1f мин)%s' % (i, len(fs), t, t / 60, ' + хвост %.0f с' % w['tail_wall_s'] if i == 1 and w["tail_wall_s"] else ''))
        return 0
    if a.check:
        plan = assign(files, w['shards'], w)
        bad = []
        if set(plan) != set(files) or len(plan) != len(files):
            bad.append('деление не покрывает набор файлов')
        for i in range(1, w['shards'] + 1):
            if not [f for f, j in plan.items() if j == i]:
                bad.append('пустой шард %d' % i)
        stale = sorted(set(w['files']) - set(files))
        if stale:
            print('предупреждение: веса про файлы, которых нет (%d): %s' % (len(stale), ', '.join(stale[:5])))
        print('файлов %d, шардов %d, ' % (len(files), w['shards']) + ('НЕ СХОДИТСЯ: ' + '; '.join(bad) if bad else 'каждый файл ровно в одном шарде'))
        return 1 if bad else 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
