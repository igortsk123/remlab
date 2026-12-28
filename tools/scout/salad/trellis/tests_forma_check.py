#!/usr/bin/env python3
"""Тесты forma_check.py (T-20261210-forma75) на синтетических сетках: чистая коробка = ok; коробка с подложкой = огрех «подложка»; широкое место НЕ у низа (стол) = не подложка;
два далёких куска = «лишний кусок», деталь внутри габарита тела — нет; открытая дыра в стенке = «дыра»; силуэт против фото: чистая коробка ok, провал и лишнее ловятся.
Нужны numpy, scipy, trimesh, cv2, PIL; без сети и видеокарты.   python3 tools/scout/salad/trellis/tests_forma_check.py"""
import json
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
cv2.rectangle(ph2, (cx - 35, cy - 90), (cx + 35, cy + 20), (0, 0, 0, 0), -1)          # в «фото» дырка, а модель сплошная → лишнее у модели
s2 = FC.silhouette_check(Vb, Fb, ph2, Rs)
ok('силуэт: в фото дырка, в модели нет — «лишнее» ≥ рабочего порога extra_min (не «чуть больше шума»); без дырки — ниже порога', s2['лишнее_макс_кусок'] >= Rs['extra_min'] > s['лишнее_макс_кусок'], f"{s2['лишнее_макс_кусок']} порог {Rs['extra_min']} без дырки {s['лишнее_макс_кусок']}")
Vp, Fp = vf(densify(box((0.5, 1.0, 0.3), (0, 0.5, 0)), 2))
keep = ~((np.abs(Vp[Fp][:, :, 0].mean(1)) < 0.1) & (Vp[Fp][:, :, 1].mean(1) > 0.4) & (Vp[Fp][:, :, 1].mean(1) < 0.7))
s3 = FC.silhouette_check(Vp, Fp[keep], photo, Rs)
ok('силуэт: у модели вырезан кусок насквозь, в фото сплошное — «провал» ловится', s3['провал_макс_кусок'] >= Rs['miss_min'], str({k: v for k, v in s3.items() if not k.startswith('_')}))

# узкая полоса вдоль кромки — не дыра; тонкий предмет — свой допуск; пропавшая часть ловится (владелец TG 5174: шкаф и вешалка годные)
def _kadr():
    return np.zeros((400, 400), np.uint8)


def _sr(M, P):
    return FC.sravnit_siluety(M > 0, P > 0, Rs)


def _proval(s):
    return s['провал_макс_кусок'] >= Rs['miss_min']


_P = _kadr()
cv2.rectangle(_P, (0, 0), (150, 398), 1, -1)
_M = _kadr()
cv2.fillPoly(_M, [np.array([(0, 0), (150, 0), (135, 398), (15, 398)])], 1)             # модель сужается книзу: два узких клина по бокам
s = _sr(_M, _P)
ok('силуэт: два узких клина вдоль боков (перспектива) — не провал, числом видны как кромка', not _proval(s) and s['кромка_макс_кусок'] >= Rs['miss_min'] and s['iou_допуск'] >= Rs['iou_tol_min'],
   f"провал {s['провал_макс_кусок']} кромка {s['кромка_макс_кусок']} iou {s['iou_допуск']}")
_M = _P.copy()
cv2.rectangle(_M, (0, 150), (18, 195), 0, -1)                                          # выемка у края куском: узкая, но короткая
ok('силуэт: выемка куском у края — провал', _proval(_sr(_M, _P)), str(_sr(_M, _P)['провал_макс_кусок']))
_M = _P.copy()
cv2.rectangle(_M, (60, 60), (76, 300), 0, -1)                                          # щель внутри: не по краю
ok('силуэт: щель внутри силуэта — провал', _proval(_sr(_M, _P)), str(_sr(_M, _P)['провал_макс_кусок']))
_M = _P.copy()
cv2.rectangle(_M, (0, 0), (30, 398), 0, -1)                                            # толстая полоса по всему краю (нет боковины с нишей)
ok('силуэт: толстая полоса вдоль края — провал', _proval(_sr(_M, _P)), str(_sr(_M, _P)['провал_макс_кусок']))
_P = _kadr()
cv2.rectangle(_P, (0, 100), (300, 130), 1, -1)
cv2.rectangle(_P, (10, 130), (23, 290), 1, -1)
cv2.rectangle(_P, (277, 130), (290, 290), 1, -1)
_M = _P.copy()
cv2.rectangle(_M, (277, 131), (290, 290), 0, -1)                                       # нет ножки: тоже узкая длинная, но к модели прилегает только торцом
ok('силуэт: пропала ножка — провал, не кромка', _proval(_sr(_M, _P)), str(_sr(_M, _P)))


def _veshalka(dx=0, dy=0, bez_truby=False):
    k = _kadr()
    cv2.rectangle(k, (10 + dx, 8 + dy), (140 + dx, 380 + dy), 1, 5)
    cv2.rectangle(k, (65 + dx, 150 + dy), (120 + dx, 370 + dy), 1, 5)
    cv2.rectangle(k, (6 + dx, 320 + dy), (150 + dx, 338 + dy), 1, -1)
    if bez_truby:
        cv2.rectangle(k, (134 + dx, 100 + dy), (146 + dx, 280 + dy), 0, -1)
    return k


s = _sr(_veshalka(dx=5, dy=2), _veshalka())
ok('силуэт: вешалка из труб со сдвигом на пару px — годна (допуск тонкого предмета)', s['тонкость'] >= Rs['tonkoe_dolya'] and s['iou_допуск'] >= Rs['iou_tol_min'] and not _proval(s),
   f"тонкость {s['тонкость']} iou {s['iou_допуск']} провал {s['провал_макс_кусок']}")
ok('силуэт: та же вешалка узким допуском не прошла бы', FC.sravnit_siluety(_veshalka(dx=5, dy=2) > 0, _veshalka() > 0, dict(Rs, tonkoe_dolya=2.0))['iou_допуск'] < Rs['iou_tol_min'])
s = _sr(_veshalka(dx=2, bez_truby=True), _veshalka())
ok('силуэт: у вешалки нет куска трубы — провал', _proval(s), f"провал {s['провал_макс_кусок']}")


def _lishnee(s):
    return s['лишнее_макс_кусок'] >= Rs['extra_min']


# тонкая трубка, сдвинутая подгонкой камеры (совет 327): настоящие маски партии к2 — №2 вешалка и №22 стул годны, №7 консоль и №20 стол — брак
_z = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'sdvig-327.npz'))
_bez = dict(Rs, tonkaya_detal=0)
for _n, _goden in ((2, True), (22, True), (7, False), (20, False)):
    _M, _P = (np.unpackbits(_z[f'{k}{_n}']).reshape(400, 400).astype(bool) for k in 'MP')
    s, b = FC.sravnit_siluety(_M, _P, Rs), FC.sravnit_siluety(_M, _P, _bez)
    ok(f'327 №{_n}: ' + ('без правила брак, с правилом годен' if _goden else 'настоящий брак остаётся'),
       (_proval(b) or _lishnee(b)) and (not (_proval(s) or _lishnee(s)) if _goden else (_proval(s) and _lishnee(s))),
       f"было {b['провал_макс_кусок']}/{b['лишнее_макс_кусок']} стало {s['провал_макс_кусок']}/{s['лишнее_макс_кусок']}")


def _stul(noga_x=300, noga=True):                                                       # щит и две тонкие ножки (11 px из 390 — 0,028 габарита)
    k = _kadr()
    cv2.rectangle(k, (20, 10), (340, 200), 1, -1)
    cv2.rectangle(k, (40, 200), (50, 398), 1, -1)
    if noga:
        cv2.rectangle(k, (noga_x, 200), (noga_x + 10, 398), 1, -1)
    return k


s = _sr(_stul(318), _stul())
ok('327: ножка сдвинута — не провал и не лишнее', not _proval(s) and not _lishnee(s) and s['тонкий_сдвиг_доля'] > 0, str({k: v for k, v in s.items() if not k.startswith('_')}))
s = _sr(_stul(noga=False), _stul())
ok('327: тонкая ножка пропала целиком (двойника нет) — провал', _proval(s), str(s['провал_макс_кусок']))
s = _sr(_stul(120), _stul())
ok('327: ножка уехала далеко (двойник не рядом) — провал', _proval(s), str(s['провал_макс_кусок']))
_M = _stul()
cv2.rectangle(_M, (370, 20), (380, 390), 1, -1)                                        # тонкая, но висит отдельно
s = _sr(_M, _stul() | (_kadr()))
ok('327: тонкий кусок висит отдельно от тела — лишнее', _lishnee(s), str(s['лишнее_макс_кусок']))
_M = _stul()
cv2.rectangle(_M, (100, 200), (200, 330), 1, -1)
s = _sr(_M, _stul())
ok('327: плита, приросшая к телу, — лишнее', _lishnee(s), str(s['лишнее_макс_кусок']))
_M = _stul()
cv2.rectangle(_M, (180, 200), (190, 398), 1, -1)                                       # третья тонкая ножка, провала рядом нет (совет 329)
s = _sr(_M, _stul())
ok('327: лишняя тонкая ножка у тела (двойника нет) — лишнее', _lishnee(s), str(s['лишнее_макс_кусок']))
# тонкие трубки — на глаз, а не брак: настоящие силуэты вешалки …35271 (модель как на фото, камера легла неточно)
import tempfile  # noqa: E402
_z = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'tonkoe-glaz-35271.npz'))
_M, _P = (np.unpackbits(_z[k]).reshape(400, 400).astype(bool) for k in 'MP')
s = FC.sravnit_siluety(_M, _P, Rs)
ok('трубки: вешалка …35271 по порогам силуэта — брак', _proval(s) and _lishnee(s), f"{s['провал_макс_кусок']}/{s['лишнее_макс_кусок']} iou {s['iou_допуск']}")
ok('трубки: вешалка …35271 — решает глаз', FC.tonkoe_glazom(s, Rs), f"тонкость {s['тонкость']}")
ok('трубки: кусок крупнее 0,12 — не на глаз', not FC.tonkoe_glazom(dict(s, провал_макс_кусок=0.13), Rs))
ok('трубки: силуэт не тот (IoU < 0,8) — не на глаз', not FC.tonkoe_glazom(dict(s, iou_допуск=0.79), Rs))
ok('трубки: не тонкий предмет — не на глаз', not FC.tonkoe_glazom(dict(s, тонкость=0.36), Rs))
_orig_sil = FC.silhouette_check
FC.silhouette_check = lambda *a, **kw: dict(s, iou=0.405, камера=(20, 0))             # весь check на этих силуэтах: итог — глаз, а не огрех
try:
    with tempfile.TemporaryDirectory() as _td:
        _g, _f = os.path.join(_td, 'm.glb'), os.path.join(_td, 'f.png')
        box((0.6, 1.7, 0.4), (0, 0.85, 0)).export(_g)
        Image.new('RGBA', (8, 8), (0, 0, 0, 255)).save(_f)
        r = FC.check(_g, _f, 'вешалка')
finally:
    FC.silhouette_check = _orig_sil
ok('трубки: check отдаёт силуэт глазу, в огрехах его нет', any('силуэт: глазом:' in x for x in r['не_проверено']) and not any('силуэт' in x for x in r['причины']), str((r['итог'], r['причины'], r['не_проверено']))[:300])


import forma_niche as _FN0  # noqa: E402
_Rn = FC.rules()['niche']
ok('слово «полк»: открытый стеллаж/полка ждёт ниши, закрытый шкаф «с полками» — нет',
   _FN0.expects_niches('стеллаж', 'Стеллаж Кашемир', _Rn) and _FN0.expects_niches('полка', 'Полка навесная', _Rn) and _FN0.expects_niches('гардероб', 'Гардероб Дели', _Rn)
   and not _FN0.expects_niches('шкаф', 'Шкаф двухдверный с полками', _Rn) and not _FN0.expects_niches('тумба', 'Тумба со стеклянной полкой', _Rn)
   and _FN0.expects_niches('шкаф', 'Книжный шкаф, стеллаж с полками', _Rn), 'expects_niches')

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
try:
    import torch  # noqa: F401
