#!/usr/bin/env python3
"""Форма должна стоять прямо: поворот и наклон снимаются ДО растяжки по карточке (T-20261211-rovno, владелец TG 5137–5146).

Причина искажений (замер директора 11.12): сырая форма нейросети ровная (углы граней 87–90°), но повёрнута вокруг вертикали на 16–24° и наклонена до 9°;
растяжка под карточку идёт по осям МИРА — у повёрнутой формы прямые углы становятся косыми (Стеллаж 67°, Могенс 55°, Торвалль завал 14°).
Правило: сперва выпрямить (`orientation`: наклон по главной верхней грани, поворот по главным боковым — 4θ-метод по модулю 90°, наименьший поворот, чтобы «перед»
не терялся; круглое и неопределённое не вращаем), потом размер: родительский узел — scale/translation по осям мира, дочерний — поворот; геометрию и краску не пересчитываем.
Нормали всегда считаются заново из вершин (cross), а не берутся из кэша после apply_scale — после неравного масштаба кэш врёт.
Проверка-сторож `angles`: перед–бок и перед–верх 90 ± 2°, верх от горизонта ≤ 1° (последнее — только у выпрямленной формы).
Растяжка по оси больше 40 % после выпрямления — не растягиваем: «заново» (`stretch_ok`).
"""
import numpy as np

MAX_FACES = 400000
TOP_SHARE_MIN = 0.08           # доля площади верхней грани, чтобы доверять наклону
ANISO_MIN = 0.35               # анизотропия боковых граней (4θ): ниже — круглое/органика, поворот не снимаем
MIN_STEP_DEG = 0.3


ROUND_CIRC_MIN = 0.90          # «круглое» — по КОНТУРУ ПЛАНА (вид сверху): 4π·площадь/периметр² выпуклой оболочки; круг 1,0, шестиугольник 0,91, квадрат 0,785, прямоугольник 0,5×0,4 — 0,776
YAW_EYE_DEG = 40.0             # поворот больше этого — «какая грань перёд» решает глаз


def _hull2d(P):
    """Выпуклая оболочка точек плана (монотонная цепочка Эндрю), P — (n, 2); → массив вершин по кругу."""
    P = np.unique(np.round(np.asarray(P, float), 6), axis=0)
    if len(P) < 3:
        return P
    P = P[np.lexsort((P[:, 1], P[:, 0]))]

    def half(pts):
        h = []
        for p in pts:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h
    lo, up = half(P), half(P[::-1])
    return np.array(lo[:-1] + up[:-1])


def plan_circularity(V):
    """Круглость контура плана (вид сверху, оси X и Z): 4π·A/P² выпуклой оболочки; 0 — вырожденный контур."""
    V = np.asarray(V, float)
    xz = V[:, [0, 2]]
    d = float(np.ptp(xz, axis=0).max())
    if d <= 0:
        return 0.0
    q = np.unique(np.round(xz / d * 4000).astype(np.int64), axis=0).astype(float)      # сетка 1/4000 габарита: сотни тысяч вершин → тысячи точек, форма контура та же
    H = _hull2d(q)
    if len(H) < 3:
        return 0.0
    x, z = H[:, 0], H[:, 1]
    A = 0.5 * abs(float(np.dot(x, np.roll(z, -1)) - np.dot(z, np.roll(x, -1))))
    Pm = float(np.linalg.norm(H - np.roll(H, -1, axis=0), axis=1).sum())
    return 0.0 if Pm <= 0 else float(4 * np.pi * A / Pm ** 2)


def is_round(V):
    """Круглое (пуф, лампа, круглый стол) — контур плана близок к кругу. Низкая «анизотропия» граней круглым НЕ считается: косой ящик 1×1 на 45–50° тоже даёт низкую анизотропию."""
    return plan_circularity(V) >= ROUND_CIRC_MIN


def normals_area(V, F):
    """Площадные нормали граней, считаются из вершин (не из кэша): → (n единичные, площадь)."""
    V = np.asarray(V, float)
    F = np.asarray(F)
    if len(F) > MAX_FACES:
        F = F[np.random.default_rng(0).choice(len(F), MAX_FACES, replace=False)]
    c = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    a = np.linalg.norm(c, axis=1)
    ok = a > 1e-12
    return c[ok] / a[ok, None], a[ok] / 2


