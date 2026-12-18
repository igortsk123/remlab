"""Оболочка комнаты с КОНТУРОМ для рендера (T-20261217-z68-foto-kontur, владелец TG 7427: «должен рисовать ровно по той сцене, которая есть»).

Числа считает браузерный экспорт (`lib/viewer3d/scene-export-shell.ts` → `scene-export.json: rooms[0].shell`) — те же рамки стен, куски
вокруг проёмов и тыльные углы плит, что строят просмотрщик (`rooms.ts:buildPolyRoom`). Здесь только перевод описания в грани (без bpy —
гоняется тестами): сцена в см, ось v — высота, план (x, y) → сцена (x, v, z = y); в Blender точку переводит `b()` рендера.
"""
import math

EYE_H, WALL_H = 135.0, 270.0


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


# Фон мира в кадре (директор 18.12, e089-hall C1: справа за углом голубой фон). Вырез двери в стене, где створки нет (дверь на внутреннем ребре Г-образного
# контура строится только по сторонам охвата, `room.openings`), оставляет сквозной проём: за ним — карточка «коридора» без пола, и луч вниз или вбок мимо неё видит
# мир. Правило ракурса: из такой точки в такую сторону камера не смотрит (`BG_MAX` доли кадра), как и в стену вплотную.
def empty_cuts(shell, door_boxes, pad=20.0):
    """Вырезы дверей без створки: [void] для `view_stats(voids=…)`. `door_boxes` — следы дверных объектов сцены на плане [(x0, y0, x1, y1)] в см; вырез, чья
    середина (с запасом `pad`) не лежит ни в одном из них, — пустой. Окно и балкон не считаем: их закрывает картинка вида (`backdrops`)."""
    out = []
    for w in shell['walls']:
        for c in w['cuts']:
            if c['kind'] in ('window', 'balcony'):
                continue
            mx, my = _front(w, (c['u0'] + c['u1']) / 2)
            if any(x0 - pad <= mx <= x1 + pad and y0 - pad <= my <= y1 + pad for x0, y0, x1, y1 in door_boxes):
                continue
            a, b = _front(w, c['u0']), _front(w, c['u1'])
            out.append({'edge': w['edge'], 'a': a, 'b': b, 'dir': (w['dx'], w['dy']), 'n': (-w['dy'], w['dx']), 'top': c['top'],
                        'card': hall_card(shell, w, c) is not None, 'pad': 60.0, 'back': 90.0})
    return out


def void_bg(poly, voids, ex, ey, ang, hfov, aspect, n=48, m=12, obs=None, eye_h=EYE_H, pitch=0.0):
    """Доля кадра, где за пустым проёмом виден фон мира: луч прошёл проём (на стене — выше пола и ниже верха выреза) и мимо карточки «коридора» — вбок за её край, ниже
    пола, выше её верха — или карточки нет вовсе (вогнутый угол). `pitch` — наклон взгляда вниз, рад; `eye_h` — высота глаза, см."""
    if not voids:
        return 0.0
    th = math.tan(math.radians(hfov) / 2)
    tv = th / aspect
    sp, cp = math.sin(pitch), math.cos(pitch)
    hit = 0
    for i in range(n):
        u = (i + 0.5) / n * 2 - 1
        # столбец, который центральной строкой не доходит до проёма (с запасом по ширине), пропускаем целиком
        a0 = ang + math.atan2(u * th, cp)
        d0 = (math.cos(a0), math.sin(a0))
        near = []
        for v in voids:
            t, s = _seg_hit(ex, ey, d0, v)
            L = math.hypot(v['b'][0] - v['a'][0], v['b'][1] - v['a'][1])
            if t is not None and -40.0 / L <= s <= 1 + 40.0 / L:
                near.append(v)
        if not near:
            continue
        for k in range(m):
            vv = (k + 0.5) / m * 2 - 1
            fr = cp - vv * tv * sp                      # вперёд (в плоскости плана) на единицу глубины кадра
            up = sp + vv * tv * cp                      # вверх
            rho = math.hypot(fr, u * th)
            a = ang + math.atan2(u * th, fr)
            dx, dy = math.cos(a), math.sin(a)
            slope = up / rho
            dw = _ray(poly, ex, ey, dx, dy)
            for v in near:
                t, s = _seg_hit(ex, ey, (dx, dy), v)
                if t is None or not 0.0 <= s <= 1.0 or t > dw + 0.5:
                    continue
                if obs:
                    do, _h = _ray_obs(obs, ex, ey, dx, dy)
                    if do < t:
                        continue
                zw = eye_h + slope * t
                if not 0.0 <= zw <= v['top']:
                    continue
                if not v['card']:
                    hit += 1
                    break
                cosn = abs(dx * v['n'][0] + dy * v['n'][1])
                tc = t + v['back'] / max(cosn, 1e-6)
                zc = eye_h + slope * tc
                uc = (ex + dx * tc - v['a'][0]) * v['dir'][0] + (ey + dy * tc - v['a'][1]) * v['dir'][1]
                L = math.hypot(v['b'][0] - v['a'][0], v['b'][1] - v['a'][1])
                if not (-v['pad'] <= uc <= L + v['pad'] and 0.0 <= zc <= v['top'] + 40.0):
                    hit += 1
                break
    return hit / (n * m)


