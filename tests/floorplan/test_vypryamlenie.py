"""Выпрямление фото листа по уверенным стенам (T-20261202-3, rab-2 router; план try-podtyazhka-sten-01 § 14.4 п. 5 «v2-5»; tools/floorplan/etazhi/vypryamlenie.py).
Синтетика (листов в репозитории нет): прямоугольник 8×6 м с двумя внутренними стенами на листе 640×560 px.
«хороший молчит / плохой ловит»: ровный лист — карта тождество; лист с известным изгибом — опоры возвращаются в ≤ 1 см, полосы после выпрямления прямые (≤ 1 % длины), до — нет;
< 6 опор / один направление / не разнесены — отказ с причиной; растягивающая карта — сторож; выключатель и «нет признака» — план как есть;
вся цепочка со стабом шага 1 — берём / хуже по своей линии / форма хуже → не берём."""
import copy
import math
import os
import sys
import types

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import vypryamlenie as V  # noqa: E402

FIT = {'scale_px_per_unit_cm': 0.65, 'shift_px': [60.0, 60.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}
SHAPE = (560, 640)
WALLS = [  # (id, from, to, kind) — см
    ('w1', (0, 0), (800, 0), 'exterior'), ('w2', (800, 0), (800, 600), 'exterior'), ('w3', (800, 600), (0, 600), 'exterior'), ('w4', (0, 600), (0, 0), 'exterior'),
    ('w5', (400, 0), (400, 600), 'interior'), ('w6', (0, 300), (800, 300), 'interior'),
]
RV = dict(V.load_rules(), vkl_vypryamlenie=True, tochki_na_stene=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9], mls_eps_dolya=0.005)


def _plan(walls=WALLS):
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'kind': kd, 'thickness': 15.0} for i, a, b, kd in walls], 'openings': []}]}


def _px(P):
    P = np.asarray(P, float)
    return P * FIT['scale_px_per_unit_cm'] + np.array(FIT['shift_px'])


def _zh(walls=WALLS, kak='na_meste'):
    return {'steny': [{'uroven': 0, 'id': i, 'reshenie': kak, 'ochered': 'Б' if kak == 'podtyanuta' else None} for i, *_ in walls], 'svodka': {'forma': {'ugly_narusheno': [], 'fasad_narusheno': []}}}


def _bend(P):
    """гладкий известный изгиб страницы (px): поперёк горизонтальных стен — прогиб ≈ 11 px по y, поперёк вертикальных — ≈ 8 px по x."""
    P = np.asarray(P, float)
    return P + np.stack([8.0 * np.sin(math.pi * (P[:, 1] - 60) / 390.0), 11.0 * np.sin(math.pi * (P[:, 0] - 60) / 520.0)], 1)


def _sheet(bend):
    """лист: стены плана — чёрные линии толщиной 10 px по (изогнутым) точкам; bend=None — ровный."""
    img = np.full(SHAPE, 255, np.uint8)
    for _i, a, b, _kd in WALLS:
        t = np.linspace(0, 1, 300)[:, None]
        pts = _px(np.array(a, float) + (np.array(b, float) - np.array(a, float)) * t)
        if bend:
            pts = _bend(pts)
        cv2.polylines(img, [np.round(pts).astype(np.int32)], False, 0, 10, cv2.LINE_AA)
    return img


def _op_izgib():
    """опоры: полоса на изогнутом листе (b) ↔ прямая линия плана (a): точки каждой стены, смещение пары — поперёк стены."""
    a, b, ids, nrm = [], [], [], []
    for i, A, B, _kd in WALLS:
        t = np.linspace(0.05, 0.95, 9)[:, None]
        P = _px(np.array(A, float) + (np.array(B, float) - np.array(A, float)) * t)
        Q = _bend(P)
        d = _px(B) - _px(A)
        n = np.array([-d[1], d[0]]) / np.hypot(*d)
        a.extend(P)
        b.extend(P + n * ((Q - P) @ n)[:, None])     # только поперёк стены (как у opory)
        ids.extend([(0, i)] * len(P))
        nrm.extend([n] * len(P))
    a, b = np.array(a), np.array(b)
    allp = _px(np.array([[0, 0], [800, 600]], float))
    return {'a': a, 'b': b, 'nrm': np.array(nrm), 'ids': ids, 'plan_bbox': [*allp[0], *allp[1]], 'prichina': None}


