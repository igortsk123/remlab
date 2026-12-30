#!/usr/bin/env python3
"""Сверка масок вырезки fal ↔ Salad на наборе фото (Z498; порог a12: медиана IoU ≥ 0,98, минимум ≥ 0,95; решает директор по листам).

Принимает две папки с масками под одним именем файла `<source_sha>.png` (маска — альфа-канал RGBA или яркость L/RGB; порог 128), считает
IoU по каждой паре, медиану и минимум, печатает таблицу и строит листы для глаз: по 5 товаров на лист, строка = fal | Salad | разница
(красный — только fal, синий — только Salad, белый — обе). Только чтение масок, ничего платного и сетевого; Salad не запускает.

  python vyrezka_sverka20.py --fal <папка fal> --salad <папка Salad> [--spisok nabor.tsv] [--listy <папка листов>] [--json итог.json]
  python vyrezka_sverka20.py --selftest

`--spisok` — TSV, первая колонка `source_sha` (заголовок пропускается); без него берутся все `*.png` папки fal. Нет маски с одной из сторон —
строка «нет файла», в итог не входит, порог НЕ выполнен. Размеры разные — Salad-маска приводится к размеру fal по ближайшему соседу (в строке
пометка). Обе пустые — IoU 1,0 с пометкой «пусто»; одна пустая — 0,0. Код возврата: 0 — порог выполнен, 1 — нет, 2 — ошибка запуска.
"""
import argparse
import json
import os
import statistics
import sys

import numpy as np
from PIL import Image, ImageDraw

THRESH = 128
POROG_MEDIANA = 0.98
POROG_MIN = 0.95
NA_LIST = 5
CELL = 260


def read_mask(path: str) -> np.ndarray:
    """Булева маска файла: у RGBA — альфа, иначе яркость (L)."""
    im = Image.open(path)
    ch = im.getchannel('A') if im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info) else im.convert('L')
    return np.asarray(ch) >= THRESH


def iou(a: np.ndarray, b: np.ndarray) -> tuple[float, str]:
    """(IoU, пометка): обе пустые — 1,0 «пусто»; одна пустая — 0,0; размеры разные — b приводится к a ближайшим соседом («размер»)."""
    note = ''
    if a.shape != b.shape:
        b = np.asarray(Image.fromarray(b.astype('uint8') * 255).resize((a.shape[1], a.shape[0]), Image.NEAREST)) >= THRESH
        note = 'размер Salad приведён к fal'
    ia, ib = int(a.sum()), int(b.sum())
    if ia == 0 and ib == 0:
        return 1.0, 'пусто (обе маски)'
    inter = int((a & b).sum())
    union = ia + ib - inter
    return (inter / union if union else 0.0), note


def spisok(fal_dir: str, path: str | None) -> list[str]:
    if path:
        rows = [ln.rstrip('\n').split('\t') for ln in open(path, encoding='utf-8') if ln.strip()]
        head = rows[0] if rows else []
        col = head.index('source_sha') if 'source_sha' in head else 0     # колонка `source_sha`; нет заголовка — первая
        body = rows[1:] if 'source_sha' in head else rows
        return [r[col].strip() for r in body if len(r) > col and r[col].strip()]
    return sorted(os.path.splitext(f)[0] for f in os.listdir(fal_dir) if f.lower().endswith('.png'))


def sverit(fal_dir: str, salad_dir: str, shas: list[str]) -> list[dict]:
    rows = []
    for s in shas:
        pf, ps = os.path.join(fal_dir, s + '.png'), os.path.join(salad_dir, s + '.png')
        r = {'sha': s, 'iou': None, 'note': ''}
        miss = [n for n, p in (('fal', pf), ('Salad', ps)) if not os.path.exists(p)]
        if miss:
            r['note'] = 'нет файла: ' + ', '.join(miss)
        else:
            try:
                r['iou'], r['note'] = iou(read_mask(pf), read_mask(ps))
            except Exception as e:  # noqa: BLE001 — битый файл — строка с причиной, прогон не рушим
                r['note'] = f'не прочитано: {type(e).__name__}'
        rows.append(r)
    return rows


def itog(rows: list[dict]) -> dict:
    v = [r['iou'] for r in rows if r['iou'] is not None]
    med = statistics.median(v) if v else None
    mn = min(v) if v else None
    ok = bool(v) and len(v) == len(rows) and med >= POROG_MEDIANA and mn >= POROG_MIN
    return {'n': len(rows), 'sverheno': len(v), 'mediana': med, 'minimum': mn, 'porog_mediana': POROG_MEDIANA, 'porog_min': POROG_MIN, 'porog_vypolnen': ok}


