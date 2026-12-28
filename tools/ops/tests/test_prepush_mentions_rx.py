"""prepush_check.mentions — шаблоны собираются один раз на имя файла (Z172, директор 28.12 23:24).

Было: `re.search(r'...' + re.escape(имя) + ...)` внутри `mentions`, которая зовётся сотни тысяч раз; своих шаблонов больше 512 (кэш `re`) — их пересобирали
заново: на ветке в 285 файлов `--dry` шёл 4–7 мин (276 из 312 с в `mentions`), а selftest «открытый молчащий пайп» с пределом 180 с падал.
Здесь: ответ тот же, что у прежней записи (эталон ниже), и повторный вызов с тем же файлом берёт шаблон из кэша, а не собирает заново.
Запуск: `python -m pytest tools/ops/tests/test_prepush_mentions_rx.py -q`."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepush_check as pc  # noqa: E402


def etalon(src_path: str, src: str, f: str, unique_base: bool) -> bool:
    """Прежняя запись `mentions` (до кэша шаблонов) — слово в слово."""
    if f in src:
        return True
    rel = os.path.relpath(f, os.path.dirname(src_path) or '.')
    if rel in src:
        return True
    base, parent = os.path.basename(f), os.path.basename(os.path.dirname(f))
    if parent and (f'{parent}/{base}' in src
                   or re.search(r'[\'"]' + re.escape(parent) + r'[\'"]\s*,\s*[\'"]' + re.escape(base) + r'[\'"]', src)):
        return True
    if unique_base and re.search(r'(?<![\w.-])' + re.escape(base) + r'(?![\w-])', src):
        return True
    if f.endswith('.py'):
        stem = re.escape(base[:-3])
        if re.search(r'^\s*(from\s+(\S+\.)?' + stem + r'\s+import\b|import\s+([\w., ]+,\s*)?' + stem + r'\b)', src, re.M):
            return True
    return False


SRCS = [
    'x = 1\n',
    "p = os.path.join(HERE, '..', 'flat215-demo', 'index.html')\n",
    'from tools.scout.rules_label import x\n',
    'import os, rules_label\n',
    'see tools/scout/rules/a.json here\n',
    'run a.json now\n',
    'a.json-extra and b_a.json\n',
    "open('rules', 'a.json')\n",
]
FILES = ['tools/scout/rules/a.json', 'tools/scout/rules_label.py', 'flat215-demo/index.html', 'tools/ops/x.py', 'a.json', 'tools/scout/rules/b.json']


def test_otvet_tot_zhe_chto_u_prezhnej_zapisi():
    for src in SRCS:
        for f in FILES:
            for uniq in (True, False):
                assert pc.mentions('tools/ops/t.py', src, f, uniq) == etalon('tools/ops/t.py', src, f, uniq), (src, f, uniq)


def test_shablon_sobiraetsya_odin_raz_na_imya():
    pc._rx_parent_base.cache_clear()
    pc._rx_unique_base.cache_clear()
    pc._rx_py_import.cache_clear()
    for _ in range(50):
        for src in SRCS:
            pc.mentions('tools/ops/t.py', src, 'tools/scout/rules_label.py', True)
    assert pc._rx_parent_base.cache_info().misses == 1
    assert pc._rx_unique_base.cache_info().misses == 1
    assert pc._rx_py_import.cache_info().misses == 1
    assert pc._rx_parent_base.cache_info().hits > 100


def test_mnogo_raznyh_imen_ne_perebirayut_shablon_zanovo():
    """Больше 512 разных файлов (предел кэша `re`) × 3 прохода: сборок шаблона ровно по числу имён, а не по числу вызовов."""
    pc._rx_unique_base.cache_clear()
    fs = ['tools/d%d/file%d.json' % (i % 7, i) for i in range(700)]
    for _ in range(3):
        for f in fs:
            pc.mentions('tools/ops/t.py', 'nothing here', f, True)
    assert pc._rx_unique_base.cache_info().misses == 700
