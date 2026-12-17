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
PARALLEL_TOL = 10.0            # противоположные грани коробки: непараллельность больше этого — отказ (клин: Сайрис обувница 14°); 5–10° — «глазом» (Орматек шкаф-купе, Велди, Неста, Трейвис — директору на глаз)
PARALLEL_EYE = 5.0
PLAN_FILL_ROTATE = 0.70        # поворот плана по наименьшему прямоугольнику — от этого заполнения (Могенс 0,71); «свободная форма» для углов — ниже PLAN_FILL_MIN
PLAN_FILL_MIN = 0.75          # заполнение наименьшего прямоугольника плана: ниже — свободная форма (трапеция, столешница-«амёба»), прямоугольник плана не опора
PLAN_YAW_MAX = 3.0             # поворот плана после выпрямления больше этого — «глазом» (предмет стоит не фасадом вперёд)
YAW_EYE_DEG = 40.0            # поворот больше этого — «какая грань перёд» решает глаз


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


def plan_mar(V):
    """Наименьший прямоугольник плана (вид сверху, оси X и Z) по выпуклой оболочке: → (поворот°, в (−45, 45], заполнение). Заполнение = площадь оболочки / площадь прямоугольника:
    у ящика ≈ 1, у трапеции и свободной столешницы заметно меньше. Поворот — на сколько повёрнут план относительно осей мира (правило директора 11.12: выравнивать по наименьшему прямоугольнику плана)."""
    V = np.asarray(V, float)
    xz = V[:, [0, 2]]
    d = float(np.ptp(xz, axis=0).max())
    if d <= 0:
        return 0.0, 0.0
    q = np.unique(np.round(xz / d * 4000).astype(np.int64), axis=0).astype(float)
    H = _hull2d(q)
    if len(H) < 3:
        return 0.0, 0.0
    A = 0.5 * abs(float(np.dot(H[:, 0], np.roll(H[:, 1], -1)) - np.dot(H[:, 1], np.roll(H[:, 0], -1))))
    best = None
    E = np.roll(H, -1, axis=0) - H
    for e in E:
        L = float(np.hypot(*e))
        if L <= 0:
            continue
        u = e / L
        w = np.array([-u[1], u[0]])
        a, b = H @ u, H @ w
        area = float((a.max() - a.min()) * (b.max() - b.min()))
        if best is None or area < best[0]:
            best = (area, float(np.degrees(np.arctan2(u[1], u[0]))))
    if best is None or best[0] <= 0:
        return 0.0, 0.0
    yaw = (best[1] + 45.0) % 90.0 - 45.0
    return yaw, min(1.0, A / best[0])


def role_kind(role, name, R):
    """Вид мебели для сторожа углов (правила директора 11.12): 'eye' — углы неприменимы (лампа, спинка стула): «глазом», не отказ; 'soft' — мягкая мебель: допуск angle_tol_soft; иначе None.
    Слово роли/названия с начала: «стол» — да, «настольная лампа» — только лампа."""
    import re
    toks = re.findall(r'[а-яёa-z]+', ((role or '') + ' ' + (name or '')).lower())
    for kind, key in (('eye', 'eye_roles'), ('soft', 'soft_roles')):
        if any(t.startswith(w) for t in toks for w in R.get(key, [])):
            return kind
    if any(t.startswith(w) for t in toks for w in R.get('corpus_roles', [])):
        return 'corpus'                                                              # корпусная мебель: единый список в rules (corpus_roles), перед–верх — строго
    return 'other'                                                                   # сиденья/неизвестное: наклон «верх» законен (спинка, подлокотник) — не отказ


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
    z = np.sum(w * np.exp(4j * th)) if w.sum() > 0 else 0j
    info['анизотропия'] = round(float(abs(z) / w.sum()), 3) if w.sum() > 0 else 0.0
    yaw = None
    if w.sum() > 0 and info['анизотропия'] >= ANISO_MIN:
        yaw = float(np.degrees(np.angle(z)) / 4.0)       # (−45, 45]: наименьший поворот — «перед» не теряется
    else:                                                # поворот в плане (правило директора 11.12, п.1): граней-опоры нет — выравниваем по наименьшему прямоугольнику плана
        myaw, fill = plan_mar(V @ R.T)
        if fill >= PLAN_FILL_ROTATE and plan_circularity(V @ R.T) < ROUND_CIRC_MIN:
            yaw = -myaw                                   # азимут нормали грани = −направление ребра плана
            info['по_плану'] = round(fill, 3)
        else:
            info['не_вращали'] = 'нет боковых граней' if w.sum() <= 0 else 'круглое/органика — поворот не снимаем'
            return R, info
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


