"""«Б не хуже А» по группам стен и признак «сайт не нашёл квартиру» (T-20261203-14n; `tools/floorplan/etazhi/vybor_ab.py`). Синтетика, без листов объявлений, сети и моделей.
  + стена, испорченная в Б, остаётся как у А; стена, где лучше Б, берётся из Б (отрицательный контроль — не откатывается на А); обе правки в одном плане, узлы не рвутся;
  + балкон при равенстве остаётся как у А; разные места листа — план целиком, не смесь;
  + признак «сайт мимо» срабатывает только при трёх условиях сразу; − выключено → Б как было, признак молчит."""
import copy
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import vybor_ab as V  # noqa: E402

FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [0.0, 0.0]}
R = dict(V.load_rules(), vkl_vybor_grupp=True, vkl_sajt_mimo=True)


def wall(i, a, b, t=20):
    return {'id': i, 'from': list(a), 'to': list(b), 'thickness': t, 'kind': 'interior'}


def dom():
    """квартира 900×600: наружный прямоугольник, две перегородки x=400 и x=700."""
    walls = [wall('t1', (100, 100), (400, 100)), wall('t2', (400, 100), (700, 100)), wall('t3', (700, 100), (1000, 100)),
             wall('b1', (100, 700), (400, 700)), wall('b2', (400, 700), (700, 700)), wall('b3', (700, 700), (1000, 700)),
             wall('left', (100, 100), (100, 700)), wall('right', (1000, 100), (1000, 700)), wall('m1', (400, 100), (400, 700)), wall('m2', (700, 100), (700, 700))]
    rooms = [{'id': i, 'name': 'Комната', 'polygon': [[a, 100], [b, 100], [b, 700], [a, 700]]} for i, a, b in (('a', 100, 400), ('b', 400, 700), ('c', 700, 1000))]
    return {'units': 'cm', 'levels': [{'walls': walls, 'rooms': rooms, 'openings': [{'id': 'd1', 'wall': 'm1', 'type': 'door', 'offset': 100, 'width': 90}]}]}


def sheet(plan=None):
    g = np.full((800, 1100), 255, np.uint8)
    for w in (plan or dom())['levels'][0]['walls']:
        cv2.line(g, tuple(int(v) for v in w['from']), tuple(int(v) for v in w['to']), 0, 20)
    return g


def peregorodka(plan, x_old, x_new):
    """передвинуть прямую x = x_old в x_new во всех стенах и комнатах."""
    p = copy.deepcopy(plan)
    for w in p['levels'][0]['walls']:
        for k in ('from', 'to'):
            if w[k][0] == x_old:
                w[k] = [x_new, w[k][1]]
    for r in p['levels'][0]['rooms']:
        r['polygon'] = [[x_new, y] if x == x_old else [x, y] for x, y in r['polygon']]
    return p


def x_steny(plan, wid):
    w = next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)
    return round(w['from'][0]), round(w['to'][0])


def vybrat(a, b, **kw):
    return V.vybor_grupp(sheet(), dom(), a, FIT, b, FIT, dict(R, **kw))


def test_isporchennaya_v_b_ostaetsya_kak_u_a_a_luchshaya_iz_b_ne_otkatyvaetsya():
    a = peregorodka(dom(), 400, 445)                      # сайт: m1 мимо, m2 верна
    b = peregorodka(dom(), 700, 745)                      # новый путь: m1 верна, m2 уехала
    plan, fit, zh = vybrat(a, b)
    assert x_steny(plan, 'm1') == (400, 400), zh
    assert x_steny(plan, 'm2') == (700, 700), zh
    assert zh['rezhim'] == 'po_gruppam' and fit == FIT
    for wid in ('t1', 'b1'):                              # узлы не порваны: концы горизонтальных стен пришли в узел перегородки
        assert x_steny(plan, wid)[1] == 400, zh
    rooms = plan['levels'][0]['rooms']
    assert abs(rooms[0]['polygon'][1][0] - 400) < 1 and abs(rooms[2]['polygon'][0][0] - 700) < 1


def test_b_luchshe_vezde_gde_otlichaetsya_beretsya_b():
    a = peregorodka(dom(), 400, 445)
    plan, _fit, zh = vybrat(a, dom())
    assert x_steny(plan, 'm1') == (400, 400), zh          # отрицательный контроль: выбор не откатывается на А


def test_a_luchshe_vezde_beretsya_a():
    b = peregorodka(dom(), 400, 445)
    plan, _fit, zh = vybrat(dom(), b)
    assert x_steny(plan, 'm1') == (400, 400), zh


def test_vyklyucheno_otdaetsya_b_kak_bylo():
    b = peregorodka(dom(), 400, 445)
    plan, fit, zh = V.vybor_grupp(sheet(), dom(), dom(), FIT, b, FIT, dict(R, vkl_vybor_grupp=False))
    assert plan is b and fit == FIT and zh == {'vyklyucheno': True}
    assert V.load_rules()['vkl_vybor_grupp'] is False and V.load_rules()['vkl_sajt_mimo'] is False


