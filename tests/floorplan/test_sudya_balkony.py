"""Балконы по тонкой линии и «окно потеряно» в судье наложения (T-20261203-14j; владелец TG 3843–3846; `tools/floorplan/etazhi/sudya_balkony.py`).
Синтетические листы по разобранным случаям (без листов объявлений, сети и моделей; CI, job floorplan). Масштаб 1 px = 1 см.
  L01: ограждение балкона — тонкая черта → было «мимо», с правилом А «на месте»; вектор в 30 см от черты → привязка переносит на неё, соседние стены идут следом;
  02: черта, продолжающаяся за обоими концами (грань стены дома), ограждением не принимается;
  L15: стена кухня–балкон с окном, на глухом участке дорисованная кодом дверь → было «мимо», стало «на месте»;
  Б: лист рисует окно, а в плане его нет → okno_poteryano; окно в плане есть (даже уже, чем на листе — L05) → не «потеряно»;
  выключатели по умолчанию ВЫКЛ → расчёт прежний, новых полей нет."""
import copy
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import sudya_balkony as SB  # noqa: E402
import sudya_nezavisimyj as SN  # noqa: E402

FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [0.0, 0.0]}
R = SN.load_rules()
VYKL = SB.load_rules()
A = dict(VYKL, vkl_tonkaya=True)
VSE = dict(VYKL, vkl_tonkaya=True, vkl_privyazka=True, vkl_okno=True)


def wall(i, a, b, t, kind='exterior'):
    return {'id': i, 'from': list(a), 'to': list(b), 'thickness': t, 'kind': kind}


def balkon(rail_y=520):
    """комната 100..500 × 100..400, под ней балкон до rail_y; стены дома 30 px, боковины балкона 20 px, ограждение — отдельная стена `rail` 20 см, на листе черта 2 px."""
    walls = [wall('top', (100, 100), (500, 100), 30), wall('left', (100, 100), (100, 400), 30), wall('right', (500, 100), (500, 400), 30), wall('mid', (100, 400), (500, 400), 30),
             wall('bl', (100, 400), (100, rail_y), 20), wall('br', (500, 400), (500, rail_y), 20), wall('rail', (100, rail_y), (500, rail_y), 20)]
    rooms = [{'id': 'r1', 'name': 'Комната', 'polygon': [[100, 100], [500, 100], [500, 400], [100, 400]]},
             {'id': 'b1', 'name': 'Балкон', 'use': 'balcony', 'polygon': [[100, 400], [500, 400], [500, rail_y], [100, rail_y]]}]
    return {'units': 'cm', 'levels': [{'walls': walls, 'rooms': rooms, 'openings': []}]}


def solid(g, a, b, t):
    h = t // 2
    cv2.rectangle(g, (min(a[0], b[0]) - h, min(a[1], b[1]) - h), (max(a[0], b[0]) + h, max(a[1], b[1]) + h), 0, -1)


def sheet_balkon(rail_y=520, prodolzhenie=False):
    g = np.full((700, 700), 255, np.uint8)
    for w in balkon(rail_y)['levels'][0]['walls']:
        if w['id'] != 'rail':
            solid(g, w['from'], w['to'], w['thickness'])
    x0, x1 = (0, 699) if prodolzhenie else (100, 500)
    cv2.line(g, (x0, rail_y), (x1, rail_y), 0, 2)
    return g


def status(plan, g, cfg, wid):
    return SN.sudya(plan, g, FIT, R, balkony=cfg)['steny'][wid]['status']


def test_vyklyucheno_po_umolchaniyu_i_raschet_prezhnij():
    assert not any(VYKL[k] for k in SB.KEYS)
    plan, g = balkon(), sheet_balkon()
    po_umolchaniyu = SN.sudya(plan, g, FIT, R)
    assert po_umolchaniyu['steny'] == SN.sudya(plan, g, FIT, R, balkony={})['steny']
    assert po_umolchaniyu['steny']['rail']['status'] == 'mimo'
    assert 'ograzhdenie' not in po_umolchaniyu['steny']['rail']
    assert 'steny_okno_poteryano' not in po_umolchaniyu['list']


