#!/usr/bin/env python3
"""Общий шаг «сначала ровно, потом размер» для готовых моделей (T-20261211-razmer, директор 11.12).

Причина шага: нейросеть строит модель в рамке камеры снимка — она наклонена (до ~10°; у стола 36°). Если три масштаба (ширина, высота,
глубина карточки) наложить на ещё наклонённую модель, а поворот сделать потом, габарит после поворота расходится с карточкой на 10–15 см
(стол 140×74×60 → 140×61×65), а стенки остаются с перекосом. Верный порядок: снять прежние масштабы → выровнять по нижней грани → масштабировать по карточке.

Правило (общее, без артикулов и чисел под товар):
  1. прежние неравные масштабы узлов снимаются (остаётся равный — квантование gltfpack): форма берётся такой, какой её дала нейросеть;
  2. низ — самая большая плоская нижняя грань выпуклой оболочки; поворот минимальный, делает её горизонтальной (рыскание не трогаем: «перёд» остаётся);
     грань неясная (доля < BOTTOM_SHARE: круглое, мягкое, ножки) — модель НЕ поворачиваем, отказ с причиной (пометка);
  3. после поворота — ширина (X), высота (Y), глубина (Z) = карточка по осям мира; низ на y=0, центр по x и z;
  4. всё впечатывается в вершины и нормали (нормали — обратным транспонированным); UV, текстуры и цвет не меняются: перекраска не нужна;
  5. сторож на выходе читает файл заново: габарит по вершинам против карточки ≤ GUARD_SIZE по каждой стороне и низ ровный ≤ GUARD_TILT_DEG;
     нарушение — отказ с причиной, выходной файл не создаётся.
Карточка с переставленными осями (сходится только в порядке Г-В-Ш) или растяжка по оси больше STRETCH_LIMIT — отказ «проверить»: не тянем молча.

  mesh_rovno_razmer.py <in.glb> <out.glb> --cm Ш В Г [--role роль] [--force-level] [--json отчёт.json]
  mesh_rovno_razmer.py --selftest
Выход: 0 — готово; 2 — отказ (причина в отчёте). Нужны numpy, scipy; для сжатых (meshopt/квантованных) моделей и для упаковки — gltfpack."""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_c_glb as G  # noqa: E402
import mesh_c_pose as P  # noqa: E402

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'mesh-razmer.json')


