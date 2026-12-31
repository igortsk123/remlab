#!/usr/bin/env python3
"""Тест наблюдателя `zhurnal_testov.py` (Z2264). Запуск: python3 tools/hooks/zhurnal_testov_test.py
Хук запускается настоящим процессом, журнал — во временной папке (NA_AZURE_ZHURNAL), чужой журнал не трогаем. Тест лёгкий: ничего тяжёлого не запускает."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
HOOK = os.path.join(HERE, 'zhurnal_testov.py')
TMP = tempfile.mkdtemp(prefix='zhurnal-testov-')
LOG = os.path.join(TMP, 'sub', 'z.jsonl')
FAILS = []
N = 0


def run(ev: dict | str, okno: str = 'p99') -> tuple[int, list[dict]]:
    """→ (код выхода хука, новые строки журнала)."""
    if os.path.exists(LOG):
        os.remove(LOG)
    env = dict(os.environ, NA_AZURE_ZHURNAL=LOG, REMLAB_OKNO=okno)
    env.pop('TMUX_PANE', None)
    stdin = ev if isinstance(ev, str) else json.dumps(ev)
    r = subprocess.run([sys.executable, '-B', HOOK], input=stdin, capture_output=True, text=True, env=env, cwd=ROOT, timeout=60)
    rows = []
    if os.path.exists(LOG):
        with open(LOG, encoding='utf-8') as f:
            rows = [json.loads(x) for x in f if x.strip()]
    return r.returncode, rows


def bash(cmd: str, event: str = 'PreToolUse', **extra) -> dict:
    d = {'hook_event_name': event, 'tool_name': 'Bash', 'tool_input': {'command': cmd}, 'cwd': ROOT, 'tool_use_id': 'toolu_T1'}
    d.update(extra)
    return d


def check(name: str, ok: bool, detail=''):
    global N
    N += 1
    if not ok:
        FAILS.append(f'{name}: {detail}')


rc, rows = run(bash('pytest tools/ops/tests/test_x.py -q'))
check('pre: pytest пишется', rc == 0 and len(rows) == 1, (rc, rows))
if rows:
    r = rows[0]
    check('pre: поля', r['gde'] == 'pakardev' and r['etap'] == 'zapusk' and r['kod'] is None and r['okno'] == 'p99' and r['id'] == 'toolu_T1'
          and 'pytest' in r['komanda'] and r['t'] and r['mashina'], r)

rc, rows = run(bash('pytest tools/x.py', 'PostToolUse', tool_response={'stdout': 'ok'}))
check('post: код 0 по умолчанию', rc == 0 and len(rows) == 1 and rows[0]['etap'] == 'konec' and rows[0]['kod'] == 0, (rc, rows))
rc, rows = run(bash('pytest tools/x.py', 'PostToolUse', tool_response={'exit_code': 5}))
check('post: код из ответа', rows and rows[0]['kod'] == 5, rows)
rc, rows = run(bash('pytest tools/x.py', 'PostToolUseFailure', tool_response={'stderr': 'boom'}))
check('сбой: код 1 по умолчанию', rows and rows[0]['etap'] == 'konec' and rows[0]['kod'] == 1, rows)
rc, rows = run(bash('pytest tools/x.py', 'PostToolUse', tool_response={'interrupted': True}))
check('прервано: 130', rows and rows[0]['kod'] == 130, rows)

for name, cmd in (('vitest', 'pnpm exec vitest run'), ('playwright', 'pnpm exec playwright test e2e/a.spec.ts'), ('tsc', 'pnpm exec tsc --noEmit'),
                  ('next build', 'next build'), ('абс. python', '/home/pakar/venvs/scout/bin/python -m pytest a.py -n 2'),
                  ('в bash -c', "bash -c 'cd /tmp && pytest a.py'")):
    rc, rows = run(bash(cmd))
    check(f'тяжёлое пишется: {name}', rc == 0 and len(rows) == 1, (rc, rows))

for name, cmd in (('git status', 'git status --short'), ('ls', 'ls -la'), ('grep', 'grep -rn pytest tools/ops'),
                  ('через na-azure', 'na-azure pytest tools/x.py -q'), ('через bash na-azure', 'bash ~/remlab-logs/na-azure pytest x.py'),
                  ('через azure_run', 'python3 tools/ops/azure_run.py --azure -- pytest x.py'), ('через r', "r 'pytest x.py'"), ('пусто', '')):
    rc, rows = run(bash(cmd))
    check(f'не пишется: {name}', rc == 0 and rows == [], (rc, rows))

# Z2264, замечание p13: слово «na-azure» / «azure_run» / одиночная «r» в ТЕКСТЕ — не свой запуск, тяжёлое локальное пишется
for name, cmd in (('имя теста azure_run', 'pytest tools/ops/tests/test_azure_run.py -q'), ('echo na-azure; pytest', 'echo na-azure; pytest x.py'),
                  ('commit с r в тексте; pytest', 'git commit -m "правка r и na-azure" ; pytest a.py'), ('na-azure и следом локальный pytest', 'na-azure pytest a.py && pytest b.py'),
                  ('r.txt в конвейере', 'cat r.txt | pytest a.py')):
    rc, rows = run(bash(cmd))
    check(f'слово в тексте не прячет тяжёлое: {name}', rc == 0 and len(rows) == 1, (rc, rows))
for name, cmd in (('nice+timeout+na-azure', 'nice -n 19 timeout 60 na-azure pytest x.py'), ('VAR= na-azure', 'REMLAB_OKNO=p13 NA_AZURE_T=1800 bash ~/remlab-logs/na-azure pytest x.py -q'),
                  ('na-azure в двух кусках', 'na-azure pytest a.py && na-azure pytest b.py'), ('cd; na-azure', 'cd /x && na-azure pnpm typecheck'), ('r без кавычек', 'r pytest x.py')):
    rc, rows = run(bash(cmd))
    check(f'через свой пускатель не пишется: {name}', rc == 0 and rows == [], (rc, rows))

sys.path.insert(0, HERE)
import zhurnal_testov as ZT  # noqa: E402
assert [s for s in ZT.segmenty('a "x; y" ; b && c | d\ne')] == ['a "x; y"', 'b', 'c', 'd', 'e']
STARYJ_RX = ZT.re.compile(r'na-azure|azure_run|(^|[\s;&|(])r\s')      # мутант: прежняя проверка «слово встретилось где угодно»
for cmd in ('pytest tools/ops/tests/test_azure_run.py -q', 'echo na-azure; pytest x.py', 'git commit -m "правка r и na-azure" ; pytest a.py'):
    check(f'мутант (прежняя проверка) прячет тяжёлое: {cmd}', STARYJ_RX.search(cmd) is not None and ZT.tyazheloe(cmd, ROOT) is True and ZT.vse_cherez_svoi(cmd) is False, cmd)
rc, rows = run({'hook_event_name': 'PreToolUse', 'tool_name': 'Edit', 'tool_input': {'command': 'pytest'}, 'cwd': ROOT})
check('не Bash — не пишется', rc == 0 and rows == [], (rc, rows))
rc, rows = run(bash('pytest x.py', 'Stop'))
check('чужое событие — не пишется', rc == 0 and rows == [], (rc, rows))
for name, raw in (('мусор', 'не json'), ('пусто', ''), ('список', '[1,2]'), ('нет cwd', json.dumps({'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'tool_input': {'command': 'pytest a.py'}}))):
    rc, _ = run(raw)
    check(f'fail-open: {name}', rc == 0, rc)
rc, rows = run(bash('pytest a.py'), okno='Окно с пробелом/и знаками')
check('имя окна чистится', rows and rows[0]['okno'].replace('_', '').isascii() and ' ' not in rows[0]['okno'] and '/' not in rows[0]['okno'], rows)
rc, rows = run(bash('pytest ' + 'x' * 1000))
check('команда ≤300', rows and len(rows[0]['komanda']) == 300, rows)

if FAILS:
    print(f'zhurnal_testov_test: ПАДЕНИЙ {len(FAILS)} из {N}')
    for f in FAILS:
        print('  ✗', f)
    sys.exit(1)
print(f'zhurnal_testov_test: {N} проверок — ok')
