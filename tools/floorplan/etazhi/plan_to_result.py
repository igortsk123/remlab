#!/usr/bin/env python3
"""Переходник Этажей plan.v1 → result.json контракта /try. В РЕПО с 28.11 (T-try-etazhi-0, ADR-0498: /try на путь Этажей); снимки Этажей берут его отсюда
(tools/ops/make_snapshot_sha.py, REPO_MAP → plan_to_result.py в корне снимка). Источник: живой ~/remlab-logs/etazhi-walls/voronka/plan_to_result.py (md5 aac4c688)
+ правка rab10c (router-2, 28.11, вердикт Fable): в LIVING_NEVER_NAME («никогда гостиная») англ. гардероб/кладовая — cloak|dressing|store (Cloakroom, Dressing room,
Storeroom, Store room). Известное ограничение (Fable): подстрока store цепляет и storey («First storey hall» — никогда гостиная). Путей к папкам voronka в коде нет
и не было: только shapely и PIL, соседние модули не импортируются. Тест — tools/floorplan/etazhi/test_plan_to_result_kinds.py (CI, job planner).
[История: правка rab-10 28.11 (тогда — живой файл вне репо, по вердикту Fable; прежний — plan_to_result.py.bak-1128-kg). Что изменено против прежнего:
 1) «кухня-гостиная…» → гостиная (флаг kitchen_zone), «кухня-столовая»/kitchen-diner — гостиная ТОЛЬКО если на уровне нет комнаты с явным именем гостиная/зал/living (иначе кухня); «С/у» → санузел;
 2) запасное правило 26.11 (гостиной нет по имени): гостиную назначаем только среди комнат без узнаваемого имени (Комната N, Room, цифра, студия); спальню, холл, санузел, кухню, столовую — никогда;
    нет ни явной, ни безымянных — гостиной нет (заметка «гостиной нет…» + флаг результата no_living_found, мебель гостиной не ставится).]
T-98/5 · ветка А: plan.v1 (Planwalk, читает нейросеть) → НАШ формат: `result.json` (floorplanResult, contracts/trial.ts; сантиметры, y вниз) и `model-T-0.json` (метры, как у стенда).
  python3 -I plan_to_result.py --plan plan.json --sheet лист.png --out папка [--fit fit.json] [--scale-status not_verified|area|listing] [--title "…"]
Стены plan.v1 (осевые отрезки с толщиной) → полосы как у стенда: 0–260 см (с вырезами проёмов), 0–90 (подоконники под окнами), 210–260 (перемычки над проёмами).
Комнаты — polygon (см); use → kind (balcony → other + флаг outdoor); area (если есть) → areaM2 + флаг area_from_label, контур → areaContourM2.
Проёмы: wall+offset+width → центр c; door/window/passage → door/window/opening; exterior — по wall.kind == 'exterior'.
Привязка к листу из fit.json → panel.sheet {x0,y0,pxPerCm}. Есть `--fit-poisk` (fit-poisk.json шага 1: поиск формы взят, § 19 try-podtyazhka-sten-01, T-20261202-6) — в sheet ещё
`h`: 9 чисел, гомография 3×3 по строкам «см панели → пиксель ИСХОДНОГО листа» (привязка fit, затем найденная гомография); x0/y0/pxPerCm остаются как были — рамка листа на странице.
Нет файла / «не принят» / привязка в нём другая (устарел) — `h` нет, всё побайтно как раньше. Ничего не выдумывает: нет данных → пусто/флаг. Проверка контракта — `check_result` (ручная, по contracts/trial.ts)."""
import argparse
import json
import math
import os
import re

from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union
from shapely import affinity

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
KIND = {'living': 'living', 'bedroom': 'bedroom', 'kitchen': 'kitchen', 'bathroom': 'bathroom', 'hall': 'hall'}
H, SILL, LINTEL = 260.0, 90.0, 210.0


def ring_of(coords, nd=1):
    pts = [[round(x, nd), round(y, nd)] for x, y in coords]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def polys_of(geom):
    if geom.is_empty:
        return []
    gs = list(geom.geoms) if hasattr(geom, 'geoms') else [geom]
    out = []
    for g in gs:
        if g.geom_type != 'Polygon' or g.area < 4.0:
            continue
        outer = ring_of(g.exterior.coords)
        if len(outer) < 3:
            continue
        out.append({'outer': outer, 'holes': [r for r in (ring_of(h.coords) for h in g.interiors) if len(r) >= 3]})
    return out


