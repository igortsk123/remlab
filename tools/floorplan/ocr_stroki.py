#!/usr/bin/env python3
"""Строки OCR листа для таблицы комнат /try (этап 1а `try-dva-hoda-01`): ТОТ ЖЕ движок и правила, что `words_on_sheet` (флаг «имена словами» сторожа),
но наружу — все строки с уверенностью, а не только слова-имена: по ним `komnaty_tablica` подсвечивает число «с плана», которого OCR на листе не нашёл
(владелец TG 1997: OCR — только подсветка, значение не меняет).

Повороты (директор, ДОП 4 к T-try-etap1a): лист читается ещё и повёрнутым на 90° и 270° (`--povoroty 0,90,270`) — боковые подписи стен
повёрнутая строка OCR не видит. Строка = [текст, уверенность, поворот°]. Движок и плитки — те же `words_on_sheet._engine/_items/RULES`.

Кэш — по sha256 ФАЙЛА листа + версии правил OCR (`words_rules.json`, 12 знаков, как `words_on_sheet.rules_ver`) + набору поворотов: повтор того же
файла — без OCR; запись без поля `povoroty` (старый кэш) = только 0°.
Сам OCR — только в venv ocr-trial (rapidocr); этот модуль импортируется где угодно (движок грузится лениво).

  ~/venvs/ocr-trial/bin/python -I tools/floorplan/ocr_stroki.py --ws-dir <папка words_on_sheet.py> [--cache файл.json] [--povoroty 0,90,270] лист.png [...]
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


def _pov(povoroty) -> list:
    return sorted({int(p) % 360 for p in (povoroty or (0,))})


def cache_get(cache, sheet, ws_dir, povoroty=(0,)) -> list | None:
    """→ строки [(текст, уверенность, поворот)] нужных поворотов из кэша или None (промах: нет файла/ключа, другая версия правил OCR, не все повороты)."""
    try:
        e = _load(cache).get(sheet_sha(sheet))
        if not e or e.get('rules') != ocr_ver(ws_dir):
            return None
        est = _pov(e.get('povoroty') or [0])
        need = _pov(povoroty)
        if not set(need) <= set(est):
            return None
        return [[s[0], s[1], s[2] if len(s) > 2 else 0] for s in e['stroki'] if (s[2] if len(s) > 2 else 0) in need]
    except (OSError, KeyError, TypeError, IndexError):
        return None


def cache_put(cache, sheet, ws_dir, stroki: list, povoroty=(0,)) -> None:
    c = _load(cache)
    c[sheet_sha(sheet)] = {'rules': ocr_ver(ws_dir), 'povoroty': _pov(povoroty), 'stroki': stroki, 'sheet': os.path.basename(str(sheet))}
    tmp = str(cache) + '.tmp%d' % os.getpid()
    Path(tmp).write_text(json.dumps(c, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, cache)


def _items_img(WS, img) -> list:
    """`words_on_sheet.ocr_items`, но по картинке в памяти (повёрнутой): целый лист + плитки по тем же правилам."""
    eng = WS._engine()
    items = WS._items(eng(img))
    tp = WS.RULES.get('tile_px')
    if tp:
        h, w = img.shape[:2]
        ov = WS.RULES.get('tile_overlap', 100)
        if max(h, w) > WS.RULES.get('tile_min_side', 1200):
            step = tp - ov
            for y in range(0, max(h - ov, 1), step):
                for x in range(0, max(w - ov, 1), step):
                    items += WS._items(eng(img[y:y + tp, x:x + tp]), x, y)
    return items


def stroki(sheet, ws_dir, povoroty=(0,)) -> list:
    """OCR листа движком `words_on_sheet` на каждом повороте → [[текст, уверенность, поворот°]]. 0° — ровно `ocr_items` (как раньше)."""
    sys.path.insert(0, str(ws_dir))
    import words_on_sheet as WS
    sys.path.append(str(Path(__file__).resolve().parent))       # под -I папки скрипта в пути нет; в конец — words_on_sheet остаётся из ws_dir
    import ocr_potoki
    ocr_potoki.ogranichit()                                     # движок words_on_sheet создаётся лениво, уже с пределом потоков
    out = []
    img = None
    for p in _pov(povoroty):
        if p == 0:
            its = WS.ocr_items(str(sheet))
        else:
            import cv2
            if img is None:
                img = cv2.imread(str(sheet))
            rot = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[p]
            its = _items_img(WS, cv2.rotate(img, rot))
        out += [[str(t), round(float(s), 4), p] for t, s, _b in its]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--ws-dir', required=True)
    ap.add_argument('--cache')
    ap.add_argument('--povoroty', default='0')
    ap.add_argument('sheets', nargs='+')
    a = ap.parse_args(argv)
    pov = _pov(int(x) for x in a.povoroty.split(',') if x.strip())
    for p in a.sheets:
        hit = cache_get(a.cache, p, a.ws_dir, pov) if a.cache else None
        if hit is None:
            old = cache_get(a.cache, p, a.ws_dir, [0]) if a.cache and 0 in pov else None    # 0° уже в кэше — дочитываем только повороты
            st = (old or []) + stroki(p, a.ws_dir, [x for x in pov if not (old is not None and x == 0)])
            if a.cache:
                cache_put(a.cache, p, a.ws_dir, st, pov)
        else:
            st = hit
        print(json.dumps({'list': p, 'cache': hit is not None, 'povoroty': pov, 'stroki': st}, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
