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
    assert R['vkl_a'] is False and R['vkl_b'] is True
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
