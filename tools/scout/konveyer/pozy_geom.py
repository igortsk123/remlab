"""Геометрия поз для входа mv (T-20261212-pozy): чистые функции numpy + PIL, без torch/cv2/trimesh.

Перенос из `solve.py` (T-20261211-vhod, вне репозитория): камера на орбите вокруг вертикали, силуэт точек, IoU с маской фото,
сборка `transforms.json` + видов + zip для воркера mv. Соглашение мира: Z вверх, кадр 0 — камера на (0, -d, 0) смотрит на начало координат.
Всё, что зависит от пути/машины, — снаружи (`pozy.py`, правила `tools/scout/rules/pozy.json`).
"""
import hashlib
import io
import json
import math
import os
import zipfile

import numpy as np
from PIL import Image

S = np.diag([1.0, -1.0, -1.0])                                    # OpenCV (вниз, вперёд) ↔ Blender (вверх, назад)
B0 = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)         # кадр 0: az 0, el 0
SIDE = 192                                                        # холст сравнения силуэтов
FIT = 180                                                         # большая сторона предмета на холсте


def cam(az: float, el: float, tilt: float = 0.0) -> np.ndarray:
    """Базис камеры на орбите: столбцы — вправо, вверх, назад (Blender). tilt — наклон вертикали кадра (градусы)."""
    a, e = math.radians(az), math.radians(el)
    back = np.array([math.cos(e) * math.sin(a), -math.cos(e) * math.cos(a), math.sin(e)])
    right = np.cross([0, 0, 1], back)
    right /= np.linalg.norm(right)
    c, s_ = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    T = np.array([[1, 0, 0], [0, c, -s_], [0, s_, c]], float)
    return T @ np.stack([right, np.cross(back, right), back], 1)


def az_el(B: np.ndarray, tilt: float = 0.0) -> tuple:
    c, s_ = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    T = np.array([[1, 0, 0], [0, c, -s_], [0, s_, c]], float)
    back = (T.T @ B)[:, 2]
    return math.degrees(math.atan2(back[0], -back[1])), math.degrees(math.asin(max(-1.0, min(1.0, back[2]))))


def angle_between(A: np.ndarray, B: np.ndarray) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(A.T @ B) - 1) / 2))))


def rel_pose(R0: np.ndarray, Ri: np.ndarray) -> np.ndarray:
    """Базис камеры кадра i относительно кадра 0 по поворотам vggt (world→cam, OpenCV): B_i = B0·S·(Q0ᵀQ_i)·S, Q = Rᵀ."""
    Q0, Qi = np.asarray(R0, float).T, np.asarray(Ri, float).T
    return B0 @ S @ (Q0.T @ Qi) @ S


def d_from_fov(fov_deg: float) -> float:
    """Расстояние камеры до центра: предмет в рамке 0,55 радиуса при полном угле fov."""
    return 0.55 / math.tan(math.radians(fov_deg) / 2)


def normalize_cloud(X: np.ndarray) -> np.ndarray:
    """Точки в системе камеры 0 (OpenCV, как у vggt) → мир входа mv: центр ящика в нуле, большая сторона 0,95 (как `reference()` solve.py)."""
    X = np.asarray(X, np.float64)
    lo, hi = X.min(0), X.max(0)
    p = (X - (lo + hi) / 2) * (0.95 / max(float((hi - lo).max()), 1e-9))
    return (p @ (B0 @ S).T).astype(np.float32)


def project(pts: np.ndarray, B: np.ndarray, d: float):
    p = (pts - (B[:, 2] * d).astype(np.float32)) @ B.astype(np.float32)
    z = np.minimum(p[:, 2], -1e-6)
    return p[:, 0] / -z, p[:, 1] / -z, -z


def _morph(m: np.ndarray, op, pad: int) -> np.ndarray:
    p = np.pad(m, 1, constant_values=pad)
    h, w = m.shape
    out = m.copy()
    for dy in range(3):
        for dx in range(3):
            out = op(out, p[dy:dy + h, dx:dx + w])
    return out


def _close3(m: np.ndarray, raz: int = 1) -> np.ndarray:
    """Замыкание 3×3, raz раз (как `cv2.morphologyEx(CLOSE)` в solve.py при raz=1): дырки между точками закрываются."""
    a = m.astype(np.uint8)
    for _ in range(raz):
        a = _morph(a, np.maximum, 0)
    for _ in range(raz):
        a = _morph(a, np.minimum, 1)
    return a > 0


