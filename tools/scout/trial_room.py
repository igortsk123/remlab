#!/usr/bin/env python3
"""ПРОБА АГЕНТА: ГОСТИНАЯ ПО ЗАГРУЖЕННОМУ ПЛАНУ — адаптер `floorplanResult` → комната солвера по ЯДРУ контура
(план agent-trial-03-living, L-A; T-20261109-12; поправки Codex 09.11 главнее «Решения» плана).

Вход — результат стенда (`contracts/trial.ts:floorplanResult`: см, x вправо, y вниз по листу = «вглубь» сцены). Шаги:
  1. гостиная — по подписи плана (`is_living`, самая большая); подписи нет — отказ `no_living`, не угадываем (T-20261110-12);
  2. контур → к оси + `room_bridge.orthogonalize`; КОНТРОЛЬ: изменение площади, IoU, сдвиг наших проёмов (`contour_distorted`);
  3. проёмы панели → этой комнате, привязка в ИСХОДНЫХ координатах: вся ширина проёма (пробы по ней) у границы контура
     в допуске. У границы, но не целиком и не чужой — отказ `opening_ambiguous` (не угадываем), кроме двух правил по
     стенам панели (T-20261109-25, с флагами): след проёма в подоконнике/перемычке вдоль ровно одной линии стены контура
     (`opening_snapped`, ширина по следу — `opening_width_from_walls`) и проём в полу соседа не в стене (`opening_foreign`);
  4. ядро — несколько кандидатов `planner.geometry.largest_free_rectangles` (не только [0]); остатки вне ядра
     классифицируются ДО решения: `recess` (мельче прохода — проёмы проецируются на сторону ядра), `bay` (эркер с окном:
     стык = окно-пролёт), `passage` (в остатке дверь: стык = дверь БЕЗ полотна — её видит резерв маршрута солвера
     `zones.route_reserve`), `tail` (хвост комнаты — тоже проход), `nook` (мелочь — стена);
  5. допуск ядра — по проверяемым условиям: внутри контура; обязательная группа (диван + ТВ на дистанции полосы) влезает
     реальными габаритами; ни один проём не разрезан ядром (кроме двери, часть которой над нишей комнаты, если на
     сторону ядра приходится не меньше прохода, — `entry_via_niche`, такие ядра запасные; меньше прохода — дверь лишь задевает
     угол ядра: допустимо, только если у ядра есть другой полный вход, T-20261110-14); есть вход.
     `core_share` (70 %) — только диагностика;
  6. `post_check` — после солвера по ПОЛНОМУ контуру: мебель в контуре, дуги дверей с ОБЕИХ сторон свободны (петель в
     контракте нет), вход и все нужные стыки связаны проходом `passage_min_cm` после мебели.
Радиаторы и камины НЕ выдумываются (в контракте их нет). Пороги — `rules/trial-room.json`.

  ~/venvs/scout/bin/python trial_room.py <floorplanResult.json> [--json]
  ~/venvs/scout/bin/python trial_room.py --bench model-D-1.json [...] [--json]     # модели стенда (метры) → floorplanResult
"""
from __future__ import annotations

import json
import math
import os
import re
import sys

from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

HERE = os.path.dirname(os.path.abspath(__file__))
SOLVER = os.path.join(HERE, '..', '..', 'services', 'planner-solver')
if SOLVER not in sys.path:
    sys.path.insert(0, SOLVER)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import room_bridge as _RBR  # noqa: E402
import trial_walls as _TW  # noqa: E402  (А3: толщина стен — внутренний контур комнаты)

RULES_PATH = os.path.join(HERE, 'rules', 'trial-room.json')
WALLS = ('south', 'north', 'west', 'east')
# ЗАКРЫТЫЙ СПИСОК ОТКАЗОВ (честный отказ с причиной — гостиная остаётся серой, страница пишет почему)
REFUSALS = {
    'no_living': 'в плане нет комнаты с подписью гостиной',
    'scale_unverified': 'масштаб плана не проверен — расставлять мебель по нему нельзя',
    'living_no_window': 'у гостиной нет ни окна, ни остеклённой наружной двери',
    'contour_distorted': 'выпрямление контура слишком меняет комнату или сдвигает проёмы',
    'opening_ambiguous': 'проём у стены гостиной не сопоставлен однозначно',
    'living_core_small': 'обязательная группа гостиной (диван и ТВ) не влезает ни в одно ядро',
    'opening_cut_by_core': 'каждое пригодное ядро режет проём пополам',
    'no_entry': 'у гостиной нет входа (двери или прохода)',
    'no_core': 'в контуре нет прямоугольного ядра с нужными сторонами',
}


class Refusal(Exception):
    def __init__(self, code: str, detail: str = ''):
        assert code in REFUSALS, code
        super().__init__(f'{code}: {detail or REFUSALS[code]}')
        self.code, self.detail = code, detail or REFUSALS[code]


def rules() -> dict:
    return json.load(open(RULES_PATH, encoding='utf-8'))


def passage_cm() -> float:
    """Ширина прохода после мебели — та же функция, что у `validate` (`planner/clearances.py`), своего числа нет."""
    from planner.clearances import passage_min_cm
    return float(passage_min_cm('secondary'))


def bay_max_depth_cm() -> float:
    from planner.invariants import TEMPLATES
    return float((TEMPLATES.get('contour_features') or {}).get('bay_max_depth_cm', 120))


# ───────────────────────── модели стенда (метры) → floorplanResult (только для замера L-C и тестов) ─────────────────────────

def kind_of(names: list, cfg: dict | None = None) -> str:
    """Тип комнаты по подписи листа. Порядок важен: «Kitchen/Diner» — кухня, «Bathroom/Landing» — санузел."""
    cfg = cfg or rules()
    s = ' '.join(names or []).lower()
    for kind, key in (('kitchen', 'kitchen_name_re'), ('bathroom', 'bathroom_name_re'), ('bedroom', 'bedroom_name_re'),
                      ('living', 'living_name_re'), ('hall', 'hall_name_re')):
        if s and re.search(cfg[key], s):
            return kind
    return 'other'


def _ring_cm(ring: list) -> list:
    return [[round(x * 100, 1), round(y * 100, 1)] for x, y in ring]


def from_bench_models(models: list[dict]) -> dict:
    """Модели слепого стенда (`model-*.json`: метры, `floors` с номером комнаты, `openings` с `width_m`) → floorplanResult v1
    в см, как схема `tests/fixtures/trial-result.schema.json`. Масштаб стенда снят по подписям листа — `listing`."""
    panels = []
    for i, m in enumerate(models):
        names = {r['id']: r.get('names') or [] for r in m.get('rooms') or []}
        rooms = []
        for fl in m.get('floors') or []:
            rid = fl.get('room')
            ring = _ring_cm(fl['outer'])
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            nm = names.get(rid) or []
            rooms.append({'id': f'r{rid}', 'name': ' / '.join(nm)[:80], 'kind': kind_of(nm), 'contour': ring,
                          'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'd': max(ys) - min(ys)},
                          'areaM2': round(Polygon(ring).area / 1e4, 2), 'flags': []})
        walls = [{'z0': b['z0'] * 100, 'z1': b['z1'] * 100,
                  'polys': [{'outer': _ring_cm(p['outer']), 'holes': [_ring_cm(h) for h in p.get('holes') or []]}
                            for p in b.get('polys') or []]} for b in m.get('bands') or []]
        ops = [{'kind': o['kind'], 'c': [round(o['c'][0] * 100, 1), round(o['c'][1] * 100, 1)],
                'widthCm': round(o['width_m'] * 100, 1), 'exterior': bool(o.get('exterior')),
                **({'leaves': 2} if o.get('leaves') == 2 else {})}
               for o in m.get('openings') or [] if o.get('kind') in ('door', 'window', 'opening')]
        panels.append({'id': f"p{i}", 'title': str(m.get('panel') or '')[:120], 'rooms': rooms, 'walls': walls,
                       'openings': ops})
    return {'version': 1, 'units': 'cm',
            'source': {'mime': 'image/jpeg', 'pages': 1, 'usedPages': 1, 'imageW': 1, 'imageH': 1},
            'scale': {'status': 'listing', 'ppm': round(float(models[0].get('ppm') or 1), 3), 'inliers': 0, 'n': 0},
            'panels': panels, 'flags': ['bench_model'], 'timings': {}, 'costUsd': 0}


# ───────────────────────── 1. какая комната — гостиная ─────────────────────────

USER_DIMS = 'user_dims'                                      # = trial_bundle.USER_DIMS, tools/floorplan/room_edits.py


def plan_contour(room: dict) -> list:
    """Контур комнаты как прочитан с плана: у комнаты с правкой размера агента (`tools/floorplan/room_edits.py`) — исходный из `plan`."""
    return (room.get('plan') or {}).get('contour') or room['contour']


def moved_point(room: dict, c) -> list:
    """Точка в исходных координатах комнаты → после масштаба правки размера (от центра исходного охвата); без правки — как есть."""
    pl = room.get('plan')
    if not pl or 'sx' not in pl:
        return [c[0], c[1]]
    return [round(pl['cx'] + (c[0] - pl['cx']) * pl['sx'], 1), round(pl['cy'] + (c[1] - pl['cy']) * pl['sy'], 1)]


def openings_of(panel: dict, room: dict, cfg: dict) -> tuple[list, list, list]:
    """Проёмы комнаты (см. `_openings_plan`). Правка размера агента: проёмы панели остались на прочитанных стенах, поэтому привязка —
    по исходным контурам всех комнат панели, а центр проёма своей комнаты переносится тем же масштабом, что и её контур (ширина та же)."""
    if not any(r.get('plan') for r in panel.get('rooms') or []):
        return _openings_plan(panel, room, cfg)
    rooms = [dict(r, contour=plan_contour(r)) for r in panel['rooms']]
    me = rooms[next(i for i, r in enumerate(panel['rooms']) if r is room)]
    ours, amb, flags = _openings_plan(dict(panel, rooms=rooms), me, cfg)
    for o in ours + amb:
        o['c'] = moved_point(room, o['c'])
    return ours, amb, flags


