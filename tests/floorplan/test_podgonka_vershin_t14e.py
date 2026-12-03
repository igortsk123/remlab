"""Четыре общих правила подгонки вершин (T-20261203-14e; совет 148; tools/floorplan/etazhi/podgonka_vershin.py). Синтетика как в test_poisk_formy (прямоугольник 8×6 м, лист 560×640, 0,55 px/см).
Каждое правило — парой «лечит / не портит»:
 1. профиль поперёк стены: полая стена (две линии на расстоянии 22 px — вне ±60 % от вектора) встаёт на середину; соседняя перегородка (на листе её нет) чужую пару не берёт (исключающее назначение);
 2. прямые углы жёстко: одна наклонённая на листе стена выпрямлена (не портим прямой угол); настоящая косая — две соседние уверенные стены с углом ≠ 90° — остаётся; сторож комнаты откатывает ложный перекос;
 3. разрыв листа = проём: проём вектора едет к разрыву (у раздвижной двери дуги нет — всё равно; с дугой — тоже); совпавший проём и проём дальше допуска не трогаются;
 4. старт: итог А принят (≥ 50 % длины стен «на линии» и не противоречит chamfer) — старт с него, стены «на линии» у А стоят; не принят — от chamfer или обычный путь (лёгкого режима нет);
 5. допуск по стене (149 § 1): соперница рядом — допуск уже, стена не прыгает на неоднозначную полосу; узкий второй проход откаченных групп."""
import copy
import math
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


def _line(img, a, b, th=10):
    cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, th, cv2.LINE_AA)


def _sdvig(plan, wid, dx):
    p = copy.deepcopy(plan)
    for e in ('from', 'to'):
        _w(p, wid)[e][0] += dx
    return p


def _dx(p2, p, wid):
    v, w = _w(p2, wid), _w(p, wid)
    return max(float(np.hypot(*(np.array(v[e]) - np.array(w[e])))) for e in ('from', 'to'))


def _polyj_list(bez=()):
    """все стены — полые: две линии 2 px на расстоянии 22 px (≈ 40 см; у вектора 15 см = 8 px: за пределом ±60 %)."""
    img = np.full(SHAPE, 255, np.uint8)
    h = 20.0                                                    # половина расстояния, см
    for wid, a, b in WALLS:
        if wid in bez:
            continue
        a, b = np.array(a, float), np.array(b, float)
        u = (b - a) / np.hypot(*(b - a))
        n = np.array([-u[1], u[0]])
        for sg in (-1, 1):
            _line(img, a + n * h * sg - u * h, b + n * h * sg + u * h, 2)
    return img


# ---------------------------------------------------------------- правило 1: полые стены, исключающее назначение

def test_polaya_stena_vstayot_na_seredinu_pary_a_bez_pravila_stoit():
    """лечит: на листе все стены полые (22 px между линиями — вне ±60 % от вектора); w5 сдвинута на 15 см: с правилом встаёт на середину пары, выключатель — на середину не встаёт."""
    p = _sdvig(_plan(), 'w5', 15.0)
    img = _polyj_list()
    p2, zh = PV.podgonka_vershin(p, img, FIT, RP)
    assert abs(_w(p2, 'w5')['from'][0] - 300.0) <= 3.0 and abs(_w(p2, 'w5')['to'][0] - 300.0) <= 3.0, _w(p2, 'w5')
    q = next(x for x in zh['steny'] if x['id'] == 'w5')
    assert q['polaya_polosa'] is True and zh['svodka']['vid_lista'] == 'polaya', (q, zh['svodka'].get('vid_lista'))
    p3, _zh = PV.podgonka_vershin(p, img, FIT, dict(RP, pv_profil=False))
    assert abs(_w(p3, 'w5')['from'][0] - 300.0) >= 5.0, _w(p3, 'w5')              # без правила — не на середину пары (берёт одну из двух линий / стоит)


