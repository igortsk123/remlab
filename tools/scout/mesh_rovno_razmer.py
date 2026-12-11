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


def plan(v, card_cm, role='', force_level=False, stretch_limit=STRETCH_LIMIT, f=None, align_plan=True):
    """Ровно → в плане по граням → размер по вершинам v (метры); f — грани (для плана; нет — шаг плана пропускается).
    -> (M 3×3, shift, отчёт, причина отказа или ''). v' = M·v + shift."""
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
            R = Y @ R
            t = v @ R.T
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


def apply(src, dst, card_cm, role='', force_level=False, pack=True, stretch_limit=STRETCH_LIMIT):
    """Готовый GLB → GLB «ровно и по карточке». -> отчёт с 'статус': готово / проверить / отказ.
    'готово' (файл создан): True для «готово» и «проверить» — по «проверить» файл есть, но его смотрим глазом (вид сверху); при отказе dst не создаётся."""
    rep = _apply(src, dst, card_cm, role, force_level, pack, stretch_limit)
    if 'статус' not in rep:
        rep['статус'] = 'готово' if rep.get('готово') else 'отказ'
    return rep


def _apply(src, dst, card_cm, role, force_level, pack, stretch_limit):
    with tempfile.TemporaryDirectory(prefix='rovno-razmer-') as work:
        try:
            flat, cut = flatten(src, work)
            v, faces = P.load(flat)
        except AffineNode as e:
            return {'готово': False, 'affine': True, 'причина': 'affine: %s' % e}
        except (ValueError, RuntimeError, OSError) as e:
            return {'готово': False, 'причина': 'не прочитан: %s' % e}
        M, shift, rep, why = plan(v, card_cm, role, force_level, stretch_limit, f=faces)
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