def test_rovnyj_list_tozhdestvo():
    """опоры лежат на линиях плана (b == a): карта — тождество (≤ 0,01 px), лист заново — побайтно."""
    op = _op_izgib()
    op['b'] = op['a'].copy()
    for rezhim in ('afinnoe', 'podobie'):
        kt = V.karta(op, SHAPE, dict(RV, mls_rezhim=rezhim))
        yy, xx = np.mgrid[0:SHAPE[0], 0:SHAPE[1]]
        assert np.abs(kt['mapx'] - xx).max() < 0.01 and np.abs(kt['mapy'] - yy).max() < 0.01
        g = _sheet(None)
        assert np.abs(V.primenit(g, kt).astype(int) - g).max() <= 1
        assert V.predely_karty(kt, op, RV)['ok']


def test_izgib_opory_vozvrashchayutsya_i_polosy_pryamye():
    """изогнутый лист: карта проводит каждую опору в ≤ 1 см от своего места на листе; полосы после выпрямления прямые (≤ 1 % длины), до — нет (−контроль)."""
    op = _op_izgib()
    kt = V.karta(op, SHAPE, RV)
    # опоры: выпрямленный лист в точке a берёт исходный в точке f(a) — она должна быть на полосе b
    from scipy.interpolate import RegularGridInterpolator
    fx = RegularGridInterpolator((kt['ys'], kt['xs']), kt['fx'])
    fy = RegularGridInterpolator((kt['ys'], kt['xs']), kt['fy'])
    f = np.stack([fx(op['a'][:, ::-1]), fy(op['a'][:, ::-1])], 1)
    s = FIT['scale_px_per_unit_cm']
    err = np.abs(((f - op['b']) * op['nrm']).sum(1)).max()           # поперёк стены — то, что стена знает; вдоль — достроено по остальным
    assert err <= 1.0 * s, 'опоры вернулись не в ≤ 1 см: %.2f px (%.2f см)' % (err, err / s)
    Q = _bend(op['a'])                                                # и полное смещение — по известному изгибу (вдоль стены достроено по другим стенам)
    assert np.hypot(*(kt['b'] - Q).T).max() <= 4.5, 'достроенное смещение вдоль стены далеко от истины (изгиб 8–11 px): %.2f px' % np.hypot(*(kt['b'] - Q).T).max()   # у краёв стен достройка грубее — не больше половины изгиба
    g = _sheet(True)
    g2 = V.primenit(g, kt)
    assert V.predely_karty(kt, op, RV)['ok']
    for i, A, B, _kd in WALLS[:2] + WALLS[4:]:                  # длинные: w1 (гор.), w2 (верт.), w5, w6
        PA, PB = _px(A), _px(B)
        do = V.pryamizna(g, PA, PB, 10.0, RV)
        posle = V.pryamizna(g2, PA, PB, 10.0, RV)
        assert do is not None and posle is not None
        assert do[1] > 0.004 and do[1] > 3 * posle[1], '−контроль: изгиб виден до выпрямления и ≥ 3× больше, чем после (%s: до %.4f, после %.4f)' % (i, do[1], posle[1])
        assert posle[1] <= RV['pryamizna_max_dolya'], 'после выпрямления %s: %.3f' % (i, posle[1])


def test_mnogo_opor_malo_otkaz():
    """< 6 опор — отказ с причиной, остальное не считается."""
    plan = _plan(WALLS[:5])
    zh = _zh(WALLS[:5])
    op = V.opory(plan, plan, zh['steny'], FIT, RV)
    assert op['sten'] == 5 and op['prichina'] and 'опор мало' in op['prichina']
    plan6 = _plan()
    op6 = V.opory(plan6, plan6, _zh()['steny'], FIT, RV)
    assert op6['sten'] == 6 and op6['prichina'] is None
    assert len(op6['a']) == 6 * len(RV['tochki_na_stene']) and np.abs(op6['a'] - op6['b']).max() < 1e-9


