#!/usr/bin/env python3
"""Перед корпусной мебели по форме (Z95 п.7, директор 20.12 23:22; TG 5786): перед шкафа, витрины, тумбы, комода — сторона с
дверцами, ящиками, ручками; задняя стенка ровная. Так это решалось глазом по кадрам модели с 4 сторон (п.5–п.6); здесь то же — кодом.

Как: каждая сторона φ (0 = +Z файла модели, 90 = +X — та же мера, что `legacy_front_yaw` и `yaw` сайта) рисуется прямо, без наклона,
одним цветом без текстуры (`mesh_render.render(flat=…)`) — остаётся только форма: щели дверец и ящиков, ручки, рамки. Мера стороны —
средний перепад яркости внутри силуэта без кромки. Сравниваются только две ШИРОКИЕ стороны (у корпуса перед и зад шире боков):
перед — та, где перепад больше хотя бы в `RATIO` раз и не меньше `MIN_REL`. Иначе — «неясно», решение не меняется (открытые
насквозь стеллажи, одинаковые дверцы с двух сторон, модель без задней стенки, почти квадратный корпус).

Сторона фото: модель строится по фото товара, и сторона, что смотрела в камеру, у модели — φ `FOTO_PHI` (0, +Z файла). Форма
ПОДТВЕРЖДАЕТ её или поворачивает к ней; другой ответ формы — «неясно» (человеку): у шкафа и комода задняя стенка в рамке
(утопленные филёнки) даёт больше перепада, чем гладкие дверцы с тонкими ручками — 7 из 10 таких «разворотов на 180» в сухом
прогоне 20.12 были ошибкой, а все 50 поворотов к стороне фото — верны (глазом, p7/glaz). Глазом в пробе перед у 23 из 24 закрытых
корпусов — сторона фото; у остальной — бок (комод 93965, 270) — его форма не решает, остаётся человеку.

Проверено на 32 моделях, где перед смотрели глазом (`~/remlab-logs/T-20261220-storona-predmetov/p7/proba.json`): 20 решены верно,
ошибок 0, 12 «неясно». Стеллажи сюда не входят: у открытых полок через силуэт видно насквозь, мера не работает.
  python tools/scout/korpus_pered.py --selftest
  python tools/scout/korpus_pered.py <model.glb> …          — мера и решение по файлу"""
import sys

ROLES = ('шкаф', 'шкаф-купе', 'витрина', 'тумба прикроватная', 'комод', 'тв-тумба', 'обувница', 'буфет')
FOTO_PHI = 0      # сторона модели, что на фото товара смотрела в камеру
RATIO = 2.0       # перед хотя бы вдвое «рельефнее» зада
MIN_REL = 0.3     # и рельеф есть вообще (у гладкого корпуса перепад ≈ 0)
WIDE = 1.1        # широкая пара сторон шире узкой хотя бы на 10 % — иначе не ясно, где перед/зад, а где бока
SIZE = 256        # кадр стороны, px
EDGE = 0.03       # кромка силуэта (доля кадра) не считается — перепад на ней есть у любой стороны
VERSION = 2       # 2 — форма решает только в пользу стороны фото


def rel(parts, phi: int) -> float:
    """Средний перепад яркости стороны φ внутри силуэта без кромки (одноцветный прямой кадр)."""
    import numpy as np

    from mesh_render import render
    im = np.asarray(render(parts, float(-phi % 360), 0.0, size=(SIZE, SIZE), flat=(200, 200, 200)), np.float32)
    m = im[..., 3] > 0
    gy, gx = np.gradient(im[..., :3].mean(axis=2))
    for _ in range(max(2, int(SIZE * EDGE))):
        m[1:, :] &= m[:-1, :]
        m[:-1, :] &= m[1:, :]
        m[:, 1:] &= m[:, :-1]
        m[:, :-1] &= m[:, 1:]
    return float(np.hypot(gx, gy)[m].mean()) if m.sum() > 50 else 0.0