def _axes(n, a):
    """Три оси коробки по нормалям граней: → (top, доля_верха, s1, s2). s1 — самая большая боковая грань («перёд»), s2 — вторая боковая под углом ≥ 40° к первой с долей ≥ 5 % (или None)."""
    top, tsh = top_axis(n, a)
    side = []
    for az in range(0, 180, 12):
        for el in (-12, 0, 12):
            d0 = [np.cos(np.radians(az)) * np.cos(np.radians(el)), np.sin(np.radians(el)), np.sin(np.radians(az)) * np.cos(np.radians(el))]
            d, sh = _peak(n, a, d0)
            if abs(d[1]) < 0.45 and sh > 0:
                side.append((sh, d))
    side.sort(key=lambda x: -x[0])
    if not side:
        return top, tsh, None, None, side
    s1 = side[0]
    s2 = next((s for s in side if abs(s[1] @ s1[1]) < 0.77 and s[0] > 0.05), None)
    return top, tsh, s1[1], (None if s2 is None else s2[1]), side


def _ang(u, v):
    return round(float(np.degrees(np.arccos(min(1.0, abs(float(u @ v)))))), 2)


def _nonparallel(side, s, min_share=0.04):
    """Противоположные грани коробки не параллельны (трапеция/клин в плане): другой пик нормалей на той же оси (4–25° от s) с долей площади ≥ min_share. Нормали противоположных граней
    складываются в одну ось знаком (|n·d|), поэтому у параллельных пик один; у трапеции — два, отстоящих на угол клина. → наибольший такой угол, ° (0 — нет)."""
    best = 0.0
    for sh, d in side:
        c = abs(float(np.asarray(d) @ s))
        if sh >= min_share and 0.906 < c < 0.9976:
            best = max(best, float(np.degrees(np.arccos(min(1.0, c)))))
    return round(best, 2)


def klin_az_el(side, s, min_share=0.04):
    """Тот же наибольший «клин» оси s, что даёт `_nonparallel`, но разложенный: на сколько разошлись противоположные грани по АЗИМУТУ (в плане — трапеция, настоящий клин)
    и по НАКЛОНУ к горизонту (в профиле — усечённая пирамида/конус опоры). → {'клин', 'az', 'el_s', 'el_d'} (el_s/el_d — наклон оси s и второй грани после совмещения знаков) или None."""
    s = np.asarray(s, float)
    el_s = float(np.degrees(np.arcsin(np.clip(s[1], -1.0, 1.0))))
    best = None
    for sh, d in side:
        d = np.asarray(d, float)
        c = float(d @ s)
        if sh < min_share or not (0.906 < abs(c) < 0.9976):
            continue
        if c < 0:
            d = -d
        p, q = d[[0, 2]], s[[0, 2]]
        pn, qn = float(np.linalg.norm(p)), float(np.linalg.norm(q))
        if pn < 1e-6 or qn < 1e-6:
            continue
        w = float(np.degrees(np.arccos(min(1.0, abs(c)))))
        if best is None or w > best['клин']:
            best = {'клин': round(w, 2), 'az': round(float(np.degrees(np.arccos(np.clip(float(p @ q) / (pn * qn), -1.0, 1.0)))), 2),
                    'el_s': round(el_s, 2), 'el_d': round(float(np.degrees(np.arcsin(np.clip(d[1], -1.0, 1.0)))), 2)}
    return best