def test_peregorodka_bez_linii_ne_beryot_chuzhuyu_paru():
    """не портит: перегородка w7 (x = 350, на листе её нет) в 50 см от полой w5: пары w5 она не берёт (исключающее назначение) — стоит; без правила — уезжает на чужую пару."""
    p = copy.deepcopy(_plan())
    p['levels'][0]['walls'].append({'id': 'w7', 'from': [350, 250], 'to': [350, 600], 'kind': 'interior', 'thickness': 15.0})
    img = _polyj_list()
    p2, zh = PV.podgonka_vershin(p, img, FIT, RP)
    assert _dx(p2, p, 'w7') <= 1.0 and _dx(p2, p, 'w5') <= 1.5, (_w(p2, 'w7'), _w(p2, 'w5'))
    assert next(x for x in zh['steny'] if x['id'] == 'w7')['polosa_zanyata'] is True
    p3, _zh = PV.podgonka_vershin(p, img, FIT, dict(RP, pv_isklyuchayushchee=False))
    assert _dx(p3, p, 'w7') >= 20.0, _w(p3, 'w7')


# ---------------------------------------------------------------- правило 2: прямые углы жёстко

def _naklon_list(wid, a_px_cm, b_px_cm):
    img = np.full(SHAPE, 255, np.uint8)
    for i, a, b in WALLS:
        if i == wid:
            a, b = a_px_cm, b_px_cm
        _line(img, a, b)
    return img


def _ang(w):
    return math.degrees(math.atan2(abs(w['to'][0] - w['from'][0]), abs(w['to'][1] - w['from'][1])))


def test_odna_naklonnaya_stena_vypryamlyaetsya():
    """прямой угол держится: лист показывает w5 наклонённой на 5° (одна стена, пары нет) — при пороге выпрямления 2° стена встаёт вертикально (≤ 1,5°), без правила — повторяет лист (≥ 3,5°);
    штатный порог 8° (выпрямляем только наклон полосы больше 8° от нужного: на Воронеже при меньшем портится zcxF) — отдельно проверен замером, не этим тестом."""
    img = _naklon_list('w5', (274, 0), (326, 600))
    p = _plan()
    p2, zh = PV.podgonka_vershin(p, img, FIT, dict(RP, pv_ugly_porog_grad=2.0))
    assert _ang(_w(p2, 'w5')) <= 1.5, _w(p2, 'w5')
    assert next(x for x in zh['steny'] if x['id'] == 'w5')['vypryamlena'] is True
    p3, _zh = PV.podgonka_vershin(p, img, FIT, dict(RP, pv_pryamye_ugly=False))
    assert _ang(_w(p3, 'w5')) >= 3.5, _w(p3, 'w5')


def test_nastoyashchaya_kosaya_dve_uverennye_steny_ostayotsya():
    """лечит/не мешает: w2 на листе наклонена на 9,5° (концы ±50 см), w1 прямая — две соседние уверенные стены, угол между ними по листу ≠ 90°: исключение, w2 остаётся косой (≥ 7°); комнат в плане нет."""
    img = _naklon_list('w2', (850, 0), (750, 600))
    p = _plan()
    p2, zh = PV.podgonka_vershin(p, img, FIT, RP)
    w = _w(p2, 'w2')
    assert math.degrees(math.atan2(abs(w['to'][0] - w['from'][0]), abs(w['to'][1] - w['from'][1]))) >= 7.0, w
    assert set(zh['svodka']['isklyucheniya']) >= {'w1', 'w2'}, zh['svodka']['isklyucheniya']


def _plan_komnaty():
    p = copy.deepcopy(_plan())
    p['levels'][0]['rooms'] = [{'id': 'r1', 'name': 'a', 'polygon': [[0, 0], [800, 0], [800, 600], [0, 600]]}]
    return p


