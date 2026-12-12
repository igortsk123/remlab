#!/usr/bin/env python3
"""НАСТЕННОЕ ЗЕРКАЛО КОДОМ (T-20261209-02-z / T-20261209-a1-noch, владелец TG 4348/4447 п.4): модель без нейросети, по образцу картины
(`tools/scout/wall_art.py`, `lib/viewer3d/kits/wall-plane.ts`).

  • размер Ш×В×Г — из карточки товара (`parse_card_dims`); у карточки Ш/В бывают перепутаны — ориентацию сверяем с силуэтом фото (`orient`);
  • рама — по фото: ВНЕШНИЙ контур = силуэт вырезки (прямоугольник / круг-овал / «стадион» / арка / свободный контур), цвет — медиана пикселей рамы;
  • зеркальная поверхность — ВНУТРЕННИЙ контур (отверстие рамы на фото: пиксели внутри силуэта, не похожие на цвет рамы), материал `mirror_glass` =
    тот же, что у зеркала на демо (`MIRROR` в wall-plane.ts): светлый, гладкий, слабый металл + лёгкое свечение, градиент низ 0,86 → верх 1 (цвет вершин).
    Отражения С ФОТО НЕ запекаются: картинка на стекле не рисуется, отражает окружение вьюера (envMap).
Модель стоит лицом к +Z, центр в начале координат, метры, Y вверх. Выход — GLB (≤5 МБ) + разбор в JSON.

  mirror_plane.py <вырезка.rgba.png> <out.glb> --w 80 --h 170 --depth 4.5 [--metal]
  mirror_plane.py --batch <cards.json> <inputs-папка> <out-папка> [--role зеркало]
  mirror_plane.py --selftest
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

import numpy as np

# ——— числа: одно место с демо (`wall-plane.ts`) ———
FRAME_FRAC, FRAME_MIN_CM, FRAME_MAX_CM = 0.06, 1.5, 4.0         # ширина рамы: 6 % меньшей стороны, 1,5…4 см (`frameCm`)
MIRROR = {'color': '#f3f7f9', 'metalness': 0.1, 'roughness': 0.06, 'emissive': '#3a4246'}
MIRROR_SHADE = {'bottom': 0.86, 'top': 1.0}                       # доля яркости полотна внизу и вверху
SHADE_RGB = (0.97, 0.99, 1.0)                                     # «чуть холоднее к синему» (`mirrorSheetGeometry`)
# ——— разбор фото ———
FRAME_DELTA = 60.0           # евклид по RGB: пиксель внутри силуэта, отличающийся от цвета рамы не меньше, — стекло
OPEN_CONTOUR = 0.6           # площадь заполненной маски / площадь выпуклой оболочки меньше этого — вырезка = только контур рамы (с разрывами): силуэт = оболочка
PRIMITIVE_IOU = 0.96         # форма по образцу (прямоугольник/эллипс/стадион/арка), если совпала с маской не хуже; иначе свободный контур
FRAME_PHOTO_MIN_CM, FRAME_PHOTO_MAX_CM = 0.8, 8.0   # ширина рамы по фото зажата этими пределами; отверстия на фото нет — правило демо (`frame_cm`)
FRAME_ROUGHNESS = 0.85        # матовая рама (меньше бликов окружения): цвет на кадре ≈ цвет фото (Онежец 79·52·42 против 73·47·32, Ири 76·78·64 против 76·78·65)
THIN_RATIO = 0.1                              # меньшая сторона меньше 10 % большей — это не зеркало 4×97, а толщина попала в «ширину»
ASPECT_WARN = 0.2                              # карточка и фото расходятся по пропорции больше чем на 20 % — предупреждение в `notes`
DEPTH_MAX_FRAC, DEPTH_DEFAULT = 0.25, 3.0     # толщина зеркала не больше четверти меньшей стороны, иначе карточке не верим — типовые 3 см
PROFILE_LEVELS, PROFILE_BEVEL, PROFILE_BEVEL_DEPTH = 5, 0.45, 0.4     # профиль рамы: гладкая подушка у лица, 5 уровней по четверти окружности; ширина скоса — 45 % ширины рамы, высота и ширина не более 40 % глубины
FRAME_KEEP = 0.8            # доля нижнего предела ширины рамы (FRAME_PHOTO_MIN_CM): стекло не ближе к краю — рама видна и там, где в вырезке разрыв
GLASS_EDGE_KEEP_CM = FRAME_KEEP * FRAME_PHOTO_MIN_CM   # общий запас стекла у края, см (ширина рамы дальше — по месту, по фото)
DEFAULT_FRAME_RGB = (60, 60, 60)
FRAME_BAND_NARROW = 0.012       # полоса у самого края для тонкой рамы (когда широкая 4 % не сходится с цветом карточки)
WIDTH_HARMONICS = 12         # гармоник в плавной ширине рамы по обходу (свободный контур стекла)
CONTOUR_POINTS = 240         # точек свободного контура после выравнивания
SMOOTH_LADDER = (1.0, 1.5, 2.0, 3.0)   # лестница сглаживания свободного контура (σ в точках); берётся первая ступень, где контур без изломов
RADIUS_MIN_FRAC = 0.08       # цель: наименьший радиус кривизны контура ≥ 8 % меньшей стороны (иначе на кадре видна «ступенька»)
STEP_RADIUS_FRAC, STEP_WINDOW_FRAC = 0.08, 0.12   # ступенька = резкий выпуклый и резкий вогнутый изгиб (радиус < 8 % меньшей стороны) в пределах 12 % длины контура; после сглаживания осталась — зеркало не выдаём
LOCAL_RADIUS_FRAC, LOCAL_ITERS = 0.12, 80 # местное сглаживание: цель — радиус кривизны ≥ 12 % меньшей стороны там, где он меньше (в пределах DEV_MAX_FRAC)
DEV_MAX_FRAC = 0.015        # сглаживание не уводит контур от фото дальше 1,5 % меньшей стороны (мера «наибольший отход», а не IoU)
DEV_FAIL_FRAC = 0.02         # отход контура от фото > 2 % меньшей стороны — контур не повторяет фото, отказ
GLASS_SHARE_MIN = 0.2        # доля стекла в силуэте меньше — отверстие рамы определено неверно (рама на пол-зеркала), отказ
THIN_RING = 0.1              # непрозрачных пикселей меньше этой доли силуэта — вырезка = тонкое кольцо рамы
RING_BAND, RING_INLIERS =0.08, 0.85   # кольцо без замкнутости: эллипс по пикселям, если ≥85 % пикселей лежат в полосе ±8 % радиуса
CORNER_MIN_FRAC = 0.03       # радиус скругления углов от 3 % меньшей стороны — «скруглённый прямоугольник» (острые углы были бы ошибкой формы)
CORNER_WINDOW = 0.3          # окно меры углов: 30 % меньшей стороны (R до 30 % — дальше это уже стадион)
GAP_REFUSE = 0.05            # прозрачного внутри рамы (за вычетом отверстия) больше 5 % силуэта — ажурная рама (лучи «солнца», переплёт окна), отказ; у арок ~2 %
LIGHT_WORDS = ('бел', 'серебр', 'кремов', 'молоч', 'айвори', 'жемчуж', 'шампан', 'бежев', 'слонов', 'песоч', 'ванил', 'светл')    # карточка называет светлую раму — кайму не режем
# названный цвет рамы → класс: W белый/светлый, G серебро/серый, Y золото, D дерево/коричневый, K чёрный/тёмный, C другой цвет (зелёный, красный…); не нашли слова — неизвестный, отказа не даём
COLOR_CLASS = (('W', ('бел', 'кремов', 'молоч', 'айвори', 'слонов', 'жемчуж', 'ванил', 'шампан')), ('G', ('серебр', 'сер', 'хром', 'стал')),
               ('Y', ('золот', 'латун', 'бронз', 'медн')), ('K', ('черн', 'темн', 'графит', 'антрацит')),
               ('D', ('дерев', 'древес', 'орех', 'дуб', 'бежев', 'песоч', 'натурал', 'коричн', 'венге', 'шоколад', 'ясен', 'сосн', 'берез')),
               ('C', ('оливков', 'зелен', 'красн', 'бордов', 'терракот', 'син', 'желт', 'оранж')))   # пастельные (сиреневый, голубой, розовый…) — не в списке: по ним не судим
CONFLICT_WHITE, CONFLICT_DARK = 195.0, 70.0   # рама по фото «белая» (яркость ≥ 195, бесцветная); «тёмная» (яркость < 70)
HALO_DROP_WOOD, HALO_WOOD_CHROMA = 15, 35   # светлая деревянная рама: падение яркости за каймой ≥ 15 при цветности слоя ≥ 35
HALO_MAX_FRAC = 0.05        # кайма вырезки не толще 5 % меньшей стороны (у узкой вырезки Андерс 6 слоёв при стороне 141 px)
HALO_LUMA, HALO_CHROMA, HALO_DROP = 215.0, 25.0, 35.0   # кайма: светлее 215, бесцветнее 25; слой за ней темнее на 35 и больше
HALO_PURE_CHROMA = 8.0      # однозначная кайма — нейтральная (белый/серый фон); светлый слой с оттенком (кремовый, песочный, кант) — спорный: не режем, отказ «рама спорная»
HALO_FRAME_CHROMA, HALO_FRAME_DARK = 30.0, 120.0        # …и это цвет рамы: насыщенный (≥ 30) или тёмный (< 120); светлое серое стекло за белой рамой — не рама
DECOR_REFUSE, DECOR_DEPTH = 0.04, 0.03   # выступающий декор (силуэт за рамой «отверстие + ширина рамы»): больше 4 % силуэта или глубже 3 % меньшей стороны — «резная рама», отказ
RING_COVER = 0.97            # рама «отверстие + ширина» лежит в силуэте не меньше чем на 97 % — иначе контур настоящий (волна с овальным стеклом), правило не трогает
OFFSET_IOU = 0.9            # внутренний контур с фото ≈ равномерный отступ внешнего (IoU ≥) — берём ровный отступ: на перекошенном фото (вид сбоку) рама иначе «уезжает» на одну сторону


def frame_cm(w_cm: float, h_cm: float) -> float:
    return float(min(FRAME_MAX_CM, max(FRAME_MIN_CM, min(w_cm, h_cm) * FRAME_FRAC)))


def parse_card_dims(params: dict, name: str = '') -> tuple[float, float, float] | None:
    """Ш×В×Г, см. Поля карточки: «Размеры: Длина/Высота/Глубина габаритная», либо «Ширина/Высота/Длина» (Длина — толщина), иначе «80x170» в названии."""
    def num(k):
        m = re.search(r'[\d.,]+', str(params.get(k, '')))
        return float(m.group(0).replace(',', '.')) if m else None
    w, h, d = num('Размеры: Длина габаритная'), num('Размеры: Высота габаритная'), num('Размеры: Глубина габаритная')
    if w and h:
        return w, h, d or 3.0
    w, h, d = num('Ширина'), num('Высота'), num('Длина')
    if w and h and d:
        # магазины по-разному называют поля (у одних «Длина» — толщина, у других «Ширина»): толщина зеркала — НАИМЕНЬШИЙ из трёх размеров; из остальных
        # «Высота» — высота (если она не толщина), второй — ширина; ориентацию потом сверяет `orient` по фото
        vals = {'Ширина': w, 'Высота': h, 'Длина': d}
        tk = min(vals, key=vals.get)
        rest = {k: v for k, v in vals.items() if k != tk}
        if 'Высота' in rest:
            return rest['Ширина' if 'Ширина' in rest else 'Длина'], rest['Высота'], vals[tk]
        a, b = rest['Ширина'], rest['Длина']
        return a, b, vals[tk]
    t3 = re.search(r'(\d+(?:[.,]\d+)?)\s*[xх×]\s*(\d+(?:[.,]\d+)?)\s*[xх×]\s*(\d+(?:[.,]\d+)?)', name or '')
    if w and h and (min(w, h) / max(w, h) >= THIN_RATIO or not t3):
        return w, h, d or 3.0
    if t3:                                   # в полях нет третьего размера (одно из двух — толщина), а в названии три числа: толщина — наименьшее, ориентацию сверит фото
        v = sorted(float(x.replace(',', '.')) for x in t3.groups())
        return v[1], v[2], v[0]
    m = re.search(r'(\d+)\s*[xх×]\s*(\d+)', name or '')
    return (float(m.group(1)), float(m.group(2)), 3.0) if m else None


def sane_depth(w: float, h: float, d: float) -> float:
    """Толщина зеркала из карточки: нет, 0 или больше DEPTH_MAX_FRAC меньшей стороны (в карточках бывает «35» вместо «3,5») → типовая DEPTH_DEFAULT."""
    return d if d and 0 < d <= DEPTH_MAX_FRAC * min(w, h) else DEPTH_DEFAULT


def orient(w: float, h: float, aspect_photo: float) -> tuple[float, float, bool]:
    """Карточка и фото спорят об ориентации — верим фото: меняем Ш и В. Общее правило плоских — `flat_orient.orient` (порог и выключатель —
    `rules/flat-orient.json`, не здесь). Возвращает (ш, в, менял)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from flat_orient import orient as _orient
    return _orient(w, h, aspect_photo)


