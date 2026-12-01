"""Толщина стен «как у нейросети» для комнаты /try (А3 плана `try-kosye-steny-3d-01`, ответ советника 128; правило `R-TRY-TOLSHCHINA-STEN`).

Вход — оси стен панели результата (`panel['wallAxes']`, их кладёт `tools/floorplan/etazhi/plan_to_result.py`: отрезок a→b, наружная ли, толщина агента `t`,
толщина по пикселям `tp`/`ok`, все — см) и осевой контур комнаты листа. Выход — ВНУТРЕННИЙ контур комнаты (грани стен со стороны комнаты) и толщина
стены у каждого ребра. Ничего не пишет на диск, лист и осевые данные не меняет (осевой `contour`/`bbox` остаются — на них наложение на лист и площади).

Толщина каждой стены — ОДНОЙ функцией, по порядку (ответы 128 п. 5, 133):
  1. `pixel`   — своя `tp`, если `ok` (по пикселям листа, `tolshchina.py`; ПРЕДЕЛАМИ не режем: проверка там);
  2. `lista`  — толщина листа по виду стены (`tolshchina.tolshchina_lista`: медиана `ok`-стен вида, если их хватает и разброс мал);
  3. `agent`  — `t` нейросети, если в пределах (наружная 0,20–0,70 м, внутренняя 0,06–0,45 м);
  4. `typical` — типовая `area_flag.values_for` (0,40/0,15; лист без своих наружных — 0,35/0,06) и пометка «толщина условная».

Тело стен = объединение отрезков, каждый расширен на свою толщину плоскими концами (`LineString.buffer(t/2, cap_style=flat)`), плюс заливка внешнего угла
в каждом стыке (острая — по биссектрисе, но не дальше `mitre_limit`·t/2 от стыка: острее ~30° угол срезается фаской, шипа нет). Внутренняя грань комнаты =
осевой полигон минус тело, самая большая часть. Концы стен не сошлись (не лежат на другой стене) — запасной способ: полосы в полтолщины на рёбрах
(`area_flag._net`), причина в `note`; это не отказ тура."""
from __future__ import annotations

import importlib.util
import math
import os

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

HERE = os.path.dirname(os.path.abspath(__file__))
_MODS: dict = {}
PIXEL, LISTA, AGENT, TYPICAL = 'pixel', 'lista', 'agent', 'typical'
BUFFER_QUAD = 2          # shapely: cap_style/join_style «плоский»/«острый» (mitre) = 2


def _mod(name: str, *rel: str):
    """Соседний модуль `tools/floorplan/...` по пути файла (как `trial_room._okno`): общих пакетов у scout и floorplan нет."""
    if name not in _MODS:
        sp = importlib.util.spec_from_file_location(name, os.path.join(HERE, '..', 'floorplan', *rel))
        m = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(m)
        _MODS[name] = m
    return _MODS[name]


def thickness_each(axes: list, wcfg: dict) -> tuple[list, bool]:
    """→ ([(толщина, см, источник)] по осям стен, лист «условный»?). Порядок источников — в шапке модуля."""
    af, ts = _mod('area_flag', 'area_flag.py'), _mod('tolshchina', 'etazhi', 'tolshchina.py')
    plan_walls = []
    for w in axes:
        d = {'kind': 'exterior' if w.get('ext') else 'interior'}
        if w.get('t'):
            d['thickness'] = float(w['t']) / 100.0
        if w.get('ok') and w.get('tp') is not None:
            d['thickness_px'], d['thickness_px_ok'] = float(w['tp']) / 100.0, True
        plan_walls.append(d)
    plan = {'levels': [{'walls': plan_walls}]}
    lista = ts.tolshchina_lista(plan, ts.load_cfg())
    t_ext, t_int, cond = af.values_for(plan)
    out = []
    for w in axes:
        ext = bool(w.get('ext'))
        lo, hi = (wcfg['ext_min_cm'], wcfg['ext_max_cm']) if ext else (wcfg['int_min_cm'], wcfg['int_max_cm'])
        agent = float(w.get('t') or 0)
        lst = lista.get('exterior' if ext else 'interior')
        if w.get('ok') and w.get('tp') is not None:
            out.append((float(w['tp']), PIXEL))
        elif lst:
            out.append((float(lst) * 100.0, LISTA))
        elif lo <= agent <= hi:
            out.append((agent, AGENT))
        else:
            out.append(((t_ext if ext else t_int) * 100.0, TYPICAL))
    return out, bool(cond)


