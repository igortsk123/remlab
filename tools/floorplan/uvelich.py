#!/usr/bin/env python3
"""Лист для модели-рисующего: увеличение (правило 800 + шаг по проходам между стенами) и контраст (T-20261130-risuyushchij-v5; владелец TG 2599/2601/2605/2632–2641/2671, совет 121 § 2).

Меняет ТОЛЬКО байты, которые уходят агенту (`imgs[sid]` раннера). Файлы листа для сторожа/наложения/привязки (`plan.png`, `__b.jpg`, `__d.jpg`) не трогаются:
в них пороги в точках. Ответ модели — в метрах, пересчёта обратно не нужно.

  1. Увеличение — простое правило (владелец TG 2640/2641, «не усложнять»): длинная сторона < min_long_px (800) → k = min(k_max (4), 800 / длинная), LANCZOS4;
     длинная ≥ 800 — лист не трогаем.
  1б. Шаг по проходам (TG 2668/2671): по маске СТЕН — зазоры между соседними стенами по строкам и столбцам, 10-й процентиль p10 (не минимум); p10 × k1 < 56 →
     k = min(4, 56 / p10) даже у листа ≥ 800, но длинная сторона после ≤ предела картинки модели (2576; из json). Маска стен пуста/не годна → остаётся только правило 800 (строка в мета `k_pochemu`).
  2. Контраст — ВСЕМ листам: CLAHE по яркости L в LAB (цвет заливки — каналы a/b — не трогаем), сетка tile×tile. Сила по листу: блёклый (размах p2..p98 < range_max
     или СКО < std_max) — clip; уже контрастный — мягко, clip_ok; серый фото-скан (почти нет цвета и неровный фон) — не сильнее clip_soft (шум фона не раздуваем).
  3. JPEG q = jpeg_quality (как у воронки).

Пороги и выключатели (увеличение / контраст отдельно) — ОДИН файл `uvelich_rules.json` рядом с модулем (или путь аргументом). Выключен — лист идёт как есть, мета это пишет.
Мета листа (`meta`) идёт в calls.jsonl: k, размеры до/после, kontrast (да/нет, clip, мягко), метрики; sha256 ушедших байт."""
import hashlib
import io
import json
import math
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
    """Серый фото-скан: почти нет цвета и неровный фон → контраст не сильнее clip_soft (шум фона не раздуваем)."""
    k = (r or rules())['kontrast']
    return mean_saturation(rgb) < k['soft_sat_max'] and bg_unevenness(rgb, k['tile']) > k['soft_bg_std_min']


