"""Подтяжка стен плана агента к линиям листа (T-20261130-podtyazhka-sten, план try-podtyazhka-sten-01 § 11; ответ советника 134; владелец TG 2865–2881).
Пары «хороший молчит / плохой ловит» и −контроли на синтетике tolshchina_sintez (листов в репозитории нет): лист рисуется по ВЕРНОМУ плану,
агент «ошибся» — стену сдвигаем в плане; Б должна вернуть ось к середине полосы, не тронуть верное и не двигать там, где полосе нельзя верить.
Плюс вшивка в конвейер /try (try_etazhi.podtyazhka_sten): оба выключателя ВЫКЛ — побайтно, сбой — план как есть."""
import copy
import json
import os
import sys
from types import SimpleNamespace

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podtyazhka as P  # noqa: E402
import test_tolshchina as TT  # noqa: E402
import tolshchina as T  # noqa: E402

RB = dict(P.load_rules(), vkl_a=False, vkl_b=True)


def _sdvig(plan, wid, dx):
    """агент нарисовал стену wid на dx см правее (вертикальные стены); концы соседей на её линии — туда же."""
    p = copy.deepcopy(plan)
    ws = p['levels'][0]['walls']
    x0 = next(w for w in ws if w['id'] == wid)['from'][0]
    for w in ws:
        for e in ('from', 'to'):
            if w['id'] == wid or (abs(w[e][0] - x0) < 1e-6 and w['from'][1] == w['to'][1]):
                w[e] = [w[e][0] + dx, w[e][1]]
    return p


def _x(plan, wid):
    w = next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)
    return (w['from'][0] + w['to'][0]) / 2.0


def _gon(plan, g, fit, R=RB, **kw):
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    p3, zh = P.podtyanut(p2, g, fit, R, **kw)
    return p2, p3, {r['id']: r for r in zh['steny']}, zh


def _list():
    return TT._list('zalivka', TT.TRUTH)


# ---------- выключатель ----------

def test_vyklyuchateli_v_repo_b_vkl_a_vykl():
    """С 01.12 в репозитории Б ВКЛ, А ВЫКЛ (директор по ответу 135, T-20261201-podtyazhka-b-vkl); откат Б — false в podtyazhka.json,
    остальные тесты выключатели подставляют сами."""
    R = P.load_rules()
    assert R['vkl_a'] is False and R['vkl_b'] is True and R['vkl_b_vida'] is False and R['vida_t_agent'] is False
    assert R['b_uverennost_min'] == 0.8                                  # порог ответа 135
    assert P.vklyucheno(R) == (False, True)
    R = dict(R, vkl_b=False)
    assert P.vklyucheno(dict(R, vkl_b='true')) == (False, False)       # не булево true — ВЫКЛ


def test_vykl_tot_zhe_plan():
    plan, g, fit = _list()
    plan = _sdvig(plan, 'p', 8)
    p3, zh = P.podtyanut(plan, g, fit, dict(P.load_rules(), vkl_a=False, vkl_b=False))
    assert p3 is plan and zh['svodka'].get('vyklyucheno') and P.stroka(zh['svodka']) == 'Подтяжка стен выключена'


# ---------- Б: хороший молчит / плохой ловит ----------

def test_b_vernyj_plan_ne_trogaem():
    """План агента совпадает с листом → ни одна стена не двинута, тот же объект."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(plan, g, fit)
    assert p3 is p2
    assert zh['svodka']['podtyanuto'] == 0 and zh['svodka']['na_meste'] >= 3, zh['svodka']


def test_b_peregorodka_k_seredine():
    """Перегородка нарисована на 8 см правее полосы → ось к середине (±2 см), остальные на месте."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(_sdvig(plan, 'p', 8), g, fit)
    assert by['p']['reshenie'] == 'podtyanuta', by['p']
    assert abs(_x(p3, 'p') - 300) <= 2.0, _x(p3, 'p')
    assert {i for i, r in by.items() if r['reshenie'] == 'podtyanuta'} == {'p'}
    assert 'подтянуты к линиям листа: 1 из' in P.stroka(zh['svodka'])
    assert 0.0 <= by['p']['uv'] <= 1.0


