#!/usr/bin/env python3
"""Качество листа: «по этой картинке можно начертить план?» — программой, без нейросети, $0 (T-хвост-28.11/качество-листа, Fable otvet-72).

Плохой лист (ред.3, слова владельца: «хороший — если линии чёткие; плохой — если это фотография или линии не особо чёткие»): размыто, штрих тонкий, знаки мелкие,
фото бумаги, не чертёж (фото/рендер), повёрнут, под углом. Нет подписей, мебель, несколько планов, лист мелкий по размеру, обрезан — справка, листа плохим не делают. Это НЕ «нейросеть ошиблась» (вторая мерка — счёт полезности, п.6 otvet-72).
Ответ — не балл, а флаги с причиной словами и числом. «Плохой» = любой ЖЁСТКИЙ флаг или два МЯГКИХ. Пороги — rules/kachestvo-lista.json (у каждого «откуда»).
Ред.5 (29.11, слово владельца TG 2194/2199: «отличать фото от не фото; фото — плохой план»; ответ советника 95): новый жёсткий флаг `photo` по признаку «доля ровного/белого фона»
(photo_features: top1 + white_share < 0,30); photo_bg — справка; perspective и small_text — снова мягкие; blur/blur_strong меряются в точках разбора (edge_w); главная причина — not_drawing → photo → ….
Ред.6 (29.11): flat_scan — ровный светлый фон с чёрными чернилами не «фото». Ред.7 (30.11, слово владельца TG 2742, T-20261130-foto-cvetnoj-plan): drawn_fill — цветной нарисованный план с градиентной заливкой
(насыщенный цвет + осевые прямые axis_edge + без перспективы + резкие края) не «фото»; снимок с цветным оттенком, повёрнутый или объёмный (картинка дома) остаётся «фото».

  python kachestvo_lista.py features <картинка>             → признаки и вердикт одного листа
  python kachestvo_lista.py run <index.csv> <out.tsv> [--zamorozheno <папка>] [--podpisi <tsv: лист, подписей>]  → таблица по всем листам индекса (только чтение картинок);
      --podpisi — число подписей, найденных читателем подписей (где лист уже прочитан): ноль подписей = точный флаг «нет цифр», иначе грубая оценка по числу знаков
  python kachestvo_lista.py dopisat <index.csv> <kachestvo.tsv> [--zamorozheno <папка>]  → только НОВЫЕ листы (нет в таблице по «лист») дописать в конец;
      старые строки не трогает, пишет атомарно (временный файл рядом + os.replace), второй запуск подряд — 0 новых; index.csv только читает

Оценщик доворота — готовый tools/floorplan/cleanup.main_angle (второй не пишем); «перспектива» — cleanup.perspective.
Заморозка (п.7 otvet-72): лист из списков исключения в выборку для глаза/владельцу не попадает (`pick_sample` бросает ValueError)."""
import csv
import hashlib
import importlib.util
import json
import os
import re
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(HERE, '..', '..', 'ops'))
sys.path.append(HERE)      # ne_plan.py рядом (T-try-ne-plan): kachestvo_lista бывает загружен по пути, без etazhi в sys.path
try:
    from run_card import carded  # noqa: E402  (П1.161 шаг 5: карточка прогона RUN.json в папке выходной таблицы; сбой карточки прогон не валит)
except ImportError as _rc_err:  # файл скопирован плоско, без tools/ops: нет модуля → прогон идёт без карточки
    print('kachestvo_lista: карточка прогона недоступна (%s) — прогон идёт без неё' % _rc_err, file=sys.stderr)

    def carded(run_dir, task=None, intermediate=None):
        return lambda fn: fn
RULES_PATH = os.path.join(HERE, 'rules', 'kachestvo-lista.json')
CLEANUP_PATH = os.path.join(HERE, '..', 'cleanup.py')
MAX_SIDE = 2400          # картинки крупнее сжимаем для скорости; «мелко» считаем в точках исходника (делим на масштаб)

_cleanup = None


def cleanup():
    """готовый оценщик доворота из tools/floorplan/cleanup.py (подгружаем по пути — пакетов tools/ нет в sys.path у CI-скрипта)"""
    global _cleanup
    if _cleanup is None:
        spec = importlib.util.spec_from_file_location('fp_cleanup_kl', CLEANUP_PATH)
        _cleanup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_cleanup)
    return _cleanup


def load_rules(path=None):
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


# ───────────────────────── признаки ─────────────────────────

def _runs(mask1d, gap):
    """самый длинный непрерывный участок True (дыры ≤ gap склеиваем) → длина"""
    best = cur = hole = 0
    for v in mask1d:
        if v:
            cur += hole + 1 if cur else 1
            hole = 0
            best = max(best, cur)
        elif cur:
            hole += 1
            if hole > gap:
                cur = hole = 0
    return best


