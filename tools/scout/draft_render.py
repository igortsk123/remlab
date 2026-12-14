#!/usr/bin/env python3
"""ЧЕРНОВОЙ РЕНДЕР КОМНАТЫ ≤10 с (владелец 26.08).

Идея: всё, что модель не должна выдумывать, отдаём ей готовым.
  • ГЕОМЕТРИЯ — карта глубины нашей сцены (стены, проёмы, габариты предметов на своих местах).
  • ТОВАРЫ — коллаж: фотография КАЖДОГО товара вклеена в маску именно его предмета, поэтому
    модель видит не «диван вообще», а наш диван, и не гадает, что где стоит.
Дальше один вызов image-to-image по этому коллажу: модель доводит свет, тени и материалы.

Почему коллаж по маскам, а не проекция граней (`viz_paste.py`): тот путь считает ракурс каждого
предмета и при косой камере отказывается вклеивать (проверено 26.08 — из 12 предметов вклеился
один). Для ЧЕРНОВИКА точность граней не нужна, нужна узнаваемость и скорость.

  ~/venvs/scout/bin/python draft_render.py 10                 # черновик по банку сета
  ~/venvs/scout/bin/python draft_render.py --layout f.json    # по произвольной расстановке
  ~/venvs/scout/bin/python draft_render.py --warm             # прогрев модели (холодный старт 76 с)
"""
import io
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'services', 'planner-solver'))   # путь от файла: на CI копии DEV нет
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from planner.scene import Camera, cameras_for, clay_render, compile_scene  # noqa: E402

from falmini import fal_key, fal_run, uri_from_image  # noqa: E402  (лёгкий клиент fal)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get('SCENE_DIR', os.path.expanduser('~/scout-scenes'))
CACHE = os.path.join(OUT, 'draft-photos')
# ВЫБОР МОДЕЛИ (26.08, замерено на нашем ключе): sdxl по одной глубине — 5–8 с и фотореализм, но
# товары «вообще»; lightning img2img по коллажу — 5.5 с, но коллаж так и остаётся коллажем;
# nano-banana/edit — 12.5 с и единственная, кто превращает наши вклейки в мебель, сохраняя места.
# Для чернового берём её и прогреваем заранее.
# ЧЕРНОВИК — САМАЯ ПРОСТАЯ КАРТИНОЧНАЯ МОДЕЛЬ (владелец 27.08: «надо на минимальных и самую
# простую gpt-модель, которая прорисовывает может не полностью все детали»). Замер на одном и том
# же листе: gpt-image-1-mini 13.7 с, gpt-image-1 15.8 с, gpt-image-2 19.2 с. Товары у mini —
# приближение, но комната, расстановка, окно и ковёр на полу читаются верно.
# ЧЕРНОВИК — ТА ЖЕ gpt-image-2, НО НА МИНИМАЛКАХ (владелец 27.08: «gpt-image-2 ставь, но на
# минималках — там качество же можно менять»). quality=low + лист 1024: ~19–22 с против 38–45 у
# medium. У mini время то же, но она теряет товары и маджента-полосу, поэтому вернулись к -2.
MODEL = os.environ.get('DRAFT_MODEL', 'openai/gpt-image-2')       # черновик: тот же трек А
DRAFT_QUALITY = os.environ.get('DRAFT_QUALITY', 'low')            # low ≈ 20 с, medium ≈ 34 с
FAST_FALLBACK = 'fal-ai/nano-banana/edit'                         # если шлюз недоступен
# РЕАЛИСТИЧНЫЙ РЕЖИМ (26.08, владелец: «та модель, что уже в проекте»). Трек А плейбука точности —
# `gpt-image-2 medium` у OpenAI (13–14/14 точных предметов), но на ключе сейчас insufficient_quota,
# поэтому по умолчанию берём наш же проверенный дубль на fal (в A/B 10/10, $0.067/кадр).
# Переключение — переменной REALISTIC_MODEL, без правки кода.
REALISTIC_MODEL = os.environ.get('REALISTIC_MODEL', 'openai/gpt-image-2')  # через шлюз Vercel
# МЯГКОЕ (плед, подушки, шторы) НЕ ВКЛЕИВАЕМ: у них нет своей формы, и плоское фото ткани в маске
# читается как флаг на стене — модель честно рисует флаг. Их дорисовывает промпт.
SKIP_PASTE = ('плед', 'подушка', 'штора', 'тюль', 'картина')
# СЛОВАРЬ РОЛЕЙ ДЛЯ ПРОМПТА: модель должна знать, ЧТО за серый блок стоит в кадре, иначе она
# честно оставляет его серым блоком (владелец 26.08: «бред делает»).
RU_EN = {'диван': 'sofa', 'диван 2': 'second sofa', 'кресло': 'armchair', 'столик': 'coffee table',
         'ковёр': 'rug', 'тв-тумба': 'TV console', 'тв': 'wall-mounted flat TV, screen off',
         'стенка': 'media wall unit', 'стеллаж': 'open bookshelf', 'комод': 'chest of drawers',
         'витрина': 'display cabinet', 'торшер': 'floor lamp', 'пуф': 'pouf', 'кашпо': 'potted plant',
         'стул': 'dining chair', 'стол обеденный': 'dining table', 'банкетка': 'bench',
         'люстра': 'ceiling light', 'приставной': 'side table', 'камин': 'fireplace'}


def build_prompt(diag: dict) -> str:
    """Что вклеено — «оставь как есть»; что не вклеено — «это такой-то предмет, нарисуй его»."""
    keep = [RU_EN.get(r.split(' ')[0], r) for r in diag.get('вклеено', [])]
    make = [RU_EN.get(r.split(' ')[0], r) for r in
            (diag.get('ракурс не тот', []) + diag.get('без фото', []))]
    p = ('Turn this collage into a photorealistic interior photograph. '
         'Keep the room geometry, the camera and the position of every object exactly as they are. '
         'Do not add or remove any furniture. ')
    if keep:
        p += ('The objects that already show a real product photo (' + ', '.join(dict.fromkeys(keep))
              + ') must keep their exact shape, colour and material. ')
    if make:
        p += ('The plain grey untextured blocks are furniture that must be rendered as realistic '
              'pieces of these kinds: ' + ', '.join(dict.fromkeys(make))
              + ' — same size and position, neutral modern style matching the room. ')
    # ЦВЕТА СЛУЖЕБНОГО РЕНДЕРА — ЭТО НЕ ПРЕДМЕТЫ (26.08): синий прямоугольник на стене я по ошибке
    # называл телевизором, а это ОКНО (палитра clay: window = 108,166,208), и модель рисовала синюю
    # панель вместо окна. Коричневый прямоугольник — дверь.
    p += ('In the layout image a blue rectangle on a wall is a WINDOW: render it as a real window '
          'with glass, frame and daylight outside, never as a panel or picture. A brown rectangle '
          'is a DOOR. Add natural daylight from the window, soft contact shadows, realistic wood '
          'floor and wall textures, and dress the sofa with a few matching cushions and a throw.')
    return p


# ГЕРМЕТИЧНЫЙ РЕЖИМ ВЫГРУЗКИ (ключ кадра v2, T-20261118-04/17/1): включает `export_scene.main_export` по `data['hermetic']`. Файлы — только те, что во входе комнаты (`render_input.py`),
# сеть запрещена: фото товара — из файла витрины, фактура пола — из `public/`, меш — из кэша/галереи, разворот — закреплённые записи (`data['orient']`).
HERMETIC: dict = {'on': False, 'orient': {}, 'demo_base': '', 'violate': None, 'mesh_file': None, 'img_file': None, 'public_file': None}   # функции файлов даёт `export_scene` (образ кадров `scene_inputs` не везёт)


def _hermetic_violation(msg: str) -> None:
    f = HERMETIC.get('violate')
    if f:
        f(msg)


def _photo_local(url: str) -> 'Image.Image | None':
    """Фото товара в герметичном режиме: файл `img/…` витрины (тот же, что читает страница и что в ключе комнаты), уменьшение — как у скачанного фото. Нет файла — None (как «не скачалось»)."""
    base = HERMETIC.get('demo_base') or ''
    if not (base and url.startswith(base)):
        _hermetic_violation(f'фото не из витрины: {url[:80]}')
        return None
    p = HERMETIC['img_file'](url[len(base):])
    if not p:
        return None
    img = Image.open(p).convert('RGB')
    img.thumbnail((640, 640))
    return img


def photo(url: str) -> Image.Image | None:
    """Фото товара с диска (кэш) или из сети — один раз на товар."""
    if not url:
        return None
    if HERMETIC['on']:
        return _photo_local(url)
    os.makedirs(CACHE, exist_ok=True)
    import hashlib
    p = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest()[:16] + '.png')
    if os.path.exists(p):
        return Image.open(p).convert('RGB')
    full = ('https:' + url) if url.startswith('//') else url
    try:
        req = urllib.request.Request(full, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=15) as f:
            img = Image.open(io.BytesIO(f.read())).convert('RGB')
    except Exception:
        return None
    img.thumbnail((640, 640))
    img.save(p, 'PNG')
    return img


