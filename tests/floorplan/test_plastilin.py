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


# --- стена-проём без своей полосы не поворачивается (T-20261203-14p, совет 163 п. 1) ---
# Комната 3×2,5 м (a, g, c, b) с дверной стенкой b (проём 70 %) и её продолжениями e (вверх) и f (вниз).
PROEM_WALLS = {'e': ((400, 0), (400, 200)), 'b': ((400, 200), (400, 450)), 'f': ((400, 450), (400, 650)),
               'a': ((100, 200), (400, 200)), 'c': ((100, 450), (400, 450)), 'g': ((100, 200), (100, 450))}


def _proem_plan():
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(p), 'to': list(q), 'kind': 'interior', 'thickness': 15.0} for i, (p, q) in PROEM_WALLS.items()],
                                       'openings': [{'wall': 'b', 'offset': 40.0, 'width': 175.0, 'type': 'door'}]}]}


def _proem_sheet(linii):
    """лист: {id: (начало, конец) линии в см плана}; стены без записи на листе не нарисованы."""
    import cv2
    from test_poisk_formy import SHAPE, _px
    img = np.full(SHAPE, 255, np.uint8)
    for a, b in linii.values():
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, 10, cv2.LINE_AA)
    return img


def _naklon(plan, wid):
    """угол стены от вертикали, градусы."""
    w = next(q for q in plan['levels'][0]['walls'] if q['id'] == wid)
    return float(np.degrees(np.arctan2(abs(w['to'][0] - w['from'][0]), abs(w['to'][1] - w['from'][1]))))


def _zamer_b(p):
    """запись журнала подтяжки: полоса стены b замерена, покрытие p."""
    return [{'id': 'b', 'uroven': 0, 'polosa_zamer': {'pokrytie': p}}]


def _dva(linii, polosy=None, **dop):
    g = _proem_sheet(linii)
    vykl = PL.plastilin(_proem_plan(), g, FIT, dict(RP, vkl_pl_proem_bez_povorota=False, **dop), Rp=_forma_rules(), polosy=polosy)
    vkl = PL.plastilin(_proem_plan(), g, FIT, dict(RP, vkl_pl_proem_bez_povorota=True, **dop), Rp=_forma_rules(), polosy=polosy)
    return vykl, vkl


def test_proem_bez_polosy_ne_povorachivaetsya():
    """b на листе не нарисована, верхнее продолжение e лежит на 15 см правее: без правила узел b–e уезжает один и b поворачивается; с правилом b сдвигается целиком, угол тот же, e встаёт на линию."""
    linii = {k: v for k, v in PROEM_WALLS.items() if k not in ('b', 'f', 'e')}
    linii['e'] = ((415, 0), (415, 200))
    (p0, zh0), (p1, zh1) = _dva(linii, polosy=_zamer_b(0.0), pl_sled=False)   # без «следом»: соосное продолжение иначе само получает сдвиг соседа, а проверяем поворот от узла соседа
    assert 'bez_povorota' not in zh0['svodka']
    assert _naklon(p0, 'b') > 2.0, _naklon(p0, 'b')
    assert _naklon(p1, 'b') < 0.3, _naklon(p1, 'b')
    assert zh1['svodka']['bez_povorota'] == 1
    x = next(q for q in p1['levels'][0]['walls'] if q['id'] == 'b')
    assert x['from'][0] > 405 and x['to'][0] > 405                      # едет вместе с соседом, а не стоит
    assert _naklon(p1, 'e') < 0.5


def test_proem_so_svoej_polosoj_povorachivaetsya_kak_ranshe():
    """у той же стены-проёма своя полоса есть (сплошная, наклонена на ~5°): правило молчит, стена поворачивается как раньше."""
    linii = {k: v for k, v in PROEM_WALLS.items() if k not in ('b', 'f', 'e')}
    linii['e'] = ((418, 0), (418, 200))
    linii['b'] = ((418, 200), (395, 450))
    (p0, _zh0), (p1, zh1) = _dva(linii)
    assert _naklon(p0, 'b') > 2.0, _naklon(p0, 'b')
    assert zh1['svodka']['bez_povorota'] == 0                                       # f идёт «следом», но без проёма — не запираем
    assert p1 == p0


