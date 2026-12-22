"""План Этажей (plan.v1 рисовальщика Planwalk) для «Посмотреть в 3D» после правки окон и дверей владельцем (план try-skvoznoy-02, С4; T-try-S4).

Канон правок — `result` задания (см листа, `opening_edits.apply`: окна и двери владельца на копии результата). Здесь тот же итог переносится на
ИСХОДНЫЙ план агента (`plan-clean.json`), чтобы 3D показал те же окна и двери, что 2D на странице:
  * переходник `etazhi/plan_to_result.convert_level` кладёт проёмы уровня `levels[i]` в панель `p{i}` по порядку, пропуская проём без стены
    и на стене короче 1 см, и переводит единицы плана в см умножением на `k` (`m` → 100) без сдвига. Поэтому распознанный проём `s<n>` панели —
    ровно n-й из НЕпропущенных проёмов уровня (`kept_openings`);
  * проём без правки (`user` нет) остаётся в плане как был (поля агента целиком); правленый — та же запись с новой стеной, `offset`, `width`, `type`;
    снятый (нет в итоговой панели) — убирается; добавленный (`u…`) — новый проём `id = u_<ключ>` на ближайшей стене.
  * стена правленого проёма — его прежняя, если центр от неё ближе `KEEP_WALL_CM` (у угла дверь не перескакивает на соседнюю), иначе ближайшая;
    окно — только на наружной стене (страница другого не даёт), дальше `WALL_NEAR_CM` от стен — не ложится (в журнал).

Правки агента (S1–S3 плана try-redaktor-plana-01): «проём» (`opening`) → тип `passage` plan.v1; правленая комната (`rooms_from_result`) — имя
человека и площадь Ш × Д в `area` (стены и полигоны 3D не двигаются, как и 2D; тяга стен — S4).

Площадь комнаты — одна для 2D и 3D (директор 29.11): `fill_areas` ставит комнате без площади с листа `area` «внутри стен» — контур по осям стен
минус полосы стен (толщина своя или по виду, как у Planwalk и переходника: наружная 30, внутренняя 12, перегородка 8 см). Planwalk показывает
заданную площадь как есть (без «~»), страница берёт её из того же плана. Площадь с листа (`area`) не трогается.
"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

import room_edits

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}          # = plan_to_result.UNIT
THICK_CM = {'exterior': 30.0, 'interior': 12.0, 'partition': 8.0}
KEEP_WALL_CM = 25.0
WALL_NEAR_CM = 60.0


def unit_k(plan: dict) -> float:
    return UNIT.get(plan.get('units', 'cm'), 1.0)


def _seg(p, a, b) -> tuple[float, float, float]:
    """(расстояние, проекция вдоль отрезка от `a`, длина) — точка `p` к отрезку a→b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    if L <= 0:
        return math.hypot(p[0] - a[0], p[1] - a[1]), 0.0, 0.0
    t = max(0.0, min(L, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return math.hypot(p[0] - a[0] - dx * t / L, p[1] - a[1] - dy * t / L), t, L


def _cm(pt, k: float) -> list:
    return [float(pt[0]) * k, float(pt[1]) * k]


def kept_openings(level: dict, k: float) -> list[int]:
    """Индексы проёмов уровня, которые переходник положил в панель (тот же отбор, что `convert_level`)."""
    walls = {w.get('id'): w for w in level.get('walls') or []}
    out = []
    for j, o in enumerate(level.get('openings') or []):
        w = walls.get(o.get('wall'))
        if not w:
            continue
        a, b = _cm(w['from'], k), _cm(w['to'], k)
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1.0:
            continue
        out.append(j)
    return out


def _place(level: dict, k: float, c: list, width_cm: float, kind: str, prefer: str | None) -> dict | None:
    """Стена и смещение проёма с центром `c` (см) и шириной `width_cm` → {wall, offset, width} в единицах плана; не у стены — None."""
    best = None
    for w in level.get('walls') or []:
        if kind == 'window' and w.get('kind') != 'exterior':
            continue
        a, b = _cm(w['from'], k), _cm(w['to'], k)
        d, t, L = _seg(c, a, b)
        if L < 1.0:
            continue
        if w.get('id') == prefer and d <= KEEP_WALL_CM:
            best = (-1.0, w, t, L)
            break
        if best is None or d < best[0]:
            best = (d, w, t, L)
    if best is None or best[0] > WALL_NEAR_CM:
        return None
    _, w, t, L = best
    wid = min(float(width_cm), L)
    off = max(0.0, min(L - wid, t - wid / 2))
    return {'wall': w['id'], 'offset': round(off / k, 4), 'width': round(wid / k, 4)}


def _new_id(key: str, used: set) -> str:
    base = 'u_' + re.sub(r'[^A-Za-z0-9_]', '_', key[1:])[:32]
    oid, n = base, 2
    while oid in used:
        oid, n = f'{base}_{n}', n + 1
    used.add(oid)
    return oid


def rooms_from_result(level: dict, panel: dict, i: int, k: float, log=None) -> int:
    """Правки комнат агента (S1 плана try-redaktor-plana-01) → комнаты уровня для 3D: комната `p<i>-r<j>` переходника = j-я комната
    уровня (`plan_to_result.convert_level`). Имя, данное человеком (`user_name`), — в `name`; размер (`edited`) — площадь `area` = Ш × Д
    (S3, та же, что на 2D: `room_edits._scaled`; у комнаты с контуром, S4, — по контуру, `room_edits.area_m2`). Стены 3D идут за 2D-планом:
    сдвинутая стена (контур комнаты, S4) — и в 3D на новом месте (`walls_from_result`, `follow_point`), без контура — как прочитаны.
    → сколько комнат правлено."""
    src = level.get('rooms') or []
    n = 0
    gone: set = set()
    for r in panel.get('rooms') or []:
        if r.get('split_of') or not (r.get('edited') or r.get('user_name')):      # часть Б разреза — `split_from_result`
            continue
        m = re.fullmatch(rf'p{i}-r(\d+)', str(r.get('id') or ''))
        if m is None or int(m.group(1)) >= len(src):
            if log:
                log(f'3D: правленая комната {r.get("id")} уровня {i} не сопоставлена с планом — без правки')
            continue
        room = src[int(m.group(1))]
        if r.get('user_name') and r.get('name'):
            room['name'] = str(r['name'])[:80]
        if r.get('edited') and r.get('areaM2'):
            room['area'] = round(float(r['areaM2']) * 1e4 / (k * k), 4)        # в единицах плана² (обратное переходнику)
        if (r.get('split_line') or r.get('merged')) and r.get('contour'):      # родитель разреза — часть А; слитая комната — контур обеих
            room['polygon'] = [[round(p[0] / k, 4), round(p[1] / k, 4)] for p in r['contour']]
        for gid in r.get('merged_rooms') or []:                                 # слитая комната: её полигон уже внутри контура выжившей — второго пола нет
            g = re.fullmatch(rf'p{i}-r(\d+)', str(gid or ''))
            if g is not None and int(g.group(1)) < len(src):
                gone.add(int(g.group(1)))
        n += 1
    if gone:
        level['rooms'] = [x for j, x in enumerate(src) if j not in gone]
        if log:
            log(f'3D: слитые комнаты уровня {i} убраны — {len(gone)}')
    return n


def split_from_result(level: dict, panel: dict, k: float, log=None) -> int:
    """Разрез комнаты новой стеной (Z44 К9) → 3D: часть Б (`room_edits._split_apply`: `split_of`, `split_line`) — новая комната уровня, линия —
    новая стена `partition` толщиной `split_wall_cm` (plan-editor.json — то же число, что у страницы и у полосы стен панели). Проёмы стоят на прежних стенах и едут как были. → сколько частей добавлено."""
    n = 0
    for r in panel.get('rooms') or []:
        if not (r.get('split_of') and r.get('contour') and r.get('split_line')):
            continue
        used = {str(w.get('id')) for w in level.get('walls') or []}
        wid, j = f'u_cut_{n}', n
        while wid in used:
            j += 1
            wid = f'u_cut_{j}'
        (x1, y1), (x2, y2) = r['split_line']
        level.setdefault('walls', []).append({'id': wid, 'from': [round(x1 / k, 4), round(y1 / k, 4)], 'to': [round(x2 / k, 4), round(y2 / k, 4)],
                                              'kind': 'partition',
                                              'thickness': round(room_edits.SPLIT_WALL_CM / k, 4)})   # одно число с планом: plan-editor.json:split_wall_cm (Z112)
        level.setdefault('rooms', []).append({'id': f'u_{r["id"]}'[:40], 'name': str(r.get('name') or '')[:80],
                                              'polygon': [[round(p[0] / k, 4), round(p[1] / k, 4)] for p in r['contour']],
                                              'area': round(float(r.get('areaM2') or 0) * 1e4 / (k * k), 4)})
        n += 1
    if n and log:
        log(f'3D: разрез комнаты новой стеной — добавлено комнат {n}')
    return n


def _merged_walls(level: dict, panel: dict, k: float, log=None) -> int:
    """«Слить с соседней»: у выжившей комнаты метка `merged` (`room_edits._merged_apply`) — стены уровня, целиком лежащие внутри её нового контура
    (общая стена; наружные и стены третьих комнат выходят за контур), уходят. → сколько стен убрано."""
    try:
        from shapely.geometry import LineString, Polygon
    except ImportError:
        return 0
    shapes = [Polygon(r['contour']) for r in panel.get('rooms') or [] if r.get('merged') and len(r.get('contour') or []) >= 3]
    if not shapes or not level.get('walls'):
        return 0

    def inside(w):                 # середина глубже контура (наружная стена идёт по его границе), не меньше 90 % длины внутри
        ln = LineString([_cm(w['from'], k), _cm(w['to'], k)])
        return ln.length > 0 and any(s.buffer(-2.0).contains(ln.interpolate(0.5, normalized=True)) and s.buffer(1.0).intersection(ln).length >= 0.9 * ln.length
                                     for s in shapes)
    keep = [w for w in level['walls'] if not inside(w)]
    n = len(level['walls']) - len(keep)
    level['walls'] = keep
    if n and log:
        log(f'3D: слияние комнат — убрано стен {n}')
    return n


def walls_from_result(level: dict, panel: dict, k: float, log=None) -> int:
    """Тяга стены (S4 плана try-redaktor-plana-01) → 3D: у комнат панели с контуром правки (`room_edits._contoured`: `moved_from` — прежний
    контур) стены уровня и полигоны комнат едут за контуром тем же правилом, что полосы стен 2D (`room_edits.follow_point`: у вершины — как
    вершина, у ребра — доля вдоль и отступ сохраняются). Проёмы стоят на стене (`wall` + `offset`) — едут с ней; правленые страницей — `_place`
    после этого. Правило геометрическое: без id стен и комнат. → сколько точек (концы стен, вершины полигонов) сдвинуто."""
    pairs = [(r['moved_from']['contour'], r['contour']) for r in panel.get('rooms') or []
             if r.get('moved_from') and len(r['moved_from'].get('contour') or []) == len(r.get('contour') or []) >= 3]
    n = _merged_walls(level, panel, k, log)
    if not pairs:
        return n

    def move(pt):
        nonlocal n
        p = _cm(pt, k)
        q = room_edits.follow_point(p, pairs)
        if q == p:
            return list(pt)
        n += 1
        return [round(q[0] / k, 4), round(q[1] / k, 4)]

    for w in level.get('walls') or []:
        w['from'], w['to'] = move(w['from']), move(w['to'])
    for r in level.get('rooms') or []:
        if r.get('polygon'):
            r['polygon'] = [move(p) for p in r['polygon']]
    if log:
        log(f'3D: тяга стены — сдвинуто точек {n} (контуров комнат {len(pairs)})')
    return n


def from_result(plan: dict, edited: dict, log=None) -> dict:
    """Копия плана с правками итоговой панели `edited` (результат после `room_edits.apply` и `opening_edits.apply`): имя и площадь
    правленых комнат (`rooms_from_result`), окна и двери. Панели без ключей проёмов — проёмы уровня как были. → новый план (исходный не
    меняется)."""
    out = copy.deepcopy(plan)
    k = unit_k(plan)
    pans = {str(p.get('id')): p for p in edited.get('panels') or []}
    for i, lv in enumerate(out.get('levels') or []):
        pan = pans.get(f'p{i}')
        if pan is not None:
            rooms_from_result(lv, pan, i, k, log)
            walls_from_result(lv, pan, k, log)
            split_from_result(lv, pan, k, log)
        if pan is None or not any('key' in o for o in pan.get('openings') or []):
            continue
        src = lv.get('openings') or []
        kept = kept_openings(lv, k)
        skipped = [src[j] for j in range(len(src)) if j not in set(kept)]
        used = {str(o.get('id')) for o in src}
        new = []
        for o in pan.get('openings') or []:
            key = str(o.get('key') or '')
            # вид результата → тип plan.v1 (обратное `plan_to_result`: passage → opening); «проём» человека — passage (S2)
            kind = {'window': 'window', 'opening': 'passage'}.get(o.get('kind'), 'door')
            if key[:1] == 's' and key[1:].isdigit() and int(key[1:]) < len(kept):
                rec = copy.deepcopy(src[kept[int(key[1:])]])
                if not o.get('user'):
                    new.append(rec)
                    continue
                at = _place(lv, k, o['c'], float(o['widthCm']), kind, rec.get('wall'))
                if at is None:
                    if log:
                        log(f'3D: проём {key} уровня {i} не у стены — оставлен как прочитан')
                    new.append(rec)
                    continue
                rec.update(at, type=kind)
                new.append(rec)
                continue
            if key[:1] == 'u':
                at = _place(lv, k, o['c'], float(o['widthCm']), kind, None)
                if at is None:
                    if log:
                        log(f'3D: добавленный проём {key} уровня {i} не у {"наружной " if kind == "window" else ""}стены — в 3D не ложится')
                    continue
                new.append({'id': _new_id(key, used), **at, 'type': kind})
        lv['openings'] = new + skipped
    return out


def _thick(w: dict, k: float) -> float:
    """Толщина стены в единицах плана: своя, иначе по виду (как Planwalk: exterior 0,30 м, interior 0,12, partition 0,08)."""
    t = w.get('thickness')
    if isinstance(t, (int, float)) and t > 0:
        return float(t)
    return THICK_CM.get(w.get('kind'), THICK_CM['interior']) / k


def net_area_m2(room: dict, level: dict, k: float) -> float | None:
    """Площадь комнаты внутри стен, м²: контур по осям стен минус полосы стен уровня. Кривой контур — None."""
    from shapely.geometry import LineString, Polygon
    from shapely.ops import unary_union
    pts = room.get('polygon') or []
    if len(pts) < 3:
        return None
    pg = Polygon([(float(x), float(y)) for x, y in pts])
    if not pg.is_valid:
        pg = pg.buffer(0)
    if pg.is_empty:
        return None
    bands = [LineString([tuple(w['from']), tuple(w['to'])]).buffer(_thick(w, k) / 2, cap_style=2)
             for w in level.get('walls') or [] if math.dist(w['from'], w['to']) > 0]
    net = pg.difference(unary_union(bands)) if bands else pg
    return round(net.area * k * k / 1e4, 2)


def fill_areas(plan: dict) -> dict:
    """Копия плана: комнатам без площади с листа — `area` внутри стен (в единицах плана², как поле plan.v1). Площадь с листа не трогается."""
    out = copy.deepcopy(plan)
    k = unit_k(plan)
    for lv in out.get('levels') or []:
        for r in lv.get('rooms') or []:
            a = r.get('area')
            if isinstance(a, (int, float)) and a > 0:
                continue
            m2 = net_area_m2(r, lv, k)
            if m2 is not None and m2 > 0:
                r['area'] = round(m2 * 1e4 / (k * k), 6)
    return out


PLANWALK_HTML = Path(__file__).resolve().parents[2] / 'public' / 'vendor' / 'planwalk' / 'planwalk.html'
PLANWALK_KINDS = {'walls': 'wall', 'openings': 'opening', 'rooms': 'room', 'stairs': 'stair', 'furniture': 'furniture'}   # список этажа → объект схемы
SLUZHEBNOE_PLAN = ('tolshchina_lista',)            # запас, если схему просмотрщика не прочитать: ключи корня плана, которые пишет наш код
SLUZHEBNOE_STENA = 'thickness_px'                   # запас: у стены `thickness_px`, `thickness_px_n`, `thickness_px_ok`, `thickness_px_vid` (`etazhi/tolshchina.py`)


def _skobki(t: str, i: int) -> str:
    """Текст объекта `{…}` в минифицированной схеме с позиции открывающей скобки (в строках схемы скобок нет)."""
    d = 0
    for j in range(i, len(t)):
        d += (t[j] == '{') - (t[j] == '}')
        if d == 0:
            return t[i:j + 1]
    raise ValueError('скобки схемы Planwalk не сошлись')


def _klyuchi_verhnie(obj: str) -> list:
    """Ключи верхнего уровня объекта `{a:…,b:…}` (строки в кавычках пропускаем)."""
    keys, d, i = [], 0, 0
    while i < len(obj):
        c = obj[i]
        if c == '"':
            i = obj.index('"', i + 1) + 1
            continue
        if c in '{[':
            d += 1
        elif c in '}]':
            d -= 1
        elif d == 1 and obj[i - 1] in '{,':
            m = re.match(r'[A-Za-z_][A-Za-z0-9_]*(?=:)', obj[i:])
            if m:
                keys.append(m.group(0))
                i += len(m.group(0))
                continue
        i += 1
    return keys


_PLANWALK_CACHE: dict = {}


def planwalk_klyuchi(path=None) -> dict:
    """Допустимые ключи plan.v1 по СТРОГОЙ схеме просмотрщика (`public/vendor/planwalk/planwalk.html`, `additionalProperties:false`):
    {'root', 'level', 'wall', 'opening', 'room', 'stair', 'furniture': [ключи]}. Разбор вендорного файла, не списком руками: обновили просмотрщик —
    правило обновилось само. Не нашли объект схемы / скобки не сошлись → ValueError (звавший решает, что делать). `meta` в схеме свободный — не здесь."""
    p = Path(path) if path else PLANWALK_HTML
    if str(p) in _PLANWALK_CACHE:
        return _PLANWALK_CACHE[str(p)]
    t = p.read_text(encoding='utf-8')
    out = {}
    for name in ('level', 'wall', 'opening', 'room', 'stair', 'furniture'):
        m = re.search(r'(?<![A-Za-z_$])%s:\{type:"object"' % name, t)
        if not m:
            raise ValueError(f'в planwalk.html нет схемы «{name}»')
        obj = _skobki(t, m.start() + len(name) + 1)
        k = obj.find('properties:{')
        if k < 0 or 'additionalProperties:!1' not in obj[:k]:
            raise ValueError(f'схема «{name}» в planwalk.html не строгая или без properties')
        out[name] = _klyuchi_verhnie(_skobki(t, m.start() + len(name) + 1 + k + len('properties:')))
    m = re.search(r'additionalProperties:!1,properties:\{version:\{const:1\}', t)
    if not m:
        raise ValueError('в planwalk.html нет схемы корня плана')
    out['root'] = _klyuchi_verhnie(_skobki(t, m.start() + len('additionalProperties:!1,properties:')))
    _PLANWALK_CACHE[str(p)] = out
    return out


def ubrat_sluzhebnoe(plan: dict, log=None, path=None) -> dict:
    """Копия плана для Planwalk («Посмотреть в 3D»): на каждом уровне (корень, этаж, стена, проём, комната, лестница, мебель) остаются только ключи,
    которые разрешает строгая схема просмотрщика (`planwalk_klyuchi`); `meta` свободный — не трогаем. Всё остальное — наши служебные поля
    (`thickness_px*`, `tolshchina_lista`, `src`/`storona`/`komnata` у дорисованных дверей и окон балкона…) — в копию не идёт: просмотрщик показывает
    по каждому красную плашку «properties ignored» и значок ошибок на странице клиента. План на диске и `thickness` агента не меняются (копия).
    Схему не прочитать (нет файла, формат вендорного файла сменился) → запасной путь: убираем только известные нам поля замера толщины, `log` скажет.
    T-20261130-planwalk-lishnie-klyuchi (директор router 30.11); ранее — T-20261130-tolshchina-po-pikselyam. Тест: `tests/floorplan/test_planwalk_klyuchi.py`."""
    out = copy.deepcopy(plan)
    try:
        ok = planwalk_klyuchi(path)
    except (OSError, ValueError) as e:
        if log:
            log(f'схема Planwalk не прочитана ({type(e).__name__}: {e}) — убираю только поля замера толщины')
        for k in SLUZHEBNOE_PLAN:
            out.pop(k, None)
        for lv in out.get('levels') or []:
            for w in (lv.get('walls') or []) if isinstance(lv, dict) else []:
                for k in [k for k in w if str(k).startswith(SLUZHEBNOE_STENA)]:
                    del w[k]
        return out
    for k in [k for k in out if k not in ok['root'] and k != 'meta']:
        del out[k]
    for lv in out.get('levels') or []:
        if not isinstance(lv, dict):
            continue
        for k in [k for k in lv if k not in ok['level']]:
            del lv[k]
        for key, kind in PLANWALK_KINDS.items():
            for x in lv.get(key) or []:
                if isinstance(x, dict):
                    for k in [k for k in x if k not in ok[kind]]:
                        del x[k]
    return out


PROYOMY_RULES = Path(__file__).resolve().parent / 'etazhi' / 'rules' / 'proyomy-v-stene.json'
_UMOLCH_CACHE: dict = {}


def planwalk_umolchaniya(path=None) -> dict:
    """Умолчания просмотрщика для проёмов и высоты этажа — разбор `planwalk.html` (не списком руками): {'level': м, 'door'|'window'|'passage': (высота м, подоконник м)}.
    Не нашли — ValueError (звавший берёт запас из `rules/proyomy-v-stene.json`)."""
    p = Path(path) if path else PLANWALK_HTML
    if str(p) in _UMOLCH_CACHE:
        return _UMOLCH_CACHE[str(p)]
    t = p.read_text(encoding='utf-8')
    m = re.search(r'levelHeight:([0-9.]+)', t)
    if not m:
        raise ValueError('в planwalk.html нет levelHeight')
    out = {'level': float(m.group(1))}
    for kind in ('door', 'window', 'passage'):
        m = re.search(r'(?<![A-Za-z_$])%s:Object\.freeze\(\{height:([0-9.]+),sill:([0-9.]+)\}\)' % kind, t)
        if not m:
            raise ValueError(f'в planwalk.html нет умолчаний проёма «{kind}»')
        out[kind] = (float(m.group(1)), float(m.group(2)))
    _UMOLCH_CACHE[str(p)] = out
    return out


def _proyomy_pravila() -> dict:
    return json.loads(PROYOMY_RULES.read_text(encoding='utf-8'))


def v_stene(wh: float, h: float, s: float, min_h: float) -> tuple[float, float]:
    """(подоконник, высота) м проёма, влезающего в стену высотой `wh`: подоконник остаётся, пока над ним не меньше `min_h`
    (режем высоту до `wh − s`); иначе подоконник опускаем (не ниже 0), высота = min(высота, стена)."""
    if wh - s >= min_h - 1e-9:
        return s, min(h, wh - s)
    h2 = min(h, wh)
    return max(0.0, wh - h2), h2


def vpisat_proyomy(plan: dict, log=None, path=None) -> dict:
    """Копия плана для Planwalk: каждый проём ЦЕЛИКОМ внутри своей стены — `sill + height ≤ высота стены` (стена: `height`, иначе `level.height`, иначе
    умолчание просмотрщика 2,7 м; у проёма без `height`/`sill` — умолчания просмотрщика: окно 1,2/0,9, дверь 2,05/0, проход 2,1/0). Иначе просмотрщик
    пишет E007 «window is 1.2 m tall but wall is only 1 m high» и красный значок («Посмотреть в 3D»). Живой случай: окно без `height` на стене-парапете
    `height: 1.0` (балкон/лоджия) — и дорисованное кодом (`okna_balkona.py`), и нарисованное агентом.
    Трогаем ТОЛЬКО нарушителей и пишем им явные `sill`/`height` (`v_stene`); остальные проёмы не меняются. Парапет 1 м → окно «подоконник 0, высота 1,0».
    Работает на всех стенах и видах проёма. Плана на диске и 3D-тура (`plan_to_result` высоты проёмов не читает) не касается; идемпотентно.
    Пороги и выключатель — `etazhi/rules/proyomy-v-stene.json`. T-20261201-okna-balkona-e007 (директор router 01.12). Тест: `tests/floorplan/test_proyomy_v_stene.py`."""
    out = copy.deepcopy(plan)
    R = _proyomy_pravila()
    if not R.get('enabled', True):
        return out
    try:
        um = planwalk_umolchaniya(path)
    except (OSError, ValueError) as e:
        if log:
            log(f'умолчания Planwalk не прочитаны ({type(e).__name__}: {e}) — беру запас из правил')
        z = R['umolchaniya_zapas']
        um = {'level': z['level'], **{k: tuple(z[k]) for k in ('door', 'window', 'passage')}}
    k = unit_k(out) / 100.0                           # м в единице плана
    tol, min_h, n = float(R['dopusk_m']), float(R['min_proyom_m']), 0
    for lv in out.get('levels') or []:
        if not isinstance(lv, dict):
            continue
        try:
            lh = float(lv['height']) * k if lv.get('height') is not None else um['level']
        except (TypeError, ValueError):
            continue
        walls = {w.get('id'): w for w in lv.get('walls') or [] if isinstance(w, dict)}
        for o in lv.get('openings') or []:
            w = walls.get(o.get('wall')) if isinstance(o, dict) else None
            if not w:
                continue
            dh, ds = um.get(o.get('type'), um['door'])
            try:
                wh = float(w['height']) * k if w.get('height') is not None else lh
                h = float(o['height']) * k if o.get('height') is not None else dh
                s = float(o['sill']) * k if o.get('sill') is not None else ds
            except (TypeError, ValueError):
                continue
            if wh <= 0 or h <= 0 or (h <= wh + tol and s + h <= wh + tol):
                continue
            s2, h2 = v_stene(wh, h, s, min_h)
            o['sill'], o['height'] = round(s2 / k, 4), round(h2 / k, 4)
            n += 1
    if n and log:
        log(f'проёмов приведено к высоте своей стены: {n}')
    return out


def room_areas(plan: dict) -> dict:
    """{id комнаты результата `p{i}-r{j}`: площадь м²} — для страницы (2D берёт те же числа, что 3D)."""
    k = unit_k(plan)
    out = {}
    for i, lv in enumerate(plan.get('levels') or []):
        for j, r in enumerate(lv.get('rooms') or []):
            a = r.get('area')
            if isinstance(a, (int, float)) and a > 0:
                out[f'p{i}-r{j}'] = round(float(a) * k * k / 1e4, 2)
    return out
