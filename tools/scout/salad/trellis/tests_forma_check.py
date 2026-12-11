#!/usr/bin/env python3
"""Тесты forma_check.py (T-20261210-forma75) на синтетических сетках: чистая коробка = ok; коробка с подложкой = огрех «подложка»; широкое место НЕ у низа (стол) = не подложка;
два далёких куска = «лишний кусок», деталь внутри габарита тела — нет; открытая дыра в стенке = «дыра»; силуэт против фото: чистая коробка ok, провал и лишнее ловятся.
Нужны numpy, scipy, trimesh, cv2, PIL; без сети и видеокарты.   python3 tools/scout/salad/trellis/tests_forma_check.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..')))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_forma_check')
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

# глубина ниш: стеллаж из 4 полок с открытым фронтом и задней стенкой против плоской плиты того же габарита (вся «полка» нарисована на плоскости)
import forma_niche as FN  # noqa: E402
import tempfile  # noqa: E402

RN = R['niche']
ok('слова ниш: стеллаж/полка/гардероб — ждём ниши, комод — нет',
   FN.expects_niches('шкаф', 'Стеллаж 220', RN) and FN.expects_niches('полка', 'Полка Стор', RN) and FN.expects_niches('шкаф', 'Модуль для гардероба', RN)
   and not FN.expects_niches('комод', 'Комод Изи', RN))
back = box((0.4, 2.0, 0.02), (0, 1.0, -0.14))
side_l, side_r = box((0.02, 2.0, 0.3), (-0.19, 1.0, 0)), box((0.02, 2.0, 0.3), (0.19, 1.0, 0))
boards = [box((0.4, 0.02, 0.3), (0, y, 0)) for y in (0.01, 0.5, 1.0, 1.5, 1.99)]
shelf = trimesh.util.concatenate([back, side_l, side_r] + boards)
slab = box((0.4, 2.0, 0.3), (0, 1.0, 0))
with tempfile.TemporaryDirectory() as td:
    pa, pb = os.path.join(td, 'shelf.glb'), os.path.join(td, 'slab.glb')
    shelf.export(pa)
    slab.export(pb)
    rs, rp = FN.relief(pa, 0, RN), FN.relief(pb, 0, RN)
    ok('стеллаж с глубокими нишами: доля ниш ≥ порога', rs['ниши_доля'] >= RN['niche_min'], str(rs))
    ok('плоская плита: ниш нет', rp['ниши_доля'] < 0.05, str(rp))
    # кадр со светом строится и не пуст
    lit = FN.render_lit(pa, 20, 8, 160)
    ok('кадр со светом: RGBA, есть силуэт', lit.shape == (160, 160, 4) and (lit[..., 3] > 0).sum() > 500, str(lit.shape))

# шаги вырезки по роли (cutout_one.role_steps): стекло зеркала и «только нижний предмет»
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
from PIL import Image  # noqa: E402
import cutout_one as C1  # noqa: E402
import cutout_origin as CO  # noqa: E402

ok('дополнительные шаги не входят в набор по умолчанию (байты прочих товаров прежние)', CO.STEPS_ALL == ('main_object',) and set(CO.STEPS_OPTIONAL) == {'fill_glass', 'keep_lowest'})
fr = np.zeros((200, 200, 4), np.uint8)
fr[20:180, 20:180] = (90, 60, 40, 255)
fr[40:160, 40:160] = (250, 250, 250, 0)            # рамка с прозрачной серединой (стекло вырезано)
img = Image.fromarray(fr, 'RGBA')
new, info = C1.role_steps(img, 'зеркало', ('fill_glass',))
na = np.asarray(new)
ok('зеркало: прозрачная середина залита (альфа 255, цвет стекла)', na[100, 100, 3] == 255 and tuple(na[100, 100, :3]) == C1.GLASS_RGB and info.get('fill_glass_px', 0) > 10000, str(info))
new2, info2 = C1.role_steps(img, 'комод', ('fill_glass',))
ok('не зеркало: вырезка не тронута', not info2 and np.asarray(new2)[100, 100, 3] == 0)
new3, info3 = C1.role_steps(img, 'зеркало', ())
ok('шаг не включён: вырезка не тронута', not info3 and np.asarray(new3)[100, 100, 3] == 0)
ring = np.zeros((300, 300, 4), np.uint8)
import cv2  # noqa: E402
cv2.ellipse(ring, (150, 150), (120, 120), 0, 20, 330, (60, 60, 60, 255), 4)      # дуга с разрывом, как кольцевое зеркало
ra, ri = C1.role_steps(Image.fromarray(ring, 'RGBA'), 'зеркало', ('fill_glass',))
ok('кольцо с разрывом: середина залита кругом', np.asarray(ra)[150, 150, 3] == 255 and np.asarray(ra)[150, 250, 3] == 255 and ri.get('fill_glass_px', 0) > 20000, str(ri))
tw = np.zeros((300, 400, 4), np.uint8)
tw[10:110, 100:300] = (20, 20, 20, 255)             # ТВ сверху
tw[200:280, 10:390] = (200, 190, 180, 255)          # тумба снизу
tw[190:200, 150:160] = (120, 100, 90, 255)          # декор прямо на тумбе (мелкий, касается) — остаётся
kl, ki = C1.role_steps(Image.fromarray(tw, 'RGBA'), 'стенка', ('keep_lowest',))
ka = np.asarray(kl)
ok('стенка: ТВ над тумбой убран, тумба и декор остались', ka[50, 200, 3] == 0 and ka[240, 200, 3] == 255 and ka[195, 155, 3] == 255 and ki.get('keep_lowest_dropped') == 1, str(ki))
kb, kbi = C1.role_steps(Image.fromarray(tw, 'RGBA'), 'комод', ('keep_lowest',))
ok('другая роль: ТВ не трогаем', not kbi and np.asarray(kb)[50, 200, 3] == 255)
ok('правило ролей: зеркало → fill_glass, стенка и тв-тумба → keep_lowest, комод → ничего',
   C1.role_step_names('зеркало') == ('fill_glass',) and C1.role_step_names('стенка') == ('keep_lowest',) and C1.role_step_names('тв-тумба') == ('keep_lowest',) and C1.role_step_names('комод') == ())
_saved = C1._RS
C1._RS = {'fill_glass': {'enabled': False, 'roles': ['зеркало']}, 'keep_lowest': {'enabled': True, 'roles': ['стенка']}}
ok('выключатель enabled=false: шаг молчит, у выключенной роли шагов нет',
   C1.role_step_names('зеркало') == () and not C1.role_steps(img, 'зеркало', ('fill_glass',))[1] and C1.role_step_names('тв-тумба') == ())
C1._RS = _saved
errs = CO.check({'format': 1, 'method': 'cutout_one', 'chain_version': 'c2', 'steps': ['fill_glass'], 'pick': 'none',
                 'mask': {'source': 'birefnet-full-cpu-fp32', 'repo': CO.BIREFNET_REPO, 'revision': CO.BIREFNET_REVISION}, 'code': 'abcdef123',
                 'photo_sha256': '0' * 64, 'pixels_sha256': '1' * 64, 'created': '2026-12-10T22:00:00Z'})
ok('метка происхождения принимает дополнительный шаг', errs == [], str(errs))

print('ИТОГО: всё в норме' if not bad else f'ИТОГО: упало {bad}')
sys.exit(1 if bad else 0)
