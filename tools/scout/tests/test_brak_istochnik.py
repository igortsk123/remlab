#!/usr/bin/env python3
"""Z168-n1: `brak_istochnik.py` — источник брака модели. Синтетика по КАЖДОМУ из 5 случаев (форма / вид k / запекание / упаковка / нормали) + чистая модель
+ порядок главного + «камеры не подобраны» + «нет vidy» + мутанты (правка кода → хотя бы одна проверка краснеет).
Виды рисуем сами (кубик, мазки по граням в порядке от дальних к ближним) по той же модели камер Pixal (fov 40°, порядок lr) — GL не нужен.
  python3 tools/scout/tests/test_brak_istochnik.py      (нужны numpy, scipy, Pillow; на pakardev их нет — гонять на cpu1/в CI)"""
from __future__ import annotations

import json
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
KON = os.path.join(os.path.dirname(HERE), 'konveyer')
sys.path.insert(0, KON)
sys.path.insert(0, os.path.dirname(HERE))
import brak_istochnik as B0  # noqa: E402

PUT = os.path.join(KON, 'brak_istochnik.py')
FOV = 40.0
S = 256
BEZH, SINIJ, ZELEN = (200, 150, 100), (30, 60, 200), (40, 170, 70)
PP = {'png_s': S}


# ── синтетика ──────────────────────────────────────────────────────────────────────────────────────────────
def kub(n=24, volna=0.0, dyra=False):
    """Куб [-0.5;0.5]³, каждая сторона n×n клеток по 2 грани, вершины у каждой грани свои. → V, F (наружу), N."""
    V, F = [], []
    u = np.linspace(-0.5, 0.5, n + 1)
    for ax in range(3):
        for sg in (-0.5, 0.5):
            a, b = [i for i in range(3) if i != ax]
            for i in range(n):
                for j in range(n):
                    q = []
                    for (ii, jj) in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                        p = np.zeros(3)
                        p[ax], p[a], p[b] = sg, u[ii], u[jj]
                        q.append(p)
                    k = len(V)
                    V.extend(q)
                    F.extend([[k, k + 1, k + 2], [k, k + 2, k + 3]])
    V, F = np.array(V), np.array(F)
    p = V[F]
    nn = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    flip = (nn * p.mean(1)).sum(1) < 0
    F[flip] = F[flip][:, [0, 2, 1]]
    N, _A, C = B0.geometriya(V, F)
    if dyra:
        keep = ~((N[:, 2] > 0.9) & (np.abs(C[:, 0]) < 0.25) & (np.abs(C[:, 1]) < 0.25))
        F = F[keep]
        N, _A, C = B0.geometriya(V, F)
    if volna:
        v = V[:, 2] > 0.499
        V[v, 2] += volna * np.sin(2 * np.pi * 2 * (V[v, 0] + 0.5))
        N, _A, C = B0.geometriya(V, F)
    Cn = C.copy()                                                  # цвета/мазки считаем по единичному кубу, а модель берём вдвое меньше — целиком в кадре
    return V * 0.5, F, N, Cn


def kraska(N, C, mazki=()):
    """RGB граней: бежевый; мазки — ('z' | 'x', цвет): +z — квадрат 12×12 клеток, +x — 6×6."""
    rgb = np.tile(np.array(BEZH, np.uint8), (len(N), 1))
    for kuda, cv in mazki:
        if kuda == 'z':
            m = (N[:, 2] > 0.9) & (np.abs(C[:, 0]) < 0.25) & (np.abs(C[:, 1]) < 0.25)
        else:
            m = (N[:, 0] > 0.9) & (np.abs(C[:, 1]) < 0.125) & (np.abs(C[:, 2]) < 0.125)
        rgb[m] = cv
    return rgb


def modeli(rgb, V, F, est_normal=False):
    return B0.model_iz_massivov(V, F, B0.srgb_v_lab(rgb.astype(float)), est_normal=est_normal)


