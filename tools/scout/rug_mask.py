"""МАСКА КОВРА ПО ФОТО МАГАЗИНА — одно правило роли «ковёр» (T-20261211-kovry, владелец TG 5131: вырезка съедает светлый рисунок ковра).

Ковёр у нас — плоская картинка на полу, 3D не делаем никогда; маска нужна, чтобы убрать поля карточки магазина (белый или кремовый фон вокруг ковра).
Правило без ID товаров, цвета — только с исходного фото магазина (вырезку нейросетью не берём):
  1) фон = цвет каймы кадра; фоном считаем лишь то, что этого цвета И связано с краем кадра ШИРОКОЙ областью (тонкие перемычки светлого узора
     у края фон не пропускают: открытие маски фона перед связностью), поэтому светлый рисунок ковра не съедается;
  2) внутри внешнего контура дыр нет в принципе: маска = контур целиком;
  3) форма: прямоугольный (в перспективе — выпуклая оболочка) → маска = оболочка целиком; круглый и овальный → эллипс по габариту; фигурный → внешний контур
     с закрытыми дырами;
  4) сторож: доля дыр внутри внешнего контура у СЫРОЙ маски выше порога (фон и рисунок слиты по цвету), фон не нашёлся или контур занял не то —
     фото не принято (`ok=False`), потребитель берёт кадр целиком, как раньше при «маска подозрительно мала».
Пороги — в `RULES` вверху, не в теле функции. Нужны numpy, scipy, PIL; без сети и БД.

    from rug_mask import rug_mask
    mask, info = rug_mask(rgb_uint8_HxWx3)      # mask: bool HxW; info: {'форма', 'ok', 'дыры', 'покрытие', 'фон'}
"""
from __future__ import annotations

import numpy as np

RULES = {
    'bg_tol': 14.0,            # евклидово расстояние до цвета каймы, не дальше — «цвет фона» (JPEG-шум белого фона ~3, мягкая тень ~10)
    'ring_frac': 0.02,         # толщина каймы кадра, доля меньшей стороны
    'edge_inset': 0.008,       # срез маски внутрь от найденного края, доля меньшей стороны (кромка фото и тень)
    'ring_step': 6,           # шаг квантования цветов каймы при поиске кластеров фона
    'ring_share': 0.06,        # кластер каймы — фон, если занимает не меньше этой доли каймы
    'ring_spread': 36.0,      # кайма пёстрая (90-й перцентиль расстояния до медианы больше) — однотонного фона нет, кадр не трогаем
    'open_frac': 0.006,        # радиус открытия маски фона, доля меньшей стороны (минимум 2 px): тоньше — не фон
    'min_cover': 0.30,         # контур меньше этой доли кадра — не ковёр (узор на ковре или потеря контура): не принято
    'max_cover': 0.985,        # контур почти весь кадр — фон не отделился: кадр целиком, принято
    'holes_max': 0.50,         # сторож: доля дыр внутри внешнего контура (замкнутые просветы сырой маски + внутренние точки цвета фона); выше — не принято
    'rect_hull_fill': 0.86,    # площадь оболочки / площадь её габарита: от этого — прямоугольный
    'rect_solidity': 0.88,     # площадь контура / площадь оболочки: от этого оболочка — контур, а не звезда
    'ellipse_iou': 0.93,       # пересечение контура с эллипсом по габариту: от этого — круглый или овальный
}


def _disk(r: int) -> np.ndarray:
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y) <= r * r


def _hull_mask(m: np.ndarray) -> np.ndarray:
    """Выпуклая оболочка маски (растр)."""
    from PIL import Image, ImageDraw
    from scipy.spatial import ConvexHull
    ys, xs = np.nonzero(m)
    if len(xs) < 3:
        return m.copy()
    # только крайние пиксели каждой строки: оболочка та же, точек в разы меньше
    pts = []
    for y in range(int(ys.min()), int(ys.max()) + 1):
        row = np.nonzero(m[y])[0]
        if len(row):
            pts += [(int(row[0]), y), (int(row[-1]), y)]
    pts = np.array(pts, np.float64)
    try:
        hv = pts[ConvexHull(pts).vertices]
    except Exception:  # noqa: BLE001  (все точки на одной прямой)
        return m.copy()
    img = Image.new('L', (m.shape[1], m.shape[0]), 0)
    ImageDraw.Draw(img).polygon([tuple(p) for p in hv], fill=1, outline=1)
    return np.asarray(img, bool) | m


def _ellipse_mask(shape, x0, x1, y0, y1) -> np.ndarray:
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    a, b = max((x1 - x0 + 1) / 2.0, 1.0), max((y1 - y0 + 1) / 2.0, 1.0)
    return ((xx - cx) / a) ** 2 + ((yy - cy) / b) ** 2 <= 1.0