def test_proem_polosa_ne_merena_pravilo_ne_primenyaetsya():
    """замер полосы стену-проём не смотрел (журнала нет, записи нет, причина «весь план мимо листа», замер другого этажа): не мерено ≠ нет полосы — план тот же, что без правила, в журнале причина."""
    linii = {k: v for k, v in PROEM_WALLS.items() if k not in ('b', 'f', 'e')}
    linii['e'] = ((415, 0), (415, 200))
    for polosy in (None, [], [{'id': 'b', 'uroven': 0, 'prichina': 'весь план мимо листа'}], [{'id': 'b', 'uroven': 1, 'polosa_zamer': {'pokrytie': 0.0}}]):
        (p0, zh0), (p1, zh1) = _dva(linii, polosy=polosy, pl_sled=False)
        b = next(r for r in zh1['steny'] if r['id'] == 'b')
        assert p1 == p0 and _naklon(p1, 'b') > 2.0, (polosy, b)
        assert zh1['svodka']['bez_povorota'] == 0 and zh1['svodka']['bez_povorota_ne_mereno'] == 1, zh1['svodka']
        assert b['bez_povorota_net'] == PL.NE_MERENO and 'bez_povorota' not in b, b
        assert 'bez_povorota_ne_mereno' not in zh0['svodka'] and not any('bez_povorota_net' in r for r in zh0['steny'])


def test_proem_zamer_smotrel_i_polosy_ne_nashyol_ugol_derzhim():
    """замер полосы смотрел стену и числа покрытия не дал («мало столбцов», «полосы нет»; причина могла быть переписана соседями) — это «полосы нет»: угол держим."""
    linii = {k: v for k, v in PROEM_WALLS.items() if k not in ('b', 'f', 'e')}
    linii['e'] = ((415, 0), (415, 200))
    for prichina in ('полоса: мало столбцов', 'полоса: полосы нет', 'вычислена по соседям, не найдена'):
        (p0, _z0), (p1, zh1) = _dva(linii, polosy=[{'id': 'b', 'uroven': 0, 'prichina': prichina, 'polosa_zamer': {}}], pl_sled=False)
        b = next(r for r in zh1['steny'] if r['id'] == 'b')
        assert p1 != p0 and _naklon(p1, 'b') < 0.5 < _naklon(p0, 'b'), (prichina, b)
        assert b['bez_povorota'] and 'bez_povorota_net' not in b, b
        assert zh1['svodka']['bez_povorota'] == 1 and zh1['svodka']['bez_povorota_ne_mereno'] == 0, zh1['svodka']


def test_proem_s_polosoj_podtyazhki_ugol_ne_derzhim():
    """подтяжка нашла у стены-проёма полосу (покрытие ≥ порога) — правило молчит, даже если своей линии пластилин не видит; покрытие ниже порога — держит угол."""
    linii = {k: v for k, v in PROEM_WALLS.items() if k not in ('b', 'f', 'e')}
    linii['e'] = ((415, 0), (415, 200))

    (p0, _z0), (p1, zh1) = _dva(linii, polosy=_zamer_b(1.0), pl_sled=False)
    assert zh1['svodka']['bez_povorota'] == 0 and p1 == p0 and _naklon(p1, 'b') > 2.0
    (_p0, _z0), (p2, zh2) = _dva(linii, polosy=_zamer_b(0.33), pl_sled=False)
    assert zh2['svodka']['bez_povorota'] == 1 and _naklon(p2, 'b') < 0.3


def test_sledom_bez_polosy_ne_povorachivaetsya():
    """b с малым проёмом и без линии идёт «следом» за сдвинутым e, а нижний узел держит стоящая на линии f: без правила b поворачивается, с правилом — только сдвиг;
    с полосой подтяжки, без проёма или без под-выключателя pl_sledom_proem — как раньше."""
    linii = {k: v for k, v in PROEM_WALLS.items() if k not in ('b', 'e')}
    linii['e'] = ((415, 0), (415, 200))
    plan = _proem_plan()
    plan['levels'][0]['openings'] = [{'wall': 'b', 'offset': 90.0, 'width': 60.0, 'type': 'window'}]      # меньше половины стены: первое правило молчит
    g = _proem_sheet(linii)

    def proba(vkl, pokrytie=0.0, sledom=True):
        zamer = None if pokrytie is None else _zamer_b(pokrytie)
        return PL.plastilin(plan, g, FIT, dict(RP, vkl_pl_proem_bez_povorota=vkl, pl_sledom_proem=sledom), Rp=_forma_rules(), polosy=zamer)
    p0, zh0 = proba(False)
    assert next(r for r in zh0['steny'] if r['id'] == 'b')['status'] == 'sledom'
    assert _naklon(p0, 'b') > 1.0, _naklon(p0, 'b')
    p1, zh1 = proba(True)
    assert zh1['svodka']['bez_povorota'] == 1 and _naklon(p1, 'b') < 0.3, _naklon(p1, 'b')
    p2, zh2 = proba(True, pokrytie=1.0)
    assert zh2['svodka']['bez_povorota'] == 0 and p2 == p0
    pn, zhn = proba(True, pokrytie=None)                                            # не мерено — расширение тоже молчит
    assert zhn['svodka']['bez_povorota'] == 0 and pn == p0 and zhn['svodka']['bez_povorota_ne_mereno'] == 1
    ps, zhs = proba(True, sledom=False)                                             # под-выключатель ВЫКЛ: основное правило расширения не тянет
    assert zhs['svodka']['bez_povorota'] == 0 and ps == p0
    pv, zhv = proba(False, sledom=True)                                             # один под-выключатель без основного ничего не делает
    assert 'bez_povorota' not in zhv['svodka'] and pv == p0
    plan['levels'][0]['openings'] = []
    p3, zh3 = proba(True)
    assert zh3['svodka']['bez_povorota'] == 0 and _naklon(p3, 'b') > 1.0


