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
    'core_frac': 0.012,        # радиус открытия для тела ковра, доля меньшей стороны (минимум 3 px): тоньше двух радиусов — надпись, значок, бахрома
    'rect_tilt': 8.0,          # прямоугольник ищем при повороте в этих пределах, градусов
    'rect_iou': 0.96,          # тело совпадает с прямоугольником не меньше — стороны прямые, углы 90°; иначе перспектива (оболочка тела)
    'stuff_contrast': 55.0,    # предмет вне ковра — «надпись/значок», если по яркости отличается от ковра больше этого (бахрома цвета ковра не в счёт)
    'stuff_on_ratio': 3.0,     # и не больше стольких раз превышает саму мелочь вне контура (иначе это полоса края ковра, а не надпись)
    'stuff_on_px': 25,         # его контрастный след внутри прямоугольника не меньше стольких px — лежит поверх ковра, фото не принято
    'text_max_h': 0.09,        # буква надписи: высота не больше этой доли меньшей стороны ковра (крупные мотивы узора — не буквы),
    'text_inside': 1,          # из них на самом ковре не меньше стольких букв (Hometex: на угол ковра заходит 1 буква) — надпись на ковре, фото не принято
    'text_run': 3,             # надпись = подряд не меньше стольких значков одной высоты в один ряд (строка букв)
    'stuff_px': 30,         # кусок контура вне прямоугольника не меньше стольких px — «мелочь вне контура» (надпись, значок магазина), только счёт
    'peel_tol': 30.0,          # срез каймы: точка края маски, не дальше стольких от цвета фона, — кайма
    'peel_max': 0.03,          # срез каймы не глубже этой доли меньшей стороны
    'peel_min_contrast': 40.0, # срез каймы только если сам ковёр от фона дальше этого (белый ковёр на белом фоне не режем)
    'side_tol': 9.0,           # срез по сторонам: линия у края отличается от тела ковра (расстояние по RGB) больше этого — тень/кайма
    'side_max': 0.025,         # и не глубже этой доли меньшей стороны
    'side_flat': 14.0,         # срезаемая линия — ровная полоса: 90-й перцентиль отклонения вдоль линии от её медианы не больше этого (рисунок/кромка с узором — не режем)
    'side_strong': 3.0,        # «сильная» часть срезаемой полосы — линии дальше от тела, чем side_tol × это; ровность смотрим только по ней
    'side_bgnear': 80.0,       # полоса не дальше стольких от цвета фона — светлая кромка карточки: допуск ровности ×side_flat_bg
    'side_flat_bg': 2.0,
    'corner_min_contrast': 100.0,   # углы режем, только если ковёр от фона дальше этого (светлый ковёр на белом: узор у угла не отличить от фона — не режем)
    'corner_tol': 0.35,          # допуск «цвет фона» у угла — эта доля контраста тела ковра (не меньше peel_tol)
    'corner_fill': 0.5,          # кусок угла — остаток скругления, если заполняет не больше этой доли своего прямоугольника (светлая плашка в углу — квадрат, не режем)
    'corner_depth': 2.0,
    'straight_bg': 0.85,      # прямая сторона: линию у края снимаем, пока не меньше этой доли её точек — цвета фона (прямая полоса, без выемок по светлому рисунку)
    'text_edge': 0.04,         # надпись считаем только вне полотна и в полосе такой доли меньшей стороны у края кадра или у кромки полотна: рисунок внутри ковра буквами не считается
    'work_px': 800,            # считаем на кадре не больше этого по большей стороне
    'edge_inset': 0.008,     # срез маски внутрь от найденного края, доля меньшей стороны (кромка фото и тень)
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


def _core(sil: np.ndarray, r: int) -> np.ndarray | None:
    """Тело ковра: открытие кругом радиуса r + крупнейший кусок. Всё тоньше 2r (буквы, значки, бахрома, тонкие перемычки) отпадает. None — тела не осталось."""
    from scipy import ndimage
    er = ndimage.distance_transform_edt(sil) > r                   # открытие кругом через расстояния: на порядок быстрее прямого binary_opening
    core = (ndimage.distance_transform_edt(~er) <= r) & sil if er.any() else er
    lab, n = ndimage.label(core)
    if not n:
        return None
    core = lab == (int(np.argmax(np.bincount(lab.ravel())[1:])) + 1)
    return core if core.sum() >= 0.5 * sil.sum() else None


