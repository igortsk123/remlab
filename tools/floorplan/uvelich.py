#!/usr/bin/env python3
"""Лист для модели-рисующего: увеличение по штриху стен и контраст (T-20261130-risuyushchij-v5; владелец TG 2599/2601/2605/2632–2635, совет 121 § 2).

Меняет ТОЛЬКО байты, которые уходят агенту (`imgs[sid]` раннера). Файлы листа для сторожа/наложения/привязки (`plan.png`, `__b.jpg`, `__d.jpg`) не трогаются:
в них пороги в точках. Ответ модели — в метрах, пересчёта обратно не нужно.

  1. Увеличение — простое правило (владелец TG 2640/2641, «не усложнять»): длинная сторона < min_long_px (800) → k = min(k_max (4), 800 / длинная), LANCZOS4;
     длинная ≥ 800 — лист не трогаем.
  2. Контраст — ВСЕМ листам: CLAHE по яркости L в LAB (цвет заливки — каналы a/b — не трогаем), сетка tile×tile. Сила по листу: блёклый (размах p2..p98 < range_max
     или СКО < std_max) — clip; уже контрастный — мягко, clip_ok; серый фото-скан (почти нет цвета и неровный фон) — не сильнее clip_soft (шум фона не раздуваем).
  3. JPEG q = jpeg_quality (как у воронки).

Пороги и выключатели (увеличение / контраст отдельно) — ОДИН файл `uvelich_rules.json` рядом с модулем (или путь аргументом). Выключен — лист идёт как есть, мета это пишет.
Мета листа (`meta`) идёт в calls.jsonl: k, размеры до/после, kontrast (да/нет, clip, мягко), метрики; sha256 ушедших байт."""
import hashlib
import io
import json
import os

import cv2
import numpy as np
from PIL import Image

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uvelich_rules.json')


def rules(path=None):
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


def factor(w, h, r=None):
    """Во сколько раз увеличить лист w×h. Правило простое (владелец TG 2640/2641): длинная сторона < min_long_px → k = min(k_max, min_long_px / длинная);
    длинная ≥ min_long_px — 1.0 (не трогаем). Выключено — 1.0."""
    u = (r or rules())['uvelich']
    if not u['on']:
        return 1.0
    long_side = max(w, h)
    if long_side >= u['min_long_px']:
        return 1.0
    return min(float(u['k_max']), u['min_long_px'] / float(long_side))


def contrast_stats(rgb):
    """(размах яркости p2..p98, СКО яркости) по серому."""
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    p2, p98 = np.percentile(g, (2, 98))
    return float(p98 - p2), float(g.std())


def bg_unevenness(rgb, tile=8):
    """СКО «уровня бумаги» по сетке tile×tile (p90 яркости клетки): ровный фон ≈ 0–5, неровный фото-скан — больше."""
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = g.shape
    cells = []
    for i in range(tile):
        for j in range(tile):
            c = g[i * h // tile:(i + 1) * h // tile, j * w // tile:(j + 1) * w // tile]
            if c.size:
                cells.append(np.percentile(c, 90))
    return float(np.std(cells)) if cells else 0.0


def mean_saturation(rgb):
    return float(cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)[:, :, 1].mean())


def is_soft_scan(rgb, r=None):
    """Серый фото-скан: почти нет цвета и фон неровный → контраст не сильнее clip_soft."""
    k = (r or rules())['kontrast']
    return mean_saturation(rgb) < k['soft_sat_max'] and bg_unevenness(rgb, k['tile']) > k['soft_bg_std_min']


def clahe_l(rgb, clip, tile):
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=float(clip), tileGridSize=(int(tile), int(tile))).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def prepare(im, r=None):
    """PIL-картинка листа (RGB, прозрачное уже белое) → (PIL-картинка для модели, meta). Не мутирует вход."""
    r = r or rules()
    rgb = np.array(im.convert('RGB'))
    h, w = rgb.shape[:2]
    meta = {'k': 1.0, 'razmer_do': [w, h], 'kontrast': False, 'clip': None, 'myagko': False,
            'uvelich_on': bool(r['uvelich']['on']), 'kontrast_on': bool(r['kontrast']['on'])}
    k = factor(w, h, r)
    if k > 1.0:
        rgb = cv2.resize(rgb, (int(round(w * k)), int(round(h * k))), interpolation=cv2.INTER_LANCZOS4)
        meta['k'] = round(k, 3)
    kc = r['kontrast']
    razmah, rms = contrast_stats(rgb)
    meta['razmah'], meta['rms'] = round(razmah, 1), round(rms, 1)
    if kc['on']:
        pale = razmah < kc['range_max'] or rms < kc['std_max']
        clip = kc['clip'] if pale else kc['clip_ok']
        soft = is_soft_scan(rgb, r)
        if soft:
            clip = min(clip, kc['clip_soft'])
        rgb = clahe_l(rgb, clip, kc['tile'])
        meta.update(kontrast=True, clip=float(clip), myagko=bool(soft), blekly=bool(pale))
    meta['razmer_posle'] = [rgb.shape[1], rgb.shape[0]]
    return Image.fromarray(rgb), meta


def jpeg_bytes(im, r=None):
    buf = io.BytesIO()
    im.convert('RGB').save(buf, 'JPEG', quality=int((r or rules())['jpeg_quality']))
    return buf.getvalue()


def for_model(im, r=None):
    """→ (JPEG-байты для модели, meta с sha256 этих байт)."""
    r = r or rules()
    out, meta = prepare(im, r)
    data = jpeg_bytes(out, r)
    meta['sha256'] = hashlib.sha256(data).hexdigest()
    meta['bytes'] = len(data)
    return data, meta


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 3:
        print('использование: uvelich.py <лист> <выход.jpg>   — печатает мету')
        sys.exit(2)
    data, m = for_model(Image.open(sys.argv[1]))
    open(sys.argv[2], 'wb').write(data)
    print(json.dumps(m, ensure_ascii=False))