def strip_dark_bars(bgr, cfg):
    """Срезает сплошные ЧЁРНЫЕ полосы по краям кадра (поля скриншота телефона, чёрная рамка): это не чертёж, но считались толстыми чернилами
    («обрезан», «чернила вне главного», «два плана» — разбор снятых листов 28.11: kazan-13752938, kazan-7852938). Полоса — строки/столбцы,
    где ≥ cfg.share пикселей темнее cfg.dark (чистый чёрный), толщиной ≥ cfg.min_frac стороны (стена листа тоньше и не чисто чёрная).
    → (картинка без полос, [сверху, снизу, слева, справа] в точках)"""
    if not cfg or not cfg.get('enabled', True):
        return bgr, [0, 0, 0, 0]
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    cut = []
    for axis in (1, 0):                        # сперва строки (верх/низ), потом столбцы (лево/право)
        dark = (g < cfg['dark']).mean(axis=axis) >= cfg['share']
        n = len(dark)
        a = 0
        while a < n and dark[a] and a < cfg['max_frac'] * n:
            a += 1
        b = 0
        while b < n and dark[n - 1 - b] and b < cfg['max_frac'] * n:
            b += 1
        if a < max(6, cfg['min_frac'] * n):
            a = 0
        if b < max(6, cfg['min_frac'] * n):
            b = 0
        cut += [a, b]
        if axis == 1:
            g = g[a:n - b, :]
            bgr = bgr[a:n - b, :]
        else:
            bgr = bgr[:, a:n - b]
    return np.ascontiguousarray(bgr), cut


def bg_median(gray):
    """медиана яркости листа 0…1 — «яркость фона» (фон — большая часть листа: бумага или чёрное поле инверсного листа)"""
    return float(np.median(gray)) / 255.0


PHOTO_MIN_BG_PX = 1000     # фона (вдали от чернил) меньше этого — признак «фото» не считается, флага нет
FLAT_BAND = 20             # ред.6: ровность фона = доля пикселей фона в пределах ±20 уровней серого от медианы фона (определение меры; порог — в rules.flags.photo.flat_scan)
FLAT_INK_PCT = 10          # ред.6: «чёрность» чернил = 10-й перцентиль серого в чернилах (определение меры)
FLAT_MIN_INK_PX = 200      # ред.6: чернил меньше этого — контраст не считается (None)