def test_b_naruzhnaya_s_sosedyami():
    """Наружная стена на 10 см внутрь → к середине, концы соседей n/s по пересечению осей; привязка листа (fit) не меняется."""
    plan, g, fit = _list()
    fit0 = copy.deepcopy(fit)
    p2, p3, by, zh = _gon(_sdvig(plan, 'e', -10), g, fit)
    assert by['e']['reshenie'] == 'podtyanuta', by['e']
    assert abs(_x(p3, 'e') - 600) <= 2.0
    n = next(w for w in p3['levels'][0]['walls'] if w['id'] == 'n')
    assert abs(n['to'][0] - _x(p3, 'e')) <= 0.5
    assert fit == fit0


def test_b_vtoraya_liniya_ne_dvigaem():
    """Плохой ловит: два пика близкой высоты (полоса и такая же рядом) → уверенность мала, «вторая линия рядом»."""
    D = np.zeros(120)
    D[40:52] = 100.0
    D[64:76] = 100.0
    _xs, _sc, _x1, uv, p2 = P.krivaya(D, 60.0, 12.0, 5.0, 'zalivka', 100.0, RB)
    assert uv < RB['b_uverennost_min'] and p2 >= RB['b_dva_pika'], (uv, p2)
    D1 = np.zeros(120)
    D1[54:66] = 100.0                                                  # −контроль: одна полоса → уверенность высокая, пик у середины
    _xs, _sc, x1, uv1, _p = P.krivaya(D1, 60.0, 12.0, 5.0, 'zalivka', 100.0, RB)
    assert uv1 >= 0.9 and abs(x1) <= 0.6, (uv1, x1)


def test_b_obmanka_na_liste_ne_portit():
    """Рядом с перегородкой — такая же линия-обманка; стена стоит верно → не уезжает к обманке."""
    plan, g, fit = _list()
    g = g.copy()
    ox, oy = fit['shift_px']
    x = int(round(ox + 300 + 20))
    g[int(oy) + 40:int(oy) + 360, x - 6:x + 6] = 0
    p2, p3, by, zh = _gon(plan, g, fit)
    assert abs(_x(p3, 'p') - 300) <= 1.0, by['p']


def test_b_bez_vorot_ne_dvigaem():
    """−контроль ворот: толщина не измерена (thickness_px_ok нет) → Б не двигает, причина в строке."""
    plan, g, fit = _list()
    p2, _ = T.tolshchina_v_plan(_sdvig(plan, 'p', 8), g, fit)
    for w in p2['levels'][0]['walls']:
        if w['id'] == 'p':
            w['thickness_px_ok'] = False
    p3, zh = P.podtyanut(p2, g, fit, RB)
    by = {r['id']: r for r in zh['steny']}
    assert p3 is p2 and by['p']['prichina'] == P.NE_IZMERENA


def test_b_storozh_tolshchiny_vida():
    """−контроль сторожа: замер толщины наружной стены не как у остальных наружных (склейка с соседней линией) → не двигаем."""
    plan, g, fit = _list()
    p2, _ = T.tolshchina_v_plan(_sdvig(plan, 'e', -10), g, fit)
    for w in p2['levels'][0]['walls']:
        if w['id'] == 'e':
            w['thickness_px'] = 0.5
    p3, zh = P.podtyanut(p2, g, fit, RB)
    by = {r['id']: r for r in zh['steny']}
    assert by['e']['reshenie'] == 'net' and 'того же вида' in by['e']['prichina'], by['e']


def test_b_dovorot_ne_dvigaem():
    """Стена нарисована с наклоном к полосе (нужен доворот) → не двигаем сдвигом."""
    plan, g, fit = _list()
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        if w['id'] == 'p':
            w['to'] = [325, 400]
    p2, p3, by, zh = _gon(p, g, fit)
    assert by['p']['reshenie'] != 'podtyanuta', by['p']


def test_b_zamorozhennye_ne_trogaem():
    """Стену двигал человек (шаг Б правок) → его цифры главнее, не трогаем."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(_sdvig(plan, 'p', 8), g, fit, zamorozheny={'p'})
    assert p3 is p2 and 'человек' in by['p']['prichina']


def test_ves_plan_mimo_lista():
    """Привязка листа плохая (мало совпадений) → ничего не двигаем: «весь план мимо листа» (двигать весь план — не наша задача)."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(_sdvig(plan, 'p', 8), g, dict(fit, inliers_share_le_3px=0.2))
    assert p3 is p2 and by['p']['prichina'] == 'весь план мимо листа'


