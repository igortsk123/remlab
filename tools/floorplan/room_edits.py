"""Правки комнат агента поверх прочитанного плана (план trial-room-edit-01, Е3; T-20261110-36; таблица `db/init/028-trial-room-edits.sql`).

Канон — `result` задания (как прочитано); правки живут отдельно (сервер отдаёт их в claim пересборки: `edits`) и накладываются на
КОПИЮ перед каждой сборкой — «Обустроить», текст агента (перечитывание плана) и сама правка. Так правка переживает перечитывание
плана, а отмена правки (вернули размер как прочитано) — просто её отсутствие.

Комната правки — по (панель, id прочитанного плана); не нашлась (перечитывание сменило id) — ближайшая в той же панели по центру охвата
в долях охвата панели (`anchor`, как считает сервер `lib/trial/repo-room-edit.ts:roomNow`), не дальше `ANCHOR_MAX`.

Что делает правка с комнатой копии:
  * имя и вид — как у правки (вид по имени считает сервер, `lib/trial/room-kind.ts`); `user_name` — имя сменил агент;
  * ширина × длина (`w_cm`×`d_cm` — охват контура по осям листа): контур масштабируется от центра охвата (sx = W/w, sy = D/d), площадь
    для показа — W × D до сотых (S3 плана try-redaktor-plana-01; окно правки страницы считает так же); исходные охват и контур — в `plan` (2D-план тура и привязка проёмов — по ним: `trial_room.openings_of`, `trial_bundle`),
    `edited` = {w, d}, флаг `user_dims` — размер дал человек: проверка размера снята, фото можно (`trial_bundle.size_check/photo_ok`);
  * без размеров, но с `dimsOk` (галочка «размеры верны» при «Подтвердить планировку», T-20261111-16) — только флаг `user_dims`.
  * контур (`contour`, S4: тяга общей стены, правка сторон НЕпрямоугольной комнаты) — главнее габаритов: охват и площадь считает сервер по нему
    (`area_m2`), прежний — в `moved_from` (`plan` у такой комнаты нет); полосы стен панели и стены 3D идут за контуром (`follow_point`).
Проёмы панели: размер — привязка по исходным контурам, центр проёма своей комнаты переносится тем же масштабом; контур — проём, что стоял на тянутой
стене, переезжает с ней (его новое место присылает страница правкой проёма и проверяет сервер, `lib/trial/repo-opening-edit.ts`).
Будущие правки проёмов (окно/дверь руками, часть 3) — своя таблица и свой шаг поверх этого, комнаты их не касаются.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

RECT_TOL = float(json.loads((Path(__file__).resolve().parent.parent / 'scout' / 'rules' / 'plan-editor.json').read_text(encoding='utf-8'))['rect_tol'])
USER_DIMS = 'user_dims'                      # = tools/scout/trial_bundle.USER_DIMS
ANCHOR_MAX = 0.12                            # доля охвата панели: дальше — правку не к чему приложить (комнаты нет)
KINDS = ('living', 'bedroom', 'kitchen', 'bathroom', 'hall', 'other')


def _union(rooms: list) -> tuple[float, float, float, float]:
    bs = [r['bbox'] for r in rooms if r.get('bbox')]
    x0, y0 = min(b['x'] for b in bs), min(b['y'] for b in bs)
    sx = max(b['x'] + b['w'] for b in bs) - x0 or 1.0
    sy = max(b['y'] + b['d'] for b in bs) - y0 or 1.0
    return x0, y0, sx, sy


def anchor_of(panel: dict, room: dict) -> tuple[float, float]:
    """Центр охвата комнаты в долях охвата комнат панели (как `roomNow` сервера)."""
    x0, y0, sx, sy = _union(panel.get('rooms') or [])
    b = room['bbox']
    return (b['x'] + b['w'] / 2 - x0) / sx, (b['y'] + b['d'] / 2 - y0) / sy


def find(result: dict, edit: dict, taken: set, strict: bool = False) -> tuple[dict, dict] | None:
    """→ (панель, комната) правки или None. `strict` («перечитать планировку», T-20261111-02) — только точный id плана: правку туда
    уже перевела однозначная пара комнат (`translate`), ближайший центр мог бы положить её на чужую комнату."""
    pan = next((p for p in result.get('panels') or [] if p.get('id') == edit.get('panel')), None)
    if pan is None:
        return None
    rooms = [r for r in pan.get('rooms') or [] if r.get('bbox') and id(r) not in taken]
    hit = next((r for r in rooms if str(r.get('id')) == str(edit.get('srcId'))), None)
    if hit is not None or strict:
        return (pan, hit) if hit is not None else None
    a = edit.get('anchor') or {}
    try:
        ax, ay = float(a['x']), float(a['y'])
    except (KeyError, TypeError, ValueError):
        return None
    best = None
    for r in rooms:
        cx, cy = anchor_of(pan, r)
        d = ((cx - ax) ** 2 + (cy - ay) ** 2) ** 0.5
        if d <= ANCHOR_MAX and (best is None or d < best[0]):
            best = (d, r)
    return (pan, best[1]) if best else None


def poly_area_cm2(contour: list) -> float:
    """Площадь многоугольника, см² (формула Гаусса, без знака) — как `lib/trial/room-contour.ts:polyAreaCm2`."""
    pts = [(float(p[0]), float(p[1])) for p in contour or []]
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2 if len(pts) >= 3 else 0.0


def area_m2(contour: list, w: float, d: float) -> float:
    """Площадь комнаты для показа, м² до сотых — ОДНА формула (S4): прямоугольник (площадь контура = площади ЕГО охвата в пределах `rect_tol`,
    или контура нет) — Ш × Д, как S3; иначе — по контуру. Форма — свойство самого контура, а не заявленных `w`, `d` (в целых данных охват контура
    и есть `w` × `d`). Та же в `lib/trial/room-contour.ts:contourAreaM2` и на странице (`trAreaOf`)."""
    poly = poly_area_cm2(contour)
    if poly > 0:
        b = _bbox_of(contour)
        box = b['w'] * b['d']
        if abs(poly - box) > RECT_TOL * box:
            return round(poly / 1e4, 2)
    return round(float(w) * float(d) / 1e4, 2)


def _bbox_of(contour: list) -> dict:
    xs, ys = [float(p[0]) for p in contour], [float(p[1]) for p in contour]
    x, y = min(xs), min(ys)
    return {'x': round(x, 1), 'y': round(y, 1), 'w': round(max(xs) - x, 1), 'd': round(max(ys) - y, 1)}


def _contoured(room: dict, contour: list) -> None:
    """Правка с контуром (S4, тяга стены): комната получает контур как есть — охват и площадь по нему. `plan` (исходный контур для привязки
    проёмов масштабом правки размера) НЕ ставим: проёмы и стены панели переезжают вместе с контуром (`follow_walls`), поэтому публикация и
    привязка (`trial_room.openings_of`) идут по новому контуру. Прежний контур — `moved_from` (3D: `plan_edits.walls_from_result`)."""
    new = _bbox_of(contour)
    room['moved_from'] = {'bbox': dict(room['bbox']), 'contour': [list(p) for p in room.get('contour') or []]}
    room['contour'] = [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in contour]
    room['bbox'] = new
    room['areaM2'] = area_m2(room['contour'], new['w'], new['d'])
    room['areaContourM2'] = round(poly_area_cm2(room['contour']) / 1e4, 2)
    room['edited'] = {'w': int(round(new['w'])), 'd': int(round(new['d']))}
    if USER_DIMS not in (room.get('flags') or []):
        room['flags'] = list(room.get('flags') or []) + [USER_DIMS]


def _scaled(room: dict, w: float, d: float) -> None:
    b = room['bbox']
    sx, sy = float(w) / float(b['w']), float(d) / float(b['d'])
    cx, cy = b['x'] + b['w'] / 2, b['y'] + b['d'] / 2
    room['plan'] = {'bbox': dict(b), 'contour': [list(p) for p in room.get('contour') or []], 'sx': sx, 'sy': sy, 'cx': cx, 'cy': cy}
    room['contour'] = [[round(cx + (p[0] - cx) * sx, 1), round(cy + (p[1] - cy) * sy, 1)] for p in room.get('contour') or []]
    room['bbox'] = {'x': round(cx - w / 2, 1), 'y': round(cy - d / 2, 1), 'w': float(w), 'd': float(d)}
    # S3 (план try-redaktor-plana-01, владелец TG 2366): площадь правленой комнаты = ширина × длина, до сотых — то, что человек ввёл
    # (3,8 × 5,52 = 20,98). Прежде (T-20261112-28) — показанная площадь × sx·sy: у непрямоугольной комнаты или с подписью листа
    # выходило 18,3 вместо 20,98. Страница (окно правки, фаза 2 rab-14) считает так же. Площадь контура (`areaContourM2`) тянется
    # масштабом — сверка с подписью (`area_label_off`, «форма приблизительная») остаётся в силе
    # S4: площадь одна — `area_m2` (прямоугольник = Ш × Д как в S3, иначе по контуру: у Г-образной кухни окно и план показывают одно число)
    room['areaM2'] = area_m2(room['contour'], w, d)
    if room.get('areaContourM2'):
        room['areaContourM2'] = round(float(room['areaContourM2']) * sx * sy, 2)
    room['edited'] = {'w': int(w), 'd': int(d)}
    if USER_DIMS not in (room.get('flags') or []):
        room['flags'] = list(room.get('flags') or []) + [USER_DIMS]


def apply(result: dict, edits: list | None, strict: bool = False) -> tuple[dict, list]:
    """Копия результата с правками → (результат, [(правка, панель, id комнаты плана)] — приложенные). Неприложимая правка
    (комнаты нет) — пропуск: страница её не покажет как правленую, остальные идут. `strict` — см. `find`."""
    res = copy.deepcopy(result)
    hits, taken = [], set()
    for e in edits or []:                        # сперва все комнаты по НЕТРОНУТЫМ охватам (центр в долях панели — как у сервера)
        got = find(res, e, taken, strict)
        if got is not None:
            taken.add(id(got[1]))
            hits.append((e, *got))
    done = []
    for e, pan, room in hits:
        name = str(e.get('name') or '').strip()
        if name and name != str(room.get('name') or ''):
            room['name'] = name[:60]
            room['user_name'] = True
        if e.get('kind') in KINDS:
            room['kind'] = e['kind']
        w, d = e.get('wCm'), e.get('dCm')
        ct = e.get('contour')
        if (isinstance(ct, list) and len(ct) >= 3 and room['bbox']['w'] > 0 and room['bbox']['d'] > 0
                and all(isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p) for p in ct)):
            _contoured(room, ct)                 # контур правки (S4) главнее габаритов: охват и площадь — по нему
        elif isinstance(w, (int, float)) and isinstance(d, (int, float)) and w > 0 and d > 0 and room['bbox']['w'] > 0 and room['bbox']['d'] > 0:
            _scaled(room, float(w), float(d))
        elif e.get('dimsOk') is True and USER_DIMS not in (room.get('flags') or []):
            # «размеры верны» в окне «Подтвердить планировку» (T-20261111-16): размер как прочитан, но его подтвердил человек —
            # то же доверие, что у правки размера (проверка снята, фото можно); геометрия, площадь и подпись не меняются
            room['flags'] = list(room.get('flags') or []) + [USER_DIMS]
        done.append((e, pan['id'], str(room['id'])))
    for pan in res.get('panels') or []:
        pairs = [(r['moved_from']['contour'], r['contour']) for r in pan.get('rooms') or []
                 if r.get('moved_from') and len(r['moved_from']['contour']) == len(r.get('contour') or [])]
        if pairs and pan.get('walls'):
            pan['walls'] = follow_walls(pan['walls'], pairs)
    return res, done


# Стены панели (`walls` — полосы-многоугольники, см) и всё, что лежит у сдвинутой стены, едут за контуром комнаты (S4, тяга стены).
VERTEX_CM = 25.0          # точка в этом радиусе от вершины прежнего контура — переезжает на столько же, на сколько вершина
EDGE_CM = 35.0            # точка у ребра прежнего контура (полуширина самой толстой стены 15 см + запас) — едет за ребром


def follow_point(p, pairs: list) -> list:
    """Куда переедет точка `p` (см), когда контуры комнат изменились: `pairs` = [(прежний контур, новый)] с тем же числом вершин. Ближайшее
    из: вершина (сдвиг как у вершины) или ребро (доля вдоль ребра и отступ от него сохраняются на новом ребре); дальше допусков — на месте.
    Одно правило для полос стен, проёмов и 3D (`plan_edits`) — без id и списков."""
    best = None                                   # (расстояние, новая точка) — у ребра
    bv = None                                     # то же — у вершины: у угла вершина главнее ребра (угол едет целиком)
    for old, new in pairs:
        n = len(old)
        for i in range(n):
            a, b, a2, b2 = old[i], old[(i + 1) % n], new[i], new[(i + 1) % n]
            dv = ((p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2) ** 0.5
            if dv <= VERTEX_CM and (bv is None or dv < bv[0]):
                bv = (dv, [round(p[0] + a2[0] - a[0], 1), round(p[1] + a2[1] - a[1], 1)])
            ex, ey = b[0] - a[0], b[1] - a[1]
            L = (ex * ex + ey * ey) ** 0.5
            if L <= 0:
                continue
            t = ((p[0] - a[0]) * ex + (p[1] - a[1]) * ey) / L          # вдоль ребра, см
            off = ((p[0] - a[0]) * -ey + (p[1] - a[1]) * ex) / L        # от ребра (левая нормаль), см
            if 0 <= t <= L and abs(off) <= EDGE_CM and (best is None or abs(off) < best[0]):
                fx, fy = b2[0] - a2[0], b2[1] - a2[1]
                L2 = (fx * fx + fy * fy) ** 0.5
                if L2 <= 0:
                    continue
                best = (abs(off), [round(a2[0] + fx * t / L + -fy / L2 * off, 1), round(a2[1] + fy * t / L + fx / L2 * off, 1)])
    got = bv or best
    return got[1] if got else [p[0], p[1]]


def follow_walls(obj, pairs: list):
    """Все точки `[x, y]` (пары чисел) внутри `obj` (полосы стен панели: вложенные списки и словари) — через `follow_point`."""
    if isinstance(obj, list):
        if len(obj) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in obj):
            return follow_point(obj, pairs)
        return [follow_walls(v, pairs) for v in obj]
    if isinstance(obj, dict):
        return {k: follow_walls(v, pairs) for k, v in obj.items()}
    return obj


def translate(edits: list | None, old: dict, new: dict, pairs: dict) -> tuple[list, list, list]:
    """«Перечитать планировку» (T-20261111-02): правки прежнего плана → на перечитанный по однозначным парам комнат
    (`regress.pair_canon`: {(панель, id старой): id новой}). Комната правки ищется в ПРЕЖНЕМ плане строго по id. → (правки с новыми
    id и центрами охвата, карта для публикации [{panel, from, to, anchor}], не легли [(правка, почему)])."""
    oldp = {p.get('id'): p for p in old.get('panels') or []}
    newp = {p.get('id'): p for p in new.get('panels') or []}
    out, cmap, bad = [], [], []
    for e in edits or []:
        pid, sid = e.get('panel'), str(e.get('srcId'))
        if not any(str(r.get('id')) == sid for r in (oldp.get(pid) or {}).get('rooms') or []):
            bad.append((e, 'комнаты правки нет в прежнем плане'))
            continue
        nid = pairs.get((pid, sid))
        if nid is None:
            bad.append((e, 'у комнаты правки нет однозначной пары'))
            continue
        room = next(r for r in newp[pid]['rooms'] if str(r.get('id')) == nid)
        if not room.get('bbox'):
            bad.append((e, 'у новой комнаты нет охвата'))
            continue
        ax, ay = anchor_of(newp[pid], room)
        anchor = {'x': round(ax, 4), 'y': round(ay, 4)}
        out.append({**{k: v for k, v in e.items() if k != 'contour'}, 'srcId': nid, 'anchor': anchor})   # контур — в координатах прежнего плана: на перечитанный не переносим (остаются габариты)
        cmap.append({'panel': pid, 'from': sid, 'to': nid, 'anchor': anchor})
    return out, cmap, bad


def dirty_keys(done: list) -> set:
    """Комнаты непостроенных правок (`built` false) — (панель, id плана): их стадия пересобирает, прочие берёт как были."""
    return {(pan, rid) for e, pan, rid in done if not e.get('built')}