def photo_features(gray, bg0):
    """Признак «фото» (ред.5, ответ советника 95): у цифрового плана фон — один ровный цвет (чаще чисто белый), у фото бумаги — «каша» из десятков оттенков и до чисто белого не доходит.
    Фон = пиксели дальше 3 точек от чернил (расширение 7×7); по их гистограмме серого (256 корзин): top1 — доля главного оттенка, white_share — доля ≥ 245;
    photo_score = top1 + white_share (цифровой план 0,4…1,0; фото 0,02…0,17). gray — серый после сжатия и среза чёрных полей, bg0 — закрытие gray без сглаживания.
    → {top1, white_share, photo_score}; фона < PHOTO_MIN_BG_PX точек → все три None."""
    gf = gray.astype(np.float32)
    bgf = bg0.astype(np.float32)
    ink = (bgf - gf) > np.maximum(40.0, 0.25 * bgf)
    near_ink = cv2.dilate(ink.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    vals = gray[~near_ink]
    if vals.size <= PHOTO_MIN_BG_PX:
        return {'top1': None, 'white_share': None, 'photo_score': None, 'flat_share': None, 'bg_level': None, 'ink_contrast': None}
    hist = np.bincount(vals.ravel(), minlength=256).astype(np.float64)
    top1 = float(hist.max() / hist.sum())
    white = float((vals >= 245).mean())
    # ред.6 (фон): ровный ли фон и контрастны ли чернила — чтобы чистый скан на кремовом/цветном фоне не называть фото (доля белого у него мала из-за шума JPEG)
    med = float(np.median(vals))
    flat = float((np.abs(vals.astype(np.float32) - med) <= FLAT_BAND).mean())
    inkv = gray[ink]
    contrast = med - float(np.percentile(inkv, FLAT_INK_PCT)) if inkv.size >= FLAT_MIN_INK_PX else None
    return {'top1': round(top1, 4), 'white_share': round(white, 4), 'photo_score': round(top1 + white, 4),
            'flat_share': round(flat, 4), 'bg_level': round(med, 1), 'ink_contrast': round(contrast, 1) if contrast is not None else None}


AXIS_SIDE = 1200           # ред.7: ось-мера считается на листе, сжатом до этой длинной стороны (определение меры)
AXIS_EDGE_MAG = 80.0       # ред.7: «сильный перепад» = модуль Собеля 3×3 (без деления на 8) больше этого — ступень ≈ 20 уровней серого
AXIS_LINE_FRAC = 0.03      # ред.7: «длинная прямая» = отрезок не короче 3 % длинной стороны (не меньше 15 точек)
AXIS_MIN_EDGE_PX = 200     # ред.7: сильных перепадов меньше этого — доля осей не считается (None)


def axis_edge(gray):
    """ред.7 (T-20261130-foto-cvetnoj-plan): доля сильных перепадов яркости, лежащих на ДЛИННЫХ горизонтальных/вертикальных прямых (открытие 1×L и L×1 по карте перепадов).
    Нарисованный на компьютере план (стены, границы заливки) — прямые вдоль осей: 0,76…0,80 на золотых планах застройщика; у фото — «снято под углом», сцена объёмная, края неровные:
    у картинок домов 0,09…0,13, у фото бумаги с цветным оттенком ≤ 0,50. → число 0…1; сильных перепадов < AXIS_MIN_EDGE_PX — None."""
    h, w = gray.shape[:2]
    sc = min(1.0, AXIS_SIDE / float(max(h, w)))
    g = cv2.resize(gray, (max(8, int(w * sc)), max(8, int(h * sc))), interpolation=cv2.INTER_AREA) if sc < 1.0 else gray
    gf = g.astype(np.float32)
    ex = cv2.Sobel(gf, cv2.CV_32F, 1, 0, ksize=3)
    ey = cv2.Sobel(gf, cv2.CV_32F, 0, 1, ksize=3)
    ed = (np.sqrt(ex * ex + ey * ey) > AXIS_EDGE_MAG).astype(np.uint8)
    ne = int(ed.sum())
    if ne < AXIS_MIN_EDGE_PX:
        return None
    ln = max(15, int(AXIS_LINE_FRAC * max(g.shape)))
    hz = cv2.morphologyEx(ed, cv2.MORPH_OPEN, np.ones((1, ln), np.uint8))
    vt = cv2.morphologyEx(ed, cv2.MORPH_OPEN, np.ones((ln, 1), np.uint8))
    return round(float(((hz > 0) | (vt > 0)).sum()) / ne, 4)


def drawn_fill(f, r):
    """ред.7: нарисованный на компьютере ЦВЕТНОЙ план с градиентной заливкой — не «фото», даже если ровного цвета и белого фона почти нет (заливка с переливом даёт сотни оттенков).
    Все четыре числа посчитаны и не хуже порогов rules.flags.photo.drawn_fill: (1) насыщенного цвета на листе не меньше min_sat_share (заливка, а не серая бумага),
    (2) прямых осевых границ не меньше min_axis_edge (план, а не сцена), (3) перспективы меньше max_persp, (4) переход чернил не шире max_edge_w (резкие края цифрового рисунка).
    Выключено (enabled=false) или число не посчитано — False (тогда решает только photo_score)."""
    c = r['photo'].get('drawn_fill') or {}
    if not c.get('enabled'):
        return False
    if f.get('sat_share') is None or f.get('axis_edge') is None or f.get('persp') is None or not f.get('edge_w'):
        return False
    return (f['sat_share'] >= c['min_sat_share'] and f['axis_edge'] >= c['min_axis_edge']
            and f['persp'] < c['max_persp'] and f['edge_w'] <= c['max_edge_w'])


def flat_scan(f, r):
    """ред.6: лист с ровным светлым фоном и чёрными чернилами — чистый скан или цифровой план, а не фото, даже если доля белого мала (кремовый/цветной фон + шум JPEG).
    Все три числа посчитаны и не хуже порогов rules.flags.photo.flat_scan; выключено (enabled=false) или число не посчитано — False (тогда решает только photo_score)."""
    c = r['photo'].get('flat_scan') or {}
    if not c.get('enabled'):
        return False
    if f.get('flat_share') is None or f.get('bg_level') is None or f.get('ink_contrast') is None:
        return False
    return f['flat_share'] >= c['min_flat_share'] and f['bg_level'] >= c['min_bg_level'] and f['ink_contrast'] >= c['min_ink_contrast']


def features(bgr, strip=None, invert_below=None):
    """→ dict признаков листа (числа). bgr — картинка как есть (uint8, 3 канала). strip — настройки среза чёрных полей (rules.border_strip); None — не срезать.
    invert_below — порог яркости фона (rules.flags.inverse.max_bg_median): если задан и фон листа темнее — лист ОБРАЩАЕТСЯ (255 − x) до расчёта чернил;
    None (по умолчанию) — лист не трогаем (обращение за флагом rules.invert_sheet.enabled, по умолчанию выкл). Признак `bg_median` считается всегда, по листу как есть."""
    h0, w0 = bgr.shape[:2]
    s = min(1.0, MAX_SIDE / float(max(h0, w0)))
    if s < 1.0:
        bgr = cv2.resize(bgr, (int(round(w0 * s)), int(round(h0 * s))), interpolation=cv2.INTER_AREA)
    bgr0 = bgr
    bgr, bars = strip_dark_bars(bgr, strip)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    bgm = bg_median(gray)               # после среза чёрных полей скриншота: поля светлого листа не делают его «инверсным»
    inverted = invert_below is not None and bgm < invert_below
    if inverted:                        # тёмный фон — сам лист, а не поля: обращаем ЦЕЛИКОМ (без среза «чёрных полей» — после обращения они белые)
        bgr, bars = np.ascontiguousarray(255 - bgr0), [0, 0, 0, 0]
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    long_, short_ = max(h, w), min(h, w)
    f = {'w': w0, 'h': h0, 'short_side': min(w0, h0), 'scale': round(s, 4), 'bars_px': [int(round(x / s)) for x in bars],
         'bg_median': round(bgm, 4), 'inverted': bool(inverted)}

    # фон: закрытие по большому ядру убирает тёмные чернила, остаётся «бумага» с её тенями
    k = max(15, int(0.03 * long_)) | 1
    bg0 = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))      # закрытие без сглаживания — для признака «фото» (ред.5)
    bg = cv2.GaussianBlur(bg0, (0, 0), k / 2.0).astype(np.float32)
    diff = bg - gray.astype(np.float32)
    ink = (diff > np.maximum(40.0, 0.25 * bg)).astype(np.uint8)
    n_ink = int(ink.sum())
    f['ink_share'] = round(n_ink / float(h * w), 4)
    f.update(photo_features(gray, bg0))
    f['axis_edge'] = axis_edge(gray)     # ред.7: доля осевых прямых — нужна исключению drawn_fill

    # неровный фон (фото бумаги, а не скан): разброс «бумаги» по листу, p95−p5 к медиане; тот же фон — оттенок
    small = cv2.resize(bg, (64, max(8, int(64.0 * h / w))), interpolation=cv2.INTER_AREA)
    p5, p50, p95 = np.percentile(small, [5, 50, 95])
    f['bg_range'] = round(float((p95 - p5) / max(p50, 1.0)), 4)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    paper = (ink == 0) & (np.abs(gray.astype(np.float32) - bg) < 12) & (bg > 150)
    f['paper_sat'] = round(float(hsv[..., 1][paper].mean()) if paper.sum() > 100 else 0.0, 2)

    # знаки: мелкие связные пятна чернил = текст/цифры; медиана их высоты (в точках исходника)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    bw, bh, ar = st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT], st[1:, cv2.CC_STAT_AREA]
    glyph = (bh >= 3) & (bh <= 0.04 * long_) & (bw <= 3.0 * bh) & (ar >= 5) & (bw >= 1)
    f['n_glyphs'] = int(glyph.sum())
    f['glyph_h'] = round(float(np.median(bh[glyph])) / s, 2) if glyph.sum() >= 5 else 0.0

    # толщина штриха (стены): расстояние до фона по гребню у крупных пятен, ×2 → толщина в точках исходника
    dt = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
    big_ids = np.where(ar >= 0.002 * h * w)[0] + 1
    if len(big_ids):
        big = np.isin(lab, big_ids)
        ridge = (dt == cv2.dilate(dt, np.ones((3, 3), np.uint8))) & (dt >= 1.0) & big
        f['stroke'] = round(float(2.0 * np.median(dt[ridge])) / s, 2) if ridge.sum() > 20 else 0.0
    else:
        f['stroke'] = 0.0

    # резкость по краям чернил: ширина перехода = контраст / крутизна (90-й перцентиль) на кромке чернил
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    g = np.hypot(gx, gy)
    band = cv2.dilate(cv2.morphologyEx(ink, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)), np.ones((3, 3), np.uint8)) > 0
    # ширина перехода в каждом окне 7×7 на кромке чернил = перепад яркости окна / крутизна в нём; берём окна с перепадом ≥ 60 (резкий край любого контраста
    # даёт ≈ 2 точки; бледные тонкие линии и сетка листа в счёт не идут — их перепад мал), медиана по окнам
    k7 = np.ones((7, 7), np.uint8)
    gf = gray.astype(np.float32)
    rng7 = cv2.dilate(gf, k7) - cv2.erode(gf, k7)
    gmax = cv2.dilate(g, k7)
    sel = band & (rng7 >= 60.0)
    if sel.sum() > 200:
        f['edge_w'] = round(float(np.median(rng7[sel] / np.maximum(gmax[sel], 1.0))), 3)
        f['edge_w_px'] = round(f['edge_w'] / s, 3)
        f['blur_ratio'] = round(f['edge_w_px'] / max(f['stroke'], 1.0), 3)
    else:
        f['edge_w'] = f['edge_w_px'] = f['blur_ratio'] = 0.0

    # косо: готовый оценщик доворота; перспектива — готовая оценка схождения линий
    cl = cleanup()
    try:
        th, info = cl.main_angle(gray)
        f['skew_deg'] = round(abs(float(th)), 2) if th is not None else None
        f['skew_why'] = info.get('reason', '') if th is None else ''
    except Exception as e:  # оценщик упал — признак пуст, лист не падает
        f['skew_deg'], f['skew_why'] = None, 'сбой оценщика: %s' % type(e).__name__
    try:
        pers, pinfo = cl.perspective(gray)
        f['persp'] = float(pinfo.get('worst', 0.0))
    except Exception:
        f['persp'] = 0.0

    # обрезано: чернила на кромке кадра — самый длинный непрерывный участок (дыры ≤ 2 % стороны) в доле стороны, по четырём сторонам
    # в счёт идут только ТОЛСТЫЕ чернила (толще половины штриха стены, не тоньше 3 точек): тонкая рамка страницы и сетка у кромки обрезкой не считаются
    kt = max(3, int(round(0.5 * f['stroke'] * s)))
    ink_t = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kt, kt)))
    bd = max(2, int(0.004 * short_))
    sides = (ink_t[:bd, :].max(axis=0), ink_t[-bd:, :].max(axis=0), ink_t[:, :bd].max(axis=1), ink_t[:, -bd:].max(axis=1))
    runs = [_runs(sd, int(0.02 * len(sd))) / float(len(sd)) for sd in sides]
    f['edge_run'] = round(max(runs), 3)
    f['edge_runs'] = [round(x, 3) for x in runs]
    ys, xs = np.where(cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0)
    if len(xs) > 50:
        x0, x1 = np.percentile(xs, [0.5, 99.5])
        y0, y1 = np.percentile(ys, [0.5, 99.5])
        f['margin'] = round(float(min(x0 / w, (w - 1 - x1) / w, y0 / h, (h - 1 - y1) / h)), 4)
    else:
        f['margin'] = 0.0

    # не один план: после раздутия чернил — отдельные крупные куски; доля чернил вне главного
    kd = max(5, int(0.03 * long_)) | 1
    blob = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kd, kd)))
    nb, lb, sb, _ = cv2.connectedComponentsWithStats(blob, connectivity=8)
    if nb > 1:
        ink_in = np.bincount(lb[ink > 0].ravel(), minlength=nb)[1:]
        order = np.argsort(-ink_in)
        tot = max(int(ink_in.sum()), 1)
        f['main_share'] = round(float(ink_in[order[0]]) / tot, 3)
        f['second_share'] = round(float(ink_in[order[1]]) / tot, 3) if nb > 2 else 0.0
        bigs = 0
        for i in order[:6]:
            if ink_in[i] >= 0.2 * ink_in[order[0]] and sb[i + 1, cv2.CC_STAT_AREA] >= 0.03 * h * w:
                bigs += 1
        f['n_big'] = bigs
    else:
        f['main_share'], f['second_share'], f['n_big'] = 1.0, 0.0, 0

    # не чертёж (3D/рендер): цвет, тон, текстура вдали от чернил
    f['sat_share'] = round(float(((hsv[..., 1] > 60) & (hsv[..., 2] > 60)).mean()), 4)
    far = cv2.dilate(ink, np.ones((9, 9), np.uint8)) == 0
    mu = cv2.blur(gray.astype(np.float32), (5, 5))
    sd = np.sqrt(np.maximum(cv2.blur(gray.astype(np.float32) ** 2, (5, 5)) - mu * mu, 0))
    nfar = int(far.sum())
    f['tex_share'] = round(float((far & (sd > 6.0)).sum()) / max(nfar, 1), 4)
    f['tone_share'] = round(float(((gray > 50) & (gray < 200)).mean()), 4)
    return f


