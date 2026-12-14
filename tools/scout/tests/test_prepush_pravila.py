#!/usr/bin/env python3
"""prepush гоняет аудит памяти и линтер реестра при правке постоянного слоя правил (директор 14.12, TG 2671).
14.12: правка правил (e28409b7) прошла prepush зелёной, а CI упал на RULES-BUDGET — эти .md не «упоминает» ни одна проверка.
Запуск: python tools/scout/tests/test_prepush_pravila.py (pyyaml)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prepush_pravila')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import prepush_check as PC  # noqa: E402

AUDIT = 'node tools/memory-project-audit.mjs .'
LINT = 'node tools/rules-lint.mjs --check .'
bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


def pick(changed):
    return [u['cmd'] for u in PC.select([], changed, ROOT)]


for f in ('CLAUDE.md', '.memory_bank/INDEX.md', '.claude/rules/review-checklist.md'):
    got = pick([f])
    check(AUDIT in got and LINT in got, f'{f}: аудит памяти и линтер реестра выбраны', got)
got = pick(['CLAUDE.md', '.memory_bank/INDEX.md'])
check(got.count(AUDIT) == 1 and got.count(LINT) == 1, 'два файла слоя — проверки по одному разу', got)
for f in ('.memory_bank/core/catalog.md', '.memory_bank/rules/P-074.md', 'docs/CLAUDE.md', 'README.md'):
    got = pick([f])
    check(AUDIT not in got and LINT not in got, f'(−) {f}: не постоянный слой', got)
pusto = tempfile.mkdtemp(prefix='prepush-pravila-')
check(PC.select([], ['CLAUDE.md'], pusto) == [], '(−) в копии без этих скриптов ничего не выбрано')
print('FAIL: %d' % len(bad) if bad else 'все проверки прошли')
sys.exit(1 if bad else 0)