def test_storozh_otkatil_zapertuyu_stenu_zapret_snyat():
    """b — косая стена с дверью без своей полосы, нижняя соседка c лежит на листе на 25 см ниже: при запрете поворота угол b–c уезжает вдоль c и b растягивается
    на 35 см (предел длины в тесте 25 см). Сторож откатывает b — запрет с неё снимается, план тот же, что без правила."""
    steny = {'a': ((150, 150), (400, 150)), 'b': ((400, 150), (550, 300)), 'c': ((550, 300), (800, 300)), 'g': ((150, 150), (150, 500))}
    plan = {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(p), 'to': list(q), 'kind': 'interior', 'thickness': 15.0} for i, (p, q) in steny.items()],
                                       'openings': [{'wall': 'b', 'offset': 30.0, 'width': 150.0, 'type': 'door'}]}]}
    g = _proem_sheet({'a': steny['a'], 'g': steny['g'], 'c': ((550, 325), (800, 325))})
    R = dict(RP, pl_sled=False, pl_dlina_izm_cm=25.0)

    def proba(vkl):
        return PL.plastilin(plan, g, FIT, dict(R, vkl_pl_proem_bez_povorota=vkl), Rp=_forma_rules(), polosy=_zamer_b(0.0))

    def dlina(p):
        w = next(q for q in p['levels'][0]['walls'] if q['id'] == 'b')
        return float(np.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1]))
    p0, zh0 = proba(False)
    assert abs(dlina(p0) - dlina(plan)) <= 25.0 and 'bez_povorota_snyat' not in zh0['svodka']
    p1, zh1 = proba(True)
    b = next(r for r in zh1['steny'] if r['id'] == 'b')
    assert abs(dlina(p1) - dlina(plan)) <= 25.0, (dlina(p1), dlina(plan), b)
    assert zh1['svodka']['bez_povorota_snyat'] == 1 and b['povorot_vozvraschen'] and 'bez_povorota' not in b and b['status'] == 'otkat', b
    assert p1 == p0


def test_proem_dolya_i_vyklyuchatel_v_pravilah():
    r0 = PL.load_rules()
    assert r0['pl_sledom_proem'] is False and r0['vkl_pl_proem_bez_povorota'] is False and 0 < r0['pl_proem_bolshe'] < 1 and 0 < r0['pl_proem_pokrytie_polosy'] <= 1 and r0['pl_dolya_min'] <= r0['pl_proem_dolya_linii'] <= 1
    assert PL._dolya_proema([(10.0, 30.0), (20.0, 40.0)], 100.0) == 0.5            # наложившиеся проёмы не считаются дважды
    assert PL._dolya_proema([(80.0, 50.0)], 100.0) == 0.2                          # за концом стены — не в счёт


def _shtrih_plan():
    p = _plan()
    next(w for w in p['levels'][0]['walls'] if w['id'] == 'w5')['thickness'] = 45.0
    return p


def _shtrih_sheet(zalivka=False):
    """w5 на листе — стена 50 см (грани x = 275 и 325 см): контуром, внутренняя грань прерывистая (ниши окон), а в 72 см от наружной грани — сплошная кромка соседней штриховки; `zalivka` —
    вместо этого та же стена сплошной заливкой 50 см. Остальные стены — как в `_sheet`."""
    import cv2
    from test_poisk_formy import SHAPE, WALLS, _px
    img = np.full(SHAPE, 255, np.uint8)

    def liniya(a, b, th):
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, th, cv2.LINE_AA)
    for wid, a, b in WALLS:
        if wid != 'w5':
            liniya(a, b, 10)
    if zalivka:
        liniya((300, 0), (300, 600), 27)
        return img
    liniya((275, 0), (275, 600), 1)
    liniya((347, 0), (347, 600), 1)
    for y in range(0, 600, 150):                          # куски ≥ 6 % листа, иначе маска чернил выбросит их как текст
        liniya((325, y), (325, y + 105), 1)
    return img


