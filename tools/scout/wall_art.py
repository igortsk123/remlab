"""КАРТИНЫ НАД МЕБЕЛЬЮ В НАБОРАХ ВИТРИНЫ (план viz-decor-01 шаг 3, T-20261112-26; владелец TG 1645/1656: «картины — только товары
каталога»). Сборка витрины (`flat215_demo.main`) добавляет в декор гостиной и спальни 1–2 картины стиля варианта — строкой
списка с ценой (сумма страницы считает декор сама) и предметом 3D: место над опорой считает расчёт сцены от ТЕКУЩЕЙ расстановки
(`lib/configurator/wall-art.ts:placeWallArt`), здесь — только какой товар и сколько.

- Числа — одно место с 3D: `data/flat3d/wall-art.json` (опоры, доля ширины, подъём над опорой, зазор до потолка, толщина).
- Товар — каталог (`demo_swap_pool.soft_pool('картина')`: в продаже, живое фото, балл стиля ≥ порога ленты); габарит Ш×В из
  карточки, глубины у картин нет — толщина подрамника из правил.
- Выбор: одна картина или пара похожего размера, ширина (пары — с зазором) ближе всего к доле `share` ширины опоры, внутри
  коридора `share_range`; по высоте влезает между верхом опоры (+ подъём) и потолком (− зазор). Нет такой — картины нет (честно).
- Только картины с рисунком (владелец TG 1567/1568): белый рельеф на белом (`has_content` ложь) в набор по умолчанию не попадает.
- Белое поле фото товара срезаем (`crop_white`): полотно в 3D — фото без поля (`sku.img_art`).
- Выключатель: `enabled: false` в правилах или `DEMO_WALL_ART=0` — сборка картин не добавляет.
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.normpath(os.path.join(HERE, '..', '..', 'data', 'flat3d', 'wall-art.json'))
CEILING_CM = 270.0
SKU_KEYS = ('name', 'price', 'price_at', 'img', 'url', 'shop', 'basis', 'sid', 'name_en', 'colour_en')
# пара — «комплект»: обе стороны отличаются не больше чем на 15 %
PAIR_SIMILAR = 0.15
# штраф пары против одной картины, пары из разных серий («Монстера» + «Абстракция») и повтора товара, уже взятого другим
# вариантом (разнообразие витрины) — в долях отклонения от `share`
PAIR_PENALTY, SERIES_PENALTY, USED_PENALTY = 0.05, 0.05, 0.06


def rules(path: str = RULES_PATH) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def enabled(r: dict) -> bool:
    return bool(r.get('enabled')) and os.environ.get('DEMO_WALL_ART', '1') != '0'


def base_role(role: str | None) -> str:
    return re.sub(r'\s+\d+$', '', role or '').strip()


def is_art(d: dict, r: dict) -> bool:
    """Картина декора: стратегия плоскости или роль из правил (тот же признак, что `fromDemo.ts:isWallArtDecor`)."""
    return d.get('strategy') == 'procedural_plane' or base_role(d.get('role')) == r['role']


def is_rug(role: str | None) -> bool:
    """Ковёр — плита с фото товара (`fromDemo.ts:isRugRole`: роль начинается с «ковёр»); ему тоже срезаем белое поле фото."""
    return str(role or '').startswith('ковёр')


# Поверхность стены отстоит от линии комнаты на 1 см; спинка rot 0 — к южной стене, 90 — к западной, 180 — к северной, 270 — к восточной.
# Порт `lib/configurator/wall-art-geo.ts:backWall` + проверка `wall-art.ts:supportAgainstWall`; сверка на одних данных — `tests/fixtures/wall-art-back.json`
WALL_INSET_CM = 1.0
BACK_WALL = {0: 'south', 90: 'west', 180: 'north', 270: 'east'}


def right_angle(rot: float) -> int | None:
    """Поворот, кратный 90° (допуск 1°), → 0/90/180/270; косо стоящая мебель — None."""
    rr = ((float(rot) % 360) + 360) % 360
    k = round(rr / 90) % 4
    return k * 90 if abs(rr - round(rr / 90) * 90) <= 1 else None


def back_wall(room_wd: tuple, it: dict) -> tuple | None:
    """Стена за спинкой предмета и зазор спинки до неё, см (предмет в координатах комнаты: x, y, rot, глубина `d`); косо — None."""
    rot = right_angle(it.get('rot') or 0)
    if rot is None:
        return None
    w, d = float(room_wd[0]), float(room_wd[1])
    wall, half, x, y = BACK_WALL[rot], float(it['d']) / 2, float(it['x']), float(it['y'])
    gap = {'south': y - half, 'north': d - (y + half), 'west': x - half, 'east': w - (x + half)}[wall]
    return wall, gap


def at_wall(it: dict, room_wd: tuple, r: dict) -> bool:
    """Опора стоит спинкой к стене (зазор ≤ `back_gap_cm`, не глубже стены) — иначе сцена картину над ней не вешает (диван посреди комнаты)."""
    back = back_wall(room_wd, it)
    return bool(back) and -WALL_INSET_CM - 1 <= back[1] <= float(r['back_gap_cm'])


def supports(items: list, r: dict, room_wd: tuple | None = None) -> list:
    """Опоры картины в наборе по порядку правил (кровать → диван → комод), с шириной и высотой. Есть `room_wd` (Ш, Г комнаты) — только те,
    что стоят спинкой у стены: сцена берёт первую опору с местом, а не первую по роли."""
    return [it for role in r['supports'] for it in items
            if base_role(it.get('role')) == role and it.get('w') and it.get('h') and (room_wd is None or at_wall(it, room_wd, r))]


def support(items: list, r: dict) -> dict | None:
    """Первая опора по порядку правил (без проверки стены — сборка витрины `/demo`)."""
    return next(iter(supports(items, r)), None)


def headroom(sup: dict, ceiling: float, r: dict) -> float:
    """Высота стены под картину над опорой, см: потолок − зазор − (верх опоры + подъём)."""
    a = r['above_cm']
    top = float(sup.get('elev') or 0) + float(sup['h']) + float(a.get(base_role(sup.get('role')), a.get('*', 22)))
    return ceiling - float(r['ceiling_gap_cm']) - top


def metrics(c) -> dict:
    """Числа центра полотна (c — массив N×3, каналы 0–255): `ink` — доля площади, цвет которой отличается от «фона» (медианного цвета)
    не меньше `ink_delta` (евклид по RGB) — то есть сам рисунок, а не лёгкий рельеф; `chroma` — средний размах каналов; `luma` — средняя яркость."""
    import numpy as np
    a = np.asarray(c, np.float32).reshape(-1, 3)
    d = np.sqrt(((a - np.median(a, axis=0)) ** 2).sum(axis=1))
    return {'ink_d': d, 'chroma': float((a.max(axis=1) - a.min(axis=1)).mean()), 'luma': float((a @ np.array([0.2126, 0.7152, 0.0722], np.float32)).mean())}


def canvas_metrics(a, r: dict | None = None) -> dict:
    """ЕДИНАЯ мера полотна для подбора в набор, пересборки витрины и сторожей кадра (T-20261118-03/2): `a` — картинка H×W×3 (каналы 0–255).
    Центр (`art_content.center`) — как раньше (`metrics`); плюс `full_d` — отличие от медианного цвета по ВСЕЙ площади внутри полей
    `art_content.full_margin`: тёмный рисунок на светлом фоне, лежащий по краям, а не в центре («Абстракция Черный»), иначе читался «пустым»."""
    import numpy as np
    ac = (r or rules())['art_content']
    a = np.asarray(a, np.float32)
    h, w = a.shape[:2]
    x0, y0, x1, y1 = ac['center']
    m = metrics(a[int(h * y0):int(h * y1), int(w * x0):int(w * x1)])
    k = float(ac.get('full_margin', 0.08))
    m['full_d'] = metrics(a[int(h * k):int(h * (1 - k)), int(w * k):int(w * (1 - k))])['ink_d']
    return m


def content_stats(src: str, r: dict | None = None) -> dict:
    """Метрики полотна по файлу фото товара (см. `canvas_metrics`, `has_content`)."""
    import numpy as np
    from PIL import Image
    return canvas_metrics(np.asarray(Image.open(src).convert('RGB'), np.float32), r)


def has_content(m: dict, r: dict | None = None) -> bool:
    """Картина с рисунком, а не белая / тон-в-тон: рисунок занимает ≥ `min_ink_pct` % площади центра (отличается от фона не меньше
    `ink_delta`), ИЛИ цвет сильный (размах каналов ≥ `min_chroma`), ИЛИ полотно тёмное (яркость < `dark_luma`; тёмная плоскость — не «белая»).
    Светлое полотно (яркость ≥ `light_luma`) — только с КОНТРАСТНЫМ рисунком: ≥ `light_min_ink_pct` % площади с отличием ≥ `light_ink_delta`.
    Светлый фон с тонкими или бледными линиями (белый/кремовый рельеф, бледная мята) — нет; контрастный рисунок может лежать и по всей площади
    полотна (≥ `full_min_ink_pct` % с отличием ≥ `light_ink_delta` внутри полей `full_margin`; `m['full_d']` из `canvas_metrics`)."""
    ac = (r or rules())['art_content']
    ink = float((m['ink_d'] >= float(ac['ink_delta'])).mean()) * 100.0
    if m['chroma'] >= float(ac['min_chroma']):
        return True                                                   # сильный цвет
    if m['luma'] >= float(ac['light_luma']):                          # светлое полотно: бледный рисунок на светлом — почти белая; нужен контрастный
        if float((m['ink_d'] >= float(ac['light_ink_delta'])).mean()) * 100.0 >= float(ac['light_min_ink_pct']):
            return True                                               # контрастный рисунок в центре
        full = m.get('full_d')                                        # или по всей площади (T-03/2): тёмные формы по краям светлого полотна
        return full is not None and float((full >= float(ac['light_ink_delta'])).mean()) * 100.0 >= float(ac['full_min_ink_pct'])
    return ink >= float(ac['min_ink_pct']) or m['luma'] < float(ac['dark_luma'])


def series(name: str | None) -> str:
    """Серия картины — первое слово названия после «Картина» и магазина («Картина divan.ru Рельеф-2 Арки Белый» → «рельеф»)."""
    words = [w for w in re.split(r'\s+', (name or '').lower()) if w and w != 'картина' and '.' not in w]
    return re.sub(r'-\d+$', '', words[0]) if words else ''


def _similar(p: dict, q: dict) -> bool:
    return all(abs(float(p[k]) - float(q[k])) <= PAIR_SIMILAR * max(float(p[k]), float(q[k])) for k in ('w', 'h'))


def group_ratio(group: list, sup: dict, r: dict) -> float:
    """Ширина группы картин (пары — с зазором `pair_gap_cm`) / ширина опоры."""
    return (sum(float(p['w']) for p in group) + float(r['pair_gap_cm']) * (len(group) - 1)) / float(sup['w'])


def fits(group: list, sup: dict, ceiling: float, r: dict) -> bool:
    """ЕДИНСТВЕННОЕ условие «сцена повесит группу картин (строки с габаритом Ш×В) над опорой»: доля ширины не выше верха `share_range`
    (как `wall-art.ts:hangOver`, нижнюю границу сцена не проверяет) и высота под потолок. Его берут подбор (`pick`) и пересчёт (`refit`)."""
    return bool(group) and group_ratio(group, sup, r) <= r['share_range'][1] and max(float(p['h']) for p in group) <= headroom(sup, ceiling, r)


def pick(cands: list, sup: dict, ceiling: float, r: dict, used: set | None = None) -> list:
    """1–2 картины к опоре из групп, что проходят `fits` (сцена повесит) и не уже нижней границы `share_range` (выбор сборки: картина не
    должна теряться на стене — это предпочтение подбора, не условие «повесит»); ближе всего к `share`. → [] — нет."""
    used = used or set()
    ok = [p for p in cands if p.get('w') and p.get('h')]
    best = None
    groups = [[p] for p in ok]
    if int(r.get('max_count') or 1) >= 2:
        groups += [[p, q] for i, p in enumerate(ok) for q in ok[i + 1:] if _similar(p, q)]
    for g in groups:
        if not fits(g, sup, ceiling, r) or group_ratio(g, sup, r) < r['share_range'][0]:
            continue
        score = (abs(group_ratio(g, sup, r) - float(r['share'])) + PAIR_PENALTY * (len(g) - 1) + USED_PENALTY * sum(p.get('sid') in used for p in g)
                 + SERIES_PENALTY * (len({series(p.get('name')) for p in g}) - 1))
        # СНАЧАЛА — сколько картин группы уже висит в других вариантах (T-20261216-raznye-tovary, слово директора: разные товары в разных
        # комнатах): группа без повторов всегда лучше группы с повтором, даже если по ширине та ближе к `share`; повтор остаётся только
        # когда без него в коридоре доли ничего нет. Раньше штраф 0,06 слабее разницы по ширине — Рельеф Черный висел в трёх спальнях
        key = (sum(p.get('sid') in used for p in g), score)
        if best is None or key < best[0]:
            best = (key, g)
    return best[1] if best else []


def refit(v: dict, ceiling: float, r: dict | None = None, room_wd: tuple | None = None) -> list:
    """ПОСЛЕ ЛЮБОЙ ПОДМЕНЫ ОПОРЫ (диван, кровать, комод сменили товар — размер другой) картины варианта пересчитываются по тому же условию, что
    `pick`: картины подобраны под ширину прежней опоры, а сцена вешает группу, только если она влезает в коридор доли новой (`wall-art.ts:hangOver`),
    иначе показывает одну первую, остальные — `unplaced`: в цене есть, в 3D нет (z47-068: диван 240 → 175 см, пара 170 см = 97 % вместо ≤ 85 %).
    Опора — первая по порядку правил, что стоит спинкой у стены (`room_wd` — Ш, Г комнаты; `at_wall`, одно правило с сценой): кровать
    посреди комнаты картине не опора (спальни тура Bnnl4DNMuVGm7CEmb32fxA: 4 картины в цене, в 3D нет), сцена идёт к следующей опоре.
    Группа подходит — как была; первая одна подходит — остальные убираем; ни одна или опоры нет — убираем все. → имена убранных."""
    r = r or rules()
    arts = [d for d in v.get('decor') or [] if is_art(d, r)]
    if not arts or not enabled(r):
        return []
    rows = [{'w': (d.get('sku') or {}).get('w'), 'h': (d.get('sku') or {}).get('h')} for d in arts]
    keep = 0
    if all(p['w'] and p['h'] for p in rows):
        keep = next((n for sup in supports(v.get('items') or [], r, room_wd) for n in range(len(arts), 0, -1)
                     if fits(rows[:n], sup, ceiling, r)), 0)
    gone = arts[keep:]
    v['decor'] = [d for d in v['decor'] if not any(d is g for g in gone)]
    return [(d.get('sku') or {}).get('name') for d in gone]


def room_kind(data: dict, v: dict) -> str:
    rid = v.get('room_id') or 'living'
    for x in data.get('apartment_rooms') or []:
        if x.get('id') == rid and x.get('kind'):
            return x['kind']
    return 'living' if rid == 'living' else rid.split('-')[0]


def ceiling_of(data: dict, v: dict, default: float | None) -> float:
    geo = (data.get('rooms_geo') or {}).get(v.get('room_id') or 'living') or data.get('room') or {}
    return float(geo.get('height_cm') or default or CEILING_CM)


def room_wd_of(data: dict, v: dict) -> tuple | None:
    """Ширина и глубина комнаты варианта, см (коробка сцены — `rooms_geo`, как `ceiling_of`); нет размеров — None (стену не проверяем)."""
    geo = (data.get('rooms_geo') or {}).get(v.get('room_id') or 'living') or data.get('room') or {}
    return (float(geo['w']), float(geo['d'])) if geo.get('w') and geo.get('d') else None


def decor_row(p: dict, role: str, r: dict) -> dict:
    sku = {k: p.get(k) for k in SKU_KEYS if p.get(k) is not None}
    sku.update({'msid': None, 'pack': 1, 'w': float(p['w']), 'd': float(r['depth_cm']), 'h': float(p['h'])})
    return {'role': role, 'strategy': 'procedural_plane', 'sku': sku}


def feed_rows(pool: list, r: dict) -> list:
    """Лента замен картины: строки пула с толщиной подрамника (примерка страницы требует Ш и Г) и без пометки мягкого."""
    return [{**{k: v for k, v in p.items() if k != 'soft'}, 'd': float(r['depth_cm']), 'strategy': 'procedural_plane'}
            for p in pool if p.get('w') and p.get('h')]


def annotate(data: dict, pool: list, r: dict | None = None, ceiling: float | None = None,
             kinds: tuple = ('living', 'bedroom'), blank: set | None = None) -> list:
    """Картины в декор вариантов гостиной и спальни + ленты замен (`картина`, `bedroom:картина`). → [(вариант, опора, имена)]."""
    r = r or rules()
    if not enabled(r):
        return []
    out, used, feeds_for = [], set(), set()
    for v in data.get('variants') or []:
        kind = room_kind(data, v)
        if kind not in kinds or any(is_art(d, r) for d in v.get('decor') or []):
            continue
        sup = support(v.get('items') or [], r)
        if not sup:
            continue
        st = v.get('style')
        # `blank` — фото (img) картин без рисунка (`has_content`): в набор по умолчанию не берём, в лентах замен остаются
        cands = [p for p in pool if (p.get('style') == st or st in (p.get('styles') or [])) and p.get('img') not in (blank or ())]
        got = pick(cands, sup, ceiling_of(data, v, ceiling), r, used)
        if not got:
            out.append((v.get('id'), base_role(sup.get('role')), []))
            continue
        v.setdefault('decor', []).extend(decor_row(p, r['role'] + (f' {k + 1}' if k else ''), r) for k, p in enumerate(got))
        used.update(p.get('sid') for p in got)
        feeds_for.add(kind)
        out.append((v.get('id'), base_role(sup.get('role')), [p.get('name') for p in got]))
    rows = feed_rows(pool, r)
    for kind in feeds_for:
        data.setdefault('feeds', {})[r['role'] if kind == 'living' else f"{kind}:{r['role']}"] = [dict(p) for p in rows]
    return out


def crop_white(src: str, dst: str, r: dict | None = None, max_px: int = 900, aspect: float | None = None) -> bool:
    """Срезать белое поле фото товара (`cropped_image`) и записать JPEG. Нечего срезать — файл не пишем (→ False)."""
    out = cropped_image(src, r, max_px, aspect)
    if out is None:
        return False
    out.save(dst, 'JPEG', quality=ART_JPEG_Q)
    return True


ART_JPEG_Q = 88


def cropped_image(src: str, r: dict | None = None, max_px: int = 900, aspect: float | None = None):
    """Фото товара без белого поля — то, что рисует 3D (`sku.img_art`): строки и столбцы, где «не белых» (любой канал < thr) пикселей меньше
    0,5 %, — поле. Поле меньше `min_margin_pct` стороны со всех сторон — не трогаем (→ None). Итог — картинка до `max_px` по длинной стороне.
    `aspect` — Ш/В товара: срез вышел шире или выше больше чем на 12 % (светло-серый фон снимка у белой картины) — лишнее
    по длинной стороне снимаем поровну с краёв, полотно не растягивается."""
    import numpy as np
    from PIL import Image
    wc = (r or rules())['white_crop']
    im = Image.open(src).convert('RGB')
    a = np.asarray(im)
    ink = (a < int(wc['thr'])).any(axis=2)
    rows = np.where(ink.mean(axis=1) > 0.005)[0]
    cols = np.where(ink.mean(axis=0) > 0.005)[0]
    if not len(rows) or not len(cols):
        return None
    h, w = ink.shape
    box = (int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1)
    m = float(wc['min_margin_pct']) / 100
    if box[0] < w * m and box[1] < h * m and w - box[2] < w * m and h - box[3] < h * m:
        return None
    bw, bh = box[2] - box[0], box[3] - box[1]
    if aspect and abs(bw / bh / aspect - 1) > 0.12:
        if bw / bh > aspect:
            cut = (bw - round(bh * aspect)) // 2
            box = (box[0] + cut, box[1], box[2] - cut, box[3])
        else:
            cut = (bh - round(bw / aspect)) // 2
            box = (box[0], box[1] + cut, box[2], box[3] - cut)
    out = im.crop(box)
    out.thumbnail((max_px, max_px))
    return out


def art_source(src: str) -> str:
    """Файл, из которого `annotate_crop` режет полотно для 3D: крупная копия `-l.jpg`, нет — плитка."""
    big = src[:-4] + '-l.jpg'
    return big if os.path.exists(big) else src


def art_stats(src: str, p: dict | None = None, r: dict | None = None) -> dict:
    """Метрики центра полотна КАК ОНО НАРИСОВАНО В 3D: то же фото, тот же срез белого поля и тот же JPEG (`ART_JPEG_Q`), что у `img_art`
    (`annotate_crop`), — а не сырое фото товара с белым полем: у картины, занимающей часть кадра, центр сырого фото и центр полотна в 3D —
    разные куски (T-20261118-01/1: «Абстракция Черный» проходила по фото и браковалась сторожем по текстуре сцены). Один критерий
    (`has_content` + `metrics`) для подбора в набор, пересборки готовой витрины и сторожа кадра (`cycles_probe/render_cycles.py`)."""
    import io

    import numpy as np
    from PIL import Image
    r = r or rules()
    asp = float(p['w']) / float(p['h']) if p and p.get('w') and p.get('h') else None
    try:
        im = cropped_image(art_source(src), r, aspect=asp)
    except (OSError, ValueError):
        im = None
    if im is None:
        return content_stats(src, r)
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=ART_JPEG_Q)
    buf.seek(0)
    return canvas_metrics(np.asarray(Image.open(buf).convert('RGB'), np.float32), r)


def annotate_crop(data: dict, out_dir: str, r: dict | None = None) -> tuple[int, int]:
    """Фото картин (декор вариантов и ленты) и ковров (предметы вариантов и ленты `ковёр`) без белого поля → `sku.img_art` / `img_art` строки ленты (`img/<имя>-art.jpg`).
    Источник — крупная копия `-l.jpg`, нет — плитка. → (срезано, всего)."""
    r = r or rules()
    done, seen = 0, {}

    def one(p: dict, rug: bool = False) -> None:
        nonlocal done
        img = p.get('img') or ''
        if not img.startswith('img/'):
            return
        if img not in seen:
            src = os.path.join(out_dir, img)
            name = 'img/' + os.path.basename(img)[:-4] + '-art.jpg'
            w_, h_ = p.get('w'), p.get('d') if rug else p.get('h')    # ковёр — плита Ш×Г (h = 1 см, толщина), картина — Ш×В
            if not rug and w_ and h_ and p.get('img_aspect'):         # Ш и В карточки перепутаны — по фото, как в сцене (`flat_orient.orient`, rules/flat-orient.json)
                import flat_orient as _FO
                w_, h_, _ = _FO.orient(float(w_), float(h_), p['img_aspect'])
            asp = float(w_) / float(h_) if w_ and h_ else None
            try:
                seen[img] = name if crop_white(art_source(src), os.path.join(out_dir, name), r, aspect=asp) else None
            except (OSError, ValueError):
                seen[img] = None
        if seen[img]:
            p['img_art'] = seen[img]
            done += 1
    targets = [d.get('sku') or {} for v in data.get('variants') or [] for d in v.get('decor') or [] if is_art(d, r)]
    targets += [p for k, lst in (data.get('feeds') or {}).items() if base_role(k.split(':')[-1]) == r['role'] for p in lst]
    for p in targets:
        one(p)
    rugs = [it.get('sku') or {} for v in data.get('variants') or [] for it in v.get('items') or [] if is_rug(it.get('role'))]
    rugs += [p for k, lst in (data.get('feeds') or {}).items() if is_rug(k.split(':')[-1]) for p in lst]
    for p in rugs:
        one(p, True)
    return done, len(targets) + len(rugs)