def test_storozh_komnaty_parallelnost_i_affinnaya_karta():
    """сторож комнаты (149 § 2; _storozh_komnaty): перекос одного угла (трапеция; противоположные стены разошлись на 9,5°, остаток аффинной карты ≫ 0,5 толщины) и перекос Г-образной комнаты — ловятся;
    жёсткий поворот, сдвиг стены параллельно, сдвиг-параллелограмм (перспектива/изгиб почти аффинны) и мелкий сдвиг (4 см) — проходят."""
    t = 20.0
    R_ = dict(RP, pv_komn_par_grad=4.0, pv_komn_ost_t=0.5)                              # числа совета 149; штатные (12° и 1,6 t) — по замеру Воронежа, ниже
    P0 = np.array([[0, 0], [800, 0], [800, 600], [0, 600]], float)
    P1 = P0.copy()
    P1[2] = [900, 600]
    razh, ost, dop = PV._storozh_komnaty(P0, P1, t, R_)
    assert razh > R_['pv_komn_par_grad'] and ost > dop, (razh, ost, dop)
    c, s_ = math.cos(math.radians(20)), math.sin(math.radians(20))
    razh, ost, dop = PV._storozh_komnaty(P0, P0 @ np.array([[c, -s_], [s_, c]]).T, t, R_)
    assert razh < 0.01 and ost < 0.01
    P2 = P0.copy()
    P2[1:3, 0] = 815.0                                                                  # правая стена на 15 см вправо, параллельно
    razh, ost, dop = PV._storozh_komnaty(P0, P2, t, R_)
    assert razh < 0.01 and ost < 0.01
    P3 = P0 + np.stack([0.15 * P0[:, 1], np.zeros(4)], 1)                               # сдвиг-параллелограмм: аффинная карта точна
    razh, ost, dop = PV._storozh_komnaty(P0, P3, t, R_)
    assert razh < 0.01 and ost < 0.01
    L0 = np.array([[0, 0], [800, 0], [800, 300], [400, 300], [400, 600], [0, 600]], float)
    L1 = L0.copy()
    L1[2] = [900, 300]                                                                  # перекос одного угла Г-образной комнаты
    razh, ost, dop = PV._storozh_komnaty(L0, L1, t, R_)
    assert razh > R_['pv_komn_par_grad'] or ost > dop, (razh, ost, dop)
    L2 = L0.copy()
    L2[2] = [804, 300]
    razh, ost, dop = PV._storozh_komnaty(L0, L2, t, R_)
    assert razh <= R_['pv_komn_par_grad'] and ost <= dop, (razh, ost, dop)              # мелкий сдвиг одного угла — в допуске
    razh, ost, dop = PV._storozh_komnaty(P0, P1, 40.0, RP)                              # штатные пороги: лист с перспективой (расхождение 9,5°, остаток ≈ 1 t, как 9ta Воронежа) проходит
    assert razh <= RP['pv_komn_par_grad'] and ost <= dop, (razh, ost, dop)
    P4 = P0.copy()
    P4[2] = [1050, 600]                                                                 # правый нижний угол ушёл на 2,5 м: перекос 22° — ловится и штатным
    razh, ost, dop = PV._storozh_komnaty(P0, P4, 40.0, RP)
    assert razh > RP['pv_komn_par_grad'], (razh, ost, dop)
    p4 = _sdvig(_plan_komnaty(), 'w5', 15.0)
    p5, _zh = PV.podgonka_vershin(p4, _sheet(), FIT, RP)
    assert abs(_w(p5, 'w5')['from'][0] - 300.0) <= 9.0 and _w(p5, 'w5')['from'][0] != 315.0


# ---------------------------------------------------------------- правило 3: разрыв листа = проём

def _plan_proem(off, wd=90.0):
    p = copy.deepcopy(_plan())
    p['levels'][0]['openings'] = [{'id': 'o1', 'wall': 'w1', 'type': 'door', 'offset': off, 'width': wd}]
    return p


