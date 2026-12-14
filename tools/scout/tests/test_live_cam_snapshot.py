"""Заказ фото «как на экране» (T-20261214, TG 3365): поле `live_cam` принимается, даёт один кадр C1, входит в отпечаток; без него — всё как было."""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import render_snapshot as RS  # noqa: E402

SKU = {'sid': 'a1', 'msid': 'a1', 'name': 'Диван', 'w': 200, 'd': 90, 'h': 80}
DATA = {'apartment_id': 't', 'room': {'w': 400, 'd': 500}, 'variants': [{
    'id': 'v1', 'style': 'scandi', 'items': [{'role': 'диван', 'x': 100, 'y': 100, 'rot': 0, 'w': 200, 'd': 90, 'h': 80, 'sku': SKU}],
    'cams': [{'name': 'C1', 'x': 10, 'y': 10, 'rot': 0, 'fov': 90}, {'name': 'C2', 'x': 300, 'y': 400, 'rot': 180, 'fov': 90}]}]}
LIVE = {'pos': [0.5, 1.52, 4.6], 'dir': [0.36, -0.48, -0.8], 'up': [0.0, 1.0, 0.0], 'vfov': 72, 'w': 375, 'h': 667, 'off_y': 0.08}


def req(**kw):
    return {'v': RS.SNAPSHOT_VERSION, 'variant_id': 'v1', **kw}


def snap(**kw):
    return RS.canonicalize(copy.deepcopy(DATA), req(**kw))


def test_live_cam_gives_one_frame_and_enters_fingerprint():
    s = snap(live_cam=LIVE)
    assert [c['name'] for c in s['variant']['cams']] == ['C1']
    assert s['live_cam'] == {**LIVE, 'vfov': 72.0}
    assert s['variant']['cams'][0]['live'] == s['live_cam']
    other = snap(live_cam={**LIVE, 'off_y': 0.0})
    assert other['legacy_hash'] != s['legacy_hash']
    assert other['scene_digest'] != s['scene_digest']


def test_without_live_cam_two_frames_as_before():
    s = snap()
    assert [c['name'] for c in s['variant']['cams']] == ['C1', 'C2']
    assert 'live_cam' not in s


def test_off_y_defaults_to_zero():
    assert snap(live_cam={k: v for k, v in LIVE.items() if k != 'off_y'})['live_cam']['off_y'] == 0


def test_bad_live_cam_is_refused():
    for bad in [{**LIVE, 'vfov': 150}, {**LIVE, 'w': 4000}, {**LIVE, 'pos': [9.0, 1.5, 1.0]}, {**LIVE, 'pos': [1.0, 9.0, 1.0]},
                {**LIVE, 'dir': [0, 0, 0]}, {**LIVE, 'up': [0, 1]}, {**LIVE, 'off_y': 2}, {**LIVE, 'w': 300, 'h': 900}, {**LIVE, 'w': 900, 'h': 300}, 'камера']:
        try:
            snap(live_cam=bad)
        except RS.SnapshotError:
            continue
        raise AssertionError(f'принята плохая камера: {bad}')


def test_camera_in_doorway_is_put_inside_room():
    pos = snap(live_cam={**LIVE, 'pos': [-0.3, 1.52, 5.2]})['live_cam']['pos']
    assert pos == [0.03, 1.52, 4.97]


FLOOR = {'id': 'scan-laminate-oak-light', 'titleRu': 'Ламинат', 'baseColorUrl': '/flat3d/materials/scan-laminate-oak-light-v1.webp',
         'normalUrl': '/flat3d/materials/scan-laminate-oak-light-v1-n.webp', 'colorHex': '#cab497', 'roughness': 0.682, 'metalness': 0, 'tileCm': [170, 170]}


def test_screen_floor_goes_to_scene_and_key():
    plain, got = snap(live_cam=LIVE), snap(live_cam=LIVE, floor=FLOOR)
    floor = got['variant']['floor']
    assert floor['id'] == FLOOR['id'] and floor['baseColorUrl'] == FLOOR['baseColorUrl'] and floor['tileCm'] == [170, 170]
    assert got['brief']['floor'] == floor and got['frame_inputs']['scene']['floor'] == floor
    assert got['scene_hash'] != plain['scene_hash'] and got['scene_digest'] != plain['scene_digest']
    assets = {a['logical'] for a in got['frame_inputs']['assets']}
    assert {'material:scan-laminate-oak-light-v1.webp', 'material:scan-laminate-oak-light-v1-n.webp'} <= assets
    assert 'floor' not in plain['variant'] and 'floor' not in plain['brief']


def test_floor_without_live_cam_is_ignored():
    assert 'floor' not in snap(floor=FLOOR)['variant']


def test_bad_floor_is_refused():
    for bad in [{**FLOOR, 'baseColorUrl': '/flat3d/materials/../../.env'}, {**FLOOR, 'baseColorUrl': 'https://x.y/a.webp'},
                {**FLOOR, 'normalUrl': '/flat3d/materials/net-takogo.webp'}, {**FLOOR, 'tileCm': [1, 170]}, {**FLOOR, 'colorHex': 'red'},
                {**FLOOR, 'id': '../x'}, 'пол']:
        try:
            snap(live_cam=LIVE, floor=bad)
        except RS.SnapshotError:
            continue
        raise AssertionError(f'принят: {bad}')


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