def vidy_iz(V, F, rgb, fov=FOV):
    """6 PNG: квадратные мазки по центрам граней, дальние раньше ближних; фон чёрный."""
    N, _A, C = B0.geometriya(V, F)
    out = []
    for nm in B0.IMENA:
        px, py, depth, ok = B0.proekciya(C, nm, fov, S)
        im = np.zeros((S, S, 3), np.uint8)
        for i in np.argsort(-depth):
            if ok[i]:
                x, y = int(px[i]), int(py[i])
                im[max(y - 8, 0):y + 9, max(x - 8, 0):x + 9] = rgb[i]
        out.append(im)
    return dict(enumerate(out))


def sfera(nl=12, nm=24):
    V, F = [], []
    for i in range(nl):
        for j in range(nm):
            def pt(a, b):
                th, ph = np.pi * a / nl, 2 * np.pi * b / nm
                return [np.sin(th) * np.cos(ph) * 0.5, np.cos(th) * 0.5, np.sin(th) * np.sin(ph) * 0.5]
            k = len(V)
            V.extend([pt(i, j), pt(i + 1, j), pt(i + 1, j + 1), pt(i, j + 1)])
            F.extend([[k, k + 1, k + 2], [k, k + 2, k + 3]])
    V, F = np.array(V), np.array(F)
    p = V[F]
    nn = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    flip = (nn * p.mean(1)).sum(1) < 0
    F[flip] = F[flip][:, [0, 2, 1]]
    keep = np.linalg.norm(np.cross(V[F][:, 1] - V[F][:, 0], V[F][:, 2] - V[F][:, 0]), axis=1) > 1e-9      # на полюсах вырожденные грани
    return V * 0.5, F[keep]


_K = {}


def ctx(imya):
    if imya in _K:
        return _K[imya]
    if imya == 'chistyj':
        V, F, N, C = kub()
        rgb = kraska(N, C)
        r = (V, F, N, C, rgb)
    elif imya == 'volna':
        V, F, N, C = kub(volna=0.01)
        r = (V, F, N, C, kraska(N, C))
    elif imya == 'dyra':
        V, F, N, C = kub(dyra=True)
        r = (V, F, N, C, kraska(N, C))
    elif imya == 'pyatno_z':
        V, F, N, C = kub()
        r = (V, F, N, C, kraska(N, C, [('z', SINIJ)]))
    elif imya == 'dva_pyatna':
        V, F, N, C = kub()
        r = (V, F, N, C, kraska(N, C, [('z', SINIJ), ('x', ZELEN)]))
    _K[imya] = r
    return r


def kategorii(otv):
    return [(x['gde'], x.get('vid')) for x in otv['nahodki']]


# ── проверки (каждая берёт модуль B — настоящий или мутант) ───────────────────────────────────────────────────
def check_chistyj(B):
    V, F, N, C, rgb = ctx('chistyj')
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    assert otv['nahodki'] == [] and otv['glavnoe'] is None, ('чистая модель: находок нет', kategorii(otv))
    assert otv['zametki'], 'пустой результат объясняет, что источник не определён'
    fm = otv['priznaki']['forma']
    assert fm.get('proverka') == 'ne_provereno' and 'порог по синтетике' in fm.get('prichina', ''), ('форма «не сработала» = не проверено, с причиной', fm)
    assert any('форма: не проверено' in z for z in otv['zametki']), otv['zametki']
    assert 'форма: не проверено (порог по синтетике)' in B.stroka_main('x', otv), B.stroka_main('x', otv)
    assert otv['glavnoe'] is None


def check_forma_volna(B):
    V, F, N, C, rgb = ctx('volna')
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'forma', ('волна → форма', kategorii(otv), otv['priznaki'].get('forma'))
    assert otv['glavnoe']['dejstvie'] == 'правка формы'
    assert otv['priznaki']['forma'].get('proverka') == 'srabotala' and not any('форма: не проверено' in z for z in otv['zametki'])
    assert 'не проверено' not in B.stroka_main('x', otv)
    V0, F0, N0, C0, rgb0 = ctx('chistyj')
    assert B.forma_na_golom(V0, F0, dict(B.DEFAULTS))['volna'] < B.DEFAULTS['volna'], 'ровный куб — не волна'