def _s_komnatoj(plan, s_podpisyu):
    p = copy.deepcopy(plan)
    x = _x(p, 'p')
    p['levels'][0]['rooms'] = [{'id': 'r1', 'polygon': [[0, 0], [x, 0], [x, 400], [0, 400]]}]
    if s_podpisyu:
        a = P._vnutri(p, 0.01)[(0, 0)][0]
        p['levels'][0]['rooms'][0]['area'] = a / 1e-4                  # подпись = площадь, как нарисовал агент (сдвиг портит её)
    return p


def test_sudya_ploshchadej_otmenyaet():
    """Плохой ловит: подпись площади совпадает с планом агента, сдвиг уводит площадь от подписи → отмена, причина «площадь ушла от подписи»."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(_s_komnatoj(_sdvig(plan, 'p', 8), True), g, fit)
    assert p3 is p2 and by['p']['prichina'] == 'площадь ушла от подписи', by['p']


def test_sudya_bez_podpisi_kontrol():
    """−контроль судьи: та же комната без подписи → стена подтянута, комната едет со стеной."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(_s_komnatoj(_sdvig(plan, 'p', 8), False), g, fit)
    assert by['p']['reshenie'] == 'podtyanuta'
    xs = sorted({pt[0] for pt in p3['levels'][0]['rooms'][0]['polygon']})
    assert abs(xs[-1] - _x(p3, 'p')) <= 0.5, xs


def test_sverka_formy():
    """Сверка с исходным планом: то же — пусто; повёрнутая стена и стена дальше предела — ловит."""
    plan, _g, _f = _list()
    R = P.load_rules()
    assert P.sverka_formy(plan, copy.deepcopy(plan), 1.0, {}, R) == []
    p = copy.deepcopy(plan)
    p['levels'][0]['walls'][4]['to'] = [320, 400]
    assert any('направление' in why for _l, _i, why in P.sverka_formy(plan, p, 1.0, {(0, 'p'): 30.0}, R))
    p = _sdvig(plan, 'p', 12)
    why = [w for _l, i, w in P.sverka_formy(plan, p, 1.0, {(0, 'p'): 10.0}, R) if i == 'p']
    assert why == ['ушла поперёк дальше предела'], why
    assert not [w for _l, i, w in P.sverka_formy(plan, p, 1.0, {(0, 'p'): 12.0}, R) if i == 'p']


def test_b_soglasie_krivoj_i_sechenij(monkeypatch):
    """Плохой ловит: пик кривой ушёл от середины сечений на 6 см → «кривая и сечения не согласны», не двигаем; −контроль: b_soglasie_nuzhno false → двигаем."""
    plan, g, fit = _list()
    k0 = P.krivaya

    def kriv_mimo(*a, **kw):
        xs, sc, x1, uv, p2 = k0(*a, **kw)
        return xs, sc, x1 + 6.0, uv, p2
    monkeypatch.setattr(P, 'krivaya', kriv_mimo)
    p2, p3, by, zh = _gon(_sdvig(plan, 'p', 8), g, fit)
    assert by['p']['reshenie'] == 'net' and by['p']['prichina'] == 'кривая и сечения не согласны', by['p']
    p2, p3, by, zh = _gon(_sdvig(plan, 'p', 8), g, fit, R=dict(RB, b_soglasie_nuzhno=False))
    assert by['p']['reshenie'] == 'podtyanuta' and abs(_x(p3, 'p') - 300) <= 2.0, by['p']


def _plan_s_dveryu():
    """Перегородка из двух соосных кусков: p1 — сплошная полоса, p2 — почти вся дверь (проём 120 из 150 см)."""
    p = TT._plan()
    ws = [w for w in p['levels'][0]['walls'] if w['id'] != 'p']
    ws += [{'id': 'p1', 'from': [300, 0], 'to': [300, 250], 'kind': 'interior', 'thickness': 15},
           {'id': 'p2', 'from': [300, 250], 'to': [300, 400], 'kind': 'interior', 'thickness': 15}]
    p['levels'][0]['walls'] = ws
    p['levels'][0]['openings'].append({'id': 'd1', 'wall': 'p2', 'offset': 15, 'width': 120, 'type': 'door'})
    return p