def _rect_fit(core: np.ndarray, R: dict) -> tuple[np.ndarray, float, float] | None:
    """Прямоугольник наименьшей площади вокруг тела при повороте в пределах ±rect_tilt градусов (стороны — по длинным краям тела, не по выбросам).
    → (маска, угол, пересечение с телом). Ковёр в перспективе (трапеция) даёт низкое пересечение — сторож отправит его в оболочку тела."""
    from PIL import Image
    if int(core.sum()) < 50:
        return None
    base = Image.fromarray(core.astype(np.uint8) * 255)
    best = None
    for th in np.arange(-R['rect_tilt'], R['rect_tilt'] + 1e-9, 0.5):
        rot = np.asarray(base.rotate(float(th), Image.NEAREST)) > 127
        cp, rp = rot.sum(0), rot.sum(1)
        xs = np.nonzero(cp >= 0.5 * cp.max())[0]          # стороны — по ПРОФИЛЮ длинных краёв (там, где в столбце/строке не меньше половины максимума),
        ys = np.nonzero(rp >= 0.5 * rp.max())[0]          # а не по самой дальней точке: надпись и значок у края профиль не двигают
        box = np.zeros_like(rot)
        box[ys.min():ys.max() + 1, xs.min():xs.max() + 1] = True
        iou_r = float((box & rot).sum() / max((box | rot).sum(), 1))
        if best is None or iou_r > best[0] + 1e-4 or (abs(iou_r - best[0]) <= 1e-4 and abs(th) < abs(best[1])):
            best = (iou_r, float(th), box)
    _, th, box = best
    rect = np.asarray(Image.fromarray(box.astype(np.uint8) * 255).rotate(-th, Image.NEAREST)) > 127
    iou = float((rect & core).sum() / max((rect | core).sum(), 1))
    return rect, th, iou


