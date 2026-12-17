"""T-20261124-18: мерка наклона вертикалей фото (pose_fit.vertical_axis) и неизменность проекции (режим подгонки оси убран 17.12.2026). Без тяжёлого: python tools/scout/salad/trellis/tests_pose_vertical.py"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..')))
import pose_fit as PF  # noqa: E402

CAM = {'az': 154.3, 'el': 3.6, 'd': 2.3, 'f': 1.97, 'cx': 0.512, 'cy': 0.487}
RNG = np.random.default_rng(7)
PTS = RNG.uniform(-0.5, 0.5, (400, 3))


def _old_project(P, cam):
    a, e = np.radians(cam['az']), np.radians(cam['el'])
    C = cam['d'] * np.array([np.sin(a) * np.cos(e), np.sin(e), np.cos(a) * np.cos(e)])
    fwd = -C / cam['d']
    right = np.array([np.cos(a), 0.0, -np.sin(a)])
    up = np.cross(right, fwd)
    rel = P - C
    Z = rel @ fwd
    return cam['cx'] + cam['f'] * (rel @ right) / Z, cam['cy'] - cam['f'] * (rel @ up) / Z, Z


def test_project_is_look_at_center():
    x, y, Z = PF.project(PTS, CAM)
    xo, yo, Zo = _old_project(PTS, CAM)
    assert np.array_equal(x, xo) and np.array_equal(y, yo) and np.array_equal(Z, Zo), 'проекция — взгляд в центр предмета, побитово'
    assert not hasattr(PF, 'cam_tilt') and 'vk' not in PF._cam(PF._vec(CAM)), 'режим наклона оси убран'


def _photo(kappa, nlines=9, lines=True):
    import cv2
    H, W = 800, 600
    img = np.full((H, W, 4), 0, np.uint8)
    img[100:700, 150:450, :3] = 200
    img[100:700, 150:450, 3] = 255
    cv = PF.photo_canvas(img[..., 3] > 127)
    if lines:
        for xp in np.linspace(180, 420, nlines):
            xf = (xp - cv['x0']) / cv['side']
            t = kappa * (0.5 - xf)                                                  # tilt(x) = −κ·(x − 0,5): b = −κ
            dx, dy = np.sin(t) * 220, np.cos(t) * 220
            cv2.line(img, (int(round(xp - dx)), int(round(400 - dy))), (int(round(xp + dx)), int(round(400 + dy))), (40, 40, 40, 255), 3, cv2.LINE_AA)
    return img, cv


def test_vertical_axis_parallel():
    img, cv = _photo(0.0)
    r = PF.vertical_axis(img, img[..., 3] > 127, cv)
    assert r['measured'] and abs(r['kappa']) < 0.004, r


def test_vertical_axis_converging():
    for k in (0.03, -0.03):
        img, cv = _photo(k)
        r = PF.vertical_axis(img, img[..., 3] > 127, cv)
        assert r['measured'] and abs(r['kappa'] - k) < 0.25 * abs(k) + 0.004, (k, r)


def test_vertical_axis_parallel_flag():
    img, cv = _photo(0.0)
    r = PF.vertical_axis(img, img[..., 3] > 127, cv)
    assert r['parallel'] and abs(r['conv_deg']) <= 0.3, r
    img, cv = _photo(0.03)
    r = PF.vertical_axis(img, img[..., 3] > 127, cv)
    assert not r['parallel'] and abs(r['conv_deg']) > 0.3, r


def test_vertical_axis_no_lines_not_measured():
    img, cv = _photo(0.0, lines=False)
    r = PF.vertical_axis(img, img[..., 3] > 127, cv)
    assert not r['measured'] and r['kappa'] is None and r['reason'], r


if __name__ == '__main__':
    for n, f in sorted(globals().items()):
        if n.startswith('test_') and callable(f):
            f()
            print('ok', n)
    print('все проверки пройдены')
