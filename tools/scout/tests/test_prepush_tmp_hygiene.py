#!/usr/bin/env python3
"""prepush: правка любого .py под tools/, где в коде есть tempfile или selftest, берёт tools/scout/tests/test_tmp_hygiene.py (22.12).
Повод: красный CI main f74df970b (Z102 р1) — в selftest tools/scout/feed_guard.py tempfile без remlab_tmp.use; prepush тест не взял: файл он не называет
(тест сам обходит все модули tools/scout), а запускается он скриптом, не pytest. Мини-репозиторий + настоящий ci.yml.
Запуск: python tools/scout/tests/test_prepush_tmp_hygiene.py (pyyaml)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prepush_tmp_hygiene')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import prepush_check as PC  # noqa: E402

bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


HYG = 'tools/scout/tests/test_tmp_hygiene.py'
FILES = {
    '.github/workflows/ci.yml': """name: CI
on: push
jobs:
  scout:
    steps:
      - run: python tools/scout/tests/test_tmp_hygiene.py
      - run: python tools/scout/tests/test_drugoj.py
""",
    HYG: 'print("ok")\n',
    'tools/scout/tests/test_drugoj.py': 'print("ok")\n',
    'tools/scout/s_tempfile.py': 'def selftest():\n    import tempfile\n    return tempfile.mkdtemp()\n',
    'tools/scout/s_bez_temp.py': 'def _selftest():\n    return 0\n',
    'tools/scout/s_komment.py': '"""tempfile и selftest — только в пояснении"""\n# tempfile selftest\nX = 1\n',
    'tools/scout/s_prostoj.py': 'X = 1\n',
    'tools/ops/o_tempfile.py': 'import tempfile\nD = tempfile.gettempdir()\n',
    'app/api.py': 'import tempfile\n',
    'tools/scout/README.md': 'tempfile selftest\n',
}


def world():
    root = tempfile.mkdtemp(prefix='prepush-tmp-hyg-')
    for p, body in FILES.items():
        os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
        with open(os.path.join(root, p), 'w', encoding='utf-8') as f:
            f.write(body)
    return root


def cmds(sel):
    return sorted(u['cmd'] for u in sel)


def has_hyg(units, root, changed):
    return any(HYG in u['cmd'] for u in PC.select(units, changed, root))


root = world()
units = PC.ci_units(os.path.join(root, '.github/workflows/ci.yml'), root)
check(has_hyg(units, root, ['tools/scout/s_tempfile.py']), 'модуль с tempfile в selftest (как feed_guard.py) → test_tmp_hygiene.py')
check(has_hyg(units, root, ['tools/scout/s_bez_temp.py']), 'модуль с селфтестом без tempfile → test_tmp_hygiene.py (проверка по выбору «tempfile или selftest»)')
check(has_hyg(units, root, ['tools/ops/o_tempfile.py']), 'tempfile в tools/ops → тот же тест')
check(not has_hyg(units, root, ['tools/scout/s_prostoj.py']), '(−) модуль без tempfile и selftest тест не тянет')
check(not has_hyg(units, root, ['tools/scout/s_komment.py']), '(−) tempfile/selftest только в комментарии и docstring — не тянет')
check(not has_hyg(units, root, ['tools/scout/README.md']), '(−) док не тянет')
check(not has_hyg(units, root, ['app/api.py']), '(−) .py вне tools/ не тянет')
s = PC.select(units, ['tools/scout/s_tempfile.py'], root)
check(len([u for u in s if HYG in u['cmd']]) == 1 and not [u for u in s if 'test_drugoj' in u['cmd']], 'берётся один этот тест, соседний шаг CI — нет', cmds(s))
check(any(u['why'] == ['tools/scout/s_tempfile.py'] for u in s if HYG in u['cmd']), 'причина — изменённый файл', [u['why'] for u in s])

# настоящий ci.yml и настоящий feed_guard.py: правка его selftest выбирает test_tmp_hygiene.py (красный CI f74df970b)
units = PC.ci_units(os.path.join(ROOT, '.github', 'workflows', 'ci.yml'), ROOT)
check(has_hyg(units, ROOT, ['tools/scout/feed_guard.py']), 'настоящий ci.yml: правка tools/scout/feed_guard.py → test_tmp_hygiene.py')

print('ИТОГ: %s' % ('OK' if not bad else 'FAIL %d' % len(bad)))
sys.exit(1 if bad else 0)