def _peak(n, a, d0):
    """Направление, к которому тянутся нормали: сужающийся конус 14→8→5→3°, → (d, доля площади)."""
    d = np.asarray(d0, float)
    d = d / np.linalg.norm(d)
    share = 0.0
    tot = float(a.sum())
    for lim in (14, 8, 5, 3):
        t = n @ d
        k = np.abs(t) > np.cos(np.radians(lim))
        if not k.any():
            return d, 0.0
        s = (n[k] * (np.sign(t[k]) * a[k])[:, None]).sum(0)
        d = s / np.linalg.norm(s)
        share = float(a[k].sum() / tot)
    return d, share


def top_axis(n, a):
    """Нормаль верхней грани (+Y к верху), доля площади. Старты — вертикаль и наклоны 16° по 8 азимутам."""
    best = max((_peak(n, a, [np.sin(np.radians(p)) * np.cos(q), np.cos(np.radians(p)), np.sin(np.radians(p)) * np.sin(q)])
                for p, q in [(0, 0)] + [(16, x) for x in np.linspace(0, 2 * np.pi, 8, endpoint=False)]), key=lambda x: x[1])
    d, sh = best
    return (d if d[1] >= 0 else -d), sh


def _rot_to_y(u):
    """Минимальный поворот, переводящий единичный u в (0,1,0) (Родриг)."""
    y = np.array([0.0, 1.0, 0.0])
    v = np.cross(u, y)
    s, c = float(np.linalg.norm(v)), float(u @ y)
    if s < 1e-9:
        return np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K * ((1 - c) / s ** 2)


def _roty(deg):
    t = np.radians(deg)
    c, s = np.cos(t), np.sin(t)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def orientation(V, F, cam_yaw=None):
    """→ (R 3×3, info). R выпрямляет модель: R @ v. info: наклон°, поворот° (снят), доля верха, анизотропия, причина пропуска, глазом (поворот больше 40°).
    Поворот по модулю 90° даёт четыре одинаково «прямых» положения (yaw + 90·k). cam_yaw — азимут камеры фото в системе модели (°, 0 = камера на +Z; `silhouette_check` → 'камера'[0]):
    есть — берём то из четырёх, при котором камера фото смотрит ближе всего в «перёд»; нет — наименьший поворот. Поворот больше 40° — info['глазом']: какая грань перёд, решает глаз."""
    n, a = normals_area(V, F)
    info = {'наклон': 0.0, 'поворот': 0.0, 'доля_верха': 0.0, 'анизотропия': 0.0, 'не_вращали': '', 'глазом': ''}
    u, sh = top_axis(n, a)
    info['доля_верха'] = round(sh, 3)
    tilt = float(np.degrees(np.arccos(min(1.0, u[1]))))
    R = np.eye(3)
    if sh >= TOP_SHARE_MIN and tilt >= MIN_STEP_DEG:
        R = _rot_to_y(u)
        info['наклон'] = round(tilt, 2)
    nr = n @ R.T
    horiz = np.abs(nr[:, 1]) < 0.5
    th = np.arctan2(nr[horiz, 0], nr[horiz, 2])
    w = a[horiz]
    if w.sum() <= 0:
        info['не_вращали'] = 'нет боковых граней'
        return R, info
    z = np.sum(w * np.exp(4j * th))
    info['анизотропия'] = round(float(abs(z) / w.sum()), 3)
    if info['анизотропия'] < ANISO_MIN:
        info['не_вращали'] = 'круглое/органика — поворот не снимаем'
        return R, info
    yaw = float(np.degrees(np.angle(z)) / 4.0)          # (−45, 45]: наименьший поворот — «перед» не теряется
    if cam_yaw is not None:                              # из четырёх положений — ближайшее к камере фото: после поворота на −yaw камера окажется на азимуте cam_yaw − yaw
        cands = [yaw + 90.0 * k for k in (-1, 0, 1, 2)]
        yaw = min(cands, key=lambda c: abs((cam_yaw - c + 180.0) % 360.0 - 180.0))
        yaw = (yaw + 180.0) % 360.0 - 180.0
        info['перёд_по_камере'] = True
    if abs(yaw) > YAW_EYE_DEG:
        info['глазом'] = f'поворот {yaw:.1f}° больше {YAW_EYE_DEG:g}° — какая из четырёх граней «перёд», решает глаз'
    if abs(yaw) >= MIN_STEP_DEG:
        R = _roty(-yaw) @ R                                # поворот вокруг Y на −yaw: оси предмета ложатся на X и Z
        info['поворот'] = round(yaw, 2)
    return R, info