# ───────────────────────── вердикт ─────────────────────────

def _fmt(x):
    return ('%g' % x) if isinstance(x, (int, float)) else str(x)


def flags(f, rules, n_labels=None):
    """→ список {key, kind: hard|soft|info, why} — по каждому включённому признаку, чей порог пробит. Порог и «откуда» — в rules[key]"""
    out = []
    r = rules['flags']

    def add(key, why, kind=None):
        spec = r[key]
        if spec.get('enabled', True):
            out.append({'key': key, 'kind': kind or spec['kind'], 'why': why})

    inv = r.get('inverse')
    if inv and f.get('bg_median') is not None and f['bg_median'] < inv['max_bg_median']:
        add('inverse', 'тёмный (инверсный) лист: медиана яркости фона %s (светлый лист — не ниже %s)' % (_fmt(f['bg_median']), _fmt(inv['max_bg_median'])))
    if f['short_side'] < r['small_sheet']['min_short_side']:
        add('small_sheet', 'лист мелкий: короткая сторона %d точек (нужно ≥ %d)' % (f['short_side'], r['small_sheet']['min_short_side']))
    if f['n_glyphs'] >= r['small_text']['min_glyphs_to_judge'] and 0 < f['glyph_h'] < r['small_text']['min_glyph_h']:
        add('small_text', 'текст мелкий: знаки %s точек высотой (нужно ≥ %s)' % (_fmt(f['glyph_h']), _fmt(r['small_text']['min_glyph_h'])))
    if f['stroke'] and f['stroke'] < r['thin_stroke']['min_stroke']:
        add('thin_stroke', 'стены тонкие: штрих %s точки (нужно ≥ %s)' % (_fmt(f['stroke']), _fmt(r['thin_stroke']['min_stroke'])))
    if f.get('photo_score') is not None and f['photo_score'] < r['photo']['max_score'] and not flat_scan(f, r) and not drawn_fill(f, r):       # ред.5: фото — жёсткий флаг (слово владельца TG 2199), словом владельца «фото»; ред.6: кроме ровного светлого фона с чёрными чернилами; ред.7: и кроме цветного нарисованного плана с градиентной заливкой
        add('photo', 'фото: ровного цвета и чисто белого фона почти нет — %s%% фона (у цифрового плана больше %s%%)' % (
            _fmt(round(100 * f['photo_score'], 1)), _fmt(round(100 * r['photo']['max_score']))))
    # ред.5 (ответ 95, ❓3): переход чернил сравниваем в точках РАЗБОРА (edge_w), а не пересчитанный в точки исходника (edge_w_px = edge_w / масштаб):
    # у резкого края переход ≈ 2 точки разбора (нижний предел меры), деление на масштаб < 1 превращало его в «сильно размыто» на любом резком листе длиннее ~3700 точек
    if f['edge_w'] >= r['blur_strong']['min_edge_w']:
        add('blur_strong', 'сильно размыто: переход чернил %s точки (допустимо < %s)' % (_fmt(f['edge_w']), _fmt(r['blur_strong']['min_edge_w'])))
    elif f['edge_w'] > r['blur']['min_edge_w'] and f['blur_ratio'] > r['blur']['min_blur_ratio']:
        add('blur', 'немного размыто: переход чернил %s точки, %s толщины штриха (допустимо ≤ %s и ≤ %s)' % (
            _fmt(f['edge_w']), _fmt(f['blur_ratio']), _fmt(r['blur']['min_edge_w']), _fmt(r['blur']['min_blur_ratio'])))
    in_range = f['skew_deg'] is not None and f['skew_deg'] <= r['skew']['max_deg']        # > 30° — не доворот, а «план под 45°» (как у cleanup.DESKEW_MAX): угол неопределён, не флагуем
    if in_range and f['skew_deg'] >= r['skew_strong']['min_deg']:
        add('skew_strong', 'лист повёрнут: главные линии идут под %s° к осям (ровно — меньше %s°), нужен доворот' % (_fmt(f['skew_deg']), _fmt(r['skew_strong']['min_deg'])))
    elif in_range and f['skew_deg'] >= r['skew']['min_deg']:
        add('skew', 'слегка повёрнут: главные линии идут под %s° к осям (ровно — меньше %s°)' % (_fmt(f['skew_deg']), _fmt(r['skew']['min_deg'])))
    if f['persp'] >= r['perspective_strong']['min_worst']:
        add('perspective_strong', 'снято под углом (перспектива): линии сходятся, разброс %s° (допустимо < %s°)' % (_fmt(f['persp']), _fmt(r['perspective_strong']['min_worst'])))
    elif f['persp'] >= r['perspective']['min_worst']:
        add('perspective', 'чуть под углом (перспектива): разброс линий %s° (допустимо < %s°)' % (_fmt(f['persp']), _fmt(r['perspective']['min_worst'])))
    if f['bg_range'] >= r['photo_bg']['min_bg_range']:
        add('photo_bg', 'фото бумаги, не скан: фон неровный, разброс яркости %s (допустимо < %s)' % (_fmt(f['bg_range']), _fmt(r['photo_bg']['min_bg_range'])))
    if f['edge_run'] >= r['cut']['min_edge_run']:
        add('cut', 'лист обрезан: чернила упираются в край кадра на %s%% стороны (допустимо < %s%%)' % (
            _fmt(round(100 * f['edge_run'])), _fmt(round(100 * r['cut']['min_edge_run']))))
    if f['margin'] < r['no_margin']['max_margin']:
        add('no_margin', 'нет полей: чернила в %s%% от края кадра (нужно ≥ %s%%)' % (_fmt(round(100 * f['margin'], 1)), _fmt(round(100 * r['no_margin']['max_margin'], 1))))
    if f['n_big'] >= r['multi_plan']['min_big'] and f['second_share'] >= r['multi_plan']['min_second_share']:
        add('multi_plan', 'на листе не один план: %d крупных куска, второй — %s%% чернил' % (f['n_big'], _fmt(round(100 * f['second_share']))))
    if f['main_share'] < r['ink_outside']['min_main_share']:
        add('ink_outside', 'много чернил вне главного чертежа: в главном только %s%%' % _fmt(round(100 * f['main_share'])))
    if (f['tex_share'] >= r['not_drawing']['min_tex_share'] and f['bg_range'] >= r['not_drawing']['min_bg_range']
            and f['tone_share'] >= r['not_drawing'].get('min_tone_share', 0.0)):
        add('not_drawing', 'не плоский чертёж (3D, рендер или фото с тенями): текстуры %s%% вдали от линий, фон неровный %s, полутонов %s%% (граница: %s%%, %s, %s%%)' % (
            _fmt(round(100 * f['tex_share'], 1)), _fmt(f['bg_range']), _fmt(round(100 * f['tone_share'])), _fmt(round(100 * r['not_drawing']['min_tex_share'], 1)),
            _fmt(r['not_drawing']['min_bg_range']), _fmt(round(100 * r['not_drawing'].get('min_tone_share', 0.0)))))
    sc = r['small_certain']
    if f['short_side'] < sc['max_short_side'] and f['n_glyphs'] >= sc['min_glyphs_to_judge'] and 0 < f['glyph_h'] < sc['max_glyph_h']:
        add('small_certain', 'заведомо мелко: короткая сторона %d точек (нужно ≥ %d) и знаки %s точек высотой (нужно ≥ %s) — цифр не разобрать' % (
            f['short_side'], sc['max_short_side'], _fmt(f['glyph_h']), _fmt(sc['max_glyph_h'])))
    if f['n_glyphs'] < r['no_text']['min_glyphs']:
        add('no_text', 'почти нет знаков: %d мелких значков (нужно ≥ %d) — подписей и размеров не видно' % (f['n_glyphs'], r['no_text']['min_glyphs']))
    nd = r['no_digits']
    if n_labels is not None:                     # лист уже прочитан читателем подписей: точный ответ (число найденных подписей)
        if n_labels == 0:
            add('no_digits', 'нет цифр: читатель подписей не нашёл на листе ни одной подписи (точный ответ)', nd.get('exact_kind'))
    elif f['n_glyphs'] < nd['min_glyphs']:       # листа не читали — ГРУБАЯ оценка по числу мелких значков (kind из правил: справка)
        add('no_digits', 'цифр, скорее всего, нет: мелких знаков %d (нужно ≥ %d) — грубая оценка по числу значков, не точная' % (f['n_glyphs'], nd['min_glyphs']))
    return out