except ImportError:                      # CI без torch: preprocess использует его только внутри функций (как в tests_cutout_one.py)
    import types
    sys.modules['torch'] = types.ModuleType('torch')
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
ok('не зеркало: набор шагов по умолчанию пуст — вырезка не тронута', C1.role_step_names('комод') == () and not C1.role_steps(img, 'комод', C1.role_step_names('комод'))[1])
new3, info3 = C1.role_steps(img, 'зеркало', ())
ok('шаг не назван в steps: вырезка не тронута', not info3 and np.asarray(new3)[100, 100, 3] == 0)
ring = np.zeros((300, 300, 4), np.uint8)
import cv2  # noqa: E402
cv2.ellipse(ring, (150, 150), (120, 120), 0, 20, 330, (60, 60, 60, 255), 4)      # дуга с разрывом, как кольцевое зеркало
ra, ri = C1.role_steps(Image.fromarray(ring, 'RGBA'), 'зеркало', ('fill_glass',))
ok('кольцо с разрывом: середина залита кругом', np.asarray(ra)[150, 150, 3] == 255 and np.asarray(ra)[150, 250, 3] == 255 and ri.get('fill_glass_px', 0) > 20000, str(ri))
tw = np.zeros((300, 400, 4), np.uint8)
tw[10:110, 100:300] = (20, 20, 20, 255)             # ТВ сверху
tw[200:280, 10:390] = (200, 190, 180, 255)          # тумба снизу
tw[190:200, 150:160] = (120, 100, 90, 255)          # декор прямо на тумбе (мелкий, касается) — остаётся
_saved = CO._RS
CO._RS = {'fill_glass': {'enabled': True, 'roles': ['зеркало']}, 'keep_lowest': {'enabled': True, 'roles': ['стенка', 'тв-тумба']}}     # шаги включены (проверка самих шагов)
kl, ki = C1.role_steps(Image.fromarray(tw, 'RGBA'), 'стенка', ('keep_lowest',))
ka = np.asarray(kl)
ok('стенка: ТВ над тумбой убран, тумба и декор остались', ka[50, 200, 3] == 0 and ka[240, 200, 3] == 255 and ka[195, 155, 3] == 255 and ki.get('keep_lowest_dropped') == 1, str(ki))
kb, kbi = C1.role_steps(Image.fromarray(tw, 'RGBA'), 'комод', C1.role_step_names('комод'))
ok('другая роль: набор по умолчанию пуст — ТВ не трогаем', not kbi and np.asarray(kb)[50, 200, 3] == 255)
ok('правило включено: зеркало → fill_glass, стенка и тв-тумба → keep_lowest, комод → ничего',
   C1.role_step_names('зеркало') == ('fill_glass',) and C1.role_step_names('стенка') == ('keep_lowest',) and C1.role_step_names('тв-тумба') == ('keep_lowest',) and C1.role_step_names('комод') == ())
CO._RS = {'fill_glass': {'enabled': False, 'roles': ['зеркало']}, 'keep_lowest': {'enabled': True, 'roles': ['стенка']}}
ok('выключатель enabled=false: у выключенной роли шагов по умолчанию нет',
   C1.role_step_names('зеркало') == () and C1.role_step_names('тв-тумба') == ())
ok('явный steps при выключенном правиле РАБОТАЕТ (метка не врёт): fill_glass применён', C1.role_steps(img, 'зеркало', ('fill_glass',))[1].get('fill_glass_px', 0) > 10000)
CO._RS = _saved
rules_json = json.load(open(CO.ROLE_STEPS_RULES, encoding='utf-8'))
ok('рабочее правило: keep_lowest ВЫКЛЮЧЕН (срезал навесной шкаф у стенки без ТВ), fill_glass включён',
   rules_json['keep_lowest']['enabled'] is False and rules_json['fill_glass']['enabled'] is True and C1.role_step_names('стенка') == ())
# стенка БЕЗ ТВ: навесной шкаф сверху + нижняя тумба — с рабочим правилом ничего не срезается
nt = np.zeros((300, 400, 4), np.uint8)
nt[10:110, 100:300] = (200, 190, 180, 255)
nt[200:280, 10:390] = (200, 190, 180, 255)
_, nti = C1.role_steps(Image.fromarray(nt, 'RGBA'), 'стенка', C1.CO.STEPS_ALL + C1.role_step_names('стенка'))
ok('стенка без ТВ: с рабочим правилом верхний шкаф не срезается', not nti and True, str(nti))
# метка входа: у роли с включённым шагом старая метка (без шага) — устарела; у прочих ролей та же метка годна
_o = {'format': 1, 'method': 'cutout_one', 'chain_version': 'c2', 'steps': [], 'pick': 'none',
      'mask': {'source': 'birefnet-full-cpu-fp32', 'repo': CO.BIREFNET_REPO, 'revision': CO.BIREFNET_REVISION}, 'code': 'abcdef123',
      'photo_sha256': '0' * 64, 'pixels_sha256': '1' * 64, 'created': '2026-12-10T22:00:00Z'}
