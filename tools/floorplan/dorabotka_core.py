"""«Доработать» на этажах — части без сети и моделей (план etazhi-dorabotka-01, T-20261208-23).

  • разбор и проверка ответа нейросети (полный план той же схемы, что у /try);
  • проверка «вне рамки ничего не изменилось»: КОД ТОЛЬКО СЧИТАЕТ И ПИШЕТ, план не правит и не отклоняет (владелец, TG 4645);
  • рамка из метров плана в пиксели картинки, которую видит модель;
  • блок данных, дописываемый к промпту правки.
Элемент «целиком вне рамки» — его геометрия (в метрах, по ПРЕЖНЕМУ плану) рамки не касается; новый элемент — по новой геометрии."""
import json
import math
import re

from zapyataya import pochinit

GLOBALNYE = ('version', 'name', 'units', 'sheet_view', 'image_px')
VIDY = ('walls', 'openings', 'rooms', 'furniture', 'stairs')
EPS = 1e-3                      # м: сдвиг проёма вместе со стеной меньше миллиметра — не правка


class PlanError(Exception):
    """Ответ нейросети не годится в новую версию."""


def extract_json(raw):
    """Один JSON-объект из ответа: блок ```json``` или от первой скобки до последней. Не разобрался — PlanError."""
    m = re.search(r'```(?:json|text)?\s*(\{.*\})\s*```', raw or '', re.S)
    t = m.group(1) if m else None
    if t is None:
        i, j = (raw or '').find('{'), (raw or '').rfind('}')
        t = raw[i:j + 1] if i >= 0 and j > i else None
    try:
        d = json.loads(t) if t else None
    except ValueError as e:
        chinenoe, n = pochinit(t)                              # только висячая запятая; прочее битое — прежний отказ
        try:
            d = json.loads(chinenoe) if n else None
        except ValueError:
            d = None
        if d is None:
            raise PlanError('в ответе не разобрался JSON: %s' % e)
        print('доработка: исправлена запятая (висячих: %d)' % n, flush=True)
    if not isinstance(d, dict):
        raise PlanError('в ответе нет JSON-объекта плана')
    return d


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _pt(v):
    return isinstance(v, list) and len(v) == 2 and all(_num(x) for x in v)


def validate_plan(plan, max_bytes):
    """Структура, без которой сборка листа невозможна. Содержимое (имена, мебель) не судим: решает нейросеть (ADR-0543)."""
    if len(json.dumps(plan, ensure_ascii=False).encode('utf-8')) > max_bytes:
        raise PlanError('план длиннее потолка %d байт' % max_bytes)
    levels = plan.get('levels')
    if not (isinstance(levels, list) and 1 <= len(levels) <= 6 and all(isinstance(x, dict) for x in levels)):
        raise PlanError('в плане нет уровней (levels: 1…6)')
    for lv in levels:
        for vid in VIDY:
            items = lv.get(vid, [])
            if not (isinstance(items, list) and all(isinstance(x, dict) and isinstance(x.get('id'), str) for x in items)):
                raise PlanError('%s: ждали список объектов с id' % vid)
            ids = [x['id'] for x in items]
            if len(ids) != len(set(ids)):
                raise PlanError('%s: повторяющиеся id' % vid)
        walls = {w['id'] for w in lv.get('walls', [])}
        if not walls or not lv.get('rooms'):
            raise PlanError('уровень без стен или комнат')
        for w in lv['walls']:
            if not (_pt(w.get('from')) and _pt(w.get('to'))):
                raise PlanError('стена %s без from/to' % w['id'])
        for o in lv.get('openings', []):
            if o.get('wall') not in walls or not (_num(o.get('offset')) and _num(o.get('width')) and o['width'] > 0):
                raise PlanError('проём %s без своей стены или размеров' % o['id'])
        for r in lv['rooms']:
            p = r.get('polygon')
            if not (isinstance(p, list) and len(p) >= 3 and all(_pt(x) for x in p)):
                raise PlanError('комната %s без контура' % r['id'])


# ── геометрия ───────────────────────────────────────────────────────────────────────────────────────────

