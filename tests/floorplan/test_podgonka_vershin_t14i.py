"""Прямая стена остаётся прямой (T-20261203-14i; листы №5, L17, L01; совет 152 § 2; tools/floorplan/etazhi/podgonka_vershin.py).
откат = удержание прежней прямой: откатанная стена в Т-узле держит свою прямую, общий узел скользит по ней, соседи по прямой не косые (L17);
выпрямление: отставший (прибитый откатом) узел не ломает прямую, стена без полосы идёт за соседями с прежней длиной, настоящая косая не трогается (№5, балкон L01);
дверь: наклонную линию возле стены с дверью (полотно, дуга) за стену не берём (L17)."""
import copy
import os
import sys
import types

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka_vershin as PV  # noqa: E402

from test_poisk_formy import FIT, SHAPE, WALLS, _plan, _px  # noqa: E402

RP = dict(PV.load_rules(), vkl_podgonka=True)


def _walls(*pary):
    return [(np.array(a, float), np.array(b, float)) for a, b in pary]


def _polosa(a, b, dolya=1.0):
    a, b = np.array(a, float), np.array(b, float)
    d = (b - a) / np.linalg.norm(b - a)
    return {'ok': True, 'novoe': False, 'q0': a, 'q1': b, 'nl': np.array([-d[1], d[0]]), 'kt': 1.0, 'r': {'status': 'tyanetsya', 'dolya': dolya}}


# прямая из двух отрезков (x=0), от общего узла вправо стена y=200, её конец лежит Т-стыком (без общего узла) на правой стене x=400
T_WALLS = _walls(((0, 0), (0, 200)), ((0, 200), (0, 400)), ((0, 200), (400, 200)), ((400, 0), (400, 400)))


def test_otkat_derzhit_pryamuyu_sosedi_ne_kosye():
    """откатаны стена y=200 и правая x=400: общий узел скользит по y=200 (по x свободен), Т-конец стоит на пересечении удержанных прямых; прямая x=0 уезжает на полосу вся, не зигзагом."""
    cent, idx = PV._uzly(T_WALLS, 4.0)
    lin = [_polosa((30, 0), (30, 200)), _polosa((30, 200), (30, 400)), _polosa((0, 215), (400, 215)), None]
    n = len(T_WALLS)
    uv, _lc, typ = PV._uderzhanie(len(cent), idx, n, set(), lin, np.eye(2), np.zeros(2), cent, set(), [200.0, 200.0, 400.0, 400.0], [10.0] * n, RP, {2, 3})
    obshchij, t_konec = idx[(0, 1)], idx[(2, 1)]
    assert typ[obshchij][0] == 'line' and np.allclose(np.abs(typ[obshchij][2]), [1.0, 0.0])
    assert typ[t_konec][0] == 'fix' and np.allclose(typ[t_konec][1], [400.0, 200.0])
    sts = [types.SimpleNamespace(id='w%d' % i, t=np.linspace(0.05, 0.95, 20)) for i in range(n)]
    X, _info = PV._reshit(cent.copy(), cent, idx, n, sts, lin, uv | {2, 3}, typ, T_WALLS, np.eye(2), np.zeros(2), 1.0, dict(RP, _zapret=set()), [])
    xs = [X[idx[(i, e)]][0] for i in (0, 1) for e in (0, 1)]
    assert max(xs) - min(xs) <= 3.0 and min(xs) >= 25.0, xs
    assert abs(X[obshchij][1] - 200.0) < 1e-6 and np.allclose(X[t_konec], [400.0, 200.0])


