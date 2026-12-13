"""Выравнивание по главной горизонтальной плоскости: наклонённый столик встаёт ровно; мягкий ком и ровный предмет со скатом не трогаются."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))):
    sys.path.insert(0, p)

import mesh_rovno_razmer as RR  # noqa: E402
import ploskost as PL  # noqa: E402
import postanovka as PO  # noqa: E402

R = PO.DEFAULTS


def korobka(sx, sy, sz, y0=0.0, verh_skat=0.0):
    V = np.array([[x * sx / 2, y0 + (sy if y else 0.0) + (verh_skat * x if y else 0.0), z * sz / 2] for x in (-1, 1) for y in (0, 1) for z in (-1, 1)], float)
    Q = [(0, 2, 6, 4), (1, 5, 7, 3), (0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6)]
    F = [t for a, b, c, d in Q for t in ((a, b, c), (a, c, d))]
    return V, np.array(F)


def stolik():
    a, fa = korobka(0.6, 0.02, 0.6, 0.4)
    b, fb = korobka(0.06, 0.4, 0.06)
    return np.vstack([a, b]), np.vstack([fa, fb + len(a)])


def naklonit(V, grad):
    g = np.radians(grad)
    return V @ np.array([[1, 0, 0], [0, np.cos(g), -np.sin(g)], [0, np.sin(g), np.cos(g)]]).T


def test_naklonennyj_stolik_vyravnivaetsya():
    V, F = stolik()
    for grad in (6.0, -15.0, 29.0):
        pl = PL.popravka(naklonit(V, grad), F, np.eye(3), R, RR.rot_to_down)
        assert pl, grad
        assert PL.ploskost(naklonit(V, grad) @ pl[0].T, F)[1] < 0.5, grad


def test_rovnyj_ne_trogaetsya():
    V, F = stolik()
    assert PL.popravka(V, F, np.eye(3), R, RR.rot_to_down) is None


def test_skoshennyj_verh_ne_povod_krenit():
    V, F = korobka(1.0, 0.8, 0.5, verh_skat=0.08)          # крышка под 9°, дно ровное и не меньше
    assert PL.popravka(V, F, np.eye(3), R, RR.rot_to_down) is None


def test_bez_ploskostej_ne_trogaetsya():
    t, p = np.meshgrid(np.linspace(0.02, np.pi - 0.02, 40), np.linspace(0, 2 * np.pi, 60), indexing='ij')
    V = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], -1).reshape(-1, 3)
    i = np.arange(40 * 60).reshape(40, 60)
    F = np.vstack([np.stack([i[:-1, :-1], i[1:, :-1], i[1:, 1:]], -1).reshape(-1, 3), np.stack([i[:-1, :-1], i[1:, 1:], i[:-1, 1:]], -1).reshape(-1, 3)])
    assert PL.popravka(naklonit(V, 10.0), F, np.eye(3), R, RR.rot_to_down) is None