def verdict(f, rules, n_labels=None):
    """→ {'verdict': 'хороший'|'плохой'|'граница', 'flags': [...], 'reasons': 'слова', 'main': 'главная причина', 'note': 'пометка'}.
    Редакция 2 (решение Fable 28.11 по слепому глазу): флаги kind=info («справка») в вердикт не идут; зависимые от «размыто» («не один план», «чернила вне главного»)
    гасятся; плохой = любой жёсткий флаг или ≥ rules.soft_to_bad мягких; граница = ровно один мягкий; главная причина — одна, по порядку rules.main_order."""
    fl = flags(f, rules, n_labels)
    keys = {x['key'] for x in fl}
    if keys & set(rules.get('blur_keys', [])):
        fl = [x for x in fl if x['key'] not in rules.get('suppressed_by_blur', [])]
    keys = {x['key'] for x in fl}
    for dep, causes in rules.get('suppress_when', {}).items():     # зависимый флаг — следствие другого (тот же признак): считается одной причиной
        if dep in keys and keys & set(causes):
            fl = [x for x in fl if x['key'] != dep]
    hard = [x for x in fl if x['kind'] == 'hard']
    soft = [x for x in fl if x['kind'] == 'soft']
    if hard or len(soft) >= rules['soft_to_bad']:
        v = 'плохой'
    elif soft:
        v = 'граница'
    else:
        v = 'хороший'
    counted = [x['key'] for x in fl if x['kind'] in ('hard', 'soft')]
    main = ''
    for k in rules.get('main_order', []):
        if k in counted:
            main = rules['groups'].get(k, k)
            break
    if not main and counted:
        main = rules['groups'].get(counted[0], counted[0])
    why = ['справка: ' + x['why'] if x['kind'] == 'info' else x['why'] for x in fl]
    return {'verdict': v, 'flags': fl, 'reasons': '; '.join(why), 'main': main if v != 'хороший' else '',
            'note': rules.get('note_bad', '') if v == 'плохой' else ''}


