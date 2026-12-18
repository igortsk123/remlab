"""«Слить с соседней» (владелец TG 7408, ❓103): у выжившей комнаты новый контур накрыл удалённую — общая стена уходит из полос стен 2D и стен 3D,
наружные стены, стены третьих комнат и прочие комнаты стоят на месте."""
import copy
import sys
from pathlib import Path

import pytest

pytest.importorskip('shapely')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import plan_edits as PE  # noqa: E402
import room_edits as RE  # noqa: E402
from shapely.geometry import Point, Polygon  # noqa: E402


def _res():
    def room(i, kind, x, y, w, d):
        return {'id': i, 'kind': kind, 'name': i.upper(), 'flags': [], 'areaM2': w * d / 1e4,
                'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}
    # A (0..300) и B (312..600) стоят рядом, стена между ними 300..312; сверху комната C с общей стеной по y 400..412
    outer = {'outer': [[-12, -12], [612, -12], [612, 412], [-12, 412]], 'holes': [[[0, 0], [600, 0], [600, 400], [0, 400]]]}
    mid = {'outer': [[300, 0], [312, 0], [312, 400], [300, 400]], 'holes': []}
    top = {'outer': [[0, 400], [600, 400], [600, 412], [0, 412]], 'holes': []}
    return {'panels': [{'id': 'p0', 'rooms': [room('a', 'living', 0, 0, 300, 400), room('b', 'kitchen', 312, 0, 288, 400), room('c', 'bedroom', 0, 412, 600, 300)],
                        'walls': [{'z0': 0, 'z1': 250, 'polys': [outer, mid, top]}]}]}


def _e(src, x, y, **kw):
    return {'panel': 'p0', 'srcId': src, 'anchor': {'x': x, 'y': y}, 'name': '', 'kind': '', 'wCm': None, 'dCm': None, 'built': False, **kw}


def _edits():
    ct = [[0, 0], [600, 0], [600, 400], [0, 400]]
    return [_e('a', 0.25, 0.2, contour=ct), _e('b', 0.75, 0.2, removed=True)]


def _area(res):
    polys = res['panels'][0]['walls'][0]['polys']
    return [Polygon(p['outer'], p['holes']).area for p in polys]


def test_merge_cuts_the_shared_wall_keeps_outer_and_third_room_walls():
    src = _res()
    keep = copy.deepcopy(src)
    res, done = RE.apply(src, _edits())
    assert src == keep
    pan = res['panels'][0]
    assert [r['id'] for r in pan['rooms']] == ['a', 'c']
    a = pan['rooms'][0]
    assert a.get('merged') is True and 'moved_from' not in a
    assert (a['bbox']['w'], a['bbox']['d']) == (600, 400)
    polys = pan['walls'][0]['polys']
    shape = Polygon(polys[0]['outer'], polys[0]['holes'])
    assert shape.area == pytest.approx(Polygon(keep['panels'][0]['walls'][0]['polys'][0]['outer'], keep['panels'][0]['walls'][0]['polys'][0]['holes']).area)
    assert len(polys) == 2                                        # полоса между A и B ушла
    for p in polys:
        assert not Polygon(p['outer'], p['holes']).contains(Point(306, 200))
    assert any(Polygon(p['outer'], p['holes']).contains(Point(300, 406)) for p in polys)    # стена к третьей комнате осталась


def test_plain_contour_edit_without_removed_keeps_walls_and_follow():
    src = _res()
    res, _ = RE.apply(src, [_e('a', 0.25, 0.2, contour=[[0, 0], [300, 0], [300, 380], [0, 380]])])
    pan = res['panels'][0]
    assert not pan['rooms'][0].get('merged')
    assert len(pan['walls'][0]['polys']) == 3


def test_removed_room_not_covered_by_a_contour_is_not_a_merge():
    src = _res()
    res, _ = RE.apply(src, [_e('b', 0.75, 0.2, removed=True)])
    assert len(res['panels'][0]['walls'][0]['polys']) == 3
    assert not any(r.get('merged') for r in res['panels'][0]['rooms'])


def test_3d_walls_inside_merged_contour_go():
    res, _ = RE.apply(_res(), _edits())
    level = {'rooms': [], 'walls': [{'id': 'w1', 'from': [306, 0], 'to': [306, 400]}, {'id': 'w2', 'from': [0, 0], 'to': [600, 0]},
                                    {'id': 'w3', 'from': [300, 406], 'to': [306, 406]}, {'id': 'w4', 'from': [306, 100], 'to': [306, 460]}]}
    n = PE.walls_from_result(level, res['panels'][0], 1.0)
    assert n == 1 and [w['id'] for w in level['walls']] == ['w2', 'w3', 'w4']