def _seg_hit(ex, ey, d, v):
    """Луч (ex, ey) + t·d с отрезком проёма v: (t, s) — расстояние по лучу и доля вдоль отрезка a→b; (None, None) — не пересекает вперёд."""
    ax, ay = v['a']
    sx, sy = v['b'][0] - ax, v['b'][1] - ay
    den = d[0] * sy - d[1] * sx
    if abs(den) < 1e-12:
        return None, None
    t = ((ax - ex) * sy - (ay - ey) * sx) / den
    s = ((ax - ex) * d[1] - (ay - ey) * d[0]) / den
    return (t, s) if t > 1e-6 else (None, None)


# ---------------- камера фото по контуру ----------------
# Ракурсы C1/C2 считает планировщик по прямоугольнику W×D (угол (W−25, D−25)): у Г-образной комнаты этот угол — в вырезе, снаружи, и кадр упирается в стену выреза
# вплотную (директор 17.12, кадры bylo-stalo-cpu2/3). Здесь — проверка кадра и выбор точки ВНУТРИ контура; план: (x, y) см от угла комнаты, угол взгляда `ang` — от оси x
# к оси y плана (против часовой на плане). Прямоугольная комната проверку проходит, и её камера остаётся как была.
MIN_WALL_CM = 80.0       # ни одна стена в кадре ближе 0,8 м
NEAR_CM = 200.0          # «вплотную» — стена ближе 2 м
NEAR_SHARE_MAX = 0.20    # доля кадра под такой стеной меньше 20 %
SEE_CM = 800.0           # дальше этого пол в счёт «видно» не идёт
BG_MAX = 0.001           # фон мира за пустым проёмом — ни одной точки сетки кадра (директор 18.12, дефект «фон в кадре»; сетка 48×12 — шаг 0,17 %)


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


# Мебель (директор 17.12, кадр косой прихожей e004: камера у торца шкафа-купе — створка на 40 % кадра): `obs` = [(x0, y0, x1, y1, высота)] — следы предметов на плане, см.
# Высокий предмет (≥ OBS_TALL_CM) в кадре считается стеной своей высоты; к любому предмету выше OBS_MIN_CM камера — не ближе CLEAR_CM.
OBS_TALL_CM, OBS_MIN_CM, CLEAR_CM = 100.0, 40.0, 60.0


def _ray_obs(obs, ex, ey, dx, dy):
    """Ближайший высокий предмет по лучу: (расстояние см, высота см) или (1e18, 0)."""
    best, bh = 1e18, 0.0
    for x0, y0, x1, y1, h in obs or ():
        if h < OBS_TALL_CM:
            continue
        t0, t1 = 1e-6, best
        for e, d, lo, hi in ((ex, dx, x0, x1), (ey, dy, y0, y1)):
            if abs(d) < 1e-12:
                if e < lo or e > hi:
                    t1 = -1.0
                continue
            ta, tb = (lo - e) / d, (hi - e) / d
            t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
        if t0 <= t1 and t0 < best:
            best, bh = t0, h
    return best, bh


def clear_of(obs, x, y, r=CLEAR_CM):
    """Точка не ближе `r` к следу предмета выше OBS_MIN_CM (в том числе не внутри него)."""
    return not any(h >= OBS_MIN_CM and x0 - r < x < x1 + r and y0 - r < y < y1 + r for x0, y0, x1, y1, h in obs or ())


def view_stats(poly, ex, ey, ang, hfov, aspect, n=48, obs=None, voids=None, eye_h=EYE_H, pitch=0.0):
    """Что видно из точки в сторону `ang` (рад) объективом `hfov` (град) с кадром ширина/высота = aspect: ближайшая стена или высокий предмет по лучам (см), доля
    кадра под ними ближе NEAR_CM, видимая площадь пола (см², до SEE_CM) и доля кадра, где виден фон мира (`bg`, только при `voids`)."""
    th = math.tan(math.radians(hfov) / 2)
    tv = th / aspect
    min_d, near, area = 1e18, 0.0, 0.0
    for i in range(n):
        u = (i + 0.5) / n * 2 - 1
        a = ang + math.atan(u * th)
        d = _ray(poly, ex, ey, math.cos(a), math.sin(a))
        top = WALL_H
        if obs:
            do, ho = _ray_obs(obs, ex, ey, math.cos(a), math.sin(a))
            if do < d:
                d, top = do, ho
        z = d * math.cos(math.atan(u * th))
        min_d = min(min_d, d)
        if d < NEAR_CM:
            near += (min(tv, max(0.0, top - EYE_H) / z) + min(tv, EYE_H / z)) / (2 * tv) / n
        da = math.atan((u + 1.0 / n) * th) - math.atan((u - 1.0 / n) * th)
        area += 0.5 * min(d, SEE_CM) ** 2 * da
    out = {'min_d': min_d, 'near_share': near, 'area': area}
    if voids:
        out['bg'] = void_bg(poly, voids, ex, ey, ang, hfov, aspect, obs=obs, eye_h=eye_h, pitch=pitch)
    return out