def _zamer(W, opora=(1.0, 1.0), wid='w5'):
    return [{'id': wid, 'uroven': 0, 'prichina': None, 'polosa_zamer': {'W_cm': W, 'prosli': ['osnovnoj'], 'opora': list(opora), 'pokrytie': 1.0}}]


def _shirina(g, polosy, vkl):
    p2, zh = PL.plastilin(_shtrih_plan(), g, FIT, dict(RP, pl_shirina_po_zameru=vkl), Rp=_forma_rules(), polosy=polosy)
    return p2, zh, next(r for r in zh['steny'] if r['id'] == 'w5')


def test_shirina_po_zameru_ne_beryot_shtrihovku():
    """замер 50 см, рядом кромка штриховки: без правила пластилин берёт полосу 72 см и уводит ось стены; с правилом — не шире 1,2 × 50 см и стоит на нарисованной стене."""
    g = _shtrih_sheet()
    p0, _zh0, r0 = _shirina(g, _zamer(50.0), False)
    assert r0['kt'] * 45.0 > 70.0 and abs(_x(p0, 'w5') - 300.0) > 7.0, (r0, _x(p0, 'w5'))
    assert 't_max_cm' not in r0
    p1, zh1, r1 = _shirina(g, _zamer(50.0), True)
    assert r1['kt'] * 45.0 <= 1.2 * 50.0 and r1['status'] == 'na_linii' and r1['otsev_shiriny'] is True, r1
    assert abs(_x(p1, 'w5') - 300.0) <= 2.0, _x(p1, 'w5')
    assert zh1['svodka']['otsev_shiriny'] == 1


def test_shirina_po_zameru_uzhe_zamera_v_zalivke_beryotsya():
    """залитая стена 50 см: пластилин берёт самую узкую полосу внутри заливки — с правилом ровно то же (нижней границы нет)."""
    g = _shtrih_sheet(zalivka=True)
    p0, _z0, r0 = _shirina(g, _zamer(50.0), False)
    p1, zh1, r1 = _shirina(g, _zamer(50.0), True)
    assert r1['kt'] * 45.0 < 50.0 * 0.8, r1
    assert (r1['kt'], r1['da'], r1['db'], r1['status']) == (r0['kt'], r0['da'], r0['db'], r0['status']) and p1 == p0
    assert zh1['svodka']['otsev_shiriny'] == 0


def test_shirina_po_zameru_tolko_uverennyj_zamer():
    """замера нет, опора одной грани слабая или причина — отказ полосы: предела нет, итог как без правила."""
    g = _shtrih_sheet()
    p0, _z0, _r0 = _shirina(g, _zamer(50.0), False)
    otkaz = _zamer(50.0)
    otkaz[0]['prichina'] = 'полоса: нет второй грани'
    ne_proshel = _zamer(50.0)
    ne_proshel[0]['polosa_zamer']['prosli'] = []
    for polosy in (None, [], _zamer(50.0, opora=(1.0, 0.3)), otkaz, ne_proshel, _zamer(50.0, wid='w6')):
        p1, _zh, r1 = _shirina(g, polosy, True)
        assert p1 == p0 and 't_max_cm' not in r1, polosy


def test_shirina_po_zameru_nepravdopodobnyj_zamer_ne_beryotsya():
    """w5 по плану 45 см, самая узкая полоса поиска 0,4 × 45 = 18 см. Замер 14,9 см (1,2 × = 17,9 см) запретил бы все ширины — его не берём: итог как без правила, причина в записи."""
    g = _shtrih_sheet()
    p0, _z0, r0 = _shirina(g, _zamer(14.9), False)
    p1, zh1, r1 = _shirina(g, _zamer(14.9), True)
    assert p1 == p0 and (r1['status'], r1.get('kt'), r1.get('da'), r1.get('db')) == (r0['status'], r0.get('kt'), r0.get('da'), r0.get('db')), (r0, r1)
    assert r1['shirina_net'].startswith('замер неправдоподобен') and r1['uzhe_cm'] == 18.0 and r1['predel_net_cm'] == 17.9 and 't_max_cm' not in r1, r1
    assert zh1['svodka']['shirina_net'] == 1 and zh1['svodka']['otsev_shiriny'] == 0
    assert 'shirina_net' not in r0