# ——— фото → маски ———
def peel_halo(im):
    """Срез светлой каймы вырезки (остаток белого фона по контуру): ведущие слои от внешнего края — светлые и бесцветные (не толще `HALO_MAX_FRAC`), а следующий слой
    темнее на `HALO_DROP` и больше и цветной/тёмный (цвет рамы). Настоящая белая рама: за ней светлое стекло — не срезается. Режет только однозначную кайму (слои нейтральные, цветность ≤
    `HALO_PURE_CHROMA`): слой с оттенком (кремовый, песочный) может быть и каймой, и настоящей рамой — не режем (`halo_scan` отдаёт его как спорный). Возвращает копию с обнулённой прозрачностью каймы."""
    peel, pure, a, dist = halo_scan(im)
    if not peel or not pure:
        return im, 0
    out = im.copy()
    out[..., 3][a & (dist <= peel)] = 0
    return out, peel


def halo_scan(im):
    """Кандидат в кайму: (сколько слоёв, однозначна ли она, маска, глубина от края). 0 слоёв — светлого слоя перед рамой нет. Однозначна — все слои нейтральные (цветность ≤ `HALO_PURE_CHROMA`);
    иначе слой может быть и каймой, и рамой (кремовая, золотой кант) — вызывающий отказывает «рама спорная», а не режет."""
    from scipy import ndimage as ndi
    a = im[..., 3] > 127
    filled = ndi.binary_fill_holes(a)
    dist = ndi.distance_transform_edt(np.pad(filled, 1))[1:-1, 1:-1]          # глубина от внешнего края (край кадра — тоже край); отверстия рамы не считаются краем
    kmax = max(2, int(min(a.shape) * HALO_MAX_FRAC))
    rgb = im[..., :3].astype(np.float32)
    luma = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    chroma = rgb.max(axis=2) - rgb.min(axis=2)
    lay = []                                                    # медианы (яркость, цветность) слоёв 1…kmax+1 от внешнего края
    for d in range(1, kmax + 2):
        m = a & (dist > d - 1) & (dist <= d)
        if m.sum() < 10:
            return 0, False, a, dist
        lay.append((float(np.median(luma[m])), float(np.median(chroma[m]))))
    run = 0
    while run < kmax and lay[run][0] >= HALO_LUMA and lay[run][1] <= HALO_CHROMA:
        run += 1                                                # ведущие светлые бесцветные слои
    nl, nc = lay[run] if run < len(lay) else (255.0, 0.0)
    run_l = float(np.median([x[0] for x in lay[:run]])) if run else 255.0
    # кайма — если за светлым бесцветным слоем резко темнее И дальше цвет рамы (насыщенный) или тёмный; белая рама за которой светлое/серое стекло — не кайма
    # светлое дерево темнеет за каймой слабо (на 17–28), но цвет у него резко растёт: тогда хватает меньшего падения яркости при цветности следующего слоя ≥ HALO_WOOD_CHROMA
    drop_ok = nl <= run_l - HALO_DROP or (nl <= run_l - HALO_DROP_WOOD and nc >= HALO_WOOD_CHROMA)
    peel = run if (run and drop_ok and (nc >= HALO_FRAME_CHROMA or nl < HALO_FRAME_DARK)) else 0
    return peel, bool(peel) and max(x[1] for x in lay[:peel]) <= HALO_PURE_CHROMA, a, dist


def _crop(im):
    ys, xs = np.where(im[..., 3] > 127)
    return im[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def light_card(colors: str) -> bool:
    """Цвет карточки (текст «Цвет рамы»/«Цвет»/название) называет светлую раму — белую, серебряную, кремовую и т. п.: кайму такой вырезки не срезаем (рама тоже светлая)."""
    return any(w in colors for w in LIGHT_WORDS)


def card_color_text(params: dict | None, name: str = '') -> str:
    """Цвет РАМЫ из карточки — только явное поле «Цвет рамы» (в нижнем регистре). «Цвет», «Цвет основной», «Цвет стекла» и название — цвет товара, не рамы: пусто (цвет рамы неизвестен)."""
    return str((params or {}).get('Цвет рамы') or '').lower().replace('ё', 'е').strip()


def named_colors(colors: str) -> list:
    """Названные цвета рамы → классы (`COLOR_CLASS`; None — слово не узнали). «белый/золото» → ['W', 'Y']."""
    out = []
    for t in re.split(r'[,/;]|\bи\b|\+', colors):
        t = t.strip()
        if t:
            out.append(next((k for k, ws in COLOR_CLASS if any(w in t for w in ws)), None))
    return out


def frame_color_conflict(frame_rgb, colors: str) -> str:
    """Причина отказа, если цвет рамы с фото не сходится ни с одним названным цветом «Цвет рамы»: рама по фото белая, а названы только тёмные/цветные/деревянные/золото, или рама тёмная, а названы
    только белый/серебро/золото. Сверяем с КАЖДЫМ названным цветом («белый/золото» не пропускает чёрную раму). Пустая строка — сходится, цвет не назван или не узнан."""
    cls = named_colors(colors)
    if not cls or None in cls:
        return ''
    rgb = np.array(frame_rgb, float)
    luma, chroma = float(rgb @ np.array([0.2126, 0.7152, 0.0722])), float(rgb.max() - rgb.min())
    if luma >= CONFLICT_WHITE and chroma <= 30 and not set(cls) & {'W', 'G'}:
        return f'цвет рамы по фото белый ({tuple(int(v) for v in rgb)}), по карточке «{colors}» — разошлись (кайма вырезки или не то фото)'
    if luma < CONFLICT_DARK and not set(cls) & {'K', 'D', 'C'}:        # тёмная рама: по карточке должен быть хоть один тёмный/деревянный/цветной; белый, серебро, золото — нет
        return f'цвет рамы по фото тёмный ({tuple(int(v) for v in rgb)}), по карточке «{colors}» — разошлись'
    return ''


def load_cutout(path: str, peel: bool = True):
    from PIL import Image
    im = np.asarray(Image.open(path).convert('RGBA'))
    a = im[..., 3] > 127
    ys, xs = np.where(a)
    if len(xs) < 50:
        raise ValueError('вырезка пустая')
    im = im[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if peel:
        im = _crop(peel_halo(im)[0])                           # кайма цвета фона — не рама: ни габарит, ни цвет, ни ширина рамы её не берут
    return im


def _hull_mask(mask):
    import cv2
    pts = cv2.findNonZero(mask.astype(np.uint8))
    out = np.zeros(mask.shape, np.uint8)
    cv2.fillConvexPoly(out, cv2.convexHull(pts), 1)
    return out.astype(bool)


def silhouette(rgba) -> np.ndarray:
    """Полный силуэт зеркала: заполненная маска вырезки; если вырезка — лишь контур с разрывами (заполнение даёт кольцо), берём выпуклую оболочку."""
    import cv2
    from scipy import ndimage as ndi
    a = rgba[..., 3] > 127
    k = max(3, int(min(a.shape) * 0.03)) | 1
    # поле вокруг вырезки: без него закрытие (граница кадра для него «сплошная») прилепляет всё ближе ~1 % к краю к рамке кадра — на боках появляется излом (совет 303)
    pad = k + 1
    closed = cv2.morphologyEx(np.pad(a, pad).astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))[pad:-pad, pad:-pad].astype(bool)
    filled = ndi.binary_fill_holes(closed)
    hull = _hull_mask(a)
    if filled.sum() / max(1, hull.sum()) >= OPEN_CONTOUR:
        return filled
    return _ring_ellipse(a) if _ring_ellipse(a) is not None else hull          # вырезка — только контур рамы: эллипс по точкам кольца (разрывы не мешают), иначе оболочка


def _ring_ellipse(a):
    """Эллипс по пикселям тонкого кольца (cv2.fitEllipse); берём, если на нём лежит не меньше `RING_INLIERS` пикселей кольца, иначе None (оболочка недостроенной дуги резала бы круг хордой)."""
    import cv2
    pts = cv2.findNonZero(a.astype(np.uint8))
    if pts is None or len(pts) < 50:
        return None
    (cx, cy), (d1, d2), ang = cv2.fitEllipse(pts)
    p = pts.reshape(-1, 2).astype(np.float64)
    t = math.radians(ang)
    dx, dy = p[:, 0] - cx, p[:, 1] - cy
    u, v = dx * math.cos(t) + dy * math.sin(t), -dx * math.sin(t) + dy * math.cos(t)
    rho = np.sqrt((u / (d1 / 2)) ** 2 + (v / (d2 / 2)) ** 2)
    if (np.abs(rho - 1) < RING_BAND).mean() < RING_INLIERS:
        return None
    m = np.zeros(a.shape, np.uint8)
    cv2.ellipse(m, (int(round(cx)), int(round(cy))), (int(round(d1 / 2)), int(round(d2 / 2))), ang, 0, 360, 1, -1)
    return m.astype(bool)


def frame_rgb(rgba, sil, band_frac: float = 0.04) -> tuple[int, int, int]:
    """Цвет рамы — медиана непрозрачных пикселей у границы силуэта (полоса `band_frac` меньшей стороны, обычно ≈4 %)."""
    import cv2
    k = max(3, int(min(sil.shape) * band_frac)) | 1
    inner = cv2.erode(sil.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)), borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)   # край кадра — тоже край
    band = sil & ~inner & (rgba[..., 3] > 127)
    if band.sum() < 20:
        return DEFAULT_FRAME_RGB
    px = rgba[..., :3][band]
    if (rgba[..., 3] > 127).sum() < THIN_RING * sil.sum():           # тонкое кольцо: по краям светлая кайма вырезки — цвет рамы в тёмной половине пикселей
        px = rgba[..., :3][rgba[..., 3] > 127]                         # кольцо целиком, не полоса у края (там как раз кайма)
        luma = px @ np.array([0.2126, 0.7152, 0.0722])
        px = px[luma <= np.median(luma)]
    return tuple(int(v) for v in np.median(px, axis=0))


def glass_mask(rgba, sil, frame_col, fmin_px: float) -> np.ndarray:
    """Отверстие рамы: внутри силуэта прозрачные или непохожие на цвет рамы пиксели; компонента, где центр масс силуэта; не ближе `fmin_px` к краю (рама видна всегда)."""
    import cv2
    from scipy import ndimage as ndi
    d = np.sqrt(((rgba[..., :3].astype(np.float32) - np.array(frame_col, np.float32)) ** 2).sum(axis=2))
    cand = sil & ((rgba[..., 3] <= 127) | (d > FRAME_DELTA))
    r = max(1, int(fmin_px))
    inner_zone = cv2.erode(sil.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)), borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)
    cand &= inner_zone
    k = max(3, int(min(sil.shape) * 0.02)) | 1
    cand = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
    lab, n = ndi.label(cand)
    if n == 0:
        return np.zeros_like(sil)
    cy, cx = [int(v) for v in ndi.center_of_mass(sil)]
    pick = lab[cy, cx] if lab[cy, cx] else int(np.argmax(ndi.sum(cand, lab, range(1, n + 1)))) + 1
    return ndi.binary_fill_holes(lab == pick)


# ——— форма: образец или свободный контур ———
def _primitive_masks(shape, bbox):
    import cv2
    x0, y0, x1, y1 = bbox
    h, w = shape
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    out = {}
    m = np.zeros(shape, np.uint8)
    cv2.rectangle(m, (int(round(x0)), int(round(y0))), (int(round(x1)), int(round(y1))), 1, -1)
    out['прямоугольник'] = m
    m = np.zeros(shape, np.uint8)
    cv2.ellipse(m, (int(round(cx)), int(round(cy))), (int(round(rx)), int(round(ry))), 0, 0, 360, 1, -1)
    out['эллипс'] = m
    r = min(rx, ry)
    m = np.zeros(shape, np.uint8)
    cv2.rectangle(m, (int(round(x0)), int(round(y0 + r))), (int(round(x1)), int(round(y1 - r))), 1, -1) if ry > r else None
    cv2.rectangle(m, (int(round(x0 + r)), int(round(y0))), (int(round(x1 - r)), int(round(y1))), 1, -1) if rx > r else None
    cv2.circle(m, (int(round(x0 + r)), int(round(y0 + r))), int(round(r)), 1, -1)
    cv2.circle(m, (int(round(x1 - r)), int(round(y0 + r))), int(round(r)), 1, -1)
    cv2.circle(m, (int(round(x0 + r)), int(round(y1 - r))), int(round(r)), 1, -1)
    cv2.circle(m, (int(round(x1 - r)), int(round(y1 - r))), int(round(r)), 1, -1)
    out['стадион'] = m
    m = np.zeros(shape, np.uint8)                              # арка: прямая нижняя часть, верх — половина эллипса шириной в раму
    cv2.rectangle(m, (int(round(x0)), int(round(y0 + rx))), (int(round(x1)), int(round(y1))), 1, -1)
    cv2.ellipse(m, (int(round(cx)), int(round(y0 + rx))), (int(round(rx)), int(round(rx))), 0, 180, 360, 1, -1)
    out['арка'] = m
    return {k: v.astype(bool) for k, v in out.items()}


