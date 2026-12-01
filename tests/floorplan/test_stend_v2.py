"""Стенд v2 подтяжки стен (T-20261201-stend-v2, план try-podtyazhka-sten-01 § 14.2–14.3): мерка и генерация на синтетике, без данных листов.
Граница Клоппера — Пирсона на известных значениях; порча/улучшение/охват; минус-контроль (ничего не трогать — ошибка = заданная, порча 0)
и плюс-контроль (истина — порча 0, улучшено 100 %) на каждом виде; воспроизводимость по сиду."""
import copy
import random
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi' / 'stend_v2'))
cv2 = pytest.importorskip('cv2')
import merka_v2 as MK  # noqa: E402
import stend_geom as G  # noqa: E402
import stend_porcha as SP  # noqa: E402
import stend_shagi as SH  # noqa: E402

R = SP.load_rules()
M = R['merka']


def _plan():
    """квартира 6×4 м: наружные 4 стены + перегородка, дверь и окно (единицы — м)."""
    W = [('n', [0, 0], [6, 0], 0.4), ('e', [6, 0], [6, 4], 0.4), ('s', [6, 4], [0, 4], 0.4), ('w', [0, 4], [0, 0], 0.4), ('p', [3, 0], [3, 4], 0.12),
         ('q', [3, 2], [6, 2], 0.12)]
    return {'units': 'm', 'levels': [{'walls': [{'id': i, 'from': a, 'to': b, 'kind': 'exterior' if t > 0.2 else 'partition', 'thickness': t} for i, a, b, t in W],
                                      'openings': [{'id': 'd1', 'wall': 'p', 'type': 'door', 'offset': 1.0, 'width': 0.9},
                                                   {'id': 'o1', 'wall': 'n', 'type': 'window', 'offset': 1.0, 'width': 1.2}]}]}


FIT = {'found': 'fit', 'scale_px_per_unit_cm': 1.2, 'shift_px': [60.0, 50.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False,
       'inliers_share_le_3px': 0.95, 'sheet_px': [840, 600]}


def _list(plan=None, fit=FIT):
    plan = plan or _plan()
    g = np.full((600, 840), 245, np.uint8)
    for w in plan['levels'][0]['walls']:
        A, B = G.v_px(fit, np.array([w['from'], w['to']], float) * 100.0)
        cv2.line(g, tuple(int(v) for v in A), tuple(int(v) for v in B), 30, max(2, int(w['thickness'] * 100 * fit['scale_px_per_unit_cm'])))
    return g


def _case(c, vid=0):
    return dict(c, id='t', vid=vid, osnova={'key': 't'})


def _merit(case, plan, fit, plan_po=None, fit_po=None):
    ist = MK.istina_px(case, _plan(), FIT)
    s = float(FIT['scale_px_per_unit_cm']) * (float(np.mean(case['karta']['k'])) if case['karta']['tip'] == 'umen' else 1.0)
    return MK.ocenit(case, ist, s, plan, fit, plan_po or plan, fit_po or fit, M)


# --- граница ---
def test_cp_izvestnye():
    assert MK.cp_verh(0, 149) == pytest.approx(0.0199, abs=2e-4)
    assert MK.cp_verh(0, 149) <= 0.02
    assert MK.cp_verh(0, 63) == pytest.approx(0.0464, abs=2e-4)
    assert MK.cp_verh(0, 148) > 0.02                                    # 148 мало для «≤ 2 %»
    assert MK.cp_verh(1, 63) == pytest.approx(0.0724, abs=3e-3)          # «1 из 63 = ~7 %» (§ 14.2)
    assert MK.nuzhno_sluchaev(0, 0.02) == 149
    assert 230 <= MK.nuzhno_sluchaev(1, 0.02) <= 240                     # «~235»
    assert 310 <= MK.nuzhno_sluchaev(2, 0.02) <= 320                     # «~315»
    assert MK.cp_verh(5, 5) == 1.0 and MK.cp_verh(0, 0) == 1.0


def test_svod_tri_chisla():
    rr = [{'porcha': False, 's_oshibkoj': 2, 'uluchsheno': 1, 'sten': 5, 'dvinuto': 2, 'prichiny': {}} for _ in range(149)]
    S = MK.svod(rr)
    assert S['porcha'] == 0 and S['granica_95'] <= 0.02 and S['dolya_uluchshennyh'] == 0.5 and S['ohvat'] == 0.4


# --- геометрия ---
def test_px_tuda_obratno():
    f = dict(FIT, rot_deg=7.0, rot_center_cm=[300.0, 200.0], flipy=True)
    P = np.array([[0.0, 0.0], [600.0, 400.0], [123.0, -45.0]])
    assert np.allclose(G.iz_px(f, G.v_px(f, P)), P)
    f2 = G.fit_po_tochkam(FIT, P, G.v_px(dict(FIT, rot_deg=3.0, rot_center_cm=[0.0, 0.0]), P))
    assert np.allclose(G.v_px(f2, P), G.v_px(dict(FIT, rot_deg=3.0, rot_center_cm=[0.0, 0.0]), P), atol=1e-6)


def test_izgib_obratim():
    gs = [[200.0, 150.0, 120.0, 8.0, -5.0], [500.0, 300.0, 200.0, -6.0, 4.0]]
    X = np.array([[100.0, 100.0], [420.0, 260.0]])
    Y = G.izgib_tochek(gs, X)
    dx, dy = G.pole(gs, Y[:, 0], Y[:, 1])
    assert np.allclose(Y - np.stack([dx, dy], 1), X, atol=1e-6)


# --- мерка: хороший молчит, плохой ловит ---
def test_merka_nichego_ne_trogat():
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT)
    assert not m['porcha'] and m['dvinuto'] == 0 and m['uluchsheno'] == 0


