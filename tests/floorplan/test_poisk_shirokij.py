"""«Шире старт» поиска формы (T-20261204-55 ч. 2; tools/floorplan/etazhi/vypryamlenie.py, выключатель vkl_shirokij_start).
Синтетика: тот же план 8×6 м, что в test_poisk_formy, но на большом листе он далеко и от привязки, и от центра окна чернил (рядом отдельно стоит «дом» — решётка окон).
«хороший молчит / плохой ловит»: ВЫКЛ — старый набор стартов, новые функции не зовутся, результат тот же, что без ключа; ВКЛ — план находится на своём месте."""
import math
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka as PG  # noqa: E402
import vypryamlenie as V  # noqa: E402

WALLS = [((0, 0), (800, 0)), ((800, 0), (800, 600)), ((800, 600), (0, 600)), ((0, 600), (0, 0)), ((300, 0), (300, 600)), ((0, 250), (800, 250))]
S_VERNO = 0.35                                                          # px на см настоящего плана на листе
SHIFT_VERNO = (60.0, 70.0)
FIT = {'scale_px_per_unit_cm': S_VERNO, 'shift_px': [320.0, 330.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}     # привязка мимо на 305 px, но чернила настоящего плана в её окне есть (без них поиск выходит раньше перебора)


def _plan():
    rooms = [{'id': 'r%d' % i, 'contour': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]} for i, (x0, y0, x1, y1) in
             enumerate(((0, 0, 300, 250), (300, 0, 800, 250), (0, 250, 300, 600), (300, 250, 800, 600)))]
    walls = [{'id': 'w%d' % i, 'from': list(a), 'to': list(b), 'kind': 'exterior', 'thickness': 15.0} for i, (a, b) in enumerate(WALLS)]
    return {'units': 'cm', 'levels': [{'walls': walls, 'openings': [], 'rooms': rooms}]}


def _verno(P):
    return np.asarray(P, float) * S_VERNO + np.array(SHIFT_VERNO)


def _sheet():
    img = np.full((900, 1300), 255, np.uint8)
    for a, b in WALLS:
        cv2.line(img, tuple(int(round(v)) for v in _verno(a)), tuple(int(round(v)) for v in _verno(b)), 0, 6, cv2.LINE_AA)
    for x in range(880, 1281, 80):                                      # «дом» справа: сетка переплётов уводит центр окна чернил (мелочь короче 6 % листа маска чернил отбрасывает)
        cv2.line(img, (x, 120), (x, 840), 0, 4)
    for y in range(120, 841, 120):
        cv2.line(img, (880, y), (1280, y), 0, 4)
    return img


def _sample():
    t = np.linspace(0.05, 0.95, 12)[:, None]
    return np.concatenate([np.array(a, float) + (np.array(b, float) - np.array(a, float)) * t for a, b in WALLS])


def _po_privyazke(P):
    return np.asarray(P, float) * FIT['scale_px_per_unit_cm'] + np.array(FIT['shift_px'])


def _oshibka(fit2):
    return float(np.hypot(*(V._fun_H(fit2['gomografiya'])(_po_privyazke(_sample())) - _verno(_sample())).T).mean()) if fit2 else math.inf


def test_po_umolchaniyu_vyklyucheno():
    assert V.load_rules()['vkl_shirokij_start'] is False


def test_vykl_staryj_nabor_a_vkl_nahodit_dalyokij_plan(monkeypatch):
    plan, g = _plan(), _sheet()
    Rv = dict(V.load_rules(), vkl_poisk_formy=True)
    bez_klyucha = {k: v for k, v in Rv.items() if k != 'vkl_shirokij_start'}

    def nelzya(*a, **k):
        raise AssertionError('при ВЫКЛ новые функции не зовутся')

    with monkeypatch.context() as m:
        m.setattr(V, '_ceny_sdvigov', nelzya)
        m.setattr(V, '_centry_okna', nelzya)
        a = V.poisk_formy(plan, g, FIT, dict(Rv, vkl_shirokij_start=False))
        pa, ia = V.poisk_formy.prichina, V.poisk_formy.info
        b = V.poisk_formy(plan, g, FIT, bez_klyucha)
        pb, ib = V.poisk_formy.prichina, V.poisk_formy.info
    assert ia is not None and not pa.startswith('мало точек'), pa      # перебор действительно шёл, а не вышел раньше
    assert repr(a) == repr(b) and pa == pb and repr(ia) == repr(ib)
    assert 'shirokij' not in (ia or {})
    assert _oshibka(a) > 20.0                                            # без широкого старта плана на месте нет
    c = V.poisk_formy(plan, g, FIT, dict(Rv, vkl_shirokij_start=True))
    assert c is not None, V.poisk_formy.prichina
    assert _oshibka(c) <= 5.0, _oshibka(c)
    assert c['poisk']['shirokij']['centrov_okna'] > 100


def test_ceny_sdvigov_te_zhe_chto_po_odnomu():
    rng = np.random.default_rng(3)
    dt = rng.random((60, 80)).astype(np.float32) * 15
    Q = rng.random((37, 2)) * [80, 60]
    T = rng.random((23, 2)) * 60 - 30                                    # часть точек уходит за лист
    assert np.allclose(V._ceny_sdvigov(dt, Q, T, 16.0, tochek=100), [V._cena(dt, Q + t, 16.0) for t in T], rtol=0, atol=1e-12)


def test_centry_okna_vnutri_okna_i_s_shagom():
    c = V._centry_okna((10.0, 20.0, 110.0, 50.0), np.array([60.0, 35.0]), 20.0)
    assert sorted(set(c[:, 0])) == [20.0, 40.0, 60.0, 80.0, 100.0] and sorted(set(c[:, 1])) == [35.0]
    assert len(c) == 5


def test_masshtab_po_ploshchadyam():
    assert PG.masshtab_po_ploshchadyam((0, 0, 400, 300), 48.0) == math.sqrt(400 * 300 / 48.0) / 100.0
    assert PG.masshtab_po_ploshchadyam((0, 0, 0, 300), 48.0) is None and PG.masshtab_po_ploshchadyam((0, 0, 4, 3), None) is None