def _openings_plan(panel: dict, room: dict, cfg: dict) -> tuple[list, list, list]:
    """Проёмы панели, привязанные к комнате в ИСХОДНЫХ координатах → (наши, неоднозначные, флаги).

    Наш: центр ≤ near от границы пола И вся ширина (пробы вдоль ближайшего ребра) ≤ near от неё. Между near и far, не наш
    и не лёг целиком к другой комнате панели — неоднозначный. Дверь общей стены наша и соседа — это нормально.
    Неоднозначный проверяется ещё двумя правилами по геометрии стен панели (T-20261109-25), оба — с флагом:
      * след проёма в стене (`_footprint`: кусок подоконника/перемычки) задаёт центр, ширину и ось; проём наш, если вдоль
        следа ровно одно параллельное ребро контура в допуске near на всю ширину (`opening_snapped`, ширина по следу —
        ещё `opening_width_from_walls`); два ребра на равном расстоянии — по-прежнему неоднозначный;
      * центр глубже near в полу соседней комнаты и не в стене — проём соседа (`opening_foreign`), не наш.
    И третьим (T-20261110-33/3): дверь у стены единственного соседа, в чьём полу её центр (`_at_neighbour_wall`), — его, если у
    нас есть своя дверь (`opening_neighbour_side`); своей двери нет — неоднозначная."""
    poly = Polygon(room['contour']).buffer(0)
    near, far, k = float(cfg['opening_near_cm']), float(cfg['opening_far_cm']), int(cfg['opening_samples'])
    others = [Polygon(r['contour']).buffer(0) for r in panel['rooms'] if r is not room]
    ours, amb, side, flags = [], [], [], set()

    def mine(op, j, d0, c, fix=()):
        # «наружная» — только если и по геометрии за стеной нет другой комнаты панели: распознавание ставит
        # exterior=True всем дверям подряд (модель стенда E — 18 из 18), а от него зависят вход и свет патио
        inner = any(o.exterior.distance(c) <= far for o in others)
        ours.append(dict(op, _idx=j, _d=round(d0, 1), exterior=bool(op.get('exterior')) and not inner,
                         _exterior_src=bool(op.get('exterior')), **({'_fix': list(fix)} if fix else {})))

    for j, op in enumerate(panel.get('openings') or []):
        c = Point(op['c'])
        d0 = poly.exterior.distance(c)
        if d0 > far:
            continue
        if _covers(poly, op, near, k) and d0 <= near:
            mine(op, j, d0, c)
            if not poly.contains(c) and sum(1 for o in others if o.contains(c)) >= 2:
                # T-20261111-03/2: центр вне нашего пола и в полу двух соседей — дверь, скорее всего, между ними (rgK5… p3: дверь
                # Shower Room ↔ Hall / Stairs; контур Bedroom 5 дотянулся до неё щепкой 20 см у торца стены). Остаётся нашей
                # (дугу проверяет post_check), но если ядру её поставить некуда — не отказ `opening_unplaced` (`core_candidate`)
                ours[-1]['_between'] = True
            continue
        if any(o.exterior.distance(c) <= near and _covers(o, op, near, k) for o in others):
            continue                                   # целиком у соседа — его проём
        fp = _footprint(panel, op, cfg)
        face = _one_edge_along(poly, fp, near, k) if fp else None
        if face:
            fix = ['opening_snapped'] + (['opening_width_from_walls'] if abs(fp['w'] - float(op['widthCm'])) > 10 else [])
            snapped = dict(op, c=[round(face[0], 1), round(face[1], 1)], widthCm=round(fp['w'], 1))
            mine(snapped, j, poly.exterior.distance(Point(face)), Point(face), fix)
            flags.update(fix)
            continue
        if not poly.contains(c) and not _in_wall(panel, c) and \
                any(o.contains(c) and o.exterior.distance(c) > near for o in others):
            flags.add('opening_foreign')               # в полу соседа, не в стене — его проём (дверь, сдвинутая распознаванием)
            continue
        if _at_neighbour_wall(poly, others, op, c, cfg):
            side.append(dict(op, _idx=j, _d=round(d0, 1)))   # у стены соседа — решает, есть ли у нас свой вход (после цикла)
            continue
        amb.append(dict(op, _idx=j, _d=round(d0, 1)))
    if side and any(o['kind'] in ('door', 'opening') and not o.get('_fix') for o in ours):
        flags.add('opening_neighbour_side')
    elif side:
        amb = sorted(amb + side, key=lambda o: o['_idx'])
    ours = [_s_vnutr(panel, room, o) for o in ours]
    return ours, amb, sorted(flags)


def _plan_editor() -> dict:
    return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'plan-editor.json'), encoding='utf-8'))


def pravilo_vnutr(a, b, imena: dict, chulan_m2: float = 0.0) -> int:
    """Сторона двери без стороны (T-20261208-16/3, то же правило — `lib/trial/door-side.ts:vnutrRule`): a/b — (имя, площадь) помещений по две стороны
    стены или None (площадь — м²) → 1 открывать в a, -1 в b, 0 комнат нет. Кладовка меньше `chulan_m2` — из неё наружу."""
    if a is None and b is None:
        return 0
    est = lambda k, x: x is not None and bool(re.search(imena[k], x[0], re.I))
    if est('balkon', a) != est('balkon', b):
        return -1 if est('balkon', a) else 1
    if a is None or b is None:
        return -1 if a is not None else 1
    chulan = lambda x: est('chulany', x) and x[1] < chulan_m2
    if chulan(a) != chulan(b):
        return -1 if chulan(a) else 1
    for k in ('mokrye', 'prohodnye'):
        if est(k, a) != est(k, b):
            return -1 if est(k, a) else 1
    return 1 if a[1] <= b[1] else -1


def _s_vnutr(panel: dict, room: dict, op: dict) -> dict:
    """Двери без стороны, которую по правилу открывают ИЗ этой комнаты, — копия с `_naruzhu` (рисунку; расстановка признак не читает)."""
    if op.get('kind') != 'door' or isinstance(op.get('swing'), dict):
        return op
    pe = _plan_editor()
    polys = [(r, Polygon(r['contour'])) for r in panel.get('rooms') or [] if len(r.get('contour') or []) >= 3]
    mine = next((g for r, g in polys if r is room or r.get('id') == room.get('id')), None)
    if mine is None:
        return op
    c = Point(op['c'])
    ring = list(mine.exterior.coords)
    a, b = min(zip(ring, ring[1:]), key=lambda s: LineString(s).distance(c))
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    n = (-(b[1] - a[1]) / L, (b[0] - a[0]) / L)

    def at(s):
        for d in pe['vnutr_otstupy_cm']:
            pt = Point(c.x + n[0] * s * d, c.y + n[1] * s * d)
            hit = sorted(((g.area, i) for i, (_r, g) in enumerate(polys) if g.contains(pt)))
            if hit:
                r, g = polys[hit[0][1]]
                return str(r.get('name') or ''), g.area / 1e4, g is mine
        return None
    A, B = at(1), at(-1)
    kuda = pravilo_vnutr(A, B, pe['vnutr_imena'], pe['vnutr_chulan_max_m2'])
    svoya = 1 if A and A[2] else -1 if B and B[2] else 0
    return dict(op, _naruzhu=True) if kuda and svoya and kuda != svoya else op


def _at_neighbour_wall(poly: Polygon, others: list, op: dict, c: Point, cfg: dict) -> bool:
    """Спорная ДВЕРЬ лежит у стены соседа, а не у нашей (T-20261110-33/3, второе мнение Codex): центр вне нашего пола и в полу
    РОВНО ОДНОГО соседа, в допуске near от его границы; у его границы — не меньше `opening_neighbour_share_min` ширины (`_share`
    с шагом `opening_share_step_cm`) и не меньше, чем у нашей. Такая дверь — соседа, если у нас есть своя дверь, принятая без
    поправок (вход есть и без неё; решает `_openings_plan`); нет — остаётся неоднозначной. Решение зависит только от геометрии
    панели, не от порядка комнат. Окна так не уступаем."""
    if op.get('kind') not in ('door', 'opening') or poly.contains(c):
        return False
    near = float(cfg['opening_near_cm'])
    hold = [o for o in others if o.contains(c)]
    if len(hold) != 1 or hold[0].exterior.distance(c) > near:
        return False
    step = float(cfg.get('opening_share_step_cm', 10))
    nb = _share(hold[0], op, near, step)
    return nb >= float(cfg.get('opening_neighbour_share_min', 0.75)) and nb >= _share(poly, op, near, step)


def _openings_of(panel: dict, room: dict, cfg: dict) -> tuple[list, list]:
    """(наши, неоднозначные) — прежний вход для сборщика страницы (`trial_bundle.core_geometry`); флаги — `openings_of`."""
    ours, amb, _ = openings_of(panel, room, cfg)
    return ours, amb


_PIECES: dict = {}


def _wall_pieces(panel: dict) -> tuple[list, list]:
    """Куски стен панели → (полосы проёмов: подоконники и перемычки, все куски). Полоса полной высоты в проёме разорвана,
    а подоконник (0–90) и перемычка (210–260) лежат ровно над/под проёмом — это его след в стене."""
    key, walls = id(panel), panel.get('walls')
    hit = _PIECES.get(key)
    if hit is None or hit[0] is not panel or hit[3] is not walls:
        if len(_PIECES) > 64:
            _PIECES.clear()
        gaps, every = [], []
        for b in panel.get('walls') or []:
            full = float(b['z0']) <= 10 and float(b['z1']) >= 200
            for p in b.get('polys') or []:
                g = Polygon(p['outer'], p.get('holes') or []).buffer(0)
                if g.is_empty:
                    continue
                every.append(g)
                if not full:
                    gaps.append(g)
        # панель и её список стен держим ссылками: id не переиспользуется, пока жив кэш; заменили стены — пересчёт
        _PIECES[key] = (panel, gaps, every, walls)
    return _PIECES[key][1], _PIECES[key][2]


def _in_wall(panel: dict, c: Point, tol: float = 5.0) -> bool:
    return any(g.distance(c) <= tol for g in _wall_pieces(panel)[1])


def _footprint(panel: dict, op: dict, cfg: dict) -> dict | None:
    """След проёма в стене: кусок подоконника/перемычки у центра — чистый узкий прямоугольник (толщина ≤ wall_thick_max_cm,
    длина ≥ 1,5 толщины) → {c, w, u}. Нет следа, кусок неровный (слились две перемычки) или куски не согласны — None."""
    c = Point(op['c'])
    tmax = float(cfg.get('wall_thick_max_cm', 60))
    got = []
    for g in _wall_pieces(panel)[0]:
        if g.distance(c) > 5:
            continue
        r = g.minimum_rotated_rectangle
        if r.geom_type != 'Polygon' or r.area <= 0 or g.area / r.area < 0.85:
            continue
        cs = list(r.exterior.coords)
        sides = sorted(((math.dist(cs[i], cs[i + 1]), (cs[i + 1][0] - cs[i][0], cs[i + 1][1] - cs[i][1])) for i in (0, 1)),
                       reverse=True)
        (L, v), (t, _) = sides
        if t > tmax or L < 1.5 * t:
            continue
        got.append({'c': (r.centroid.x, r.centroid.y), 'w': L, 'u': (v[0] / L, v[1] / L), 't': t})
    if not got or any(abs(g['w'] - got[0]['w']) > 15 or math.dist(g['c'], got[0]['c']) > 15 for g in got[1:]):
        return None
    return got[0]


def _one_edge_along(poly: Polygon, fp: dict, near: float, k: int) -> tuple | None:
    """Вдоль следа проёма ровно одна линия стены контура: рёбра, параллельные оси следа (соседние соосные — одна линия),
    закрывают всю его ширину (каждая проба ≤ near от линии, считая от ближней грани следа — проём в толще стены);
    вторая такая линия не дальше первой + 10 см — неоднозначно (проём в углу ниши, ступенька стены). Перпендикулярные
    рёбра (угол) в счёт не идут. → (центр ближней грани следа) или None."""
    ux, uy = fp['u']
    cx, cy = fp['c']
    nx, ny = -uy, ux
    half = max(0.0, fp['w'] / 2 - 5.0)
    probes = [Point(cx + ux * t, cy + uy * t) for t in (-half + 2 * half * i / max(1, k - 1) for i in range(k))]
    cs = list(poly.exterior.coords)
    lines: list[tuple[float, list]] = []                  # (смещение по нормали от следа, рёбра)
    for a, b in zip(cs, cs[1:]):
        seg = LineString([a, b])
        if seg.length < 1e-6 or abs(((b[0] - a[0]) * ux + (b[1] - a[1]) * uy) / seg.length) < 0.97:
            continue
        off = ((a[0] + b[0]) / 2 - cx) * nx + ((a[1] + b[1]) / 2 - cy) * ny
        for o, segs in lines:
            if abs(o - off) <= 10:
                segs.append(seg)
                break
        else:
            lines.append((off, [seg]))
    ds = []
    for off, segs in lines:
        worst = max(0.0, max(min(s.distance(p) for s in segs) for p in probes) - fp['t'] / 2)
        if worst <= near:
            ds.append((worst, off))
    ds.sort()
    if not ds or (len(ds) > 1 and ds[1][0] - ds[0][0] < 10):
        return None
    s = math.copysign(min(fp['t'] / 2, abs(ds[0][1])), ds[0][1])
    return (cx + nx * s, cy + ny * s)


def _edge_dir(poly: Polygon, pt: Point) -> tuple[float, float]:
    """Направление ближайшего к точке ребра контура (единичный вектор)."""
    cs = list(poly.exterior.coords)
    best, bd = (1.0, 0.0), 1e18
    for a, b in zip(cs, cs[1:]):
        seg = LineString([a, b])
        d = seg.distance(pt)
        if d < bd and seg.length > 1e-6:
            bd, best = d, ((b[0] - a[0]) / seg.length, (b[1] - a[1]) / seg.length)
    return best


