"""Низ по крутой грани (обувница Торвалль, владелец TG 2977) и «верх» позы (стул Эйлин, TG 2982): модель, стоящую ровно, не кладём."""
import json
import math

import numpy as np
import pytest

from tools.scout.konveyer import na_polu as NP
from tools.scout.konveyer import postavit as PS
from tools.scout.konveyer import shag_gen_k3 as K3

trimesh = pytest.importorskip('trimesh')


def _korobka(sh, v, g, x, y, z):
    m = trimesh.creation.box((sh, v, g))
    m.apply_translation((x, y, z))
    return m


def _obuvnica():
    """Корпус у стены (задняя часть высоко над полом) и две передние ножки до пола: нижняя грань оболочки «ножки — зад корпуса» наклонена."""
    chasti = [_korobka(0.60, 0.80, 0.23, 0, 0.52, 0)]
    chasti += [_korobka(0.04, 0.12, 0.04, x, 0.06, 0.095) for x in (-0.27, 0.27)]
    return np.asarray(trimesh.util.concatenate(chasti).vertices)


def _naklon(v, grad):
    a = math.radians(grad)
    return v @ np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]).T


def test_obuvnica_s_rovnoj_kryshkoj_ne_povorachivaetsya():
    v = _obuvnica()
    assert 20 < math.degrees(math.atan(0.12 / 0.19)) and NP.verh_rovnyj(v) and NP.ugol_opory(v) == 0.0
    M, do = PS.k_polu(v, PS.pravila())
    assert np.allclose(M, np.eye(3)) and do == 0.0


@pytest.mark.parametrize('grad', [30, -40])
def test_dejstvitelno_naklonyonnaya_po_prezhnemu_stavitsya_na_opornuyu_gran(grad):
    v = _naklon(_korobka(0.6, 0.8, 0.4, 0, 0, 0).subdivide().vertices, grad)
    assert not NP.verh_rovnyj(v) and NP.ugol_opory(v) == pytest.approx(min(abs(grad), 90 - abs(grad)), abs=0.5)
    M, _ = PS.k_polu(v, PS.pravila())
    assert NP.ugol_opory(v @ M.T) == pytest.approx(0.0, abs=0.5)


def test_stul_so_spinkoj_ne_schitaetsya_rovnoj_kryshkoj():
    v = np.asarray(trimesh.util.concatenate([_korobka(0.45, 0.05, 0.45, 0, 0.45, 0), _korobka(0.45, 0.45, 0.05, 0, 0.7, -0.2)]).vertices)
    assert not NP.verh_rovnyj(v)


def test_niz_postanovki_ne_otkazyvaet_pri_rovnoj_kryshke():
    from tools.scout.konveyer import postanovka as PO

    class RR:                                    # грани низа — как у обувницы: крутая
        LEVEL_MIN_DEG = 1.0
        bottom = staticmethod(lambda V: (np.array([0.0, -0.78, -0.62]), 38.7, 0.3))
        bottom_min_tilt = staticmethod(lambda V: (38.7, 1))

    M, rep, otkaz = PO.niz(_obuvnica(), PO.DEFAULTS, RR)
    assert otkaz is None and np.allclose(M, np.eye(3)) and 'крышка ровная' in rep['zametka']
    M, _, otkaz = PO.niz(_naklon(_obuvnica(), 38), PO.DEFAULTS, RR)
    assert M is None and 'положение неясно' in otkaz


def test_poza_so_smenoj_verha_iz_kesha_ne_beryotsya(tmp_path):
    assert not K3._verh_smenyon(str(tmp_path))
    for up, ozhidaem in ((0, False), (90, True), (-90, True)):
        (tmp_path / 'align.json').write_text(json.dumps({'up_deg': up}), encoding='utf-8')
        assert K3._verh_smenyon(str(tmp_path)) is ozhidaem
