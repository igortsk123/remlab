"""Защита правильных стен в подгонке вершин (T-20261202-14c, совет советника № 2 § 3–5, ответ 146; tools/floorplan/etazhi/podgonka_vershin.py).
несущая прямая — параметризацией: узел с двумя несущими линиями стоит в их пересечении, с одной — скользит вдоль неё; противоречивая линия узла несущей не остаётся;
положительная проба: стена вектора сдвинута на 0,5 м — встаёт, остальные не двигаются; устойчивость к сдвигу листа (0,5 и 8 px) — тот же итог в см;
в журнале — статусы «подтверждена / восстановлена по связям / неподтверждена» и метрики приёмки (c_i, медиана и P90 ошибки в px и долях толщины, покрытие, деформация)."""
import copy
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka_vershin as PV  # noqa: E402

from test_poisk_formy import FIT, SHAPE, WALLS, _plan, _px  # noqa: E402

RP = dict(PV.load_rules(), vkl_podgonka=True)


def _w(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)


def _sheet_sdvig(dx, dy=0.0):
    """лист той же планировки, нарисованный со сдвигом (dx, dy) px с субпиксельной точностью (shift 8 бит)."""
    img = np.full((SHAPE[0] + 40, SHAPE[1] + 40), 255, np.uint8)
    for _i, a, b in WALLS:
        pa, pb = _px(a) + [dx + 20, dy + 20], _px(b) + [dx + 20, dy + 20]
        cv2.line(img, tuple(int(round(v * 16)) for v in pa), tuple(int(round(v * 16)) for v in pb), 0, 10, cv2.LINE_AA, 4)
    return img


def _fit_sdvig(dx, dy=0.0):
    f = dict(FIT)
    f['shift_px'] = [FIT['shift_px'][0] + dx + 20, FIT['shift_px'][1] + dy + 20]
    return f


def _koncy(p):
    return np.array([[*w['from'], *w['to']] for w in p['levels'][0]['walls']], float)


def test_uzel_dvuh_nesushchih_v_peresechenii_odnoj_po_linii_i_protivorechie():
    """_uderzhanie: угол двух перпендикулярных несущих — узел фиксирован в пересечении их линий; узел с одной линией скользит; линия, не сходящаяся с узлом (10 см в стороне), несущей не остаётся."""
    W = [(np.array([0.0, 0.0]), np.array([100.0, 0.0])), (np.array([100.0, 0.0]), np.array([100.0, 100.0])), (np.array([100.0, 0.0]), np.array([200.0, 0.0]))]
    cent, idx = PV._uzly(W, 4.0)

    def lin(a, b):
        return {'ok': True, 'q0': np.array(a, float), 'q1': np.array(b, float)}
    L = [lin((0, 1), (100, 1)), lin((101, 0), (101, 100)), None]
    uv, lin_cm, typ = PV._uderzhanie(len(cent), idx, 3, {0, 1}, L, np.eye(2), np.zeros(2), cent, set(), [100.0, 100.0, 100.0], [10.0, 10.0, 10.0], RP)
    assert uv == {0, 1}
    j = idx[(0, 1)]
    assert typ[j][0] == 'fix' and np.allclose(typ[j][1], [101.0, 1.0])
    assert typ[idx[(0, 0)]][0] == 'line' and typ[idx[(1, 1)]][0] == 'line'
    L3 = [lin((0, 0), (100, 0)), lin((100, 0), (100, 100)), lin((100, 10), (200, 10))]
    uv3, _lc, typ3 = PV._uderzhanie(len(cent), idx, 3, {0, 1, 2}, L3, np.eye(2), np.zeros(2), cent, set(), [100.0, 100.0, 100.0], [10.0, 10.0, 10.0], RP)
    assert 2 not in uv3 and uv3 == {0, 1} and typ3[j][0] == 'fix'
    uv4, _lc, _t = PV._uderzhanie(len(cent), idx, 3, {0, 1}, L, np.eye(2), np.zeros(2), cent, {j}, [100.0, 100.0, 100.0], [10.0, 10.0, 10.0], RP)
    assert uv4 == set()                                          # узел закреплён откатом — стены при нём несущими не бывают


def test_polozhitelnaya_stena_sdvinuta_na_pol_metra_vstayot_ostalnye_stoyat():
    """w5 сдвинута на 0,5 м (≈ 0,9 толщины полосы листа): встаёт на линию (≤ 9 см), остальные стены — ≤ 1 см; журнал: подтверждена."""
    from test_podgonka_vershin import _sdvig, _sheet
    p = _sdvig(50.0)
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert p2 is not p
    for e in ('from', 'to'):
        assert abs(_w(p2, 'w5')[e][0] - 300.0) <= 9.0, _w(p2, 'w5')[e]
    for w in p['levels'][0]['walls']:
        if w['id'] != 'w5':
            v = _w(p2, w['id'])
            assert max(np.hypot(*(np.array(v[e]) - np.array(w[e]))) for e in ('from', 'to')) <= 1.0, w['id']
    q = next(x for x in zh['steny'] if x['id'] == 'w5')
    assert q['status'] == 'stala' and q['podtverzhdenie'] == 'podtverzhdena', q


def test_sdvig_lista_tot_zhe_itog():
    """лист и привязка сдвинуты вместе на 8 px и на 0,5 px: итог (концы стен, см) — почти точно (8 px ≤ 1 см), для 0,5 px — ограниченное отклонение (≤ 3 см), без резкого падения."""
    from test_podgonka_vershin import _sdvig
    p = _sdvig(15.0)
    base, _z = PV.podgonka_vershin(p, _sheet_sdvig(0.0), _fit_sdvig(0.0), RP)
    for d, lim in ((8.0, 1.0), (0.5, 3.0)):
        for dx, dy in ((d, 0.0), (0.0, d)):
            p2, _z = PV.podgonka_vershin(p, _sheet_sdvig(dx, dy), _fit_sdvig(dx, dy), RP)
            assert float(np.max(np.abs(_koncy(p2) - _koncy(base)))) <= lim, (d, dx, dy)
    assert abs(_w(base, 'w5')['from'][0] - 300.0) <= 9.0


def test_zhurnal_statusy_i_metriki():
    """журнал: у каждой стены статус подтверждения и c_i; метрики квартиры — числа в ожидаемых границах; на чистой синтетике подтверждены все."""
    from test_podgonka_vershin import _sdvig, _sheet
    p2, zh = PV.podgonka_vershin(_sdvig(15.0), _sheet(), FIT, RP)
    m = zh['metriki']
    assert set(m) >= {'po_chislu', 'podtverzhdeno_sten_dolya', 'podtverzhdena_dlina_dolya', 'oshibka_px', 'oshibka_dolya_tolshchiny', 'pokrytie_komnat', 'deformaciya_cm'}
    assert m['po_chislu']['vsego'] == 6 and m['po_chislu']['podtverzhdena'] == 6 and m['podtverzhdeno_sten_dolya'] == 1.0
    assert m['oshibka_px']['p90'] <= 2.0 and m['deformaciya_cm']['max'] >= 10.0
    for q in zh['steny']:
        assert q['podtverzhdenie'] in ('podtverzhdena', 'vosstanovlena_po_svyazyam', 'nepodtverzhdena') and q['ci'] is not None
    p3 = copy.deepcopy(_sdvig(15.0))
    g = np.full(_sheet().shape, 255, np.uint8)
    _p, zh3 = PV.podgonka_vershin(p3, g, FIT, RP)
    assert zh3['steny'] == [] or all(q['podtverzhdenie'] in ('nepodtverzhdena', 'na_liste_net') for q in zh3['steny'])
