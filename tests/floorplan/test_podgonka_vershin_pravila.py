"""Правила подгонки вершин в трудных местах (T-20261202-14c; совет № 3 §§ 1–2; владелец TG 3644, 3647–3652; tools/floorplan/etazhi/podgonka_vershin.py).
«На листе нет»: стена без чернил ни на одном участке — статус, не двигается, в знаменатель метрик не входит, не удаляется.
«Одна прямая» через проём — зеркальная пара: (а) вторая часть на листе не видна (проём) — берёт прямую видимой части; (б) у второй части на листе своя полоса со ступенькой — верим листу, прямая не отдаётся."""
import copy
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka_vershin as PV  # noqa: E402

from test_poisk_formy import FIT, SHAPE, WALLS, _plan, _px, _sheet  # noqa: E402

RP = dict(PV.load_rules(), vkl_podgonka=True)


def _w(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)


def _razrez():
    """w1 (0,0)-(800,0) разрезана на w1a (0…350) и w1b (350…800) общим узлом; прочее как в синтетике."""
    p = copy.deepcopy(_plan())
    ws = p['levels'][0]['walls']
    w1 = next(w for w in ws if w['id'] == 'w1')
    ws.remove(w1)
    for i, a, b in (('w1a', (0, 0), (350, 0)), ('w1b', (350, 0), (800, 0))):
        ws.append({'id': i, 'from': list(a), 'to': list(b), 'kind': 'exterior', 'thickness': 15.0})
    return p


def _list(chast_a, chast_b):
    """лист: все стены, кроме w1; w1a — со сдвигом chast_a (см по y), w1b — со сдвигом chast_b (None — не нарисована, проём)."""
    img = np.full(SHAPE, 255, np.uint8)
    segs = [(a, b) for i, a, b in WALLS if i != 'w1']
    segs.append(((0, chast_a), (350, chast_a)))
    if chast_b is not None:
        segs.append(((350, chast_b), (800, chast_b)))
    for a, b in segs:
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, 10, cv2.LINE_AA)
    return img


def test_na_liste_net_ne_dvigaetsya_i_vne_znamenatelya():
    """добавлена внутренняя стена w7, на листе её нет: статус «на листе нет», стена на месте (≤ 1 см), в метриках отдельной строкой, не удалена."""
    p = copy.deepcopy(_plan())
    p['levels'][0]['walls'].append({'id': 'w7', 'from': [550, 250], 'to': [550, 600], 'kind': 'interior', 'thickness': 10.0})
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    q = next(x for x in zh['steny'] if x['id'] == 'w7')
    assert q['status'] == 'na_liste_net' and q['podtverzhdenie'] == 'na_liste_net' and q['na_liste_net'] is True, q
    v = _w(p2, 'w7')
    assert max(abs(v[e][k_] - _w(p, 'w7')[e][k_]) for e in ('from', 'to') for k_ in (0, 1)) <= 1.0
    m = zh['metriki']
    assert m['po_chislu']['na_liste_net'] == 1 and m['po_chislu']['vsego'] == 7
    assert m['podtverzhdeno_sten_dolya'] == round(m['po_chislu']['podtverzhdena'] / 6, 3)


def test_odna_pryamaya_cherez_proyom_vidimaya_chast_otdayot_liniyu():
    """(а) w1a на листе сдвинута на 20 см, у w1b чернил нет (проём): w1b получает прямую от w1a (prodolzhenie_ot), остальное по журналу."""
    p = _razrez()
    p2, zh = PV.podgonka_vershin(p, _list(20.0, None), FIT, RP)
    q = next(x for x in zh['steny'] if x['id'] == 'w1b')
    assert q['prodolzhenie_ot'] == 'w1a', q
    assert zh['svodka']['prodolzhenie'] >= 1


def test_odna_pryamaya_stupenka_na_liste_veryat_listu():
    """(б) зеркало: у w1b на листе своя полоса, сдвинутая на 20 см против w1a (ступенька) — прямая не отдаётся, prodolzhenie_ot пусто."""
    p = _razrez()
    p2, zh = PV.podgonka_vershin(p, _list(0.0, 20.0), FIT, RP)
    q = next(x for x in zh['steny'] if x['id'] == 'w1b')
    assert q['prodolzhenie_ot'] is None, q


def test_ugol_bolshe_poroga_ne_odna_pryamaya():
    """дуга/излом: w1b повёрнута на 8° (> 3°) — продолжение не включается, даже если на листе нет чернил."""
    p = _razrez()
    b = _w(p, 'w1b')
    b['to'] = [350 + 450 * np.cos(np.radians(8.0)), 450 * np.sin(np.radians(8.0))]
    p2, zh = PV.podgonka_vershin(p, _list(0.0, None), FIT, RP)
    q = next(x for x in zh['steny'] if x['id'] == 'w1b')
    assert q['prodolzhenie_ot'] is None, q