def classify_image(bgr, rules=None, n_labels=None):
    rules = rules or load_rules()
    inv = (rules.get('flags', {}).get('inverse') or {}).get('max_bg_median') if (rules.get('invert_sheet') or {}).get('enabled') else None   # обращение — только за флагом (по умолчанию выкл)
    f = features(bgr, rules.get('border_strip'), inv)
    d = verdict(f, rules, n_labels)
    d['features'] = f
    d['flags'] += importlib.import_module('ne_plan').flags_info(bgr, rules.get('border_strip'), strip_dark_bars)   # T-try-ne-plan: справка «похоже, не план» (info, вердикт не меняет)
    return d


# ───────────────────────── заморозка и выборка ─────────────────────────

SHEET_RE = re.compile(r'\b([a-z]+-\d{4,})\b')


def load_frozen(folder):
    """имена листов из списков исключения (сотня, 68 запасных, резерв 74, 99 экзамена, общий): любой .txt папки, имя листа = «город-номер».
    Суммы — файл MD5SUMS.txt папки (строки `md5  имя`, как `md5sum`): каждая строка сверяется с файлом; не сошлась или файла нет — ошибка
    (список мог измениться). Файла сумм нет — читаем без сверки (так в тесте без сумм); нет папки — пустое множество."""
    names = set()
    if not folder or not os.path.isdir(folder):
        return names
    sums = {}
    sp = os.path.join(folder, 'MD5SUMS.txt')
    if os.path.exists(sp):
        for ln in open(sp, encoding='utf-8'):
            parts = ln.split()
            if len(parts) == 2:
                sums[parts[1].lstrip('*')] = parts[0].lower()
    for fn, want in sums.items():
        p = os.path.join(folder, fn)
        if not os.path.isfile(p) or hashlib.md5(open(p, 'rb').read()).hexdigest() != want:
            raise ValueError('сумма списка заморозки не сошлась: %s' % fn)
    for fn in sorted(os.listdir(folder)):
        p = os.path.join(folder, fn)
        if not os.path.isfile(p) or fn == 'MD5SUMS.txt' or not fn.endswith('.txt'):
            continue
        names.update(SHEET_RE.findall(open(p, 'rb').read().decode('utf-8', 'replace')))
    return names