def clahe_l(rgb, clip, tile):
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=float(clip), tileGridSize=(int(tile), int(tile))).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def wall_mask_layers(rgb, r=None):
    """Готовый СТРОГИЙ слой стен из `ink_layers` (тот же, по которому считается наложение): только толстое, а у тонких стен — длинные прямые отрезки; буквы, мебель, штриховка не проходят.
    Лист «не годен» (паспорт: линий почти не видно / сплошное тёмное — цветной лист на тёмном фоне) → (None, 0.0): шаг по проходам такому листу не делаем."""
    import ink_layers as IL
    _sens, strict, pp = IL.layers_of_bgr(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    g = (r or rules())['gaps']
    if not pp.get('годен', True) or int(strict.sum()) < g['wall_min_px']:
        return None, 0.0
    return strict.astype(np.uint8), float(pp.get('t_px', 0.0))


def wall_mask(rgb, r=None, source=None):
    """Маска СТЕН листа (не всех линий: буквы, мебель, штриховка не в счёт) → (маска uint8 0/1 в размере листа, штрих стены в точках листа). Пусто → (None, 0.0).
    Источник — `gaps.mask_source`: 'ink_layers' (готовый строгий слой стен) или 'kachestvo' (способ `etazhi/kachestvo_lista.features`: чернила, штрих по гребню крупных
    пятен, «толстые чернила» = открытие ядром в долю штриха — тот же `ink_t`, что у признака «обрезано»); числа — в `uvelich_rules.json` → gaps."""
    g = (r or rules())['gaps']
    if (source or g['mask_source']) == 'ink_layers':
        return wall_mask_layers(rgb, r)
    h0, w0 = rgb.shape[:2]
    s = min(1.0, g['max_side'] / float(max(h0, w0)))
    small = cv2.resize(rgb, (int(round(w0 * s)), int(round(h0 * s))), interpolation=cv2.INTER_AREA) if s < 1.0 else rgb
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    k = max(g['bg_kernel_min'], int(g['bg_kernel_frac'] * max(h, w))) | 1
    bg0 = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg = cv2.GaussianBlur(bg0, (0, 0), k / 2.0).astype(np.float32)
    ink = ((bg - gray.astype(np.float32)) > np.maximum(g['ink_min_diff'], g['ink_bg_frac'] * bg)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    big_ids = np.where(st[1:, cv2.CC_STAT_AREA] >= g['big_blob_frac'] * h * w)[0] + 1
    if not len(big_ids):
        return None, 0.0
    dt = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
    ridge = (dt == cv2.dilate(dt, np.ones((3, 3), np.uint8))) & (dt >= 1.0) & np.isin(lab, big_ids)
    if ridge.sum() <= g['ridge_min_px']:
        return None, 0.0
    stroke = 2.0 * float(np.median(dt[ridge]))                      # толщина штриха стены в точках уменьшенного листа
    kt = max(g['open_min_px'], int(round(g['open_frac_of_stroke'] * stroke)))
    wall = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kt, kt)))
    if int(wall.sum()) < g['wall_min_px']:
        return None, 0.0
    if s < 1.0:
        wall = cv2.resize(wall, (w0, h0), interpolation=cv2.INTER_NEAREST)
    return wall, stroke / s


def _gaps_1d(line):
    """пробеги фона (0) между двумя кусками стены (1) вдоль одной строки/столбца → длины пробегов"""
    d = np.diff(np.concatenate(([0], line.astype(np.int8), [0])))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    return starts[1:] - ends[:-1] if len(starts) > 1 else starts[:0]


def gap_percentile(mask, r=None):
    """Зазоры между соседними стенами по строкам И столбцам (пробеги фона между пикселями стен) → (p-й процентиль зазора в точках, число пробегов).
    Пробеги короче gap_min_px — дыра маски, не проход. Нет маски или пробегов меньше min_runs → (None, число)."""
    g = (r or rules())['gaps']
    if mask is None:
        return None, 0
    parts = [_gaps_1d(row) for row in mask] + [_gaps_1d(col) for col in mask.T]
    allg = np.concatenate(parts) if parts else np.zeros(0, int)
    allg = allg[allg >= g['gap_min_px']]
    if len(allg) < g['min_runs']:
        return None, int(len(allg))
    return float(np.percentile(allg, g['pct'])), int(len(allg))


def choose_k(w, h, p10, r=None):
    """→ (k, почему). k1 — правило длинной стороны; шаг по проходам: p10 × k1 < target_px → k = min(k_max, target_px / p10) (даже у листа ≥ 800), не больше предела
    картинки модели (model_long_max по длинной; не меньше 1 — лист не уменьшаем). Почему: 'правило 800' | 'проходы' | 'не трогали' (+ пометка про пустую маску)."""
    r = r or rules()
    k1 = factor(w, h, r)
    why = 'правило 800' if k1 > 1.0 else 'не трогали'
    gp = r['gaps']
    if not gp['on']:
        return k1, why + ' (проходы выключены)'
    if p10 is None:
        return k1, why + ' (маска стен пуста или проходов не нашли: только правило длинной стороны)'
    if p10 * k1 < gp['target_px'] and r['uvelich']['on']:
        k2 = min(float(r['uvelich']['k_max']), gp['target_px'] / p10)
        k2 = min(k2, max(1.0, gp['model_long_max'] / float(max(w, h))))
        if k2 > k1:
            return k2, 'проходы'
    return k1, why