def suzhenie_sloi(V, nl=40, min_run=0.35, resid=0.03):
    """Сужение опоры по слоям высоты — для конуса и овального основания, где у боковых нормалей нет двух чётких пиков (у Саймона Орех пики 0,04 доли и пара граней не находится).
    V — выпрямленная сетка (верх — по y; плана — x и z). Для каждой горизонтальной оси берём край (мин и макс по оси) в слоях высоты и ищем от низа самый длинный участок, где оба края
    ложатся на прямую (отклонение ≤ resid ширины): опора с постоянным наклоном стенок. → {'перед'|'бок': {'lo': наклон левой стенки°, 'hi': правой°, 'доля': доля высоты участка}}; наклон > 0 —
    стенка идёт внутрь вверх. Ось «перед» — z, «бок» — x (план выпрямлен). Решение «симметрично ли» — в taper_osi."""
    V = np.asarray(V, float)
    out = {}
    if len(V) < 200:
        return out
    y = V[:, 1]
    H = float(np.ptp(y))
    if H <= 1e-9:
        return out
    b = np.clip(((y - y.min()) / H * nl).astype(int), 0, nl - 1)
    yc = (np.arange(nl) + 0.5) / nl * H
    for ax, name in ((2, 'перед'), (0, 'бок')):
        lo = np.full(nl, np.nan)
        hi = np.full(nl, np.nan)
        for i in range(nl):
            m = b == i
            if m.sum() >= 8:
                lo[i], hi[i] = V[m, ax].min(), V[m, ax].max()
        best = None
        for i0 in range(0, 4):
            if np.isnan(lo[i0]):
                continue
            j = i0 + 3
            run = None
            while j < nl and not np.isnan(lo[j]) and not np.isnan(lo[i0:j + 1]).any():
                x = yc[i0:j + 1]
                pl, ph = np.polyfit(x, lo[i0:j + 1], 1), np.polyfit(x, hi[i0:j + 1], 1)
                wbar = float(np.mean(hi[i0:j + 1] - lo[i0:j + 1]))
                if max(np.abs(np.polyval(pl, x) - lo[i0:j + 1]).max(), np.abs(np.polyval(ph, x) - hi[i0:j + 1]).max()) > resid * wbar:
                    break
                run = (j, pl[0], ph[0])
                j += 1
            if run and (best is None or run[0] - i0 > best[0]):
                best = (run[0] - i0 + 1, run[1], run[2])
        if best and best[0] / nl >= min_run:
            out[name] = {'lo': round(float(np.degrees(np.arctan(best[1]))), 2), 'hi': round(float(np.degrees(np.arctan(-best[2]))), 2), 'доля': round(best[0] / nl, 2)}
    return out


def taper_osi(ang, R):
    """Оси, где «клин» граней — на деле СИММЕТРИЧНОЕ сужение стенок (опора стола — усечённая пирамида или конус: фото и модель совпадают, сужение — дизайн, не брак).
    Признак: противоположные грани разошлись только по наклону (азимут ≤ taper_az_max), на taper_min…taper_max °, и симметрично (наклоны равны по величине, обе стенки
    «смотрят» вверх либо обе вниз: |el_s + el_d| ≤ taper_sym_tol). Трапеция в плане (азимут разошёлся) и клин в профиле (одна стенка вертикальна) сюда не попадают. Выключатель — `taper_ok`
    (выкл. по умолчанию: правило проверяется на первом столе с опорой-конусом). → {'перед': сужение°, 'бок': сужение°} (пусто — выключено или не наш случай)."""
    out = {}
    if not R.get('taper_ok'):
        return out
    for ax in ('перед', 'бок'):
        k = ang.get('клин_' + ax)
        if not k:
            continue
        el = abs(k['el_d'] - k['el_s'])
        if k['az'] <= float(R.get('taper_az_max', 3.0)) and float(R.get('taper_min', 4.0)) <= el <= float(R.get('taper_max', 24.0)) \
                and abs(k['el_s'] + k['el_d']) <= float(R.get('taper_sym_tol', 2.5)):
            out[ax] = round(el, 2)
    for ax, t in (ang.get('сужение_опоры') or {}).items():
        k = ang.get('клин_' + ax)
        if ax in out or (k and k['az'] > float(R.get('taper_az_max', 3.0))):          # клин с разошедшимся азимутом — трапеция в плане, не сужение: опору-конус под ней не засчитываем
            continue
        th = (t['lo'] + t['hi']) / 2
        if float(R.get('taper_min', 4.0)) / 2 <= th <= float(R.get('taper_max_side', 18.0)) and min(t['lo'], t['hi']) > 0 and abs(t['lo'] - t['hi']) <= float(R.get('taper_sym_tol', 2.5)):
            out[ax] = round(2 * th, 2)
    return out