def test_b_soosnaya_s_proemami_ne_edet():
    """Плохой ловит: соосный кусок без своего замера, почти весь в проёмах (линия двери), за полосой соседа не едет — цепочка стоит;
    −контроль: cep_proemy_dolya > 1 → цепочка едет (правило и держит)."""
    import tolshchina_sintez as SZ
    plan = _plan_s_dveryu()
    truth = dict(TT.TRUTH, p1=0.12, p2=0.12)
    img, _, (ox, oy) = SZ.render(plan, 'zalivka', TT.S, truth, 7)
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    fit = {'scale_px_per_unit_cm': TT.S, 'shift_px': [ox, oy]}
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        if w['id'] in ('p1', 'p2'):
            w['from'] = [w['from'][0] + 8, w['from'][1]]
            w['to'] = [w['to'][0] + 8, w['to'][1]]
    p2, p3, by, zh = _gon(p, g, fit)
    assert by['p1']['reshenie'] == 'net' and 'проёмы' in by['p1']['prichina'], by['p1']
    assert p3 is p2
    p2, p3, by, zh = _gon(p, g, fit, R=dict(RB, cep_proemy_dolya=1.01))
    assert by['p1']['reshenie'] == 'podtyanuta' and by['p2']['reshenie'] == 'podtyanuta', (by['p1'], by['p2'])


def test_ustojchivaya_pryamaya_vybros():
    """Устойчивая прямая сечений: треть выбросов не уводит линию."""
    x = np.arange(30, dtype=float)
    c = 0.0 * x + 5.0
    c[::3] = 15.0
    k, b, m = P.ustojchivaya_pryamaya(x, c, 1.0, 200)
    assert abs(k) < 1e-6 and abs(b - 5.0) < 1e-6 and m.sum() == 20


# ---------- Б-вида: толщина вида листа для стен без ok (план § 12, ответ 138, T-20261201-tolshchina-vida) ----------

RV = dict(RB, vkl_b_vida=True)


def _bez_ok(plan, g, fit, ids):
    """замер толщины, затем у стен ids — «не измерена» (как короткая на фото или ось на грани штриховки)."""
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    for w in p2['levels'][0]['walls']:
        if w['id'] in ids:
            w['thickness_px_ok'] = False
    return p2


def _vida_list(stil='shtrihovka', ext=0.45):
    return TT._list(stil, dict(TT.TRUTH, n=ext, e=ext, s=ext, w=ext))


def test_vida_shtrihovka_45_os_na_grani_k_seredine():
    """Плохой ловит: заштрихованная наружная 45 см, ось агента на внутренней грани (−22 см), своего ok нет → ветка вида ставит ось на середину;
    −контроль: vkl_b_vida ВЫКЛ → стена стоит, «толщина не измерена»."""
    plan, g, fit = _vida_list()
    p2 = _bez_ok(_sdvig(plan, 'e', -22), g, fit, {'e'})
    p3, zh = P.podtyanut(p2, g, fit, RV)
    by = {r['id']: r for r in zh['steny']}
    assert by['e']['reshenie'] == 'podtyanuta' and by['e'].get('vida'), by['e']
    assert abs(_x(p3, 'e') - 600) <= 2.5, _x(p3, 'e')
    assert abs(by['e']['t_cm'] - 45) <= 4, by['e']
    assert zh['svodka']['tolshchina_vida']['0']['exterior']['za'] >= 3
    p3, zh = P.podtyanut(p2, g, fit, RB)
    assert p3 is p2 and {r['id']: r for r in zh['steny']}['e']['prichina'] == P.NE_IZMERENA


def test_vida_ok_stena_idet_staroj_vetkoj():
    """Хороший молчит: у стены свой ok → ветка вида её не берёт (старая Б, без метки vida); верные стены на месте."""
    plan, g, fit = _list()
    p2, p3, by, zh = _gon(_sdvig(plan, 'p', 8), g, fit, R=RV)
    assert by['p']['reshenie'] == 'podtyanuta' and not by['p'].get('vida'), by['p']
    assert {i for i, r in by.items() if r['reshenie'] == 'podtyanuta'} == {'p'}