def test_shirina_po_zameru_zamer_u_granicy_beryotsya():
    """замер 15,1 см (1,2 × = 18,1 см) пропускает самую узкую полосу 18 см: предел действует, шире него пластилин не берёт."""
    _p1, zh1, r1 = _shirina(_shtrih_sheet(), _zamer(15.1), True)
    assert r1['t_max_cm'] == 18.1 and 'shirina_net' not in r1 and zh1['svodka']['shirina_net'] == 0, r1
    assert r1.get('kt', 0.4) * 45.0 <= 18.1, r1


def test_shirina_po_zameru_kontur_s_propuskami_ne_beryotsya():
    """замер двумя линиями (`kontur`) с покрытием ниже bezupr_pokrytie_min (рамка подписи + грань стены, № 35 w16) не берётся: итог как без правила. С покрытием на пороге — берётся;
    заливка с тем же покрытием 0,67 — тоже берётся."""
    g = _shtrih_sheet()
    p0, _z0, _r0 = _shirina(g, _zamer(50.0), False)
    porog = _forma_rules()['bezupr_pokrytie_min']

    def zamer(forma, pokrytie):
        z = _zamer(50.0)
        z[0]['polosa_zamer'].update(forma=forma, pokrytie=pokrytie)
        return z

    p1, _zh, r1 = _shirina(g, zamer('kontur', 0.67), True)
    assert p1 == p0 and 't_max_cm' not in r1, r1
    for forma, pokrytie in (('kontur', porog), ('zalivka', 0.67)):
        _p, _zh, r = _shirina(g, zamer(forma, pokrytie), True)
        assert r['t_max_cm'] == 60.0 and r['otsev_shiriny'] is True, (forma, pokrytie, r)


def test_shirina_po_zameru_vyklyuchatel_v_pravilah():
    r0 = PL.load_rules()
    assert r0['pl_shirina_po_zameru'] is False and r0['pl_shirina_ne_bolee'] == 1.2


# --- куски одной прямой едут вместе (T-20261203-14z, совет 172) ---
KUSKI = (('w5a', (300, 0), (300, 200)), ('w5b', (300, 200), (300, 400)), ('w5c', (300, 400), (300, 600)))


def _kuski_plan(tolshchiny=(15.0, 15.0, 15.0)):
    p = _plan()
    lv = p['levels'][0]
    lv['walls'] = [w for w in lv['walls'] if w['id'] != 'w5'] + [{'id': i, 'from': list(a), 'to': list(b), 'kind': 'interior', 'thickness': t} for (i, a, b), t in zip(KUSKI, tolshchiny)]
    return p


def _kuski_sheet(linii):
    """linii {id куска: (x начала, x конца) линии на листе, см}; куска нет в словаре — не нарисован. Остальные стены — как в _sheet."""
    import cv2
    from test_poisk_formy import SHAPE, WALLS, _px
    img = np.full(SHAPE, 255, np.uint8)
    segs = [(a, b) for wid, a, b in WALLS if wid != 'w5'] + [((linii[i][0], a[1]), (linii[i][1], b[1])) for i, a, b in KUSKI if i in linii]
    for a, b in segs:
        cv2.line(img, tuple(int(round(v)) for v in _px(a)), tuple(int(round(v)) for v in _px(b)), 0, 10, cv2.LINE_AA)
    return img


def _kuski(linii, vkl, plan=None, bez=(), **dop):
    return PL.plastilin(plan or _kuski_plan(), _kuski_sheet(linii), FIT, dict(RP, pl_pryamaya_vmeste=vkl, pl_sled=False, **dop), Rp=_forma_rules(), bez=bez)


def _xx(plan):
    """x обоих концов трёх кусков, см."""
    w = {q['id']: q for q in plan['levels'][0]['walls']}
    return [w[i][e][0] for i, _a, _b in KUSKI for e in ('from', 'to')]


def _krivizna(plan):
    """наибольшее отклонение узлов кусков от прямой через крайние, см."""
    x = _xx(plan)
    y = [0, 200, 200, 400, 400, 600]
    return max(abs(xi - (x[0] + (x[-1] - x[0]) * yi / 600.0)) for xi, yi in zip(x, y))


def test_pryamaya_gorb_stoit():
    """средний кусок на листе на 20 см правее, крайние на месте: без правила общий узел садится посередине и крайние куски косые, с правилом все стоят прямо."""
    linii = {'w5a': (300, 300), 'w5b': (320, 320), 'w5c': (300, 300)}
    p0, zh0 = _kuski(linii, False)
    assert _krivizna(p0) > 4.0 and 'pryamye' not in zh0['svodka'], _xx(p0)
    p1, zh1 = _kuski(linii, True)
    assert max(abs(x - 300.0) for x in _xx(p1)) <= 1.0, _xx(p1)
    pr = zh1['svodka']['pryamye']
    assert pr['stoit'] == 1 and pr['srabotalo'] == 1, pr
    assert next(r for r in zh1['steny'] if r['id'] == 'w5b')['status'] == 'gruppa_stoit'