def test_tonkaya_cherta_ograzhdeniya_na_meste():
    plan, g = balkon(), sheet_balkon()
    assert SB.vidy_sten(plan, A)['rail'] == {'balkon': True, 'ograzhdenie': True}
    assert SB.vidy_sten(plan, A)['top'] == {'balkon': False, 'ograzhdenie': False}
    assert status(plan, g, A, 'rail') == 'na_meste'


def test_net_cherty_ostaetsya_mimo():
    assert status(balkon(), sheet_balkon(rail_y=600), A, 'rail') == 'mimo'


def test_gran_doma_za_oboimi_koncami_ne_ograzhdenie():
    assert status(balkon(), sheet_balkon(prodolzhenie=True), A, 'rail') == 'mimo'


def test_privyazka_perenosit_ograzhdenie_na_chertu():
    plan, g = balkon(rail_y=520), sheet_balkon(rail_y=550)
    assert status(plan, g, A, 'rail') == 'mimo'
    ishodnyj = copy.deepcopy(plan)
    novyj, zh = SB.privyazat(plan, g, FIT, VSE, R)
    assert plan == ishodnyj
    w = {x['id']: x for x in novyj['levels'][0]['walls']}
    assert abs(w['rail']['from'][1] - 550) <= 3 and abs(w['rail']['to'][1] - 550) <= 3
    assert abs(w['bl']['to'][1] - w['rail']['from'][1]) < 1e-6 and w['bl']['from'] == [100, 400]
    assert [z['id'] for z in zh if not z.get('otkaz')] == ['rail']
    assert status(novyj, g, A, 'rail') == 'na_meste'


def test_privyazka_vyklyuchena_nichego_ne_dvigaet():
    plan = balkon()
    novyj, zh = SB.privyazat(plan, sheet_balkon(rail_y=550), FIT, A, R)
    assert novyj == plan and zh == []


def kuhnya_balkon():
    """стена кухня–балкон `kb` (20 см, y=300): глухой участок слева, окно листа 190..370; окно в плане есть, дверь на глухом участке дорисована кодом."""
    walls = [wall('top', (100, 150), (400, 150), 20), wall('l', (100, 150), (100, 600), 20), wall('r', (400, 150), (400, 600), 20), wall('kb', (100, 300), (400, 300), 20),
             wall('bot', (100, 600), (400, 600), 20)]
    rooms = [{'id': 'b', 'name': 'Балкон', 'polygon': [[100, 150], [400, 150], [400, 300], [100, 300]]},
             {'id': 'k', 'name': 'Кухня', 'polygon': [[100, 300], [400, 300], [400, 600], [100, 600]]}]
    ops = [{'id': 'win1', 'wall': 'kb', 'type': 'window', 'offset': 90, 'width': 180},
           {'id': 'd', 'wall': 'kb', 'type': 'door', 'offset': 20, 'width': 70, 'src': 'dver_balkona_kodom'}]
    return {'units': 'cm', 'levels': [{'walls': walls, 'rooms': rooms, 'openings': ops}]}


def sheet_kuhnya():
    g = np.full((700, 500), 255, np.uint8)
    for w in kuhnya_balkon()['levels'][0]['walls']:
        solid(g, w['from'], w['to'], w['thickness'])
    g[290:311, 190:370] = 255
    for y in (290, 300, 310):
        cv2.line(g, (190, y), (369, y), 0, 1)
    return g


def test_dver_dorisovannaya_kodom_ne_delaet_stenu_mimo():
    plan, g = kuhnya_balkon(), sheet_kuhnya()
    assert status(plan, g, VYKL, 'kb') != 'na_meste'
    assert status(plan, g, A, 'kb') == 'na_meste'