e_mirror, e_chest, e_none = CO.check(_o, role='зеркало'), CO.check(_o, role='комод'), CO.check(_o)
ok('старая метка (без шагов): у зеркала устарела, у комода и без роли годна', any('fill_glass' in e for e in e_mirror) and e_chest == [] and e_none == [], f'{e_mirror} {e_chest} {e_none}')
ok('метка с нужным шагом у зеркала годна', CO.check(dict(_o, steps=['fill_glass']), role='зеркало') == [], str(CO.check(dict(_o, steps=['fill_glass']), role='зеркало')))
ok('CHAIN_VERSION не поднят (прочие входы не пересчитываются)', CO.CHAIN_VERSION == 'c2')
# замкнутое отверстие рамки заливается ВСЕГДА: прямоугольник, квадрат, овал × рамка 6/14/24 px на поле 400 (приёмка 303: при росте > 2,5× шаг молчал)
for nm, (w_, h_) in (('прямоугольник', (320, 200)), ('квадрат', (240, 240)), ('овал', (320, 200))):
    for th in (6, 14, 24):
        fr_ = np.zeros((400, 400, 4), np.uint8)
        cx_, cy_ = 200, 200
        if nm == 'овал':
            cv2.ellipse(fr_, (cx_, cy_), (w_ // 2, h_ // 2), 0, 0, 360, (60, 60, 60, 255), th)
        else:
            cv2.rectangle(fr_, (cx_ - w_ // 2, cy_ - h_ // 2), (cx_ + w_ // 2, cy_ + h_ // 2), (60, 60, 60, 255), th)
        gi, ginfo = C1.fill_glass(Image.fromarray(fr_, 'RGBA'))
        ga = np.asarray(gi)[..., 3]
        k_ = 0.68 if nm == 'овал' else 1.0                       # у овала берём вписанный прямоугольник (углы габарита лежат вне овала)
        inner_ = ga[int(cy_ - k_ * (h_ // 2 - th - 3)):int(cy_ + k_ * (h_ // 2 - th - 3)), int(cx_ - k_ * (w_ // 2 - th - 3)):int(cx_ + k_ * (w_ // 2 - th - 3))]
        ok(f'{nm}, рамка {th} px: середина залита целиком, наружу не вылезло', inner_.min() == 255 and ga[5, 5] == 0 and ga[cy_, 5] == 0, str(ginfo))
sun = np.zeros((400, 400, 4), np.uint8)
cv2.circle(sun, (200, 200), 90, (60, 60, 60, 255), 6)
for k in range(12):
    ang = k * np.pi / 6
    cv2.line(sun, (int(200 + 100 * np.cos(ang)), int(200 + 100 * np.sin(ang))), (int(200 + 190 * np.cos(ang)), int(200 + 190 * np.sin(ang))), (60, 60, 60, 255), 6)
sn, si = C1.fill_glass(Image.fromarray(sun, 'RGBA'))
sa = np.asarray(sn)[..., 3]
ok('«солнце»: стекло в кольце залито, поле между лучами снаружи — нет (кольцо замкнуто, лучи открыты)', sa[200, 200] == 255 and sa[200 + 150, 200 + 40] == 0 and sa[10, 10] == 0, str(si))
errs = CO.check({'format': 1, 'method': 'cutout_one', 'chain_version': 'c2', 'steps': ['fill_glass'], 'pick': 'none',
                 'mask': {'source': 'birefnet-full-cpu-fp32', 'repo': CO.BIREFNET_REPO, 'revision': CO.BIREFNET_REVISION}, 'code': 'abcdef123',
                 'photo_sha256': '0' * 64, 'pixels_sha256': '1' * 64, 'created': '2026-12-10T22:00:00Z'})
ok('метка происхождения принимает дополнительный шаг', errs == [], str(errs))

# ── сквозная дыра в задней стенке (forma_back; Дели) ──────────────────────────────────────────────────────────────────────────
import forma_back as FB  # noqa: E402
RB = R['back']


def cabinet(window):
    """открытый шкаф 1×2×0.2: боковины, дно, крыша, полка, задняя стенка из 4 плит вокруг окна window=(x0,x1,y0,y1) или целая."""
    parts = [box((0.05, 2, 0.2), (-0.475, 1, 0)), box((0.05, 2, 0.2), (0.475, 1, 0)), box((1, 0.05, 0.2), (0, 0.025, 0)), box((1, 0.05, 0.2), (0, 1.975, 0)),
             box((0.9, 0.04, 0.16), (0, 1.0, 0.0))]
    z = -0.075
    if window is None:
        parts.append(box((1, 2, 0.05), (0, 1, z)))
    else:
        x0, x1, y0, y1 = window
        parts += [box((x0 + 0.5, 2, 0.05), ((x0 - 0.5) / 2, 1, z)), box((0.5 - x1, 2, 0.05), ((x1 + 0.5) / 2, 1, z)),
                  box((x1 - x0, y0, 0.05), ((x0 + x1) / 2, y0 / 2, z)), box((x1 - x0, 2 - y1, 0.05), ((x0 + x1) / 2, (2 + y1) / 2, z))]
    return trimesh.util.concatenate(parts)


def photo_alpha(window=None):
    a = np.zeros((300, 150, 4), np.uint8)
    a[10:290, 10:140] = (200, 200, 200, 255)
    if window:
        a[window[0]:window[1], window[2]:window[3], 3] = 0
    return a


with tempfile.TemporaryDirectory() as td:
    g_hole, g_whole, g_fix, png = (os.path.join(td, n) for n in ('cab_hole.glb', 'cab_whole.glb', 'cab_fixed.glb', 'foto.png'))
    cabinet((-0.2, 0.2, 0.9, 1.4)).export(g_hole)
    cabinet(None).export(g_whole)
    dh = FB.defect(g_hole, 0.0, photo_alpha(), True, RB)
    ok('шкаф с окном в задней стенке: огрех «дыра в стенке», фото целое', dh['огрех'] and dh['крупнейшее'] >= RB['dyra_min'], str(dh))
    dw = FB.defect(g_whole, 0.0, photo_alpha(), True, RB)
    ok('± контроль: шкаф с целой стенкой — дыры нет', not dw['огрех'] and dw['крупнейшее'] < RB['dyra_min'], str(dw))
    dn = FB.defect(g_hole, 0.0, photo_alpha(), False, RB)
    ok('тип без ниш — не огрех', not dn['огрех'], str(dn))
    do = FB.defect(g_hole, 0.0, photo_alpha((110, 190, 55, 95)), True, RB)
    ok('открытый стеллаж без задней стенки (на фото насквозь тоже) — не огрех, не закрывать', not do['огрех'] and do['фото_насквозь'] >= RB['foto_naskvoz_max'], str(do))
    cr = FB.close_holes(g_hole, g_fix, 0.0, RB, photo_rgba=photo_alpha(), expects=True)
    dfix = FB.defect(g_fix, 0.0, photo_alpha(), True, RB)
    ok('close_holes: окно закрыто плоскостью, повторная проверка чистая', cr['закрыто'] > 0 and not dfix['огрех'] and dfix['крупнейшее'] < RB['dyra_min'], f'{cr} {dfix}')
    g_x = os.path.join(td, 'cab_x.glb')
    r_nophoto = FB.close_holes(g_hole, g_x, 0.0, RB, photo_rgba=None, expects=True)
    ok('close_holes без фото — отказ, файл не пишется', r_nophoto['закрыто'] == 0 and 'отказ' in r_nophoto and not os.path.exists(g_x), str(r_nophoto))
    r_open = FB.close_holes(g_hole, g_x, 0.0, RB, photo_rgba=photo_alpha((110, 190, 55, 95)), expects=True)
    ok('close_holes: окно есть и на фото (открытый стеллаж) — не закрывает', r_open['закрыто'] == 0 and not os.path.exists(g_x), str(r_open))
    r_type = FB.close_holes(g_hole, g_x, 0.0, RB, photo_rgba=photo_alpha(), expects=False)
    ok('close_holes: тип не ждёт стенку — не закрывает', r_type['закрыто'] == 0 and not os.path.exists(g_x), str(r_type))
    dnp = FB.defect(g_hole, 0.0, None, True, RB)
    ok('defect без фото: «не проверено», не огрех', not dnp['огрех'] and dnp['не_проверено'], str(dnp))
    rnp = FC.check(g_hole, None, role='шкаф', R=R, name='Гардероб тест')
    ok('check без фото: итог «не проверено», «на фото стенка целая» не выдумывается', rnp['итог'] == 'не проверено' and not any('дыра в задней стенке' in w for w in rnp['причины']), str(rnp['итог']))
    # окно по месту: две «фото»-дырки в других местах не снимают огрех с окна, которого на фото нет
    far = photo_alpha((20, 60, 20, 40))
    dfar = FB.defect(g_hole, 0.0, far, True, RB)
    ok('окно считается по месту: прозрачное на фото в другом месте не снимает огрех', dfar['огрех'] and dfar['окна_без_фото'], str(dfar))
    ok('заплатка названа back_wall_patch; проверка оболочки её не считает',
       FC.PATCH_NAME in trimesh.load(g_fix, force='scene').geometry and len(FC.load_mesh(g_fix, skip_patch=True)[1]) == len(FC.load_mesh(g_hole)[1]))
    Image.fromarray(photo_alpha()).save(png)
    r1 = FC.check(g_hole, png, role='шкаф', R=R, name='Гардероб тест')
    r2 = FC.check(g_fix, png, role='шкаф', R=R, name='Гардероб тест')
    ok('forma_check.check: шкаф с окном — причина «дыра в задней стенке»; закрытый — нет, и «дыр в оболочке» от заплатки нет',
       any('дыра в задней стенке' in w for w in r1['причины']) and not any('дыра в задней стенке' in w or 'дыры в оболочке' in w for w in r2['причины']), f'{r1["причины"]} | {r2["причины"]}')


# ── рябь на плоских гранях корпусной мебели (forma_flat; Торвалль, Сайрис, контроль — рифлёный Трейвис) ─────────────────────────────
import forma_flat as FL  # noqa: E402
RF = R['flat']


def grid_plane(w, h, z, amp, n=90, ribbed=False, seed=1):
    """плоскость w×h на глубине z, n×n вершин: амплитуда шума amp (рябь) или синусоидальные рёбра (рифление) вдоль x."""
    rng = np.random.default_rng(seed)
    xs, ys = np.meshgrid(np.linspace(-w / 2, w / 2, n), np.linspace(0, h, n))
    zz = np.full_like(xs, z) + (rng.normal(0, amp, xs.shape) if amp else 0)
    if ribbed:
        zz = zz + 0.005 * np.sin(xs / w * 2 * np.pi * 14)
    V = np.stack([xs.ravel(), ys.ravel(), zz.ravel()], 1)
    idx = np.arange(n * n).reshape(n, n)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    Fq = np.concatenate([np.stack([a, b, c], 1), np.stack([b, d, c], 1)])
    return trimesh.Trimesh(V, Fq, process=False)


def cab_flat(amp, ribbed=False):
    body = trimesh.util.concatenate([box((1, 2, 0.04), (0, 1, -0.2)), box((0.04, 2, 0.4), (-0.5, 1, 0)), box((0.04, 2, 0.4), (0.5, 1, 0)),
                                     box((1, 0.04, 0.4), (0, 0.02, 0)), box((1, 0.04, 0.4), (0, 1.98, 0))])
    return trimesh.util.concatenate([body, grid_plane(0.96, 1.96, 0.2, amp, ribbed=ribbed)])


with tempfile.TemporaryDirectory() as td:
    gr, gf, gb, go = (os.path.join(td, n) for n in ('ryab.glb', 'ryab_flat.glb', 'ribbed.glb', 'ok.glb'))
    cab_flat(0.0003).export(gr)
    cab_flat(0.0).export(go)
    cab_flat(0.0, ribbed=True).export(gb)
    m_r, m_o, m_b = FL.measure(gr, 0.0, RF), FL.measure(go, 0.0, RF), FL.measure(gb, 0.0, RF)
    ok('рябь: дверца с шумом нормалей ≥ порога — найдена', m_r['рябь'] and m_r['худшая_мед°'] >= RF['ryab_med_deg'], str(m_r['по_сторонам']))
    ok('± контроль: гладкая дверца — ряби нет', not m_o['рябь'], str(m_o['по_сторонам']))
    ok('контроль: рифлёный фасад (волна) — плоскость помечена рифлёной и ряби нет', m_b['рифлёных'] >= 1 and not m_b['рябь'], str(m_b['по_сторонам']))
    info = FL.flatten_glb(gr, gf, 0.0, RF)
    m_f = FL.measure(gf, 0.0, RF)
    ok('выравнивание: рябь исчезла, медиана нормалей < 0,5°', not m_f['рябь'] and m_f['худшая_мед°'] < 0.5 and info['сдвинуто_вершин'] > 1000, f'{m_f["по_сторонам"]} {info}')
    ok('выравнивание не двигает вершины дальше move_max_h', info['макс_сдвиг_доля_высоты'] <= RF['move_max_h'] + 1e-9, str(info))
    gb2 = os.path.join(td, 'ribbed_flat.glb')
    # филёнка 4 и 8 мм на двухметровом шкафу — настоящий рельеф, выравнивание его не стирает (приёмка 303); рябь рядом при этом уходит
    for dep in (0.004, 0.008, 0.015):
        cabp = trimesh.util.concatenate([cab_flat(0.0003), grid_plane(0.5, 1.0, 0.2 - dep, 0.0, n=40).apply_translation([0, 0.5, 0])])
        gp, gp2 = os.path.join(td, f'fil{dep}.glb'), os.path.join(td, f'fil{dep}_f.glb')
        cabp.export(gp)
        FL.flatten_glb(gp, gp2, 0.0, RF)
        Vp0 = trimesh.load(gp, force='scene', process=False).dump(concatenate=True).vertices
        Vp1 = trimesh.load(gp2, force='scene', process=False).dump(concatenate=True).vertices
        pan = np.abs(Vp0[:, 2] - (0.2 - dep)) < 1e-6
        ok(f'филёнка {int(dep * 1000)} мм не стёрта выравниванием', pan.sum() > 100 and np.abs(Vp1[pan, 2] - Vp0[pan, 2]).max() < 1e-4, f'{pan.sum()} {np.abs(Vp1[pan, 2] - Vp0[pan, 2]).max()}')
    info_b = FL.flatten_glb(gb, gb2, 0.0, RF)
    ok('рифлёный фасад не сглаживается: вершины фасада остались', np.abs(trimesh.load(gb, force='scene', process=False).dump(concatenate=True).vertices
                                                                             - trimesh.load(gb2, force='scene', process=False).dump(concatenate=True).vertices)[:, 2].max() < 0.002, str(info_b))
    png2 = os.path.join(td, 'f2.png')
    Image.fromarray(np.dstack([np.full((300, 150, 3), 200, np.uint8), np.where(np.ones((300, 150), bool), 255, 0).astype(np.uint8)])).save(png2)
    ra = FC.check(gr, png2, role='комод', R=R, name='Комод тест')
    rb = FC.check(gr, png2, role='диван', R=R, name='Диван тест')
    ok('forma_check: корпусная роль с рябью — причина «рябь»; мягкая роль — не проверяется', any('рябь' in w for w in ra['причины']) and 'грани' not in rb, f'{ra["причины"]} {rb.get("грани")}')


# ── мягкая мебель: спинка и пустота внутри (forma_soft; диван Мелоу — спереди годен, спинки нет) ───────────────────────────────
import forma_soft as FS  # noqa: E402
RS = R['soft']


def sofa(back_h=0.9, hollow=False, depth=0.8):
    seat = box((1.6, 0.45, depth), (0, 0.225, 0))
    parts = [seat]
    if back_h:
        parts.append(box((1.6, back_h, 0.2), (0, back_h / 2, -depth / 2 + 0.1)))
    parts += [box((0.2, 0.7, depth), (-0.8, 0.35, 0)), box((0.2, 0.7, depth), (0.8, 0.35, 0))]       # подлокотники
    m = trimesh.util.concatenate(parts)
    return m


with tempfile.TemporaryDirectory() as td:
    paths = {}
    for nm, mesh in (('sofa', sofa()), ('flat', sofa(back_h=0)), ('low', sofa(back_h=0.0, depth=1.2))):
        paths[nm] = os.path.join(td, nm + '.glb')
        densify(mesh, 1).export(paths[nm])
    # пустота: сиденье-«корыто» — между передом и задом глубокий провал
    tub = trimesh.util.concatenate([box((1.6, 0.9, 0.2), (0, 0.45, 0.3)), box((1.6, 0.9, 0.2), (0, 0.45, -0.3)), box((1.6, 0.1, 0.8), (0, 0.05, 0))])
    paths['tub'] = os.path.join(td, 'tub.glb')
    densify(tub, 1).export(paths['tub'])
    d_ok = FS.defect(paths['sofa'], 0.0, 'диван', 'Диван прямой', RS)
    ok('диван со спинкой — годен (± контроль)', d_ok['проверяли'] and d_ok['ждём_спинку'] and not d_ok['огрех'] and d_ok['зад_минус_сиденье'] >= RS['back_min'], str(d_ok))
    d_flat = FS.defect(paths['flat'], 0.0, 'диван', 'Диван прямой', RS)
    ok('диван без спинки (блок с подлокотниками) — огрех «нет спинки»', d_flat['огрех'] and 'нет спинки' in d_flat['причина'], str(d_flat))
    d_k = FS.defect(paths['flat'], 0.0, 'диван', 'Кушетка Лаунж', RS)
    ok('кушетка без спинки не бракуется (спинку не ждём)', not d_k['ждём_спинку'] and not d_k['огрех'], str(d_k))
    d_low = FS.defect(paths['flat'], 0.0, 'кресло', 'Угловое кресло', RS, dims_h_cm=46)
    ok('низкое угловое кресло (каталожная высота 46 см) без спинки не бракуется', not d_low['ждём_спинку'] and not d_low['огрех'], str(d_low))
    d_p = FS.defect(paths['flat'], 0.0, 'пуф', 'Пуф', RS)
    ok('пуф: проверка не применяется', not d_p['проверяли'] and not d_p['огрех'])
    d_tub = FS.defect(paths['tub'], 0.0, 'кресло', 'Кресло-корыто', RS, dims_h_cm=50)
    ok('пустота внутри: провал между передом и задом ≥ pit_max — огрех', d_tub['огрех'] and 'пустота внутри' in d_tub['причина'], str(d_tub))
    ok('диван со спинкой: пустоты нет', d_ok['провал_под_сиденьем'] > -RS['pit_max'], str(d_ok))
    R_off = dict(R, soft=dict(RS, enabled=False))
    ok('карточки правил: soft.enabled читается', R_off['soft']['enabled'] is False and R['soft']['enabled'] is True)
    # приёмка 304 P2: короткая отдельная спинка (уже половины ширины, модульный диван), угловой, камера дальше 45°, две плиты без сиденья
    short = trimesh.util.concatenate([box((1.6, 0.45, 0.8), (0, 0.225, 0)), box((0.6, 0.9, 0.2), (0, 0.45, -0.3))])      # модуль без подлокотников: спинка короче половины ширины
    corner = trimesh.util.concatenate([box((2.4, 0.45, 0.8), (0, 0.225, -0.4)), box((2.4, 0.9, 0.2), (0, 0.45, -0.7)), box((0.8, 0.45, 0.8), (-0.8, 0.225, 0.4)), box((0.2, 0.7, 1.6), (-1.1, 0.35, 0)), box((0.2, 0.7, 0.8), (1.1, 0.35, -0.4))])
    slabs = trimesh.util.concatenate([box((0.2, 0.7, 0.8), (-0.9, 0.35, 0)), box((0.2, 0.7, 0.8), (0.9, 0.35, 0))])
    for nm, mesh in (('short', short), ('corner', corner), ('slabs', slabs)):
        paths[nm] = os.path.join(td, nm + '.glb')
        densify(mesh, 1).export(paths[nm])
    d_sh = FS.defect(paths['short'], 0.0, 'диван', 'Диван модульный', RS)
    ok('короткая отдельная спинка (40 % ширины) — годен, не «нет спинки»', not d_sh['огрех'] and d_sh['спинка_доля'] >= RS['back_share_min'], str(d_sh))
    H_sh, _ = FS.hmap(paths['short'], 0.0, RS['grid'])
    old_rows = np.array([np.nanmedian(r) if np.isfinite(r).sum() >= 3 else np.nan for r in H_sh])
    ok('короткая спинка: прежняя мера (медиана ряда) её не видела — зад−сиденье < back_min', np.nanmedian(old_rows[int(.85 * 36):]) - np.nanmedian(old_rows[int(.15 * 36):int(.5 * 36)]) < RS['back_min'])
    d_co = FS.defect(paths['corner'], 0.0, 'диван', 'Диван угловой', RS)
    ok('угловой диван (шезлонг спереди слева) — годен, без ложной «пустоты внутри»', not d_co['огрех'], str(d_co))
    d_50 = FS.defect(paths['sofa'], 50.0, 'диван', 'Диван прямой', RS)
    ok('камера 50° (> 45°) — «не проверено», не огрех и не ok по спинке', not d_50['проверяли'] and not d_50['огрех'] and '50' in d_50['не_проверено'], str(d_50))
    d_44 = FS.defect(paths['sofa'], 44.0, 'диван', 'Диван прямой', RS)
    ok('камера 44° — ещё проверяется', d_44['проверяли'] and not d_44['огрех'], str(d_44))
    ok('камера −50° и 130° — тоже «не проверено»', all(not FS.defect(paths['sofa'], y, 'диван', 'Диван прямой', RS)['проверяли'] for y in (-50.0, 130.0)))
    d_sl = FS.defect(paths['slabs'], 0.0, 'диван', 'Диван прямой', RS)
    ok('две плиты без сиденья — огрех «нет сиденья», не nan и не ok', d_sl['огрех'] and 'нет сиденья' in d_sl['причина'], str(d_sl))
    ok('отчёт без nan: значения None, JSON собирается', json.dumps(d_sl) and all(not (isinstance(v, float) and v != v) for v in d_sl.values()), str(d_sl))
    d_sl2 = FS.defect(paths['slabs'], 0.0, 'кресло', 'Кресло без спинки', RS)
    ok('две плиты без сиденья бракуются и у типа без спинки', d_sl2['огрех'], str(d_sl2))

# ── третий итог «не проверено» и выключатель правила (приёмка 11.12) ────────────────────────────────────────────────────────────
with tempfile.TemporaryDirectory() as td:
    gq, empty_png, full_png = (os.path.join(td, n) for n in ('q.glb', 'empty.png', 'full.png'))
    densify(cabinet(None), 4).export(gq)
    Image.fromarray(np.zeros((300, 150, 4), np.uint8)).save(empty_png)
    Image.fromarray(photo_alpha()).save(full_png)
    r_nophoto = FC.check(gq, None, role='комод', R=R)
    ok('нет фото → «не проверено» с причиной, не ok', r_nophoto['итог'] == 'не проверено' and any('нет фото' in w for w in r_nophoto['не_проверено']), str(r_nophoto['итог']))
    r_empty = FC.check(gq, empty_png, role='комод', R=R)
    ok('пустая вырезка фото → «не проверено», не ok', r_empty['итог'] == 'не проверено' and any('силуэт не измерен' in w for w in r_empty['не_проверено']), str(r_empty['итог']))
    Vq, _Fq = FC.load_mesh(gq)
    _a, _b, _h = (float(x) * 100 for x in (max(np.ptp(Vq, 0)[0], np.ptp(Vq, 0)[2]), min(np.ptp(Vq, 0)[0], np.ptp(Vq, 0)[2]), np.ptp(Vq, 0)[1]))
    qcard = {'Размеры: Длина габаритная': f'{_a:.0f}см', 'Размеры: Ширина габаритная': f'{_b:.0f}см', 'Размеры: Высота габаритная': f'{_h:.0f}см'}     # карточка = сама коробка: пропорции сходятся
    r_good = FC.check(gq, full_png, role='пуф', R=R, card_params=qcard)       # мягкая роль: порог провала выше — у синтетической коробки по краю прямоугольного фото остаются полоски
    ok('± контроль: фото на месте, форма цела — ok (не «не проверено»)', r_good['итог'] == 'ok' and r_good['не_проверено'] == [], str((r_good['итог'], r_good['причины'], r_good['не_проверено'])))
    r_cam = FC.check(gq, full_png, role='диван', name='Диван прямой', R=dict(R, soft=dict(R['soft'], yaw_max=0.0)))
    ok('мягкая роль, камера вне допуска → итог «не проверено» с причиной про камеру (не ok)', r_cam['итог'] == 'не проверено' and any('камера' in w for w in r_cam['не_проверено']) and not r_cam['причины'], str((r_cam['итог'], r_cam['причины'], r_cam['не_проверено'])))
    ok('код выхода CLI: не проверено = 4, не 0', FC.main([gq, empty_png, '--role', 'комод']) == 4 and FC.main([gq, full_png, '--role', 'пуф', '--params', json.dumps(qcard, ensure_ascii=False)]) == 0)
    r_noc = FC.check(gq, full_png, role='пуф', R=R)
    ok('карточки нет (размеры не переданы) → итог «не проверено» с причиной про пропорции, не ok', r_noc['итог'] == 'не проверено' and any('пропорции' in w for w in r_noc['не_проверено']), str((r_noc['итог'], r_noc['не_проверено'])))
    r_deep = FC.check(gq, full_png, role='диван', name='Диван прямой', R=R, card_params={'Размеры: Длина габаритная': f'{_a:.0f}см', 'Размеры: Ширина габаритная': f'{_b / 2.2:.0f}см', 'Размеры: Высота габаритная': f'{_h:.0f}см'})
    ok('диван: модель вдвое глубже карточки — причина «пропорции не сходятся» в итоге (рабочая связка check → forma_prop)', any('пропорции не сходятся' in w for w in r_deep['причины']), str((r_deep['итог'], r_deep['причины'], r_deep['не_проверено'])))
    R_off = dict(R, enabled=False)
    r_off = FC.check(gq, full_png, role='комод', R=R_off)
    ok('forma-check.json: enabled=false читается — итог «не проверено», не ok', r_off['итог'] == 'не проверено' and r_off['не_проверено'], str(r_off))

    # ── повторяемость и версия кода (Холден 11.12: ok → огрех от смены кода в рабочей копии, не от случайности) ──────────────────────────────────────────
    import json as _json
    import shutil
    import subprocess
    outs = {_json.dumps(FC.check(gq, full_png, role='пуф', R=R), sort_keys=True, default=str) for _ in range(10)}
    ok('forma_check.check: 10 запусков на одном GLB и фото — один и тот же ответ', len(outs) == 1, str(len(outs)))
    ver = _json.loads(next(iter(outs)))['версия']
    ok('в ответе есть «версия» из 12 знаков', isinstance(ver, str) and len(ver) == 12, str(ver))
    ok('«версия» есть и при enabled=false (итог «не проверено»)', len(r_off.get('версия', '')) == 12, str(r_off))
    ok('«версия» зависит от переданных порогов R: другой порог — другая версия, тот же — та же',
       FC.code_version(R) != FC.code_version(dict(R, weld_tol=R['weld_tol'] * 2)) and FC.code_version(R) == FC.code_version(dict(R)) and r_off['версия'] == FC.code_version(R_off))
    # процесс, у которого после загрузки правили файлы, отвечает загруженным кодом: версия при загрузке ≠ пересчёт с диска не нужен, версия не должна «подхватить» правку
    cp = os.path.join(td, 'trellis_copy')
    os.makedirs(cp)
    for _f in os.listdir(HERE):
        if _f.startswith('forma_') and _f.endswith('.py'):
            shutil.copy(os.path.join(HERE, _f), cp)
    prog = ("import sys, json; sys.path.insert(0, %r); import forma_check as F; a = F.code_version({}); "
            "open(%r, 'a').write('\\n# правка после загрузки\\n'); b = F.code_version({}); print(json.dumps([a, b]))") % (cp, os.path.join(cp, 'forma_flat.py'))
    pr = subprocess.run([sys.executable, '-I', '-W', 'ignore', '-c', prog], capture_output=True, text=True)
    va, vb = _json.loads(pr.stdout.strip().splitlines()[-1]) if pr.stdout.strip() else (None, None)
    ok('правка forma_*.py ПОСЛЕ загрузки модуля версию не меняет (отпечаток считается один раз при загрузке)', va is not None and va == vb, pr.stderr[-200:])
    pr2 = subprocess.run([sys.executable, '-I', '-W', 'ignore', '-c', "import sys, json; sys.path.insert(0, %r); import forma_check as F; print(F.code_version({}))" % cp], capture_output=True, text=True)
    ok('новый процесс после правки файла — уже другая версия', pr2.stdout.strip() and pr2.stdout.strip() != va, pr2.stdout[-80:] + pr2.stderr[-120:])

# ── задняя стенка корпуса (Орматек 576403: сзади изнанка дверей; контроль — 125847 со сплошной спиной) ───────────────────────────────────────────────────
import forma_rear as FR  # noqa: E402


def cupboard(back=True, rot=0.0, shelf=True):
    """шкаф 1,0×1,8×0,4 м: боковины, верх/низ, двери спереди (+z), спинка сзади — или без неё; повёрнут вокруг вертикали на rot градусов."""
    W, H, D, t = 1.0, 1.8, 0.4, 0.02
    parts = [((t, H, D), (-W / 2, 0, 0)), ((t, H, D), (W / 2, 0, 0)), ((W, t, D), (0, H / 2, 0)), ((W, t, D), (0, -H / 2, 0)), ((W, H, t), (0, 0, D / 2))]
    if back:
        parts.append(((W, H, t), (0, 0, -D / 2)))
    if shelf:
        parts.append(((W, t, D * 0.9), (0, 0.2, 0)))
    ms = []
    for ext, c in parts:
        b = trimesh.creation.box(extents=ext)
        b.apply_translation(c)
        ms.append(b)
    m = trimesh.util.concatenate(ms)
    m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rot), [0, 1, 0]))
    return np.asarray(m.vertices, float), np.asarray(m.faces)


RR = dict(R['rear'])
for rot in (0.0, 35.0, -40.0):
    Vb, Fb = cupboard(True, rot)
    Vn_, Fn_ = cupboard(False, rot)
    d_back = FR.defect(Vb, Fb, rot, RR)
    d_open = FR.defect(Vn_, Fn_, rot, RR)
    ok(f'шкаф со спинкой, повёрнут на {rot:g}° — стенка есть (не огрех)', d_back['проверяли'] and not d_back['огрех'], str(d_back))
    ok(f'шкаф БЕЗ спинки, повёрнут на {rot:g}° — «нет задней стенки»', d_open['проверяли'] and d_open['огрех'] and 'нет задней стенки' in d_open['причина'], str(d_open))
Vb, Fb = cupboard(True, 38.0)
Vn_, Fn_ = cupboard(False, 38.0)
def cupboard_dividers(back, rot):
    """шкаф с частыми вертикальными перегородками поперёк ширины: площадь граней с нормалью вдоль ширины больше, чем у фронта (как узкая обувница 275262: ось выходила на 90° в сторону)."""
    V0, F0 = cupboard(back, 0.0)
    ms = [trimesh.Trimesh(V0, F0)]
    for x in (-0.3, -0.1, 0.1, 0.3):
        b = trimesh.creation.box(extents=(0.02, 1.76, 0.38))
        b.apply_translation((x, 0, 0))
        ms.append(b)
    m = trimesh.util.concatenate(ms)
    m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(rot), [0, 1, 0]))
    return np.asarray(m.vertices, float), np.asarray(m.faces)


for rot in (0.0, 35.0, -40.0):
    Vd, Fd = cupboard_dividers(False, rot)
    az = FR.front_azimuth(Vd, Fd, rot)
    ok(f'шкаф с перегородками (по площади «перед» было бы боковиной), повёрнут на {rot:g}°: перед — по короткой стороне основания (ось верна)', abs(((az - rot) + 180.0) % 360.0 - 180.0) < 3.0, f'az={az:.1f}')
    Vd2, Fd2 = cupboard_dividers(True, rot)
    ok(f'тот же шкаф со спинкой на {rot:g}°: не огрех; без спинки — огрех (раньше видна боковина и «нет стенки» пропускалось)', not FR.defect(Vd2, Fd2, rot, RR)['огрех'] and FR.defect(Vd, Fd, rot, RR)['огрех'], str(FR.defect(Vd, Fd, rot, RR)))
ok('камера фото на 38° от фронта корпуса (как у подгонки по силуэту): спинка есть — не огрех, нет — огрех',
   not FR.defect(Vb, Fb, 0.0, RR)['огрех'] and FR.defect(Vn_, Fn_, 0.0, RR)['огрех'])
ok('фронт — направление из пары, ближнее к камере фото: камера сзади (180°) — «зад» и «перед» меняются местами',
   abs(abs(FR.front_azimuth(*cupboard(True, 0.0), 180.0)) - 180.0) < 1.0 and abs(FR.front_azimuth(*cupboard(True, 0.0), 0.0)) < 1.0)
ok('правило rear читается: включено; refuse=true (по замеру на 75: поймала 2 из 2, зря 1 — не больше одного ложного, директор 11.12)', RR['enabled'] is True and RR['refuse'] is True)
ok('«refuse»: при false причина уходит в подсказки, при true — в причины отказа (по коду check)',
   "rep.setdefault('подсказки', [])" in open(os.path.join(HERE, 'forma_check.py'), encoding='utf-8').read() and "why.append(zr['причина'])" in open(os.path.join(HERE, 'forma_check.py'), encoding='utf-8').read())

# ── пропорции против карточки (диван Брера: глубокое «корыто» при ok; Навис, угловой Босс проходят) ──────────────────────────────────────────────────────
import forma_prop as FP  # noqa: E402

RP = dict(R['prop'])


def boxV(x, y, z):
    m = trimesh.creation.box(extents=(x, y, z))
    return np.asarray(m.vertices, float)


def card(L, W, H, D=None):
    p = {'Размеры: Длина габаритная': f'{L}см', 'Размеры: Ширина габаритная': f'{W}см', 'Размеры: Высота габаритная': f'{H}см'}
    if D:
        p['Размеры: Глубина габаритная'] = f'{D}см'
    return p


r = FP.report(boxV(2.05, 0.9, 1.12 * 0.9), card(205, 112, 92), RP, 'диван')
ok('диван по карточке (модель 205×92×101 против 205×112×92): проходит', r['проверяли'] and not r['огрех'], str(r))
r = FP.report(boxV(2.05, 0.65, 1.4), card(205, 78, 92), RP, 'диван')
ok('диван — глубокое «корыто» (Брера: глубина/длина у модели 0,68, у карточки 0,38 — отклонение ≥ 1,7): огрех «пропорции не сходятся»', r['огрех'] and 'пропорции не сходятся' in r['причина'] and r['худшая_ось'] == 'глубина', str(r))
r = FP.report(boxV(0.78, 0.83, 0.6), card(86, 78, 92), RP, 'кресло')
ok('кресло (как Навис: отклонение ≈ 1,2) — проходит', not r['огрех'], str(r))
ok('поворот модели на 90° (длина по z) — тот же результат: оси по стороне не привязаны', FP.report(boxV(1.4, 0.65, 2.05), card(205, 78, 92), RP, 'диван')['отклонение'] == FP.report(boxV(2.05, 0.65, 1.4), card(205, 78, 92), RP, 'диван')['отклонение'])
def rotV(V, deg):
    t = np.radians(deg)
    return np.stack([V[:, 0] * np.cos(t) + V[:, 2] * np.sin(t), V[:, 1], -V[:, 0] * np.sin(t) + V[:, 2] * np.cos(t)], 1)


_d0 = FP.report(boxV(1.63, 0.81, 0.41), card(163, 41, 81), RP, 'комод')
_d1 = FP.report(rotV(boxV(1.63, 0.81, 0.41), 25.0), card(163, 41, 81), RP, 'комод')
ok('модель повёрнута в мире на 25° (как корпуса из пайплайна): габарит по рамке минимальной площади — отклонение то же, не раздутое осями мира',
   abs(_d0['отклонение'] - _d1['отклонение']) < 0.03 and _d1['отклонение'] < 1.1, str((_d0['отклонение'], _d1['отклонение'])))
r = FP.report(boxV(1.63, 0.81, 0.53), card(163, 41, 81), RP, 'комод')
ok('корпусная мебель, глубина больше карточки в 1,3 раза (как годные комоды Дигарс, Брисон, Изи на замере): проходит', r['проверяли'] and not r['огрех'], str(r))
r = FP.report(boxV(1.63, 0.8, 0.9), card(163, 41, 81), RP, 'комод')
ok('корпусная мебель, глубина вдвое больше карточки (2,2×): огрех — один порог на все типы (после перехода на рамку минимальной площади годные ≤ 1,53)', r['огрех'] and r['порог'] == RP['max_dev'], str(r))
r = FP.report(boxV(1.8, 0.5, 0.95), card(180, 22, 50), RP, 'тв-тумба')
ok('корпусная мебель, глубина в 4 раза больше карточки: огрех', r['огрех'], str(r))
ok('порог по типу переопределяется правилом (max_dev_by_role), роль с номером «диван 2» берёт порог дивана; без переопределения — общий порог',
   FP.limit('диван 2', dict(RP, max_dev_by_role={'диван': 1.2})) == 1.2 and FP.limit('комод', dict(RP, max_dev_by_role={'диван': 1.2})) == RP['max_dev'] and FP.limit(None, RP) == RP['max_dev'])
for bad_p, what in ((None, 'карточки нет'), ({}, 'пустая карточка'), ({'Размеры: Длина габаритная': '100см', 'Размеры: Ширина габаритная': '50см'}, 'нет высоты'),
                    ({'Размеры: Длина габаритная': '100см', 'Размеры: Высота габаритная': '50см'}, 'один горизонтальный размер')):
    r = FP.report(boxV(1, 0.5, 0.5), bad_p, RP, 'диван')
    ok(f'{what} — «не измерено», не ok и не огрех', r['проверяли'] is False and r.get('не_проверено') and 'огрех' not in r, str(r))
ok('правило prop: включено, отказ true, порог между годными (≤ 1,53) и Брерой (1,75)', RP['enabled'] is True and RP['refuse'] is True and 1.53 < RP['max_dev'] < 1.75)

# ── выпрямление и сторож углов (T-20261211-rovno): прямые углы после масштаба по осям мира ──
import forma_pryamo as FY  # noqa: E402
RY = R['pryamo']


def tilt_rot(V, yaw_deg, tilt_deg):
    """Как сырая форма нейросети: ящик, повёрнутый вокруг вертикали и наклонённый вокруг X."""
    t = np.radians(tilt_deg)
    Vt = np.stack([V[:, 0], V[:, 1] * np.cos(t) - V[:, 2] * np.sin(t), V[:, 1] * np.sin(t) + V[:, 2] * np.cos(t)], 1)
    return rotV(Vt, yaw_deg)


def box_mesh(ex, yaw, tilt, shear=0.0):
    b = trimesh.creation.box(extents=ex)
    Vb = np.asarray(b.vertices, float)
    Vb = Vb + np.stack([shear * Vb[:, 2], 0 * Vb[:, 1], 0 * Vb[:, 0]], 1)
    return tilt_rot(Vb, yaw, tilt), np.asarray(b.faces, np.int64)


Vq, Fq = box_mesh((1.6, 0.9, 0.4), 20.0, 8.0)
a_raw = FY.angles(Vq, Fq)
Rq, iq = FY.orientation(Vq, Fq)
ok('ящик повёрнут на 20° и наклонён на 8°: выпрямление находит поворот ≈ 20° и наклон ≈ 8°', abs(abs(iq['поворот']) - 20) < 1.5 and abs(iq['наклон'] - 8) < 1.0, str(iq))
a_str = FY.angles(Vq @ Rq.T, Fq)
ok('после выпрямления: верх от горизонта ≤ 1°, перед–бок и перед–верх 90 ± 2°', a_str['верх_от_горизонта'] <= RY['tilt_max'] and abs(a_str['перед_бок'] - 90) <= RY['angle_tol'] and abs(a_str['перед_верх'] - 90) <= RY['angle_tol'], str(a_str))
Sq = np.array([1.3, 0.8, 1.6])                              # масштаб по осям МИРА в родительском узле: подгонка под карточку
ok('сперва выпрямить, потом масштаб по осям мира (родитель scale, дочерний поворот): углы остаются 90°', not FY.guard(FY.angles((Vq @ Rq.T) * Sq, Fq), RY, straightened=True)[0], str(FY.angles((Vq @ Rq.T) * Sq, Fq)))
a_old = FY.angles(Vq * Sq, Fq)
ok('прежний порядок (масштаб по осям мира у повёрнутой формы) косит: перед–бок уходит от 90° больше чем на 5° — ради этого и выпрямляем сперва', a_old['перед_бок'] is not None and abs(a_old['перед_бок'] - 90) > 5, str(a_old))
okA, _, whyA = FY.stretch_ok((1, 1, 1), (1.8, 1.0, 1.0), 0.40)
okB, _, _ = FY.stretch_ok((1, 1, 1), (1.2, 1.0, 1.0), 0.40)
ok('stretch_ok: по оси больше 40 % — отказ с причиной, до 40 % — можно', (not okA) and 'заново' in whyA and okB, whyA)
Vc, Fc = box_mesh((1.6, 0.9, 0.4), 20.0, 8.0, shear=0.6)     # форма, косая сама по себе (параллелограмм в плане)
ac = FY.angles(*(lambda Rm: (Vc @ Rm.T, Fc))(FY.orientation(Vc, Fc)[0]))
ok('косая сама по себе форма (параллелограмм ≈ 59°) после выпрямления остаётся косой — сторож её ловит', bool(FY.guard(ac, RY, straightened=True)[0]), str(ac))
gd = os.path.join(os.environ.get('TMPDIR', '/tmp'), 'pryamo-test')
os.makedirs(gd, exist_ok=True)
g_ok, g_skew = os.path.join(gd, 'ok.glb'), os.path.join(gd, 'skew.glb')
trimesh.Trimesh(Vq, Fq, process=False).export(g_ok)
trimesh.Trimesh(Vc, Fc, process=False).export(g_skew)
r_ok = FC.check(g_ok, None, 'комод', R, 'тест')
r_sk = FC.check(g_skew, None, 'комод', R, 'тест')
ok('forma_check: ровный ящик, повёрнутый на 20° и наклонённый на 8° — без причин «углы формы» (поворот и наклон снимаются до проверки)', not any('углы формы' in w or 'наклонена' in w for w in r_ok['причины']), str(r_ok['причины']))
ok('forma_check: косой ящик — причина «углы формы косые», итог огрех', any('углы формы косые' in w for w in r_sk['причины']) and r_sk['итог'] == 'огрех', str(r_sk['причины']))
ok('правило pryamo: включено, отказ true, допуск 2°, наклон ≤ 1°', RY['enabled'] is True and RY['refuse'] is True and RY['angle_tol'] == 2.0 and RY['tilt_max'] == 1.0)

# ── приёмка 11.12 (советник, ответ 62): неизмеренный угол не «годен»; круглое — по контуру плана ──
def shear_box(ex, ang_deg):
    """Ящик, у которого боковая грань наклонена к фронтальной на ang_deg (параллелограмм в плане): сдвиг x на z/tan(ang)."""
    b = trimesh.creation.box(extents=ex)
    Vb = np.asarray(b.vertices, float)
    Vb = Vb + np.stack([Vb[:, 2] / np.tan(np.radians(ang_deg)), 0 * Vb[:, 1], 0 * Vb[:, 0]], 1)
    return Vb, np.asarray(b.faces, np.int64)


def verdict(Vv, Fv):
    Rm, _ = FY.orientation(Vv, Fv)
    return FY.guard(FY.angles(Vv @ Rm.T, Fv), RY, straightened=True)


for ex, what in (((1.0, 0.8, 1.0), 'план 1×1'), ((0.5, 0.8, 0.4), 'план 0,5×0,4')):
    for ang_deg in (45.0, 50.0):
        Vs_, Fs_ = shear_box(ex, ang_deg)
        w_, u_ = verdict(Vs_, Fs_)
        ok(f'{what}, боковая грань под {ang_deg:g}° — отказ «углы формы косые» (не круглое, не «годна»)', any('перед–бок' in x and 'косые' in x for x in w_) and not FY.is_round(Vs_), str((w_, u_, FY.plan_circularity(Vs_))))
for ang_deg in (59.0, 70.0, 85.0):
    Vs_, Fs_ = shear_box((2.0, 0.5, 0.1), ang_deg)
    w_, u_ = verdict(Vs_, Fs_)
    ok(f'план 2×0,1, угол {ang_deg:g}° — «не проверено» (перед–бок не измерен), не годна и не отказ', not w_ and any('перед–бок не измерен' in x for x in u_), str((w_, u_)))
pf = trimesh.creation.cylinder(radius=0.4, height=0.4, sections=48)           # настоящий пуф: цилиндр, ось вдоль Y
Vp = np.asarray(pf.vertices, float)[:, [0, 2, 1]]
Fp = np.asarray(pf.faces, np.int64)
wp_, up_ = verdict(Vp, Fp)
ok('настоящий пуф (круглый в плане) — круглое по контуру, без отказа и без «не измерено»', FY.is_round(Vp) and not wp_ and not up_, str((FY.plan_circularity(Vp), wp_, up_)))
ok('круглость контура: круг 1,0; квадрат ≈ 0,785; ящик 1,6×0,4 ≈ 0,6 — порог 0,90 между кругом и всем остальным', FY.plan_circularity(Vp) > 0.97 and 0.7 < FY.plan_circularity(shear_box((1, 0.8, 1), 90.0)[0]) < 0.82)
w_, u_ = verdict(*box_mesh((1.6, 0.9, 0.4), 20.0, 8.0))
ok('прямой повёрнутый ящик: углы измерены — ни отказов, ни «не измерено»', not w_ and not u_, str((w_, u_)))
g_thin = os.path.join(gd, 'thin.glb')
trimesh.Trimesh(*shear_box((2.0, 0.5, 0.1), 70.0), process=False).export(g_thin)
r_th = FC.check(g_thin, None, 'комод', R, 'тест')
ok('forma_check: неизмеренный перед–бок идёт в «не проверено» (итог не «ok»)', r_th['итог'] != 'ok' and any('перед–бок не измерен' in x for x in r_th['не_проверено']), str((r_th['итог'], r_th['не_проверено'])))
Vy, Fy = box_mesh((1.6, 0.9, 0.4), 43.0, 0.0)
_, iy = FY.orientation(Vy, Fy)
ok('поворот больше 40° (ящик на 43°: наименьший из четырёх — 43°) — «глазом»', 'глазом' in iy and iy['глазом'], str(iy))
_, iy2 = FY.orientation(*box_mesh((1.6, 0.9, 0.4), 20.0, 0.0))
ok('поворот 20° — «глазом» не нужен', not iy2['глазом'], str(iy2))
Vz, Fz = box_mesh((1.6, 0.9, 0.4), 20.0, 0.0)
for cam, want in ((0.0, 20.0), (90.0, 110.0), (-90.0, -70.0)):
    Rz, iz = FY.orientation(Vz, Fz, cam_yaw=cam + 20.0)
    ok(f'камера фото на {cam + 20:g}° → из четырёх поворотов берётся ближайший к камере (поворот {want:g}°, а не наименьший)', abs(iz['поворот'] - want) < 1.5 or abs(abs(iz['поворот']) - abs(want)) < 1.5, str(iz))
Vtl = box_mesh((1.6, 0.9, 0.4), 0.0, 25.0)[0]                       # наклон 25°: высота рамки по осям мира раздута; выпрямленный габарит — по карточке
Rtl, _ = FY.orientation(Vtl, box_mesh((1.6, 0.9, 0.4), 0.0, 25.0)[1])
_h_raw, _h_str = float(np.ptp(Vtl[:, 1])), float(np.ptp((Vtl @ Rtl.T)[:, 1]))
ok('пропорции по выпрямленным вершинам: у ящика, наклонённого на 25°, высота после выпрямления ≈ 0,9 (по сырым — раздута)', abs(_h_str - 0.9) < 0.02 and _h_raw > 0.95, str((_h_raw, _h_str)))

# ── приёмка 11.12 (директор, комод Изи): третий угол бок–верх — сдвиг в плоскости фасада ──
def facade_shear(ex, deg):
    """Ящик, у которого кромки фасада (плоскость z = const) наклонены вбок на deg: x += y·tan(deg). Перед–бок и перед–верх остаются 90°, меняется только бок–верх."""
    b = trimesh.creation.box(extents=ex)
    Vb = np.asarray(b.vertices, float).copy()
    Vb[:, 0] += Vb[:, 1] * np.tan(np.radians(deg))
    return Vb, np.asarray(b.faces, np.int64)


for deg in (5.0, 3.0):
    Vh, Fh = facade_shear((1.6, 0.9, 0.4), deg)
    ah = FY.angles(Vh, Fh)
    wh, uh = FY.guard(ah, RY, straightened=True)
    ok(f'ящик со сдвигом {deg:g}° в плоскости фасада: перед–бок и перед–верх 90°, бок–верх {90 - deg:g}° — отказ «бок–верх»',
       abs(ah['перед_бок'] - 90) < 0.5 and abs(ah['перед_верх'] - 90) < 0.5 and abs(ah['бок_верх'] - (90 - deg)) < 0.5 and any('бок–верх' in x for x in wh), str((ah, wh)))
Vh1, Fh1 = facade_shear((1.6, 0.9, 0.4), 1.0)
ok('сдвиг 1° в плоскости фасада — в допуске 2°, отказа нет', not FY.guard(FY.angles(Vh1, Fh1), RY, straightened=True)[0])
ok('прямой ящик: бок–верх 90°', abs(FY.angles(*box_mesh((1.6, 0.9, 0.4), 0.0, 0.0))['бок_верх'] - 90) < 0.5)
_, ush = verdict(*facade_shear((1.6, 0.9, 0.4), 5.0))
Vd, Fd = facade_shear((1.6, 0.9, 0.4), 5.0)
Ad, idd = FY.affine_fix(Vd, Fd, 8.0)
ok('affine_fix: ящик со сдвигом 5° → матрица; после неё углы 90 ± 0,5 и отказа нет', Ad is not None and not FY.guard(FY.angles(Vd @ Ad.T, Fd), RY, straightened=True)[0]
   and max(abs(FY.angles(Vd @ Ad.T, Fd)[k] - 90) for k in ('перед_бок', 'перед_верх', 'бок_верх')) < 0.5, str((idd, None if Ad is None else FY.angles(Vd @ Ad.T, Fd))))
ok('affine_fix: размеры «грань–грань» после правки те же (1,6 × 0,9 × 0,4 ± 1 %)', sorted(np.round(np.ptp(Vd @ Ad.T, axis=0), 2)) == [0.4, 0.9, 1.6] or np.allclose(np.ptp(Vd @ Ad.T, axis=0), [1.6, 0.9, 0.4], rtol=0.02), str(np.ptp(Vd @ Ad.T, axis=0)))
ok('affine_fix: определитель > 0, нет зеркала', np.linalg.det(Ad) > 0.9)
Vd10, Fd10 = facade_shear((1.6, 0.9, 0.4), 10.0)
A10, i10 = FY.affine_fix(Vd10, Fd10, 8.0)
ok('affine_fix: сдвиг 10° больше предела 8° — отказ (None), причина названа', A10 is None and '10' in i10 or (A10 is None and 'предел' in i10), str(i10))
Vq, Fq = shear_box((1.0, 0.8, 1.0), 50.0)
Aq, iq = FY.affine_fix(Vq, Fq, 8.0)
ok('affine_fix: косая 40° (план 1×1 под 50°) — не правим', Aq is None, str(iq))
# круглые: перед–верх меряем, отклонение > 2° — «глазом», не отказ и не «годна»
fr = trimesh.creation.cylinder(radius=0.4, height=0.4, sections=8)       # восьмигранник: контур круглый (0,95), боковые грани плоские — пик нормалей находится
Vf = np.asarray(fr.vertices, float)[:, [0, 2, 1]].copy()
Vf[:, [0, 2]] *= (1 - 0.5315 * Vf[:, [1]])                       # конус ножки: наклон боковой грани ≈ 12° (как у стула)
wf, uf = verdict(Vf, np.asarray(fr.faces, np.int64))
af = FY.angles(Vf, np.asarray(fr.faces, np.int64))
ok('круглая форма с наклоном боковой грани 12°: перед–верх меряем (≈ 78°), итог «глазом» — не отказ и не «годна»', af['круглое'] and 70 < af['перед_верх'] < 85 and not wf and any(x.startswith('глазом') for x in uf), str((af, wf, uf)))
ok('настоящий пуф: «глазом» нет (перед–верх 90°)', not any(x.startswith('глазом') for x in verdict(Vp, Fp)[1]))

# ── правила директора 11.12 (verdikty.md): 1 поворот плана, 2 оторванный кусок, 3 «глазом» там, где углы неприменимы, 4 мягкая мебель — допуск 3° ──
_R = dict(RY)
ok('п.4: допуск мягкой мебели 3°, роли диван/кресло/пуф/кровать — в правиле', _R.get('angle_tol_soft') == 3.0 and FY.role_kind('диван', 'Диван прямой Кела', _R) == 'soft' and FY.role_kind('кресло', 'Угловое кресло', _R) == 'soft')
ok('п.3: роли лампа/торшер/стул — «глазом»; «Настольная лампа» — лампа, не стол; журнальный стол — корпусной', FY.role_kind('лампа', 'Настольная лампа Дэнди', _R) == 'eye' and FY.role_kind('стул полубарный', 'Стул Эйлин', _R) == 'eye'
   and FY.role_kind('столик', 'Журнальный стол Алонсо', _R) == 'corpus')
Vs25, Fs25 = facade_shear((1.6, 0.9, 0.4), 2.5)                                 # перекос 2,5°: у коробки — отказ, у мягкой мебели (допуск 3°) — нет
a25 = FY.angles(Vs25, Fs25)
ok('п.4: перекос 2,5° — обычная мебель отказ, мягкая — годна', bool(FY.guard(a25, _R, straightened=True)[0]) and not FY.guard(a25, _R, straightened=True, kind='soft')[0], str(a25))
Vs5, Fs5 = facade_shear((1.6, 0.9, 0.4), 5.0)
w5, u5 = FY.guard(FY.angles(Vs5, Fs5), _R, straightened=True, kind='eye')
ok('п.3: лампа/стул с перекосом 5° — не отказ, а «глазом: …»', not w5 and any(x.startswith('глазом') and 'бок–верх' in x for x in u5), str((w5, u5)))
free_ang = {'круглое': False, 'перед_бок': 84.0, 'перед_верх': 90.0, 'бок_верх': 90.0, 'доля_верха': 0.3, 'верх_от_горизонта': 0.0, 'заполнение_плана': 0.6, 'поворот_плана': 0.0}
wf2, uf2 = FY.guard(free_ang, _R, straightened=True)
ok('п.3: свободная столешница (заполнение плана 0,6 < 0,75) — углы «глазом», не отказ', not wf2 and any(x.startswith('глазом') for x in uf2), str((wf2, uf2)))
rect_ang = dict(free_ang, заполнение_плана=0.95)
ok('прямоугольный план (0,95) с тем же перекосом 6° — отказ, как раньше', bool(FY.guard(rect_ang, _R, straightened=True)[0]))
# п.1: поворот плана — выравнивание по наименьшему прямоугольнику
Vr25, Fr25 = box_mesh((1.6, 0.9, 0.4), 25.0, 0.0)
my, fl_ = FY.plan_mar(Vr25)
ok('п.1: наименьший прямоугольник плана повёрнутого на 25° ящика — 25° (по модулю), заполнение ≈ 1', abs(abs(my) - 25.0) < 0.6 and fl_ > 0.98, str((my, fl_)))
_old = FY.ANISO_MIN
FY.ANISO_MIN = 5.0                                                              # граней-опоры «нет» (анизотропия ниже порога) — работает запасной путь по плану
try:
    Rpl, ipl = FY.orientation(Vr25, Fr25)
finally:
    FY.ANISO_MIN = _old
my2, _ = FY.plan_mar(Vr25 @ Rpl.T)
ok('п.1: запасной поворот по плану ставит предмет фасадом вперёд (остаток < 0,6°), пометка «по_плану»', abs(my2) < 0.6 and 'по_плану' in ipl, str((my2, ipl)))
ok('п.1: после выпрямления остаток поворота плана > 3° — «глазом: предмет стоит не фасадом вперёд»', any(x.startswith('глазом') and 'повёрнут' in x for x in FY.guard(dict(rect_ang, перед_бок=90.0, поворот_плана=12.0), _R, straightened=True)[1]))
# приёмка b9a82fdfa, P1: наклонная спинка/подлокотник у сидений — перед–верх и бок–верх «глазом», не отказ; у корпусных — отказ
_base = {'круглое': False, 'перед_бок': 90.0, 'доля_верха': 0.3, 'верх_от_горизонта': 0.0, 'заполнение_плана': 0.95, 'поворот_плана': 0.0}
_k = lambda role, name='': FY.role_kind(role, name, _R)  # noqa: E731
for nm, role, pv, bv in (('стул со спинкой 15°', 'стул', 75.0, 90.0), ('кресло со спинкой 12°', 'кресло', 78.0, 90.0), ('кресло с подлокотником 10°', 'кресло', 90.0, 80.0),
                         ('диван, спинка 14°', 'диван', 76.0, 90.0), ('кровать, изголовье 11°', 'кровать', 79.0, 90.0)):
    w_, u_ = FY.guard(dict(_base, перед_верх=pv, бок_верх=bv), _R, straightened=True, kind=_k(role))
    ok(f'P1: {nm} — без отказа, «глазом»', not w_ and any(x.startswith('глазом') for x in u_), str((w_, u_)))
w_, u_ = FY.guard(dict(_base, перед_верх=85.0, бок_верх=90.0), _R, straightened=True, kind=_k('шкаф', 'Шкаф Лесли'))
ok('P1: шкаф с перед–верх 85° — отказ', bool(w_) and _k('шкаф') == 'corpus', str((w_, u_)))
w_, u_ = FY.guard(dict(_base, перед_верх=85.0, бок_верх=90.0), _R, straightened=True)
ok('P1: kind не задан — по-прежнему строго (отказ)', bool(w_))
# директор 11.12 13:40: у сидений наклон верха 1–3° — «глазом», больше 3° — отказ; число — в rules (tilt_eye_max); корпусные — строго
_tilt = lambda deg, role: FY.guard(dict(_base, перед_верх=90.0, бок_верх=90.0, верх_от_горизонта=deg), _R, straightened=True, kind=_k(role))  # noqa: E731
ok('сиденье (стул): верх наклонён 1,3° — «глазом», не отказ', not _tilt(1.3, 'стул')[0] and any(x.startswith('глазом') and 'верх от горизонта' in x for x in _tilt(1.3, 'стул')[1]), str(_tilt(1.3, 'стул')))
ok('сиденье (кресло): верх наклонён 3,5° — отказ', bool(_tilt(3.5, 'кресло')[0]))
ok('сиденье: наклон 0,8° — годна без «глазом»', not _tilt(0.8, 'стул')[0] and not _tilt(0.8, 'стул')[1])
ok('корпусной (шкаф): наклон 1,3° — отказ как раньше', bool(_tilt(1.3, 'шкаф')[0]))
ok('число tilt_eye_max берётся из rules, а не из кода', _R.get('tilt_eye_max') == 3.0)
ok('P1: перед–бок у кресла 15° — по-прежнему отказ (законна только наклонная «верх»-грань)', bool(FY.guard(dict(_base, перед_бок=75.0, перед_верх=90.0, бок_верх=90.0), _R, straightened=True, kind=_k('кресло', 'Кресло'))[0]))
# п.2: оторванный кусок
isl_main = trimesh.creation.box(extents=(1.0, 1.0, 1.0)).subdivide().subdivide().subdivide()
isl_far = trimesh.creation.box(extents=(0.3, 0.3, 0.3)).subdivide()          # коробка куска ВНУТРИ коробки тела, но кусок не касается тела (вешалка Изи графит, Вест)
isl_near = trimesh.creation.box(extents=(0.3, 0.3, 0.3)).subdivide()         # вершина куска в 1 см от угла тела: касается — не оторван
isl_near.apply_translation((0.66, 0.66, 0.66))
RO = R['ostrova']


def _isl(a, b):
    cc = trimesh.util.concatenate([a, b])
    Vw_, Fw_ = FC.weld(np.asarray(cc.vertices, float), np.asarray(cc.faces, np.int64), 1e-4)
    return FC.islands(Vw_, Fw_, RO)['лишних']


ex = _isl(isl_main, isl_far)
ok('п.2: кусок внутри габарита тела, но с зазором ≥ 5 % габарита, доля ≥ 2 % — «оторван» (лишний кусок с зазором)', bool(ex) and ex[0].get('зазор_доля', 0) >= 0.05, str(ex))
ok('п.2: кусок почти касается тела (зазор ≈ 1 %) — не отказ', not _isl(isl_main, isl_near), str(_isl(isl_main, isl_near)))
# трапеция / клин: противоположные грани не параллельны
def trapezoid(h=0.5, top_half=0.85):
    P = [(-1.0, 0.0), (1.0, 0.0), (top_half, 1.0), (-top_half, 1.0)]
    Vt = np.array([(x, y0, z) for y0 in (0.0, h) for x, z in P], float)
    Ft = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7)] + [(i, (i + 1) % 4, 4 + (i + 1) % 4) for i in range(4)] + [(i, 4 + (i + 1) % 4, 4 + i) for i in range(4)]
    return Vt, np.asarray(Ft, np.int64)