def _list_razryv(g0, g1, duga=False):
    """лист: w1 с разрывом (g0…g1 см); остальные стены целы; duga — нарисована дуга двери (четверть окружности) в разрыве."""
    img = np.full(SHAPE, 255, np.uint8)
    for wid, a, b in WALLS:
        if wid == 'w1':
            _line(img, (0, 0), (g0, 0))
            _line(img, (g1, 0), (800, 0))
        else:
            _line(img, a, b)
    if duga:
        c = _px((g0, 0))
        r = (g1 - g0) * 0.55
        cv2.ellipse(img, (int(round(c[0])), int(round(c[1]))), (int(r), int(r)), 0, 0, 90, 0, 1, cv2.LINE_AA)
    return img


def test_proyom_vektora_edet_k_razryvu_listu_s_dugoj_i_bez():
    """лечит: проём вектора на w1 (смещение 350, ширина 90), на листе разрыв 400…490 (сдвиг центра 50 см ≤ ширины двери): проём едет к разрыву (≈ 400 ± 6 см) — у раздвижной двери без дуги и с дугой одинаково."""
    for duga in (False, True):
        p2, zh = PV.podgonka_vershin(_plan_proem(350.0), _list_razryv(400, 490, duga), FIT, RP)
        o = p2['levels'][0]['openings'][0]
        assert abs(float(o['offset']) - 400.0) <= 6.0, (duga, o)
        assert zh['svodka']['proemy_sdvinuto'] == 1, zh['svodka']


def test_sovpavshij_proyom_i_proyom_dalshe_dopuska_ne_trogayutsya():
    """не портит: проём уже на разрыве — стоит (≤ 1 см); разрыв дальше допуска (сдвиг центров 500 см > max(ширина, 90)) — проём остаётся, стена на месте (откат группы); выключатель — проём не едет."""
    p2, zh = PV.podgonka_vershin(_plan_proem(400.0), _list_razryv(400, 490), FIT, RP)
    assert abs(float(p2['levels'][0]['openings'][0]['offset']) - 400.0) <= 1.0 and zh['svodka'].get('proemy_sdvinuto', 0) == 0
    p3, zh3 = PV.podgonka_vershin(_plan_proem(100.0), _list_razryv(600, 690), FIT, RP)
    assert abs(float(p3['levels'][0]['openings'][0]['offset']) - 100.0) <= 1.0 and _dx(p3, _plan(), 'w1') <= 1.5
    p4, _zh = PV.podgonka_vershin(_plan_proem(350.0), _list_razryv(400, 490), FIT, dict(RP, pv_razryv=False))
    assert abs(float(p4['levels'][0]['openings'][0]['offset']) - 350.0) <= 1.0


# ---------------------------------------------------------------- правило 4: старт

def test_start_ot_a_ne_teryaet_steny_na_linii_a():
    """старт от А: А принят (похожесть 85) — работаем с планом А, а не со входным (вход w5 на 45 см мимо); стены «на линии» у А стоят (≤ 1 см), w5 А (на 15 см) встаёт на линию."""
    plan_a = _sdvig(_plan(), 'w5', 15.0)
    vhod = _sdvig(_plan(), 'w5', 45.0)
    p2, zh = PV.podgonka_vershin(vhod, _sheet(), FIT, RP, start={'plan_a': plan_a, 'najdena': False})
    assert zh['svodka']['start']['rezhim'] == 'ot_a' and zh['svodka'].get('zakrepleno_a', 0) >= 4, zh['svodka']
    for wid in ('w1', 'w2', 'w3', 'w4', 'w6'):
        assert _dx(p2, plan_a, wid) <= 1.0, wid
    assert abs(_w(p2, 'w5')['from'][0] - 300.0) <= 9.0


def _sdvig_vse(plan, dx, dy=0.0):
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        for e in ('from', 'to'):
            w[e][0] += dx
            w[e][1] += dy
    return p