def dom_s_oknom(okno=None):
    """комната 100..500 × 100..400 без балкона; на верхней стене лист рисует окно 160..440 (три тонкие линии)."""
    walls = [wall('top', (100, 100), (500, 100), 20), wall('left', (100, 100), (100, 400), 20), wall('right', (500, 100), (500, 400), 20), wall('bot', (100, 400), (500, 400), 20)]
    ops = [dict(okno, id='o', wall='top', type='window')] if okno else []
    return {'units': 'cm', 'levels': [{'walls': walls, 'rooms': [{'id': 'r', 'name': 'Комната', 'polygon': [[100, 100], [500, 100], [500, 400], [100, 400]]}], 'openings': ops}]}


def sheet_okno():
    g = np.full((500, 600), 255, np.uint8)
    for w in dom_s_oknom()['levels'][0]['walls']:
        solid(g, w['from'], w['to'], w['thickness'])
    g[90:111, 160:440] = 255
    for y in (91, 100, 109):
        cv2.line(g, (160, y), (439, y), 0, 1)
    return g


def test_okno_lista_bez_okna_v_plane_okno_poteryano():
    plan, g = dom_s_oknom(), sheet_okno()
    assert status(plan, g, VYKL, 'top') == 'mimo'
    sd = SN.sudya(plan, g, FIT, R, balkony=VSE)
    assert sd['steny']['top']['status'] == 'okno_poteryano'
    assert sd['steny']['top']['okno']['dlina_cm'] >= VSE['okno_min_dlina_cm']
    assert sd['list']['steny_okno_poteryano'] == 1
    assert sd['steny']['left']['status'] == 'na_meste'


def test_okno_v_plane_est_dazhe_uzhe_ne_poteryano():
    for okno in ({'offset': 60, 'width': 280}, {'offset': 130, 'width': 140}):
        assert status(dom_s_oknom(okno), sheet_okno(), VSE, 'top') != 'okno_poteryano'


def test_sdvinutaya_stena_ne_okno_poteryano():
    plan = dom_s_oknom()
    top = plan['levels'][0]['walls'][0]
    top['from'], top['to'] = [100, 122], [500, 122]
    assert status(plan, sheet_okno(), VSE, 'top') == 'mimo'


def test_okonnaya_gruppa_razroznennye_cherty_ne_okno():
    s, t = 1.0, 20.0
    assert SB._okonnaya_gruppa([(-10, -9), (-1, 1), (9, 10)], t, s, VSE, R)
    assert SB._okonnaya_gruppa([(-28, -27), (1, 3), (23, 25)], 38.0, s, VSE, R) is None


FON = dict(VYKL, vkl_fon=True)


def sheet_blednyj(ton=200, fon=255):
    """дом, где верхняя стена нарисована бледно (тон `ton` на фоне `fon`)."""
    g = np.full((500, 600), 255, np.uint8)
    for w in dom_s_oknom()['levels'][0]['walls']:
        solid(g, w['from'], w['to'], w['thickness'])
    g[88:113, 112:489] = 255
    cv2.line(g, (112, 100), (488, 100), ton, 18)
    return (g.astype(np.float32) * fon / 255).astype(np.uint8)


def test_blednaya_stena_na_vyrovnennom_fone():
    plan, g = dom_s_oknom(), sheet_blednyj()
    assert status(plan, g, VYKL, 'top') == 'mimo'
    w = SN.sudya(plan, g, FIT, R, balkony=FON)['steny']['top']
    assert (w['status'], w['element']) == ('na_meste', 'blednaya')


def test_chitaemyj_fon_bez_linii_ostaetsya_net():
    w = SN.sudya(dom_s_oknom(), sheet_blednyj(ton=255), FIT, R, balkony=FON)['steny']['top']
    assert (w['status'], w['element']) == ('mimo', 'net')


def test_tyomnyj_fon_neopredelenno():
    g = sheet_blednyj(ton=255)
    g[:200] = (g[:200].astype(np.float32) * 0.4).astype(np.uint8)
    assert status(dom_s_oknom(), g, FON, 'top') == 'neopredelenno'


def test_seryj_list_ne_ten():
    g = (sheet_blednyj(ton=255).astype(np.float32) * 0.5).astype(np.uint8)
    assert status(dom_s_oknom(), g, FON, 'top') == 'mimo'
