"""Оболочка комнаты с КОНТУРОМ для рендера (T-20261217-z68-foto-kontur, владелец TG 7427: «должен рисовать ровно по той сцене, которая есть»).

Числа считает браузерный экспорт (`lib/viewer3d/scene-export-shell.ts` → `scene-export.json: rooms[0].shell`) — те же рамки стен, куски
вокруг проёмов и тыльные углы плит, что строят просмотрщик (`rooms.ts:buildPolyRoom`). Здесь только перевод описания в грани (без bpy —
гоняется тестами): сцена в см, ось v — высота, план (x, y) → сцена (x, v, z = y); в Blender точку переводит `b()` рендера.
"""
import math


def _front(w, u):
    return (w['ox'] + w['dx'] * u, w['oy'] + w['dy'] * u)


def _back(w, u):
    """Тыл плиты против точки u лица: на концах стены — сшитый угол (`backStart/backEnd`), иначе лицо, сдвинутое наружу на толщину."""
    if u <= 0.0:
        return tuple(w['backStart'])
    if u >= w['lengthCm']:
        return tuple(w['backEnd'])
    f = _front(w, u)
    t = w['_thick']
    return (f[0] + w['dy'] * t, f[1] - w['dx'] * t)      # наружу = против нормали внутрь (−dy, dx)


BOX_FACES = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]


def wall_slabs(shell, height):
    """[(имя, [8 вершин (x, v, z) см], грани)]: по плите на каждый кусок стены; первые четыре вершины — лицо, следующие — тыл."""
    out = []
    for w in shell['walls']:
        w = {**w, '_thick': shell['thicknessCm']}
        for k, r in enumerate(w['rects']):
            pts = []
            for side in (_front, _back):
                for (u, v) in ((r['u0'], r['v0']), (r['u1'], r['v0']), (r['u1'], r['v1']), (r['u0'], r['v1'])):
                    x, z = side(w, u)
                    pts.append((x, v, z))
            out.append((f"wall_e{w['edge']}_{k}", pts, BOX_FACES))
    return out


def floor_slab(shell, y_top, y_bottom):
    """Плита по внешнему контуру: (вершины, грани); верх и низ — многоугольники (Blender режет вогнутый сам), бока — четырёхугольники."""
    n = len(shell['outer'])
    top = [(x, y_top, z) for x, z in shell['outer']]
    bot = [(x, y_bottom, z) for x, z in shell['outer']]
    faces = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))]
    faces += [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    return top + bot, faces


def inside(poly, x, y):
    """Точка внутри многоугольника (чётность пересечений)."""
    res = False
    for i in range(len(poly)):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % len(poly)]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            res = not res
    return res


def _dist_edges(poly, x, y):
    best = 1e18
    for i in range(len(poly)):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % len(poly)]
        vx, vy = bx - ax, by - ay
        L2 = vx * vx + vy * vy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / L2))
        best = min(best, math.hypot(x - (ax + vx * t), y - (ay + vy * t)))
    return best


def light_centre(poly, step=10.0):
    """Точка внутри комнаты, дальше всего от стен: люстра и заполняющий свет стоят там, а не в центре охвата (у Г-образной он — в вырезе, за стенами)."""
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    best, at = -1.0, (sum(xs) / len(xs), sum(ys) / len(ys))
    y = min(ys) + step / 2
    while y < max(ys):
        x = min(xs) + step / 2
        while x < max(xs):
            if inside(poly, x, y):
                d = _dist_edges(poly, x, y)
                if d > best:
                    best, at = d, (x, y)
            x += step
        y += step
    return at


def hall_card(shell, wall, cut, back=90.0, pad=60.0):
    """Плоскость «коридора» за дверным вырезом (как у коробки): 4 точки (x, v, z) или None, если за стеной — сама комната (вогнутый угол):
    карточка видна камере и встала бы посреди комнаты."""
    w = {**wall}
    nx, ny = -w['dy'], w['dx']                  # внутрь комнаты
    u0, u1 = cut['u0'] - pad, cut['u1'] + pad
    for dep in (20.0, back):
        for i in range(9):
            u = u0 + (u1 - u0) * i / 8
            x, z = _front(w, u)
            if inside(shell['poly'], x - nx * dep, z - ny * dep):
                return None
    top = cut['top'] + 40
    return [_card_pt(w, u, back, v) for (u, v) in ((u0, 0), (u1, 0), (u1, top), (u0, top))]


def _card_pt(w, u, back, v):
    x, z = _front(w, u)
    return (x + w['dy'] * back, v, z - w['dx'] * back)


# ---------------- камера фото по контуру ----------------
# Ракурсы C1/C2 считает планировщик по прямоугольнику W×D (угол (W−25, D−25)): у Г-образной комнаты этот угол — в вырезе, снаружи, и кадр упирается в стену выреза
# вплотную (директор 17.12, кадры bylo-stalo-cpu2/3). Здесь — проверка кадра и выбор точки ВНУТРИ контура; план: (x, y) см от угла комнаты, угол взгляда `ang` — от оси x
# к оси y плана (против часовой на плане). Прямоугольная комната проверку проходит, и её камера остаётся как была.
EYE_H, WALL_H = 135.0, 270.0
MIN_WALL_CM = 80.0       # ни одна стена в кадре ближе 0,8 м
NEAR_CM = 200.0          # «вплотную» — стена ближе 2 м
NEAR_SHARE_MAX = 0.20    # доля кадра под такой стеной меньше 20 %
SEE_CM = 800.0           # дальше этого пол в счёт «видно» не идёт


