"""Сторож «каждый тест запускается в каком-то job ci.yml» (Z117, директор 22.12): два списка — файлы на диске и команды в ci.yml — расходились молча
(20 файлов `tools/scout/tests` не запускались никогда; один из них за месяц стал красным и никто не заметил).
Что проверяем (git ls-files): `tools/scout/tests/**/test_*.py`; `tests/**/test_*.py`; `tests/**/*.test.mjs`; `tests/unit/**/*.test.ts`.
«Запускается» значит одно из:
  + путь файла (или имя `test_x.py` / `test_x` в цикле `for`) стоит в команде `run:` любого job;
  + файл лежит в папке, которую передали `pytest` (в том числе `cd <папка> && pytest` без пути) и не выброшен `--ignore`;
  + `.test.ts` под `include` из vitest.config.ts при `pnpm test` в job;
  + файл записан в `NE_V_CI` ниже С ПРИЧИНОЙ. Запись, которая больше не нужна (файл уже запускается или исчез), — красный: убрать строку.
Новый тест без строки в ci.yml и без записи в `NE_V_CI` — красный (п. 9 приёмки: «новый тест прописан в нужный job»).
  python tools/ops/tests/test_ci_pokrytie_testov.py   (CI, job ops; pytest тоже подберёт)"""
import fnmatch
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
VITEST = os.path.join(ROOT, 'vitest.config.ts')

# файл → почему не запускается в CI (22.12: найдено сторожем; подключение — отдельная задача директору, 19 из 20 локально зелёные)
_ZELENYJ = 'не подключён в CI; 22.12 локально зелёный — подключить в job scout-selftest/scout-orient (деление на части — test_ci_chasti.py)'
NE_V_CI = {p: _ZELENYJ for p in (
    'tools/scout/tests/test_bedroom_t6_schemes.py', 'tools/scout/tests/test_catalog_watchdog.py', 'tools/scout/tests/test_demo_feeds.py',
    'tools/scout/tests/test_dependent_decor.py', 'tools/scout/tests/test_export_finish_default.py', 'tools/scout/tests/test_gate_soft.py',
    'tools/scout/tests/test_living_schemes.py', 'tools/scout/tests/test_living_shadow.py', 'tools/scout/tests/test_orient_fallback.py',
    'tools/scout/tests/test_photo_cost.py', 'tools/scout/tests/test_photo_tariff.py', 'tools/scout/tests/test_priced_vs_3d.py',
    'tools/scout/tests/test_refresh_steptime.py', 'tools/scout/tests/test_scene_checks.py', 'tools/scout/tests/test_share_mask.py',
    'tools/scout/tests/test_shot_crop.py', 'tools/scout/tests/test_textile_abstract.py', 'tools/scout/tests/test_trial_bedroom_probe.py',
    'tools/scout/tests/test_view_consistency.py')}
NE_V_CI['tools/scout/tests/test_dresser_atom.py'] = ('не подключён в CI и КРАСНЫЙ с 13.11 (test_tours_use_core_by_fact: код туров ушёл от проверки «комод уступает ядру», '
                                                    'T-20261113-12) — чинить или удалить; сперва починить, потом подключить')


def _runs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        jobs = yaml.safe_load(f)['jobs']
    return [str(s['run']) for j in jobs.values() for s in j.get('steps', []) if s.get('run')]


def _tracked():
    r = subprocess.run(['git', '-C', ROOT, 'ls-files'], capture_output=True, text=True, timeout=120)
    return [p for p in r.stdout.split('\n') if p]


def fajly_testov(files):
    out = []
    for p in files:
        b = os.path.basename(p)
        if p.startswith('tools/scout/tests/') and re.fullmatch(r'test_[^/]*\.py', b):
            out.append(p)
        elif p.startswith('tests/') and (re.fullmatch(r'test_[^/]*\.py', b) or b.endswith('.test.mjs') or (p.startswith('tests/unit/') and b.endswith('.test.ts'))):
            out.append(p)
    return sorted(out)


