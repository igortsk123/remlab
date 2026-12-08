"""Проёмы по значкам листа (T-20261202-1; замечания владельца с сайта 9000006 и 9000008; `tools/floorplan/etazhi/proemy_lista.py`).
Без сети, моделей и данных DEV (CI, job planner). Лист — синтетический: чёрные линии на белом, дуги створок рисуются cv2.
  + арка ≠ дверь: у листа с дугами внутренняя дверь без дуги → `passage`; плохой ловится, хороший молчит (план тот же объект);
  + лист без дуг (крестики БТИ / пустой) — арки НЕ создаются, правило молчит; одна дверь с дугой — мало эталонов, молчит; наружная дверь без дуги не трогается;
    выключатель выкл — тот же объект;
  + открывание: дуга на листе ясная → сторона и петля КАК НА ЛИСТЕ (даже против правила «в коридор»); нет дуги — входная наружу, внутренняя в коридор, в комнату — если в коридоре
    не хватает места; между двумя комнатами без дуги — стороны нет; `v_result` переводит в вектор результата; тур (`trial_room._swing_of`) — в `into`/`hinge`;
  + сторож балкона: подпись балкона есть, комнаты нет → ловит; балкон на плане есть → молчит; выключатель выкл → молчит;
  = у каждого правила строка `try_rules` в реестре с положительным и отрицательным тестом (этот файл)."""
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
cv2 = pytest.importorskip('cv2')
pytest.importorskip('shapely')
import plan_to_result as PTR  # noqa: E402
import proemy_lista as PL  # noqa: E402

S = 50.0                                   # px на метр листа (0,5 px/см)
FIT = {'scale_px_per_unit_cm': S / 100.0, 'shift_px': [40, 40], 'rot_deg': 0, 'flipy': False, 'sheet_px': [480, 480]}
VKL = dict(PL.PRAVILA, arka_ne_dver=True, otkryvanie=True, balkon_propal=True, rezhim_otkryvaniya='po_pravilu', vhod_vsegda_naruzhu=True)   # на /try — «pusto» (TG 4562)


def px(x, y):
    return (int(round(40 + x * S)), int(round(40 + y * S)))


DVERI = {'d1': ((3, 0.5), (3, 1.3)), 'd2': ((0.5, 3), (1.3, 3)), 'd3': ((3, 3.5), (3, 4.3)), 'd4': ((4.0, 3), (4.8, 3)), 'd0': ((1.0, 0), (1.9, 0))}   # концы проёмов, м


def sheet(dugi=(), steny=True, cherty=(), bez=()):
    """Лист 480×480: стены квартиры 6×6 м (крест из перегородок) + дуги створок `dugi` = (x, y, угол_от, угол_до): центр (м), углы cv2 (по часовой от +x, y вниз), радиус 0,8 м."""
    g = np.full((480, 480), 255, np.uint8)
    if steny:
        for a, b in (((0, 0), (6, 0)), ((0, 6), (6, 6)), ((0, 0), (0, 6)), ((6, 0), (6, 6)), ((3, 0), (3, 6)), ((0, 3), (6, 3))):
            cv2.line(g, px(*a), px(*b), 0, 3)
    for a, b in bez:                                                     # участок стены, которого на листе нет (план лежит там на пустом месте)
        cv2.line(g, px(*a), px(*b), 255, 15)
    for a, b in DVERI.values():                                         # проёмы дверей — разрыв стены (чистая щель)
        cv2.line(g, px(*a), px(*b), 255, 9)
    for k in cherty:                                                     # значок «черта в щели»: створка/черта БТИ вдоль проёма, без дуги
        cv2.line(g, px(*DVERI[k][0]), px(*DVERI[k][1]), 0, 1)
    for x, y, a0, a1 in dugi:
        cv2.ellipse(g, px(x, y), (int(0.8 * S), int(0.8 * S)), 0, a0, a1, 0, 2)
    return g