STOL_VERH_DOLYA = 0.08         # столешница — грани вверх не ниже этой доли высоты от самой верхней (пороги — rules/forma-check.json: pryamo)
STOL_PERIMETR_MIN = 0.12       # боковая кромка столешницы — прямой участок не меньше этой доли периметра контура


def bok_po_stoleshnice(V, F, top, s1, R=None):
    """Нет второй боковой грани (стол на опорах): боковую кромку даёт контур плана столешницы. → единичная нормаль боковой кромки (в плоскости верха) или None
    (кромки под углом ≥ 40° к «переду» нет — круглая, овальная, свободная столешница)."""
    R = R or {}
    V, F = np.asarray(V, float), np.asarray(F)
    t = top / np.linalg.norm(top)
    u = s1 - t * float(s1 @ t)
    u = u / np.linalg.norm(u)
    w = np.cross(t, u)
    c = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    l = np.linalg.norm(c, axis=1)
    h = V @ t
    verh = (l > 1e-12) & (np.abs(c @ t) > np.cos(np.radians(10)) * l)
    if not verh.any():
        return None
    hf = h[F].mean(1)
    verh &= hf >= hf[verh].max() - float(R.get('stoleshnica_verh_dolya', STOL_VERH_DOLYA)) * float(np.ptp(h))
    P = V[np.unique(F[verh])]
    H = _hull2d(np.c_[P @ u, P @ w])
    if len(H) < 3:
        return None
    E = np.roll(H, -1, axis=0) - H
    dl = np.hypot(E[:, 0], E[:, 1])
    ang = np.degrees(np.arctan2(-E[:, 0], E[:, 1])) % 180.0          # нормаль ребра в осях (перёд u, бок w)
    best = (0.0, None)
    for a0 in np.arange(40.0, 140.01, 1.0):
        k = np.abs(ang - a0) <= 4.0
        if dl[k].sum() > best[0]:
            best = (float(dl[k].sum()), k)
    if best[1] is None or best[0] < float(R.get('stoleshnica_perimetr_min', STOL_PERIMETR_MIN)) * float(dl.sum()):
        return None
    a = np.radians(float(np.average(ang[best[1]], weights=dl[best[1]])))
    return np.cos(a) * u + np.sin(a) * w


def angles(V, F, R=None):
    """Углы формы: перед–бок, перед–верх, бок–верх (сдвиг в плоскости фасада: кромки фасада наклонены вбок), верх от горизонта (°). Нормали — из вершин. None — не нашли пару боковых граней."""
    n, a = normals_area(V, F)
    top, tsh, s1, s2, side = _axes(n, a)
    circ = plan_circularity(V)
    out = {'верх_от_горизонта': round(float(np.degrees(np.arccos(min(1.0, abs(top[1]))))), 2), 'доля_верха': round(tsh, 3), 'перед_бок': None, 'перед_верх': None, 'бок_верх': None, 'анизотропия': 0.0,
           'круглость_плана': round(circ, 3), 'круглое': bool(circ >= ROUND_CIRC_MIN)}
    myaw, mfill = plan_mar(V)
    out['поворот_плана'] = round(myaw, 2)
    out['заполнение_плана'] = round(mfill, 3)
    hz = np.abs(n[:, 1]) < 0.5
    if hz.any() and a[hz].sum() > 0:                      # у круглого (лампа, пуф) боковые грани «во все стороны» — углов перед–бок и перед–верх у него нет
        out['анизотропия'] = round(float(abs(np.sum(a[hz] * np.exp(4j * np.arctan2(n[hz, 0], n[hz, 2])))) / a[hz].sum()), 3)
    if s1 is None:
        return out
    out['перед_верх'] = _ang(s1, top)
    out['непараллельно_перед'] = _nonparallel(side, s1)
    out['клин_перед'] = klin_az_el(side, s1)
    out['сужение_опоры'] = suzhenie_sloi(V)
    if s2 is not None:
        out['перед_бок'] = _ang(s1, s2)
        out['бок_верх'] = _ang(s2, top)
        out['непараллельно_бок'] = _nonparallel(side, s2)
        out['клин_бок'] = klin_az_el(side, s2)
    elif not out['круглое']:
        sk = bok_po_stoleshnice(V, F, top, s1, R)
        if sk is not None:
            out['перед_бок'] = _ang(s1, sk)
            out['перед_бок_по'] = 'контур столешницы'
    return out


