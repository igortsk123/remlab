"""Подтяжка стен плана агента к линиям листа (T-20261130-podtyazhka-sten, план try-podtyazhka-sten-01 § 11; ответ советника 134; владелец TG 2865–2881).
Пары «хороший молчит / плохой ловит» и −контроли на синтетике tolshchina_sintez (листов в репозитории нет): лист рисуется по ВЕРНОМУ плану,
агент «ошибся» — стену сдвигаем в плане; Б должна вернуть ось к середине полосы, не тронуть верное и не двигать там, где полосе нельзя верить.
Плюс вшивка в конвейер /try (try_etazhi.podtyazhka_sten): оба выключателя ВЫКЛ — побайтно, сбой — план как есть."""
import copy
import math
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podtyazhka as P  # noqa: E402
import polosa as PL  # noqa: E402
import test_tolshchina as TT  # noqa: E402
import tolshchina as T  # noqa: E402


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _plastilin_vykl(tmp_path, monkeypatch):
    """Эти тесты проверяют шаг подтяжки/поиска как есть (синтетика, «побайтно»): пластилин (T-20261202-plastilin, в правилах ВКЛ) здесь явно ВЫКЛ — он двигал бы стены, которые тест не ждёт."""
    import plastilin as _pl
    f = tmp_path / "_plastilin-off.json"
    f.write_text(json.dumps(dict(_pl.load_rules(), vkl_plastilin=False)), encoding="utf-8")
    monkeypatch.setattr(_pl, "RULES_PATH", f)

RB = dict(P.load_rules(), vkl_a=False, vkl_b=True, vkl_b_polosa=False, izgib_lista=True, izgib_soosnye=True)  # основа тестов не зависит от боевых выключателей (с 01.12 полоса ВКЛ, изгиб ВЫКЛ на /try)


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
    assert R['vkl_a'] is False and R['vkl_b'] is False and R['vkl_b_vida'] is False and R['vida_t_agent'] is False and R["vkl_b_polosa"] is False and R["vkl_shag0"] is False and R["izgib_lista"] is False and R["izgib_soosnye"] is False
    assert R['b_uverennost_min'] == 0.8                                  # порог ответа 135
    assert P.vklyucheno(R) == (False, False)                           # с 07.12 Б ВЫКЛ (T-20261207-28, владелец TG 4404)
    assert P.vklyucheno(dict(R, vkl_b=True)) == (False, True)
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
    return TE, SimpleNamespace(wd=str(tmp_path), sheet=sh, vdir=Path(TE.__file__).parent / 'etazhi' / 'steny' / 'work'), {'plan': str(pc), 'fit': str(fp)}, pc, fp, sw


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


@pytest.mark.parametrize('vkl,dolya,zovut', [
    (True, 0.2, False),        # ВКЛ + привязка «мимо» — пластилин не зовётся
    (False, 0.2, True),        # ВЫКЛ — как раньше: зовётся и на «мимо»
    (True, 1.0, True),         # ВКЛ, привязка в порядке — зовётся
])
def test_provodka_plastilin_ne_pri_mimo(tmp_path, monkeypatch, vkl, dolya, zovut):
    """T-20261204-21 (TG 4826): подтяжка сказала «весь план мимо листа» — пластилин стены не двигает (выключатель vkl_plastilin_ne_pri_mimo)."""
    import plastilin as PLS
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    _kak_skan(ctx.sheet)
    _mesto(monkeypatch)
    fp.write_text(json.dumps(dict(json.loads(fp.read_text(encoding='utf-8')), inliers_share_le_3px=dolya)), encoding='utf-8')
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=vkl)), encoding='utf-8')
    pls = tmp_path / 'plastilin-on.json'
    pls.write_text(json.dumps(dict(PLS.load_rules(PLS.RULES_PATH), vkl_plastilin=True)), encoding='utf-8')
    vyzovy = []

    def shpion(plan, g, fit, R=None, Rp=None, bez=(), polosy=None):     # «пластилин», который всегда что-то двигает: видно, звали ли
        vyzovy.append(plan)
        p2 = copy.deepcopy(plan)
        p2['dvigal_plastilin'] = True
        return p2, {'svodka': {'na_linii_do': 0, 'na_linii_posle': 1, 'vsego': 5, 'tyanetsya': 1, 'otkat': 0}, 'steny': []}

    monkeypatch.setattr(PLS, 'plastilin', shpion)
    raw = pc.read_bytes()
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw, pl_switch=pls)
    plan = json.loads(pc.read_text(encoding='utf-8'))
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert (len(vyzovy) == 1) is zovut and plan.get('dvigal_plastilin', False) is zovut
    assert (pc.parent / 'plastilin.json').is_file() is zovut
    assert ('весь план мимо листа' in j['svodka']['prichiny']) is (dolya < P.load_rules()['ves_mimo_dolya_min'])
    if zovut:
        assert 'propusk' not in j['plastilin']
    else:                                                               # план — ровно после подтяжки (на «мимо» она стен не трогает — вход побайтно)
        assert j['plastilin'] == {'propusk': 'весь план мимо листа'} and pc.read_bytes() == raw


def test_plastilin_ne_pri_mimo_vykl_v_pravilah():
    assert P.load_rules()['vkl_plastilin_ne_pri_mimo'] is False


def _kak_skan(sheet):
    """Края линий мягкие, как на скане: на листе ровно из двух тонов порог Оцу подгонки даёт пустую маску чернил."""
    import cv2
    assert cv2.imwrite(str(sheet), cv2.GaussianBlur(cv2.imread(str(sheet), cv2.IMREAD_GRAYSCALE), (3, 3), 0))


def _mesto(monkeypatch, est=True, prichina=None, **chisla):
    """Замер места подменён (его самого проверяет test_mesto_plana): → список планов, на которых звали. `est` — ответ мерки по граням, `chisla` — свои доли."""
    import mesto_plana as MP
    zvali = []

    def merka(plan, sheet, fit, snap_dir, out_dir, py=None, timeout_s=900):
        zvali.append(plan)
        na = None if est is None else (0.9 if est else 0.1)
        return dict({'est': est, 'prichina': prichina, 'na_linii': na, 'po_granyam': na, 'pokryto': None if est is None else 0.5,
                     'pokryto_v_zone': None if est is None else 0.8}, **chisla)

    monkeypatch.setattr(MP, 'mesto_po_granyam', merka)
    return zvali


# привязка листа с пустой маской, как пишет vetka_fit.not_verified (пример — лист 067): ни масштаба, ни чисел качества
PUSTAYA_PRIVYAZKA = {'found': 'не проверено', 'причина': 'чернил не найдено', 'sheet_px': [219, 396]}


def test_nelzya_dvigat_kogda_izmerit_nechem():
    """T-20261204-21 дополнение 08:10 (TG 4846): ves_mimo на такой привязке и на пустом листе молчит — общий запрет при ВКЛ говорит «нельзя»; ВЫКЛ — ровно ves_mimo."""
    import numpy as np
    belyj = np.full((400, 400), 255, np.uint8)
    horoshaya = {'inliers_share_le_3px': 1.0, 'residual_median_px': 0.5}
    on, off = (dict(P.load_rules(), vkl_plastilin_ne_pri_mimo=v) for v in (True, False))
    assert P.ves_mimo(PUSTAYA_PRIVYAZKA, on) is None
    assert P.nelzya_dvigat(PUSTAYA_PRIVYAZKA, belyj, on) == 'измерить нечем: у привязки нет чисел качества'
    assert P.nelzya_dvigat(horoshaya, belyj, on) == 'измерить нечем: чернил на листе почти нет'
    assert P.nelzya_dvigat(PUSTAYA_PRIVYAZKA, belyj, off) is None and P.nelzya_dvigat(horoshaya, belyj, off) is None
    s_liniej = belyj.copy()
    s_liniej[197:204, 40:360] = 90                                                    # мягкие края линии, как на скане
    s_liniej[198:203, 40:360] = 10
    assert P.nelzya_dvigat(horoshaya, s_liniej, on) is None
    assert P.nelzya_dvigat({'inliers_share_le_3px': 0.2}, s_liniej, on) == 'весь план мимо листа'


@pytest.mark.parametrize('vkl', [True, False])
def test_provodka_pustoj_list_steny_stoyat(tmp_path, monkeypatch, vkl):
    """Числа у привязки есть, а чернил на листе нет: при ВКЛ ни шаг 1, ни пластилин стены не двигают; ВЫКЛ — пластилин зовётся, как раньше."""
    import cv2
    import numpy as np
    import plastilin as PLS
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    fp.write_text(json.dumps(dict(json.loads(fp.read_text(encoding='utf-8')), inliers_share_le_3px=1.0)), encoding='utf-8')
    H, W = cv2.imread(str(ctx.sheet), cv2.IMREAD_GRAYSCALE).shape
    assert cv2.imwrite(str(ctx.sheet), np.full((H, W), 255, np.uint8))
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=vkl)), encoding='utf-8')
    pls = tmp_path / 'plastilin-on.json'
    pls.write_text(json.dumps(dict(PLS.load_rules(PLS.RULES_PATH), vkl_plastilin=True)), encoding='utf-8')
    vyzovy = []

    def shpion(plan, g, fit, R=None, Rp=None, bez=(), polosy=None):
        vyzovy.append(1)
        return plan, {'svodka': {'na_linii_do': 0, 'na_linii_posle': 0, 'vsego': 5, 'tyanetsya': 0, 'otkat': 0}, 'steny': []}

    monkeypatch.setattr(PLS, 'plastilin', shpion)
    raw = pc.read_bytes()
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw, pl_switch=pls)
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert pc.read_bytes() == raw and len(vyzovy) == (0 if vkl else 1)
    prichina = 'измерить нечем: чернил на листе почти нет'
    assert (prichina in j['svodka']['prichiny']) is vkl and (j['plastilin'].get('propusk') == prichina) is vkl


@pytest.mark.parametrize('vkl,vid,ugol,prichina', [
    (True, 'render_3d', None, 'место не подтверждено: 3D-картинка'),
    (True, 'floor_plan', None, None),
    (False, 'render_3d', None, None),
    (True, None, 90, 'место не подтверждено: поиск формы повернул план на 90°'),
    (True, None, 270, 'место не подтверждено: поиск формы повернул план на 270°'),
    (True, None, 0, None),
    (False, None, 90, None),
])
def test_provodka_dopusk_mesta_3d_i_povorot(tmp_path, monkeypatch, vkl, vid, ugol, prichina):
    """Совет 193: 3D-картинка и поворот плана поиском формы — место не подтверждено: ни шаг 1, ни пластилин стены не двигают; ВЫКЛ и обычный лист — как раньше."""
    import cv2
    import plastilin as PLS
    import vypryamlenie as VYP
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    _kak_skan(ctx.sheet)
    _mesto(monkeypatch)
    fit = dict(json.loads(fp.read_text(encoding='utf-8')), inliers_share_le_3px=1.0)
    fp.write_text(json.dumps(fit), encoding='utf-8')
    if vid:
        (tmp_path / TE.NE_PLAN_ZHURNAL).write_text(json.dumps({'chitatel_plan': {'kind': vid}}), encoding='utf-8')
    if ugol is not None:                                               # поиск формы «принят»: тот же лист, у найденного положения — стартовый поворот
        def prinyat(plan, g, fit_, Rv=None, rabota=None):
            return {'g2': g, 'fit_g2': dict(fit_), 'sheet2': ctx.sheet, 'fit2': dict(fit_, podobie={'start_phi': ugol}), 'poisk_info': {}}
        prinyat.prichina = None
        monkeypatch.setattr(VYP, 'poisk_dlya_shaga1', prinyat)
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=vkl)), encoding='utf-8')
    pls = tmp_path / 'plastilin-on.json'
    pls.write_text(json.dumps(dict(PLS.load_rules(PLS.RULES_PATH), vkl_plastilin=True)), encoding='utf-8')
    vyzovy = []

    def shpion(plan, g, fit, R=None, Rp=None, bez=(), polosy=None):
        vyzovy.append(1)
        return plan, {'svodka': {'na_linii_do': 0, 'na_linii_posle': 0, 'vsego': 5, 'tyanetsya': 0, 'otkat': 0}, 'steny': []}

    monkeypatch.setattr(PLS, 'plastilin', shpion)
    raw = pc.read_bytes()
    res = TE.podtyazhka_sten(ctx, col, None, switch=sw, pl_switch=pls)
    assert res
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    if prichina:
        assert not vyzovy and pc.read_bytes() == raw and j['plastilin'] == {'propusk': prichina} and j['svodka']['prichiny'].get(prichina), j['svodka']
    else:
        assert len(vyzovy) == 1 and 'propusk' not in j['plastilin'] and res['svodka']['podtyanuto'] >= 1, j['svodka']


@pytest.mark.parametrize('vkl,est,prichina,zapret', [
    (True, False, None, 'место не подтверждено: мимо: на линиях 0.10, покрыто 0.50, в зоне квартиры 0.80'),
    (True, None, 'измерить нельзя: сбой замера', 'измерить нечем: измерить нельзя: сбой замера'),
    (True, True, None, None),
    (False, False, 'мимо', None),
])
def test_provodka_dopusk_mesta_merka(tmp_path, monkeypatch, vkl, est, prichina, zapret):
    """Мерка по граням на плане ДО правок: «мимо» и «измерить нельзя» — стены стоят; «легло» — подтяжка как раньше; ВЫКЛ — мерка не зовётся вовсе."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    _kak_skan(ctx.sheet)
    zvali = _mesto(monkeypatch, est, prichina)
    fp.write_text(json.dumps(dict(json.loads(fp.read_text(encoding='utf-8')), inliers_share_le_3px=1.0)), encoding='utf-8')
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=vkl)), encoding='utf-8')
    raw = pc.read_bytes()
    res = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert zvali == ([json.loads(raw)] if vkl else [])
    if zapret:
        assert res['svodka']['podtyanuto'] == 0 and pc.read_bytes() == raw and j['svodka']['prichiny'].get(zapret), j['svodka']
    else:
        assert res['svodka']['podtyanuto'] >= 1, j['svodka']


def test_mesto_po_granyam_vykl_v_pravilah():
    assert P.load_rules()['vkl_mesto_po_granyam'] is False and P.load_rules()['mesto_pokryto_min'] == 0.005


@pytest.mark.parametrize('grani,chisla,zapret', [
    (False, {'na_linii': 0.2, 'po_granyam': 0.9}, 'место не подтверждено: мимо: на линиях 0.20, покрыто 0.50, в зоне квартиры 0.80'),
    (True, {'na_linii': 0.2, 'po_granyam': 0.9}, None),                                        # то же, но грани включены — «легло»
    (False, {'na_linii': 1.0, 'pokryto': 0.003}, 'место не подтверждено: план закрывает почти ничего: покрыто 0.003'),
    (True, {'na_linii': 1.0, 'pokryto': 0.003}, 'место не подтверждено: план закрывает почти ничего: покрыто 0.003'),
    (False, {'na_linii': 0.9, 'pokryto': 0.056}, None),
])
def test_provodka_grani_otdelno_i_porog_pokrytiya(tmp_path, monkeypatch, grani, chisla, zapret):
    """Грани — свой выключатель; план, схлопнутый почти в точку (запасной вход «по зоне» говорит «легло»), стены не двигает."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    _kak_skan(ctx.sheet)
    _mesto(monkeypatch, True, **chisla)
    fp.write_text(json.dumps(dict(json.loads(fp.read_text(encoding='utf-8')), inliers_share_le_3px=1.0)), encoding='utf-8')
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=True, vkl_mesto_po_granyam=grani)), encoding='utf-8')
    raw = pc.read_bytes()
    res = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    if zapret:
        assert res['svodka']['podtyanuto'] == 0 and pc.read_bytes() == raw and j['svodka']['prichiny'].get(zapret), j['svodka']
    else:
        assert res['svodka']['podtyanuto'] >= 1, j['svodka']