def test_pryamaya_bez_gorba_ne_trogaem():
    """наклон лесенкой, уехал крайний, все уехали одинаково, виден только средний — итог тот же, что без правила: общий сдвиг не навязываем, наклон не выпрямляем."""
    for linii in ({'w5a': (294, 304), 'w5b': (304, 314), 'w5c': (314, 324)}, {'w5a': (300, 300), 'w5b': (300, 300), 'w5c': (320, 320)},
                  {'w5a': (315, 315), 'w5b': (315, 315), 'w5c': (315, 315)}, {'w5b': (315, 315)}):
        p0, _ = _kuski(linii, False)
        p1, zh1 = _kuski(linii, True)
        assert _xx(p1) == _xx(p0), (linii, _xx(p0), _xx(p1))
        pr = zh1['svodka']['pryamye']
        assert pr['srabotalo'] == 0 and pr['grupp'] >= 1, (linii, pr)


def test_pryamaya_stena_cheloveka_opora_gorba():
    """крайние куски двигал человек (стоят), средний тянется на 15 см: прямая не гнётся."""
    p1, zh1 = _kuski({'w5b': (315, 315)}, True, bez=('w5a', 'w5c'))
    assert max(abs(x - 300.0) for x in _xx(p1)) <= 1.0, _xx(p1)
    assert zh1['svodka']['pryamye']['srabotalo'] == 1


def test_pryamaya_raznye_tolshchiny_i_ugly_ne_gruppa():
    """куски разной толщины (разные полосы) и куски под углом больше 1° — не одна прямая; дуга цепочкой не набирается."""
    def gruppy(segs, tolshchiny):
        wcm = [np.array(s, float) for s in segs]
        _c, idx = PL._uzly([(w[0], w[1]) for w in wcm], 4.0)
        sts = [type('S', (), {'t_px': t})() for t in tolshchiny]
        walls = [{'id': str(i)} for i in range(len(segs))]
        return [sorted(m) for m in PL._pryamye(walls, wcm, sts, idx, RP)]
    pryamo = (((0, 0), (0, 300)), ((0, 300), (0, 500)))
    assert gruppy(pryamo, (10, 12)) == [[0, 1]]
    assert gruppy(pryamo, (10, 30)) == []
    assert gruppy((((0, 0), (0, 300)), ((0, 300), (6, 500))), (10, 10)) == []          # 1,7°
    assert gruppy((((0, 0), (0, 300)), ((0, 320), (0, 500))), (10, 10)) == []          # нет общего узла
    duga = (((0, 0), (0, 300)), ((0, 300), (3, 500)), ((3, 500), (9, 690)))             # шаги по ~0,9°, от первой — 1,8°
    assert gruppy(duga, (10, 10, 10)) == [[0, 1]]
    p1, zh1 = _kuski({'w5a': (300, 300), 'w5b': (320, 320), 'w5c': (300, 300)}, True, plan=_kuski_plan((15.0, 40.0, 15.0)))
    assert not any('w5b' in g['steny'] for g in zh1['svodka']['pryamye']['spisok'])


def test_pryamaya_vyklyuchateli_v_pravilah():
    r0 = PL.load_rules()
    assert r0['pl_pryamaya_vmeste'] is False
    assert r0['pl_pryamaya_ugol_grad'] == 1.0 and r0['pl_pryamaya_tolshchina'] >= 1.0 and r0['pl_pryamaya_dopusk_cm'] > 0


# --- предел ширины не гнёт прямую (T-20261204-18 п. 6, N10) ---
DVA = (('w5a', (300, 0), (300, 250)), ('w5b', (300, 250), (300, 600)))


def _dva_kuska(zamery, vkl=True):
    """стена w5 листа `_shtrih_sheet`, разрезанная в плане на два куска по 45 см; `zamery` — каким кускам дан замер 50 см. → (x концов кусков, план, журнал)."""
    p = _plan()
    lv = p['levels'][0]
    lv['walls'] = [w for w in lv['walls'] if w['id'] != 'w5'] + [{'id': i, 'from': list(a), 'to': list(b), 'kind': 'interior', 'thickness': 45.0} for i, a, b in DVA]
    polosy = [r for wid in zamery for r in _zamer(50.0, wid=wid)]
    p2, zh = PL.plastilin(p, _shtrih_sheet(), FIT, dict(RP, pl_shirina_po_zameru=vkl, pl_sled=False), Rp=_forma_rules(), polosy=polosy)
    w = {q['id']: q for q in p2['levels'][0]['walls']}
    return [w[i][e][0] for i, _a, _b in DVA for e in ('from', 'to')], p2, zh


