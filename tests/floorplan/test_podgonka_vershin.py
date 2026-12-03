"""Подгонка общих вершин (T-20261202-14c; план try-podtyazhka-sten-01 § 16–17, § 21; tools/floorplan/etazhi/podgonka_vershin.py, rules/podgonka_vershin.json).
Синтетика как в test_plastilin (прямоугольник 8×6 м, внутренние стены крестом, лист 560×640, полосы 10 px).
«хороший молчит / плохой ловит»: выключатель ВЫКЛ — тот же объект; план на линиях — тот же объект; сдвинутая на 15 см стена встаёт на линию, остальные стоят;
стена, на листе наклонённая на ~9,5° (больше прежнего предела 7°), с подтверждением вдоль полосы поворачивается; пустой лист и стена из `bez` — стоят;
общая вершина тянет за собой все свои стены; проверки ловят пересечение и схлопнутую стену; срок шага вышел — откат тем же объектом."""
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


def _sdvig(dx_cm, wid='w5'):
    p = copy.deepcopy(_plan())
    for w in p['levels'][0]['walls']:
        if w['id'] == wid:
            w['from'][0] += dx_cm
            w['to'][0] += dx_cm
    return p


def _w(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)


def test_pravila_vykl_i_obyasneny():
    """в репозитории шаг ВЫКЛ (включает директор после приёмки), каждое число с пояснением; ВЫКЛ — тот же объект плана, журнал «выключено»."""
    r0 = PV.load_rules()
    assert r0['vkl_podgonka'] is False and '_why_vkl_podgonka' in r0
    assert r0['pv_ugol_grad'] > r0['pv_ugol_podtv_grad'] == 7.0
    p = _sdvig(15.0)
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, r0)
    assert p2 is p and zh['svodka'].get('vyklyucheno') is True


def test_plan_na_liniyah_ne_trogaem():
    """все стены на своих полосах: тот же объект, ничего не сдвинуто."""
    p = _plan()
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert p2 is p and zh['svodka']['stala'] == 0


def test_sdvinutaya_stena_vstayot_na_liniyu():
    """w5 сдвинута на 15 см: встаёт на свою линию (ось внутри полосы 18 см), остальные стоят (≤ 1 см), вход не изменён."""
    p = _sdvig(15.0)
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    assert p2 is not p
    for e in ('from', 'to'):
        assert abs(_w(p2, 'w5')[e][0] - 300.0) <= 9.0, _w(p2, 'w5')[e]
    for w in p['levels'][0]['walls']:
        if w['id'] != 'w5':
            v = _w(p2, w['id'])
            assert max(np.hypot(*(np.array(v[e]) - np.array(w[e]))) for e in ('from', 'to')) <= 1.0, w['id']
    assert _w(p, 'w5')['from'][0] == 315.0
    assert zh['svodka']['stala'] >= 1 and any(q['id'] == 'w5' and q['status'] == 'stala' for q in zh['steny'])


def test_naklon_bolshe_7_s_podtverzhdeniem_povorachivaetsya():
    """лист: w5 наклонена на ~9,5° (концы ±50 см) — больше прежнего предела 7° пластилина; вдоль полосы подтверждено (чернила по всей длине) — стена поворачивается больше 7°."""
    img = np.full(SHAPE, 255, np.uint8)
    for wid, a, b in WALLS:
        if wid == 'w5':
            a, b = (250, 0), (350, 600)
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, 10, cv2.LINE_AA)
    p = _plan()
    RP0 = dict(RP, pv_pryamye_ugly=False)                         # механизм подтверждённого нового направления — при выключенном правиле «прямые углы жёстко» (T-14e: там одна косая стена выпрямляется)
    p2, zh = PV.podgonka_vershin(p, img, FIT, RP0)
    w = _w(p2, 'w5')
    ang = np.degrees(np.arctan2(abs(w['to'][0] - w['from'][0]), abs(w['to'][1] - w['from'][1])))
    assert ang >= 7.4, (ang, w)                                   # больше предела 7° (точный угол полосы 9,5°: полоса 10 px — цена плоская у края)
    q = next(x for x in zh['steny'] if x['id'] == 'w5')
    assert q['novoe_napravlenie'] is True and abs(q['povorot_grad']) >= 7.4
    sm = RP0.copy()
    sm['pv_ugol_grad'] = 7.0                                     # лимит 7° — не поворачивается (прежнее поведение)
    p3, _ = PV.podgonka_vershin(p, img, FIT, sm)
    w3 = _w(p3, 'w5')
    assert np.degrees(np.arctan2(abs(w3['to'][0] - w3['from'][0]), abs(w3['to'][1] - w3['from'][1]))) <= 7.1


def test_net_polos_i_stena_cheloveka_stoyat():
    """лист пустой — стоит; стена из `bez` (двигал человек) не тянется, даже если линия рядом."""
    g = np.full(_sheet().shape, 255, np.uint8)
    p = _sdvig(15.0)
    p2, _zh = PV.podgonka_vershin(p, g, FIT, RP)
    assert p2 is p
    p3, _zh = PV.podgonka_vershin(p, _sheet(), FIT, RP, bez=('w5',))
    assert _w(p3, 'w5')['from'][0] == 315.0