def resized_size(width, height, max_edge, max_tokens):
    """Размер, до которого Claude САМ ужимает картинку (перенесено один в один из документации Anthropic, vision-coordinates; клетка 28×28 точек).
    Картинка, уже влезающая в пределы, возвращается как есть. → (ширина, высота). Пределы модели — `uvelich_rules.json` → predel_modeli."""
    def fits(w, h):
        return (math.ceil(w / 28) * 28 <= max_edge and math.ceil(h / 28) * 28 <= max_edge
                and math.ceil(w / 28) * math.ceil(h / 28) <= max_tokens)

    if fits(width, height):
        return (width, height)
    if height > width:
        resized_h, resized_w = resized_size(height, width, max_edge, max_tokens)
        return (resized_w, resized_h)
    aspect_ratio = width / height
    lo, hi = 1, width                     # lo всегда влезает, hi — никогда
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect_ratio), 1)):
            lo = mid
        else:
            hi = mid
    return (lo, max(round(lo / aspect_ratio), 1))


def prepare(im, r=None):
    """PIL-картинка листа (RGB, прозрачное уже белое) → (PIL-картинка для модели, meta). Не мутирует вход."""
    r = r or rules()
    rgb = np.array(im.convert('RGB'))
    h, w = rgb.shape[:2]
    meta = {'k': 1.0, 'razmer_do': [w, h], 'kontrast': False, 'clip': None, 'myagko': False,
            'uvelich_on': bool(r['uvelich']['on']), 'kontrast_on': bool(r['kontrast']['on']), 'prokhody_on': bool(r['gaps']['on'])}
    import plosk_svet as PS
    svet, meta['plosk_svet'] = PS.prigotovit(im, r['plosk_svet'])      # шаг 0 (TG 6958): свет и штрихи ДО увеличения; None — сторож оставил исходный
    if svet is not None:
        rgb = np.array(svet)
    p10 = None
    if r['gaps']['on'] and r['uvelich']['on']:
        mask, meta['shtrikh_sten'] = wall_mask(rgb, r)
        p10, meta['prokhody_n'] = gap_percentile(mask, r)
        meta['shtrikh_sten'] = round(meta['shtrikh_sten'], 2)
    meta['p10_do'] = None if p10 is None else round(p10, 2)
    k, meta['k_pochemu'] = choose_k(w, h, p10, r)
    celevoj = (int(round(w * k)), int(round(h * k))) if k > 1.0 else (w, h)
    pm = r.get('predel_modeli') or {}
    if pm.get('on'):                                   # T-20261207-16: крупнее модель ужмёт молча, и точки стен в её пикселях уедут
        uzhatyj = resized_size(celevoj[0], celevoj[1], int(pm['max_edge']), int(pm['max_tokens']))
        if uzhatyj != celevoj:
            celevoj, k = uzhatyj, uzhatyj[0] / float(w)
            meta['k_pochemu'] += ' · ужато до размера, который модель не ужимает'
    if celevoj != (w, h):
        rgb = cv2.resize(rgb, celevoj, interpolation=cv2.INTER_LANCZOS4 if celevoj[0] > w else cv2.INTER_AREA)
        meta['k'] = round(k, 3)
    meta['p10_posle'] = None
    if p10 is not None:
        meta['p10_posle'] = round(gap_percentile(wall_mask(rgb, r)[0], r)[0] or 0.0, 2) or None
    kc = r['kontrast']
    razmah, rms = contrast_stats(rgb)
    meta['razmah'], meta['rms'] = round(razmah, 1), round(rms, 1)
    if kc['on'] and svet is None:                      # обработанный правилом свет+штрихи лист второго CLAHE не получает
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