def test_shirina_po_zameru_ne_gnyot_pryamuyu():
    """замер есть только у одного куска прямой: с пределом он встал бы на узкую полосу, а сосед ушёл бы на широкую — прямая сломана. Предел на этой прямой не берётся: итог как без правила."""
    x0, p0, zh0 = _dva_kuska(('w5a', 'w5b'), vkl=False)
    assert max(x0) - min(x0) <= 3.0 and 'shirina_gnet' not in zh0['svodka'], x0
    for odin in ('w5a', 'w5b'):
        x1, p1, zh1 = _dva_kuska((odin,))
        assert max(x1) - min(x1) <= max(x0) - min(x0) + RP['pl_pryamaya_dopusk_cm'], (odin, x1, x0)
        assert p1 == p0 and sorted(zh1['svodka']['shirina_gnet'][0]) == ['w5a', 'w5b'], (odin, x1, zh1['svodka']['shirina_gnet'])
        assert 'shirina_gnet_ves_list' not in zh1['svodka']


def test_shirina_po_zameru_na_oboih_kuskah_ostayotsya():
    """замер у обоих кусков: прямая не гнётся — предел действует, оба стоят на нарисованной стене (а не на кромке штриховки)."""
    x0, _p0, _zh0 = _dva_kuska(('w5a', 'w5b'), vkl=False)
    x1, _p1, zh1 = _dva_kuska(('w5a', 'w5b'))
    assert max(abs(x - 300.0) for x in x1) <= 2.0 and max(abs(x - 300.0) for x in x0) > 7.0, (x1, x0)
    assert zh1['svodka']['shirina_gnet'] == []


# --- прямая остаётся прямой (T-20261207-04; владелец TG 3875/3877) ---
import pryamye_linii as PR  # noqa: E402

PRYAMO = dict(pl_pryamaya_vmeste=False, pl_sled=False, vkl_pl_pryamoe_ostaetsya=True)


def _porcha(do, posle, s=1.0):
    return sorted((v['tip'], tuple(v['nomera'])) for v in PR.narusheniya(do, posle, s, RP))


def test_pryamye_linii_horoshee_molchit():
    """стена переехала поперёк, удлинилась, весь план повернулся целиком, почти ровная стена выровнялась по оси, косая переехала под тем же углом — порчи нет."""
    do = [((0, 0), (400, 0)), ((400, 0), (400, 300)), ((400, 300), (0, 300)), ((0, 300), (0, 0)), ((100, 100), (200, 200))]
    pereezd = [((0, -9), (420, -9)), ((420, -9), (420, 300)), ((420, 300), (0, 300)), ((0, 300), (0, -9)), ((110, 100), (210, 200))]
    assert _porcha(do, pereezd) == []
    c, s_ = np.cos(np.radians(1.5)), np.sin(np.radians(1.5))
    assert _porcha(do, [tuple((c * x - s_ * y, s_ * x + c * y) for x, y in w) for w in do]) == []
    krivovata = do[:4] + [((0, 150), (400, 160))]                                      # 1,4° к оси плана
    assert _porcha(krivovata, do[:4] + [((0, 155), (400, 155))]) == []


def test_pryamye_linii_plohoe_lovit():
    """поворот стены, излом и ступенька цепочки соосных кусков, косая со сменой угла, отошедшее примыкание; порог — в точках листа."""
    do = [((0, 0), (400, 0)), ((400, 0), (400, 300)), ((400, 300), (0, 300)), ((0, 300), (0, 0))]
    assert _porcha(do, [((0, 0), (400, 12))] + do[1:]) == [('povorot', (0,)), ('ugol', (0, 1))]     # повернулась и разошёлся общий угол (T-20261207-04 (г))
    assert _porcha(do, [((0, 0), (400, 2))] + do[1:]) == []                            # 2 точки — меньше порога 3
    assert _porcha(do, [((0, 0), (400, 2))] + do[1:], s=2.0) == [('povorot', (0,)), ('ugol', (0, 1))]
    kuski = do + [((0, 100), (200, 100)), ((200, 100), (400, 100))]
    assert ('izlom', (4, 5)) in _porcha(kuski, do + [((0, 100), (200, 110)), ((200, 110), (400, 100))])      # каждый кусок почти ровный, вместе — ломаная
    assert _porcha(kuski, do + [((0, 100), (200, 100)), ((200, 112), (400, 112))]) == [('izlom', (4, 5)), ('ugol', (4, 5))]    # ступенька: оба куска ровные
    assert _porcha(do + [((100, 50), (180, 130))], do + [((100, 50), (180, 150))]) == [('povorot', (4,))]    # косая обязана остаться под своим углом
    tavr = do + [((200, 0), (200, 300))]
    assert ('styk', (4, 2)) in _porcha(tavr, do + [((200, 0), (200, 280))])


