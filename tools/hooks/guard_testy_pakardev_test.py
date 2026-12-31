#!/usr/bin/env python3
"""Тест ворот `guard_testy_pakardev.py` (Z2265, шаг 5 плана Астры, уровни 1–2): хук PreToolUse и обёртки PATH. Запуск: python tools/hooks/guard_testy_pakardev_test.py
Хук и обёртки запускаются настоящими процессами; журнал — во временной папке; настоящий python/pytest не нужен (в «настоящий» каталог кладётся заглушка, печатающая REAL)."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
HOOK = os.path.join(HERE, 'guard_testy_pakardev.py')
OBERTKA = os.path.join(ROOT, 'tools', 'ops', 'worker-bin', '_obertka')
USTANOVIT = os.path.join(ROOT, 'tools', 'ops', 'worker-bin', 'ustanovit.sh')
TMP = tempfile.mkdtemp(prefix='guard-testy-')
ZHURNAL = os.path.join(TMP, 'zhurnal.jsonl')
FAILS = []
N = 0


def check(name, ok, info=''):
    global N
    N += 1
    if not ok:
        FAILS.append(name)
        print(f'FAIL {name} {info}')


def hook(cmd, rol='рабочий', okno='p99', tool='Bash', stdin=None):
    env = {k: v for k, v in os.environ.items() if k not in ('REMLAB_ROLE', 'REMLAB_OKNO')}
    if rol is not None:
        env['REMLAB_ROLE'] = rol
    env['REMLAB_OKNO'] = okno
    env['NA_AZURE_ZHURNAL'] = ZHURNAL
    vkhod = stdin if stdin is not None else json.dumps({'hook_event_name': 'PreToolUse', 'tool_name': tool, 'tool_input': {'command': cmd}, 'cwd': ROOT}, ensure_ascii=False)
    p = subprocess.run([sys.executable, HOOK], input=vkhod, capture_output=True, text=True, env=env, timeout=60, cwd=ROOT)
    return p.returncode, p.stderr


def strok_zhurnala():
    try:
        return [json.loads(x) for x in open(ZHURNAL, encoding='utf-8') if x.strip()]
    except OSError:
        return []


# ---- уровень 2: хук ----
OTKAZ = [
    '/home/pakar/venvs/scout/bin/python -m pytest tools/scout/tests/test_x.py -q',
    'python3 -m pytest -n auto tools',
    'pytest -n2 a.py', 'pytest -n 2 a.py', 'pytest --numprocesses=4 a.py',
    'pnpm exec vitest run tests/a.test.ts', 'pnpm run test', 'pnpm typecheck', 'pnpm build',
    'npx playwright test', 'pnpm exec playwright test', 'npx vitest', 'next build', 'pnpm next build', 'tsc --noEmit', 'npx tsc -p .',
    'bash -c "cd x && pytest a.py"', 'env FOO=1 timeout 60 pytest a.py', 'timeout 100 nice -n 5 /home/pakar/venvs/scout/bin/python3 -m pytest a.py',
    'cd tools && git status && pytest a.py',
    'bash tools/ops/mutanty.sh', 'bash ~/remlab-logs/T-1/mutanty-s53.sh', 'python3 tools/scout/check_mutants.py', 'timeout 120 python3 -B mutants.py',
    'bash -c "bash mutanty-zapusk.sh"', 'python3 /x/z3074_mut.py', 'python3 -I mut53.py', 'pnpm lint', 'pnpm exec eslint .', 'npx eslint app',
]
for c in OTKAZ:
    kod, err = hook(c)
    check(f'отказ: {c}', kod == 2 and 'ОТКАЗ 126' in err and 'na-azure' in err, f'kod={kod} err={err[:120]}')

PUSKAT = [
    'git status', 'git diff --stat', 'ls -la', 'grep -rn pytest tools | head', 'echo pytest',
    'python3 -c "print(1)"', 'python3 tools/x.py', 'pnpm install', 'node --check app.js', 'cat mutanty.sh', 'cat z3074_mut.py', 'echo mut.txt', 'grep mutanty notes.md', 'echo "bash mutanty.sh"',
    'bash ~/remlab-logs/na-azure pytest a.py -q', 'bash ~/remlab-logs/na-azure pnpm typecheck', 'NA_AZURE_T=1800 bash ~/remlab-logs/na-azure python scripts/x.py',
    'bash ~/remlab-logs/na-azure bash mutanty-s53.sh',
    'python3 -B /home/pakar/igor/remlab/tools/ops/azure_run.py --azure --okno p7 -- pytest a.py',
    'ssh -o BatchMode=yes common@192.168.0.195 /home/common/.local/bin/ochered-rabochih spisok',
]
for c in PUSKAT:
    kod, err = hook(c)
    check(f'пускает: {c}', kod == 0 and err == '', f'kod={kod} err={err[:120]}')

for rol in ('директор', 'ведущий', '', None):
    kod, err = hook('/home/pakar/venvs/scout/bin/python -m pytest a.py', rol=rol)
    check(f'не работник пускается (роль={rol!r})', kod == 0 and err == '', f'kod={kod}')
kod, _ = hook('pytest a.py', tool='Edit')
check('не Bash — пускает', kod == 0)
for vkhod in ('', 'не json', '{"tool_name": "Bash"}', '[]', json.dumps({'tool_name': 'Bash', 'tool_input': None})):
    kod, _ = hook('', stdin=vkhod)
    check(f'fail-open на {vkhod[:20]!r}', kod == 0, f'kod={kod}')

z = strok_zhurnala()
check('журнал: по строке на каждый отказ, etap=otkaz, kod 126, окно', len(z) == len(OTKAZ) and all(x['etap'] == 'otkaz' and x['kod'] == 126 and x['okno'] == 'p99' and x['gde'] == 'pakardev' for x in z), f'{len(z)} из {len(OTKAZ)}')
check('журнал: команда сохранена', any('mutanty-s53.sh' in x['komanda'] for x in z))

# ---- уровень 1: обёртки ----
BIN = os.path.join(TMP, 'bin')
NASTOYASHCHIE = os.path.join(TMP, 'nastoyashchie')
os.makedirs(NASTOYASHCHIE)
for n in ('python', 'python3', 'pytest', 'pnpm', 'npx', 'vitest', 'playwright', 'next'):
    p = os.path.join(NASTOYASHCHIE, n)
    with open(p, 'w', encoding='utf-8') as f:
        f.write('#!/bin/sh\necho "REAL:' + n + ' $*"\n')
    os.chmod(p, 0o755)
r = subprocess.run(['bash', USTANOVIT, BIN], capture_output=True, text=True, timeout=30)
check('установщик ставит 9 обёрток', r.returncode == 0 and sorted(os.listdir(BIN)) == sorted(['na-azure', 'python', 'python3', 'pytest', 'pnpm', 'npx', 'vitest', 'playwright', 'next']) and all(os.access(os.path.join(BIN, n), os.X_OK) for n in os.listdir(BIN)), r.stderr[:100])


def obertka(imya, *args, rol='рабочий', guard=HOOK):
    env = {k: v for k, v in os.environ.items() if k not in ('REMLAB_ROLE', 'REMLAB_OKNO', 'REMLAB_GUARD')}
    env['PATH'] = BIN + ':' + NASTOYASHCHIE + ':' + env.get('PATH', '/usr/bin:/bin')
    env['NA_AZURE_ZHURNAL'] = ZHURNAL
    env['REMLAB_GUARD'] = guard
    env['REMLAB_OKNO'] = 'p98'
    if rol is not None:
        env['REMLAB_ROLE'] = rol
    p = subprocess.run([imya, *args], capture_output=True, text=True, env=env, timeout=60, cwd=ROOT)
    return p.returncode, p.stdout.strip(), p.stderr


for imya, args in (('pytest', ['tools/x.py', '-q']), ('python', ['-m', 'pytest', 'a.py']), ('python3', ['-m', 'pytest', '-n', '2', 'a.py']), ('pnpm', ['typecheck']), ('pnpm', ['exec', 'vitest', 'run']),
                   ('npx', ['playwright', 'test']), ('vitest', ['run']), ('playwright', ['test']), ('next', ['build']), ('python3', ['tools/check_mutants.py'])):
    kod, out, err = obertka(imya, *args)
    check(f'обёртка {imya} {args[:2]} → 126 с подсказкой na-azure, настоящая не запущена', kod == 126 and 'REAL' not in out and 'na-azure' in err and 'ОТКАЗ 126' in err and 'bash ~/remlab-logs/na-azure' not in err, f'kod={kod} out={out} err={err[:100]}')
for imya, args in (('python3', ['-c', 'print(1)']), ('python', ['tools/x.py']), ('pnpm', ['install']), ('next', ['--version']), ('python3', ['--version'])):
    kod, out, err = obertka(imya, *args)
    check(f'обёртка {imya} {args[:2]} → настоящая программа', kod == 0 and out.startswith('REAL:' + imya), f'kod={kod} out={out} err={err[:100]}')
kod, out, _ = obertka('pytest', 'a.py', rol='директор')
check('обёртка у не-работника (директор) пускает', kod == 0 and out.startswith('REAL:pytest'), out)
kod, out, _ = obertka('pytest', 'a.py', guard=os.path.join(TMP, 'нет-ворот.py'))
check('нет файла ворот → пускает (не ломаем работника)', kod == 0 and out.startswith('REAL:pytest'), out)
bad = os.path.join(TMP, 'plohie-vorota.py')
with open(bad, 'w', encoding='utf-8') as f:
    f.write('raise SystemExit(5)\n')
kod, out, _ = obertka('pytest', 'a.py', guard=bad)
check('ворота вернули не 126 (сбой) → пускает', kod == 0 and out.startswith('REAL:pytest'), out)
# na-azure из обёртки доходит до диспетчера (без аргументов — его собственный отказ «нет команды», код 127)
env = dict(os.environ, PATH=BIN + ':' + os.environ.get('PATH', ''))
r = subprocess.run(['na-azure'], capture_output=True, text=True, env=env, timeout=30, cwd=ROOT)
check('na-azure из каталога обёрток зовёт ~/remlab-logs/na-azure', r.returncode in (127, 128) or 'na-azure' in r.stderr, f'rc={r.returncode} {r.stderr[:100]}')
z2 = strok_zhurnala()
check('журнал: отказы обёрток тоже пишутся с окном p98', sum(1 for x in z2 if x['okno'] == 'p98') == 10, str(sum(1 for x in z2 if x['okno'] == 'p98')))

if FAILS:
    print(f'FAIL: {len(FAILS)} из {N}: {FAILS[:5]}')
    sys.exit(1)
print(f'OK: guard_testy_pakardev_test {N} проверок')