def _cell(mask: np.ndarray) -> Image.Image:
    im = Image.fromarray(mask.astype('uint8') * 255).convert('RGB')
    im.thumbnail((CELL, CELL))
    out = Image.new('RGB', (CELL, CELL), (40, 40, 40))
    out.paste(im, ((CELL - im.width) // 2, (CELL - im.height) // 2))
    return out


def _diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if a.shape != b.shape:
        b = np.asarray(Image.fromarray(b.astype('uint8') * 255).resize((a.shape[1], a.shape[0]), Image.NEAREST)) >= THRESH
    d = np.zeros(a.shape + (3,), 'uint8')
    d[a & b] = (255, 255, 255)
    d[a & ~b] = (230, 40, 40)       # только fal — красный
    d[~a & b] = (50, 90, 240)       # только Salad — синий
    return d


def listy(fal_dir: str, salad_dir: str, rows: list[dict], out_dir: str) -> list[str]:
    """Листы по NA_LIST товаров: строка = подпись | fal | Salad | разница. Возвращает пути файлов."""
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for k in range(0, len(rows), NA_LIST):
        chunk = rows[k:k + NA_LIST]
        sheet = Image.new('RGB', (3 * CELL + 6, len(chunk) * (CELL + 28)), (20, 20, 20))
        dr = ImageDraw.Draw(sheet)
        for i, r in enumerate(chunk):
            y = i * (CELL + 28)
            iv = 'нет' if r['iou'] is None else f"{r['iou']:.4f}"
            dr.text((4, y + 4), f"{k + i + 1}. {r['sha'][:12]}  IoU {iv}  {r['note']}", fill=(255, 255, 255))
            for j, t in enumerate(('fal', 'Salad', 'разница: красный — только fal, синий — только Salad')):
                dr.text((j * (CELL + 3) + 4, y + 14), t, fill=(180, 180, 180))
            pf, ps = os.path.join(fal_dir, r['sha'] + '.png'), os.path.join(salad_dir, r['sha'] + '.png')
            a = read_mask(pf) if os.path.exists(pf) else None
            b = read_mask(ps) if os.path.exists(ps) else None
            cells = [_cell(a) if a is not None else Image.new('RGB', (CELL, CELL), (80, 0, 0)),
                     _cell(b) if b is not None else Image.new('RGB', (CELL, CELL), (80, 0, 0))]
            if a is not None and b is not None:
                d = Image.fromarray(_diff(a, b))
                d.thumbnail((CELL, CELL))
                c3 = Image.new('RGB', (CELL, CELL), (40, 40, 40))
                c3.paste(d, ((CELL - d.width) // 2, (CELL - d.height) // 2))
            else:
                c3 = Image.new('RGB', (CELL, CELL), (80, 0, 0))
            for j, c in enumerate(cells + [c3]):
                sheet.paste(c, (j * (CELL + 3), y + 24))
        p = os.path.join(out_dir, f'list-{k // NA_LIST + 1}.png')
        sheet.save(p)
        paths.append(p)
    return paths


def stroki(rows: list[dict], it: dict) -> list[str]:
    out = [f"{'№':>3} {'source_sha':<14} {'IoU':>7}  пометка"]
    for i, r in enumerate(rows, 1):
        out.append(f"{i:>3} {r['sha'][:12]:<14} {('нет' if r['iou'] is None else format(r['iou'], '.4f')):>7}  {r['note']}")
    f = lambda x: 'нет' if x is None else f'{x:.4f}'  # noqa: E731
    out.append(f"сверено {it['sverheno']} из {it['n']}; медиана {f(it['mediana'])} (порог ≥ {POROG_MEDIANA}); минимум {f(it['minimum'])} (порог ≥ {POROG_MIN})")
    out.append('ПОРОГ ВЫПОЛНЕН' if it['porog_vypolnen'] else 'ПОРОГ НЕ ВЫПОЛНЕН (или есть пары без файла) — решает директор по листам')
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--fal')
    ap.add_argument('--salad')
    ap.add_argument('--spisok')
    ap.add_argument('--listy')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not (a.fal and a.salad) or not os.path.isdir(a.fal) or not os.path.isdir(a.salad):
        print('нужны --fal и --salad (существующие папки)', file=sys.stderr)
        return 2
    rows = sverit(a.fal, a.salad, spisok(a.fal, a.spisok))
    it = itog(rows)
    print('\n'.join(stroki(rows, it)))
    if a.listy:
        print('листы: ' + ', '.join(listy(a.fal, a.salad, rows, a.listy)))
    if a.json:
        json.dump({'itog': it, 'stroki': rows}, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0 if it['porog_vypolnen'] else 1


def selftest() -> int:
    sq = np.zeros((40, 40), bool)
    sq[10:30, 10:30] = True
    assert iou(sq, sq.copy()) == (1.0, '')
    sh = np.roll(sq, 4, axis=1)                                   # сдвиг на 4 из 20: пересечение 16×20, объединение 24×20
    assert abs(iou(sq, sh)[0] - 320 / 480) < 1e-9
    assert iou(np.zeros((5, 5), bool), np.zeros((5, 5), bool))[0] == 1.0
    assert iou(sq, np.zeros_like(sq))[0] == 0.0
    big = np.kron(sq, np.ones((2, 2), bool))                      # другой размер: Salad 80×80 приводится к fal 40×40
    assert iou(sq, big) == (1.0, 'размер Salad приведён к fal')
    it = itog([{'sha': 'a', 'iou': 1.0, 'note': ''}, {'sha': 'b', 'iou': 0.9, 'note': ''}])
    assert it['mediana'] == 0.95 and it['minimum'] == 0.9 and not it['porog_vypolnen']
    print('selftest ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