def plan(extra_ops=(), hall=True):
    """Четыре комнаты 3×3 (прихожая H слева сверху, R1 справа сверху, R2 слева снизу, R3 справа снизу), стены: наружные по контуру, перегородки vmid (x=3) и hmid (y=3).
    Двери: d1 на vmid y 0,5…1,3 (H↔R1); d2 на hmid x 0,5…1,3 (H↔R2); d3 на vmid y 3,5…4,3 (R2↔R3); d4 на hmid x 4,0…4,8 (R1↔R3); d0 — входная на верхней наружной стене x 1,0…1,9."""
    def sq(x0, y0, x1, y1):
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    walls = [{'id': 'wt', 'from': [0, 0], 'to': [6, 0], 'kind': 'exterior', 'thickness': 0.2}, {'id': 'wb', 'from': [0, 6], 'to': [6, 6], 'kind': 'exterior', 'thickness': 0.2},
             {'id': 'wl', 'from': [0, 0], 'to': [0, 6], 'kind': 'exterior', 'thickness': 0.2}, {'id': 'wr', 'from': [6, 0], 'to': [6, 6], 'kind': 'exterior', 'thickness': 0.2},
             {'id': 'vmid', 'from': [3, 0], 'to': [3, 6], 'kind': 'interior', 'thickness': 0.1}, {'id': 'hmid', 'from': [0, 3], 'to': [6, 3], 'kind': 'interior', 'thickness': 0.1}]
    ops = [{'id': 'd1', 'wall': 'vmid', 'type': 'door', 'offset': 0.5, 'width': 0.8}, {'id': 'd2', 'wall': 'hmid', 'type': 'door', 'offset': 0.5, 'width': 0.8},
           {'id': 'd3', 'wall': 'vmid', 'type': 'door', 'offset': 3.5, 'width': 0.8}, {'id': 'd4', 'wall': 'hmid', 'type': 'door', 'offset': 4.0, 'width': 0.8},
           {'id': 'd0', 'wall': 'wt', 'type': 'door', 'offset': 1.0, 'width': 0.9}] + list(extra_ops)
    rooms = [{'id': 'H', 'name': 'Прихожая' if hall else 'Комната 0', 'polygon': sq(0, 0, 3, 3)}, {'id': 'R1', 'name': 'Комната 1', 'polygon': sq(3, 0, 6, 3)},
             {'id': 'R2', 'name': 'Комната 2', 'polygon': sq(0, 3, 3, 6)}, {'id': 'R3', 'name': 'Комната 3', 'polygon': sq(3, 3, 6, 6)}]
    return {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


# дуги всех четырёх внутренних дверей: d1 — в R1 (+x), петля у y=0,5; d2 — в прихожую (−y), петля у x=1,3; d3 — в R3 (+x), петля у y=4,3; d4 — в R3 (+y), петля у x=4,0
D1 = (3, 0.5, 0, 90)
D2 = (1.3, 3, 180, 270)
D3 = (3, 4.3, 270, 360)
D4 = (4.0, 3, 0, 90)


def run(g, p=None, pr=VKL, fit=FIT):
    p = plan() if p is None else p
    notes = []
    p2, rep = PL.primenit(p, g, fit, notes, pr)
    return p, p2, rep, notes


def ops(p):
    return {o['id']: o for o in p['levels'][0]['openings']}


# ───────── арка ≠ дверь ─────────

def test_arka_plohoj_lovitsya():
    p, p2, rep, notes = run(sheet([D1, D2, D3]))                        # у d4 значка нет, у трёх остальных — дуга
    assert rep['stil'] == 'dugi'
    assert [a['id'] for a in rep['arki']] == ['d4']
    assert ops(p2)['d4']['type'] == 'passage' and ops(p2)['d4']['width'] == 0.8 and ops(p2)['d4']['wall'] == 'hmid'   # та же ширина и стена
    assert all(ops(p2)[k]['type'] == 'door' for k in ('d1', 'd2', 'd3', 'd0'))
    assert ops(p)['d4']['type'] == 'door'                                # исходный план не тронут (копия)
    assert any('d4' in n and 'проход' in n for n in notes)


def test_arka_horoshij_molchit():
    p, p2, rep, _ = run(sheet([D1, D2, D3, D4]))                        # у всех четырёх дуга
    assert rep['arki'] == [] and ops(p2)['d4']['type'] == 'door'


def test_arka_znachok_cherta_v_shcheli_obrazec_lista():
    # на этом листе двери обозначены чертой в проёме (дуг нет вообще): образец — «рисунок в проёме», d4 с чистой щелью — проход, остальные двери остаются
    p, p2, rep, _ = run(sheet([], cherty=('d1', 'd2', 'd3')))
    assert [a['id'] for a in rep['arki']] == ['d4'] and ops(p2)['d4']['type'] == 'passage'
    assert all(ops(p2)[k]['type'] == 'door' for k in ('d1', 'd2', 'd3', 'd0'))
    assert rep['stil'] is None and rep['vidy'].get('v_shcheli') == 3 and rep['vidy'].get('pusto') == 2   # (d4 и входная d0) сторону открывания с листа не берём: дуг нет


def test_arka_dver_s_chertoj_molchit():
    p, p2, rep, _ = run(sheet([D1, D2], cherty=('d3', 'd4')))           # у d3, d4 — черта вместо дуги: у всех внутренних дверей рисунок есть, чистых щелей нет
    assert rep['arki'] == [] and ops(p2)['d4']['type'] == 'door'


def test_vidy_znachkov_v_otchete():
    _, _, rep, _ = run(sheet([D1, D2, D3], cherty=('d4',)))
    assert rep['vidy'] == {'duga': 3, 'v_shcheli': 1, 'pusto': 1}      # d0 — входная, без значка на листе


FIT_MIMO = dict(FIT, shift_px=[40 + 25, 40 + 25])                      # план сдвинут относительно листа на 0,5 м по диагонали: стены плана лежат на пустой бумаге


def test_privyazka_list_sdvinut_arok_net_storona_po_pravilu():
    g = sheet([D1, D2, D3])                                              # без сдвига d4 — арка (см. test_arka_plohoj_lovitsya)
    p, p2, rep, _ = run(g, fit=FIT_MIMO)
    assert rep['arki'] == [] and rep['privyazka']['itog'] == 'mimo' and rep['stil'] is None
    assert all(ops(p2)[k]['type'] == 'door' for k in ('d1', 'd2', 'd3', 'd4'))
    assert all(o['src'] != 'list' for o in rep['otkryvanie'])           # сторона с листа не берётся, только по правилу коридора / входная наружу


def test_privyazka_list_na_meste_molchit():
    _, _, rep, _ = run(sheet([D1, D2, D3]))
    assert rep['privyazka']['itog'] == 'na_liste' and rep['privyazka']['mimo'] == [] and [a['id'] for a in rep['arki']] == ['d4']


def test_privyazka_odna_dver_mimo_ne_arka():
    g = sheet([D1, D2, D3], bez=[((3.5, 3), (6, 3))])                    # правой части hmid на листе нет: стена d4 лежит на пустом месте
    p, p2, rep, _ = run(g)
    assert 'd4' in rep['privyazka']['mimo'] and rep['privyazka']['itog'] == 'na_liste'
    assert rep['arki'] == [] and ops(p2)['d4']['type'] == 'door'


def test_privyazka_vykl_proverki_net():
    pr = dict(VKL, privyazka=False)
    _, _, rep, _ = run(sheet([D1, D2, D3], bez=[((3.5, 3), (6, 3))]), pr=pr)
    assert rep['privyazka']['mimo'] == [] and rep['privyazka']['itog'] == 'na_liste'     # проверка выключена — все двери «на листе», как в цикле 1


def test_arka_stena_plana_neto4na_molchit():
    # до подтяжки стена плана стоит на листе со сдвигом: дуга d4 нарисована на 0,15 м в сторону от оси стены плана — дверь всё равно не «арка» (замер O0tr 01.12)
    d4 = (4.0, 3.15, 0, 90)
    p, p2, rep, _ = run(sheet([D1, D2, D3, d4]))
    assert rep['arki'] == [] and ops(p2)['d4']['type'] == 'door'


def test_arka_list_bez_dug_molchit():
    p, p2, rep, _ = run(sheet())                                        # крестики/пустой лист: дуг нет ни у одной — мера не отличает дверь от арки
    assert rep['arki'] == [] and rep['stil'] is None
    assert all(o['type'] == 'door' for o in ops(p2).values())


def test_arka_mnogo_dverej_bez_dug_molchit():
    p, p2, rep, _ = run(sheet([D1]))                                    # одна дверь с дугой — мало эталонов (< etalonov_min)
    assert rep['arki'] == [] and rep['stil'] is None


def test_arka_naruzhnaya_ne_trogaetsya():
    p, p2, rep, _ = run(sheet([D1, D2, D3, D4]))                        # d0 — входная без дуги на листе: наружные двери правило не трогает
    assert ops(p2)['d0']['type'] == 'door'


def test_arka_vykl_tot_zhe_obekt():
    g = sheet([D1, D2, D3])
    p = plan()
    p2, rep = PL.primenit(p, g, FIT, [], dict(VKL, arka_ne_dver=False, otkryvanie=False))
    assert p2 is p and rep['arki'] == []


def test_arka_dohodit_do_rezultata():
    p, p2, rep, _ = run(sheet([D1, D2, D3]))
    pa = PTR.convert_level(p['levels'][0], 100.0, 0, [])
    pb = PTR.convert_level(p2['levels'][0], 100.0, 0, [])
    kinds = lambda pn: sorted((round(o['c'][0]), round(o['c'][1]), o['kind']) for o in pn['openings'] if o['kind'] != 'window')
    assert [k for k in kinds(pa) if k[2] == 'opening'] == []
    assert [k for k in kinds(pb) if k[2] == 'opening'] == [(440, 300, 'opening')]
    assert PTR.check_result({'version': 1, 'units': 'cm', 'panels': [pb]}) == []


# ───────── открывание ─────────

def test_otkryvanie_po_listu_protiv_pravila():
    p, p2, rep, _ = run(sheet([D1, D2, D3, D4]))
    sw = {k: o.get('swing') for k, o in ops(p2).items()}
    assert sw['d1'] == {'side': -1, 'hinge': 'a', 'src': 'list'}         # в R1, хотя по правилу — в коридор: «ровно как на листе»
    assert sw['d2'] == {'side': -1, 'hinge': 'b', 'src': 'list'}
    assert sw['d3'] == {'side': -1, 'hinge': 'b', 'src': 'list'}         # между комнатами — тоже с листа
    assert sw['d4'] == {'side': 1, 'hinge': 'a', 'src': 'list'}


def test_otkryvanie_pravilo_bez_dug():
    p, p2, rep, _ = run(sheet())                                        # на листе дуг нет — правило: входная наружу, внутренние (с прихожей) — в коридор
    sw = {k: o.get('swing') for k, o in ops(p2).items()}
    assert sw['d0'] == {'side': -1, 'src': 'vhod'}                       # верхняя стена: нормаль (0, 1) вниз, наружу — вверх (−1)
    assert sw['d1'] == {'side': 1, 'src': 'koridor'}                     # vmid: нормаль (−1, 0); прихожая слева → +1
    assert sw['d2'] == {'side': -1, 'src': 'koridor'}                    # hmid: нормаль (0, 1); прихожая сверху → −1
    assert sw['d3'] is None and sw['d4'] is None                         # между двумя комнатами правила нет — «не выдумывать»
    assert 'hinge' not in sw['d1']                                      # петлю без листа выбирает расстановка


def _s_opens_to(**pole):
    p = plan()
    for o in p['levels'][0]['openings']:
        o.update(pole.get(o['id'], {}))
    return p


def test_otkryvanie_opens_to_plana_ranshe_pravila():
    # TG 4449, дуг нет: внутренние — по opens_to нейросети (vmid (3,0)→(3,6): left = (1, 0) — в R1, −1, правило «в коридор» дало бы +1; d3 между комнатами — тоже),
    # без поля — в коридор (d2); петля Opus берётся, если дана. Входная d0 — наружу (−1), хотя поле внутрь (right = (0, 1), +1)
    p = _s_opens_to(d0={'opens_to': 'right'}, d1={'opens_to': 'left'}, d3={'opens_to': 'right', 'hinge': 'start'})
    _p, p2, rep, notes = run(sheet(), p)
    sw = {k: o.get('swing') for k, o in ops(p2).items()}
    assert sw['d1'] == {'side': -1, 'src': 'opus'} and sw['d3'] == {'side': 1, 'hinge': 'a', 'src': 'opus'} and sw['d2'] == {'side': -1, 'src': 'koridor'}
    assert sw['d0'] == {'side': -1, 'src': 'vhod'}
    assert any('d1' in n and 'из плана' in n for n in notes)
    # vhod_vsegda_naruzhu выкл — вход по полю (+1); opens_to_vnutrennie выкл — внутренние как раньше (d1 в коридор, d3 без стороны)
    _p, p2, _r, _n = run(sheet(), p, pr=dict(VKL, vhod_vsegda_naruzhu=False, opens_to_vnutrennie=False))
    sw = {k: o.get('swing') for k, o in ops(p2).items()}
    assert sw['d0'] == {'side': 1, 'src': 'opus'} and sw['d1'] == {'side': 1, 'src': 'koridor'} and sw['d3'] is None


def test_otkryvanie_vhod_vsegda_naruzhu_poverh_dugi():
    # дуга входа на листе внутрь (центр петли (1,0), вниз — в прихожую) — входная всё равно наружу (TG 4449); внутренние с дугой — как на листе
    _p, p2, _r, _n = run(sheet([D1, D2, D3, D4, (1.0, 0, 0, 90)]))
    assert ops(p2)['d0']['swing'] == {'side': -1, 'src': 'vhod'}
    assert ops(p2)['d1']['swing']['src'] == 'list'


def test_otkryvanie_vyklyuchateli_tg4449():
    assert PL.PRAVILA['opens_to_plana'] is True and PL.PRAVILA['opens_to_vnutrennie'] is True
    assert PL.PRAVILA['vhod_vsegda_naruzhu'] is False and 'TG 4562' in PL.PRAVILA['_vhod_vsegda_naruzhu_enabled_why']       # с 08.12 на /try ВЫКЛ
    assert PL.PRAVILA['rezhim_otkryvaniya'] == 'pusto'
    assert 'TG 4449' in PL.PRAVILA['_opens_to_vnutrennie_why'] and 'TG 4449' in PL.PRAVILA['_vhod_vsegda_naruzhu_why']
    p = plan()
    for o in p['levels'][0]['openings']:
        if o['id'] == 'd0':
            o.update(id='vx', src='chistka_Ch6', opens_to='right')     # вход, найденный чисткой Ч6, — тоже входная: всегда наружу
    _p, p2, _r, _n = run(sheet(), p)
    assert ops(p2)['vx']['swing'] == {'side': -1, 'src': 'vhod'}


def test_otkryvanie_opens_to_vykl_i_duga_silnee():
    p = _s_opens_to(d0={'opens_to': 'right'}, d1={'opens_to': 'right'})
    _p, p2, _r, _n = run(sheet(), p, pr=dict(VKL, opens_to_plana=False))           # выкл — как раньше: вход наружу по правилу
    assert ops(p2)['d0']['swing'] == {'side': -1, 'src': 'vhod'}
    _p, p2, _r, _n = run(sheet([D1, D2, D3, D4]), p)                                 # поле нейросети не перезаписывается дугой листа: d1 по полю (+1)
    assert ops(p2)['d1']['swing'] == {'side': 1, 'src': 'opus'}
    assert ops(p2)['d2']['swing']['src'] == 'list'                                      # где поля нет — дуга листа


def test_otkryvanie_net_mesta_v_koridore():
    def uzkij():
        walls = [{'id': 'wt', 'from': [0, 0], 'to': [5, 0], 'kind': 'exterior', 'thickness': 0.2}, {'id': 'wb', 'from': [0, 3], 'to': [5, 3], 'kind': 'exterior', 'thickness': 0.2},
                 {'id': 'wl', 'from': [0, 0], 'to': [0, 3], 'kind': 'exterior', 'thickness': 0.2}, {'id': 'wr', 'from': [5, 0], 'to': [5, 3], 'kind': 'exterior', 'thickness': 0.2},
                 {'id': 'wm', 'from': [W, 0], 'to': [W, 3], 'kind': 'interior', 'thickness': 0.1}]
        rooms = [{'id': 'K', 'name': 'Коридор', 'polygon': [[0, 0], [W, 0], [W, 3], [0, 3]]}, {'id': 'C', 'name': 'Комната', 'polygon': [[W, 0], [5, 0], [5, 3], [W, 3]]}]
        return {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'rooms': rooms,
                                                             'openings': [{'id': 'dk', 'wall': 'wm', 'type': 'door', 'offset': 1.0, 'width': 0.9}]}]}
    g = np.full((480, 480), 255, np.uint8)
    for W, kuda, src in ((0.6, 1, 'mesto'), (1.8, 1, 'koridor')):
        p = uzkij()
        p2, rep = PL.primenit(p, g, FIT, [], VKL)
        sw = p2['levels'][0]['openings'][0]['swing']
        # wm: u = (0, 1), нормаль (−1, 0): коридор слева (+1). Узкий (0,6 м) — створке не хватает места → в комнату (−1); широкий — в коридор (+1)
        assert sw['src'] == src and sw['side'] == (-1 if src == 'mesto' else 1)