def razobrat(runs, isdir):
    """-> (файлы_в_командах, папки_pytest, игнор, имена). Команды делятся по &&, ;, ||, строкам; `cd X` задаёт папку для следующих команд блока."""
    files, dirs, ignore, names = set(), set(), set(), set()
    for block in runs:
        cwd = ''
        for cmd in re.split(r'&&|\|\||;|\n', block.replace('\\\n', ' ')):
            cmd = cmd.strip()
            if not cmd:
                continue
            m = re.match(r'cd\s+([\w./-]+)\s*$', cmd)
            if m:
                cwd = os.path.normpath(os.path.join(cwd, m.group(1)))
                cwd = '' if cwd == '.' else cwd
                continue
            igs = re.findall(r'--ignore[= ]([\w./-]+)', cmd)
            toks = re.findall(r'[\w./*-]+', re.sub(r'--ignore[= ]\S+', '', re.sub(r'#.*$', '', cmd)))
            for t in toks:
                rel = os.path.normpath(os.path.join(cwd, t)) if cwd else os.path.normpath(t)
                if re.search(r'\.(py|mjs|ts)$', t):
                    files.add(rel)
                    files.add(os.path.normpath(t))
                if re.fullmatch(r'test_[\w]+(\.py)?', t):
                    names.add(t if t.endswith('.py') else t + '.py')
            if 'pytest' in toks:
                after = toks[toks.index('pytest') + 1:]
                found = False
                for t in [t for t in after if not t.startswith('-')]:
                    rel = os.path.normpath(os.path.join(cwd, t)) if cwd else os.path.normpath(t)
                    if isdir(rel):
                        dirs.add(rel)
                        found = True
                if not found and cwd:
                    dirs.add(cwd)
                for ig in igs:
                    ignore.add(os.path.normpath(os.path.join(cwd, ig)) if cwd else os.path.normpath(ig))
    return files, dirs, ignore, names


def zapuskaetsya(p, files, dirs, ignore, names, vitest_ok):
    if p.endswith('.test.ts'):
        return vitest_ok(p)
    if p in files or os.path.basename(p) in names:
        return True
    if any(p == i or p.startswith(i + '/') for i in ignore):
        return False
    return any(p.startswith(d + '/') for d in dirs)


def _vitest_ok():
    src = open(VITEST, encoding='utf-8').read()
    m = re.search(r'include:\s*\[([^\]]*)\]', src)
    pats = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    rx = [re.compile('^' + re.escape(g).replace(r'\*\*/', '(.*/)?').replace(r'\*', '[^/]*') + '$') for g in pats]
    pnpm = any(re.search(r'pnpm (run )?test\b|vitest', r) for r in _runs())
    return lambda p: pnpm and any(x.match(p) for x in rx)


def _soberi():
    files, dirs, ignore, names = razobrat(_runs(), lambda d: os.path.isdir(os.path.join(ROOT, d)))
    return files, dirs, ignore, names, _vitest_ok()


def test_kazhdyj_test_zapuskaetsya_ili_v_isklyucheniyah():
    files, dirs, ignore, names, vt = _soberi()
    lost = [p for p in fajly_testov(_tracked()) if p not in NE_V_CI and not zapuskaetsya(p, files, dirs, ignore, names, vt)]
    assert not lost, (f'{len(lost)} тест(ов) не запускаются ни в одном job ci.yml: {lost[:8]}. Пропишите в нужный job (п. 9 приёмки; для частей — if: matrix.part, '
                      'test_ci_chasti.py) или добавьте в NE_V_CI с причиной.')


def test_isklyucheniya_nuzhny():
    files, dirs, ignore, names, vt = _soberi()
    tracked = set(_tracked())
    for p, why in NE_V_CI.items():
        assert why.strip(), f'{p}: причина обязательна'
        assert p in tracked, f'{p}: файла нет — уберите строку из NE_V_CI'
        assert not zapuskaetsya(p, files, dirs, ignore, names, vt), f'{p}: уже запускается в CI — уберите строку из NE_V_CI'


def test_razbor_na_primerah():
    isdir = lambda d: d in ('tests/floorplan', 'services/knowledge-db', 'tools/ops/tests')   # noqa: E731
    runs = ['python -m pytest tests/floorplan -q --ignore=tests/floorplan/test_x.py\npython tools/scout/tests/test_a.py && cd services/knowledge-db && python -m pytest -q',
            'for t in test_b test_c; do python tools/scout/tests/$t.py; done', 'node --test tests/m.test.mjs   # комментарий tests/zzz.test.mjs']
    f, d, ig, n = razobrat(runs, isdir)
    z = lambda p: zapuskaetsya(p, f, d, ig, n, lambda _: False)   # noqa: E731
    assert z('tests/floorplan/test_y.py') and not z('tests/floorplan/test_x.py'), 'папка pytest минус --ignore'
    assert z('tools/scout/tests/test_a.py') and z('tools/scout/tests/test_b.py') and z('tools/scout/tests/test_c.py'), 'путь и цикл for'
    assert z('services/knowledge-db/tests/test_k.py'), 'cd папка && pytest без пути'
    assert z('tests/m.test.mjs') and not z('tests/zzz.test.mjs'), 'комментарий в команде не считается'
    assert not z('tools/scout/tests/test_never.py') and not z('tests/test_q.py'), 'чужого не засчитывает'


if __name__ == '__main__':
    bad = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            try:
                v()
                print('ок', k)
            except AssertionError as e:
                bad += 1
                print('✗', k, str(e)[:600])
    print(f'test_ci_pokrytie_testov: ошибок {bad}')
    sys.exit(1 if bad else 0)
