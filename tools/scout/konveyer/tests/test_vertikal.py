"""Вертикаль корпуса: заваленная тумба на ножках разной длины встаёт ровно и всеми ножками на пол; стул и ровная модель не трогаются."""
import math
import os
import sys

import numpy as np
import pytest

trimesh = pytest.importorskip('trimesh')

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(_HERE), os.path.dirname(os.path.dirname(_HERE))]

import postanovka as PO  # noqa: E402
import shag_forma as SF  # noqa: E402
import vertikal as VK  # noqa: E402

R = PO.rules()


def _yashchik(sx, sy, sz, x, y, z, delenij=4):
    m = trimesh.creation.box(extents=(sx, sy, sz))
    for _ in range(delenij):
        m = m.subdivide()
    m.apply_translation((x, y, z))
    return m


def _tumba(naklon_grad, lishnyaya_nozhka=0.0):
    """Корпус 58×100×40 см на четырёх ножках 14 см; корпус завален вокруг Z, ножки при этом кончиками на полу (так ставил низ по ножкам)."""
    korpus = _yashchik(0.58, 1.0, 0.40, 0, 0.14 + 0.5, 0)
    a = math.radians(naklon_grad)
    korpus.apply_transform(trimesh.transformations.rotation_matrix(a, (0, 0, 1), (0, 0.14, 0)))
    chasti = [korpus]
    for sx in (-1, 1):
        for sz in (-1, 1):
            x = sx * 0.26
            verh = 0.14 + x * math.tan(a)
            dlina = verh + (lishnyaya_nozhka if (sx, sz) == (1, 1) else 0)
            chasti.append(_yashchik(0.03, dlina, 0.03, x, verh - dlina / 2, sz * 0.17, delenij=3))
    m = trimesh.util.concatenate(chasti)
    m.apply_translation((0, -m.bounds[0][1], 0))
    return m


def _fayl(tmp_path, m, imya='t.glb'):
    put = str(tmp_path / imya)
    m.export(put)
    return put


def _zamer(put):
    import mesh_rovno_razmer as RR
    V, F = RR.P.load(put)
    return np.asarray(V, float), np.asarray(F)


def test_tip_po_nazvaniyu():
    assert VK.podhodit('обувница', R) and VK.podhodit(' Обувница divan.ru Трейвис', R) and VK.podhodit('Стол детский', R)
    assert not VK.podhodit('стул Стул divan.ru Берри', R) and not VK.podhodit('кресло', R) and not VK.podhodit('подушка', R)
    assert not VK.podhodit('', R)


def test_zavalennaya_tumba_vstaet_rovno_i_na_vse_nozhki(tmp_path):
    put = _fayl(tmp_path, _tumba(4.0))
    V0, _ = _zamer(put)
    rep = VK.vyrovnyat(put, 'обувница', R)
    assert rep['sdelano'] and rep['bylo_grad'] == pytest.approx(4.0, abs=0.4) and rep['stalo_grad'] < 0.5, rep
    V, F = _zamer(put)
    assert np.ptp(V, axis=0) == pytest.approx(np.ptp(V0, axis=0), rel=0.01)                 # габарит прежний
    niz = V[V[:, 1] < 0.05]
    for sx in (-1, 1):
        for sz in (-1, 1):
            chetvert = niz[(np.sign(niz[:, 0]) == sx) & (np.sign(niz[:, 2]) == sz)]
            assert chetvert[:, 1].min() - V[:, 1].min() < 0.006, (sx, sz, chetvert[:, 1].min())


def test_rovnaya_stul_i_sil_nyj_zaval_ne_trogayutsya(tmp_path):
    rovnaya = _fayl(tmp_path, _tumba(0.0), 'a.glb')
    bylo = open(rovnaya, 'rb').read()
    assert VK.vyrovnyat(rovnaya, 'тумба', R)['pochemu'] == 'стоит ровно' and open(rovnaya, 'rb').read() == bylo
    krivaya = _fayl(tmp_path, _tumba(4.0), 'b.glb')
    bylo = open(krivaya, 'rb').read()
    assert VK.vyrovnyat(krivaya, 'стул', R) is None and open(krivaya, 'rb').read() == bylo
    silno = _fayl(tmp_path, _tumba(25.0), 'c.glb')
    rep = VK.vyrovnyat(silno, 'тумба', R)
    assert not rep['sdelano']


def test_podushka_dva_chisla_karty_eto_lico():
    assert SF.litso_podushki([50, None, 30], [93.1, 56.3, 29.6], 'подушка') == ([50.0, 30.0, 9.9], 2)         # стоит: толщина в глубину
    assert SF.litso_podushki([40, None, 40], [96, 30, 90], 'подушка') == ([40.0, 13.2, 40.0], 1)              # лежит: толщина в высоту
    assert SF.litso_podushki([50, None, 30], [93, 56, 30], 'плед') is None
    assert SF.litso_podushki([45, 45, 15], [93, 56, 30], 'подушка') is None                                   # все три размера есть — карточке верим


def _krovat(povorot_k):
    """Основание 2,0×0,4×2,1 м и изголовье 1,1 м у стороны −Z, всё повёрнуто на k·90°."""
    m = trimesh.util.concatenate([_yashchik(2.0, 0.4, 2.1, 0, 0.2, 0, delenij=5), _yashchik(2.0, 1.1, 0.1, 0, 0.55, -1.1, delenij=5)])
    V = np.asarray(m.vertices)
    return V @ PO._yaw(math.radians(90 * povorot_k)).T


@pytest.mark.parametrize('povorot_k', [0, 1, 2, 3])
def test_izgolovie_krovati_uhodit_nazad(povorot_k):
    kar = {'role': 'кровать', 'name': '', 'card_cm': [200.0, 110.0, 215.0]}
    V = _krovat(povorot_k)
    k, _ = PO.izgolovie(V, 0.0, 0, kar, R)
    W = V @ PO._yaw(math.radians(90 * k)).T
    zad = W[W[:, 2] < W[:, 2].min() + 0.2]
    assert zad[:, 1].max() == pytest.approx(1.1, abs=0.01), (povorot_k, k)
    assert PO.izgolovie(V, 0.0, 0, dict(kar, role='комод'), R) == (0, '')