def _covers(poly: Polygon, op: dict, near: float, k: int) -> bool:
    """Вся ширина проёма — у границы контура: k проб от косяка до косяка (на 5 см внутрь) в пределах near."""
    c = Point(op['c'])
    ux, uy = _edge_dir(poly, c)
    half = max(0.0, float(op['widthCm']) / 2 - 5.0)
    for i in range(k):
        t = -half + (2 * half) * i / max(1, k - 1)
        if poly.exterior.distance(Point(c.x + ux * t, c.y + uy * t)) > near:
            return False
    return True


def _share(poly: Polygon, op: dict, near: float, step: float) -> float:
    """Доля ширины проёма у границы контура: пробы от косяка до косяка (на 5 см внутрь, как `_covers`) не реже `step` см по оси
    ближайшего ребра, доля проб в пределах near. 1.0 — проём целиком у неё."""
    c = Point(op['c'])
    ux, uy = _edge_dir(poly, c)
    half = max(0.0, float(op['widthCm']) / 2 - 5.0)
    n = max(2, math.ceil(2 * half / max(1.0, step)) + 1)
    ts = [-half + (2 * half) * i / (n - 1) for i in range(n)]
    return sum(poly.exterior.distance(Point(c.x + ux * t, c.y + uy * t)) <= near for t in ts) / len(ts)


def _light(ours: list, cfg: dict) -> tuple[bool, list]:
    flags = []
    if any(o['kind'] == 'window' for o in ours):
        return True, flags
    if any(o['kind'] == 'door' and o.get('exterior') and o['widthCm'] >= cfg['patio_door_min_cm'] for o in ours):
        return True, ['light_from_patio_door']
    return False, flags


_OKNO = None


def _okno():
    """Одно правило «окно через лоджию» с именами комнат: `tools/floorplan/etazhi/okno_lodzhiya.py` (по пути файла)."""
    global _OKNO
    if _OKNO is None:
        import importlib.util
        sp = importlib.util.spec_from_file_location('okno_lodzhiya', os.path.join(HERE, '..', 'floorplan', 'etazhi', 'okno_lodzhiya.py'))
        _OKNO = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(_OKNO)
    return _OKNO


def light_of(panel: dict, room: dict, ours: list, cfg: dict) -> tuple[bool, list]:
    """`_light` + ОКНО ЧЕРЕЗ ЛОДЖИЮ (T-20261130-okno-cherez-lodzhiyu): нет своего света, но из комнаты дверь/проём ведёт в лоджию/балкон (комната с флагом `outdoor`),
    у которой есть окно, — свет есть (флаг `window_via_outdoor`). Привязка проёмов — как в `openings_of`: у правленых комнат — по исходным контурам. Выкл — только `_light`."""
    light, flags = _light(ours, cfg)
    if light:
        return light, flags
    ok = _okno()
    if not ok.vklyucheno():
        return light, flags
    rooms = panel.get('rooms') or []
    edited = any(r.get('plan') for r in rooms)
    cont = lambda r: Polygon(plan_contour(r) if edited else r['contour']).buffer(0)   # noqa: E731
    ul = [cont(r) for r in rooms if r is not room and 'outdoor' in (r.get('flags') or [])]
    ops = panel.get('openings') or []
    if ul and ok.okno_cherez_lodzhiyu(cont(room), ul, [Point(o['c']) for o in ops if o.get('kind') in ok.DOOR_KINDS],
                                      [Point(o['c']) for o in ops if o.get('kind') == 'window'], float(cfg['opening_near_cm']), True):
        return True, ['window_via_outdoor']
    return light, flags


def is_living(room: dict, cfg: dict) -> bool:
    """Гостиная — только по подписи плана: вид `living` (`tools/floorplan/pipeline.py:KIND_RULES` — living, lounge, reception,
    sitting, family, drawing…) или подпись вида `other` под `living_name_re` (русская «Гостиная», «Зал»: стенд знает лишь английские)."""
    if room.get('kind') == 'living':
        return True
    return room.get('kind') == 'other' and bool(re.search(cfg['living_name_re'], str(room.get('name') or '').lower()))


def pick_living(result: dict, cfg: dict | None = None) -> tuple[dict, dict, list]:
    """→ (панель, комната, флаги). Несколько гостиных — самая большая (флаг `living_many`). Гостиную НЕ угадываем (T-20261110-12:
    этаж спален Berrys — ванная без подписи с окном стала «гостиной» с отказом «нет товаров»): подписи гостиной нет — `no_living`,
    тур собирается без неё (`trial_bundle._living_rooms`), комната без подписи — «Помещение», не обставляется."""
    cfg = cfg or rules()
    cands = [(p, r) for p in result['panels'] for r in p['rooms'] if is_living(r, cfg)]
    flags = []
    if not cands:
        raise Refusal('no_living')
    if len(cands) > 1:
        flags.append('living_many')
    p, r = max(cands, key=lambda pr: Polygon(pr[1]['contour']).area)
    return p, r, flags


# ───────────────────────── 2. контур к оси с контролем ─────────────────────────

def _rot(pts, ang):
    ca, sa = math.cos(-ang), math.sin(-ang)
    return [(x * ca - y * sa, x * sa + y * ca) for x, y in pts]


def _snap5(pts: list) -> list:
    """Вершины — на сетку 5 см: `largest_free_rectangles` квантует координаты к 5 см, и прямоугольник с вершины 448
    (→ 450) выходил бы за стену и отбрасывался — у произвольного плана ядра не находилось вовсе. Сдвиг ≤ 2,5 см
    (входит в контроль площади). Повторы и вершины на прямой убираются."""
    q = [(5 * round(x / 5), 5 * round(y / 5)) for x, y in pts]
    out = []
    for p in q:
        if not out or p != out[-1]:
            out.append(p)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    # замыкание `orthogonalize` оставляет косое ребро, если расхождение меньше его MERGE_CM (12 см): (755,60)→(750,675) —
    # солвер поддерживает только осевые рёбра, ставим угол ступенькой по короткой стороне
    fixed = []
    for i, a in enumerate(out):
        b = out[(i + 1) % len(out)]
        fixed.append(a)
        if a[0] != b[0] and a[1] != b[1]:
            fixed.append((a[0], b[1]) if abs(b[0] - a[0]) <= abs(b[1] - a[1]) else (b[0], a[1]))
    out = fixed
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
                out.pop(i)
                changed = True
                break
    return [list(p) for p in out]


def ortho_frame(contour: list, cfg: dict | None = None) -> dict:
    """Контур листа → осевой контур солвера (CCW, от (0,0)) и преобразование точек листа в него.

    `room_bridge.orthogonalize` сам поворачивает к доминантной оси и нормирует в (0,0); тот же поворот применяем к проёмам,
    сдвиг — по совмещению центров масс. Контроль (Codex 09.11): |ΔS|/S ≤ ortho_area_change_max и IoU ≥ ortho_iou_min."""
    cfg = cfg or rules()
    x0, y0 = min(p[0] for p in contour), min(p[1] for p in contour)
    src = [(x - x0, y - y0) for x, y in contour]
    a1 = _RBR.dominant_angle(src)
    s1 = _rot(src, a1)
    ortho = _snap5(_RBR.orthogonalize([list(p) for p in s1]))
    a2 = _RBR.dominant_angle([tuple(p) for p in s1])
    s2 = _rot(s1, a2)
    P = orient(Polygon(ortho).buffer(0), 1.0)
    S = Polygon(s2).buffer(0)
    dx, dy = S.centroid.x - P.centroid.x, S.centroid.y - P.centroid.y

    def T(pt):
        q = _rot(_rot([(pt[0] - x0, pt[1] - y0)], a1), a2)[0]
        return (q[0] - dx, q[1] - dy)
    S_in = Polygon([T(p) for p in contour]).buffer(0)
    a_src, a_ort = S_in.area, P.area
    iou = P.intersection(S_in).area / max(P.union(S_in).area, 1.0)
    ctl = {'area_src_m2': round(a_src / 1e4, 2), 'area_ortho_m2': round(a_ort / 1e4, 2),
           'area_change': round(abs(a_ort - a_src) / max(a_src, 1.0), 4), 'iou': round(iou, 3),
           'angle_deg': round(math.degrees(a1 + a2), 2), 'vertices': [len(contour), len(ortho)]}
    if ctl['area_change'] > cfg['ortho_area_change_max'] or iou < cfg['ortho_iou_min']:
        # T-20261130-kosye-steny-3d, А1: косая комната больше не отказ — ядро в НАСТОЯЩЕМ контуре (`true_frame`). Прежний путь выше
        # не тронут: принятые им комнаты (и коробки, собранные по ним) идут как были, новый путь — только вместо отказа
        tf = true_frame(contour, cfg, ctl)
        if tf is not None:
            return tf
        raise Refusal('contour_distorted', f"площадь {ctl['area_src_m2']}→{ctl['area_ortho_m2']} м², IoU {ctl['iou']}")
    return {'poly': P, 'contour': [[round(x), round(y)] for x, y in list(P.exterior.coords)[:-1]], 'T': T, 'control': ctl}


def true_frame(contour: list, cfg: dict, old_ctl: dict | None = None, also_deg: float | None = None) -> dict | None:
    """А1 «косые стены» (план `try-kosye-steny-3d-01`, ответ 128): комната с косыми рёбрами не «выпрямляется» лесенкой, а даёт
    ядро — наибольший прямоугольник, вписанный в НАСТОЯЩИЙ контур, при повороте 0…90° шагом `angle_step_deg`; при равенстве площадей —
    угол ближе к `dominant_angle` (иначе на квадратных комнатах угол прыгает). Кадр = это ядро (комната в солвере — прямоугольник
    w×d от (0,0)); косая часть вне ядра в А1 не показывается (серая стена; А2 — `poly`). Проём на косой части: рядом с ядром
    (≤ `opening_shift_max_cm`) переносится на ближайшую сторону ядра, дальше — не ставится (`place_openings`).
    Выключатель `true_contour.enabled`; нет ядра — None (прежний отказ).
    `also_deg` — ещё один пробуемый угол: у кадра по внутренним граням (`inner_frame`) это угол осевого кадра (`R-TRY-TELO-ORIENT`): сетка шагом
    `angle_step_deg` его пропускает (Воронеж, гостиная: ось 86,5°, ядро там 555×345 = 19,2 м² — а по сетке выигрывал 5°, 345×530 = 18,3 м², кадр
    поворачивался на четверть). Без него — прежние углы, побайтно."""
    tc = cfg.get('true_contour') or {}
    if not tc.get('enabled'):
        return None
    from planner.geometry import largest_free_rectangles
    x0, y0 = min(p[0] for p in contour), min(p[1] for p in contour)
    src = [(x - x0, y - y0) for x, y in contour]
    dom = _RBR.dominant_angle(src)
    step = math.radians(float(tc['angle_step_deg']))
    quarter = math.pi / 2
    extra = {math.radians(float(also_deg)) % quarter} if also_deg is not None else set()
    angles = sorted({k * step for k in range(int(round(quarter / step)))} | {dom % quarter} | extra)
    best = None
    for ang in angles:
        S = Polygon(_rot(src, ang)).buffer(0)
        if S.geom_type == 'MultiPolygon':
            S = max(S.geoms, key=lambda g: g.area)
        if S.is_empty or S.geom_type != 'Polygon':
            continue
        rects = largest_free_rectangles(S, min_side_cm=float(tc['min_side_cm']), limit=1)
        if not rects:
            continue
        b = rects[0].bounds
        area = (b[2] - b[0]) * (b[3] - b[1])
        dd = abs((ang - dom + quarter / 2) % quarter - quarter / 2)
        key = (-round(area), round(dd, 6))
        if best is None or key < best[0]:
            best = (key, ang, b)
    if best is None:
        return None
    _, ang, r = best
    w, d = r[2] - r[0], r[3] - r[1]
    P = box(0, 0, w, d)

    def T(pt):
        q = _rot([(pt[0] - x0, pt[1] - y0)], ang)[0]
        return (q[0] - r[0], q[1] - r[1])
    T.shift_max_cm = float(tc['opening_shift_max_cm'])
    S_in = Polygon([T(p) for p in contour]).buffer(0)
    a_src = S_in.area
    ctl = {'area_src_m2': round(a_src / 1e4, 2), 'area_ortho_m2': round(P.area / 1e4, 2),
           'area_change': round(abs(P.area - a_src) / max(a_src, 1.0), 4),
           'iou': round(P.intersection(S_in).area / max(P.union(S_in).area, 1.0), 3),
           'angle_deg': round(math.degrees(ang), 2), 'vertices': [len(contour), 4],
           'true_frame': True, 'core_share': round(P.area / max(a_src, 1.0), 3)}
    if old_ctl:
        ctl['ladder_iou'] = old_ctl['iou']
    return {'poly': P, 'contour': [[0, 0], [round(w), 0], [round(w), round(d)], [0, round(d)]], 'T': T, 'control': ctl,
            'true': True, 'dropped': [], 'raw': [T(p) for p in contour]}


