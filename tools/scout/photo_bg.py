#!/usr/bin/env python3
"""Фон фото: белая карточка или нет. Небелый — метка «возможно коллаж, на проверку».

ЗАЧЕМ (владелец 01.09): «только то, что не на белом фоне, помечай как возможно коллаж на
проверку, и всё». Метка НЕ утверждает, что это коллаж, — она отправляет товар на глаза
человеку. Модель при этом делается всегда: гейт вырезки больше не блокирует.

ПОЧЕМУ НЕ НЕЙРОСЕТЬЮ. Вырезка живёт на нодах и стоит GPU-времени; здесь нужен признак,
который можно посчитать по всем 20 тысячам товаров на обычной машине и пересчитывать
ночью. Поэтому смотрим на рамку кадра — там у карточки фон, а у коллажа сцена и плашки.

ЧТО МЕРЯЕМ (по рамке шириной 4% кадра, где товара почти наверняка нет):
  1) `white` — доля почти белых пикселей. Главный признак, как и просил владелец;
  2) `spread` — разброс яркости по рамке. Ровный фон дают и белый, и светло-серый —
     а вот сцена с полом, стеной и плинтусом даёт большой разброс;
  3) `colored` — доля насыщенных пикселей. Плашки, флаги, цветной текст;
  4) `edges` — плотность резких перепадов. Текст и плашки дают частые контрастные границы,
     а гладкая штора или стена — нет.

ПОЧЕМУ МЕТКА «ВОЗМОЖНО», А НЕ «КОЛЛАЖ». Отделить рекламный баннер от честной съёмки в
интерьере надёжно не выходит: на баннере стола TC Vox надписи светлые на светлой стене и по
плотности границ (6%) не отличаются от складок шторы (4%). Ранняя версия считала текстом всё
тёмное по краям и записывала в коллажи интерьерную съёмку подушки (54% «текста») — поймано
глазами. Поэтому решает человек, а метка лишь показывает ему, что смотреть.

  ~/venvs/scout/bin/python photo_bg.py --sample 40      # проверить на выборке, без записи
  ~/venvs/scout/bin/python photo_bg.py --run --limit 500  # посчитать и записать в базу
  ~/venvs/scout/bin/python photo_bg.py --sku a:1,b:2    # разобрать конкретные товары
"""
import io
import json
import os
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_photo as MP  # noqa: E402 — ЕДИНОЕ правило выбора фото меша (ADR-0452)

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']

PARAMS = {
    'frame': 0.04,        # ширина рамки, доля от стороны кадра
    'white_lo': 0.75,     # белого по рамке меньше этого → фон не белый
    'spread_hi': 28.0,    # разброс яркости выше → фон неровный (сцена)
    'colored_hi': 0.06,   # доля насыщенных пикселей выше → плашки/флаги
    'edges_hi': 0.09,     # плотность резких границ выше → надписи/плашки, а не гладкий фон
}