def affine_fix(V, F, max_deg=8.0):
    """Аффинная правка косой КОРОБКИ: три измеренные оси (перёд, бок, верх) приводим к прямым углам. V уже выпрямлена `orientation` (верх ≈ +Y, грани ≈ по осям).
    → (A 3×3, info) или (None, причина). Новые координаты = (n_x·v, t·v, n_z·v): плоскости граней остаются теми же, меняются только углы между ними, размеры «грань–грань» сохраняются.
    Отказ (None): ось не найдена, доля верха < 8 %, любой из трёх углов отклоняется от 90° больше max_deg, оси перёд и бок попадают на одну ось мира. Мягкую/органичную мебель вызывающий код сюда не пускает (роли в rules)."""
    n, a = normals_area(V, F)
    top, tsh, s1, s2, side = _axes(n, a)
    if s1 is None or s2 is None:
        return None, 'не нашли две боковые грани'
    if tsh < TOP_SHARE_MIN:
        return None, f'верхняя грань мала ({tsh:.2f} < {TOP_SHARE_MIN})'
    wedge = max(_nonparallel(side, s1), _nonparallel(side, s2))
    if wedge > PARALLEL_EYE:
        return None, f'противоположные грани не параллельны ({wedge}° > {PARALLEL_EYE:g}°) — клин/трапеция, аффинно не лечится'
    dev = {'перед_бок': abs(_ang(s1, s2) - 90.0), 'перед_верх': abs(_ang(s1, top) - 90.0), 'бок_верх': abs(_ang(s2, top) - 90.0)}
    worst = max(dev.values())
    if worst > max_deg:
        return None, f'угол отклоняется на {worst:.1f}° (предел {max_deg:g}°)'
    ax = []
    for s in (s1, s2):
        i = 0 if abs(s[0]) >= abs(s[2]) else 2
        ax.append((i, s if s[i] > 0 else -s))
    if ax[0][0] == ax[1][0]:
        return None, 'перёд и бок на одной оси мира'
    rows = {ax[0][0]: ax[0][1], ax[1][0]: ax[1][1]}
    t = top if top[1] > 0 else -top
    A = np.array([rows[0], t, rows[2]], float)
    if np.linalg.det(A) <= 0.5:
        return None, 'правка зеркалит или схлопывает форму'
    return A, {'снято_отклонение': {k: round(v, 2) for k, v in dev.items()}, 'наибольшее': round(worst, 2)}