def test_a_prinyat_po_dline_na_linii_i_protivorechie_chamfer():
    """«А принят» (149 § 3): ≥ 50 % ДЛИНЫ стен А «на линии» И А не противоречит уверенному chamfer (центры < 0,5 м). Лечит: А почти весь на линии → старт от А. Не портит: А весь сдвинут на 40 см по обеим осям
    (на линии почти 0 %) → не принят: найдена квартира — от chamfer, не найдена — обычный путь; А на линии, но уехал от chamfer на 60 см → не принят (от chamfer); готовая доля из start уважается."""
    p = _plan()
    _p2, zh = PV.podgonka_vershin(p, _sheet(), FIT, RP, start={'plan_a': _sdvig(p, 'w5', 15.0), 'najdena': True})
    st = zh['svodka']['start']
    assert st['rezhim'] == 'ot_a' and st['dolya_dlina_a'] >= 0.5, st
    _p3, zh3 = PV.podgonka_vershin(p, _sheet(), FIT, RP, start={'plan_a': _sdvig_vse(p, 40.0, 40.0), 'najdena': True})
    assert zh3['svodka']['start']['rezhim'] == 'ot_chamfer' and zh3['svodka']['start']['dolya_dlina_a'] < 0.5, zh3['svodka']['start']
    _p4, zh4 = PV.podgonka_vershin(p, _sheet(), FIT, RP, start={'plan_a': _sdvig_vse(p, 40.0, 40.0), 'najdena': False})
    assert zh4['svodka']['start']['rezhim'] == 'obychnyj', zh4['svodka']['start']
    _p5, zh5 = PV.podgonka_vershin(p, _sheet(), FIT, RP, start={'plan_a': _sdvig_vse(p, 60.0), 'najdena': True, 'dolya_dlina_a': 0.9})
    st5 = zh5['svodka']['start']
    assert st5['rezhim'] == 'ot_chamfer' and st5['a_vs_chamfer']['protivorechit'] is True, st5
    _p6, zh6 = PV.podgonka_vershin(p, _sheet(), FIT, RP, start={'plan_a': _sdvig(p, 'w5', 15.0), 'najdena': True, 'dolya_dlina_a': 0.3})
    assert zh6['svodka']['start']['rezhim'] == 'ot_chamfer', zh6['svodka']['start']          # готовая доля 0,3 < 0,5 — не принят


# ---------------------------------------------------------------- правило 1 (149 § 1): допуск по стене, узкий проход

def _list_sopernica(dx):
    """лист: стены целы, у w5 рядом вторая такая же полоса (dx см правее)."""
    img = _sheet()
    for wid, a, b in WALLS:
        if wid == 'w5':
            _line(img, (a[0] + dx, a[1]), (b[0] + dx, b[1]))
    return img


def test_dopusk_po_stene_dve_blizkie_polosy_stena_stoit_a_odinochnaya_beryotsya():
    """лечит: рядом с w5 (x=300) вторая полоса (x=410); вектор на 350: ближняя полоса 25,5 px, соперница 30,75 px (разница больше «равных» 3 px, но 25,5 > 0,8 × 30,75 = 24,6 px допуска по стене) —
    неоднозначно, стена остаётся; без правила (pv_tol_sopernica_k=0) уезжает к ближней. Не портит: одиночная полоса, вектор в 55 см (< 0,6 м, соперниц нет) — встаёт на линию."""
    p = _sdvig(_plan(), 'w5', 50.0)
    img = _list_sopernica(110.0)
    p2, _zh = PV.podgonka_vershin(p, img, FIT, RP)
    assert abs(_w(p2, 'w5')['from'][0] - 350.0) <= 1.5, _w(p2, 'w5')
    p3, _zh3 = PV.podgonka_vershin(p, img, FIT, dict(RP, pv_tol_sopernica_k=0.0))
    assert abs(_w(p3, 'w5')['from'][0] - 350.0) >= 20.0, _w(p3, 'w5')
    p4, _zh4 = PV.podgonka_vershin(_sdvig(_plan(), 'w5', 55.0), _sheet(), FIT, RP)
    assert abs(_w(p4, 'w5')['from'][0] - 300.0) <= 9.0, _w(p4, 'w5')