def thick_cm(w, k):
    """Толщина стены, см: своя; нет — по виду (SPEC plan.v1: exterior 30, interior 12, partition 8)."""
    return float(w['thickness']) * k if w.get('thickness') else {'exterior': 30.0, 'partition': 8.0}.get(w.get('kind'), 12.0)


def wall_axis(w, a, b, k, fasad=None):
    """Ось стены для 3D (А3 «толщина как у нейросети», `tools/scout/trial_walls.py`): отрезок a→b (см), наружная ли, `t` — толщина агента (см; нет — поля нет),
    `tp`/`ok` — толщина по пикселям (`tolshchina.py`, метры → см; поля нет, пока та ступень выключена). Выбор источника и пределы — на стороне читателя.
    `fasad` — толщина фасада (см, `fasad_tolshchina`): стена в фасаде — `t` = она и признак `fa` (читатель берёт её раньше пикселей и листа)."""
    out = {'a': [round(a[0], 1), round(a[1], 1)], 'b': [round(b[0], 1), round(b[1], 1)], 'ext': w.get('kind') == 'exterior'}
    if w.get('thickness'):
        out['t'] = round(float(w['thickness']) * k, 1)
    if w.get('thickness_px') is not None:
        out['tp'] = round(float(w['thickness_px']) * 100.0, 1)
        out['ok'] = bool(w.get('thickness_px_ok'))
    if fasad is not None:
        out['t'], out['fa'] = round(fasad, 1), True
    return out


# Z66 (владелец, директор 18.12): фасадные стены — наружные с окнами — одной толщиной, самой толстой из них. Не трогаем: сторону входа (вся линия входной двери), стены, что граничат
# с балконом/лоджией, внутренние. Пределы наружной стены — = `tools/scout/rules/trial-room.json` telo_sten.ext_min_cm / ext_max_cm (равенство держит тест; в снимок идёт один этот файл).
FASAD_MIN_CM, FASAD_MAX_CM = 20.0, 70.0
FASAD_VYBROS = 1.5              # стена толще медианы окон листа больше чем в столько раз — в максимум не идёт (ошибка чтения), толщину фасада получает как все
FASAD_VHOD_LINIYA_CM = 30.0     # линия входа: наружные стены, лежащие на одной прямой с входной стеной (отступ от прямой не больше этого) …
FASAD_VHOD_UGOL = 5.0           # … и не круче этого угла, град.
FASAD_BALKON_CM = 40.0          # стена граничит с балконом/лоджией, если её отрезок ложится на границу такой комнаты хотя бы на столько
FASAD_BALKON_DOPUSK_CM = 15.0   # … с таким допуском от оси


def _wall_t_cm(w, k):
    """Толщина стены для фасада, см: по пикселям (если ok), иначе агента; нет данных — None."""
    if w.get('thickness_px') is not None and w.get('thickness_px_ok'):
        return float(w['thickness_px']) * 100.0
    return float(w['thickness']) * k if w.get('thickness') else None