Vt_, Ft_ = trapezoid()
at_ = FY.angles(Vt_, Ft_)
wt_, ut_ = FY.guard(at_, _R, straightened=True)
ok('трапеция в плане (бока клином ≈ 17° > 10°): противоположные грани не параллельны — отказ «клином»', max(at_.get('непараллельно_перед', 0), at_.get('непараллельно_бок', 0)) > 5 and any('клином' in x for x in wt_), str((at_, wt_)))
At_, it_ = FY.affine_fix(Vt_, Ft_, 8.0)
ok('affine_fix: трапеция — не правим (клин аффинно не лечится)', At_ is None, str(it_))
Vtw, Ftw = trapezoid(0.5, 0.93)                                                  # слабый клин ≈ 8°: не отказ (иначе годные шкафы-купе уходят на переделку за деньги), а «глазом»
atw = FY.angles(Vtw, Ftw)
wtw, utw = FY.guard(atw, _R, straightened=True)
ok('слабый клин 5–10° — не отказ, «глазом: противоположные грани не параллельны»', 5.0 < max(atw.get('непараллельно_перед', 0), atw.get('непараллельно_бок', 0)) <= 10.0 and not any('клином' in x for x in wtw)
   and any(x.startswith('глазом') and 'не параллельны' in x for x in utw), str((atw, wtw, utw)))