def test_dopusk_po_stene_formula_i_nizhnyaya_granitsa():
    """не портит: допуск по стене = min(общий 0,6 м; 0,8 × дальность соперницы), не меньше 0,15 м; соперницы нет или она дальше 0,6/0,8 — допуск общий (сужать нечего)."""
    RS = PV._poisk_pravila(RP)
    s = 0.55                                                                  # px на см
    f = lambda vp: PV._tol_steny_m({'vtoraya_px': vp}, s, RS, RP)             # noqa: E731
    assert abs(f(22.0) - 0.8 * 22.0 / s / 100.0) < 1e-9                       # соперница в 40 см → 0,32 м
    assert f(8.0) == 0.15                                                     # соперница в 14,5 см → нижняя граница
    assert f(None) is None and PV._tol_steny_m({}, s, RS, RP) is None
    assert f(60.0) is None                                                    # 1,09 м: 0,8 × 1,09 > 0,6 — допуск общий


def test_uzkij_prohod_poisk_030():
    """узкий проход (149 § 1): стена из uzko ищет полосу в пределах 0,30 м: вектор в 25 см от полосы — находит, в 45 см — нет; обычный поиск (0,6 м) берёт обоих."""
    PL = PV._pl()
    img = _sheet()
    dt = PL._dt(img)
    RS0 = PV._poisk_pravila(RP)
    res = {}
    for dx in (25.0, 45.0):
        sts, _k, _t, s = PV._stena_na(_sdvig(_plan(), 'w5', dx), 0, FIT, RS0)
        i = next(j for j, w in enumerate(_plan()['levels'][0]['walls']) if w['id'] == 'w5')
        res[dx] = (PV._poisk(sts, dt, s, RS0, RP, None, {i}, {i})[i]['ok'], PV._poisk(sts, dt, s, RS0, RP, None, {i})[i]['ok'])
    assert res == {25.0: (True, True), 45.0: (False, True)}, res


# ---------------------------------------------------------------- допуск пересечения — доля толщины стен

def test_peresechenie_dopusk_ot_tolshchiny():
    """T-стык без общего узла: конец стены зашёл за чужую ось на 20 см. Стены 40 см толщиной (допуск 0,5 × 40 = 20 + 3) — касание; стены 10 см (допуск 5 + 3) — пересечение, виновные названы;
    без толщины (tcm=None) и при pv_peresech_t = 0 — прежний допуск 3 см."""
    wcm0 = [(np.array([0.0, 0.0]), np.array([0.0, 400.0])), (np.array([-300.0, 200.0]), np.array([-5.0, 200.0]))]       # вторая стена кончается у оси первой
    n, idx = 2, {(0, 0): 0, (0, 1): 1, (1, 0): 2, (1, 1): 3}
    X = np.array([[0.0, 0.0], [0.0, 400.0], [-300.0, 200.0], [20.0, 200.0]])                                              # конец второй зашёл за ось первой на 20 см
    cent0 = np.array([[0.0, 0.0], [0.0, 400.0], [-300.0, 200.0], [-5.0, 200.0]])

    def prov(tcm, **kw):
        return PV._proverki(wcm0, X, idx, n, [], [], cent0, dict(RP, **kw), lambda P: P, tcm)[0]
    assert prov([40.0, 40.0]) == []
    assert prov([10.0, 10.0]) == [0, 1]
    assert prov(None) == [0, 1]
    assert prov([40.0, 40.0], pv_peresech_t=0.0) == [0, 1]
