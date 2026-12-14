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
LIVE = {'pos': [0.5, 1.52, 4.6], 'dir': [0.3, -0.2, -0.9], 'up': [0.0, 1.0, 0.0], 'vfov': 72, 'w': 375, 'h': 667, 'off_y': 0.08}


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


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
