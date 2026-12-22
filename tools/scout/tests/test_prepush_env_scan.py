#!/usr/bin/env python3
"""prepush по правке скрипта конвейера запускает сторож окружения (22.12, красный CI main 11:30, починка fd29cd5ef).
r3 добавил os.environ RT_DARK_RULES в tools/assets/runtime_mesh.py без записи в rules/rules-label.json: test_paint_run_all_card.py упал в CI 3 раза, а prepush его не выбрал —
тест обходит скрипты цепочкой «рецепт покраски → импорты» (rules_label.conveyor_files) и ни один не называет. Теперь тест, чей КОД зовёт env_gaps(, идёт при правке
любого .py из обхода; обход берётся из rules_label.py проверяемой копии (один источник). Мини-репозиторий + настоящий ci.yml.
Запуск: python tools/scout/tests/test_prepush_env_scan.py (pyyaml)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prepush_env_scan')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import prepush_check as PC  # noqa: E402

bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


CI = """name: CI
on: push
jobs:
  gate:
    steps:
      - run: python tools/scout/tests/test_env.py
      - run: python tools/scout/tests/test_other.py
      - run: python -m pytest tools/scout/pt -q
"""
OBHOD = ['tools/assets/runtime.py', 'tools/scout/step.py']
LIB = ('import json, os\n'
       'def load_cfg(path):\n    return json.load(open(path))\n'
       'def conveyor_files(root, cfg):\n    return sorted(cfg["obhod"]), []\n'
       'def env_gaps(root):\n    return []\n')
FILES = {
    '.github/workflows/ci.yml': CI,
    'tools/scout/rules/rules-label.json': '{"obhod": %s}\n' % str(OBHOD).replace("'", '"'),
    'tools/scout/rules_label.py': LIB,
    'tools/scout/tests/test_env.py': 'import rules_label as RL\nassert RL.env_gaps(".") == []\n',
    'tools/scout/tests/test_other.py': '"""Не зовёт env_gaps(root)."""\n# env_gaps(ROOT) — только в комментарии\ndef env_gaps(x):\n    return x\n',
    'tools/scout/pt/test_pt_env.py': 'import paint_run_all as RA\n\ndef test_x():\n    assert RA.env_gaps() == []\n',
    'tools/scout/pt/test_pt_plain.py': 'def test_y():\n    assert 1\n',
    'tools/assets/runtime.py': 'import os\nX = os.environ.get("X")\n',
    'tools/scout/step.py': 'print(1)\n',
    'tools/assets/outside.py': 'print(2)\n',
}


def world(lib=LIB):
    root = tempfile.mkdtemp(prefix='prepush-envscan-')
    for p, body in dict(FILES, **{'tools/scout/rules_label.py': lib}).items():
        os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
        with open(os.path.join(root, p), 'w', encoding='utf-8') as f:
            f.write(body)
    return root


def pick(root, changed):
    return PC.select(PC.ci_units(os.path.join(root, '.github/workflows/ci.yml'), root), changed, root)


root = world()
check(PC.env_scan_files(root) == sorted(OBHOD), 'обход — из rules_label.conveyor_files проверяемой копии', PC.env_scan_files(root))
s = pick(root, ['tools/assets/runtime.py'])
cmds = [u['cmd'] for u in s]
check('python tools/scout/tests/test_env.py' in cmds, 'правка скрипта из обхода → тест, зовущий env_gaps(, выбран', cmds)
check('python -m pytest tools/scout/pt/test_pt_env.py -q' in cmds, 'то же для pytest-теста; соседний pytest-тест — нет', cmds)
check('python tools/scout/tests/test_other.py' not in cmds, '(−) env_gaps( только в комментарии/docstring и «def env_gaps(» — не сторож', cmds)
check(all(u['why'] == ['tools/assets/runtime.py'] for u in s), 'причина — изменённый скрипт (его содержимое видит память «зелёного»)', [u['why'] for u in s])
check(pick(root, ['tools/assets/outside.py']) == [], '(−) скрипт вне обхода сторожа ничего не тянет')
check(pick(root, ['tools/scout/rules/other.json']) == [], '(−) без правки .py обход не считается и тест не берётся')
broken = world(lib='raise RuntimeError("сломан")\n')
check(PC.env_scan_files(broken) is None, 'rules_label.py не загрузился → None (не «пусто»)', PC.env_scan_files(broken))
got = [u['cmd'] for u in pick(broken, ['tools/assets/outside.py'])]
check('python tools/scout/tests/test_env.py' in got, 'обход не прочитан → тест берётся при правке любого .py в tools/ (осторожно, не молча)', got)

# настоящий ci.yml и настоящий обход: повод 22.12 — правка runtime_mesh.py
CARD, LABEL = 'python tools/scout/tests/test_paint_run_all_card.py', 'python tools/scout/tests/test_rules_label.py'
fs = PC.env_scan_files(ROOT)
check(bool(fs) and 'tools/assets/runtime_mesh.py' in fs, 'настоящий обход содержит tools/assets/runtime_mesh.py', (fs or [])[:5])
import rules_label as RL  # noqa: E402
check(fs == RL.conveyor_files(ROOT)[0], 'настоящий обход = rules_label.conveyor_files (тот же список, что у сторожа в тесте)')
units = PC.ci_units(os.path.join(ROOT, '.github', 'workflows', 'ci.yml'), ROOT)
got = [u['cmd'] for u in PC.select(units, ['tools/assets/runtime_mesh.py'], ROOT)]
check(CARD in got, 'настоящий ci.yml: правка runtime_mesh.py → test_paint_run_all_card.py выбран', got)
check(LABEL in got, 'настоящий ci.yml: правка runtime_mesh.py → test_rules_label.py выбран', got)
out = next((f for f in ('tools/ops/conveyor_ids.py', 'tools/ops/deploy_need.py') if os.path.isfile(os.path.join(ROOT, f)) and f not in fs), None)
if out:
    got = [u['cmd'] for u in PC.select(units, [out], ROOT)]
    check(CARD not in got, '(−) настоящий ci.yml: правка %s (вне обхода) test_paint_run_all_card.py не тянет' % out, got)

print('ИТОГ: %s' % ('OK' if not bad else 'FAIL %d' % len(bad)))
sys.exit(1 if bad else 0)