def pick_sample(rows, frozen, key=lambda r: r['лист']):
    """выборка для глаза/владельцу — лист из заморозки в неё не попадает (бросаем, а не молча пропускаем: ошибка кода видна)"""
    bad = [key(r) for r in rows if key(r) in frozen]
    if bad:
        raise ValueError('в выборку попал замороженный лист: %s' % ', '.join(sorted(bad)[:5]))
    return list(rows)


def exclude_frozen(rows, frozen, key=lambda r: r['лист']):
    """оставить только не замороженное — для построения выборки"""
    return [r for r in rows if key(r) not in frozen]


# ───────────────────────── прогон по индексу ─────────────────────────

def sheet_name(row):
    return '%s-%s' % (row['city'], row['id'])


FEATURE_COLS = ['short_side', 'n_glyphs', 'glyph_h', 'stroke', 'edge_w_px', 'blur_ratio', 'skew_deg', 'persp', 'bg_range', 'paper_sat',
                'edge_run', 'margin', 'main_share', 'second_share', 'n_big', 'sat_share', 'tex_share', 'tone_share', 'ink_share',
                'edge_w', 'top1', 'white_share', 'photo_score',          # ред.5: + переход в точках разбора, признак «фото» (три числа)
                'flat_share', 'bg_level', 'ink_contrast',                # ред.6: + ровность фона, яркость фона, контраст чернил
                'axis_edge']                                             # ред.7: + доля сильных перепадов на длинных осевых прямых
COLS = ['лист', 'вердикт', 'причины', 'старая_метка', 'вид_листа', 'флаги', 'заморожен'] + FEATURE_COLS + ['главная', 'пометка']   # ред.2: + главная причина, пометка


def load_labels(path):
    """таблица читателя подписей: лист → число найденных подписей (TSV/CSV, столбцы «лист» и «подписей»; можно не давать)"""
    if not path:
        return None
    out = {}
    with open(path, encoding='utf-8', newline='') as fi:
        text = fi.read()
    dl = '\t' if '\t' in text.split('\n', 1)[0] else ','
    for r in csv.DictReader(text.splitlines(), delimiter=dl):
        try:
            out[r['лист']] = int(r['подписей'])
        except (KeyError, ValueError):
            pass
    return out


