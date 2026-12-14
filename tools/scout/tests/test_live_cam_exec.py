"""Конец цепочки фото «как на экране» (otvet-49): камера из снимка доходит до Blender строкой `--live-cam v=…`, кадр один (C1), задание машине
проходит её же проверку аргументов, длинная сторона кадра не больше 1600."""
import ast
import json
import os
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'render_gpu'))
import remlab_tmp             # noqa: E402 — временное теста на диске, не в /tmp (T-20261107-13)
remlab_tmp.use('test_live_cam_exec')
import jobs_proto as JP        # noqa: E402
import render_exec as RE       # noqa: E402
import render_jobs as RJ       # noqa: E402
import render_snapshot as RS   # noqa: E402

LIVE = {'pos': [3.12, 1.52, 4.01], 'dir': [-0.7447, -0.641, -0.1857], 'up': [-0.622, 0.7675, -0.1551], 'vfov': 91.52, 'w': 375, 'h': 530, 'off_y': 0.08}
PR = {'pct': 75}


def blender_parser():
    """`live_cam_str` из render_cycles.py без Blender: берём одну функцию из файла."""
    path = os.path.join(HERE, '..', 'cycles_probe', 'render_cycles.py')
    fn = next(n for n in ast.parse(open(path, encoding='utf-8').read()).body if isinstance(n, ast.FunctionDef) and n.name == 'live_cam_str')
    ns: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), path, 'exec'), ns)
    return ns['live_cam_str']


def test_camera_reaches_blender_unchanged():
    flags = RE.live_flags({'live_cam': LIVE}, PR)
    assert flags[0] == '--live-cam' and flags[2] == '--live-scale'
    assert blender_parser()(flags[1]) == LIVE
    assert blender_parser()('/tmp/live_cam.json') is None


def test_longest_string_passes_machine_argument_rule():
    worst = {'pos': [-11.999, 3.499, -11.999], 'dir': [-0.1234] * 3, 'up': [-0.1234] * 3, 'vfov': 119.99, 'w': 2048, 'h': 2048, 'off_y': -0.1234}
    flags = RE.live_flags({'live_cam': worst}, PR)
    job = JP.new_job('j1', 'bundle-0123456789ab.tgz', '0123456789ab', ['--samples', 64, *flags], {'blenderSec': 60}, cams=RE.frame_cams({'live_cam': worst}), now=1.0)
    assert JP.validate_job(job, 'j1') == '', (JP.validate_job(job, 'j1'), flags)


def test_longest_order_from_page_passes_too():
    raw = {'pos': [19.999, 3.499, 19.999], 'dir': [-999.9999] * 3, 'up': [-999.9999, -999.9999, 999.9999], 'vfov': 119.99, 'w': 2048, 'h': 2048, 'off_y': -0.4999}
    cam = RS._live_cam(raw, {'w': 2100, 'd': 2100})
    assert all(abs(sum(x * x for x in cam[k]) - 1) < 1e-3 for k in ('dir', 'up'))
    flags = RE.live_flags({'live_cam': cam}, PR)
    assert len(flags[1]) <= 100, (len(flags[1]), flags[1])
    job = JP.new_job('j1', 'bundle-0123456789ab.tgz', '0123456789ab', ['--samples', 64, *flags], {'blenderSec': 60}, cams=('C1',), now=1.0)
    assert JP.validate_job(job, 'j1') == '', (JP.validate_job(job, 'j1'), flags)


def test_one_frame_and_size_limit():
    assert RE.frame_cams({'live_cam': LIVE}) == ('C1',)
    assert RE.frame_cams({}) == ('C1', 'C2') and RE.live_flags({}, PR) == []
    for w, h in [(375, 530), (1440, 900), (2048, 1152)]:
        scale = float(RE.live_flags({'live_cam': {**LIVE, 'w': w, 'h': h}}, PR)[3])
        assert scale <= 2.0 and max(w, h) * scale * PR['pct'] / 100 <= 1600.5, (w, h, scale)
    assert float(RE.live_flags({'live_cam': LIVE}, PR)[3]) == 2.0