def check_forma_dyra(B):
    V, F, N, C, rgb = ctx('dyra')
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'forma', ('дыра → форма', kategorii(otv), otv['priznaki'].get('forma'))
    assert otv['priznaki']['forma']['dyry'] > B.DEFAULTS['dyry']


def check_vid(B):
    V, F, N, C, rgb = ctx('pyatno_z')
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    g = otv['glavnoe']
    assert g and g['gde'] == 'vid' and g['vid'] == 0, ('пятно на +z видно на vid0 → вид 0', kategorii(otv), otv['priznaki'].get('plohie_po_kategoriyam'))
    assert 'вида 0' in g['dejstvie']
    assert not any(x['gde'] == 'zapekanie' for x in otv['nahodki']), 'запекание тут ни при чём'


def check_zapekanie(B):
    V, F, N, C, rgb = ctx('pyatno_z')
    chistye = ctx('chistyj')[4]
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, chistye), fov=FOV, poryadok='lr', P=PP)
    g = otv['glavnoe']
    assert g and g['gde'] == 'zapekanie', ('шесть PNG чисты, текстура плоха → запекание', kategorii(otv), otv['priznaki'].get('plohie_po_kategoriyam'))
    assert not any(x['gde'] == 'vid' for x in otv['nahodki'])


def check_malaya_kategoriya(B):
    V, F, N, C, rgb = ctx('dva_pyatna')
    pngs = kraska(N, C, [('z', SINIJ)])                          # на виде x+ зелёного пятна нет → его грани «запекание», но их мало (< kategoriya_min)
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, pngs), fov=FOV, poryadok='lr', P=PP)
    kat = kategorii(otv)
    assert ('vid', 0) in kat, ('большое пятно — вид 0', kat, otv['priznaki'].get('plohie_po_kategoriyam'))
    assert not any(g == 'zapekanie' for g, _ in kat), ('малая доля — не находка', kat, otv['priznaki'].get('plohie_po_kategoriyam'))


def check_upak(B):
    V, F, N, C, rgb = ctx('chistyj')
    posle = modeli(ctx('pyatno_z')[4], V, F, est_normal=True)
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), None, posle=posle, P=PP)
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'upak', ('до чисто, после пятно → упаковка', kategorii(otv))
    # то же самое после → упаковка ни при чём
    otv2 = B.diagnoz(modeli(rgb, V, F, est_normal=True), None, posle=modeli(rgb, V, F, est_normal=True), P=PP)
    assert not any(x['gde'] == 'upak' for x in otv2['nahodki']), 'без роста упаковка ни при чём'


def check_upak_krat(B):
    """Пятно было до, стало чуть больше (прирост ≥ порога, но < ×1,5) — упаковка не виновата."""
    V, F, N, C, rgb = ctx('chistyj')
    do = rgb.copy()
    posle = rgb.copy()
    m1 = (N[:, 2] > 0.9) & (np.abs(C[:, 0]) < 0.25) & (np.abs(C[:, 1]) < 0.25)
    do[m1] = SINIJ                                                # 288 граней ≈ 4,2 %
    i2 = np.where((N[:, 0] > 0.9) & (np.abs(C[:, 1]) < 0.125) & (np.abs(C[:, 2]) < 0.125))[0][:24]
    posle[m1] = SINIJ
    posle[i2] = SINIJ                                             # +24 граней ≈ +0,35 пп, не ×1,5 → ставим больше порога по приросту
    d = dict(B.DEFAULTS)
    pre, _c = B.maska_plohih(modeli(do, V, F)['lab'], modeli(do, V, F)['area'], modeli(do, V, F)['C'], d)
    pos, _c = B.maska_plohih(modeli(posle, V, F)['lab'], modeli(posle, V, F)['area'], modeli(posle, V, F)['C'], d)
    dp, dq = B.dolya(pre, modeli(do, V, F)['area']), B.dolya(pos, modeli(posle, V, F)['area'])
    assert 0.03 < dp < dq < 1.5 * dp, (dp, dq)
    otv = B.diagnoz(modeli(do, V, F, est_normal=True), None, posle=modeli(posle, V, F, est_normal=True), P=dict(PP, upak_prirost=0.0005))
    assert not any(x['gde'] == 'upak' for x in otv['nahodki']), ('рост меньше ×1,5 — не упаковка', otv['priznaki'].get('posle_upak'))