class SkewOpening(Exception):
    """Проём лежит на косой части комнаты, вне ядра (кадр `true_frame`): не ставится, комната не отказывает."""


def place_openings(fr: dict, ours: list, cfg: dict, legacy: bool = False) -> list:
    """Проёмы листа → кадр комнаты. У прежнего кадра — как `_place_opening` (отказ при уехавшем проёме); у `true_frame` проёмы на
    косой части, далеко от ядра, пропускаются (`fr['dropped']` — их номера на листе)."""
    out = []
    for o in ours:
        try:
            out.append(_place_opening(fr['poly'], o, fr['T'], cfg, legacy))
        except SkewOpening:
            fr['dropped'].append(o['_idx'])
    return out


def poly_ring(fr: dict, cfg: dict) -> list | None:
    """А2 «косые стены»: контур комнаты в кадре ядра `true_frame` → кольцо вершин `poly` (см, от юго-западного угла ядра), против часовой
    (внутрь — слева от хода по ребру, как рёбра коробки: юг → восток → север → запад). Мелкие зубцы распознавания (`poly.simplify_cm`)
    и лишние вершины на одной прямой снимаются; ядро обязано лежать внутри кольца (допуск 2 см) — иначе None (комната как в А1).
    До А3 это осевой контур, как у коробок прямых комнат (внутренние грани — А3, `inner_floor`). Нет `true`-кадра/выключатель — None."""
    pc = cfg.get('poly') or {}
    if not pc.get('enabled') or not fr.get('true') or not fr.get('raw'):
        return None
    S = Polygon(fr['raw']).buffer(0)
    if S.geom_type == 'MultiPolygon':
        S = max(S.geoms, key=lambda g: g.area)
    if S.is_empty or S.geom_type != 'Polygon':
        return None
    S = S.simplify(float(pc['simplify_cm']), preserve_topology=True)
    if S.is_empty or S.geom_type != 'Polygon' or not S.buffer(2.0).contains(fr['poly']):
        return None
    ring = [(round(x, 1), round(y, 1)) for x, y in list(orient(S, 1.0).exterior.coords)[:-1]]
    if len(ring) < 3 or len(ring) > int(pc['max_vertices']):
        return None
    return ring


_WALLS: dict = {}      # тело стен по панели: id(оси) → (оси, WallBody); оси держим, чтобы id не переиспользовался


def inner_frame(panel: dict, room: dict, fr: dict, cfg: dict) -> dict | None:
    """А3 «толщина стен» (план `try-kosye-steny-3d-01`, `R-TRY-TOLSHCHINA-STEN`): кадр комнаты по ВНУТРЕННИМ граням стен (`trial_walls.inner_contour`) вместо осей.
    Только для комнат с косыми стенами (кадр `true_frame`: старого пути у них нет) — и для прямых лишь за `inner_floor.enabled` (по умолчанию ВЫКЛ: полы прямых
    квартир не меняются, побайтно). Оба выключателя (`telo_sten.enabled`, `inner_floor.enabled`) — в `trial-room.json`. Нет осей стен (результат до А3), контур
    негоден или кадр не собрался — None (комната как была, не отказ). В кадре `fr['wall']` — режим, источники толщины, оси стен комнаты (для толщины у ребра)."""
    wc = cfg.get('telo_sten') or {}
    if not wc.get('enabled') or not panel.get('wallAxes'):
        return None
    if room.get(OSI_NET):
        # перевыпуск старого тура с доклеенными осями (`floorplan/reissue.py:osi_dlya_tura`): контур этой комнаты не сошёлся с планом,
        # из которого взяты оси, или в косой комнате уже стоит мебель — комната по осям, как была (пометка только в копии результата)
        return None
    skew = bool(fr.get('true'))
    if not skew and not (cfg.get('inner_floor') or {}).get('enabled'):
        return None
    if len(_WALLS) > 32:
        _WALLS.clear()
    res = _TW.inner_contour(panel['wallAxes'], room['contour'], wc, _WALLS)
    if res is None:
        return None
    try:
        nf = (true_frame(res['contour'], cfg, fr.get('control'), also_deg=(fr.get('control') or {}).get('angle_deg')) if skew
              else ortho_frame(res['contour'], cfg))
    except (Refusal, AttributeError):
        # AttributeError — внутренний контур после ортогонализации рассыпался на части (`MultiPolygon` без `.exterior`; мерка sb100, один лист запаса):
        # такая комната остаётся по осям, как до А3 — не падение сборки
        return None
    if nf is None:
        return None
    # внутри внутренних граней должно остаться ядро минимального размера, иначе А3 превратил бы построенную по осям комнату в отказ `no_core`
    # (живой тур Воронежа, прихожая: по осям 250×355, по граням 160 см в ширину) — такая остаётся по осям, как в А2
    from planner.geometry import largest_free_rectangles
    if not largest_free_rectangles(nf['poly'], min_side_cm=cfg['core_min_side_cm'], limit=1):
        return None
    nf, povorot = keep_orientation(fr, nf)
    nf['wall'] = {k: res[k] for k in ('mode', 'cond', 'src', 'note', 'axes', 'axis_m2', 'inner_m2')}
    if povorot:
        nf['wall']['note'] = '; '.join(x for x in (res['note'], povorot) if x)
    return nf


OSI_NET = '_osi_net'        # пометка комнаты в копии результата перевыпуска: оси стен ей не давать (см. `inner_frame`)
ORIENT_TOL_DEG = 5.0        # «тот же угол с точностью до 90°» — ответ советника 137 п. 2


def _quarter_turns(a_old: float, a_new: float) -> tuple[int, float]:
    """Углы кадров (градусы) → (сколько четвертей оборота между ними, 0…3; остаток −45…45°)."""
    diff = a_new - a_old
    rest = (diff + 45.0) % 90.0 - 45.0
    return int(round((diff - rest) / 90.0)) % 4, rest


def keep_orientation(fr: dict, nf: dict) -> tuple[dict, str | None]:
    """Ориентация внутреннего кадра — как у осевого (ответ 137 п. 2, `R-TRY-TELO-ORIENT`): угол ядра по внутренним граням совпал с углом осевого
    с точностью до 90° (±`ORIENT_TOL_DEG`), а поиск ядра выбрал его повёрнутым на четверть оборота (ширина ушла на соседнюю стену) — кадр поворачивается
    обратно: ширина вдоль той же стены, «перёд» комнаты и камера тура прежние. Угол действительно другой (косая стена дала новое направление) — кадр как
    нашёлся, строка-причина для журнала (`wall_note`). → (кадр, строка или None)."""
    a_old = (fr.get('control') or {}).get('angle_deg')
    a_new = (nf.get('control') or {}).get('angle_deg')
    if a_old is None or a_new is None:
        return nf, None
    k, rest = _quarter_turns(float(a_old), float(a_new))
    if abs(rest) > ORIENT_TOL_DEG:
        return nf, f'кадр по внутренним граням повёрнут на {float(a_new) - float(a_old):+.0f}° против осевого: угол другой (косая стена)'
    if k == 0:
        return nf, None

    def R(q):
        x, y = q
        for _ in range(k):
            x, y = -y, x                                   # +90° против часовой (`_rot` крутит на −угол): обратно к углу осевого кадра
        return x, y
    ring = [R(p) for p in list(nf['poly'].exterior.coords)[:-1]]
    sx, sy = min(p[0] for p in ring), min(p[1] for p in ring)
    old_T = nf['T']

    def T(pt):
        x, y = R(old_T(pt))
        return (x - sx, y - sy)
    if hasattr(old_T, 'shift_max_cm'):
        T.shift_max_cm = old_T.shift_max_cm
    out = dict(nf)
    out['T'] = T
    out['poly'] = orient(Polygon([(x - sx, y - sy) for x, y in ring]), 1.0)
    pts = [(x - sx, y - sy) for x, y in (R(p) for p in nf['contour'])]
    if nf.get('true'):                                     # ядро `true_frame` — прямоугольник: вершины в прежнем порядке «от (0,0) против часовой»
        w, d = max(p[0] for p in pts), max(p[1] for p in pts)
        out['contour'] = [[0, 0], [round(w), 0], [round(w), round(d)], [0, round(d)]]
    else:
        out['contour'] = [[round(x), round(y)] for x, y in pts]
    if nf.get('raw'):
        out['raw'] = [(x - sx, y - sy) for x, y in (R(p) for p in nf['raw'])]
    out['control'] = {**nf['control'], 'angle_deg': round(float(a_new) - 90.0 * (k if k < 3 else k - 4), 2)}
    return out, None


def room_frame(panel: dict, room: dict, cfg: dict) -> dict:
    """Кадр комнаты для сборки и расстановки: `ortho_frame` по осевому контуру листа, а при А3 (см. `inner_frame`) — по внутренним граням стен. ОДНО место для
    солвера (`scene`), коробки страницы (`trial_bundle`) и контура `poly`, чтобы ядро везде было одно. Отказы — как у `ortho_frame`."""
    fr = ortho_frame(room['contour'], cfg)
    return inner_frame(panel, room, fr, cfg) or fr


def _leaf_cm(op: dict, w: float, cfg: dict) -> float:
    """Полотно двери: две створки — у проёма строго шире `double_door_min_cm` и у двери с парой дуг на листе (`leaves: 2`)."""
    two = w > cfg['double_door_min_cm'] or op.get('leaves') == 2
    return min(w / 2 if two else w, cfg['door_leaf_max_cm'])


def poly_openings(fr: dict, ring: list, ours: list, cfg: dict) -> tuple[list, list]:
    """Проёмы листа → проёмы на РЁБРАХ `poly`: `edge` — номер ребра (от `ring[edge]` к `ring[edge+1]`), `offset_cm` — от начала ребра,
    `width_cm`; вид — по тем же правилам, что у ядра (`_kind_rules`). Проём — на ближайшее ребро (не дальше `poly.opening_max_dist_cm`);
    у угла сдвигается вдоль ребра, чтобы лечь на него целиком (≤ половины ширины), шире ребра — не ставится. → (проёмы, номера
    на листе, которые не встали). Формат — как `room.openings` страницы (`trial_bundle._openings_for_page`) плюс `edge`."""
    pc = cfg['poly']
    n = len(ring)
    segs = [(ring[i], ring[(i + 1) % n]) for i in range(n)]
    lines = [LineString(s) for s in segs]
    out, dropped = [], []
    for op in ours:
        c = fr['T'](op['c'])
        pt = Point(c)
        i = min(range(n), key=lambda k: lines[k].distance(pt))
        if lines[i].distance(pt) > float(pc['opening_max_dist_cm']):
            dropped.append(op['_idx'])
            continue
        (ax, ay), (bx, by) = segs[i]
        L = lines[i].length
        ux, uy = (bx - ax) / L, (by - ay) / L
        kind, w, opened, _wide = _kind_rules(op, cfg)
        margin = float(pc['corner_margin_cm'])
        lo = (c[0] - ax) * ux + (c[1] - ay) * uy - w / 2
        u0 = min(max(lo, margin), L - w - margin)
        if L - w < 2 * margin or abs(u0 - lo) > w / 2:
            dropped.append(op['_idx'])
            continue
        o = {'kind': kind, 'edge': i, 'offset_cm': round(u0, 1), 'width_cm': round(w, 1)}
        if kind == 'window':
            o.update(sill_cm=cfg['window_sill_cm'], height_cm=cfg['window_height_cm'])
        elif kind == 'door':
            o.update(swing_cm=round(_leaf_cm(op, w, cfg)), hinge='left',
                     is_entrance=bool(op.get('exterior')) and w < cfg['patio_door_min_cm'])
            into, hinge = _swing_of(op, fr['T'], (ux, uy), (-uy, ux))      # сторона открывания с плана (T-20261202-1); поля нет — расстановке как было
            if into is None:
                o['bez_storony'] = True                                    # T-20261208-16/2: сторона не с плана; зона открывания та же
                if op.get('_naruzhu'):
                    o['bez_storony_naruzhu'] = True                        # T-20261208-16/3: по правилу «внутрь» створка уходит в соседнее
            if hinge:
                o['hinge'] = hinge
            if into is False:
                o['into'] = False
        # открытый проход (`opened`) на ребре контура — портал с перемычкой, БЕЗ флага `open` (план try-kosye-steny-3d-01 п. 9.11 «в»):
        # стойки угла и заглушка прохода (`portal_stubs`) у косого ребра не построены, без них вырез до потолка открыл бы небо клином
        out.append(o)
    return out, dropped


