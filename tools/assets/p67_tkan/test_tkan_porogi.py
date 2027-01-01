"""Пороги защиты «ткань не на металле/дереве» (Z4308, доработка c4): границы — 1 % изменённых текселей, 200 своих текселей, ΔE 3, тексели общего UV. Синтетика, без GLB. Номера товаров — только здесь."""
import os
import sys

import numpy as np
import pytest

import cv2  # noqa: E402,F401 — в CI есть (requirements-ci-scout-*.txt); молчаливый пропуск не допускаем
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tkan_ne_na_metall as T  # noqa: E402

F5 = {'d0': ('metall', 'a'), 'd1': ('tkan', 'foto')}


def polosa_masok(shape, **kw):
    """masks по диапазонам столбцов: d0=(c0, c1) — на всю высоту."""
    out = {}
    for k, (c0, c1) in kw.items():
        m = np.zeros(shape, bool)
        m[:, c0:c1] = True
        out[k] = m
    return out


def izmeneno(shape, n, c0=0):
    """n изменённых текселей подряд по строке 0, начиная со столбца c0."""
    m = np.zeros(shape, bool)
    m.flat[c0:c0 + n] = True
    return m


def ocenka(masks, izm, izk=None):
    cover = sum(m.astype(np.uint8) for m in masks.values())
    rows = T.ocenit(izm, masks, cover, F5, izm_kontrol=izk)
    return {r['id']: r for r in rows}


def test_porog_dolya_odin_procent_granica():
    """ровно 1 % — ещё «ok», на один тексель больше — FAIL (строгое «больше»; допуск не «0,5» и не «без допуска»)"""
    shape = (100, 100)
    masks = polosa_masok(shape, d0=(0, 100))
    assert T.DOLYA_MAX == 0.01
    assert ocenka(masks, izmeneno(shape, 100))['d0']['status'] == 'ok'
    r = ocenka(masks, izmeneno(shape, 101))['d0']
    assert r['status'] == 'FAIL' and r['izm_chistaya'] == pytest.approx(0.0101)
    assert ocenka(masks, izmeneno(shape, 0))['d0']['status'] == 'ok'
    # 5 % и 50 % — тем более FAIL: допуск не растянут до половины детали
    assert ocenka(masks, izmeneno(shape, 500))['d0']['status'] == 'FAIL'


def test_porog_tekselej_200_granica_malo_i_shum_kontrolya():
    """199 своих текселей — «malo» (пропущена с пометкой), 200 — оценивается и FAIL при полном закрашивании; шум контроля вычитается"""
    shape = (1, 400)
    for n, ozhid in ((199, 'malo'), (200, 'FAIL')):
        masks = polosa_masok(shape, d0=(0, n))
        assert ocenka(masks, izmeneno(shape, n))['d0']['status'] == ozhid
    masks = polosa_masok(shape, d0=(0, 200))
    izm = izmeneno(shape, 200)
    assert ocenka(masks, izm, izm.copy())['d0']['status'] == 'ok'       # всё изменение — шум пересжатия
    izk = izmeneno(shape, 190)
    r = ocenka(masks, izm, izk)['d0']
    assert r['status'] == 'FAIL' and r['izm_chistaya'] == pytest.approx(0.05)


def test_porog_de_3_granica_ne_izmenenie_i_izmenenie():
    """сглаженная разность ΔE: чуть ниже 3 — не изменение (шум AVIF), чуть выше — изменение; равномерное поле, размытие не вносит поправки"""
    shape = (40, 40, 3)
    base = np.full(shape, 100, np.uint8)
    labs = {}
    for v in range(100, 140):
        d = T.lab_img(base) - T.lab_img(np.full(shape, v, np.uint8))
        labs[v] = float(np.sqrt((d[20, 20] ** 2).sum()))
    nizhe = max(v for v, de in labs.items() if de < T.DE_IZM)
    vyshe = min(v for v, de in labs.items() if de > T.DE_IZM)
    assert vyshe == nizhe + 1 and 2.0 < labs[nizhe] < 3.0 < labs[vyshe] < 4.5
    assert T.DE_IZM == 3.0
    assert not T.izmennye(base, np.full(shape, nizhe, np.uint8))[20, 20]
    assert T.izmennye(base, np.full(shape, vyshe, np.uint8))[20, 20]


def test_porog_odinochnyj_piksel_ne_izmenenie_blok_izmenenie():
    """сглаживание сигма 1: один «горячий» тексель (шум сжатия) изменением не считается, блок 10×10 той же разницы — считается"""
    assert T.SIGMA == 1.0
    shape = (40, 40, 3)
    a = np.full(shape, 100, np.uint8)
    b = a.copy()
    b[20, 20] = 115
    assert not T.izmennye(a, b).any()
    b[15:25, 15:25] = 115
    m = T.izmennye(a, b)
    assert m[20, 20] and m[17, 17]


def test_porog_obshchie_teksely_ne_schitayutsya_svoimi():
    """тексели, которые делит защищаемая деталь с другой (cover=2), в долю не входят: изменение только там — «ok», а не FAIL"""
    shape = (100, 100)
    masks = polosa_masok(shape, d0=(0, 100), d1=(50, 100))      # d0 и d1 делят столбцы 50–99
    izm = np.zeros(shape, bool)
    izm[:, 50:100] = True                                       # изменено всё, что делят (законно — там ткань)
    r = ocenka(masks, izm)
    assert r['d0']['tekselej_svoih'] == 5000 and r['d0']['izm_dolya'] == 0.0 and r['d0']['status'] == 'ok'
    izm[:, 0:2] = True                                          # а в своих 2 столбцах из 50 (4 %) — FAIL
    assert ocenka(masks, izm)['d0']['status'] == 'FAIL'
