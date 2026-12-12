"""Модель на странице стоит на полу (владелец TG 5453): низ — на y=0, центр — по x/z; наклонённая сама по себе модель — брак формы, её не поворачиваем, а подписываем.

`postavit(копия)` меняет только заголовок GLB копии для страницы (корневой узел со сдвигом), исходники не трогаются, геометрия не переписывается.
`naklon(glb)` — на сколько градусов наклонена грань, на которую модель встала бы: нижняя грань выпуклой оболочки под серединой модели.
"""
from __future__ import annotations

import json
import math
import os
import struct

import numpy as np

UZEL = 'na-polu'
POROG = 3.0                                                                          # градусы: больше — «низ не выровнен»
_TIP = {5120: ('i1', 127.0), 5121: ('u1', 255.0), 5122: ('<i2', 32767.0), 5123: ('<u2', 65535.0), 5125: ('<u4', 4294967295.0), 5126: ('<f4', 1.0)}

MYAGKIE = ('подушка', 'плед', 'штор')                                                # мягкий текстиль: низ круглый по природе, это не наклон


def myagkij(imya: str) -> bool:
    return (imya or '').strip().lower().startswith(MYAGKIE)


def _chitat(put: str) -> tuple[dict, bytes]:
    with open(put, 'rb') as f:
        b = f.read()
    if b[:4] != b'glTF' or b[16:20] != b'JSON':
        raise ValueError('не GLB')
    n = struct.unpack('<I', b[12:16])[0]
    return json.loads(b[20:20 + n]), b[20 + n:]


def _matrica(uzel: dict) -> np.ndarray:
    if 'matrix' in uzel:
        return np.array(uzel['matrix'], float).reshape(4, 4).T
    x, y, z, w = uzel.get('rotation', (0, 0, 0, 1))
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * np.array(uzel.get('scale', (1, 1, 1)), float)
    m[:3, 3] = uzel.get('translation', (0, 0, 0))
    return m


def _korni(j: dict) -> list:
    return j['scenes'][j.get('scene', 0)]['nodes']


def _primitivy(j: dict):
    """(номер POSITION-аксессора, матрица в мир) по всем узлам сцены."""
    stek = [(i, np.eye(4)) for i in _korni(j)]
    while stek:
        i, roditel = stek.pop()
        uzel = j['nodes'][i]
        m = roditel @ _matrica(uzel)
        stek += [(c, m) for c in uzel.get('children', [])]
        if 'mesh' in uzel:
            for pr in j['meshes'][uzel['mesh']]['primitives']:
                yield pr['attributes']['POSITION'], m


def granicy(j: dict) -> tuple[np.ndarray, np.ndarray]:
    """Габарит сцены по min/max аксессоров (годится и для сжатых копий)."""
    tochki = []
    for a, m in _primitivy(j):
        acc = j['accessors'][a]
        k = _TIP[acc['componentType']][1] if acc.get('normalized') else 1.0
        lo, hi = np.array(acc['min'], float) / k, np.array(acc['max'], float) / k
        ugly = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        tochki.append((ugly @ m.T)[:, :3])
    vse = np.vstack(tochki)
    return vse.min(0), vse.max(0)


def postavit(put: str) -> bool:
    """Дно — на y=0, середина — в x=z=0. Уже поставлена или не читается — False."""
    try:
        j, hvost = _chitat(put)
        korni = _korni(j)
        if any(j['nodes'][i].get('name') == UZEL for i in korni):
            return False
        lo, hi = granicy(j)
    except (OSError, ValueError, KeyError, IndexError):
        return False
    sdvig = [float(-(lo[0] + hi[0]) / 2), float(-lo[1]), float(-(lo[2] + hi[2]) / 2)]
    j['nodes'].append({'name': UZEL, 'translation': sdvig, 'children': list(korni)})
    j['scenes'][j.get('scene', 0)]['nodes'] = [len(j['nodes']) - 1]
    js = json.dumps(j, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    with open(put + '.tmp', 'wb') as f:
        f.write(struct.pack('<4sII', b'glTF', 2, 20 + len(js) + len(hvost)) + struct.pack('<I4s', len(js), b'JSON') + js + hvost)
    os.replace(put + '.tmp', put)
    return True


def _vershiny(j: dict, hvost: bytes) -> np.ndarray | None:
    """Вершины в мире; сжатая геометрия (meshopt/draco) — None."""
    if {'KHR_draco_mesh_compression', 'EXT_meshopt_compression'} & set(j.get('extensionsUsed') or []):
        return None
    dannye, out = hvost[8:], []
    for a, m in _primitivy(j):
        acc = j['accessors'][a]
        bv = j['bufferViews'][acc['bufferView']]
        tip, k = _TIP[acc['componentType']]
        razmer = np.dtype(tip).itemsize
        shag = bv.get('byteStride') or 3 * razmer
        nachalo = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        syrye = np.frombuffer(dannye, np.uint8, (acc['count'] - 1) * shag + 3 * razmer, nachalo)
        idx = np.arange(acc['count'])[:, None] * shag + np.arange(3 * razmer)[None, :]
        v = syrye[idx].copy().view(tip).reshape(-1, 3).astype(float)
        if acc.get('normalized'):
            v /= k
        out.append(v @ m[:3, :3].T + m[:3, 3])
    return np.vstack(out) if out else None


def naklon(put: str) -> float | None:
    """Градусы наклона опорной грани; None — определить нечем (сжато, не читается, опоры под серединой нет)."""
    from scipy.spatial import ConvexHull

    try:
        v = _vershiny(*_chitat(put))
        if v is None or len(v) < 4:
            return None
        nizhnie = v
        obolochka = ConvexHull(nizhnie)
    except Exception:  # noqa: BLE001  плоская или битая сетка — не определить
        return None
    p = np.array([v[:, 0].mean(), v[:, 2].mean()])
    luchshee = None
    for simp, ur in zip(obolochka.simplices, obolochka.equations):
        if ur[1] > -0.9:
            continue
        a, b, c = nizhnie[simp][:, [0, 2]]
        d = [(q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]) for q, r in ((a, b), (b, c), (c, a))]
        if all(x >= -1e-12 for x in d) or all(x <= 1e-12 for x in d):
            ugol = math.degrees(math.acos(min(1.0, -ur[1])))
            luchshee = ugol if luchshee is None else min(luchshee, ugol)
    return luchshee