def test_opory_tolko_poperyok_i_svoya_polosa():
    """опора: пара «полоса шага 1 ↔ линия Клода» отличается только поперёк стены; стена «по соседям» и «net» опорой не бывает."""
    plan0 = _plan()
    plan1 = copy.deepcopy(plan0)
    for w in plan1['levels'][0]['walls']:
        if w['id'] == 'w5':
            w['from'], w['to'] = [410.0, 0.0], [410.0, 600.0]     # шаг 1 подтянул вертикаль на 10 см
        if w['id'] == 'w6':
            w['from'], w['to'] = [0.0, 305.0], [800.0, 295.0]     # и повернул горизонталь
    zh = _zh()
    for r in zh['steny']:
        if r['id'] in ('w5', 'w6'):
            r.update(reshenie='podtyanuta', ochered='Б')
    op = V.opory(plan0, plan1, zh['steny'], FIT, RV)
    s = FIT['scale_px_per_unit_cm']
    ix = [j for j, k in enumerate(op['ids']) if k[1] == 'w5']
    dd = op['b'][ix] - op['a'][ix]
    assert np.allclose(dd[:, 0], 10.0 * s, atol=1e-6) and np.allclose(dd[:, 1], 0.0, atol=1e-6)
    zh2 = copy.deepcopy(zh)
    for r in zh2['steny']:
        if r['id'] == 'w5':
            r.update(reshenie='podtyanuta', ochered='по соседям')
        if r['id'] == 'w6':
            r.update(reshenie='net')
    op2 = V.opory(plan0, plan1, zh2['steny'], FIT, RV)
    assert {k[1] for k in op2['ids']} == {'w1', 'w2', 'w3', 'w4'} and op2['prichina']          # осталось 4 стены


def test_opory_odno_napravlenie_i_ohvat():
    """все опоры — горизонтали, или опоры собраны в углу листа — отказ с причиной."""
    plan = _plan()
    zh = _zh()
    for r in zh['steny']:
        if r['id'] in ('w2', 'w4', 'w5'):
            r['reshenie'] = 'net'
    r = V.opory(plan, plan, zh['steny'], FIT, dict(RV, opory_min=2, opory_napravlenij_min=2))
    assert r['prichina'] and 'одном направлении' in r['prichina']
    zh2 = _zh()
    wl = [('a', (0, 0), (200, 0), 'interior'), ('b', (0, 0), (200, 0), 'interior'), ('c', (0, 0), (0, 200), 'interior'), ('d', (0, 0), (0, 200), 'interior'),
          ('e', (0, 0), (200, 0), 'interior'), ('f', (0, 0), (0, 200), 'interior'), ('far', (700, 500), (700, 590), 'interior')]
    plan2 = _plan(wl)
    zh2 = _zh(wl)
    zh2['steny'][-1]['reshenie'] = 'net'                        # самая дальняя стена не опора: все опоры в углу
    r2 = V.opory(plan2, plan2, zh2['steny'], FIT, dict(RV, opory_dlina_min_cm=80.0))
    assert r2['prichina'] and 'не разнесены' in r2['prichina']


def test_storozh_karty_rastyagivayuschaya():
    """опоры, которые просят растянуть лист в 1,5 раза, — сторож локального масштаба режет, плавный изгиб проходит (−контроль)."""
    op = _op_izgib()
    kt_ok = V.karta(op, SHAPE, RV)
    assert V.predely_karty(kt_ok, op, RV)['ok']
    c = op['a'].mean(0)
    op2 = dict(op, b=np.where((np.arange(len(op['a'])) % 2 == 0)[:, None], c + (op['a'] - c) * 1.5, op['a']))
    kt2 = V.karta(op2, SHAPE, RV)
    pr = V.predely_karty(kt2, op2, RV)
    assert not pr['ok'] and pr['prichina']