def test_raznye_mesta_plan_celikom_a_ne_smes():
    fb = {'scale_px_per_unit_cm': 1.0, 'shift_px': [0.0, 0.0]}
    fa = {'scale_px_per_unit_cm': 1.0, 'shift_px': [150.0, 90.0]}                     # сайт положил план мимо квартиры
    plan, fit, zh = V.vybor_grupp(sheet(), dom(), dom(), fa, dom(), fb, R)
    assert zh['rezhim'] == 'celikom_b' and fit == fb, zh
    plan, fit, zh = V.vybor_grupp(sheet(), dom(), dom(), fb, dom(), fa, R)
    assert zh['rezhim'] == 'celikom_a' and fit == fb, zh


def test_b_ot_drugogo_polozheniya_beretsya_celikom():
    a = peregorodka(dom(), 400, 445)
    b = peregorodka(dom(), 700, 745)                      # без признака это смесь по группам (первый тест)
    plan, _fit, zh = V.vybor_grupp(sheet(), dom(), a, FIT, b, FIT, R, start_rezhim='ot_chamfer')
    assert zh['rezhim'].startswith('celikom_') and (plan is a or plan is b), zh
    assert V.vybor_grupp(sheet(), dom(), a, FIT, b, FIT, R, start_rezhim='obychnyj')[2]['rezhim'] == 'po_gruppam'


def test_balkon_pri_ravenstve_kak_u_a():
    rovno = [(300.0, 'na_meste', 1.0, 'na_meste', 1.0)]
    assert V.reshenie_gruppy(rovno, True, 0.1)[0] == 'a'
    assert V.reshenie_gruppy(rovno, False, 0.1)[0] == 'b'
    assert V.reshenie_gruppy([(300.0, 'mimo', 0.2, 'na_meste', 0.9)], True, 0.1)[0] == 'b'      # черта видна в новом месте
    assert V.reshenie_gruppy([(300.0, 'mimo', 0.6, 'mimo', 0.3)], False, 0.1)[0] == 'a'         # доля Б хуже на порог


def _sud(na, vsego):
    return {'list': {'steny_na_meste': na, 'steny_vsego': vsego}}


def test_sajt_mimo_tri_usloviya():
    assert V.sajt_mimo(_sud(0, 29), False, 0.2, R)['srabotal']
    assert V.sajt_mimo(_sud(6, 23), False, None, R)['srabotal']                      # соперника нет — отрыв не ограничивает
    assert not V.sajt_mimo(_sud(20, 29), False, 0.2, R)['srabotal']                  # сайт прав
    assert not V.sajt_mimo(_sud(0, 29), True, 0.2, R)['srabotal']                    # то же место
    assert not V.sajt_mimo(_sud(0, 29), None, 0.2, R)['srabotal']                    # положения нет
    assert not V.sajt_mimo(_sud(0, 29), False, 0.01, R)['srabotal']                  # нет отрыва от второго
    assert not V.sajt_mimo(_sud(0, 29), False, 0.01, R, status='ne_udalos')['srabotal']
    assert V.sajt_mimo(_sud(0, 29), False, -0.04, R, status='uverenno')['srabotal']   # подтверждено подписями — отрыв не нужен
    assert not V.sajt_mimo(_sud(20, 29), False, -0.04, R, status='uverenno')['srabotal']
    assert not V.sajt_mimo(_sud(0, 29), True, -0.04, R, status='uverenno')['srabotal']
    assert not V.sajt_mimo(_sud(0, 29), False, 0.2, dict(R, vkl_sajt_mimo=False))['srabotal']


def test_stena_cheloveka_ostaetsya_i_ne_schitaetsya():
    a = peregorodka(dom(), 400, 445)                      # сайт держит m1 там, куда её поставил человек; на листе линия — в 400
    plan, _fit, zh = V.vybor_grupp(sheet(), a, a, FIT, dom(), FIT, R, bez=('m1',))
    assert x_steny(plan, 'm1') == (445, 445), zh          # без bez та же пара вернула бы m1 в 400 (test_b_luchshe_vezde…)
    for wid in ('t1', 'b1'):                              # общие вершины не двигаются
        assert x_steny(plan, wid)[1] == 445, zh
    assert zh['pravka_cheloveka'] == ['m1']
    vse = V.sudit(a, sheet(), FIT, R, ref=a)
    bez = V.sudit(a, sheet(), FIT, R, ref=a, bez=('m1',))
    assert 'm1' in vse['steny'] and 'm1' not in bez['steny']
    assert bez['list']['steny_vsego'] == vse['list']['steny_vsego'] - 1


def test_pravka_cheloveka_priznak_sajt_mimo_molchit():
    """человек двигал стены на сайте — положение квартиры он принял: при тех же трёх условиях признак не срабатывает; без правок — срабатывает."""
    sa = _sud(0, 29)
    assert V.sajt_mimo(sa, False, 0.2, R, bez=())['srabotal']
    out = V.sajt_mimo(sa, False, 0.2, R, bez=('m1',))
    assert not out['srabotal'] and out['pravka_cheloveka'] == ['m1']
    assert not V.sajt_mimo(sa, False, -0.04, R, status='uverenno', bez={'m1'})['srabotal']