def test_otkryvanie_vykl_tot_zhe_obekt():
    p = plan()
    p2, rep = PL.primenit(p, sheet([D1, D2, D3, D4]), FIT, [], dict(VKL, arka_ne_dver=False, otkryvanie=False))
    assert p2 is p


def test_otkryvanie_dvusmyslennaya_duga_ne_beretsya():
    # зеркальная пара: дуга в обе стороны от одной петли (полукруг) — отрыв от второй пары мал → сторону с листа не берём, работает правило (d1 — в коридор)
    g = sheet([D1, D2, D3, D4, (3, 0.5, 90, 180)])
    p, p2, rep, _ = run(g)
    assert ops(p2)['d1']['swing']['src'] == 'koridor'


def test_v_result_vektor_i_petlya():
    p, p2, rep, _ = run(sheet([D1, D2, D3, D4]))
    res = {'panels': [PTR.convert_level(p2['levels'][0], 100.0, 0, [])]}
    assert PL.v_result(res, p2) == 5                                     # d0 — входная без дуги и без «свинга» из листа: правило vhod → тоже пишется
    by = {(round(o['c'][0]), round(o['c'][1])): o for o in res['panels'][0]['openings'] if 'swing' in o}
    d1 = by[(300, 90)]['swing']
    assert d1['n'] == [1.0, -0.0] or d1['n'] == [1.0, 0.0]               # d1 — в R1: к +x
    assert d1['h'] == [300.0, 50.0]                                      # петля у y = 0,5 м
    d2 = by[(90, 300)]['swing']
    assert d2['n'] == [0.0, -1.0] and d2['h'] == [130.0, 300.0]