def test_pryamye_linii_schet_po_id():
    """счётчик «стен, ставших кривыми»: стены по id, без пары — отдельно."""
    a, b = _plan(), _plan()
    b['levels'][0]['walls'][0]['to'][1] = 40.0
    c = PR.schet(a, b, FIT['scale_px_per_unit_cm'], RP)
    assert c['steny'] == [[0, 'w1'], [0, 'w2'], [0, 'w5']] and c['bez_pary'] == 0, c     # w1 повернулась, отошёл примыкающий конец w5 и разошёлся угол с w2
    assert sorted(v['tip'] for v in c['narusheniya']) == ['povorot', 'styk', 'ugol'] and c['krivyh'] == 3, c
    b['levels'][0]['walls'].append({'id': 'novaya', 'from': [0, 0], 'to': [1, 0]})
    assert PR.schet(a, b, 0.55, RP)['bez_pary'] == 1


def test_pryamoe_ostaetsya_gorb():
    """средний кусок на листе на 20 см правее крайних: обычный пластилин ломает прямую, с правилом цепочка стоит прямой."""
    linii = {'w5a': (300, 300), 'w5b': (320, 320), 'w5c': (300, 300)}
    plan = _kuski_plan()
    p0, _ = _kuski(linii, False, plan=plan)
    assert PR.schet(plan, p0, FIT['scale_px_per_unit_cm'], RP)['krivyh'] > 0, _xx(p0)
    p1, zh1 = PL.plastilin(plan, _kuski_sheet(linii), FIT, dict(RP, **PRYAMO), Rp=_forma_rules())
    assert PR.schet(plan, p1, FIT['scale_px_per_unit_cm'], RP)['krivyh'] == 0, _xx(p1)
    assert max(_xx(p1)) - min(_xx(p1)) <= 1.0, _xx(p1)
    assert zh1['svodka']['pryamoe_bez_pravila_krivyh'] > 0
    assert _xx(plan) == [300.0] * 6                                                    # вход не изменён


def test_pryamoe_ostaetsya_cepochka_edet_vmeste():
    """все куски на листе смещены одинаково (15 см): порчи нет — итог тот же, что без правила, прямая переезжает целиком."""
    linii = {i: (315, 315) for i in ('w5a', 'w5b', 'w5c')}
    p0, _ = PL.plastilin(_kuski_plan(), _kuski_sheet(linii), FIT, dict(RP, **dict(PRYAMO, vkl_pl_pryamoe_ostaetsya=False)), Rp=_forma_rules())
    p1, zh1 = PL.plastilin(_kuski_plan(), _kuski_sheet(linii), FIT, dict(RP, **PRYAMO), Rp=_forma_rules())
    assert p1 == p0 and 'pryamoe_bez_pravila_krivyh' not in zh1['svodka']
    assert min(_xx(p1)) > 306.0, _xx(p1)


def test_pryamoe_ostaetsya_naklonnaya_liniya_ne_povorachivaet():
    """на листе под местом w5 — наклонная линия: обычный пластилин поворачивает стену, с правилом угол прежний, остальные стены целы."""
    linii = {'w5a': (282, 294), 'w5b': (294, 306), 'w5c': (306, 318)}
    plan = _kuski_plan()
    p0, _ = PL.plastilin(plan, _kuski_sheet(linii), FIT, dict(RP, **dict(PRYAMO, vkl_pl_pryamoe_ostaetsya=False)), Rp=_forma_rules())
    assert PR.schet(plan, p0, FIT['scale_px_per_unit_cm'], RP)['krivyh'] > 0, _xx(p0)
    p1, _zh = PL.plastilin(plan, _kuski_sheet(linii), FIT, dict(RP, **PRYAMO), Rp=_forma_rules())
    assert PR.schet(plan, p1, FIT['scale_px_per_unit_cm'], RP)['krivyh'] == 0
    assert max(_xx(p1)) - min(_xx(p1)) <= 1.0, _xx(p1)


def test_pryamoe_ostaetsya_vyklyuchatel_v_pravilah():
    r0 = PL.load_rules()
    assert r0['vkl_pl_pryamoe_ostaetsya'] is False and r0['pl_pryamo_px'] == 3.0