def check_normali(B):
    V, F = sfera()
    rgb = np.tile(np.array(BEZH, np.uint8), (len(F), 1))
    M = modeli(rgb, V, F, est_normal=False)
    otv = B.diagnoz(M, vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'normali', ('нет NORMAL, гранёная сетка, альбедо чистое → нормали', kategorii(otv), otv['priznaki'].get('normali'))
    assert not any(x['gde'] == 'forma' for x in otv['nahodki']), 'шар не «волна»'
    otv2 = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    assert not any(x['gde'] == 'normali' for x in otv2['nahodki']), 'NORMAL в файле есть — нормали ни при чём'
    # порог между P10 (2,8°) и P90 (3,8°) этой сферы: считаем именно 90-ю долю
    otv3 = B.diagnoz(M, vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=dict(PP, norm_ugol=3.3))
    assert any(x['gde'] == 'normali' for x in otv3['nahodki']), otv3['priznaki'].get('normali')
    Vm, Fm = sfera(24, 48)                                          # мелкая сетка — шаг мал, света не рвёт
    rgbm = np.tile(np.array(BEZH, np.uint8), (len(Fm), 1))
    otv4 = B.diagnoz(modeli(rgbm, Vm, Fm, est_normal=False), None, P=PP)
    assert not any(x['gde'] == 'normali' for x in otv4['nahodki']), ('мелкая сетка без NORMAL — не жалоба', otv4['priznaki'].get('normali'))


def check_normali_posle_krasok(B):
    """Нет NORMAL у ВСЕХ моделей Trellis: при грязном альбедо главное — краска (вид), нормали — позже; при чистом — нормали главные."""
    V, F = sfera()
    rgb = np.tile(np.array(BEZH, np.uint8), (len(F), 1))
    N, _A, C = B.geometriya(V, F)
    m = (C[:, 1] > 0.15) & (np.abs(C[:, 0]) < 0.12) & (C[:, 2] > 0)                 # пятно на «северной» стороне, видно виду top и front
    rgb[m] = SINIJ
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=False), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    k = [g for g, _ in kategorii(otv)]
    assert 'normali' in k and k[0] != 'normali', ('краска грязная — нормали не главное', k, otv['priznaki'].get('plohie_dolya'))


def check_png_melkoe(B):
    """Одиночные пиксели чужого цвета в поле — мелочь рисунка, не пятно (окно их усредняет); крупный квадрат — пятно."""
    lab_bezh = B.srgb_v_lab(np.array([BEZH], float))
    im = np.tile(np.array(BEZH, np.uint8), (64, 64, 1))
    for (y, x) in ((10, 10), (30, 40), (50, 20)):
        im[y, x] = SINIJ
    maska = np.ones((64, 64), bool)
    P = dict(B.DEFAULTS)
    assert B.plohie_v_vide(im, maska, lab_bezh, P).sum() == 0, 'одиночные пиксели — не пятно'
    im[20:40, 20:40] = SINIJ
    assert B.plohie_v_vide(im, maska, lab_bezh, P).sum() > 200, 'крупный квадрат — пятно'


def check_poryadok(B):
    """И форма, и пятно на виде: главное — форма (дешевле всего чинится сначала), вид — вторым."""
    V, F, N, C = kub(volna=0.01)
    rgb = kraska(N, C, [('z', SINIJ)])
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    k = [g for g, _ in kategorii(otv)]
    assert k[0] == 'forma' and 'vid' in k, ('порядок: форма, потом вид', k)