def _row(r, root, rules, frozen, labels=None):
    """строка таблицы для листа индекса; None — листа нет на диске (картинки нет)"""
    p = os.path.join(root, r['папка'], sheet_name(r), r['plan_file'])
    if not os.path.exists(p):
        return None
    fz = 'да' if sheet_name(r) in frozen else ''
    img = cv2.imread(p, cv2.IMREAD_COLOR)
    if img is None:
        return [sheet_name(r), 'нет', 'картинка не читается', r.get('качество', ''), r.get('вид_листа', ''), '', fz] + [''] * len(FEATURE_COLS) + ['', '']
    d = classify_image(img, rules, (labels or {}).get(sheet_name(r)))
    f = d['features']
    return [sheet_name(r), d['verdict'], d['reasons'], r.get('качество', ''), r.get('вид_листа', ''),
            ','.join(x['key'] for x in d['flags']), fz] + [f.get(c, '') for c in FEATURE_COLS] + [d['main'], d['note']]


def _card_dir(*a, **kw):
    """папка прогона для карточки RUN.json = папка выходной таблицы (второй аргумент run/dopisat: out_tsv / tsv)"""
    p = a[1] if len(a) > 1 else (kw.get('out_tsv') or kw.get('tsv'))
    return os.path.dirname(os.path.abspath(p))


@carded(_card_dir)
def run(index_csv, out_tsv, frozen_dir=None, base=None, labels=None):
    rules = load_rules()
    base = base or os.path.dirname(os.path.abspath(index_csv))
    root = os.path.dirname(base)
    rows = list(csv.DictReader(open(index_csv, encoding='utf-8')))
    frozen = load_frozen(frozen_dir or rules.get('frozen_dir'))
    print('заморожено листов: %d%s' % (len(frozen), '' if frozen else ' (папки/списков нет — выборку для глаза и показа НЕ строить)'))
    n = ok = 0
    with open(out_tsv, 'w', encoding='utf-8', newline='') as fo:
        wr = csv.writer(fo, delimiter='\t')
        wr.writerow(COLS)
        for r in rows:
            if r.get('дубль_от'):
                continue
            row = _row(r, root, rules, frozen, labels)
            if row is None:
                continue
            n += 1
            wr.writerow(row)
            ok += row[1] != 'нет'
            if n % 50 == 0:
                print('… %d' % n, flush=True)
    print('листов: %d, посчитано: %d → %s' % (n, ok, out_tsv))


@carded(_card_dir)
def dopisat(index_csv, tsv, frozen_dir=None, base=None, labels=None):
    """Режим «только новые»: считает листы индекса, которых ещё нет в tsv (по столбцу «лист»), и дописывает их в конец.
    Старые строки не пересчитываются и не меняются (байт в байт). Пишет атомарно: копия + новые строки во временный файл рядом → os.replace.
    Нет новых — файл не трогается (второй запуск подряд — 0). index.csv только читается. Возвращает число дописанных строк."""
    rules = load_rules()
    base = base or os.path.dirname(os.path.abspath(index_csv))
    root = os.path.dirname(base)
    frozen = load_frozen(frozen_dir or rules.get('frozen_dir'))
    have = set()
    head_ok = False
    if os.path.exists(tsv):
        with open(tsv, encoding='utf-8', newline='') as fi:
            rd = csv.reader(fi, delimiter='\t')
            hdr = next(rd, None)
            if hdr is not None:
                if hdr != COLS:
                    raise ValueError('заголовок %s не совпадает с таблицей программы (редакция 2 добавила столбцы «главная», «пометка») — не дописываю; '
                                     'сначала полный прогон: kachestvo_lista.py run <index.csv> <tsv>' % tsv)
                head_ok = True
                have = {x[0] for x in rd if x}
    new = []
    for r in csv.DictReader(open(index_csv, encoding='utf-8')):
        n = sheet_name(r)
        if r.get('дубль_от') or n in have:
            continue
        row = _row(r, root, rules, frozen, labels)
        if row is not None:
            new.append(row)
            have.add(n)                      # одно имя дважды в индексе — одна строка
    if not new:
        print('новых листов: 0 (в таблице %d)' % len(have))
        return 0
    tmp = tsv + '.tmp-%d' % os.getpid()
    try:
        with open(tmp, 'wb') as fo:
            if head_ok:
                with open(tsv, 'rb') as fi:
                    old = fi.read()
                fo.write(old if old.endswith(b'\n') else old + b'\n')
        with open(tmp, 'a', encoding='utf-8', newline='') as fo:
            wr = csv.writer(fo, delimiter='\t')
            if not head_ok:
                wr.writerow(COLS)
            wr.writerows(new)
        os.replace(tmp, tsv)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)                   # свой временный файл; таблица остаётся целой
        raise
    print('дописано листов: %d (плохой %d, граница %d, хороший %d, нет %d) → %s' % (
        len(new), sum(x[1] == 'плохой' for x in new), sum(x[1] == 'граница' for x in new), sum(x[1] == 'хороший' for x in new),
        sum(x[1] == 'нет' for x in new), tsv))
    return len(new)


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == 'features':
        d = classify_image(cv2.imread(a[1], cv2.IMREAD_COLOR))
        print(json.dumps(d, ensure_ascii=False, indent=1))
    elif len(a) >= 3 and a[0] == 'dopisat':
        fz = a[a.index('--zamorozheno') + 1] if '--zamorozheno' in a else None
        dopisat(a[1], a[2], fz, labels=load_labels(a[a.index('--podpisi') + 1] if '--podpisi' in a else None))
    elif len(a) >= 3 and a[0] == 'run':
        fz = a[a.index('--zamorozheno') + 1] if '--zamorozheno' in a else None
        run(a[1], a[2], fz, labels=load_labels(a[a.index('--podpisi') + 1] if '--podpisi' in a else None))
    else:
        print(__doc__)
        sys.exit(2)