def infer_front(parts) -> dict:
    """parts — модель в осях файла (`mesh_render.load_parts`) → {'status': 'confident'|'unsure', 'front': φ|None, 'rel': {φ: мера},
    'ext': [x, y, z], 'why': …}."""
    import numpy as np
    V = np.vstack([np.asarray(p.vertices, np.float64) for p in parts])
    ex, ey, ez = (float(v) for v in np.ptp(V, axis=0))
    para = (0, 180) if ex >= ez else (90, 270)            # стороны 0/180 смотрят по Z, их ширина — по X
    out = {'version': VERSION, 'ext': [round(ex, 4), round(ey, 4), round(ez, 4)], 'para': list(para), 'status': 'unsure', 'front': None}
    if max(ex, ez) < WIDE * min(ex, ez):
        return {**out, 'why': 'почти квадратный корпус — перед и бока не различить'}
    r = {phi: round(rel(parts, phi), 4) for phi in para}
    out['rel'] = r
    hi, lo = sorted(para, key=lambda p: -r[p])
    if r[hi] < MIN_REL:
        return {**out, 'why': 'обе широкие стороны гладкие'}
    if r[hi] < RATIO * max(r[lo], 0.05):
        return {**out, 'why': f'широкие стороны похожи ({r[hi]} против {r[lo]})'}
    ratio = round(r[hi] / max(r[lo], 0.05), 2)
    if hi != FOTO_PHI:
        return {**out, 'ratio': ratio, 'shape_front': hi,
                'why': f'по форме перед — сторона {hi}, не сторона фото {FOTO_PHI}: задняя стенка в рамке обманывает меру — человеку'}
    return {**out, 'status': 'confident', 'front': hi, 'ratio': ratio}


def fix_deg(legacy: float, front: int) -> int:
    """Доворот канона `bed_headboard.rotate_R(R, fix)`, после которого `legacy_front_yaw` = `front` (так же, как решение
    человека `mesh_review_sync.apply_decision`: R' = ry(legacy − φ)·R)."""
    return round(float(legacy) - front) % 360


def agrees(legacy, front: int, tol: float = 10.0) -> bool:
    d = (float(legacy or 0) - front) % 360
    return min(d, 360 - d) <= tol


def _cabinet(front: str = '+z', w: float = 1.0, d: float = 0.45, h: float = 1.8, oba: bool = False):
    """Синтетика: корпус w×h×d, на стороне `front` — 3 ящика: у каждого круглая ручка-скоба поперёк (цилиндр — тень по форме,
    как у ручек и скруглённых кромок настоящих моделей; у ровных накладок тени нет); зад гладкий (`oba` — те же ручки и сзади)."""
    import math

    import trimesh
    parts = [trimesh.creation.box(extents=(w, h, d))]
    for k in range(3):
        bar = trimesh.creation.cylinder(radius=0.025, height=w * 0.5, sections=24)
        bar.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 1, 0)))     # ось цилиндра — по X
        for zn in ((1, -1) if oba else (1,)):
            b = bar.copy()
            b.apply_translation((0, (k - 1) * h / 3, zn * (d / 2 + 0.02)))
            parts.append(b)
    if front != '+z':                                       # сборку «лицом к +Z» поворачиваем вокруг Y: +X — 90°, −Z — 180°, −X — 270°
        import math
        R = trimesh.transformations.rotation_matrix(math.radians({'+x': 90, '-z': 180, '-x': 270}[front]), (0, 1, 0))
        for p in parts:
            p.apply_transform(R)
    import numpy as np
    allv = np.vstack([p.vertices for p in parts])
    c, s = (allv.max(0) + allv.min(0)) / 2, 1.0 / (allv.max(0) - allv.min(0)).max()
    for p in parts:
        p.apply_translation(-c)
        p.apply_scale(s)
    return parts


def selftest() -> int:
    fails = 0

    def ok(name, cond):
        nonlocal fails
        print(('ok   ' if cond else 'FAIL ') + name)
        fails += not cond
    r = infer_front(_cabinet('+z'))
    ok(f'ручки у +z (сторона фото) → перед φ=0 ({r.get("rel")})', r['status'] == 'confident' and r['front'] == 0)
    for front, phi in (('-z', 180), ('+x', 90), ('-x', 270)):
        r = infer_front(_cabinet(front))
        ok(f'ручки у {front} → форма видит φ={phi}, но это не сторона фото → неясно ({r.get("rel")})',
           r['status'] == 'unsure' and r['front'] is None and r.get('shape_front') == phi)
    import trimesh
    r = infer_front([trimesh.creation.box(extents=(1.0, 1.8, 0.45))])
    ok('гладкий корпус → неясно', r['status'] == 'unsure' and r['front'] is None)
    both = _cabinet('+z', oba=True)
    ok('ручки с двух сторон → неясно', infer_front(both)['status'] == 'unsure')
    ok('почти квадратный → неясно', infer_front(_cabinet('+z', w=0.5, d=0.48))['status'] == 'unsure')
    ok('доворот: legacy 180, перед 0 → 180', fix_deg(180, 0) == 180)
    ok('доворот: legacy 270, перед 0 → 270', fix_deg(270, 0) == 270)
    ok('совпадение с допуском 10°', agrees(181, 0) is False and agrees(359, 0) and agrees(5, 0))
    print('итог:', 'FAIL' if fails else 'ok')
    return 1 if fails else 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    from mesh_render import load_parts
    for g in sys.argv[1:]:
        print(g, infer_front(load_parts(g)))