def _swing_of(op: dict, T, u, nin) -> tuple:
    """Сторона открывания двери с плана (`openings[].swing` результата, T-20261202-1 — `etazhi/proemy_lista.py:v_result`: `n` — единичный вектор в сторону створки,
    `h` — петля, см листа) → в кадр комнаты: (into, hinge). `into`: True — створка уходит В комнату (n смотрит внутрь, `nin` — внутренняя нормаль ребра), False — наружу из неё,
    None — не разобрать (поля нет, вектор вдоль стены). `hinge`: 'left' — петля у меньшей координаты вдоль оси проёма `u`, 'right' — у большей; None — петли в данных нет.
    Нет поля `swing` — (None, None): всё как до правила (створка внутрь, петля — вариант солвера)."""
    sw = op.get('swing')
    if not isinstance(sw, dict):
        return None, None
    try:
        c0 = op['c']
        n = sw['n']
        a = T(c0)
        b = T((c0[0] + 10.0 * float(n[0]), c0[1] + 10.0 * float(n[1])))
        d = (b[0] - a[0]) * nin[0] + (b[1] - a[1]) * nin[1]
        into = None if abs(d) < 3.0 else d > 0
        hinge = None
        if sw.get('h'):
            h = T(sw['h'])
            al = (h[0] - a[0]) * u[0] + (h[1] - a[1]) * u[1]
            hinge = None if abs(al) < 1.0 else ('right' if al > 0 else 'left')
        return into, hinge
    except (KeyError, TypeError, ValueError, IndexError):
        return None, None


def _kind_rules(op: dict, cfg: dict, legacy: bool = False) -> tuple:
    """Вид проёма листа → (вид, ширина, открытый проход?, широкий портал?) — одно правило для ядра (`_place_opening`) и ребра `poly`
    (`poly_openings`).
    ВНУТРЕННЯЯ ГРАНИЦА — КАК НА ЛИСТЕ (T-20261112-51/2, владелец TG 870, «Этажи»: «всё ровно как у застройщика»). Разбор мерит у
    каждой внутренней двери дугу/полотно (`arc`, `tools/floorplan/bench.py:INNER_ARC`). Без них и строго шире `inner_open_min_cm` —
    открытый проход (`open`): ни стены, ни портала, ни перемычки, реальной ширины (`opening-ir.ts:openingIR`, за ним — кусок прохода
    `portal_stubs`); с ними — дверь с полотном реальной ширины (две створки — шире `double_door_min_cm`, ниже). Узкая без дуги остаётся
    дверью: на регрессе 12.11 у узких «нет дуги» — чаще промах замера (FYyX en-suite 107 см с дугой у торца, ниша камина 57), чем
    настоящий проход. Факта нет (результат до T-51/2) — правило ширины T-41: внутренняя «дверь» шире `wide_inner_door_cm` — портал
    `wide_inner_gap_cm` по центру (`index.html:trOpeningsOf` — те же правила)."""
    w = float(op['widthCm'])
    kind = op['kind']
    inner = kind == 'door' and not op.get('exterior')
    arc = None if legacy else op.get('arc')
    opened = (inner and arc is False and w > float(cfg.get('inner_open_min_cm', 110))
              and bool(cfg.get('inner_open_without_arc', True)))
    wide = inner and arc is None and w > float(cfg['wide_inner_door_cm'])
    if opened:
        kind = 'opening'
    elif wide:
        kind, w = 'opening', float(cfg['wide_inner_gap_cm'])
    return kind, w, opened, wide


def _place_opening(P: Polygon, op: dict, T, cfg: dict, legacy: bool = False) -> dict:
    """Проём листа → кадр осевого контура: центр, ширина, направление ребра, внутренняя нормаль.
    `legacy` — без факта дуги (правило ширины T-41, как до T-51/2): сверка коробок, собранных раньше (`trial_bundle._core_of`)."""
    c = T(op['c'])
    pt = Point(c)
    d = P.exterior.distance(pt)
    shifted = 0.0
    smax = getattr(T, 'shift_max_cm', None)            # кадр `true_frame` (А1): косая часть вне ядра
    # в кадре ядра допуск — `opening_near_cm` без запаса +10: проём в 35…45 см от стороны `core_candidate._on_core` не привяжет
    if d > cfg['opening_near_cm'] + (10 if smax is None else 0):
        if smax is None:
            raise Refusal('contour_distorted', f"{op['kind']} {op['widthCm']:.0f} см уехал от стены на {d:.0f} см после выпрямления")
        if d > smax:
            raise SkewOpening(f"{op['kind']} {op['widthCm']:.0f} см в {d:.0f} см от ядра")
        q0 = P.exterior.interpolate(P.exterior.project(pt))
        c, pt, shifted = (q0.x, q0.y), Point(q0.x, q0.y), d
    if hasattr(T, 'shift_max_cm'):
        # кадр `true_frame`: P — прямоугольник ядра; проём у его угла (косая стена срезала угол комнаты) сдвигается вдоль стороны, чтобы
        # лечь на неё целиком, — иначе угол ядра режет его (`opening_cut_by_core`); сдвиг ≤ половины ширины проёма
        ex, ey = _edge_dir(P, pt)
        bx0, by0, bx1, by1 = P.bounds
        horiz = abs(ex) >= abs(ey)
        lo, hi = (bx0, bx1) if horiz else (by0, by1)
        v = c[0] if horiz else c[1]
        half = float(op['widthCm']) / 2
        if hi - lo >= 2 * half:
            v2 = min(max(v, lo + half), hi - half)
            if abs(v2 - v) > 0.5:
                c = (v2, c[1]) if horiz else (c[0], v2)
                pt = Point(c)
                shifted = max(shifted, abs(v2 - v))
    ux, uy = _edge_dir(P, pt)
    ux, uy = (round(ux), round(uy)) if abs(ux) + abs(uy) > 0 else (1, 0)
    nin = (-uy, ux)                                   # CCW: внутрь — слева от направления ребра
    # знак нормали проверяем по факту: шаг внутрь от ближайшей точки границы должен попасть в пол
    q = P.exterior.interpolate(P.exterior.project(pt))
    if not P.contains(Point(q.x + nin[0] * 5, q.y + nin[1] * 5)):
        nin = (-nin[0], -nin[1])
    kind, w, opened, wide = _kind_rules(op, cfg, legacy)
    o = {'kind': kind, 'c': (round(c[0], 1), round(c[1], 1)), 'w': w, 'axis': 'x' if ux else 'y', 'n_in': nin,
         'exterior': bool(op.get('exterior')), 'src': op['_idx'], 'edge_q': (q.x, q.y), 'between': bool(op.get('_between'))}
    if shifted:
        o['_shifted_cm'] = round(shifted)
    if opened:
        o['open'] = True
    if wide:
        o['wide_door'] = True
    if kind == 'door':
        # две створки — у проёма СТРОГО шире порога (T-20261112-35) и у двери, на листе которой пара дуг (`leaves: 2`, T-20261112-48:
        # французская 110–120 см). Признак разбор пишет только НАРУЖНОЙ по листу двери (`bench.TWO_ARCS`); здесь она бывает и
        # внутренней — за ней комната вне контура дома (оранжерея iT0X), — створки те же. Внутренняя шире порога здесь — только с дугой на
        # листе (T-51/2): двустворчатая реальной ширины; без дуги или без факта выше уже стала проходом/порталом.
        # 3D узнаёт пару по дуге (`opening-ir.ts:isDoubleDoor`)
        o['leaf'] = _leaf_cm(op, w, cfg)
        # сторона открывания с плана (T-20261202-1): в кадре ядра смещение растёт вдоль +x / +y стороны; поля `swing` нет — расстановке как было,
        # рисунку — признак `bez_storony` (T-20261208-16/2, владелец TG 4592: без стороны — проём без полотна)
        into, hinge = _swing_of(op, T, (1, 0) if o['axis'] == 'x' else (0, 1), nin)
        if into is None:
            o['bez_storony'] = True
            if op.get('_naruzhu'):
                o['bez_storony_naruzhu'] = True
        if into is False:
            o['into'] = False
        if hinge:
            o['hinge_pin'] = hinge
    return o


# ───────────────────────── 3. ядро и остатки ─────────────────────────

def _side(rect, wall):
    x0, y0, x1, y1 = rect
    return {'south': ('x', y0, x0, x1, -1), 'north': ('x', y1, x0, x1, +1),
            'west': ('y', x0, y0, y1, -1), 'east': ('y', x1, y0, y1, +1)}[wall]


def _on_core(o: dict, rect, P: Polygon, recess: float, near: float):
    """Проём на стороне ядра (как есть или в мелкой нише перед ней) → ('on', стена, смещение, ширина) | ('cut', стена) | None."""
    for wall in WALLS:
        axis, line, a, b, sgn = _side(rect, wall)
        if o['axis'] != axis:
            continue
        along, across = (o['c'][0], o['c'][1]) if axis == 'x' else (o['c'][1], o['c'][0])
        out = (across - line) * sgn                    # >0 — снаружи ядра
        if out < -near or out > recess + near:         # recess = 0 — только прямо на стороне ядра
            continue
        lo, hi = along - o['w'] / 2, along + o['w'] / 2
        if hi <= a + 1 or lo >= b - 1:
            continue
        # проём, вынесенный дальше допуска near (из мелкой ниши), проецируется, только если между стороной ядра и
        # нишей — пол, а не стена соседнего угла; в пределах near центр просто лежит в толще стены
        if out > near:
            far_edge = across - sgn * near
            gap = box(max(lo, a), min(line, far_edge), min(hi, b), max(line, far_edge)) if axis == 'x' else \
                box(min(line, far_edge), max(lo, a), max(line, far_edge), min(hi, b))
            if not P.buffer(1.0).contains(gap.buffer(-0.5) if gap.area > 4 else gap.centroid):
                continue
        if lo < a - 5 or hi > b + 5:
            return ('cut', wall, lo, hi)
        lo, hi = max(lo, a), min(hi, b)
        return ('on', wall, round(lo - a, 1), round(hi - lo, 1))
    return None