def test_vida_vernaya_stena_ne_trogaem():
    """Хороший молчит: стена без ok стоит на середине → «на месте», план тот же."""
    plan, g, fit = _vida_list()
    p2 = _bez_ok(plan, g, fit, {'e'})
    p3, zh = P.podtyanut(p2, g, fit, RV)
    assert p3 is p2 and {r['id']: r for r in zh['steny']}['e']['reshenie'] == 'na_meste'


def test_vida_malo_sten_vida():
    """Плохой ловит: внутренняя стена одна на листе (вида < 3 стен) → толщина вида не применена, причина в журнале, стена стоит."""
    plan, g, fit = _list()
    p2 = _bez_ok(_sdvig(plan, 'p', 8), g, fit, {'p'})
    p3, zh = P.podtyanut(p2, g, fit, RV)
    by = {r['id']: r for r in zh['steny']}
    assert p3 is p2 and by['p']['prichina'] == P.NE_IZMERENA_VIDA and 'стен вида' in by['p']['vida_detal'], by['p']


def test_vida_klass_ne_na_linii_ne_berem():
    """Плохой ловит: стена по walls.csv не «на линии» (двойная/мимо) → ветка вида её не берёт; −контроль: класс «на линии» → подтянута."""
    plan, g, fit = _vida_list()
    p2 = _bez_ok(_sdvig(plan, 'e', -22), g, fit, {'e'})
    p3, zh = P.podtyanut(p2, g, fit, RV, klassy={'e': 'мимо'})
    assert p3 is p2 and {r['id']: r for r in zh['steny']}['e']['prichina'] == P.NE_IZMERENA
    p3, zh = P.podtyanut(p2, g, fit, RV, klassy={'e': P.VIDA_KLASS})
    assert {r['id']: r for r in zh['steny']}['e']['reshenie'] == 'podtyanuta'


def test_vida_sporit_s_ok_ne_primenyaem():
    """Плохой ловит (ответ 138 п. 1б): ≥ 3 ok-стены вида с медианой 25 см, а толщина вида листа 45 → спорят больше 30 % → не применяем, строка в журнал."""
    plan, g, fit = _vida_list()
    p2 = _bez_ok(_sdvig(plan, 'e', -22), g, fit, {'e'})
    for w in p2['levels'][0]['walls']:
        if w['id'] in ('n', 's', 'w'):
            w.update(thickness_px=0.25, thickness_px_ok=True)
    p3, zh = P.podtyanut(p2, g, fit, RV)
    e = {r['id']: r for r in zh['steny']}['e']
    assert e['reshenie'] != 'podtyanuta' and e['prichina'] == P.NE_IZMERENA_VIDA and 'спорит' in e['vida_detal'], e


def _kr(pik, forma='zalivka', ts=None):
    """кривая стены по t: треугольник с пиком в pik."""
    ts = ts or [float(t) for t in range(6, 71)]
    return {t: (max(0.0, 1.0 - abs(t - pik) / 10.0), forma) for t in ts}


def test_vida_storozh_t():
    """Сторож толщины вида: хороший — 30 см у наружных применяется; плохой — край сетки (69), вне вида (60 у наружных, 40 у внутренних), стен < 3, «за» < 3."""
    R = RV
    ok = P.tolshchina_vida_lista({'exterior': [_kr(30), _kr(31), _kr(29)]}, {}, R)['exterior']
    assert ok['t_cm'] in (29.0, 30.0, 31.0) and ok['forma'] == 'zalivka' and ok['za'] == 3, ok
    assert 'ne_primenena' in P.tolshchina_vida_lista({'exterior': [_kr(69)] * 3}, {}, R)['exterior']
    assert 'ne_primenena' in P.tolshchina_vida_lista({'exterior': [_kr(60)] * 3}, {}, R)['exterior']
    assert 'ne_primenena' in P.tolshchina_vida_lista({'interior': [_kr(40)] * 3}, {}, R)['interior']
    assert 'ne_primenena' in P.tolshchina_vida_lista({'exterior': [_kr(30)] * 2}, {}, R)['exterior']
    raznye = [_kr(30), _kr(30), _kr(50), _kr(12), _kr(12)]                # главный пик суммы есть, но за него < 3 стен
    r = P.tolshchina_vida_lista({'exterior': raznye}, {}, R)['exterior']
    assert 'ne_primenena' in r, r
    assert 'ne_primenena' in P.tolshchina_vida_lista({'exterior': [_kr(30)] * 3}, {'exterior': 0.20}, R)['exterior']
    assert 'forma' in P.tolshchina_vida_lista({'exterior': [_kr(30)] * 3}, {'exterior': 0.28}, R)['exterior']