def classify(mask) -> tuple[str, float]:
    """(название формы, IoU) — лучший из образцов; ниже `PRIMITIVE_IOU` — «свободный»."""
    ys, xs = np.where(mask)
    bbox = (xs.min(), ys.min(), xs.max(), ys.max())
    best, bi = 'свободный', 0.0
    for name, pm in _primitive_masks(mask.shape, bbox).items():
        iou = float((pm & mask).sum() / max(1, (pm | mask).sum()))
        if iou > bi + 0.006:                                    # ничья (круг = эллипс = стадион) — первый образец в порядке словаря
            best, bi = name, iou
    return (best if bi >= PRIMITIVE_IOU else 'свободный'), bi


def radii(q):
    """Радиус кривизны замкнутой ломаной в каждой точке (по окружности через три соседние точки), в единицах точек; прямые участки — очень большой."""
    a, b, d = np.roll(q, 1, 0), q, np.roll(q, -1, 0)
    ab, bd, ad = np.hypot(*(b - a).T), np.hypot(*(d - b).T), np.hypot(*(d - a).T)
    area2 = np.abs((b[:, 0] - a[:, 0]) * (d[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (d[:, 0] - a[:, 0]))
    return ab * bd * ad / np.maximum(2 * area2, 1e-9)


def min_radius(q) -> float:
    """Наименьший радиус кривизны замкнутой ломаной, в единицах точек."""
    return float(radii(q).min())


def smooth_local(q, ref, side: float):
    """Местное сглаживание: точки с радиусом кривизны < LOCAL_RADIUS_FRAC меньшей стороны (и по две соседние) сдвигаются к среднему соседей, пока такие есть и наибольший
    отход от контура фото (`ref`) не вышел за DEV_MAX_FRAC. Убирает излом «склон → вертикаль», не трогая плавные участки и не размывая весь контур."""
    for _ in range(LOCAL_ITERS):
        bad = radii(q) < LOCAL_RADIUS_FRAC * side
        if not bad.any():
            break
        idx = bad | np.roll(bad, 1) | np.roll(bad, -1) | np.roll(bad, 2) | np.roll(bad, -2)
        q2 = q.copy()
        q2[idx] = 0.5 * q[idx] + 0.25 * (np.roll(q, 1, 0)[idx] + np.roll(q, -1, 0)[idx])
        if max_dev(q2, ref) / side > DEV_MAX_FRAC:
            break
        q = q2
    return q


def step_count(q, side: float) -> int:
    """Число «ступенек» контура: резкий выпуклый и резкий вогнутый изгиб (радиус < STEP_RADIUS_FRAC меньшей стороны) рядом — не дальше STEP_WINDOW_FRAC длины контура.
    Скруглённый угол (один знак кривизны) и плавная волна (изгибы с большим радиусом) ступенькой не считаются."""
    a, b, d = np.roll(q, 1, 0), q, np.roll(q, -1, 0)
    ab, bd, ad = np.hypot(*(b - a).T), np.hypot(*(d - b).T), np.hypot(*(d - a).T)
    cross = (b[:, 0] - a[:, 0]) * (d[:, 1] - b[:, 1]) - (b[:, 1] - a[:, 1]) * (d[:, 0] - b[:, 0])
    area = 0.5 * float((q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]).sum())
    k = 2 * cross / np.maximum(ab * bd * ad, 1e-9) * (1 if area > 0 else -1)            # знаковая кривизна: > 0 выпуклая
    sharp = np.abs(k) * side > 1.0 / STEP_RADIUS_FRAC
    pos, neg = np.where(sharp & (k > 0))[0], np.where(sharp & (k < 0))[0]
    w = max(1, int(STEP_WINDOW_FRAC * len(q)))
    n = 0
    for j in neg:
        if len(pos) and (np.minimum((pos - j) % len(q), (j - pos) % len(q)) <= w).any():
            n += 1
    return n


def max_dev(q, ref) -> float:
    """Наибольший отход точек q от ломаной ref (расстояние до ближайшей точки ref, ref — густой контур), в единицах точек."""
    from scipy.spatial import cKDTree
    return float(cKDTree(ref).query(q)[0].max())


def contour(mask, info: dict | None = None) -> np.ndarray:
    """Свободный контур маски: самый длинный внешний, равномерные точки, сглажен — массив N×2 (x, y в пикселях, y вниз).
    Сглаживание подбирается по двум мерам (одна и та же лестница для любой формы): растёт от `SMOOTH_LADDER[0]`, пока наименьший радиус кривизны не дойдёт до
    `RADIUS_MIN_FRAC` меньшей стороны (излом «ступенька» уходит) и пока наибольший отход от контура фото не вышел за `DEV_MAX_FRAC` — дальше сглаживать нельзя.
    В `info` — выбранное сглаживание и обе меры в % меньшей стороны (`radius_pct`, `dev_pct`)."""
    import cv2
    from scipy.ndimage import gaussian_filter1d
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=lambda x: cv2.arcLength(x, True))[:, 0, :].astype(np.float64)
    seg = np.sqrt((np.diff(np.vstack([c, c[:1]]), axis=0) ** 2).sum(axis=1))
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, s[-1], CONTOUR_POINTS, endpoint=False)
    p = np.stack([np.interp(t, s, np.append(c[:, 0], c[0, 0])), np.interp(t, s, np.append(c[:, 1], c[0, 1]))], 1)
    ys, xs = np.where(mask)
    side = float(min(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))
    best = None
    for sg in SMOOTH_LADDER:
        q = np.stack([gaussian_filter1d(p[:, 0], sg, mode='wrap'), gaussian_filter1d(p[:, 1], sg, mode='wrap')], 1)
        dev = max_dev(q, c) / side
        if best is not None and dev > DEV_MAX_FRAC:
            break
        best = (q, sg, dev, min_radius(q) / side)
        if best[3] >= RADIUS_MIN_FRAC:
            break
    q = smooth_local(best[0], c, side)
    if info is not None:
        info.update({'sigma': best[1], 'dev_pct': round(max_dev(q, c) / side * 100, 2), 'radius_pct': round(min(min_radius(q) / side, 9.99) * 100, 2), 'steps': step_count(q, side)})
    return q


def _poly_primitive(kind, bbox, n=96):
    """Многоугольник образца в пикселях (x, y вниз)."""
    x0, y0, x1, y1 = bbox
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    if kind == 'прямоугольник':
        return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    if kind == 'эллипс':
        return np.stack([cx + rx * np.cos(a), cy + ry * np.sin(a)], 1)
    if kind == 'стадион':
        r = min(rx, ry)
        pts = []
        for k, (ccx, ccy, a0) in enumerate(((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180))):
            for t in np.linspace(a0, a0 + 90, n // 4 + 1):
                pts.append([ccx + r * math.cos(math.radians(t)), ccy + r * math.sin(math.radians(t))])
        return np.array(pts)
    if kind == 'арка':
        ty = y0 + rx
        pts = [[x1, y1], [x0, y1], [x0, ty]]
        for t in np.linspace(180, 360, n // 2):
            pts.append([cx + rx * math.cos(math.radians(t)), ty + rx * math.sin(math.radians(t))])
        pts.append([x1, ty])
        return np.array(pts)
    raise ValueError(kind)


def shape_polygon(mask, info: dict | None = None) -> tuple[np.ndarray, str, float]:
    kind, iou = classify(mask)
    if kind == 'свободный':
        return contour(mask, info), kind, iou
    ys, xs = np.where(mask)
    bbox = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    if kind == 'прямоугольник':                                # IoU к прямоугольнику не видит скруглённых углов (R 25 % меньшей стороны — IoU 0,97): отдельная мера по углам
        r = corner_radius(mask, bbox)
        if r >= CORNER_MIN_FRAC * min(bbox[2] - bbox[0], bbox[3] - bbox[1]):
            from shapely.geometry import box
            rr = box(*bbox).buffer(-r).buffer(r, resolution=16)
            return np.array(rr.exterior.coords)[:-1], 'скруглённый прямоугольник', iou
    return _poly_primitive(kind, bbox), kind, iou


def corner_radius(mask, bbox) -> float:
    """Радиус скругления углов прямоугольной маски, px: в окне у каждого угла пустая площадь = (1 − π/4) R², берём среднее по четырём углам."""
    x0, y0, x1, y1 = bbox
    s = max(3, int(min(x1 - x0, y1 - y0) * CORNER_WINDOW))
    wins = (mask[y0:y0 + s, x0:x0 + s], mask[y0:y0 + s, x1 - s:x1], mask[y1 - s:y1, x0:x0 + s], mask[y1 - s:y1, x1 - s:x1])
    empty = float(np.mean([(~w).sum() for w in wins]))
    return math.sqrt(empty / (1 - math.pi / 4))


# ——— сборка модели ———
def _lin(c):
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _hex_lin(h):
    return [float(v) for v in _lin(np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], float))]


def analyse(photo_path: str, w_cm: float, h_cm: float, depth_cm: float, colors: str = '') -> dict:
    """Вырезка → разбор (`_analyse`) + кайма и цвет карточки. Кайму срезаем, только если карточка не называет светлую раму (белая/серебро/кремовая) и после среза отверстие
    находится; сколько срезано — `halo_px`. `colors` — текст цвета карточки (`card_color_text`); рама с фото не сходится с ним → `color_conflict` (причина отказа)."""
    raw = load_cutout(photo_path, peel=False)
    cut, px, disputed = raw, 0, 0
    cand, pure = halo_scan(raw)[:2]
    if not colors:                                              # цвет рамы неизвестен: светлый слой по краю — кайма или белая рама, не решить; не режем, отказ «рама спорная»
        disputed = cand
    elif not light_card(colors):
        if cand and not pure:                                   # слой с оттенком (кремовый, песочный) — и кайма, и настоящая рама возможны: не режем, отказ «рама спорная»
            disputed = cand
        else:
            pe, px = peel_halo(raw)
            cut = _crop(pe) if px else raw
    src = cut
    r = _analyse(cut, w_cm, h_cm, depth_cm)
    if px and any('отверстие рамы на фото не найдено' in n for n in r['notes']):          # после среза отверстия нет — резали зря (тонкая светлая рама), берём вырезку как есть
        src, r = raw, _analyse(raw, w_cm, h_cm, depth_cm)
        r['notes'].append(f'кайма {px} px не срезана: после среза отверстие не находится')
        px = 0
    r['halo_px'] = px
    r['frame_disputed'] = disputed
    r['colors'] = colors
    r['color_conflict'] = frame_color_conflict(r['frame_rgb'], colors)
    if r['color_conflict']:
        # Рама тоньше полосы замера, а стекло на фото непрозрачное: полоса 4 % берёт стекло и называет раму белой (зеркало с рамой 2 см при 80 см). Меряем по самому краю и принимаем
        # замер, только если он сходится с «Цветом рамы» карточки; иначе отказ остаётся.
        col = frame_rgb(src, silhouette(src), FRAME_BAND_NARROW)
        if not frame_color_conflict(col, colors):
            notes = [n for n in r['notes']]
            r2 = _analyse(src, w_cm, h_cm, depth_cm, col)
            r2.update(halo_px=r['halo_px'], frame_disputed=disputed, colors=colors, color_conflict='')
            r2['notes'] = r2['notes'] + [n for n in notes if n not in r2['notes']] + [f'рама тонкая: цвет {col} взят по самому краю, широкая полоса захватывала стекло']
            return r2
    return r