def _text_on_rug(rect: np.ndarray, px: np.ndarray, R: dict, sil: np.ndarray | None = None) -> tuple[int, int]:
    """Надпись/значок ПОВЕРХ самого ковра: внутри прямоугольника мелкая контрастная разреженная россыпь у края (буквы логотипа магазина). → сколько таких кусков.
    Узор ковра (крупный, не у края или во всю сторону) не в счёт: у куска ограничены высота/ширина и заполненность."""
    from scipy import ndimage
    luma = px[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    ys, xs = np.nonzero(rect)
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
    rh, rw = y1 - y0 + 1, x1 - x0 + 1
    inner = ndimage.binary_erosion(rect, _disk(max(2, int(min(rh, rw) * 0.03))))
    if not inner.any():
        return 0, 0
    med = float(np.median(luma[inner]))
    con = (np.abs(luma - med) > R['stuff_contrast']) & (rect if sil is None else (rect | sil))   # буквы и на ковре, и рядом с ним (за краем)
    lab, n = ndimage.label(con, structure=np.ones((3, 3)))
    fh, fw = rect.shape
    edge = max(2, int(min(rh, rw) * R['text_edge']))
    din = ndimage.distance_transform_edt(rect)                      # расстояние внутри полотна до его края: буквы на самой кромке (вперемежку с фоном) считаем
    items = []                                                      # значки: (центр x, центр y, высота) — кусочки по 6+ px, не крупнее буквы
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if int((lab[sl] == i).sum()) >= 6 and 5 <= h <= R['text_max_h'] * min(rh, rw) and w <= 2.0 * h:
            cx, cy = (sl[1].start + sl[1].stop) / 2, (sl[0].start + sl[0].stop) / 2
            on_rug = bool(rect[min(int(cy), fh - 1), min(int(cx), fw - 1)])
            if on_rug and min(cx, cy, fw - cx, fh - cy) > edge and din[min(int(cy), fh - 1), min(int(cx), fw - 1)] > edge:
                continue                                            # внутри полотна и не у края кадра — это рисунок ковра, не буквы (ложный отказ Юник Графитовый)
            items.append((cx, cy, h, bool(rect[min(int(cy), rect.shape[0] - 1), min(int(cx), rect.shape[1] - 1)])))
    items.sort()
    best = (0, 0)                                                   # строка букв: подряд по x значки одной высоты в один ряд, зазор не больше двух высот → (длина, сколько внутри ковра)
    for a in range(len(items)):
        run, inside, last = 1, int(items[a][3]), items[a]
        for b in range(a + 1, len(items)):
            x, y, h, ins = items[b]
            gap = 2 * max(h, last[2])
            if x - last[0] > gap:
                break
            if abs(y - items[a][1]) <= max(3, 0.35 * items[a][2]) and abs(h - items[a][2]) <= max(3, 0.5 * items[a][2]) and x > last[0]:
                run += 1
                inside += int(ins)
                last = items[b]
        best = max(best, (run, inside))
    return best


def _stuff(sil: np.ndarray, rect: np.ndarray, px: np.ndarray, R: dict) -> tuple[int, bool]:
    """Контрастные мелкие предметы вне прямоугольника ковра (надпись, значок магазина) → (сколько, лежат ли они и поверх самого ковра).
    Бахрома и кисти цвета ковра не в счёт (контраст с ковром мал). Предмет «поверх ковра», если тёмный/контрастный след от него продолжается внутри прямоугольника."""
    from scipy import ndimage
    luma = px[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    inner = ndimage.binary_erosion(rect, _disk(max(2, int(min(rect.shape) * 0.03))))
    if not inner.any():
        return 0, False
    med = float(np.median(luma[inner]))
    out = sil & ~ndimage.binary_dilation(rect, _disk(2))
    ol, on = ndimage.label(out)
    mine = np.zeros_like(out)
    n = 0
    for i in range(1, on + 1):
        c = ol == i
        if c.sum() >= R['stuff_px'] and abs(float(np.median(luma[c])) - med) > R['stuff_contrast']:
            mine |= c
            n += 1
    if not n:
        return 0, False
    contrast = np.abs(luma - med) > R['stuff_contrast']
    region = contrast & (ndimage.binary_dilation(rect, _disk(1)) | mine)
    rl, rn = ndimage.label(region, structure=np.ones((3, 3)))
    over = False
    for i in np.unique(rl[mine & region]):
        inside = int(((rl == i) & rect).sum())
        outside = int(((rl == i) & mine).sum())
        if i and inside >= R['stuff_on_px'] and inside <= R['stuff_on_ratio'] * max(outside, 1):     # продолжение на ковре сопоставимо с самой мелочью; длинная полоса вдоль всей стороны — край самого ковра (Юник)
            over = True
    return n, over


def _peel_background(mask: np.ndarray, px: np.ndarray, cents: list, R: dict) -> tuple[np.ndarray, int]:
    """Срез каймы по ФАКТУ цвета: у края маски точки цвета фона (белая или кремовая кайма карточки, светлые углы), связанные с границей, снимаем — но не глубже
    peel_max от меньшей стороны. Не трогаем ковёр, который сам по цвету близок к фону (белый на белом): иначе срежем его настоящий край. → (маска, глубина среза px)."""
    from scipy import ndimage
    if not cents or not mask.any():
        return mask, 0
    h, w = mask.shape
    c = np.array(cents, np.float32)
    dist_bg = np.min(np.linalg.norm(px.astype(np.float32)[:, :, None, :] - c[None, None], axis=3), axis=2)
    inner = ndimage.binary_erosion(mask, _disk(max(2, int(min(h, w) * 0.05))))
    if not inner.any() or float(np.median(dist_bg[inner])) < R['peel_min_contrast']:
        return mask, 0
    pmax = max(1, int(min(h, w) * R['peel_max']))
    edt = ndimage.distance_transform_edt(mask)
    cand = mask & (dist_bg <= R['peel_tol'])                     # без ограничения по глубине: широкая светлая область — часть ковра, её не режем
    lab, n = ndimage.label(cand)
    if not n:
        return mask, 0
    boundary = mask & ~ndimage.binary_erosion(mask, np.ones((3, 3)))
    keep = np.unique(lab[boundary & cand])
    keep = np.array([k for k in keep if k > 0 and float(edt[lab == k].max()) <= pmax])      # только тонкая кайма (толщина не больше peel_max)
    drop = np.isin(lab, keep) if len(keep) else np.zeros_like(mask)
    if not drop.any():
        return mask, 0
    out = mask & ~drop
    out = ndimage.binary_opening(out, np.ones((3, 3))) if out.any() else mask
    return out, int(round(float(edt[drop].max())))


def _peel_background_straight(mask: np.ndarray, px: np.ndarray, cents: list, R: dict) -> tuple[np.ndarray, int]:
    """Срез цвета фона у ПРЯМОУГОЛЬНОГО ковра — только линиями: с каждой стороны снимаем крайние строки/столбцы, пока не меньше straight_bg их точек цвета фона
    (не глубже peel_max). Светлый рисунок у края (белая полоса узора) такую долю фона не даёт — выемок нет, край прямой. Ковёр, близкий к фону по цвету, не режем."""
    from scipy import ndimage
    ys, xs = np.nonzero(mask)
    if not cents or not len(xs):
        return mask, 0
    c = np.array(cents, np.float32)
    dist_bg = np.min(np.linalg.norm(px.astype(np.float32)[:, :, None, :] - c[None, None], axis=3), axis=2)
    h, w = mask.shape
    inner = ndimage.binary_erosion(mask, _disk(max(2, int(min(h, w) * 0.05))))
    if not inner.any() or float(np.median(dist_bg[inner])) < R['peel_min_contrast']:
        return mask, 0
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    pmax = max(1, int(min(h, w) * R['peel_max']))
    like = dist_bg <= R['peel_tol']

    def frac(kind: str, d: int) -> float:
        if kind in 'lr':
            col = x0 + d if kind == 'l' else x1 - d
            m_, b_ = mask[y0:y1 + 1, col], like[y0:y1 + 1, col]
        else:
            row = y0 + d if kind == 't' else y1 - d
            m_, b_ = mask[row, x0:x1 + 1], like[row, x0:x1 + 1]
        n = len(m_)
        a, z = int(0.2 * n), int(0.8 * n)
        m_, b_ = m_[a:z], b_[a:z]
        return float(b_[m_].mean()) if m_.sum() >= 0.3 * len(m_) else 0.0
    cut = {}
    for kind in 'lrtb':
        k = 0
        while k < pmax and frac(kind, k) >= R['straight_bg']:
            k += 1
        cut[kind] = k
    out = mask.copy()
    out[:, :x0 + cut['l']] = False
    out[:, x1 - cut['r'] + 1:] = False
    out[:y0 + cut['t'], :] = False
    out[y1 - cut['b'] + 1:, :] = False
    return (out, max(cut.values())) if out.any() else (mask, 0)


def _peel_corners(mask: np.ndarray, px: np.ndarray, cents: list, R: dict) -> tuple[np.ndarray, int]:
    """Скруглённые углы ковра у прямоугольной маски: в окне у каждого угла габарита снимаем куски цвета фона, связанные с границей маски (белые уголки), — не глубже
    peel_max × corner_depth. Стороны не трогаем (это делают линии). Ковёр, близкий к фону по цвету, не режем. → (маска, число снятых px)."""
    from scipy import ndimage
    ys, xs = np.nonzero(mask)
    if not cents or not len(xs):
        return mask, 0
    h, w = mask.shape
    c = np.array(cents, np.float32)
    dist_bg = np.min(np.linalg.norm(px.astype(np.float32)[:, :, None, :] - c[None, None], axis=3), axis=2)
    inner = ndimage.binary_erosion(mask, _disk(max(2, int(min(h, w) * 0.05))))
    if not inner.any():
        return mask, 0
    body = float(np.median(dist_bg[inner]))
    if body < R['corner_min_contrast']:
        return mask, 0
    tol = max(R['peel_tol'], R['corner_tol'] * body)                  # у скруглённого угла пиксели — сглаженная смесь фона и ковра: допуск от контраста ковра
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    win = max(2, int(min(h, w) * R['peel_max'] * R['corner_depth']))
    yy, xx = np.mgrid[0:h, 0:w]
    corner = (((xx - x0 < win) | (x1 - xx < win)) & ((yy - y0 < win) | (y1 - yy < win)))
    lab, n = ndimage.label(mask & (dist_bg <= R['peel_tol']) & corner)
    if not n:
        return mask, 0
    keep = []
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        area = int((lab[sl] == i).sum())
        hh_, ww_ = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if area <= R['corner_fill'] * hh_ * ww_:
            keep.append(i)                                           # остаток скругления — вогнутый «клин», заполняет малую долю своего прямоугольника; плашка/рисунок — почти весь
    if not keep:
        return mask, 0
    drop = np.isin(lab, keep)
    drop |= ndimage.binary_dilation(drop, _disk(3)) & mask & (dist_bg <= tol) & corner       # сглаженная кромка угла (смесь фона и ковра) — только рядом со снятым куском, светлый рисунок углов не трогаем
    out = mask & ~drop
    return (out, int((mask & ~out).sum())) if out.any() else (mask, 0)


def _peel_sides(mask: np.ndarray, px: np.ndarray, R: dict, cents: list | None = None, kept: list | None = None) -> tuple[np.ndarray, list]:
    """Срез по сторонам по ФАКТУ цвета: у каждой стороны снимаем крайние линии, пока их цвет заметно отличается от тела ковра (мягкая тень и светлая кайма карточки —
    не цвет фона, но и не ковёр), не глубже side_max от меньшей стороны. Тело — полоса за этой глубиной. → (маска, [слева, справа, сверху, снизу] px)."""
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return mask, [0, 0, 0, 0]
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    h, w = x1 - x0 + 1, y1 - y0 + 1
    dmax = max(2, int(min(h, w) * R['side_max']))
    f = px[..., :3].astype(np.float32)
    ya, yb = y0 + int(0.2 * w), y1 - int(0.2 * w)
    xa, xb = x0 + int(0.2 * h), x1 - int(0.2 * h)

    def lines(kind: str, d: int) -> np.ndarray:
        if kind == 'l':
            return np.median(f[ya:yb, x0 + d], axis=0)
        if kind == 'r':
            return np.median(f[ya:yb, x1 - d], axis=0)
        if kind == 't':
            return np.median(f[y0 + d, xa:xb], axis=0)
        return np.median(f[y1 - d, xa:xb], axis=0)

    def flat(kind: str, d: int) -> float:
        """Ровность линии: 90-й перцентиль отклонения её точек от медианы линии (полоса фона/тени ровная, узор и кромка с рисунком — нет)."""
        if kind in 'lr':
            ln = f[ya:yb, x0 + d] if kind == 'l' else f[ya:yb, x1 - d]
        else:
            ln = f[y0 + d, xa:xb] if kind == 't' else f[y1 - d, xa:xb]
        return float(np.percentile(np.linalg.norm(ln - np.median(ln, axis=0), axis=1), 90))
    bgc = np.array(cents, np.float32) if cents else None
    cut = []
    for kind in 'lrtb':
        ref = np.median(np.stack([lines(kind, d) for d in range(dmax + 2, dmax + 9)]), axis=0)
        k = 0
        while k <= dmax and float(np.linalg.norm(lines(kind, k) - ref)) > R['side_tol']:
            k += 1
        k = k if k <= dmax else 0                                      # не дошли до тела за dmax — не режем (край ковра по цвету не отличить)
        if k:
            strip = np.median(np.stack([lines(kind, d) for d in range(k)]), axis=0)
            far_bg = bgc is not None and float(np.min(np.linalg.norm(bgc - strip, axis=1))) > float(np.linalg.norm(strip - ref))
            if far_bg and kept is not None:
                kept.append(kind)
            ks = 0                                                     # «сильная» часть полосы: линии, резко отличные от тела; хвост у тела (переход, мех, узор тела) на ровность не смотрим
            while ks < k and float(np.linalg.norm(lines(kind, ks) - ref)) > R['side_tol'] * R['side_strong']:
                ks += 1
            near_bg = bgc is not None and float(np.min(np.linalg.norm(bgc - strip, axis=1))) <= R['side_bgnear']
            lim = R['side_flat'] * (R['side_flat_bg'] if near_bg and ks else 1.0)     # светлая, почти фоновая полоса (кремовая кромка карточки) — допуск шире: у неё зерно бумаги; две последние линии сильной части — переход к телу (наклон границы), на ровность не смотрим
            if far_bg or max(flat(kind, d) for d in range(max(1, ks - 2) if ks else k)) > lim:
                k = 0                                                  # полоса ближе к ковру, чем к фону (тёмная рамка, кромка своего цвета), или с рисунком — родная кромка, не трогаем
        cut.append(k)
    out = mask.copy()
    out[:, :x0 + cut[0]] = False
    out[:, x1 - cut[1] + 1:] = False
    out[:y0 + cut[2], :] = False
    out[y1 - cut[3] + 1:, :] = False
    return (out if out.any() else mask), cut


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
    """(маска ковра bool HxW, info). `ok=False` — фото не принято: маска = весь кадр (потребитель решает сам, как раньше при «маска мала»).
    Считается на кадре не больше `work_px` по большей стороне (пороги в px и скорость не зависят от размера фото); маска растягивается обратно."""
    from PIL import Image
    R = {**RULES, **(rules or {})}
    px = np.asarray(rgb)
    h, w = px.shape[:2]
    if max(h, w) <= R['work_px']:
        return _rug_mask(px, R)
    s = R['work_px'] / max(h, w)
    small = np.asarray(Image.fromarray(px[..., :3].astype(np.uint8)).resize((max(1, round(w * s)), max(1, round(h * s))), Image.BILINEAR))
    m, info = _rug_mask(small, R)
    if m.all():
        return np.ones((h, w), bool), info
    return np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((w, h), Image.NEAREST)) > 127, info


def _rug_mask(rgb: np.ndarray, R: dict) -> tuple[np.ndarray, dict]:
    from scipy import ndimage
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
    # ЯДРО: тело ковра без тонких выбросов (надпись или значок магазина у края фото, бахрома, перемычки) — открытие кругом толще любой буквы
    core = _core(sil, max(3, int(min(h, w) * R['core_frac'])))
    rect = _rect_fit(core, R) if core is not None else None
    stuff = 0
    is_text = False
    if rect is not None and rect[2] >= R['rect_iou']:
        mask, shape = rect[0], 'прямоугольный'                     # прямые стороны по длинным краям тела, углы 90°; выбросы в маску не входят
        angle = rect[1]
        stuff, over = _stuff(sil, mask, px, R)
        t_run, t_in = _text_on_rug(mask, px, R, sil)
        is_text = t_run >= R['text_run']
        over = over or (is_text and t_in >= R['text_inside'] and t_run - t_in >= 1)   # строка букв выходит за край ковра и часть её лежит на самом ковре — не принято
        stuff = max(stuff, 1 if is_text else 0)                        # строка букв целиком рядом с ковром — в контур не входит, принято
        info.update({'мелочи_вне_контура': stuff, 'логотип': is_text})
        info.update({'угол_поворота': round(angle, 1), 'углы': 90})
        if over:
            info.update({'форма': 'прямоугольный', 'ok': False, 'логотип': True, 'причина': 'надпись или значок лежат поверх самого ковра — фото не принято, берём следующее фото товара'})
            return full, info
    elif core is not None and hull_fill >= R['rect_hull_fill'] and solidity >= R['rect_solidity']:
        hc = _hull_mask(core)
        mask, shape = hc, 'прямоугольный'                           # снято в перспективе: оболочка тела (не всего контура)
        info.update({'углы': 'перспектива'})
    elif hull_fill >= R['rect_hull_fill'] and solidity >= R['rect_solidity']:
        mask, shape = hull, 'прямоугольный'
    elif iou >= R['ellipse_iou']:
        mask, shape = ell, 'круглый'
    else:
        mask, shape = sil, 'фигурный'
    rin = int(round(min(h, w) * R['edge_inset']))      # светлая кромка и тень карточки по краю ковра — внутрь на пару пикселей, как срез 2,5 % у браузера (меньше)
    if rin >= 1:
        eroded = ndimage.binary_erosion(mask, _disk(rin))
        mask = eroded if eroded.any() else mask
    kept: list = []
    mask, sides = _peel_sides(mask, px, R, info.get('фон') or [], kept)             # тень и светлая кайма карточки по сторонам — по цвету, только полоса фона/тени
    if shape == 'прямоугольный' and info.get('углы') == 90:
        mask, peeled = _peel_background_straight(mask, px, info.get('фон') or [], R)   # у прямоугольного край остаётся прямым: линии, а не куски
        mask, corners = _peel_corners(mask, px, info.get('фон') or [], R)              # и скруглённые углы ковра: белые уголки в окне у угла габарита
        info['срезано_углов_px'] = corners
    else:
        mask, peeled = _peel_background(mask, px, info.get('фон') or [], R)   # кайма цвета фона по краю маски — по факту цвета, а не по ширине
    info.update({'форма': shape, 'ok': True, 'причина': '', 'охват_оболочки': round(hull_fill, 3), 'плотность': round(solidity, 3), 'эллипс': round(iou, 3),
                 'срезано_каймы_px': peeled, 'срезано_по_сторонам_px': sides,
                 'кромка_сохранена': ''.join({'l': 'Л', 'r': 'П', 't': 'В', 'b': 'Н'}[c] for c in kept)})
    return mask, info


def solidity_loss(mask: np.ndarray) -> float:
    """Мера «выедено»: доля выпуклой оболочки маски, которая в маску не вошла (вмятины, откусы по краю, дыры). У целого прямоугольного ковра ≈ 0."""
    hull = _hull_mask(mask)
    return float((hull & ~mask).sum() / max(hull.sum(), 1))


# ───────────── выбор маски на сайте и в туре (приёмка 66 Г) ─────────────
def legacy_mask(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """ПРЕЖНЯЯ маска ковра `draft_render._paste_rug` (до T-20261211-kovry): фон по цвету углов фото, замыкание, самый большой кусок, дыры залиты.
    → (маска bool HxW, доля кадра). Доля < 0,30 — «подозрительно мала» (решает потребитель). Код перенесён без изменений."""
    from scipy import ndimage as _ndi
    src = np.asarray(rgb, np.float32)[..., :3]
    corn = np.concatenate([src[:6, :6].reshape(-1, 3), src[:6, -6:].reshape(-1, 3), src[-6:, :6].reshape(-1, 3), src[-6:, -6:].reshape(-1, 3)])
    bg = np.median(corn, axis=0)
    dist = np.linalg.norm(src - bg, axis=2)
    msk = (dist > 22).astype(np.uint8) * 255
    msk = (_ndi.binary_closing(msk > 0, iterations=3)).astype(np.uint8) * 255
    lab, n = _ndi.label(msk > 0)
    if n:
        sizes = np.bincount(lab.ravel())[1:]
        msk = ((lab == (int(np.argmax(sizes)) + 1)) * 255).astype(np.uint8)
        msk = (_ndi.binary_fill_holes(msk > 0)).astype(np.uint8) * 255
    return msk > 128, float((msk > 128).mean())


def rug_enabled(rules: dict | None = None) -> bool:
    """ОДИН выключатель на оба пути (вход вырезки `make_inputs` и сайт/тур `draft_render._paste_rug`): `rules/cut-checks.json` → rug.enabled."""
    if rules is None:
        import cut_checks as _CC
        rules = _CC.load_rules()
    return bool((rules.get('rug') or {}).get('enabled'))


def site_mask(rgb: np.ndarray, rules: dict | None = None) -> tuple[np.ndarray, dict]:
    """Маска ковра для сайта и тура → (bool HxW, info). Включено и фото принято сторожем — новая `rug_mask`. Иначе (выключено ИЛИ не принято) — ПРЕЖНЯЯ маска,
    и только если и она < 30 % кадра — всё фото, как делалось всегда. Белые поля и буквы магазина не попадают в кадр, пока есть прежняя маска (приёмка 66 Г)."""
    if rules is None:
        import cut_checks as _CC
        rules = _CC.load_rules()
    info: dict = {'выключатель': rug_enabled(rules)}
    if info['выключатель']:
        m, ri = rug_mask(np.asarray(rgb)[..., :3].astype(np.uint8), (rules.get('rug') or {}).get('rules'))
        info['rug_mask'] = ri
        if ri.get('ok'):
            info['маска'] = 'новая'
            return m, info
    old, cover = legacy_mask(rgb)
    info['доля_прежней'] = round(cover, 3)
    if cover < 0.30:
        info['маска'] = 'всё фото'
        return np.ones(old.shape, bool), info
    info['маска'] = 'прежняя'
    return old, info