def _st(s=2.0):
    topx, s_ = T.to_px_fn({'scale_px_per_unit_cm': s, 'shift_px': [0.0, 0.0]})
    return P.Stena(topx, s_, np.array([0.0, 0.0]), np.array([0.0, 300.0]))


def _prof(st, t_cm, c_cm, D0=100.0):
    """профиль: полоса толщины t_cm с серединой в c_cm от оси (знак — по нормали стены)."""
    half = 120
    D = np.zeros(2 * half + 1)
    x0 = half + st.sign * c_cm * st.s
    a, b = int(round(x0 - t_cm * st.s / 2)), int(round(x0 + t_cm * st.s / 2))
    D[max(0, a):b] = D0
    return D, half, 20


def test_vida_vorota_sdviga():
    """Ворота ветки вида (решение директора к ответу 138 п. 3): предел min(T/2 + 5, 0,75·T).
    Хороший молчит: w_bath_r a1-072608 — сдвиг 17,5 при T 25,9 проходит (предел 17,95). Плохой ловит: «с грани на грань» (сдвиг ≈ T) при T 8, 10, 25, 45 — нет."""
    assert abs(P.predel_vida(25.9, RV) - 17.95) < 1e-6 and P.predel_vida(25.9, RV) >= 17.5
    for T_ in (8.0, 10.0, 25.0, 45.0):
        assert P.predel_vida(T_, RV) < T_, T_
    st = _st()
    for c in (17.5, -17.5):
        r = P.predlozhenie_b_vida(st, _prof(st, 25.9, c), {'t_cm': 25.9, 'forma': 'zalivka'}, RV)
        assert r['reshenie'] == 'dvigat' and abs(abs(r['d_cm']) - 17.5) <= 1.0 and r['vida'], r
    for T_ in (8.0, 10.0, 25.0, 45.0):
        r = P.predlozhenie_b_vida(st, _prof(st, T_, T_), {'t_cm': T_, 'forma': 'zalivka'}, RV)
        assert r['reshenie'] != 'dvigat', (T_, r)


def test_vida_dve_polosy_ne_dvigaem():
    """Плохой ловит: на профиле две полосы толщины T по обе стороны оси (стена и обманка той же ширины) → уверенность мала, не двигаем;
    −контроль: одна полоса → двигаем."""
    st = _st()
    D, half, n = _prof(st, 12.0, 8.0)
    D2, _h, _n = _prof(st, 12.0, -8.0)
    r = P.predlozhenie_b_vida(st, (np.maximum(D, D2), half, n), {'t_cm': 12.0, 'forma': 'zalivka'}, RV)
    assert r['reshenie'] == 'net' and r['uv'] < RV['vida_uverennost_min'], r
    r = P.predlozhenie_b_vida(st, (D, half, n), {'t_cm': 12.0, 'forma': 'zalivka'}, RV)
    assert r['reshenie'] == 'dvigat', r


def test_vida_t_agenta_odna_peregorodka():
    """Владелец TG 2908: толщины вида на листе нет (перегородка одна) → T — толщина стены у агента (15 см) ±30 %, подтверждённая полосой листа (12 см),
    ось к середине. −контроль: `vida_t_agent` ВЫКЛ → стоит («толщина вида не применена»); плохой ловит: у агента 30 см, а полоса 12 — не берём."""
    plan, g, fit = _list()
    p2 = _bez_ok(_sdvig(plan, 'p', 8), g, fit, {'p'})
    p3, zh = P.podtyanut(p2, g, fit, dict(RV, vida_t_agent=True))
    p_ = {r['id']: r for r in zh['steny']}['p']
    assert p_['reshenie'] == 'podtyanuta' and p_.get('vida_agent') and abs(p_['t_cm'] - 12) <= 3, p_
    assert abs(_x(p3, 'p') - 300) <= 2.0, _x(p3, 'p')
    p3, zh = P.podtyanut(p2, g, fit, RV)
    assert p3 is p2 and {r['id']: r for r in zh['steny']}['p']['prichina'] == P.NE_IZMERENA_VIDA
    for w in p2['levels'][0]['walls']:
        if w['id'] == 'p':
            w['thickness'] = 30
    p3, zh = P.podtyanut(p2, g, fit, dict(RV, vida_t_agent=True))
    p_ = {r['id']: r for r in zh['steny']}['p']
    assert p3 is p2 and 'по толщине агента' in p_['vida_detal'], p_