def test_vykl_i_net_priznaka_plan_kak_est():
    """выключатель ВЫКЛ — «выключено», план шага 1 как есть (тот же объект); лист без признака фото/изгиб — «нет признака»."""
    plan = _plan()
    zh = _zh()
    g = _sheet(False)
    r = V.vypryamit_i_podtyanut(plan, g, FIT, dict(RV, vkl_vypryamlenie=False), {}, plan1=plan, zh1=zh)
    assert r['plan'] is plan and not r['prinyato'] and r['prichina'] == 'выключено'
    fake = types.SimpleNamespace(izgib_lista=lambda st, R: {'sten': 0, 'progib_cm': 0.0, 'est': False}, load_rules=lambda: {})
    orig = V._pod
    V._pod = lambda: fake
    try:
        r2 = V.vypryamit_i_podtyanut(plan, g, FIT, RV, {}, foto=False, plan1=plan, zh1=zh)
        assert r2['plan'] is plan and not r2['prinyato'] and r2['prichina'] == 'нет признака фото/изгиб'
    finally:
        V._pod = orig


def _stab(poteryat=None, forma=0, sdvig=None):
    """стаб podtyazhka: шаг 1 на выпрямленном листе — все стены «на месте» (кроме poteryat → net), у forma нарушений формы."""
    def podtyanut(plan, g, fit, R, zamorozheny=(), sheet=None):
        zh = _zh()
        for r in zh['steny']:
            if r['id'] == poteryat:
                r['reshenie'] = 'net'
        zh['svodka']['forma']['ugly_narusheno'] = [{'grad': 3.0}] * forma
        return plan, zh
    return types.SimpleNamespace(izgib_lista=lambda st, R: {'sten': 0, 'progib_cm': 0.0, 'est': False}, load_rules=lambda: {}, podtyanut=podtyanut)


def _vypr(fake, tmp_path, foto=True):
    plan, zh, g = _plan(), _zh(), _sheet(False)
    orig = V._pod
    V._pod = lambda: fake
    try:
        return V.vypryamit_i_podtyanut(plan, g, FIT, RV, {}, foto=foto, rabota=str(tmp_path), plan1=plan, zh1=zh)
    finally:
        V._pod = orig


def test_tsepochka_beryom(tmp_path):
    """ровный лист с признаком фото: опоры на местах → карта тождество, шаг 1 на выпрямленном, сторожа зелёные → берём."""
    r = _vypr(_stab(), tmp_path)
    assert r['prinyato'] and r['prichina'] is None and r['plan2'] is not None
    assert r['info']['svoih'] == [6, 6] and np.abs(r['g2'].astype(int) - _sheet(False)).max() <= 1
    assert (tmp_path / 'list-pryamoj.png').is_file()


def test_tsepochka_huzhe_po_svoej_linii(tmp_path):
    """после выпрямления одна стена перестала быть «на своей линии» — выпрямление для листа не берём (план шага 1)."""
    r = _vypr(_stab(poteryat='w5'), tmp_path)
    assert not r['prinyato'] and 'хуже по своей линии' in r['prichina'] and 'w5' in r['prichina']
    assert r['plan'] is r['plan1']