def test_merka_sdvig_s_istiny_porcha():
    p = _plan()
    p['levels'][0]['walls'][4]['from'] = [3.05, 0]
    p['levels'][0]['walls'][4]['to'] = [3.05, 4]                         # перегородку увели на 5 см с верного места
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)
    assert m['porcha'] and any('ось' in x for x in m['prichiny']['p'])
    assert m['dvinuto'] == 1 and m['steny']['p']['e_po'] == pytest.approx(5.0, abs=0.05)


def test_merka_pochti_ne_porcha():
    p = _plan()
    p['levels'][0]['walls'][4]['from'] = [3.019, 0]
    p['levels'][0]['walls'][4]['to'] = [3.019, 4]                        # 1,9 см: ось ≤ 3 см и Т-стык q ≤ 2 см — не порча
    assert not _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)['porcha']


def test_merka_ugol_dlinnaya_i_korotkaya():
    p = _plan()
    p['levels'][0]['walls'][0]['to'] = [6, 0.015]                        # 6 м стену повернули на 0,14° (стык 1,5 см) — не порча; на 1,5° — порча
    assert not _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)['porcha']
    p['levels'][0]['walls'][0]['to'] = [6, 0.0]
    p['levels'][0]['walls'][0]['from'] = [0, 0.0]
    import math
    ug = math.radians(1.5)
    c = np.array([3.0, 0.0])
    for key, x in (('from', -3.0), ('to', 3.0)):
        p['levels'][0]['walls'][0][key] = [float(c[0] + x * math.cos(ug)), float(c[1] + x * math.sin(ug))]
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)
    assert m['porcha'] and any('угол' in x for x in m['prichiny']['n'])


def test_merka_styk_i_proem_i_ubrana():
    p = _plan()
    p['levels'][0]['walls'][4]['to'] = [3, 3.9]                          # Т-стык перегородки с южной стеной разошёлся на 10 см
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)
    assert any('стык' in x for x in m['prichiny']['p']) and 's' in m['prichiny']
    p = _plan()
    p['levels'][0]['walls'][5]['from'] = [3, 2.5]                        # Т-стык q с телом p: конец уехал вдоль p на 50 см — стык цел
    p['levels'][0]['walls'][5]['to'] = [6, 2.5]
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)
    assert not any('стык' in x for x in m['prichiny'].get('p', []))
    p = _plan()
    p['levels'][0]['openings'][0]['offset'] = 3.5                        # дверь ушла за конец стены
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)
    assert any('проём' in x for x in m['prichiny']['p'])
    p = _plan()
    del p['levels'][0]['walls'][4]
    m = _merit(_case({'karta': {'tip': 'id'}}), _plan(), FIT, p, FIT)
    assert m['prichiny']['p'][0] == 'убрана'