def test_v_result_nichego_ne_vydumyvaet():
    p = plan()
    res = {'panels': [PTR.convert_level(p['levels'][0], 100.0, 0, [])]}
    assert PL.v_result(res, p) == 0 and all('swing' not in o for o in res['panels'][0]['openings'])


# ───────── тур: сторона в проёме комнаты ─────────

def test_tur_swing_of():
    import trial_room as TR
    T = lambda q: (q[0] + 10.0, q[1] - 5.0)                              # только сдвиг: векторы не меняются
    op = {'c': [300.0, 90.0], 'swing': {'n': [1.0, 0.0], 'h': [300.0, 50.0]}}
    assert TR._swing_of(op, T, (0, 1), (1, 0)) == (True, 'left')         # нормаль внутрь комнаты (+x) совпала с n → створка в комнату; петля у меньшего y → left
    assert TR._swing_of(op, T, (0, 1), (-1, 0)) == (False, 'left')       # комната по другую сторону — створка уходит из неё
    assert TR._swing_of(op, T, (0, -1), (-1, 0)) == (False, 'right')     # ось проёма смотрит в другую сторону — петля с другого конца
    assert TR._swing_of({'c': [0, 0]}, T, (1, 0), (0, 1)) == (None, None)  # нет поля — как до правила
    assert TR._swing_of({'c': [0, 0], 'swing': {'n': [1.0, 0.0]}}, T, (1, 0), (1, 0)) == (True, None)   # петли нет — выбирает расстановка


