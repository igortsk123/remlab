"""Сторож «раннер job выбирается переменной репозитория» (Z117, откат одним действием).
  + у каждой группы job — своя переменная репозитория: `runs-on: ${{ fromJSON(vars.RUNNER_<ГРУППА> || '"<прежнее значение>"') }}`.
    Переменной нет → раннер ровно прежний (ubuntu-latest или закреплённый ubuntu-24.04); переменная = `"ubuntu-24.04"` (строка)
    или `["self-hosted","метка"]` (список меток) переносит группу на другой раннер; удалить переменную → откат без правки файла;
  + умолчание в выражении = прежнее значение (поведение без переменной не меняется);
  + каждый job ci.yml — либо в группе ниже, либо в ЗАКРЕПЛЁННЫХ с причиной: новый job без решения роняет сторожа;
  + переменная не должна попасть в чужую группу (одна переменная — один список job).
  Образы (`image` arm64, `image-amd64`, `image-manifest`, `draft-image`) переменной не управляются: arm64 нельзя на обычный раннер,
  сборка и push в GHCR идут с токеном выкладки; их значения держит test_ci_image_multiarch.py.
  python tools/ops/tests/test_ci_runs_on_var.py   (CI, job ops; pytest тоже подберёт)"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')

# переменная -> (job'ы группы, прежнее значение runs-on)
GRUPPY = {
    'RUNNER_GATE': (('changes', 'gate', 'plan-evidence', 'ruff', 'pyright'), 'ubuntu-24.04'),
    'RUNNER_E2E': (('e2e',), 'ubuntu-24.04'),
    'RUNNER_DBINIT': (('db-init',), 'ubuntu-latest'),
    'RUNNER_TESTS': (('solver', 'scout-render', 'scout-orient', 'scout-selftest'), 'ubuntu-latest'),
    'RUNNER_FLOORPLAN': (('floorplan',), 'ubuntu-latest'),
    'RUNNER_OPS': (('ops',), 'ubuntu-latest'),
}
# job'ы, которые переменной НЕ управляются: значение и причина
ZAKREPLENNYE = {
    'image': ('ubuntu-24.04-arm', 'нативная сборка arm64 для прода'),
    'image-amd64': ('ubuntu-latest', 'сборка и push образа в GHCR'),
    'image-manifest': ('ubuntu-latest', 'манифест образа в GHCR'),
    'draft-image': ('ubuntu-latest', 'сборка образа сервиса кадров'),
}


def _jobs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)['jobs']


def _vyrazhenie(var, znachenie):
    # Z117 (26.12): переменная раннера действует только на push в main и ручной запуск; pull_request (репозиторий открытый) — всегда раннер GitHub
    return ("${{ contains(fromJSON('[\"push\",\"workflow_dispatch\"]'), github.event_name) && fromJSON(vars.%s || '\"%s\"') || '%s' }}"
            % (var, znachenie, znachenie))


def test_kazhdyj_job_v_gruppe_ili_zakreplen():
    jobs = _jobs()
    v_gruppah = {j for js, _ in GRUPPY.values() for j in js}
    sam = set(jobs)
    assert not (v_gruppah & set(ZAKREPLENNYE)), 'job не может быть и в группе, и закреплённым'
    nov = sorted(sam - v_gruppah - set(ZAKREPLENNYE))
    assert not nov, f'job без решения о раннере: {nov} — добавить в группу с переменной RUNNER_* или в ZAKREPLENNYE с причиной'
    net = sorted((v_gruppah | set(ZAKREPLENNYE)) - sam)
    assert not net, f'в списке сторожа есть job, которого нет в ci.yml: {net}'


def test_gruppy_vybor_raskhodnika():
    jobs = _jobs()
    for var, (js, znach) in GRUPPY.items():
        for j in js:
            assert jobs[j]['runs-on'] == _vyrazhenie(var, znach), f'{j}: ждал {_vyrazhenie(var, znach)}, в ci.yml {jobs[j]["runs-on"]!r}'


def test_umolchanie_prezhnee():
    # без переменной каждый job идёт на то же, что и до Z117
    for var, (js, znach) in GRUPPY.items():
        for j in js:
            m = re.search(r"fromJSON\(vars\.(\w+) \|\| '\"([^\"]+)\"'\)", _jobs()[j]['runs-on'])
            assert m and m.group(1) == var and m.group(2) == znach, f'{j}: умолчание должно быть {znach}'
    assert GRUPPY['RUNNER_OPS'][1] == 'ubuntu-latest'


def test_zakreplennye_znachenie():
    jobs = _jobs()
    for j, (znach, _prichina) in ZAKREPLENNYE.items():
        assert jobs[j]['runs-on'] == znach, f'{j}: закреплён за {znach}, в ci.yml {jobs[j]["runs-on"]!r}'
        assert 'vars.' not in str(jobs[j]['runs-on']), f'{j}: переменной раннера не получает'


def test_peremennaya_tolko_svoej_gruppy():
    for j, d in _jobs().items():
        r = str(d.get('runs-on', ''))
        for var, (js, _z) in GRUPPY.items():
            if 'vars.' + var in r:
                assert j in js, f'{j}: переменная {var} не его группы'


def test_imena_peremennykh_razlichny():
    assert len(GRUPPY) == len(set(GRUPPY)) and all(v.startswith('RUNNER_') for v in GRUPPY)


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
