"""Удаление лоджии/балкона целиком (владелец TG 7357, `db/init/062`): воркер убирает комнату из плана; прочие комнаты и стены не трогает."""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import room_edits as RE  # noqa: E402


def _res():
    def room(i, kind, x, y, w, d, flags=()):
        return {'id': i, 'kind': kind, 'name': i.upper(), 'flags': list(flags), 'areaM2': w * d / 1e4,
                'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}
    walls = [{'z0': 0, 'z1': 250, 'polys': [{'outer': [[-6, -6], [506, -6], [506, 6], [-6, 6]], 'holes': []}]}]
    return {'panels': [{'id': 'p0', 'rooms': [room('a', 'living', 0, 0, 500, 400), room('lodzhiya', 'other', 500, 0, 150, 400, ['outdoor'])],
                        'walls': walls}]}


def _e(src, x, **kw):
    return {'panel': 'p0', 'srcId': src, 'anchor': {'x': x, 'y': 0.5}, 'name': '', 'kind': '', 'wCm': None, 'dCm': None, 'built': False, **kw}


def test_removed_outdoor_room_leaves_the_plan():
    src = _res()
    keep = copy.deepcopy(src)
    res, done = RE.apply(src, [_e('lodzhiya', 0.88, removed=True)])
    assert src == keep
    assert [r['id'] for r in res['panels'][0]['rooms']] == ['a']
    assert res['panels'][0]['walls'] == keep['panels'][0]['walls']
    assert [(p, r) for _, p, r in done] == [('p0', 'lodzhiya')]
    assert RE.dirty_keys(done) == {('p0', 'lodzhiya')}


def test_removed_ordinary_room_leaves_the_plan_walls_stay():
    src = _res()
    res, done = RE.apply(src, [_e('a', 0.3, removed=True)])
    assert [r['id'] for r in res['panels'][0]['rooms']] == ['lodzhiya']
    assert res['panels'][0]['walls'] == src['panels'][0]['walls']
    assert [(p, r) for _, p, r in done] == [('p0', 'a')]


def test_removed_flag_false_or_missing_does_not_touch_room():
    res, _ = RE.apply(_res(), [_e('a', 0.3, removed=False), _e('lodzhiya', 0.88)])
    assert [r['id'] for r in res['panels'][0]['rooms']] == ['a', 'lodzhiya']


def test_other_rooms_edit_with_removed_neighbour():
    res, done = RE.apply(_res(), [_e('a', 0.3, name='Зал'), _e('lodzhiya', 0.88, removed=True)])
    assert [r['id'] for r in res['panels'][0]['rooms']] == ['a'] and res['panels'][0]['rooms'][0]['name'] == 'Зал'
    assert len(done) == 2
