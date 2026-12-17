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