def test_obschaya_vershina_tyanet_obe_steny():
    """угол w1–w2 (800,0) — одна вершина двух стен: w1 и w2 сдвинуты вместе на 15 см по x/y (угол уехал с листа); после подгонки обе встают на свои линии, угол общий (концы стен совпадают)."""
    p = copy.deepcopy(_plan())
    _w(p, 'w1')['to'] = [815.0, 0.0]
    _w(p, 'w2')['from'] = [815.0, 0.0]
    p2, _zh = PV.podgonka_vershin(p, _sheet(), FIT, RP)
    a, b = _w(p2, 'w1')['to'], _w(p2, 'w2')['from']
    assert a == b, (a, b)
    assert abs(a[0] - 800.0) <= 9.0, a


def test_proverki_lovyat_peresechenie_i_shodku():
    """проверки после решения: узел, утащенный за чужую стену, — пересечение, виновные названы; схлопнутая стена — виновная; нетронутое — чисто."""
    wcm = [(np.array(a, float), np.array(b, float)) for _i, a, b in WALLS]
    cent, idx = PV._uzly(wcm, 4.0)
    warp = (lambda P: np.asarray(P, float))
    cul, why = PV._proverki(wcm, cent.copy(), idx, len(wcm), [], [], cent, RP, warp)
    assert cul == [] and why is None
    X = cent.copy()
    X[idx[(4, 1)]] = [900.0, 300.0]                              # нижний конец w5 утащен за правую наружную стену w2 (x=800)
    cul, why = PV._proverki(wcm, X, idx, len(wcm), [], [], cent, RP, warp)
    assert 4 in cul and 1 in cul and 'пересекаются' in why, (cul, why)
    X1 = cent.copy()
    X1[idx[(5, 0)]] += [0.0, 1.0]                                # Т-стык без общего узла: конец w6 на w4 сдвинут на 1 см — касание, не пересечение
    assert PV._proverki(wcm, X1, idx, len(wcm), [], [], cent, RP, warp)[0] == []
    X2 = cent.copy()
    X2[idx[(4, 1)]] = X2[idx[(4, 0)]] + [0.0, 20.0]             # w5 с 600 см до 20 см
    cul2, why2 = PV._proverki(wcm, X2, idx, len(wcm), [], [], cent, RP, warp)
    assert 4 in cul2 and 'схлопнута' in why2


def test_srok_istek_otkat_tot_zhe_obekt():
    """срок шага вышел: откат — тот же объект, в журнале srok_istek/etap; тот же вход без срока двигает w5."""
    p = _sdvig(15.0)
    p0 = copy.deepcopy(p)
    t = [0.0]

    def chasy():                                      # каждый вызов +1 с: срок 2 с кончается на 3-м обращении
        t[0] += 1.0
        return t[0]
    p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, dict(RP, pv_srok_s=2.0), chasy=chasy)
    assert p2 is p and p == p0
    sv = zh['svodka']
    assert sv['srok_istek'] is True and sv['srok_s'] == 2.0 and sv['otkat_celikom'] is True and zh['steny'] == []
    p3, zh3 = PV.podgonka_vershin(p, _sheet(), FIT, dict(RP, pv_srok_s=0.0))
    assert p3 is not p and 'srok_istek' not in zh3['svodka']


def test_stena_cheloveka_i_eyo_vershiny_na_meste_do_millimetra():
    """w5 двигал человек (на 15 см от линии листа), рядом сдвинутая w1/w2: соседи подгоняются, w5 и общие с ней вершины стоят точно."""
    p = _sdvig(15.0)
    _w(p, 'w1')['to'] = [815.0, 0.0]
    _w(p, 'w2')['from'] = [815.0, 0.0]
    p2, _zh = PV.podgonka_vershin(p, _sheet(), FIT, RP, bez=('w5',))
    assert p2 is not p
    for e in ('from', 'to'):
        assert np.allclose(_w(p2, 'w5')[e], _w(p, 'w5')[e], atol=1e-3), _w(p2, 'w5')
    konec = [tuple(_w(p, 'w5')[e]) for e in ('from', 'to')]
    for w in p['levels'][0]['walls']:
        for e in ('from', 'to'):
            if tuple(w[e]) in konec:
                assert np.allclose(_w(p2, w['id'])[e], w[e], atol=1e-3), (w['id'], e)


def test_vse_uzly_zakrepleny_reshat_nechego_i_ne_padaet():
    """T-20261203-14x: на выправленном листе одного объявления все узлы оказались закреплены — решатель падал на произведении матриц; план должен остаться как был."""
    plan = _plan()
    R = dict(PV.load_rules(), vkl_podgonka=True)
    vse = {w['id'] for w in plan['levels'][0]['walls']}
    p2, _zh = PV.podgonka_vershin(plan, _sheet(), FIT, R, bez=vse)
    assert [(w['from'], w['to']) for w in p2['levels'][0]['walls']] == [(w['from'], w['to']) for w in plan['levels'][0]['walls']]