def _cutout(img: Image.Image, thr: int = 238) -> tuple[Image.Image, Image.Image]:
    """Фото товара → (обрезанное фото, маска товара). Фон карточки — белый, и раньше он попадал
    в маску предмета сплошной плитой: модель честно рисовала белую плиту вместо стеллажа
    (владелец 26.08: «текущий рендер бред делает»). Фон отсекаем заливкой от краёв — так белый
    ВНУТРИ товара (белый шкаф) остаётся товаром."""
    a = np.asarray(img.convert('RGB')).astype(np.int16)
    h, w = a.shape[:2]
    light = a.min(axis=2) >= thr                      # почти белое
    seen = np.zeros((h, w), bool)
    stack = [(0, x) for x in range(w) if light[0, x]] + [(h - 1, x) for x in range(w) if light[h - 1, x]]
    stack += [(y, 0) for y in range(h) if light[y, 0]] + [(y, w - 1) for y in range(h) if light[y, w - 1]]
    for p0 in stack:
        seen[p0] = True
    while stack:
        y, x = stack.pop()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and light[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                stack.append((ny, nx))
    obj = ~seen
    if obj.sum() < 50:
        return img, Image.new('L', img.size, 255)
    ys, xs = np.where(obj)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    return img.crop(box), Image.fromarray((obj * 255).astype(np.uint8)).crop(box)


def collage(room, placements, cam, photos: dict,
            paste: bool = True) -> tuple[Image.Image, Image.Image, dict]:
    """→ (кадр, карта глубины для контроля, диагностика).

    `paste=True` — черновик: фотографии товаров вклеиваются в маски предметов (быстро и сразу
    видно состав). `paste=False` — трек А: отдаём модели ЧИСТЫЙ объёмный рендер комнаты, а товары
    показываем отдельным листом эталонов. Так решено ещё 05.08 (ADR-0062/0063): плоская вклейка
    врёт про РАЗВОРОТ — стул, снятый в фас, при виде сбоку выглядит повёрнутым не туда, и модель
    считает это намеренным; а всё, чего нет в листе эталонов, она выдумывает по названию.
    """
    sc = compile_scene(room, placements, cam)
    depth, inst, ids = sc['depth'], sc['instances'], sc['ids']
    H, W = inst.shape
    # ФОН — НАШ CLAY-РЕНДЕР, А НЕ СЕРАЯ ГЛУБИНА (26.08): на «глубине» модель не видит ни стен,
    # ни пола, ни окна и возвращает предметы, висящие в пустоте (проверено). Clay даёт комнату.
    d = depth.copy()
    d[~np.isfinite(d)] = np.nanmax(d[np.isfinite(d)]) if np.isfinite(d).any() else 1.0
    dn = (d - d.min()) / max(d.max() - d.min(), 1e-6)
    canvas = Image.fromarray(clay_render(sc)).convert('RGB')
    put, miss, skewed = [], [], []
    order = sorted(ids.items(), key=lambda kv: -float(np.median(depth[inst == kv[0]]))
                   if (inst == kv[0]).any() else 0)          # дальние вклеиваем первыми
    for i, role in order:
        m = (inst == i)
        if m.sum() < 20:
            continue
        if role.split(' ')[0] == 'тв':
            # ЭКРАН — ТЁМНЫЙ, А НЕ СИНИЙ (26.08): на clay-рендере ТВ синий, и модель честно
            # возвращала ярко-синюю панель на стене. Тёмная заливка читается как выключенный экран.
            dark = Image.new('RGB', (W, H), (24, 24, 26))
            canvas = Image.composite(dark, canvas,
                                     Image.fromarray((m * 255).astype(np.uint8)))
            put.append(role)
            continue
        ph = None if (not paste or role.split(' ')[0] in SKIP_PASTE) else photos.get(role)
        if ph is None:
            miss.append(role)
            continue
        ys, xs = np.where(m)
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
        bw, bh = max(x1 - x0, 2), max(y1 - y0, 2)
        src, smask = _cutout(ph)
        # СИЛЬНОЕ НЕСОВПАДЕНИЕ ПРОПОРЦИЙ = предмет виден с другой стороны, чем снят на фото
        # (стеллаж с торца, тумба сбоку). Растянутое фото в такой силуэт превращается в мазок,
        # поэтому лучше оставить clay: модель нарисует мебель по форме, чем мы — кашу.
        if src.width and src.height and bw and bh:
            if max((src.width / src.height) / (bw / bh), (bw / bh) / (src.width / src.height)) > 2.6:
                skewed.append(role)
                continue
        src = src.resize((bw, bh), Image.LANCZOS)
        smask = smask.resize((bw, bh), Image.LANCZOS)
        tile = Image.new('RGB', (W, H), (255, 255, 255))
        tile.paste(src, (x0, y0))
        # альфа = маска предмета в кадре И маска самого товара на фото (без белого фона карточки)
        full = Image.new('L', (W, H), 0)
        full.paste(smask, (x0, y0))
        alpha = Image.fromarray(((m * (np.asarray(full) > 128)) * 255).astype(np.uint8)) \
            .filter(ImageFilter.GaussianBlur(0.6))
        canvas = Image.composite(tile, canvas, alpha)
        put.append(role)
    dmap = Image.fromarray(((1.0 - dn) * 255).astype(np.uint8)).convert('RGB')
    if paste:
        diag = {'вклеено': put, 'без фото': miss, 'ракурс не тот': skewed, 'вне кадра': sc['behind']}
    else:                       # трек А: в кадр ничего не клеим, товары — отдельным листом
        diag = {'в кадре': sorted(set(miss + put + skewed)), 'вне кадра': sc['behind']}
    return canvas, dmap, diag


def _openings_ir(v):
    """Описание проёмов со страницы — через проверку (`opening_ir.sanitize`): чужим данным рендер не доверяет."""
    if v is None:
        return None
    import opening_ir as OIR
    return OIR.sanitize(v)


def _finish(v):
    """Паспорт отделки со страницы: только цвета `#rrggbb` известных поверхностей (чужим данным рендер не доверяет)."""
    if not isinstance(v, dict):
        return None
    import re as _re
    out = {k: {'colorHex': str(v[k].get('colorHex'))} for k in ('wall', 'floor', 'ceiling', 'skirting')
           if isinstance(v.get(k), dict) and _re.fullmatch(r'#[0-9a-fA-F]{6}', str(v[k].get('colorHex') or ''))}
    return out or None


def _with_floor(finish, tex):
    """Фактура пола едет внутри паспорта отделки (`finish.floor.tex`): так её видят и кадр, и подсказка нейросети."""
    if not tex:
        return finish
    out = dict(finish or {})
    out['floor'] = {**(out.get('floor') or {}), 'tex': tex}
    return out


def _walls(v):
    """Стены застройщика со страницы (demo-07): цвет всех стен и акцентная — сторона и цвет; только проверенное."""
    if not isinstance(v, dict):
        return None
    import re as _re
    hx = str(v.get('colorHex') or '')
    if not _re.fullmatch(r'#[0-9a-fA-F]{6}', hx):
        return None
    out = {'colorHex': hx, 'title': str(v.get('title') or '')[:80], 'id': _re.sub(r'[^a-z0-9-]', '', str(v.get('id') or ''))[:40]}
    a = v.get('accent')
    if isinstance(a, dict) and a.get('side') in ('north', 'south', 'east', 'west') and _re.fullmatch(r'#[0-9a-fA-F]{6}', str(a.get('colorHex') or '')):
        out['accent'] = {'side': a['side'], 'colorHex': a['colorHex']}
    return out


def _with_walls(finish, walls):
    """Стены застройщика — в паспорте отделки: цвет всех стен (им красит clay) и акцентная сторона (`_paint_accent`)."""
    if not walls:
        return finish
    out = dict(finish or {})
    out['wall'] = {**(out.get('wall') or {}), 'colorHex': walls['colorHex'], 'opt': walls}
    return out


def _floor_tex(v):
    """Пол застройщика со страницы (demo-06): id, файл карты цвета на сайте и размер плитки — только проверенное."""
    if not isinstance(v, dict):
        return None
    import re as _re
    src = str(v.get('src') or '')
    if not _re.fullmatch(r'[a-z0-9-]{2,60}\.(?:webp|jpg|png)', src):
        return None
    try:
        tx, ty = float(v['tile'][0]), float(v['tile'][1])
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if not (20 <= tx <= 400 and 20 <= ty <= 400):
        return None
    return {'id': _re.sub(r'[^a-z0-9-]', '', str(v.get('id') or ''))[:40], 'src': src, 'tile': [tx, ty],
            'title': str(v.get('title') or '')[:80]}


def _fixtures_ir(v):
    """Плинтус/карниз/светильник со страницы — через проверку (`opening_ir.sanitize_fixtures`)."""
    if v is None:
        return None
    import opening_ir as OIR
    return OIR.sanitize_fixtures(v)


def _opening(o: dict) -> dict:
    """Проём из запроса страницы → поля модели планировщика (лишнее отбрасываем)."""
    out = {k: v for k, v in o.items()
           if k in ('kind', 'wall', 'offset_cm', 'width_cm', 'swing_cm', 'sill_cm', 'height_cm')}
    if o.get('hinge') in ('start', 'left'):
        out['hinge'] = 'left'
    elif o.get('hinge') in ('end', 'right'):
        out['hinge'] = 'right'
    if o.get('into') is False:
        out['swing_cm'] = 0        # открывается наружу — внутри комнаты место не занимает
    return out


# ПОЗА РАКУРСА (одна на живую сцену, окно и серверный кадр: `lib/viewer3d/viewer.ts:photoRay`, `photoShift`).
# v1 — глаз 165, цель 105 в 4 м: рост стоящего, мебель внизу кадра, сверху пустая стена (прогон d8 14.10, блокер «г»).
# v2 — глаз 135 (норма интерьерной съёмки 1,2–1,5 м), камера ГОРИЗОНТАЛЬНА, кадр опущен сдвигом объектива на 10 % высоты:
# вертикали прямые, как у фотографа интерьеров (разбор Codex 14.10). Версию присылает страница в каждой камере (`pose`);
# без неё — v1, чтобы старые ссылки и реестр давали прежний кадр.
# v3 (T-20261108-73/6, владелец TG 690 «камера чуть выше и слегка вниз») — глаз 150, взгляд вниз на 8° (цель в 4 м ниже глаза
# на 400·tg 8°), сдвиг как у v2: при горизонтальном взгляде с 135 см низ кровати и дивана уходил под кадр (замер 08.11).
PHOTO_POSE_V1 = (165.0, 105.0, 0.0)
PHOTO_POSE_V2 = (135.0, 135.0, -0.10)
PHOTO_POSE_V3_PITCH = 8.0
PHOTO_POSE_V3 = (150.0, 150.0 - 400.0 * math.tan(math.radians(PHOTO_POSE_V3_PITCH)), -0.10)


def photo_pose_heights(ver) -> tuple:
    """(глаз, цель, сдвиг объектива) позы ракурса по её версии."""
    try:
        v = int(ver or 1)
    except (TypeError, ValueError):
        return PHOTO_POSE_V1
    return PHOTO_POSE_V3 if v >= 3 else PHOTO_POSE_V2 if v >= 2 else PHOTO_POSE_V1


def cams_from_request(room, placements, layout):
    """ЕДИНСТВЕННОЕ МЕСТО, ГДЕ РЕШАЕТСЯ РАКУРС — и черновика, и платного улучшения.

    Владелец 01.09: «я камеры развернул как хочу, на черновике вижу верно, а при генерации ГПТ
    уходят другие виды». Так и было: черновик читал `cams` из запроса, а режим улучшения звал
    автоподбор `demo_cams` заново. Два потребителя одного решения — гарантированное расхождение,
    поэтому выбор ракурса теперь ОДИН на всех, а не копия в каждом режиме.

    Пришёл `cams` — берём его; нет — работает автоподбор (человек ничего не двигал).
    Точка всё равно клэмпится внутрь комнаты: правило «сквозь стену не смотрим» не отменяется
    ничьим перетаскиванием. Отступ 3 см — ТОТ ЖЕ, что на плане, иначе человек ставит камеру
    в угол, а кадр приходит из другой точки, и план с фотографией расходятся молча.
    """
    user_cams = (layout or {}).get('cams') if layout else None
    if not user_cams:
        return demo_cams(room, placements) if os.environ.get('DEMO_CAMS', '1') != '0' \
            else cameras_for(room, placements)
    import math as _m
    _pad = 3.0
    out = []
    for i, c in enumerate(user_cams[:2], start=1):
        ex = min(max(float(c.get('x') or 0), _pad), room.width_cm - _pad)
        ez = min(max(float(c.get('y') or 0), _pad), room.depth_cm - _pad)
        a = _m.radians(float(c.get('rot') or 0))
        tx, tz = ex + 400 * _m.sin(a), ez - 400 * _m.cos(a)
        eye_h, tgt_h, shift = photo_pose_heights(c.get('pose'))
        out.append(Camera(name=c.get('name') or f'C{i}', eye=(ex, eye_h, ez),
                          target=(tx, tgt_h, tz), fov_deg=float(c.get('fov') or 72.0),
                          width=1344, height=896, shift_y=shift))
    print(f'ракурс задан человеком: {len(out)} камер', flush=True)
    return out


def scene_from_request(payload: dict) -> tuple:
    """Комната и расстановка ИЗ ЗАПРОСА СТРАНИЦЫ (26.08): человек двигает мебель у себя, поэтому
    черновик обязан считаться по ТОЙ расстановке, что на экране, а не по банковскому артефакту."""
    from planner.models import Item, Opening, Placement, Radiator, Room
    r = payload['room']
    room = Room(width_cm=r['w'], depth_cm=r['d'],
                openings=[Opening(**_opening(o)) for o in (r.get('openings') or [])],
                openings_ir=_openings_ir(r.get('openings_ir')),
                fixtures_ir=_fixtures_ir(r.get('fixtures_ir')),
                finish=_with_walls(_with_floor(_finish(r.get('finish')), _floor_tex(payload.get('floor'))), _walls(payload.get('walls'))),
                radiators=[Radiator(**{k: v for k, v in x.items() if not k.startswith('_')})
                           for x in (r.get('radiators') or [])])
    placements, photos = [], {}
    for it in payload.get('items') or []:
        role = it['role']
        item = Item(role=role, w_cm=max(float(it['w']), 1), d_cm=max(float(it['d']), 1),
                    h_cm=float(it.get('h') or 0) or None, name=it.get('name'),
                    corner=bool(it.get('corner')),
                    corner_left=bool(it.get('corner_left')),
                    corner_section_cm=float(it.get('section') or 95))
        pl = Placement(role=role, x=float(it['x']), y=float(it['y']),
                       rot=float(it.get('rot') or 0), item=item,
                       elev_cm=float(it.get('elev') or 0))
        if it.get('hung') is not None:
            pl.hung = bool(it.get('hung'))           # разметка «подвесная» приходит из данных
        placements.append(pl)
        if it.get('img'):
            photos[role] = photo(it['img'])
    for role in list(photos):                    # экземпляры пары («стул 2») наследуют фото роли
        pass
    for it in payload.get('items') or []:
        role = it['role']
        base = role.split(' ')[0]
        if photos.get(role) is None and photos.get(base) is not None:
            photos[role] = photos[base]
    # ТЕЛЕВИЗОР — ОБЪЁМ В СЦЕНЕ, А НЕ ПРОСЬБА В ТЕКСТЕ (27.08, владелец: «телевизор напротив
    # дивана, а в присланных вариантах он где угодно»). Пока ТВ существовал только фразой в
    # промпте, модель вешала его на любую понравившуюся стену. Теперь это пронумерованная панель
    # на стене над тумбой: у неё есть место, размер и разворот, как у любого другого предмета.
    # ПОДВЕСНАЯ ТУМБА ЛЮБОЙ РОЛИ ВИСИТ (T-20261112-43, владелец TG 1052): не только ТВ-тумба — комод и прикроватная
    # «подвесная» тоже стояли на полу. Высота — по роли из нормы `occupancy.json` → `hung_furniture` (T-20261112-91,
    # `hung_lift_cm`; порт — `scene-extras.ts:hungLiftCm`)
    for p in placements:
        if not p.elev_cm:
            lift = hung_lift_cm(p)
            if lift:
                p.elev_cm = lift
    stand = next((p for p in placements if _base_role(p.role) == 'тв-тумба'), None)
    if stand is not None and not any(_base_role(p.role) == 'тв' for p in placements):
        seat = next((p for p in placements if _base_role(p.role) == 'диван'), None) \
            or next((p for p in placements if _base_role(p.role) == 'кресло'), None)
        dist = (((seat.x - stand.x) ** 2 + (seat.y - stand.y) ** 2) ** 0.5
                if seat is not None else 300.0)   # math импортируется локально по файлу
        # ПОДВЕСНАЯ ТУМБА ВИСИТ, И ЕЁ ВЫСОТА — ЭТО ТОЛЩИНА, А НЕ УРОВЕНЬ ВЕРХА (владелец 02.09:
        # «в современном тумба подвесная, значит телек не на ней, а над ней должен висеть»).
        # Мы читали 22 см как «верх тумбы на 22 см от пола» и ставили телевизор почти на пол.
        # У подвесной тумбы от пола до низа — норма `hung_furniture` (25 см, под крупным ТВ ниже — T-20261112-91), верх — низ + толщина.
        top = float(stand.item.h_cm or 45)
        if _hung_stand(stand):
            # размер экрана от высоты тумбы не зависит — сперва он, потом низ тумбы под него
            tv_h = tv_spec(dist, float(stand.item.w_cm), TV_STAND_HANG_CM + top, hung=True)[2]
            base = hung_tv_stand_bottom_cm(top, tv_h)
            stand.elev_cm = base                     # сама тумба тоже поднимается на стену
            top = base + top
        inch, w, h, elev, how = tv_spec(dist, float(stand.item.w_cm), top, hung=_hung_stand(stand))
        # ГЛУБИНА — ПО СПОСОБУ УСТАНОВКИ (владелец 02.09: «телевизор стоит задом наперёд»).
        # На деле он стоял ЛИЦОМ — замер красным экраном это подтвердил, — но при глубине 8 см
        # у модели с подставкой ножка и шея сплющиваются в плоскость экрана, начинают спорить с
        # ним за глубину и проступают сквозь панель. Читается это ровно как вид сзади.
        # Панель на стене — 8 см; телевизор на тумбе — с подставкой, ей нужно место.
        # НА СТЕНЕ — ЗНАЧИТ У СТЕНЫ (T-20261112-43, владелец TG 1052): панель вставала над серединой тумбы и висела в воздухе
        # в полглубины тумбы от стены (у подвесной 32 см — в 12 см), сверху читалось «телевизор воткнут в тумбу». Теперь
        # задом к задней плоскости тумбы; на тумбе — как было, по её середине
        wall = _hung_stand(stand) or how == 'на стене'
        depth = 8.0 if wall else 22.0
        tx, ty = stand.x, stand.y
        if wall:
            back = float(stand.item.d_cm) / 2 - depth / 2
            a = math.radians(stand.rot)
            tx, ty = tx - math.sin(a) * back, ty - math.cos(a) * back
        placements.append(Placement(role='тв', x=tx, y=ty, rot=stand.rot,
                                    elev_cm=elev,
                                    item=Item(role='тв', w_cm=w, d_cm=depth, h_cm=h,
                                              name=f'телевизор {inch}″ ({how})')))
    placements += _decor_places(payload, photos)
    return room, placements, photos


# КУДА СТАВИТСЯ НАСТОЛЬНЫЙ ДЕКОР — БУКВАЛЬНО ПО СЛОВАМ ВЛАДЕЛЬЦА (08.09: «вазы расставлять на
# журнальный столик или на стол»). Тумбу и комод сюда НЕ добавляем: это была бы наша выдумка,
# а не его решение (замечание советника 08.09).
DECOR_SUPPORTS = ('столик', 'стол обеденный')
DECOR_EDGE_CM = 4.0        # отступ от края столешницы
DECOR_GAP_CM = 6.0         # зазор между предметами в ряду


def decor_layout(payload) -> tuple:
    """Куда встанет настольный декор → (placed, unplaced).

    `placed` — список `{decor, x, y, rot, elev, w, d, h}` в мировых см; `unplaced` — то, что
    поставить нечестно. ОДНО правило на три стороны: сцена по нему ставит вазы, промпт улучшения
    по нему просит модель дорисовать ТОЛЬКО оставшееся (иначе на фотографии окажется две вазы —
    наша и дорисованная), а страница тем же правилом рисует метку на плане.

    Чего здесь принципиально нет: «не влезло — поставим стопкой» (предметы бы взаимно проникали)
    и «высота опоры неизвестна — возьмём 45 см» (Р1: размер не придумываем). Не влезло или опора
    без габаритов — предмет остаётся в списке товаров, но не в кадре.
    """
    import math
    items = payload.get('items') or []
    # МЯГКОЕ — НЕ НАСТОЛЬНЫЙ ДЕКОР (demo-24): подушка с размерами встала бы на столешницу. В сцене его нет, на фото его
    # дорисовывает «Улучшить» отдельным блоком (`improve_mode.soft_items`), поэтому здесь его нет ни в `placed`, ни в `rest`
    table = [d for d in (payload.get('decor') or []) if not soft_role(d.get('role'))]
    # КАРТИНА — НЕ НАСТОЛЬНЫЙ ДЕКОР (viz-decor-01 шаг 3): у неё Ш×Г×В есть (толщина подрамника), и правило «всё или ничего» сняло
    # бы со столика вазы. Место над кроватью/диваном считает живая сцена (`wall-art.ts`); кадру сервера — в `rest` (дорисовать)
    # ЛЮСТРА — ТОЖЕ НЕ НАСТОЛЬНЫЙ (T-20261112-66): висит над зоной отдыха (место — решатель паспорта, `chandelier.py:solve`); на столешнице её 64 см
    # по правилу «всё или ничего» сняли бы вазы. Кадру сервера — в `rest`
    # ЛАМПА НА КОМОДЕ (`carrier_surface`, T-20261112-101) — тоже не в ряд ваз: стоит на комоде (место — решатель паспорта,
    # `dependent_decor.py`), крупная лампа правилом «всё или ничего» сняла бы вазы. Кадру сервера — в `rest` (дорисовать на комоде)
    decor = [d for d in table if not wall_art(d) and d.get('strategy') not in ('ceiling_over', 'carrier_surface')
             and (d.get('sku') or {}).get('w') and (d.get('sku') or {}).get('d')
             and (d.get('sku') or {}).get('h')]
    rest = [d for d in table if d not in decor]
    if not decor:
        return [], rest
    for role in DECOR_SUPPORTS:
        sup = next((it for it in items
                    if _base_role(it.get('role') or '') == role
                    and it.get('w') and it.get('d') and it.get('h')), None)
        if sup is None:
            continue
        span = float(sup['w']) - 2 * DECOR_EDGE_CM
        deep = float(sup['d']) - 2 * DECOR_EDGE_CM
        total = sum(float(d['sku']['w']) for d in decor) + DECOR_GAP_CM * (len(decor) - 1)
        if total > span or max(float(d['sku']['d']) for d in decor) > deep:
            continue                     # на этой столешнице не помещается — пробуем следующую
        a = math.radians(float(sup.get('rot') or 0))
        elev = float(sup.get('elev') or 0) + float(sup['h'])
        out, off = [], -total / 2
        for d in decor:
            w, dd, h = float(d['sku']['w']), float(d['sku']['d']), float(d['sku']['h'])
            k = off + w / 2
            off += w + DECOR_GAP_CM
            out.append({'decor': d, 'x': float(sup['x']) + k * math.cos(a),
                        'y': float(sup['y']) - k * math.sin(a),
                        'rot': float(sup.get('rot') or 0), 'elev': elev,
                        'w': w, 'd': dd, 'h': h})
        return out, rest
    return [], rest + decor


def wall_art(d: dict) -> bool:
    """Картина декора варианта (`wall_art.is_art`: стратегия плоскости или роль «картина»)."""
    return d.get('strategy') == 'procedural_plane' or _base_role(d.get('role') or '') == 'картина'


def soft_role(role: str | None) -> bool:
    """Мягкое без места в 3D (demo-24) — роль стратегии `cutout` канона, кроме настольного декора: то же правило, что у экспорта
    (`flat215_demo.soft_roles`) и страницы (`rules.soft_roles`)."""
    import asset_strategy as _AS
    return _base_role(role or '') in _AS.soft_roles()


def decor_split(payload) -> tuple:
    """Тот же расклад, но списками самих товаров: (в сцене, не в сцене)."""
    placed, rest = decor_layout(payload)
    return [p['decor'] for p in placed], rest


def _decor_places(payload, photos) -> list:
    """Декор как предметы сцены — по расчёту `decor_layout`. Место и разворот берутся у ОПОРЫ,
    подъём — её высота; человек их не двигает (владелец 08.09: «двигать не давать»)."""
    from planner.models import Item, Placement
    out = []
    for p in decor_layout(payload)[0]:
        d = p['decor']
        role = d.get('role') or 'декор'
        sk = d.get('sku') or {}
        out.append(Placement(role=role, x=p['x'], y=p['y'], rot=p['rot'], elev_cm=p['elev'],
                             item=Item(role=_base_role(role), w_cm=p['w'], d_cm=p['d'],
                                       h_cm=p['h'], name=sk.get('name'))))
        if sk.get('img'):
            photos[role] = photo(sk['img'])
    return out



# --- телевизор: размер по расстоянию, подвес по высоте тумбы ------------------------------------
# Таблица владельца (01.09). Расстояние до экрана → рекомендуемая диагональ. Это ходовая норма
# для 4K: смотреть с 1.5 м на 85″ невозможно, а с 4 м на 43″ ничего не видно.
TV_BY_DIST_CM = ((150, 43), (200, 50), (250, 55), (300, 65), (350, 75), (10 ** 9, 85))
TV_MAX_CENTER_CM = 125.0   # выше этого шею уже задирают: значит вешаем, а не ставим


def _hung_norm() -> dict:
    """Норма подвесной мебели и ТВ над ней — `occupancy.json` → `hung_furniture` (T-20261112-91): одно место для /demo, туров
    и этого кадра (порт — `lib/viewer3d/scene-extras.ts`). Путь — от этого файла (не от `sys.path`: там первым жёстко основная
    копия, и worktree читал бы чужие правила): в репо `services/planner-solver/rules/`, в образе `remlab-draft` — `/app/rules/`
    (`infra/draft/Dockerfile` копирует папку правил целиком). `tools/scout/occupancy.json` — другой, старый файл, не он."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, '..', '..', 'services', 'planner-solver', 'rules', 'occupancy.json'),
                 os.path.join(here, 'rules', 'occupancy.json')):
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                return json.load(f)['hung_furniture']
    raise FileNotFoundError('occupancy.json (hung_furniture) не найден рядом с draft_render.py')


HUNG = _hung_norm()
TV_SEAT_EYE_CM = float(HUNG['tv_center_cm'])            # центр экрана на уровне глаз сидящего — норма установки
TV_CENTER_HIGH_CM = float(max(HUNG['tv_center_range_cm']))  # выше — ТВ над подвесной тумбой высоко, тумбу опускаем
TV_GAP_MIN_CM = float(HUNG['tv_gap_min_cm'])            # зазор верх тумбы → низ экрана на стене, не меньше
TV_STAND_HANG_CM = float(HUNG['tv_stand_bottom_cm'])    # низ подвесной ТВ-тумбы
TV_STAND_HANG_MIN_CM = float(HUNG['tv_stand_bottom_min_cm'])


# подвесная тумба этих ролей висит (T-20261112-43); полка и кашпо «настенные» — не тумбы, высота им не задана
HUNG_CABINET_ROLES = ('тв-тумба', 'комод', 'тумба прикроватная', 'тумба')


def hung_lift_cm(p) -> float:
    """На сколько поднять предмет над полом (`scene-extras.ts:hungLiftCm`): подвесная ТВ-тумба — `tv_stand_bottom_cm` (под ТВ
    уточняет `hung_tv_stand_bottom_cm`), комод — `dresser_bottom_cm`, прикроватная — верхом вровень с матрасом
    (`bedside_top_cm` − высота корпуса, не ниже `bedside_bottom_min_cm`; высоты нет — как ТВ-тумба); не подвесное — 0."""
    r = _base_role(p.role)
    if r not in HUNG_CABINET_ROLES or not _hung_stand(p):
        return 0.0
    if r == 'комод':
        return float(HUNG['dresser_bottom_cm'])
    h = float(getattr(p.item, 'h_cm', 0) or 0)
    if r == 'тумба прикроватная' and h:
        return float(max(HUNG['bedside_bottom_min_cm'], HUNG['bedside_top_cm'] - h))
    return TV_STAND_HANG_CM


def hung_tv_stand_bottom_cm(stand_h_cm: float, tv_h_cm: float) -> float:
    """Низ подвесной ТВ-тумбы под телевизором (`scene-extras.ts:hungTvStandBottomCm`): норма; если экран над корпусом с зазором
    вышел бы центром выше `TV_CENTER_HIGH_CM` — тумба ниже, но не ниже `TV_STAND_HANG_MIN_CM` (Codex 12.11)."""
    return min(TV_STAND_HANG_CM, max(TV_STAND_HANG_MIN_CM, TV_CENTER_HIGH_CM - TV_GAP_MIN_CM - stand_h_cm - tv_h_cm / 2))


def _hung_stand(stand) -> bool:
    """Тумба подвесная? Смотрим название товара: «подвесная», «навесная», «настенная».

    Это не косметика: у подвесной тумбы её собственная высота — толщина корпуса, а не уровень
    верхней плоскости, и телевизор на неё не ставят — вешают над ней.
    """
    if getattr(stand, 'hung', None) is not None:      # явная разметка из данных важнее разбора
        return bool(stand.hung)
    nm = (getattr(stand.item, 'name', '') or '').lower()
    return any(k in nm for k in ('подвесн', 'навесн', 'настенн'))


def tv_spec(dist_cm: float, stand_w_cm: float, stand_h_cm: float, hung: bool = False):
    """→ (дюймы, ширина см, высота см, отметка низа см, как поставлен).

    Диагональ — по таблице расстояний, но НЕ шире тумбы (правило владельца 01.09: «не более
    длины тв тумбы»). Прежний код брал 90% ширины тумбы и растягивал экран на всю её длину
    независимо от того, с какого расстояния на него смотрят.

    Подвес: если, стоя на тумбе, центр экрана оказывается не выше TV_MAX_CENTER_CM — ТВ СТОИТ
    на тумбе. Иначе вешаем на стену и опускаем центр к уровню глаз сидящего, но не ниже
    верха тумбы — сквозь мебель экран не вешают.
    """
    inch = next(v for lim, v in TV_BY_DIST_CM if dist_cm < lim)
    diag = inch * 2.54
    w = diag * 16 / (16 ** 2 + 9 ** 2) ** 0.5          # 16:9
    h = diag * 9 / (16 ** 2 + 9 ** 2) ** 0.5
    # ПОТОЛОК — ТУМБА, И С ЗАПАСОМ. Владелец 01.09 просил и «не более длины тв-тумбы», и «чтоб
    # не растягивался на всю длину»: экран ровно в длину тумбы читается как растянутый, поэтому
    # оставляем поля. Доля настраивается (TV_MAX_STAND_FRAC), по умолчанию 0.9 — обычная норма
    # установки: тумба шире экрана, а не вровень.
    cap = stand_w_cm * float(os.environ.get('TV_MAX_STAND_FRAC', 0.9))
    if cap > 0 and w > cap:
        k = cap / w
        w, h = w * k, h * k
        inch = round((w ** 2 + h ** 2) ** 0.5 / 2.54)
    # Над подвесной тумбой телевизор НЕ СТОИТ никогда — только на стене (владелец 02.09).
    if not hung and stand_h_cm + h / 2 <= TV_MAX_CENTER_CM:
        return inch, round(w, 1), round(h, 1), round(stand_h_cm, 1), 'на тумбе'
    elev = max(stand_h_cm + TV_GAP_MIN_CM, TV_SEAT_EYE_CM - h / 2)
    return inch, round(w, 1), round(h, 1), round(elev, 1), 'на стене'

def _cam_score(room, placements, cam) -> dict:
    """Насколько кадр ГОДЕН: сколько предметов видно, сколько обрезано рамкой, не заслоняет ли
    один предмет полкадра. Считаем по уменьшенной сцене — дёшево и детерминированно."""
    small = Camera(name=cam.name, eye=cam.eye, target=cam.target, fov_deg=cam.fov_deg,
                   width=336, height=224)
    sc = compile_scene(room, placements, small)
    inst, ids = sc['instances'], sc['ids']
    H, W = inst.shape
    seen, cut, hog = set(), set(), 0.0
    for i, role in ids.items():
        m = (inst == i)
        n = int(m.sum())
        if n < 60:                                  # предмет практически не виден
            continue
        seen.add(role)
        ys, xs = np.where(m)
        if xs.min() <= 0 or xs.max() >= W - 1 or ys.min() <= 0 or ys.max() >= H - 1:
            cut.add(role)
        hog = max(hog, n / (W * H))
    empty = float((sc['semantic'] == 0).mean())     # сколько кадра «мимо комнаты»
    fur = (inst > 0)
    area = float(fur.mean())                        # доля кадра, занятая мебелью
    cy = float(np.where(fur)[0].mean() / H) if fur.any() else 0.5
    # кадр должен выглядеть как фотография комнаты: мебель занимает около трети кадра и стоит
    # примерно по центру по высоте, а не жмётся к нижнему краю под пустым потолком
    return {'seen': seen, 'cut': cut, 'hog': hog, 'area': round(area, 3), 'cy': round(cy, 3),
            'empty': round(empty, 3),
            'score': (len(seen) - 0.6 * len(cut) - (2.0 if hog > 0.34 else 0.0)
                      - 4.0 * abs(area - 0.33) - 3.0 * abs(cy - 0.58)
                      - 6.0 * max(0.0, empty - 0.10))}


def demo_cams(room, placements=None) -> list:
    """ДВА РАКУРСА ВЫБИРАЮТСЯ ЗАМЕРОМ, А НЕ ДОКТРИНОЙ (27.08, разбор Codex + жалоба владельца
    «стул виден, а ИИ ставит туда стеллаж»): камера в углу в 25 см от стен давала кадр, где диван
    закрывает полкадра, половина предметов обрезана рамкой, и модель достраивала комнату по
    своему разумению. Теперь перебираем углы (в т.ч. вынесенные ЗА стену — стена ближе камеры
    не рисуется) и берём пару кадров, которая показывает больше предметов целиком.

    Без расстановки (старый вызов) остаётся прежнее поведение: два противоположных угла.
    """
    W, D = room.width_cm, room.depth_cm
    eye_h, tgt_h = 165.0, 105.0
    def cam(name, ex, ey, tx, ty, fov):
        return Camera(name=name, eye=(ex, eye_h, ey), target=(tx, tgt_h, ty), fov_deg=fov,
                      width=1344, height=896)
    if not placements:
        off = 25.0
        return [cam('C1', W - off, D - off, off, off, 72.0),
                cam('C2', off, off, W - off, D - off, 72.0)]
    cx, cy = W / 2, D / 2
    fx = sum(p.x for p in placements) / len(placements)
    fy = sum(p.y for p in placements) / len(placements)
    # УГОЛ ОБЗОРА: потолок 72° по горизонтали (владелец 01.09 — «максимально широкий, но без
    # искажений»). 72° при кадре 3:2 это ≈24 мм в плёночном эквиваленте — общепринятая граница
    # интерьерной съёмки: шире начинается растяжение по краям, круглое становится овальным, а
    # предмет у рамки выглядит крупнее и шире, чем он есть. Прежние 82° (≈20 мм) эту границу
    # переходили. Охват не теряем: камеру и так выносим за стену (cutaway ниже), что даёт тот же
    # обзор без искажения.
    # КАМЕРА ВСЕГДА ВНУТРИ ПЕРИМЕТРА, И ОТБОР ОБЯЗАН ЭТО ЗНАТЬ (01.09). Правило «сквозь стену
    # смотреть нельзя» (владелец 31.08) применялось ПОЗЖЕ отбора: кандидаты считались из точек
    # за стеной, побеждал лучший из них, а рендер потом заводил глаз внутрь — и кадр выходил не
    # тем, который выиграл. Заодно это делало бессмысленным «вынос за стену» как способ
    # расширить охват: единственный оставшийся рычаг — угол объектива.
    def _clamp(x, z):
        pad = 3.0
        return (min(max(x, pad), W - pad), min(max(z, pad), D - pad))

    cands = []
    CORNERS = ((W, D), (0, 0), (W, 0), (0, D))
    DIAG = {0: 1, 1: 0, 2: 3, 3: 2}                # диагональная пара углов
    corner_of = {}
    for k, (ex, ey) in enumerate(CORNERS):
        # ОТОДВИГАЕМСЯ ДАЛЬШЕ, А НЕ РАСШИРЯЕМ ОБЪЕКТИВ (владелец 01.09: «широкий угол
        # обзора, чтоб больше пространства посмотреть»). Больше комнаты в кадре дают два
        # рычага: угол объектива и удаление камеры. Первый за 72° начинает растягивать
        # края (круглый стол становится овальным), второй не искажает ничего — стена
        # перед камерой просто не рисуется. Поэтому охват добираем выносом до 2 м за
        # стену, а объектив держим на пределе без искажений.
        offs = (25.0,) if os.environ.get('INSIDE_CAMS') else (25.0, -60.0, -130.0, -200.0)
        for off in offs:                           # изнутри угла и «сквозь стену» (cutaway)
            sx = -1 if ex > 0 else 1
            sy = -1 if ey > 0 else 1
            px, py = _clamp(ex + sx * off, ey + sy * off)
            for tx, ty in ((cx, cy), (fx, fy)):
                # ДВА ОБЪЕКТИВА НА ВЫБОР (владелец 01.09: «широкий угол обзора, чтоб больше
                # пространства посмотреть»). 72° ≈ 24 мм — предел без заметного искажения краёв;
                # 82° ≈ 20 мм шире и в маленькой комнате показывает существенно больше, ценой
                # растяжения по краям. Раз из комнаты не отойти, выбор между охватом и
                # геометрией делает отбор по баллу, а не константа.
                for fov in (72.0, 82.0):
                    c = cam(f'K{len(cands)}', px, py, tx, ty, fov)
                    corner_of[c.name] = k
                    cands.append(c)
    scored = []
    for c in cands:
        try:
            scored.append((_cam_score(room, placements, c), c))
        except Exception:
            continue
    if not scored:
        off = 25.0
        return [cam('C1', W - off, D - off, off, off, 72.0),
                cam('C2', off, off, W - off, D - off, 72.0)]
    scored.sort(key=lambda z: -z[0]['score'])
    best_s, best = scored[0]
    # ВТОРОЙ КАДР — ИЗ ПРОТИВОПОЛОЖНОГО УГЛА (владелец 01.09: «должно быть 2 точки обзора
    # комнаты по диагонали»). Прежний отбор брал «тот, что добавляет предметов», и лучшими по
    # баллу нередко оказывались два СОСЕДНИХ угла: комната показывалась дважды почти с одной
    # стороны, а противоположная стена не попадала ни в один кадр. Диагональ гарантирует, что
    # две съёмки together покрывают все четыре стены. Внутри диагонального угла по-прежнему
    # выбираем лучший кадр по тому же баллу и приросту предметов.
    want_corner = DIAG.get(corner_of.get(best.name))
    diag = [(sc, c) for sc, c in scored[1:] if corner_of.get(c.name) == want_corner]
    pool = diag or scored[1:]                      # диагонали не нашлось — прежнее поведение
    second, best_gain = None, -1e9
    for sc, c in pool:
        g = (len(sc['seen'] - best_s['seen']) * 1.6 + sc['score'] * 0.4
             - (1.5 if _cam_close(c, best) else 0.0))
        if g > best_gain:
            second, best_gain = c, g
    if not diag:
        print('[cams] диагонального угла среди кандидатов нет — второй кадр выбран по баллу',
              flush=True)
    out = [best, second or scored[-1][1]]
    for i, c in enumerate(out):
        c.name = f'C{i + 1}'
    return out


def _cam_close(a, b) -> bool:
    """Два ракурса из почти одной точки — это один и тот же кадр."""
    return ((a.eye[0] - b.eye[0]) ** 2 + (a.eye[2] - b.eye[2]) ** 2) ** 0.5 < 120


def anchors(room, placements, cam, skus: dict, sc: dict | None = None) -> list:
    """ЯКОРЯ ТОВАРОВ НА КАДРЕ (владелец 26.08: «на фотографиях размещать якоря на мебель»).

    Координаты НЕ спрашиваем у модели: сцену считаем мы, и маска каждого предмета в этом ракурсе
    уже есть (`compile_scene`). Берём точку внутри маски — она и есть место значка, в долях кадра.
    Это дешевле, детерминированно и не врёт: модель могла бы назвать чужие координаты.
    """
    sc = sc or compile_scene(room, placements, cam)
    inst, ids = sc['instances'], sc['ids']
    H, W = inst.shape
    out = []
    for i, role in ids.items():
        m = (inst == i)
        if m.sum() < 20:            # ниже — шум растеризации, предмета в кадре реально нет
            continue
        ys, xs = np.where(m)
        cx, cy = float(xs.mean()), float(ys.mean())
        if not m[int(round(cy)), int(round(cx))]:
            # центр масс вне маски (Г-образный предмет): берём самую «глубокую» точку внутри —
            # центр наибольшей вписанной окружности, чтобы значок не сел на кромку
            try:
                from scipy.ndimage import distance_transform_edt   # noqa: PLC0415
                dt = distance_transform_edt(m)
                cy, cx = [float(v) for v in np.unravel_index(int(np.argmax(dt)), dt.shape)]
            except Exception:
                k = int(np.argmin((xs - cx) ** 2 + (ys - cy) ** 2))
                cx, cy = float(xs[k]), float(ys[k])
        sku = _base_sku(role, skus)
        dep = sc['depth'][m]
        dep = dep[np.isfinite(dep)]
        out.append({'role': role, 'x': round(cx / W, 4), 'y': round(cy / H, 4),
                    'top': round(float(ys.min()) / H, 4), 'cx': round(float(xs.mean()) / W, 4),
                    # для метаданных кадра: глубина от камеры, ширина пятна и обрез рамкой
                    'depth_cm': round(float(dep.mean()), 1) if dep.size else None,
                    'x0': round(float(xs.min()) / W, 4), 'x1': round(float(xs.max()) / W, 4),
                    'bot': round(float(ys.max()) / H, 4), 'area': int(m.sum()),
                    'tiny': bool(m.sum() < 400),         # метка — только выноской
                    'recognizable': bool(m.sum() >= 400),  # хватает пикселей для проверки SKU
                    'cut': bool(xs.min() <= 1 or xs.max() >= W - 2
                                or ys.min() <= 1 or ys.max() >= H - 2),
                    'name': sku.get('name'), 'price': sku.get('price'),
                    'url': sku.get('url'), 'img': sku.get('img'), 'shop': sku.get('shop')})
    return out


def _one_camera(room, placements, photos, cam, prefix: str, model: str, side: int,
                skus: dict | None = None) -> dict:
    """Один ракурс: коллаж → один вызов модели → ссылка на кадр и якоря товаров."""
    coll, _dmap, diag = collage(room, placements, cam, photos)
    coll.save(f'{prefix}-{cam.name}-collage.jpg', quality=92)
    w = side
    h = max(2, int(round(side * coll.height / coll.width)))
    res = fal_run(model, {'prompt': build_prompt(diag), 'num_images': 1,
                          'image_urls': [uri_from_image(coll.resize((w, h)))]},
                  fal_key(), timeout=240)
    url = ((res.get('images') or [{}])[0] or {}).get('url', '')
    if url:
        try:
            with urllib.request.urlopen(url, timeout=60) as f:
                open(f'{prefix}-{cam.name}.jpg', 'wb').write(f.read())
        except Exception:
            pass
    return {'camera': cam.name, 'url': url, 'diag': diag,
            'anchors': anchors(room, placements, cam, skus or {})}


BAND_RGB, BAND_PX = (255, 0, 255), 94      # маркерная полоса между видами: маджента в интерьере
FRAMES_DIR = os.environ.get('FRAMES_DIR', os.path.join(OUT, 'frames'))   # не встречается, шов виден
FRAMES_URL = os.environ.get('FRAMES_URL', '/test/share/frames')
SRC_DIR = os.environ.get('SRC_DIR', os.path.join(OUT, 'src'))     # «исходники»: что ушло в модель
SRC_URL = os.environ.get('SRC_URL', '/test/share/src')
PUBLIC_BASE = os.environ.get('PUBLIC_BASE', '')


def _split_pair(sheet: Image.Image) -> list:
    """Режем ответ модели по маркерной полосе; полосы нет — делим пополам (как `viz_final`)."""
    a = np.asarray(sheet.convert('RGB')).astype(int)
    mask = (a[..., 0] > 170) & (a[..., 2] > 170) & (a[..., 1] < 110)
    rows = np.where(mask.mean(axis=1) > 0.5)[0]
    # ВЕРТИКАЛЬНАЯ ПОЛОСА (demo-10, лист телефона: два вертикальных вида бок о бок) — режем слева/справа
    cols = np.where(mask.mean(axis=0) > 0.5)[0] if len(rows) < 8 else []
    if len(cols) >= 8:
        x0, x1 = int(cols.min()), int(cols.max())
        return [sheet.crop((0, 0, x0, sheet.height)), sheet.crop((x1 + 1, 0, sheet.width, sheet.height))]
    if len(rows) < 8:
        half = sheet.height // 2
        return [sheet.crop((0, 0, sheet.width, half)),
                sheet.crop((0, half, sheet.width, sheet.height))]
    y0, y1 = int(rows.min()), int(rows.max())
    return [sheet.crop((0, 0, sheet.width, y0)),
            sheet.crop((0, y1 + 1, sheet.width, sheet.height))]


def _trim_band(img: Image.Image) -> Image.Image:
    """Срезать остатки маркерной полосы по краям куска: пара строк маджента портит кадр."""
    a = np.asarray(img.convert('RGB')).astype(int)
    frac = ((a[..., 0] > 140) & (a[..., 2] > 140) & (a[..., 1] < 150)).mean(axis=1)
    # С КРАЁВ — пока в строке есть заметная доля маджента (demo-11, 17.10: модель нарисовала полосу чуть наклонно, у первого
    # вида снизу остались 5 строк по 33–40 % и строка 9 %); середину не трогаем — розовая подушка не полоса. Не больше 40 строк
    top, bot, lim = 0, len(frac), min(40, len(frac) // 4)
    while top < lim and frac[top] > 0.03:
        top += 1
    while len(frac) - bot < lim and frac[bot - 1] > 0.03:
        bot -= 1
    if bot - top < len(frac) // 2:
        return img
    img = img.crop((0, top, img.width, bot)) if (top or bot < len(frac)) else img
    # и столбцы по бокам — у вертикальной полосы листа телефона остатки остаются слева/справа
    a = np.asarray(img.convert('RGB')).astype(int)
    fc = ((a[..., 0] > 140) & (a[..., 2] > 140) & (a[..., 1] < 150)).mean(axis=0)
    l, r, lim = 0, len(fc), min(40, len(fc) // 4)
    while l < lim and fc[l] > 0.03:
        l += 1
    while len(fc) - r < lim and fc[r - 1] > 0.03:
        r -= 1
    return img.crop((l, 0, r, img.height)) if (l or r < len(fc)) and r - l >= len(fc) // 2 else img


THUMB_W = int(os.environ.get('THUMB_W', 640))


def thumb_name(name: str) -> str:
    """Имя миниатюры рядом с кадром: `улучшение-C1.jpg` → `улучшение-C1.t.jpg`."""
    base, ext = os.path.splitext(name)
    return f'{base}.t{ext or ".jpg"}'


def _publish_frame(img: Image.Image, name: str) -> str:
    """Кадр кладём в раздаваемую папку и отдаём ссылку. Рядом пишем МИНИАТЮРУ.

    Владелец 02.09: «миниатюры фото плохо грузит, сделай чтоб обрезались и быстро грузились».
    Карточки коллекции показывали полноразмерный кадр 2048 px и под мегабайт весом — на телефоне
    это секунды ожидания на каждую карточку. Уменьшенная копия весит десятки килобайт, а полный
    кадр остаётся для просмотра во весь экран.
    """
    os.makedirs(FRAMES_DIR, exist_ok=True)
    fp = os.path.join(FRAMES_DIR, name)
    img.save(fp, quality=92)
    tp = os.path.join(FRAMES_DIR, thumb_name(name))
    try:
        t = img.copy()
        t.thumbnail((THUMB_W, THUMB_W * 2))
        t.save(tp, quality=78, optimize=True, progressive=True)
    except Exception as e:  # noqa: BLE001 — миниатюра не должна ронять публикацию кадра
        print(f'  миниатюра не сделана: {str(e)[:70]}')
        tp = None
    push = os.environ.get('FRAME_PUSH')
    if push:  # DEV-рендер для прода: кадр доставляется на сервер, ссылка остаётся прод-URL
        import subprocess as _sp
        for f in [fp] + ([tp] if tp else []):
            _sp.run(['scp', '-q', '-o', 'BatchMode=yes', f, push], timeout=60, check=False)
    return (PUBLIC_BASE + FRAMES_URL + '/' + name) if PUBLIC_BASE else fp


def _sheet(room, placements, photos, cams, prefix: str, model: str, side: int, skus: dict) -> list:
    """ДВА ВИДА ОДНИМ ЛИСТОМ (владелец 26.08: «генерили как единую фотографию и резали по полосе»).

    Так свет, материалы и стиль у обоих ракурсов совпадают ПО ПОСТРОЕНИЮ, а не по удаче двух
    независимых вызовов, и это один запрос вместо двух.
    """
    import hashlib
    parts, diags = [], []
    for cam in cams:
        coll, _d, diag = collage(room, placements, cam, photos)
        h = max(2, int(round(side * coll.height / coll.width)))
        parts.append(coll.resize((side, h)))
        diags.append(diag)
    total_h = sum(p.height for p in parts) + BAND_PX * (len(parts) - 1)
    sheet = Image.new('RGB', (side, total_h), BAND_RGB)
    y = 0
    for p in parts:
        sheet.paste(p, (0, y))
        y += p.height + BAND_PX
    sheet.save(prefix + '-sheet.jpg', quality=92)
    merged = {k: sum([d.get(k, []) for d in diags], []) for k in
              ('вклеено', 'без фото', 'ракурс не тот', 'вне кадра')}
    prompt = (build_prompt(merged) +
              ' The image is a single sheet with two views of the SAME room stacked vertically and '
              'separated by a magenta band. Render both views, keep the magenta band exactly where '
              'it is, and make lighting and materials identical in both.')
    res = fal_run(model, {'prompt': prompt, 'num_images': 1,
                          'image_urls': [uri_from_image(sheet)]}, fal_key(), timeout=300)
    url = ((res.get('images') or [{}])[0] or {}).get('url', '')
    if not url:
        return []
    with urllib.request.urlopen(url, timeout=120) as f:
        raw = f.read()
    out_sheet = Image.open(io.BytesIO(raw)).convert('RGB')
    pieces = _split_pair(out_sheet)
    stamp = hashlib.md5((prefix + str(time.time())).encode()).hexdigest()[:10]
    shots = []
    for cam, piece, diag in zip(cams, pieces, diags):
        piece = _trim_band(piece)
        piece.save(f'{prefix}-{cam.name}.jpg', quality=92)
        shots.append({'camera': cam.name, 'url': _publish_frame(piece, f'{stamp}-{cam.name}.jpg'),
                      'diag': diag, 'anchors': anchors(room, placements, cam, skus)})
    return shots


# ——— ТРЕК А: ГЛАВНЫЙ КАДР ЧЕРЕЗ GPT-IMAGE (владелец 26.08: «мы отправляли модель с подписанными
# элементами и референсы всех фотографий одним листом, промпт делал одну картинку в двух видах»).
# Восстановлен рецепт `viz_final.py`: модель получает ЧЕТЫРЕ вещи —
#   1) лист из двух ракурсов (коллаж), разделённых маджента-полосой;
#   2) тот же лист с НОМЕРАМИ предметов;
#   3) лист эталонов: фотография каждого товара с подписью «#N роль»;
#   4) список предметов JSON: номер, товар, роль, габариты, где стоит, в каком виде виден.
# Модель дорисовывает свет и материалы, но не выдумывает состав: всё названо и показано.
GATEWAY = 'https://ai-gateway.vercel.sh/v1/images/edits'
CREDITS_URL = 'https://ai-gateway.vercel.sh/v1/credits'


class NoProductSheet(RuntimeError):
    """Платное улучшение без листа товаров не делаем (room-photos-07 п.3): бросает `improve_mode.paid_gate` до вызова модели,
    сервис кадров отвечает 422 `code: no_product_sheet` — прод не повторяет запасным рендером."""


class NoCreditsError(RuntimeError):
    """Шлюз картинок отказал из-за денег (HTTP 402: баланс или бюджет). Отдельный тип — чтобы сервис кадров
    ответил странице `code: no_credits` сразу и НЕ уходил в запасной рендер, который упрётся в то же самое
    (живой прогон 14.10: 5 минут спиннера без слова)."""


NO_CREDITS_TEXT = ('Улучшение фото сейчас недоступно: у сервиса картинок закончился баланс. '
                   'Черновое фото работает, его можно снять как обычно.')
_CREDITS_CACHE: list = [0.0, None]


def gw_credits(max_age_s: float = 60.0):
    """Баланс шлюза в долларах (GET /v1/credits — бесплатный, ~0,5 с) или None, если узнать нельзя
    (нет сети). Кэш 60 с. Нет ключа — None тоже: решает вызывающий (без ключа платный путь не работает)."""
    now = time.time()
    if now - _CREDITS_CACHE[0] < max_age_s:
        return _CREDITS_CACHE[1]
    try:
        req = urllib.request.Request(CREDITS_URL, headers={'Authorization': 'Bearer ' + gw_key()})
        with urllib.request.urlopen(req, timeout=4) as r:
            bal = float(json.loads(r.read()).get('balance'))
    except SystemExit:                    # gw_key без ключа
        bal = None
    except Exception:  # noqa: BLE001 — сеть: проверка только советует, истина — сам ответ шлюза
        bal = None
    _CREDITS_CACHE[:] = [now, bal]
    return bal


def gw_key() -> str:
    import env_keys                                     # окружение → своя копия → основная (из worktree); чужой проект не берём
    k = env_keys.get('VERCEL_AI_GATEWAY_KEY', HERE, legacy=())
    if k:
        return k
    raise SystemExit('нет VERCEL_AI_GATEWAY_KEY — см. .memory_bank/_secrets/ACCESS.md')


_FONT_CACHE: dict = {}


def _font(size: int):
    """Шрифт С КИРИЛЛИЦЕЙ (27.08, владелец: «подписи передаются некорректно»). В контейнере
    сервиса не было ни одного ttf, PIL брал встроенный битмап без кириллицы, и в модель уходили
    подписи из квадратиков — модель не понимала, что это за предмет. Ищем шире и проверяем, что
    глиф для «А» действительно есть."""
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    import glob
    cands = ['/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
             '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
    cands += sorted(glob.glob('/usr/share/fonts/**/*.ttf', recursive=True))
    cands += sorted(glob.glob(os.path.join(HERE, 'fonts', '*.ttf')))
    for c in cands:
        try:
            f = ImageFont.truetype(c, size)
            if f.getbbox('А')[2] > 0:          # кириллица в шрифте есть
                _FONT_CACHE[size] = f
                return f
        except Exception:
            continue
    _FONT_CACHE[size] = ImageFont.load_default()
    return _FONT_CACHE[size]


def _label(text: str) -> str:
    """Если кириллического шрифта в системе нет — латиницей, но НИКОГДА квадратиками."""
    f = _font(20)
    try:
        if f.getbbox('А')[2] > 0:
            return text
    except Exception:
        pass
    table = {'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'e', 'ж': 'zh',
             'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o',
             'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'c',
             'ч': 'ch', 'ш': 'sh', 'щ': 'sch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu',
             'я': 'ya'}
    out = []
    for ch in text:
        low = ch.lower()
        rep = table.get(low)
        out.append(ch if rep is None else (rep.upper() if ch.isupper() else rep))
    return ''.join(out)


_COLOUR_WORDS = ('белый', 'бежевый', 'серый', 'графит', 'чёрный', 'черный', 'коричневый', 'дуб',
                 'орех', 'венге', 'терракот', 'шоколад', 'молочный', 'кремовый', 'крем', 'синий',
                 'зелёный', 'зеленый', 'оливков', 'голубой', 'песочный', 'сонома', 'вотан',
                 'капучино', 'антрацит', 'латте', 'бургунди', 'розов', 'жёлт', 'желт')
_FRONTED = ('диван', 'кресло', 'стул', 'тв-тумба', 'комод', 'стеллаж', 'витрина', 'банкетка',
            'камин', 'кровать', 'стол')


def _colour_from_name(name: str) -> str | None:
    """Цвет в русских карточках пишут ХВОСТОМ названия («…Рогожка Мальмо шоколад»)."""
    low = (name or '').lower()
    hit = [w for w in _COLOUR_WORDS if w in low]
    if not hit:
        return None
    words = [w for w in (name or '').split()[-3:]
             if '.' not in w and not any(c.isdigit() for c in w)]
    tail = ' '.join(words)
    return tail if any(w in tail.lower() for w in hit) else hit[0]


def _photo_hex(im) -> str | None:
    """Средний цвет товара по его фотографии — без фона. Материал и цвет словами есть не всегда,
    а модель без них красит ткань кожей (урок 05.08); измеренный тон дешевле любых догадок."""
    try:
        import numpy as _np
        a = _np.asarray(im.convert('RGB').resize((64, 64)))
        m = a.sum(axis=2) < 720                      # белый фон карточки отбрасываем
        if m.sum() < 40:
            return None
        r, g, b = (a[..., i][m].mean() for i in range(3))
        return f'#{int(r):02X}{int(g):02X}{int(b):02X}'
    except Exception:
        return None


def _cam_geom(room, cam) -> tuple:
    """Углы комнаты и проёмы В ЭТОМ КАДРЕ — числами (рецепт 05.08, `viz_final.corner_brief`).

    Словесного «не трогай стены» мало: угол уезжал на пятую часть ширины кадра, а модель
    дорисовывала окно там, где стена глухая. Состав проёмов считаем мы, а не модель.
    """
    import math
    eye, fwd, right, up = cam.basis()
    W, H = cam.width, cam.height
    focal = (W / 2) / math.tan(math.radians(cam.fov_deg) / 2)

    def px(pt):
        rel = np.array(pt, float) - eye
        z = float(rel @ fwd)
        if z <= 1e-3:
            return None, None
        return (W / 2 + focal * float(rel @ right) / z,
                H / 2 - focal * float(rel @ up) / z + getattr(cam, 'shift_y', 0.0) * H)

    cor = []
    for x, y in ((0, 0), (room.width_cm, 0), (room.width_cm, room.depth_cm), (0, room.depth_cm)):
        u, _ = px([x, 150.0, y])
        if u is not None and 0 < u < W:
            cor.append(round(u / W * 100))
    cor = sorted(cor)
    if not cor:
        corner = 'no vertical wall corner is visible in this frame'
    elif len(cor) == 1:
        corner = (f'the vertical corner where two walls meet is at {cor[0]}% of the frame width — '
                  'keep it exactly there')
    else:
        corner = (f'there are {len(cor)} vertical wall corners, at '
                  + ', '.join(f'{v}%' for v in cor)
                  + ' of the frame width — keep each of them exactly there')

    found = {'window': [], 'door': []}
    for op in (getattr(room, 'openings', []) or []):
        o0, o1 = op.offset_cm, op.offset_cm + op.width_cm
        ends = {'south': [(o0, 0), (o1, 0)], 'north': [(o0, room.depth_cm), (o1, room.depth_cm)],
                'west': [(0, o0), (0, o1)],
                'east': [(room.width_cm, o0), (room.width_cm, o1)]}[op.wall]
        pts = [px([x, 120, y]) for x, y in ends]
        inside = [q for q in pts if q[0] is not None and 0 <= q[0] < W]
        if not inside:
            continue
        side = 'left-hand' if float(np.mean([q[0] for q in inside])) < W / 2 else 'right-hand'
        found['window' if op.kind == 'window' else 'door'].append(
            (side, len(inside) == 2, int(op.width_cm), int(getattr(op, 'sill_cm', 0) or 90)))

    def phrase(kind, items):
        out = []
        for side, whole, w, sill in items:
            state = ('fully visible' if whole else 'only PARTLY in frame — draw only the part '
                     'that is inside the frame, do not complete it')
            extra = f', sill {sill} cm above the floor, {max(0, 210 - sill)} cm tall' \
                if kind == 'window' else ', 205 cm tall'
            out.append(f'one {kind} on the {side} wall, {w} cm wide{extra}, {state}')
        return '; '.join(out)

    win, door = found['window'], found['door']
    if not win and not door:
        ops = ('There is NO window and NO door in this frame — every wall in view is blank. '
               'Do not put an opening anywhere.')
    elif win and not door:
        ops = (f'The only opening in this frame is {phrase("window", win)}. '
               'There is NO door in this frame.')
    elif door and not win:
        ops = (f'The only opening in this frame is {phrase("door", door)}. '
               'There is NO window in this frame.')
    else:
        ops = (f'Openings in this frame: {phrase("window", win)}; and {phrase("door", door)}. '
               'There are no other openings.')
    return corner, ops


def _room_meta(room, placements) -> dict:
    """Что где стоит: у какой стены, вплотную или с зазором, на чём стоит, с кем рядом
    (владелец 27.08: «все метаданные по товарам тоже надо отправлять и что где стоит за чем»).
    Считаем по нашей геометрии — модель ничего не додумывает."""
    W, D = room.width_cm, room.depth_cm
    by = {}
    for p in placements:
        it = p.item
        w, d = float(it.w_cm), float(it.d_cm)
        if int(round(p.rot)) % 180 == 90:
            w, d = d, w
        x0, x1, y0, y1 = p.x - w / 2, p.x + w / 2, p.y - d / 2, p.y + d / 2
        gaps = {'west': x0, 'east': W - x1, 'north': D - y1, 'south': y0}
        wall, gap = min(gaps.items(), key=lambda kv: kv[1])
        by[p.role] = {'x': round(p.x), 'y': round(p.y), 'rot': int(round(p.rot)) % 360,
                      'box': (x0, x1, y0, y1), 'wall': wall, 'gap': max(0, round(gap)),
                      'elev': float(getattr(p, 'elev_cm', 0) or 0)}
    for role, m in by.items():
        x0, x1, y0, y1 = m['box']
        near = []
        for other, o in by.items():
            if other == role:
                continue
            ox0, ox1, oy0, oy1 = o['box']
            dx = max(ox0 - x1, x0 - ox1, 0)
            dy = max(oy0 - y1, y0 - oy1, 0)
            dist = (dx * dx + dy * dy) ** 0.5
            if dist < 90:
                near.append((round(dist), other))
        m['near'] = [f'{r} ({d} см)' for d, r in sorted(near)[:3]]
        if m['elev'] > 1:
            host = min(((abs(o['x'] - m['x']) + abs(o['y'] - m['y']), r)
                        for r, o in by.items() if r != role and o['elev'] <= 1), default=(0, ''))[1]
            m['on'] = host
    for m in by.values():                       # «коробки» нужны были только для соседства
        m.pop('box', None)
    return by


def _opening_caps(room) -> dict:
    """Подписи проёмов С РАЗМЕРАМИ (владелец 27.08: «у окна подписывай размер всегда», «размер
    двери тоже пиши»). Числа берём те же, что рисует clay: окно от подоконника до 210 см,
    дверь 0–205 см. Разные окна одной комнаты с разной шириной — подписываем без числа."""
    caps = {}
    for kind, key in (('window', 'ОКНО'), ('door', 'ДВЕРЬ')):
        ops = [o for o in (getattr(room, 'openings', []) or []) if getattr(o, 'kind', '') == kind]
        if not ops:
            continue
        wid = {int(getattr(o, 'width_cm', 0) or 0) for o in ops}
        if len(wid) != 1 or not min(wid):
            continue
        w = wid.pop()
        if kind == 'window':
            sill = int(getattr(ops[0], 'sill_cm', 0) or 90)
            caps[key] = f'ОКНО {w}×{max(0, 210 - sill)} см, подоконник {sill} см'
        else:
            caps[key] = f'ДВЕРЬ {w}×205 см'
    return caps


# ЦВЕТ ПРЕДМЕТА — ТОЛЬКО НА СЛУЖЕБНОМ ЛИСТЕ (27.08, идея владельца): полупрозрачная заливка
# каждого предмета своим цветом плюс КРУПНЫЙ номер прямо на нём. Чистый макет остаётся серым,
# иначе цвета протекут в материалы товаров (предупреждение Codex).
MARK_COLOURS = [((230, 25, 75), 'красный'), ((60, 180, 75), 'зелёный'), ((0, 130, 200), 'синий'),
                ((245, 130, 48), 'оранжевый'), ((145, 30, 180), 'фиолетовый'),
                ((0, 158, 158), 'бирюзовый'), ((240, 50, 230), 'розовый'),
                ((160, 160, 20), 'оливковый'), ((170, 110, 40), 'коричневый'),
                ((70, 100, 240), 'васильковый'), ((250, 100, 100), 'коралловый'),
                ((20, 120, 60), 'изумрудный')]


def mark_colour(n: int, role: str = '', photos: dict | None = None) -> tuple:
    """ЦВЕТ МЕТКИ — ЦВЕТ САМОГО ТОВАРА (27.08, владелец: «я предлагал красить цветом самого
    товара, а ты красишь произвольно»). Берём средний тон с фотографии товара: два экземпляра
    одного изделия («стул» и «стул 2») получают ОДИН цвет, а не разные, как было с палитрой.
    Фото нет — падаем на палитру, чтобы предмет всё равно отличался от соседа."""
    im = (photos or {}).get(role) if role else None
    hx = _photo_hex(im) if im is not None else None
    if hx:
        rgb = tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))
        return rgb, hx
    return MARK_COLOURS[(int(n) - 1) % len(MARK_COLOURS)]


def _footprints(img: Image.Image, room, placements, cam) -> Image.Image:
    """СЛЕД ПРЕДМЕТА НА ПОЛУ (27.08, владелец: «торшер она всё равно переставила»). Мелкий предмет
    занимает десяток пикселей, и модель ставит его «куда логично». Контур следа на полу говорит
    буквально: предмет стоит ВОТ ЗДЕСЬ. Приём наш же — `viz_paste`, работал в треке А."""
    import math
    out = img.copy()
    d = ImageDraw.Draw(out, 'RGBA')
    W, H = out.size
    try:
        from planner.geometry import footprint as _fp
    except Exception:
        return out
    eye, fwd, right, up = cam.basis()
    focal = (cam.width / 2) / math.tan(math.radians(cam.fov_deg) / 2)
    sx, sy = W / cam.width, H / cam.height
    for p in placements:
        if p.item is None or float(getattr(p, 'elev_cm', 0) or 0) > 1.0:
            continue                       # ТВ на стене следа на полу не имеет
        try:
            xs, ys = _fp(p, p.item).exterior.coords.xy
        except Exception:
            continue
        pts, ok = [], True
        for x, y in zip(xs, ys):
            rel = np.array([float(x), 0.0, float(y)]) - eye
            z = float(rel @ fwd)
            if z <= 1e-3:
                ok = False
                break
            pts.append(((cam.width / 2 + focal * float(rel @ right) / z) * sx,
                        (cam.height / 2 - focal * float(rel @ up) / z
                         + getattr(cam, 'shift_y', 0.0) * cam.height) * sy))
        if ok and len(pts) > 2:
            d.line(pts + [pts[0]], fill=(40, 40, 44, 210), width=max(2, W // 480))
    return out


def _marked(img: Image.Image, anchors: list, skus: dict, caps: dict | None = None,
            inst=None, ids: dict | None = None, photos: dict | None = None) -> Image.Image:
    """Служебный лист: заливка предмета своим цветом, КРУПНЫЙ номер на предмете и подпись над ним.

    Владелец 27.08: «крупную цифру жирную по возможности на сам объект и подпись над ней; сноски
    наверх ТОЛЬКО когда идёт перекрытие соседних надписей». Прежняя схема ставила плашку в
    свободное место над предметом и тянула выноску через полкадра — модель читала номер на чужом
    объекте (стеллаж уезжал к окну, стулья к тв-тумбе).
    """
    out = img.copy()
    W, H = out.size
    # 1) ЗАЛИВКА: каждый предмет своим цветом, слабой прозрачностью — форма и тени остаются видны
    if inst is not None and ids:
        import numpy as _np
        base = _np.asarray(out.convert('RGB')).astype(float)
        ih, iw = inst.shape
        big = _np.asarray(Image.fromarray(inst.astype(_np.int32), 'I').resize((W, H), Image.NEAREST))
        for a in anchors:
            i = next((k for k, v in ids.items() if v == a['role']), None)
            if i is None:
                continue
            m = big == i
            if not m.any():
                continue
            rgb, _ = mark_colour(a['n'], a['role'], photos)
            base[m] = base[m] * 0.42 + _np.array(rgb, float) * 0.58
        out = Image.fromarray(base.clip(0, 255).astype('uint8'))
    d = ImageDraw.Draw(out)
    r = max(15, W // 46)
    fc = _font(max(13, int(r * 0.8)))
    boxes: list = []

    def free(px, py, w, h):
        if px < 2 or py < 2 or px + w > W - 2 or py + h > H - 2:
            return False
        for bx0, by0, bx1, by1 in boxes:
            if not (px + w < bx0 - 4 or px > bx1 + 4 or py + h < by0 - 3 or py > by1 + 3):
                return False
        return True

    # ПРОЁМЫ ПОДПИСЫВАЕМ ПЕРВЫМИ и запоминаем их места
    import numpy as _np
    arr = _np.asarray(img.convert('RGB')).astype(int)
    for rgb, cap in (((108, 166, 208), 'ОКНО'), ((176, 136, 84), 'ДВЕРЬ')):
        cap = (caps or {}).get(cap, cap)
        m = ((abs(arr[..., 0] - rgb[0]) < 26) & (abs(arr[..., 1] - rgb[1]) < 26)
             & (abs(arr[..., 2] - rgb[2]) < 26))
        if m.sum() < 400:
            continue
        ys, xs = _np.where(m)
        t = _label(cap)
        bb = d.textbbox((0, 0), t, font=fc)
        w, h = bb[2] - bb[0] + 10, bb[3] - bb[1] + 8
        px = min(max(float(xs.mean()) - w / 2, 2), W - w - 2)
        py = min(max(float(ys.mean()) - h / 2, 2), H - h - 2)
        d.rectangle([px, py, px + w, py + h], fill=(255, 255, 255))
        d.text((px + 5, py + 4), t, fill=(30, 90, 160) if t.startswith(_label('ОКНО'))
               else (150, 90, 40), font=fc)
        boxes.append((px, py, px + w, py + h))

    # 2) НОМЕР И ПОДПИСЬ: сперва мелкие предметы — у них меньше выбора
    for a in sorted(anchors, key=lambda z: z.get('area') or 0):
        ax, ay = a['x'] * W, a['y'] * H
        top = (a.get('top', a['y'])) * H
        ox0, ox1 = (a.get('x0', a['x'])) * W, (a.get('x1', a['x'])) * W
        rgb, _cname = mark_colour(a['n'], a['role'], photos)
        if sum(rgb) > 430:                    # светлый товар: для текста берём тон потемнее
            rgb = tuple(int(v * 0.45) for v in rgb)
        sku = _base_sku(a['role'], skus)
        dim = ''
        if sku.get('w') and sku.get('d'):
            dim = f"{round(sku['w'])}×{round(sku['d'])}" + \
                  (f"×{round(sku['h'])}" if sku.get('h') else '') + ' см'
        l1, l2 = _label(a['role']), _label(dim)
        fnum = _font(max(34, W // 26))      # у всех предметов цифра ОДНОГО размера, средняя жирная
        nb = d.textbbox((0, 0), str(a['n']), font=fnum)
        nw, nh = nb[2] - nb[0], nb[3] - nb[1]
        nx, ny = ax - nw / 2, ay - nh / 2
        boxes.append((nx - 4, ny - 4, nx + nw + 4, ny + nh + 4))   # цифра занимает место сразу
        b1 = d.textbbox((0, 0), l1, font=fc)
        b2_ = d.textbbox((0, 0), l2, font=fc) if l2 else (0, 0, 0, 0)
        lh = (b1[3] - b1[1]) + 6
        cw = max(b1[2] - b1[0], b2_[2] - b2_[0]) + 12
        ch = lh * (2 if l2 else 1) + 8
        cx0, cy0 = ax - cw / 2, ny - ch - 6            # подпись НАД цифрой
        if not free(cx0, cy0, cw, ch):     # 3) ВЫНОСКА ТОЛЬКО ВВЕРХ и только при перекрытии
            spot = None
            px = min(max(ax - cw / 2, 4), W - cw - 4)      # x не меняем: линия строго вертикальная
            py = cy0 - 6
            while py > 4:
                if free(px, py, cw, ch):
                    spot = (px, py)
                    break
                py -= max(8, ch // 2)
            if spot is None:                 # столбец занят целиком — ближайшее свободное выше
                best = None
                for gy in range(4, int(max(6, cy0)), max(10, ch // 2)):
                    for gx in range(4, int(W - cw - 4), max(16, int(cw / 3))):
                        if not free(gx, gy, cw, ch):
                            continue
                        dist = (gx + cw / 2 - ax) ** 2 + (gy + ch / 2 - ay) ** 2
                        if best is None or dist < best[0]:
                            best = (dist, gx, gy)
                spot = (best[1], best[2]) if best else (px, max(4.0, cy0))
            cx0, cy0 = spot
            d.line([ax, cy0 + ch, ax, ny], fill=rgb, width=3)   # выноска — вертикаль вверх
        d.rectangle([cx0, cy0, cx0 + cw, cy0 + ch], fill=(255, 255, 255), outline=rgb, width=2)
        d.text((cx0 + 6, cy0 + 4), l1, fill=rgb, font=fc)
        if l2:
            d.text((cx0 + 6, cy0 + 4 + lh), l2, fill=rgb, font=fc)
        boxes.append((cx0, cy0, cx0 + cw, cy0 + ch))
        # цифра — жирная, с белой обводкой, чтобы читалась на любом фоне
        for ddx, ddy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-2, -2), (2, 2), (-2, 2), (2, -2)):
            d.text((nx + ddx, ny + ddy - nb[1]), str(a['n']), fill=(255, 255, 255), font=fnum)
        d.text((nx, ny - nb[1]), str(a['n']), fill=rgb, font=fnum)

    return out


def _identity(anchors_all: list, photos: dict, skus: dict | None = None) -> Image.Image | None:
    """Лист эталонов: фото КАЖДОГО товара с подписью «#N роль» — по нему модель узнаёт материал."""
    # ОДИН ТОВАР — ОДНА КАРТОЧКА (27.08): «стул» и «стул 2» это комплект из двух штук, показывать
    # его дважды незачем — вместо этого перечисляем оба номера на одной карточке.
    seen, cells, by_sku = set(), [], {}
    for a in anchors_all:
        if a['role'] in seen:
            continue
        seen.add(a['role'])
        key = ((a.get('name') or _base_sku(a['role'], skus or {}).get('name') or '')
               + '|' + _base_role(a['role']))
        if not key.startswith('|') and key in by_sku:
            by_sku[key].append(a['n'])
            continue
        by_sku.setdefault(key, [a['n']])
        # ЛИСТ ЭТАЛОНОВ ПОКРЫВАЕТ ВСЕ ПОЗИЦИИ КАДРА (ADR-0063, опыт «б» 05.08): всё, чего модель
        # не увидела фотографией, она выдумывает по названию. Нет фото — кладём пустую карточку
        # с подписью, чтобы предмет всё равно был назван.
        cells.append([key, _base_role(a['role']), photos.get(a['role']),
                      a.get('name') or _base_sku(a['role'], skus or {}).get('name') or ''])
    if not cells:
        return None
    for c in cells:                       # подставляем список номеров этого товара
        c[0] = by_sku.get(c[0], [0])
    cells.sort(key=lambda c: c[0][0])
    cols = min(3, len(cells))
    rows = (len(cells) + cols - 1) // cols
    cw, ch = 520, 500
    sheet = Image.new('RGB', (cols * cw, rows * ch), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    f = _font(34)
    fs = _font(24)
    for i, (nums_, role, im, name) in enumerate(cells):
        num = ', '.join('#' + str(n) for n in nums_)
        rgb = mark_colour(nums_[0], role, photos)[0]   # тот же цвет, что у предмета на макете
        if sum(rgb) > 560:
            rgb = tuple(int(v * 0.55) for v in rgb)
        x, y = (i % cols) * cw, (i // cols) * ch
        d.rectangle([x + 6, y + 6, x + cw - 6, y + ch - 6], outline=rgb, width=4)
        if im is not None:
            im = _one_of_set(im.copy(), _set_qty(name))   # «2 шт.» на фото → в эталон одна штука
            im.thumbnail((cw - 40, ch - 120))
            sheet.paste(im, (x + (cw - im.width) // 2, y + 24))
        else:
            d.rectangle([x + 30, y + 30, x + cw - 30, y + ch - 130], outline=(200, 200, 200), width=3)
            d.text((x + cw // 2, y + (ch - 100) // 2), 'фото нет', fill=(150, 150, 150),
                   anchor='mm', font=_font(28))
        sku = _base_sku(role, skus or {})
        dim = (f"{round(sku['w'])}×{round(sku['d'])}" + (f"×{round(sku['h'])}" if sku.get('h') else '') + ' см'
               if sku.get('w') and sku.get('d') else '')
        cap = f'{num} {role}'
        note = 'НА ПОЛ (вид сверху)' if role == 'ковёр' else ''   # иначе модель вешает ковёр на стену
        if len(nums_) > 1:                     # комплект: одно фото, количество — словами
            note = f'в комнате {len(nums_)} шт.'
        def fit(txt, font, limit):
            t = _label(txt)
            while t and d.textlength(t, font=font) > limit:
                t = t[:-1]
            return t
        d.text((x + 20, y + ch - 118), fit(cap, f, cw - 40), fill=rgb, font=f)
        if note:
            d.text((x + 20, y + ch - 78), fit(note, fs, cw - 40), fill=rgb, font=fs)
        d.text((x + 20, y + ch - 44), fit(name[:60] + (' · ' + dim if dim else ''), fs, cw - 40),
               fill=(90, 90, 90), font=fs)
    return sheet


_SET_QTY = re.compile(r'(\d+)\s*шт', re.I)


def _set_qty(name: str) -> int:
    """«Стул АСТИ 2 шт.» → 2. Комплект продаётся коробкой, но в комнате это отдельные предметы."""
    m = _SET_QTY.search(name or '')
    n = int(m.group(1)) if m else 1
    return n if 1 < n <= 8 else 1


def _one_of_set(im: Image.Image, qty: int) -> Image.Image:
    """ОДНА ШТУКА ИЗ КОМПЛЕКТА (27.08, владелец: «на каждом фото по 2 стула — модель думает, что
    стульев 4»). Фото товара «2 шт.» показывает пару; для эталона режем его на предметы по
    белым промежуткам и оставляем ОДИН. Не получилось разделить — отдаём фото как есть."""
    if qty < 2:
        return im
    try:
        import numpy as _np
        a = _np.asarray(im.convert('L'))
        ink = (a < 240).sum(axis=0)
        thr = max(1, int(a.shape[0] * 0.01))
        cols = ink > thr
        segs, st = [], None
        for i, v in enumerate(cols):
            if v and st is None:
                st = i
            elif not v and st is not None:
                if i - st > a.shape[1] * 0.05:
                    segs.append((st, i))
                st = None
        if st is not None and len(cols) - st > a.shape[1] * 0.05:
            segs.append((st, len(cols)))
        if len(segs) < 2:
            return im
        x0, x1 = max(segs, key=lambda s: s[1] - s[0])      # берём самый крупный предмет
        pad = int((x1 - x0) * 0.06)
        rows = _np.where((a < 240).sum(axis=1) > max(1, int(a.shape[1] * 0.01)))[0]
        y0, y1 = (int(rows.min()), int(rows.max()) + 1) if len(rows) else (0, a.shape[0])
        return im.crop((max(0, x0 - pad), max(0, y0 - pad),
                        min(a.shape[1], x1 + pad), min(a.shape[0], y1 + pad)))
    except Exception:
        return im


def _base_role(role: str) -> str:
    """Роль без номера экземпляра: «стул 2» → «стул»; «стол обеденный» остаётся как есть."""
    return re.sub(r'\s+\d+$', '', role or '').strip()


def _base_sku(role: str, skus: dict) -> dict:
    """Товар экземпляра, добитый товаром базовой роли: «стул 2» — вторая штука из комплекта
    «стул», своей карточки у неё нет (name/img/url приходят пустыми) — берём их у базы."""
    inst = skus.get(role) or {}
    base = skus.get(_base_role(role)) or {}
    if not base or base is inst:
        return inst
    out = dict(base)
    out.update({k: v for k, v in inst.items() if v not in (None, '')})
    return out


def _legend(per_cam: list, skus: dict, meta: dict | None = None,
            photos: dict | None = None) -> list:
    """КАРТОЧКА ПРЕДМЕТА ДЛЯ МОДЕЛИ (27.08, владелец: «все метаданные по товарам тоже надо
    отправлять и что где стоит за чем»). Кроме номера и товара идут: измеренные габариты,
    цвет из названия и средний тон, снятый с фотографии товара, координаты и разворот в
    сантиметрах, у какой стены и с каким зазором стоит предмет, на чём он стоит и что рядом,
    и как он виден в каждом кадре — целиком или обрезанным рамкой кадра."""
    merged = {}
    meta = meta or {}
    for idx, anchors in enumerate(per_cam):
        for a in anchors:
            role = a['role']
            sku = _base_sku(role, skus)
            m = meta.get(role) or {}
            it = merged.setdefault(a['n'], {
                'id': a['n'], 'type': role,
                'product': a.get('name') or sku.get('name') or '—',
                'size_cm': None, 'in_view_1': 'absent', 'in_view_2': 'absent'})
            if sku.get('w'):
                it['size_cm'] = f"{round(sku['w'])}x{round(sku.get('d') or 0)}" + \
                                (f"x{round(sku['h'])}" if sku.get('h') else '')
            if 'position_cm' not in it and m:
                ap = {}
                col = _colour_from_name(it['product'])
                if col:
                    ap['colour_name'] = col
                ph = (photos or {}).get(role)
                hx = _photo_hex(ph) if ph is not None else None
                if hx:
                    ap['colour_hex'] = hx
                if ap:
                    it['appearance'] = ap
                it['position_cm'] = [m['x'], m['y']]
                it['rotation_deg'] = m['rot']
                it['stands'] = (f"вплотную к стене ({m['wall']}), зазор {m['gap']} см"
                                if m['gap'] <= 15 else
                                f"в {m['gap']} см от ближайшей стены ({m['wall']})")
                if m.get('on'):
                    it['support'] = f"стоит на предмете «{m['on']}»"
                if m.get('near'):
                    it['next_to'] = m['near']
            it['in_view_1' if idx == 0 else 'in_view_2'] = 'part' if a.get('cut') else 'whole'
            it[f'in_frame_{idx + 1}'] = {'x_pct': round(a['x'] * 100), 'y_pct': round(a['y'] * 100)}
    out, first = [], {}
    for k in sorted(merged):
        it = merged[k]
        key = it['product']
        if key != '—' and key in first:
            it['same_product_as'] = first[key]      # «стул 2» = вторая штука комплекта «стул»
            base = next(x for x in out if x['id'] == first[key])
            base['quantity_in_room'] = base.get('quantity_in_room', 1) + 1
        else:
            first[key] = it['id']
        out.append(it)
    return out


# ЦЕНА КАЖДОГО ПЛАТНОГО КАДРА (T-20261109-28): на каждый вызов шлюза картинок (`gpt_edit`, `_chat_edit`) — строка JSON в
# `~/scout-scenes/photo-cost.jsonl`: модель, размер, качество, сколько картинок ушло, `usage`/id генерации из ответа шлюза, баланс
# до и после и разница `cost_usd` (`balance_delta`). Баланс ДО — параллельно запросу (шлюз списывает по готовности, кадр идёт 40+ с),
# ПОСЛЕ — в фоновом потоке через паузу: ответ человеку не ждёт. Разница баланса — общий счёт ключа: шли параллельно другие вызовы
# этого процесса — `overlap: true` (чужие процессы видит отчёт `tools/ops/photo-cost.py` по пересечению окон). Отчёт — там же.
PHOTO_COST_LOG = os.environ.get('PHOTO_COST_LOG', os.path.expanduser('~/scout-scenes/photo-cost.jsonl'))
_PC_SETTLE_S = float(os.environ.get('PHOTO_COST_SETTLE_S', '2.5'))   # баланс шлюза обновляется не мгновенно (trial_hero: 2 с)
_PC_LOCK = threading.Lock()
_PC_STATE = {'active': 0, 'seq': 0}      # активные платные вызовы процесса (до замера ПОСЛЕ включительно) и счётчик стартов
_PC_TLS = threading.local()              # запись текущего вызова: в неё `_pc_seen` кладёт usage и заголовки ответа
_PC_THREADS: list = []
_PC_LABELS = {'trial_hero': 'hero'}      # метка по имени скрипта, если вызывающий её не дал


def _pc_label(explicit) -> str:
    if explicit:
        return str(explicit)
    if os.environ.get('PHOTO_COST_LABEL'):
        return os.environ['PHOTO_COST_LABEL']
    base = os.path.splitext(os.path.basename(sys.argv[0] if sys.argv and sys.argv[0] else ''))[0] or 'other'
    return _PC_LABELS.get(base, base)


def _pc_find(obj, names: tuple, depth: int = 0):
    """Первое значение по одному из ключей `names` в ответе шлюза (вглубь до 6 уровней; длинные строки — base64 — мимо)."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in names and not isinstance(v, (dict, list)):
                return v
        for v in obj.values():
            if isinstance(v, (dict, list)):
                f = _pc_find(v, names, depth + 1)
                if f is not None:
                    return f
    elif isinstance(obj, list):
        for v in obj[:20]:
            f = _pc_find(v, names, depth + 1)
            if f is not None:
                return f
    return None


def _pc_strip(obj, depth: int = 0):
    """Ответ шлюза без картинок: строки длиннее 300 знаков (base64) режутся, глубина ≤ 6."""
    if depth > 6:
        return '…'
    if isinstance(obj, dict):
        return {k: _pc_strip(v, depth + 1) for k, v in list(obj.items())[:40]}
    if isinstance(obj, list):
        return [_pc_strip(v, depth + 1) for v in obj[:10]]
    if isinstance(obj, str) and len(obj) > 300:
        return obj[:60] + f'…[{len(obj)} зн.]'
    return obj


def _pc_seen(headers, j=None) -> None:
    """Из ответа шлюза — в запись текущего вызова: служебные заголовки, `usage`, id генерации и цену, если шлюз их отдал.
    Вне записанного вызова — ничего. Сбой разбора — строка в лог, ответ человеку не ломает."""
    rec = getattr(_PC_TLS, 'rec', None)
    if rec is None:
        return
    try:
        hs = {}
        for k, v in (headers.items() if headers is not None else []):
            kl = str(k).lower()
            if kl != 'set-cookie' and (kl.startswith(('x-', 'openai-')) or 'generation' in kl or 'request-id' in kl):
                hs[kl] = str(v)[:200]
        if hs:
            rec['headers'] = dict(list(hs.items())[:40])
        gen = next((v for k, v in hs.items() if 'generation' in k), None)
        if isinstance(j, dict):
            if j.get('usage') is not None:
                rec['usage'] = _pc_strip(j['usage'])
            meta = {k: v for k, v in j.items() if k not in ('data', 'choices', 'usage')}
            msg = ((j.get('choices') or [{}])[0] or {}).get('message') if isinstance(j.get('choices'), list) else None
            if isinstance(msg, dict):
                meta.update({f'message.{k}': v for k, v in msg.items() if k not in ('images', 'content')})
            if meta:
                rec['resp_meta'] = _pc_strip(meta)
            gid = j.get('id') if isinstance(j.get('id'), str) and j['id'].startswith('gen') else None
            gen = gen or gid or _pc_find(j, ('generationId', 'generation_id'))
            cost = _pc_find(j, ('cost', 'marketCost', 'market_cost'))
            try:
                if cost is not None:
                    rec['gateway_cost_usd'] = float(cost)
            except (TypeError, ValueError):
                rec['gateway_cost_raw'] = str(cost)[:80]
        if gen:
            rec['generation_id'] = str(gen)[:120]
    except Exception as e:  # noqa: BLE001 — учёт цены не роняет кадр; причина — в лог
        print(f'ЦЕНА ФОТО: ответ шлюза не разобран — {type(e).__name__}: {e}', flush=True)


def _pc_bal():
    try:
        return gw_credits(max_age_s=0)
    except Exception as e:  # noqa: BLE001
        print(f'ЦЕНА ФОТО: баланс не узнан — {type(e).__name__}: {e}', flush=True)
        return None


def _pc_write(rec: dict) -> None:
    path = PHOTO_COST_LOG
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    line = json.dumps(rec, ensure_ascii=False, default=str)
    with _PC_LOCK, open(path, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def _pc_finish(rec: dict, th0, box: dict, seq0: int) -> None:
    """Фоновый хвост записи: пауза → баланс ПОСЛЕ → разница → строка в журнал. Ошибка — в лог, не наружу."""
    try:
        time.sleep(_PC_SETTLE_S)
        th0.join(timeout=15)
        bal0, bal1 = box.get('bal0'), _pc_bal()
        with _PC_LOCK:
            if _PC_STATE['seq'] != seq0:          # за наше окно стартовал другой платный вызов — разница общая
                rec['overlap'] = True
        rec.update(bal0=bal0, bal1=bal1, t_bal1=round(time.time(), 3))
        if bal0 is not None and bal1 is not None:
            d = round(bal0 - bal1, 6)
            rec['delta_usd'] = d
            if d > 0:
                rec.update(cost_usd=d, cost_source='balance_delta')
            else:
                rec['cost_note'] = 'баланс не уменьшился: не успел обновиться, пополнение или отказ без списания'
        else:
            rec['cost_note'] = 'баланс не узнать (нет сети или ключа)'
        _pc_write(rec)
    except Exception as e:  # noqa: BLE001 — запись цены не должна ронять службу
        print(f'ЦЕНА ФОТО: запись не сделана — {type(e).__name__}: {e} | {json.dumps(rec, default=str)[:300]}', flush=True)
    finally:
        with _PC_LOCK:
            _PC_STATE['active'] -= 1


def photo_cost_wait(timeout: float = 30.0) -> None:
    """Дождаться фоновых записей цены (тесты, скрипты перед выходом)."""
    end = time.time() + timeout
    for t in list(_PC_THREADS):
        t.join(timeout=max(0.0, end - time.time()))
    with _PC_LOCK:
        _PC_THREADS[:] = [t for t in _PC_THREADS if t.is_alive()]


def _photo_cost(fn):
    """Обёртка платного вызова шлюза: запись в `PHOTO_COST_LOG`. Необязательные `cost_label=` — кто звал (demo / hero / …) и `cost_tariff=` — тариф фото (поле `tariff` строки, T-20261117-03);
    без него — `PHOTO_COST_LABEL` из окружения или имя скрипта. Вложенный вызов (gpt_edit → _chat_edit) пишется один раз."""
    import functools
    import inspect
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrap(*a, cost_label=None, cost_tariff=None, **kw):
        if getattr(_PC_TLS, 'rec', None) is not None:
            return fn(*a, **kw)
        try:
            ba = sig.bind(*a, **kw)
            ba.apply_defaults()
            ar = ba.arguments
        except TypeError:
            return fn(*a, **kw)                   # неверные аргументы — пусть падает сам вызов, платного запроса не будет
        t0 = time.time()
        rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t0)), 'label': _pc_label(cost_label),
               'fn': fn.__name__, 'model': ar.get('model'), 'size': ar.get('size'), 'quality': ar.get('quality'),
               'n_images': len(ar.get('images') or []), 'mask': ar.get('mask') is not None, 'pid': os.getpid(),
               't_start': round(t0, 3)}
        if cost_tariff:                               # тариф фото (T-20261117-03): у строки без поля тариф — прежний (standard)
            rec['tariff'] = str(cost_tariff)
        with _PC_LOCK:
            rec['overlap'] = _PC_STATE['active'] > 0
            _PC_STATE['active'] += 1
            _PC_STATE['seq'] += 1
            seq0 = _PC_STATE['seq']
        box: dict = {}
        th0 = threading.Thread(target=lambda: box.__setitem__('bal0', _pc_bal()), name='photo-cost-bal0')
        try:
            th0.start()
        except Exception as e:  # noqa: BLE001
            print(f'ЦЕНА ФОТО: поток баланса ДО не запущен — {e}', flush=True)
        _PC_TLS.rec = rec
        try:
            out = fn(*a, **kw)
            rec['ok'] = True
            return out
        except BaseException as e:
            rec.update(ok=False, error=f'{type(e).__name__}: {str(e)[:200]}')
            raise
        finally:
            _PC_TLS.rec = None
            rec['t_end'] = round(time.time(), 3)
            rec['dur_s'] = round(rec['t_end'] - t0, 1)
            th = threading.Thread(target=_pc_finish, args=(rec, th0, box, seq0), name='photo-cost')
            try:
                th.start()                            # не daemon: короткий скрипт дождётся записи при выходе
                with _PC_LOCK:
                    _PC_THREADS[:] = [t for t in _PC_THREADS if t.is_alive()] + [th]
            except Exception as e:  # noqa: BLE001
                print(f'ЦЕНА ФОТО: фоновый замер не запущен — {e}', flush=True)
                with _PC_LOCK:
                    _PC_STATE['active'] -= 1
    return wrap


@_photo_cost
def _chat_edit(images: list, prompt: str, model: str) -> Image.Image:
    """Google-модели картинок живут на шлюзе не в /images/edits, а в /chat/completions: картинки
    уходят частями сообщения, ответ приходит с полем images. Нужно, чтобы сравнивать модели на
    ОДНОМ и том же макете (владелец 27.08: «может, другую модель пробовать»)."""
    import base64
    parts = [{'type': 'text', 'text': prompt}]
    for im in images:
        buf = io.BytesIO()
        im.convert('RGB').save(buf, 'JPEG', quality=92)
        parts.append({'type': 'image_url', 'image_url': {
            'url': 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()}})
    body = {'model': model, 'messages': [{'role': 'user', 'content': parts}],
            'modalities': ['image', 'text']}
    req = urllib.request.Request(CHAT_URL, json.dumps(body).encode(),
                                 {'Authorization': 'Bearer ' + gw_key(),
                                  'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=_GW_TIMEOUT) as r:
            j = json.loads(r.read())
            _pc_seen(r.headers, j)
    except urllib.error.HTTPError as e:
        _pc_seen(e.headers)
        if e.code == 402:
            raise NoCreditsError(NO_CREDITS_TEXT) from None
        raise
    msg = (j.get('choices') or [{}])[0].get('message') or {}
    for im in (msg.get('images') or []):
        u = (im.get('image_url') or {}).get('url', '') if isinstance(im, dict) else ''
        if u.startswith('data:'):
            return Image.open(io.BytesIO(base64.b64decode(u.split(',', 1)[1]))).convert('RGB')
    raise SystemExit(f'шлюз не вернул картинку: {json.dumps(j)[:300]}')


# ПОТОЛОК ОЖИДАНИЯ ШЛЮЗА КАРТИНОК (13.10). Было 900 с: зависший запрос держал фоновое
# задание живым четверть часа, страница всё это время спрашивала «готово?» и в итоге писала
# «сервер долго не отвечает» без причины. Нормальный кадр считается 40–50 с, значит 240 —
# это уже поломка, и человеку честнее сказать о ней сразу.
_GW_TIMEOUT = int(os.environ.get('RENDER_GW_TIMEOUT', '240'))


@_photo_cost
def gpt_edit(images: list, prompt: str, size: str = '1024x1536',
             quality: str = 'medium', model: str = 'openai/gpt-image-2',
             mask: Image.Image | None = None) -> Image.Image:
    """Один запрос в модель картинок через шлюз Vercel: несколько картинок + текст → один лист.

    `mask` — для ЛОКАЛЬНОГО РЕМОНТА (28.08): PNG с альфой, ПРОЗРАЧНОЕ = можно перерисовывать.
    По докам OpenAI маска — отдельное multipart-поле и применяется к ПЕРВОМУ изображению;
    это guidance, не пиксельная гарантия — жёсткую фиксацию вне маски делает код (`viz_repair`)."""
    if not model.startswith('openai/'):
        return _chat_edit(images, prompt, model)
    import uuid
    bnd = '----rl' + uuid.uuid4().hex[:16]
    body = b''

    def part(name: str, val: str) -> bytes:
        return (f'--{bnd}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n').encode()

    body += part('model', model) + part('prompt', prompt) + part('size', size) + part('quality', quality)
    for i, im in enumerate(images):
        buf = io.BytesIO()
        im.convert('RGB').save(buf, 'PNG')     # PNG: JPEG мылит тонкие линии и мелкие цифры
        body += (f'--{bnd}\r\nContent-Disposition: form-data; name="image[]"; '
                 f'filename="i{i}.png"\r\nContent-Type: image/png\r\n\r\n').encode()
        body += buf.getvalue() + b'\r\n'
    if mask is not None:
        mb = io.BytesIO()
        mask.save(mb, 'PNG')                     # обязателен PNG с альфа-каналом
        body += (f'--{bnd}\r\nContent-Disposition: form-data; name="mask"; '
                 f'filename="mask.png"\r\nContent-Type: image/png\r\n\r\n').encode()
        body += mb.getvalue() + b'\r\n'
    body += f'--{bnd}--\r\n'.encode()
    req = urllib.request.Request(GATEWAY, data=body, headers={
        'Authorization': f'Bearer {gw_key()}',
        'Content-Type': f'multipart/form-data; boundary={bnd}'})
    # ПРИЧИНА ОТКАЗА ДОЛЖНА БЫТЬ ВИДНА (01.09: владелец получил «не хватает денег», а в логе —
    # только код 502). `urlopen` на 4xx/5xx кидает HTTPError и ТЕЛО ответа выбрасывает, а
    # объяснение шлюза лежит именно в теле. Читаем его и кладём в сообщение и в лог.
    try:
        with urllib.request.urlopen(req, timeout=_GW_TIMEOUT) as r:
            j = json.loads(r.read())
            _pc_seen(r.headers, j)
    except urllib.error.HTTPError as e:
        _pc_seen(e.headers)
        try:
            body = e.read().decode('utf-8', 'replace')[:600]
        except Exception:  # noqa: BLE001
            body = ''
        print(f'ШЛЮЗ ОТКАЗАЛ: HTTP {e.code} {e.reason} | модель {model}, размер {size}, '
              f'качество {quality} | ответ: {body}', flush=True)
        if e.code == 402:
            raise NoCreditsError(NO_CREDITS_TEXT) from None
        raise SystemExit(f'шлюз отказал (HTTP {e.code}): {body[:300]}') from None
    b64 = (j.get('data') or [{}])[0].get('b64_json')
    if not b64:
        print(f'ШЛЮЗ БЕЗ КАРТИНКИ: {json.dumps(j)[:400]}', flush=True)
        raise SystemExit(f'шлюз не вернул картинку: {json.dumps(j)[:300]}')
    import base64
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert('RGB')


def photo_outcome(e: BaseException) -> str:
    """Исход задания «Сделать реалистичнее» одной меткой без пробелов — для строки ФОТО-ЗАМЕР (photo-speed-monitor-01)."""
    s = str(e)
    if isinstance(e, NoCreditsError):
        return 'нет_денег'
    m = re.search(r'HTTP (\d{3})', s)
    if m:
        return f'шлюз_{m.group(1)}'
    if 'не вернул картинку' in s:
        return 'шлюз_пусто'
    if isinstance(e, TimeoutError) or 'timed out' in s:
        return 'таймаут'
    if 'разделительную полосу' in s:
        return 'полоса'
    return 'другое'


def photo_mark(pm: dict, outcome: str, post: float | None = None) -> None:
    """ОДНА СТРОКА С ДАТОЙ НА ЗАДАНИЕ «Сделать реалистичнее» (photo-speed-monitor-01, T-20261107-37). Журнал сервиса —
    `print` без времени, по нему не понять, за какие сутки задание; эту строку читает `tools/ops/photo-speed.py`.
    Формат: `ГГГГ-ММ-ДД ЧЧ:ММ:СС ФОТО-ЗАМЕР путь=browser|source|server|- подготовка=С модель=С сохранение=С всего=С исход=ok|…[ тариф=mass]` (тариф — только не standard, T-20261117-03),
    «-» — не дошли до шага. `всего` — от начала задания до ответа (или до отказа). Сбой самой строки задание не роняет."""
    try:
        def f(v):
            return '-' if v is None else f'{v:.1f}'
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} ФОТО-ЗАМЕР путь={pm.get('path') or '-'} подготовка={f(pm.get('ours'))} "
              f"модель={f(pm.get('model'))} сохранение={f(post)} всего={f(time.time() - pm['t0'])} исход={outcome}"
              + (f" тариф={pm['tariff']}" if pm.get('tariff') not in (None, 'standard') else ''),   # у standard строка прежняя
              flush=True)
    except Exception as e:  # noqa: BLE001 — учёт не важнее фото; причина — в журнал
        print(f'ФОТО-ЗАМЕР не записан: {e!r}'[:200], flush=True)


def _publish_sources(stamp: str, imgs: dict, prompt: str, legend: list, meta: dict) -> str:
    """СЛУЖЕБНАЯ СТРАНИЦА «ИСХОДНИКИ» (владелец 26.08: «покажи полностью, что отправляешь в GPT и
    в каком виде и какой промпт — результат пока плохой»). Кладём РОВНО то, что ушло в модель:
    каждую картинку запроса, текст промпта и список предметов. Проверяемость важнее аккуратности:
    если кадр плохой, по этой странице видно, виноват вход или модель."""
    d = os.path.join(SRC_DIR, stamp)
    os.makedirs(d, exist_ok=True)
    tiles = []
    for name, im in imgs.items():
        if im is None:
            continue
        im.save(os.path.join(d, f'{name}.jpg'), quality=88)
        tiles.append(f'<figure><a href="{name}.jpg" target="_blank"><img src="{name}.jpg" '
                     f'alt="{name}"></a><figcaption>{name} · {im.width}×{im.height}</figcaption></figure>')
    open(os.path.join(d, 'prompt.txt'), 'w', encoding='utf-8').write(prompt)
    open(os.path.join(d, 'legend.json'), 'w', encoding='utf-8').write(
        json.dumps(legend, ensure_ascii=False, indent=1))
    # МАШИНОЧИТАЕМАЯ СВОДКА ЗАПРОСА (план paid-path-speed). `meta` до сих пор попадала только в
    # html-страницу — человеку видно, коду нет. А от неё зависит решение: переиспользовать этот
    # лист в платной генерации или пересобрать (качество мешей, размер, стиль).
    open(os.path.join(d, 'meta.json'), 'w', encoding='utf-8').write(
        json.dumps(meta, ensure_ascii=False, indent=1))
    import html as _h
    page = (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex"><title>Исходники запроса</title><style>'
        'body{margin:0;background:#fff;color:#1A1F1C;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto}'
        '.w{max-width:1200px;margin:0 auto;padding:16px}'
        'h1{font-size:22px;margin:4px 0 2px}.m{color:#5C655E;font-size:14px;margin-bottom:14px}'
        '.g{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}'
        'figure{margin:0}img{width:100%;border:1px solid #E4E6E2;border-radius:8px;display:block}'
        'figcaption{font-size:13px;color:#5C655E;margin-top:5px}'
        'pre{white-space:pre-wrap;background:#FAF8F3;border:1px solid #E4E6E2;border-radius:8px;'
        'padding:12px;font-size:13px;overflow:auto;max-height:60vh}'
        'h2{font-size:17px;margin:22px 0 8px}</style></head><body><div class="w">'
        f'<h1>Что уходит в модель</h1><div class="m">{_h.escape(json.dumps(meta, ensure_ascii=False))}</div>'
        f'<div class="g">{"".join(tiles)}</div>'
        f'<h2>Промпт</h2><pre>{_h.escape(prompt)}</pre>'
        # Блок списка предметов показываем ТОЛЬКО когда он реально уходит в промпт. В режиме
        # ремонта (`improve_mode`) списка нет — сцена уже собрана, модели незачем знать
        # координаты; пустой раздел на странице врал бы про содержимое запроса (владелец 01.09).
        + (f'<h2>Список предметов (уходит в промпт)</h2>'
           f'<pre>{_h.escape(json.dumps(legend, ensure_ascii=False, indent=1))}</pre>'
           if legend else '')
        + '</div></body></html>')
    open(os.path.join(d, 'index.html'), 'w', encoding='utf-8').write(page)
    # ДОСТАВКА НА ПРОД, как у кадров (01.09). DEV-рендер пишет исходники к себе, а ссылку отдаёт
    # прод-URL — и страница честно возвращала 404: у кадров доставка есть (`FRAME_PUSH`), у
    # исходников её не было. Ссылка, которая не открывается, хуже отсутствующей.
    push = os.environ.get('SRC_PUSH')
    if push:
        import subprocess as _sp
        _sp.run(['scp', '-q', '-r', '-o', 'BatchMode=yes', d, push], timeout=180, check=False)
    _src_index()
    if push:
        # ОГЛАВЛЕНИЕ СЧИТАЕТ ТА МАШИНА, ЧЕЙ КАТАЛОГ ОНО ОПИСЫВАЕТ. Раньше сюда клался список,
        # собранный DEV-рендером по СВОИМ папкам, и он затирал прод-овый. Но фоновая платная
        # генерация выполняется прод-сервисом и пишет папку по id задания — такая папка есть
        # только на проде и из списка пропадала: 02.09 владелец не нашёл на странице свою
        # оплаченную генерацию, хотя файлы лежали на месте. Теперь прод пересобирает список сам.
        import subprocess as _sp2
        host, _, remote = push.partition(':')
        rdir = remote.rstrip('/')
        script = os.path.dirname(rdir) + '/src_index.py'
        _sp2.run(['scp', '-q', '-o', 'BatchMode=yes',
                  os.path.join(os.path.dirname(os.path.abspath(__file__)), 'src_index.py'),
                  f'{host}:{script}'], timeout=60, check=False)
        _sp2.run(['ssh', '-o', 'BatchMode=yes', host, f'python3 {script} {rdir}'],
                 timeout=60, check=False)
    return (PUBLIC_BASE + SRC_URL + '/' + stamp + '/') if PUBLIC_BASE else d


def _improve_cache(src_id, res: dict | None = None):
    """Кеш результата улучшения по `src_id`: пишем рядом с исходником запроса.

    Ключ — id исходника: он однозначно описывает, ЧТО ушло в модель (лист, эталоны, промпт).
    Тот же исходник → тот же ответ; повторный запрос не платит второй раз."""
    if not src_id:
        return None
    path = os.path.join(SRC_DIR, str(src_id), 'result.json')
    if res is None:
        try:
            return json.load(open(path, encoding='utf-8'))
        except Exception:  # noqa: BLE001
            return None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump(res, open(path, 'w', encoding='utf-8'), ensure_ascii=False)
        push = os.environ.get('SRC_PUSH')
        if push:
            import subprocess as _sp
            # папкой (-r): у листа из кадров браузера (`bf-…`) папки на сервере ещё нет — файл в несуществующую не ложится (17.10)
            _sp.run(['scp', '-q', '-r', '-o', 'BatchMode=yes', os.path.dirname(path),
                     push.rstrip('/') + '/'], timeout=60, check=False)
    except Exception as e:  # noqa: BLE001 — кеш не должен ронять ответ
        print(f'  кеш улучшения не записан: {str(e)[:80]}')
    return None


def _src_index() -> None:
    """РЕЕСТР ЧЕРНОВИКОВ ДЛЯ РАССЛЕДОВАНИЯ (владелец 01.09: «черновик от пользователя скрываешь,
    но обязательно сохраняешь; по моей просьбе в любой момент дай ссылку, чтобы я посмотрел,
    что уходило в модель»). Каждая генерация уже кладёт свою папку с листом, эталонами и
    промптом; здесь собираем оглавление, чтобы не искать папки руками."""
    try:
        rows = []
        for name in sorted(os.listdir(SRC_DIR), reverse=True):
            d = os.path.join(SRC_DIR, name)
            if not os.path.isdir(d):
                continue
            # СТИЛЬ БЕРЁМ ИЗ САМОГО ПРОМПТА, А НЕ ИЗ ПОДПИСИ (01.09): в промпте он не «заявлен»,
            # а фактически отправлен — именно это и надо видеть при разборе «почему все стили
            # получились одинаковыми».
            style = ''
            try:
                _m = json.load(open(os.path.join(d, 'meta.json'), encoding='utf-8'))
                style = (_m.get('стиль') or '') if isinstance(_m, dict) else ''
                if style == '—':
                    style = ''
            except Exception:  # noqa: BLE001 — старая папка без сводки: разбираем промпт
                pass
            try:
                txt = open(os.path.join(d, 'prompt.txt'), encoding='utf-8').read()
                for k, ru in (('INDUSTRIAL LOFT', 'лофт'), ('SOFT MINIMALIST', 'минимализм'),
                              ('NEOCLASSICAL', 'неоклассика'), ('CONTEMPORARY', 'современный')):
                    if k in txt:
                        style = ru
                        break
            except Exception:  # noqa: BLE001
                pass
            sheet = os.path.join(d, '1-ОТПРАВЛЯЕМ-лист-двух-видов.jpg')
            sig = ''
            if os.path.exists(sheet):
                import hashlib
                sig = hashlib.md5(open(sheet, 'rb').read()).hexdigest()[:8]
            ts = time.strftime('%d.%m %H:%M', time.localtime(os.path.getmtime(d)))
            rows.append(f'<tr><td><a href="{name}/">{name}</a></td>'
                        f'<td>{style or "—"}</td><td><code>{sig or "—"}</code></td>'
                        f'<td>{ts}</td></tr>')
        html = ('<!doctype html><meta charset=utf-8><title>Черновики запросов</title>'
                '<style>body{font:15px system-ui;padding:24px;max-width:820px;margin:0 auto}'
                'table{border-collapse:collapse;width:100%}td,th{padding:8px 10px;'
                'border-bottom:1px solid #e7e5e4;text-align:left}a{color:#9a5a3d}</style>'
                '<h1>Черновики запросов к модели</h1>'
                '<p>Что именно ушло в модель: склеенный лист двух ракурсов, лист эталонов '
                'товаров и полный текст промпта. Служебная страница, покупателю не показывается.</p>'
                '<p>Колонка «сцена» — отпечаток отправленного листа. Одинаковый отпечаток у '
                'разных стилей означал бы, что в модель ушла одна и та же сцена.</p>'
                '<table><tr><th>Запрос</th><th>Стиль</th><th>Сцена</th><th>Когда</th></tr>'
                + ''.join(rows) + '</table>')
        open(os.path.join(SRC_DIR, 'index.html'), 'w', encoding='utf-8').write(html)
    except Exception as e:  # noqa: BLE001 — оглавление не должно ронять публикацию
        print(f'  оглавление черновиков не собралось: {str(e)[:80]}')


STYLE_HINT = {
    'сканди': 'Scandinavian: light oak floor, white and warm-grey walls, soft daylight, matte '
              'natural textures, minimal decor, one or two live plants',
    'лофт': 'Loft: exposed brick or concrete accent wall, dark metal, aged wood, warm industrial '
            'lighting, no glossy surfaces',
    'минимализм': 'Minimalism: neutral monochrome palette, clean lines, no visible clutter, '
                  'hidden storage, calm even lighting',
    'неоклассика': 'Neoclassic: light wall panelling and mouldings, symmetric composition, warm '
                   'brass details, textile with subtle sheen',
    'джапанди': 'Japandi: pale wood and warm beige, low furniture, natural linen, paper-diffused '
                'light, very restrained decor',
    'современный': 'Contemporary: warm neutral palette, mixed wood and matte black details, '
                   'layered lighting, uncluttered surfaces',
}
# КОРОТКОЕ ОПИСАНИЕ РОЛИ ДЛЯ ЗРЯЧЕЙ МОДЕЛИ (26.08): без него она путала журнальный столик с
# обеденным и стеллаж с тумбой — проверено на кадре «от входа». С описанием попадает.
ROLE_HINT = {
    'диван': 'большой мягкий диван', 'диван 2': 'второй диван', 'кресло': 'кресло',
    'столик': 'низкий журнальный столик перед диваном', 'ковёр': 'ковёр на полу',
    'тв-тумба': 'низкая тумба под телевизором', 'тв': 'телевизор на стене',
    'стеллаж': 'высокий открытый стеллаж/шкаф с полками', 'комод': 'комод',
    'витрина': 'витрина со стеклом', 'торшер': 'напольный светильник на ножке',
    'пуф': 'пуф', 'кашпо': 'растение в горшке', 'стул': 'обеденный стул',
    'стол обеденный': 'обеденный стол', 'банкетка': 'банкетка', 'приставной': 'приставной столик',
}
VISION_MODEL = os.environ.get('VISION_MODEL', 'openai/gpt-4.1-mini')
CHAT_URL = 'https://ai-gateway.vercel.sh/v1/chat/completions'


def refine_anchors(img: Image.Image, an: list, all_skus: dict | None = None) -> list:
    """УТОЧНЯЕМ ЯКОРЯ ПО ГОТОВОМУ КАДРУ (владелец 26.08: «цифры все неверно обозначены»).

    Наши координаты точны для НАШЕЙ сцены, но модель перерисовывает комнату и мелкие предметы
    (торшер, тумба, стеллаж) сдвигает — значок повисал не на том предмете. Поэтому спрашиваем
    зрячую модель, где предмет на ИТОГОВОМ кадре, и берём её точку, только если она недалеко от
    нашей: так уходит грубая ошибка, но не появляется выдумка на пустом месте.
    """
    roles = [a['role'] for a in an if a.get('name')]
    if not roles:
        return an
    extra = [r for r in (all_skus or {}) if r not in roles and (all_skus[r] or {}).get('name')]
    ask = roles + extra          # спрашиваем и про то, чего наша сцена в кадре не видит:
                                 # модель дорисовывает ковёр и мелочь, а якоря им взяться неоткуда
    import base64
    buf = io.BytesIO()
    img.convert('RGB').save(buf, 'JPEG', quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode()
    body = {'model': VISION_MODEL, 'max_tokens': 700, 'messages': [{'role': 'user', 'content': [
        {'type': 'text', 'text': 'Найди на этом фото интерьера предметы: ' + ', '.join(ask) +
         '. Ответь ТОЛЬКО JSON-массивом [{"role":"диван","x":0.31,"y":0.65}] — x и y это доли '
         'ширины и высоты кадра, точка в центре видимой части предмета. Предмет не виден — не '
         'включай его в ответ.'},
        {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + b64}}]}]}
    try:
        req = urllib.request.Request(CHAT_URL, data=json.dumps(body).encode(),
                                     headers={'Authorization': f'Bearer {gw_key()}',
                                              'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=90) as r:
            txt = json.loads(r.read())['choices'][0]['message']['content'] or ''
        m = re.search(r'\[.*\]', txt, re.S)
        found = {d.get('role'): d for d in json.loads(m.group(0))} if m else {}
    except Exception:
        return an
    def ok(d):
        return (isinstance(d.get('x'), (int, float)) and isinstance(d.get('y'), (int, float))
                and 0 <= float(d['x']) <= 1 and 0 <= float(d['y']) <= 1)
    out = []
    for a in an:
        d = found.get(a['role'])
        b = dict(a)
        if d and ok(d):
            dx, dy = float(d['x']) - a['x'], float(d['y']) - a['y']
            if (dx * dx + dy * dy) ** 0.5 < 0.28:
                b['x'], b['y'] = round(float(d['x']), 4), round(float(d['y']), 4)
                b['refined'] = True
        out.append(b)
    # предмет, которого наша сцена в кадре не видела, а модель нарисовала (частый случай — ковёр)
    have = {a['role'] for a in an}
    n = max([a.get('n') or 0 for a in an] or [0])
    for role in extra:
        d = found.get(role)
        if not d or not ok(d):
            continue
        sku = (all_skus or {}).get(role) or {}
        n += 1
        out.append({'role': role, 'x': round(float(d['x']), 4), 'y': round(float(d['y']), 4),
                    'n': n, 'name': sku.get('name'), 'price': sku.get('price'),
                    'url': sku.get('url'), 'img': sku.get('img'), 'shop': sku.get('shop'),
                    'refined': True, 'added': True})
    return out


def _b64(img, q: int = 78) -> str:
    import base64
    buf = io.BytesIO()
    img.convert('RGB').save(buf, 'JPEG', quality=q)
    return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()


def _ask(content: list, max_tokens: int = 900) -> str:
    body = {'model': VISION_MODEL, 'max_tokens': max_tokens,
            'messages': [{'role': 'user', 'content': content}]}
    req = urllib.request.Request(CHAT_URL, data=json.dumps(body).encode(),
                                 headers={'Authorization': f'Bearer {gw_key()}',
                                          'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())['choices'][0]['message']['content'] or ''


def refine_pair(pieces: list, per_cam: list, skus: dict, marks: list,
                verify: bool = True, photos_by_role: dict | None = None) -> list:
    """ЯКОРЯ: РАМКА + ПРОВЕРКА ВЫРЕЗКОЙ (26.08, владелец: «надписи не соответствуют на обоих фото»).

    Одной точки мало: модель уверенно называет координату «где-то там», и значок садится на чужой
    предмет. Поэтому два шага. Первый — просим РАМКУ каждого предмета (рамку модель ставит точнее
    точки). Второй — вырезаем эти рамки и спрашиваем по каждой: что на ней? Совпало — значок
    остаётся, не совпало — значка не будет вовсе. Лучше меньше значков, чем неверные.
    """
    names, order = {}, []
    for an in per_cam:
        for a in an:
            if a.get('name') and a['role'] not in names:
                names[a['role']] = a['name']
                order.append(a['role'])
    if not names:
        return per_cam
    listing = '; '.join(f'{r} — {ROLE_HINT.get(r.split(" ")[0], r)}' for r in order)
    content = [{'type': 'text', 'text':
                f'Ниже {len(pieces)} фотографии одной комнаты с разных точек. Предметы: {listing}.\n'
                'Для КАЖДОЙ фотографии верни рамки найденных предметов. Ответ — СТРОГО JSON '
                '{"1":[{"role":"диван","box":[x0,y0,x1,y1]}],"2":[...]}, координаты — доли ширины '
                'и высоты этой фотографии, 0..1. Предмет не виден — пропусти его. Не путай '
                'журнальный столик с обеденным столом и стеллаж с тумбой.'}]
    content += [{'type': 'image_url', 'image_url': {'url': _b64(p)}} for p in pieces]
    def _hide(cams_anchors):
        # НЕ СМОГЛИ ПОДТВЕРДИТЬ — ЗНАЧКА НЕТ (разбор Codex 27.08: раньше при сбое проверки
        # показывались сырые координаты нашей сцены, и значок садился на чужой предмет).
        out = []
        for an in cams_anchors:
            out.append([dict(a, unverified=True) if a.get('name') else dict(a) for a in an])
        return out

    try:
        m = re.search(r'\{.*\}', _ask(content), re.S)
        data = json.loads(m.group(0)) if m else {}
        if not data:
            return _hide(per_cam)
    except Exception:
        return _hide(per_cam)

    # ——— шаг 2: вырезаем предложенные рамки и просим модель назвать, что на каждой
    crops, meta = [], []
    for i, piece in enumerate(pieces, 1):
        for d in (data.get(str(i)) or []):
            b = d.get('box') if isinstance(d, dict) else None
            if not (isinstance(b, list) and len(b) == 4):
                continue
            try:
                x0, y0, x1, y1 = [float(v) for v in b]
            except Exception:
                continue
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                continue
            if (x1 - x0) * (y1 - y0) > 0.75:
                continue
            W, H = piece.size
            pad = 0.02
            box = (int(max(0, x0 - pad) * W), int(max(0, y0 - pad) * H),
                   int(min(1, x1 + pad) * W), int(min(1, y1 + pad) * H))
            crop = piece.crop(box)
            crop.thumbnail((320, 320))
            crops.append(crop)
            meta.append({'view': i, 'role': d.get('role'),
                         'x': round((x0 + x1) / 2, 4), 'y': round((y0 + y1) / 2, 4)})
    ok = set()
    if crops and not verify:
        ok = set(range(len(meta)))
    elif crops:
        # пары «вырезка из кадра + эталонное фото товара»: спрашиваем не класс, а тот ли это товар
        pairs, order_idx = [], []
        for k, c in enumerate(crops):
            ph = photos_by_role.get(meta[k]['role']) if photos_by_role else None
            pairs.append((c, ph))
            order_idx.append(k)
        vc = [{'type': 'text', 'text':
               f'Ниже {len(pairs)} пар изображений. В каждой паре: (1) вырезка из фотографии '
               'интерьера, (2) фотография товара из каталога (если есть). Ответь для каждой пары '
               'одним словом: "да" — на вырезке тот же предмет того же типа, цвета и формы, что на '
               'фотографии товара; "нет" — другой предмет, другой цвет или это вообще не мебель. '
               'Ответ — СТРОГО JSON-массив строк по числу пар, по порядку.'}]
        for c, ph in pairs:
            vc.append({'type': 'image_url', 'image_url': {'url': _b64(c, 70)}})
            if ph is not None:
                vc.append({'type': 'image_url', 'image_url': {'url': _b64(ph, 70)}})
        try:
            m2 = re.search(r'\[.*\]', _ask(vc, 400), re.S)
            said = json.loads(m2.group(0)) if m2 else []
            if not said:
                return _hide(per_cam)
            for k, val in enumerate(said[:len(meta)]):
                if str(val).strip().lower().startswith('да'):
                    ok.add(k)
        except Exception:
            return _hide(per_cam)               # проверка не удалась — значков не показываем
    else:
        return _hide(per_cam)

    out = []
    for i, an in enumerate(per_cam, 1):
        found = {meta[k]['role']: meta[k] for k in ok if meta[k]['view'] == i}
        res, seen, n = [], set(), 0
        for a in an:
            b = dict(a)
            d = found.get(a['role'])
            if d:
                b['x'], b['y'], b['refined'] = d['x'], d['y'], True
                res.append(b)
            elif a.get('name'):
                b['unverified'] = True          # не подтверждено — значка не будет
                res.append(b)
            else:
                res.append(b)
            seen.add(a['role'])
            n = max(n, b.get('n') or 0)
        for role, d in found.items():
            if role in seen:
                continue
            sku = _base_sku(role, skus or {})
            n += 1
            res.append({'role': role, 'x': d['x'], 'y': d['y'], 'n': n, 'name': names.get(role),
                        'price': sku.get('price'), 'url': sku.get('url'), 'img': sku.get('img'),
                        'shop': sku.get('shop'), 'refined': True, 'added': True})
        out.append(res)
    return out


_T0 = [0.0]


def _sheet_gpt(room, placements, photos, cams, prefix: str, side: int, skus: dict,
               model: str, quality: str = 'medium', refine: bool = True,
               style: str = '') -> list:
    _T0[0] = time.time()
    # `refine` оставлен для отладки: якоря уточняются всегда — владелец 26.08 «надо их точнее
    # расставлять» (цифра стула висела на журнальном столике, у ковра якоря не было вовсе)
    """Полный рецепт трека А: коллажи → номера → эталоны → один запрос → разрез по полосе."""
    import hashlib
    parts, marks, diags, per_cam = [], [], [], []
    numbering: dict = {}
    for cam in cams:
        coll, _d, diag = collage(room, placements, cam, photos, paste=False)
        h = max(2, int(round(side * coll.height / coll.width)))
        coll = coll.resize((side, h))
        coll = _footprints(coll, room, placements, cam)
        sc = compile_scene(room, placements, cam)
        an = anchors(room, placements, cam, skus, sc)
        for a in an:                                   # сквозная нумерация по всем видам
            a['n'] = numbering.setdefault(a['role'], len(numbering) + 1)
        parts.append(coll)
        marks.append(_marked(coll, an, skus, _opening_caps(room), sc['instances'], sc['ids'],
                             photos))
        diags.append(diag)
        per_cam.append(an)
    def stack(imgs):
        if len(imgs) == 1:
            return imgs[0]
        total = sum(p.height for p in imgs) + BAND_PX * (len(imgs) - 1)
        sh = Image.new('RGB', (side, total), BAND_RGB)
        y = 0
        for p in imgs:
            sh.paste(p, (0, y))
            y += p.height + BAND_PX
        return sh
    # ДВА ВИДА — ДВА ЗАПРОСА, КОГДА МОДЕЛЬ ТЕРЯЕТ ПОЛОСУ (27.08). У быстрой mini маджента-полоса
    # часто пропадает, разрез уходит наугад, и сверху второго кадра остаётся полоска первого
    # (владелец: «не вижу второго вида»). Для таких моделей считаем каждый ракурс отдельным
    # запросом параллельно — артефакта шва нет, а по времени даже быстрее.
    # ОДИН ВИД — ОДИН ЗАПРОС (27.08, разбор Codex): на общем листе модель решала две перспективы
    # разом, маджента-полоса для неё не граница, а рисунок, и каждый вид получал половину
    # запрошенного разрешения. Раздельные вызовы идут параллельно, по времени не дороже.
    split_calls = len(cams) > 1 and os.environ.get('SPLIT_VIEWS', '1') == '1'
    sheet, sheet_marks = stack(parts), stack(marks)
    sheet.save(prefix + '-sheet.jpg', quality=92)
    sheet_marks.save(prefix + '-marked.jpg', quality=92)
    ident = _identity([a for an in per_cam for a in an], photos, skus)
    if ident is not None:
        ident.save(prefix + '-identity.jpg', quality=92)
    legend = _legend(per_cam, skus, _room_meta(room, placements), photos)
    t_coll = round(time.time() - _T0[0], 1)      # сцена + коллажи + листы
    # ПОЛНЫЙ РЕЦЕПТ ЗАПРОСА (27.08, владелец прислал прежнюю версию промпта): роль «дизайнер и
    # фотограф», комната зафиксирована, состав проёмов и положение углов — числом на кадр,
    # приоритет источников геометрии, метаданные товара и список запрещённых исходов. Короткий
    # промпт модель читала как пожелание и переставляла мебель «покрасивее».
    def frame_brief(k: int, label: str) -> str:
        corner, ops = _cam_geom(room, cams[k])
        # ЧЕГО В КАДРЕ НЕТ — СПИСКОМ (27.08): «absent» в карточке предмета модель читала как
        # необязательное, и дорисовывала диван, стоящий за спиной камеры.
        here = {a['n'] for a in per_cam[k] if a.get('n')}
        gone = sorted({a['n'] for an in per_cam for a in an if a.get('n')} - here)
        miss = (' The following numbered items are NOT in this frame and must not appear in it: '
                + ', '.join('#' + str(n) for n in gone) + '.') if gone else ''
        return f'{label}: {ops} In this frame {corner}.{miss}\n'

    def legend_for(k: int | None) -> list:
        if k is None:
            return legend
        here = {a['n'] for a in per_cam[k] if a.get('n')}
        out = []
        for it in legend:
            if it['id'] not in here:
                continue
            it = dict(it)
            it['visibility'] = it.get(f'in_view_{k + 1}', 'whole')
            for f in ('in_view_1', 'in_view_2'):
                it.pop(f, None)
            out.append(it)
        return out

    def build_full_prompt(two_views: bool, only: int | None = None) -> str:
        deliver = ('two photographs on one sheet: TOP is view 1, BOTTOM is view 2, with the '
                   'magenta band between them kept exactly as in the input (same position, height '
                   'and colour, nothing drawn on it)' if two_views else
                   'ONE photograph of the same proportions as the input, with no second view, no '
                   'split screen and no magenta band')
        if two_views:
            frames = frame_brief(0, 'TOP frame') + frame_brief(1, 'BOTTOM frame')
        else:
            frames = frame_brief(only or 0, 'This frame')
        return (
            'TASK. You are a photographic materialization renderer, not a designer: you turn OUR '
            '3D layout into a photograph. The furniture is already bought and its arrangement is '
            'decided — you may not redesign it. Replace every grey volume by its real product, '
            'renovate the surfaces of the room around them, and deliver '
            f'{deliver}.\n\n'

            'THE ROOM ITSELF IS FIXED. Image 1 is OUR 3D layout and a locked composition and '
            'perspective guide: every piece of furniture is a plain grey volume standing in its '
            'exact place, at its exact size and rotation; dark outlines separate the volumes from '
            'one another and lighter volumes stand closer to the camera than darker ones. The wall '
            'planes and the vertical corners where walls meet stay at the same place and angle, '
            'the ceiling line and the floor line stay at the same height, the room keeps its '
            'proportions and the camera does not move. You repaint and light the room, you do not '
            'rebuild it.\n\n'

            'INPUT IMAGES. Image 1 — OUR CLEAN 3D LAYOUT: the geometry you must follow, grey '
            'volumes without any markup; this is the picture you repaint. Image 2 — the SAME frame '
            'with service markup: a red number on every item plus its type and size in cm, and the '
            'openings captioned ОКНО (window) and ДВЕРЬ (door) with their size; use it only to '
            'learn WHICH number sits on WHICH volume, and never draw any of that markup. Image 3 — '
            'the reference sheet: the real shop photo of every numbered item, labelled with its '
            'number. Some shop photos sit on a branded background or carry a logo or watermark — '
            'read the product itself and ignore the background, the logo and any lettering; never '
            'copy them into the room.\n\n'

            'READ THE ITEM LIST BEFORE YOU DRAW ANYTHING. "mark_tint" is the average colour of '
            'that product, and the volume on image 2 is tinted with exactly it; "product" is the '
            'exact retail name; '
            '"size_cm" is width x depth x height in centimetres, measured; "appearance" carries the '
            'colour from the retail name and "colour_hex", the average tone measured off the shop '
            'photo; "position_cm" and "rotation_deg" are the coordinates of the item on the floor '
            'plan (origin in a room corner, X across the room, Y into the room) and its rotation, '
            'while "in_frame_N" gives where the centre of that object sits IN FRAME N as percent '
            'of the frame width and height — check your drawing against those percentages; '
            '"stands", "support" and "next_to" say against which wall the item stands and with what '
            'gap, what it stands on, and what stands next to it; "in_view_1" and "in_view_2" say '
            'how the item appears in each frame: whole = draw it fully, part = it is cut by the '
            'edge of the frame, draw only the visible part and never complete it, absent = it is '
            'not in that frame. Scale every item to its own size_cm relative to the room and to the '
            'other items. Mismatched material, colour or scale is a defect.\n\n'

            'GEOMETRY PRIORITY (highest first): the grey volume in image 1 → the item list '
            '(size_cm, position_cm, rotation_deg, stands, next_to) → the shop photo. If they '
            'disagree, the higher source wins.\n\n'

            'FOOTPRINTS. On image 1 a thin dark outline is drawn on the floor around the base of '
            'every object that stands on the floor. The product must fill exactly that outline — '
            'same position, same footprint, same rotation. Never draw the outlines themselves.\n\n'

            'GREY VOLUMES. A grey block is a placeholder: its size, place and rotation are exact, '
            'its surface is not. Draw the real product from image 3 and the item list standing '
            'exactly on that volume — same footprint, same rotation, same distance to the walls '
            'and to its neighbours. The shop photo shows the product from a catalogue angle: do '
            'not copy that angle, turn the product to match the volume.\n\n'

            'IMMUTABLE. Products: no replacing, recolouring, restyling, resizing, moving, rotating '
            'or duplicating; the layout is a strict blueprint, not an inspiration, and an '
            'arrangement that looks unusual is intentional. Room shell: walls, floor, ceiling and '
            'camera stay as they are. Openings: exactly as listed here — never invent, move, add '
            'or remove a window or a door.\n' + frames + '\n'

            'ALLOWED EDITS. Renovate the room in the style below: wall finish and colour, '
            + ('' if floor_note else 'flooring, ') + 'ceiling, skirting, frames and dressing of the given openings. Natural '
            'daylight, soft contact shadows, correct wall-to-floor junctions, vertical lines '
            'vertical' + (', lighting and materials identical in both frames' if two_views else '')
            + '. Wall colour and finish, ' + ('' if floor_note else 'floor material and tone, ') + 'ceiling and skirting are yours '
            'to choose in the style below; curtains or blinds on the given windows and framed wall '
            'art are welcome when they match that style and the colours of the walls and the floor. '
            'No tabletop, shelf, floor or freestanding decor of your own. Every planter and vase '
            'from the list must hold a live plant sized to it.\n\n'

            'ITEM RULES.\n'
            '- A RUG (ковёр) is photographed from above: render it LYING FLAT ON THE FLOOR with '
            'exactly that pattern and colours. Never hang a rug, carpet, textile or any reference '
            'image on a wall, and never invent a second rug.\n'
            '- Some numbers share ONE product (a set of two chairs, for example): such an item has '
            '"same_product_as": N in the list, the base item says "quantity_in_room": N, and the '
            'reference sheet holds ONE card captioned with all its numbers. Draw exactly ONE piece '
            'per number — that many pieces in total, never a pair per number.\n'
            '- An item marked "фото нет" on the reference sheet has no photo: render a plain, '
            'neutral piece of exactly that type and size.\n'
            '- In the layout a blue rectangle on a wall is a WINDOW (render real glass, a frame '
            'and daylight outside, never a blue panel or a picture); a brown rectangle is a DOOR.\n'
            + (tv_note or '') + floor_note + all_note_for(None if two_views else (only or 0)) + '\n'
            + (f'STYLE — {style}: {STYLE_HINT.get(style, "")} It sets finishes, colour, light and '
               'mood only; it never adds or removes objects.\n\n' if style else '')

            + 'ITEMS (JSON; id = the number drawn on the object in image 2; every item on this '
            'list is in '
            'this frame and no other item exists):\n'
            + json.dumps(legend_for(None if two_views else (only or 0)), ensure_ascii=False)
            + '\n\n'

            'INVALID OUTPUT — redo if any of this happens: an item stands anywhere other than on '
            'its grey volume, or is bigger or smaller than it; an item is replaced, recoloured, '
            'restyled or rotated; an object that is not in the list appears; an item shows up in '
            'the wrong frame; a window or a door appears where the list says there is none; the '
            'room shell, the wall corners or the camera move; '
            + ('the magenta band is missing, moved or painted over; ' if two_views else '')
            + 'red numbers, captions or any markup are drawn in the photograph.')

    # ТЕЛЕВИЗОР РИСУЕТ МОДЕЛЬ — ПО ТУМБЕ (владелец 27.08: «где должен быть телевизор в зависимости
    # от тв-тумбы, пусть ИИ рисует»). Своего объекта «тв» в расстановке нет: вешаем экран над
    # тумбой, размер — по её ширине.
    # ПОЛ ЗАСТРОЙЩИКА (demo-06): выбран покупателем и нарисован на кадре — модель его не меняет
    _ftex = (((getattr(room, 'finish', None) or {}).get('floor') or {}).get('tex'))
    floor_note = (f'- FLOOR: the floor is the developer option «{_ftex.get("title") or _ftex.get("id")}» chosen by the buyer and '
                  'already shown in image 1 — keep its pattern, plank direction and tone exactly; never replace the '
                  'flooring.\n') if _ftex else ''
    _wopt = (((getattr(room, 'finish', None) or {}).get('wall') or {}).get('opt'))
    if _wopt:   # стены застройщика (demo-07) — выбраны покупателем, как на кадре
        floor_note += (f'- WALLS: the walls are the developer option «{_wopt.get("title") or _wopt.get("id")}» chosen by the buyer and '
                       'already shown in image 1 (including an accent wall if there is one) — keep their colour and finish.\n')
    tv_note = ''
    tv_num = next((a['n'] for an in per_cam for a in an
                   if a['role'].split(' ')[0] == 'тв-тумба' and a.get('n')), None)
    if tv_num:
        tv_w = int((skus.get('тв-тумба') or {}).get('w') or 0)
        size_hint = f'about {max(90, int(tv_w * 0.85))} cm wide' if tv_w else 'wall-sized to the console'
        tv_note = (f'- Object of type «тв» is the TELEVISION: a modern flat TV hanging on the '
                   f'wall right above console #{tv_num}, {size_hint}, screen off (dark matte). It '
                   'has no product photo on the reference sheet — draw a plain modern TV of that '
                   'size in exactly the place its volume occupies, and nowhere else.\n')
    # ВСЕ ПРОНУМЕРОВАННЫЕ ПРЕДМЕТЫ ОБЯЗАНЫ БЫТЬ В КАДРЕ (27.08): модель роняла диван на одном из
    # видов, и кадр приходил «пустым» по составу.
    def all_note_for(k: int | None) -> str:
        src = per_cam if k is None else [per_cam[k]]
        ns = sorted({a['n'] for an in src for a in an if a.get('n')})
        note = (f'- The photo must contain ALL numbered objects of this frame: '
                f'{", ".join("#" + str(n) for n in ns)}. Do not omit any of them, and draw nothing '
                'else.\n' if ns else '')
        if k is not None:
            # ПОРЯДОК СЛЕВА НАПРАВО И ПО ГЛУБИНЕ — то, что модель может сверить глазами: мировые
            # сантиметры она игнорирует, а «стоит третьим слева» проверяется прямо по картинке.
            lr = sorted(per_cam[k], key=lambda a: a['x'])
            nf = sorted([a for a in per_cam[k] if a.get('depth_cm')], key=lambda a: a['depth_cm'])
            note += ('- Left to right in this frame the objects stand in this order: '
                     + ', '.join(f"#{a['n']} ({a['role']}, centre at {round(a['x'] * 100)}% of the "
                                 f"frame width)" for a in lr) + '.\n')
            if nf:
                note += ('- From nearest to the camera to farthest: '
                         + ', '.join('#' + str(a['n']) for a in nf) + '.\n')
        return note
    two = len(cams) > 1
    prompt = build_full_prompt(two and not split_calls)
    imgs = [sheet, sheet_marks] + ([ident] if ident is not None else [])
    w, h = sheet.size
    size = '1024x1536' if h > w else '1536x1024'
    stamp = hashlib.md5((prefix + str(time.time())).encode()).hexdigest()[:10]
    # НА СТРАНИЦЕ ИСХОДНИКОВ — РОВНО ТО, ЧТО УШЛО В МОДЕЛЬ (владелец 01.09: «в исходнике
    # запроса для GPT я всё увидеть должен»). Раньше выкладывались ПОКАДРОВЫЕ макеты, а в модель
    # уходил СКЛЕЕННЫЙ лист (`imgs = [sheet, sheet_marks, ident]`) — то есть страница показывала
    # похожее, но не то же самое, и по ней нельзя было судить о входе. Теперь первыми идут
    # именно отправленные листы, а покадровые части остаются ниже как разбор.
    src_imgs = {}
    for j, im in enumerate(imgs, start=1):
        src_imgs[f'0-ОТПРАВЛЕНО-в-модель-{j}'] = im
    for i, (cl, mk) in enumerate(zip(parts, marks), start=1):
        src_imgs[f'{i}-вид-{i}-макет-чистый'] = cl
        src_imgs[f'{i}-вид-{i}-макет-с-номерами'] = mk
    src_imgs['9-эталоны-товаров'] = ident
    src_url = _publish_sources(stamp, src_imgs, prompt, legend,
                               {'модель': model, 'размер': size, 'качество': quality,
                                'видов': len(cams), 'стиль': style or '—'})
    _t = time.time()
    if split_calls:
        from concurrent.futures import ThreadPoolExecutor
        def one(k):
            sub = [parts[k], marks[k]] + ([ident] if ident is not None else [])
            w2, h2 = parts[k].size
            return gpt_edit(sub, build_full_prompt(False, k),
                            size=('1024x1536' if h2 > w2 else '1536x1024'),
                            quality=quality, model=model.split('gateway:')[-1])
        with ThreadPoolExecutor(max_workers=len(parts)) as ex:
            outs = list(ex.map(one, range(len(parts))))
        out = outs[0]
    else:
        out = gpt_edit(imgs, prompt, size=size, quality=quality, model=model.split('gateway:')[-1])
    t_model = round(time.time() - _t, 1)
    out.save(prefix + '-final.jpg', quality=94)
    pieces = outs if split_calls else (_split_pair(out) if len(cams) > 1 else [out])
    # УТОЧНЕНИЕ ЯКОРЕЙ ПО ОБОИМ КАДРАМ ПАРАЛЛЕЛЬНО: два последовательных зрячих вызова добавляли
    # к черновику ~8 с, параллельно — вдвое меньше.
    prepared = []
    for cam, piece, diag, an in zip(cams, pieces, diags, per_cam):
        piece = _trim_band(piece)
        piece.save(f'{prefix}-{cam.name}.jpg', quality=92)
        prepared.append((cam, piece, diag, an))
    # ЗНАЧКОВ НА ФОТО БОЛЬШЕ НЕТ (владелец 27.08: «убери значки все с фото, просто ленту с
    # товарами внизу»), поэтому и зрячая проверка координат не нужна — это снимает с черновика
    # самый дорогой шаг после самой генерации (6–17 с). Список товаров кадра остаётся: он берётся
    # из состава сцены, а не из координат. Вернуть значки — `ANCHORS=1`.
    _t = time.time()
    if os.environ.get('ANCHORS', '0') == '1':
        refined = refine_pair([t[1] for t in prepared], [t[3] for t in prepared], skus,
                              [sheet_marks], verify=True, photos_by_role=photos)
    else:
        refined = [[dict(a, unverified=True) for a in t[3]] for t in prepared]
    t_vis = round(time.time() - _t, 1)
    shots = []
    timing = {'сцена и коллажи': t_coll, 'генерация кадра': t_model, 'проверка значков': t_vis,
              'публикация': round(time.time() - _T0[0] - t_coll - t_model - t_vis, 1)}
    for (cam, piece, diag, _an), an2 in zip(prepared, refined):
        shots.append({'camera': cam.name, 'url': _publish_frame(piece, f'{stamp}-{cam.name}.jpg'),
                      'diag': diag, 'sources': src_url, 'anchors': an2, 'timing': timing})
    print('  время: ' + ', '.join(f'{k} {v} с' for k, v in timing.items()))
    return shots


# КЭШ GLB — НА ДИСКЕ, НЕ В /tmp (план b2b-09, 16.10): на DEV /tmp — tmpfs с квотой, кэш занимал 161 МБ и вместе с прочим ронял
# браузер живых проверок. В контейнере прода `~/scout-scenes` нет — там остаётся /tmp контейнера. Потолок — `rules/dev-tmp.json`
def _cache_dir() -> str:
    env = os.environ.get('SCENE3D_CACHE')
    if env:
        return env
    try:
        cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'dev-tmp.json'), encoding='utf-8'))
        disk = os.path.expanduser(cfg.get('mesh3d_cache_dir') or '')
        if disk and os.path.isdir(os.path.dirname(disk)):
            return disk
    except (OSError, ValueError):
        pass
    return '/tmp/mesh3d-cache'


SCENE3D_CACHE = _cache_dir()


CACHE_KEEP_SEC = 900      # файл, к которому обращались за последние 15 мин, потолок кэша не трогает


def _touch(path: str) -> None:
    try:
        os.utime(path, None)
    except OSError:
        pass


def _cache_trim(cap_mb: float | None = None) -> int:
    """Потолок кэша GLB: старые по времени доступа удаляются, пока кэш не станет меньше потолка. → сколько удалено."""
    if cap_mb is None:
        try:
            cap_mb = float(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'dev-tmp.json'),
                                          encoding='utf-8')).get('mesh3d_cache_mb', 600))
        except (OSError, ValueError):
            cap_mb = 600.0
    try:
        files = [os.path.join(SCENE3D_CACHE, f) for f in os.listdir(SCENE3D_CACHE)]
    except OSError:
        return 0
    stats = sorted(((os.stat(f).st_atime, os.path.getsize(f), f) for f in files if os.path.isfile(f)))
    total, cap, n = sum(sz for _, sz, _ in stats), cap_mb * 2 ** 20, 0
    now = time.time()
    for at, sz, f in stats:
        if total <= cap:
            break
        if now - at < CACHE_KEEP_SEC:
            continue      # T-20261117-19/3: на полном кэше каждая докачка стирала меши этого же кадра (диван set4 «пропущен»: string is not a file)
        try:
            os.remove(f)
            total -= sz
            n += 1
        except OSError:
            pass
    return n


def _scene3d_orient() -> dict:
    """Карта sid → канонический yaw (фронт), собранная пилотом (orient.json галереи)."""
    import urllib.request
    global _S3_ORIENT
    if HERMETIC['on']:                    # закреплённые записи комнаты: живой файл сайта не читаем
        return {k: v for k, v in (HERMETIC.get('orient') or {}).items() if v}
    try:
        return _S3_ORIENT
    except NameError:
        pass
    base = os.environ.get('MESH_HTTP', 'https://remont-lab.online/test/mesh-pilot10')
    try:
        _S3_ORIENT = json.loads(urllib.request.urlopen(base + '/orient.json', timeout=20).read())
    except Exception:  # noqa: BLE001
        _S3_ORIENT = {}
    return _S3_ORIENT


# ОБСТАНОВКА КОМНАТЫ БЕЗ ТОВАРА: телевизор, окно, дверь. У них нет `sid`, поэтому сцена рисовала
# их clay-плашками — синий прямоугольник вместо ТВ читался и человеком, и моделью как «панель на
# стене». Меши берём из набора Kenney (лицензия CC0: коммерческое использование без ограничений
# и без обязательной ссылки, `~/scout-scenes/kits/kenney/License.txt`) и выкладываем в ту же
# галерею мешей — значит достаются обычным `_scene3d_glb`, без второго механизма.
# Значение: (id в галерее, канонический разворот фронта в градусах).
# Телевизора здесь нет намеренно: он собирается по размеру (`_tv_parts`). Готовая модель не
# подошла — экран утоплен внутрь корпуса, стойка вынесена ВПЕРЁД него и пересекала панель при
# любом развороте, кадр читался как вид сзади. Разворот это не лечит, «перевернуть» не помогает.
FIXTURE_MESH = {
    'дверь': ('kit-door', 0.0),       # полотно смотрит в +Z — уже канон
}
DOOR_H_CM = 205.0     # та же высота, что рисовала clay-плашка двери (`planner.scene`)
DOOR_D_CM = 12.0      # толщина полотна с коробкой: наружная грань ложится в плоскость стены
WIN_TOP_CM = 210.0    # верх окна — как у clay-плашки; низ берём из `sill_cm` проёма
WIN_D_CM = 14.0       # глубина коробки окна
WIN_BAR_CM = 6.0      # ширина профиля рамы и импоста
WIN_FRAME_RGB = (238, 240, 242)   # белый ПВХ
WIN_GLASS_RGB = (188, 212, 230)   # стекло: холодный светлый, не «синяя плашка»


def _window_parts(w_cm: float, h_cm: float):
    """Окно СОБИРАЕМ САМИ (владелец 02.09: «окно нарисуй сам»).

    Готовой модели одной рамы у нас нет: в наборе окно идёт куском стены и поверх нашей стены
    не ставится. Рама, импост и стёкла считаются по РАЗМЕРУ ПРОЁМА, поэтому профиль остаётся
    одной ширины при любом окне — статичный меш из галереи тянулся бы по осям и давал рамку
    разной толщины по горизонтали и вертикали.
    """
    import numpy as _np
    import trimesh as _t
    bar = min(WIN_BAR_CM, w_cm / 6.0, h_cm / 6.0)
    d = WIN_D_CM
    parts = []

    def box(cx, cy, cz, sx, sy, sz, rgb):
        m = _t.creation.box(extents=(sx, sy, sz))
        m.apply_translation((cx, cy, cz))
        m.visual = _t.visual.color.ColorVisuals(
            mesh=m, face_colors=_np.tile(_np.array([*rgb, 255], _np.uint8), (len(m.faces), 1)))
        parts.append(m)

    # рама по периметру: низ, верх, левая и правая стойки
    box(0, -(h_cm - bar) / 2, 0, w_cm, bar, d, WIN_FRAME_RGB)
    box(0, (h_cm - bar) / 2, 0, w_cm, bar, d, WIN_FRAME_RGB)
    box(-(w_cm - bar) / 2, 0, 0, bar, h_cm - 2 * bar, d, WIN_FRAME_RGB)
    box((w_cm - bar) / 2, 0, 0, bar, h_cm - 2 * bar, d, WIN_FRAME_RGB)
    # импост посередине — окно читается как двустворчатое, а не как дыра
    box(0, 0, 0, bar * 0.8, h_cm - 2 * bar, d, WIN_FRAME_RGB)
    # стёкла: тонкие пластины в плоскости коробки, по одной на створку
    gw = (w_cm - 3 * bar) / 2
    gh = h_cm - 2 * bar
    if gw > 1 and gh > 1:
        for sign in (-1, 1):
            box(sign * (bar * 0.4 + gw / 2), 0, 0, gw, gh, d * 0.25, WIN_GLASS_RGB)
    return parts


def _tv_parts(w_cm: float, h_cm: float, d_cm: float, hung: bool):
    """Телевизор СОБИРАЕМ САМИ (владелец 02.09: дважды «стоит задом наперёд»).

    Модель из набора для сцены не годится: экран у неё сделан плоскостью, УТОПЛЕННОЙ внутрь
    корпуса, а стойка вынесена вперёд этой плоскости — при любом развороте шея пересекала
    панель, и кадр читался как вид сзади. Разворот тут ни при чём, и «перевернуть» не лечит.
    Собственная сборка снимает вопрос целиком: лицо задано построением, экран — самая передняя
    поверхность, стойка живёт СЗАДИ. Фронт = +Z, как требует канон, поэтому доворот не нужен.
    """
    import numpy as _np
    import trimesh as _t
    SCREEN = (24, 26, 28)      # выключенный экран
    CASE = (46, 49, 53)        # корпус и рамка
    STAND = (38, 41, 45)
    parts = []

    def box(cx, cy, cz, sx, sy, sz, rgb):
        m = _t.creation.box(extents=(max(sx, .1), max(sy, .1), max(sz, .1)))
        m.apply_translation((cx, cy, cz))
        m.visual = _t.visual.color.ColorVisuals(
            mesh=m, face_colors=_np.tile(_np.array([*rgb, 255], _np.uint8), (len(m.faces), 1)))
        parts.append(m)

    panel_d = min(6.0, d_cm * 0.45)          # толщина панели
    bez = min(2.2, w_cm * 0.03)              # рамка
    # низ телевизора: на тумбе он приподнят подставкой, на стене висит всей высотой
    foot = 0.0 if hung else min(9.0, h_cm * 0.14)
    ph = h_cm - foot                          # высота самой панели
    pcy = foot / 2                            # центр панели относительно центра предмета
    zf = d_cm / 2 - panel_d / 2               # панель прижата к переднему краю
    box(0, pcy, zf, w_cm, ph, panel_d, CASE)                       # корпус панели
    # экран на 1 мм впереди корпуса: в одной плоскости с ним грани спорили за глубину полосами (T-20261105-32/4 — глубина
    # в `scene_mesh` теперь точная, с перспективой; прежняя линейная случайно отдавала победу экрану)
    box(0, pcy, zf + panel_d / 2 - .35 + .1, w_cm - 2 * bez, ph - 2 * bez, .7, SCREEN)   # экран
    if not hung:
        box(0, pcy - ph / 2 - foot / 2 + 1, zf - panel_d, 7.0, foot, d_cm * 0.5, STAND)  # шея
        box(0, -h_cm / 2 + 1.0, 0, w_cm * 0.34, 2.0, d_cm * 0.9, STAND)                   # опора
    return parts


def _fixture_openings(room, orient: dict):
    """Дверь и окно — МЕШЕМ, а не цветной плашкой (владелец 02.09).

    Оба живут не предметом, а ПРОЁМОМ (`room.openings`), поэтому места в сцене для них не было.
    Собираем синтетическую расстановку по геометрии проёма и одновременно отдаём копию комнаты
    БЕЗ этих проёмов: иначе clay нарисует свою плашку там же и будет спорить с мешем за глубину.

    Возвращает `(места, комната_для_clay)`; список пуст — комната отдаётся как есть.
    """
    from planner.models import Item, Placement
    # ОДНО ОПИСАНИЕ ПРОЁМОВ С БРАУЗЕРОМ (demo-04): есть `openings_ir` — окна и двери строятся из него, как в живой сцене;
    # плашки clay под ними не рисуются. Нет — прежний путь ниже (лабораторные кадры без страницы).
    irs = getattr(room, 'openings_ir', None)
    if irs:
        import opening_ir as OIR
        places = []
        # плинтус, карниз, светильник — теми же коробками, что у браузера (demo-04 п.6); ставятся как проёмы
        for k, entry in enumerate(list(irs) + list(getattr(room, 'fixtures_ir', None) or [])):
            try:
                x, y, rot, elev, (sw, sh, sd) = OIR.placement_of(entry, float(room.width_cm), float(room.depth_cm))
            except Exception as e:  # noqa: BLE001 — битое описание одного проёма не валит кадр
                print(f'  проём {k}: описание не разобрано ({str(e)[:60]})', flush=True)
                continue
            key = f"ir:{entry.get('wall')}:{k}:{hash(json.dumps(entry, sort_keys=True)) & 0xffffffff:08x}"
            # цвет плинтуса — из паспорта отделки; он же входит в ключ кэша
            sk = ((getattr(room, 'finish', None) or {}).get('skirting') or {}).get('colorHex')
            key = key + (f':{sk}' if sk else '')
            if key not in _S3_PARTS:
                # описание приходит со страницы — кэш деталей не должен расти без края
                stale = [k for k in _S3_PARTS if str(k).startswith('ir:')]
                for k in stale[:max(0, len(stale) - 63)]:
                    _S3_PARTS.pop(k, None)
                _S3_PARTS[key] = OIR.trimesh_parts(entry, {'skirting': sk} if sk else None)
            kind = (entry.get('ir') or {}).get('kind')
            role = 'окно' if kind in ('window', 'balcony') else 'дверь' if kind else 'отделка'
            places.append((Placement(role=role, x=x, y=y, rot=rot, elev_cm=max(0.0, elev),
                                     item=Item(role=role, w_cm=max(sw, 1), d_cm=max(sd, 1), h_cm=max(sh, 1))), key, key))
            orient.setdefault(key, {'yaw': 0.0, 'orient': 'kit:human'})
        if places:
            return places, room.model_copy(update={'openings': []})
    fx = FIXTURE_MESH.get('дверь')
    door_glb = _scene3d_glb(fx[0]) if fx else None
    w_room, d_room = float(room.width_cm), float(room.depth_cm)
    places, rest = [], []
    for op in (getattr(room, 'openings', []) or []):
        kind = 'door' if op.kind in ('door', 'balcony') else op.kind
        if kind == 'door' and not door_glb:
            rest.append(op)
            continue
        if kind not in ('door', 'window'):
            rest.append(op)
            continue
        if kind == 'door':
            depth, elev, height, key, glb = DOOR_D_CM, 0.0, DOOR_H_CM, fx[0], door_glb
        else:
            sill = float(getattr(op, 'sill_cm', 0) or 90.0)
            height = max(WIN_TOP_CM - sill, 30.0)
            depth, elev = WIN_D_CM, sill
            # процедурный меш кладём в тот же кэш разобранных частей и адресуем ключом —
            # дальше он идёт общим путём, как любой скачанный GLB
            key = f'win:{round(float(op.width_cm))}x{round(height)}'
            glb = key
            if key not in _S3_PARTS:
                _S3_PARTS[key] = _window_parts(float(op.width_cm), height)
        half = depth / 2.0
        c = float(op.offset_cm) + float(op.width_cm) / 2.0
        # фронт всегда ВНУТРЬ комнаты: front_world(rot) = (sin rot, 0, cos rot)
        spot = {'south': (c, half, 0.0), 'north': (c, d_room - half, 180.0),
                'west': (half, c, 90.0), 'east': (w_room - half, c, 270.0)}.get(op.wall)
        if spot is None:                      # стена не осевая — оставляем плашку
            rest.append(op)
            continue
        x, y, rot = spot
        role = 'дверь' if kind == 'door' else 'окно'
        item = Item(role=role, w_cm=float(op.width_cm), d_cm=depth, h_cm=height)
        places.append((Placement(role=role, x=x, y=y, rot=rot, item=item, elev_cm=elev),
                       key, glb))
        # разворот задан нами и точен — иначе общее правило «yaw только при уверенном фронте»
        # его съест и створки развернутся наружу
        orient.setdefault(key, {'yaw': FIXTURE_MESH.get(role, ('', 0.0))[1],
                                'orient': 'kit:human'})
    if not places:
        return [], room
    return places, room.model_copy(update={'openings': rest})


def _scene3d_glb(sid: str) -> str | None:
    """GLB меша по sid: скачивается с нашей галереи в кэш (контейнер draft без томов мешей)."""
    import urllib.request
    if HERMETIC['on']:                    # тот же файл, что хеширует вход комнаты: кэш мешей, затем галерея; докачки с сайта нет
        return HERMETIC['mesh_file'](sid)
    os.makedirs(SCENE3D_CACHE, exist_ok=True)
    dst = os.path.join(SCENE3D_CACHE, sid + '.glb')
    try:
        import scene_inputs                               # в образе draft галереи нет — кэш там не меняется
        scene_inputs.sync_mesh(sid)                       # модель в галерее сменилась — кэш берёт новую
    except ImportError:
        pass
    if os.path.exists(dst) and os.path.getsize(dst) > 1000:
        _touch(dst)       # «свежий»: потолок кэша стирает самые давние по доступу, а файл нужен ещё до конца сборки кадра
        return dst
    try:
        from scene_inputs import mesh_file                # не все модели выложены на сайт (набор показа лежит только в галерее) — иначе предмет молча пропадал с фото
        found = mesh_file(sid)
        if found:
            return found
    except ImportError:
        pass
    base = os.environ.get('MESH_HTTP', 'https://remont-lab.online/test/mesh-pilot10')
    try:
        data = urllib.request.urlopen(f'{base}/{sid}/model.glb', timeout=60).read()
        open(dst, 'wb').write(data)
        _cache_trim()
        return dst
    except Exception:  # noqa: BLE001
        return None


_S3_PARTS: dict = {}
# Режим мешей текущего рендера: True — лёгкие копии (эскиз), False — полные (платный режим).
# Список, а не переменная, чтобы значение видели вложенные функции без `global`.
S3_LITE = [False]
_DRAFT_CACHE: dict = {}
_SRC_LOCK = threading.Lock()      # исходник для платной модели собирается по одному за раз
_SRC_PENDING = ['']               # метка последней расстановки: собираем лист только для неё
DRAFT_CACHE_MAX = 24


def _draft_cache_key(layout) -> str:
    """Отпечаток чернового кадра: комната, предметы, камеры, версия кода рендера.

    Версия обязана входить в ключ: иначе после правки растеризатора мы бы отдавали старую
    картинку и «чинили» то, что уже починено. Считаем от размера и времени файла — дешевле,
    чем хеш содержимого, и меняется при каждой правке.
    """
    import hashlib
    L = layout or {}
    items = [[it.get('role'), round(float(it.get('x') or 0), 1), round(float(it.get('y') or 0), 1),
              int(float(it.get('rot') or 0)), round(float(it.get('w') or 0), 1),
              round(float(it.get('d') or 0), 1), round(float(it.get('h') or 0), 1),
              it.get('sid'), bool(it.get('hung')), bool(it.get('corner_left'))]
             for it in (L.get('items') or [])]
    # версия позы и сторона оттоманки меняют картинку — без них в ключе после смены отдавался старый кадр (demo-02, 14.10)
    cams = [[c.get('name'), round(float(c.get('x') or 0), 1), round(float(c.get('y') or 0), 1),
             int(float(c.get('rot') or 0)), round(float(c.get('fov') or 0), 1), photo_pose_heights(c.get('pose'))]
            for c in (L.get('cams') or [])]
    # ВЕРСИЯ — ПО ВСЕМ ТРЁМ ФАЙЛАМ РЕНДЕРА (нашёл Codex 02.09): раньше считалась только по
    # draft_render.py, и правка растеризатора или упрощения меша не сбрасывала кэш — сервис
    # отдавал старую картинку и «чинил» уже починенное.
    import scene_mesh as _SM, mesh_render as _MR, opening_ir as _OI
    import planner.scene as _PS
    ver = []
    for _m in (__file__, _SM.__file__, _MR.__file__, _OI.__file__, _PS.__file__):   # стена и проёмы — тоже рендер
        try:
            _st = os.stat(_m)
            ver.append(f'{_st.st_size}:{int(_st.st_mtime)}')
        except OSError:
            ver.append('0')
    ver = '|'.join(ver)
    raw = json.dumps({'room': L.get('room'), 'items': sorted(items, key=lambda x: str(x[0])),
                      'cams': cams, 'lite': bool(S3_LITE[0]), 'ver': ver,
                      'floor': _floor_tex(L.get('floor')), 'walls': _walls(L.get('walls'))},   # отделка меняет кадр (demo-06/07)
                     ensure_ascii=False, sort_keys=True)
    return hashlib.md5(raw.encode()).hexdigest()


def _scene3d_parts(glb: str):
    """Кэш РАЗОБРАННЫХ мешей в памяти сервиса: декод GLB на каждый клик съедал секунды.

    СЛУЖЕБНЫЕ ФОРМЫ (окно `win:…`, телевизор `tv:…`) строятся кодом, а не читаются с диска, и
    кладутся в тот же кэш ПО СВОЕМУ КЛЮЧУ — строкой. Когда 02.09 у кэша появился второй ключ
    (лёгкие меши против полных), эти записи перестали находиться: загрузчик шёл искать файл
    `win:150x125`, не находил и молча пропускал предмет — с кадра исчезли окно и телевизор.
    Поэтому сперва смотрим по «сырому» ключу, и только потом по паре с режимом.
    """
    import mesh_render as MR
    raw = _S3_PARTS.get(glb)
    if raw is not None:
        return raw
    key = (glb, bool(S3_LITE[0]))
    hit = _S3_PARTS.get(key)
    if hit is not None:
        return hit
    # ЭСКИЗ РИСУЕМ ЛЁГКИМИ КОПИЯМИ (план draft-render-speed, 02.09). Замер: 320 000 треугольников
    # на сцену, растеризация 10 из 11,6 секунд кадра. Упрощение до ~8 000 граней на часть даёт
    # ×3 при расхождении в 1 % пикселей — текстура сохраняется, потому что UV переносятся на
    # упрощённую сетку (`mesh_render.lite_parts`). Платный режим рисуется ПОЛНЫМИ мешами:
    # там качество дороже секунд.
    if S3_LITE[0]:
        parts = MR.lite_parts(glb)
        _S3_PARTS[key] = parts
        return parts
    parts = MR.load_parts(glb)
    # SCENE3D_QUALITY=full — БЕЗ декимации, с полными текстурами (владелец 31.08: кадр
    # должен быть качественным для человека и GPT — «дырки»/цвет не должны читаться как
    # свойства товара); по умолчанию — декимация под 2 слабых ядра прода
    if os.environ.get('SCENE3D_QUALITY') == 'full':
        _S3_PARTS[key] = parts
        return parts
    try:
        import fast_simplification as _fs
        import numpy as _n
        slim = []
        for m in parts:
            f = _n.asarray(m.faces)
            if len(f) > 12000:
                target = 9000 / len(f)
                pts, fcs, coll = _fs.simplify(_n.asarray(m.vertices, _n.float32), f.astype(_n.int32),
                                              target_reduction=1 - target, return_collapses=True)
                import trimesh as _t
                m2 = _t.Trimesh(vertices=pts, faces=fcs, process=False)
                try:
                    # цвет вершин — от БЛИЖАЙШЕЙ исходной вершины (KD-tree): грубее
                    # текстуры, но без грязи кривых UV; в кадре сцены неотличимо
                    from scipy.spatial import cKDTree
                    import mesh_render as _MR2
                    tex, uvm = _MR2.texture_of(m)
                    V0 = _n.asarray(m.vertices, _n.float32)
                    if tex is not None and uvm is not None:
                        th_, tw_ = tex.shape[:2]
                        tx = _n.clip((uvm[:, 0] % 1.0) * (tw_ - 1), 0, tw_ - 1).astype(int)
                        ty = _n.clip((1.0 - (uvm[:, 1] % 1.0)) * (th_ - 1), 0, th_ - 1).astype(int)
                        vcol = tex[ty, tx]
                    else:
                        vcol = _n.tile(_MR2.flat_colors(m).mean(axis=0), (len(V0), 1))
                    idx = cKDTree(V0).query(pts, k=1)[1]
                    rgba = _n.c_[vcol[idx], _n.full(len(pts), 255)].astype(_n.uint8)
                    m2.visual = _t.visual.color.ColorVisuals(mesh=m2, vertex_colors=rgba)
                except Exception:  # noqa: BLE001 — цвет не перенёсся: серый, но кадр живёт
                    pass
                slim.append(m2)
            else:
                slim.append(m)
        parts = slim
    except Exception:  # noqa: BLE001 — нет декиматора: рендерим полный меш
        pass
    if len(_S3_PARTS) > 60:
        _S3_PARTS.clear()
    _S3_PARTS[key] = parts
    return parts


def _grow_into(canvas, mask, targets):
    """Закрасить пиксели `targets` средним цветом соседей из `mask`, слоями внутрь.

    Общий кирпич всех заплаток кадра. `mask` дополняется закрашенным, чтобы следующий слой
    опирался на уже сделанное; работает по ссылке, поэтому можно передавать срез кадра.
    """
    import numpy as _np
    H, W = mask.shape
    inner = _np.zeros_like(mask)
    inner[1:-1, 1:-1] = True
    off = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)]
    while True:
        pad = _np.zeros((H + 2, W + 2), _np.uint8)
        pad[1:-1, 1:-1] = mask
        cnt = (pad[:-2, :-2] + pad[:-2, 1:-1] + pad[:-2, 2:] +
               pad[1:-1, :-2] + pad[1:-1, 2:] +
               pad[2:, :-2] + pad[2:, 1:-1] + pad[2:, 2:])
        ys, xs = _np.nonzero(targets & inner & (cnt >= 1))
        if not len(ys):
            return
        acc = _np.zeros((len(ys), 3), _np.float32)
        num = _np.zeros(len(ys), _np.float32)
        for dy, dx in off:
            yy, xx = ys + dy, xs + dx
            hit = mask[yy, xx]
            acc[hit] += canvas[yy[hit], xx[hit]]
            num += hit
        canvas[ys, xs] = acc / num[:, None]
        mask[ys, xs] = True
        targets[ys, xs] = False


def _src_child(lay, style, st):
    """Собрать исходник платного запроса — в ОТДЕЛЬНОМ процессе (см. вызов).

    Здесь можно свободно ставить `S3_LITE[0] = False`: это копия памяти родителя, черновики
    родителя от этого не пострадают.
    """
    # ПОТОЛОК ПАМЯТИ СБОРЩИКА (demo-03, 14.10): упрётся — падает он один с MemoryError, а не весь сервис рендера под
    # earlyoom. Потолок — прирост к уже занятому родителем (копия при fork), по умолчанию +1,5 ГБ.
    try:
        import resource
        cap = int(os.environ.get('SRC_MEM_EXTRA_MB', '1500')) * 2 ** 20
        # RLIMIT_DATA считает виртуальный объём данных (VmData), а не занятую память — от него и отсчитываем
        vmdata = next(int(l.split()[1]) * 1024 for l in open('/proc/self/status') if l.startswith('VmData:'))
        resource.setrlimit(resource.RLIMIT_DATA, (vmdata + cap, vmdata + cap))
    except Exception:  # noqa: BLE001 — нет /proc или прав: собираем без потолка, как раньше
        pass
    try:
        os.nice(10)
    except Exception:  # noqa: BLE001 — не дали понизить: не повод отменять сборку
        pass
    import improve_mode as IM
    IM.build(lay, style, stamp=st)


def _fill_pinholes(canvas, inst,
                   gap: int = int(os.environ.get('PINHOLE_GAP', 2)),
                   hole_max: int = int(os.environ.get('PINHOLE_HOLE_MAX', 600)),
                   hole_w: int = int(os.environ.get('PINHOLE_HOLE_W', 14)),
                   speck: float = float(os.environ.get('PINHOLE_SPECK', 35)),
                   speck_max: int = int(os.environ.get('PINHOLE_SPECK_MAX', 60))):
    """Убрать из кадра белые крапины упрощённых мешей — три заплатки подряд.

    Владелец 02.09: «белые просветы могут потом ЛЛМ восприниматься как пятна и так сгенериться».
    Кадр — вход платной генерации, поэтому крапина дороже, чем кажется: модель честно нарисует
    её как пятно на обивке.

    ДВЕ РАЗНЫЕ ПРИЧИНЫ, лечатся по-разному:
    1. ДЫРКИ — упрощение расходит соседние треугольники на доли пикселя, и в щель видно стену
       (зелёный диван, ракурс C2: 2528 px против единиц у полного меша).
    2. БИТЫЕ ТЕКСЕЛИ — меш пиксель нарисовал, но после переноса UV на упрощённую сетку выборка
       попала в светлое место атласа: пиксель ярче округи на 100+. По карте предметов там всё
       нарисовано, поэтому заплатка дырок его не видит.

    ШАГ 1 — узкие щели (`gap`): замыкание маски мешей радиусом `gap` минус сама маска, то есть
    щели уже 2*`gap` пикселей. Берём только те, ВОКРУГ КОТОРЫХ ОДИН предмет (сверяем max и min
    номер в окне): щель между стойкой торшера и диваном — честный фон, заваривать её нельзя.

    ШАГ 2 — замкнутые дыры каждого предмета (`binary_fill_holes` в его габаритах). Добирает
    широкие каверны, которые замыканию не по зубам. Считаем ПО КАЖДОМУ предмету отдельно —
    иначе просвет между двумя предметами выглядит замкнутым и его бы залило. Крупные и толстые
    полости не трогаем (`hole_max` px, толщина `hole_w`): сквозные секции стеллажа тоже замкнуты
    силуэтом, залить их значит превратить стеллаж в тумбу.

    ШАГ 3 — битые тексели: пиксель предмета ярче среднего по окну 7x7 на `speck` — гасим той же
    заливкой по соседям. Пятна крупнее `speck_max` не трогаем: это может быть белая подушка или
    блик, а не дефект.

    ПОЧЕМУ НЕ «ЗАКРАСИТЬ ВСЁ, У ЧЕГО МНОГО СОСЕДЕЙ-МЕШЕЙ» (первая версия, порог 4 из 8). На
    диване она работала, но у пикселя в вогнутом ПРЯМОМ УГЛУ ровно 5 соседей-мешей — столько же,
    сколько у настоящей дырки 2x2. Отличить их по числу соседей нельзя, и за 10 проходов стыки
    полок стеллажа со стойками заросли галтелями: в габаритах стеллажа закрашивалось 2277 px
    против 150 у нынешней версии. Дырка отличается от вогнутости не количеством соседей, а
    ТОПОЛОГИЕЙ (замкнута) и ШИРИНОЙ (узкая) — по ним и считаем.

    Замер на одном холсте (зелёный диван, ракурс C2; варианты меряем ТОЛЬКО на снятом кадре —
    сцена между рендерами не детерминирована, силуэт гуляет на 2 %):
    | вариант | белых дырок внутри предметов | закрашено у стеллажа | время |
    | без заплаток | 2528 | — | — |
    | по числу соседей (>=4 из 8) | 10 | 2277 px ← галтели | 149 мс |
    | **топология + ширина** | **49, и все — честный фон между предметами** | **150 px** | **~250 мс** |
    """
    try:
        import numpy as _np
        try:
            from scipy import ndimage as _nd
        except ImportError:
            print('  заплатка просветов пропущена: нет scipy')
            return canvas
        H, W = inst.shape
        mask = inst > 0
        st = _nd.generate_binary_structure(2, 2)

        # ШАГ 1 — узкие щели там, где вокруг один предмет
        if gap > 0:
            gaps = _nd.binary_closing(mask, st, iterations=gap) & ~mask
            if gaps.any():
                k = 2 * gap + 1
                hi = _nd.maximum_filter(inst, k)
                lo = _nd.minimum_filter(_np.where(mask, inst, 10 ** 6), k)
                lab, n = _nd.label(gaps, st)
                # компонента годится, только если в её окрестности ровно один номер предмета.
                # Считаем «от противного» — какие компоненты задел хоть один спорный пиксель:
                # `ndimage.minimum` по списку меток на том же кадре стоил 61 мс, это — 2 мс.
                keep = _np.ones(n + 1, bool)
                keep[0] = False
                keep[_np.unique(lab[gaps & (hi != lo)])] = False
                tgt = keep[lab]
                if tgt.any():
                    _grow_into(canvas, mask, tgt)

        # ШАГ 2 — замкнутые дыры каждого предмета
        for oid in _np.unique(inst):
            if not oid:
                continue
            mi = inst == oid
            ys, xs = _np.nonzero(mi)
            sl = (slice(max(0, ys.min() - 1), min(H, ys.max() + 2)),
                  slice(max(0, xs.min() - 1), min(W, xs.max() + 2)))
            box = mi[sl]
            hol = _nd.binary_fill_holes(box) & ~box & ~mask[sl]
            if not hol.any():
                continue
            lab, n = _nd.label(hol)
            # размер и толщина каждой полости: считаем по её пикселям (их сотни), а не по кадру.
            # Толщина = удвоенное расстояние от середины полости до края.
            li = lab[hol]
            dv = _nd.distance_transform_edt(hol)[hol]
            order = _np.argsort(li, kind='stable')
            li, dv = li[order], dv[order]
            beg = _np.searchsorted(li, _np.arange(1, n + 1), 'left')
            end = _np.searchsorted(li, _np.arange(1, n + 1), 'right')
            has = end > beg
            size = end - beg
            thick = _np.zeros(n)
            if has.any():
                thick[has] = 2.0 * _np.maximum.reduceat(dv, beg[has])
            keep = _np.zeros(n + 1, bool)
            keep[1:] = has & (size <= hole_max) & (thick <= hole_w)
            tgt = keep[lab]
            if tgt.any():
                _grow_into(canvas[sl], mask[sl], tgt)

        # ШАГ 3 — битые тексели: пиксель предмета ярче округи
        lum = canvas.mean(2)
        r = 3
        p = _np.pad(lum.astype(_np.float64), (r + 1, r), mode='edge')
        c = p.cumsum(0).cumsum(1)
        k = 2 * r + 1
        box7 = (c[k:k + H, k:k + W] - c[0:H, k:k + W] - c[k:k + H, 0:W] + c[0:H, 0:W]) / (k * k)
        spec = mask & (lum - box7 > speck)
        if spec.any():
            lab, n = _nd.label(spec)
            size = _np.bincount(lab.ravel())
            spec &= _np.isin(lab, _np.nonzero((size <= speck_max) & (size > 0))[0])
            spec[0] = spec[-1] = False
            spec[:, 0] = spec[:, -1] = False
        if spec.any():
            _grow_into(canvas, mask & ~spec, spec.copy())
        return canvas
    except Exception as e:  # noqa: BLE001 — заплатка не обязана валить кадр
        print(f'  заплатка просветов не сработала: {str(e)[:70]}')
        return canvas


def _paste_rug(canvas, zbuf, place, cam, W, H, ph) -> bool:
    """КОВЁР — ФОТО НА ПОЛУ (владелец 31.08: «ковры просто вклеиваем, они сняты сверху»):
    прямоугольник ковра проецируется в кадр, фото натягивается перспективно, глубина пола
    пишется в z-буфер — мебель поверх перекрывает ковёр честно."""
    import math
    import scene_mesh as SM
    if ph is None:
        return False
    # маска ковра — ОДНО правило роли `rug_mask.py` (T-20261211-kovry, владелец TG 5131: светлый рисунок не съедать): фон = цвета каймы, связанные с краем
    # кадра широкой областью; внутри контура дыр нет; прямоугольный — оболочка целиком, круглый — эллипс, фигурный — контур. Цвета — с фото магазина.
    # Фото не принято сторожем (контур мал, дыр много, буквы магазина) или выключатель `cut-checks.json` rug.enabled=false — ПРЕЖНЯЯ маска по цвету углов
    # (`rug_mask.legacy_mask`); всё фото — только если и она < 30 % кадра (приёмка 66 Г: белые поля и буквы магазина на полу хуже прежней маски). Выключатель один на оба пути.
    import rug_mask as _RM
    src = np.asarray(ph.convert('RGB'), np.float32)
    sh, sw = src.shape[:2]
    _m, _info = _RM.site_mask(src.astype(np.uint8))
    msk = _m.astype(np.uint8) * 255
    # СИСТЕМНО ДЛЯ ВСЕХ КОВРОВ (владелец 31.08, «ковёр опять с косяком»): на габарит
    # натягиваем ПРЯМОУГОЛЬНИК САМОГО КОВРА (bbox маски), а не всё фото — белые поля
    # карточки смещали узор и давали белёсые рваные края; ориентации не совпали
    # (портрет/альбом) — поворот текстуры на 90°
    ys_, xs_ = np.where(msk > 128)
    bx0, bx1 = (int(xs_.min()), int(xs_.max())) if len(xs_) else (0, sw - 1)
    by0, by1 = (int(ys_.min()), int(ys_.max())) if len(ys_) else (0, sh - 1)
    bw_, bh_ = bx1 - bx0 + 1, by1 - by0 + 1
    it = place.item
    hw, hd = float(it.w_cm) / 2, float(it.d_cm) / 2
    a = math.radians(float(place.rot or 0))
    ca, sa = math.cos(a), math.sin(a)
    corners = []
    for dx, dz, u, v in ((-hw, -hd, 0, 0), (hw, -hd, 1, 0), (hw, hd, 1, 1), (-hw, hd, 0, 1)):
        wx = place.x + dx * ca + dz * sa
        wz = place.y - dx * sa + dz * ca
        corners.append((wx, 1.0, wz, u, v))
    pts = SM.project_pts(cam, [(c[0], c[1], c[2]) for c in corners], W, H)
    if pts is None:
        return False
    P = [(float(p[0]), float(p[1])) for p in pts]
    # ГОМОГРАФИЯ экран→(u,v): два аффинных треугольника ломали перспективу по диагонали —
    # шахматный узор шёл «бугром» (владелец 31.08); проективное натяжение излом убирает
    A, B = [], []
    for (x, y), (u, v) in zip(P, ((0, 0), (1, 0), (1, 1), (0, 1))):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); B.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); B.append(v)
    try:
        hcf = np.linalg.solve(np.array(A, np.float64), np.array(B, np.float64))
    except np.linalg.LinAlgError:
        return False
    x0 = int(max(0, min(p[0] for p in P))); x1 = int(min(W - 1, max(p[0] for p in P)) + 1)
    y0 = int(max(0, min(p[1] for p in P))); y1 = int(min(H - 1, max(p[1] for p in P)) + 1)
    if x1 <= x0 or y1 <= y0:
        return False
    gy, gx = np.mgrid[y0:y1, x0:x1]
    den = hcf[6] * gx + hcf[7] * gy + 1.0
    den[np.abs(den) < 1e-9] = 1e-9
    uu = (hcf[0] * gx + hcf[1] * gy + hcf[2]) / den
    vv = (hcf[3] * gx + hcf[4] * gy + hcf[5]) / den
    inside = (uu >= -0.002) & (uu <= 1.002) & (vv >= -0.002) & (vv <= 1.002)
    if not inside.any():
        return False
    # честная глубина плоскости ковра в точке (u,v)
    eye, fwd, _, _ = cam.basis()
    C = np.array([[c[0], c[1], c[2]] for c in corners], np.float32)
    Pw = (C[0][None, None, :] + uu[..., None] * (C[1] - C[0])[None, None, :]
          + vv[..., None] * (C[3] - C[0])[None, None, :])
    zt = ((Pw - np.array(eye, np.float32)) @ np.array(fwd, np.float32)).astype(np.float32)
    sub = zbuf[y0:y1, x0:x1]
    # КОВЁР — НАЛОЖЕНИЕ НА СЛОЙ ПОЛА (владелец 31.08): закрашиваем ТОЛЬКО полосу пола.
    # Глубина clay-пола систематически смещена от честного луча (разные растеризаторы) —
    # сдвиг калибруем медианой по пикселям ковра, а не фиксированным допуском: прежний
    # допуск +25 см закрашивал низ мебели, и ковёр «шёл бугром» на кресле
    fin = inside & np.isfinite(sub) & (np.abs(zt - sub) < 45.0)
    shift = float(np.median((zt - sub)[fin])) if fin.sum() > 200 else 18.0
    ztc = zt - shift
    rot90 = (bw_ >= bh_) != (float(it.w_cm) >= float(it.d_cm))
    ua, va = (vv, 1.0 - uu) if rot90 else (uu, vv)
    tx = np.clip(bx0 + ua * (bw_ - 1), 0, sw - 1).astype(int)
    ty = np.clip(by0 + va * (bh_ - 1), 0, sh - 1).astype(int)
    upd = inside & (sub > ztc - 8.0) & (msk[ty, tx] > 128)
    if not upd.any():
        return False
    sub[upd] = ztc[upd] - 0.1                  # глубина пола: мебель и меши лягут поверх
    canvas[y0:y1, x0:x1][upd] = src[ty, tx][upd]
    return True


def is_wall_plane(role: str | None, it) -> bool:
    """НАСТЕННАЯ ПЛОСКОСТЬ (T-20261106-73, план hall-demo-01 этап 2) — то же правило, что у живой сцены
    (`lib/configurator/fromDemo.ts:isWallPlane`): стратегия ассета роли `procedural_plane` и предмет выше своей глубины.
    Ковёр той же стратегии лежит (высота ≤ глубины) и идёт своим путём (`_paste_rug`); зеркало и картина висят."""
    import asset_strategy as AS
    if it is None or AS.strategy(role) != 'procedural_plane':
        return False
    w, d, h = (float(getattr(it, k, 0) or 0) for k in ('w_cm', 'd_cm', 'h_cm'))
    return w > 0 and d > 0 and h > d


def wall_plane_frame_cm(w: float, h: float) -> float:
    """Ширина рамы — как `lib/viewer3d/kits/wall-plane.ts:frameCm`: 6 % меньшей стороны, 1,5…4 см."""
    return min(4.0, max(1.5, min(w, h) * 0.06))


def wall_plane_quads(place) -> dict:
    """Лицевая сторона плоскости в координатах сцены (x, высота, y-план): `outer` — рама целиком, `inner` — полотно, углы
    низ-лево, низ-право, верх-право, верх-лево; `normal` — куда смотрит (план). Конвенция — как у `_paste_rug` и живой сцены
    (`wall-plane.ts:wallPlaneFace`): (x, y) — центр следа, rot 0 — лицом на +y, 90 — на +x; низ — высота подвеса `elev_cm`."""
    import math
    it = place.item
    w, d, h = float(it.w_cm), float(it.d_cm), float(it.h_cm)
    elev = float(getattr(place, 'elev_cm', 0) or 0)
    a = math.radians(float(place.rot or 0))
    nx, ny = math.sin(a), math.cos(a)
    ux, uy = math.cos(a), -math.sin(a)
    off = d / 2 + 0.2                          # лицевая сторона + зазор от мерцания, как у браузера
    cx, cy = place.x + nx * off, place.y + ny * off
    f = wall_plane_frame_cm(w, h)

    def quad(hw: float, z0: float, z1: float) -> list:
        return [(cx - ux * hw, z0, cy - uy * hw), (cx + ux * hw, z0, cy + uy * hw),
                (cx + ux * hw, z1, cy + uy * hw), (cx - ux * hw, z1, cy - uy * hw)]
    return {'outer': quad(w / 2, elev, elev + h), 'inner': quad(max(0.5, w / 2 - f), elev + f, elev + h - f),
            'normal': (round(nx, 6) + 0.0, round(ny, 6) + 0.0)}


def _raster_quad(cam, W, H, corners):
    """Перспективная проекция прямоугольника сцены: окно кадра, (u, v) пикселя (гомография экран → квадрат) и честная
    глубина плоскости по лучу (как у `_paste_rug`). Не в кадре — None."""
    import scene_mesh as SM
    pts = SM.project_pts(cam, corners, W, H)
    if pts is None:
        return None
    P = [(float(p[0]), float(p[1])) for p in pts]
    A, B = [], []
    for (x, y), (u, v) in zip(P, ((0, 0), (1, 0), (1, 1), (0, 1))):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); B.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); B.append(v)
    try:
        hcf = np.linalg.solve(np.array(A, np.float64), np.array(B, np.float64))
    except np.linalg.LinAlgError:
        return None
    x0 = int(max(0, min(p[0] for p in P))); x1 = int(min(W - 1, max(p[0] for p in P)) + 1)
    y0 = int(max(0, min(p[1] for p in P))); y1 = int(min(H - 1, max(p[1] for p in P)) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    gy, gx = np.mgrid[y0:y1, x0:x1]
    den = hcf[6] * gx + hcf[7] * gy + 1.0
    den[np.abs(den) < 1e-9] = 1e-9
    uu = (hcf[0] * gx + hcf[1] * gy + hcf[2]) / den
    vv = (hcf[3] * gx + hcf[4] * gy + hcf[5]) / den
    eye, fwd, _, _ = cam.basis()
    C = np.array(corners, np.float32)
    Pw = (C[0][None, None, :] + uu[..., None] * (C[1] - C[0])[None, None, :]
          + vv[..., None] * (C[3] - C[0])[None, None, :])
    zt = ((Pw - np.array(eye, np.float32)) @ np.array(fwd, np.float32)).astype(np.float32)
    return (x0, x1, y0, y1), uu, vv, zt


# цвета плоскости кадра: рама — светлый нейтральный (как материал рамы в мосту), полотно — светлый холодный градиент
# (сверху светлее, без отражений — скоуп плана), картина — фото товара
_FRAME_RGB = np.array([216, 210, 200], np.float32)
_GLASS_TOP = np.array([236, 240, 242], np.float32)
_GLASS_BOTTOM = np.array([196, 204, 210], np.float32)


def _paint_wall_plane(canvas, zbuf, place, cam, W, H, mirror: bool, ph=None) -> bool:
    """ЗЕРКАЛО / КАРТИНА — ПЛОСКОСТЬ НА СТЕНЕ (T-20261106-73): не clay-коробка и не меш. Рама и полотно проецируются в кадр
    по месту солвера (стена, разворот, высота подвеса); глубина плоскости пишется в z-буфер — мебель перед зеркалом
    (обувница под ним) перекрывает его честно, а стена за ним — нет."""
    q = wall_plane_quads(place)
    got = _raster_quad(cam, W, H, q['outer'])
    if got is None:
        return False
    (x0, x1, y0, y1), uu, vv, zt = got
    inside = (uu >= -0.002) & (uu <= 1.002) & (vv >= -0.002) & (vv <= 1.002)
    sub = zbuf[y0:y1, x0:x1]
    # глубина clay-стены смещена от честного луча (разные растеризаторы, как у пола под ковром) — сдвиг медианой по пикселям
    # рядом со стеной; плоскость в 3 см от стены не должна уйти «за» неё
    near = inside & np.isfinite(sub) & (np.abs(zt - sub) < 20.0)
    shift = max(0.0, float(np.median((zt - sub)[near]))) if near.sum() > 50 else 0.0
    ztc = zt - shift
    upd = inside & (ztc <= sub + 1.0)
    if not upd.any():
        return False
    it = place.item
    w, h = float(it.w_cm), float(it.h_cm)
    f = wall_plane_frame_cm(w, h)
    fu, fv = f / w, f / h
    glass = (uu > fu) & (uu < 1 - fu) & (vv > fv) & (vv < 1 - fv)
    out = canvas[y0:y1, x0:x1]
    if mirror:
        t = np.clip((vv - fv) / max(1e-6, 1 - 2 * fv), 0, 1)[..., None]            # 0 — низ, 1 — верх
        col = _GLASS_BOTTOM[None, None, :] * (1 - t) + _GLASS_TOP[None, None, :] * t
        # мягкая диагональная полоса блика — знак «стекло», не отражение
        band = np.exp(-((uu + 0.6 * vv - 0.75) / 0.12) ** 2)[..., None]
        col = np.clip(col + band * 14.0, 0, 255)
        m = upd & glass
        out[m] = col[m]
        m = upd & ~glass
        out[m] = _FRAME_RGB
    else:
        if ph is None:
            out[upd] = _FRAME_RGB
        else:
            src = np.asarray(ph.convert('RGB'), np.float32)
            sh, sw = src.shape[:2]
            tx = np.clip(uu * (sw - 1), 0, sw - 1).astype(int)
            ty = np.clip((1 - vv) * (sh - 1), 0, sh - 1).astype(int)
            out[upd] = src[ty, tx][upd]
    sub[upd] = ztc[upd] - 0.1
    return True


_S3_JOB = None


def _s3_cam_job(i):
    """Воркер fork-пула scene3d: рендер одной камеры из унаследованного _S3_JOB."""
    import io as _io
    room, placements, want, sid_by_role, photos = _S3_JOB
    img, diag = scene3d_frame(room, placements, want[i], sid_by_role, photos)
    buf = _io.BytesIO(); img.save(buf, format='JPEG', quality=92)
    return want[i].name, buf.getvalue(), diag


def _push_from_supports(mesh_places, others, room):
    """СТУЛ НЕ ВРЕЗАЕТСЯ В НОЖКИ СТОЛА (владелец 31.08 «ножки протыкают абстрактный стул»;
    разбор с Codex: НЕ общий 2D-pushout — под столешницу заезжать можно, в ОПОРЫ нельзя).
    Маска опор: вершины меша стола ниже 55 см → 2D-сетка 2 см с дилатацией; тело стула
    в занятых клетках → стул отъезжает от центра стола шагами 2 см (максимум 20 см).
    Двигается КОПИЯ позы для кадра — план пользователя не меняется; сдвиг пишется в diag."""
    import math
    import scene_mesh as SM
    from planner.models import Placement as _P
    notes = []
    tables = [(pl, glb) for pl, _sid, glb in mesh_places
              if pl.role.split(' ')[0] in ('стол', 'столик')]
    for tpl, glb in tables:
        try:
            parts = _scene3d_parts(glb)
            out, *_rest = SM.world_vertices(parts, tpl, 0.0)
            import numpy as _n
            allv = _n.vstack(out)
            low = allv[allv[:, 1] < 55.0]
            if not len(low):
                continue
            cell = 2.0
            occ = set()
            for x, z in zip(low[:, 0], low[:, 2]):
                cx, cz = int(x // cell), int(z // cell)
                for dx in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        occ.add((cx + dx, cz + dz))
        except Exception:  # noqa: BLE001 — нет маски, значит не разводим
            continue

        def _hits(pl) -> bool:
            it = pl.item
            hw, hd = float(it.w_cm) / 2, float(it.d_cm) / 2
            a = math.radians(float(pl.rot or 0)); ca, sa = math.cos(a), math.sin(a)
            for gx in range(-3, 4):
                for gz in range(-3, 4):
                    dx, dz = hw * gx / 3.0, hd * gz / 3.0
                    wx = pl.x + dx * ca + dz * sa
                    wz = pl.y - dx * sa + dz * ca
                    if (int(wx // 2.0), int(wz // 2.0)) in occ:
                        return True
            return False
        for i, entry in enumerate(others):
            pl = entry[0]
            if pl.role.split(' ')[0] not in ('стул', 'кресло', 'табурет') or pl is tpl:
                continue
            if not _hits(pl):
                continue
            vx, vz = pl.x - tpl.x, pl.y - tpl.y
            L = math.hypot(vx, vz) or 1.0
            vx, vz = vx / L, vz / L
            moved = 0.0
            cand = pl
            while moved < 20.0 and _hits(cand):
                moved += cell
                cand = _P(role=pl.role, x=pl.x + vx * moved, y=pl.y + vz * moved,
                          rot=pl.rot, item=pl.item,
                          elev_cm=getattr(pl, 'elev_cm', 0) or 0)
            if moved and not _hits(cand):
                others[i] = (cand,) + tuple(entry[1:])
                notes.append(f'{pl.role}: отодвинут на {moved:.0f} см от ножек ({tpl.role})')
            elif moved:
                notes.append(f'{pl.role}: коллизия с опорами ({tpl.role}) не разведена за 20 см')
    return notes


_FLOOR_IMG: dict = {}


def _floor_image(src: str):
    """Карта цвета пола (`/flat3d/materials/<файл>`) — с сайта в кэш на диске, в памяти 512×512 float."""
    if src in _FLOOR_IMG:
        return _FLOOR_IMG[src]
    import urllib.request
    from PIL import Image as _Im
    img = None
    if HERMETIC['on']:                    # файл `public/flat3d/materials/<src>` этой копии репо (он же в ключе комнаты); с сайта не качаем
        p = HERMETIC['public_file']('flat3d/materials/' + src)
        if p:
            img = np.asarray(_Im.open(p).convert('RGB').resize((512, 512), _Im.BILINEAR), np.float32)
        _FLOOR_IMG[src] = img
        return img
    try:
        os.makedirs(SCENE3D_CACHE, exist_ok=True)
        dst = os.path.join(SCENE3D_CACHE, 'floor-' + src)
        if not os.path.exists(dst):
            base = os.environ.get('FLOOR_HTTP', 'https://remont-lab.online/flat3d/materials')
            data = urllib.request.urlopen(f'{base}/{src}', timeout=20).read()
            open(dst, 'wb').write(data)
        img = np.asarray(_Im.open(dst).convert('RGB').resize((512, 512), _Im.BILINEAR), np.float32)
    except Exception as e:  # noqa: BLE001 — нет фактуры: пол остаётся цветом паспорта, кадр собирается
        print(f'  scene3d: фактура пола {src} не загрузилась ({str(e)[:60]})', flush=True)
    if len(_FLOOR_IMG) > 16:
        _FLOOR_IMG.clear()
    _FLOOR_IMG[src] = img
    return img


def _paint_floor(canvas, sc, room, cam) -> bool:
    """ФАКТУРА ПОЛА НА КАДРЕ (demo-06): пиксели пола получают цвет карты по мировым X/Z — так же, как кладёт плитку живая
    сцена (`lib/viewer3d/rooms.ts`: u = x/плитка, v от дальней стены, текстура перевёрнута по Y), а свет и стыки clay
    сохраняются отношением яркости к цвету пола паспорта. Векторно, без мешей: доли секунды на кадр."""
    tex = (((getattr(room, 'finish', None) or {}).get('floor') or {}).get('tex'))
    if not tex or getattr(cam, 'ortho', False) or getattr(cam, 'cyl', False):
        return False
    img = _floor_image(tex['src'])
    if img is None:
        return False
    import math
    from planner.scene import SEMANTIC, _CLAY, _CLAY_BROWSER
    sem, depth = sc['semantic'], sc['depth']
    m = (sem == SEMANTIC['floor']) & np.isfinite(depth)
    if not m.any():
        return False
    Hp, Wp = depth.shape
    eye, fwd, right, up = cam.basis()
    focal = (Wp / 2) / math.tan(math.radians(cam.fov_deg) / 2)
    ys, xs = np.nonzero(m)
    dirs = (fwd[None, :] * focal + right[None, :] * (xs - Wp / 2)[:, None]
            + up[None, :] * (Hp / 2 + cam.shift_y * Hp - ys)[:, None])
    t = depth[ys, xs] / (dirs @ fwd)
    P = eye[None, :] + t[:, None] * dirs
    tx, ty = tex['tile']
    S = img.shape[0]
    col = (np.mod(P[:, 0] / tx, 1.0) * S).astype(np.int64) % S
    row = (np.mod((P[:, 2] - float(room.depth_cm)) / ty, 1.0) * S).astype(np.int64) % S
    hx = ((sc.get('finish') or {}).get('floor') or {}).get('colorHex')
    base = (tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5)) if isinstance(hx, str) and len(hx) == 7
            else (_CLAY_BROWSER if sc.get('palette') == 'browser' else _CLAY)['floor'])
    shade = canvas[ys, xs].mean(axis=1) / max(1.0, float(np.mean(base)))
    canvas[ys, xs] = np.clip(img[row, col] * shade[:, None], 0, 255)
    return True


def _paint_accent(canvas, sc, room, cam) -> bool:
    """АКЦЕНТНАЯ СТЕНА НА КАДРЕ (demo-07, Codex 16.10: сначала только цвет): сторону посчитала страница тем же расчётом сцены
    (`lib/configurator/accent.ts`); пиксели стены этой стороны (по мировой точке: ближайшая из x=0, x=W, z=0, z=D) получают
    цвет акцента с тем же светом и стыками — отношение к цвету стен паспорта."""
    w = (((getattr(room, 'finish', None) or {}).get('wall') or {}).get('opt') or {})
    acc = w.get('accent')
    if not acc or getattr(cam, 'ortho', False) or getattr(cam, 'cyl', False):
        return False
    import math
    from planner.scene import SEMANTIC
    sem, depth = sc['semantic'], sc['depth']
    m = (sem == SEMANTIC['wall']) & np.isfinite(depth)
    if not m.any():
        return False
    Hp, Wp = depth.shape
    eye, fwd, right, up = cam.basis()
    focal = (Wp / 2) / math.tan(math.radians(cam.fov_deg) / 2)
    ys, xs = np.nonzero(m)
    dirs = (fwd[None, :] * focal + right[None, :] * (xs - Wp / 2)[:, None] + up[None, :] * (Hp / 2 + cam.shift_y * Hp - ys)[:, None])
    P = eye[None, :] + (depth[ys, xs] / (dirs @ fwd))[:, None] * dirs
    W, D = float(room.width_cm), float(room.depth_cm)
    d = np.stack([np.abs(P[:, 2]), np.abs(D - P[:, 2]), np.abs(P[:, 0]), np.abs(W - P[:, 0])], 1)   # south, north, west, east
    side = np.array(['south', 'north', 'west', 'east'])[d.argmin(1)]
    sel = side == acc['side']
    if not sel.any():
        return False
    base = tuple(int(w['colorHex'][i:i + 2], 16) for i in (1, 3, 5))
    tgt = np.array([int(acc['colorHex'][i:i + 2], 16) for i in (1, 3, 5)], np.float32)
    yy, xx = ys[sel], xs[sel]
    shade = canvas[yy, xx].mean(axis=1) / max(1.0, float(np.mean(base)))
    canvas[yy, xx] = np.clip(tgt[None, :] * shade[:, None], 0, 255)
    return True


def scene3d_frame(room, placements, cam, sid_by_role: dict, photos_by_role: dict | None = None, preview: bool = True) -> tuple[Image.Image | None, dict]:
    """КАДР СЦЕНЫ ИЗ МЕШЕЙ (владелец 31.08: «по кнопке — фотография собранной 3D-сцены,
    в GPT пока не отправляем»): clay-комната + реальные меши в перспективе, общий z-буфер
    (правильные перекрытия). Нет меша — предмет остаётся clay-формой.

    `preview=False` (T-20261118-09/1, выгрузка сцены для Blender `cycles_probe/export_scene.py`): картинка кадра не нужна — нужны только действия по ходу
    (отбор мешей, разведение коллизий `_push_from_supports`, вызовы растеризатора/ковров/плоскостей, которые выгрузка подменяет записью). Рисование превью
    (clay-сцена, пол, акцентная стена, вид за проёмом, латание дырок) пропускается; возвращается (None, diag). По умолчанию — как всегда."""
    import mesh_render as MR
    import scene_mesh as SM
    # предмет либо МОДЕЛЬЮ, либо clay-формой — не оба (владелец 31.08: «если ставишь
    # реальную модель, абстрактную убирай»): сначала выясняем, у кого есть меш, и строим
    # clay-сцену БЕЗ них; глубины обеих половин делят один z-буфер — перекрытия честные
    orient = dict(_scene3d_orient())      # копия: в неё дописываются развороты обстановки
    # ПРОЁМЫ — МЕШАМИ. `room_clay` без этих проёмов, иначе плашка спорит с мешем за глубину.
    fixture_places, room_clay = _fixture_openings(room, orient)
    mesh_places, clay_places = list(fixture_places), []
    try:
        import asset_strategy as AS
    except Exception:  # noqa: BLE001
        AS = None
    rug_places, plane_places = [], []
    for place in placements:
        sid = sid_by_role.get(place.role)
        base = place.role.split(' ')[0]
        if base == 'ковёр':
            rug_places.append(place)           # фото на пол, не clay и не меш
            continue
        if is_wall_plane(place.role, place.item):
            plane_places.append(place)         # зеркало, картина — плоскость на стене (T-73), не clay и не меш
            continue
        # канон стратегий: не-hunyuan НЕ ставятся мешом; нет файла канона (контейнер!) —
        # жёсткий фолбэк по ролям, чтобы ковёр НИКОГДА не оказался мешом
        if sid and ((AS is not None and AS.strategy(base) != 'hunyuan3d')
                    or base in ('картина', 'зеркало', 'плед', 'шторы')):
            sid = None
        glb = _scene3d_glb(sid) if sid else None
        if glb is None and base == 'тв':
            # ТЕЛЕВИЗОР СОБИРАЕМ ПО РАЗМЕРУ, а не берём готовой моделью: у неё стойка вынесена
            # перед экраном и пересекает панель при любом развороте (см. `_tv_parts`).
            it = place.item
            key = f"tv:{round(float(it.w_cm))}x{round(float(it.h_cm or 70))}x{round(float(it.d_cm))}"
            if key not in _S3_PARTS:
                _S3_PARTS[key] = _tv_parts(float(it.w_cm), float(it.h_cm or 70),
                                           float(it.d_cm), float(it.d_cm) < 12)
            glb, sid = key, key
            orient.setdefault(key, {'yaw': 0.0, 'orient': 'kit:human'})
        if glb is None:
            fx = FIXTURE_MESH.get(base)
            if fx:
                g2 = _scene3d_glb(fx[0])
                if g2:
                    glb, sid = g2, fx[0]
                    # разворот фронта задан нами и точен — помечаем как выверенный вручную,
                    # иначе общее правило («применяем yaw только при уверенном фронте») его съест
                    orient.setdefault(sid, {'yaw': fx[1], 'orient': 'kit:human'})
        (mesh_places if glb else clay_places).append((place, sid, glb))
    coll_notes = _push_from_supports(mesh_places, clay_places, room)
    coll_notes += _push_from_supports(mesh_places, mesh_places, room)
    if preview:
        sc = compile_scene(room_clay, [p for p, _, _ in clay_places], cam)
        depth = sc['depth']
        H, W = depth.shape
        canvas = np.asarray(clay_render(sc)).astype(np.float32).copy()
        _paint_floor(canvas, sc, room, cam)          # фактура пола застройщика — до ковров и мебели (demo-06)
        _paint_accent(canvas, sc, room, cam)         # акцентная стена «за диваном» (demo-07)
        zbuf = depth.astype(np.float32).copy()
        zbuf[~np.isfinite(zbuf)] = 1e9
    else:                                            # без превью: размеры кадра — камеры, буферы-пустышки (подменённые записчики их не читают)
        H, W = int(cam.height), int(cam.width)
        canvas, zbuf = np.zeros((1, 1, 3), np.float32), np.full((1, 1), 1e9, np.float32)
    irs = getattr(room, 'openings_ir', None)
    if irs and preview:
        import opening_ir as OIR
        try:   # сквозь вырезанный проём (demo-04 п.3): окно — небо, дверь — коридор, вместо clay-плашек
            OIR.paint_beyond(canvas, zbuf, irs, cam, float(room.width_cm), float(room.depth_cm))
        except Exception as e:  # noqa: BLE001 — без перекраски кадр всё равно собирается
            print(f'  scene3d: вид за проёмом пропущен ({str(e)[:60]})', flush=True)
    used, missing = [], [p.role for p, _, _ in clay_places]
    # КАРТА ПРЕДМЕТОВ КАДРА: в какие пиксели лёг какой меш. Нужна, чтобы отличить просвет ВНУТРИ
    # предмета от честного фона — по z-буферу этого не видно, там записаны и стены комнаты.
    inst = np.zeros(zbuf.shape, np.int32)
    for place in rug_places:
        ph = photos_by_role.get(place.role) if photos_by_role else None
        if _paste_rug(canvas, zbuf, place, cam, W, H, ph):
            used.append(place.role + ' (фото-ковёр)')
        else:
            missing.append(place.role)
    for place in plane_places:
        mirror = place.role.split(' ')[0] == 'зеркало'
        ph = None if mirror or not photos_by_role else photos_by_role.get(place.role)
        if _paint_wall_plane(canvas, zbuf, place, cam, W, H, mirror, ph):
            used.append(place.role + (' (зеркало-плоскость)' if mirror else ' (плоскость)'))
    for place, sid, glb in mesh_places:
        try:
            parts = _scene3d_parts(glb)
            oinfo = orient.get(sid) or {}
            # ПРАВИЛО ДЛЯ ВСЕХ МОДЕЛЕЙ (владелец 31.08): канонический разворот применяем
            # ТОЛЬКО при уверенном фронте; симметричным и спорным — 0 (стол «вставал криво»
            # от ненужного разворота симметрика)
            # «уверенный» — по status решённых (orient_policy, T-20261105-56), не подстрокой: cabinet_* не уверенный
            from orient_policy import yaw_sure as _yaw_sure
            sure = _yaw_sure(oinfo)
            yaw = float(oinfo.get('yaw') or 0) if sure else 0.0
            # КОНВЕНЦИЯ ПЛАННЕРА И ДЕМО (сверено по geometry.footprint и SVG демо 31.08):
            # (x,y) — ЦЕНТР предмета; знак rot — ПЛЮС (сверено с планом владельца 31.08:
            # кресло rot=315 сиденьем к тв-тумбе; scene_mesh сам согласован с −rot планнера).
            # Прежний «центр-фикс» +w/2,+d/2 был ошибкой и смещал меши от clay.
            from planner.models import Placement as _P
            pc = _P(role=place.role, x=place.x, y=place.y, rot=float(place.rot or 0),
                    item=place.item, elev_cm=getattr(place, 'elev_cm', 0) or 0)
            # Г-ДИВАН: ОТТОМАНКА — С ТОЙ СТОРОНЫ, ЧТО ВЫБРАЛ РАССТАНОВЩИК (demo-03, владелец 14.10: «столик наезжает
            # на диван»). Модель нарисована со своей стороной; не совпала с `corner_left` — зеркалим, иначе оттоманка
            # въезжает в столик, поставленный по Г-следу (`planner/geometry.py:footprint`).
            mir = False
            if place.item is not None and getattr(place.item, 'corner', False):
                native = SM.chaise_side(parts, yaw)
                want = 'left' if place.item.corner_left else 'right'
                mir = native is not None and native != want
            SM.raster_mesh(canvas, zbuf, parts, pc, cam, W, H, yaw,
                           inst_buf=inst, inst_id=len(used) + 1, mirror=mir)
            used.append(place.role)
        except Exception as e:  # noqa: BLE001 — один битый меш не валит кадр
            print(f'  scene3d: {place.role} пропущен ({str(e)[:60]})')
            missing.append(place.role)
    # ЛАТАЕМ МИКРОДЫРКИ ПОСЛЕ УПРОЩЕНИЯ (владелец 02.09: «на диване проплешины»). Замер: у
    # полного меша сквозь предмет просвечивает 64 пикселя, у упрощённого — 967. Упрощение
    # расходит соседние треугольники на доли пикселя, и в щели видно стену. Поднимать
    # детализацию ради этого дорого; дешевле закрасить: пиксель, который НЕ рисовал ни один меш,
    # но окружён со всех сторон пикселями мешей, заполняем средним из соседей. Работает по
    # z-буферу, то есть по факту «здесь предмет», а не по цвету, и стоит миллисекунды.
    if preview:
        canvas = _fill_pinholes(canvas, inst)
        img = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), 'RGB')
    else:
        img = None
    diag = {'мешей': used, 'clay': missing}
    if coll_notes:
        diag['развод коллизий'] = coll_notes
    return img, diag


def render(n: int | None = None, layout: dict | None = None, cam_name: str = 'C1',
           save_prefix: str | None = None, quality: str = 'draft') -> dict:
    """Кадр(ы) комнаты. `draft` — один ракурс и быстрая модель, `realistic` — два ракурса
    (от окна и от входа), модель точности и больший размер коллажа.

    Модель реалистичного режима задаётся `REALISTIC_MODEL`. По плейбуку точности трек А — это
    `gpt-image-2 medium` у OpenAI, но на ключе 26.08 `insufficient_quota`, поэтому по умолчанию
    работает проверенный нами дубль на fal (`nano-banana-2/edit`, в A/B 10/10 точных предметов).
    """
    t0 = time.time()
    if layout is not None:
        room, placements, photos = scene_from_request(layout)
    else:
        from scene_build import load_scene      # только для режима «по номеру сета»
        room, placements = load_scene(n)
        sets = json.load(open(os.path.join(HERE, 'sets3.json'), encoding='utf-8'))
        items = sets[n - 1]['items']
        photos = {r: photo((items.get(r) or {}).get('img')) for r in items}
    # РАКУРС МОЖЕТ ЗАДАТЬ ЧЕЛОВЕК (владелец 01.09: «чтоб на плане можно было двигать точку
    # съёмки под углом, и от этого считывался кадр»). Пришёл `cams` — берём его, автоподбор не
    # трогаем: он остаётся, когда человек ничего не двигал. Точка всё равно клэмпится внутрь
    # комнаты — правило «сквозь стену не смотрим» не отменяется ничьим перетаскиванием.
    all_cams = cams_from_request(room, placements, layout)
    # ЧЕРНОВИК ДОЛЖЕН БЫТЬ БЫСТРЫМ (владелец 26.08: «уже 40 сек жду»): один ракурс вместо двух,
    # меньший лист и без уточнения якорей зрячей моделью — это ещё +8 с. Реалистичный режим
    # остаётся полным: два вида одним листом и уточнённые якоря.
    if quality == 'realistic':
        want = [c for c in all_cams if c.name in ('C1', 'C2')] or all_cams[:2]
        model, side, gq = REALISTIC_MODEL, 1536, os.environ.get('GPT_IMAGE_QUALITY', 'medium')
    else:
        # ДВА ВИДА И В ЧЕРНОВИКЕ (владелец 26.08: «мы же генерируем одну фотографию и режем на два
        # вида — где у тебя два вида?»). Скорость держим не числом ракурсов, а качеством и
        # размером листа: low + 1024 против medium + 1536 у реалистичного.
        want = [c for c in all_cams if c.name in ('C1', 'C2')] or all_cams[:2]
        model, side, gq = MODEL, 1024, DRAFT_QUALITY
    prefix = save_prefix or os.path.join(OUT, f'draft{n}')
    skus = {it['role']: it for it in (layout or {}).get('items', []) if it.get('role')}
    # РЕМОНТ ПОВЕРХ НАШЕГО КАДРА — ЕДИНСТВЕННЫЙ путь для «реалистично» (владелец 01.09:
    # «надо СИСТЕМНО всё применять»). Прежний путь строил СЕРЫЙ МАКЕТ и просил модель собрать
    # по нему сцену из товаров; теперь сцена у нас уже есть — из настоящих 3D-моделей, — и от
    # модели нужен только ремонт. Сборка листа, эталонов и промпта живёт в `improve_mode`, чтобы
    # страница исходников и боевой запрос не могли разойтись: один код на оба.
    if quality == 'realistic' and layout is not None and os.environ.get('IMPROVE_MODE', '1') == '1':
        # ГОТОВЫЙ РЕЗУЛЬТАТ ОТДАЁМ БЕЗ ПОВТОРНОЙ ОПЛАТЫ (владелец 01.09: «Load failed» на телефоне
        # при том, что на сервере генерация прошла — 55 с и HTTP 200). Связь на мобильном рвётся
        # на длинных запросах, а картинка уже сделана и оплачена. Повтор с тем же `src_id`
        # возвращает её с диска: человек нажимает ещё раз и получает своё фото, а не новый счёт.
        import improve_mode as IM
        # КЛЮЧ ОТВЕТА (demo-10, Codex 17.10 п.3): при кадрах из браузера — серверный, по содержимому кадров и всему, что уходит в
        # модель; одинаковые запросы ждут первый (одна оплата), второй берёт его ответ из кэша. Иначе — прежний `src_id`
        _bf = len(layout.get('views') or []) >= 2
        # ТАРИФ ФОТО (T-20261117-03): ОДИН эффективный тариф (`IM.effective_tariff`: mass — только тур с доверенным полем от сервиса кадров, иначе
        # standard) определяет качество вызова, сборку входов, ключ ответа и single_flight, проверку готового ответа и запись результата
        _tr = IM.effective_tariff(layout) if _bf else IM.STANDARD
        gq = IM.tariff_quality(_tr, gq)
        _cid = ('bf-' + IM.frames_key(layout, REALISTIC_MODEL, gq, _tr)) if _bf else layout.get('src_id')
        _sf = IM.single_flight(_cid) if _bf else None
        if _sf is not None:
            _sf.acquire(timeout=900)
        # замер задания для строки ФОТО-ЗАМЕР (photo-speed-monitor-01): путь, подготовка, модель — заполняются по ходу
        _pm = {'t0': time.time(), 'path': None, 'ours': None, 'model': None, 'tariff': _tr}
        try:
            _c = _improve_cache(_cid)
            import improve_mode as IM
            # ГОТОВЫЙ ОТВЕТ — ТОЛЬКО ТОЙ ЖЕ МОДЕЛИ, КАЧЕСТВА И ВЕРСИИ ПРОМПТА (demo-11, Codex 17.10): иначе после смены модели повтор с тем
            # же `src_id` вернул бы фото прежней модели как новое
            if _c and (_c.get('model') != f'improve/{REALISTIC_MODEL}' or _c.get('image_quality') != gq
                       or _c.get('prompt_version') != IM.prompt_version(layout) or (_c.get('tariff') or IM.STANDARD) != _tr):
                print('улучшение: готовый ответ другой модели/качества/промпта — не переиспользую', flush=True)
                _c = None
            if _c:
                print('улучшение: отдан готовый результат из кеша (повтор после обрыва связи)',
                      flush=True)
                return _c
            import improve_mode as IM
            # СЦЕНУ НЕ ПЕРЕСОБИРАЕМ (01.09). Кнопка «улучшить» нажимается на УЖЕ показанном кадре,
            # и его лист только что выложен как исходник запроса. Пересчёт двух видов в 2048 — это
            # ещё минута ожидания и, что важнее, риск отправить в модель НЕ ТО, что человек видел:
            # за это время мог смениться меш, ориентация или код. Берём готовый лист по `src_id`
            # из запроса; нет его — собираем (прямой вызов API, старый клиент).
            _t_our = time.time()
            # КАДРЫ ИЗ БРАУЗЕРА (demo-10): оба вида уже сняты страницей — серверный рендер не нужен
            built = None
            if _bf:
                try:
                    built = IM.build_from_views(layout, (layout or {}).get('style') or '', tariff=_tr)
                except Exception as e:  # noqa: BLE001 — кадр не скачался/не совпал: честно рисуем сами (запасной путь)
                    # тур пробы (T-20261109-34): серверной сцены для него нет — без кадров из браузера фото нет, не рисуем сами
                    if layout.get('trial'):
                        raise NoProductSheet(f'тур: кадры из браузера не взяты ({str(e)[:80]}) — серверного пути нет, платный вызов не делаю')
                    print(f'улучшение: кадры из браузера не взяты ({str(e)[:80]}) — рисую сам', flush=True)
                    _bf = False
            elif layout.get('trial'):
                raise NoProductSheet('тур: нет двух кадров из браузера — серверного пути нет, платный вызов не делаю')
            elif layout.get('src_id'):
                built = IM.from_sources(layout.get('src_id'))
            reused = built is not None and not _bf
            if built is None:
                built = IM.build(layout, (layout or {}).get('style') or '')
            _t_our = time.time() - _t_our
            _pm.update(path='browser' if _bf else 'source' if reused else 'server', ours=_t_our)
            print(f'улучшение: наша часть {_t_our:.1f}с '
                  + ('(кадры из браузера)' if _bf else '(лист взят из исходника, пересборки нет)' if reused
                     else '(ИСХОДНИКА НЕ БЫЛО — пересобрал, это потеря)'), flush=True)
            # без листа товаров — отказ ДО оплаты (room-photos-07 п.3): модель без эталонов рисует «не тот» набор
            IM.paid_gate(built)
            sheet, ident, prompt = built['sheet'], built.get('ident'), built['prompt']
            imgs = [sheet] + ([ident] if ident is not None else [])
            # ТРЕТИЙ ЛИСТ — В МОДЕЛЬ (demo-24): промпт с 01.09 говорил «IMAGE 3: декор … MUST appear», а сама картинка не уходила.
            # Теперь на нём и мягкое (подушки, шторы, плед); без листа эталонов номер «3» съехал бы на второй — тогда пустая карточка
            if built.get('dsheet') is not None and 'IMAGE 3' in prompt:
                imgs = [sheet, ident if ident is not None else Image.new('RGB', (64, 64), (255, 255, 255)), built['dsheet']]
            _t_gpt = time.time()
            out = gpt_edit(imgs, prompt, size=built.get('size') or IM.SIZE, quality=gq, model=REALISTIC_MODEL,
                           cost_label='trial' if layout.get('trial') else 'demo', cost_tariff=_tr)   # лист телефона — 3072×2048; цена — в photo-cost.jsonl
            _t_gpt = time.time() - _t_gpt
            _pm['model'] = _t_gpt
            _t_post = time.time()
            print(f'улучшение: модель {_t_gpt:.1f}с (размер {built.get("size") or IM.SIZE}, качество {gq}); '
                  f'итого {_t_our + _t_gpt:.1f}с, из них наши {100 * _t_our / max(_t_our + _t_gpt, .1):.0f}%',
                  flush=True)
            # ПОЛОСА — УСЛОВИЕ РЕЗКИ, А НЕ УКРАШЕНИЕ. Пропала — ответ негоден: `_split_pair` в этом
            # случае молча делит пополам, и оба вида уезжают (найдено в разборе 01.09).
            import numpy as _np
            a = _np.asarray(out.convert('RGB')).astype(int)
            _mg = (a[..., 0] > 170) & (a[..., 2] > 170) & (a[..., 1] < 110)
            # полоса — по ориентации листа: у телефона (виды бок о бок) она вертикальная — ищем столбцы (demo-10)
            band = _mg.mean(axis=0) if built.get('orient') == 'portrait' else _mg.mean(axis=1)
            if (band > 0.5).sum() < 8:
                # оплаченный ответ не выбрасываем молча — кладём рядом с исходниками для разбора
                try:
                    out.save(os.path.join(SRC_DIR, f'rejected-{time.strftime("%Y%m%d-%H%M%S")}.jpg'), quality=88)
                except Exception:  # noqa: BLE001
                    pass
                # RuntimeError, а не SystemExit: это ДОМЕННЫЙ отказ одного запроса, его обязан
                # увидеть и показать клиент, а не выход из программы (13.10).
                raise RuntimeError('модель закрасила разделительную полосу — резать нечем, ответ негоден')
            pieces = [_trim_band(x) for x in _split_pair(out)]   # остатки наклонной полосы по краям (demo-11)
            _luma = []
            if IM.render_source(layout):
                # НОРМИРОВКА ЯРКОСТИ (T-20261118-01/3): «Улучшить» темнит пол и стены; цель — «как вход» (рендер, который человек только что видел).
                # Одно усиление на вид по входному кадру Cycles — `improve_mode.match_luma`; после резки, до публикации. Сбой шага платный ответ не теряет
                try:
                    _refs = [_trim_band(x) for x in _split_pair(sheet)]
                    for _i, (_p, _r) in enumerate(zip(pieces, _refs)):
                        pieces[_i], _inf = IM.match_luma(_p, _r)
                        _luma.append(_inf)
                    print('улучшение: нормировка яркости по входу ' + '; '.join(f"×{x['gain']:.2f} (область {x['region_pct']:.0f} %)" for x in _luma), flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f'улучшение: нормировка яркости пропущена ({repr(e)[:100]})', flush=True)
                    _luma = []
            _tame = []
            if IM.render_source(layout) and IM.tame_on(layout):
                # ПРИГЛУШЕНИЕ СОЛНЕЧНЫХ ПЯТЕН (T-20261118-05): нейросеть дорисовывает пятна солнца на полу и стенах — `improve_mode.tame_new_light` по маскам
                # поверхностей рендера, после нормировки яркости. Нет маски ракурса или сбой шага — кадр остаётся как есть (платный ответ не теряем)
                try:
                    _refs2 = [_trim_band(x) for x in _split_pair(sheet)]
                    for _i, (_p, _r, _c) in enumerate(zip(pieces, _refs2, want)):
                        _sf2 = IM.surface_masks(layout['render']['mask_dir'], _c.name)
                        if _sf2 is None:
                            _tame.append({'camera': _c.name, 'skipped': 'no_mask'})
                            continue
                        pieces[_i], _tinf = IM.tame_new_light(_p, _r, _sf2)
                        _tame.append({'camera': _c.name, **_tinf})
                    print('улучшение: приглушение пятен света ' + '; '.join(f"{x.get('camera')} {x.get('patch_pct', 'нет маски')} %" for x in _tame), flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f'улучшение: приглушение пятен света пропущено ({repr(e)[:100]})', flush=True)
            stamp = time.strftime('%H%M%S')
            shots = [{'camera': c.name, 'url': _publish_frame(p_, f'improve-{stamp}-{c.name}.jpg'),
                      'diag': {}, 'anchors': []}
                     for c, p_ in zip(want, pieces)]
            # что именно нарисовало фото — в ответ и реестр (demo-11): модель, качество, версия и отпечаток промпта
            res = {'shots': shots, 'url': shots[0]['url'], 'model': f'improve/{REALISTIC_MODEL}', 'image_quality': gq,
                   'prompt_version': IM.prompt_version(layout), 'prompt_sha': IM.prompt_sha(prompt), 'tariff': _tr, 'luma': _luma, 'tame': _tame,
                       'sheet_orient': built.get('orient') or 'landscape',
                   'sources': built['src_url'], 'diag': {'clay': built['clay']},
                       # откуда кадры и сколько заняла наша часть до вызова модели (demo-10: цель ≤ 2 с при кадрах из браузера)
                       'timing': {'ours': round(_t_our, 2), 'model': round(_t_gpt, 1), 'frames': 'browser' if _bf else 'server'}}
            _improve_cache(_cid, res)      # см. ниже: обрыв связи не стоит генерации
            photo_mark(_pm, 'ok', post=time.time() - _t_post)
            return res
        except BaseException as e:     # отказ шлюза — SystemExit, денег нет — NoCreditsError: строку пишем и пробрасываем как было
            photo_mark(_pm, photo_outcome(e))
            raise
        finally:
            if _sf is not None:
                _sf.release()
    if quality == 'draft' and os.environ.get('SCENE3D', '1') == '1':
        # ЭСКИЗ — ЛЁГКИЕ МЕШИ (план draft-render-speed): 2,8 с на кадр вместо 11,5 при
        # расхождении ~1 % пикселей. Платный режим ниже рисует полными.
        S3_LITE[0] = os.environ.get('SCENE3D_LITE', '1') == '1'
        # КАДР, КОТОРЫЙ УЖЕ РИСОВАЛИ, НЕ РИСУЕМ ЗАНОВО (план draft-render-speed). Самый частый
        # случай — человек открыл стиль и нажал «Создать фото», ничего не двигая: расстановка
        # та же, камеры те же, код тот же — значит и кадр будет пиксель в пиксель тот же.
        # Отпечаток берём от того, что реально влияет на картинку.
        _ck = _draft_cache_key(layout)
        _hit = _DRAFT_CACHE.get(_ck)
        if _hit is not None and all(os.path.exists(os.path.join(FRAMES_DIR, n))
                                    for n in _hit.get('_files', [])):
            print(f'scene3d: кадр взят из кэша (расстановка не менялась)', flush=True)
            return _hit['res']
        # РЕЖИМ ПРОВЕРКИ (владелец 31.08): сырой кадр 3D-сцены без модели и без GPT
        # МЕШ ИЩЕМ ПО АРТИКУЛУ МОДЕЛИ (`msid`), А НЕ ТОВАРА (08.09, ADR-0196). Один меш на
        # модель: цветовой вариант делит форму с представителем семейства, своего файла у него
        # нет — и по своему артикулу он приезжал в кадр серой заглушкой. Старые страницы шлют
        # только `sid` — для них ничего не меняется.
        sid_by_role = {it['role']: (it.get('msid') or it.get('sid'))
                       for it in (layout or {}).get('items', []) if it.get('role')}
        # ДЕКОР ТОЖЕ ИЩЕТ СВОЮ МОДЕЛЬ (08.09): он приходит отдельным списком, потому что стоит не
        # на полу, а на столешнице; без этой строки ваза вставала бы в кадр серой коробкой.
        for _d in (layout or {}).get('decor', []) or []:
            _sk = _d.get('sku') or {}
            if _d.get('role') and (_sk.get('msid') or _sk.get('sid')):
                sid_by_role[_d['role']] = _sk.get('msid') or _sk.get('sid')
        # КАМЕРА ВСЕГДА ВНУТРИ ПЕРИМЕТРА (владелец 31.08: «сквозь стену смотреть нельзя
        # ни в каких сценах»): глаз клэмпится внутрь комнаты с отступом от стен
        def _inside(cam):
            ex, ey, ez = (float(v) for v in cam.eye)
            pad = 3.0
            nx = min(max(ex, pad), room.width_cm - pad)
            nz = min(max(ez, pad), room.depth_cm - pad)
            if nx == ex and nz == ez:
                return cam
            return Camera(name=cam.name, eye=(nx, ey, nz), target=cam.target,
                          fov_deg=cam.fov_deg, width=cam.width, height=cam.height)
        want = [_inside(c) for c in want]
        # обе камеры ПАРАЛЛЕЛЬНО (владелец 31.08 «это же параллелить можно»): numpy
        # отпускает GIL, ядер на DEV хватает; кадр и scp-доставка каждой камеры — свой тред
        stamp = time.strftime('%H%M%S')

        _views = {}

        def _one_cam(cam):
            img, diag = scene3d_frame(room, placements, cam, sid_by_role, photos)
            _views[cam.name] = img
            url = _publish_frame(img, f'scene3d-{stamp}-{cam.name}.jpg')
            return {'camera': cam.name, 'url': url, 'diag': diag, 'anchors': []}
        # МЕШИ РАЗБИРАЕМ ДО ФОРКА (план draft-render-speed, 02.09). Кадры считаются в двух
        # дочерних процессах, а кэш разобранных мешей жил ТОЛЬКО в них: после ответа дети
        # умирали, и следующий запрос снова парсил восемь GLB и снова их упрощал — по разу на
        # каждого ребёнка. Замер: 10,7 с на запрос при 2,8 с самой растеризации. Греем кэш в
        # родителе: дети получают его копированием при форке и сразу рисуют.
        _t_warm = time.time()
        for _sid in {v for v in sid_by_role.values() if v and ':' not in str(v)}:
            try:
                _g = _scene3d_glb(_sid)
                if _g:
                    _scene3d_parts(_g)
            except Exception as _e:  # noqa: BLE001 — не разобрался: кадр рисуем, но НЕ молча
                print(f'  прогрев меша {_sid} не удался: {str(_e)[:70]}', flush=True)
        _t_warm = time.time() - _t_warm
        if _t_warm > 0.3:
            print(f'scene3d: разбор мешей {_t_warm:.1f} с (дальше из памяти)', flush=True)
        if os.environ.get('SCENE3D_PROCS') == '1' and len(want) > 1:
            # ДВА ПРОЦЕССА через fork (DEV, 12 ядер): треды упирались в GIL питон-цикла
            # растеризации. Pool пиклит callable по имени — воркер модульный, аргументы
            # наследуются форком через глобал _S3_JOB, назад едут JPEG-байты
            import multiprocessing as _mp
            global _S3_JOB
            _S3_JOB = (room, placements, want, sid_by_role, photos)
            with _mp.get_context('fork').Pool(2) as pool:
                got = pool.map(_s3_cam_job, range(len(want)))
            shots = []
            for name, data, diag in got:
                import io as _io
                _img = Image.open(_io.BytesIO(data)).convert('RGB')
                _views[name] = _img
                url = _publish_frame(_img, f'scene3d-{stamp}-{name}.jpg')
                shots.append({'camera': name, 'url': url, 'diag': diag, 'anchors': []})
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=2) as ex:
                shots = list(ex.map(_one_cam, want))
        # ЧЕРНОВИК И ЕСТЬ ИСХОДНИК ЗАПРОСА (владелец 01.09: «когда жму — собирается сцена, эта
        # сцена должна быть в черновике на отправку, с ракурсов с полосой объединяй; она же
        # должна быть исходником запроса»). Склеиваем ТЕ ЖЕ два кадра, что человек сейчас видит,
        # и выкладываем страницу запроса. Так «показанное» и «отправляемое» физически одно и то
        # же изображение — разойтись они не могут.
        # ИСХОДНИК ЗАПРОСА СОБИРАЕМ В ФОНЕ (план draft-render-speed, 02.09). Замер: склейка листа
        # двух видов, лист эталонов товаров и доставка на сервер занимают 4,9 с — половину
        # времени ответа. А нужны они ТОЛЬКО если человек потом нажмёт «Улучшить фото».
        # Заставлять всех ждать ради этого случая неправильно: отдаём кадры сразу, исходник
        # доезжает через несколько секунд. Адрес известен заранее (он строится из метки времени),
        # поэтому страница получает его в том же ответе. Нажали «улучшить» раньше, чем исходник
        # готов, — режим улучшения просто пересоберёт сцену сам, как делал всегда.
        src_url = None
        if len(_views) > 1:
            src_url = ((PUBLIC_BASE + SRC_URL + '/improve-' + stamp + '/') if PUBLIC_BASE
                       else os.path.join(SRC_DIR, 'improve-' + stamp))
            _vlist = [_views[c.name] for c in want if c.name in _views]
            _lay = layout or {}

            def _pub_src(lay=_lay, st=stamp):
                """Лист для ПЛАТНОЙ модели собираем заново, полными мешами и в её размере.

                Раньше сюда отдавались уже готовые кадры черновика — и это давало двойной изъян
                (замер 02.09): лист выходил 1344×1886 при запрашиваемых у модели 2048×3072,
                то есть она растягивала вход на 7 % и второй вид приезжал смещённым; а после
                ускорения эскиза кадры стали ещё и с УПРОЩЁННЫМИ мешами — мы платили бы за
                генерацию по огрублённой геометрии. Черновик остаётся быстрым для человека,
                а вход для модели готовится здесь, в фоне, и потому никого не задерживает.
                """
                # ЖДЁМ, ПОКА ЧЕЛОВЕК ЗАКОНЧИТ ДВИГАТЬ (план paid-path-speed). Пока он таскает
                # мебель, черновики летят один за другим; собирать тяжёлый лист на каждый —
                # тридцать секунд ядра впустую, да ещё в ущерб следующему черновику. Ждём паузу
                # и собираем только для ПОСЛЕДНЕЙ расстановки: предыдущие всё равно устарели.
                _SRC_PENDING[0] = st
                time.sleep(float(os.environ.get('SRC_DEBOUNCE_S', 8)))
                if _SRC_PENDING[0] != st:
                    return
                # НЕТ ДЕНЕГ НА «УЛУЧШИТЬ» — ЛИСТ НЕ СОБИРАЕМ (demo-03, 14.10): он нужен только платной модели, а сборка
                # полными мешами — пик ~1,5 ГБ, на DEV с 7,6 ГБ это убивал earlyoom (три падения рендера за день).
                # Деньги появятся — лист соберёт сам режим улучшения (по src_id или заново).
                _bal = gw_credits()
                if _bal is not None and _bal < float(os.environ.get('REALISTIC_MIN_BALANCE', '0.30')):
                    print(f'scene3d: исходник для «Улучшить» не собираю — у шлюза нет денег (баланс {_bal:.2f} $)', flush=True)
                    return
                _t = time.time()
                # ФОНОВАЯ СБОРКА НЕ ДОЛЖНА ОТНИМАТЬ ЯДРА У ЧЕЛОВЕКА (замер 02.09: пока она шла,
                # черновик просел с 4,8 до 9,1 с). Понижаем приоритет потока и держим её в
                # одиночку: два таких сборщика разом бессмысленны — лист нужен один.
                try:
                    os.nice(10)
                except Exception:  # noqa: BLE001 — не дали понизить: не повод отменять сборку
                    pass
                if not _SRC_LOCK.acquire(blocking=False):
                    print('scene3d: исходник уже собирается — пропускаю повтор', flush=True)
                    return
                try:
                    # СБОРКА ИДЁТ ОТДЕЛЬНЫМ ПРОЦЕССОМ, А НЕ ПОТОКОМ (замер 02.09). В потоке она
                    # ставила ОБЩИЙ флаг `S3_LITE[0] = False` (платному входу нужны полные меши),
                    # и любой черновик, попавший в это окно, тихо рисовался полными мешами:
                    # два одинаковых запроса подряд дали 15,1 с и 39,6 с и 19 742 разных пикселя.
                    # Отдельный процесс не может тронуть флаг родителя, а заодно не отнимает GIL.
                    import multiprocessing as _mp
                    pr = _mp.get_context('fork').Process(target=_src_child,
                                                         args=(lay, (lay or {}).get('style') or '',
                                                               st), daemon=True)
                    pr.start()
                    pr.join()
                    if pr.exitcode == 0:
                        print(f'scene3d: исходник запроса готов за {time.time()-_t:.1f} с '
                              f'(фоном, полные меши)', flush=True)
                    else:
                        print(f'  исходник запроса не собран (код {pr.exitcode})', flush=True)
                except Exception as e:  # noqa: BLE001 — не собрался: кадры уже отданы
                    print(f'  исходник запроса не собран: {str(e)[:90]}', flush=True)
                finally:
                    _SRC_LOCK.release()
            threading.Thread(target=_pub_src, daemon=True).start()
        sec = round(time.time() - t0, 1)
        print(f'scene3d: кадров {len(shots)}, {sec} с (без модели)')
        first = shots[0] if shots else {'url': '', 'diag': {}}
        res = {'shots': shots, 'sources': src_url, 'timing': None,
               'cams': [{'name': c.name, 'x': round(c.eye[0], 1), 'y': round(c.eye[2], 1),
                         'fov': c.fov_deg} for c in want],
               'model': 'scene3d-raw', 'quality': quality, 'sec': sec,
               'file': '', 'url': first.get('url', ''), 'diag': first.get('diag', {})}
        # кладём в кэш вместе со списком файлов: если кадры удалят с диска, запись не сработает
        if len(_DRAFT_CACHE) > DRAFT_CACHE_MAX:
            _DRAFT_CACHE.clear()
        _DRAFT_CACHE[_ck] = {'res': res,
                             '_files': [(sh.get('url') or '').rsplit('/', 1)[-1] for sh in shots]}
        return res
    if model.startswith('openai/'):
        # трек А работает и на одном ракурсе: тот же рецепт, просто лист без второй половины
        shots = _sheet_gpt(room, placements, photos, want, prefix, side, skus, model, gq,
                           style=str((layout or {}).get('style') or ''))
    elif len(want) > 1:
        shots = _sheet(room, placements, photos, want, prefix, model, side, skus)
    else:
        shots = [_one_camera(room, placements, photos, want[0], prefix, model, side, skus)]
    sec = round(time.time() - t0, 1)
    print(f'{quality}: кадров {len([s for s in shots if s["url"]])} из {len(want)}, {sec} с, модель {model}')
    for s in shots:
        print('  ' + s['camera'] + ' ' + json.dumps(s['diag'], ensure_ascii=False))
    first = shots[0] if shots else {'url': '', 'diag': {}}
    return {'shots': [{'camera': s['camera'], 'url': s['url'], 'anchors': s.get('anchors') or [],
                       'sources': s.get('sources')} for s in shots if s['url']],
            'sources': next((s.get('sources') for s in shots if s.get('sources')), None),
            'timing': next((s.get('timing') for s in shots if s.get('timing')), None),
            'model': model, 'quality': quality, 'sec': sec,
            'file': f'{prefix}-{first.get("camera", "C1")}.jpg',
            'url': first.get('url', ''), 'diag': first.get('diag', {})}


def warm() -> float:
    """Прогрев: холодный старт модели — 76 с, прогретая — 5.5 с. Зовём, когда человек начал двигать."""
    t = time.time()
    px = Image.new('RGB', (256, 256), (220, 220, 220))
    try:
        fal_run(MODEL, {'prompt': 'keep as is', 'num_images': 1,
                        'image_urls': [uri_from_image(px)]}, fal_key(), timeout=120)
    except SystemExit:
        pass
    return round(time.time() - t, 1)


def tv_selftest() -> int:
    """Таблица случаев на правило телевизора: размер по расстоянию, потолок по тумбе, подвес."""
    cases = [
        # (расстояние, ширина тумбы, высота тумбы) → (дюймы, как поставлен)
        ((120, 200, 45), (43, 'на тумбе')),      # близко — маленький, тумба не мешает
        ((180, 200, 45), (50, 'на тумбе')),
        ((230, 200, 45), (55, 'на тумбе')),
        ((280, 200, 45), (65, 'на тумбе')),
        ((330, 200, 45), (75, 'на тумбе')),
        ((400, 230, 45), (85, 'на тумбе')),      # далеко — крупный (тумба 230 не режет)
        ((400, 200, 45), (81, 'на тумбе')),      # та же даль, тумба 200 → потолок 180 см
        ((400, 120, 45), (49, 'на тумбе')),      # узкая тумба режет 85″ до 49″
        ((280, 139, 90), (57, 'на стене')),      # высокая тумба → вешаем
    ]
    bad = 0
    for (dist, sw, sh), (want_inch, want_how) in cases:
        inch, w, h, elev, how = tv_spec(dist, sw, sh)
        if (inch, how) != (want_inch, want_how):
            bad += 1
            print(f'  FAIL {dist}см тумба {sw}x{sh}: получили {inch}″ {how}, '
                  f'ждали {want_inch}″ {want_how}')
        if w > sw:
            bad += 1
            print(f'  FAIL экран {w:.1f} шире тумбы {sw}')
        if abs(w / h - 16 / 9) > 0.02:
            bad += 1
            print(f'  FAIL пропорции не 16:9: {w:.1f}x{h:.1f}')
    print(f'tv_spec selftest: случаев {len(cases)}, ошибок {bad}')
    return 1 if bad else 0


if __name__ == '__main__':
    if '--tv-selftest' in sys.argv:
        sys.exit(tv_selftest())
    if '--warm' in sys.argv:
        print(f'прогрев: {warm()} с')
    elif '--layout' in sys.argv:
        pl = json.load(open(sys.argv[sys.argv.index('--layout') + 1], encoding='utf-8'))
        render(layout=pl, save_prefix=os.path.join(OUT, 'draft-live'))
    else:
        render(int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 10)
