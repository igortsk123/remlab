"""Сторож наклона листа (T-20261207-04, владелец TG 3877; `tools/floorplan/etazhi/storozh_naklona.py`): выпрямление не должно ставить прямые листа кривее.
Синтетические листы: прямоугольная квартира из толстых стен, ровная и повёрнутая."""
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
ET = ROOT / 'tools' / 'floorplan' / 'etazhi'
sys.path.insert(0, str(ET))
import storozh_naklona as SNK  # noqa: E402

RV = json.loads((ET / 'rules' / 'vypryamlenie.json').read_text(encoding='utf-8'))
BB = (150.0, 150.0, 650.0, 550.0)
I = np.eye(3)


def list_rovnyj() -> np.ndarray:
    g = np.full((700, 800), 255, np.uint8)
    for x0, y0, x1, y1 in ((150, 150, 650, 150), (150, 550, 650, 550), (150, 150, 150, 550), (650, 150, 650, 550), (400, 150, 400, 550), (150, 350, 400, 350), (400, 300, 650, 300)):
        cv2.line(g, (x0, y0), (x1, y1), 0, 9)
    return g


def povorot(grad: float) -> np.ndarray:
    """3×3: поворот вокруг центра листа."""
    return np.vstack([cv2.getRotationMatrix2D((400.0, 350.0), grad, 1.0), [0.0, 0.0, 1.0]])


def schet(g, Hm):
    return SNK.schet(SNK.otrezki(g, RV), Hm, BB, RV)


def test_po_umolchaniyu_vyklyucheno():
    assert RV['vkl_storozh_naklona'] is False


def test_rovnyj_list_bez_preobrazovaniya_prinimaetsya():
    s = schet(list_rovnyj(), I)
    assert s['otrezkov'] >= RV['storozh_naklona_min_otrezkov'] and s['sred_posle'] < 0.2
    assert SNK.prichina(s, RV) is None


def test_perekos_rovnogo_lista_ne_prinimaetsya():
    """гомография «выправленный → исходный» с поворотом 3° на ровном листе — «выправленный» выходит кривым."""
    s = schet(list_rovnyj(), povorot(3.0))
    assert s['sred_posle'] - s['sred_do'] > 2.0
    assert 'кривее' in SNK.prichina(s, RV)


def test_mestnyj_perekos_odnoj_storony_ne_prinimaetsya():
    """перспектива, не меняющая левую сторону заметно, но заваливающая правую."""
    c = np.array([[150, 150], [650, 150], [650, 550], [150, 550]], np.float32)
    d = np.array([[150, 150], [650, 150], [690, 550], [150, 550]], np.float32)
    s = schet(list_rovnyj(), cv2.getPerspectiveTransform(c, d))
    assert SNK.prichina(s, RV) is not None


def test_vypryamlenie_krivogo_lista_prinimaetsya():
    M = povorot(4.0)
    krivoj = cv2.warpPerspective(list_rovnyj(), M, (800, 700), borderValue=255)
    s = schet(krivoj, M)                          # выправленный(p) = исходный(M·p) — обратно ровный
    assert s['sred_do'] > 3.0 and s['sred_posle'] < 0.3
    assert SNK.prichina(s, RV) is None


def test_net_linij_storozh_molchit():
    s = schet(np.full((700, 800), 255, np.uint8), povorot(5.0))
    assert s['otrezkov'] == 0 and SNK.prichina(s, RV) is None


def test_otsev_ostavlyaet_podobie_i_ubiraet_perekos():
    def fun(Hm):
        def f(P):
            v = np.c_[np.asarray(P, float), np.ones(len(P))] @ Hm.T
            return v[:, :2] / v[:, 2:3]
        return f

    def homografiya(f):
        src = np.array([[x, y] for y in (BB[1], BB[3]) for x in (BB[0], BB[2])], float)
        return cv2.findHomography(src, f(src), 0)[0]
    kand = [{'tip': 'gomografiya', 'fun': fun(povorot(math.degrees(0.06)))}, {'tip': 'podobie', 'fun': fun(I)}]
    proshli, net = SNK.otsev(list_rovnyj(), kand, BB, RV, homografiya)
    assert [a['tip'] for a in proshli] == ['podobie']
    assert [a['tip'] for a in net] == ['gomografiya'] and net[0]['naklon_prichina']


def test_nastoyashchie_kosye_steny_ne_v_schet():
    """эркер под 20° к стенам: в счёт идут только основные направления, преобразование «выровнять косые» не засчитывается как улучшение."""
    g = list_rovnyj()
    for x0, y0 in ((170, 200), (170, 420), (430, 360)):
        cv2.line(g, (x0, y0), (x0 + 188, y0 + 68), 0, 9)                      # ≈ 20°
    s = schet(g, I)
    assert abs(s['napravlenie']) < 0.5 and s['sred_do'] < 0.2 and SNK.prichina(s, RV) is None
    assert SNK.prichina(schet(g, povorot(20.0)), RV) is not None              # повернуть лист «по косым» — основные стены станут кривыми
