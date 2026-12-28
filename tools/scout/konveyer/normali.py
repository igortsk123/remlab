"""Сглаженные нормали вершин с порогом излома — для GLB без NORMAL (сетка TRELLIS их не несёт). Шаг upak зовёт это до сжатия, если в графе
`dop.upak_normali_izlom` (градусы). Без нормалей вьюер красит каждую грань плоско: на упрощённой сетке видны «царапины» и «подтёки» вдоль
подлокотников и швов (r13, Z116-n8, 27.12: Кенсол 952051 и пятёрка — резкость кадра 0,52–0,86 → 1,00–1,05 с нормалями; способ — его `normali.py`).

Нормаль вершины = сумма (площадь × нормаль грани) по граням, сходящимся в этой точке (вершины, совпавшие по месту, склеены — швы развёртки
сглаживание не рвут), но только граней, чья нормаль не дальше `izlom` градусов от нормали граней самой вершины: рёбра корпуса остаются острыми.
Геометрия, UV и картинки не меняются; примитив, где NORMAL уже есть, не трогается. Файл, который так не прочесть (сжатый meshopt, Draco,
вершины с шагом, без индексов), отдаётся как был, с причиной — молча «добавлено» не пишется."""
from __future__ import annotations

import json
import struct

import numpy as np

GLB_MAGIC, CH_JSON, CH_BIN = 0x46546C67, 0x4E4F534A, 0x004E4942
NE_CHITAEM = ('EXT_meshopt_compression', 'KHR_draco_mesh_compression', 'KHR_mesh_quantization')


def razobrat(b: bytes) -> tuple[dict, bytes]:
    if len(b) < 20 or struct.unpack_from('<I', b, 0)[0] != GLB_MAGIC:
        raise ValueError('не GLB')
    jl, jt = struct.unpack_from('<II', b, 12)
    if jt != CH_JSON:
        raise ValueError('нет JSON-чанка')
    js = json.loads(b[20:20 + jl])
    o = 20 + jl
    binb = b''
    if o + 8 <= len(b):
        bl, bt = struct.unpack_from('<II', b, o)
        if bt == CH_BIN:
            binb = b[o + 8:o + 8 + bl]
    return js, binb


def sobrat(js: dict, binb: bytes) -> bytes:
    j = json.dumps(js, separators=(',', ':'), ensure_ascii=False).encode()
    j += b' ' * (-len(j) % 4)
    binb += b'\0' * (-len(binb) % 4)
    total = 12 + 8 + len(j) + 8 + len(binb)
    return struct.pack('<III', GLB_MAGIC, 2, total) + struct.pack('<II', len(j), CH_JSON) + j + struct.pack('<II', len(binb), CH_BIN) + binb


def _accessor(js: dict, binb: bytes, i: int) -> np.ndarray:
    a = js['accessors'][i]
    bv = js['bufferViews'][a['bufferView']]
    dt = {5126: '<f4', 5125: '<u4', 5123: '<u2', 5121: 'u1'}[a['componentType']]
    n = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}[a['type']]
    if bv.get('byteStride') and bv['byteStride'] != np.dtype(dt).itemsize * n:
        raise ValueError('вершины с шагом (byteStride)')
    o = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    return np.frombuffer(binb, dtype=dt, count=a['count'] * n, offset=o).reshape(-1, n)


def normali(V: np.ndarray, F: np.ndarray, izlom: float) -> np.ndarray:
    """V (n×3), F (m×3) → нормали вершин (n×3, float32), сглаженные по месту, кроме граней за изломом."""
    V = V.astype(np.float64)
    nv = len(V)
    tri = V[F]
    fa = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])          # нормаль × 2·площадь
    fn = fa / np.maximum(np.linalg.norm(fa, axis=1), 1e-30)[:, None]
    diag = float(np.linalg.norm(V.max(0) - V.min(0))) or 1.0
    _u, grp = np.unique(np.round(V / (diag * 1e-6)).astype(np.int64), axis=0, return_inverse=True)
    grp = grp.reshape(-1)
    ng = int(grp.max()) + 1
    ref = np.zeros((nv, 3))                                     # своя нормаль копии вершины: её грани
    for k in range(3):
        np.add.at(ref, F[:, k], fa)
    ref /= np.maximum(np.linalg.norm(ref, axis=1), 1e-30)[:, None]
    cg = grp[F].reshape(-1)                                     # грани по месту (группе вершин): CSR
    cf = np.repeat(np.arange(len(F)), 3)
    order = np.argsort(cg, kind='stable')
    cg_s, cf_s = cg[order], cf[order]
    start = np.searchsorted(cg_s, np.arange(ng))
    c = np.bincount(cg_s, minlength=ng)[grp]                    # сколько граней у места каждой вершины
    vi = np.repeat(np.arange(nv), c)
    base = np.repeat(start[grp] - np.concatenate([[0], np.cumsum(c)[:-1]]), c)
    h = cf_s[np.arange(len(vi)) + base]
    ok = (fn[h] * ref[vi]).sum(1) >= np.cos(np.radians(izlom))
    out = np.zeros((nv, 3))
    for k in range(3):
        out[:, k] = np.bincount(vi[ok], weights=fa[h[ok], k], minlength=nv)
    bad = np.linalg.norm(out, axis=1) < 1e-20
    out[bad] = ref[bad]
    out /= np.maximum(np.linalg.norm(out, axis=1), 1e-30)[:, None]
    return out.astype(np.float32)


def dobavit(b: bytes, izlom: float) -> tuple[bytes, dict]:
    """GLB (байты) → (GLB с NORMAL у каждого треугольного примитива без них, {'dobavleno', 'uzhe_bylo', 'izlom_grad', 'prichina'})."""
    info = {'dobavleno': 0, 'uzhe_bylo': 0, 'izlom_grad': float(izlom), 'prichina': ''}
    try:
        js, binb = razobrat(b)
    except (ValueError, struct.error) as e:
        info['prichina'] = f'не прочитан: {e}'
        return b, info
    if ext := [x for x in js.get('extensionsUsed') or [] if x in NE_CHITAEM]:
        info['prichina'] = f'сжатый файл ({", ".join(ext)}) — нормали не добавлялись'
        return b, info
    binb = bytearray(binb + b'\0' * (-len(binb) % 4))
    try:
        for m in js.get('meshes') or []:
            for pr in m.get('primitives') or []:
                at = pr.get('attributes') or {}
                if 'NORMAL' in at:
                    info['uzhe_bylo'] += 1
                    continue
                if pr.get('mode', 4) != 4 or 'indices' not in pr or 'POSITION' not in at:
                    continue
                V = _accessor(js, bytes(binb), at['POSITION'])
                F = _accessor(js, bytes(binb), pr['indices']).reshape(-1, 3).astype(np.int64)
                nb = normali(V, F, izlom).tobytes()
                js['bufferViews'].append({'buffer': 0, 'byteOffset': len(binb), 'byteLength': len(nb), 'target': 34962})
                js['accessors'].append({'bufferView': len(js['bufferViews']) - 1, 'componentType': 5126, 'count': len(V), 'type': 'VEC3'})
                at['NORMAL'] = len(js['accessors']) - 1
                binb += nb
                info['dobavleno'] += 1
    except (KeyError, ValueError, IndexError) as e:
        return b, {**info, 'dobavleno': 0, 'prichina': f'не прочитан: {type(e).__name__}: {e}'}
    if not info['dobavleno']:
        return b, info
    js['buffers'][0]['byteLength'] = len(binb)
    return sobrat(js, bytes(binb)), info