def view_good(s):
    """Кадр годен: стена не ближе 0,8 м, под ближней меньше 20 %, фона мира за пустым проёмом в кадре нет (меньше BG_MAX)."""
    return s['min_d'] >= MIN_WALL_CM and s['near_share'] < NEAR_SHARE_MAX and s.get('bg', 0.0) < BG_MAX


def cam_ok(poly, ex, ey, ang, hfov, aspect, obs=None, voids=None, eye_h=EYE_H, pitch=0.0):
    """Камера стоит внутри контура и в стороне от мебели, ни одна стена или высокий предмет в кадре не ближе 0,8 м, под ближней — меньше 20 % кадра, фона мира
    за пустыми проёмами — нет."""
    if not inside(poly, ex, ey) or not clear_of(obs, ex, ey):
        return False
    return view_good(view_stats(poly, ex, ey, ang, hfov, aspect, obs=obs, voids=voids, eye_h=eye_h, pitch=pitch))


def pick_view(poly, hfov, aspect, avoid=None, step=30.0, margin=30.0, obs=None, voids=None, eye_h=EYE_H, pitch=0.0):
    """Точка и направление: внутри контура (не ближе `margin` к стене), максимум видимого пола при условиях cam_ok; направление — шагом 15°, затем уточнение по 2,5°
    (взгляд через середину видимой части). `avoid` = (x, y, ang) первого кадра: второй — не ближе 2 м от него и с поворотом не меньше 60°."""
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    best, fall = None, None
    y = min(ys) + margin
    while y < max(ys):
        x = min(xs) + margin
        while x < max(xs):
            if inside(poly, x, y) and _dist_edges(poly, x, y) >= margin - 1e-6 and clear_of(obs, x, y) and not (avoid and math.hypot(x - avoid[0], y - avoid[1]) < 200.0):
                for k in range(24):
                    ang = math.radians(15.0 * k)
                    if avoid and abs((ang - avoid[2] + math.pi) % (2 * math.pi) - math.pi) < math.radians(60):
                        continue
                    s = view_stats(poly, x, y, ang, hfov, aspect, obs=obs, voids=voids, eye_h=eye_h, pitch=pitch)
                    if view_good(s):
                        if best is None or s['area'] > best[0]:
                            best = (s['area'], x, y, ang)
                    else:
                        rank = min(s['min_d'], MIN_WALL_CM) - 500 * s['near_share'] - 5000 * s.get('bg', 0.0)
                        if fall is None or (rank, s['area']) > fall[0]:
                            fall = ((rank, s['area']), x, y, ang)
            x += step
        y += step
    pick = best or ((0, fall[1], fall[2], fall[3]) if fall else None)
    if pick is None:
        return None
    _a, x, y, ang = pick
    for d in (-7.5, -5.0, -2.5, 2.5, 5.0, 7.5):
        a2 = ang + math.radians(d)
        s = view_stats(poly, x, y, a2, hfov, aspect, obs=obs, voids=voids, eye_h=eye_h, pitch=pitch)
        if view_good(s) and s['area'] > view_stats(poly, x, y, ang, hfov, aspect, obs=obs)['area']:
            ang = a2
    return (x, y, ang)


def fit_cams(poly, cams, obs=None, voids=None):
    """cams: [{'name', 'x', 'y', 'ang', 'hfov', 'aspect'}] (план, см / рад) → те же, где камера не проходит cam_ok — заменена выбором внутри контура; у прошедших
    (прямоугольная комната, угол обзора по диагонали) положение не меняется. Поле `moved` — заменена ли."""
    out, first = [], None
    for c in cams:
        c = {**c, 'moved': False}
        kw = {'voids': voids, 'eye_h': c.get('eye_h', EYE_H), 'pitch': c.get('pitch', 0.0)}
        if not cam_ok(poly, c['x'], c['y'], c['ang'], c['hfov'], c['aspect'], obs, **kw):
            p = pick_view(poly, c['hfov'], c['aspect'], avoid=first, obs=obs, **kw)
            if p:
                c.update(x=p[0], y=p[1], ang=p[2], moved=True)
        if first is None:
            first = (c['x'], c['y'], c['ang'])
        out.append(c)
    return out
