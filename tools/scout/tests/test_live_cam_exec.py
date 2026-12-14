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
import jobs_proto as JP        # noqa: E402
import render_exec as RE       # noqa: E402
import render_jobs as RJ       # noqa: E402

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


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
