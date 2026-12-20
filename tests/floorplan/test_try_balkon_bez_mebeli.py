"""Мебель нейросети на балконе и лоджии не попадает ни в 2D, ни в 3D (владелец TG 3704, T-20261220-isklyucheniya этап 2)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import korobki as K  # noqa: E402

VKL = {'enabled': True, 'bez_mebeli_na_ulice': True}
VYKL = {'enabled': True, 'bez_mebeli_na_ulice': False}
STUL = {'type': 'стул', 'size': [0.5, 0.5], 'rotation': 0}
# комната, балкон по имени, балкон по признаку `ceiling: false` (имя — номер, как на листах БТИ); четвёртый стул — мимо всех контуров, ближе к балкону
PLAN = {'units': 'm', 'levels': [{
    'rooms': [{'name': 'Гостиная', 'polygon': [[0, 0], [5, 0], [5, 4], [0, 4]]},
              {'name': 'Балкон', 'polygon': [[5.1, 0], [7, 0], [7, 2], [5.1, 2]]},
              {'name': '7', 'ceiling': False, 'polygon': [[5.1, 2.1], [7, 2.1], [7, 4], [5.1, 4]]}],
    'furniture': [{**STUL, 'id': 'f1', 'center': [2, 2]}, {**STUL, 'id': 'f2', 'center': [6, 1]},
                  {**STUL, 'id': 'f3', 'center': [6, 3]}, {**STUL, 'id': 'f4', 'center': [7.3, 1]}]}]}


def itog():
    def komnata(x0, y0, x1, y1, *flags):
        return {'contour': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], 'flags': list(flags)}
    return {'panels': [{'id': 'p0', 'rooms': [komnata(0, 0, 500, 400), komnata(510, 0, 700, 200, 'outdoor'), komnata(510, 210, 700, 400, 'outdoor')]}]}


def test_plan_2d_bez_mebeli_na_balkone():
    res = itog()
    assert K.v_result(res, PLAN, set(), VKL) == 1
    assert [f['c'] for f in res['panels'][0]['furniture']] == [[200.0, 200.0]]
    assert K.v_result(itog(), PLAN, set(), VYKL) == 4                      # выключено — как раньше


def test_knopka_3d_bez_mebeli_na_balkone():
    assert [f['id'] for f in K.v_plan(PLAN, set(), VKL)['levels'][0]['furniture']] == ['f1']
    assert len(K.v_plan(PLAN, set(), VYKL)['levels'][0]['furniture']) == 4


def test_v_boyu_vklyucheno():
    assert K.bez_mebeli_na_ulice() is True


def test_okhrana_mebeli_i_dorabotka_balkon_ne_schitayut():
    import dorabotka_storozh as DS
    import etazhi_edit
    komnaty = [{'id': 'living', 'furniture_outcome': 'furnished'}, {'id': 'outdoor-1', 'outdoor': True, 'furniture_outcome': 'furnished'}]
    assert etazhi_edit.EtazhiEdit.mebel_komnat({'apartment_rooms': komnaty}) == 1
    assert DS.bez_ulichnyh({'living': 'living', 'outdoor-1': 'outdoor-1'}, {'apartment_rooms': komnaty}) == {'living': 'living'}
