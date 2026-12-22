"""Сторож «раннер job ops выбирается переменной репозитория» (Z117, откат одним действием).
  + job `ops` — `runs-on: ${{ fromJSON(vars.RUNNER_OPS || '"ubuntu-latest"') }}`: переменной нет → ubuntu-latest, как было; переменная `RUNNER_OPS` = `"ubuntu-24.04"` (строка)
    или `["self-hosted","azure-spot"]` (список меток) переносит job на другой раннер; удалить переменную → откат без правки файла;
  + умолчание в выражении ровно прежнее значение `ubuntu-latest` (поведение без переменной не меняется);
  + остальные job переменной пока НЕ управляются (по одной, после проверки на ops).
  python tools/ops/tests/test_ci_runs_on_var.py   (CI, job ops; pytest тоже подберёт)"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
OPS = "${{ fromJSON(vars.RUNNER_OPS || '\"ubuntu-latest\"') }}"


def _jobs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)['jobs']


def test_ops_vybor_raskhodnika():
    assert _jobs()['ops']['runs-on'] == OPS


def test_umolchanie_prezhnee():
    m = re.search(r"fromJSON\(vars\.RUNNER_OPS \|\| '\"([^\"]+)\"'\)", _jobs()['ops']['runs-on'])
    assert m and m.group(1) == 'ubuntu-latest', 'без переменной ops идёт на ubuntu-latest, как до правки'


def test_ostalnye_ne_upravlyayutsya():
    for n, j in _jobs().items():
        if n != 'ops':
            assert 'vars.RUNNER' not in str(j.get('runs-on', '')), f'{n}: переменную раннера получает только ops, остальные — после проверки'


if __name__ == '__main__':
    bad = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            try:
                v()
                print('ок', k)
            except AssertionError as e:
                bad += 1
                print('✗', k, str(e)[:300])
    print(f'test_ci_runs_on_var: ошибок {bad}')
    sys.exit(1 if bad else 0)