def _niche_entry(o: dict, rect, P: Polygon, cut: tuple, passage: float) -> dict | None:
    """Дверь, которую сторона ядра режет (часть ширины — за углом ядра, в нише комнаты): ядро может не включать нишу, если
    (1) это дверь или портал, не окно; (2) на сторону ядра приходится не меньше прохода `passage` — вход прямо в ядро;
    (3) перед свисающей частью — пол комнаты (не стена соседнего угла): пробы на 10 см внутрь от линии двери лежат в
    контуре вне ядра. Тогда дверь ставится на сторону ядра обрезанной до общей части (флаг `entry_via_niche`); её полную
    дугу по-прежнему проверяет `post_check` по полному контуру. Иначе — None (отказ `opening_cut_by_core` как раньше)."""
    if o['kind'] not in ('door', 'opening'):
        return None
    _, wall, lo, hi = cut
    axis, line, a, b, sgn = _side(rect, wall)
    s0, s1 = max(lo, a), min(hi, b)
    if s1 - s0 < passage:
        return None
    inner = box(*rect)
    for x0, x1 in ((lo, a), (b, hi)):
        if x1 - x0 <= 5:
            continue
        for t in (x0 + 2.5, (x0 + x1) / 2, x1 - 2.5):
            # от линии стороны ядра (центр двери может лежать в толще стены) на 10 см внутрь комнаты
            q = (t, line - sgn * 10) if axis == 'x' else (line - sgn * 10, t)
            pt = Point(q)
            if not P.contains(pt) or inner.contains(pt):
                return None
    return {'o': o, 'wall': wall, 'offset_cm': round(s0 - a, 1), 'width_cm': round(s1 - s0, 1), 'niche': True}


def core_rank(c: dict) -> tuple:
    """Порядок пригодных ядер: со светом, без входа через нишу (`entry_via_niche` — запасной), крупнее."""
    return (not c['light_on_core'], 'entry_via_niche' in c['flags'], -c['area_m2'])


SLIVER_CM = 20.0   # остаток уже — дрожь стены после выпрямления, а не часть комнаты: морфологическое «открытие» его снимает


def _residue_parts(P: Polygon, rect) -> list:
    rest = P.difference(box(*rect))
    if rest.is_empty:
        return []
    h = SLIVER_CM / 2
    rest = rest.buffer(-h, join_style=2).buffer(h, join_style=2).intersection(rest)
    parts = [rest] if rest.geom_type == 'Polygon' else [g for g in getattr(rest, 'geoms', []) if g.geom_type == 'Polygon']
    return [g for g in parts if g.area > 100.0]


def _junctions(g: Polygon, rect) -> list:
    """Стыки остатка с ядром: [(стена, от, до)] вдоль сторон ядра."""
    out = []
    for wall in WALLS:
        axis, line, a, b, _ = _side(rect, wall)
        seg = LineString([(a, line), (b, line)]) if axis == 'x' else LineString([(line, a), (line, b)])
        inter = seg.intersection(g.buffer(0.5))
        for piece in ([inter] if inter.geom_type == 'LineString' else list(getattr(inter, 'geoms', []))):
            if piece.geom_type != 'LineString' or piece.length < 5:
                continue
            vs = [c[0] if axis == 'x' else c[1] for c in piece.coords]
            lo, hi = min(vs), max(vs)
            lo = a if lo <= a + 0.5 else lo + 0.5           # снять запас buffer(0.5) у внутренних концов стыка
            hi = b if hi >= b - 0.5 else hi - 0.5
            out.append((wall, round(lo - a, 1), round(hi - a, 1)))
    return out


def _depth(g: Polygon, rect, juncs: list) -> float:
    x0, y0, x1, y1 = rect
    gx0, gy0, gx1, gy1 = g.bounds
    d = 0.0
    for wall, _, _ in juncs:
        d = max(d, {'south': y0 - gy0, 'north': gy1 - y1, 'west': x0 - gx0, 'east': gx1 - x1}[wall])
    return round(d, 1)


def need_group(dims: dict | None = None, band: str = '14-16') -> dict:
    """Обязательная группа гостиной реальными габаритами: диван и носитель ТВ на минимальной дистанции полосы.
    Без габаритов — типовые (`typical-dims.json`), дистанция — `occupancy.json dynamic.sofa_tv_cm`."""
    td = json.load(open(os.path.join(HERE, 'typical-dims.json'), encoding='utf-8'))
    occ = json.load(open(os.path.join(HERE, 'occupancy.json'), encoding='utf-8'))['dynamic']['sofa_tv_cm']
    dims = dims or {}
    sw, sd = dims.get('диван') or td['диван']
    bw, bd = dims.get('тв') or dims.get('тв-тумба') or td['тв-тумба']
    return {'sofa': [sw, sd], 'bearer': [bw, bd], 'tv_min_cm': float((occ.get(band) or [180])[0])}


def group_fits(w: float, d: float, need: dict) -> bool:
    L = need['sofa'][1] + need['tv_min_cm'] + need['bearer'][1]
    W = max(need['sofa'][0], need['bearer'][0])
    return (W <= w and L <= d) or (W <= d and L <= w)


def _op_dist(g, o: dict) -> float:
    """Расстояние от остатка до проёма: по центру проёма или по его точке на ребре контура (`edge_q`), что ближе.
    T-20261110-38: косое закрытие (Этажи: проход коридор → кухня-гостиная) после выпрямления контура осталось в 40 см от
    ребра ступеньки — по одному центру дверь не находила свой остаток-проход, и гостиная получала отказ `opening_unplaced`."""
    d = g.distance(Point(o['c']))
    return min(d, g.distance(Point(o['edge_q']))) if o.get('edge_q') else d


def core_candidate(P: Polygon, rect, ops: list, need: dict, cfg: dict) -> dict:
    """Один кандидат ядра: проёмы на его сторонах, классификация остатков, стыки для солвера, причины отказа."""
    near = float(cfg['opening_near_cm'])
    recess = passage_cm()
    bay_max = bay_max_depth_cm()
    x0, y0, x1, y1 = rect
    W, D = x1 - x0, y1 - y0
    cand = {'rect': [x0, y0, x1, y1], 'w': W, 'd': D, 'area_m2': round(W * D / 1e4, 2),
            'core_share': round(W * D / max(P.area, 1.0), 3), 'openings': [], 'residues': [], 'reasons': [], 'flags': []}
    if not P.buffer(0.5).contains(box(*rect)):
        cand['reasons'].append('core_outside')
    parts = [(g, _junctions(g, rect)) for g in _residue_parts(P, rect)]
    parts = [(g, j, _depth(g, rect, j)) for g, j in parts if j]
    rest_ops, grazing = [], []
    for o in ops:
        home = min(parts, key=lambda t: _op_dist(t[0], o)) if parts else None
        # на стороне ядра — прямо на ней; в мелкой нише (остаток мельче прохода) — проецируется на сторону
        allow = recess if (home is not None and home[2] <= recess and _op_dist(home[0], o) <= near) else 0.0
        r = _on_core(o, rect, P, allow, near)
        if r is None:
            rest_ops.append(o)
        elif r[0] == 'cut':
            via = _niche_entry(o, rect, P, r, recess)
            if via:
                cand['openings'].append(via)
                if 'entry_via_niche' not in cand['flags']:
                    cand['flags'].append('entry_via_niche')
            elif (via := _niche_entry(o, rect, P, r, 0.0)):
                grazing.append(via)                      # дверь задевает угол ядра — решение ниже, когда известны другие входы
            else:
                cand['reasons'].append(f"opening_cut_by_core:{o['kind']}@{r[1]}")
        else:
            cand['openings'].append({'o': o, 'wall': r[1], 'offset_cm': r[2], 'width_cm': r[3]})
    for g, juncs, dep in parts:
        mine = [o for o in rest_ops if _op_dist(g, o) <= near
                and min(parts, key=lambda t: _op_dist(t[0], o))[0] is g]
        doors = [o for o in mine if o['kind'] in ('door', 'opening')]
        wins = [o for o in mine if o['kind'] == 'window']
        if dep <= recess and not doors and not wins:
            kind = 'recess'
        elif doors:
            kind = 'passage'
        elif wins:
            kind = 'bay' if dep <= bay_max else 'tail'
        elif dep > recess and g.area / 1e4 >= cfg['tail_min_m2']:
            kind = 'tail'
        else:
            kind = 'nook'
        cand['residues'].append({'kind': kind, 'area_m2': round(g.area / 1e4, 2), 'depth_cm': dep,
                                 'junctions': juncs, 'openings': [o['src'] for o in mine], 'poly': g})
    # ДВЕРЬ ЗАДЕВАЕТ УГОЛ ЯДРА (T-20261110-14, Principal Bedroom Berrys): на сторону ядра приходится меньше прохода, остальное — в нише
    # комнаты. Входом в ядро она не служит, но и ядро не отбрасывает, если у него есть другой полный вход: ставится на сторону обрезанной
    # до общей части, как дверь из ниши (флаг `entry_via_niche`); её полную дугу и полосу прохода 76 см проверяет `post_check` по полному
    # контуру. Ниша, куда уходит остальная дверь, — проход или хвост: стык с ней решатель держит свободным (мелкая — «углубление» или
    # «закуток» = стена, шкаф отрезал бы дверь — переводится в проход). Другого входа нет — отказ `opening_cut_by_core`.
    # «Другой вход» — только настоящая дверь: на стороне ядра или в остатке-проходе; хвост без двери не в счёт (у ниши в тесте
    # `test_door_in_niche_without_passage_is_cut` хвост — та самая ниша, куда уходит задевающая дверь)
    if grazing:
        full_entry = any(x['o']['kind'] in ('door', 'opening') for x in cand['openings']) or \
            any(r['kind'] == 'passage' for r in cand['residues'])
        for via in grazing:
            if not full_entry:
                cand['reasons'].append(f"opening_cut_by_core:{via['o']['kind']}@{via['wall']}")
                continue
            cand['openings'].append(dict(via, grazing=True))
            if 'entry_via_niche' not in cand['flags']:
                cand['flags'].append('entry_via_niche')
            pt = Point(via['o']['c'])
            res = min(cand['residues'], key=lambda r: r['poly'].distance(pt)) if cand['residues'] else None
            if res is not None and res['poly'].distance(pt) <= near and res['kind'] in ('recess', 'nook'):
                res['kind'] = 'passage'
                res['openings'].append(via['o']['src'])
    placed = {id(x['o']) for x in cand['openings']}
    in_res = {o['src'] for r in cand['residues'] for o in rest_ops if o['src'] in r['openings']}
    # дверь между двумя соседями (`_openings_plan`: центр вне нашего пола, в полу двух других) — не наш вход: места на ядре и в
    # остатках ей может не быть, это не отказ (T-20261111-03/2)
    lost = [o for o in rest_ops if id(o) not in placed and o['src'] not in in_res and not o.get('between')]
    if lost:
        cand['reasons'].append('opening_unplaced:' + ','.join(f"{o['kind']}{o['src']}" for o in lost))
    has_entry = any(x['o']['kind'] in ('door', 'opening') for x in cand['openings']) or \
        any(r['kind'] in ('passage', 'tail') for r in cand['residues'])
    if not has_entry:
        cand['reasons'].append('no_entry')
    if not group_fits(W, D, need):
        cand['reasons'].append('living_core_small')
    cand['light_on_core'] = any(x['o']['kind'] == 'window' for x in cand['openings']) or \
        any(r['kind'] == 'bay' for r in cand['residues'])
    if not cand['light_on_core']:
        if any(r['kind'] == 'tail' and any(o['src'] in r['openings'] and o['kind'] == 'window' for o in rest_ops)
               for r in cand['residues']):
            cand['flags'].append('window_in_tail')
        elif any(x['o']['kind'] == 'door' and x['o']['exterior'] for x in cand['openings']):
            cand['flags'].append('light_from_patio_door')
    if any(r['kind'] == 'bay' for r in cand['residues']) and not any(x['o']['kind'] == 'window' for x in cand['openings']):
        cand['flags'].append('window_in_bay')
    if cand['core_share'] < cfg['core_share_diag']:
        cand['flags'].append('core_share_low')
    return cand