wb_, _ = verdict(*box_mesh((1.6, 0.9, 0.4), 20.0, 8.0))
ok('прямой ящик: «клином» нет', not any('клином' in x for x in wb_))

# приёмка 70, P2: верх мал — проверки по верху не молча пропускаются, а попадают в «не измерено» (коробка без верха: сетка не находит верхней грани, словарь углов — как её отдаёт angles)
_top = {'круглое': False, 'перед_бок': 90.0, 'перед_верх': 80.0, 'бок_верх': 80.0, 'доля_верха': 0.02, 'верх_от_горизонта': 5.0, 'заполнение_плана': 0.95, 'поворот_плана': 0.0}
wtp, utp = FY.guard(_top, RY, straightened=True)
ok('коробка без верха (доля 0,02 < %g): отказа нет — доверять нельзя, — но «перед–верх и бок–верх не измерены» записано в не_измерено' % FY.TOP_SHARE_MIN,
   not wtp and any('перед–верх и бок–верх не измерены' in x for x in utp), str((wtp, utp)))
wfl, ufl = FY.guard({**_top, 'доля_верха': 0.3, 'перед_верх': 90.0, 'бок_верх': 90.0, 'верх_от_горизонта': 0.0}, RY, straightened=True)
ok('нормальный верх: записи «не измерены» нет', not any('не измерены' in x for x in ufl), str(ufl))
wsd, usd = FY.guard({**_top, 'перед_верх': None, 'бок_верх': None}, RY, straightened=True)
ok('верх мал и углов по верху нет вовсе: прежняя запись «перед–верх не измерен», дубля нет', sum('верх' in x and 'не измер' in x for x in usd) == 1, str(usd))