def guard(ang, R, straightened=False, kind=None, naklon_k_polu=None):
    """→ (отказы, не_измерено). Отказы: перед–бок, перед–верх и бок–верх 90 ± tol; верх от горизонта ≤ tilt_max (только у выпрямленной формы).
    Не измерено (приёмка 11.12): угол, который у НЕкруглой формы найти не удалось (нет второй боковой грани / нет боковых граней) — это НЕ «годна», проверка кладёт его в «не проверено».
    Круглое — по контуру плана (`круглое`, `is_round`), не по анизотропии граней; у круглого перед–бок/бок–верх нет, перед–верх меряем: отклонение больше tol — запись «глазом: …» в не_измерено (не отказ и не «годна»; приёмка 11.12)."""
    why, unm = [], []
    tol, tmax = float(R.get('angle_tol', 2.0)), float(R.get('tilt_max', 1.0))
    if kind == 'soft':                                                              # мягкая мебель: отказ с 87,5–88° слишком строг (диван Кела, кресло Телсо; директор 11.12, п.4)
        tol = float(R.get('angle_tol_soft', 3.0))
    rnd = ang['круглое'] if 'круглое' in ang else ang.get('анизотропия', 1.0) < ANISO_MIN
    nenuzhen = kind in ('soft', 'eye')                  # мягкая мебель, стул, лампа: боковых граней по природе нет — отсутствие угла не «не измерено»
    tap = taper_osi(ang, R)                              # симметричное сужение стенок опоры (taper_ok): отклонение угла и «клин» — не брак, решает глаз
    tap_used = []

    def po_suzheniyu(ax, key):
        """Отклонение угла `key` целиком объясняется сужением стенок по оси ax (стенка наклонена на половину сужения)."""
        if ax in tap and ang.get(key) is not None and abs(abs(ang[key] - 90.0) - tap[ax] / 2) <= tol:
            tap_used.append(ax)
            return True
        return False

    if nenuzhen and ang.get('перед_бок_по'):            # мягкое и стул: «кромка столешницы» — не их мерка (неприменимо)
        ang = dict(ang, перед_бок=None)

    def po_polu():
        """Наклон верха к полу (модель стоит на точках касания опор) — мера там, где угла «перед–верх» от боковой грани нет или он случаен (круглое)."""
        if naklon_k_polu <= tol:
            return
        unm.append(f'глазом: верх наклонён к полу на {naklon_k_polu}° (больше {tol:g}°) — решает глаз')     # новая мерка брак не добавляет
    if not rnd:
        if ang.get('перед_бок') is None:
            if not nenuzhen:
                unm.append('перед–бок не измерен: нет второй боковой грани под углом ≥ 40° к первой с долей ≥ 5 % площади')
        elif abs(ang['перед_бок'] - 90.0) > tol and ang.get('перед_бок_по'):
            unm.append(f'глазом: перед–бок по кромке столешницы {ang["перед_бок"]}° (нужно 90 ± {tol:g}) — решает глаз')     # мерка по контуру приближённая: брак не ставит
        elif abs(ang['перед_бок'] - 90.0) > tol:
            why.append(f'углы формы косые: перед–бок {ang["перед_бок"]}° (нужно 90 ± {tol:g}) (forma_pryamo.py)')
        if ang.get('перед_верх') is None:
            if naklon_k_polu is not None:
                po_polu()
            elif not nenuzhen:
                unm.append('перед–верх не измерен: боковых граней не нашли')
        elif ang.get('доля_верха', 0) >= TOP_SHARE_MIN and abs(ang['перед_верх'] - 90.0) > tol and not po_suzheniyu('перед', 'перед_верх'):
            why.append(f'углы формы косые: перед–верх {ang["перед_верх"]}° (нужно 90 ± {tol:g}) (forma_pryamo.py)')
        if ang.get('бок_верх') is not None and ang.get('доля_верха', 0) >= TOP_SHARE_MIN and abs(ang['бок_верх'] - 90.0) > tol and not po_suzheniyu('бок', 'бок_верх'):      # сдвиг в плоскости фасада: кромки фасада наклонены вбок (комод Изи, приёмка 11.12)
            why.append(f'углы формы косые: бок–верх {ang["бок_верх"]}° (нужно 90 ± {tol:g}) (forma_pryamo.py)')
        if not nenuzhen and ang.get('доля_верха', 0) < TOP_SHARE_MIN and (ang.get('перед_верх') is not None or ang.get('бок_верх') is not None):     # верх мал: проверки по верху молча не пропускаем (приёмка 70, P2)
            unm.append(f'перед–верх и бок–верх не измерены: верхняя грань мала (доля {ang.get("доля_верха", 0):.2f} < {TOP_SHARE_MIN:g}); наклон верха от горизонта тоже не проверен')
    elif naklon_k_polu is not None:
        po_polu()
    elif ang.get('перед_верх') is not None and ang.get('доля_верха', 0) >= TOP_SHARE_MIN and abs(ang['перед_верх'] - 90.0) > tol:
        unm.append(f'глазом: перед–верх {ang["перед_верх"]}° у круглой формы (больше {tol:g}°) — спинка и конус ножки у стула наклонены законно, решает глаз')
    free = (not rnd) and ang.get('заполнение_плана', 1.0) < PLAN_FILL_MIN         # свободная форма плана (трапеция, столешница-«амёба»): прямоугольник плана не опора
    if kind in ('soft', 'eye', 'other'):                                             # сиденья и мягкая мебель: спинка/подлокотник наклонены законно — перед–верх и бок–верх «глазом», не отказ (приёмка b9a82fdfa, P1)
        top_w = [w for w in why if 'перед–верх' in w or 'бок–верх' in w]
        unm.extend('глазом: ' + w.replace('углы формы косые: ', 'углы ') for w in top_w)
        why = [w for w in why if w not in top_w]
    worst = max([abs(ang[k] - 90.0) for k in ('перед_бок', 'перед_верх', 'бок_верх') if ang.get(k) is not None] or [0.0])
    free_eye = free and bool(R.get('free_eye')) and worst <= float(R.get('free_eye_max_dev', 15.0))   # «глазом» — только при умеренном перекосе: 45° у свободной формы — по-прежнему отказ
    if kind == 'eye' or free_eye:           # углы неприменимы (лампа, спинка стула, свободная столешница): «глазом», не отказ (директор 11.12, п.3)
        unm.extend('глазом: ' + w.replace('углы формы косые: ', 'углы ') for w in why if w.startswith('углы формы косые'))
        why = [w for w in why if not w.startswith('углы формы косые')]
    wedge0 = max(ang.get('непараллельно_перед', 0.0), ang.get('непараллельно_бок', 0.0))
    wedge = max(0.0 if 'перед' in tap else ang.get('непараллельно_перед', 0.0), 0.0 if 'бок' in tap else ang.get('непараллельно_бок', 0.0))
    if tap and (tap_used or wedge < wedge0) and (not rnd) and kind != 'eye':
        unm.append('глазом: стенки опоры сужаются симметрично (' + ', '.join(f'{v:g}° между противоположными гранями' for v in tap.values())
                   + ') — усечённая пирамида или конус, не клин; перед–верх и параллельность граней по этой оси не мерим, решает глаз')
    if (not rnd) and not free and kind != 'eye' and float(R.get('parallel_eye', PARALLEL_EYE)) < wedge <= float(R.get('parallel_tol', PARALLEL_TOL)):
        unm.append(f'глазом: противоположные грани не параллельны на {wedge}° (от {R.get("parallel_eye", PARALLEL_EYE):g}° до отказа {R.get("parallel_tol", PARALLEL_TOL):g}°) — слабый клин, решает глаз')
    if (not rnd) and not free and kind != 'eye' and wedge > float(R.get('parallel_tol', PARALLEL_TOL)):       # трапеция/клин: противоположные грани не параллельны — отказ (Сайрис обувница 14°; директор 11.12)
        why.append(f'форма клином: противоположные грани не параллельны на {wedge}° (допуск {R.get("parallel_tol", PARALLEL_TOL):g}°) (forma_pryamo.py)')
    if (not rnd) and not free and abs(ang.get('поворот_плана', 0.0)) > float(R.get('plan_yaw_max', PLAN_YAW_MAX)) and ang.get('заполнение_плана', 0) >= PLAN_FILL_MIN:
        unm.append(f'глазом: план повёрнут на {ang["поворот_плана"]}° относительно осей — предмет стоит не фасадом вперёд (допуск {R.get("plan_yaw_max", PLAN_YAW_MAX):g}°)')
    tilt = ang['верх_от_горизонта']
    if straightened and ang.get('доля_верха', 0) >= TOP_SHARE_MIN and kind in ('soft', 'eye', 'other') and tmax < tilt <= float(R.get('tilt_eye_max', tmax)):
        unm.append(f'глазом: верх от горизонта {tilt}° (больше {tmax:g}°, до отказа {R.get("tilt_eye_max", tmax):g}°) — сиденье, спинка/сиденье наклонены законно, решает глаз')
    elif straightened and ang.get('доля_верха', 0) >= TOP_SHARE_MIN and tilt > tmax:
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