def _rules():
    """Числа шага — одно место: rules/mesh-razmer.json (нет файла — прежние значения)."""
    try:
        with open(RULES_PATH, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


_R = _rules()
GUARD_SIZE = float(_R.get('guard_size', 0.03))          # габарит по вершинам против карточки, по каждой стороне
GUARD_TILT_DEG = float(_R.get('guard_tilt_deg', 1.0))   # низ после шага ровный
LEVEL_ITER = 4            # доворотов низа по виду после масштаба
GUARD_YAW_DEG = float(_R.get('guard_yaw_deg', 2.0))     # поворот в плане по вертикальным граням после шага
GUARD_ANG_DEG = float(_R.get('guard_angle_deg', 2.0))   # угол между главными направлениями граней: 90 ± это
ANGLE_WORSE_DEG = float(_R.get('angle_worse_deg', 2.0))  # угол после хуже исходного больше чем на это — отказ
LEAN_ROLES = tuple(_R.get('lean_roles', ['стол', 'стул']))              # типы с прямыми стойками: наклон стоек вбок снимается
LEAN_FIX_MIN_DEG = float(_R.get('lean_fix_min_deg', 1.5))               # меньше — шум, не правим
LEAN_REFUSE_DEG = float(_R.get('lean_refuse_deg', 5.0))                 # больше — отказ, форма переделывается
LEAN_ZONE = tuple(_R.get('lean_zone', [0.04, 0.40]))                    # нижняя зона высоты, где только стойки/ножки
LEAN_COHERENCE = float(_R.get('lean_coherence', 0.75))                  # стойки завалены вместе (одно направление), а не разведены: |среднее| / средняя длина
LEGS_ROLES = tuple(_R.get('legs_roles', ['стул', 'кресло']))            # круглое сиденье: поворот в плане по ножкам и спинке
FEET_ZONE = float(_R.get('feet_zone', 0.08))                            # «ножки» = облако у пола, доля высоты
LEGS_BACK_TOL = float(_R.get('legs_back_tol_deg', 20.0))                # ножки и спинка расходятся больше — «не измерено»
REAR_NARROW_MAX = float(_R.get('rear_narrow_max', 0.05))                # зад уже переда больше — отказ, новая форма
REAR_FILL_MIN = float(_R.get('rear_fill_min', 0.80))                    # «прямоугольный»: заполнение плана не меньше
REAR_EDGE = float(_R.get('rear_edge', 0.12))                            # ширину сравниваем на этой доле глубины от задней и передней кромок
REAR_SKIP_ROLES = tuple(_R.get('rear_skip_roles', ['стул', 'стол', 'кресло', 'лампа', 'вешалка']))   # ножки/стойки: контур плана — не корпус
STRETCH_LOOK = float(_R.get('stretch_look', 0.40))      # растяжка больше — «проверить» (файл есть, смотрим глазом)
FACES_SHARE_MIN = 0.10     # доля вертикальных граней по площади: меньше — план «не измерено»
FACES_R_MIN = 0.30         # концентрация направлений граней: меньше — круглое/без порядка, «не измерено»
PLAN_YAW_FIX_MIN = 0.3     # меньший поворот в плане не правим (шум)
PLAN_ANG_FIX_MIN = 0.3     # меньший скос не правим
PLAN_ANG_FIX_MAX = 15.0    # скос больше — это форма, а не ошибка камеры: не правим, сторож скажет
BOTTOM_SHARE = 0.75        # доля нижней грани среди нижних граней: меньше — низ неясен, не поворачиваем
LEVEL_MIN_DEG = 0.2        # меньший наклон не поворачиваем (шум)
STRETCH_LIMIT = float(_R.get('stretch_refuse', 0.60))   # растяжка по оси больше (от общего равного масштаба) — отказ, файла нет
NO_LEVEL_ROLES = ('ковёр', 'картина', 'зеркало')     # плоскости с фото — не наши меши
DOWN = np.array([0.0, -1.0, 0.0])
GLTFPACK = shutil.which('gltfpack') or os.path.expanduser('~/.local/bin/gltfpack')


# ---------------- геометрия ----------------
def bottom(v, sample=60000):
    """Нижняя грань выпуклой оболочки: (нормаль «вниз» единичная, наклон в градусах от вертикали, доля среди нижних граней)."""
    from scipy.spatial import ConvexHull
    p = np.asarray(v, float)
    p = p[:: max(1, len(p) // sample)]
    h = ConvexHull(p)
    tri = p[h.simplices]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    nrm = h.equations[:, :3]
    ids = np.where(nrm @ DOWN > math.cos(math.radians(45)))[0]
    if not len(ids):
        return DOWN.copy(), 0.0, 0.0
    top = ids[np.argsort(area[ids])[::-1][:80]]
    best = max((ids[nrm[ids] @ nrm[i] > math.cos(math.radians(4))] for i in top), key=lambda c: area[c].sum())
    n = (nrm[best] * area[best][:, None]).sum(0)
    n /= np.linalg.norm(n)
    return n, math.degrees(math.acos(float(np.clip(n @ DOWN, -1, 1)))), float(area[best].sum() / area[ids].sum())


def bottom_min_tilt(v, sample=60000, share=0.30):
    """Наклон ближайшей к горизонту ЗНАЧИМОЙ нижней грани (площадь ≥ share от наибольшей), °. У цоколя/ножек несколько почти параллельных нижних граней (разброс 2–3°):
    предмет стоит ровно, если ровна любая из существенных, — какая из них «наибольшая» после упаковки/неравного масштаба, случайно (Брисон 864005). -> (наклон, число значимых граней)."""
    from scipy.spatial import ConvexHull
    p = np.asarray(v, float)
    p = p[:: max(1, len(p) // sample)]
    h = ConvexHull(p)
    tri = p[h.simplices]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    nrm = h.equations[:, :3]
    ids = np.where(nrm @ DOWN > math.cos(math.radians(45)))[0]
    if not len(ids):
        return 0.0, 0
    cl = []
    for i in ids[np.argsort(area[ids])[::-1][:80]]:
        c = ids[nrm[ids] @ nrm[i] > math.cos(math.radians(1.0))]
        n = (nrm[c] * area[c][:, None]).sum(0)
        n /= np.linalg.norm(n)
        cl.append((float(area[c].sum()), math.degrees(math.acos(float(np.clip(n @ DOWN, -1, 1))))))
    top = max(a for a, _ in cl)
    good = [t for a, t in cl if a >= share * top]
    return min(good), len(good)


def rot_to_down(n):
    """Минимальный поворот, переводящий нормаль n в «вниз» (Родриг)."""
    n = np.asarray(n, float) / np.linalg.norm(n)
    ax = np.cross(n, DOWN)
    K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
    return np.eye(3) + K + K @ K / (1 + float(n @ DOWN))


def faces_dirs(v, f):
    """Направления вертикальных граней в плане (оси x, z). -> None («не измерено»: круглое / граней мало / нет порядка) или словарь:
    yaw — поворот главного направления к осям, градусы (−45…45); R — концентрация (0…1); a1, a2 — направления двух главных семейств граней
    (нормаль в плане, рад) или None; ang — угол между ними, градусы (0…90), или None."""
    v = np.asarray(v, float)
    t = v[f]
    cr = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ar = np.linalg.norm(cr, axis=1) / 2
    if ar.sum() <= 0:
        return None
    n = cr / np.maximum(2 * ar[:, None], 1e-18)
    vert = np.abs(n[:, 1]) < 0.35
    if ar[vert].sum() / ar.sum() < FACES_SHARE_MIN:
        return None
    w = ar[vert]
    phi = np.arctan2(n[vert, 2], n[vert, 0])
    z = (w * np.exp(4j * phi)).sum() / w.sum()
    if abs(z) < FACES_R_MIN:
        return None
    c0 = float(np.angle(z)) / 4

    def fam(c):
        dd = np.angle(np.exp(2j * (phi - c))) / 2
        m = np.abs(dd) < math.radians(15)
        if w[m].sum() < 0.05 * w.sum():
            return None
        return c + float(np.angle((w[m] * np.exp(2j * (phi[m] - c))).sum()) / 2)
    a1, a2 = fam(c0), fam(c0 + math.pi / 2)
    ang = None
    if a1 is not None and a2 is not None:
        ang = abs(math.degrees(a2 - a1)) % 180
        ang = min(ang, 180 - ang)
    return {'yaw': math.degrees(c0), 'R': float(abs(z)), 'a1': a1, 'a2': a2, 'ang': ang}


def _yaw_mat(theta):
    c, s = math.cos(theta), math.sin(theta)
    return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


def plan_fix(v, f):
    """Поворот в плане по граням и снятие скоса в плане (после выравнивания низа, до масштаба по карточке).
    -> (Y 3×3, отчёт). Y = Rот(−yaw)·A: A (2×2 в плоскости x,z) делает два направления граней перпендикулярными (ближайшая ортогональная к паре
    направлений — минимальное искажение), Rот ставит главное направление вдоль осей. «Не измерено» (круглое, граней мало) — Y = единичная."""
    Y = np.eye(3)
    rep = {'в_плане': 'не измерено'}
    d = faces_dirs(v, f)
    if d is None:
        return Y, rep
    rep['в_плане'] = {'поворот_до_град': round(d['yaw'], 1), 'угол_до_град': None if d['ang'] is None else round(d['ang'], 1)}
    if d['ang'] is not None and PLAN_ANG_FIX_MIN < abs(d['ang'] - 90) <= PLAN_ANG_FIX_MAX:
        t1 = np.array([-math.sin(d['a1']), math.cos(d['a1'])])        # касательные: нормаль, повёрнутая на 90°
        t2 = np.array([-math.sin(d['a2']), math.cos(d['a2'])])
        T = np.stack([t1, t2], axis=1)
        U, _, Vt = np.linalg.svd(T)
        A = (U @ Vt) @ np.linalg.inv(T)
        Y = np.array([[A[0, 0], 0, A[0, 1]], [0, 1, 0], [A[1, 0], 0, A[1, 1]]])
        rep['скос_снят'] = True
        d = faces_dirs(v @ Y.T, f) or d
    if abs(d['yaw']) > PLAN_YAW_FIX_MIN:
        Y = _yaw_mat(-math.radians(d['yaw'])) @ Y
        rep['повернуто_в_плане'] = round(d['yaw'], 1)
    return Y, rep


def _role_in(role, words):
    r = (role or '').lower()
    return any(w in r for w in words)


def _rect_yaw(p):
    """Поворот наименьшего (по площади) прямоугольника облака точек плана p (N×2: x, z) к осям, ° (−45…45); None — точек мало."""
    from scipy.spatial import ConvexHull
    if len(p) < 4:
        return None
    try:
        h = p[ConvexHull(p).vertices]
    except Exception:
        return None
    best = (1e18, 0.0)
    for i in range(len(h)):
        e = h[(i + 1) % len(h)] - h[i]
        a = math.atan2(e[1], e[0])
        c, s = math.cos(-a), math.sin(-a)
        q = h @ np.array([[c, -s], [s, c]]).T
        area = (q[:, 0].max() - q[:, 0].min()) * (q[:, 1].max() - q[:, 1].min())
        if area < best[0] - 1e-12:
            best = (area, math.degrees(a))
    return (best[1] + 45) % 90 - 45


def legs_yaw(t):
    """Поворот в плане по НОЖКАМ и СПИНКЕ, не по контуру сиденья (круглое сиденье контура-прямоугольника не даёт). t — выровненные вершины (y вверх, низ на минимуме).
    Ножки — облако у пола (нижние FEET_ZONE высоты): наименьший прямоугольник; спинка — центр верхней трети относительно центра ножек: её направление должно ложиться на ту же ось,
    иначе (разошлось > LEGS_BACK_TOL°) — «не измерено». -> (поворот °, отчёт) или (None, причина)."""
    H = float(t[:, 1].max() - t[:, 1].min())
    y0 = float(t[:, 1].min())
    feet = t[t[:, 1] < y0 + FEET_ZONE * H][:, [0, 2]]
    ya = _rect_yaw(feet)
    if ya is None:
        return None, 'ножек не нашли'
    top = t[t[:, 1] > y0 + 0.65 * H][:, [0, 2]]
    info = {'по_ножкам_град': round(ya, 1)}
    if len(top):
        b = top.mean(0) - feet.mean(0)
        size = float(max(np.ptp(t[:, 0]), np.ptp(t[:, 2])))
        if np.linalg.norm(b) > 0.05 * size:
            yb = (math.degrees(math.atan2(b[1], b[0])) + 45) % 90 - 45
            d = abs((ya - yb + 45) % 90 - 45)
            info['по_спинке_град'] = round(yb, 1)
            if d > LEGS_BACK_TOL:
                return None, 'ножки (%.1f°) и спинка (%.1f°) не сходятся' % (ya, yb)
    return ya, info


def lean_posts(t):
    """Наклон стоек вбок (сдвиг: все стойки завалены в одну сторону, а не разведены): центры горизонтальных срезов нижней зоны (LEAN_ZONE высоты) уходят вбок с ростом высоты.
    Разведённые в разные стороны ножки центр не сдвигают — это форма. -> (наклон по x °, наклон по z °) или None.

    Стойки ищутся по пятнам у пола. Если выше (верхняя полоса LEAN_ZONE) пятен БОЛЬШЕ, чем у пола, часть ног до пола не достаёт: тогда стойки берутся по верхней
    полосе и каждая мерится по высоте своих точек. Иначе в одну «стойку» попадали две ноги и разводка читалась завалом (стол 3006281657332922245: 29,7° при ногах
    врозь). Что ноги не достают до пола — дело проверки опор (postanovka.opory), не этой меры."""
    y0, H = float(t[:, 1].min()), float(t[:, 1].max() - t[:, 1].min())
    p, y = t[:, [0, 2]], t[:, 1]
    feet = p[y < y0 + 0.04 * H]
    if len(feet) < 8:
        return None
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    size = float(max(np.ptp(t[:, 0]), np.ptp(t[:, 2])))
    import scipy.sparse as sp

    def pyatna(q):
        pairs = cKDTree(q).query_pairs(0.04 * size, output_type='ndarray')
        n = len(q)
        g = sp.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n)) if len(pairs) else sp.coo_matrix((n, n))
        _, lab = connected_components(g, directed=False)
        cnt = np.bincount(lab)
        return np.array([q[lab == i].mean(0) for i in range(len(cnt)) if cnt[i] >= 5])

    cent = pyatna(feet)
    if len(cent) < 2:
        return None
    bands = []
    for a, b in ((LEAN_ZONE[0] + 0.02, LEAN_ZONE[0] + 0.12), (LEAN_ZONE[1] - 0.10, LEAN_ZONE[1])):
        m = (y >= y0 + a * H) & (y < y0 + b * H)
        bands.append((p[m], y[m]))
    (pa, hya), (pb, hyb) = bands
    if len(pa) < 20 or len(pb) < 20:
        return None
    ya, yb = float(hya.mean()), float(hyb.mean())
    if yb - ya < 0.1 * H:
        return None
    verh = pyatna(pb)
    ne_vse_na_polu = len(verh) > len(cent)                  # ног выше больше, чем пятен у пола: пятна у пола — не все ноги
    if ne_vse_na_polu:
        cent = verh
    ctr = cKDTree(cent)
    ia, ib = ctr.query(pa)[1], ctr.query(pb)[1]
    va = []
    for i in range(len(cent)):
        ca, cb = pa[ia == i], pb[ib == i]
        if len(ca) < 8 or len(cb) < 8:
            continue
        dy = float(hyb[ib == i].mean() - hya[ia == i].mean()) if ne_vse_na_polu else yb - ya    # короткая нога занимает нижнюю полосу не целиком
        if dy < 0.05 * H:
            continue
        va.append((cb.mean(0) - ca.mean(0)) / dy)
    if len(va) < 2:
        return None
    va = np.array(va)
    mean = va.mean(0)
    coh = float(np.linalg.norm(mean) / max(float(np.linalg.norm(va, axis=1).mean()), 1e-9))
    if coh < LEAN_COHERENCE:                                # стойки разведены по-разному — это форма, не завал
        return 0.0, 0.0, 0.0, 0.0
    sx, sz = float(mean[0]), float(mean[1])
    return math.degrees(math.atan(sx)), math.degrees(math.atan(sz)), sx, sz


def rear_narrow(t):
    """Зад уже переда у прямоугольного предмета: ширина (по x) у задней кромки против передней (перёд — +z), доля. Не прямоугольный (заполнение плана < REAR_FILL_MIN) — None."""
    x, z = t[:, 0], t[:, 2]
    W, D = float(np.ptp(x)), float(np.ptp(z))
    if W <= 0 or D <= 0:
        return None
    p = t[:, [0, 2]]
    try:
        from scipy.spatial import ConvexHull
        fill = float(ConvexHull(p).volume / (W * D))
    except Exception:
        return None
    if fill < REAR_FILL_MIN:
        return None
    z1, z0 = float(z.max()), float(z.min())
    poly = p[ConvexHull(p).vertices]

    def width(zz):                                     # ширина выпуклого контура плана на линии z = zz
        xs = []
        for i in range(len(poly)):
            a, b = poly[i], poly[(i + 1) % len(poly)]
            if (a[1] - zz) * (b[1] - zz) <= 0 and a[1] != b[1]:
                xs.append(a[0] + (b[0] - a[0]) * (zz - a[1]) / (b[1] - a[1]))
        return (max(xs) - min(xs)) if len(xs) >= 2 else 0.0
    wf, wb = width(z1 - REAR_EDGE * D), width(z0 + REAR_EDGE * D)
    return (wf - wb) / max(wf, 1e-9)


def min_pryamougolnik(t):
    """Вид сверху: поворот вокруг вертикали (−45…45°), при котором прямоугольник вокруг плана (x, z) наименьшей площади. → (угол°, (размер x, размер z) после поворота).
    Габарит повёрнутого короба меряется по его сторонам, а не по осям сцены: короб 122×46 с поворотом 35° по осям сцены даёт ~91×82 — ложные «пропорции не сходятся».
    Применить: t' = t @ _yaw_mat(−угол)ᵀ — поворот в плане как у plan_fix."""
    from scipy.spatial import ConvexHull
    p = np.asarray(t, float)[:, [0, 2]]
    p = p[ConvexHull(p).vertices]
    best = None
    for a in np.arange(0.0, 90.0, 0.25):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        q = p @ np.array([[c, -s], [s, c]])
        ext = q.max(0) - q.min(0)
        if best is None or ext[0] * ext[1] < best[0] - 1e-12:
            best = (float(ext[0] * ext[1]), float(a), ext)
    a = best[1] if best[1] <= 45.0 else best[1] - 90.0                      # поворот на 90° — те же стороны, угол приводим к −45…45
    ext = best[2] if best[1] <= 45.0 else best[2][::-1]
    return a, (float(ext[0]), float(ext[1]))


def plan(v, card_cm, role='', force_level=False, stretch_limit=STRETCH_LIMIT, f=None, align_plan=True, minrect=True, formula=None, dims_source=None):
    """Ровно → в плане по граням → размер по вершинам v (метры); f — грани (для плана; нет — шаг плана пропускается).
    -> (M 3×3, shift, отчёт, причина отказа или ''). v' = M·v + shift.
    minrect — граней для плана нет («не измерено», ножки не помогли): поворот в плане по минимальному прямоугольнику сверху (min_pryamougolnik)."""
    v = np.asarray(v, float)
    rep = {'роль': role, 'габарит_было_см': [round(float(x) * 100, 1) for x in v.max(0) - v.min(0)], 'карточка_см': list(card_cm)}
    if not all(card_cm):
        return None, None, rep, 'в карточке нет ширины/высоты/глубины'
    if any(w in role.lower() for w in NO_LEVEL_ROLES):
        return None, None, rep, 'ковёр/картина/зеркало: плоскость с фото, не меш'
    n, deg, share = bottom(v)
    rep.update({'наклон_до_град': round(deg, 1), 'доля_низа': round(share, 2)})
    if share < BOTTOM_SHARE and not force_level:
        return None, None, rep, 'низ неясен (доля нижней грани %.2f < %.2f): не поворачиваю, пометка' % (share, BOTTOM_SHARE)
    n_lvl, deg_lvl = n, deg
    for _it in range(LEVEL_ITER):                  # низ у цоколя/ножек — несколько почти параллельных граней: после неравного масштаба наибольшей может стать другая
        R = np.eye(3)
        if deg_lvl >= LEVEL_MIN_DEG:
            R = rot_to_down(n_lvl)
        t = v @ R.T
        if f is not None and align_plan:
            Y, prep = plan_fix(t, f)
            rep.update(prep)
            if prep.get('в_плане') == 'не измерено' and _role_in(role, LEGS_ROLES):      # круглое сиденье: по ножкам и спинке
                ly, linfo = legs_yaw(t)
                rep['по_ножкам'] = linfo
                if ly is not None and abs(ly) > PLAN_YAW_FIX_MIN:
                    Y = _yaw_mat(-math.radians(ly)) @ Y
                    rep['повернуто_в_плане'] = round(ly, 1)
            if minrect and prep.get('в_плане') == 'не измерено' and 'повернуто_в_плане' not in rep:      # граней для плана нет (круглое, мягкое, ножки): минимальный прямоугольник сверху
                my, _msz = min_pryamougolnik(t)                                                         # габарит повёрнутого короба — по его сторонам, не по осям сцены (T-20261212-01, TG 5044)
                if abs(my) > PLAN_YAW_FIX_MIN:
                    Y = _yaw_mat(-math.radians(my)) @ Y
                    rep['повернуто_по_прямоугольнику'] = round(my, 1)
            R = Y @ R
            t = v @ R.T
        if f is not None and align_plan and (role or '').lower() in LEAN_ROLES:                    # стойки столов и стульев: наклон вбок — как скос в плане
            ln = lean_posts(t)
            if ln is not None:
                rep['наклон_стоек_град'] = [round(ln[0], 1), round(ln[1], 1)]
                if max(abs(ln[0]), abs(ln[1])) > LEAN_REFUSE_DEG:
                    return None, None, rep, 'стойки наклонены вбок на %.1f° (> %g°): форма переделывается' % (max(abs(ln[0]), abs(ln[1])), LEAN_REFUSE_DEG)
                if max(abs(ln[0]), abs(ln[1])) > LEAN_FIX_MIN_DEG:
                    S = np.array([[1.0, -ln[2], 0.0], [0.0, 1.0, 0.0], [0.0, -ln[3], 1.0]])
                    R = S @ R
                    t = v @ R.T
                    rep['наклон_стоек_снят'] = True
        if f is not None and align_plan and not _role_in(role, REAR_SKIP_ROLES):
            rn = rear_narrow(t)
            if rn is not None:
                rep['зад_уже_переда_%'] = round(100 * float(rn), 1)
                if rn > REAR_NARROW_MAX:
                    return None, None, rep, 'зад уже переда на %.0f %% (> %.0f %%) у прямоугольного предмета: форма переделывается' % (100 * rn, 100 * REAR_NARROW_MAX)
        lo, hi = t.min(0), t.max(0)
        size = hi - lo
        tgt = np.array(card_cm, float) / 100.0
        s = tgt / np.maximum(size, 1e-9)
        ratio = s / float(np.exp(np.log(s).mean()))
        s2 = tgt[[2, 1, 0]] / np.maximum(size, 1e-9)
        r2 = s2 / float(np.exp(np.log(s2).mean()))
        dev, dev2 = float(np.abs(np.log(ratio)).sum()), float(np.abs(np.log(r2)).sum())
        rep.update({'габарит_ровный_см': [round(float(x) * 100, 1) for x in size], 'искажение_формы': [round(float(x), 2) for x in ratio]})
        if dev2 < 0.7 * dev and dev > 0.45:
            return None, None, rep, 'оси карточки переставлены? сходится только в порядке Г-В-Ш (отклонение %.2f → %.2f)' % (dev, dev2)
        if formula is not None:                                   # Z267: судим Ш и В, отказа по растяжке нет (приговор «проверить человеком» — у вызывающего), глубина — подгонка или своя
            from tools.scout.konveyer import razmer_osi as RO     # ленивый импорт: ручной запуск файла из папки scout формулу не включает
            s, info = RO.masshtaby(s, formula, dims_source)
            rep['формула'] = info
            rep['прежняя_растяжка_макс_%'] = round(100 * float(np.abs(ratio - 1).max()))      # что дало бы прежнее правило: брак «формула не превращает в годна» (Z267, a5 29.12)
            rep['растяжка_макс_%'] = round(max(abs(x) for _, x in RO.mera_sudimyh(info['otkloneniya'], formula)))
            stretch_limit = 1e9
        else:
            rep['растяжка_макс_%'] = round(100 * float(np.abs(ratio - 1).max()))
        if np.abs(ratio - 1).max() > stretch_limit:
            return None, None, rep, 'растяжка по оси %.0f %% > %.0f %% от равного масштаба: форма «проверить»' % (100 * np.abs(ratio - 1).max(), 100 * stretch_limit)
        M = np.diag(s) @ R
        lo2, hi2 = lo * s, hi * s
        shift = np.array([-(lo2[0] + hi2[0]) / 2, -lo2[1], -(lo2[2] + hi2[2]) / 2])
        rep['масштаб'] = [round(float(x), 4) for x in s]
        rep['повернуто'] = deg >= LEVEL_MIN_DEG
        n2, tilt2, _ = bottom(v @ M.T)
        if tilt2 <= GUARD_TILT_DEG * 0.5 or _it == LEVEL_ITER - 1:
            break
        n_lvl = M.T @ n2                             # плоскость низа из масштабированного вида — обратно в исходную рамку (нормаль: Mᵀ·n)
        n_lvl /= np.linalg.norm(n_lvl)
        deg_lvl = 90.0
    rep['доворотов_низа'] = _it
    return M, shift, rep, ''


def check(v, card_cm, f=None):
    """Сторож: габарит по вершинам против карточки ≤ GUARD_SIZE по каждой стороне; низ ровный ≤ GUARD_TILT_DEG;
    с гранями f — ещё поворот в плане ≤ GUARD_YAW_DEG и угол между главными направлениями граней 90 ± GUARD_ANG_DEG
    (круглое / граней мало — «не измерено», не отказ). -> (ok, причина, замер)."""
    v = np.asarray(v, float)
    size = (v.max(0) - v.min(0)) * 100
    tgt = np.array(card_cm, float)
    off = np.abs(size / tgt - 1)
    _, tilt, share = bottom(v)
    tilt_min, n_good = bottom_min_tilt(v)
    tilt = min(tilt, tilt_min)                  # ровно стоит — значит, ровна любая из существенных нижних граней
    m = {'габарит_см': [round(float(x), 1) for x in size], 'расхождение_%': [round(float(x) * 100, 1) for x in off], 'наклон_низа_град': round(tilt, 2), 'доля_низа': round(share, 2), 'значимых_нижних_граней': n_good}
    why = []
    if off.max() > GUARD_SIZE:
        why.append('габарит расходится с карточкой на %.1f %% (допуск %.0f %%)' % (off.max() * 100, GUARD_SIZE * 100))
    if tilt > GUARD_TILT_DEG:
        why.append('низ наклонён на %.1f° (допуск %.0f°)' % (tilt, GUARD_TILT_DEG))
    if f is not None:
        d = faces_dirs(v, f)
        if d is None:
            m['в_плане'] = 'не измерено'
        else:
            m['в_плане'] = {'поворот_град': round(d['yaw'], 1), 'угол_град': None if d['ang'] is None else round(d['ang'], 1)}
            if abs(d['yaw']) > GUARD_YAW_DEG:
                why.append('повёрнут в плане на %.1f° (допуск %.0f°)' % (d['yaw'], GUARD_YAW_DEG))
            if d['ang'] is not None and abs(d['ang'] - 90) > GUARD_ANG_DEG:
                why.append('прямые углы в плане стали %.1f° (допуск 90 ± %.0f°)' % (d['ang'], GUARD_ANG_DEG))
    return not why, '; '.join(why), m


# ---------------- GLB ----------------
def _plain_float(j, rest):
    """True, если модель — без meshopt/квантования и с единичными узлами: читается напрямую, gltfpack не нужен."""
    if set(j.get('extensionsUsed', [])) & {'EXT_meshopt_compression', 'KHR_mesh_quantization'}:
        return False
    return P._identity_nodes(j)


class AffineNode(ValueError):
    """Узел с матрицей неравного масштаба: после affine_fix в ней и правка формы — снимать нельзя."""


def unscale(j):
    """Снимает неравные масштабы узлов (остаётся равный: геометрический средний). Сдвиги и повороты не трогаем. -> сколько узлов изменено."""
    n = 0
    for nd in j.get('nodes', []):
        if 'matrix' in nd:
            m = np.array(nd['matrix'], float).reshape(4, 4).T[:3, :3]
            sv = np.linalg.svd(m, compute_uv=False)
            if sv.max() / max(sv.min(), 1e-12) > 1.0005:
                raise AffineNode('матрица узла несёт и исправление формы (affine_fix), не только масштаб по карточке — вслепую не снимаю; собрать заново из исходника до масштаба')
        if 'scale' in nd:
            s = np.array(nd['scale'], float)
            if s.max() / max(s.min(), 1e-12) > 1.0005:
                g = float(np.exp(np.log(s).mean()))
                nd['scale'] = [g, g, g]
                n += 1
    return n


def flatten(src, work, keep_scale=False):
    """-> (путь к полной несжатой модели с единичными узлами, сколько узлов с неравным масштабом снято). keep_scale — для замера «как есть»."""
    j, rest = G.read_glb(src)
    cut = 0 if keep_scale else unscale(j)
    if cut == 0 and _plain_float(j, rest):
        return src, 0
    tmp, flat = os.path.join(work, 'unscaled.glb'), os.path.join(work, 'flat.glb')
    G.write_glb(tmp, j, rest)
    r = subprocess.run([GLTFPACK, '-i', tmp, '-o', flat, '-noq'], capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise RuntimeError('gltfpack -noq: ' + (r.stderr + r.stdout)[:200])
    return flat, cut


def vertices(path, work):
    """Вершины модели в мировой рамке (метры) любой упаковки, как есть (масштабы узлов не снимаются)."""
    flat, _ = flatten(path, work, keep_scale=True)
    return P.load(flat)[0]


def _forma():
    """Углы формы (forma_pryamo.angles): перед–бок, перед–верх, бок–верх. None — модуля нет (старая база)."""
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'salad', 'trellis')
    if d not in sys.path:
        sys.path.append(d)
    try:
        import forma_pryamo as FP  # noqa: E402
        return FP
    except ImportError:
        return None


ANGLE_KEYS = ('перед_бок', 'перед_верх', 'бок_верх')


def angles_guard(v, f, fv, ff):
    """Углы формы до (исходная модель) и после (готовый файл). -> (отказ[], проверить[], замер).
    После хуже исходного больше чем на ANGLE_WORSE_DEG — отказ (шаг испортил форму); не 90 ± GUARD_ANG_DEG, но не хуже исходного, и «не измерен», и круглое — «проверить»."""
    FP = _forma()
    if FP is None:
        return [], ['углы формы не измерены: нет forma_pryamo'], {}
    b, a = FP.angles(v, f), FP.angles(fv, ff)
    fail, look = [], []
    round_ = bool(a.get('круглое'))
    pd = faces_dirs(fv, ff)                         # угол перед–бок, если forma_pryamo его не нашла: два главных направления вертикальных граней в плане
    for k in ANGLE_KEYS:
        ab, aa = b.get(k), a.get(k)
        if aa is None and k == 'перед_бок' and pd is not None and pd['ang'] is not None and not round_:
            aa = pd['ang']
        if aa is None:
            look.append('%s не измерен' % k)
        elif abs(aa - 90) > GUARD_ANG_DEG:
            if ab is not None and not round_ and abs(aa - 90) > abs(ab - 90) + ANGLE_WORSE_DEG:
                fail.append('%s %.1f° → %.1f°: хуже исходного' % (k, ab, aa))
            else:
                look.append('%s %.1f° не 90 ± %g (исходный %s°)' % (k, aa, GUARD_ANG_DEG, ab))
    if round_:
        look.append('круглое: углы граней не измеряются')
    return fail, look, {'до': {k: b.get(k) for k in ANGLE_KEYS}, 'после': {k: a.get(k) for k in ANGLE_KEYS}}


def apply(src, dst, card_cm, role='', force_level=False, pack=True, stretch_limit=STRETCH_LIMIT, formula=None, dims_source=None):
    """Готовый GLB → GLB «ровно и по карточке». -> отчёт с 'статус': готово / проверить / отказ.
    'готово' (файл создан): True для «готово» и «проверить» — по «проверить» файл есть, но его смотрим глазом (вид сверху); при отказе dst не создаётся.
    formula — правила `rules/razmery-osi.json` (Z267; None — как раньше): судим Ш и В, глубину подгоняем до предела или оставляем своей, отказа по растяжке нет."""
    rep = _apply(src, dst, card_cm, role, force_level, pack, stretch_limit, formula, dims_source)
    if 'статус' not in rep:
        rep['статус'] = 'готово' if rep.get('готово') else 'отказ'
    return rep


def _apply(src, dst, card_cm, role, force_level, pack, stretch_limit, formula=None, dims_source=None):
    with tempfile.TemporaryDirectory(prefix='rovno-razmer-') as work:
        try:
            flat, cut = flatten(src, work)
            v, faces = P.load(flat)
        except AffineNode as e:
            return {'готово': False, 'affine': True, 'причина': 'affine: %s' % e}
        except (ValueError, RuntimeError, OSError) as e:
            return {'готово': False, 'причина': 'не прочитан: %s' % e}
        M, shift, rep, why = plan(v, card_cm, role, force_level, stretch_limit, f=faces, formula=formula, dims_source=dims_source)
        rep['масштабов_снято'] = cut
        if why:
            rep.update({'готово': False, 'причина': why})
            return rep
        out = os.path.join(work, 'out-float.glb')
        P.bake(flat, out, M, shift)
        final = out
        if pack and os.path.exists(GLTFPACK):
            final = os.path.join(work, 'out-pack.glb')
            r = subprocess.run([GLTFPACK, '-i', out, '-o', final, '-cc'], capture_output=True, text=True, timeout=900)
            if r.returncode:
                rep.update({'готово': False, 'причина': 'gltfpack -cc: ' + (r.stderr + r.stdout)[:200]})
                return rep
        fv, ff = P.load(flatten(final, work, keep_scale=True)[0])
        ok, why, m = check(fv, card_cm, ff)
        rep['замер_после'] = m
        if not ok:
            rep.update({'готово': False, 'причина': 'сторож: ' + why})
            return rep
        a_fail, look, a_m = angles_guard(v, faces, fv, ff)
        rep['углы_формы'] = a_m
        if a_fail:
            rep.update({'готово': False, 'причина': 'сторож углов: ' + '; '.join(a_fail)})
            return rep
        if m.get('в_плане') == 'не измерено':
            look.append('поворот и скос в плане не измерены (граней мало / круглое)')
        if rep.get('растяжка_макс_%', 0) > 100 * STRETCH_LOOK:
            look.append('растяжка %s %% > %.0f %%' % (rep['растяжка_макс_%'], 100 * STRETCH_LOOK))
        rep['проверить'] = look
        rep['статус'] = 'проверить' if look else 'готово'
        tmp = dst + '.tmp'
        shutil.copyfile(final, tmp)
        os.replace(tmp, dst)
        rep['готово'] = True
        return rep


# ---------------- проверка себя ----------------
def selftest():
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('mesh_rovno_razmer-selftest')
    ok = []

    def chk(name, cond):
        ok.append(bool(cond))
        print(('ok   ' if cond else 'FAIL ') + name)

    card = (140.0, 74.0, 60.0)                       # стол: Ш×В×Г, см
    v, f = P._box(np.array(card) / 100 * np.array([0.9, 1.35, 1.1]))     # форма нейросети: пропорции чуть не те, что у карточки
    tilt = v @ (P.rx(10)).T                           # камера сняла сверху: короб наклонён на 10°
    # 1. новый порядок: ровно, потом размер
    M, shift, rep, why = plan(tilt, card)
    chk('наклон 10° снят, причина отказа пуста (%s)' % why, M is not None and not why and rep['повернуто'])
    out = tilt @ M.T + shift
    size = (out.max(0) - out.min(0)) * 100
    chk('габарит по карточке ±1 %%: %s' % np.round(size, 1).tolist(), np.allclose(size, card, rtol=0.01))
    chk('низ на y=0, центр по x и z', abs(out[:, 1].min()) < 1e-9 and abs(out[:, 0].min() + out[:, 0].max()) < 1e-9 and abs(out[:, 2].min() + out[:, 2].max()) < 1e-9)
    g_ok, g_why, g_m = check(out, card)
    chk('сторож пропускает: %s' % g_m, g_ok)
    nrm = np.array([[1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1]], float) @ P.rx(10).T      # нормали боковин наклонённого короба
    n2 = nrm @ np.linalg.inv(M)          # строки: n′ = (M⁻¹)ᵀ·n
    n2 /= np.linalg.norm(n2, axis=1, keepdims=True)
    chk('стенки отвесны: нормали боковин горизонтальны (|y| = %.1e)' % np.abs(n2[:, 1]).max(), np.abs(n2[:, 1]).max() < 1e-9)
    # 2. ± контроль: старый порядок (масштаб по габариту наклонённой модели, потом поворот) тест роняет
    s_old = np.array(card) / 100 / (tilt.max(0) - tilt.min(0))
    old = (tilt * s_old) @ P.rx(-10).T                # три масштаба на наклонённую, поворот потом
    old = old - old.min(0)
    g_ok, g_why, g_m = check(old, card)
    chk('контроль: старый порядок сторож роняет (%s)' % g_why, not g_ok)
    # 3. сквозной тест файла: тот же короб, файл с прежним неравным масштабом в узле
    with tempfile.TemporaryDirectory() as td:
        a, b = os.path.join(td, 'a.glb'), os.path.join(td, 'b.glb')
        P._glb(a, tilt, f)
        r = apply(a, b, card, 'стол', pack=False)
        chk('файл: готово (%s)' % r.get('причина', ''), r['готово'] and os.path.exists(b))
        vb = vertices(b, td)
        sz = (vb.max(0) - vb.min(0)) * 100
        chk('файл: габарит из вершин %s' % np.round(sz, 1).tolist(), np.allclose(sz, card, rtol=0.01))
        j2, rest2 = G.read_glb(b)
        nr = G.accessor(j2, G.bin_chunk(rest2), 1)
        chk('файл: нормали единичные и боковые горизонтальны', abs(np.linalg.norm(nr, axis=1).mean() - 1) < 1e-4 and (np.abs(nr[:, 1]) < 1e-3).mean() > 0.6)
        j, rest = G.read_glb(a)                                    # прежний неравный масштаб в узле (как в записях р.5): снимается
        j['nodes'][0]['scale'] = [1.7, 1.2, 0.8]
        G.write_glb(a, j, rest)
        r = apply(a, b, card, 'стол', pack=False)
        vb = vertices(b, td)
        sz = (vb.max(0) - vb.min(0)) * 100
        chk('файл с прежним масштабом узла: снят (%s), габарит %s' % (r.get('масштабов_снято'), np.round(sz, 1).tolist()), r['готово'] and r['масштабов_снято'] == 1 and np.allclose(sz, card, rtol=0.01))
        # 4. отказы
        r = apply(a, b, (0, 74, 60), 'стол', pack=False)
        chk('нет размера в карточке — отказ с причиной', not r['готово'] and 'нет ширины' in r['причина'])
        r = apply(a, b, (400.0, 30.0, 60.0), 'стол', pack=False)
        chk('растяжка > 40 %% — отказ «проверить» (%s)' % r.get('причина', ''), not r['готово'])
        sv, sf = P._sphere()
        P._glb(a, sv, sf)
        if os.path.exists(b):
            os.remove(b)
        r = apply(a, b, (50, 50, 50), 'пуф', pack=False)
        chk('круглое: низ неясен — не поворачиваем, файл не создан (%s)' % r.get('причина', ''), not r['готово'] and not os.path.exists(b))
    # 5. поворот и скос в плане (T-20261211-razmer/2): камера сняла вещь вполоборота — габарит по карточке получается, а углы в плане косые
    yawed = (v @ P.ry(30).T) @ P.rx(10).T                       # повёрнут в плане на 30° и наклонён на 10°
    M, shift, rep, why = plan(yawed, card, f=f)
    out = yawed @ M.T + shift
    g_ok, g_why, g_m = check(out, card, f)
    chk('плюс: повёрнутый на 30° ящик встал по осям, размер по карточке, сторож пропускает (%s %s)' % (g_why, g_m.get('в_плане')), M is not None and g_ok)
    s_old = np.array(card) / 100 / ((yawed @ P.rx(-10).T).max(0) - (yawed @ P.rx(-10).T).min(0))
    old = (yawed @ P.rx(-10).T) * s_old                         # старый порядок: ровно, масштаб по габариту повёрнутого, без поворота в плане
    g_ok, g_why, _ = check(old, card, f)
    chk('минус: повёрнутый на 30° ящик по старому порядку — сторож роняет (%s)' % g_why, not g_ok and 'в плане' in g_why)
    sheared = v.copy()
    sheared[:, 0] = sheared[:, 0] + 0.176 * sheared[:, 2]       # скос в плане: прямые углы стали ~80°
    d0 = faces_dirs(sheared, f)
    M, shift, rep, why = plan(sheared, card, f=f)
    out = sheared @ M.T + shift
    g_ok, g_why, g_m = check(out, card, f)
    chk('скос: было угол %.1f° → стало %s, габарит по карточке, сторож пропускает (%s)' % (d0['ang'], g_m.get('в_плане'), g_why), M is not None and g_ok and abs(d0['ang'] - 90) > 5)
    g_ok, g_why, _ = check(sheared * (np.array(card) / 100 / (sheared.max(0) - sheared.min(0))), card, f)
    chk('минус: скошенный ящик без снятия скоса — сторож роняет (%s)' % g_why, not g_ok and 'углы в плане' in g_why)
    sv, sf = P._sphere()
    chk('круглое: в плане «не измерено», не поворачиваем', faces_dirs(sv, sf) is None and plan_fix(sv, sf)[0].tolist() == np.eye(3).tolist())
    # 5б. граней для плана нет (T-20261212-01, TG 5044): повёрнутый короб 122×46 меряется по его сторонам, не по осям сцены (по осям было бы ~91×82)
    bv, _bf = P._box([1.22, 0.45, 0.46])
    for yw in (35, -35, 20):
        rot = bv @ P.ry(yw).T
        nof = np.zeros((1, 3), int)                                                                # вырожденная грань: «не измерено»
        aabb = rot.max(0) - rot.min(0)
        M, shift, rep, why = plan(rot, (122.0, 45.0, 46.0), f=nof, minrect=False)
        M2, shift2, rep2, why2 = plan(rot, (122.0, 45.0, 46.0), f=nof)
        sz = rep2.get('габарит_ровный_см') or [0, 0, 0]
        chk('короб 122×45×46 повёрнут на %d°, граней нет: по осям сцены %.0f×%.0f см (ложное «не сходится»), по прямоугольнику %.0f×%.0f, поворот %s'
            % (yw, aabb[0] * 100, aabb[2] * 100, sz[0], sz[2], rep2.get('повернуто_по_прямоугольнику')),
            abs(aabb[2] * 100 - 46) > 15 and abs(sz[0] - 122) < 1.5 and abs(sz[2] - 46) < 1.5 and 'повернуто_по_прямоугольнику' in rep2)
    chk('неповёрнутый короб без граней: прямоугольник ничего не крутит', 'повернуто_по_прямоугольнику' not in plan(bv, (122.0, 45.0, 46.0), f=np.zeros((1, 3), int))[2])
    # 6. три итога: готово / проверить / отказ; числа — из rules/mesh-razmer.json
    chk('порог растяжки — из rules/mesh-razmer.json (%s)' % STRETCH_LIMIT, STRETCH_LIMIT == float(_R.get('stretch_refuse', STRETCH_LIMIT)) and STRETCH_LOOK < STRETCH_LIMIT)
    with tempfile.TemporaryDirectory() as td:
        a, b = os.path.join(td, 'a.glb'), os.path.join(td, 'b.glb')
        P._glb(a, yawed, f)
        r = apply(a, b, card, 'стол', pack=False)
        chk('итог ящика, повёрнутого на 30°: «готово», если углы измерены (%s %s)' % (r['статус'], r.get('проверить')), r['готово'] and (r['статус'] == 'готово' or _forma() is None))
        P._glb(a, sv, sf)
        r = apply(a, b, (50, 50, 50), 'пуф', pack=False)
        chk('итог круглого: «отказ» (низ неясен), не «готово» (%s)' % r['статус'], r['статус'] == 'отказ' and not r['готово'])
        FP = _forma()
        if FP is not None:                                           # угол не измерен — «проверить», хуже исходного — «отказ»
            real = FP.angles
            try:
                FP.angles = lambda V, F: {'перед_бок': 90.0, 'перед_верх': None, 'бок_верх': 90.0, 'круглое': False}
                fail, look, _ = angles_guard(yawed, f, yawed, f)
                chk('угол не измерен → «проверить», не отказ (%s)' % look, not fail and any('перед_верх не измерен' in x for x in look))
                seq = iter([{'перед_бок': 90.0, 'перед_верх': 90.0, 'бок_верх': 90.0, 'круглое': False}, {'перед_бок': 84.0, 'перед_верх': 90.0, 'бок_верх': 90.0, 'круглое': False}])
                FP.angles = lambda V, F: next(seq)
                fail, look, _ = angles_guard(yawed, f, yawed, f)
                chk('угол после хуже исходного (90 → 84) → «отказ» (%s)' % fail, bool(fail))
            finally:
                FP.angles = real
    # 7. правила на тип (T-20261211-razmer/5, директор 11.12): стойки, круглое сиденье, зад уже переда
    rng = np.random.default_rng(7)
    ys = np.linspace(0.0, 0.74, 60)
    feet_xz = np.array([[-0.6, -0.3], [0.6, -0.3], [-0.6, 0.3], [0.6, 0.3]])

    def table(shear=0.0, splay=0.0):                                   # 4 стойки + столешница; shear — завал всех стоек вбок (x += shear·y), splay — разводка наружу
        pts = []
        for fx, fz in feet_xz:
            for y in ys[:-6]:
                c = np.array([fx + shear * y + np.sign(fx) * splay * y, fz])
                pts.append(np.c_[c[0] + rng.normal(0, 0.01, 6), np.full(6, y), c[1] + rng.normal(0, 0.01, 6)])
        top = np.c_[rng.uniform(-0.7, 0.7, 800), np.full(800, 0.74), rng.uniform(-0.4, 0.4, 800)]
        return np.vstack(pts + [top])
    nofaces = np.zeros((0, 3), int)
    ln = lean_posts(table(0.20))
    chk('стойки завалены вбок на ~11° — замер %.1f°' % ln[0], abs(ln[0] - math.degrees(math.atan(0.2))) < 1.0 and abs(ln[1]) < 1.0)
    ln = lean_posts(table(0.0, splay=0.20))
    chk('стойки разведены наружу (форма) — не завал: замер %.1f°' % ln[0], abs(ln[0]) < 0.5)
    t3 = table(0.20)
    M, shift, rep, why = plan(t3, (140.0, 74.0, 80.0), 'стол обеденный', f=nofaces)
    chk('стол, стойки > %g° — отказ «форма переделывается» (%s)' % (LEAN_REFUSE_DEG, why), M is None and 'стойки наклонены' in why)
    t3 = table(0.06)                                                   # ~3.4°: снимается тем же приёмом, что скос в плане
    M, shift, rep, why = plan(t3, (140.0, 74.0, 80.0), 'стол обеденный', f=nofaces)
    after = lean_posts(t3 @ M.T)
    chk('стол, стойки 3.4° — завал снят (после %.2f°), габарит по карточке (%s)' % (after[0], why), M is not None and not why and rep.get('наклон_стоек_снят') and abs(after[0]) < 0.3)
    M, shift, rep, why = plan(table(0.20), (140.0, 74.0, 80.0), 'диван', f=nofaces)
    chk('диван (без прямых стоек) завал стоек не мерим', 'наклон_стоек_град' not in rep)
    # круглое сиденье: поворот по ножкам и спинке
    th = math.radians(25)
    Rm = np.array([[math.cos(th), 0, math.sin(th)], [0, 1, 0], [-math.sin(th), 0, math.cos(th)]])
    seat = np.c_[0.25 * np.cos(np.linspace(0, 6.28, 300)), np.full(300, 0.45), 0.25 * np.sin(np.linspace(0, 6.28, 300))]
    legs = np.vstack([np.c_[np.full(30, fx) + rng.normal(0, 0.005, 30), np.linspace(0, 0.45, 30), np.full(30, fz) + rng.normal(0, 0.005, 30)] for fx, fz in ((-0.2, -0.2), (0.2, -0.2), (-0.2, 0.2), (0.2, 0.2))])
    back = np.c_[rng.uniform(-0.2, 0.2, 200), rng.uniform(0.5, 0.9, 200), np.full(200, -0.25)]
    chair = np.vstack([seat, legs, back]) @ Rm.T
    ly, info = legs_yaw(chair)
    chk('круглое сиденье: поворот по ножкам и спинке %s ≈ ±25° (спинка сошлась: %s)' % (None if ly is None else round(ly, 1), info), ly is not None and abs(abs(ly) - 25) < 2.0)
    # зад уже переда
    sl, sf2 = P._box(np.array([1.2, 0.45, 0.5]), cells=8)
    trap = sl.copy()
    trap[:, 0] *= 1 - 0.20 * (trap[:, 2].max() - trap[:, 2]) / np.ptp(trap[:, 2])          # у задней кромки (z мин.) на 20 % уже
    chk('прямоугольник: зад не уже (%.1f %%)' % (100 * (rear_narrow(sl) or 0)), abs(rear_narrow(sl) or 0) < 0.02)
    rn = rear_narrow(trap)
    chk('трапеция: зад уже переда на %.0f %% > %.0f %%' % (100 * (rn or 0), 100 * REAR_NARROW_MAX), rn is not None and rn > REAR_NARROW_MAX)
    M, shift, rep, why = plan(trap, (120.0, 45.0, 50.0), 'банкетка', f=sf2)
    chk('банкетка-трапеция — отказ «форма переделывается» (%s)' % why, M is None and 'зад уже переда' in why)
    M, shift, rep, why = plan(trap, (120.0, 45.0, 50.0), 'стул', f=sf2)
    chk('стул с ножками контур плана не проверяем (%s)' % why, 'зад_уже_переда_%' not in rep)
    print('ИТОГ: %d из %d' % (sum(ok), len(ok)))
    return 0 if all(ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src', nargs='?')
    ap.add_argument('dst', nargs='?')
    ap.add_argument('--cm', nargs=3, type=float, metavar=('Ш', 'В', 'Г'))
    ap.add_argument('--role', default='')
    ap.add_argument('--force-level', action='store_true')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.src and a.dst and a.cm):
        ap.error('нужны <in.glb> <out.glb> --cm Ш В Г')
    rep = apply(a.src, a.dst, a.cm, a.role, a.force_level)
    line = json.dumps(rep, ensure_ascii=False)
    print(line)
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            fh.write(line + '\n')
    return 0 if rep['готово'] else 2


if __name__ == '__main__':
    sys.exit(main())