def test_merka_uluchshena():
    p0 = _plan()
    p0['levels'][0]['walls'][4]['from'] = [3.2, 0]
    p0['levels'][0]['walls'][4]['to'] = [3.2, 4]                         # Клод ошибся на 20 см, шаг вернул на 1 см от истины
    p1 = copy.deepcopy(p0)
    p1['levels'][0]['walls'][4]['from'] = [3.01, 0]
    p1['levels'][0]['walls'][4]['to'] = [3.01, 4]
    m = _merit(_case({'karta': {'tip': 'id'}}), p0, FIT, p1, FIT)
    assert not m['porcha'] and m['uluchsheno'] == 1 and m['s_oshibkoj'] == 1


# --- генерация: минус- и плюс-контроль на каждом виде ---
@pytest.mark.parametrize('vid', [1, 2, 3, 4, 5])
def test_vidy_minus_i_plus_kontrol(vid):
    plan, g = _plan(), _list()
    col = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    rnd = random.Random(7 + vid)
    b = {'key': 't'}
    c = {1: lambda: SP.vid1(b, plan, FIT, g, rnd, R), 2: lambda: SP.vid2(b, plan, FIT, g, rnd, R, col), 3: lambda: SP.vid3(b, plan, FIT, g, rnd, R, col),
         4: lambda: SP.vid4(b, plan, FIT, g, rnd, R, col), 5: lambda: SP.vid5(b, plan, FIT, g, rnd, R, 0)}[vid]()
    case = _case(c, vid)
    pc = case.get('plan') or plan
    ist = MK.istina_px(case, plan, FIT)
    s = float(FIT['scale_px_per_unit_cm']) * (float(np.mean(case['karta']['k'])) if case['karta']['tip'] == 'umen' else 1.0)
    p2, f2, _ = SH.net()(case, pc, None, case['fit'], None, ist)
    m = MK.ocenit(case, ist, s, pc, case['fit'], p2, f2, M)
    assert not m['porcha'] and m['dvinuto'] == 0 and m['uluchsheno'] == 0      # минус-контроль
    if vid == 1:
        assert m['e_do_max'] >= 3.0                                             # заданная ошибка видна
    if vid == 4:
        assert m['e_do_max'] == pytest.approx(case['zadano']['amplituda_cm'], rel=0.35)
    if vid == 5:
        assert m['steny']['p' if case['zadano'].get('stena') == 'p' else case['zadano']['stena']]['e_do'] == pytest.approx(abs(case['zadano']['sdvig_cm']), abs=0.1)
    if vid in (2, 3):
        assert m['e_do_max'] < 1.0                                              # лист меняется, стены на месте
    p3, f3, _ = SH.ideal()(case, pc, None, case['fit'], None, ist)
    m = MK.ocenit(case, ist, s, pc, case['fit'], p3, f3, M)
    assert not m['porcha'] and m['uluchsheno'] == m['s_oshibkoj']              # плюс-контроль


def _plan_kosoj():
    """срезанный угол: косая стена k (4,0)→(6,2) 2,8 м; q упирается в её конец, r — Т-стыком в её тело (единицы — м)."""
    W = [('n', [0, 0], [4, 0], 0.4), ('k', [4, 0], [6, 2], 0.4), ('e', [6, 2], [6, 4], 0.4), ('s', [6, 4], [0, 4], 0.4), ('w', [0, 4], [0, 0], 0.4),
         ('q', [3, 2], [6, 2], 0.12), ('r', [5, 1], [5, 2], 0.12)]
    return {'units': 'm', 'levels': [{'walls': [{'id': i, 'from': a, 'to': b, 'thickness': t} for i, a, b, t in W], 'openings': []}]}