# ───────── сторож «балкон пропал» ─────────

def test_balkon_propal_lovitsya():
    p = plan()
    to_px, _ = __import__('tolshchina').to_px_fn(FIT)
    # подпись «Лоджия» в точке листа (≈ вне квартиры сверху: y = −1,5 м → px 40 − 75 = −35 → выше листа; берём внизу под квартирой: y = 7,5 м), комнаты-балкона на плане нет
    pt = [int(px(2, 7.5)[0] / 480 * 1000), int(px(2, 7.5)[1] / 480 * 1000)]
    lost = PL.balkon_propal(p, [{'name': '3а', 'type': 'balcony', 'pt': pt}], to_px, (480, 480), VKL)
    assert len(lost) == 1 and lost[0]['name'] == '3а'


def test_balkon_est_molchit():
    p = plan()
    p['levels'][0]['rooms'].append({'id': 'B', 'name': 'Лоджия', 'polygon': [[0.5, 6.2], [3.5, 6.2], [3.5, 7.8], [0.5, 7.8]], 'ceiling': False})
    to_px, _ = __import__('tolshchina').to_px_fn(FIT)
    pt = [int(px(2, 7.0)[0] / 480 * 1000), int(px(2, 7.0)[1] / 480 * 1000)]
    assert PL.balkon_propal(p, [{'name': '3а', 'type': 'balcony', 'pt': pt}], to_px, (480, 480), VKL) == []