def _analyse(rgba, w_cm: float, h_cm: float, depth_cm: float, col: tuple | None = None) -> dict:
    """Фото → контуры в сантиметрах (центр в нуле, y вверх) + разбор. Ш/В из карточки подгоняются под ориентацию фото."""
    H, W = rgba.shape[:2]
    sil = silhouette(rgba)
    ys, xs = np.where(sil)
    bb = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    w_cm, h_cm, swapped = orient(w_cm, h_cm, (bb[2] - bb[0]) / (bb[3] - bb[1]))
    fc_rule = frame_cm(w_cm, h_cm)
    px_per_cm = (bb[2] - bb[0]) / w_cm
    col = col or frame_rgb(rgba, sil)
    g0 = glass_mask(rgba, sil, col, 1)                      # отверстие без запаса — по нему мерим ширину рамы на фото: площадь рамы / длина контура
    if g0.sum() >= 0.05 * sil.sum():
        import cv2
        per = max(cv2.arcLength(c, True) for c in cv2.findContours(sil.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0])
        fc = float(min(FRAME_PHOTO_MAX_CM, max(FRAME_PHOTO_MIN_CM, (sil.sum() - g0.sum()) / per / px_per_cm)))
    else:
        fc = fc_rule                                        # отверстия на фото нет — ширина рамы по правилу демо
    g = glass_mask(rgba, sil, col, GLASS_EDGE_KEEP_CM * px_per_cm)      # отверстие с фото как есть: ширина рамы — по месту (там, где на фото нитка, и в модели нитка), общий запас у края — только GLASS_EDGE_KEEP_CM
    cinfo: dict = {}
    out_poly, out_kind, out_iou = shape_polygon(sil, cinfo)
    bb = (out_poly[:, 0].min(), out_poly[:, 1].min(), out_poly[:, 0].max(), out_poly[:, 1].max())      # размеры карточки — на габарит ВНЕШНЕГО контура (после выравнивания)
    notes = []
    decor = decor_depth = 0.0
    if g.sum() < 0.05 * sil.sum():
        notes.append('отверстие рамы на фото не найдено — стекло = силуэт, сжатый на ширину рамы')
        gl_poly, gl_kind, gl_iou = out_poly.copy(), out_kind, out_iou
        c = out_poly.mean(axis=0)
        gl_poly = c + (out_poly - c) * max(0.2, 1 - 2 * fc / min(w_cm, h_cm))
    else:
        gl_poly, gl_kind, gl_iou = shape_polygon(g)
        if out_kind == 'свободный' and g0.sum() >= 0.05 * sil.sum():           # внешний контур — «свободный»: не из-за ли выступающего декора вокруг простого отверстия?
            h0_poly, h0_kind, _ = shape_polygon(g0)
            hr = hole_ring(sil, g0, h0_poly, h0_kind) if h0_kind != 'свободный' else None
            if hr:
                out_poly, out_kind, out_iou, decor, decor_depth = hr['poly'], 'отверстие + рама', hr['iou'], hr['decor'], hr['depth']
                bb = (out_poly[:, 0].min(), out_poly[:, 1].min(), out_poly[:, 0].max(), out_poly[:, 1].max())
                fc = max(FRAME_PHOTO_MIN_CM, min(FRAME_PHOTO_MAX_CM, hr['frame_px'] / px_per_cm))
                notes.append(f'форма рамы — по отверстию ({h0_kind}) плюс ширина рамы; выступающий декор {decor * 100:.1f} % силуэта в контур не берётся')
        # равномерная рама: если отверстие с фото почти равно внешнему контуру, сдвинутому внутрь на ширину рамы, берём ровный отступ (перекос ракурса не искажает раму)
        try:
            from shapely.geometry import Polygon as _P
            import cv2
            off = _P(out_poly).buffer(0).buffer(-fc * px_per_cm)
            if off.geom_type == 'Polygon' and not off.is_empty:
                om = np.zeros(sil.shape, np.uint8)
                cv2.fillPoly(om, [np.round(np.array(off.exterior.coords)).astype(np.int32)], 1)
                iou_off = float((om.astype(bool) & g).sum() / max(1, (om.astype(bool) | g).sum()))
                if iou_off >= OFFSET_IOU:
                    gl_poly, gl_kind, gl_iou = np.array(off.exterior.coords)[:-1], 'отступ от внешнего', iou_off
        except Exception:                                      # ровный отступ — улучшение; нет — остаётся контур с фото
            pass
        # свободный (не образцовый) контур стекла с фото не берём никогда: блик на раме делает его рваным (фигурная рама Онежец). Круг, овал, прямоугольник — остаются.
        if gl_kind == 'свободный':
            inner = inset_glass(out_poly, gl_poly, RADIUS_MIN_FRAC * min(bb[2] - bb[0], bb[3] - bb[1]), GLASS_EDGE_KEEP_CM * px_per_cm)
            if inner is None:
                notes.append('контур стекла взят с фото: сдвиг контура рамы внутрь не дал одной фигуры')
            else:
                gl_poly = smooth_closed(inner, DEV_MAX_FRAC * min(bb[2] - bb[0], bb[3] - bb[1]))
                gl_kind, gl_iou = 'отступ по месту', _poly_iou(gl_poly, g)

    def to_cm(p):
        x = (p[:, 0] - bb[0]) / (bb[2] - bb[0]) * w_cm - w_cm / 2
        y = -((p[:, 1] - bb[1]) / (bb[3] - bb[1]) * h_cm - h_cm / 2)
        return np.stack([x, y], 1)
    return {'outer': to_cm(out_poly), 'glass': to_cm(gl_poly), 'outer_kind': out_kind, 'outer_iou': round(out_iou, 3), 'glass_kind': gl_kind, 'glass_iou': round(gl_iou, 3),
            'frame_rgb': col, 'frame_cm': round(fc, 2), 'w_cm': w_cm, 'h_cm': h_cm, 'swapped': swapped, 'notes': notes, 'gap_share': round(float((sil & ~(g0 if g0.sum() >= 0.05 * sil.sum() else g) & (rgba[..., 3] <= 127)).sum() / max(1, sil.sum())), 3), 'decor_share': round(float(decor), 3), 'decor_depth': round(float(decor_depth), 3),
            'glass_share': round(float(g.sum() / max(1, sil.sum())), 3), 'contour': cinfo, 'aspect_photo': round((bb[2] - bb[0]) / (bb[3] - bb[1]), 3)}


def smooth_width(w: np.ndarray) -> np.ndarray:
    """Ширина рамы по обходу контура → плавная: ряд из `WIDTH_HARMONICS` гармоник с отбрасыванием выбросов (веса Тьюки). Плавные изменения (узкая талия, широкие концы)
    остаются, местный выступ стекла (блик, дыра вырезки) выпадает."""
    t = np.arange(len(w)) * 2 * math.pi / len(w)
    A = np.column_stack([np.ones(len(w))] + [f(k * t) for k in range(1, WIDTH_HARMONICS + 1) for f in (np.cos, np.sin)])
    wt = np.ones(len(w))
    for _ in range(10):
        c = np.linalg.lstsq(A * wt[:, None] ** 0.5, w * wt ** 0.5, rcond=None)[0]
        res = w - A @ c
        u = res / (4.685 * max(1.4826 * float(np.median(np.abs(res))), 0.03 * float(np.median(w)), 0.5))
        wt = np.where(np.abs(u) < 1, (1 - u ** 2) ** 2, 0.0)
    return A @ c


def smooth_closed(poly, limit_px: float) -> np.ndarray:
    """Замкнутая ломаная → плавная кривая: равный шаг по длине (`CONTOUR_POINTS`) и гауссово сглаживание по обходу (без «звона» на углах). Берётся самая сильная ступень,
    уводящая контур не дальше `limit_px`."""
    from shapely.geometry import LinearRing, Point
    ring = LinearRing(poly)
    n = CONTOUR_POINTS
    pts = [ring.interpolate(i / n, normalized=True) for i in range(n)]
    z = np.array([complex(p.x, p.y) for p in pts])
    for sigma in (5.0, 3.5, 2.0, 1.0):
        q = np.fft.ifft(np.fft.fft(z) * np.exp(-0.5 * (2 * math.pi * np.fft.fftfreq(n) * sigma) ** 2))
        out = np.column_stack([q.real, q.imag])
        if max(ring.distance(Point(p)) for p in out) <= limit_px:
            return out
    return np.column_stack([z.real, z.imag])