def recess_open(cand: dict, wall: str, a: float, b: float) -> bool:
    """Стык ядра с углублением открыт (портал + пристройка, T-20261112-96/3), если на этом отрезке стороны нет проёма ядра: в мелкую
    нишу окно/дверь проецируются на сторону ядра (`_on_core`, allow = проход) — там остаётся стена с этим проёмом, как было.
    Карман уже прохода (`passage_cm`, то же число, что глубина «углубления») — тоже стена: шкаф или комод перед ним стоит спинкой в
    основном к стене и проверку спинки проходит; портал с полосой снимал бы их зря (замер 3 туров: aRQV спальня 2 — карман 35×25,
    iT0X спальня 4 — 30×30 в углу, комод пропадал в 3–4 стилях)."""
    if b - a < passage_cm():
        return False
    return not any(x['wall'] == wall and x['offset_cm'] < b - 1 and x['offset_cm'] + x['width_cm'] > a + 1 for x in cand['openings'])


def solver_openings(cand: dict, cfg: dict, hinge: str = 'left') -> list:
    """Проёмы ядра для `SCENE_OPENINGS` солвера (`planner/models.py:Opening`): двери — с дугой (петля `hinge`, вторая сторона —
    в `post_check`), портал `opening` и стык с проходом/хвостом — `door` без полотна (swing 0: резерв маршрута, без дуги),
    стык с эркером — окно-пролёт."""
    out = []
    for x in cand['openings']:
        o = x['o']
        base = {'wall': x['wall'], 'offset_cm': x['offset_cm'], 'width_cm': x['width_cm']}
        if o['kind'] == 'window':
            out.append(dict(base, kind='window', sill_cm=cfg['window_sill_cm'], height_cm=cfg['window_height_cm']))
        elif o['kind'] == 'opening':
            # `_wide` — портал из широкой внутренней «двери» (`_place_opening`, T-20261112-41): у коробок, собранных раньше, на его месте
            # дверь — сверка ядра готовой коробки (`trial_bundle._core_of`) сравнивает порталы и с ним, и без него
            # `_open` — открытый проход без стены (T-20261112-51/2): страница пишет его `open` (`trial_bundle._openings_for_page`)
            out.append(dict(base, kind='door', swing_cm=0, **({'_wide': True} if o.get('wide_door') else {}),
                            **({'_open': True} if o.get('open') else {})))
        else:
            ent = bool(o['exterior']) and o['w'] < cfg['patio_door_min_cm']
            # дверь из ниши обрезана до общей со стороной ядра части — полотно не шире её (полная дуга — в `post_check`)
            leaf = min(o['leaf'], x['width_cm']) if x.get('niche') else o['leaf']
            # петля с листа (`hinge_pin`, T-20261202-1) главнее варианта солвера; `into: False` — створка с плана уходит из комнаты (публичный ключ: переживает `TR_strip`, страница читает его
            # как есть — `lib/configurator/fromDemo.ts`; солвер лишний ключ `Opening` игнорирует)
            out.append(dict(base, kind='door', swing_cm=round(leaf), hinge=o.get('hinge_pin') or hinge, is_entrance=ent, **({'into': False} if o.get('into') is False else {}),
                            **({'bez_storony': True} if o.get('bez_storony') else {}),
                            **({'bez_storony_naruzhu': True} if o.get('bez_storony_naruzhu') else {})))
    for r in cand['residues']:
        for wall, a, b in r['junctions']:
            if b - a < 5:
                continue
            if r['kind'] in ('passage', 'tail'):
                out.append({'kind': 'door', 'wall': wall, 'offset_cm': a, 'width_cm': round(b - a, 1), 'swing_cm': 0,
                            '_junction': r['kind']})
            elif r['kind'] == 'bay':
                out.append({'kind': 'window', 'wall': wall, 'offset_cm': a, 'width_cm': round(b - a, 1),
                            'sill_cm': cfg['window_sill_cm'], 'height_cm': cfg['window_height_cm'], '_junction': 'bay'})
            elif r['kind'] == 'recess' and recess_open(cand, wall, a, b):
                # УГЛУБЛЕНИЕ — НЕ СТЕНА И НЕ ВХОД (T-20261112-96/3, Codex `_intake/codex/2026-11-12-t96-3-answer.md` В1, вариант «д»):
                # раньше стык с ним молча оставался стеной ядра — решатель ставил шкаф/комод спинкой к нему, а проверка спинки по
                # полному контуру (`trial_bedroom.back_off_wall`) их снимала (iT0X спальни 1–2: за стыком 55–60 см воздуха). Портал
                # без полотна `opening` (не `door`): у гостиной не создаёт входной резерв (`zones.route_reserve` — только двери),
                # у спальни — узкая полоса `planner.bedroom.JUNCTION_STRIP_CM` (спинкой к нему нельзя); в 3D — пристройка (`annexes`).
                # Закуток (`nook`) и щель ≤ `SLIVER_CM` — стена, как были; мелкая ниша с окном/дверью, спроецированными на сторону
                # ядра (`recess_open`), — тоже стена: портал лёг бы поверх проёма
                out.append({'kind': 'opening', 'wall': wall, 'offset_cm': a, 'width_cm': round(b - a, 1), '_junction': 'recess'})
    return out


OPPOSITE = {'south': 'north', 'north': 'south', 'west': 'east', 'east': 'west'}


def annexes(cand: dict, ops: list, cfg: dict) -> list:
    """ПРИСТРОЙКИ ЯДРА ДЛЯ 3D (T-20261111-08, владелец TG 1006: «когда 3D план делаешь — двери не вставляешь»). Стык ядра с
    остатком-проходом или хвостом страница рисует порталом (`solver_openings`: `door` без полотна → `opening`), а сам остаток в
    3D-комнату не входил: за порталом — пустота (улица изолированной сцены), двери остатка (вход из коридора, ванная, гардеробная —
    «Этажи», спальня 1) пропадали. Пристройка — прямоугольник остатка за стыком (охват части остатка по ту сторону стороны ядра) в
    координатах ядра (юго-западный угол ядра = 0, оси те же, что у `openings`), с проёмами в формате страницы: портал стыка на
    стороне к ядру и проёмы остатка — каждый на ближайшую стену пристройки своей оси (дверь — с полотном, как в ядре; окно — как
    в ядре). Портал стыка — `junction` (стены между частями комнаты нет). Портал из остатка (`opening` распознавания или широкая
    внутренняя «дверь», `_place_opening`) — проход без полотна (T-20261112-41; до того — стена: за ним была пустота, теперь за ним
    кусок прохода, `portal_stubs`). Две пристройки не перекрываются (второй стык того же угла остаётся порталом). Эркер (`bay`) —
    окно-пролёт ядра, пристройки нет. Углубление (`recess`, T-20261112-96/3) — пристройка без своих проёмов (их у него нет по
    определению), портал стыка — `junction`."""
    x0, y0, x1, y1 = cand['rect']
    by_src = {o['src']: o for o in ops}
    out, boxes = [], []
    big = 1e5
    for r in cand['residues']:
        # углубление (`recess`, T-20261112-96/3) — тоже часть комнаты за порталом: без пристройки за ним была бы пустота
        if r['kind'] not in ('passage', 'tail', 'recess') or r.get('poly') is None:
            continue
        for wall, a, b in r['junctions']:
            if b - a < 5 or (r['kind'] == 'recess' and not recess_open(cand, wall, a, b)):
                continue
            hp = {'north': box(-big, y1, big, big), 'south': box(-big, -big, big, y0),
                  'east': box(x1, -big, big, big), 'west': box(-big, -big, x0, big)}[wall]
            part = r['poly'].intersection(hp)
            if part.is_empty or part.area < 100.0:
                continue
            ax0, ay0, ax1, ay1 = part.bounds
            if min(ax1 - ax0, ay1 - ay0) < 5 or any(box(ax0, ay0, ax1, ay1).intersection(q).area > 1.0 for q in boxes):
                continue
            boxes.append(box(ax0, ay0, ax1, ay1))
            aw, ad = ax1 - ax0, ay1 - ay0
            axis, _, A, _, _ = _side(cand['rect'], wall)
            near_side = OPPOSITE[wall]
            start = ax0 if axis == 'x' else ay0
            span = aw if axis == 'x' else ad
            u0 = max(0.0, A + a - start)
            # портал стыка — граница двух частей ОДНОЙ комнаты, стены там нет: `junction` — проём на всю высоту без наличника
            # (`lib/viewer3d/opening-ir.ts:openingIR`; T-20261112-41, «Этажи»: перемычка над стыком делила кухню-гостиную на две комнаты)
            ops_out = [{'kind': 'opening', 'wall': near_side, 'offset_cm': round(u0, 1), 'width_cm': round(min(b - a, span - u0), 1),
                        'junction': True}]
            for src in r['openings']:
                o = by_src.get(src)
                if o is None or o['kind'] not in ('door', 'window', 'opening'):
                    continue
                cx, cy = o['c']
                if o['axis'] == 'x':
                    side = min((('south', abs(cy - ay0)), ('north', abs(cy - ay1))), key=lambda t: t[1])[0]
                    along, lo, ln = cx, ax0, aw
                else:
                    side = min((('west', abs(cx - ax0)), ('east', abs(cx - ax1))), key=lambda t: t[1])[0]
                    along, lo, ln = cy, ay0, ad
                w = min(float(o['w']), ln)
                off = min(max(along - w / 2 - lo, 0.0), ln - w)
                if side == near_side and off < u0 + (b - a) and off + w > u0:
                    continue                                  # на стыке с ядром — это и есть портал
                base = {'wall': side, 'offset_cm': round(off, 1), 'width_cm': round(w, 1)}
                if o['kind'] == 'window':
                    ops_out.append(dict(base, kind='window', sill_cm=cfg['window_sill_cm'], height_cm=cfg['window_height_cm']))
                elif o['kind'] == 'opening':
                    # проход без полотна; за ним — кусок прохода (`portal_stubs`); без стены на листе — `open` (T-51/2)
                    ops_out.append(dict(base, kind='opening', **({'open': True} if o.get('open') else {})))
                else:
                    ent = bool(o['exterior']) and o['w'] < cfg['patio_door_min_cm']
                    ops_out.append(dict(base, kind='door', swing_cm=round(min(o['leaf'], w)), hinge='left', is_entrance=ent,
                                        **({'bez_storony': True} if o.get('bez_storony') else {}),
                                        **({'bez_storony_naruzhu': True} if o.get('bez_storony_naruzhu') else {})))
            out.append({'x': round(ax0 - x0, 1), 'y': round(ay0 - y0, 1), 'w': round(aw, 1), 'd': round(ad, 1),
                        'junction': wall, 'openings': ops_out})
    return out


JUNCTION_TOL_CM = 1.5


def _box_of(x: float, y: float, w: float, d: float):
    return (float(x), float(y), float(x) + float(w), float(y) + float(d))


def mark_junctions(openings: list, annexes_: list) -> list:
    """Проёмы коробки (формат страницы) → копия, где портал на месте стыка с пристройкой помечен `junction` (T-20261112-41): это
    граница двух частей одной комнаты, 3D рисует её проёмом на всю высоту без наличника и перемычки (`opening-ir.ts:openingIR`).
    Стык — по порталу пристройки с `junction` (`annexes`): та же сторона ядра, то же место вдоль неё (± JUNCTION_TOL_CM)."""
    spans = []
    for a in annexes_ or []:
        if a.get('outdoor') or a.get('stub') or a.get('junction') not in OPPOSITE:
            continue
        j = next((o for o in a.get('openings') or [] if o.get('junction')), None)
        if j is None:
            continue
        base = a['x'] if a['junction'] in ('north', 'south') else a['y']
        spans.append((a['junction'], float(base) + float(j['offset_cm']), float(j['width_cm'])))
    out = []
    for o in openings or []:
        o = dict(o)
        if o.get('kind') == 'opening' and any(o.get('wall') == w and abs(float(o.get('offset_cm') or 0) - lo) <= JUNCTION_TOL_CM
                                              and abs(float(o.get('width_cm') or 0) - ln) <= JUNCTION_TOL_CM for w, lo, ln in spans):
            o['junction'] = True
        out.append(o)
    return out