def _vypryamit(walls, X_sdvig, lin, pinned=(), net=(), isklyuch=()):
    cent, idx = PV._uzly(walls, 4.0)
    X = cent.copy()
    for tochka, d in X_sdvig.items():
        j = int(np.argmin([np.hypot(*(c - np.array(tochka, float))) for c in cent]))
        X[j] = X[j] + np.array(d, float)
    n = len(walls)
    sv = {}
    Y = PV._bez_perekosa(X, cent, idx, n, len(cent), walls, lin, set(), set(net), {j for j in range(len(cent)) if any(np.allclose(cent[j], p) for p in pinned)}, set(isklyuch), 1.0,
                         ['w%d' % i for i in range(n)], [], [], [10.0] * n, RP, sv)
    return X, Y, cent, idx, sv


def test_otstavshij_uzel_ne_lomaet_pryamuyu():
    """L17: три отрезка одной прямой, средний узел прибит откатом на старом месте — вся прямая встаёт на новое место ровно."""
    W = _walls(((0, 0), (0, 200)), ((0, 200), (0, 260)), ((0, 260), (0, 450)), ((0, 0), (300, 0)), ((0, 450), (300, 450)))
    lin = [_polosa((30, 0), (30, 200)), _polosa((30, 200), (30, 260)), _polosa((30, 260), (30, 450)), None, None]
    _X, Y, _cent, idx, sv = _vypryamit(W, {(0, 0): (30, 0), (0, 200): (30, 0), (0, 450): (30, 0)}, lin, pinned=[(0, 260)])
    xs = [Y[idx[(i, e)]][0] for i in range(3) for e in (0, 1)]
    assert max(xs) - min(xs) < 1e-6 and abs(xs[0] - 30.0) < 1.0, xs
    assert sv['perekos'][0]['kosye']


def test_kosoj_otrezok_ne_tyanet_rovnyj():
    """№5, правая стена: длинный ровный отрезок стоит на своей линии, соседний по прямой скошен (своей линии нет) — прямая встаёт по ровному, а не посередине."""
    W = _walls(((0, 0), (0, 400)), ((0, 400), (0, 750)), ((0, 0), (-800, 0)), ((0, 750), (-800, 750)))          # длинные поперечные держат общий поворот на нуле
    lin = [_polosa((0, 0), (0, 400)), None, None, None]
    _X, Y, _cent, idx, _sv = _vypryamit(W, {(0, 400): (-4, 0), (0, 750): (-35, 0)}, lin)
    xs = [Y[idx[(i, e)]][0] for i in (0, 1) for e in (0, 1)]
    assert max(xs) - min(xs) < 1e-2 and abs(xs[0] - (-2.0)) < 0.1, xs


def test_naklon_na_samom_liste_ne_vypryamlyaetsya():
    """L10, стена балкона: наклон ~3° есть на листе (стена лежит на своей найденной линии) — не трогаем; та же стена без опоры на лист — выпрямляется."""
    W = _walls(((0, 0), (350, 0)), ((0, 0), (0, 400)), ((0, 400), (800, 400)), ((800, 0), (800, 400)))
    sdvig = {(350, 0): (0, 19)}
    X, Y, _cent, idx, sv = _vypryamit(W, sdvig, [_polosa((0, 0), (350, 19)), None, None, None])
    assert Y is X and not sv
    _X, Y, _cent, idx, _sv = _vypryamit(W, sdvig, [None] * 4)
    assert abs(Y[idx[(0, 0)]][1] - Y[idx[(0, 1)]][1]) < 1e-6


def test_balkon_bez_polosy_idet_za_stenoj_doma():
    """балкон «на листе нет» (L01): верхние узлы уехали вбок вместе со стеной дома, нижние остались — боковые стены балкона прямые и стоят под углами дома, а не посередине."""
    W = _walls(((0, 0), (200, 0)), ((0, 0), (0, 100)), ((200, 0), (200, 100)), ((0, 100), (200, 100)))
    lin = [_polosa((0, 0), (200, 0)), None, None, None]
    _X, Y, _cent, idx, _sv = _vypryamit(W, {(0, 0): (10, 0), (200, 0): (10, 0)}, lin, net=(1, 2, 3))
    for i, os_ in ((0, 1), (1, 0), (2, 0), (3, 1)):
        assert abs(Y[idx[(i, 0)]][os_] - Y[idx[(i, 1)]][os_]) < 1e-6, (i, Y)
    assert abs(Y[idx[(0, 0)]][0] - 10.0) < 1.5 and abs(Y[idx[(2, 0)]][0] - 210.0) < 1.5, Y


