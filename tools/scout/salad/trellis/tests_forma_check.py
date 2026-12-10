#!/usr/bin/env python3
"""Тесты forma_check.py (T-20261210-forma75) на синтетических сетках: чистая коробка = ok; коробка с подложкой = огрех «подложка»; широкое место НЕ у низа (стол) = не подложка;
два далёких куска = «лишний кусок», деталь внутри габарита тела — нет; открытая дыра в стенке = «дыра»; силуэт против фото: чистая коробка ok, провал и лишнее ловятся.
Нужны numpy, scipy, trimesh, cv2, PIL; без сети и видеокарты.   python3 tools/scout/salad/trellis/tests_forma_check.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import trimesh  # noqa: E402
import forma_check as FC  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


R = FC.rules()


def box(ext, pos):
    b = trimesh.creation.box(extents=ext)
    b.apply_translation(pos)
    return b


def vf(*parts):
    m = trimesh.util.concatenate(parts)
    return np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)


def densify(m, n=3):
    for _ in range(n):
        m = m.subdivide()
    return m


# шкаф 0.4×1.0×0.3 на полу (низ y=0), плотная сетка — чтобы срезы по высоте содержали вершины
body = densify(box((0.4, 1.0, 0.3), (0, 0.5, 0)))
V, F = vf(body)
p = FC.podlozhka(V, R['podlozhka'])
ok('чистая коробка: подложки нет', not p['есть'], str(p))
plate = densify(box((0.9, 0.03, 0.8), (0, 0.015, 0)))
V, F = vf(body, plate)
p = FC.podlozhka(V, R['podlozhka'])
ok('коробка + плита у пола шире тела: подложка есть', p['есть'] and p['ratio'] > 3, str(p))
top = densify(box((0.9, 0.04, 0.8), (0, 0.98, 0)))
V, F = vf(body, top)
p = FC.podlozhka(V, R['podlozhka'])
ok('широкое место у ВЕРХА (столешница) — не подложка', not p['есть'], str(p))
foot = densify(box((0.46, 0.03, 0.36), (0, 0.015, 0)))
V, F = vf(body, foot)
p = FC.podlozhka(V, R['podlozhka'])
ok('цоколь чуть шире тела (×1,4 площади, порог 2) — не подложка', not p['есть'], str(p))

# куски
far = box((0.3, 0.3, 0.3), (2.0, 0.15, 0))
V, F = vf(body, far)
Vw, Fw = FC.weld(V, F, 1e-4)
isl = FC.islands(Vw, Fw, R['ostrova'])
ok('далёкий отдельный кусок — лишний', len(isl['лишних']) == 1, str(isl))
near = box((0.1, 0.1, 0.1), (0.1, 0.5, 0.0))
V, F = vf(body, near)
Vw, Fw = FC.weld(V, F, 1e-4)
isl = FC.islands(Vw, Fw, R['ostrova'])
ok('отдельная деталь ВНУТРИ габарита тела — не остров', len(isl['лишних']) == 0, str(isl))

# дыра: коробка без одной стенки (открытый контур по краю стенки)
bx = trimesh.creation.box(extents=(1, 1, 1))
keep = np.ones(len(bx.faces), bool)
keep[np.where(bx.face_normals[:, 2] > 0.9)[0]] = False       # убрали переднюю стенку
Vh, Fh = np.asarray(bx.vertices, float), np.asarray(bx.faces)[keep]
Vw, Fw = FC.weld(Vh, Fh, 1e-4)
hs = FC.holes(Vw, Fw, R['dyry'] | {'hole_min_edges': 4})
ok('сетка без стенки: крупная дыра найдена', len(hs['крупные']) == 1, str(hs))
Vw, Fw = FC.weld(np.asarray(bx.vertices, float), np.asarray(bx.faces), 1e-4)
ok('замкнутая коробка: дыр нет', FC.holes(Vw, Fw, R['dyry'])['крупные'] == [], '')

# силуэт: «фото» = вид спереди той же коробки
import cv2  # noqa: E402
from PIL import Image  # noqa: E402

Vb, Fb = vf(densify(box((0.5, 1.0, 0.3), (0, 0.5, 0)), 2))
m = FC.sil(*FC.thin(Vb, Fb, 100000), 0, 8, 512, cam=((Vb.min(0) + Vb.max(0)) / 2, float(np.linalg.norm(Vb.max(0) - Vb.min(0)) / 2)))
photo = np.zeros(m.shape + (4,), np.uint8)
photo[m] = (120, 120, 120, 255)
Rs = R['siluet']
s = FC.silhouette_check(Vb, Fb, photo, Rs)
ok('силуэт: та же коробка — провала и лишнего нет', s['провал_макс_кусок'] < 0.005 and s['лишнее_макс_кусок'] < 0.005 and s['iou_допуск'] > 0.95, str({k: v for k, v in s.items() if not k.startswith('_')}))
ph2 = photo.copy()
ys, xs = np.where(m)
cx, cy = int(xs.mean()), int(ys.mean())
cv2.rectangle(ph2, (cx - 20, cy - 60), (cx + 20, cy), (0, 0, 0, 0), -1)          # в «фото» дырка, а модель сплошная → лишнее у модели
s2 = FC.silhouette_check(Vb, Fb, ph2, Rs)
ok('силуэт: в фото дырка, в модели нет — «лишнее» ловится', s2['лишнее_макс_кусок'] >= Rs['extra_min'] or s2['провал_макс_кусок'] >= 0 and s2['лишнее_макс_кусок'] > 0.01, str({k: v for k, v in s2.items() if not k.startswith('_')}))
Vp, Fp = vf(densify(box((0.5, 1.0, 0.3), (0, 0.5, 0)), 2))
keep = ~((np.abs(Vp[Fp][:, :, 0].mean(1)) < 0.1) & (Vp[Fp][:, :, 1].mean(1) > 0.4) & (Vp[Fp][:, :, 1].mean(1) < 0.7))
s3 = FC.silhouette_check(Vp, Fp[keep], photo, Rs)
ok('силуэт: у модели вырезан кусок насквозь, в фото сплошное — «провал» ловится', s3['провал_макс_кусок'] >= Rs['miss_min'], str({k: v for k, v in s3.items() if not k.startswith('_')}))

print('ИТОГО: всё в норме' if not bad else f'ИТОГО: упало {bad}')
sys.exit(1 if bad else 0)
