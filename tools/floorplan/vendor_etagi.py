"""Одноразовый помощник S2: собирает tools/floorplan/etagi_obyavlenie.py из исходников сбора БУКВА В БУКВУ (ast-сегменты), чтобы не переписывать руками.
Запуск: python3 -I tools/floorplan/vendor_etagi.py <куда писать> (нужна папка сбора ~/remlab-logs/etazhi-walls)."""
import ast
import hashlib
import os
import sys

W = os.path.expanduser('~/remlab-logs/etazhi-walls')
OB = W + '/obyavlenie.py'
CO = W + '/ru_collect_svezhie2h.py'
OB_NAMES = ['NUM', 'WORDNUM', 'f2', 'strip_tags', 'PHONE', 'DROP_LINE', 'clean_text', 'description_lines', 'snippets', 'parse_bathroom', 'parse_balcony', 'CTRL', 'strip_ctrl', 'parse_page', 'dlya_llm']
CO_NAMES = ['BLOCK_MAX', 'UA', 'is_blocked_bytes', 'parse_listing', 'addr_of']


def segs(path, names):
    src = open(path, encoding='utf-8').read()
    tree = ast.parse(src)
    out = {}
    for n in tree.body:
        nm = None
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            nm = n.name
        elif isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            nm = n.targets[0].id
        if nm in names:
            out[nm] = ast.get_source_segment(src, n)
    return out, hashlib.sha256(src.encode()).hexdigest()


def main():
    ob, ob_sha = segs(OB, OB_NAMES)
    co, co_sha = segs(CO, [x for x in CO_NAMES if x != 'is_blocked_bytes'] + ['is_blocked'])
    miss = [x for x in OB_NAMES if x not in ob] + [x for x in CO_NAMES if x not in co and x != 'is_blocked_bytes']
    if miss:
        print('нет в исходниках:', miss)
        sys.exit(1)
    # is_blocked в сборе читает файл; здесь та же проверка по байтам (признаки — те же две строки, урок 1129)
    head = '''"""Разбор страницы объявления etagi — КОПИЯ из сбора (срез С2 /try, rab5/try-S2, 29.11). Функции взяты БУКВА В БУКВУ (ast-сегменты), не переписаны:
  · parse_page, dlya_llm и помощники — из ~/remlab-logs/etazhi-walls/obyavlenie.py (sha256 %s);
  · parse_listing, addr_of, BLOCK_MAX, UA — из ~/remlab-logs/etazhi-walls/ru_collect_svezhie2h.py (sha256 %s);
  · is_blocked_bytes — признаки блока те же, что в is_blocked сбора (оба вида капчи, урок 1129), но по байтам, а не по файлу.
Почему копия: сбор лежит ВНЕ репозитория (на CI его нет), а тест на сохранённой странице должен идти в CI. Единый источник истины держит сторож расхождений:
tests/floorplan/test_try_ssylka.py::test_parser_same_as_sbor сверяет этот разбор с живым `obyavlenie.py` на сохранённых страницах (есть папка сбора — сверяет, на CI пропускает).
Менять разбор — ТОЛЬКО правкой исходника сбора и пересборкой этого файла: `python3 -I tools/floorplan/vendor_etagi.py tools/floorplan/etagi_obyavlenie.py` (на машине сбора), руками не править."""
import html as ihtml
import json  # noqa: F401  (нужен для совместимости копии)
import re

''' % (ob_sha[:12], co_sha[:12])
    parts = [head]
    for nm in ('NUM', 'WORDNUM'):
        parts.append(ob[nm] + '\n\n')
    for nm in ('BLOCK_MAX', 'UA'):
        parts.append(co[nm] + '\n\n')
    parts.append('''def is_blocked_bytes(head):
    """Страница-заглушка сайта: «Security check» ИЛИ русская капча «Проверка безопасности» (id=captcha-title); те же два признака, что в is_blocked сбора (урок 1129)."""
    return b'<title>Security check</title>' in head or b'id="captcha-title"' in head


''')
    for nm in ('f2', 'strip_tags', 'PHONE', 'DROP_LINE', 'clean_text', 'description_lines', 'snippets', 'parse_bathroom', 'parse_balcony', 'CTRL', 'strip_ctrl', 'parse_page', 'dlya_llm'):
        parts.append(ob[nm] + ('\n\n\n' if ob[nm].startswith('def ') or nm == 'CTRL' else '\n\n'))
    for nm in ('parse_listing', 'addr_of'):
        parts.append(co[nm] + '\n\n\n')
    open(sys.argv[1], 'w', encoding='utf-8').write(''.join(parts).rstrip('\n') + '\n')
    print('ok', ob_sha[:12], co_sha[:12])


if __name__ == '__main__':
    main()