# Z32 (T-20261217-z32): опора стола — усечённая пирамида/конус. Саймон: стенки опоры наклонены симметрично (±8,4°), модель совпадает с фото; прежняя мерка читала это как «клин» 16,8°
# и «перед–верх 81,6°» и браковала. Выключатель pryamo.taper_ok (выкл): «хороший молчит» — Саймон и симметричная опора; «плохой ловит» — трапеция в плане и клин в профиле.
# Саймон — уменьшенная копия настоящей формы (tests/fixtures/forma-simon-opora.npz, кластеризация вершин: 350 тыс → 12 тыс; углы те же: перед–верх 81,67°, клин 16,6°).
_fx = np.load(os.path.join(HERE, '..', '..', '..', '..', 'tests', 'fixtures', 'forma-simon-opora.npz'))
Vsm, Fsm = _fx['V'].astype(float), _fx['F'].astype(np.int64)
Rsm, _ = FY.orientation(Vsm, Fsm)
asm = FY.angles(Vsm @ Rsm.T, Fsm, RY)
ksm = FY.role_kind('столик журнальный', 'Журнальный стол Саймон', RY)
R_OFF, R_ON = dict(RY, taper_ok=False), dict(RY, taper_ok=True)
ok('выключатель по умолчанию ВКЛ (forma-check.json: pryamo.taper_ok=true, директор 17.12 по листу столов)', RY.get('taper_ok') is True, str(RY.get('taper_ok')))
ok('Саймон: клин разложен — азимут ≈ 0, наклоны зеркальны (сужение стенок, не трапеция в плане)',
   (asm.get('клин_перед') or {}).get('az', 99) <= 3.0 and abs(sum((asm['клин_перед'][k] for k in ('el_s', 'el_d')))) <= 2.5 and asm['клин_перед']['клин'] > 10.0, str(asm.get('клин_перед')))
