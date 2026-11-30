#!/usr/bin/env python3
"""Чернила сторожа для подгонки — порог от листа (storozh_rules.json ink_fon; директор router 30.11, мерка ~/remlab-logs/router-1-storozh-fon).
Было vetka_a_eval.ink_map: g < 170 постоянно — на фото листа с серым фоном «чернила» почти весь лист, подгонка слепая (опора 1,0 при контроле 0,85–1,0).
Проверяет:
  • светлый лист — ink, dist, рамка побайтно как прежнее ink_map (копия его строк ниже: в CI папки nc-models нет);
  • фото листа /try lCS4S5 (фикстура кружков, медиана 165): прежнее — больше половины листа, новое — не больше 0,3, стены (тёмные полосы) в чернилах;
  • доля чернил ≤ половины листа по построению (порог ниже медианы); предохранитель — страховка на смену чисел: при меньшем max_dolya → (None, причина),
    fit() → None и причина в storozh._INK_WHY;
  • ink_fon.enabled = false → прежнее ink_map (−контроль выключателя); одно правило с кружками — порог = kruzhki.porog_fona.
Запуск: python tools/floorplan/etazhi/test_storozh_fon.py   (нужны cv2, numpy, shapely)."""
import os
import sys
import tempfile
import types

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE)
import cv2  # noqa: E402
import numpy as np  # noqa: E402


def ink_map_bylo(img):
    """строки vetka_a_eval.ink_map (nc-models и живой снимок 20261129-0953-bez-podpisej-A), побайтно."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ink = (g < 170).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) if ink.mean() < 0.35 else ink
    dist = cv2.distanceTransform((1 - ink).astype(np.uint8), cv2.DIST_L2, 3)
    ys, xs = np.nonzero(ink)
    return ink, dist, (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else (0, 0, img.shape[1], img.shape[0])


for name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_cmp_bd'):      # модули чужих папок (в CI их нет); чернилам не нужны
    sys.modules.setdefault(name, types.ModuleType(name))
E = types.ModuleType('vetka_a_eval')
E.ink_map = ink_map_bylo
E.A = None
sys.modules['vetka_a_eval'] = E
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'
import kruzhki as KR  # noqa: E402
import storozh as S  # noqa: E402

bad = []


def check(ok, msg, extra=''):
    print(('OK   ' if ok else 'FAIL ') + msg + ('' if ok else ' :: ' + str(extra)[:300]))
    if not ok:
        bad.append(msg)


def ravno(a, b):
    return np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]) and tuple(int(x) for x in a[2]) == tuple(int(x) for x in b[2])


C = S.RULES['ink_fon']
check(C.get('enabled') is True and C['fon_porog'] == 170 and C['fon_kontrast'] == 30 and C['max_dolya'] == 0.5, 'правила ink_fon: вкл, 170 / 30 / 0,5', C)

# светлый лист: белая бумага, чёрные стены, серые подписи — побайтно как было
svet = np.full((400, 600, 3), 250, np.uint8)
cv2.rectangle(svet, (50, 40), (550, 360), (20, 20, 20), 8)
cv2.line(svet, (300, 40), (300, 360), (30, 30, 30), 6)
cv2.putText(svet, '12,5', (120, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (150, 150, 150), 2)
im, why = S.ink_map(svet)
check(why is None and ravno(im, ink_map_bylo(svet)), 'светлый лист — чернила, расстояния, рамка побайтно как прежнее ink_map')
svet2 = svet.copy()
svet2[:, :120] = 205                                               # светлый фон с серой полосой (медиана 250): порог прежний
im2, _ = S.ink_map(svet2)
check(ravno(im2, ink_map_bylo(svet2)), 'светлый лист с серой полосой — побайтно как было')

# фото листа /try (медиана 165): прежнее — слепое, новое — видит стены
foto = cv2.imread(os.path.join(ROOT, 'tests', 'fixtures', 'nomera-kruzhki-foto-fon.png'), cv2.IMREAD_COLOR)
g = cv2.cvtColor(foto, cv2.COLOR_BGR2GRAY)
b0 = ink_map_bylo(foto)[0].mean()
im3, why3 = S.ink_map(foto)
check(b0 > 0.5, 'фото листа: прежнее ink_map — больше половины листа «чернила» (−контроль)', b0)
check(why3 is None and im3 is not None and 0.01 < im3[0].mean() <= 0.3, 'фото листа: новое — чернил 1…30 % листа', None if im3 is None else im3[0].mean())
por = KR.porog_fona(g, C)
check(por < 170 and por == min(int(cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]), int(np.median(g) - 30)), 'фото листа: порог = kruzhki.porog_fona (min(Оцу, медиана − 30))', por)
temn = g < np.percentile(g, 3)                                     # самое тёмное на листе (стены) — в новых чернилах
check(im3 is not None and float(im3[0][temn].mean()) > 0.9, 'фото листа: тёмные стены в чернилах (> 90 %)', None if im3 is None else im3[0][temn].mean())

# предохранитель: однотонный тёмный лист с шумом — фон не отделить
rng = np.random.default_rng(7)
shum = np.clip(rng.normal(120, 25, (300, 300)), 0, 255).astype(np.uint8)
shum = cv2.cvtColor(shum, cv2.COLOR_GRAY2BGR)
gs = cv2.cvtColor(shum, cv2.COLOR_BGR2GRAY)
d4 = float((gs < KR.porog_fona(gs, C)).mean())
check(d4 <= 0.5 and S.ink_map(shum)[0] is not None, 'по построению: порог ниже медианы на fon_kontrast — чернил ≤ половины листа, при 0,5 предохранитель молчит', d4)
im4, why4 = S.ink_map(shum, dict(C, max_dolya=d4 / 2))            # предохранитель — страховка на смену чисел: проверяем его меньшим max_dolya
check(im4 is None and 'не отделились' in (why4 or ''), 'предохранитель (доля %.2f > max_dolya %.2f) → нет чернил, причина словами' % (d4, d4 / 2), why4)
with tempfile.TemporaryDirectory(prefix='storozh-fon-') as T:      # fit(): предохранитель → None, причина в _INK_WHY, wall_samples не зовётся
    os.makedirs(T + '/input')
    cv2.imwrite(T + '/input/list-1__d.jpg', shum)
    E.A = T
    C3 = dict(C)
    S.RULES['ink_fon'] = dict(C, max_dolya=0.0)
    try:
        plan = {'levels': [{'walls': [{'from': [0, 0], 'to': [3, 0]}], 'rooms': []}]}
        ft = S.fit('list-1', plan, 'list-1/b/opus')
        check(ft is None and 'не отделились' in S._INK_WHY.get('list-1/b/opus', ''), 'fit(): предохранитель → подгонки нет, причина в _INK_WHY', S._INK_WHY)
    finally:
        S.RULES['ink_fon'] = C3

# выключатель: enabled=false — прежнее ink_map и на фото
im5, why5 = S.ink_map(foto, dict(C, enabled=False))
check(why5 is None and ravno(im5, ink_map_bylo(foto)), 'выкл → прежнее vetka_a_eval.ink_map (на фото тоже слепое — −контроль)')

print('ИТОГ:', 'все проверки прошли' if not bad else 'ПРОВАЛ %d: %s' % (len(bad), '; '.join(bad)))
sys.exit(1 if bad else 0)