def _ray(poly, ex, ey, dx, dy):
    """Расстояние до ближайшей стены по лучу из точки внутри контура (см)."""
    best = 1e18
    for i in range(len(poly)):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % len(poly)]
        sx, sy = bx - ax, by - ay
        den = dx * sy - dy * sx
        if abs(den) < 1e-12:
            continue
        t = ((ax - ex) * sy - (ay - ey) * sx) / den
        u = ((ax - ex) * dy - (ay - ey) * dx) / den
        if t > 1e-6 and -1e-9 <= u <= 1 + 1e-9 and t < best:
            best = t
    return best


def view_stats(poly, ex, ey, ang, hfov, aspect, n=48):
    """Что видно из точки в сторону `ang` (рад) объективом `hfov` (град) с кадром ширина/высота = aspect: ближайшая стена по лучам (см), доля кадра под стеной
    ближе NEAR_CM и видимая площадь пола (см², до SEE_CM)."""
    th = math.tan(math.radians(hfov) / 2)
    tv = th / aspect
    min_d, near, area = 1e18, 0.0, 0.0
    for i in range(n):
        u = (i + 0.5) / n * 2 - 1
        a = ang + math.atan(u * th)
        d = _ray(poly, ex, ey, math.cos(a), math.sin(a))
        z = d * math.cos(math.atan(u * th))
        min_d = min(min_d, d)
        if d < NEAR_CM:
            near += (min(tv, (WALL_H - EYE_H) / z) + min(tv, EYE_H / z)) / (2 * tv) / n
        da = math.atan((u + 1.0 / n) * th) - math.atan((u - 1.0 / n) * th)
        area += 0.5 * min(d, SEE_CM) ** 2 * da
    return {'min_d': min_d, 'near_share': near, 'area': area}


def cam_ok(poly, ex, ey, ang, hfov, aspect):
    """Камера стоит внутри контура, ни одна стена в кадре не ближе 0,8 м, под ближней стеной меньше 20 % кадра."""
    if not inside(poly, ex, ey):
        return False
    s = view_stats(poly, ex, ey, ang, hfov, aspect)
    return s['min_d'] >= MIN_WALL_CM and s['near_share'] < NEAR_SHARE_MAX


def pick_view(poly, hfov, aspect, avoid=None, step=30.0, margin=30.0):
    """Точка и направление: внутри контура (не ближе `margin` к стене), максимум видимого пола при условиях cam_ok; направление — шагом 15°, затем уточнение по 2,5°
    (взгляд через середину видимой части). `avoid` = (x, y, ang) первого кадра: второй — не ближе 2 м от него и с поворотом не меньше 60°."""
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    best, fall = None, None
    y = min(ys) + margin
    while y < max(ys):
        x = min(xs) + margin
        while x < max(xs):
            if inside(poly, x, y) and _dist_edges(poly, x, y) >= margin - 1e-6 and not (avoid and math.hypot(x - avoid[0], y - avoid[1]) < 200.0):
                for k in range(24):
                    ang = math.radians(15.0 * k)
                    if avoid and abs((ang - avoid[2] + math.pi) % (2 * math.pi) - math.pi) < math.radians(60):
                        continue
                    s = view_stats(poly, x, y, ang, hfov, aspect)
                    if s['min_d'] >= MIN_WALL_CM and s['near_share'] < NEAR_SHARE_MAX:
                        if best is None or s['area'] > best[0]:
                            best = (s['area'], x, y, ang)
                    elif fall is None or (min(s['min_d'], MIN_WALL_CM) - 500 * s['near_share'], s['area']) > fall[0]:
                        fall = ((min(s['min_d'], MIN_WALL_CM) - 500 * s['near_share'], s['area']), x, y, ang)
            x += step
        y += step
    pick = best or ((0, fall[1], fall[2], fall[3]) if fall else None)
    if pick is None:
        return None
    _a, x, y, ang = pick
    for d in (-7.5, -5.0, -2.5, 2.5, 5.0, 7.5):
        a2 = ang + math.radians(d)
        s = view_stats(poly, x, y, a2, hfov, aspect)
        if s['min_d'] >= MIN_WALL_CM and s['near_share'] < NEAR_SHARE_MAX and s['area'] > view_stats(poly, x, y, ang, hfov, aspect)['area']:
            ang = a2
    return (x, y, ang)


def fit_cams(poly, cams):
    """cams: [{'name', 'x', 'y', 'ang', 'hfov', 'aspect'}] (план, см / рад) → те же, где камера не проходит cam_ok — заменена выбором внутри контура; у прошедших
    (прямоугольная комната, угол обзора по диагонали) положение не меняется. Поле `moved` — заменена ли."""
    out, first = [], None
    for c in cams:
        c = {**c, 'moved': False}
        if not cam_ok(poly, c['x'], c['y'], c['ang'], c['hfov'], c['aspect']):
            p = pick_view(poly, c['hfov'], c['aspect'], avoid=first)
            if p:
                c.update(x=p[0], y=p[1], ang=p[2], moved=True)
        if first is None:
            first = (c['x'], c['y'], c['ang'])
        out.append(c)
    return out