w_off, u_off = FY.guard(asm, R_OFF, straightened=True, kind=ksm)
ok('Саймон, выкл.: как раньше — отказ «клином» и «перед–верх» (поведение не менялось)', any('клином' in x for x in w_off) and any('перед–верх' in x for x in w_off), str((w_off, u_off)))
w_on, u_on = FY.guard(asm, R_ON, straightened=True, kind=ksm)
ok('Саймон, вкл.: отказа нет (ни «клином», ни «перед–верх»)', not w_on, str(w_on))
ok('Саймон, вкл.: в «не измерено» записано «стенки опоры сужаются симметрично» — не «годна», решает глаз', any('сужаются симметрично' in x for x in u_on), str(u_on))


def prizma(pr):
    """Призма вдоль X с профилем pr = [(z, y), …] (выпуклый), длина 2: сетка граней через выпуклую оболочку."""
    pts = np.array([(x, y, z) for x in (-1.0, 1.0) for z, y in pr], float)
    m = trimesh.convex.convex_hull(pts)
    return np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)


# симметричная опора: оба склона наклонены на ≈ 8,5° (сужение 17°) — как у Саймона: молчит
Vfr, Ffr = prizma([(0.0, 0.0), (1.0, 0.0), (0.925, 0.5), (0.075, 0.5)])
afr = FY.angles(Vfr, Ffr, RY)
wfr0, _ = FY.guard(afr, R_OFF, straightened=True)
wfr1, ufr1 = FY.guard(afr, R_ON, straightened=True)
ok('симметричная усечённая пирамида, выкл.: отказ как раньше (клин по наклону)', any('клином' in x or 'перед–верх' in x for x in wfr0), str((afr.get('клин_перед'), wfr0)))
ok('симметричная усечённая пирамида, вкл.: отказа нет', not wfr1, str((afr.get('клин_перед'), wfr1, ufr1)))
# клин в профиле: склоны наклонены несимметрично (2,3° и 13,5°, всего ≈ 16°) — НЕ симметричное сужение: отказ остаётся при любом выключателе
Vpk, Fpk = prizma([(0.0, 0.0), (1.0, 0.0), (0.88, 0.5), (0.02, 0.5)])
apk = FY.angles(Vpk, Fpk, RY)
wpk, upk = FY.guard(apk, R_ON, straightened=True)
ok('клин в профиле (склоны 2,3° и 13,5°, несимметрично), вкл.: отказ остаётся', any('клином' in x or 'перед–верх' in x for x in wpk), str((apk.get('клин_перед'), wpk, upk)))
# честный клин в плане (трапеция ≈17°, из теста выше): отказ остаётся при вкл.
wtr, _ = FY.guard(at_, R_ON, straightened=True)
ok('честный клин в плане (трапеция ≈17°), вкл.: по-прежнему отказ «клином»', any('клином' in x for x in wtr), str(wtr))
wbx, ubx = FY.guard(FY.angles(*prizma([(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5)]), RY), R_ON, straightened=True)
ok('прямой ящик, вкл.: молчит (ни отказа, ни записи о сужении)', not wbx and not any('сужаются' in x for x in ubx), str((wbx, ubx)))