def test_vida_obmanka_u_seroj_steny():
    """Плохой ловит (стенд с обманками 01.12): светло-серая стена 25 см стоит верно, в 2 см от её края — тёмная линия-обманка (подоконник, край мебели),
    лист размыт → стена не уезжает к обманке. −контроль: широкие края образца (0,5 толщины, как у Б) — уезжает на 3+ см (поэтому у вида свои `vida_kraj_dolya`)."""
    st = _st()
    D, half, n = _prof(st, 25.0, 0.0, D0=25.0)
    x = int(round(half + st.sign * (12.5 + 2.0 + 0.5) * st.s))
    D[x:x + 3] = 100.0
    k = np.exp(-0.5 * (np.arange(-5, 6) / 1.5) ** 2)
    D = np.convolve(D, k / k.sum(), mode='same')
    vd = {'t_cm': 25.0, 'forma': 'zalivka'}
    r = P.predlozhenie_b_vida(st, (D, half, n), vd, RV)
    assert r['reshenie'] != 'dvigat' or abs(r['d_cm']) < 2.0, r
    r0 = P.predlozhenie_b_vida(st, (D, half, n), vd, dict(RV, vida_kraj_dolya=0.5, vida_pik_min=0.0))
    assert r0['reshenie'] == 'dvigat' and abs(r0['d_cm']) >= 3.0, r0


def test_vida_fasad_za_ok_soosnoj(monkeypatch):
    """Фасад (ответ 138 п. 2, Воронеж w1–w4): наружная из двух соосных кусков, у e1 свой ok, у e2 нет; ветка вида у e2 «врёт» на 6 см.
    Хороший молчит: e2 не голосует, идёт за e1 — цепочка подтянута вместе к середине. −контроль: без правила кусок вида спорил бы («соосные не согласны»)."""
    plan, g, fit = _vida_list('zalivka', 0.30)
    p = copy.deepcopy(plan)
    ws = [w for w in p['levels'][0]['walls'] if w['id'] != 'e']
    ws += [{'id': 'e1', 'from': [600, 0], 'to': [600, 200], 'kind': 'exterior', 'thickness': 40},
           {'id': 'e2', 'from': [600, 200], 'to': [600, 400], 'kind': 'exterior', 'thickness': 40}]
    p['levels'][0]['walls'] = ws
    for w in ws:
        for e in ('from', 'to'):
            if abs(w[e][0] - 600) < 1e-6:
                w[e] = [590.0, w[e][1]]
    p2 = _bez_ok(p, g, fit, {'e2'})
    assert next(w for w in p2['levels'][0]['walls'] if w['id'] == 'e1').get('thickness_px_ok') is True
    b0 = P.predlozhenie_b_vida

    def vret(st, prof, vida, R):
        r = b0(st, prof, vida, R)
        if r.get('reshenie') == 'dvigat':
            r = dict(r, d_cm=r['d_cm'] + 6.0)
        return r
    monkeypatch.setattr(P, 'predlozhenie_b_vida', vret)
    p3, zh = P.podtyanut(p2, g, fit, RV)
    by = {r['id']: r for r in zh['steny']}
    assert by['e1']['reshenie'] == 'podtyanuta' and by['e2']['reshenie'] == 'podtyanuta', (by['e1'], by['e2'])
    for wid in ('e1', 'e2'):
        assert abs(_x(p3, wid) - 600) <= 2.0, (wid, _x(p3, wid))


# ---------- вшивка в конвейер /try ----------