def fasad_tolshchina(lv, k):
    """→ ({id стены: толщина фасада, см}, заметка|None). Фасад — наружные стены с окном, кроме линии входной двери (`d_entrance`) и стен у балкона/лоджии.
    Толщина = максимум их толщин (в пределах FASAD_MIN/MAX_CM и не толще FASAD_VYBROS × медиана окон листа). Меньше двух таких стен или нет годной толщины — {}."""
    walls = {w['id']: w for w in lv.get('walls', [])}
    seg = {i: ([c * k for c in w['from']], [c * k for c in w['to']]) for i, w in walls.items()}
    seg = {i: s for i, s in seg.items() if math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]) >= 1.0}
    entr = [i for o in lv.get('openings', []) if o.get('id') == 'd_entrance' and (i := o.get('wall')) in seg]
    outdoor = []
    for r in lv.get('rooms', []):
        if guess_use(r) in ('balcony', 'outdoor') or r.get('ceiling') is False:
            pg = Polygon([[x * k, y * k] for x, y in r['polygon']])
            outdoor.append(pg if pg.is_valid else pg.buffer(0))
    sin_max = math.sin(math.radians(FASAD_VHOD_UGOL))

    def na_linii_vhoda(i):
        a, b = seg[i]
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        for e in entr:
            ea, eb = seg[e]
            EL = math.hypot(eb[0] - ea[0], eb[1] - ea[1])
            ex, ey = (eb[0] - ea[0]) / EL, (eb[1] - ea[1]) / EL
            if abs(ex * (b[1] - a[1]) - ey * (b[0] - a[0])) / L <= sin_max and abs(ex * (my - ea[1]) - ey * (mx - ea[0])) <= FASAD_VHOD_LINIYA_CM:
                return True
        return False

    def u_balkona(i):
        line = LineString(seg[i])
        return any(line.buffer(FASAD_BALKON_DOPUSK_CM).intersection(pg.boundary).length >= FASAD_BALKON_CM for pg in outdoor)

    okna = {}
    for o in lv.get('openings', []):
        if o.get('type') == 'window' and o.get('wall') in seg:
            okna[o['wall']] = okna.get(o['wall'], 0) + 1
    fasad = [i for i in okna if walls[i].get('kind') == 'exterior' and not na_linii_vhoda(i) and not u_balkona(i)]
    if len(fasad) < 2:
        return {}, None
    t = {i: _wall_t_cm(walls[i], k) for i in fasad}
    po_oknam = sorted(t[i] for i in fasad for _ in range(okna[i]) if t[i] is not None and FASAD_MIN_CM <= t[i] <= FASAD_MAX_CM)
    if not po_oknam:
        return {}, None
    n = len(po_oknam)
    med = po_oknam[n // 2] if n % 2 else (po_oknam[n // 2 - 1] + po_oknam[n // 2]) / 2
    mx = max(v for v in po_oknam if v <= FASAD_VYBROS * med)
    was = sorted({round(v) for v in t.values() if v is not None})
    return {i: mx for i in fasad}, f'{lv.get("id", "")}: фасад — {len(fasad)} стен с окнами → {round(mx, 1)} см (были {was})'


# Кухня-гостиная / кухня-столовая / кухня-гостиная-столовая (и en: kitchen-living, kitchen/diner) — это ГОСТИНАЯ с кухонной зоной (её обставляют, как в продукте:
# pipeline.TYPE_KIND kitchen_living → living, lib/trial/room-kind.ts). Проверяется РАНЬШЕ «кухн» → kitchen (иначе кухня-гостиная — кухня, а гостиной назначается чужая комната).
# Простое «Кухня»/«Kitchen» остаётся kitchen. Явное use из плана главнее имени (guess_use).
KITCHEN_LIVING = (r'кухн\w*\W{0,3}(?:и\W+)?(?:гостин|столов)|(?:гостин|столов)\w*\W{0,3}(?:и\W+)?кухн|'
                  r'kitchen\W{0,3}(?:and\W+)?(?:living|diner|dining|lounge)|(?:living|diner|dining)\W{0,3}kitchen')
# «Кухня-столовая»/kitchen-diner без «гостин»/living — гостиная лишь когда явной гостиной (гостиная/зал/living) на уровне нет (convert_level).
LIVING_EXPLICIT = r'living|гостин|зал'
# ЗАПАСНОЕ ПРАВИЛО (гостиной по имени нет): два списка словами, оба — по имени комнаты в нижнем регистре (re.search).
# «НИКОГДА гостиная»: спальня, холл, коридор, прихожая, санузел, кухня (+ столовая, кабинет, кладовая, гардероб — и англ. cloak/cloakroom, dressing room, store/storeroom/store room — и прочие узнаваемые не-жилые). Сильнее списка кандидатов.
LIVING_NEVER_NAME = (r'спальн|bedroom|детск|холл|hall|corridor|коридор|прихож|санузел|с/у|с\.у|ванн|bath|туалет|wc|toilet|душ|shower|кухн|kitchen|'
                     r'столов|dining|diner|кабинет|office|study|кладов|storage|гардероб|wardrobe|closet|pantry|котельн|laundry|постир|тамбур|мастерск|workshop|гараж|garage|лестниц|stair|'
                     r'utility|boiler|техническ|подсобн|сушил|прачеч|cloak|dressing|store')
# «МОЖЕТ стать гостиной» (кандидаты): пустое имя; имя без букв (цифры, «9.8»); код вида «2М-2»; «Комната/Room» (с номером, пояснением, Large room); «жилая комната»;
# «студия/Studio»; «Open area/Open space»; «Unlabelled room…»; «помещение». Имя вне обоих списков («Зона отдыха», «Atrium») кандидатом НЕ бывает.
LIVING_CANDIDATE_NAME = (r'^\W*[\d.,\s()\-]*$|^\W*\d+\W*[а-яa-z]{1,2}\W*\d*\W*$|комнат|room|жил|студи|studio|open\s*(?:area|space)|unlabel|помещени')


def living_candidate(name):
    """Годится ли комната без явной гостиной в кандидаты запасного правила: подходит под LIVING_CANDIDATE_NAME и не под LIVING_NEVER_NAME."""
    n = (name or '').lower()
    return bool(re.search(LIVING_CANDIDATE_NAME, n)) and not re.search(LIVING_NEVER_NAME, n)


NAME_USE = [('outdoor', r'balcon|балкон|лодж|loggia|terrace|террас'), ('living', KITCHEN_LIVING), ('kitchen', r'kitchen|кухн'),
            ('bathroom', r'bath|ванн|санузел|туалет|wc|toilet|shower|душ|с/у|с\.у|постирочн'),
            ('hall', r'corridor|hall|прихож|коридор|entry|передн|^\s*лестница'), ('living', r'living|гостин|зал'), ('bedroom', r'bedroom|спальн|детск')]


def is_diner_combo(name):
    """«кухня-столовая»/kitchen-diner: комбо-имя БЕЗ «гостин»/living."""
    n = (name or '').lower()
    return bool(re.search(KITCHEN_LIVING, n)) and not re.search(r'living|гостин', n)


def guess_use(r):
    """use из плана; нет — по имени комнаты (цифры/номера — other)."""
    if r.get('use') and r['use'] != 'other':
        return r['use']
    for u, rx in NAME_USE:
        if re.search(rx, (r.get('name') or '').lower()):
            return u
    return r.get('use') or 'other'


# Заливка внешнего угла в стыках стен — ОДНА на переходник и на тело стен тура (`tools/scout/trial_walls.py` берёт её отсюда: в снимок идёт один этот файл).
# Без неё полосы с плоским торцом на изломе оставляют выемку (прямой угол) и зубцы (эркер) — T-20261207-30б, владелец TG 4405.
UGOL_JOIN_CM, UGOL_MITRE = 6.0, 3.8     # = `tools/scout/rules/trial-room.json` telo_sten.join_tol_cm / mitre_limit (равенство держит тест)


def corner_fills(segs, ts, tol=UGOL_JOIN_CM, limit=UGOL_MITRE):
    """segs — оси [(a, b)] в см, ts — толщины. В каждом стыке стены по кругу; между соседними (против часовой) с разрывом БОЛЬШЕ 180° —
    четырёхугольник «стык, край полосы первой, пересечение внешних линий, край полосы второй»; пересечение дальше `limit`·t/2 — фаска (треугольник)."""
    ends = [(i, e, tuple(s[e])) for i, s in enumerate(segs) if math.dist(s[0], s[1]) >= 1.0 for e in (0, 1)]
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
    groups = {}
    for n in range(len(ends)):
        groups.setdefault(find(n), []).append(n)
    fills = []
    for members in groups.values():
        if len(members) < 2:
            continue
        v = (sum(ends[n][2][0] for n in members) / len(members), sum(ends[n][2][1] for n in members) / len(members))
        arms = []
        for n in members:
            i, e, p = ends[n]
            q = segs[i][1 - e]
            L = math.hypot(q[0] - p[0], q[1] - p[1])
            if L >= 1.0:
                arms.append((math.atan2(q[1] - p[1], q[0] - p[0]), ((q[0] - p[0]) / L, (q[1] - p[1]) / L), ts[i]))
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


def convert_level(lv, k, pi, notes):
    walls = {w['id']: w for w in lv.get('walls', [])}
    fasad, fasad_note = fasad_tolshchina(lv, k)
    if fasad_note:
        notes.append(fasad_note)
    tc = lambda w: fasad.get(w['id'], thick_cm(w, k))
    wall_geo, axes, segs, ts = [], [], [], []
    for w in walls.values():
        a, b = [c * k for c in w['from']], [c * k for c in w['to']]
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1.0:
            continue
        wall_geo.append(LineString([a, b]).buffer(tc(w) / 2, cap_style=2))
        axes.append(wall_axis(w, a, b, k, fasad.get(w['id'])))
        segs.append((a, b))
        ts.append(tc(w))
    strips = unary_union(wall_geo) if wall_geo else Polygon()
    full = unary_union(wall_geo + corner_fills(segs, ts)) if wall_geo else Polygon()     # сплошная стена — с углами
    ops, op_geo_all, op_geo_win = [], [], []
    for o in lv.get('openings', []):
        w = walls.get(o.get('wall'))
        if not w:
            continue
        a, b = [c * k for c in w['from']], [c * k for c in w['to']]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L < 1.0:
            continue
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        wid, off = float(o['width']) * k, float(o['offset']) * k
        t = off + wid / 2
        c = [round(a[0] + ux * t, 1), round(a[1] + uy * t, 1)]
        kind = {'door': 'door', 'window': 'window'}.get(o.get('type'), 'opening')
        ops.append({'kind': kind, 'c': c, 'widthCm': round(wid, 1), 'exterior': w.get('kind') == 'exterior'})
        th = tc(w)
        rect = box(-wid / 2, -(th / 2 + 2), wid / 2, th / 2 + 2)
        rect = affinity.translate(affinity.rotate(rect, math.degrees(math.atan2(uy, ux)), origin=(0, 0)), c[0], c[1])
        op_geo_all.append(rect)
        if kind == 'window':
            op_geo_win.append(rect)
    holes = unary_union(op_geo_all) if op_geo_all else Polygon()
    bands = [{'z0': 0.0, 'z1': H, 'polys': polys_of(full.difference(holes))}]
    # подоконники и перемычки — из полос БЕЗ заливки углов: это след проёма (`trial_room._footprint`), угол соседней стены его не должен кривить
    if op_geo_win:
        bands.append({'z0': 0.0, 'z1': SILL, 'polys': polys_of(strips.intersection(unary_union(op_geo_win)))})
    if op_geo_all:
        bands.append({'z0': LINTEL, 'z1': H, 'polys': polys_of(strips.intersection(holes))})
    rooms = []
    explicit_living = any(r.get('use') == 'living' or (re.search(LIVING_EXPLICIT, (r.get('name') or '').lower()) and not is_diner_combo(r.get('name')))
                          for r in lv.get('rooms', []))
    for j, r in enumerate(lv.get('rooms', [])):
        pts = [[x * k, y * k] for x, y in r['polygon']]
        if len(pts) < 3:
            continue
        pg = Polygon(pts)
        if not pg.is_valid:
            pg = pg.buffer(0)
            if pg.geom_type != 'Polygon':
                continue
        contour = ring_of(pg.exterior.coords)
        xs, ys = [p[0] for p in contour], [p[1] for p in contour]
        if max(xs) - min(xs) <= 0 or max(ys) - min(ys) <= 0:
            continue
        use = guess_use(r)
        if use == 'living' and r.get('use') in (None, 'other') and is_diner_combo(r.get('name')) and explicit_living:
            use = 'kitchen'                # на листе есть явная гостиная/зал/living — «кухня-столовая» это кухня
        fl = []
        kind = KIND.get(use, 'other')
        if use == 'living' and re.search(KITCHEN_LIVING, (r.get('name') or '').lower()):
            fl.append('kitchen_zone')      # гостиная с кухонной зоной (имя «кухня-гостиная…»)
        if use in ('balcony', 'outdoor') or r.get('ceiling') is False:     # балкон: назначение/имя ИЛИ признак плана room.ceiling=false (БТИ: нейросеть может назвать балкон «7»)
            fl.append('outdoor')
        area_c = round(pg.area / 1e4, 2)
        room = {'id': f'p{pi}-r{j}'[:40], 'name': (r.get('name') or '')[:80], 'kind': kind, 'contour': contour,
                'bbox': {'x': min(xs), 'y': min(ys), 'w': round(max(xs) - min(xs), 1), 'd': round(max(ys) - min(ys), 1)},
                'areaM2': area_c, 'flags': fl}
        if r.get('area'):
            room['areaM2'] = round(float(r['area']) * k * k / 1e4, 2)
            room['areaContourM2'] = area_c
            fl.append('area_from_label')
        if not room['name']:
            fl.insert(0, 'unlabeled')
        rooms.append(room)
    if rooms and not any(r['kind'] == 'living' for r in rooms):
        # правило директора 26.11 с поправками Fable 28.11: гостиной нет по имени → living = самая большая комната из кандидатов (living_candidate: LIVING_CANDIDATE_NAME минус LIVING_NEVER_NAME); иначе гостиной нет
        cand = [r for r in rooms if r['kind'] == 'other' and 'outdoor' not in r['flags'] and living_candidate(r['name'])]
        if not cand:
            notes.append(f'{lv.get("id", pi)}: гостиной нет — явной нет, безымянных комнат нет (спальню/холл/санузел гостиной не назначаем)')
        else:
            big = max(cand, key=lambda r: r['bbox']['w'] * r['bbox']['d'] if False else Polygon(r['contour']).area)
            big['kind'] = 'living'
            big['flags'].append('living_assigned_largest')
            notes.append(f'{lv.get("id", pi)}: living назначена самой большой жилой комнатой «{big["name"]}» ({big["areaM2"]} м²)')
    return {'id': f'p{pi}', 'title': lv.get('name') or lv.get('id') or f'Plan {pi + 1}', 'rooms': rooms, 'walls': bands, 'openings': ops,
            'wallAxes': axes}


def _mul3(A, B):
    return [[sum(A[i][t] * B[t][j] for t in range(3)) for j in range(3)] for i in range(3)]


def sheet_h(fit, poisk):
    """fit.json + fit-poisk.json → гомография «см панели → пиксель исходного листа» (9 чисел по строкам, h[8] = 1) или None.
    Привязка fit.json считана в см (как `kadr_proverki.narisovat`: единицы плана × UNIT → см → `to_px`), значит см панели идут в неё как есть, без делителя.
    Порядок как `tolshchina.to_px_fn`: см панели → поворот вокруг rot_center_cm → отражение по y → × масштаб + сдвиг (аффинная часть M); затем найденная
    поиском формы гомография Hp (система плана по привязке → пиксель листа, `vypryamlenie.poisk_formy`): h = Hp · M. None: нет fit/poisk, poisk не принят или посчитан на другой
    привязке (масштаб, сдвиг, поворот, отражение не совпали — файл устарел), гомография не 3×3 из конечных чисел, у нормирующей строки нет знаменателя."""
    try:
        if not (isinstance(fit, dict) and isinstance(poisk, dict)) or poisk.get('found') == 'ne_prinyat' or not poisk.get('gomografiya'):
            return None
        for key in ('scale_px_per_unit_cm', 'shift_px', 'rot_deg', 'rot_center_cm', 'flipy'):
            if poisk.get(key) != fit.get(key):
                return None
        Hp = [[float(v) for v in row] for row in poisk['gomografiya']]
        if len(Hp) != 3 or any(len(row) != 3 for row in Hp) or not all(math.isfinite(v) for row in Hp for v in row):
            return None
        sc = float(fit['scale_px_per_unit_cm'])
        tx, ty = (float(v) for v in fit['shift_px'])
        M = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        rot, rc = fit.get('rot_deg') or 0.0, fit.get('rot_center_cm')
        if rot and rc:
            a = math.radians(float(rot))
            ca, sa = math.cos(a), math.sin(a)
            cx, cy = float(rc[0]), float(rc[1])
            M = _mul3([[ca, -sa, cx - ca * cx + sa * cy], [sa, ca, cy - sa * cx - ca * cy], [0.0, 0.0, 1.0]], M)
        if fit.get('flipy'):
            M = _mul3([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, 1.0]], M)
        M = _mul3([[sc, 0.0, tx], [0.0, sc, ty], [0.0, 0.0, 1.0]], M)
        Ht = _mul3(Hp, M)
        d = Ht[2][2]
        if not math.isfinite(d) or abs(d) < 1e-9:
            return None
        out = [Ht[i][j] / d for i in range(3) for j in range(3)]
        return [float('%.9g' % v) for v in out] if all(math.isfinite(v) for v in out) else None
    except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError):
        return None


