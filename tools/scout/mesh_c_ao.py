#!/usr/bin/env python3
"""Конвейер С, этап 6 «Тень в стыках» (план mesh-variant-c-pixal3d-01.md § Ш6; диван №2, T-20261209-02 п.1).

Причина чёрных швов — запечённая окклюзия (AO, R-канал карты ORM) оригинала Pixal3D: у дивана 6 % покрытых текселей темнее 0,5,
у подушек/кроватей — 20–24 %. Рябь и нормали ни при чём (снимали по очереди — шов остаётся, пока есть AO).
Правило (общее, без чисел под товар): сила окклюзии = (1 − F) / (1 − p1), не больше 1, где p1 — 1-й процентиль AO по покрытым
текселям САМОЙ модели, F = 0,6 — одна общая константа «самое тёмное, что допустимо». Меняется только occlusionTexture.strength
в JSON лёгкой копии (карта и геометрия те же); применять ко ВСЕМ вариантам модели (рябь, библиотека, части).
Нет карты окклюзии — модель не трогаем (статус «без AO»).

  mesh_c_ao.py <полная.glb> <лёгкая.glb> <выход.glb> [--F 0.6] [--p1 X]   # p1 считается по полной (несжатой); --p1 — переиспользовать
  mesh_c_ao.py --selftest
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_c_glb as G  # noqa: E402

F_AO = 0.6


def strength_for(p1, F=F_AO):
    """Сила окклюзии по замеру: самые тёмные 1 % не чернее F; светлые модели (p1 ≥ F) не трогаем."""
    return 1.0 if p1 >= F else min(1.0, (1.0 - F) / (1.0 - p1))


def ao_p1(full_path):
    """-> {индекс материала: p1} по полной модели; материалов с occlusionTexture нет — {}."""
    from PIL import Image, ImageDraw
    j, rest = G.read_glb(full_path)
    bin_ = G.bin_chunk(rest)
    res, cache = {}, {}
    for mi, m in enumerate(j.get('materials', [])):
        occ = m.get('occlusionTexture')
        if not occ:
            continue
        key = (occ['index'], occ.get('texCoord', 0))
        if key not in cache:
            a = np.asarray(G.image(j, bin_, occ['index']).convert('RGB'))[..., 0] / 255.0
            S = a.shape[0]
            cov = Image.new('L', (a.shape[1], S), 0)
            d = ImageDraw.Draw(cov)
            for mesh in j['meshes']:
                for pr in mesh['primitives']:
                    if pr.get('material') != mi or 'indices' not in pr:
                        continue
                    uv = G.accessor(j, bin_, pr['attributes']['TEXCOORD_%d' % key[1]]).copy()
                    uv[:, 1] = 1 - uv[:, 1]
                    uv *= (a.shape[1], S)
                    for t in G.accessor(j, bin_, pr['indices']).astype(np.int64).reshape(-1, 3):
                        d.polygon([tuple(uv[i]) for i in t], fill=255)
            px = a[np.asarray(cov) > 0]
            cache[key] = float(np.percentile(px, 1)) if px.size else None
        if cache[key] is not None:
            res[mi] = cache[key]
    return res


def apply(full_path, light_path, dst, F=F_AO, p1=None):
    """Пишет dst = лёгкая копия с силой окклюзии по правилу. -> {'status','p1','strength'}."""
    p1s = ({0: p1} if p1 is not None else ao_p1(full_path))
    j, rest = G.read_glb(light_path)
    out = {}
    for mi, m in enumerate(j.get('materials', [])):
        if not m.get('occlusionTexture'):
            continue
        v = p1 if p1 is not None else p1s.get(mi)
        if v is None:
            continue
        s = strength_for(v, F)
        m['occlusionTexture']['strength'] = round(s, 3)
        out[mi] = (v, s)
    if not out:
        return {'status': 'без AO: модель не тронута', 'p1': None, 'strength': None}
    G.write_glb(dst, j, rest)
    v, s = out[min(out)]
    return {'status': 'ослаблено' if s < 1 else 'AO мягкая: без изменений', 'p1': round(v, 3), 'strength': round(s, 3)}


# ---------- selftest ----------
def _synthetic(path, ao_values, with_ao=True):
    """Квадрат (2 треугольника) на всю UV; AO: левая половина = ao_values[0], правая = ao_values[1]; материал с occlusionTexture."""
    import io
    import json
    import struct
    from PIL import Image
    S = 64
    a = np.zeros((S, S, 3), np.uint8)
    a[:, :S // 2] = int(ao_values[0] * 255)
    a[:, S // 2:] = int(ao_values[1] * 255)
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, 'PNG')
    png = buf.getvalue()
    pos = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], np.float32)
    uv = np.array([[0, 1], [1, 1], [1, 0], [0, 0]], np.float32)
    idx = np.array([0, 1, 2, 0, 2, 3], np.uint16)
    parts = [pos.tobytes(), uv.tobytes(), idx.tobytes() + b'\0\0', png]
    offs, o = [], 0
    for p in parts:
        offs.append(o)
        o += len(p) + (-len(p)) % 4
    blob = b''.join(p + b'\0' * ((-len(p)) % 4) for p in parts)
    j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'indices': 2, 'material': 0}]}],
         'materials': [{'pbrMetallicRoughness': {}, **({'occlusionTexture': {'index': 0}} if with_ao else {})}],
         'textures': [{'source': 0}], 'images': [{'bufferView': 3, 'mimeType': 'image/png'}],
         'buffers': [{'byteLength': len(blob)}],
         'bufferViews': [{'buffer': 0, 'byteOffset': offs[0], 'byteLength': len(parts[0])}, {'buffer': 0, 'byteOffset': offs[1], 'byteLength': len(parts[1])},
                         {'buffer': 0, 'byteOffset': offs[2], 'byteLength': 12}, {'buffer': 0, 'byteOffset': offs[3], 'byteLength': len(png)}],
         'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 4, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]},
                       {'bufferView': 1, 'componentType': 5126, 'count': 4, 'type': 'VEC2'},
                       {'bufferView': 2, 'componentType': 5123, 'count': 6, 'type': 'SCALAR'}]}
    G.write_glb(path, j, struct.pack('<I', len(blob)) + b'BIN\0' + blob)


def selftest():
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('mesh_c_ao-selftest')
    import tempfile
    ok = []

    def check(name, cond):
        ok.append(bool(cond))
        print(('ok   ' if cond else 'FAIL ') + name)

    check('p1=0 → сила 0.4 (F 0.6)', abs(strength_for(0.0) - 0.4) < 1e-9)
    check('p1=0.09 → сила 0.4396', abs(strength_for(0.09) - 0.4 / 0.91) < 1e-9)
    check('светлая модель (p1 ≥ F) не трогается', strength_for(0.8) == 1.0)
    check('сила не больше 1 и не меньше 0', all(0 <= strength_for(p) <= 1 for p in np.linspace(0, 1, 21)))
    with tempfile.TemporaryDirectory() as td:
        full, out = os.path.join(td, 'full.glb'), os.path.join(td, 'out.glb')
        _synthetic(full, (0.1, 1.0))
        r = apply(full, full, out)
        check('синтетика (AO 0.1 | 1.0): p1 ≈ 0.1, сила ≈ 0.444', r['p1'] is not None and abs(r['p1'] - 0.1) < 0.02 and abs(r['strength'] - 0.444) < 0.03)
        j, rest0 = G.read_glb(out)
        _, rest1 = G.read_glb(full)
        check('в выходе strength записан, бинарная часть байт в байт', j['materials'][0]['occlusionTexture']['strength'] < 1 and rest0 == rest1)
        _synthetic(full, (0.9, 1.0))
        r = apply(full, full, out)
        check('мягкая AO (0.9 | 1.0): сила 1, без изменений', r['strength'] == 1.0 and 'без изменений' in r['status'])
        _synthetic(full, (0.1, 1.0), with_ao=False)
        r = apply(full, full, out)
        check('нет карты окклюзии — модель не тронута', r['p1'] is None and 'без AO' in r['status'])
    print('ИТОГ', sum(ok), 'из', len(ok))
    return all(ok)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='*')
    ap.add_argument('--F', type=float, default=F_AO)
    ap.add_argument('--p1', type=float)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest() else 1)
    if len(a.paths) != 3:
        ap.error('нужны: полная.glb лёгкая.glb выход.glb')
    res = apply(a.paths[0], a.paths[1], a.paths[2], a.F, a.p1)
    print(os.path.basename(a.paths[2]), res)
