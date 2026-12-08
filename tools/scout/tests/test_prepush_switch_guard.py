#!/usr/bin/env python3
"""prepush запускает сторожа выключателей при новом или изменённом файле правил (T-20261208-02).
08.12 дважды (T-33, T-32) новый .json правил без строки в switch-settings.json был зелёным у рабочего и красным только при вливании: файл никто не «упоминает».
Мини-репозиторий с настоящим сторожем: + новый .json правил → проверка выбрана и красная; строка в skip_files → зелёная; файл вне путей сторожа — не выбрана.
Запуск: python tools/scout/tests/test_prepush_switch_guard.py (pyyaml)."""
import io
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prepush_switch_guard')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import prepush_check as PC  # noqa: E402

GUARD = 'python tools/ops/rule_switch_guard.py --check'
RULES = 'tools/scout/rules/'
NOVYJ = 'tools/floorplan/etazhi/novoe_pravilo.json'
bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


def write(root, rel, body):
    os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
    with open(os.path.join(root, rel), 'w', encoding='utf-8') as f:
        f.write(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False))


def settings(root, skip=None, scan=()):
    write(root, RULES + 'switch-settings.json', {'scan': list(scan), 'skip_files': skip or {}, 'settings': {}})


def world():
    root = tempfile.mkdtemp(prefix='prepush-sg-')
    write(root, '.github/workflows/ci.yml', 'name: CI\non: push\njobs:\n  gate:\n    steps:\n      - run: %s\n' % GUARD)
    os.makedirs(os.path.join(root, 'tools/ops'))
    shutil.copy(os.path.join(ROOT, 'tools/ops/rule_switch_guard.py'), os.path.join(root, 'tools/ops/rule_switch_guard.py'))
    write(root, RULES + 'rule-registry.json', {'rules': [], 'groups': {}})
    write(root, RULES + 'switch-guard-threshold.json', {'max_uncovered': 0, 'known': []})
    settings(root)
    return root


def pick(root, changed):
    return PC.select(PC.ci_units(os.path.join(root, '.github/workflows/ci.yml'), root), changed, root)


def run(root, changed):
    out = io.StringIO()
    rc = PC.run_units(pick(root, changed), root, 120, tempfile.mkdtemp(prefix='prepush-sg-rt-'), py=sys.executable, out=out)
    return rc, out.getvalue()


root = world()
write(root, NOVYJ, {'_why': 'проба', 'porog_m': 0.1})
s = pick(root, [NOVYJ])
check([u['cmd'] for u in s] == [GUARD] and s[0]['why'] == [NOVYJ], 'новый .json правил без строки в switch-settings — сторож выбран за него', s)
rc, text = run(root, [NOVYJ])
check(rc == 1 and 'не отнесён' in text and NOVYJ in text and 'ПУШ ОСТАНОВЛЕН' in text, '…и красный: пуш остановлен, файл назван', (rc, text))
settings(root, skip={NOVYJ: 'не про покраску и конвейер: проба'})
rc, text = run(root, [NOVYJ])
check(rc == 0 and 'проверок 1, упало 0' in text, 'строка в skip_files — зелёный', (rc, text))

s = pick(root, [NOVYJ, RULES + 'rule-registry.json'])
check([u['cmd'] for u in s] == [GUARD] and NOVYJ in s[0]['why'], 'вместе с реестром — один запуск, файл правил в причинах (память «зелёного» видит его содержимое)', s)

write(root, 'package.json', {})
write(root, 'data/flat3d/x.json', {})
check(pick(root, ['package.json', 'data/flat3d/x.json', 'tools/floorplan/etazhi/plan.py']) == [], 'файлы вне путей сторожа — не выбран')
settings(root, scan=['data/flat3d/*.json'])
check([u['cmd'] for u in pick(root, ['data/flat3d/x.json'])] == [GUARD], 'путь из scan вне папок правил (список сторожа, не свой) — выбран')
write(root, RULES + 'novoe.json', {'enabled': True})
check([u['cmd'] for u in pick(root, [RULES + 'novoe.json'])] == [GUARD], 'новый файл в tools/scout/rules — выбран')

real = [u['cmd'] for u in pick(ROOT, ['tools/floorplan/etazhi/slipshiesya_dveri.json' if os.path.isfile(os.path.join(ROOT, 'tools/floorplan/etazhi/slipshiesya_dveri.json'))
                                      else 'tools/floorplan/etazhi/dveri_min.json'])]
check(GUARD in real, 'настоящий ci.yml: шаг сторожа найден и выбирается за файл правил /try', real)

print('ИТОГ: %s' % ('OK' if not bad else 'FAIL %d' % len(bad)))
sys.exit(1 if bad else 0)