def silhouette(pts: np.ndarray, B: np.ndarray, d: float, zakr: int = 1) -> np.ndarray:
    x, y, _ = project(pts, B, d)
    x0, x1, y0, y1 = x.min(), x.max(), y.min(), y.max()
    s = FIT / max(float(x1 - x0), float(y1 - y0), 1e-9)
    w, h = (x1 - x0) * s, (y1 - y0) * s
    ix = ((x - x0) * s + (SIDE - w) / 2).astype(np.int32).clip(0, SIDE - 1)
    iy = ((y1 - y) * s + (SIDE - h) / 2).astype(np.int32).clip(0, SIDE - 1)
    m = np.zeros((SIDE, SIDE), np.uint8)
    m[iy, ix] = 1
    return _close3(m, zakr)


def norm_mask(m: np.ndarray) -> np.ndarray:
    """Маска → рамка по предмету → холст 192, большая сторона 180 (сравнение не зависит от кадрирования)."""
    ys, xs = np.nonzero(m)
    m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    s = FIT / max(m.shape)
    w, h = max(1, round(m.shape[1] * s)), max(1, round(m.shape[0] * s))
    r = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).resize((w, h), Image.BOX)) > 100
    c = np.zeros((SIDE, SIDE), bool)
    c[(SIDE - h) // 2:(SIDE - h) // 2 + h, (SIDE - w) // 2:(SIDE - w) // 2 + w] = r
    return c


def iou(a: np.ndarray, b: np.ndarray) -> float:
    return float((a & b).sum() / max(1, (a | b).sum()))


def photo(path: str) -> dict:
    """Кадр-вырезка RGBA → {'mask' (192), 'rect' (рамка предмета), 'rgba'}; пустая альфа → ValueError."""
    im = Image.open(path).convert('RGBA')
    a = np.asarray(im.getchannel('A')) > 127
    if not a.any():
        raise ValueError(f'пустая вырезка: {path}')
    ys, xs = np.nonzero(a)
    return {'mask': norm_mask(a), 'rect': (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1), 'rgba': im}


def c2w(B: np.ndarray, d: float) -> np.ndarray:
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = B, B[:, 2] * d
    return M


def sobrat_vhod(cut_png: bytes, order: list, poses: dict, fotos: dict, pts: np.ndarray, d: float, papka: str) -> tuple:
    """Вход mv: `cut_png` (вырезка главного кадра, байты) + приклеенный zip (`transforms.json` и виды) — как `build_mv`/`solve.py`.
    order — имена кадров (первый — главный), poses {имя: базис}, fotos {имя: photo()}, pts — облако в мире входа, papka — куда класть
    `set/view*.png` и `transforms.json`. Возвращает (байты файла входа, meta transforms)."""
    xy = {n: project(pts, poses[n], d)[:2] for n in order}
    half = max(max(float(np.abs(x).max()), float(np.abs(y).max())) for x, y in xy.values())
    tanh = max(0.55 / d, 1.03 * half)
    f = 512 / tanh
    os.makedirs(papka, exist_ok=True)
    F = np.array([[1, 0, 0, 0], [0, 0, -1, -d], [0, 1, 0, 0], [0, 0, 0, 1]], float)
    frames, zbuf = [], io.BytesIO()
    for i, n in enumerate(order):
        x, y = xy[n]
        rx0, rx1, ry0, ry1 = 512 + f * x.min(), 512 + f * x.max(), 512 - f * y.max(), 512 - f * y.min()
        im = fotos[n]['rgba']
        px0, py0, px1, py1 = fotos[n]['rect']
        s = ((rx1 - rx0) + (ry1 - ry0)) / ((px1 - px0) + (py1 - py0))
        r = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        canvas = Image.new('RGBA', (1024, 1024), (0, 0, 0, 0))
        canvas.paste(r, (round((rx0 + rx1) / 2 - (px0 + px1) / 2 * s), round((ry0 + ry1) / 2 - (py0 + py1) / 2 * s)))
        fn = f'view{i:02d}_{n}'
        canvas.save(os.path.join(papka, fn))
        M = F if i == 0 else F @ np.linalg.inv(c2w(poses[order[0]], d)) @ c2w(poses[n], d)
        frames.append({'file_path': fn, 'name': os.path.splitext(n)[0], 'transform_matrix': M.tolist()})
    meta = {'camera_angle_x': 2 * math.atan(tanh), 'mesh_scale': 1.0, 'frames': frames}
    with open(os.path.join(papka, 'transforms.json'), 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=1)
    with zipfile.ZipFile(zbuf, 'w', zipfile.ZIP_STORED) as z:
        z.write(os.path.join(papka, 'transforms.json'), 'transforms.json')
        for fr in frames:
            z.write(os.path.join(papka, fr['file_path']), fr['file_path'])
    return cut_png + zbuf.getvalue(), meta


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