def portal_stubs(w: float, d: float, openings: list, annexes_: list, cfg: dict) -> list:
    """КУСОК ПРОХОДА ЗА ПОРТАЛОМ (T-20261112-41): сцена тура — одна комната, соседей в ней нет; портал наружу (проход в коридор —
    `opening` распознавания, широкая внутренняя «дверь») открывал улицу вокруг дома. За каждым таким порталом коробки и её
    пристроек — пристройка-заглушка `stub`: глубина `portal_stub_depth_cm`, шире портала на `portal_stub_side_cm` с каждой стороны,
    её сторона к порталу — стык без стены (`junction`). Заглушка не налезает на ядро, пристройки, балкон и другие заглушки: не
    влезает — без боковых запасов, затем вполовину мельче; совсем нет — без неё (портал как был). Координаты — как у `annexes`."""
    depth0, side0 = float(cfg['portal_stub_depth_cm']), float(cfg['portal_stub_side_cm'])
    hosts = [((0.0, 0.0, float(w), float(d)), openings or [])]
    hosts += [(_box_of(a['x'], a['y'], a['w'], a['d']), a.get('openings') or []) for a in annexes_ or [] if not a.get('outdoor')]
    taken = [box(*h[0]) for h in hosts] + [box(*_box_of(a['x'], a['y'], a['w'], a['d'])) for a in annexes_ or [] if a.get('outdoor')]
    out = []
    for (x0, y0, x1, y1), ops in hosts:
        for o in ops:
            if o.get('kind') != 'opening' or o.get('junction') or o.get('wall') not in OPPOSITE:
                continue
            wall, off, pw = o['wall'], float(o.get('offset_cm') or 0), float(o.get('width_cm') or 0)
            if pw <= 0:
                continue
            along0 = (x0 if wall in ('north', 'south') else y0) + off
            for side, depth in ((side0, depth0), (0.0, depth0), (side0, depth0 / 2), (0.0, depth0 / 2)):
                lo, hi = along0 - side, along0 + pw + side
                r = {'south': (lo, y0 - depth, hi, y0), 'north': (lo, y1, hi, y1 + depth),
                     'west': (x0 - depth, lo, x0, hi), 'east': (x1, lo, x1 + depth, hi)}[wall]
                if any(box(*r).intersection(t).area > 1.0 for t in taken):
                    continue
                taken.append(box(*r))
                out.append({'x': round(r[0], 1), 'y': round(r[1], 1), 'w': round(r[2] - r[0], 1), 'd': round(r[3] - r[1], 1),
                            'stub': True, 'openings': [{'kind': 'opening', 'wall': OPPOSITE[wall], 'offset_cm': round(side, 1),
                                                        'width_cm': round(pw, 1), 'junction': True}]})
                break
    return out


APPROX_CONSENT = 'approx_consent'                            # = trial_bundle.APPROX_CONSENT


def adapt(result: dict, need: dict | None = None, cfg: dict | None = None) -> dict:
    """floorplanResult → гостиная: {room, ops, candidates (допущенные, по порядку), rejected, flags}. Отказ — `Refusal`."""
    cfg = cfg or rules()
    # масштаб не подтверждён — отказ; исключение — гостиная, где агент нажал «Обустроить» (флаг `approx_consent` от пересборки, Р1):
    # обставляем «как есть», флаг идёт в исход (страница: «размеры примерные»; это НЕ `verified`)
    unverified = (result.get('scale') or {}).get('status') == 'not_verified'
    # размер, данный агентом в правке комнаты (`user_dims`), — тоже согласие, и не «примерный»: флаг approx не ставим
    agreed = (APPROX_CONSENT, USER_DIMS)
    if unverified and not any(f in (r.get('flags') or []) for p in result.get('panels') or [] for r in p.get('rooms') or []
                              if is_living(r, cfg) for f in agreed):
        raise Refusal('scale_unverified')
    panel, room, flags = pick_living(result, cfg)
    if unverified:
        rf = room.get('flags') or []
        if not any(f in rf for f in agreed):
            raise Refusal('scale_unverified')
        if USER_DIMS not in rf:
            flags = flags + [APPROX_CONSENT]
    ours, amb, oflags = openings_of(panel, room, cfg)
    flags = flags + oflags
    if amb:
        raise Refusal('opening_ambiguous', '; '.join(f"{o['kind']} {o['widthCm']:.0f} см в {o['_d']:.0f} см от стены"
                                                     for o in amb))
    light, lf = light_of(panel, room, ours, cfg)
    if not light:
        raise Refusal('living_no_window')
    flags += lf
    if any(o['kind'] == 'door' and o.get('exterior') and o['widthCm'] < cfg['patio_door_min_cm'] for o in ours):
        flags.append('entrance_in_living')
    fr = room_frame(panel, room, cfg)
    P = fr['poly']
    ops = place_openings(fr, ours, cfg)
    if fr.get('true'):
        flags = flags + ['skew_part_not_shown'] + (['opening_on_skew_part'] if fr['dropped'] else [])
    need = need or need_group()
    from planner.geometry import largest_free_rectangles
    rects = [g.bounds for g in largest_free_rectangles(P, min_side_cm=cfg['core_min_side_cm'], limit=24)]
    if not rects:
        raise Refusal('no_core')
    cands = [core_candidate(P, r, ops, need, cfg) for r in rects[:int(cfg['core_candidates'])]]
    ok = [c for c in cands if not c['reasons']]
    ok.sort(key=core_rank)
    if not ok:
        why = [r.split(':')[0] for c in cands for r in c['reasons']]
        code = next((k for k in ('living_core_small', 'opening_cut_by_core', 'no_entry') if k in why), 'no_core')
        raise Refusal(code, '; '.join(f"ядро {c['w']:.0f}×{c['d']:.0f}: {', '.join(c['reasons'])}" for c in cands))
    return {'panel': panel['id'], 'room': {'id': room['id'], 'name': room['name'], 'kind': room['kind'],
                                           'contour': fr['contour'], 'control': fr['control']},
            'poly': P, 'ops': ops, 'candidates': ok, 'rejected': [c for c in cands if c['reasons']], 'flags': flags}


# ───────────────────────── 4. проверка после солвера — по ПОЛНОМУ контуру ─────────────────────────

def to_full(cand: dict, placements: list) -> list:
    """Расстановка в кадре ядра → кадр полного контура (сдвиг на угол ядра)."""
    from planner.models import Placement
    x0, y0 = cand['rect'][0], cand['rect'][1]
    return [Placement(role=p.role, x=p.x + x0, y=p.y + y0, rot=p.rot, item=p.item, elev_cm=p.elev_cm) for p in placements]


def door_zone(o: dict, depth: float) -> Polygon:
    """Полоса перед проёмом вглубь комнаты (вся ширина) глубиной depth — в кадре полного контура."""
    qx, qy = o['edge_q']
    nx, ny = o['n_in']
    if o['axis'] == 'x':
        a, b = o['c'][0] - o['w'] / 2, o['c'][0] + o['w'] / 2
        return box(a, min(qy, qy + ny * depth), b, max(qy, qy + ny * depth))
    a, b = o['c'][1] - o['w'] / 2, o['c'][1] + o['w'] / 2
    return box(min(qx, qx + nx * depth), a, max(qx, qx + nx * depth), b)


def door_arcs(o: dict) -> Polygon:
    """Дуги створки с ОБЕИХ возможных петель (контракт петлю не несёт; Codex 09.11): два четверть-круга от косяков."""
    qx, qy = o['edge_q']
    r = float(o.get('leaf') or 0) + 5.0
    if r <= 5.0:
        return Polygon()
    strip = door_zone(o, r)
    if o['axis'] == 'x':
        j = [Point(o['c'][0] - o['w'] / 2, qy), Point(o['c'][0] + o['w'] / 2, qy)]
    else:
        j = [Point(qx, o['c'][1] - o['w'] / 2), Point(qx, o['c'][1] + o['w'] / 2)]
    return strip.intersection(unary_union([p.buffer(r, quad_segs=8) for p in j]))


def post_check(ad: dict, cand: dict, placements_core: list) -> dict:
    """Расстановка ядра → проверки по ПОЛНОМУ контуру: {ok, problems: [{code, …}], route: …}."""
    from planner.geometry import footprint
    from planner.validate import is_flat_floor
    P = ad['poly']
    ps = to_full(cand, placements_core)
    solid = [(p, footprint(p)) for p in ps if not is_flat_floor(p)]
    probs = []
    inside = P.buffer(0.5)
    for p, fp in solid:
        if not inside.contains(fp):
            probs.append({'code': 'out_of_contour', 'role': p.role})
    doors = [o for o in ad['ops'] if o['kind'] in ('door', 'opening')]
    for o in doors:
        zones = [('door_swing_blocked', door_arcs(o)), ('door_passage_blocked', door_zone(o, 76.0))]
        for code, z in zones:
            if z.is_empty:
                continue
            zi = z.buffer(-0.5)
            for p, fp in solid:
                if fp.intersection(zi).area > 1.0:
                    probs.append({'code': code, 'role': p.role, 'door': o['src']})
    need = passage_cm()
    free = P.difference(unary_union([fp for _, fp in solid])) if solid else P
    core = free.buffer(-need / 2)
    comps = [] if core.is_empty else ([core] if core.geom_type == 'Polygon' else list(core.geoms))
    targets = []
    for o in doors:
        qx, qy = o['edge_q']
        targets.append((f"{o['kind']}{o['src']}", Point(qx + o['n_in'][0] * (need / 2 + 5), qy + o['n_in'][1] * (need / 2 + 5))
                        .buffer(need / 2 + 2)))
    for i, r in enumerate(cand['residues']):
        if r['kind'] in ('passage', 'tail'):
            targets.append((f"{r['kind']}{i}", r['poly']))
    # главный кусок свободного пола — самый большой (там, где диванная группа); каждый вход и стык обязан до него дойти.
    # Иначе дверь хвоста, отрезанная от комнаты шкафом, «связана» сама с собой и проверка молчит
    main_k = max(range(len(comps)), key=lambda k: comps[k].area) if comps else None
    lost = sorted(n for n, t in targets if main_k is None or not comps[main_k].intersects(t))
    route = {'need_cm': need, 'targets': sorted(n for n, _ in targets), 'components': len(comps)}
    if targets and lost:
        probs.append({'code': 'route_blocked', 'targets': lost})
        route['lost'] = lost
    return {'ok': not probs, 'problems': probs, 'route': route}


# ───────────────────────── вывод ─────────────────────────

def summary(ad: dict) -> dict:
    """Сериализуемая сводка адаптера (без shapely)."""
    def cand(c):
        return {k: v for k, v in c.items() if k not in ('openings', 'residues')} | {
            'openings': [{'kind': x['o']['kind'], 'src': x['o']['src'], 'wall': x['wall'], 'offset_cm': x['offset_cm'],
                          'width_cm': x['width_cm']} for x in c['openings']],
            'residues': [{k: v for k, v in r.items() if k != 'poly'} for r in c['residues']]}
    return {'panel': ad['panel'], 'room': ad['room'], 'flags': ad['flags'],
            'ops': [{k: v for k, v in o.items()} for o in ad['ops']],
            'candidates': [cand(c) for c in ad['candidates']], 'rejected': [cand(c) for c in ad['rejected']]}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if not args:
        print(__doc__)
        return 0
    if '--bench' in sys.argv:
        res = from_bench_models([json.load(open(a, encoding='utf-8')) for a in args])
    else:
        res = json.load(open(args[0], encoding='utf-8'))
    try:
        ad = adapt(res)
    except Refusal as e:
        print(json.dumps({'refusal': e.code, 'detail': e.detail}, ensure_ascii=False))
        return 2
    s = summary(ad)
    if '--json' in sys.argv:
        print(json.dumps(s, ensure_ascii=False, indent=1, default=str))
    else:
        c = s['candidates'][0]
        print(f"{s['room']['name']} ({s['room']['id']}): ядро {c['w']:.0f}×{c['d']:.0f} = {c['area_m2']} м² "
              f"(доля {c['core_share']}); остатки {[r['kind'] for r in c['residues']]}; флаги {s['flags'] + c['flags']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