def test_mimo_lista_oslablenie_porog_a_potom_strogij(tmp_path):
    """шаг 1 «весь план мимо листа» (доля 0,39 при пороге 0,40) на фото: опоры — из прогона с ослабленным порогом; на выпрямленном листе долю считаем заново и порог прежний."""
    vyzovy = []

    def podtyanut(plan, g, fit, R, zamorozheny=(), sheet=None):
        vyzovy.append((R.get('ves_mimo_dolya_min'), fit.get('inliers_share_le_3px')))
        return plan, _zh()
    fake = types.SimpleNamespace(izgib_lista=lambda st, R: {'sten': 0, 'progib_cm': 0.0, 'est': False}, load_rules=lambda: {}, podtyanut=podtyanut,
                                 ink_dt=lambda g: g, share=lambda dt, p0, p1, tol, skip: 0.8)
    plan, g = _plan(), _sheet(False)
    zh_mimo = _zh(kak='net')
    zh_mimo['svodka']['prichiny'] = {'весь план мимо листа': 6}
    fit = dict(FIT, inliers_share_le_3px=0.39, residual_median_px=4.8)
    orig = V._pod
    V._pod = lambda: fake
    try:
        r = V.vypryamit_i_podtyanut(plan, g, fit, dict(RV, mimo_poslablenie=True, mimo_dolya_min=0.25), {'ves_mimo_dolya_min': 0.4, 'ves_mimo_ostatok_max_px': 7.0}, foto=True, rabota=str(tmp_path), plan1=plan, zh1=zh_mimo)
        assert vyzovy == [(0.25, 0.39), (0.4, 0.8)], vyzovy
        assert r['prinyato'] and r['info']['mimo']['svoih_oslablennyj'] == 6 and r['info']['mimo']['dolya_posle'] == 0.8
        vyzovy.clear()                                           # привязка действительно мимо листа (0,2 < 0,25) — не выпрямляем, шаг 1 заново не гоняем
        r2 = V.vypryamit_i_podtyanut(plan, g, dict(fit, inliers_share_le_3px=0.2), dict(RV, mimo_poslablenie=True, mimo_dolya_min=0.25), {'ves_mimo_dolya_min': 0.4, 'ves_mimo_ostatok_max_px': 7.0}, foto=True, rabota=str(tmp_path), plan1=plan, zh1=zh_mimo)
        assert not r2['prinyato'] and 'мимо листа' in r2['prichina'] and vyzovy == []
        r3 = V.vypryamit_i_podtyanut(plan, g, fit, dict(RV, mimo_poslablenie=True, mimo_dolya_min=0.25), {'ves_mimo_dolya_min': 0.4, 'ves_mimo_ostatok_max_px': 7.0}, foto=False, rabota=str(tmp_path), plan1=plan, zh1=zh_mimo)
        assert not r3['prinyato'] and r3['prichina'] == 'нет признака фото/изгиб' and vyzovy == []
    finally:
        V._pod = orig


def test_tsepochka_forma_huzhe(tmp_path):
    """нарушений формы стало больше (0 → 2) — не берём."""
    r = _vypr(_stab(forma=2), tmp_path)
    assert not r['prinyato'] and 'формы' in r['prichina'] and r['plan'] is r['plan1']


def _forma(metod, bend, tmp_path, **kw):
    """варианты Б/В до шага 1 (порог роста выставлен недостижимым — считаем карту и метрики): → res."""
    plan, g = _plan(), _sheet(bend)
    R = dict(V.load_rules(), vkl_forma_b=True, vkl_forma_v=True, forma_prirost_iou=9.0, **kw)
    return V.forma_i_podtyanut(plan, g, FIT, R, {}, foto=True, rabota=str(tmp_path), plan1=plan, zh1=_zh(), metod=metod)


def test_forma_vyklyucheno_po_umolchaniyu(tmp_path):
    """Б и В — выключены по умолчанию: план шага 1 как есть."""
    R = V.load_rules()
    assert R["vkl_forma_b"] is False and R["vkl_forma_v"] is False
    plan = _plan()
    r = V.forma_i_podtyanut(plan, _sheet(True), FIT, R, {}, foto=True, rabota=str(tmp_path), plan1=plan, zh1=_zh(), metod="B")
    assert r["plan"] is plan and not r["prinyato"] and r["prichina"] == "выключено" and r["g2"] is None


def test_forma_rovnyj_list_ne_beryom(tmp_path):
    """ровный лист, план уже на чернилах: при боевых порогах Б и В отказывают («форма не стала заметно похожей» или сторож) — план шага 1 как есть."""
    plan = _plan()
    for metod in ("B", "V"):
        R = dict(V.load_rules(), vkl_forma_b=True, vkl_forma_v=True)
        r = V.forma_i_podtyanut(plan, _sheet(False), FIT, R, {}, foto=True, rabota=str(tmp_path), plan1=plan, zh1=_zh(), metod=metod)
        assert not r["prinyato"] and r["plan"] is plan, (metod, r["prichina"])


def test_forma_izgib_Б_podtyagivaet(tmp_path):
    """лист с известным изгибом: после Б доля стен на чернилах и chamfer план→лист заметно лучше, чем у жёсткой привязки."""
    r = _forma("B", True, tmp_path)
    m0, m1 = r["info"]["metriki_do"], r["info"]["metriki_posle"]
    print("BEND", m0, m1)
    assert m1["dolya"] >= m0["dolya"] + 0.15 and m1["chamfer_plan_list"] <= 0.6 * m0["chamfer_plan_list"], (m0, m1)