def check_kamery(B):
    V, F, N, C, rgb = ctx('pyatno_z')
    chernye = {i: np.zeros((S, S, 3), np.uint8) for i in range(6)}
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), chernye, P=PP)
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'kamery', ('камеры не подобраны — честно говорим, не гадаем', kategorii(otv))
    assert not any(x['gde'] in ('vid', 'zapekanie') for x in otv['nahodki'])


def check_net_vidy(B):
    V, F, N, C, rgb = ctx('pyatno_z')
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), None, P=PP)
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'ne_opredeleno', kategorii(otv)


def check_podbor_fov(B):
    V, F, N, C, rgb = ctx('chistyj')
    v = vidy_iz(V, F, rgb)
    kam = B.podobrat_fov(V, [v[i] for i in range(6)])
    assert abs(kam["fov"] - FOV) <= 8 and kam['poryadok'] == 'lr' and kam['iou'] > 0.85, kam
    otv = B.diagnoz(modeli(ctx('pyatno_z')[4], V, F, est_normal=True), vidy_iz(V, F, ctx('pyatno_z')[4]), P=PP)       # без заданных камер — подбор идёт сам
    assert otv['glavnoe'] and otv['glavnoe']['gde'] == 'vid' and otv['glavnoe']['vid'] == 0, (kategorii(otv), otv['priznaki'].get('kamery'))