def db(sql: str) -> list[list[str]]:
    r = subprocess.run(PSQL, input=sql, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return [ln.split('\x1f') for ln in r.stdout.strip().split('\n') if ln]


def q(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def measure(img: Image.Image) -> dict:
    """Замеры по рамке кадра. Возвращает четыре числа и вердикт."""
    im = img.convert('RGB')
    im.thumbnail((640, 640))
    a = np.asarray(im).astype(np.float32)
    h, w = a.shape[:2]
    m = max(2, int(min(h, w) * PARAMS['frame']))
    ring = np.concatenate([a[:m].reshape(-1, 3), a[-m:].reshape(-1, 3),
                           a[:, :m].reshape(-1, 3), a[:, -m:].reshape(-1, 3)])
    lum = ring.mean(axis=1)
    mx, mn = ring.max(axis=1), ring.min(axis=1)
    sat = (mx - mn)
    # НАДПИСИ ИЩЕМ НЕ ПО РАМКЕ. На баннере текст лежит не по самому краю, а внутри кадра
    # (у стола TC Vox — сверху и справа), поэтому узкая рамка его не видела вовсе. Режем кадр
    # на плитки 8×8 и смотрим ВНЕШНЕЕ кольцо плиток: там товара обычно нет, а надписи и
    # плашки есть. Признак текста — частые резкие перепады внутри плитки.
    g = np.asarray(im.convert('L')).astype(np.float32)
    gh, gw = g.shape
    ty, tx = gh // 8, gw // 8
    busy = []
    for iy in range(8):
        for ix in range(8):
            if 1 <= iy <= 6 and 1 <= ix <= 6:
                continue                      # середина — это сам товар, её не судим
            t = g[iy * ty:(iy + 1) * ty, ix * tx:(ix + 1) * tx]
            if t.size < 16:
                continue
            busy.append(float((np.abs(np.diff(t, axis=1)) > 26).mean()))
    edges = float(np.mean(sorted(busy)[-6:])) if busy else 0.0   # самые «шумные» плитки
    out = {'white': float((lum > 235).mean()),
           'spread': float(lum.std()),
           'colored': float((sat > 40).mean()),
           'edges': edges}
    not_white = out['white'] < PARAMS['white_lo']
    overlays = []
    if out['edges'] > PARAMS['edges_hi']:
        overlays.append(f'надписи или плашки по краям (границ {out["edges"]:.0%})')
    if out['colored'] > PARAMS['colored_hi']:
        overlays.append(f'цветные плашки ({out["colored"]:.0%})')
    reasons = []
    if not_white:
        reasons.append(f'фон не белый ({out["white"]:.0%} белого)')
    if out['spread'] > PARAMS['spread_hi']:
        reasons.append(f'фон неровный (разброс {out["spread"]:.0f})')
    reasons += overlays
    # ПРАВИЛО ВЛАДЕЛЬЦА: «везде, где фон не белый». Оно и стоит в основе метки.
    # Попытка отделить рекламный баннер от честной съёмки в интерьере по надписям НЕ
    # получилась и оставлена как вспомогательный признак: на баннере стола TC Vox текст
    # светлый на светлой стене и по контрасту не отличается от складок шторы (6% против 4%
    # у чистой карточки — разделения нет). Поэтому метку ставим по фону, а `overlay`
    # держим отдельным полем: когда появится надёжный детектор текста, уточним не ломая.
    out['collage'] = not_white
    out['overlay'] = bool(overlays)
    out['bg'] = 'white' if not not_white else 'scene'
    out['reason'] = '; '.join(reasons)
    return out


def fetch(url: str, timeout: int = 40) -> Image.Image:
    req = urllib.request.Request(url, headers={'User-Agent': 'remlab-scout/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return Image.open(io.BytesIO(r.read()))


# --------------------------------------------------------------------- фильтр «вырежется ли товар чисто» (T-20261208-28)
# Владелец TG 4785 (08.12): товары, которые чисто не вырезать, — в брак ДО мешей. Только OpenCV по фото фида: без нейросетей,
# без вырезки и без денег. Пороги и выключатель — `rules/photo-cut-filter.json` (по умолчанию ВЫКЛ: очередь мешей не меняется).
# `measure()` выше отвечает на другой вопрос («белая ли карточка», метка на глаза) и не меняется.
# Чего фильтр НЕ видит: чужое вплотную к товару, кроме телевизора (книги и декор на полках), — контур у них общий.
CUT_RULES = os.path.join(HERE, 'rules', 'photo-cut-filter.json')
CLEAN, CROP, DOUBT, REJECT = 'чистое', 'чистое с обрезкой', 'сомнительное', 'брак'
CUT_VERSION = 5          # поменял признаки или вердикт в коде — подними: кэш вердиктов сбросится


def cut_rules(path: str | None = None) -> dict:
    """Пороги и выключатель фильтра. Нет файла или он битый — исключение: порогов не угадываем."""
    with open(path or CUT_RULES, encoding='utf-8') as f:
        return json.load(f)


def _cut_screens(a, r: dict) -> list:
    """«Экраны» на кадре: ровные почти чёрные нейтральные прямоугольники с пропорцией телевизора. → [(x, y, ширина, высота)]."""
    import cv2
    h, w = a.shape[:2]
    dark = ((a.max(axis=2) < r['screen_dark']) & (a.max(axis=2).astype(int) - a.min(axis=2) <= r['screen_chroma'])).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(dark, 8)
    gray = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    out = []
    for i in range(1, n):
        x, y, cw, ch, area = (int(v) for v in st[i])
        if cw * ch < r['screen_min_frame'] * h * w or area < r['screen_rect'] * cw * ch:
            continue
        if not r['screen_aspect'][0] <= cw / ch <= r['screen_aspect'][1]:
            continue
        inner = cv2.erode((lab == i).astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
        if inner.any() and float(gray[inner].std()) <= r['screen_std']:
            out.append((x, y, cw, ch))
    return out


def _white_corners(a, r: dict) -> int:
    """Сколько углов кадра (после срезки сплошных белых полей) белые. Комната с белыми полями — прямоугольный снимок, его углы
    заняты обстановкой; у товара впритык к краям углы остаются фоном."""
    white = a.min(axis=2) >= r['white_min']
    rows = np.where(white.mean(axis=1) < r['bar_share'])[0]
    cols = np.where(white.mean(axis=0) < r['bar_share'])[0]
    if not len(rows) or not len(cols):
        return 4
    c = white[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    cy, cx = max(3, round(c.shape[0] * r['corner_size'])), max(3, round(c.shape[1] * r['corner_size']))
    return sum(float(q.mean()) >= r['corner_white'] for q in (c[:cy, :cx], c[:cy, -cx:], c[-cy:, :cx], c[-cy:, -cx:]))


def _gap(a: tuple, b: tuple) -> int:
    """Просвет между рамками (x0, y0, x1, y1) в пикселях; 0 — пересекаются или соприкасаются."""
    return max(0, b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])


def cut_features(img: Image.Image, rules: dict | None = None) -> dict:
    """Числа по фото: светлый фон у краёв, отдельные предметы и рамка товара, телевизор, касание края."""
    import cv2  # лениво: очередь мешей и CI без OpenCV импортируют модуль и с выключенным фильтром
    r = (rules or cut_rules())['measure']
    im = img
    if im.mode in ('RGBA', 'LA', 'P'):
        im = Image.alpha_composite(Image.new('RGBA', im.size, (255, 255, 255, 255)), im.convert('RGBA'))
    im = im.convert('RGB')
    k = r['work_side'] / max(im.size)
    im = im.resize((max(8, round(im.width * k)), max(8, round(im.height * k))), Image.LANCZOS)
    a = np.asarray(im).copy()
    h, w = a.shape[:2]

    # фон по каждой стороне отдельно: у интерьерных кадров фидов сверху и снизу белые поля, а слева и справа — комната
    light = (a.min(axis=2) >= r['light_min']) & (a.max(axis=2).astype(int) - a.min(axis=2) <= r['light_chroma'])
    b = max(2, round(min(h, w) * r['band']))
    sides = [light[:b], light[-b:], light[:, :b], light[:, -b:]]
    side_share = [float(s.mean()) for s in sides]
    ring = np.concatenate([a[:b][light[:b]], a[-b:][light[-b:]], a[:, :b][light[:, :b]], a[:, -b:][light[:, -b:]]])
    bg = np.median(ring, axis=0) if len(ring) else np.array([255.0, 255.0, 255.0])

    # передний план: отличается от цвета фона ЛИБО несёт резкую границу (белое на белом держится только на контуре)
    diff = np.abs(a.astype(np.int16) - bg.astype(np.int16)).max(axis=2)
    gray = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, r['canny_lo'], r['canny_hi'])
    fg = ((diff > r['fg_diff']) | (edges > 0)).astype(np.uint8)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r['close_px'], r['close_px']))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, ker, borderType=cv2.BORDER_REPLICATE)
    cont, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    solid = np.zeros_like(fg)
    cv2.drawContours(solid, cont, -1, 1, cv2.FILLED)

    n, lab, st, _ = cv2.connectedComponentsWithStats(solid, 8)
    area = {i: int(st[i, cv2.CC_STAT_AREA]) for i in range(1, n)}
    box = {i: (int(st[i, 0]), int(st[i, 1]), int(st[i, 0] + st[i, 2]), int(st[i, 1] + st[i, 3])) for i in range(1, n)}
    screens = _cut_screens(a, r)

    def is_screen(i):                 # предмет целиком и есть телевизор
        x0, y0, x1, y1 = box[i]
        return any(cw * ch >= r['screen_whole'] * (x1 - x0) * (y1 - y0) and x0 - 4 <= x and y0 - 4 <= y and x + cw <= x1 + 4
                   and y + ch <= y1 + 4 for x, y, cw, ch in screens)

    # ровный студийный фон (светло-серый, с переходом): все четыре стороны гладкие и без цвета — это не комната
    soft = (a.min(axis=2) >= r['studio_min']) & (a.max(axis=2).astype(int) - a.min(axis=2) <= r['studio_chroma'])
    smooth = all(float(s.mean()) >= r['studio_side'] for s in (soft[:b], soft[-b:], soft[:, :b], soft[:, -b:])) and \
        all(float((s > 0).mean()) <= r['studio_edges'] for s in (edges[:b], edges[-b:], edges[:, :b], edges[:, -b:]))
    # то же для фона любого цвета и яркости (чёрный, цветной, светящийся): у краёв ни границ, ни перепада яркости. Комната и карточка-инфографика
    # на краях всегда несут предметы и текст (доля границ ≥ 0,024, разброс яркости ≥ 33 на 2566 фото спроса и разметке глазом)
    uniform = all(float((e > 0).mean()) <= r['uniform_edges'] and float(g.std()) <= r['uniform_std']
                  for e, g in ((edges[:b], gray[:b]), (edges[-b:], gray[-b:]), (edges[:, :b], gray[:, :b]), (edges[:, -b:], gray[:, -b:])))
    smooth = smooth or uniform

    res = {'bg_light': round(float(np.mean(side_share)), 3), 'bg_worst': round(min(side_share), 3), 'extra': 0, 'extra_ratio': 0.0,
           'white_corners': _white_corners(a, r), 'studio': bool(smooth), 'touch_opposite': False,
           'twin': False, 'gap': 1.0, 'tv_touch': False, 'tv_apart': False, 'box': None, 'touch': 0,
           'fg_share': round(float(solid.mean()), 3), 'edges': round(float((edges > 0).mean()), 4)}
    if not area:
        return res

    # ТОВАР: телевизор им не считается; из крупных предметов — тот, что стоит ниже всех
    own = [i for i in area if not is_screen(i)] or list(area)
    big = max(area[i] for i in own)
    m = max((i for i in own if area[i] >= r['product_min_of_big'] * big), key=lambda i: (box[i][3], area[i]))

    others = []
    mx0, my0, mx1, my1 = box[m]
    for i in area:
        if i == m:
            continue
        x0, y0, x1, y1 = box[i]
        inside = max(0, min(x1, mx1) - max(x0, mx0)) * max(0, min(y1, my1) - max(y0, my0)) / ((x1 - x0) * (y1 - y0))
        if inside >= r['inside_main']:
            continue                                       # деталь самого товара внутри его рамки
        if area[i] / area[m] >= r['extra_min_ratio'] and area[i] >= r['extra_min_frame'] * h * w:
            others.append(i)

    keep = box[m]
    if others:
        res['extra'] = len(others)
        res['extra_ratio'] = round(max(area[i] for i in others) / area[m], 3)
        res['tv_apart'] = any(is_screen(i) for i in others)
        res['twin'] = any(area[i] >= r['twin_ratio'] * area[m] and not is_screen(i) for i in others)
        large = [i for i in others if area[i] >= r['large_ratio'] * area[m] or is_screen(i)]
        for i in others:                                   # мелкое вплотную к товару — скорее его же часть: берём в рамку
            if i not in large and _gap(box[m], box[i]) < r['crop_gap'] * max(h, w):
                keep = (min(keep[0], box[i][0]), min(keep[1], box[i][1]), max(keep[2], box[i][2]), max(keep[3], box[i][3]))
        if large:
            res['gap'] = round(min(_gap(keep, box[i]) for i in large) / max(h, w), 3)
    pad = round(r['box_pad'] * max(h, w))
    if others and res['gap'] < 1.0:
        pad = min(pad, round(res['gap'] * max(h, w) / 2))     # запас рамки не должен захватить лишний предмет
    res['box'] = [round(max(0, keep[0] - pad) / w, 4), round(max(0, keep[1] - pad) / h, 4),
                  round(min(w, keep[2] + pad) / w, 4), round(min(h, keep[3] + pad) / h, 4)]

    # телевизор ВНУТРИ контура товара: стоит на нём вплотную, перекрывает или вписан в стенку — отрезать нечем
    for x, y, cw, ch in screens:
        cx, cy = x + cw // 2, y + ch // 2
        if lab[cy, cx] == m and cw * ch <= r['screen_max_of_product'] * area[m]:
            res['tv_touch'] = True

    # касание края — только плотный цвет: мягкая тень под товаром бледная и доходит до краёв кадра у честных карточек
    dense = (lab == m) & (diff > r['touch_diff'])
    top, bottom, left, right = (bool(edge.mean() >= r['touch_share']) for edge in (dense[0], dense[-1], dense[:, 0], dense[:, -1]))
    res['touch'] = top + bottom + left + right
    res['touch_opposite'] = res['touch'] == 2 and (top and bottom or left and right)
    return res


def cut_verdict(f: dict, rules: dict | None = None) -> tuple[str, str]:
    """(«чистое» | «чистое с обрезкой» | «сомнительное» | «брак», причина словами) по числам `cut_features`. Чистая функция.

    Лишний предмет сам по себе НЕ брак (владелец TG 4805): отдельно стоящий отрезается рамкой `box`. Брак — когда не отрезать."""
    rules = rules or cut_rules()
    t = rules['verdict']
    gap_min = rules['measure']['crop_gap']
    bad, doubt, crop = [], [], []
    if f.get('fg_share') == 0:
        doubt.append('предмет на фото не найден (пустой кадр или заглушка)')
    studio = f['bg_light'] < t['bg_light_reject'] and f.get('studio')   # серый фон меряется от белого — касанию края не верим
    if studio:
        doubt.append('фон не белый, а ровный студийный')
    elif f['bg_light'] < t['bg_light_reject'] and f.get('white_corners', 0) >= t['card_corners']:
        doubt.append('товар впритык к краям кадра, углы белые')
    elif f['bg_light'] < t['bg_light_reject']:
        bad.append(f'фон не однотонный светлый (светлого по краям {f["bg_light"]:.0%}) — похоже на снимок в комнате')
    elif f['bg_light'] < t['bg_light_clean']:
        doubt.append(f'светлый фон не везде ({f["bg_light"]:.0%} краёв)')
    if f.get('tv_touch'):
        bad.append('телевизор вплотную к товару или перекрывает его — не отделить')
    if f['extra']:
        large = f.get('tv_apart') or f['extra_ratio'] >= rules['measure']['large_ratio']
        if f.get('twin'):
            doubt.append('несколько отдельных предметов одной величины — какой из них товар, не ясно')
        elif large and f.get('gap', 0) >= gap_min:
            what = 'телевизор' if f.get('tv_apart') else 'лишний предмет'
            crop.append(f'{what} стоит отдельно и товара не касается — вырезать по рамке товара')
        elif large:
            doubt.append('лишний предмет совсем рядом с товаром — рамкой не отрезать')
        else:
            doubt.append(f'есть мелкие отдельные предметы или детали: {f["extra"]}')
    if f['touch'] >= t['touch_sides_reject'] and not f.get('touch_opposite') and not studio:
        bad.append(f'предмет упирается в края кадра с {f["touch"]} сторон')
    elif f['touch']:
        doubt.append('предмет касается края кадра' if f['touch'] == 1 else 'предмет впритык к двум противоположным краям кадра')
    for verdict, why in ((REJECT, bad), (DOUBT, doubt), (CROP, crop)):
        if why:
            return verdict, '; '.join(why)
    return CLEAN, 'один предмет на ровном светлом фоне, края кадра свободны'


def cut_check(img: Image.Image, rules: dict | None = None) -> tuple[str, str, dict]:
    """→ (вердикт, причина, числа). `числа['box']` — рамка товара долями кадра [x0, y0, x1, y1]; нужна при «чистое с обрезкой»."""
    rules = rules or cut_rules()
    f = cut_features(img, rules)
    v, why = cut_verdict(f, rules)
    return v, why, f


def _cut_save(path: str, cache: dict) -> None:
    """Кэш вердиктов на диск. Не записался — только предупреждение: отбор от этого не меняется."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)
    except OSError as e:
        print(f'  фильтр фото: кэш не записан ({type(e).__name__})')


def cut_gate(want: dict, rules: dict | None = None, fetcher=None) -> tuple[dict, dict]:
    """Отбор под меши: убрать из спроса {sku: {role, image_url}} товары с вердиктом из `reject`. Возвращает (спрос, счётчики).

    «Чистое с обрезкой» остаётся в спросе и получает `cut_box` — рамку товара долями кадра; в кэше она лежит рядом с вердиктом.
    Выключен (`enabled: false`) — спрос тот же объект, без сети и без OpenCV. Фото не скачалось или не разобралось — товар
    ОСТАЁТСЯ (сбой сети не приговор фото), счётчик `errors` это показывает. Из каталога и БД ничего не удаляется."""
    rules = rules or cut_rules()
    stat = {'enabled': bool(rules.get('enabled')), 'checked': 0, 'rejected': 0, 'crop': 0, 'doubt': 0, 'errors': 0}
    if not stat['enabled'] or not want:
        return want, stat
    import asset_strategy as AS
    fetcher = fetcher or fetch
    cache_path = os.path.expanduser(rules['cache'])
    try:
        with open(cache_path, encoding='utf-8') as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    stamp = json.dumps([CUT_VERSION, rules['measure'], rules['verdict']], sort_keys=True)
    if cache.get('_rules') != stamp:
        cache = {'_rules': stamp}
    keep, fresh = {}, 0
    for sku, item in want.items():
        url = item.get('image_url') or ''
        if not url or not AS.has_mesh(item.get('role')):
            keep[sku] = item
            continue
        got = cache.get(url)
        if got is None:
            try:
                v, _why, f = cut_check(fetcher('https:' + url if url.startswith('//') else url), rules)
                got = cache[url] = [v, f['box'] if v == CROP else None]
                fresh += 1
                if fresh % rules['cache_every'] == 0:      # первый прогон — тысячи фото: прерванный не начинает с нуля
                    _cut_save(cache_path, cache)
            except Exception as e:  # noqa: BLE001
                stat['errors'] += 1
                if stat['errors'] <= 5:                    # мёртвых ссылок бывают сотни — всего их видно в итоговой строке
                    print(f'  фильтр фото: {sku} не проверен ({type(e).__name__})')
                keep[sku] = item
                continue
        verdict, box = got
        stat['checked'] += 1
        stat['crop'] += verdict == CROP
        stat['doubt'] += verdict == DOUBT
        if verdict in rules['reject']:
            stat['rejected'] += 1
        else:
            keep[sku] = dict(item, cut_box=box) if box else item
    _cut_save(cache_path, cache)
    return keep, stat


def rows_for(where: str, limit: int) -> list:
    return db("select shop_mid||':'||external_id, coalesce(name,''), " +
              MP.photo_sql(None) + ", coalesce(mesh_status,'none') "
              f"from products where {where} limit {int(limit)};")


def main() -> None:
    write = '--run' in sys.argv
    limit = int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else 300
    if '--sku' in sys.argv:
        skus = sys.argv[sys.argv.index('--sku') + 1].split(',')
        rows = rows_for("shop_mid||':'||external_id in ("
                        + ','.join(q(s) for s in skus) + ')', len(skus))
    elif '--sample' in sys.argv:
        n = int(sys.argv[sys.argv.index('--sample') + 1])
        rows = rows_for("in_stock and " + MP.photo_sql(None) + " is not null "
                        "order by random()", n)
    else:
        rows = rows_for("in_stock and " + MP.photo_sql(None) + " is not null "
                        "and photo_bg_at is null", limit)

    seen = collage = 0
    for sku, name, url, mesh_status in rows:
        try:
            r = measure(fetch(url))
        except Exception as e:  # noqa: BLE001 — одно недоступное фото не валит прогон
            print(f'  {sku}: фото не получено ({type(e).__name__})')
            continue
        seen += 1
        collage += bool(r['collage'])
        mark = 'НА ПРОВЕРКУ' if r['collage'] else 'белый фон'
        print(f'  {mark:9s} {name[:42]:42s} белого {r["white"]:.0%} разброс {r["spread"]:.0f}'
              f' цвет {r["colored"]:.0%} границы {r["edges"]:.0%}'
              + (f'  ← {r["reason"]}' if r['reason'] else ''))
        if write:
            mid, eid = sku.split(':', 1)
            db(f"update products set photo_bg={q(r['bg'])}, "
               f"photo_bg_score={r['white']:.4f}, photo_collage={str(r['collage']).lower()}, "
               f"photo_bg_at=now(), mesh_from_collage="
               f"{'true' if (r['collage'] and mesh_status == 'ready') else 'false'} "
               f"where shop_mid={int(mid)} and external_id={q(eid)};")
    print(f'\nпросмотрено {seen}, на проверку {collage}'
          + (f' ({collage / max(seen, 1):.0%})' if seen else ''))
    if not write:
        print('это разбор без записи. Записать в базу: --run')


if __name__ == '__main__':
    main()
