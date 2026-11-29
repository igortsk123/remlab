#!/usr/bin/env python3
"""Строки OCR листа для таблицы комнат /try (этап 1а `try-dva-hoda-01`): ТОТ ЖЕ движок и правила, что `words_on_sheet` (флаг «имена словами» сторожа),
но наружу — все строки с уверенностью, а не только слова-имена: по ним `komnaty_tablica` проверяет, что каждое число «с плана» напечатано на листе.

Кэш — по sha256 ФАЙЛА листа + версии правил OCR (`words_rules.json`, 12 знаков, как `words_on_sheet.rules_ver`): повтор того же файла — без OCR.
Сам OCR — только в venv ocr-trial (rapidocr); этот модуль импортируется где угодно (движок грузится лениво).

  ~/venvs/ocr-trial/bin/python -I tools/floorplan/ocr_stroki.py --ws-dir <папка words_on_sheet.py> [--cache файл.json] лист.png [...]   → JSON на строку
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


def sheet_sha(path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def ocr_ver(ws_dir) -> str:
    return hashlib.sha256((Path(ws_dir) / 'words_rules.json').read_bytes()).hexdigest()[:12]


def _load(cache) -> dict:
    try:
        return json.loads(Path(cache).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def cache_get(cache, sheet, ws_dir) -> list | None:
    """→ строки [(текст, уверенность)] из кэша или None (промах: нет файла/ключа или другая версия правил OCR)."""
    try:
        e = _load(cache).get(sheet_sha(sheet))
        return e['stroki'] if e and e.get('rules') == ocr_ver(ws_dir) else None
    except (OSError, KeyError):
        return None


def cache_put(cache, sheet, ws_dir, stroki: list) -> None:
    c = _load(cache)
    c[sheet_sha(sheet)] = {'rules': ocr_ver(ws_dir), 'stroki': stroki, 'sheet': os.path.basename(str(sheet))}
    tmp = str(cache) + '.tmp%d' % os.getpid()
    Path(tmp).write_text(json.dumps(c, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, cache)


def stroki(sheet, ws_dir) -> list:
    """OCR листа движком `words_on_sheet.ocr_items` (целый лист + плитки) → [[текст, уверенность]]."""
    sys.path.insert(0, str(ws_dir))
    import words_on_sheet as WS
    return [[str(t), round(float(s), 4)] for t, s, _b in WS.ocr_items(str(sheet))]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--ws-dir', required=True)
    ap.add_argument('--cache')
    ap.add_argument('sheets', nargs='+')
    a = ap.parse_args(argv)
    for p in a.sheets:
        hit = cache_get(a.cache, p, a.ws_dir) if a.cache else None
        st = hit if hit is not None else stroki(p, a.ws_dir)
        if hit is None and a.cache:
            cache_put(a.cache, p, a.ws_dir, st)
        print(json.dumps({'list': p, 'cache': hit is not None, 'stroki': st}, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
