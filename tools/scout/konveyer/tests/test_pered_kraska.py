"""Перёд/зад по краске: коробка с разной раскраской спереди и сзади; одинаковая раскраска — «не различить»."""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE)), os.path.join(os.path.dirname(os.path.dirname(HERE)), 'salad', 'trellis')):
    sys.path.insert(0, p)

pytest.importorskip('cv2')
import forma_check as FC  # noqa: E402
import pered_kraska as PK  # noqa: E402
import pered_vlm as PV  # noqa: E402

FASAD, SPINA, BOK = (185, 175, 165), (215, 160, 90), (230, 228, 225)


def korobka(sperede=FASAD, szadi=SPINA):
    V = np.array([[x, y, z] for x in (-0.25, 0.25) for y in (-0.5, 0.5) for z in (-0.15, 0.15)], float)
    grani = {'zad': (0, 2, 6, 4), 'pered': (1, 5, 7, 3), 'levo': (0, 1, 3, 2), 'pravo': (4, 6, 7, 5), 'niz': (0, 4, 5, 1), 'verh': (2, 3, 7, 6)}
    F, rgb = [], []
    for imya, (a, b, c, d) in grani.items():
        F += [(a, b, c), (a, c, d)]
        rgb += [{'pered': sperede, 'zad': szadi}.get(imya, BOK)] * 2
    return V, np.array(F), np.array(rgb, float)


def foto_iz(V, F, rgb):
    m, mask = PK.kadr(V, F, rgb, 0.0, 0.0, FC)
    return np.dstack([m, (mask * 255).astype(np.uint8)])


def povorot_180(V):
    return V * np.array([-1.0, 1.0, -1.0])


def test_fasad_blizhe_k_foto():
    V, F, rgb = korobka()
    foto = foto_iz(V, F, rgb)
    err = {0: PK.raznica(*PK.kadr(V, F, rgb, 0.0, 0.0, FC), foto), 2: PK.raznica(*PK.kadr(povorot_180(V), F, rgb, 0.0, 0.0, FC), foto)}
    assert PK.vybrat(err, 3.0, 0.85) == 0, err


def test_odinakovaya_kraska_ne_razlichit():
    V, F, rgb = korobka(FASAD, FASAD)
    foto = foto_iz(V, F, rgb)
    err = {0: PK.raznica(*PK.kadr(V, F, rgb, 0.0, 0.0, FC), foto), 2: PK.raznica(*PK.kadr(povorot_180(V), F, rgb, 0.0, 0.0, FC), foto)}
    assert PK.vybrat(err, 3.0, 0.85) is None, err


def test_net_mery_net_resheniya():
    assert PK.vybrat({0: None, 2: 3.0}, 3.0, 0.85) is None


def test_kadr_dlya_nejroseti_krasheny():
    V, F, rgb = korobka()
    cv = np.asarray(PV.kadr(V, F, 0.0, 0.0, 256, cvet=rgb), float)
    ser = np.asarray(PV.kadr(V, F, 0.0, 0.0, 256), float)
    c, s = cv[128, 128], ser[128, 128]
    assert c[0] - c[2] > 5 and abs(s[0] - s[2]) < 1, (c, s)
