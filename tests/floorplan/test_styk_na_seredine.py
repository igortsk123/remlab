"""«Конец стены на середине другой» без общего угла не теряется (T-20261203-14x; podgonka_vershin.sshit_styki, подгонка и выбор А/Б). Синтетика, без листов объявлений, сети и моделей.
  + хозяйка уехала — конец продлевается вдоль своей стены; прошёл насквозь — подрезается; прежнее отклонение от оси (конец у грани) сохраняется;
  − целый стык и свободный конец не трогаются; стена правки человека не двигается; слишком далёкий ход не делается;
  + в подгонке и в выборе А/Б дыра закрывается, без правила — остаётся."""
import copy
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka_vershin as PV  # noqa: E402
import vybor_ab as V  # noqa: E402

from test_poisk_formy import FIT, _plan, _sheet  # noqa: E402
from test_vybor_ab import FIT as FITV, R as RV, dom, peregorodka, sheet, wall  # noqa: E402

RP = dict(PV.load_rules(), vkl_podgonka=True)


def _uzly(walls):
    wcm = [(np.array(a, float), np.array(b, float)) for _i, a, b in walls]
    X, idx = PV._uzly(wcm, float(RP['pv_uzel_cm']))
    return X, idx, [i for i, _a, _b in walls]


def _sshit(walls, hozyajka_dy=0.0, konec=None, bez=(), tolsh=20.0):
    """h — горизонтальная хозяйка y=0, s — стена снизу, концом на ней; после «подгонки» хозяйка сдвинута на hozyajka_dy, конец s — в точке konec."""
    X0, idx, ids = _uzly(walls)
    X = X0.copy()
    for e in (0, 1):
        X[idx[(0, e)]][1] += hozyajka_dy
    if konec is not None:
        X[idx[(1, 0)]] = konec
    Y, da, net = PV.sshit_styki(X0, X, idx, len(walls), [tolsh] * len(walls), RP, ids, bez)
    return Y[idx[(1, 0)]], Y[idx[(1, 1)]], da, net


T = [('h', (0, 0), (400, 0)), ('s', (200, 0), (200, 300))]


def test_hozyajka_uehala_konec_prodlevaetsya_i_podrezaetsya_vdol_svoej_steny():
    for dy in (-30.0, 30.0):                              # дыра и проход насквозь
        a, b, da, net = _sshit(T, hozyajka_dy=dy)
        assert np.allclose(a, (200, dy)) and np.allclose(b, (200, 300)) and da[0][1] == 'h' and not net, (a, b, da, net)


def test_kosaya_primykayushchaya_idyot_po_svoej_pryamoj():
    a, _b, da, _net = _sshit([('h', (0, 0), (400, 0)), ('s', (200, 0), (300, 100))], hozyajka_dy=-30.0)
    assert np.allclose(a, (170, -30)), (a, da)


def test_otklonenie_ot_osi_sohranyaetsya():
    walls = [('h', (0, 0), (400, 0)), ('s', (200, 9), (200, 300))]          # конец у грани хозяйки, не на оси
    a, _b, da, _net = _sshit(walls, hozyajka_dy=-30.0)
    assert np.allclose(a, (200, -21)), (a, da)


def test_celyj_styk_i_svobodnyj_konec_ne_trogayutsya():
    a, _b, da, net = _sshit(T)
    assert np.allclose(a, (200, 0)) and not da and not net
    walls = [('h', (0, 0), (400, 0)), ('s', (200, 60), (200, 300))]         # в 60 см от хозяйки — стыка не было
    a, _b, da, net = _sshit(walls, hozyajka_dy=-30.0)
    assert np.allclose(a, (200, 60)) and not da and not net


def test_ugol_so_smeshcheniem_sshivaetsya_odin_raz():
    """конец h лежит на теле s, а конец s — на теле h в 14 см от оси: это один угол. Стену s увело вбок — тянется только h, угол s не двигается (в любом порядке стен)."""
    pary = [('h', (0, 0), (200, 0), 25.0), ('s', (200, 14), (200, -150), 10.0)]
    for walls in (pary, pary[::-1]):
        X0, idx, ids = _uzly([w[:3] for w in walls])
        h, s = ids.index('h'), ids.index('s')
        X = X0.copy()
        X[idx[(s, 0)]] = (213, 7)
        X[idx[(s, 1)]] = (213, -150)
        X[idx[(h, 1)]] = (200, 7)
        Y, da, net = PV.sshit_styki(X0, X, idx, len(walls), [w[3] for w in walls], RP, ids)
        assert np.allclose(Y[idx[(s, 0)]], (213, 7)), (Y[idx[(s, 0)]], da, net)
        assert abs(Y[idx[(h, 1)]][0] - 213) < 1 and len(da) == 1 and da[0][1] == 's', (Y[idx[(h, 1)]], da, net)


def test_stena_cheloveka_i_slishkom_dalnij_hod_ne_dvigayutsya():
    a, _b, da, net = _sshit(T, hozyajka_dy=-30.0, bez={'s'})
    assert np.allclose(a, (200, 0)) and not da and net[0][2] == 'правка человека', net
    a, _b, da, net = _sshit(T, hozyajka_dy=-150.0)
    assert np.allclose(a, (200, 0)) and not da and net[0][2].startswith('дальше'), net


def _w(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)


def test_v_podgonke_dyra_zakryvaetsya_a_bez_pravila_ostayotsya():
    """верхняя стена плана ниже линии листа на 15 см, перегородка w5 касается её серединой без общего угла: подгонка поднимает верх на лист — конец w5 идёт за ним."""
    p = copy.deepcopy(_plan())
    for wid, e in (('w1', 'from'), ('w1', 'to'), ('w2', 'from'), ('w4', 'to'), ('w5', 'from')):
        _w(p, wid)[e][1] += 15.0
    bez_pravila, _zh = PV.podgonka_vershin(p, _sheet(), FIT, dict(RP, pv_styk_seredina=False))
    s_pravilom, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    dyra = lambda q: abs(_w(q, 'w5')['from'][1] - _w(q, 'w1')['from'][1])  # noqa: E731
    assert _w(s_pravilom, 'w1')['from'][1] <= 9.0 and dyra(bez_pravila) > 4.0, (dyra(bez_pravila), _w(s_pravilom, 'w1'))
    assert dyra(s_pravilom) <= 4.0 and zh['svodka']['styki_sshity'], (dyra(s_pravilom), zh['svodka'].get('styki_ne_sshity'))


def test_v_vybore_a_b_dyra_zakryvaetsya():
    """перегородка s кончается на середине m1; хозяйку берём из Б (она на линии листа), конец s и там и там остался на старом месте."""
    def s_stenoj(plan):
        plan['levels'][0]['walls'].append(wall('s', (100, 400), (445, 400)))
        return plan
    a = s_stenoj(peregorodka(dom(), 400, 445))            # сайт: m1 мимо, s упирается в неё
    b = copy.deepcopy(dom())
    b['levels'][0]['walls'].append(wall('s', (100, 400), (445, 400)))      # Б поставил m1 на лист, конец s не повёл
    do = s_stenoj(dom())
    do['levels'][0]['walls'][-1]['to'] = [400, 400]
    plan, _fit, zh = V.vybor_grupp(sheet(do), do, a, FITV, b, FITV, RV)
    assert abs(_w(plan, 'm1')['from'][0] - 400) < 1 and abs(_w(plan, 's')['to'][0] - 400) <= 4.0, (_w(plan, 's'), zh)
    assert zh['styki']['sshity'] and zh['styki']['sshity'][0][1] == 'm1', zh