def check_vidimost(B):
    """Грань за другой гранью виду не видна (z-буфер)."""
    n, V, F = 100, [], []
    u = np.linspace(-0.15, 0.15, n + 1)
    for z in (0.1, -0.1):                                           # две плотные пластины лицом к виду «front», вторая — за первой
        for i in range(n):
            for j in range(n):
                k = len(V)
                V.extend([[u[i], u[j], z], [u[i + 1], u[j], z], [u[i + 1], u[j + 1], z], [u[i], u[j + 1], z]])
                F.extend([[k, k + 1, k + 2], [k, k + 2, k + 3]])
    V, F = np.array(V), np.array(F)
    N, A, C = B.geometriya(V, F)
    vid, _ix, _iy, cos = B.vidimost(C, N, 'front', FOV, 128, dict(B.DEFAULTS))
    pered, zad = vid[:len(F) // 2], vid[len(F) // 2:]
    assert pered.mean() > 0.9 and zad.mean() < 0.1, (pered.mean(), zad.mean())


def check_json(B):
    V, F, N, C, rgb = ctx('pyatno_z')
    otv = B.diagnoz(modeli(rgb, V, F, est_normal=True), vidy_iz(V, F, rgb), fov=FOV, poryadok='lr', P=PP)
    otv.pop('_razbor', None)
    json.dumps(otv, ensure_ascii=False)


PROVERKI = [check_chistyj, check_forma_volna, check_forma_dyra, check_vid, check_zapekanie, check_malaya_kategoriya, check_upak, check_upak_krat,
            check_normali, check_normali_posle_krasok, check_png_melkoe, check_poryadok, check_kamery, check_net_vidy, check_podbor_fov, check_vidimost, check_json]

# ── мутанты: (старый текст, новый) → хотя бы одна проверка обязана покраснеть ────────────────────────────────────
MUTANTY = [
    ("fm['proverka'] = 'ne_provereno'", "fm['proverka'] = 'srabotala'"),
    ("        otvet['zametki'].append(FORMA_NE_PROVERENO)", "        pass"),
    ("        fm['prichina'] = FORMA_NE_PROVERENO", "        fm['prichina'] = ''"),
    ("if otv['priznaki']['forma'].get('proverka') == 'ne_provereno':", "if False:"),
    ("fm['proverka'] = 'srabotala'\n", "fm['proverka'] = 'ne_provereno'\n"),
    ("volna=0.004,", "volna=1.0,"),
    ("fm['volna'] > P['volna'] or fm['dyry'] > P['dyry']", "fm['volna'] > P['volna'] and fm['dyry'] > P['dyry']"),
    ("np.percentile(np.abs(r), 95)", "np.percentile(np.abs(r), 5)"),
    ("L[ch == 1].sum()", "L[ch == 3].sum()"),
    ("PRIORITET = ['upak', 'normali', 'forma', 'vid', 'zapekanie',", "PRIORITET = ['upak', 'normali', 'vid', 'zapekanie', 'forma',"),
    ("not M['est_normal'] and gn['ugol_p90']", "True and gn['ugol_p90']"),
    ("upak_prirost=0.005,", "upak_prirost=0.5,"),
    ("dp >= P['upak_krat'] * max(dol, 1e-6)", "True"),
    ("dp - dol >= P['upak_prirost']", "dol - dp >= P['upak_prirost']"),
    ("kat[np.where(sel)[0][plohoj]] = f'vid{k}'", "kat[np.where(sel)[0][~plohoj]] = f'vid{k}'"),
    ("luchshe = vid & (cos > luchshij)", "luchshe = vid & (cos < luchshij)"),
    ("& (depth <= zb[flat] + P['z_dop'])", ""),
    ("kamery_iou_min=0.75", "kamery_iou_min=0.0"),
    ("if sh < P['kategoriya_min']:", "if sh < 0.0:"),
    ("pyatno_de=10.0,", "pyatno_de=1000.0,"),
    ("np.percentile(ugol[gladkie], 90)", "np.percentile(ugol[gladkie], 10)"),
    ("norm_izlom=35.0", "norm_izlom=0.0"),
    ("nahodka('ne_opredeleno', 0.3,", "nahodka('kamery', 0.3,"),
    ("PRIORITET.index('zapekanie') + 0.5 if x['gde'] == 'normali' and not x['chisla'].get('albedo_chistoe') else PRIORITET.index(x['gde'])", "PRIORITET.index(x['gde'])"),
    ("PRIORITET.index('zapekanie') + 0.5 if x['gde'] == 'normali' and not x['chisla'].get('albedo_chistoe') else PRIORITET.index(x['gde']),\n                                         -x['ocenka'])", "PRIORITET.index(x['gde']),\n                                         0)"),
    ("(d_pix > P['pyatno_de']) & (d_okno > P['pyatno_de']) & maska_predmeta", "(d_pix > P['pyatno_de']) | (d_okno > P['pyatno_de'])"),
]


def zagruzit_mutant(star, nov):
    src = open(PUT, encoding='utf-8').read()
    assert src.count(star) == 1, ('мутант не нашёл место ровно один раз', star)
    mod = types.ModuleType('brak_mutant')
    mod.__file__ = PUT
    exec(compile(src.replace(star, nov), PUT, 'exec'), mod.__dict__)
    return mod


def prognat(B):
    padeniya = []
    for ch in PROVERKI:
        try:
            ch(B)
        except Exception as e:                                                      # noqa: BLE001
            padeniya.append((ch.__name__, repr(e)[:200]))
    return padeniya


def test_proverki():
    p = prognat(B0)
    assert not p, p


def test_mutanty():
    zhivye = []
    for star, nov in MUTANTY:
        if not prognat(zagruzit_mutant(star, nov)):
            zhivye.append(star)
    assert not zhivye, ('мутанты остались зелёными', zhivye)


if __name__ == '__main__':
    p = prognat(B0)
    for n, e in p:
        print('КРАСНЫЙ', n, e)
    zh = []
    for star, nov in MUTANTY:
        if not prognat(zagruzit_mutant(star, nov)):
            zh.append(star)
            print('МУТАНТ ЗЕЛЁНЫЙ:', star)
    print(f'проверок {len(PROVERKI)} · красных {len(p)} · мутантов {len(MUTANTY)} · зелёных мутантов {len(zh)}')
    sys.exit(1 if (p or zh) else 0)
