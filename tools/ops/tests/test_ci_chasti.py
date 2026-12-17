"""Сторож деления job CI на части (T-20261217-ci-uskorenie, владелец TG 7092/7239): job, поделённые на части matrix, не теряют шаги.
  + у каждой проверки job scout-selftest / scout-render / scout-orient есть `if: matrix.part == N`, N из списка matrix; в каждой части есть шаги;
  + подготовка (checkout, setup-python, pip install, gltfpack) идёт в каждой части без `if`; новый шаг БЕЗ `if` в начале (до подготовки) — допустим, после — красный;
  + floorplan: главный pytest — `matrix.shard != <хвост>`, шаги хвоста — `matrix.shard == <хвост>`, доли `FLOORPLAN_SHARD=N/M` согласованы с `shards` в floorplan-shards.json.
  python tools/ops/tests/test_ci_chasti.py   (CI, job ops; pytest тоже подберёт)"""
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
SPLIT = {'scout-selftest': 3, 'scout-render': 4, 'scout-orient': 3}    # job → шагов подготовки в начале (checkout, python, pip, …)


def _jobs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)['jobs']


def _is_setup(step):
    r = step.get('run') or ''
    return 'uses' in step or r.startswith('pip install') or 'ustanovit_gltfpack' in r


def test_scout_chasti():
    jobs = _jobs()
    for name, k in SPLIT.items():
        j = jobs[name]
        parts = j['strategy']['matrix']['part']
        assert parts == [1, 2, 3], (name, parts)
        used = {p: 0 for p in parts}
        for i, s in enumerate(j['steps']):
            cond = s.get('if')
            if i < k:
                assert _is_setup(s) and not cond, '%s: шаг %d — подготовка, без if: %r' % (name, i, s)
                continue
            m = re.fullmatch(r'matrix\.part == (\d+)', str(cond))
            assert m and int(m.group(1)) in parts, '%s: шаг %d без части matrix.part == N: %r' % (name, i, str(s.get('run') or s)[:90])
            used[int(m.group(1))] += 1
        assert all(used.values()), '%s: пустая часть %r' % (name, used)


def test_floorplan_hvost_i_doli():
    j = _jobs()['floorplan']
    shards = j['strategy']['matrix']['shard']
    hvost = max(shards)
    n_main = len(shards) - 1
    w = json.load(open(os.path.join(ROOT, 'tools', 'ops', 'floorplan-shards.json'), encoding='utf-8'))
    assert w['shards'] == n_main and w['tail_wall_s'] == 0, 'floorplan-shards.json: shards = число долей (без хвоста), tail_wall_s = 0'
    main = [s for s in j['steps'] if 'FLOORPLAN_SHARD' in (s.get('env') or {})]
    assert len(main) == 1 and main[0].get('if') == 'matrix.shard != %d' % hvost, 'главный pytest — на всех долях, кроме хвоста'
    assert main[0]['env']['FLOORPLAN_SHARD'] == '${{ matrix.shard }}/%d' % n_main, 'доля N/M: M = число долей'
    tail = [s for s in j['steps'] if s.get('if') == 'matrix.shard == %d' % hvost]
    assert len(tail) >= 30, 'хвост одиночных шагов потерян: %d' % len(tail)
    for i, s in enumerate(j['steps']):
        if i >= 3:
            assert s.get('if') in ('matrix.shard != %d' % hvost, 'matrix.shard == %d' % hvost), 'floorplan: шаг %d без if доли/хвоста: %r' % (i, str(s.get('run'))[:90])


if __name__ == '__main__':
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            n += 1
            print('OK  ', k)
    print('test_ci_chasti: %d проверок, ошибок 0' % n)
    sys.exit(0)