@pytest.mark.parametrize('prinyat_poisk', [True, False])
def test_provodka_ostatok_pereschitan_posle_poiska(tmp_path, monkeypatch, prinyat_poisk):
    """Принят поиск — старый остаток прежнего положения не говорит «мимо» (пересчитан по плану на этом листе); без поиска остаток привязки как есть."""
    import vypryamlenie as VYP
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    _kak_skan(ctx.sheet)
    _mesto(monkeypatch)
    fit = dict(json.loads(fp.read_text(encoding='utf-8')), inliers_share_le_3px=1.0, residual_median_px=50.0)
    fp.write_text(json.dumps(fit), encoding='utf-8')
    if prinyat_poisk:
        def prinyat(plan, g, fit_, Rv=None, rabota=None):
            return {'g2': g, 'fit_g2': dict(fit_), 'sheet2': ctx.sheet, 'fit2': dict(fit_, podobie={'start_phi': 0}), 'poisk_info': {}}
        prinyat.prichina = None
        monkeypatch.setattr(VYP, 'poisk_dlya_shaga1', prinyat)
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=True)), encoding='utf-8')
    res = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    mimo = res['svodka']['prichiny'].get('весь план мимо листа')
    assert (not mimo and res['svodka']['podtyanuto'] >= 1) if prinyat_poisk else (mimo and res['svodka']['podtyanuto'] == 0), res['svodka']