def test_one_frame_result_is_served():
    d = tempfile.mkdtemp(prefix='remlab-live-')
    try:
        open(os.path.join(d, 'C1.jpg'), 'wb').write(b'j')
        json.dump({'cams': ['C1'], 'sha': {'C1': 'a' * 64}, 'size': [562, 795]}, open(os.path.join(d, 'meta.json'), 'w'))
        cls = next(c for c in vars(RJ).values() if isinstance(c, type) and 'cached' in vars(c))
        me = types.SimpleNamespace(result_dir=lambda key: d)
        view = next(c for c in vars(RJ).values() if isinstance(c, type) and '_result' in vars(c))
        meta = cls.cached(me, 'k')
        assert meta and [f['camera'] for f in view._result(me, 'k', meta, 1.0, False)['frames']] == ['C1']
        os.remove(os.path.join(d, 'C1.jpg'))
        assert cls.cached(me, 'k') is None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_floor_lies_like_on_screen():
    """Браузер: u = x / тайл, v = (глубина − z) / тайл (`viewer3d/rooms.ts`); Blender: y = −z, узел Mapping даёт scale·p + location."""
    path = os.path.join(HERE, '..', 'cycles_probe', 'render_cycles.py')
    fn = next(n for n in ast.parse(open(path, encoding='utf-8').read()).body if isinstance(n, ast.FunctionDef) and n.name == 'floor_mapping')
    ns: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), path, 'exec'), ns)
    tile, depth = [170.0, 120.0], 567.0
    scale, loc = ns['floor_mapping'](tile, depth)
    for x_cm, z_cm in [(0, 0), (100, 50), (362, 567)]:
        u, v = scale[0] * x_cm / 100 + loc[0], scale[1] * -z_cm / 100 + loc[1]
        assert abs(u - x_cm / tile[0]) < 1e-9 and abs(v - (depth - z_cm) / tile[1]) < 1e-9, (x_cm, z_cm, u, v)


def test_order_floor_reaches_scene_builder():
    probe = os.path.join(HERE, '..', 'cycles_probe')
    assert 'floor: v.floor' in open(os.path.join(probe, 'demo_scene_dump.mjs'), encoding='utf-8').read()
    assert 'a.decor, a.floor,' in open(os.path.join(probe, 'demo_scene_entry.ts'), encoding='utf-8').read()


def test_other_floor_in_scene_stops_the_order():
    d = tempfile.mkdtemp(prefix='remlab-floor-')
    try:
        json.dump({'rooms': [{'floor': {'maps': {'color': '/flat3d/materials/finish-floor-v1.webp'}}}]}, open(os.path.join(d, 'scene-export.json'), 'w'))
        assert RE.floor_lost(d, {'baseColorUrl': '/flat3d/materials/scan-laminate-oak-light-v1.webp'})
        assert not RE.floor_lost(d, {'baseColorUrl': '/flat3d/materials/finish-floor-v1.webp'}) and not RE.floor_lost(d, None)
        lite = {'id': 'lite-floor', 'baseColorUrl': '/flat3d/materials/a-v1.webp', 'baseColorLiteUrl': '/flat3d/materials/finish-floor-v1.webp'}
        assert not RE.floor_lost(d, lite), 'лёгкая выгрузка: сравниваем с baseColorLiteUrl'
        for broken in ({}, {'rooms': []}, {'rooms': [{}]}):
            json.dump(broken, open(os.path.join(d, 'scene-export.json'), 'w'))
            assert RE.floor_lost(d, lite), broken
        try:
            os.makedirs(os.path.join(d, 'job', 'dump'))
            json.dump({}, open(os.path.join(d, 'job', 'dump', 'scene-export.json'), 'w'))
            RE.check_items_found(os.path.join(d, 'job'), lite)
        except RE.RenderError as e:
            assert e.code == 'floor_lost'
        else:
            raise AssertionError('выгрузка без пола прошла')
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