def _mk(tmp_path, vkl_b, dx=8):
    import try_etazhi as TE
    plan, g, fit = _list()
    plan, _ = T.tolshchina_v_plan(_sdvig(plan, 'p', dx), g, fit)
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    pc, fp, sh = opus / 'plan-clean.json', opus / 'overlay' / 'fit.json', tmp_path / 'sheet.png'
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    fit['sheet_px'] = [int(g.shape[1]), int(g.shape[0])]
    fp.write_text(json.dumps(fit), encoding='utf-8')
    cv2.imwrite(str(sh), g)
    sw = tmp_path / 'podtyazhka.json'
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=vkl_b)), encoding='utf-8')
    return TE, SimpleNamespace(wd=str(tmp_path), sheet=sh), {'plan': str(pc), 'fit': str(fp)}, pc, fp, sw


def test_provodka_vykl_pobaitno(tmp_path):
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, False)
    before = [x.read_bytes() for x in (pc, fp, ctx.sheet)]
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw) is None
    assert [x.read_bytes() for x in (pc, fp, ctx.sheet)] == before
    assert sorted(x.name for x in pc.parent.iterdir()) == ['overlay', 'plan-clean.json']
    assert TE.podtyazhka_vkl(tmp_path / 'net.json') == (False, False)


def test_provodka_vkl_pishet_i_povtor_ne_tyanet_dvazhdy(tmp_path):
    """ВКЛ → план переписан, вход — в plan-clean.do-podtyazhki.json, журнал со строкой; fit не тронут; повтор даёт тот же план."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    raw, fraw = pc.read_bytes(), fp.read_bytes()
    zh = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    assert zh and zh['svodka']['podtyanuto'] >= 1, zh
    assert (pc.parent / 'plan-clean.do-podtyazhki.json').read_bytes() == raw and fp.read_bytes() == fraw
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert j['stroka'].startswith('Стены подтянуты') and any(r['id'] == 'p' and r['reshenie'] == 'podtyanuta' for r in j['steny'])
    one = pc.read_bytes()
    TE.podtyazhka_sten(ctx, col, None, switch=sw)
    assert pc.read_bytes() == one and (pc.parent / 'plan-clean.do-podtyazhki.json').read_bytes() == raw


def test_provodka_zamorozhennye_iz_ruk(tmp_path):
    """Стены из цепочки шага Б правок человека (ruki.zh.shag_b) не двигаем."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    raw = pc.read_bytes()
    ruki = {'fit': str(fp), 'zh': {'shag_b': {'sdvigi': [{'cepochka': ['p']}]}}}
    TE.podtyazhka_sten(ctx, col, ruki, switch=sw)
    assert pc.read_bytes() == raw


def test_provodka_vida_klassy_iz_walls_csv(tmp_path):
    """Шаг /try с vkl_b_vida: нет overlay/walls.csv — ветка вида на листе не включается (Б как была, не падает); есть — классы переданы, толщина вида в журнале."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_b_vida=True)), encoding='utf-8')
    raw = pc.read_bytes()
    zh = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    assert zh and zh['svodka']['podtyanuto'] >= 1 and 'tolshchina_vida' not in zh['svodka'], zh['svodka']
    pc.write_bytes(raw)
    (pc.parent / 'podtyazhka.json').write_text('{}', encoding='utf-8')
    (fp.parent / 'walls.csv').write_text('стена,класс\n' + ''.join('%s,на линии\n' % w for w in ('n', 'e', 's', 'w', 'p')), encoding='utf-8')
    zh = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    assert zh and 'tolshchina_vida' in zh['svodka'], zh['svodka']


def test_provodka_sboj_plan_kak_est(tmp_path):
    """Сбой (битый лист / нет привязки) → None, план побайтно."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    raw = pc.read_bytes()
    ctx.sheet.write_bytes(b'not a png')
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw) is None
    fp.unlink()
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw) is None
    assert pc.read_bytes() == raw


def test_vyhod_bez_numpy_v_zhurnale(tmp_path):
    """Журнал пишется обычным JSON (без типов numpy) — читается сервером."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    TE.podtyazhka_sten(ctx, col, None, switch=sw)
    with open(pc.parent / 'podtyazhka.json', encoding='utf-8') as fh:
        assert isinstance(json.load(fh)['svodka']['podtyanuto'], int)
