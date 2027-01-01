"""Пороги защиты соседей zashchita_sosedej.ocenit (Z4308, доработка c4): 1 % изменённых текселей, 200 своих текселей, «мало» ≥20 текселей и >50 %, общий UV 50 %. Синтетика на масках, без GLB. Номера товаров — только здесь."""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zashchita_sosedej as Z  # noqa: E402

PAS = dict(product_id='tst', parts=[dict(part_id='d0', pack_ids=['d0'], material='metal', status='planned'),
                                    dict(part_id='ostatok', pack_ids=[], material='velour', status='planned')])


def polosa(shape, c0, c1):
    m = np.zeros(shape, bool)
    m[:, c0:c1] = True
    return m


def izmeneno(shape, n):
    m = np.zeros(shape, bool)
    m.flat[:n] = True
    return m


def stroka(masks, izm, **kw):
    rows = Z.ocenit(izm, masks, Z.zashchishchennye(PAS, 'tkan'), kajma=0, **kw)
    return {r['id']: r for r in rows}['d0']


def test_porog_odin_procent_i_dvesti_tekselej_granicy():
    """1 %: 100 из 10000 — ok, 101 — FAIL; 200 своих — оценивается, 199 — «мало» (но ≥20 и >50 % — уже FAIL); константы на месте"""
    assert (Z.DOLYA_MAX, Z.MIN_TEKSELEJ, Z.MALO_FAIL_MIN, Z.MALO_FAIL_DOLYA, Z.OBSHCHIJ_MAX) == (0.01, 200, 20, 0.5, 0.5)
    shape = (100, 100)
    masks = {'d0': polosa(shape, 0, 100)}
    assert stroka(masks, izmeneno(shape, 100))['status'] == 'ok'
    r = stroka(masks, izmeneno(shape, 101))
    assert r['status'] == 'FAIL' and r['izm_chistaya'] == pytest.approx(0.0101)
    assert stroka(masks, izmeneno(shape, 500))['status'] == 'FAIL'       # допуск не «до половины детали»
    shape = (1, 400)
    for n, izm_n, ozhid in ((200, 200, 'FAIL'), (200, 3, 'FAIL'), (200, 2, 'ok'), (200, 1, 'ok'),        # 200: долю считаем по общему правилу (1 % = 2 из 200 — ok)
                            (199, 199, 'FAIL'), (199, 80, 'malo_obyazat'), (199, 99, 'malo_obyazat'), (199, 100, 'FAIL'),       # «мало»: FAIL только при >50 %
                            (100, 50, 'malo_obyazat'), (100, 51, 'FAIL'),       # ровно 50 % у «мало» — ещё не FAIL
                            (20, 20, 'FAIL'), (19, 19, 'malo_obyazat'), (0, 0, 'malo_obyazat')):
        masks = {'d0': polosa(shape, 0, n)}
        r = stroka(masks, izmeneno(shape, izm_n))
        assert r['status'] == ozhid, (n, izm_n, r['status'])


def test_porog_obshchij_uv_polovina_granica():
    """деталь делит с разрешённой ровно половину — ещё «ok», больше половины — «obshchij_uv» (не «ok»): изменение там не отличить от законного"""
    shape = (1, 700)
    chisto = np.zeros(shape, bool)
    obiv = polosa(shape, 0, 300)                  # разрешённая: 300 текселей, вся внутри d0
    r = stroka({'d0': polosa(shape, 0, 600), '': obiv}, chisto)
    assert r['stik_tekselej'] == 300 and r['tekselej'] == 300 and r['status'] == 'ok'      # 300 из 600: ровно половина
    r = stroka({'d0': polosa(shape, 0, 600), '': polosa(shape, 0, 301)}, chisto)
    assert r['stik_tekselej'] == 301 and r['tekselej'] == 299 and r['status'] == 'obshchij_uv'
    r = stroka({'d0': polosa(shape, 0, 600), '': polosa(shape, 0, 200)}, chisto)
    assert r['status'] == 'ok'
