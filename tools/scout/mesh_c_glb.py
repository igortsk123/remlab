#!/usr/bin/env python3
"""Общий разбор GLB для правил конвейера С (этапы 6–7, план mesh-variant-c-pixal3d-01.md § Ш6): читает и пишет JSON-часть GLB,
не трогая бинарную; читает несжатые акцессоры (полная модель); габарит модели в мировой рамке по самим вершинам POSITION
(`granicy_vershin`), а где вершины не прочитать (сжатие meshopt/draco) — по заявленным min/max акцессоров (`extent`)."""
import io
import json
import struct

import numpy as np

_DT = {5120: 'i1', 5121: 'u1', 5122: 'i2', 5123: 'u2', 5125: 'u4', 5126: 'f4'}
_NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}
_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}


def read_glb(path):
    """-> (json, rest): rest = всё после JSON-куска (бинарный кусок с заголовком), байт в байт."""
    b = open(path, 'rb').read()
    if b[:4] != b'glTF':
        raise ValueError('не GLB: ' + path)
    n = struct.unpack('<I', b[12:16])[0]
    return json.loads(b[20:20 + n]), b[20 + n:]


def write_glb(path, j, rest):
    js = json.dumps(j, separators=(',', ':')).encode()
    js += b' ' * ((4 - len(js) % 4) % 4)
    open(path, 'wb').write(b'glTF' + struct.pack('<III', 2, 12 + 8 + len(js) + len(rest), len(js)) + b'JSON' + js + rest)


def bin_chunk(rest):
    return rest[8:8 + struct.unpack('<I', rest[:4])[0]]


def accessor(j, bin_, idx):
    """Несжатый акцессор -> numpy (нормированные целые — во float 0..1). Сжатый meshopt — ValueError."""
    a = j['accessors'][idx]
    bv = j['bufferViews'][a['bufferView']]
    if 'EXT_meshopt_compression' in bv.get('extensions', {}):
        raise ValueError('акцессор сжат meshopt — читать полную модель')
    dt, nc = np.dtype(_DT[a['componentType']]), _NC[a['type']]
    off, stride = bv.get('byteOffset', 0) + a.get('byteOffset', 0), bv.get('byteStride') or dt.itemsize * nc
    raw = np.frombuffer(bin_, dtype=np.uint8, count=stride * (a['count'] - 1) + dt.itemsize * nc, offset=off)
    out = np.lib.stride_tricks.as_strided(raw, shape=(a['count'], dt.itemsize * nc), strides=(stride, 1)).copy().view(dt).reshape(a['count'], nc)
    out = out.astype(np.float64) if not a.get('normalized') else out.astype(np.float64) / _NORM[a['componentType']]
    return out[:, 0] if nc == 1 else out


def image(j, bin_, tex_idx):
    from PIL import Image
    im = j['images'][j['textures'][tex_idx]['source']]
    bv = j['bufferViews'][im['bufferView']]
    o = bv.get('byteOffset', 0)
    return Image.open(io.BytesIO(bin_[o:o + bv['byteLength']]))


def _local(nd):
    if 'matrix' in nd:
        return np.array(nd['matrix'], float).reshape(4, 4).T
    x, y, z, w = nd.get('rotation', [0, 0, 0, 1])
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * np.array(nd.get('scale', [1, 1, 1]), float)
    M[:3, 3] = nd.get('translation', [0, 0, 0])
    return M


def granicy_vershin(j, bin_):
    """Габарит сцены по САМИМ вершинам POSITION в мировой рамке (матрицы узлов, квантование): (lo, hi) или None — вершины не прочитать
    (сжатие meshopt/draco, нет буфера, битый акцессор). Заявленные min/max акцессора после правки геометрии (чистка осколков, обрезка) бывают
    устаревшими: Неста №6, 28.12 — 34,3 см вместо реальных 23,5, и k по нему вышел неверным; размер и k считаем по вершинам."""
    lo = hi = None

    def walk(i, P):
        nonlocal lo, hi
        nd = j['nodes'][i]
        M = P @ _local(nd)
        if 'mesh' in nd:
            for pr in j['meshes'][nd['mesh']]['primitives']:
                if 'KHR_draco_mesh_compression' in (pr.get('extensions') or {}):
                    raise ValueError('draco')
                v = accessor(j, bin_, pr['attributes']['POSITION'])
                if v.ndim != 2 or v.shape[1] < 3:
                    raise ValueError('POSITION не VEC3')
                if not len(v):
                    continue
                w = v[:, :3] @ M[:3, :3].T + M[:3, 3]
                a, b = w.min(0), w.max(0)
                lo = a if lo is None else np.minimum(lo, a)
                hi = b if hi is None else np.maximum(hi, b)
        for c in nd.get('children', []):
            walk(c, M)

    try:
        for r in j['scenes'][j.get('scene', 0)]['nodes']:
            walk(r, np.eye(4))
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):                                   # RecursionError — цикл узлов
        return None
    if lo is None or not (np.isfinite(lo).all() and np.isfinite(hi).all()):
        return None
    return lo, hi


def extent(j, bin_=None):
    """Габарит (X, Y, Z) всей сцены в мировой рамке, единицы модели. Есть `bin_` и вершины читаются — по вершинам; иначе по заявленным min/max
    POSITION с учётом квантования и узлов (у сжатой копии они задаются самим файлом)."""
    if bin_ is not None:
        g = granicy_vershin(j, bin_)
        if g is not None:
            return tuple(float(v) for v in g[1] - g[0])
    pts = []

    def walk(i, P):
        nd = j['nodes'][i]
        M = P @ _local(nd)
        if 'mesh' in nd:
            for pr in j['meshes'][nd['mesh']]['primitives']:
                a = j['accessors'][pr['attributes']['POSITION']]
                lo, hi = np.array(a['min'], float), np.array(a['max'], float)
                if a.get('normalized'):
                    lo, hi = lo / _NORM[a['componentType']], hi / _NORM[a['componentType']]
                for c in range(8):
                    pts.append((M @ np.array([hi[0] if c & 1 else lo[0], hi[1] if c & 2 else lo[1], hi[2] if c & 4 else lo[2], 1.0]))[:3])
        for c in nd.get('children', []):
            walk(c, M)

    for r in j['scenes'][j.get('scene', 0)]['nodes']:
        walk(r, np.eye(4))
    if not pts:
        raise ValueError('в сцене нет мешей')
    pts = np.array(pts)
    return tuple(float(v) for v in pts.max(0) - pts.min(0))