def _seg_v_ramke(a, b, rect, pad=0.0):
    """Касается ли отрезок a→b прямоугольника (x1,y1,x2,y2), расширенного на pad (Лианг — Барски)."""
    x1, y1, x2, y2 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - x1), (dx, x2 - a[0]), (-dy, a[1] - y1), (dy, y2 - a[1])):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _vnutri(pt, poly):
    x, y = pt
    inside = False
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        if (a[1] > y) != (b[1] > y) and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            inside = not inside
    return inside


def _os_proema(o, walls):
    """Концы проёма в метрах по его стене-носителю; стены нет или она нулевая — None."""
    w = walls.get(o.get('wall'))
    try:
        a, b = w['from'], w['to']
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        s, e = float(o['offset']), float(o['offset']) + float(o['width'])
        return (a[0] + ux * s, a[1] + uy * s), (a[0] + ux * e, a[1] + uy * e)
    except (TypeError, KeyError, ValueError, ZeroDivisionError):
        return None


def kasaetsya(vid, el, walls, rect):
    """Касается ли элемент рамки. Геометрию прочитать нельзя — False (считаем вне рамки: изменение такого элемента попадёт в пометку)."""
    try:
        if vid == 'walls':
            return _seg_v_ramke(el['from'], el['to'], rect, float(el.get('thickness') or 0.0) / 2)
        if vid == 'openings':
            os_ = _os_proema(el, walls)
            return bool(os_) and _seg_v_ramke(os_[0], os_[1], rect, float(walls[el['wall']].get('thickness') or 0.0) / 2)
        if vid == 'rooms':
            p = el['polygon']
            return (any(_seg_v_ramke(p[i], p[(i + 1) % len(p)], rect) for i in range(len(p)))
                    or _vnutri(((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2), p))
        if vid == 'furniture':
            cx, cy = el['center']
            w, d = el['size']
            if round(float(el.get('rotation') or 0.0)) % 180 == 90:
                w, d = d, w
            return cx - w / 2 <= rect[2] and cx + w / 2 >= rect[0] and cy - d / 2 <= rect[3] and cy + d / 2 >= rect[1]
        if vid == 'stairs':
            return _seg_v_ramke(el['from'], el['to'], rect, float(el.get('width') or 0.0) / 2)
    except (TypeError, KeyError, ValueError, IndexError, ZeroDivisionError):
        return False
    return False


def uroven_ramki(plan, uroven):
    """id этажа, на котором рамка: заданный или первый. Страница шлёт id панели (`p<N>` = N-й этаж плана): он сводится к этажу.
    Любой другой неизвестный id — PlanError."""
    ids = [lv.get('id') for lv in plan.get('levels') or []]
    if uroven is None and ids:
        return ids[0]
    if uroven in ids:
        return uroven
    m = re.fullmatch(r'p(\d+)', str(uroven))
    if m and int(m.group(1)) < len(ids):
        return ids[int(m.group(1))]
    raise PlanError('в плане нет этажа %r (есть %s)' % (uroven, ids))


def vne_ramki(staryj, novyj, oblast, uroven=None):
    """→ {'n', 'elementy': [{uroven, vid, id, chto}]} — что изменилось ЦЕЛИКОМ вне рамки. oblast: 'ves_plan' или {x1,y1,x2,y2} в метрах.
    meta не сравниваем (в notes нейросеть и должна писать). chto: изменён | пропал | добавлен | порядок."""
    if oblast == 'ves_plan':
        return {'n': 0, 'elementy': []}
    rect = (oblast['x1'], oblast['y1'], oblast['x2'], oblast['y2'])
    zdes = uroven_ramki(staryj, uroven)
    out = []

    def add(lv, vid, ident, chto):
        out.append({'uroven': str(lv), 'vid': vid, 'id': str(ident), 'chto': chto})

    for k in GLOBALNYE:
        if staryj.get(k) != novyj.get(k):
            add('-', 'plan', k, 'изменён')
    old_l = {lv.get('id'): lv for lv in staryj.get('levels') or []}
    new_l = {lv.get('id'): lv for lv in novyj.get('levels') or []}
    for lid in list(old_l) + [x for x in new_l if x not in old_l]:
        a, b = old_l.get(lid), new_l.get(lid)
        if a is None or b is None:
            add(lid, 'level', lid, 'добавлен' if a is None else 'пропал')
            continue
        for k in sorted((set(a) | set(b)) - set(VIDY) - {'id'}):
            if a.get(k) != b.get(k):
                add(lid, 'level', k, 'изменён')
        wa = {w['id']: w for w in a.get('walls') or []}
        wb = {w['id']: w for w in b.get('walls') or []}
        for vid in VIDY:
            ea = {x['id']: x for x in a.get(vid) or []}
            eb = {x['id']: x for x in b.get(vid) or []}
            vne = [i for i, el in ea.items() if lid != zdes or not kasaetsya(vid, el, wa, rect)]
            for i in vne:
                if i not in eb:
                    add(lid, vid, i, 'пропал')
                elif ea[i] != eb[i]:
                    add(lid, vid, i, 'изменён')
                elif vid == 'openings':                        # запись та же, но стену-носитель сдвинули — проём уехал
                    p, q = _os_proema(ea[i], wa), _os_proema(eb[i], wb)
                    if p and q and max(math.dist(p[0], q[0]), math.dist(p[1], q[1])) > EPS:
                        add(lid, vid, i, 'изменён')
            for i, el in eb.items():
                if i not in ea and (lid != zdes or not kasaetsya(vid, el, wb, rect)):
                    add(lid, vid, i, 'добавлен')
            ostalis = set(vne) & set(eb)
            if [i for i in ea if i in ostalis] != [i for i in eb if i in ostalis]:
                add(lid, vid, vid, 'порядок')
    return {'n': len(out), 'elementy': out}


def ramka_px(plan, oblast, uroven=None):
    """Рамка (метры плана) → [x1, y1, x2, y2] в пикселях image_px: аффинная привязка по концам стен этажа (from↔px_from, to↔px_to).
    На листе с перспективой это приближение. Точек меньше трёх — PlanError."""
    import numpy as np
    lid = uroven_ramki(plan, uroven)
    lv = next(x for x in plan['levels'] if x.get('id') == lid)
    m, px = [], []
    for w in lv.get('walls') or []:
        for a, b in (('from', 'px_from'), ('to', 'px_to')):
            if _pt(w.get(a)) and _pt(w.get(b)):
                m.append([w[a][0], w[a][1], 1.0])
                px.append(w[b])
    if len(m) < 3 or np.linalg.matrix_rank(np.array(m)) < 3:
        raise PlanError('рамку не перевести в пиксели: у стен нет px_from/px_to')
    A = np.linalg.lstsq(np.array(m), np.array(px, dtype=float), rcond=None)[0]
    c = np.array([[x, y, 1.0] for x in (oblast['x1'], oblast['x2']) for y in (oblast['y1'], oblast['y2'])]) @ A
    W, H = plan.get('image_px') or (None, None)
    lo, hi = c.min(axis=0), c.max(axis=0)
    box = [lo[0], lo[1], hi[0], hi[1]]
    if W and H:
        box = [min(max(box[0], 0), W), min(max(box[1], 0), H), min(max(box[2], 0), W), min(max(box[3], 0), H)]
        if box[2] - box[0] < 1 or box[3] - box[1] < 1:
            raise PlanError('рамка целиком за краем картинки')
    return [int(round(float(v))) for v in box]


def dannye(plan, oblast, box_px, uroven, tekst):
    """Хвост задания: рамка, комментарий дословно, текущий план."""
    if oblast == 'ves_plan':
        gde = 'oblast: "ves_plan"'
    else:
        gde = 'oblast_px: %s\noblast_m: %s\nуровень плана: %s' % (
            json.dumps(box_px), json.dumps([oblast['x1'], oblast['y1'], oblast['x2'], oblast['y2']]), uroven_ramki(plan, uroven))
    return ('\n\n## Данные доработки\n\n%s\n\nКомментарий человека (дословно, строкой JSON): %s\n\nТекущий план:\n```json\n%s\n```\n'
            % (gde, json.dumps(tekst, ensure_ascii=False), json.dumps(plan, ensure_ascii=False, separators=(',', ':'))))
