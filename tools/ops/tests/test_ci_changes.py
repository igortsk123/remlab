"""Сторож экономии минут CI (Z117): отмена перекрытых прогонов и пропуск тяжёлых job на пуше только с заметками.
  + job `changes` (лёгкая) решает через tools/ops/ci_changes.py; тяжёлые job стоят `needs: changes` + `if: heavy == 'true'`, и ТОЛЬКО они;
  + gate (аудит памяти), ops, plan-evidence, ruff, pyright и образы (у них свой deploy-need) не пропускаются никогда;
  + `concurrency` на CI: группа по ветке/PR, отмена выключается переменной репозитория CI_CANCEL=off;
  + правила решателя и сторож «тест тяжёлой job читает заметку» — `python tools/ops/ci_changes.py --selftest`.
  python tools/ops/tests/test_ci_changes.py   (CI, job ops; pytest тоже подберёт)"""
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
TYAZHELYE = ('e2e', 'db-init', 'solver', 'floorplan', 'scout-render', 'scout-orient', 'scout-selftest', 'draft-image')
VSEGDA = ('gate', 'ops', 'plan-evidence', 'ruff', 'pyright', 'image', 'image-amd64', 'image-manifest')
USLOVIE = "${{ needs.changes.outputs.heavy == 'true' }}"
USLOVIE_E2E = "${{ needs.changes.outputs.heavy == 'true' && needs.changes.outputs.ts != 'false' }}"


def _ci():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)


def test_reshatel_selftest():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'ops', 'ci_changes.py'), '--selftest'], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


def test_job_changes():
    j = _ci()['jobs']['changes']
    assert j['outputs']['heavy'] == '${{ steps.c.outputs.heavy }}'
    assert j['permissions'] == {'contents': 'read', 'actions': 'read'}
    co = [s for s in j['steps'] if str(s.get('uses', '')).startswith('actions/checkout')][0]
    assert co['with']['fetch-depth'] >= 100, 'база — предок в истории: мелкая копия базу не найдёт, и пропуска не будет вовсе'
    run = [s for s in j['steps'] if s.get('id') == 'c'][0]
    assert 'tools/ops/ci_changes.py' in run['run'] and run['env']['GH_TOKEN'] == '${{ secrets.GITHUB_TOKEN }}'
    assert 'needs' not in j and 'if' not in j, 'решающая job идёт всегда'


def test_tyazhelye_za_changes():
    jobs = _ci()['jobs']
    for n in TYAZHELYE:
        assert n in jobs, n
        assert jobs[n].get('needs') == 'changes', f'{n}: needs: changes'
        # Z117 п. Б: e2e — ещё и «нужны TS-проверки» (ts != 'false': нет ответа от changes — значит гоняем); сторож — test_ci_minuty.py
        want = USLOVIE_E2E if n == 'e2e' else USLOVIE
        assert jobs[n].get('if') == want, f'{n}: if по heavy'


def test_legkie_ne_propuskayutsya():
    jobs = _ci()['jobs']
    for n in VSEGDA:
        assert n in jobs, n
        if n == 'gate':
            # Z117 п. Б: gate читает решение ts (TS-шаги), но сам идёт всегда — `!cancelled()` держит его, даже если changes упала; шаги — test_ci_minuty.py
            assert jobs[n].get('needs') == 'changes' and jobs[n].get('if') == '${{ !cancelled() }}', 'gate: needs changes + !cancelled()'
        else:
            assert 'changes' not in (jobs[n].get('needs') or []) and 'changes' != jobs[n].get('needs'), f'{n}: от changes не зависит'
        assert 'heavy' not in str(jobs[n].get('if', '')), f'{n}: heavy в условии не нужен'
    # всё, что в ci.yml есть, — либо тяжёлая, либо всегда, либо решающая: новая job без решения красит сторож
    left = set(jobs) - set(TYAZHELYE) - set(VSEGDA) - {'changes'}
    assert not left, f'новая job {sorted(left)}: решите — тяжёлая (TYAZHELYE) или всегда (VSEGDA) в этом тесте'


def test_otmena_perekrytyh():
    c = _ci().get('concurrency') or _ci().get(True, {}).get('concurrency')
    assert c, 'concurrency на CI'
    assert c['group'] == '${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}'
    assert c['cancel-in-progress'] == "${{ vars.CI_CANCEL != 'off' }}", 'выключатель: переменная репозитория CI_CANCEL=off'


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
    print(f'test_ci_changes: ошибок {bad}')
    sys.exit(1 if bad else 0)