def test_vid5_ortogonalnyj_plan_ne_vrashchaem():
    """директор 01.12: поворот +13° — только листам с косой группой; прямоугольный план — всегда одна стена поперёк."""
    plan, g = _plan(), _list()
    assert SP.kosye_gruppy(plan, R['vid5'], M['styk_poisk_cm']) == []
    for nomer in range(4):
        c = SP.vid5({'key': 't'}, plan, FIT, g, random.Random(nomer), R, nomer)
        assert c['zadano']['tip'] == 'стена'


def test_vid5_kosaya_gruppa_stiki_cely():
    plan = _plan_kosoj()
    assert SP.kosye_gruppy(plan, R['vid5'], M['styk_poisk_cm']) == [['k']]
    fit = dict(FIT)
    c = SP.vid5({'key': 't'}, plan, fit, _list(plan, fit), random.Random(3), R, 0)
    assert c['zadano']['tip'] == 'группа' and c['zadano']['steny'] == ['k'] and abs(c['zadano']['povorot_deg']) == R['vid5']['gruppa_deg']
    S0, S1 = G.steny_cm(plan), G.steny_cm(c['plan'])
    a, b = S1['k']
    ug = np.degrees(np.arctan2(*(b - a)[::-1])) - 45.0
    assert abs(ug) == pytest.approx(R['vid5']['gruppa_deg'], abs=0.5)                  # косая повёрнута на 13°
    for (x, jx), (y, jy) in MK._styki(plan, M['styk_poisk_cm']):                       # все стыки плана целы
        assert MK._styk_d(S1, x, jx, y, jy) <= M['styk_poisk_cm'] + 1e-6
    assert all(np.allclose(S0[i], S1[i]) for i in ('w', 's'))                            # дальние стены не тронуты
    case = _case(c, 5)
    ist = MK.istina_px(case, plan, fit)
    p2, f2, _ = SH.net()(case, c['plan'], None, fit, None, ist)
    m = MK.ocenit(case, ist, fit['scale_px_per_unit_cm'], c['plan'], fit, p2, f2, M)
    assert not m['porcha'] and m['steny']['k']['e_do'] > 10                              # минус-контроль, ошибка видна
    p3, f3, _ = SH.ideal()(case, c['plan'], None, fit, None, ist)
    m = MK.ocenit(case, ist, fit['scale_px_per_unit_cm'], c['plan'], fit, p3, f3, M)
    assert not m['porcha'] and m['uluchsheno'] == m['s_oshibkoj'] >= 1                 # плюс-контроль


def test_vid3_obmanki_narisovany_i_vosproizvodimy():
    plan, g = _plan(), _list()
    col = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    a = SP.vid3({'key': 't'}, plan, FIT, g, random.Random(11), R, col)
    b = SP.vid3({'key': 't'}, plan, FIT, g, random.Random(11), R, col)
    assert a['zadano'] == b['zadano'] and np.array_equal(a['img'], b['img'])
    assert {o['vid'] for o in a['zadano']['obmanki']} >= {'цепочка', 'мебель'}
    d = np.abs(a['img'].astype(int) - col.astype(int)).sum(2)
    assert (d > 100).sum() > 200                                                # обманки в полный тон, не бледные
    assert int(a['img'][d > 100].min()) <= int(np.percentile(g, 1)) + 5


def test_osnova_skhlopnutaya_ne_goditsya():
    plan, g = _plan(), _list()
    assert SP.godnost(plan, FIT, g, R) is None
    assert 'схлопнутая' in SP.godnost(plan, dict(FIT, scale_px_per_unit_cm=0.02), g, R)
    assert SP.godnost(plan, dict(FIT, inliers_share_le_3px=0.5), g, R).startswith('доля')
    assert SP.godnost(plan, dict(FIT, flipy=True), g, R) == 'привязка с зеркалом'
