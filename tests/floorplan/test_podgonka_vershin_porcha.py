"""Стенд «порча верных векторов» (T-20261202-14c; совет 147 п. 4): на верном плане (синтетика, лист под него) портим вектор — сдвиг стены на 0,3 м, поворот на 15°, лишний отросток —
подгонка возвращает как было и не трогает остальное. Версия на листе aTTLy (итог проверен) — T-20261202-14c/stend_porcha.py (листов в репозитории нет)."""
import copy
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka_vershin as PV  # noqa: E402

from test_poisk_formy import FIT, _plan, _sheet  # noqa: E402

RP = dict(PV.load_rules(), vkl_podgonka=True)


def _w(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)


def _razlichie(p_ish, p_new, kroma=()):
    """наибольшее смещение концов стен (см) по каждой стене, кроме исключённых."""
    out = {}
    for w in p_ish['levels'][0]['walls']:
        if w['id'] in kroma:
            continue
        v = _w(p_new, w['id'])
        out[w['id']] = max(float(np.hypot(*(np.array(v[e]) - np.array(w[e])))) for e in ('from', 'to'))
    return out


def test_verny_plan_ne_trogaem():
    """контроль: верный вектор — подгонка ничего не двигает (≤ 1 см)."""
    p = _plan()
    p2, _zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert max(_razlichie(p, p2).values()) <= 1.0


def test_sdvig_steny_30_sm_vozvrashchaetsya():
    """w5 сдвинута на 0,3 м: возвращается (≤ 9 см — половина полосы, как у судьи), остальные стены ≤ 1 см."""
    p = copy.deepcopy(_plan())
    for e in ('from', 'to'):
        _w(p, 'w5')[e][0] += 30.0
    p2, _zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert abs(_w(p2, 'w5')['from'][0] - 300.0) <= 9.0 and abs(_w(p2, 'w5')['to'][0] - 300.0) <= 9.0
    d = _razlichie(_plan(), p2)
    assert max(v for k_, v in d.items() if k_ != 'w5') <= 1.0, d


def _plan_w7():
    """верный план + короткая внутренняя стена w7 (500,250)-(500,370), на листе нарисована; поворот длинной стены на 15° выходил бы за допуск поиска (0,6 м), поэтому короткая."""
    p = copy.deepcopy(_plan())
    p['levels'][0]['walls'].append({'id': 'w7', 'from': [500, 250], 'to': [500, 370], 'kind': 'interior', 'thickness': 10.0})
    return p


def _list_w7():
    import cv2
    from test_poisk_formy import _px
    img = _sheet()
    cv2.line(img, tuple(int(round(v)) for v in _px((500, 250))), tuple(int(round(v)) for v in _px((500, 370))), 0, 10, cv2.LINE_AA)
    return img


def test_povorot_steny_15_gradusov_vozvrashchaetsya():
    """короткая w7 повёрнута на 15° вокруг середины: лист показывает прямую — возвращается в полосу (концы ≤ 9 см — половина полосы листа; измерено 7,6 см: до конца 15° не доворачивает, остаток ≈ 7°), остальные ≤ 1 см."""
    ref = _plan_w7()
    p = copy.deepcopy(ref)
    a, b = np.array(_w(p, 'w7')['from'], float), np.array(_w(p, 'w7')['to'], float)
    c, th = (a + b) / 2, np.radians(15.0)
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    _w(p, 'w7')['from'], _w(p, 'w7')['to'] = [float(v) for v in c + R @ (a - c)], [float(v) for v in c + R @ (b - c)]
    p2, _zh = PV.podgonka_vershin(p, _list_w7(), FIT, RP)
    err = max(float(np.hypot(*(np.array(_w(p2, 'w7')[e]) - np.array(_w(ref, 'w7')[e])))) for e in ('from', 'to'))
    assert err <= 9.0, err
    d = _razlichie(ref, p2)
    assert max(v for k_, v in d.items() if k_ != 'w7') <= 1.0, d


def test_lishniy_otrostok_ne_udalyaetsya_i_ne_dvigaetsya():
    """лишний отросток w7 (на листе его нет): помечен «на листе нет», не удалён, на месте (≤ 1 см); остальные ≤ 1 см."""
    p = copy.deepcopy(_plan())
    p['levels'][0]['walls'].append({'id': 'w7', 'from': [550, 250], 'to': [550, 420], 'kind': 'interior', 'thickness': 10.0})
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert next(q for q in zh['steny'] if q['id'] == 'w7')['status'] == 'na_liste_net'
    d = _razlichie(p, p2)
    assert max(d.values()) <= 1.0, d
