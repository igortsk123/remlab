"""Разрез комнаты новой стеной (Z44 К9, `db/init/059`): воркер строит части А и Б из одной, добавляет полосу новой стены и комнату в 3D."""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import plan_edits as PE  # noqa: E402
import room_edits as RE  # noqa: E402

RULES = json.loads((ROOT / 'tools' / 'scout' / 'rules' / 'plan-editor.json').read_text(encoding='utf-8'))   # единственное место толщины новой стены

A = [[0, 0], [250, 0], [250, 400], [0, 400]]
B = [[250, 0], [500, 0], [500, 400], [250, 400]]
LINE = [[250, 0], [250, 400]]


def _res():
    def room(i, kind, x, y, w, d):
        return {'id': i, 'kind': kind, 'name': i.upper(), 'flags': [], 'areaM2': w * d / 1e4,
                'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}
    walls = [{'z0': 0, 'z1': 250, 'polys': [{'outer': [[-6, -6], [506, -6], [506, 6], [-6, 6]], 'holes': []},
                                            {'outer': [[494, 0], [506, 0], [506, 400], [494, 400]], 'holes': []}]},
             {'z0': 0, 'z1': 90, 'polys': []}]
    return {'panels': [{'id': 'p0', 'rooms': [room('a', 'living', 0, 0, 500, 400), room('b', 'bedroom', 500, 0, 300, 400)], 'walls': walls}]}


def _e(src, **kw):
    return {'panel': 'p0', 'srcId': src, 'anchor': {'x': 0.3, 'y': 0.5}, 'name': '', 'kind': '', 'wCm': None, 'dCm': None, 'built': False, **kw}


def _pair(**kid):
    parent = _e('a', contour=A, name='Гостиная')
    child = _e('sabc12345', contour=B, name='Кабинет', kind='other', split={'of': 'p0|a', 'line': LINE}, **kid)
    return [parent, child]


def test_split_builds_two_rooms_and_new_wall_band():
    src = _res()
    keep = copy.deepcopy(src)
    res, done = RE.apply(src, _pair())
    assert src == keep
    rooms = res['panels'][0]['rooms']
    a, b = rooms[0], rooms[-1]
    assert len(rooms) == 3 and b['id'] == 'sabc12345' and rooms[1]['id'] == 'b'          # Б — в конец панели
    assert a['contour'] == A and b['contour'] == B and a['areaM2'] == 10.0 and b['areaM2'] == 10.0
    assert a['areaM2'] + b['areaM2'] == 20.0                                                # сумма = исходной (500 × 400)
    assert b['name'] == 'Кабинет' and b['kind'] == 'other' and b['split_of'] == 'a' and 'user_dims' in b['flags']
    assert 'moved_from' not in a and 'moved_from' not in b                                   # стены дальних сторон на линию не тянутся
    assert [(p, r) for _, p, r in done] == [('p0', 'a'), ('p0', 'sabc12345')]
    assert RE.dirty_keys(done) == {('p0', 'a'), ('p0', 'sabc12345')}
    band = res['panels'][0]['walls'][0]['polys']
    assert len(band) == 3 and band[0] == src['panels'][0]['walls'][0]['polys'][0] and band[1] == src['panels'][0]['walls'][0]['polys'][1]
    xs = sorted({p[0] for p in band[2]['outer']})
    ys = [p[1] for p in band[2]['outer']]
    assert xs == [244.0, 256.0] and min(ys) == -12.0 and max(ys) == 412.0                   # 12 см толщиной (split_wall_cm), концы заходят в соседние стены
    assert xs[1] - xs[0] == RULES['split_wall_cm'] == RE.SPLIT_WALL_CM                       # одно число с планом: plan-editor.json (Z112 ч.6)
    assert res['panels'][0]['walls'][1]['polys'] == []                                       # низкая полоса (подоконники) не тронута


def test_split_shares_label_area_by_contours_sum_stays():
    """Тур p4 (T-20261218): подпись листа 19,6 меньше контура 22,9. Разрез делит комнату: части — доли подписи по площади контуров, сумма = подпись
    (раньше: тяга-формула «подпись + разница контура» давала родителю чужую площадь, а после перезагрузки страница не сходилась с сервером)."""
    src = _res()
    src['panels'][0]['rooms'][0]['areaM2'] = 17.0                                  # контур 20,0 (500 × 400), подпись 17,0
    a_c, b_c = [[0, 0], [200, 0], [200, 400], [0, 400]], [[200, 0], [500, 0], [500, 400], [200, 400]]
    parent, child = _pair()
    parent['contour'], child['contour'] = a_c, b_c
    res, _ = RE.apply(src, [parent, child])
    a, b = res['panels'][0]['rooms'][0], res['panels'][0]['rooms'][-1]
    assert (a['areaM2'], b['areaM2']) == (6.8, 10.2) and round(a['areaM2'] + b['areaM2'], 2) == 17.0
    assert (a['areaContourM2'], b['areaContourM2']) == (8.0, 12.0)


def test_split_without_label_takes_contour_areas():
    src = _res()
    src['panels'][0]['rooms'][0].pop('areaM2')
    res, _ = RE.apply(src, _pair())
    a, b = res['panels'][0]['rooms'][0], res['panels'][0]['rooms'][-1]
    assert (a['areaM2'], b['areaM2']) == (10.0, 10.0)


def test_far_walls_stay_in_place():
    res, _ = RE.apply(_res(), _pair())
    assert res['panels'][0]['walls'][0]['polys'][1]['outer'][0] == [494, 0]


def test_child_without_parent_contour_sleeps():
    kids = _pair()
    kids[0].pop('contour')
    res, done = RE.apply(_res(), kids)
    assert len(res['panels'][0]['rooms']) == 2 and [r for _, _, r in done] == ['a'] and res['panels'][0]['walls'] == _res()['panels'][0]['walls']
    res2, done2 = RE.apply(_res(), kids[1:])                                                   # родителя нет вовсе
    assert res2 == _res() and done2 == []


def test_apply_twice_is_stable():
    once, _ = RE.apply(_res(), _pair())
    twice, _ = RE.apply(_res(), _pair())
    assert once == twice and len(once['panels'][0]['rooms']) == 3


def test_translate_drops_child_and_clears_parent_dims():
    old, new = _res(), _res()
    edits = [{**_pair()[0], 'wCm': 250, 'dCm': 400}, _pair()[1]]
    out, cmap, bad = RE.translate(edits, old, new, {('p0', 'a'): 'a'})
    assert len(out) == 1 and out[0]['wCm'] is None and out[0]['dCm'] is None and 'contour' not in out[0]
    assert [e['srcId'] for e, _ in bad] == ['sabc12345'] and 'заново' in bad[0][1] and cmap[0]['to'] == 'a'
    res, done = RE.apply(new, out)                                                            # комната остаётся целой
    assert res['panels'][0]['rooms'][0]['bbox']['w'] == 500 and len(res['panels'][0]['rooms']) == 2


def _plan():
    return {'units': 'cm', 'levels': [{'walls': [{'id': 'w1', 'from': [0, 0], 'to': [500, 0], 'kind': 'exterior'}],
                                      'rooms': [{'id': 'r0', 'name': 'A', 'polygon': [[0, 0], [500, 0], [500, 400], [0, 400]], 'area': 200000.0},
                                                {'id': 'r1', 'name': 'B', 'polygon': [[500, 0], [800, 0], [800, 400], [500, 400]], 'area': 120000.0}],
                                      'openings': []}]}


def test_3d_gets_second_room_and_partition():
    plan = _plan()
    keep = copy.deepcopy(plan)
    res, _ = RE.apply(_res(), _pair())
    for r in res['panels'][0]['rooms']:                                                        # id панели в переходнике — p<i>-r<j>
        if r['id'] in ('a', 'b'):
            r['id'] = {'a': 'p0-r0', 'b': 'p0-r1'}[r['id']]
    out = PE.from_result(plan, res)
    assert plan == keep
    lv = out['levels'][0]
    assert len(lv['rooms']) == 3 and lv['rooms'][0]['polygon'] == [[0, 0], [250, 0], [250, 400], [0, 400]]
    assert lv['rooms'][2]['polygon'] == B and lv['rooms'][2]['name'] == 'Кабинет' and lv['rooms'][2]['area'] == 100000.0
    cut = lv['walls'][-1]
    assert cut['kind'] == 'partition' and cut['from'] == [250, 0] and cut['to'] == [250, 400] and len(lv['walls']) == 2
    assert cut['thickness'] == RULES['split_wall_cm']                                          # стена уровня 3D — той же толщины, что полоса панели и новая стена на плане