def to_model(panel):
    """result-панель (см) → model-T-0 (метры): bands, floors, openings, rooms."""
    m = lambda p: [round(p[0] / 100, 4), round(p[1] / 100, 4)]
    return {'plan': 'T', 'panel': panel['id'], 'ppm': None, 'bbox_px': None,
            'bands': [{'z0': b['z0'] / 100, 'z1': b['z1'] / 100, 'polys': [{'outer': [m(p) for p in q['outer']], 'holes': [[m(p) for p in h] for h in q['holes']]} for q in b['polys']]} for b in panel['walls']],
            'floors': [{'outer': [m(p) for p in r['contour']], 'holes': [], 'room': i + 1} for i, r in enumerate(panel['rooms'])],
            'openings': [{'kind': o['kind'], 'c': m(o['c']), 'width_m': round(o['widthCm'] / 100, 3), 'glaze': 0.01 if o['kind'] == 'window' else 0.0, 'exterior': o['exterior']} for o in panel['openings']],
            'rooms': [{'id': i + 1, 'names': [r['name']] if r['name'] else [], 'area_m2': r['areaM2']} for i, r in enumerate(panel['rooms'])]}


def check_result(res):
    """Ручная проверка по contracts/trial.ts (zod нет под рукой): → список нарушений (пусто — годен)."""
    bad = []
    if res.get('version') != 1 or res.get('units') != 'cm':
        bad.append('version/units')
    if not (1 <= len(res['panels']) <= 6):
        bad.append('panels 1..6')
    for p in res['panels']:
        for r in p['rooms']:
            c = r['contour']
            if not (3 <= len(c) <= 4000):
                bad.append(f'{r["id"]}: контур')
            xs, ys = [q[0] for q in c], [q[1] for q in c]
            b = r['bbox']
            if not (abs(min(xs) - b['x']) < 1 and abs(min(ys) - b['y']) < 1 and abs(max(xs) - (b['x'] + b['w'])) < 1 and abs(max(ys) - (b['y'] + b['d'])) < 1):
                bad.append(f'{r["id"]}: bbox не проекция контура')
            if r['kind'] not in ('living', 'bedroom', 'kitchen', 'bathroom', 'hall', 'other'):
                bad.append(f'{r["id"]}: kind')
        for w in p['walls']:
            for q in w['polys']:
                if len(q['outer']) < 3:
                    bad.append('стена: контур <3')
        for o in p['openings']:
            if o['kind'] not in ('door', 'window', 'opening') or o['widthCm'] <= 0:
                bad.append('проём')
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plan', required=True)
    ap.add_argument('--sheet', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--fit')
    ap.add_argument('--fit-poisk')
    ap.add_argument('--scale-status', default='not_verified')
    a = ap.parse_args()
    from PIL import Image
    plan = json.load(open(a.plan, encoding='utf-8'))
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    im = Image.open(a.sheet)
    mime = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp'}.get(im.format, 'image/png')
    notes = []
    panels = [convert_level(lv, k, i, notes) for i, lv in enumerate(plan['levels'][:6])]
    if a.fit:
        f = json.load(open(a.fit))
        hh = None
        if a.fit_poisk and os.path.isfile(a.fit_poisk):
            try:
                hh = sheet_h(f, json.load(open(a.fit_poisk, encoding='utf-8')))
            except (OSError, ValueError):
                hh = None
        for p in panels:
            p['sheet'] = {'x0': f['shift_px'][0], 'y0': f['shift_px'][1], 'pxPerCm': f['scale_px_per_unit_cm'], **({'h': hh} if hh else {})}
    res = {'version': 1, 'units': 'cm', 'source': {'mime': mime, 'pages': 1, 'usedPages': 1, 'imageW': im.size[0], 'imageH': im.size[1]},
           'scale': {'status': a.scale_status, 'ppm': None, 'inliers': 0, 'n': 0}, 'panels': panels,
           'flags': ['neural_plan_v1'] + (['no_living_found'] if any('гостиной нет' in n for n in notes) else []), 'timings': {}, 'costUsd': 0.0}
    bad = check_result(res)
    os.makedirs(a.out, exist_ok=True)
    json.dump(res, open(f'{a.out}/result.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    for p in panels:
        json.dump(to_model(p), open(f'{a.out}/model-T-{p["id"][1:]}.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    print(json.dumps({'panels': len(panels), 'rooms': sum(len(p['rooms']) for p in panels), 'проёмов': sum(len(p['openings']) for p in panels),
                      'полос_стен': [len(p['walls']) for p in panels], 'нарушения_контракта': bad, 'назначения': notes}, ensure_ascii=False))


if __name__ == '__main__':
    main()
