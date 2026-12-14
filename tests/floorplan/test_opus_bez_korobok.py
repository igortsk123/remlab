"""Правило «без коробок» режима 2: модель не по форме уменьшается целиком, а не заменяется коробкой."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scout'))

import opus_mebel_tur as T  # noqa: E402

CFG = {'storona_max': 1.8, 'proporciya_max': 1.6, 'bez_korobok': 1}
CAT = {'стол': [{'sid': 'a', 'msid': 'a', 'w': 200.0, 'd': 100.0, 'h': 75.0}, {'sid': 'b', 'msid': 'b', 'w': 90.0, 'd': 90.0, 'h': 75.0}],
       'ванна': [{'sid': 'c', 'msid': None, 'w': 170.0, 'd': 70.0, 'h': 60.0}]}


def test_ne_po_forme_umenshaetsya_bez_iskazheniya():
    p, why = T.choose('стол', 40, 40, CAT, CFG)
    assert (p['sid'], why) == ('b', T.UMENSHENA)
    w, d, h = T.vpisat(40, 40, p)
    assert (round(w), round(d), round(h, 1)) == (40, 40, 33.3)


def test_ne_uvelichivaem():
    assert T.vpisat(500, 500, CAT['стол'][1]) == (90.0, 90.0, 75.0)


def test_vyklyucheno_i_bez_modeli_ostayotsya_korobka():
    assert T.choose('стол', 40, 40, CAT, {**CFG, 'bez_korobok': 0}) == (None, 'форма')
    assert T.choose('ванна', 170, 70, CAT, CFG) == (None, 'нет модели')