def test_balkon_ne_balkon_molchit():
    p = plan()
    to_px, _ = __import__('tolshchina').to_px_fn(FIT)
    assert PL.balkon_propal(p, [{'name': '2', 'type': 'living', 'pt': [500, 500]}], to_px, (480, 480), VKL) == []


def test_balkon_vykl_molchit():
    p = plan()
    to_px, _ = __import__('tolshchina').to_px_fn(FIT)
    assert PL.balkon_propal(p, [{'name': '3а', 'type': 'balcony', 'pt': [500, 900]}], to_px, (480, 480), dict(VKL, balkon_propal=False)) == []


# ───────── выключатели и реестр ─────────

def test_json_vyklyuchateli_s_opisaniem():
    j = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'proemy_lista.json').read_text(encoding='utf-8'))
    assert '_описание' in j
    for k, v in j.items():
        if not k.startswith('_'):
            assert f'_{k}_why' in j, k
    assert all(isinstance(j[k], bool) for k in ('arka_ne_dver', 'otkryvanie', 'balkon_propal', 'privyazka'))


def test_reestr_stroki_est():
    reg = json.loads((ROOT / 'tools' / 'scout' / 'rules' / 'rule-registry.json').read_text(encoding='utf-8'))['try_rules']
    mine = {r['rule_id']: r for r in reg if r.get('test', '').startswith('tests/floorplan/test_proemy_lista.py')}
    assert {'R-TRY-PROEMY-ARKA-NE-DVER', 'R-TRY-PROEMY-OTKRYVANIE', 'R-TRY-PROEMY-BALKON-PROPAL', 'R-TRY-PROEMY-PRIVYAZKA'} <= set(mine)
    for r in mine.values():
        assert r['flag'].startswith('tools/floorplan/etazhi/proemy_lista.json#')
        assert r['test_positive'] and r['test_negative']
        for t in (r['test_positive'], r['test_negative']):
            assert t.rsplit('::', 1)[-1] in (ROOT / 'tests' / 'floorplan' / 'test_proemy_lista.py').read_text(encoding='utf-8')


