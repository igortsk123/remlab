#!/usr/bin/env python3
"""dim_resolver --selftest без файла приоров единиц (Z377, ошибка → сразу защита; Z371).

`unit-priors.json` — данные вне git (`dim_resolver --learn` из базы). Без него 13 случаев «ждали …/prior» получали `plaus` — 13 ложных FAIL.
Теперь: файла приоров нет → ОДНА строка «приоры не заданы: нужен SCOUT_PRIORS_PATH=…» и rc=2. С фикстурой приоров (как в ci.yml/prepush) — rc=0, FAIL нет.
Без сети и базы; запуск: python tools/scout/tests/test_dim_resolver_priors_guard.py"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
MINI = os.path.join(HERE, 'fixtures', 'unit-priors-mini.json')
MSG = 'приоры не заданы: нужен SCOUT_PRIORS_PATH=tools/scout/tests/fixtures/unit-priors-mini.json'
bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  OK  ' if cond else '  FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def run(priors_path):
    env = {k: v for k, v in os.environ.items() if k != 'SCOUT_PRIORS_PATH'}
    if priors_path is not None:
        env['SCOUT_PRIORS_PATH'] = priors_path
    r = subprocess.run([sys.executable, '-B', os.path.join(SCOUT, 'dim_resolver.py'), '--selftest'], capture_output=True, text=True, env=env, cwd=SCOUT)
    return r.returncode, (r.stdout + r.stderr)


# 1) путь к приорам задан, но файла нет (в любой копии, где бы ни лежал настоящий unit-priors.json)
rc, out = run(os.path.join(HERE, 'fixtures', 'net-takogo-unit-priors.json'))
lines = [ln for ln in out.split('\n') if ln.strip()]
ok('нет файла приоров → rc=2', rc == 2, f'rc={rc}')
ok('нет файла приоров → ровно одна строка с подсказкой', lines == [MSG], f'{len(lines)} строк: {lines[:2]}')
ok('нет файла приоров → ни одного FAIL', 'FAIL' not in out)

# 2) как в CI/prepush: фикстура приоров → самопроверка зелёная
rc, out = run(MINI)
nfail = sum(1 for ln in out.split('\n') if ln.startswith('FAIL'))
nok = sum(1 for ln in out.split('\n') if ln.startswith('ok'))
ok('с фикстурой приоров → rc=0', rc == 0, f'rc={rc}; {out[-300:]}')
ok('с фикстурой приоров → FAIL нет, проверок ok > 100', nfail == 0 and nok > 100, f'FAIL={nfail}, ok={nok}')

# 3) без SCOUT_PRIORS_PATH: если рядом нет unit-priors.json (чистая копия, как у c8/CI) — та же одна строка
if not os.path.isfile(os.path.join(SCOUT, 'unit-priors.json')):
    rc, out = run(None)
    ok('без SCOUT_PRIORS_PATH и без unit-priors.json → rc=2 и одна строка', rc == 2 and out.strip() == MSG, f'rc={rc}: {out[:200]}')
else:
    print('  (unit-priors.json лежит рядом — случай «совсем без приоров» этой копией не проверяется; п.1 его покрывает)')

print('test_dim_resolver_priors_guard: ' + ('OK' if not bad else f'FAIL ({bad})'))
sys.exit(1 if bad else 0)