def _seg(w: dict) -> LineString:
    return LineString([tuple(w['a']), tuple(w['b'])])


def _length(w: dict) -> float:
    return math.hypot(w['b'][0] - w['a'][0], w['b'][1] - w['a'][1])


def _corner_fills(axes: list, ts: list, wcfg: dict) -> list:
    """Заливка внешнего угла в стыках стен: в каждом стыке стены по кругу, между соседними (против часовой) с разрывом БОЛЬШЕ 180° —
    четырёхугольник «стык, край полосы первой, пересечение внешних линий, край полосы второй»; пересечение дальше `mitre_limit`·t/2 — фаска (треугольник)."""
    tol, limit = float(wcfg['join_tol_cm']), float(wcfg['mitre_limit'])
    ends = [(i, k, tuple(axes[i][k])) for i in range(len(axes)) for k in ('a', 'b') if _length(axes[i]) >= 1.0]
    parent = list(range(len(ends)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i in range(len(ends)):
        for j in range(i + 1, len(ends)):
            if ends[i][0] != ends[j][0] and math.dist(ends[i][2], ends[j][2]) <= tol:
                parent[find(i)] = find(j)
    groups: dict = {}
    for n in range(len(ends)):
        groups.setdefault(find(n), []).append(n)
    fills = []
    for members in groups.values():
        if len(members) < 2:
            continue
        v = (sum(ends[n][2][0] for n in members) / len(members), sum(ends[n][2][1] for n in members) / len(members))
        arms = []
        for n in members:
            i, k, p = ends[n]
            q = axes[i]['b' if k == 'a' else 'a']
            L = math.hypot(q[0] - p[0], q[1] - p[1])
            if L >= 1.0:
                arms.append((math.atan2(q[1] - p[1], q[0] - p[0]), ((q[0] - p[0]) / L, (q[1] - p[1]) / L), ts[i][0]))
        if len(arms) < 2:
            continue
        arms.sort()
        for m, (ang, u, t) in enumerate(arms):
            ang2, u2, t2 = arms[(m + 1) % len(arms)]
            gap = (ang2 - ang) % (2 * math.pi)
            if gap <= math.pi + 1e-3:
                continue
            pi_ = (v[0] - u[1] * t / 2, v[1] + u[0] * t / 2)          # левая сторона первой (обращена в разрыв)
            pj_ = (v[0] + u2[1] * t2 / 2, v[1] - u2[0] * t2 / 2)      # правая сторона второй
            cr = u[0] * u2[1] - u[1] * u2[0]
            poly = [v, pi_, pj_]
            if abs(cr) > 1e-6:
                s = ((pj_[0] - pi_[0]) * u2[1] - (pj_[1] - pi_[1]) * u2[0]) / cr
                a = (pi_[0] + s * u[0], pi_[1] + s * u[1])
                if math.dist(a, v) <= limit * max(t, t2) / 2:
                    poly = [v, pi_, a, pj_]
            g = Polygon(poly)
            fills.append(g if g.is_valid else g.buffer(0))
    return fills


class WallBody:
    """Тело стен панели: толщины, объединение полос, не сошедшиеся концы. Считается один раз на панель."""

    def __init__(self, axes: list, wcfg: dict):
        self.axes = [w for w in axes if _length(w) >= 1.0]
        self.wcfg = wcfg
        self.ts, self.cond = thickness_each(self.axes, wcfg)
        bands = [_seg(w).buffer(self.ts[i][0] / 2, cap_style=BUFFER_QUAD, join_style=BUFFER_QUAD, mitre_limit=float(wcfg['mitre_limit']))
                 for i, w in enumerate(self.axes)]
        self.body = unary_union(bands + _corner_fills(self.axes, self.ts, wcfg)) if bands else Polygon()
        self.loose = self._loose_ends()

    def _loose_ends(self) -> set:
        """Концы, не лежащие ни на конце, ни на теле другой стены (± t/2 + допуск) — «стены на листе не сходятся»."""
        tol = float(self.wcfg['join_tol_cm'])
        out = set()
        for i, w in enumerate(self.axes):
            for k in ('a', 'b'):
                p = Point(w[k])
                if not any(j != i and _seg(o).distance(p) <= self.ts[j][0] / 2 + tol for j, o in enumerate(self.axes)):
                    out.add((i, k))
        return out

    def on_boundary(self, ring: Polygon) -> list:
        """Номера стен, лежащих на границе комнаты: не меньше половины длины — в полосе t/2 + допуск от её контура."""
        tol = float(self.wcfg['join_tol_cm'])
        edge = ring.exterior
        return [i for i, w in enumerate(self.axes)
                if _seg(w).intersection(edge.buffer(self.ts[i][0] / 2 + tol)).length >= 0.5 * _length(w)]


def _strips_inner(poly: Polygon, wb: WallBody, idx: list) -> Polygon:
    """Запасной способ (= `area_flag._net`): полосы в полтолщины на рёбрах контура со стороны комнаты, стена «лежит на ребре» — оба конца ближе 5 см к его прямой."""
    pts = list(poly.exterior.coords)[:-1]
    ccw = poly.exterior.is_ccw
    strips = []
    for n in range(len(pts)):
        a, b = pts[n], pts[(n + 1) % len(pts)]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < 1e-6:
            continue
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        nx, ny = (-uy, ux) if ccw else (uy, -ux)
        for i in idx:
            w = wb.axes[i]
            dp = abs((w['a'][0] - a[0]) * (-uy) + (w['a'][1] - a[1]) * ux)
            dq = abs((w['b'][0] - a[0]) * (-uy) + (w['b'][1] - a[1]) * ux)
            if dp > 5.0 or dq > 5.0:
                continue
            s1, s2 = sorted(((w['a'][0] - a[0]) * ux + (w['a'][1] - a[1]) * uy, (w['b'][0] - a[0]) * ux + (w['b'][1] - a[1]) * uy))
            s1, s2 = max(0.0, s1), min(L, s2)
            if s2 - s1 >= 1.0:
                h = wb.ts[i][0] / 2.0
                p, q = (a[0] + ux * s1, a[1] + uy * s1), (a[0] + ux * s2, a[1] + uy * s2)
                strips.append(Polygon([p, q, (q[0] + nx * h, q[1] + ny * h), (p[0] + nx * h, p[1] + ny * h)]))
    return poly.difference(unary_union(strips)) if strips else poly


def _largest(g) -> Polygon | None:
    if g.is_empty:
        return None
    if g.geom_type == 'Polygon':
        return g
    parts = [x for x in getattr(g, 'geoms', []) if x.geom_type == 'Polygon']
    return max(parts, key=lambda x: x.area) if parts else None


def clean_floor(inner: Polygon, wcfg: dict) -> Polygon | None:
    """Пол комнаты = внутренний контур без «клиньев»: части уже `floor_sliver_cm` (открытие плоскими углами — острые вершины не срезаются сверх меры)
    и куски меньше `floor_piece_min_cm2` выбрасываются; остаётся самый большой кусок. Общее правило для всех комнат с телом стен (не заплатка на один план)."""
    s = float(wcfg.get('floor_sliver_cm', 2.0)) / 2.0
    opened = inner.buffer(-s, join_style=BUFFER_QUAD).buffer(s, join_style=BUFFER_QUAD)
    parts = [p for p in getattr(opened, 'geoms', [opened]) if p.geom_type == 'Polygon' and p.area >= float(wcfg.get('floor_piece_min_cm2', 100.0))]
    return max(parts, key=lambda p: p.area) if parts else None


def floor_defects(inner: list, axis: list, wcfg: dict) -> dict:
    """Автопроверка пола (мерка и тест): сколько в `inner` (внутренний контур, список вершин) кусков вне осевого контура `axis` и обрезков уже `floor_sliver_cm`
    / площадью меньше `floor_piece_min_cm2`. Должно быть 0 и 0. Допуск 1 см² — шум округления вершин (контур хранится с 0,1 см)."""
    poly, ring = Polygon(inner).buffer(0), Polygon(axis).buffer(0)
    out = poly.difference(ring.buffer(0.1, join_style=BUFFER_QUAD))
    s = float(wcfg.get('floor_sliver_cm', 2.0)) / 2.0
    thin = poly.difference(poly.buffer(-s, join_style=BUFFER_QUAD).buffer(s, join_style=BUFFER_QUAD))
    def n(g, lim):
        return sum(1 for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon' and p.area >= lim)
    return {'outside': n(out, 1.0), 'thin': n(thin, 1.0), 'small': sum(1 for p in getattr(poly, 'geoms', [poly]) if p.geom_type == 'Polygon' and p.area < float(wcfg.get('floor_piece_min_cm2', 100.0)))}


def inner_contour(axes: list, contour: list, wcfg: dict, cache: dict | None = None) -> dict | None:
    """Внутренний контур комнаты по стенам панели. `cache` — словарь на панель (тело считается один раз). None — стен нет или результат негоден (комната как была).
    → {'contour': [[x, y]…] (см листа, как у осевого), 'mode': 'body'|'strips', 'cond': толщина условная?, 'src': {источник: стен}, 'axes': [(a, b, t_см)] стен комнаты,
       'axis_m2', 'inner_m2', 'note': строка про запасной способ или None}."""
    if not axes:
        return None
    hit = (cache or {}).get(id(axes))
    if hit is not None and hit[0] is axes:
        wb = hit[1]
    else:
        wb = WallBody(axes, wcfg)
        if cache is not None:
            cache[id(axes)] = (axes, wb)
    if not wb.axes:
        return None
    ring = Polygon(contour).buffer(0)
    ring = _largest(ring)
    if ring is None or ring.area < 1.0:
        return None
    idx = wb.on_boundary(ring)
    if not idx:
        return None
    loose = sorted((i, k) for (i, k) in wb.loose if i in idx)
    if loose:
        mode = 'strips'
        inner = _largest(_strips_inner(ring, wb, idx))
        note = f"стены на листе не сходятся: {len(loose)} из {2 * len(idx)} концов — толщина показана приближённо (запасной способ)"
    else:
        mode, note = 'body', None
        inner = _largest(ring.difference(wb.body))
    inner = clean_floor(inner, wcfg) if inner is not None else None
    if inner is None or inner.area < float(wcfg['inner_min_share']) * ring.area:
        return None
    src: dict = {}
    for i in idx:
        src[wb.ts[i][1]] = src.get(wb.ts[i][1], 0) + 1
    ordered = inner.exterior.coords if inner.exterior.is_ccw else list(inner.exterior.coords)[::-1]
    return {'contour': [[round(x, 1), round(y, 1)] for x, y in list(ordered)[:-1]], 'mode': mode,
            'cond': wb.cond or TYPICAL in src, 'src': src, 'note': note,
            'axes': [(tuple(wb.axes[i]['a']), tuple(wb.axes[i]['b']), round(wb.ts[i][0], 1)) for i in idx],
            'axis_m2': round(ring.area / 1e4, 3), 'inner_m2': round(inner.area / 1e4, 3)}


def edge_thickness(ring: list, axes_frame: list, near_cm: float = 12.0) -> list:
    """Толщина стены у каждого ребра `ring` (вершины от кадра комнаты), см: ближайшая параллельная ребру ось в пределах t/2 + `near_cm` от его середины; нет — 0."""
    out = []
    for n in range(len(ring)):
        a, b = ring[n], ring[(n + 1) % len(ring)]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < 1e-6:
            out.append(0.0)
            continue
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        best = None
        for p, q, t in axes_frame:
            Lw = math.hypot(q[0] - p[0], q[1] - p[1])
            if Lw < 1.0 or abs(((b[0] - a[0]) * (q[0] - p[0]) + (b[1] - a[1]) * (q[1] - p[1])) / (L * Lw)) < 0.9:
                continue
            d = LineString([p, q]).distance(Point(mid))
            if d <= t / 2 + near_cm and (best is None or d < best[0]):
                best = (d, t)
        out.append(round(best[1], 1) if best else 0.0)
    return out
