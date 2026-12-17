"""Окна балкона/лоджии, которых нет на плане, дорисовывает код по наружным стенам (T-20261130-balkon-okna; владелец 30.11, комментарий на /try
cS1uqgrzI0bAZwRYD2QUjQ: «если у балкона или лоджии на плане нет окон, рисовать самому по внешней стене их»; `tools/floorplan/etazhi/okna_balkona.py`).
Без сети, моделей и данных DEV (CI, job planner).
  + балкон без окон → окна на наружных стенах (не на общей с квартирой), пометка src в плане и флаг итога; окно переходника (plan_to_result) появляется;
  − балкон с окном на наружной стене → план тот же объект; выключатель выкл → тот же объект; не балкон → не трогаем; общая стена (дверь/окно из комнаты) — без окна;
  = балкон по подписям читателя (имя Opus «5.53 м²»): без подписей не трогаем, с подписями — окна; неоднозначная площадь — не берём."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import okna_balkona as OB  # noqa: E402
import podgonka_proemov as PG  # noqa: E402
import plan_pravila as PP  # noqa: E402
import plan_to_result as PTR  # noqa: E402
import try_etazhi as TE  # noqa: E402

VKL = dict(OB.PRAVILA, enabled=True)
VYKL = dict(OB.PRAVILA, enabled=False)


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def plan(balkon=None, ops=None, units='m', kind_sh='exterior', name='Балкон', extra_room=None):
    """Комната A 4×4 (0..4); балкон B 4×2 под ней (y 4,3..6,3; между контурами 0,3 м — стена); общая стена w_sh (y=4,15) — вид `exterior` (как у ответов Opus) с дверью;
    наружные стены балкона: w_bot (низ), w_l, w_r. Единицы — метры (units='cm': всё ×100)."""
    s = 100.0 if units == 'cm' else 1.0
    f = lambda pts: [[x * s, y * s] for x, y in pts]
    walls = [{'id': 'w_a_l', 'from': [0, 0], 'to': [0, 4.15], 'kind': 'exterior'}, {'id': 'w_a_r', 'from': [4, 0], 'to': [4, 4.15], 'kind': 'exterior'},
             {'id': 'w_a_t', 'from': [0, 0], 'to': [4, 0], 'kind': 'exterior'},
             {'id': 'w_sh', 'from': [0, 4.15], 'to': [4, 4.15], 'kind': kind_sh},
             {'id': 'w_bot', 'from': [0, 6.3], 'to': [4, 6.3], 'kind': 'exterior'}, {'id': 'w_l', 'from': [0, 4.15], 'to': [0, 6.3], 'kind': 'exterior'},
             {'id': 'w_r', 'from': [4, 4.15], 'to': [4, 6.3], 'kind': 'exterior'}]
    walls = [dict(w, **{'from': [c * s for c in w['from']], 'to': [c * s for c in w['to']]}) for w in walls]
    ops = [{'id': 'd_bal', 'wall': 'w_sh', 'type': 'door', 'offset': 1.5 * s, 'width': 0.9 * s}] + [dict(o, offset=o['offset'] * s, width=o['width'] * s) for o in (ops or [])]
    bal = {'id': 'B', 'name': name, 'polygon': f(sq(0, 4.3, 4, 6.3)), **(balkon or {})}
    rooms = [{'id': 'A', 'name': 'Гостиная', 'polygon': f(sq(0, 0, 4, 4))}, bal] + ([extra_room] if extra_room else [])
    return {'version': 'plan.v1', 'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


def drawn(p):
    return [o for o in p['levels'][0]['openings'] if o.get('src') == OB.SRC]


def test_vyklyuchatel_vykl_po_slovu_vladelca():
    # T-20261207-26, владелец TG 4396/4397 «Не надо ничего остеклять нашим кодом»: окна — только из ответа нейросети
    d = json.loads((Path(OB.__file__).resolve().parent / 'okna_balkona.json').read_text(encoding='utf-8'))
    assert d['enabled'] is False and d['_why'] and '4397' in d['_enabled_why'] and OB.PRAVILA['enabled'] is False
    assert all(('_' + k + '_why') in d for k in d if not k.startswith('_') and k != 'enabled')      # у каждого порога есть _why


@pytest.mark.parametrize('list_, ulichnye, okon_opus, vkl_dorisovalo', [
    ('salavat-14712544', {'r6'}, 3, 2),      # кладовку r6 «Помещение 2» читатель листа назвал уличной → при ВКЛ стёкла на w3/w4 (TG 4329)
    ('kazan-14512429', None, 5, 11),         # дуговые балконы: у Opus 5 окон, при ВКЛ было 16 (TG 4396)
])
def test_okon_stolko_zhe_kak_u_nejroseti(list_, ulichnye, okon_opus, vkl_dorisovalo):
    """Фикстура — итог листа сотни (T-20261207-08) без окон, дорисованных этим правилом. По json репо — тот же объект, окон столько же, сколько в
    opus/plan.json; контроль «минус»: при enabled=True правило дорисовало бы окна (тест способен упасть)."""
    p = json.loads((ROOT / 'tests/floorplan/fixtures/okna_balkona_vykl' / (list_ + '.json')).read_text(encoding='utf-8'))

    def okna(q, src=None):
        return sum(o.get('type') == 'window' and (src is None or o.get('src') == src) for lv in q['levels'] for o in lv['openings'])
    po = OB.primenit(p, [], ulichnye=ulichnye)
    assert po is p and okna(po) == okon_opus
    assert okna(OB.primenit(p, [], VKL, ulichnye=ulichnye), OB.SRC) == vkl_dorisovalo


def test_plyus_balkon_bez_okon_okna_po_naruzhnym_stenam():
    src = plan()
    raw = json.dumps(src, sort_keys=True)
    notes = []
    p = OB.primenit(src, notes, VKL)
    assert p is not src and json.dumps(src, sort_keys=True) == raw                    # вход не изменён
    w = drawn(p)
    assert sorted(o['wall'] for o in w) == ['w_bot', 'w_l', 'w_r']                    # наружные; общая w_sh — без окна
    ops = p['levels'][0]['openings']
    assert ops[0]['id'] == 'd_bal' and ops[-3:] == w and len(ops) == 4               # в конец списка, прежний проём на месте
    bot = next(o for o in w if o['wall'] == 'w_bot')
    assert abs(bot['offset'] - 0.15) < 1e-6 and abs(bot['width'] - 3.7) < 1e-6      # весь участок минус 0,15 м у каждого угла
    assert all(o['type'] == 'window' and o['width'] >= VKL['min_okno_m'] for o in w) and len({o['id'] for o in ops}) == len(ops)
    assert len(notes) == 1 and 'дорисованы кодом' in notes[0] and '3 шт' in notes[0]
    assert OB.chislo_dorisovannyh(p) == 3 and OB.chislo_dorisovannyh(src) == 0


def test_edinicy_santimetry_to_zhe():
    pm, pc = OB.primenit(plan(), [], VKL), OB.primenit(plan(units='cm'), [], VKL)
    a = sorted((o['wall'], round(o['offset'], 3), round(o['width'], 3)) for o in drawn(pm))
    b = sorted((o['wall'], round(o['offset'] / 100, 3), round(o['width'] / 100, 3)) for o in drawn(pc))
    assert a == b and len(a) == 3


def test_minus_okno_na_naruzhnoj_stene_est_plan_tot_zhe():
    src = plan(ops=[{'id': 'win_b', 'wall': 'w_bot', 'type': 'window', 'offset': 1.0, 'width': 1.5}])
    assert OB.primenit(src, [], VKL) is src                                            # окно с листа остаётся как было, ничего не добавляем
    src2 = plan(ops=[{'id': 'win_r', 'wall': 'w_r', 'type': 'window', 'offset': 0.3, 'width': 1.0}])
    assert OB.primenit(src2, [], VKL) is src2


def test_minus_okno_na_obshchej_stene_ne_schitaetsya():
    src = plan(ops=[{'id': 'win_sh', 'wall': 'w_sh', 'type': 'window', 'offset': 3.0, 'width': 0.8}])       # окно комнаты на балкон: стена общая
    p = OB.primenit(src, [], VKL)
    assert p is not src and sorted(o['wall'] for o in drawn(p)) == ['w_bot', 'w_l', 'w_r']
    assert [o for o in p['levels'][0]['openings'] if o['wall'] == 'w_sh'] == src['levels'][0]['openings'][:2]   # общая стена не тронута


def test_minus_vykl_i_ne_balkon_i_vnutrennyaya_stena():
    src = plan()
    assert OB.primenit(src, [], VYKL) is src and OB.primenit(src, [], dict(VKL, enabled=None)) is src
    ne = plan(name='Кладовая')                                                          # не балкон: окон не рисуем
    assert OB.primenit(ne, [], VKL) is ne
    vn = plan(kind_sh='interior')                                                       # внутренняя стена (kind) — не наружная
    assert sorted(o['wall'] for o in drawn(OB.primenit(vn, [], VKL))) == ['w_bot', 'w_l', 'w_r']
    vn2 = plan()
    for w in vn2['levels'][0]['walls']:
        if w['id'] != 'w_sh':
            w['kind'] = 'interior'
    assert OB.primenit(vn2, [], VKL) is vn2                                             # наружных стен у балкона нет → не трогаем
    notes = []
    OB.primenit(vn2, notes, VKL)
    assert len(notes) == 1 and 'наружных стен в плане нет' in notes[0]


def test_priznaki_balkona_use_ceiling_slovo():
    for kw in ({'use': 'balcony'}, {'use': 'outdoor'}, {'ceiling': False}):
        p = OB.primenit(plan(kw, name='3.5 м²'), [], VKL)
        assert len(drawn(p)) == 3, kw
    for nm in ('Лоджия', 'Terrace', 'Балкон 2', 'loggia'):
        assert len(drawn(OB.primenit(plan(name=nm), [], VKL))) == 3, nm


def test_podpisi_chitatelya_balkon_s_imenem_ploshchadi():
    src = plan(name='5.53 м²')
    assert OB.primenit(src, [], VKL) is src                                              # по плану это не балкон
    p = OB.primenit(src, [], VKL, ulichnye={'B'})
    assert len(drawn(p)) == 3
    assert OB.primenit(src, [], VKL, ulichnye={'нет-такой'}) is src and OB.primenit(src, [], VKL, ulichnye=set()) is src            # чужой id / пусто — как без подписей


def test_ulichnye_po_chitatelyu_po_ploshchadi():
    src = plan(name='5.53 м²')
    src['levels'][0]['rooms'][1]['area'] = 5.53
    src['levels'][0]['rooms'][0]['area'] = 16.0
    l5 = {'rooms': [{'name': None, 'area_m2': 5.53, 'type': 'balcony'}, {'name': 'гостиная', 'area_m2': 16.0, 'type': 'living'}]}
    assert TE.ulichnye_po_chitatelyu(src, l5) == {'B'}
    assert TE.ulichnye_po_chitatelyu(src, {'rooms': [{'name': 'Лоджия', 'area_m2': 5.53, 'type': 'x'}]}) == {'B'}      # корень имени
    assert TE.ulichnye_po_chitatelyu(src, None) == set() and TE.ulichnye_po_chitatelyu(src, {}) == set()
    assert TE.ulichnye_po_chitatelyu(src, {'rooms': [{'name': None, 'area_m2': 16.0, 'type': 'living'}]}) == set()   # не уличная
    amb = copy.deepcopy(l5)
    amb['rooms'].append({'name': 'кухня', 'area_m2': 5.53, 'type': 'kitchen'})                                      # та же площадь у неуличной подписи — неоднозначно
    assert TE.ulichnye_po_chitatelyu(src, amb) == set()
    twin = copy.deepcopy(src)
    twin['levels'][0]['rooms'][0]['area'] = 5.53                                                                      # две комнаты плана с этой площадью
    assert TE.ulichnye_po_chitatelyu(twin, l5) == set()
    cm = plan(units='cm', name='5.53 м²')
    cm['levels'][0]['rooms'][1]['area'] = 5.53e4                                                                     # единицы плана — см²
    assert TE.ulichnye_po_chitatelyu(cm, l5) == {'B'}


def test_plan_pravila_zovyot_pravilo_i_flag_itoga(tmp_path, monkeypatch):
    src = plan()
    pv, *_ = PP.primenit(src)
    assert drawn(pv) == []                                                               # по json репо ВЫКЛ (TG 4397) — окон кодом нет
    monkeypatch.setitem(OB.PRAVILA, 'enabled', True)                                     # дальше — путь включённого правила (выключатель жив)
    monkeypatch.setitem(PG.PRAVILA, 'enabled', False)                                    # здесь проверяем только правило балкона; подгонка проёмов — свой тест
    p, h, _s, notes = PP.primenit(src)
    assert len(drawn(p)) == 3 and any('дорисованы' in n for n in notes)
    ne = plan(name='Кладовая')
    p2, _h, _s, _n = PP.primenit(ne)
    assert p2 is ne                                                                      # нет балкона — тот же объект, как до правила
    p3, *_ = PP.primenit(plan(name='5.53 м²'), ulichnye={'B'})
    assert len(drawn(p3)) == 3
    f = tmp_path / 'plan-clean.json'
    f.write_text(json.dumps(p, ensure_ascii=False), encoding='utf-8')
    assert TE.okna_balkona_flag({'plan': f}) == ['okna_balkona_kodom']
    f.write_text(json.dumps(src, ensure_ascii=False), encoding='utf-8')
    assert TE.okna_balkona_flag({'plan': f}) == [] and TE.okna_balkona_flag({'plan': tmp_path / 'net.json'}) == []   # нет окон / нет файла — без флага


def test_pereodnik_vidit_okna_i_kontrakt_celyj():
    src = plan()
    p = OB.primenit(src, [], VKL)
    pa, pb = PTR.convert_level(src['levels'][0], 100.0, 0, []), PTR.convert_level(p['levels'][0], 100.0, 0, [])
    wa = [o for o in pa['openings'] if o['kind'] == 'window']
    wb = [o for o in pb['openings'] if o['kind'] == 'window']
    assert len(wa) == 0 and len(wb) == 3 and all(o['exterior'] for o in wb)             # переходник ставит их как обычные окна наружных стен
    assert PTR.check_result({'version': 1, 'units': 'cm', 'panels': [pb]}) == []
    assert len(pa['walls']) == 2 and len(pb['walls']) == 3                              # до: стена + перемычка двери; после: ещё полоса подоконника под окнами