def raw_silhouette(rgb: np.ndarray, rules: dict | None = None) -> tuple[np.ndarray | None, dict]:
    """Сырой контур ковра: всё, что не фон (до заполнения дыр). None — однотонного фона нет."""
    from scipy import ndimage
    R = {**RULES, **(rules or {})}
    px = np.asarray(rgb)[..., :3].astype(np.float32)
    h, w = px.shape[:2]
    b = max(2, int(min(h, w) * R['ring_frac']))
    ring = np.concatenate([px[:b].reshape(-1, 3), px[-b:].reshape(-1, 3), px[:, :b].reshape(-1, 3), px[:, -b:].reshape(-1, 3)])
    # цвета фона — кластеры каймы: белый в углах и кремовый по бокам одной карточки — оба фон (одна медиана кремовый «ковёром» не считала)
    q = (ring // R['ring_step']).astype(np.int32)
    keys, inv, cnt = np.unique(q, axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    cents = [ring[inv == i].mean(axis=0) for i in np.argsort(-cnt) if cnt[i] >= R['ring_share'] * len(ring)][:6]
    if not cents:
        cents = [np.median(ring, axis=0)]
    cents = np.array(cents, np.float32)
    spread = float(np.percentile(np.min(np.linalg.norm(ring[:, None, :] - cents[None], axis=2), axis=1), 90))
    info = {'фон': [[int(v) for v in c] for c in cents], 'разброс_каймы': round(spread, 1)}
    if spread > R['ring_spread']:
        return None, info
    like_bg = np.min(np.linalg.norm(px[:, :, None, :] - cents[None, None], axis=3), axis=2) <= R['bg_tol']
    r = max(2, int(min(h, w) * R['open_frac']))
    wide = ndimage.binary_opening(like_bg, _disk(r))                       # широкие области фона; тонкие перемычки узора отсечены
    lab, _ = ndimage.label(wide)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    outside = np.isin(lab, edge[edge > 0])
    outside = ndimage.binary_dilation(outside, _disk(r + 1)) & like_bg | outside      # вернуть край фона, стёртый открытием, но только цвета фона
    obj = ~outside
    obj = ndimage.binary_opening(obj, np.ones((3, 3)))
    ol, n = ndimage.label(obj)
    if n:
        obj = ol == (int(np.argmax(np.bincount(ol.ravel())[1:])) + 1)
    # «дыры» для сторожа: внутри контура точки цвета фона, не связанные с краем (светлый рисунок, просветы) — мы их закрываем; но если их большая часть
    # контура, ковёр от фона по цвету не отличить и контуру доверять нельзя
    sil = ndimage.binary_fill_holes(obj)
    info['острова'] = float((sil & like_bg).sum() / max(sil.sum(), 1))
    return obj, info


def rug_mask(rgb: np.ndarray, rules: dict | None = None) -> tuple[np.ndarray, dict]:
    """(маска ковра bool HxW, info). `ok=False` — фото не принято: маска = весь кадр (потребитель решает сам, как раньше при «маска мала»)."""
    from scipy import ndimage
    R = {**RULES, **(rules or {})}
    px = np.asarray(rgb)
    h, w = px.shape[:2]
    full = np.ones((h, w), bool)
    raw, info = raw_silhouette(px, R)
    if raw is None:
        info.update({'форма': 'весь кадр', 'ok': True, 'дыры': 0.0, 'покрытие': 1.0, 'причина': 'кайма пёстрая — однотонного фона нет, кадр не трогаем'})
        return full, info
    sil = ndimage.binary_fill_holes(raw)
    holes = float((sil & ~raw).sum() / max(sil.sum(), 1)) + float(info.pop('острова', 0.0))
    cover = float(sil.mean())
    info.update({'дыры': round(holes, 4), 'покрытие': round(cover, 3)})
    if cover < R['min_cover']:
        info.update({'форма': '—', 'ok': False, 'причина': f'контур {cover:.0%} кадра — меньше {R["min_cover"]:.0%}'})
        return full, info
    if cover >= R['max_cover']:
        info.update({'форма': 'весь кадр', 'ok': True, 'причина': 'фон не отделился — кадр целиком'})
        return full, info
    if holes > R['holes_max']:
        info.update({'форма': '—', 'ok': False, 'причина': f'дыр внутри контура {holes:.0%} (порог {R["holes_max"]:.0%}) — фон и рисунок слиты по цвету'})
        return full, info
    ys, xs = np.nonzero(sil)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    box = (x1 - x0 + 1) * (y1 - y0 + 1)
    hull = _hull_mask(sil)
    hull_fill = float(hull.sum() / box)
    solidity = float(sil.sum() / max(hull.sum(), 1))
    ell = _ellipse_mask(sil.shape, x0, x1, y0, y1)
    iou = float((sil & ell).sum() / max((sil | ell).sum(), 1))
    if hull_fill >= R['rect_hull_fill'] and solidity >= R['rect_solidity']:
        mask, shape = hull, 'прямоугольный'
    elif iou >= R['ellipse_iou']:
        mask, shape = ell, 'круглый'
    else:
        mask, shape = sil, 'фигурный'
    rin = int(round(min(h, w) * R['edge_inset']))      # светлая кромка и тень карточки по краю ковра — внутрь на пару пикселей, как срез 2,5 % у браузера (меньше)
    if rin >= 1:
        eroded = ndimage.binary_erosion(mask, _disk(rin))
        mask = eroded if eroded.any() else mask
    info.update({'форма': shape, 'ok': True, 'причина': '', 'охват_оболочки': round(hull_fill, 3), 'плотность': round(solidity, 3), 'эллипс': round(iou, 3)})
    return mask, info


def solidity_loss(mask: np.ndarray) -> float:
    """Мера «выедено»: доля выпуклой оболочки маски, которая в маску не вошла (вмятины, откусы по краю, дыры). У целого прямоугольного ковра ≈ 0."""
    hull = _hull_mask(mask)
    return float((hull & ~mask).sum() / max(hull.sum(), 1))