def angles(V, F):
    """Углы формы: перед–бок, перед–верх, верх от горизонта (°). Нормали — из вершин. None — не нашли пару боковых граней."""
    n, a = normals_area(V, F)
    top, tsh = top_axis(n, a)
    side = []
    for az in range(0, 180, 12):
        for el in (-12, 0, 12):
            d0 = [np.cos(np.radians(az)) * np.cos(np.radians(el)), np.sin(np.radians(el)), np.sin(np.radians(az)) * np.cos(np.radians(el))]
            d, sh = _peak(n, a, d0)
            if abs(d[1]) < 0.45 and sh > 0:
                side.append((sh, d))
    side.sort(key=lambda x: -x[0])
    circ = plan_circularity(V)
    out = {'верх_от_горизонта': round(float(np.degrees(np.arccos(min(1.0, abs(top[1]))))), 2), 'доля_верха': round(tsh, 3), 'перед_бок': None, 'перед_верх': None, 'анизотропия': 0.0,
           'круглость_плана': round(circ, 3), 'круглое': bool(circ >= ROUND_CIRC_MIN)}
    hz = np.abs(n[:, 1]) < 0.5
    if hz.any() and a[hz].sum() > 0:                      # у круглого (лампа, пуф) боковые грани «во все стороны» — углов перед–бок и перед–верх у него нет
        out['анизотропия'] = round(float(abs(np.sum(a[hz] * np.exp(4j * np.arctan2(n[hz, 0], n[hz, 2])))) / a[hz].sum()), 3)
    if not side:
        return out
    s1 = side[0]
    out['перед_верх'] = round(float(np.degrees(np.arccos(min(1.0, abs(s1[1] @ top))))), 2)
    s2 = next((s for s in side if abs(s[1] @ s1[1]) < 0.77 and s[0] > 0.05), None)
    if s2 is not None:
        out['перед_бок'] = round(float(np.degrees(np.arccos(min(1.0, abs(s1[1] @ s2[1]))))), 2)
    return out


def guard(ang, R, straightened=False):
    """→ (отказы, не_измерено). Отказы: перед–бок и перед–верх 90 ± tol; верх от горизонта ≤ tilt_max (только у выпрямленной формы).
    Не измерено (приёмка 11.12): угол, который у НЕкруглой формы найти не удалось (нет второй боковой грани / нет боковых граней) — это НЕ «годна», проверка кладёт его в «не проверено».
    Круглое — по контуру плана (`круглое`, `is_round`), не по анизотропии граней; у круглого углов перед–бок/перед–верх нет — не отказ и не «не измерено»."""
    why, unm = [], []
    tol, tmax = float(R.get('angle_tol', 2.0)), float(R.get('tilt_max', 1.0))
    rnd = ang['круглое'] if 'круглое' in ang else ang.get('анизотропия', 1.0) < ANISO_MIN
    if not rnd:
        if ang.get('перед_бок') is None:
            unm.append('перед–бок не измерен: нет второй боковой грани под углом ≥ 40° к первой с долей ≥ 5 % площади')
        elif abs(ang['перед_бок'] - 90.0) > tol:
            why.append(f'углы формы косые: перед–бок {ang["перед_бок"]}° (нужно 90 ± {tol:g}) (forma_pryamo.py)')
        if ang.get('перед_верх') is None:
            unm.append('перед–верх не измерен: боковых граней не нашли')
        elif ang.get('доля_верха', 0) >= TOP_SHARE_MIN and abs(ang['перед_верх'] - 90.0) > tol:
            why.append(f'углы формы косые: перед–верх {ang["перед_верх"]}° (нужно 90 ± {tol:g}) (forma_pryamo.py)')
    if straightened and ang.get('доля_верха', 0) >= TOP_SHARE_MIN and ang['верх_от_горизонта'] > tmax:
        why.append(f'форма наклонена: верх от горизонта {ang["верх_от_горизонта"]}° (не больше {tmax:g})')
    return why, unm


def stretch_ok(size, target, limit=0.40):
    """Растяжка по оси после выпрямления: больше (1+limit) или сжатие меньше (1−limit)? → (ok, масштабы, причина).
    Сравнение относительно равного масштаба (среднее геометрическое), как в razmer.fit: форма не должна меняться больше чем на 40 % по оси."""
    s = np.asarray(target, float) / np.maximum(np.asarray(size, float), 1e-9)
    ratio = s / float(np.exp(np.log(s).mean()))
    bad = [i for i in range(3) if ratio[i] > 1 + limit or ratio[i] < 1 - limit]
    why = ''
    if bad:
        why = 'по оси ' + ', '.join('ШВГ'[i] + f' ×{ratio[i]:.2f}' for i in bad) + f' форму надо менять больше чем на {int(limit * 100)} % — брак «заново», не растягиваем'
    return (not bad), s, why