# Z32, ❓18: конусная опора — сужение по слоям высоты. Саймон Орех (витрина): пара наклонных граней не находится (пики нормалей 0,04 доли), клин мерка не видит, а «перед–верх 81,5°»
# отказывает. Форма — точная (tests/fixtures/forma-simon-orekh.npz, 22,5 тыс вершин): стенки сужаются симметрично 8,4° (перед) и 15,8° (бок).
_fo = np.load(os.path.join(HERE, '..', '..', '..', '..', 'tests', 'fixtures', 'forma-simon-orekh.npz'))
Vor, For = _fo['V'].astype(float), _fo['F'].astype(np.int64)
Ror, _ = FY.orientation(Vor, For)
aor = FY.angles(Vor @ Ror.T, For, RY)
so = (aor.get('сужение_опоры') or {}).get('перед') or {}
ok('Орех: пары граней нет (клин не найден), но по слоям высоты стенки сужаются симметрично ≈8,4° с каждой стороны на ≥ 70 % высоты',
   aor.get('клин_перед') is None and abs(so.get('lo', 0) - 8.4) < 1.0 and abs(so.get('hi', 0) - 8.4) < 1.0 and so.get('доля', 0) >= 0.7, str((aor.get('клин_перед'), aor.get('сужение_опоры'))))
wo0, _ = FY.guard(aor, R_OFF, straightened=True, kind=ksm)
ok('Орех, выкл.: отказ «перед–верх» как раньше', any('перед–верх' in x for x in wo0), str(wo0))
wo1, uo1 = FY.guard(aor, R_ON, straightened=True, kind=ksm)
ok('Орех, вкл.: отказа нет, в «не измерено» — «стенки опоры сужаются симметрично»', not wo1 and any('сужаются симметрично' in x for x in uo1), str((wo1, uo1)))
ok('Орех, вкл.: сужение по слоям засчитано по оси «перед» (≈16,9° между гранями)', abs(FY.taper_osi(aor, R_ON).get('перед', 0) - 16.85) < 2.0, str(FY.taper_osi(aor, R_ON)))
# плохой ловит: настоящий клин не маскируется конусом
ok('честный клин в плане (трапеция ≈17°): по слоям высоты сужения нет — taper_osi пуст', not FY.taper_osi(at_, R_ON), str((at_.get('сужение_опоры'), FY.taper_osi(at_, R_ON))))
ok('клин в профиле (склоны 2,3° и 13,5°): по слоям несимметричен или не прямая — taper_osi пуст', not FY.taper_osi(apk, R_ON), str(FY.taper_osi(apk, R_ON)))
_az = dict(aor, клин_перед={'клин': 12.0, 'az': 10.0, 'el_s': 0.0, 'el_d': 0.0})
ok('опора-конус под трапецией в плане (азимут клина 10°): сужение по оси «перед» не засчитывается — отказ «клином» остаётся',
   'перед' not in FY.taper_osi(_az, R_ON), str(FY.taper_osi(_az, R_ON)))
_as = dict(aor, сужение_опоры={'перед': {'lo': 2.0, 'hi': 14.0, 'доля': 0.85}})
ok('несимметричное сужение по слоям (2° и 14°): не засчитывается', 'перед' not in FY.taper_osi(_as, R_ON), str(FY.taper_osi(_as, R_ON)))
ok('выключатель выкл.: taper_osi пуст и на Орехе', not FY.taper_osi(aor, R_OFF), str(FY.taper_osi(aor, R_OFF)))

# Z32: включённое состояние — боевые правила КАК ЕСТЬ (без подмены R): конусы молчат отказом, настоящий клин ловится
wd_s, ud_s = FY.guard(asm, RY, straightened=True, kind=ksm)
ok('боевые правила (taper_ok из json): Саймон Ясень — отказа нет, «глазом: стенки опоры сужаются симметрично»', not wd_s and any('сужаются симметрично' in x for x in ud_s), str((wd_s, ud_s)))
wd_o, ud_o = FY.guard(aor, RY, straightened=True, kind=ksm)
ok('боевые правила: Саймон Орех (конус без пары граней) — отказа нет, «глазом»', not wd_o and any('сужаются симметрично' in x for x in ud_o), str((wd_o, ud_o)))
wd_t, _ = FY.guard(at_, RY, straightened=True)
ok('боевые правила: честный клин в плане (трапеция ≈17°) — по-прежнему отказ «клином»', any('клином' in x for x in wd_t), str(wd_t))
wd_p, _ = FY.guard(apk, RY, straightened=True)
ok('боевые правила: клин в профиле (склоны 2,3° и 13,5°) — по-прежнему отказ', bool(wd_p), str(wd_p))
wd_b, ud_b = FY.guard(FY.angles(*prizma([(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5)]), RY), RY, straightened=True)
ok('боевые правила: прямой ящик молчит', not wd_b and not any('сужаются' in x for x in ud_b), str((wd_b, ud_b)))

# Z167-n25 (приёмка a4): карточка с Г > Ш (Ш/Г из плоских полей) — модель, точно равная карточке, не получает ложного «огреха» пропорций
import itertools  # noqa: E402
RP = json.load(open(os.path.join(HERE, '..', '..', 'rules', 'forma-check.json'), encoding='utf-8'))['prop']
for _sh, _gl, _v in [(40, 60, 80), (45, 90, 75), (60, 177, 220), (52, 54, 91), (60, 40, 80)]:
    _V = np.array(list(itertools.product([-_sh / 2, _sh / 2], [0, _v], [-_gl / 2, _gl / 2])), float)
    _rp = FP.report(_V, {'Ширина': str(_sh), 'Глубина': str(_gl), 'Высота': str(_v)}, RP, 'шкаф')
    ok(f'пропорции: модель = карточка Ш{_sh} Г{_gl} В{_v} — не огрех (Г > Ш не даёт ложного отклонения)', _rp.get('проверяли') and not _rp['огрех'] and _rp['отклонение'] < 1.1, str(_rp))
# контроль: модель вдвое глубже карточки при Г > Ш по-прежнему ловится
_Vd = np.array(list(itertools.product([-20, 20], [0, 80], [-60, 60])), float)
_rd = FP.report(_Vd, {'Ширина': '40', 'Глубина': '60', 'Высота': '80'}, RP, 'шкаф')
ok('пропорции: модель вдвое глубже карточки (Г > Ш) — огрех', _rd.get('проверяли') and _rd['огрех'], str(_rd))

print('ИТОГО: всё в норме' if not bad else f'ИТОГО: упало {bad}')
sys.exit(1 if bad else 0)