# ───────── цикл 4 (T-20261202-1): сторона и петля решаются отдельно; сторона не зависит от направления стены ─────────

D1B = (3, 1.3, 270, 360)       # вторая петля той же стороны (в R1, петля у y = 1,3): вместе с D1 даёт две равные дуги одной стороны — как санузел 4,5 листа Ran0


def test_storona_bez_petli_obe_petli_odnoj_storony():
    # у двери обе петли одной стороны дают близкие дуги: сторона ясна (в R1), петля — нет: пишем только сторону, петлю выберет расстановка
    p, p2, rep, _ = run(sheet([D1, D1B, D2, D3, D4]))
    sw = ops(p2)['d1']['swing']
    assert sw == {'side': -1, 'src': 'list'}


def test_storona_bez_petli_staroe_pravilo_teryalo_storonu():
    # −контроль: с порогом отрыва сторон выше любого возможного (как прежнее «лучшая пара сильнее ВСЕХ других») сторона теряется и работает правило коридора
    p, p2, rep, _ = run(sheet([D1, D1B, D2, D3, D4]), pr=dict(VKL, zapas_storony=0.99))
    assert ops(p2)['d1']['swing'] == {'side': 1, 'src': 'koridor'}


def test_storona_ne_zavisit_ot_napravleniya_steny():
    # одна и та же дверь на стене a→b и b→a: в итоге (вектор n и петля h) — одно и то же, как нарисована дуга
    def itog(p2):
        res = {'panels': [PTR.convert_level(p2['levels'][0], 100.0, 0, [])]}
        assert PL.v_result(res, p2) >= 1
        return next(o['swing'] for o in res['panels'][0]['openings'] if (round(o['c'][0]), round(o['c'][1])) == (300, 90))
    g = sheet([D1, D2, D3, D4])
    p, p2, rep, _ = run(g)
    obratnaya = plan()
    for w in obratnaya['levels'][0]['walls']:
        if w['id'] == 'vmid':
            w['from'], w['to'] = [3, 6], [3, 0]                          # стена идёт снизу вверх: нормаль и концы поменялись местами
    for o in obratnaya['levels'][0]['openings']:
        if o['id'] == 'd1':
            o['offset'] = 6 - 0.5 - 0.8                                  # тот же проём от нового начала стены
        if o['id'] == 'd3':
            o['offset'] = 6 - 3.5 - 0.8
    _, p3, _, _ = run(g, obratnaya)
    assert ops(p3)['d1']['swing']['side'] == -ops(p2)['d1']['swing']['side']      # относительно стены знак обратный…
    assert ops(p3)['d1']['swing']['hinge'] != ops(p2)['d1']['swing']['hinge']     # …петля — с другого конца
    assert itog(p2) == itog(p3)                                                    # …а в итоге — один и тот же вектор и петля


def test_storona_zapas_storony_v_json():
    j = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'proemy_lista.json').read_text(encoding='utf-8'))
    assert j['zapas_storony'] < j['zapas_petli'] and '_zapas_storony_why' in j and '_zapas_petli_why' in j and 'zapas_vtoroj' not in j