def test_otkaz_v_t_uzle_vse_zavisimye_koncy_ne_kosye(monkeypatch):
    """L17, нарочно вызванный отказ: проверка дважды объявляет виновной стену w5 — после отката координаты ВСЕХ концов согласованы: общие узлы общие, ни одна прямая стена вектора не стала косой."""
    from test_podgonka_vershin import _sdvig, _sheet
    prav = PV._proverki
    raz = []

    def otkaz(wcm, X, idx, n, *a, **kw):
        raz.append(1)
        i5 = [w['id'] for w in _plan()['levels'][0]['walls']].index('w5')
        return ([i5], 'нарочный отказ') if len(raz) == 1 else prav(wcm, X, idx, n, *a, **kw)
    monkeypatch.setattr(PV, '_proverki', otkaz)
    p = _sdvig(15.0)
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert 'w5' in zh['svodka']['derzhim_pryamuyu']
    do = {w['id']: w for w in p['levels'][0]['walls']}
    koncy = {}
    for w in p2['levels'][0]['walls']:
        a0, b0 = np.array(do[w['id']]['from']), np.array(do[w['id']]['to'])
        a1, b1 = np.array(w['from']), np.array(w['to'])
        povorot = np.degrees(np.arctan2(*(b1 - a1)[::-1]) - np.arctan2(*(b0 - a0)[::-1]))
        assert abs((povorot + 180.0) % 360.0 - 180.0) <= 2.5, (w['id'], a1, b1)
        for e, q in (('from', a1), ('to', b1)):
            koncy.setdefault(tuple(np.round(do[w['id']][e], 1)), []).append(q)
    assert all(np.ptp(np.array(v), axis=0).max() < 1e-3 for v in koncy.values())          # один физический стык — одни координаты у всех стен
    assert abs(next(w for w in p2['levels'][0]['walls'] if w['id'] == 'w5')['from'][0] - 315.0) < 0.1          # откатанная держит прежнюю прямую


def test_kontur_komnaty_posle_vypryamleniya():
    """№5: нижний правый угол комнаты уехал наискось (стены без полосы) — после выпрямления контур простой, обход тот же, площадь и длины сторон не дальше 10 % от прежних."""
    W = _walls(((0, 0), (300, 0)), ((300, 0), (300, 200)), ((300, 200), (0, 200)), ((0, 200), (0, 0)))
    lin = [_polosa((0, 0), (300, 0)), None, None, _polosa((0, 0), (0, 200))]
    X, Y, cent, idx, _sv = _vypryamit(W, {(300, 200): (-25, -3)}, lin, net=(1, 2))
    kontur = [idx[(i, 0)] for i in range(4)]
    P0, P1 = cent[kontur], Y[kontur]
    assert PV._poly_simple(P1) and PV._poly_area(P0) * PV._poly_area(P1) > 0
    assert abs(PV._poly_area(P1) / PV._poly_area(P0) - 1.0) < 0.1
    for i in range(4):
        d = Y[idx[(i, 1)]] - Y[idx[(i, 0)]]
        bok, vdol = sorted((abs(d[0]), abs(d[1])))          # уход вбок ниже порога правила (pv_kos_px, 1 px = 1 см здесь) не выпрямляется
        assert bok <= RP['pv_kos_px'] and np.degrees(np.arctan2(bok, vdol)) <= RP['pv_kos_grad'], (i, d)
        assert abs(np.linalg.norm(d) / np.linalg.norm(W[i][1] - W[i][0]) - 1.0) < 0.1, (i, d)


