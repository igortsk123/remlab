#!/usr/bin/env python3
"""prepush: правка любого файла конвейера 75 (tools/scout/konveyer/, кроме доков) берёт ВСЕ тесты tools/scout/konveyer/tests/ (22.12).
Повод: 7bfcbace6 (новый konveyer/forma_razmery.py в шаге forma) — CI main красный: test_otpechatok «zavisit.json неполон» и test_shag_kak_v_boyu,
а prepush взял 8 тестов из 110 — эти двое изменённых файлов не называют. Мини-репозиторий + настоящий ci.yml.
Запуск: python tools/scout/tests/test_prepush_konveyer.py (pyyaml)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prepush_konveyer')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import prepush_check as PC  # noqa: E402

bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


KT = ['tools/scout/konveyer/tests/test_a.py', 'tools/scout/konveyer/tests/test_b.py', 'tools/scout/konveyer/tests/test_c.py']
FILES = {
    '.github/workflows/ci.yml': """name: CI
on: push
jobs:
  render:
    steps:
      - run: python -m pytest tools/scout/konveyer/tests tools/scout/tests/test_drugoj.py -q
""",
    KT[0]: 'def test_a():\n    assert 1\n',
    KT[1]: 'import shag\n\ndef test_b():\n    assert shag\n',
    KT[2]: 'def test_c():\n    assert 1\n',
    'tools/scout/tests/test_drugoj.py': 'def test_d():\n    assert 1\n',
    'tools/scout/konveyer/shag.py': 'X = 1\n',
    'tools/scout/konveyer/novyj.py': 'Y = 2\n',
    'tools/scout/konveyer/README.md': 'док\n',
    'tools/scout/drugoe.py': 'Z = 3\n',
}


def world():
    root = tempfile.mkdtemp(prefix='prepush-konveyer-')
    for p, body in FILES.items():
        os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
        with open(os.path.join(root, p), 'w', encoding='utf-8') as f:
            f.write(body)
    return root


def tests_of(sel):
    return sorted(t for u in sel if u.get('pytest') for t in u['tests'])


root = world()
units = PC.ci_units(os.path.join(root, '.github/workflows/ci.yml'), root)
s = PC.select(units, ['tools/scout/konveyer/novyj.py'], root)
check(tests_of(s) == KT, 'новый файл конвейера, который ни один тест не называет → все тесты konveyer/tests', tests_of(s))
check(all(u['why'] == ['tools/scout/konveyer/novyj.py'] for u in s if u.get('pytest')), 'причина — изменённый файл', [u['why'] for u in s])
check('tools/scout/tests/test_drugoj.py' not in tests_of(s), '(−) тест вне konveyer/tests того же шага не берётся', tests_of(s))
check(tests_of(PC.select(units, ['tools/scout/konveyer/README.md'], root)) == [], '(−) док в папке конвейера ничего не тянет')
check(tests_of(PC.select(units, ['tools/scout/drugoe.py'], root)) == [], '(−) файл вне конвейера konveyer/tests не тянет')

# настоящий ci.yml: файлы коммита 7bfcbace6 / 924c50576 → весь konveyer/tests, в том числе двое упавших
units = PC.ci_units(os.path.join(ROOT, '.github', 'workflows', 'ci.yml'), ROOT)
vse = sorted({t for u in units if u.get('pytest') for t in u['pytest']['tests'] if t.startswith(PC.KONVEYER_TESTY)})
got = tests_of(PC.select(units, ['tools/scout/konveyer/shag_forma.py', 'tools/scout/konveyer/povtor.py', 'tools/scout/rules/forma-razmery.json'], ROOT))
check(len(vse) > 50 and not [t for t in vse if t not in got], 'настоящий ci.yml: правка shag_forma.py → все %d тестов konveyer/tests' % len(vse), [t for t in vse if t not in got][:5])
check({'tools/scout/konveyer/tests/test_otpechatok.py', 'tools/scout/konveyer/tests/test_shag_kak_v_boyu.py'} <= set(got), 'в том числе test_otpechatok и test_shag_kak_v_boyu (красный CI 22.12)')

print('ИТОГ: %s' % ('OK' if not bad else 'FAIL %d' % len(bad)))
sys.exit(1 if bad else 0)
