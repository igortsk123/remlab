#!/usr/bin/env python3
"""Комнате тура перед снимком добавляются проёмы, отделка и светильник, как у /demo (директор 14.12, TG 3422). Node и витрина подменены."""
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import render_snapshot as RS  # noqa: E402

calls = []
node_ok = [True]


def fake_room_ir(room, root, tag=''):
    calls.append(root)
    room['finish'] = {'ceiling': {'colorHex': '#f6f5f2'}}
    if node_ok[0]:
        room['openings_ir'] = [{'wall': 'south'}]
        room['fixtures_ir'] = [{'wall': 'room', 'boxes': [{'role': 'lamp', 'y': 267.0}]}]


sys.modules['flat215_demo'] = types.SimpleNamespace(room_ir=fake_room_ir, demo_apartment=lambda: {'windowView': 'yard'})

ROOM = {'w': 362.0, 'd': 567.0, 'openings': [{'kind': 'window', 'wall': 'south'}]}
out = RS.dress_tour_room(ROOM)
assert out['openings_ir'] and out['fixtures_ir'] and out['finish'] and out['window_view'] == 'yard'
assert sorted(ROOM) == ['d', 'openings', 'w'], 'данные тура изменены на месте'
assert os.path.isfile(os.path.join(calls[0], 'tools', 'flat3d', 'opening-ir.mjs')), 'корень репозитория для node не тот'

# повторный заказ той же комнаты node не зовёт, а правка полученного не портит память
out['finish'] = None
assert RS.dress_tour_room(ROOM)['finish'] and len(calls) == 1

# комната, где всё уже есть (как у /demo), не трогается
ready = {**ROOM, 'openings_ir': [{'wall': 'east'}]}
assert RS.dress_tour_room(ready) is ready and len(calls) == 1

# node не отработал — результат не запоминается, следующий заказ пробует снова
node_ok[0] = False
other = {**ROOM, 'w': 300}
assert 'fixtures_ir' not in RS.dress_tour_room(other)
node_ok[0] = True
assert RS.dress_tour_room(other)['fixtures_ir'] and len(calls) == 3

# память не растёт без конца: сверх предела выбрасываются самые давние комнаты
RS.DRESSED_MAX = 3
for w in range(400, 408):
    RS.dress_tour_room({**ROOM, 'w': w})
assert len(RS._DRESSED) == 3 and all(f'"w": {w}' in k for w, k in zip((405, 406, 407), RS._DRESSED))

# снимок тура несёт отделку и в комнату задания, и в отпечаток; снимок витрины — как был
item = {'role': 'диван', 'x': 100, 'y': 100, 'rot': 0, 'sku': {'sid': 'a_1', 'w': 200, 'd': 90, 'h': 80}}
cam = lambda n: {'name': n, 'x': 10, 'y': 10, 'z': 150, 'tx': 200, 'ty': 200, 'tz': 80, 'fov': 90}  # noqa: E731
seen = []
RS.RI.build = lambda room, variant, cams, rules: seen.append(room) or {'digest': 'd', 'schema': 1, 'scene': {}, 'assets': {}, 'missing': []}
RS._item = lambda raw, *a, **k: {**item, 'w': 200, 'd': 90, 'h': 80, 'corner': False, 'corner_left': False, 'section': None, 'sku': item['sku']}
RS._cam = lambda raw, room: raw
data = {'rooms_geo': {'living': ROOM}, 'variants': [{'id': 'set1', 'items': [item], 'cams': [cam('C1'), cam('C2')]}]}
req = {'v': RS.SNAPSHOT_VERSION, 'variant_id': 'set1'}
for source, dressed in (('trial', True), ('demo', False)):
    snap = RS.canonicalize(data, req, source)
    assert ('openings_ir' in snap['room']) is dressed and ('openings_ir' in seen[-1]) is dressed, source
print('passed: комната тура одета, /demo не тронут')
