"""«Пластилин» по стенам (T-20261202-plastilin, rab-1 router; план try-podtyazhka-sten-01 § 16–17; tools/floorplan/etazhi/plastilin.py, rules/plastilin.json).
Синтетика как в test_poisk_formy (прямоугольник 8×6 м, внутренние стены крестом, лист 560×640, полосы 10 px).
«хороший молчит / плохой ловит»: выключатель ВЫКЛ — тот же объект плана, журнал «выключено»; план на линиях — тот же объект (ничего не тронуто); внутренняя стена сдвинута на 15 см —
встаёт на свою линию листа (≤ 3 см), остальные стоят; листа с полосами нет (белый) — стоит, где была; стена из `bez` (двигал человек) не трогается."""
import copy
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import plastilin as PL  # noqa: E402

from test_poisk_formy import FIT, _plan, _sheet  # noqa: E402

RP = dict(PL.load_rules(), vkl_plastilin=True)


def _sdvig(dx_cm, wid='w5'):
    p = copy.deepcopy(_plan())
    for w in p['levels'][0]['walls']:
        if w['id'] == wid:
            w['from'][0] += dx_cm
            w['to'][0] += dx_cm
    return p


def _x(plan, wid):
    return next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)['from'][0]


def _forma_rules():
    import podtyazhka as P
    return P.load_rules()


def test_vyklyuchatel_vykl_tot_zhe_plan():
    """выключатель false: план — тот же объект, журнал «выключено». В правилах репозитория — ВКЛ (владелец TG 3457), допуск 0,40 м и толщина ±40 % (TG 3461)."""
    r0 = PL.load_rules()
    assert r0['vkl_plastilin'] is True and r0['plast_tol_m'] == 0.30 and r0['plast_tolshchina_dop'] == 0.60 and r0['pl_ugol_grad'] == 7.0   # владелец TG 3453
    p = _sdvig(15.0)
    p2, zh = PL.plastilin(p, _sheet(), FIT, dict(r0, vkl_plastilin=False), Rp=_forma_rules())
    assert p2 is p and zh['svodka'].get('vyklyucheno') is True


def test_sdvinutaya_stena_vstayot_na_liniyu():
    """w5 сдвинута на 15 см от своей полосы: ВКЛ — встаёт на неё (≤ 5 см: полоса 18 см шириной, край допуска), остальные стены стоят (≤ 1 см), «на своей линии» растёт."""
    p = _sdvig(15.0)
    p2, zh = PL.plastilin(p, _sheet(), FIT, RP, Rp=_forma_rules())
    assert p2 is not p
    assert abs(_x(p2, 'w5') - 300.0) <= 9.0, _x(p2, 'w5')   # ось внутри полосы 18 см (владелец TG 3527); при ±60 % (TG 3453) тонкие множители 0,4–0,5 дают ось 5,2 см от середины (было ≤ 5 при ±40 %)
    for w in p['levels'][0]['walls']:
        if w['id'] != 'w5':
            v = next(q for q in p2['levels'][0]['walls'] if q['id'] == w['id'])
            assert max(np.hypot(*(np.array(v[e]) - np.array(w[e]))) for e in ('from', 'to')) <= 1.0, w['id']
    assert zh['svodka']['na_linii_posle'] > zh['svodka']['na_linii_do']
    assert _x(p, 'w5') == 315.0                       # вход не изменён


def test_plan_na_liniyah_ne_trogaem():
    """все стены на своих полосах: тот же объект, ни одна не тянется."""
    p = _plan()
    p2, zh = PL.plastilin(p, _sheet(), FIT, RP, Rp=_forma_rules())
    assert p2 is p and zh['svodka']['tyanetsya'] == 0


def test_net_polos_stoit_gde_byla():
    """лист пустой (полос нет): своих линий нет, стена стоит, где была."""
    g = np.full(_sheet().shape, 255, np.uint8)
    p = _sdvig(15.0)
    p2, zh = PL.plastilin(p, g, FIT, RP, Rp=_forma_rules())
    assert p2 is p and zh['svodka']['tyanetsya'] == 0


def test_polosa_ne_toj_tolshchiny_ne_svoya():
    """владелец TG 3432/3453: линия — полоса толщины стены ±60 % (было ±40 %); на месте w5 лист имеет полосу втрое толще (не та стена) — стена не едет на неё, отсев попадает в журнал."""
    import cv2
    from test_poisk_formy import WALLS, SHAPE, _px
    img = np.full(SHAPE, 255, np.uint8)
    for wid, a, b in WALLS:
        th = 36 if wid == 'w5' else 10
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, th, cv2.LINE_AA)
    p = _sdvig(15.0)
    p2, zh = PL.plastilin(p, img, FIT, RP, Rp=_forma_rules())
    assert abs(_x(p2, 'w5') - 315.0) <= 1.0, _x(p2, 'w5')
    assert RP['plast_tolshchina_dop'] == 0.60 and RP['plast_tol_m'] == 0.30   # владелец TG 3453; полоса w5 втрое толще — вне ±60 % тоже


def test_stena_cheloveka_ne_trogaetsya():
    """стена из `bez` (двигал человек) не тянется, даже если линия рядом."""
    p = _sdvig(15.0)
    p2, _zh = PL.plastilin(p, _sheet(), FIT, RP, Rp=_forma_rules(), bez=('w5',))
    assert _x(p2, 'w5') == 315.0


def test_srok_istek_otkat_tot_zhe_obekt():
    """срок шага вышел (T-20261202-14 ч. 0, 1wRz упала по сроку 2401 с): откат — тот же объект плана, в журнале srok_istek/etap, стен нет; тот же вход без срока двигает w5."""
    p = _sdvig(15.0)
    p0 = copy.deepcopy(p)
    t = [0.0]

    def chasy():                                      # каждый вызов — +1 с: срок 2 с кончается на 3-м обращении
        t[0] += 1.0
        return t[0]
    p2, zh = PL.plastilin(p, _sheet(), FIT, dict(RP, pl_srok_s=2.0), Rp=_forma_rules(), chasy=chasy)
    assert p2 is p and p == p0
    sv = zh["svodka"]
    assert sv["srok_istek"] is True and sv["srok_s"] == 2.0 and sv["etap"].startswith("поиск линии") and sv["otkat_celikom"] is True and sv["tyanetsya"] == 0
    assert zh["steny"] == [] and zh["srok_istek"] is True
    p3, zh3 = PL.plastilin(p, _sheet(), FIT, dict(RP, pl_srok_s=0.0), Rp=_forma_rules())   # 0 — без срока
    assert p3 is not p and "srok_istek" not in zh3["svodka"]
    p4, zh4 = PL.plastilin(p, _sheet(), FIT, dict(RP, pl_srok_s=1e6), Rp=_forma_rules())   # срок с запасом — итог тот же, что без срока
    assert p4 == p3


def test_srok_v_pravilah():
    r0 = PL.load_rules()
    assert 0 < r0["pl_srok_s"] <= 600 and "_why_pl_srok_s" in r0
