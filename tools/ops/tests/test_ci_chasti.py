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


def _is_stop(step):
    """Z117 п. А: шаг «Остановить запуск» стоит последним в каждом тестовом job и ходит при красном любой части — к частям не привязан (сторож — test_ci_minuty.py)."""
    return str(step.get('name') or '').startswith('Остановить запуск')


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
            if _is_stop(s):
                continue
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
        if i >= 3 and not _is_stop(s):
            assert s.get('if') in ('matrix.shard != %d' % hvost, 'matrix.shard == %d' % hvost), 'floorplan: шаг %d без if доли/хвоста: %r' % (i, str(s.get('run'))[:90])


def test_gate_i_e2e():
    jobs = _jobs()
    gate = jobs['gate']
    runs = [str(s.get('run') or '') for s in gate['steps']]
    for bad in ('pnpm e2e', 'pnpm build', 'sides_sheet', 'test_frames_stage', 'playwright install'):
        assert not any(bad in r for r in runs), 'gate: «%s» ушло в job e2e, в gate его нет' % bad
    for need in ('pnpm test', 'pnpm typecheck', 'pnpm lint', 'opening_golden'):
        assert any(need in r for r in runs), 'gate: нет проверки «%s»' % need
    e2e = jobs['e2e']
    parts = e2e['strategy']['matrix']['part']
    n_shard = len(parts) - 1
    last = max(parts)
    assert parts == list(range(1, last + 1)) and n_shard >= 2, parts
    main = [s for s in e2e['steps'] if 'pnpm e2e' in str(s.get('run'))]
    assert len(main) == 1 and main[0]['run'] == 'pnpm e2e $(python3 tools/ops/e2e_shards.py --list ${{ matrix.part }}/%d)' % n_shard and main[0].get('if') == 'matrix.part != %d' % last, 'главный e2e — доли 1..%d из %d, часть %d не гоняет его' % (n_shard, n_shard, last)
    assert main[0]['env']['TEST_DATABASE_URL'], 'e2e без тестовой базы: проба агентов не поднимется'
    steps = e2e['steps']
    ii = [i for i, s in enumerate(steps) if 'apply-db-init.sh' in str(s.get('run'))]
    assert len(ii) == 1 and ii[0] < steps.index(main[0]) and steps[ii[0]].get('if') == main[0].get('if'), 'e2e: схема БД (tools/apply-db-init.sh) накатывается ДО e2e в тех же частях — в доле с чистой базой нет trial_jobs'
    assert 'remlab' in steps[ii[0]]['env']['PSQL_CMD'] and steps[ii[0]]['env']['PGPASSWORD'] == 'test', 'e2e: PSQL_CMD/PGPASSWORD для схемы'
    # все шаги после подготовки — либо общая установка браузера, либо привязаны к части
    free_ok = ('Playwright — системные пакеты', 'Playwright — браузер', 'Playwright — кэш браузера')   # Z117 п. В: кэш браузера — общий для всех частей
    for i, s in enumerate(e2e['steps']):
        if i < 4:
            assert not s.get('if'), 'e2e: подготовка без if, шаг %d' % i
            continue
        assert s.get('if') or s.get('name') in free_ok, 'e2e: шаг %d без части: %r' % (i, str(s.get('run') or s)[:90])
    tail = [s for s in e2e['steps'] if s.get('if') == 'matrix.part == %d' % last]
    assert sum('sides_sheet' in str(s.get('run')) for s in tail) == 1 and sum('test_frames_stage' in str(s.get('run')) for s in tail) == 1, 'лист и кадры — только в последней части'
    assert [s for s in e2e['steps'] if s.get('run') == 'pnpm build' and s.get('if') == 'matrix.part != %d' % last], 'сборка сайта — в частях с Playwright'


if __name__ == '__main__':
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            n += 1
            print('OK  ', k)
    print('test_ci_chasti: %d проверок, ошибок 0' % n)
    sys.exit(0)