def test_provodka_privyazka_bez_masshtaba_067(tmp_path):
    """Привязка пустой маски (067) — шаг выходит до подтяжки и пластилина при любом выключателе: план побайтно, журнала нет."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_plastilin_ne_pri_mimo=True)), encoding='utf-8')
    fp.write_text(json.dumps(PUSTAYA_PRIVYAZKA), encoding='utf-8')
    raw = pc.read_bytes()
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw) is None
    assert pc.read_bytes() == raw and not (pc.parent / 'podtyazhka.json').exists()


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


# ---------- Б-полоса: мелкий лист, увеличенный как для модели (T-20261201-razmytaya-polosa; владелец TG 2941–2961, директор 01.12) ----------
# Лист рисуется крупно (1 px/см — «увеличенная картинка Клода»), в конвейер идёт уменьшенный в 4 раза (0,25 px/см < min_masshtab_px_cm — «лист мелкий»);
# увеличение (uvelich.for_model) подменено: возвращает крупный лист и привязку × 4 — проверяем ветку, а не выбор k (его — test_polosa_uvelichit_nastoyashchij).

RP = dict(RB, vkl_b_polosa=True)
MK = 4


def _melkij(plan, g, fit, monkeypatch, bez_ok=None):
    """→ (план с замером толщины; ok снят у стен bez_ok (None — у всех), мелкий лист, его привязка). monkeypatch: увеличение → крупный лист."""
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    for w in p2['levels'][0]['walls']:
        if bez_ok is None or w['id'] in bez_ok:
            w['thickness_px_ok'] = False
    gm = cv2.resize(g, (g.shape[1] // MK, g.shape[0] // MK), interpolation=cv2.INTER_AREA)
    fm = {'scale_px_per_unit_cm': fit['scale_px_per_unit_cm'] / MK, 'shift_px': [v / MK for v in fit['shift_px']]}
    monkeypatch.setattr(PL, 'uvelichit', lambda g_, f_, sheet=None: (g, PL.fit_k(f_, float(MK)), float(MK)))
    return p2, gm, fm


def _y(plan, wid):
    w = next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)
    return (w['from'][1] + w['to'][1]) / 2.0


def test_polosa_vykl_kak_bylo(monkeypatch):
    """Хороший молчит: vkl_b_polosa ВЫКЛ → мелкий лист как был (никто не двинут, тот же объект, «толщина не измерена»); увеличение не зовётся."""
    plan, g, fit = _list()
    p2, gm, fm = _melkij(_sdvig(plan, 'p', 8), g, fit, monkeypatch)
    monkeypatch.setattr(PL, 'uvelichit', lambda *a, **k: (_ for _ in ()).throw(AssertionError('увеличение при ВЫКЛ')))
    p3, zh = P.podtyanut(p2, gm, fm, RB)
    assert p3 is p2 and zh['svodka']['podtyanuto'] == 0 and 'polosa' not in zh['svodka']


def test_polosa_peregorodka_k_seredine(monkeypatch):
    """Плохой ловит: перегородка на 8 см правее полосы, мелкий лист, своего замера нет → ось к середине полосы (±2 см), метка polosa, k в журнале;
    верные стены на месте."""
    plan, g, fit = _list()
    p2, gm, fm = _melkij(_sdvig(plan, 'p', 8), g, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    by = {r['id']: r for r in zh['steny']}
    assert by['p']['reshenie'] == 'podtyanuta' and by['p'].get('polosa'), by['p']
    assert abs(_x(p3, 'p') - 300) <= 2.0, _x(p3, 'p')
    assert {i for i, r in by.items() if r['reshenie'] == 'podtyanuta'} == {'p'}, {i: r['prichina'] for i, r in by.items()}
    assert zh['svodka']['polosa'] == {'k': 4.0, 'podtyanuto': 1}


def test_polosa_vernyj_plan_ne_trogaem(monkeypatch):
    """Хороший молчит: план агента совпадает с листом → ни одна стена не двинута, тот же объект."""
    plan, g, fit = _list()
    p2, gm, fm = _melkij(plan, g, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    assert p3 is p2 and zh['svodka']['podtyanuto'] == 0, [(r['id'], r['prichina']) for r in zh['steny']]


def test_polosa_sosedi_somknuty(monkeypatch):
    """Владелец TG 2961 «картинку не рвать»: наружная e сдвинута к середине полосы → концы соседей n и s, упиравшихся в неё, продлены на тот же сдвиг
    (стена в стену): конец соседа = новая линия e, поперёк сосед не ушёл."""
    plan, g, fit = _list()
    p2, gm, fm = _melkij(_sdvig(plan, 'e', -10), g, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    assert {r['id']: r for r in zh['steny']}['e']['reshenie'] == 'podtyanuta'
    xe = _x(p3, 'e')
    assert abs(xe - 600) <= 2.0, xe
    ws = {w['id']: w for w in p3['levels'][0]['walls']}
    assert abs(ws['n']['to'][0] - xe) <= 0.5 and abs(ws['s']['from'][0] - xe) <= 0.5, (ws['n'], ws['s'])
    assert ws['n']['to'][1] == 0 and ws['s']['from'][1] == 400                         # вдоль своей линии, поперёк не ушли
    assert abs(_y(p3, 'n') - 0) < 1e-9 and abs(_y(p3, 's') - 400) < 1e-9


def _balkon(g, fit, x0, x1, y0, y1, pen=2):
    """балкон снаружи от наружной e: контур x0..x1 × y0..y1 (внутренняя сторона — наружная линия стены, её не рисуем)."""
    g = g.copy()
    ox, oy = fit['shift_px']
    X0, X1, Y0, Y1 = (int(round(ox + x0)), int(round(ox + x1)), int(round(oy + y0)), int(round(oy + y1)))
    cv2.line(g, (X1, Y0), (X1, Y1), 0, pen)
    cv2.line(g, (X0, Y0), (X1, Y0), 0, pen)
    cv2.line(g, (X0, Y1), (X1, Y1), 0, pen)
    return g


def test_polosa_balkon_ne_berem_po_dline(monkeypatch):
    """Плохой ловит (ojmqdaNE w_bot, TG 2960): у наружной стены «двумя гранями» снаружи балкон той же ширины, ось Клода — у наружной грани, балкон ближе
    к оси, чем середина стены. Длина балкона (120 из 400) — по САМОЙ полосе (обе грани), не по наружной линии стены → балкон отсечён длиной,
    стена встаёт на середину своей полосы. −контроль: длина полосы балкона ≈ 120 см, полосы стены ≈ 400."""
    plan, g, fit = TT._list('kontur', TT.TRUTH)
    p2, gm, fm = _melkij(_sdvig(plan, 'e', 18), g, fit, monkeypatch)                 # −контроль: без балкона «две грани» → к середине
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    assert {r['id']: r for r in zh['steny']}['e']['reshenie'] == 'podtyanuta' and abs(_x(p3, 'e') - 600) <= 2.5, _x(p3, 'e')
    gb = _balkon(g, fit, 615, 650, 140, 260)
    p2, gm, fm = _melkij(_sdvig(plan, 'e', 18), gb, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    e = {r['id']: r for r in zh['steny']}['e']
    assert abs(_x(p3, 'e') - 632.5) > 10, (e, _x(p3, 'e'))                             # к балкону не уехала
    assert e['reshenie'] != 'podtyanuta' or abs(_x(p3, 'e') - 600) <= 2.5, (e, _x(p3, 'e'))
    st = P.Stena(*T.to_px_fn(PL.fit_k(fm, MK)), np.array([618.0, 0.0]), np.array([618.0, 400.0]))
    st.T, st.opens, st.konec = 40.0, [], [(20.0, False), (20.0, False)]
    o = PL.zamer(gb, st, [], RP)                                    # ближайшая полоса — балкон: найден, но отсечён длиной; выбрана середина двух граней стены
    assert any(abs(d + 14.5) <= 2.5 for d, _W in o['kand']) and not any(abs(d + 14.5) <= 2.5 for d, _W in o['prosli']), o
    assert abs(o['d_cm'] - 18) <= 2.5 and not o['pochemu_net'], o
    paper = 255.0
    f_b = {'forma': 'kontur', 'c': -14.5 * st.sign * st.s, 'W': 35 * st.s, 'sg': 0.8, 'b': 0.0, 'A1': 200.0, 'A2': 200.0, 'p': 2.0}
    f_w = dict(f_b, c=18 * st.sign * st.s, W=30 * st.s)
    Lb = PL.dlina_polosy(gb, st, f_b, paper, RP)['L_pol']
    Lw = PL.dlina_polosy(gb, st, f_w, paper, RP)['L_pol']
    assert 90 <= Lb <= 160 and Lw >= 360, (Lb, Lw)
    ob = PL.dolya_opory(gb, st, f_b, 0.0, f_b['c'], paper, RP)                     # доля опоры (TG 3047): балкон 120 из 400 — мало, стена — по всей длине
    ow = PL.dolya_opory(gb, st, f_w, 0.0, f_w['c'], paper, RP)
    assert min(ob) < RP['polosa_opora_min'] <= min(ow), (ob, ow)                    # общая грань балкона и стены (+3 см) опорна, дальняя — нет


def test_polosa_tolshchina_ne_kak_u_kloda(monkeypatch):
    """У Клода перегородка 40 см, полоса на листе 12 (вне ±60 %). Лесенка ВЫКЛ (только ступень 1) — не наша, не двигаем, причина «толщина».
    Лесенка ВКЛ (владелец TG 3159): ступень 1 не нашла — ступень 2: полоса в окне единственная, опора обеих граней → двигаем к середине (±2 см),
    толщина в плане — с листа (≈ 12 см), stupen 2."""
    plan, g, fit = _list()
    pl = _sdvig(plan, 'p', 8)
    for w in pl['levels'][0]['walls']:
        if w['id'] == 'p':
            w['thickness'] = 40
    p2, gm, fm = _melkij(pl, g, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, dict(RP, polosa_lesenka=False))
    p = {r['id']: r for r in zh['steny']}['p']
    assert p['reshenie'] != 'podtyanuta' and abs(_x(p3, 'p') - 308) < 1e-6, p
    p3, zh = P.podtyanut(p2, gm, fm, dict(RP, polosa_lesenka=True))
    p = {r['id']: r for r in zh['steny']}['p']
    assert p['reshenie'] == 'podtyanuta' and p.get('stupen') == 2 and abs(_x(p3, 'p') - 300) <= 2.0, (p, _x(p3, 'p'))
    t3 = next(w for w in p3['levels'][0]['walls'] if w['id'] == 'p')['thickness']
    assert 9.0 <= t3 <= 15.0, t3


def test_polosa_ok_stena_list_melkij(monkeypatch):
    """Хороший молчит: стена со своим замером на мелком листе — «лист мелкий», как без ветки (Б-полоса берёт только стены без ok)."""
    plan, g, fit = _list()
    p2, gm, fm = _melkij(_sdvig(plan, 'p', 8), g, fit, monkeypatch, bez_ok={'n', 'e', 's', 'w'})
    for w in p2['levels'][0]['walls']:
        if w['id'] == 'p':
            w.update(thickness_px_ok=True, thickness_px=0.12, thickness_px_vid='zalivka')
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    p = {r['id']: r for r in zh['steny']}['p']
    assert p['reshenie'] == 'net' and p['prichina'] == 'лист мелкий' and not p.get('polosa'), p


def _o(**kw):
    o = {'r2': 0.95, 'W_px': 30.0, 'T_px': 30.0, 'pokrytie': 1.0, 'ugol': 0.0, 'izlom_px': 0.5, 'L_pol': 400.0, 'L_min': 380.0, 'L_max': 420.0,
         'd_cm': 6.0, 'W_cm': 30.0, 'opora': (0.9, 0.8)}
    o.update(kw)
    return o


def test_polosa_pravila_nashej_steny():
    """«Наша стена» (TG 2947/2952): хороший — проходит; плохой ловит каждое условие порознь: R², толщина вне ±60 % (обе стороны), покрытие,
    угол > 10 %, доля опоры < 0,6 хоть на одной грани (TG 3047, порог по стенду обманок 01.12; ВЫКЛ — длина вне ±10 %, короче и длиннее), излом > 10 % ширины,
    середина дальше T + запас."""
    st = SimpleNamespace(T=30.0)
    assert RP["polosa_opora"] is True and RP["polosa_opora_min"] == 0.6
    assert PL.povtoryaet(_o(), st, RP) == ''
    assert PL.povtoryaet(_o(W_px=47.0), st, RP) == ''                                  # толще Клода на 57 % — в допуске (ojmqdaNE)
    assert PL.povtoryaet(_o(L_pol=330.0), st, RP) == ''                                # длина больше не решает (TG 3047)
    plohie = {'полосы нет': _o(r2=0.7), 'толщина не как у Клода': _o(W_px=49.0),
              'полоса не по всей длине': _o(pokrytie=0.4), 'угол не как у стены Клода': _o(ugol=0.12)}   # 0,4 — ниже порога и «по частям» (0,5)
    plohie2 = [_o(W_px=11.0), _o(opora=(0.6, 0.45)), _o(opora=(0.3, 0.9)), _o(izlom_px=3.5), _o(d_cm=36.0)]
    for why, o in plohie.items():
        assert PL.povtoryaet(o, st, RP) == why, (why, o)
    for o in plohie2:
        assert PL.povtoryaet(o, st, RP) != '', o
    assert PL.povtoryaet(_o(opora=(0.6, 0.45)), st, RP).startswith('опоры мало')
    RD = dict(RP, polosa_opora=False)                                                   # ВЫКЛ — прежняя длина ±10 % (TG 2952)
    assert PL.povtoryaet(_o(opora=(0.1, 0.1)), st, RD) == ''
    for o in (_o(L_pol=330.0), _o(L_pol=470.0)):
        assert PL.povtoryaet(o, st, RD) == 'длина не как у Клода', o


def test_polosa_storozh_peresechenie():
    """Сторож 2 (директор 01.12): выбранная полоса накрыта другой найденной (балкон, обвязка) больше 0,3 узкой — не двигаем; рядом без пересечения — двигаем."""
    o = _o(d_cm=29.2, W_cm=65.1, kand=[(29.2, 65.1), (40.3, 87.6)])
    assert PL.storozh(o, RP)
    assert PL.predlozhenie(o, SimpleNamespace(T=70.0, s=1.0), RP)['prichina'] == 'полоса: пересекает другую полосу'
    o = _o(d_cm=-20.3, W_cm=80.4, kand=[(-20.3, 80.4), (75.0, 40.0)])
    assert not PL.storozh(o, RP)
    r = PL.predlozhenie(o, SimpleNamespace(T=60.0, s=1.0), RP)
    assert r['reshenie'] == 'dvigat' and r['polosa'] and r['d_cm'] == -20.3, r


def test_polosa_vorota_kak_u_vida():
    """Ворота сдвига — как у ветки вида: меньше d_min — «на месте», больше min(T/2 + 5, 0,75·T) — нет (с грани на грань)."""
    st = SimpleNamespace(T=30.0, s=1.0)
    assert PL.predlozhenie(_o(d_cm=2.0), st, RP)['reshenie'] == 'na_meste'
    assert PL.predlozhenie(_o(d_cm=21.0), st, RP)['prichina'] == 'полоса: сдвиг больше предела'
    assert PL.predlozhenie(_o(d_cm=19.5), st, RP)['reshenie'] == 'dvigat'
    assert PL.predlozhenie({'pochemu_net': 'полосы нет'}, st, RP)['prichina'] == 'полоса: полосы нет'


def test_polosa_uvelichit_nastoyashchij():
    """Увеличение — то же, что перед моделью (`uvelich.for_model`): мелкий лист увеличен (k > 1), привязка × k — точка плана ложится туда же на картинке."""
    plan, g, fit = _list()
    gm = cv2.resize(g, (g.shape[1] // MK, g.shape[0] // MK), interpolation=cv2.INTER_AREA)
    fm = {'scale_px_per_unit_cm': fit['scale_px_per_unit_cm'] / MK, 'shift_px': [v / MK for v in fit['shift_px']], 'sheet_px': [gm.shape[1], gm.shape[0]]}
    up = PL.uvelichit(gm, fm)
    assert up is not None
    g2, f2, kk = up
    assert kk > 1.0 and g2.ndim == 2 and g2.dtype == np.uint8, (kk, g2.shape)
    f0, _ = T.to_px_fn(fm)
    f1, s1 = T.to_px_fn(f2)
    assert np.allclose(f1([np.array([300.0, 200.0])])[0], f0([np.array([300.0, 200.0])])[0] * kk, atol=1e-6)
    assert abs(s1 - fm['scale_px_per_unit_cm'] * kk) < 1e-9 and f2['sheet_px'] == [g2.shape[1], g2.shape[0]]


# ---------- шаг 0: весь план — одно совмещение по полосам (vkl_shag0, sovmeshchenie.py; владелец TG 2967/2971/2980) ----------

import sovmeshchenie as SV  # noqa: E402

R0 = dict(RB, vkl_shag0=True)


def _sbit(fit, dx_cm, dy_cm, rot):
    """привязка, сбитая на (dx, dy) см и поворот rot° вокруг центра комнаты (300, 200)."""
    s = fit["scale_px_per_unit_cm"]
    return dict(fit, shift_px=[fit["shift_px"][0] + dx_cm * s, fit["shift_px"][1] + dy_cm * s], rot_deg=rot, rot_center_cm=[300.0, 200.0])


def _uhod_cm(f1, f0, plan):
    """наибольшее расхождение двух привязок по концам стен, см."""
    p = np.array([w[e] for w in plan["levels"][0]["walls"] for e in ("from", "to")], float)
    a, s = T.to_px_fn(f1)
    b, _s = T.to_px_fn(f0)
    return float(np.hypot(*(a(p) - b(p)).T).max()) / s


def test_shag0_vykl_v_repo_i_net_v_zhurnale():
    """Выключатель шага 0 в репозитории ВЫКЛ, свой (не vkl_b_polosa); ВЫКЛ — журнала шага 0 нет, привязка шага 1 прежняя."""
    R = P.load_rules()
    assert R["vkl_shag0"] is False and R["vkl_b_polosa"] is False   # с 07.12 полоса ВЫКЛ (T-20261207-28, владелец TG 4404)
    plan, g, fit = _list()
    _p, zh = P.podtyanut(plan, g, _sbit(fit, 10, -6, 0.8), RB)
    assert "shag0" not in zh and "shag0" not in zh["svodka"] and not P.stroka(zh["svodka"]).startswith("Привязка")


def test_shag0_sbitaya_privyazka_nahoditsya():
    """Плохой ловит: привязка сбита на (10, −6) см и 0,8° — шаг 0 находит верную (концы стен ≤ 1,5 см от настоящей), принят, все 5 стен совпали."""
    plan, g, fit = _list()
    fb = _sbit(fit, 10, -6, 0.8)
    assert _uhod_cm(fb, fit, plan) > 10
    f1, z = SV.sovmestit(plan, g, fb, R0)
    assert f1 is not None and z["prinyat"], z
    assert _uhod_cm(f1, fit, plan) <= 1.5, (_uhod_cm(f1, fit, plan), z)
    assert z["sovpalo_posle"] == 5 and z["sovpalo_posle"] > z["sovpalo_do"] and abs(z["povorot_deg"] + 0.8) <= 0.2, z
    assert set(f1) >= {"scale_px_per_unit_cm", "shift_px", "rot_deg", "rot_center_cm"} and fb == _sbit(fit, 10, -6, 0.8)   # вход не тронут


def test_shag0_vernaya_privyazka_ne_menyaetsya():
    """Хороший молчит: привязка верная — шаг 0 либо не принят («не лучше»), либо сдвигает концы стен ≤ 1 см."""
    plan, g, fit = _list()
    f1, z = SV.sovmestit(plan, g, fit, R0)
    assert f1 is None or _uhod_cm(f1, fit, plan) <= 1.0, z


def test_shag0_v_podtyanut_i_stroka():
    """ВКЛ в podtyanut: шаг 1 идёт по уточнённой привязке — стены верного плана на месте, ни одна не двинута (без шага 0 сбитая привязка тянет их);
    в журнале shag0 с привязкой, в строке — «Привязка уточнена»."""
    plan, g, fit = _list()
    p2, _ = T.tolshchina_v_plan(plan, g, fit)
    fb = _sbit(fit, 10, -6, 0.8)
    p3, zh = P.podtyanut(p2, g, fb, R0)
    assert zh["shag0"]["prinyat"] and zh["shag0"]["fit"] and zh["svodka"]["shag0"]["prinyat"], zh.get("shag0")
    assert p3 is p2 and zh["svodka"]["podtyanuto"] == 0, zh["svodka"]
    assert P.stroka(zh["svodka"]).startswith("Привязка уточнена по полосам:"), P.stroka(zh["svodka"])


def test_shag0_storozh():
    """Сторож: стен с полосой меньше shag0_sten_min, поворот больше предела — не принят, причина в журнале."""
    plan, g, fit = _list()
    f1, z = SV.sovmestit(plan, g, fit, dict(R0, shag0_sten_min=6))
    assert f1 is None and z["prichina"].startswith("стен с полосой"), z
    f1, z = SV.sovmestit(plan, g, _sbit(fit, 0, 0, 0.8), dict(R0, shag0_povorot_max_deg=0.3))
    assert f1 is None and not z["prinyat"], z
    f1, z = SV.sovmestit(plan, g, dict(fit, flipy=True), R0)
    assert f1 is None and z["prichina"] == "зеркальная привязка"


def test_shag0_oba_kriteriya_soglasiya():
    """Согласие (владелец TG 2997/2999): в журнале оба критерия — «4 см» и «ось внутри полосы по правилу пары»; сбитая привязка принята по обоим,
    в согласии по полосе ≥ 60 % стен с полосой; выбор критерия — shag0_soglasie (в репо oba — приняли оба, директор 01.12 по сетке).
    Плохой ловит: полоса не согласна (доля стены недостижима), «4 см» согласен → oba отказ с причиной полосы, 4sm принят."""
    plan, g, fit = _list()
    assert P.load_rules()["shag0_soglasie"] == "oba" and P.load_rules()["shag0_polosa_dlina"] is True
    fb = _sbit(fit, 10, -6, 0.8)
    f1, z = SV.sovmestit(plan, g, fb, R0)
    assert f1 is not None and z["prinyat_polosa"] and z["prinyat_4sm"], z
    assert z["v_soglasii"] == z["v_soglasii_polosa"] >= 0.6 * z["sten_s_polosoj"] and z["v_soglasii_polosa"] > z["soglasnyh_polosa_do"], z
    f2, z2 = SV.sovmestit(plan, g, fb, dict(R0, shag0_soglasie="4sm"))
    assert f2 is not None and z2["v_soglasii"] == z2["v_soglasii_4sm"], z2
    assert _uhod_cm(f1, f2, plan) <= 0.5
    Rn = dict(R0, shag0_soglasie="oba", shag0_dolya_steny=1.01)
    f3, z3 = SV.sovmestit(plan, g, fb, Rn)
    assert f3 is None and z3["prinyat_4sm"] and not z3["prinyat_polosa"] and z3["prichina"] == z3["prichina_polosa"], z3
    assert SV.sovmestit(plan, g, fb, dict(Rn, shag0_soglasie="4sm"))[0] is not None


def test_shag0_proval_razmytaya_liniya():
    """Размытый лист (владелец TG 2999): подгонка формы не годна ни у одной стены (порог R² недостижим) — без провала шагу 0 не на что опереться;
    с серединой по провалу темноты (центр на половине глубины) сбитая привязка находится (концы ≤ 2 см)."""
    plan, g, fit = _list()
    gb = cv2.GaussianBlur(g, (0, 0), 3.0)
    fb = _sbit(fit, 10, -6, 0.8)
    R = dict(R0, polosa_r2_min=1.01)
    f0, z0 = SV.sovmestit(plan, gb, fb, dict(R, shag0_proval=False))
    assert f0 is None and z0["prichina"].startswith("стен с полосой 0"), z0
    f1, z = SV.sovmestit(plan, gb, fb, R)
    assert f1 is not None and z["prinyat"], z
    assert _uhod_cm(f1, fit, plan) <= 2.0, (_uhod_cm(f1, fit, plan), z)


def test_shag0_provodka_pishet_fit_polosy(tmp_path):
    """try_etazhi: шаг 0 принят — overlay/fit-polosy.json рядом (формат fit-ruki, источник), fit.json не тронут; потом не принят — файл помечен ne_prinyat."""
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True, dx=0)
    f = json.loads(fp.read_text(encoding="utf-8"))
    fp.write_text(json.dumps(_sbit(f, 10, -6, 0.8)), encoding="utf-8")
    fraw = fp.read_bytes()
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_shag0=True)), encoding="utf-8")
    zh = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    fpp = fp.with_name("fit-polosy.json")
    j = json.loads(fpp.read_text(encoding="utf-8"))
    assert zh and fp.read_bytes() == fraw and j["istochnik"] == "shag0-polosy" and j["iz"] == "fit.json" and "scale_px_per_unit_cm" in j, j
    assert _uhod_cm(j, f, json.loads(pc.read_text(encoding="utf-8"))) <= 1.5
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True, vkl_shag0=True, shag0_sten_min=99)), encoding="utf-8")
    TE.podtyazhka_sten(ctx, col, None, switch=sw)
    assert json.loads(fpp.read_text(encoding="utf-8"))["found"] == "ne_prinyat"


def test_polosa_dve_tonkie_linii_kandidat_poseredine():
    """п.3 (TG 2965): стена от руки — две тонкие линии на расстоянии ≈ T; пики сглаженного профиля на самих линиях → середина пары тоже кандидат (рядом с 0),
    пара дальше T ±60 % — нет."""
    xs = np.arange(-40, 41, dtype=float)
    D = 100 * (np.exp(-((xs + 9) / 1.2) ** 2) + np.exp(-((xs - 9) / 1.2) ** 2))
    st = SimpleNamespace(T=18.0, s=1.0)
    pk = PL.piki(D, xs, 18.0, st, RP, vse=True)
    assert any(abs(c) <= 1.0 for c in pk) and abs(pk[0]) <= 1.0, pk
    assert not any(abs(c) <= 1.0 for c in PL.piki(D, xs, 6.0, SimpleNamespace(T=6.0, s=1.0), RP, vse=True))


def test_polosa_tolshchina_minus_pero():
    """п.2 (TG 2965): толщина для сравнения с Клодом — ширина минус перо: у «двух граней» своё перо, у заливки — перо листа."""
    o = {"forma": "kontur", "W_px": 25.0, "p_px": 8.0, "T_px": 14.0, "r2": 0.97}
    assert PL.w_eff(o) == 17.0 and PL.tolshchina_ok(o, RP)
    o = {"forma": "zalivka", "W_px": 25.0, "p_px": 0.0, "T_px": 14.0, "r2": 0.97}
    assert PL.w_eff(o, 3.0) == 22.0 and PL.w_eff(o) == 25.0
    assert not PL.tolshchina_ok(dict(o, W_px=40.0), RP, 3.0) and PL.tolshchina_ok(dict(o, W_px=24.0), RP, 3.0)


def test_shag1_malyj_predel_posle_shag0():
    """Малый предел шага 1 (TG 2971): шаг 0 принят → Б-полоса двигает не дальше shag1_predel_cm (здесь T 60 → ворота 35 см, после шага 0 — 10)."""
    st = SimpleNamespace(T=60.0, s=1.0)
    assert PL.predlozhenie(_o(d_cm=20.0), st, RP)["reshenie"] == "dvigat"
    r = PL.predlozhenie(_o(d_cm=20.0), st, dict(RP, polosa_predel_max_cm=P.load_rules()["shag1_predel_cm"]))
    assert r["prichina"] == "полоса: сдвиг больше предела", r
    assert PL.predlozhenie(_o(d_cm=8.0), st, dict(RP, polosa_predel_max_cm=10.0))["reshenie"] == "dvigat"


# ---------- сторож привязки (директор 01.12: 015850/041610 — тёмный край скана, план сжат в полосу 33 px, 0,023 px/см, остаток 0) ----------

def _fit_list(fit, g, **kw):
    return dict(fit, sheet_px=[g.shape[1], g.shape[0]], residual_mean_px_capped=0.8, inliers_share_le_3px=0.93, **kw)


def test_privyazka_storozh_tri_usloviya():
    """Хороший молчит: верная привязка синтетики (план ≈ полный лист) — годна. Плохой ловит каждое условие порознь: (а) масштаб в 40 раз меньше — план
    < 5 % листа; (б) остаток 0 при доле 1,0 — вырожденная подгонка; (в) чернила — узкая полоса у края, план по пропорциям в неё не ложится."""
    plan, g, fit = _list()
    ink = P._vf().ink_mask(g)
    f = _fit_list(fit, g)
    assert P.privyazka_ne_goditsya(plan, f, ink, R0) is None
    s = fit["scale_px_per_unit_cm"] / 40
    a = P.privyazka_ne_goditsya(plan, dict(f, scale_px_per_unit_cm=s), ink, R0)
    assert a and "листа" in a["prichina"] and a["dolya_lista"] < 0.05, a
    b = P.privyazka_ne_goditsya(plan, dict(f, residual_mean_px_capped=0.0, inliers_share_le_3px=1.0), ink, R0)
    assert b and b["prichina"].startswith("вырожденная"), b
    kraj = np.zeros_like(ink)
    kraj[:, : max(3, g.shape[1] // 20)] = True
    c = P.privyazka_ne_goditsya(plan, f, kraj, R0)
    assert c and "узкая полоса" in c["prichina"], c
    assert P.privyazka_ne_goditsya(plan, f, None, R0) is None and P.privyazka_ne_goditsya(plan, dict(f, residual_mean_px_capped=0.04, inliers_share_le_3px=0.9), ink, R0) is None


def test_privyazka_ne_goditsya_shagi_ne_delaem():
    """Плохой ловит: сжатая привязка (как 015850) при ВКЛ шага 0 — шаги 0–1 не делаются, план тот же объект, в журнале privyazka_ne_goditsya с числами;
    при ВЫКЛ новых выключателей — прежнее (флага нет). Хороший молчит: верная привязка с sheet_px — флага нет."""
    plan, g, fit = _list()
    fs = _fit_list(fit, g, scale_px_per_unit_cm=fit["scale_px_per_unit_cm"] / 40)
    p1, zh = P.podtyanut(plan, g, fs, dict(R0, vkl_b_polosa=True))
    pz = zh["svodka"].get("privyazka_ne_goditsya")
    assert pz and pz["dolya_lista"] < 0.05 and "plan_px" in pz and "shag0" not in zh and p1 is plan and zh["svodka"]["podtyanuto"] == 0, zh["svodka"]
    assert all(r["reshenie"] != "podtyanuta" for r in zh["steny"])
    _p, zh = P.podtyanut(plan, g, fs, RB)
    assert "privyazka_ne_goditsya" not in zh["svodka"]
    _p, zh = P.podtyanut(plan, g, _fit_list(fit, g), R0)
    assert "privyazka_ne_goditsya" not in zh["svodka"] and "shag0" in zh, zh["svodka"]


# ---------- поворот по полосе в шаге 1 (владелец TG 3020/3033, директор 01.12): косая — от осей листа > 10°, предел 15°; ровная ≤ 3° ----------

def _kosoj_list(xa, xb, xa_k, xb_k):
    """лист: перегородка p нарисована косо от (xa, 0) до (xb, 400); у Клода — от (xa_k, 0) до (xb_k, 400) (концы на линиях n и s). Своих замеров нет —
    крупный лист идёт Б-полосой (polosa_krupnyj)."""
    plan = TT._plan()
    for w in plan["levels"][0]["walls"]:
        if w["id"] == "p":
            w["from"], w["to"] = [xa, 0], [xb, 400]
    img, _, (ox, oy) = TT.SZ.render(plan, "zalivka", TT.S, dict(TT.TRUTH, p=0.15), 7)
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    pk = copy.deepcopy(plan)
    for w in pk["levels"][0]["walls"]:
        if w["id"] == "p":
            w["from"], w["to"] = [xa_k, 0], [xb_k, 400]
    return pk, g, {"scale_px_per_unit_cm": TT.S, "shift_px": [ox, oy]}


def _p(plan):
    w = next(w for w in plan["levels"][0]["walls"] if w["id"] == "p")
    return np.array(w["from"], float), np.array(w["to"], float)


def test_povorot_kosaya_vstaet_na_risunok():
    """Плохой ловит: косая перегородка нарисована под 19,3° к вертикали листа, у Клода — под 11,3° (ошибка угла 8°, как Воронеж w15/w16) → стена
    повёрнута на линию рисунка (концы ≤ 3 см), в журнале поворот ≈ 8°, косая, предел 15°; соседи n и s сомкнуты (контур зелёный).
    ВЫКЛ (polosa_povorot false) — поворота нет (стена не повёрнута)."""
    pk, g, fit = _kosoj_list(230, 370, 260.1, 339.9)
    p3, zh = P.podtyanut(pk, g, fit, RP)
    r = {x["id"]: x for x in zh["steny"]}["p"]
    assert r["reshenie"] == "podtyanuta" and r.get("povorot"), r
    assert r["povorot"]["kosaya"] is True and r["povorot"]["predel_deg"] == 15.0 and 6.5 <= abs(r["povorot"]["ugol_deg"]) <= 9.5, r["povorot"]
    A, B = _p(p3)
    assert np.hypot(*(A - [230, 0])) <= 3.0 and np.hypot(*(B - [370, 400])) <= 3.0, (A, B)
    _p4, zh4 = P.podtyanut(pk, g, fit, dict(RP, polosa_povorot=False))
    r4 = {x["id"]: x for x in zh4["steny"]}["p"]
    assert not r4.get("povorot"), r4


def test_povorot_rovnaya_ne_privorachivaetsya():
    """Плохой ловит («чужая не приворачивается», TG 3020): у Клода перегородка ровная (вертикаль листа), рисунок под 19,3° — ровной предел 3°,
    стена не поворачивается на рисунок; другие стены не повёрнуты."""
    pk, g, fit = _kosoj_list(230, 370, 300, 300)
    p3, zh = P.podtyanut(pk, g, fit, RP)
    A, B = _p(p3)
    ug = abs(math.degrees(math.atan2(B[0] - A[0], B[1] - A[1])))
    assert ug <= 3.0 + 1e-6, (ug, {x["id"]: x["prichina"] for x in zh["steny"]})
    assert not any((x.get("povorot") or {}).get("ugol_deg") and abs(x["povorot"]["ugol_deg"]) > 3.0 and x["reshenie"] == "podtyanuta" for x in zh["steny"])


def test_povorot_bolshe_predela_ne_delaem():
    """Плохой ловит: косая, рисунок отличается от Клода на 18° (больше предела 15°) — стену не поворачиваем (концы Клода на месте ±0,5 см)."""
    pk, g, fit = _kosoj_list(130, 470, 300 - 200 * math.tan(math.radians(22.4)), 300 + 200 * math.tan(math.radians(22.4)))
    A0, B0 = _p(pk)
    p3, zh = P.podtyanut(pk, g, fit, RP)
    A, B = _p(p3)
    r = {x["id"]: x for x in zh["steny"]}["p"]
    assert np.hypot(*(A - A0)) <= 0.5 and np.hypot(*(B - B0)) <= 0.5, (r, A, B)


def test_glavnye_osi_i_kosaya():
    """Оси (TG 3033): гистограмма углов, взвешенная длиной — план под 30° даёт ось 30°; отход стены от осей по модулю 90°."""
    wcm = [(np.array([0.0, 0.0]), np.array([math.cos(math.radians(30)) * 500, math.sin(math.radians(30)) * 500])),
           (np.array([0.0, 0.0]), np.array([-math.sin(math.radians(30)) * 300, math.cos(math.radians(30)) * 300])),
           (np.array([0.0, 0.0]), np.array([100.0, 0.0]))]
    assert abs(PL.glavnaya_os(wcm) - 30.0) <= 0.5
    assert abs(PL.otkhod_ot_osej(*wcm[2], 30.0) - 30.0) < 1e-6 and PL.otkhod_ot_osej(*wcm[1], 30.0) < 1e-6
    assert abs(PL.otkhod_ot_osej(np.array([0.0, 0.0]), np.array([100.0, 100.0]), 0.0) - 45.0) < 1e-6


def test_polosa_krupnyj_tolko_gde_b_molchit():
    """Крупный лист (1 px/см), у перегородки нет своего замера толщины (прежняя Б — «не измерена»): polosa_krupnyj — стена идёт Б-полосой к середине
    рисунка (310 → 300 ±1,5 см), в сводке polosa.krupnyj; ВЫКЛ (polosa_krupnyj false) — как было, стена на месте; стены со своим замером — прежняя Б."""
    pk, g, fit = _kosoj_list(300, 300, 310, 310)
    p3, zh = P.podtyanut(pk, g, fit, RP)
    A, B = _p(p3)
    assert abs(A[0] - 300) <= 1.5 and abs(B[0] - 300) <= 1.5, ({x["id"]: x["prichina"] for x in zh["steny"]}, A, B)
    assert zh["svodka"]["polosa"].get("krupnyj") is True
    p4, zh4 = P.podtyanut(pk, g, fit, dict(RP, polosa_krupnyj=False))
    A4, B4 = _p(p4)
    assert abs(A4[0] - 310) < 1e-6 and abs(B4[0] - 310) < 1e-6, {x["id"]: x["prichina"] for x in zh4["steny"]}
    p2, _ = T.tolshchina_v_plan(pk, g, fit)
    _p5, zh5 = P.podtyanut(p2, g, fit, RP)
    assert not any(x.get("polosa") and x["id"] != "p" and x.get("reshenie") == "podtyanuta" for x in zh5["steny"])


def _steny_cm(plan):
    return {w["id"]: np.array(w["from"] + w["to"], float) for lv in plan["levels"] for w in lv["walls"]}


def test_shag1_dvazhdy_kak_odin_raz():
    """Идемпотентность (директор 01.12, 200223): шаг 1 на своём итоге (σ листа — по исходному плану Клода, ishodnyj=) не двигает ни одной стены больше 0,5 см —
    и после поворота косой (ошибка угла 8°), и после параллельного сдвига ровной (10 см)."""
    for xa, xb, xa_k, xb_k in ((230, 370, 260.1, 339.9), (300, 300, 310, 310)):
        pk, g, fit = _kosoj_list(xa, xb, xa_k, xb_k)
        p1, z1 = P.podtyanut(pk, g, fit, RP)
        assert z1["svodka"]["podtyanuto"] >= 1, z1["svodka"]
        p2, z2 = P.podtyanut(p1, g, fit, RP, ishodnyj=pk)
        s1, s2 = _steny_cm(p1), _steny_cm(p2)
        assert all(np.abs(s1[w] - s2[w]).max() <= 0.5 for w in s1), ({w: (s1[w], s2[w]) for w in s1 if np.abs(s1[w] - s2[w]).max() > 0.5}, z2["svodka"])


def test_sigma_lista_po_ishodnomu_planu():
    """σ листа — одно число по исходному плану Клода (директор 01.12): повторный прогон с ishodnyj= меряет полосы при той же σ, что первый;
    sg_lista = σ первого прохода polosa_urovnya."""
    pk, g, fit = _kosoj_list(300, 300, 310, 310)
    _p1, z1 = P.podtyanut(pk, g, fit, RP)
    _p2, z2 = P.podtyanut(_p1, g, fit, RP, ishodnyj=pk)
    sg1 = {r["id"]: (r.get("polosa_zamer") or {}).get("sg") for r in z1["steny"]}
    sg2 = {r["id"]: (r.get("polosa_zamer") or {}).get("sg") for r in z2["steny"]}
    assert sg1["n"] is not None and sg1["n"] == sg2["n"] == sg1["s"], (sg1, sg2)


def test_pero_lista_ne_po_odnoj_stene():
    """Перо листа — медиана «двух граней» в допуске толщины не меньше чем по polosa_pero_sten_min стенам; меньше — пера нет (стенд v2, spb-14409196:
    перо по одной стене отбросило 13 залитых стен)."""
    kon = {"r2": 0.99, "forma": "kontur", "W_px": 20.0, "T_px": 18.0, "p_px": 3.0, "sg": 0.5}
    zal = {"r2": 0.99, "forma": "zalivka", "W_px": 18.0, "T_px": 18.0, "sg": 0.5}
    assert RP["polosa_pero_sten_min"] == 3
    assert PL._sg_pero({1: kon, 2: zal, 3: zal}, RP)[1] is None
    assert PL._sg_pero({1: kon, 2: dict(kon, p_px=4.0), 3: zal}, RP)[1] is None
    assert PL._sg_pero({1: kon, 2: dict(kon, p_px=4.0), 3: dict(kon, p_px=5.0), 4: zal}, RP)[1] == 4.0


def test_cep_tolsh_sovmestimy():
    """Соосный попутчик едет за лидером цепочки, только если толщины Клода в пределах cep_tolsh_otnosh (1,5); толщин нет — оба наружные или оба нет
    (стенд v2 rab-1: samara-10758870 внутренняя w17 за наружной w5 — не едет; Воронеж w1–w4 по 40 см — едут)."""
    assert RP["cep_tolsh_otnosh"] == 1.5
    assert P._tolsh_sovmestimy({"thickness": 0.4}, {"thickness": 0.35}, RP)
    assert not P._tolsh_sovmestimy({"thickness": 0.4}, {"thickness": 0.1}, RP)
    assert not P._tolsh_sovmestimy({"kind": "exterior"}, {"kind": "interior"}, RP)
    assert P._tolsh_sovmestimy({"kind": "interior"}, {"kind": "partition"}, RP)
    assert P._tolsh_sovmestimy({"kind": "exterior"}, {"kind": "exterior"}, RP)


def test_cep_tolsh_poputchik_ne_edet():
    """Цепочка из толстой (лидер, своя полоса) и соосной тонкой: при cep_tolsh_otnosh тонкая за лидером не едет; ключ 0 — едет, как раньше."""
    walls = [{"id": "a", "thickness": 0.4}, {"id": "b", "thickness": 0.1}]
    wcm = [(np.array([0.0, 0.0]), np.array([300.0, 0.0])), (np.array([300.0, 0.0]), np.array([500.0, 0.0]))]
    geo = {0: (walls, wcm, {})}
    def _pred():
        return {(0, 0): {"reshenie": "dvigat", "d_cm": 4.0, "prichina": "Б-полоса: к середине полосы", "uv": 1.0, "predel_cm": 10.0, "polosa": True},
                (0, 1): {"reshenie": "net", "prichina": "полоса: полосы нет"}}
    topx = lambda pts: np.asarray(pts, float)
    k1 = P._kandidaty(_pred(), geo, topx, 1.0, set(), RP)
    assert len(k1) == 1 and k1[0]["ch"] == [0], k1
    k0 = P._kandidaty(_pred(), geo, topx, 1.0, set(), dict(RP, cep_tolsh_otnosh=0))
    assert len(k0) == 1 and sorted(k0[0]["ch"]) == [0, 1], k0


def test_polosa_sg_oba_ustojchivost():
    """«Полоса и при своей σ» (polosa_sg_oba): принятая при σ листа середина есть среди прошедших при своей σ (±polosa_sg_dop_cm) — годна; нет — причина;
    ключ ВЫКЛ — не проверяем."""
    R = dict(RP, polosa_sg_oba=True, polosa_sg_dop_cm=2.0)
    o = {"d_cm": 5.0, "prosli": [(5.0, 30.0)]}
    assert PL._ustojchiva(o, {"prosli": [(6.5, 30.0)]}, R) == ""
    assert "своей σ" in PL._ustojchiva(o, {"prosli": [(12.0, 30.0)]}, R)
    assert "своей σ" in PL._ustojchiva(o, {"prosli": [], "pochemu_net": "полосы нет"}, R)
    assert PL._ustojchiva(o, {"prosli": []}, dict(R, polosa_sg_oba=False)) == ""


def _izgib_list(xk, sdvig_px, dolya=0.35):
    """лист: перегородка p нарисована прямо по x = 300; последние `dolya` её длины на картинке уходят дугой вбок до sdvig_px (изгиб страницы у корешка —
    Воронеж w13); у Клода p — по x = xk."""
    pk, g, fit = _kosoj_list(300, 300, xk, xk)
    g = g.copy()
    ox, oy = fit["shift_px"]
    x0 = int(round(ox + 300 * TT.S))
    w = int(round(60 * TT.S))
    y0, y1 = int(round(oy + (400 * (1 - dolya)) * TT.S)), int(round(oy + 385 * TT.S))
    for y in range(y0, y1):                                             # дуга: увод растёт от 0 до sdvig_px к концу (квадратично)
        g[y, x0 - w:x0 + w] = np.roll(g[y, x0 - w:x0 + w].copy(), int(round(sdvig_px * ((y - y0) / max(y1 - y0, 1)) ** 2)))
    return pk, g, fit


def test_polosa_kuski_izgib():
    """Изгиб страницы (Воронеж w13): прямая полоса на 65 % длины, дальше дугой вбок до 15 см — полоса целиком не проходит (опоры мало), по кускам стена
    встаёт на прямую большинства (300 ±1,5 см); −контроль: polosa_kuski ВЫКЛ — стена на месте Клода (310); прямая полоса без изгиба — 300 и с кусками."""
    sh = int(round(15 * TT.S))
    pk, g, fit = _izgib_list(310, sh)
    p3, zh = P.podtyanut(pk, g, fit, RP)
    A, B = _p(p3)
    assert abs(A[0] - 300) <= 1.5 and abs(B[0] - 300) <= 1.5, ({x["id"]: x["prichina"] for x in zh["steny"]}, A, B)
    p4, zh4 = P.podtyanut(pk, g, fit, dict(RP, polosa_kuski=False))
    A4, B4 = _p(p4)
    assert abs(A4[0] - 310) < 1e-6 and abs(B4[0] - 310) < 1e-6, {x["id"]: x["prichina"] for x in zh4["steny"]}
    pk, g0, fit = _izgib_list(310, 0)
    p0, _ = P.podtyanut(pk, g0, fit, RP)
    A0, B0 = _p(p0)
    assert abs(A0[0] - 300) <= 1.5 and abs(B0[0] - 300) <= 1.5, (A0, B0)
    assert RP["polosa_kuski"] is True and RP["polosa_kuski_n"] == 8


def test_izgib_lista_priznak():
    """Признак листа «изгиб» (владелец TG 3149): синтетическая дуга 15 см у конца стены — стена легла по кускам, прогиб ≥ порога, est; прямой лист —
    по кускам 0 стен, прогиб 0, est нет; izgib_lista ВЫКЛ — поля в сводке нет. Прогиб считается по годным кускам вне прямой большинства."""
    pk, g, fit = _izgib_list(310, int(round(15 * TT.S)))
    _p3, zh = P.podtyanut(pk, g, fit, RP)
    iz = zh["svodka"]["izgib"]
    assert iz["sten"] == 1 and iz["progib_cm"] >= RP["izgib_progib_cm_min"] and iz["est"] is True, (iz, [x.get("polosa_zamer") for x in zh["steny"]])
    pk, g0, fit = _izgib_list(310, 0)
    _p0, zh0 = P.podtyanut(pk, g0, fit, RP)
    iz0 = zh0["svodka"]["izgib"]
    assert {kk: iz0[kk] for kk in ("sten", "progib_cm", "est", "soosnye_cm", "soosnye_est")} == {"sten": 0, "progib_cm": 0.0, "est": False, "soosnye_cm": 0.0,
                                                                                             "soosnye_est": False}, iz0
    _p4, zh4 = P.podtyanut(pk, g, fit, dict(RP, izgib_lista=False))
    assert "sten" not in zh4["svodka"].get("izgib", {}) and "izgib" not in P.podtyanut(pk, g, fit, dict(RP, izgib_lista=False, izgib_soosnye=False))[1]["svodka"]
    na = [(0, 0.0, 5.0, 10.0), (1, 1.0, 5.4, 10.0)]                                     # прямая y = 5: куски 0, 1 на ней; хвост 2, 3 уходит дугой к концу
    hv = [(2, 2.0, 9.0, 10.0), (3, 3.0, 11.0, 10.0), (3, 3.0, 25.0, 5.0)]               # (кусок, x, середина, ширина); ширина 5 — чужая линия, не берём
    assert PL.progib_cm((0.0, 5.0), na, na + hv, 1.0, 4, 1.0, 0.15) == 6.0
    sered = [(0, 0.0, 5.0, 10.0), (1, 1.0, 9.0, 10.0), (2, 2.0, 5.2, 10.0), (3, 3.0, 4.9, 10.0)]   # одиночный кусок в середине на 4 — чужая линия, не дуга
    assert PL.progib_cm((0.0, 5.0), [sered[0], sered[2], sered[3]], sered, 1.0, 4, 1.0, 0.15) == 0.2


def test_bez_polosy_kak_main():
    """Правила шага 1 по полосам (конец за стыком, ломаная цепочка, толщины попутчика, оба признака «изгиб») при vkl_b_polosa ВЫКЛ не действуют: Б на
    боевом /try (vkl_b ВКЛ) — как до ветки (стенд «равенство с main»: без этого на a1-075231 3 стены «по соседям», строка 7 → 10 подтянуто). Плохой ловит:
    ключ из BEZ_POLOSY есть в json и включён; с полосой — признак «изгиб» в сводке есть, без полосы — нет."""
    assert set(P.BEZ_POLOSY) <= set(RB) and all(RB[kk] for kk in P.BEZ_POLOSY) and RB["vkl_b_polosa"] is False
    pk, g0, fit = _izgib_list(310, 0)
    assert "izgib" in P.podtyanut(pk, g0, fit, RP)[1]["svodka"]
    assert "izgib" not in P.podtyanut(pk, g0, fit, dict(RP, vkl_b_polosa=False))[1]["svodka"]


def _soos_plan(ys, xs=(0, 300, 600, 900)):
    """уровень: стены a, b, c подряд по x, каждая на своей высоте ys (см)."""
    return {"units": "cm", "levels": [{"walls": [{"id": n, "from": [xs[i], ys[i][0]], "to": [xs[i + 1], ys[i][1]], "thickness": 0.4}
                                                  for i, n in enumerate("abc")]}]}


def test_izgib_soosnye_razoshlis():
    """Второй признак «изгиб» — соосные разошлись (директор router 01.12): a, b, c — одна прямая Клода (y = 0); a и b найдены на листе и легли на 10 и 4 см —
    разошлись на 6 см > порога 4, est; c не найдена (net) — не в счёт. −контроли: обе на 10 — 0; b с разворотом до 5,9 см — да; у Клода настоящий уступ
    12 см (b на y = 12; лист прямой — после подтяжки уступ тот же) — не одна прямая, 0; b «по соседям» — её место не с листа, 0; выключатель — полей нет."""
    pr = {(0, 0): {"reshenie": "podtyanuta"}, (0, 1): {"reshenie": "podtyanuta", "ochered": "цепочка"}, (0, 2): {"reshenie": "net"}}
    p0 = _soos_plan([(0, 0), (0, 0), (0, 0)])
    r = P.soosnye_razoshlis(p0, _soos_plan([(10, 10), (4, 4), (0, 0)]), pr, 1.0, RP)
    assert r == {"soosnye_cm": 6.0, "soosnye_pary": 1, "soosnye_steny": ["a", "b"], "soosnye_est": True}, r
    assert P.soosnye_razoshlis(p0, _soos_plan([(10, 10), (10, 10), (0, 0)]), pr, 1.0, RP)["soosnye_est"] is False
    rv = P.soosnye_razoshlis(p0, _soos_plan([(10, 10), (10, 16), (0, 0)]), pr, 1.0, RP)
    assert rv["soosnye_est"] is True and 5.5 <= rv["soosnye_cm"] <= 6.0, rv
    pu = _soos_plan([(0, 0), (12, 12), (12, 12)])                                                      # уступ у Клода — не одна прямая
    ru = P.soosnye_razoshlis(pu, _soos_plan([(0, 0), (12, 12), (12, 12)]), {**pr, (0, 2): {"reshenie": "na_meste"}}, 1.0, RP)
    assert ru["soosnye_cm"] == 0.0 and ru["soosnye_est"] is False and P._soosnye_gruppy(P._level_geom(pu["levels"][0], 1.0)[1], RP) == [[1, 2]], ru
    rs = P.soosnye_razoshlis(p0, _soos_plan([(10, 10), (4, 4), (0, 0)]), {**pr, (0, 1): {"reshenie": "podtyanuta", "ochered": "по соседям"}}, 1.0, RP)
    assert rs["soosnye_est"] is False and rs["soosnye_cm"] == 0.0, rs
    pk, g0, fit = _izgib_list(310, 0)
    _p, zh = P.podtyanut(pk, g0, fit, dict(RP, izgib_soosnye=False))
    assert "soosnye_cm" not in zh["svodka"]["izgib"]
    assert RP["izgib_soosnye"] is True and RP["izgib_soosnye_cm"] == 4.0


def test_izgib_pole_itoga():
    """Поле итога /try `etazhi.izgib` (TG 3149): из сводки подтяжки — {sten, progibCm, est} по выгрузке контракта (лишнее поле — ошибка схемы);
    подтяжки не было / признак выключен — поля нет."""
    import try_etazhi as TE
    import test_pipeline as TPL
    assert TE.izgib_lista_pole(None) is None and TE.izgib_lista_pole({'stroka': '', 'svodka': {}}) is None
    v = TE.izgib_lista_pole({'svodka': {'izgib': {'sten': 5, 'progib_cm': 1.0, 'est': False, 'soosnye_cm': 6.2, 'soosnye_pary': 2, 'soosnye_steny': ['w7', 'w10'],
                                                  'soosnye_est': True}}})
    assert v == {'sten': 5, 'progibCm': 1.0, 'est': False, 'soosnyeCm': 6.2, 'soosnyePary': 2, 'soosnyeSteny': ['w7', 'w10'], 'soosnyeEst': True}, v
    assert TE.izgib_lista_pole({'svodka': {'izgib': {'soosnye_cm': 0.0, 'soosnye_pary': 0, 'soosnye_steny': [], 'soosnye_est': False}}}) == {
        'soosnyeCm': 0.0, 'soosnyePary': 0, 'soosnyeSteny': [], 'soosnyeEst': False}
    sch = TPL.SCHEMA['properties']['etazhi']['properties']['izgib']
    assert TPL.check(sch, v) == [] and TPL.check(sch, dict(v, tekst='план нужен ровный')), TPL.check(sch, v)


def test_cep_izlom_odnim_vektorom():
    """Ломаная Клода: a (0,0)–(300,0) и b (300,0)–(500,14) — излом 4° (больше cep_ugol_grad 3°, меньше cep_izlom_grad 6°), обе своей полосой на 10 см:
    одна цепочка, едет одним вектором (стык a–b не рвётся); cep_izlom_grad 0 — две отдельные цепочки, как раньше; излом 8° — не цепочка."""
    walls = [{"id": "a", "thickness": 0.4}, {"id": "b", "thickness": 0.4}]

    def _geo(yb):
        return {0: (walls, [(np.array([0.0, 0.0]), np.array([300.0, 0.0])), (np.array([300.0, 0.0]), np.array([500.0, yb]))], {})}

    def _pred():
        return {(0, i): {"reshenie": "dvigat", "d_cm": 10.0, "prichina": "Б-полоса: к середине полосы", "uv": 1.0, "predel_cm": 20.0, "polosa": True} for i in (0, 1)}
    topx = lambda pts: np.asarray(pts, float)
    k1 = P._kandidaty(_pred(), _geo(14.0), topx, 1.0, set(), RP)
    assert len(k1) == 1 and sorted(k1[0]["ch"]) == [0, 1], k1
    assert P.izlom_cepochki([0, 1], _geo(14.0)[0][1], RP) and abs(k1[0]["d"][0] - k1[0]["d"][1]) < 1e-9, k1
    k0 = P._kandidaty(_pred(), _geo(14.0), topx, 1.0, set(), dict(RP, cep_izlom_grad=0))
    assert len(k0) == 2, k0
    k8 = P._kandidaty(_pred(), _geo(28.0), topx, 1.0, set(), RP)
    assert len(k8) == 2, k8


def _konec_sintez(dl, dr, xl=200.0, xr=300.0):
    """три соосные стены по y=0: найденные l (0..xl) и r (xr..500) сдвинуты по y на dl и dr, между ними — m без своей полосы."""
    walls = [{"id": "l", "thickness": 40, "kind": "exterior"}, {"id": "m", "thickness": 40, "kind": "exterior"}, {"id": "r", "thickness": 40, "kind": "exterior"}]
    xs = [(0.0, xl), (xl, xr), (xr, 500.0)]
    plan = {"units": "cm", "levels": [{"walls": [dict(w, **{"from": [a, 0.0], "to": [b, 0.0]}) for w, (a, b) in zip(walls, xs)], "rooms": [], "openings": []}]}
    cur = copy.deepcopy(plan)
    for w, d in ((cur["levels"][0]["walls"][0], dl), (cur["levels"][0]["walls"][2], dr)):
        w["from"][1] += d
        w["to"][1] += d
    wcm = [(np.array([a, 0.0]), np.array([b, 0.0])) for a, b in xs]
    geo = {0: (plan["levels"][0]["walls"], wcm, {})}
    prinyaty = [{"li": 0, "ch": [0], "n0": np.array([0.0, 1.0]), "d": {0: dl}}, {"li": 0, "ch": [2], "n0": np.array([0.0, 1.0]), "d": {2: dr}}]
    pred = {(0, 1): {"reshenie": "net", "prichina": "полоса: полосы нет"}}
    return plan, cur, prinyaty, geo, pred


def test_konec_za_stykom_mezhdu_dvumya():
    """Владелец TG 3136: две найденные соседки сдвинулись на 12 см — стена между ними (своей полосы нет) едет за ними обоими концами, с пометкой
    «вычислена по соседям»; −контроль: соседки разошлись в разные стороны (поворот 13°) — угол к соседу меняется больше konec_ugol_grad, не трогаем."""
    plan, cur, prinyaty, geo, pred = _konec_sintez(12.0, 12.0)
    out, ids = P.konec_za_stykom(plan, cur, prinyaty, geo, pred, 1.0, RP)
    m = out["levels"][0]["walls"][1]
    assert ids == ["m"] and abs(m["from"][1] - 12.0) < 0.01 and abs(m["to"][1] - 12.0) < 0.01, (ids, m)
    assert pred[(0, 1)]["reshenie"] == "podtyanuta" and "по соседям" in pred[(0, 1)]["prichina"]
    plan, cur, prinyaty, geo, pred = _konec_sintez(12.0, -12.0)
    out, ids = P.konec_za_stykom(plan, cur, prinyaty, geo, pred, 1.0, RP)
    assert ids == [] and out is cur and "угол" in pred[(0, 1)]["po_sosedyam_net"], pred


def test_konec_za_stykom_odin_sosed():
    """Один найденный соосный сосед l (+8 см): m едет вдоль своей нормали на его сдвиг, если второй конец — у поперечной r (её конец скользит по своей линии);
    −контроль: r соосна и не сдвинута — стык m–r рвётся, check_all красный, не трогаем; найденных нет — ничего."""
    plan, cur, prinyaty, geo, pred = _konec_sintez(8.0, 0.0)
    for p in (plan, cur):
        p["levels"][0]["walls"][2].update({"from": [300.0, 0.0], "to": [300.0, -200.0]})
    geo[0][1][2] = (np.array([300.0, 0.0]), np.array([300.0, -200.0]))
    out, ids = P.konec_za_stykom(plan, cur, prinyaty[:1], geo, pred, 1.0, RP)
    m, r = out["levels"][0]["walls"][1], out["levels"][0]["walls"][2]
    assert ids == ["m"] and abs(m["from"][1] - 8.0) < 0.01 and abs(m["to"][1] - 8.0) < 0.01, m
    assert abs(r["from"][0] - 300.0) < 0.01 and abs(r["from"][1] - 8.0) < 0.01, r
    plan, cur, prinyaty, geo, pred = _konec_sintez(8.0, 0.0)
    out, ids = P.konec_za_stykom(plan, cur, prinyaty[:1], geo, pred, 1.0, RP)
    assert ids == [] and "стыки" in pred[(0, 1)]["po_sosedyam_net"], pred
    plan, cur, _pr, geo, pred = _konec_sintez(8.0, 8.0)
    assert P.konec_za_stykom(plan, cur, [], geo, pred, 1.0, RP) == (cur, [])


def test_tenzor_kesh_po_samomu_listu():
    """Кэш структурного тензора держит сам лист: новый лист того же размера получает свой тензор, не прежний (ключ по id(g) отдавал тензор удалённого листа —
    test_polosa_krupnyj_tolko_gde_b_molchit падал по порядку тестов, 01.12)."""
    g1 = np.zeros((40, 40), np.uint8)
    g1[:, 20:] = 255
    J1 = PL._tenzor(g1)
    g2 = np.zeros((40, 40), np.uint8)
    g2[20:, :] = 255
    J2 = PL._tenzor(g2)
    assert PL._TENZ["g"] is g2 and float(J2[2].max()) > 0 and float(J2[0].max()) == 0.0 and float(J1[0].max()) > 0


def test_shag0_storozh_soglasie_startov():
    """Сторож «согласие стартов» (директор router 01.12; Воронеж a1-211010 — из сбитых стартов шаг 0 принимал другой итог в 11 см от верного):
    в репо ВКЛ, 4 старта ± 10 см / ± 1°, допуск 2 см. Хороший молчит: сбитая (10, −6) см 0,8° — 4 старта сошлись к тому же итогу (≤ 2 см), принят, итог верен.
    Плохой ловит: допуск недостижим (0) — не принят, причина со списком расхождений, кандидат в журнале. ВЫКЛ (0 стартов) — стартов в журнале нет, итог тот же."""
    R = P.load_rules()
    assert R["shag0_starty"] == 4 and R["shag0_starty_sdvig_cm"] == 10.0 and R["shag0_starty_povorot_deg"] == 1.0 and R["shag0_starty_dopusk_cm"] == 2.0
    plan, g, fit = _list()
    fb = _sbit(fit, 10, -6, 0.8)
    f1, z = SV.sovmestit(plan, g, fb, R0)
    assert f1 is not None and z["prinyat"] and len(z["starty"]) == 4, z
    assert all(s["otkhod_cm"] is not None and s["otkhod_cm"] <= 2.0 for s in z["starty"]), z["starty"]
    assert _uhod_cm(f1, fit, plan) <= 1.5
    pts = np.array([w[e] for w in plan["levels"][0]["walls"] for e in ("from", "to")], float)
    st = SV.sbitye_starty(fb, pts, pts.mean(0), R0)
    assert len(st) == 4 and all(8.0 <= SV.otkhod_cm(fb, x, pts)[0] <= 14.0 for x in st), [SV.otkhod_cm(fb, x, pts) for x in st]
    f2, z2 = SV.sovmestit(plan, g, fb, dict(R0, shag0_starty_dopusk_cm=0.0))
    assert f2 is None and z2["prichina"].startswith("сбитые старты не сходятся") and z2["fit_kandidat"] and len(z2["starty"]) == 4, z2
    f3, z3 = SV.sovmestit(plan, g, fb, dict(R0, shag0_starty=0))
    assert f3 is not None and "starty" not in z3 and _uhod_cm(f3, f1, plan) <= 1e-6


def test_polosa_dver_edet_so_stenoj(monkeypatch):
    """Дверь едет со своей стеной (владелец TG 3145, Воронеж a1-211010 w7–w9): перегородка из двух соосных кусков, p2 — почти вся дверь, своей полосы
    нет; ведущий p1 — Б-полоса с опорой на обеих гранях. Плохой ловит: сторож «у соосной проёмы» держал всю цепочку — теперь оба куска встают на
    середину полосы, дверь d1 остаётся на p2 с тем же смещением. −контроли: выключатель false — цепочка стоит, как было; ведущий без своей полосы
    (замер толщины, мерка 471) — `test_b_soosnaya_s_proemami_ne_edet`, сторож держит."""
    import tolshchina_sintez as SZ
    plan = _plan_s_dveryu()
    img, _, (ox, oy) = SZ.render(plan, 'kontur', TT.S, dict(TT.TRUTH, p1=0.15, p2=0.15), 7)
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    fit = {'scale_px_per_unit_cm': TT.S, 'shift_px': [ox, oy]}
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        if w['id'] in ('p1', 'p2'):
            w['from'] = [w['from'][0] + 8, w['from'][1]]
            w['to'] = [w['to'][0] + 8, w['to'][1]]
    p2, gm, fm = _melkij(p, g, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, dict(RP, cep_proemy_za_polosoj=False))                       # было: сторож держит цепочку
    by = {r['id']: r for r in zh['steny']}
    assert by['p1']['reshenie'] == 'net' and 'проёмы' in by['p1']['prichina'], by['p1']
    assert abs(_x(p3, 'p1') - 308) < 1e-6 and abs(_x(p3, 'p2') - 308) < 1e-6
    p3, zh = P.podtyanut(p2, gm, fm, RP)                                                          # стало: дверь едет со стеной
    by = {r['id']: r for r in zh['steny']}
    assert by['p1']['reshenie'] == 'podtyanuta' and by['p1'].get('polosa') and min(by['p1']['polosa_zamer']['opora']) >= RP['polosa_opora_min'], by['p1']
    assert by['p2']['reshenie'] == 'podtyanuta' and by['p2'].get('za_polosoj'), by['p2']
    assert abs(_x(p3, 'p1') - 300) <= 2.5 and abs(_x(p3, 'p2') - 300) <= 2.5, (_x(p3, 'p1'), _x(p3, 'p2'))
    d1 = next(o for o in p3['levels'][0]['openings'] if o['id'] == 'd1')
    assert d1['wall'] == 'p2' and d1['offset'] == 15 and d1['width'] == 120, d1


def _okna_list(okna, linii=True):
    """лист «два контура» (TT, s 2), у стены n окна (offset, width) см: в плане проёма НЕТ (Клод окно не дал); на листе грани в окне прерваны (белое),
    внутри — рама: 3 тонкие линии вдоль стены в 16 см при толщине 30 и торцы. linii=False — только белые разрывы граней (−контроль: не окно)."""
    plan = TT._plan()
    plan['levels'][0]['openings'] = [{'id': 'o%d' % i, 'wall': 'n', 'offset': a, 'width': b, 'type': 'window'} for i, (a, b) in enumerate(okna)]
    img, _, (ox, oy) = TT.SZ.render(plan, 'kontur', TT.S, TT.TRUTH, 7)
    g = (img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)).copy()
    if linii:
        for a, b in okna:
            X0, X1 = int(round(ox + a)), int(round(ox + a + b))
            for y in (-8, 0, 8):
                cv2.line(g, (X0, int(round(oy + y))), (X1, int(round(oy + y))), 0, 2)
            for X in (X0, X1):
                cv2.line(g, (X, int(round(oy - 8))), (X, int(round(oy + 8))), 0, 2)
    st = P.Stena(*T.to_px_fn({'scale_px_per_unit_cm': TT.S, 'shift_px': [ox, oy]}), np.array([0.0, 0.0]), np.array([600.0, 0.0]))
    st.T, st.opens, st.konec = 30.0, [], [(15.0, False), (15.0, False)]                # стена n по плану без проёмов
    return g, st


def test_polosa_okna_na_liste():
    """Окна на листе (директор router 01.12, Воронеж a1-211010 w14): у толстой стены «двумя линиями» окна — грани прерваны, внутри 3 тонкие линии рамы
    уже стены; в плане окна нет. Плохой ловит: без правила профиль стены смешан с рамой — полосы нет; с правилом окна найдены по месту и вынуты,
    полоса — та же ширина и середина, что у стены без окон, пара граней опорна. Хороший молчит: стена без окон и белые разрывы без рамы — как без правила."""
    RO = dict(RP, polosa_okna=True)
    g0, st0 = _okna_list([])
    o0 = PL.zamer(g0, st0, [], RO)
    assert o0['forma'] == 'kontur' and abs(o0['W_cm'] - 30) <= 2 and abs(o0['d_cm']) <= 1.5 and not getattr(st0, 'okna_lista', None), o0
    okna = [(60, 190), (330, 210)]
    g, st = _okna_list(okna)
    ob = PL.zamer(g, st, [], dict(RP, polosa_okna=False))                              # было: рама в профиле — полосы нет
    assert ob.get('pochemu_net'), ob
    st = _okna_list(okna)[1]
    o = PL.zamer(g, st, [], RO)                                                       # стало
    assert not o['pochemu_net'] and o['forma'] == 'kontur', o
    assert abs(o['W_cm'] - o0['W_cm']) <= 1.5 and abs(o['d_cm'] - o0['d_cm']) <= 1.5, (o, o0)
    assert PL.para_ok(o, RP), o
    assert len(st.okna_lista) == 2 and all(abs(a - a0) <= 5 and abs(b - b0) <= 8 for (a, b), (a0, b0) in zip(st.okna_lista, okna)), st.okna_lista
    o1 = PL.zamer(*_okna_list([(100, 90)]), [], RO)                                     # одно окно — та же полоса
    assert abs(o1['W_cm'] - o0['W_cm']) <= 1.5 and abs(o1['d_cm'] - o0['d_cm']) <= 1.5, o1
    gp, sp = _okna_list(okna, linii=False)                                              # −контроль: разрывы без рамы — не окна, как без правила
    op = PL.zamer(gp, sp, [], RO)
    sq = _okna_list(okna, linii=False)[1]
    oq = PL.zamer(gp, sq, [], dict(RP, polosa_okna=False))
    assert not getattr(sp, 'okna_lista', None) and (op['d_cm'], op['W_cm'], op['pochemu_net']) == (oq['d_cm'], oq['W_cm'], oq['pochemu_net']), (op, oq)


def _les_list(polosy, tk=14.0, L=600.0, S=2.0, pen=2):
    """лист для лесенки и «по частям» (директор router 01.12): белый, стена Клода n — горизонтальная 0..L см по y = 0, толщина tk; на листе только
    `polosy` — (смещение см, ширина см, от см, до см): ширина > 0 — пара граней, 0 — одна линия (размерная, край мебели)."""
    ox, oy = 60.0, 260.0
    g = np.full((int(2 * oy), int(L * S + 2 * ox)), 255, np.uint8)
    for d, w, a, b in polosy:
        for y in ((d - w / 2.0, d + w / 2.0) if w else (d,)):
            Y = int(round(oy + y * S))
            cv2.line(g, (int(round(ox + a * S)), Y), (int(round(ox + b * S)), Y), 0, pen)
    st = P.Stena(*T.to_px_fn({'scale_px_per_unit_cm': S, 'shift_px': [ox, oy]}), np.array([0.0, 0.0]), np.array([L, 0.0]))
    st.T, st.opens, st.konec = tk, [], [(tk / 2.0, False), (tk / 2.0, False)]
    return g, st


RCH = dict(RP, polosa_po_chastyam=True)


def test_polosa_po_chastyam():
    """(1) «полоса по частям длины» (владелец TG 3151, Воронеж a1-211010 w28): зоны стыков/концов (вырезы профиля) — вне знаменателя опоры, как проёмы
    плана; порог покрытия — polosa_chasti_pokrytie_min. Плохой ловит: пропуск посередине без выреза (обе грани прерваны) при покрытии ниже прежнего
    порога — «разрыв», не берём. Хороший молчит: ВЫКЛ — прежние покрытие и опора; пропуск против выреза — не разрыв."""
    assert RCH['polosa_chasti_pokrytie_min'] == 0.5 and PL.pokrytie_min(RCH) == 0.5 and PL.pokrytie_min(dict(RP, polosa_po_chastyam=False)) == 0.6
    cols = np.arange(520)
    assert PL.razryv(cols, 4, {0, 1, 3})                                                # пропуск посередине, столбцы подряд — разрыв
    assert not PL.razryv(np.r_[0:300, 380:600], 4, {0, 1, 3})                           # пропущенный кусок на вырезе (стык/проём) — не разрыв
    assert not PL.razryv(cols, 4, {0, 1}) and not PL.razryv(cols, 4, {2})               # пропуск с края — не «посередине»
    st = SimpleNamespace(T=30.0)
    assert PL.povtoryaet(_o(pokrytie=0.5), st, RCH) == ''
    assert PL.povtoryaet(_o(pokrytie=0.5, razryv=True), st, RCH) == 'разрыв полосы посередине'
    assert PL.povtoryaet(_o(pokrytie=0.67, razryv=True), st, RCH) == ''                 # по прежнему порогу полоса целая — пропуск прощён, как было
    assert PL.povtoryaet(_o(pokrytie=0.4), st, RCH) == 'полоса не по всей длине'
    assert PL.povtoryaet(_o(pokrytie=0.5, razryv=True), st, dict(RP, polosa_po_chastyam=False)) == 'полоса не по всей длине'
    g, st = _les_list([(0.0, 12.0, 0, 250), (0.0, 12.0, 350, 600)], tk=12.0)            # стык 250–350 см: граней нет
    o0 = PL.zamer(g, st, [(2.5, 3.5)], dict(RP, polosa_po_chastyam=False))
    g, st = _les_list([(0.0, 12.0, 0, 250), (0.0, 12.0, 350, 600)], tk=12.0)
    o1 = PL.zamer(g, st, [(2.5, 3.5)], RCH)
    assert min(o1['opora']) >= 0.95 > min(o0['opora']), (o0['opora'], o1['opora'])       # ВЫКЛ: стык в знаменателе (≈ 0,83); ВКЛ — вне
    assert abs(o1['d_cm'] - o0['d_cm']) <= 0.5 and abs(o1['W_cm'] - o0['W_cm']) <= 0.5, (o0, o1)


RL = dict(RCH, polosa_lesenka=True)


def _les(polosy, R=RL, **kw):
    """ступень 1 (zamer + predlozhenie) → лесенка; → (замер ступени 1, предложение лесенки)."""
    g, st = _les_list(polosy, **kw)
    o = PL.zamer(g, st, [], R)
    return o, PL.lesenka(g, st, [], o, PL.predlozhenie(o, st, R), R)


def test_lesenka_tonkaya_dalshe_okna():
    """(3) лесенка порогов (владелец TG 3159; TG 3156 — Воронеж w19/w23/w24 ГКЛ): тонкая перегородка (5 см) на 24 см от оси Клода (14 см) — на ступени 1
    (окно T + запас = 19 см, толщина ±60 %) полосы нет; ступень 2 (окно 30 см, толщина свободная) — единственная пара граней по всей длине → двигаем
    на её середину, stupen 2, толщина листа ≈ 5 см в ворота (t_cm). Хороший молчит: ВЫКЛ — как ступень 1; полоса у оси — ступень 1, лесенка не нужна."""
    for k_ in ('lesenka_okno_cm', 'lesenka_predel_cm', 'lesenka_w_min_cm', 'lesenka_w_max_cm'):
        assert isinstance(RL[k_], float), k_
    o, pr = _les([(24.0, 5.0, 0, 600)])
    assert o['pochemu_net'], o                                                          # ступень 1 — нет
    assert pr['reshenie'] == 'dvigat' and pr['stupen'] == 2, pr
    assert abs(abs(pr['d_cm']) - 24.0) <= 1.5, pr
    assert 3.5 <= pr['tolshchina_lista_cm'] <= 7.0 and pr['t_cm'] == pr['tolshchina_lista_cm'], pr
    RV1 = dict(RL, polosa_lesenka=False)
    o_, pr_ = _les([(24.0, 5.0, 0, 600)], R=RV1)
    assert pr_['reshenie'] == 'net' and 'stupen' not in pr_, pr_                          # ВЫКЛ — только ступень 1
    o, pr = _les([(3.0, 12.0, 0, 600)])                                                  # у оси, толщина как у Клода — ступень 1
    assert not o['pochemu_net'] and pr['reshenie'] == 'dvigat' and pr.get('stupen', 1) == 1, pr


def test_lesenka_minus_kontroli():
    """(3) минус-контроли (директор router 01.12): мебель и размерные линии рядом не захватываются. Плохой ловит: вторая пара линий (фасад шкафа)
    в окне по другую сторону — полоса не единственная; одна линия (размерная, край мебели) — тоньше lesenka_w_min_cm или опора одной грани; пара короче стены (изголовье
    кровати 150 из 600) — не по всей длине; пара дальше окна ступени (45 см) — нет. Во всех — стена не двигается, причина ступени 2 в журнале."""
    for polosy, why in (([(24.0, 5.0, 0, 600), (-23.0, 5.0, 0, 600)], ('не единственная',)),
                        ([(24.0, 0.0, 0, 600)], ('тоньше', 'опоры мало')),
                        ([(24.0, 5.0, 200, 350)], ('',)),
                        ([(45.0, 5.0, 0, 600)], ('',))):
        o, pr = _les(polosy)
        assert pr['reshenie'] == 'net' and pr.get('stupen') == 1 and pr.get('stupen2_net'), (polosy, pr)
        assert any(w_ in pr['stupen2_net'] for w_ in why), (polosy, pr['stupen2_net'])


def test_stupen2_gran_ne_polosa(monkeypatch):
    """(3) правка: ступень 2 (Воронеж w26 на угле рисунка): годны и полоса 44 см, и линия её грани (3,8 см, R² выше). Перекрывающиеся — одна полоса,
    берётся объемлющая (шире), не грань: ни «не единственная», ни стена толщиной 1,6 см. −контроль: две РАЗНЫЕ полосы в окне — по-прежнему не единственная."""
    g, st = _les_list([(0.0, 44.0, 0, 600)], tk=25.0)

    def zc(g_, D, Dm, valid, half, xs, wg, st_, c0, *a):
        if wg > 20 * st_.s:
            return {'r2': 0.94, 'd_cm': 0.6, 'W_cm': 44.4, 'lin': (0.0, 0.0)}
        return {'r2': 0.96, 'd_cm': round(st_.cm(c0), 1), 'W_cm': 3.8, 'lin': (0.0, 0.0)}
    monkeypatch.setattr(PL, '_zamer_c', zc)
    monkeypatch.setattr(PL, 'povtoryaet', lambda o, *a, **k: '')
    o = PL.stupen2(g, st, [], RL)
    assert not o.get('pochemu_net') and o['W_cm'] == 44.4, o
    g, st = _les_list([(-20.0, 6.0, 0, 600), (20.0, 6.0, 0, 600)], tk=25.0)          # две пары по 6 см в 40 см друг от друга
    monkeypatch.setattr(PL, '_zamer_c', lambda g_, D, Dm, valid, half, xs, wg, st_, c0, *a: {'r2': 0.95, 'd_cm': round(st_.cm(c0), 1), 'W_cm': 6.0, 'lin': (0.0, 0.0)})
    o = PL.stupen2(g, st, [], RL)
    assert 'не единственная' in (o.get('pochemu_net') or ''), o


def test_stupen2_mernaya_dlina():
    """(3) правка: ступень 2 (толщина свободная) — только при мерной длине ≥ max(lesenka_dlina_min_cm, lesenka_dlina_k × ширина). Плохой ловит
    (Воронеж w8 у двери): короткая стена, полоса 40 см почти своей длины — «мерной длины мало». Хороший молчит: та же полоса на длинной стене берётся;
    пороги 0 — короткая снова доходит до проверок полосы (смена поведения — по ключам json)."""
    assert RL['lesenka_dlina_min_cm'] == 60.0 and RL['lesenka_dlina_k'] == 1.5
    g, st = _les_list([(24.0, 40.0, 0, 50)], L=50.0)
    o = PL.stupen2(g, st, [], RL)
    assert 'мерной длины' in (o.get('pochemu_net') or ''), (o.get('mer_cm'), o.get('W_cm'), o.get('pochemu_net'))
    o = PL.stupen2(g, st, [], dict(RL, lesenka_dlina_min_cm=0.0, lesenka_dlina_k=0.0))
    assert 'мерной длины' not in (o.get('pochemu_net') or ''), o
    g, st = _les_list([(24.0, 40.0, 0, 600)])
    o = PL.stupen2(g, st, [], RL)
    assert not o.get('pochemu_net') and abs(o['d_cm'] - 24.0) <= 2.0 and 36.0 <= o['W_cm'] <= 44.0, o


def _ugol_list(polosy, ugol, tk=25.0, L=500.0, S=1.0, pen=2):
    """лист для (4) «лесенка на угле рисунка»: стена Клода — 0..L см по y = 0 (толщина tk); на листе пары граней `polosy` — (смещение см, ширина см),
    повёрнутые на `ugol` ° вокруг середины стены (ось Клода повёрнута против рисунка). → (лист, привязка, Stena, A, B)."""
    ox, oy = 80.0, 320.0
    g = np.full((int(2 * oy), int(L * S + 2 * ox)), 255, np.uint8)
    a = math.radians(ugol)
    c = np.array([L / 2.0, 0.0])
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    for d, w in polosy:
        for y in (d - w / 2.0, d + w / 2.0):
            p0, p1 = (rot @ (np.array(q) - c) + c for q in ((-20.0, y), (L + 20.0, y)))
            cv2.line(g, (int(round(ox + p0[0] * S)), int(round(oy + p0[1] * S))), (int(round(ox + p1[0] * S)), int(round(oy + p1[1] * S))), 0, pen)
    fit = {'scale_px_per_unit_cm': S, 'shift_px': [ox, oy]}
    topx, s = T.to_px_fn(fit)
    A, B = np.array([0.0, 0.0]), np.array([L, 0.0])

    def stena(A_, B_):
        st_ = P.Stena(topx, s, A_, B_)
        st_.T, st_.opens, st_.konec = tk, [], [(tk / 2.0, False), (tk / 2.0, False)]
        return st_
    return g, topx, s, stena, A, B


def _ugol(polosy, ugol, R, R_vykl=None):
    """ступень 1 + поиск угла один раз → лесенка при R (и при R_vykl, если дан — тот же замер). → (замер ступени 1, угол, предложение[, предложение ВЫКЛ])."""
    g, topx, s, stena, A, B = _ugol_list(polosy, ugol)
    st = stena(A, B)
    o = PL.zamer(g, st, [], R)
    r = PL.poisk_ugla(g, st, A, B, topx, s, [], R, 8.0)                             # предел поиска 8° — синтетике хватает, тест быстрее
    pr = PL.predlozhenie(o, st, R)
    u = (r, A, B, lambda A2, B2: (stena(A2, B2), []), True, 8.0)
    out = (o, r, PL.lesenka(g, st, [], o, pr, R, ugol=u))
    return out + (PL.lesenka(g, st, [], o, pr, R_vykl, ugol=u),) if R_vykl is not None else out


RU = dict(RL, polosa_lesenka_ugol=True)


def test_lesenka_na_ugle_risunka():
    """(4) «лесенка на угле рисунка» (директор router 01.12, Воронеж a1-211010 w26/w27): толстая косая на листе 45 см, у Клода 25 и ось повёрнута на 5°.
    Ступень 1 на своей оси — нет (рисунок уходит наискось), поиск угла находит ~5°, но на повёрнутой полоске толщина вне ±60 % — нет. Плохой ловит:
    ступень 2 на повёрнутой полоске — единственная пара граней, опора обеих → поворот на угол рисунка (±1°), середина — на середине полосы, толщина
    листа ≈ 45. Хороший молчит: ВЫКЛ — отказ, как было (причина ступени 2 — на своей оси)."""
    o, r, pr, pr_ = _ugol([(0.0, 45.0)], 5.0, RU, dict(RU, polosa_lesenka_ugol=False))
    assert o['pochemu_net'] and r is not None and abs(r[0] - 5.0) <= 1.0, (o.get('pochemu_net'), r and r[0])
    assert pr['reshenie'] == 'dvigat' and pr['stupen'] == 2 and pr.get('ugol_risunka_stupen') == 2, pr
    assert abs(pr['povorot']['ugol_deg'] - 5.0) <= 1.0 and abs(pr['d_cm']) <= 2.0, pr
    assert 40.0 <= pr['tolshchina_lista_cm'] <= 48.0, pr
    assert pr_['reshenie'] == 'net' and 'угле рисунка' not in (pr_.get('stupen2_net') or ''), pr_


def test_lesenka_na_ugle_minus_kontrol():
    """(4) минус-контроль: на повёрнутой полоске две пары граней (стена и параллельная ей обвязка/шкаф в окне в 10 см от грани) — неоднозначно,
    не двигаем (не единственная или опора граней); причина «на угле рисунка …» в журнале."""
    o, r, pr = _ugol([(0.0, 45.0), (-36.0, 8.0)], 5.0, RU)
    assert pr['reshenie'] == 'net' and 'на угле рисунка' in pr['stupen2_net'], pr


def _kos_list(d0, d1, w, L=600.0, tk=10.0, S=2.0):
    """лист для (А): стена Клода 0..L см по y = 0 (толщина tk); на листе пара граней ширины w, середина от d0 (x = 0) до d1 (x = L) — наклонная полоса."""
    ox, oy = 60.0, 300.0
    g = np.full((int(2 * oy), int(L * S + 2 * ox)), 255, np.uint8)
    for e in (-w / 2.0, w / 2.0):
        cv2.line(g, (int(ox), int(round(oy + (d0 + e) * S))), (int(round(ox + L * S)), int(round(oy + (d1 + e) * S))), 0, 2)
    st = P.Stena(*T.to_px_fn({'scale_px_per_unit_cm': S, 'shift_px': [ox, oy]}), np.array([0.0, 0.0]), np.array([L, 0.0]))
    st.T, st.opens, st.konec = tk, [], [(tk / 2.0, False), (tk / 2.0, False)]
    return g, st


RA = dict(RP, polosa_ugol_merno=True)


def test_ugol_po_mernoj():
    """(А) угол полосы — только при мерной длине ≥ polosa_ugol_merno_min_cm (Воронеж a1-211010 w30: 8,9° по 27,6 см из 142 — стыки и дверь съели
    остальное, а полоса — настоящая перегородка). Плохой ловит: на листе мерно 36 см (вырезы 0–2,64 м и 3–6 м), полоса под 3° → уклон не берём: 0,
    прямая параллельна оси через середину полосы, поворота по ней нет (povorot_po_lin ≈ 0°), середина та же; полоса под 9° (как w30) с короткой мерной —
    «угол не как у Клода» не звучит. Хороший молчит: та же полоса на всей длине (мерно 600) — угол и поворот ≈ 3° остаются; ВЫКЛ — как было."""
    assert RA['polosa_ugol_merno_min_cm'] == 40.0
    k3 = math.tan(math.radians(3.0))
    pol = (10.0 - 282.0 * k3, 10.0 + 318.0 * k3)                                      # середина полосы +10 см у x = 282 (середина мерного куска)
    bad = [(0.0, 2.64), (3.0, 6.0)]
    g, st = _kos_list(*pol, w=10.0)
    o = PL.zamer(g, st, bad, RA)
    assert not o['pochemu_net'] and o.get('ugol_net') and o['ugol'] == 0.0 and o['lin'][0] == 0.0 and abs(o['mer_cm'] - 36.0) <= 3.0, o
    assert abs(o['ugol_mer'] - k3) <= 0.02 and abs(PL.povorot_po_lin(o, st, st.A, st.B)[2]) < 0.01 and abs(o['d_cm'] - 10.0) <= 1.5, o
    g, st = _kos_list(*pol, w=10.0)
    o_ = PL.zamer(g, st, bad, dict(RA, polosa_ugol_merno=False))                      # ВЫКЛ — уклон меряется и на 36 см
    assert 'ugol_net' not in o_ and abs(o_['ugol'] - k3) <= 0.02 and abs(o_['d_cm'] - o['d_cm']) <= 0.5, o_
    g, st = _kos_list(*pol, w=10.0)                                                     # мерно вся длина — уклон остаётся
    o = PL.zamer(g, st, [], RA)
    assert 'ugol_net' not in o and abs(o['ugol'] - k3) <= 0.01 and o['mer_cm'] >= 500, o
    assert abs(abs(PL.povorot_po_lin(o, st, st.A, st.B)[2]) - 3.0) <= 0.5
    k9 = math.tan(math.radians(9.0))                                                   # w30: 9° по 27,6 см — угол не проверяем, остальное — как было
    o = PL.ugol_po_mernoj(_o(ugol=k9, lin=(k9, 4.0)), 27.6, 4.0, RA)
    assert PL.povtoryaet(o, SimpleNamespace(T=30.0), RA) == '' and o['ugol_mer'] == k9, o
    assert PL.povtoryaet(_o(ugol=k9, lin=(k9, 4.0)), SimpleNamespace(T=30.0), RA) == 'угол не как у стены Клода'


def test_ugol_po_mernoj_minus_kontroli():
    """(А) минус-контроли: короткая мерная (13,8 см, Воронеж w5/w24 — стена-окно), мусорный угол 70°, опоры нет → отказ остаётся (по опоре);
    мерная ≥ 40 см с уклоном 3° — угол и прямая не трогаются; ВЫКЛ — не трогаются и на короткой."""
    k = math.tan(math.radians(70.0))
    o = PL.ugol_po_mernoj(_o(ugol=k, lin=(k, 4.0), opora=(0.0, 0.0)), 13.8, 4.0, RA)
    assert o['ugol'] == 0.0 and o['ugol_net'] and PL.povtoryaet(o, SimpleNamespace(T=30.0), RA).startswith('опоры мало'), o
    k3 = math.tan(math.radians(3.0))
    for mer, R_ in ((45.0, RA), (13.8, dict(RA, polosa_ugol_merno=False))):
        o = PL.ugol_po_mernoj(_o(ugol=k3, lin=(k3, 4.0)), mer, 4.0, R_)
        assert o['ugol'] == k3 and o['lin'] == (k3, 4.0) and 'ugol_net' not in o and o['mer_cm'] == mer, o


RBZ = dict(RP, polosa_bezuprechna=True)


def test_bezuprechna_predel_stupeni2():
    """(Б) безупречной полосе — предел ступени 2 (Воронеж a1-211010 w6: полоса на +27 см при пределе наружной 35 — 22,5; покрытие 1,0, опора 0,78/1,0,
    ширина 30,6, прошедшая одна — Клод положил ось на внешнюю грань стыка). Плохой ловит: двигаем на +27 с пределом 30, в журнале predel_bezuprechnoj.
    Хороший молчит: ВЫКЛ — «сдвиг больше предела», как было; в пределе вида — обычный путь, без пометки."""
    assert (RBZ['bezupr_pokrytie_min'], RBZ['bezupr_opora_min'], RBZ['bezupr_tolsh_dop'], RBZ['lesenka_predel_cm']) == (0.9, 0.75, 0.15, 30.0)
    st = SimpleNamespace(T=35.0, s=2.0)
    assert P.predel_vida(35.0, RBZ) == 22.5
    w6 = dict(d_cm=27.0, W_cm=30.6, pokrytie=1.0, opora=(0.78, 1.0), prosli=[(27.0, 30.6)])
    pr = PL.predlozhenie(_o(**w6), st, RBZ)
    assert pr['reshenie'] == 'dvigat' and pr['predel_bezuprechnoj'] == 30.0 and pr['predel_cm'] == 30.0 and pr['d_cm'] == 27.0, pr
    pr = PL.predlozhenie(_o(**w6), st, dict(RBZ, polosa_bezuprechna=False))
    assert pr['reshenie'] == 'net' and pr['prichina'] == 'полоса: сдвиг больше предела', pr
    pr = PL.predlozhenie(_o(**dict(w6, d_cm=12.0)), st, RBZ)
    assert pr['reshenie'] == 'dvigat' and 'predel_bezuprechnoj' not in pr and pr['predel_cm'] == 22.5, pr


def test_bezuprechna_minus_kontroli():
    """(Б) минус-контроли: та же полоса на +27 см, но опора одной грани 0,5; прошедших полос две; толщина 20 при Клоде 35; покрытие 0,8; сдвиг 35 > 30
    → во всех отказ «сдвиг больше предела» (предел ступени 1 у небезупречной; у безупречной дальше предела ступени 2 — тоже)."""
    st = SimpleNamespace(T=35.0, s=2.0)
    w6 = dict(d_cm=27.0, W_cm=30.6, pokrytie=1.0, opora=(0.78, 1.0), prosli=[(27.0, 30.6)])
    for izm in (dict(opora=(0.5, 1.0)), dict(prosli=[(27.0, 30.6), (-8.0, 12.0)]), dict(W_cm=20.0), dict(pokrytie=0.8), dict(d_cm=35.0)):
        pr = PL.predlozhenie(_o(**dict(w6, **izm)), st, RBZ)
        assert pr['reshenie'] == 'net' and pr['prichina'] == 'полоса: сдвиг больше предела', (izm, pr)
        assert ('predel_bezuprechnoj' in pr) == ('d_cm' in izm), (izm, pr)                # безупречная дальше 30 — предел 30 в журнале, отказ


def _uzel_sintez(da, db, s_b=True, b_to=(300.0, -200.0), a_from=(0.0, 0.0), dc=None, b_dab=None, tk=25):
    """тройной узел (300, 0): a a_from–(300,0) и b (300,0)–b_to — с полосой (предел сдвига середины 30 см), кандидат каждой (a на da по y, b на db по своей
    нормали или поворотом b_dab = (сдвиг конца у узла, сдвиг дальнего)) не прошёл «контуры/стыки»; c (300,0)–(450,150) — без полосы (dc — с полосой, сдвиг
    по своей нормали). s_b=False — у b полосы нет (одна стена с полосой). tk — толщина a и b."""
    walls = [{"id": "a", "thickness": tk, "kind": "interior"}, {"id": "b", "thickness": tk, "kind": "interior"}, {"id": "c", "thickness": 20, "kind": "interior"}]
    xs = [(tuple(a_from), (300.0, 0.0)), ((300.0, 0.0), tuple(b_to)), ((300.0, 0.0), (450.0, 150.0))]
    plan = {"units": "cm", "levels": [{"walls": [dict(w, **{"from": list(a), "to": list(b)}) for w, (a, b) in zip(walls, xs)], "rooms": [], "openings": []}]}
    wcm = [(np.array(a, float), np.array(b, float)) for a, b in xs]
    geo = {0: (plan["levels"][0]["walls"], wcm, {})}
    styk = {"reshenie": "net", "prichina": "контуры/стыки не сошлись", "polosa": True}
    pred = {(0, 0): dict(styk), (0, 1): dict(styk) if s_b else {"reshenie": "net", "prichina": "полоса: полосы нет"},
            (0, 2): dict(styk) if dc is not None else {"reshenie": "net", "prichina": "полоса: полосы нет"}}
    kand = [{"li": 0, "ch": [0], "n0": np.array([0.0, 1.0]), "d": {0: da}, "predel": {0: 30.0}}]
    if s_b:
        ub = (wcm[1][1] - wcm[1][0]) / np.hypot(*(wcm[1][1] - wcm[1][0]))
        kand.append({"li": 0, "ch": [1], "n0": np.array([-ub[1], ub[0]]), "d": {1: db}, "predel": {1: 30.0}})
        if b_dab is not None:
            kand[-1]["dAB"] = {1: tuple(np.array(v, float) for v in b_dab)}
    if dc is not None:
        kand.append({"li": 0, "ch": [2], "n0": np.array([-0.5 ** 0.5, 0.5 ** 0.5]), "d": {2: dc}, "predel": {2: 30.0}})
    return plan, kand, geo, pred


RUZ = dict(RP, uzel_po_polosam=True)


def test_uzel_po_polosam():
    """(5) узел по полосам (директор router 01.12, Воронеж w26–w27–w28): две стены с полосой, порознь не сошедшиеся по стыкам, — узлом: каждая на середине
    своей полосы, узел = пересечение средних линий (308, 10), концы всех трёх — в него; c без полосы — концом за узлом, дальний на месте; журнал uzel.
    ВЫКЛ — ничего."""
    assert RUZ['uzel_styk_cm'] == 3.0 and RUZ['uzel_ugol_min_grad'] == 25.0 and RUZ['uzel_ukor_max_dolya'] == 0.5
    assert 'uzel_predel_cm' not in RUZ and 'uzel_vdol_cm' not in RUZ
    U = P.uzel_tochka([(np.array([0.0, 10.0]), np.array([1.0, 0.0])), (np.array([308.0, 0.0]), np.array([0.0, -1.0]))], 25.0)
    assert np.allclose(U, [308.0, 10.0]), U
    plan, kand, geo, pred = _uzel_sintez(10.0, 8.0)
    out, uz = P.uzel_po_polosam(plan, kand, [], geo, pred, 1.0, RUZ)
    w = {v["id"]: v for v in out["levels"][0]["walls"]}
    assert len(uz) == 1 and uz[0]["uzel"]["s_polosoj"] == ["a", "b"] and abs(uz[0]["uzel"]["sdvig_cm"] - 12.8) < 0.1, uz
    assert np.allclose(w["a"]["from"], [0.0, 10.0], atol=0.01) and np.allclose(w["a"]["to"], [308.0, 10.0], atol=0.01), w["a"]
    assert np.allclose(w["b"]["from"], [308.0, 10.0], atol=0.01) and np.allclose(w["b"]["to"], [308.0, -200.0], atol=0.01), w["b"]
    assert np.allclose(w["c"]["from"], [308.0, 10.0], atol=0.01) and np.allclose(w["c"]["to"], [450.0, 150.0], atol=0.01), w["c"]
    assert pred[(0, 0)]["reshenie"] == "podtyanuta" and "узел" in pred[(0, 0)]["prichina"] and pred[(0, 2)]["ochered"] == "по соседям", pred
    assert plan["levels"][0]["walls"][0]["to"] == [300.0, 0.0]                          # исходный план не тронут
    plan, kand, geo, pred = _uzel_sintez(10.0, 8.0)
    assert P.uzel_po_polosam(plan, kand, [], geo, pred, 1.0, dict(RUZ, uzel_po_polosam=False)) == (plan, [])


def test_uzel_dva_tolstyh_90():
    """(5) Воронеж w26/w27: две честные толстые (40 см) под 90°: a на середине полосы +16,5, b поворотом — середина +20 (в своём пределе 30), у узла уходит
    поперёк на 34. Узел (336,3; 16,5) удлиняет a на 36 вдоль — это ход от соседа (TG 3136), не дефект: двигаем все три."""
    plan, kand, geo, pred = _uzel_sintez(16.5, 20.0, b_dab=((34.0, 0.0), (6.0, 0.0)), tk=40)
    out, uz = P.uzel_po_polosam(plan, kand, [], geo, pred, 1.0, RUZ)
    w = {v["id"]: v for v in out["levels"][0]["walls"]}
    assert len(uz) == 1 and np.allclose(uz[0]["uzel"]["tochka_cm"], [336.3, 16.5], atol=0.1), (uz, pred)
    assert np.allclose(w["a"]["to"], [336.31, 16.5], atol=0.05) and np.allclose(w["b"]["to"], [306.0, -200.0], atol=0.05), w
    assert np.allclose(w["c"]["from"], [336.31, 16.5], atol=0.05) and np.allclose(w["c"]["to"], [450.0, 150.0], atol=0.01), w["c"]


def _uzel_net(da, db, R=RUZ, **kw):
    plan, kand, geo, pred = _uzel_sintez(da, db, **kw)
    out, uz = P.uzel_po_polosam(plan, kand, [], geo, pred, 1.0, R)
    assert out is plan and uz == [] and pred[(0, 0)]["reshenie"] == "net", (uz, pred)
    return pred[(0, 0)].get("uzel_net") or ""


def test_uzel_po_polosam_minus_kontroli():
    """(5) минус-контроли (директор router 01.12): вместо предела узла — то, что он дублирует. Ложная полоса (b уводит середину на 40 см) — отказ по проверке 1
    (её середина вне своего предела 30), не по пределу узла; третья ложная линия (c на 20 см мимо) уводит узел вдоль — МНК-остаток (3а); почти параллельные
    средние линии (11° < 25°) — отказ (2); короткая a (20 см) укорачивается узлом до 5 — отказ (3б), узел за её дальним концом — переворот (3б); у c без
    полосы угол меняется 7,6° — отказ; полоса только у одной стены узла — не узел."""
    assert 'своего предела' in _uzel_net(10.0, 40.0)
    assert 'МНК-остаток' in _uzel_net(10.0, 8.0, dc=20.0)
    assert 'почти параллельны' in _uzel_net(10.0, 5.0, b_to=(500.0, -40.0))
    assert 'a укорачивается' in _uzel_net(10.0, -15.0, a_from=(280.0, 0.0))
    assert 'a переворачивается' in _uzel_net(10.0, -25.0, a_from=(280.0, 0.0))
    assert 'угол' in _uzel_net(20.0, -20.0)
    assert _uzel_net(10.0, 8.0, s_b=False) == ''


def test_uzel_svobodnyj_konec():
    """(5) свободный конец стены узла (Воронеж w26 — проход прихожая/кухня): новый конец — на линии кромки комнаты у старого конца (туда же hold_fit ведёт
    вершину комнаты), а не просто по повороту — иначе кромка вдоль стены покрыта < 100 %. −контроль: у конца тело другой стены — конец не свободный, как был."""
    import hold_b as HB
    plan, kand, geo, pred = _uzel_sintez(10.0, 8.0)
    plan["levels"][0]["rooms"] = [{"id": "r", "polygon": [[0.0, 0.0], [300.0, 0.0], [300.0, -100.0], [0.0, -100.0]]}]
    walls, wcm, _o = geo[0]
    X = P.svobodnyj_konec(plan, 0, walls, wcm, 0, 0, np.array([5.0, 12.0]), np.array([308.0, 10.0]), 1.0, HB)
    assert abs(X[0]) < 0.01 and abs(X[1] - 12.033) < 0.01, X
    walls2 = walls + [{"id": "t", "thickness": 10}]
    wcm2 = wcm + [(np.array([0.0, 100.0]), np.array([0.0, -100.0]))]
    X = P.svobodnyj_konec(plan, 0, walls2, wcm2, 0, 0, np.array([5.0, 12.0]), np.array([308.0, 10.0]), 1.0, HB)
    assert np.allclose(X, [5.0, 12.0]), X


# ---------- «форма сохраняется» (T-20261202-2; советник 143, директор router 02.12: мера — ОТНОШЕНИЯ пар, не поворот стены) ----------
# Дом 600×400: фасад из 3 кусков внизу (f1, f2 — стена с дверью, f3), три наружные e1/e2/e4, внутренняя i1 (↔ e2/e4) и i2; косая k без пары.
RF = dict(P.load_rules(), vkl_a=False, vkl_b=True, vkl_b_polosa=True)


def _dom():
    W = [('e1', 0, 0, 600, 0), ('e2', 600, 0, 600, 400), ('f3', 600, 400, 300, 400), ('f2', 300, 400, 200, 400), ('f1', 200, 400, 0, 400), ('e4', 0, 400, 0, 0),
         ('i1', 300, 0, 300, 400), ('i2', 0, 200, 300, 200), ('k', 300, 300, 560, 330)]
    ws = [{'id': i, 'from': [a, b], 'to': [c, d], 'kind': 'exterior' if i[0] in 'ef' else 'interior'} for i, a, b, c, d in W]
    return {'version': 1, 'units': 'cm', 'levels': [{'id': 'L1', 'walls': ws}]}


def _preobr(plan, fn):
    """fn(id, (x, y)) → (x, y): преобразовать концы стен."""
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        w['from'], w['to'] = list(fn(w['id'], w['from'])), list(fn(w['id'], w['to']))
    return p


def _vrash(plan, wid, grad, kon='to'):
    """стена wid повёрнута на grad градусов вокруг своего начала (конец kon едет)."""
    w = next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)
    ox, oy = w['from'] if kon == 'to' else w['to']

    def f(i, p):
        if i != wid or p == [ox, oy]:
            return p
        r = math.radians(grad)
        dx, dy = p[0] - ox, p[1] - oy
        return (ox + dx * math.cos(r) - dy * math.sin(r), oy + dx * math.sin(r) + dy * math.cos(r))
    return _preobr(plan, f)


def test_forma_molchit_na_obshchem_i_kosoj():
    """Хороший молчит: сдвиг всего контура на 23 см, масштаб 1,03, общий поворот 1°, косая стена k, повёрнутая на −12,8°, — форма та же (общее подобие S не искажение)."""
    d = _dom()
    for p in (_preobr(d, lambda i, q: (q[0] + 23.0, q[1] - 9.0)),
              _preobr(d, lambda i, q: (q[0] * 1.03, q[1] * 1.03)),
              _preobr(d, lambda i, q: (q[0] * math.cos(math.radians(1)) - q[1] * math.sin(math.radians(1)), q[0] * math.sin(math.radians(1)) + q[1] * math.cos(math.radians(1)))),
              _vrash(d, 'k', -12.8)):
        fm = P.forma_iskazhenie(d, p, RF)
        assert not fm['ugly_narusheno'] and not fm['fasad_narusheno'], (fm['ugly_narusheno'], fm['fasad_narusheno'])


def test_forma_lovit_povorot_odnoj_rovnoj_i_uzla():
    """Плохой ловит: одна прямая внутренняя i1 (была ‖ e2/e4) повёрнута на 2,6° → пара i1–e2 нарушена, виновна i1; узел, повернувший соседа на 2,7° (i2 ⟂ i1/e4, конец уехал), —
    пара нарушена. Хороший молчит: та же поворотная стена, повёрнутая на угол рисунка своей полосы (svoi_ugol) — не искажение; и пара, которую поворот ДЕЛАЕТ ровнее."""
    d = _dom()
    fm = P.forma_iskazhenie(d, _vrash(d, 'i1', 2.6), RF)
    assert fm['ugly_narusheno'] and all(v['tip'] == 'para' for v in fm['ugly_narusheno']), fm
    assert any('i1' in v['steny'] and v['grad'] >= 2.0 and v['vinovnye'][0] == 'i1' for v in fm['ugly_narusheno']), fm['ugly_narusheno']
    fm = P.forma_iskazhenie(d, _vrash(d, 'i2', 2.7), RF)
    assert any('i2' in v['steny'] and v['grad'] >= 2.0 for v in fm['ugly_narusheno']), fm['ugly_narusheno']
    assert not P.forma_iskazhenie(d, _vrash(d, 'i1', 2.6), RF, svoi_ugol={'i1'})['ugly_narusheno']
    d2 = _vrash(d, 'i1', 0.8)                          # у Клода i1 чуть не ‖ e2 (0,8°); итог — ровно ‖: не хуже, чем было
    assert not P.forma_iskazhenie(d2, d, RF)['ugly_narusheno']


def test_forma_fasad_dver_so_stenoj():
    """Плохой ловит: фасад с дверью (владелец TG 3145/3258, aTTLy): кусок f3 соседний с f2 (стена двери) уехал на 27 см, f2 осталась — «разъехался», виновен f3.
    Хороший молчит: весь фасад на 23 см вместе — ничего; ВЫКЛ forma_fasad — тоже."""
    d = _dom()
    p = _preobr(d, lambda i, q: (q[0], q[1] + 27.0) if i == 'f3' else q)
    fm = P.forma_iskazhenie(d, p, RF)
    assert fm['fasad_narusheno'] and fm['fasad_narusheno'][0]['cm'] > 8.0 and 'f3' in fm['fasad_narusheno'][0]['vinovnye'], fm['fasad_narusheno']
    assert not P.forma_iskazhenie(d, p, dict(RF, forma_fasad=False))['fasad_narusheno']
    assert not P.forma_iskazhenie(d, _preobr(d, lambda i, q: (q[0], q[1] + 23.0) if i[0] in 'f' else q), dict(RF, forma_fasad_cm=30.0))['fasad_narusheno']


def test_forma_otkat_vinovnoj_cepochki(monkeypatch):
    """Плохой ловит: при нарушении формы виновная подтянутая стена откатывается (не весь шаг): причина «сверка формы», в журнале svodka.forma.otkat,
    верные стены остаются. Хороший молчит: без нарушения форма пишется в журнал, откатов нет."""
    plan, g, fit = _list()
    p2, gm, fm = _melkij(_sdvig(plan, 'p', 8), g, fit, monkeypatch)
    p3, zh = P.podtyanut(p2, gm, fm, RP)
    assert zh['svodka']['forma']['ugly_narusheno'] == [] and not zh['svodka']['forma']['otkat'] and abs(_x(p3, 'p') - 300) <= 2.0
    real = P.forma_iskazhenie

    def fake(plan0, plan1, R, svoi_ugol=()):
        f = real(plan0, plan1, R, svoi_ugol)
        if abs(_x(plan1, 'p') - _x(plan0, 'p')) > 1.0:
            f['ugly_narusheno'] = [{'uroven': 0, 'tip': 'para', 'steny': ['p', 'n'], 'grad': 2.6, 'vinovnye': ['p']}]
        return f
    monkeypatch.setattr(P, 'forma_iskazhenie', fake)
    p4, zh4 = P.podtyanut(p2, gm, fm, RP)
    by = {r['id']: r for r in zh4['steny']}
    assert by['p']['reshenie'] == 'net' and by['p']['prichina'].startswith('сверка формы'), by['p']
    assert abs(_x(p4, 'p') - 308) <= 0.5 and zh4['svodka']['forma']['otkat'], (_x(p4, 'p'), zh4['svodka']['forma'])


def test_provodka_gotovaya_stanovitsya_vyhodom_shaga(tmp_path):
    """T-30 fix 2: `ctx.podtyazhka_gotovaya` — план, выбранный защитой подтяжки нового плана, — выход шага: ничего не считается, план пишется как выход (вход — в do-podtyazhki, журнал с sha)."""
    import hashlib
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, True)
    raw, fraw = pc.read_text(encoding='utf-8'), fp.read_bytes()
    vybran = json.loads(raw)
    vybran['levels'][0]['walls'][0]['thickness'] = 0.123                                  # «выбранный защитой» — любой план, отличный от входа
    ctx.podtyazhka_gotovaya = {'plan': vybran, 'zh': {'stroka': 'защита', 'svodka': {'podtyanuto': 3}}, 'zashchita': {'reshenie': 'chastichno'}}
    r = TE.podtyazhka_sten(ctx, col, None, switch=sw)
    sha = hashlib.sha256(json.dumps(vybran, ensure_ascii=False).encode('utf-8')).hexdigest()
    assert r == {'stroka': 'защита', 'svodka': {'podtyanuto': 3}}
    assert hashlib.sha256(pc.read_bytes()).hexdigest() == sha and (pc.parent / 'plan-clean.do-podtyazhki.json').read_text(encoding='utf-8') == raw
    j = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert j['vyhod_sha'] == sha and j['zashchita'] == {'reshenie': 'chastichno', 'sha': sha} and fp.read_bytes() == fraw
    ctx.podtyazhka_gotovaya = {'plan': vybran, 'zh': {}, 'zashchita': {}}                  # повторная сборка: вход — снова чужой «до» (как её пишет build_result), выход тот же
    pc.write_text(raw, encoding='utf-8')
    TE.podtyazhka_sten(ctx, col, None, switch=sw)
    assert hashlib.sha256(pc.read_bytes()).hexdigest() == sha


def test_provodka_gotovaya_pri_vyklyuchennoj_podtyazhke_nichego_ne_pishet(tmp_path):
    TE, ctx, col, pc, fp, sw = _mk(tmp_path, False)
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_a=False, vkl_b=False)), encoding='utf-8')
    before = [x.read_bytes() for x in (pc, fp)]
    ctx.podtyazhka_gotovaya = {'plan': json.loads(pc.read_text(encoding='utf-8')), 'zh': {}, 'zashchita': {}}
    assert TE.podtyazhka_sten(ctx, col, None, switch=sw) is None
    assert [x.read_bytes() for x in (pc, fp)] == before and sorted(x.name for x in pc.parent.iterdir()) == ['overlay', 'plan-clean.json']