def inset_glass(outer, glass, radius_px: float, floor_px: float):
    """Стекло = контур рамы внутрь на ширину рамы. Ширина — по месту (расстояние от внешнего контура до отверстия на фото), но только плавная часть (`smooth_width`):
    сам контур с фото не берётся. Выпуклые углы скругляются радиусом до `radius_px`. None — одной фигуры не получается."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    base, hole = Polygon(outer).buffer(0), Polygon(glass).buffer(0)
    if base.geom_type != 'Polygon' or hole.is_empty:
        return None
    ring, edge, n = base.exterior, hole.boundary, 360
    at = np.arange(n + 1) * ring.length / n
    w = np.maximum(smooth_width(np.array([ring.interpolate(d).distance(edge) for d in at[:-1]])), floor_px)
    m = int(max(n, ring.length / max(1.0, float(w.min()) / 2)))
    d = np.arange(m) * ring.length / m
    strip = unary_union([ring.interpolate(x).buffer(r, 8) for x, r in zip(d, np.interp(d, at, np.r_[w, w[0]]))])
    inner = base.difference(strip)
    if inner.geom_type == 'MultiPolygon':
        inner = max(inner.geoms, key=lambda p: p.area)
    if inner.geom_type != 'Polygon' or inner.is_empty:
        return None
    for r in (radius_px, radius_px / 2, radius_px / 4):
        q = inner.buffer(-r).buffer(r)
        if q.geom_type == 'Polygon' and q.area >= 0.97 * inner.area:
            inner = q
            break
    return np.array(inner.exterior.coords)[:-1]


def _poly_iou(poly, mask) -> float:
    import cv2
    om = np.zeros(mask.shape, np.uint8)
    cv2.fillPoly(om, [np.round(poly).astype(np.int32)], 1)
    om = om.astype(bool)
    return float((om & mask).sum() / max(1, (om | mask).sum()))


def hole_ring(sil, g, hole_poly, hole_kind):
    """Рама простого отверстия (круг, овал, прямоугольник, стадион, арка) с выступающим декором снаружи: контур = отверстие + ширина рамы (медиана расстояния от края силуэта
    до отверстия — выступы на медиану не влияют). Берём, если эта рама лежит в силуэте не меньше чем на `RING_COVER` (иначе контур настоящий, как у волны с овальным стеклом).
    None — правило не подходит; иначе {'poly', 'iou', 'frame_px', 'decor', 'depth'} — decor = доля силуэта за этой рамой (выступы), depth = на сколько они уходят, доля меньшей стороны."""
    import cv2
    from scipy import ndimage as ndi
    from shapely.geometry import Polygon
    edge = sil & ~cv2.erode(sil.astype(np.uint8), np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)
    if not edge.any():
        return None
    fw = float(np.median(ndi.distance_transform_edt(~g)[edge]))
    ring = Polygon(hole_poly).buffer(0).buffer(fw, join_style=2 if hole_kind == 'прямоугольник' else 1)
    if ring.geom_type != 'Polygon' or ring.is_empty or fw < 2:
        return None
    pad = int(fw) + 4
    om = np.zeros((sil.shape[0] + 2 * pad, sil.shape[1] + 2 * pad), np.uint8)
    cv2.fillPoly(om, [np.round(np.array(ring.exterior.coords) + pad).astype(np.int32)], 1)
    sp = np.pad(sil, pad)
    om = om.astype(bool)
    if (om & sp).sum() / max(1, om.sum()) < RING_COVER:
        return None
    out_px = sp & ~om
    depth = float(np.percentile(ndi.distance_transform_edt(~om)[out_px], 99.5) / min(sil.shape)) if out_px.any() else 0.0           # насколько выступы уходят за раму (99,5-й процентиль — без шума края)
    return {'poly': np.array(ring.exterior.coords)[:-1], 'iou': float((om & sp).sum() / max(1, (om | sp).sum())), 'frame_px': fw, 'decor': float(out_px.sum() / max(1, sp.sum())), 'depth': depth}


def _offset_ring(pts, dist: float, side: float):
    """Сдвиг замкнутой ломаной (против часовой) по нормали на dist: side=+1 — внутрь (влево по ходу), −1 — наружу; острые углы — с ограничением зубца."""
    e = np.roll(pts, -1, 0) - pts
    ln = np.maximum(np.hypot(*e.T), 1e-9)
    nl = np.column_stack([-e[:, 1], e[:, 0]]) / ln[:, None]            # левая нормаль рёбер
    nv = nl + np.roll(nl, 1, 0)
    nn = np.maximum(np.hypot(*nv.T), 1e-9)
    nv = nv / nn[:, None]
    k = 1.0 / np.maximum((nv * nl).sum(axis=1), 0.5)                    # миттер, не длиннее 2 d
    return pts + side * dist * (nv * k[:, None])


def frame_profile(O, G, depth_cm: float, frame_cm_: float):
    """Рама ЛЮБОГО контура (круг, волна, свободная форма) одним правилом: тело — выдавливание «внешний контур минус стекло»; у лицевой кромки — гладкая
    «подушка»: те же контуры, сдвинутые по нормали (внешний — внутрь, у стекла — наружу) по четверти окружности (PROFILE_LEVELS уровней) и стенки между
    уровнями (без отдельных ступеней — на кадре нет светлых линий-щелей). Ширина скоса — доля ширины рамы (PROFILE_BEVEL), не больше доли глубины; сдвиг,
    дающий самопересечение или выход стекла за раму, уменьшается вдвое (до 3 раз), иначе рама плоская."""
    import trimesh
    from shapely.geometry import LinearRing, Polygon
    from shapely.geometry.polygon import orient
    flat = lambda: trimesh.creation.extrude_polygon(O.difference(G), depth_cm)           # noqa: E731
    narrow = O.exterior.distance(G.exterior) if O.geom_type == 'Polygon' and G.geom_type == 'Polygon' else frame_cm_        # самое узкое место рамы: скос не шире его
    bevel = min(min(frame_cm_, narrow) * PROFILE_BEVEL, depth_cm * PROFILE_BEVEL_DEPTH)
    if bevel < 0.05 or O.geom_type != 'Polygon' or G.geom_type != 'Polygon':
        return flat()
    po, pg = orient(Polygon(O.exterior), 1.0), orient(Polygon(G.exterior), 1.0)
    ro, rg = np.array(po.exterior.coords)[:-1], np.array(pg.exterior.coords)[:-1]
    n = PROFILE_LEVELS
    for _ in range(4):
        bh = min(depth_cm * PROFILE_BEVEL_DEPTH, bevel)
        th = np.linspace(0, math.pi / 2, n + 1)
        ds, zs = bevel * (1 - np.cos(th)), (depth_cm - bh) + bh * np.sin(th)
        outs = [_offset_ring(ro, d, +1) for d in ds]
        ins = [_offset_ring(rg, d, -1) for d in ds]
        ok = all(LinearRing(x).is_simple for x in outs + ins) and all(Polygon(outs[k]).contains(Polygon(ins[k])) for k in range(n + 1))
        if ok:
            break
        bevel *= 0.5
    else:
        return flat()
    parts = [trimesh.creation.extrude_polygon(O.difference(G), zs[0])]
    No, Ni = len(ro), len(rg)
    for ring_pts, cnt, outward in ((outs, No, True), (ins, Ni, False)):
        V = np.vstack([np.column_stack([ring_pts[k], np.full(cnt, zs[k])]) for k in range(n + 1)])
        F = []
        for k in range(n):
            for i in range(cnt):
                a, b = k * cnt + i, k * cnt + (i + 1) % cnt
                c, d = (k + 1) * cnt + (i + 1) % cnt, (k + 1) * cnt + i
                F += [[a, b, c], [a, c, d]] if outward else [[a, c, b], [a, d, c]]
        parts.append(trimesh.Trimesh(vertices=V, faces=np.array(F), process=False))
    cap = Polygon(outs[-1], [ins[-1][::-1]])
    cv, cf = trimesh.creation.triangulate_polygon(cap, engine='earcut')
    cv3 = np.column_stack([cv, np.full(len(cv), zs[-1])])
    if np.cross(cv3[cf[0][1]] - cv3[cf[0][0]], cv3[cf[0][2]] - cv3[cf[0][0]])[2] < 0:
        cf = cf[:, ::-1]
    parts.append(trimesh.Trimesh(vertices=cv3, faces=cf, process=False))
    return trimesh.util.concatenate(parts)


def refusal_reasons(r: dict) -> list[str]:
    """Причины, по которым зеркало НЕ выдаём (а не делаем «пригодную рамку»): стекло/отверстие не определены, размеры карточки спорят с фото, контур с изломом
    или не повторяет фото. Пусто — можно выдавать. Одни и те же правила для любой формы и любого товара."""
    out = []
    if any('отверстие рамы на фото не найдено' in n for n in r.get('notes', [])):
        out.append('отверстие рамы на фото не найдено — стекло и ширину рамы определить нельзя')
    elif r['glass_share'] < GLASS_SHARE_MIN:
        out.append(f'стекло занимает {r["glass_share"]:.2f} силуэта (< {GLASS_SHARE_MIN}) — отверстие рамы определено неверно')
    a_card, a_ph = r['w_cm'] / r['h_cm'], r['aspect_photo']
    if abs(a_ph - a_card) / max(a_ph, a_card) > ASPECT_WARN:
        out.append(f'пропорция карточки {a_card:.2f} не сходится с фото {a_ph:.2f} (больше {int(ASPECT_WARN * 100)} %) — размеры карточки под вопросом')
    if r.get('frame_disputed'):
        out.append(f'рама спорная: по краю светлый слой {r["frame_disputed"]} px (кайма вырезки или настоящая светлая рама) — по карточке «{r.get("colors") or "цвет рамы не указан"}» не решить; на глаз')
    if r.get('color_conflict'):
        out.append(r['color_conflict'])
    if r.get('gap_share', 0) > GAP_REFUSE:
        out.append(f'просветы в раме {r["gap_share"] * 100:.1f} % силуэта (> {GAP_REFUSE * 100:g} %) — рама ажурная (лучи, переплёт), сплошной рамой её не собрать')
    if r.get('decor_share', 0) > DECOR_REFUSE or r.get('decor_depth', 0) > DECOR_DEPTH:
        out.append(f'резная рама: выступающий декор ({r["decor_share"] * 100:.1f} % силуэта, уходит за раму на {r["decor_depth"] * 100:.1f} % меньшей стороны) — украшения кодом не лепим, модель без них была бы не тем товаром')
    ci = r.get('contour') or {}
    if ci and ci['steps']:
        out.append(f'ступенька на контуре: {ci["steps"]} резких изгибов разного знака рядом (радиус < {STEP_RADIUS_FRAC * 100:g} % меньшей стороны) — после сглаживания остались')
    if ci and ci['dev_pct'] > DEV_FAIL_FRAC * 100:
        out.append(f'контур отходит от фото на {ci["dev_pct"]} % меньшей стороны (> {DEV_FAIL_FRAC * 100:g} %)')
    return out


def build(photo_path: str, out_glb: str, w_cm: float, h_cm: float, depth_cm: float, metal: bool = False, strict: bool = False, colors: str = '') -> dict:
    """strict=True — при причинах отказа GLB не пишется, результат `статус: отказ` и `причина`; иначе GLB пишется всегда, причины — в `замечания`."""
    import trimesh
    from shapely.geometry import Polygon
    from trimesh.visual import ColorVisuals, TextureVisuals
    from trimesh.visual.material import PBRMaterial
    r = analyse(photo_path, w_cm, h_cm, depth_cm, colors)
    w_cm, h_cm = r['w_cm'], r['h_cm']
    reasons = refusal_reasons(r)
    if strict and reasons:
        r2 = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in r.items() if k not in ('outer', 'glass')}
        r2.update({'статус': 'отказ', 'причина': reasons, 'карточка_см': [w_cm, h_cm, depth_cm]})
        return r2
    O = Polygon(r['outer']).buffer(0)
    G = Polygon(r['glass']).buffer(0).intersection(O.buffer(-GLASS_EDGE_KEEP_CM))
    if G.geom_type != 'Polygon' or G.is_empty:
        G = max(G.geoms, key=lambda x: x.area) if G.geom_type == 'MultiPolygon' else Polygon(r['glass']).buffer(-0.1)
    m = 0.01
    D = depth_cm * m
    back_t = min(0.004, D * 0.2)
    recess = min(0.005, D * 0.25)
    ring = frame_profile(O, G, depth_cm, r['frame_cm'])                          # контуры в см: z 0…Г → после масштаба и сдвига −Г/2…Г/2
    ring.apply_scale(m)
    ring.apply_translation([0, 0, -D / 2])
    back = trimesh.creation.extrude_polygon(G, back_t / m)
    back.apply_scale(m)
    back.apply_translation([0, 0, -D / 2])
    # стекло: плоский многоугольник на z = D/2 − recess, лицом к +Z, градиент цветом вершин
    vs, fs = trimesh.creation.triangulate_polygon(G, engine='earcut')
    vs = vs * m
    z = D / 2 - recess
    v3 = np.column_stack([vs, np.full(len(vs), z)])
    hm = h_cm * m
    t = np.clip(v3[:, 1] / hm + 0.5, 0, 1)
    s = MIRROR_SHADE['bottom'] + (MIRROR_SHADE['top'] - MIRROR_SHADE['bottom']) * t
    vcol = np.column_stack([s * SHADE_RGB[0], s * SHADE_RGB[1], s * SHADE_RGB[2], np.ones(len(s))])
    glass = trimesh.Trimesh(vertices=v3, faces=fs, process=False)
    if np.cross(v3[fs[0][1]] - v3[fs[0][0]], v3[fs[0][2]] - v3[fs[0][0]])[2] < 0:
        glass.faces = glass.faces[:, ::-1]
    glass.visual = ColorVisuals(mesh=glass, vertex_colors=(vcol * 255).astype(np.uint8))
    fl = (_lin(np.array(r['frame_rgb'], float))).tolist() + [1.0]
    frame_mat = PBRMaterial(name='ruchka_rama', baseColorFactor=fl, metallicFactor=0.6 if metal else 0.0, roughnessFactor=0.5 if metal else FRAME_ROUGHNESS, doubleSided=False)
    glass_mat = PBRMaterial(name='mirror_glass', baseColorFactor=_hex_lin(MIRROR['color']) + [1.0], metallicFactor=MIRROR['metalness'], roughnessFactor=MIRROR['roughness'],
                            emissiveFactor=_hex_lin(MIRROR['emissive']), doubleSided=False)
    for mesh, mat in ((ring, frame_mat), (back, frame_mat)):
        uv = np.zeros((len(mesh.vertices), 2))
        mesh.visual = TextureVisuals(uv=uv, material=mat)
    glass.visual = ColorVisuals(mesh=glass, vertex_colors=(vcol * 255).astype(np.uint8))      # COLOR_0 = градиент низ→верх (как `mirrorSheetGeometry`)
    glass.visual.material = glass_mat                                                         # материал рядом с цветами вершин: экспорт glTF берёт оба
    sc = trimesh.Scene()
    sc.add_geometry(ring, geom_name='rama')
    sc.add_geometry(back, geom_name='podlozhka')
    sc.add_geometry(glass, geom_name='steklo-zerkalo')
    sc.export(out_glb)
    ext = sc.bounds[1] - sc.bounds[0]
    r2 = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in r.items() if k not in ('outer', 'glass')}
    r2.update({'габарит_см': [round(float(x) * 100, 2) for x in ext], 'карточка_см': [w_cm, h_cm, depth_cm], 'МБ': round(os.path.getsize(out_glb) / 1048576, 3),
               'статус': 'готов', 'замечания': reasons})
    return r2


def batch(cards_json: str, inputs_dir: str, out_dir: str, role: str = 'зеркало') -> list[dict]:
    cards = json.load(open(cards_json, encoding='utf-8'))
    os.makedirs(out_dir, exist_ok=True)
    res = []
    for sku, c in cards.items():
        if (c.get('role') or '').strip() != role:
            continue
        dims = parse_card_dims(c.get('params') or {}, c.get('name') or '')
        photo = os.path.join(inputs_dir, sku.replace(':', '_') + '.rgba.png')
        if not dims or not os.path.exists(photo):
            res.append({'sku': sku, 'ошибка': 'нет габаритов в карточке' if not dims else f'нет вырезки {photo}'})
            continue
        dims = (dims[0], dims[1], sane_depth(*dims))
        out = os.path.join(out_dir, sku.replace(':', '_') + '-mirror.glb')
        metal = 'метал' in str((c.get('params') or {}).get('Материал рамы', '') + (c.get('params') or {}).get('Материал', '')).lower()
        r = build(photo, out, *dims, metal=metal, strict=True, colors=card_color_text(c.get('params')))       # причины отказа есть — GLB не пишется, в результате «статус: отказ» и «причина»
        r.update({'sku': sku, 'name': c.get('name')})
        if r['статус'] == 'готов':
            r['glb'] = out
        res.append(r)
    return res


def selftest() -> bool:
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('mirror_plane-selftest')
    import tempfile
    import cv2
    import trimesh
    ok = []

    def check(n, c):
        ok.append(bool(c))
        print(('ok   ' if c else 'FAIL ') + n)

    def photo(kind, td, w=400, h=600, fr=(70, 40, 20)):
        """Синтетика: рама цветом fr, внутри светлое «стекло»; kind — форма."""
        im = np.zeros((h, w, 4), np.uint8)
        out = np.zeros((h, w), np.uint8)
        inn = np.zeros((h, w), np.uint8)
        if kind == 'круг':
            cv2.circle(out, (w // 2, h // 2), w // 2 - 2, 1, -1)
            cv2.circle(inn, (w // 2, h // 2), w // 2 - 30, 1, -1)
        else:
            cv2.rectangle(out, (2, 2), (w - 3, h - 3), 1, -1)
            cv2.rectangle(inn, (30, 30), (w - 31, h - 31), 1, -1)
        im[out > 0] = (*fr, 255)
        im[inn > 0] = (225, 230, 235, 255)
        from PIL import Image
        p = os.path.join(td, f'{kind}.png')
        Image.fromarray(im).save(p)
        return p

    check('габариты: «Размеры: …габаритная»', parse_card_dims({'Размеры: Длина габаритная': '80см', 'Размеры: Высота габаритная': '80см', 'Размеры: Глубина габаритная': '2.5см'}) == (80, 80, 2.5))
    check('габариты: Ширина/Высота/Длина-толщина', parse_card_dims({'Ширина': '101см', 'Высота': '51см', 'Длина': '3см'}) == (101, 51, 3))
    check('габариты: из названия', parse_card_dims({}, 'Зеркало 80x170')[:2] == (80, 170))
    check('габариты: «Ширина» — толщина, «Длина» — ширина (74×125×4)', parse_card_dims({'Длина': '74', 'Высота': '125', 'Ширина': '4'}) == (74, 125, 4))
    check('габариты: толщина — наименьший из трёх (84×180×7)', parse_card_dims({'Длина': '84', 'Высота': '180', 'Ширина': '7'}) == (84, 180, 7))
    check('габариты: − контроль, прежний порядок не сломан (круглое 70×70, толщина 4)', parse_card_dims({'Длина': '70', 'Высота': '70', 'Ширина': '4'}) == (70, 70, 4))
    check('габариты: «Ширина 4, Высота 97» без третьей + в названии 97х4х97 → 97×97, толщина 4', parse_card_dims({'Высота': '97', 'Ширина': '4'}, 'Зеркало Эфиопия 97х4х97 см') == (97, 97, 4))
    check('габариты: − контроль, нормальные две стороны (60×90) названием не перебиваются', parse_card_dims({'Ширина': '60', 'Высота': '90'}, 'Зеркало 60х3х90')[:2] == (60, 90))
    check('глубина: нереальная (35 см у зеркала 44×156) → типовая 3 см', sane_depth(44, 156, 35) == 3.0 and sane_depth(80, 170, 4.5) == 4.5 and sane_depth(60, 60, 0) == 3.0)
    check('ориентация: карточка «лежит», фото «стоит» → Ш и В меняются', orient(101, 51, 0.45) == (51, 101, True))
    check('ориентация: сошлось → без перемены', orient(80, 170, 0.47)[2] is False and orient(80, 80, 1.0)[2] is False)
    check('рама: зажата 1,5…4 см, 6 % меньшей', frame_cm(10, 10) == 1.5 and frame_cm(200, 300) == 4.0 and abs(frame_cm(50, 100) - 3.0) < 1e-9)
    with tempfile.TemporaryDirectory() as td:
        for kind, wc, hc, shape in (('прямоугольник', 60, 90, 'прямоугольник'), ('круг', 60, 90, 'эллипс')):
            p = photo(kind, td, 400, 400 if kind == 'круг' else 600)
            wc, hc = (60, 60) if kind == 'круг' else (60, 90)
            o = os.path.join(td, kind + '.glb')
            r = build(p, o, wc, hc, 3.0)
            sc = trimesh.load(o)
            ext = (sc.bounds[1] - sc.bounds[0]) * 100
            check(f'{kind}: внешняя форма «{shape}» (IoU {r["outer_iou"]})', r['outer_kind'] == shape)
            check(f'{kind}: габарит Ш×В×Г = карточка ±1 мм ({np.round(ext, 2)})', abs(ext[0] - wc) < 0.1 and abs(ext[1] - hc) < 0.1 and abs(ext[2] - 3.0) < 0.2)
            check(f'{kind}: стекло найдено и меньше силуэта ({r["glass_share"]})', 0.3 < r['glass_share'] < 0.95)
            check(f'{kind}: цвет рамы по фото {r["frame_rgb"]}', max(abs(a - b) for a, b in zip(r['frame_rgb'], (70, 40, 20))) < 6)
            check(f'{kind}: геометрия — рама, подложка, стекло', set(sc.geometry) == {'rama', 'podlozhka', 'steklo-zerkalo'})
            check(f'{kind}: ≤ 5 МБ ({r["МБ"]})', r['МБ'] <= 5)
            mat = sc.geometry['steklo-zerkalo'].visual.material
            check(f'{kind}: стекло — материал mirror_glass как на демо', mat.name == 'mirror_glass' and abs(mat.roughnessFactor - 0.06) < 1e-6 and abs(mat.metallicFactor - 0.1) < 1e-6)
            check(f'{kind}: стекло без картинки (нет текстуры)', getattr(mat, 'baseColorTexture', None) is None)
    # свободный контур («песочные часы») → «свободный»
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image
        im = np.zeros((600, 300, 4), np.uint8)
        out = np.zeros((600, 300), np.uint8)
        pts = np.array([[20, 10], [280, 10], [200, 300], [280, 590], [20, 590], [100, 300]], np.int32)
        cv2.fillPoly(out, [pts], 1)
        im[out > 0] = (90, 60, 40, 255)
        cv2.fillPoly(im, [np.array([[70, 70], [230, 70], [165, 300], [230, 530], [70, 530], [135, 300]], np.int32)], (225, 230, 235, 255))
        p = os.path.join(td, 'hg.png')
        Image.fromarray(im).save(p)
        r = build(p, os.path.join(td, 'hg.glb'), 40, 80, 4.0)
        check(f'песочные часы → свободный контур ({r["outer_kind"]}, IoU {r["outer_iou"]})', r['outer_kind'] == 'свободный')
    # волна (плавная кривая рама, как у «Онежца») — рама повторяет контур фото; ± контроль: прямоугольник/эллипс по габариту волну НЕ повторяют (проверка различает)
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image
        from shapely.geometry import Polygon as _Poly
        Wp, Hp = 300, 600
        yy = np.linspace(20, Hp - 20, 200)
        half = 95 + 45 * np.sin((yy - 20) / (Hp - 40) * 2 * math.pi * 1.0 + math.pi / 2)        # ширина рамы по высоте: «песочные часы» с плавными боками
        wave = np.vstack([np.column_stack([Wp / 2 + half, yy]), np.column_stack([Wp / 2 - half, yy])[::-1]])
        im = np.zeros((Hp, Wp, 4), np.uint8)
        out = np.zeros((Hp, Wp), np.uint8)
        cv2.fillPoly(out, [np.round(wave).astype(np.int32)], 1)
        im[out > 0] = (73, 47, 32, 255)
        hole = _Poly(wave).buffer(-34)
        cv2.fillPoly(im, [np.round(np.array(hole.exterior.coords)).astype(np.int32)], (225, 230, 235, 255))
        p = os.path.join(td, 'wave.png')
        Image.fromarray(im).save(p)
        wc, hc = 50.0, 100.0
        a = analyse(p, wc, hc, 4.0)
        bx0, by0, bx1, by1 = wave[:, 0].min(), wave[:, 1].min(), wave[:, 0].max(), wave[:, 1].max()
        exp = _Poly(np.column_stack([(wave[:, 0] - bx0) / (bx1 - bx0) * wc - wc / 2, -((wave[:, 1] - by0) / (by1 - by0) * hc - hc / 2)])).buffer(0)
        got = _Poly(a['outer']).buffer(0)
        iou = got.intersection(exp).area / got.union(exp).area
        check(f'волна: внешний контур рамы повторяет фото (IoU {iou:.3f} ≥ 0.985)', iou >= 0.985 and a['outer_kind'] == 'свободный')
        rect = _Poly([(-wc / 2, -hc / 2), (wc / 2, -hc / 2), (wc / 2, hc / 2), (-wc / 2, hc / 2)])
        iou_rect = rect.intersection(exp).area / rect.union(exp).area
        check(f'− контроль: прямоугольник по габариту волну НЕ повторяет (IoU {iou_rect:.3f} < 0.97) — проверка различает', iou_rect < 0.9)
        o = os.path.join(td, 'wave.glb')
        r = build(p, o, wc, hc, 4.0)
        sc = trimesh.load(o)
        ext = (sc.bounds[1] - sc.bounds[0]) * 100
        check(f'волна: габарит Ш×В×Г = карточка ±1 мм ({np.round(ext, 2)})', abs(ext[0] - wc) < 0.1 and abs(ext[1] - hc) < 0.1 and abs(ext[2] - 4.0) < 0.2)
        rv = sc.geometry['rama'].vertices
        z_top, z_bot = rv[:, 2].max(), rv[:, 2].min()
        w_top = np.ptp(rv[np.isclose(rv[:, 2], z_top, atol=1e-6)][:, 0])
        w_bot = np.ptp(rv[np.isclose(rv[:, 2], z_bot, atol=1e-6)][:, 0])
        check(f'профиль рамы: лицевая кромка уже основания (скос: {w_top * 100:.1f} < {w_bot * 100:.1f} см)', w_top < w_bot - 0.005)
        check(f'волна: ≤ 5 МБ ({r["МБ"]}), геометрия — рама, подложка, стекло', r['МБ'] <= 5 and set(sc.geometry) == {'rama', 'podlozhka', 'steklo-zerkalo'})
        check('профиль рамы: у тонкой рамы (< 0.05 см скоса) — прежняя плоская, без ступеней', len(frame_profile(_Poly([(0, 0), (10, 0), (10, 10), (0, 10)]), _Poly([(0.3, 0.3), (9.7, 0.3), (9.7, 9.7), (0.3, 9.7)]), 2.0, 0.1).faces) < 80)
    # волна со скруглённым низом (как «Онежец»): гладкий контур проходит, «ступенька» по бокам снизу — отказ; мера — наибольший отход контура от фото, не IoU
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image
        from shapely.geometry import Polygon as _Poly, box as _box
        Wp, Hp = 300, 600
        yy = np.linspace(20, Hp - 20, 200)
        half = 95 + 45 * np.sin((yy - 20) / (Hp - 40) * 2 * math.pi + math.pi / 2)
        base = _Poly(np.vstack([np.column_stack([Wp / 2 + half, yy]), np.column_stack([Wp / 2 - half, yy])[::-1]])).buffer(0)
        smooth = base.buffer(-14).buffer(14)                                                   # скруглённые углы, плавные бока
        ledge = smooth.union(_box(Wp / 2 - 138, 470, Wp / 2 + 138, 580)).buffer(-2).buffer(2)  # прямые стенки внизу и ступенька к волне (как на сломанном кадре)

        def wave_png(poly, name):
            im = np.zeros((Hp, Wp, 4), np.uint8)
            m = np.zeros((Hp, Wp), np.uint8)
            cv2.fillPoly(m, [np.round(np.array(poly.exterior.coords)).astype(np.int32)], 1)
            im[m > 0] = (73, 47, 32, 255)
            hole = poly.buffer(-34)
            cv2.fillPoly(im, [np.round(np.array(hole.exterior.coords)).astype(np.int32)], (225, 230, 235, 255))
            pth = os.path.join(td, name)
            Image.fromarray(im).save(pth)
            return pth
        pw, pl = wave_png(smooth, 'wave2.png'), wave_png(ledge, 'ledge.png')
        aw, al = analyse(pw, 50, 100, 4.0), analyse(pl, 50, 100, 4.0)
        cw, cl = aw['contour'], al['contour']
        check(f'волна со скруглённым низом: ступенек нет ({cw["steps"]}), наибольший отход ≤ 1,5 % ({cw["dev_pct"]} %)', cw['steps'] == 0 and cw['dev_pct'] <= DEV_MAX_FRAC * 100)
        check(f'волна со скруглённым низом: отказа нет ({refusal_reasons(aw)})', refusal_reasons(aw) == [])
        check(f'− контроль: та же волна со «ступенькой» внизу по бокам → отказ ({cl["steps"]} ступенек)', cl['steps'] > 0 and any('ступенька' in x for x in refusal_reasons(al)))
        check('− контроль: строгая сборка со ступенькой не пишет GLB и называет причину', (lambda rr: rr['статус'] == 'отказ' and not os.path.exists(os.path.join(td, 'l.glb')) and bool(rr['причина']))(build(pl, os.path.join(td, 'l.glb'), 50, 100, 4.0, strict=True)))
        wd = np.array(aw['outer'])
        rect_pts = np.vstack([np.column_stack([np.linspace(-25, 25, 60), np.full(60, -50.0)]), np.column_stack([np.full(120, 25.0), np.linspace(-50, 50, 120)]),
                              np.column_stack([np.linspace(25, -25, 60), np.full(60, 50.0)]), np.column_stack([np.full(120, -25.0), np.linspace(50, -50, 120)])])
        d_rect = max_dev(rect_pts, wd) / 50
        check(f'мера «наибольший отход»: прямоугольник по габариту от волны далеко ({d_rect * 100:.0f} % > 10 %), сама волна — близко (0)', d_rect > 0.1 and max_dev(wd, wd) == 0)
        # силуэт: узкая выемка у самого края вырезки (< 1 % ширины) не заклеивается рамкой кадра (совет 303; без поля вокруг вырезки выемка исчезала — излом боков)
        bay = np.zeros((600, 300, 4), np.uint8)
        bay[:, :, 3] = 255
        bay[280:290, 0:5, 3] = 0
        sb = silhouette(bay)
        check('силуэт: выемка 10×5 px у края вырезки остаётся выемкой (не заклеена краем кадра)', not sb[285, 1] and sb[285, 10] and sb[100, 1])
        # нет отверстия в раме → отказ с причиной; карточка спорит с фото по пропорции → отказ
        solid = np.zeros((600, 400, 4), np.uint8)
        solid[20:580, 20:380] = (90, 90, 90, 255)
        Image.fromarray(solid).save(os.path.join(td, 'solid.png'))
        rs = analyse(os.path.join(td, 'solid.png'), 40, 60, 3.0)
        check('рама без отверстия на фото → отказ «отверстие не найдено»', any('отверстие рамы на фото не найдено' in x for x in refusal_reasons(rs)))
        rc = analyse(pw, 100, 100, 4.0)
        check('карточка 100×100 при фото 1:2 → отказ «пропорция»', any('пропорция' in x for x in refusal_reasons(rc)))
        check('− контроль: верная карточка 50×100 — без отказа по пропорции', not any('пропорция' in x for x in refusal_reasons(aw)))
        fz = trimesh.load(build(pw, os.path.join(td, 'w2.glb'), 50, 100, 4.0) and os.path.join(td, 'w2.glb')).geometry['rama'].vertices[:, 2]
        check(f'рама: гладкая подушка — не меньше {PROFILE_LEVELS + 1} уровней по высоте у лица, без отдельных ступеней ({len(np.unique(np.round(fz, 5)))} уровней)', len(np.unique(np.round(fz, 5))) >= PROFILE_LEVELS + 2)
    # ширина рамы по месту: в талии рама узкая («нитка»), у краёв широкая — модель повторяет это, а не одну среднюю ширину; ± контроль: ровный отступ талию утолщает
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image
        from shapely.geometry import Polygon as _Poly, box as _box
        Wp, Hp = 300, 600
        yy = np.linspace(20, Hp - 20, 200)
        half = 95 + 45 * np.sin((yy - 20) / (Hp - 40) * 2 * math.pi + math.pi / 2)
        hh =half - (10 + 40 * (half - 50) / 90)                                              # ширина рамы: 10 px в талии … 50 px у краёв
        outer = _Poly(np.vstack([np.column_stack([Wp / 2 + half, yy]), np.column_stack([Wp / 2 - half, yy])[::-1]])).buffer(0)
        hole = _Poly(np.vstack([np.column_stack([Wp / 2 + hh, yy]), np.column_stack([Wp / 2 - hh, yy])[::-1]])).buffer(0).intersection(_box(0, 60, Wp, Hp - 60))      # сверху и снизу рама ≥ 40 px
        im = np.zeros((Hp, Wp, 4), np.uint8)
        m = np.zeros((Hp, Wp), np.uint8)
        cv2.fillPoly(m, [np.round(np.array(outer.exterior.coords)).astype(np.int32)], 1)
        im[m > 0] = (73, 47, 32, 255)
        cv2.fillPoly(im, [np.round(np.array(hole.exterior.coords)).astype(np.int32)], (225, 230, 235, 255))
        pv = os.path.join(td, 'var.png')
        Image.fromarray(im).save(pv)
        av = analyse(pv, 50, 100, 4.0)
        sc_cm = 50 / (outer.bounds[2] - outer.bounds[0])
        want_min = outer.exterior.distance(hole.exterior) * sc_cm
        ow, gw = _Poly(av['outer']).buffer(0), _Poly(av['glass']).buffer(0)
        got_min = ow.exterior.distance(gw.exterior)
        check(f'рама по месту: самое узкое место как на фото ({got_min:.2f} см при {want_min:.2f}, ±30 %), а не средняя ширина {av["frame_cm"]} см', abs(got_min - want_min) <= 0.3 * want_min and got_min < 0.6 * av['frame_cm'])
        check(f'− контроль: ровный отступ на среднюю ширину в талии был бы {av["frame_cm"]} см — шире фото в {av["frame_cm"] / want_min:.1f} раза', av['frame_cm'] > 1.5 * want_min)
    # скруглённый прямоугольник 60×120, углы R 15 см: «прямоугольник» по IoU (0,97), но углы — скруглены; ± контроль: острый и почти острый (R 1 %) остаются прямоугольником
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image

        def rr_png(name, r_px, w=300, h=600):
            im = np.zeros((h, w, 4), np.uint8)
            m = np.zeros((h, w), np.uint8)
            cv2.rectangle(m, (r_px, 0), (w - 1 - r_px, h - 1), 1, -1)
            cv2.rectangle(m, (0, r_px), (w - 1, h - 1 - r_px), 1, -1)
            for cx, cy in ((r_px, r_px), (w - 1 - r_px, r_px), (r_px, h - 1 - r_px), (w - 1 - r_px, h - 1 - r_px)):
                cv2.circle(m, (cx, cy), r_px, 1, -1)
            im[m > 0] = (70, 40, 20, 255)
            hole = np.zeros((h, w), np.uint8)
            cv2.rectangle(hole, (40, 40), (w - 41, h - 41), 1, -1)
            im[hole > 0] = (225, 230, 235, 255)
            pth = os.path.join(td, name)
            Image.fromarray(im).save(pth)
            return pth
        rr15, rr1, rr0 = analyse(rr_png('r15.png', 75), 60, 120, 3.0), analyse(rr_png('r1.png', 3), 60, 120, 3.0), analyse(rr_png('r0.png', 0), 60, 120, 3.0)
        po = np.array(rr15['outer'])
        from shapely.geometry import Point as _Pt, Polygon as _Pg
        corner_gap = _Pg(po).distance(_Pt(30, 60))                                                      # от угла габарита до контура
        check(f'скруглённый прямоугольник (R 15 см): форма «{rr15["outer_kind"]}», угол срезан на {corner_gap:.1f} см (ожидаем ≈ 6,2 = 15·(√2−1))', rr15['outer_kind'] == 'скруглённый прямоугольник' and abs(corner_gap - 6.2) < 1.2)
        check(f'− контроль: R 1 % (3 px из 300) и острый — прямоугольник ({rr1["outer_kind"]}, {rr0["outer_kind"]})', rr1['outer_kind'] == 'прямоугольник' and rr0['outer_kind'] == 'прямоугольник')
        check(f'скруглённый прямоугольник: мера радиуса ≈ 75 px ({corner_radius(np.asarray(Image.open(os.path.join(td, "r15.png")))[..., 3] > 0, (0, 0, 300, 600)):.0f})', abs(corner_radius(np.asarray(Image.open(os.path.join(td, "r15.png")))[..., 3] > 0, (0, 0, 300, 600)) - 75) < 8)
    # кайма вырезки (остаток светлого фона по контуру) — не рама: срезается, цвет и габарит берутся по раме; ± контроль: настоящая белая рама остаётся белой и целой
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image

        def halo_png(fr, name, glass=(225, 230, 235)):
            im = np.zeros((420, 320, 4), np.uint8)
            im[..., :3], im[..., 3] = (245, 243, 240), 255                # весь прямоугольник — светлая кайма 6 px
            im[6:-6, 6:-6, :3] = fr
            im[36:-36, 36:-36, :3] = glass
            pth = os.path.join(td, name)
            Image.fromarray(im).save(pth)
            return pth
        pw, pwhite = halo_png((177, 133, 96), 'wood.png'), halo_png((240, 240, 240), 'white.png')
        cw, cwhite = load_cutout(pw), load_cutout(pwhite)
        aw, awhite = analyse(pw, 32, 42, 3.0, 'натуральное дерево'), analyse(pwhite, 32, 42, 3.0, 'белый')
        check(f'кайма: у деревянной рамы срезана (вырезка {cw.shape[1]}×{cw.shape[0]}, было 320×420)', cw.shape[:2] == (408, 308))
        check(f'кайма: цвет рамы — дерево, а не белое ({aw["frame_rgb"]})', max(abs(a - b) for a, b in zip(aw['frame_rgb'], (177, 133, 96))) < 10)
        check(f'− контроль: белая рама не срезается (вырезка {cwhite.shape[1]}×{cwhite.shape[0]})', cwhite.shape[:2] == (420, 320))
        check(f'− контроль: белая рама остаётся белой ({awhite["frame_rgb"]})', min(awhite['frame_rgb']) >= 235)
        pg = halo_png((240, 240, 240), 'white-grey.png', glass=(150, 150, 150))
        check('− контроль: белая рама перед тёмно-серым стеклом (нет цветной рамы за каймой) не срезается', load_cutout(pg).shape[:2] == (420, 320))
    # выступающий декор вокруг простого отверстия: форма рамы — отверстие + ширина рамы, декор не берётся в контур; заметный декор — отказ «резная рама»; ± контроль: гладкое кольцо, волна с овальным стеклом
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image

        def ring_png(name, bumps, r_out=150, r_in=120, size=400):
            im = np.zeros((size, size, 4), np.uint8)
            c = size // 2
            cv2.circle(im, (c, c), r_out, (183, 154, 100, 255), -1)
            for k in range(4):
                ang = math.pi / 2 * k
                cv2.circle(im, (int(c + (r_out + bumps[0]) * math.cos(ang)), int(c + (r_out + bumps[0]) * math.sin(ang))), bumps[1], (183, 154, 100, 255), -1)
            cv2.circle(im, (c, c), r_in, (225, 230, 235, 255), -1)
            pth = os.path.join(td, name)
            Image.fromarray(im).save(pth)
            return pth
        pd = ring_png('decor.png', (10, 22))                        # 4 выступа: центр на 10 px за кольцом, радиус 22 → уходят за раму на ~32 px (8 % стороны)
        pp = ring_png('plain.png', (0, 1))                          # гладкое кольцо (контроль)
        ad, ap = analyse(pd, 60, 60, 3.0), analyse(pp, 60, 60, 3.0)
        gw = np.ptp(np.array(ad['glass'])[:, 0])
        check(f'декор: форма рамы по отверстию, а не по силуэту с выступами (внешняя «{ad["outer_kind"]}»)', ad['outer_kind'] == 'отверстие + рама')
        check(f'декор: стекло ≈ 0,8 рамы, как на фото 120/150 ({gw:.1f} см из 60, ±2)', abs(gw - 48) < 2)
        check(f'декор: выступы уходят за раму ({ad["decor_depth"] * 100:.1f} % стороны) → отказ «резная рама»', any('резная рама' in x for x in refusal_reasons(ad)))
        check(f'− контроль: гладкое кольцо — без отказа, внешняя «{ap["outer_kind"]}»', refusal_reasons(ap) == [] and ap['decor_share'] == 0 and ap['outer_kind'] in ('эллипс', 'стадион'))      # квадратный круг: эллипс и стадион совпадают
        # волна с овальным стеклом: рама «отверстие + ширина» вылезла бы за настоящий контур — правило не берётся
        Wp, Hp = 300, 600
        yy = np.linspace(20, Hp - 20, 200)
        half = 95 + 45 * np.sin((yy - 20) / (Hp - 40) * 2 * math.pi + math.pi / 2)
        im = np.zeros((Hp, Wp, 4), np.uint8)
        cv2.fillPoly(im, [np.round(np.vstack([np.column_stack([Wp / 2 + half, yy]), np.column_stack([Wp / 2 - half, yy])[::-1]])).astype(np.int32)], (73, 47, 32, 255))
        cv2.ellipse(im, (Wp // 2, Hp // 2), (50, 220), 0, 0, 360, (225, 230, 235, 255), -1)
        pv = os.path.join(td, 'wave-oval.png')
        Image.fromarray(im).save(pv)
        av = analyse(pv, 50, 100, 4.0)
        check(f'− контроль: волна с овальным стеклом остаётся «{av["outer_kind"]}» (декора нет: {av["decor_share"]})', av['outer_kind'] == 'свободный' and av['decor_share'] == 0)
    # приёмка 305: (1) срез каймы не съедает тонкую светлую раму; (2) цвет рамы с фото сверяется с цветом карточки; (3) ажурная рама (просветы > 5 % силуэта) — отказ
    with tempfile.TemporaryDirectory() as td:
        from PIL import Image

        def frame_png(name, fr, glass, fw=8, kant=None, w=320, h=420):
            im = np.zeros((h, w, 4), np.uint8)
            im[..., 3] = 255
            im[..., :3] = fr
            if kant:                                                  # кант у стекла
                im[fw:-fw, fw:-fw, :3] = kant
                im[fw + 2:-fw - 2, fw + 2:-fw - 2, :3] = glass
            else:
                im[fw:-fw, fw:-fw, :3] = glass
            pth = os.path.join(td, name)
            Image.fromarray(im).save(pth)
            return pth
        pwh = frame_png('thin-white.png', (240, 240, 240), (100, 100, 100))             # белая рама 2,5 % стороны, тёмное стекло: «слой за ней — цвет», срез съел бы её целиком
        a1, a2 = analyse(pwh, 32, 42, 3.0, 'белый'), analyse(pwh, 32, 42, 3.0, '')
        check(f'тонкая белая рама, карточка «белый»: не срезана (halo_px {a1["halo_px"]}), рама белая {a1["frame_rgb"]}, отказа нет', a1['halo_px'] == 0 and min(a1['frame_rgb']) >= 235 and refusal_reasons(a1) == [])
        check(f'тонкая белая рама без цвета карточки: срез не помог (отверстие не найдено) — возврат к целой вырезке (halo_px {a2["halo_px"]}, рама {a2["frame_rgb"]})', a2['halo_px'] == 0 and min(a2['frame_rgb']) >= 235)
        pk = frame_png('white-kant.png', (240, 240, 240), (225, 230, 235), fw=10, kant=(200, 160, 60))      # белая рама с золотым кантом у стекла
        ak, ak2 = analyse(pk, 32, 42, 3.0, 'белый, золотой'), analyse(pk, 32, 42, 3.0, 'натуральное дерево')
        check(f'белая рама с золотым кантом, карточка «белый»: не срезана (halo_px {ak["halo_px"]}, рама {ak["frame_rgb"]})', ak['halo_px'] == 0 and min(ak['frame_rgb']) >= 200)
        check(f'− контроль: та же вырезка, карточка — дерево: срез пробуется, но после него отверстия нет — вырезка цела, в замечаниях причина ({ak2["halo_px"]} px; {ak2["notes"]})', ak2['halo_px'] == 0 and any('не срезана' in n for n in ak2['notes']))
        imh = np.zeros((420, 320, 4), np.uint8)
        imh[..., 3], imh[..., :3] = 255, (245, 243, 240)                 # кайма 6 px вокруг деревянной рамы 30 px
        imh[6:-6, 6:-6, :3] = (177, 133, 96)
        imh[36:-36, 36:-36, :3] = (225, 230, 235)
        Image.fromarray(imh).save(os.path.join(td, 'wood-halo.png'))
        ah = analyse(os.path.join(td, 'wood-halo.png'), 32, 42, 3.0, 'натуральное дерево')
        check(f'− контроль: деревянная рама с каймой, карточка «Натуральное дерево» — режется как раньше, в журнале {ah["halo_px"]} px, цвет {ah["frame_rgb"]}', ah['halo_px'] >= 5 and max(abs(a - b) for a, b in zip(ah['frame_rgb'], (177, 133, 96))) < 10)
        imw = np.zeros((420, 320, 4), np.uint8)                         # светлое дерево (238,208,175) с каймой 7 px: яркость за каймой падает всего на ~20, цветность растёт
        imw[..., 3], imw[..., :3] = 255, (243, 242, 240)
        imw[7:-7, 7:-7, :3] = (238, 208, 175)
        imw[37:-37, 37:-37, :3] = (225, 230, 235)
        Image.fromarray(imw).save(os.path.join(td, 'light-wood.png'))
        aw1, aw2 = analyse(os.path.join(td, 'light-wood.png'), 32, 42, 3.0, 'натуральное дерево'), analyse(os.path.join(td, 'light-wood.png'), 32, 42, 3.0, 'белый')
        check(f'светлое дерево с белой каймой, карточка «дерево»: кайма срезана ({aw1["halo_px"]} px), рама {aw1["frame_rgb"]}, без отказа по цвету', aw1['halo_px'] >= 6 and aw1['frame_rgb'][0] > aw1['frame_rgb'][2] + 40 and not aw1['color_conflict'])
        check('− контроль: та же вырезка, карточка «белый» — кайма не режется', aw2['halo_px'] == 0)
        # сверка цвета рамы с карточкой
        pwood = frame_png('wood.png', (177, 133, 96), (225, 230, 235), fw=30)
        pwhite30 = frame_png('white30.png', (243, 242, 240), (225, 230, 235), fw=30)
        c_bad, c_ok1, c_ok2, c_none = analyse(pwhite30, 32, 42, 3.0, 'древесный'), analyse(pwhite30, 32, 42, 3.0, 'белый'), analyse(pwood, 32, 42, 3.0, 'древесный'), analyse(pwhite30, 32, 42, 3.0, '')
        check(f'цвет: рама по фото белая, карточка «Древесный» → отказ «разошлись»', bool(c_bad['color_conflict']) and any('разошлись' in x for x in refusal_reasons(c_bad)))
        check('− контроль: белая рама при карточке «белый» / без цвета — без отказа по цвету', not c_ok1['color_conflict'] and not c_none['color_conflict'])
        check('− контроль: деревянная рама при карточке «древесный» — без отказа по цвету', not c_ok2['color_conflict'])
        check('цвет: тёмная рама при карточке «белый» → отказ; золото чёрным не бывает (приёмка 60 п.2: «белый, золотой» и тёмная рама — тоже отказ)', bool(frame_color_conflict((40, 40, 40), 'белый')) and bool(frame_color_conflict((40, 40, 40), 'белый, золотой')) and not frame_color_conflict((200, 170, 90), 'золотой'))
        check('цвет рамы из карточки — только поле «Цвет рамы»; «Цвет», «Цвет основной», название — цвет товара, не рамы', card_color_text({'Цвет рамы': 'Натуральное дерево', 'Цвет': 'Белый'}) == 'натуральное дерево' and card_color_text({'Цвет': 'Чёрный', 'Цвет основной': 'Чёрный', 'Цвет стекла': 'Чёрный'}) == '' and card_color_text({}) == '')
        # приёмка 58 п.2: «Цвет» и «Цвет стекла» чёрные, рама белая, «Цвет рамы» нет — не отказ по цвету; с явным «Цвет рамы» чёрный — отказ
        pb = frame_png('white-black-card.png', (243, 242, 240), (225, 230, 235), fw=30)
        ab = analyse(pb, 32, 42, 3.0, card_color_text({'Цвет': 'Чёрный', 'Цвет стекла': 'Чёрный'}))
        check('карточка: «Цвет» и «Цвет стекла» чёрные, «Цвет рамы» нет, рама белая — отказа по цвету нет', not ab['color_conflict'] and not any('разошлись' in x for x in refusal_reasons(ab)))
        check('− контроль: явный «Цвет рамы»=Чёрный при белой раме по фото — отказ «разошлись»', bool(analyse(pb, 32, 42, 3.0, card_color_text({'Цвет рамы': 'Чёрный'}))['color_conflict']))
        check('сверка с каждым названным цветом: «белый/золото» и чёрная рама по фото — отказ; белая или золотая — нет; неузнанный цвет — нет',
              not frame_color_conflict((243, 242, 240), 'белый/золото') and bool(frame_color_conflict((40, 40, 40), 'золото')) and bool(frame_color_conflict((40, 40, 40), 'белый/серебро'))
              and bool(frame_color_conflict((20, 20, 20), 'белый/золото')) and not frame_color_conflict((20, 20, 20), 'белый/черный') and not frame_color_conflict((20, 20, 20), 'золото/венге')
              and bool(frame_color_conflict((243, 242, 240), 'золото/черный')) and not frame_color_conflict((243, 242, 240), 'сиреневый') and not frame_color_conflict((243, 242, 240), 'белый, сиреневый'))
        # приёмка 58 п.1: цвет рамы в карточке пустой, по краю белая рама 1 см с золотым кантом — не срезаем, отказ «рама спорная»; контроль: с «белый» — не режется и не отказ, с «золотой» — режется
        pk2 = frame_png('white-kant2.png', (240, 240, 240), (225, 230, 235), fw=10, kant=(200, 160, 60))
        ae, aw_, ag_ = analyse(pk2, 32, 42, 3.0, ''), analyse(pk2, 32, 42, 3.0, 'белый'), analyse(pk2, 32, 42, 3.0, 'золото')
        check(f'цвет рамы неизвестен, белая рама 10 px с золотым кантом: не срезана (halo_px {ae["halo_px"]}), отказ «рама спорная»', ae['halo_px'] == 0 and ae['frame_disputed'] > 0 and any('спорная' in x for x in refusal_reasons(ae)))
        check('− контроль: «Цвет рамы»=белый — не режется, без отказа «спорная»', aw_['halo_px'] == 0 and not any('спорная' in x for x in refusal_reasons(aw_)))
        # приёмка 60 п.1: светлый край с оттенком (кремовый 10 px) перед рамой дуб/латунь — может быть и каймой, и рамой: не режем, отказ «рама спорная»; ± контроль: нейтральная белая кайма режется
        for nm, fr in (('oak', (220, 190, 140)), ('brass', (200, 170, 90))):
            imc = np.zeros((420, 320, 4), np.uint8)
            imc[..., 3], imc[..., :3] = 255, (245, 238, 225)
            imc[10:-10, 10:-10, :3] = fr
            imc[40:-40, 40:-40, :3] = (225, 230, 235)
            Image.fromarray(imc).save(os.path.join(td, f'cream-{nm}.png'))
            for col in ('дуб', 'латунь'):
                acr = analyse(os.path.join(td, f'cream-{nm}.png'), 32, 42, 3.0, col)
                check(f'кремовый край 10 px, рама {nm}, карточка «{col}»: не срезан (halo_px {acr["halo_px"]}), отказ «рама спорная» ({acr["frame_disputed"]} px)', acr['halo_px'] == 0 and acr['frame_disputed'] > 0 and any('спорная' in x for x in refusal_reasons(acr)))
        check('− контроль: нейтральная белая кайма (245,243,240) перед деревом, карточка «дерево» — режется, не спорная', ah['halo_px'] >= 5 and not ah['frame_disputed'])
        ac_ = analyse(os.path.join(td, 'wood-halo.png'), 32, 42, 3.0, '')
        check(f'цвет рамы неизвестен, у деревянной рамы белая кайма: срез не делаем, отказ «рама спорная» (halo {ac_["frame_disputed"]} px)', ac_['halo_px'] == 0 and any('спорная' in x for x in refusal_reasons(ac_)))
        an_ = analyse(frame_png('plain.png', (120, 90, 60), (225, 230, 235), fw=30), 32, 42, 3.0, '')
        check('− контроль: цвет рамы неизвестен, но светлого слоя по краю нет — без отказа «спорная»', an_['frame_disputed'] == 0 and not any('спорная' in x for x in refusal_reasons(an_)))
        # ажурная рама: просветы внутри рамы > 5 % силуэта — отказ; ± контроль: два малых просвета (арка ~2 %) проходят
        def ring_gaps(name, n_gaps, rg):
            im = np.zeros((400, 400, 4), np.uint8)
            cv2.circle(im, (200, 200), 190, (183, 154, 100, 255), -1)
            cv2.circle(im, (200, 200), 100, (225, 230, 235, 255), -1)
            for k in range(n_gaps):
                ang = 2 * math.pi * k / n_gaps
                cv2.circle(im, (int(200 + 145 * math.cos(ang)), int(200 + 145 * math.sin(ang))), rg, (0, 0, 0, 0), -1)
            pth = os.path.join(td, name)
            Image.fromarray(im).save(pth)
            return pth
        ag, ac = analyse(ring_gaps('rays.png', 12, 15), 60, 60, 3.0), analyse(ring_gaps('arch.png', 2, 9), 60, 60, 3.0)
        check(f'просветы: 12 дыр в раме ({ag["gap_share"] * 100:.1f} % силуэта) → отказ «ажурная»', ag['gap_share'] > GAP_REFUSE and any('просветы' in x for x in refusal_reasons(ag)))
        check(f'− контроль: две малые дыры ({ac["gap_share"] * 100:.1f} % силуэта) — без отказа', ac['gap_share'] < GAP_REFUSE and not any('просветы' in x for x in refusal_reasons(ac)))
    print('ИТОГ', sum(ok), 'из', len(ok))
    return all(ok)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('args', nargs='*')
    ap.add_argument('--w', type=float)
    ap.add_argument('--h', type=float)
    ap.add_argument('--depth', type=float, default=3.0)
    ap.add_argument('--metal', action='store_true')
    ap.add_argument('--batch', action='store_true')
    ap.add_argument('--role', default='зеркало')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest() else 1)
    if a.batch:
        print(json.dumps(batch(a.args[0], a.args[1], a.args[2], a.role), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(build(a.args[0], a.args[1], a.w, a.h, a.depth, a.metal), ensure_ascii=False))