def test_rovnoe_i_nastoyashchaya_kosaya_ne_trogayutsya():
    """всё прямо — тот же массив; косая стена вектора (45°) и исключение не выпрямляются."""
    W = _walls(((0, 0), (200, 0)), ((200, 0), (300, 100)), ((300, 100), (300, 300)), ((0, 0), (0, 300)), ((0, 300), (300, 300)))
    X, Y, _c, _i, sv = _vypryamit(W, {}, [None] * 5)
    assert Y is X and not sv
    X, Y, _c, _i, _sv = _vypryamit(W, {(300, 100): (0, 25)}, [None] * 5)
    j = _i[(1, 1)]
    assert np.allclose(Y[j], X[j])                               # сдвиг вдоль прямой стены 300 меняет только косую — её не трогаем
    X, Y, _c, _i, sv = _vypryamit(W, {(200, 0): (0, 25)}, [None] * 5, isklyuch=(0,))
    assert Y is X


def test_polotno_dveri_ne_stena():
    """на листе вместо w5 только наклонная (~9,5°) линия: стена без двери поворачивается за ней, стена с дверью (это полотно) — нет; выключатель выключает правило."""
    img = np.full(SHAPE, 255, np.uint8)
    for wid, a, b in WALLS:
        if wid == 'w5':
            a, b = (250, 0), (350, 600)
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, 10, cv2.LINE_AA)
    s_dverju = copy.deepcopy(_plan())
    s_dverju['levels'][0].setdefault('openings', []).append({'id': 'd1', 'wall': 'w5', 'type': 'door', 'offset': 200.0, 'width': 90.0})

    def ugol(plan, R):
        p2, _zh = PV.podgonka_vershin(plan, img, FIT, R)
        w = next(w for w in p2['levels'][0]['walls'] if w['id'] == 'w5')
        return float(np.degrees(np.arctan2(abs(w['to'][0] - w['from'][0]), abs(w['to'][1] - w['from'][1]))))
    R0 = dict(RP, pv_pryamye_ugly=False)
    porog = dict(R0, pv_dver_porog_grad=7.0)          # механизм проверяем на этой линии: порог опущен ниже её наклона
    assert ugol(_plan(), porog) >= 7.4
    assert ugol(s_dverju, porog) <= 3.0
    assert ugol(s_dverju, dict(porog, pv_dver_bez_naklona=False)) >= 7.4
    # V3/V1: с боевым порогом наклон меньше него настоящий (изогнутый снимок) — стена с дверью идёт за линией так же, как без двери
    assert RP['pv_dver_porog_grad'] > 9.5 and abs(ugol(s_dverju, R0) - ugol(_plan(), R0)) < 0.5


def test_vypryamlenie_ne_dvigaet_uzel_steny_cheloveka():
    """прямая a+b перекошена в середине, конец b — общий со стеной человека z: цепь выпрямляется по этому узлу, узел и z не двигаются."""
    wcm = [(np.array(p, float), np.array(q, float)) for p, q in (((0, 0), (0, 300)), ((0, 300), (0, 600)), ((0, 600), (300, 600)))]
    cent, idx = PV._uzly(wcm, 5.0)
    X = cent.copy()
    X[idx[(0, 1)]] = (40.0, 300.0)                         # середина прямой уехала вбок
    X[idx[(0, 0)]] = (30.0, 0.0)
    sv = {}
    RPz = dict(PV.load_rules(), _zapret={"z"})
    Y = PV._bez_perekosa(X, cent, idx, 3, len(cent), wcm, [None] * 3, set(), set(), set(), {2}, 1.0, ["a", "b", "z"], [], [], [12.0] * 3, RPz, sv)
    for e in (0, 1):
        assert np.allclose(Y[idx[(2, e)]], cent[idx[(2, e)]]), Y
    assert sv["perekos"][0]["vypryamleny"], sv
    assert all(abs(float(Y[idx[(i, e)]][0])) < 1.0 for i in (0, 1) for e in (0, 1)), Y   # прямая прошла через узел человека (x = 0)
