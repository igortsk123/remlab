"""Замена текстуры AVIF внутри GLB (геометрия и прочие байты — как были; смещения meshopt пересчитываются). Общий модуль: n60_glb_perepak_avif.py и n60_inplace.py.
Раскладка: изображение — bufferView 0 в buffer 0 (в начале), прочие данные после него."""
import io
import json
import struct

import numpy as np
from PIL import Image


def _cep_uzlov(meta):
    """Масштаб и сдвиг по цепочке узлов сцены от корня до узла с mesh (в порядке от корня). Поворот и matrix — ошибка (молча не читаем)."""
    nodes = meta['nodes']
    roots = (meta.get('scenes') or [{'nodes': [0]}])[0].get('nodes', [0])

    def _hod(i, put):
        put = put + [i]
        if 'mesh' in nodes[i]:
            return put
        for c in nodes[i].get('children', []):
            r = _hod(c, put)
            if r:
                return r
        return None
    for r0 in roots:
        put = _hod(r0, [])
        if put:
            break
    else:
        raise ValueError('в сцене нет узла с mesh')
    s, t = np.ones(3), np.zeros(3)
    for i in put:
        nd = nodes[i]
        if 'matrix' in nd or any(abs(float(v) - e) > 1e-9 for v, e in zip(nd.get('rotation', [0, 0, 0, 1]), [0, 0, 0, 1])):
            raise ValueError('узел %d: поворот/matrix — не поддержано' % i)
        ns, nt = np.array(nd.get('scale', [1, 1, 1]), dtype=np.float64), np.array(nd.get('translation', [0, 0, 0]), dtype=np.float64)
        t = t + s * nt          # узел-потомок: сначала его масштаб/сдвиг, затем родителя
        s = s * ns
    return s, t


def chitat_geometriyu(D, meta):
    """Геометрия страницы из папки декода (pos.bin/uv.bin/idx.bin + meta.json): (P в метрах, UV 0..1 без KHR-преобразования, F).
    Позиции: uint16 (5123, квантованные n60) — как раньше, по nodes[0].scale/translation; float32 (5126, GLB после gltfpack -noq) — как есть + масштаб/сдвиг узлов
    сцены. Любой другой тип — ValueError (раньше float32 читался как uint16 и давал KeyError либо молча мусор)."""
    ct = meta['pos']['componentType']
    if ct == 5123:
        nd = meta['nodes'][0]
        P = np.fromfile(D + '/pos.bin', np.uint16).reshape(-1, 3).astype(np.float64) * np.array(nd['scale']) + np.array(nd['translation'])
    elif ct == 5126:
        s, t = _cep_uzlov(meta)
        P = np.fromfile(D + '/pos.bin', np.float32).reshape(-1, 3).astype(np.float64) * s + t
    else:
        raise ValueError('POSITION componentType %s не поддержан (нужен 5123 или 5126)' % ct)
    if len(P) != meta['pos']['count']:
        raise ValueError('pos.bin: %d вершин, в meta %d' % (len(P), meta['pos']['count']))
    cu = meta['uv']['componentType']
    if cu == 5123:
        UV = np.fromfile(D + '/uv.bin', np.uint16).reshape(-1, 2).astype(np.float64) / 65535.0
    elif cu == 5126:
        UV = np.fromfile(D + '/uv.bin', np.float32).reshape(-1, 2).astype(np.float64)
    else:
        raise ValueError('TEXCOORD_0 componentType %s не поддержан (нужен 5123 или 5126)' % cu)
    ci = meta['idx']['componentType']
    if ci not in (5123, 5125):
        raise ValueError('indices componentType %s не поддержан (нужен 5123 или 5125)' % ci)
    F = np.fromfile(D + '/idx.bin', np.uint32 if ci == 5125 else np.uint16).reshape(-1, 3).astype(np.int64)
    return P, UV, F


class Glb:
    def __init__(self, data):
        self.data = data
        jl = struct.unpack('<I', data[12:16])[0]
        self.js = json.loads(data[20:20 + jl])
        o = 20 + jl
        bl, _ = struct.unpack('<II', data[o:o + 8])
        bin0 = data[o + 8:o + 8 + bl]
        iv = self.js['bufferViews'][0]
        assert self.js['images'][0]['bufferView'] == 0 and iv['byteOffset'] == 0 and iv['buffer'] == 0
        self.img_bytes = bin0[:iv['byteLength']]
        self.old_end = (iv['byteLength'] + 3) // 4 * 4
        self.rest = bin0[self.old_end:]

    def image(self):
        return Image.open(io.BytesIO(self.img_bytes)).convert('RGB')

    def build(self, avif):
        n_end = (len(avif) + 3) // 4 * 4
        delta = n_end - self.old_end
        j = json.loads(json.dumps(self.js))
        j['bufferViews'][0]['byteLength'] = len(avif)
        for v in j['bufferViews'][1:]:
            e = v.get('extensions', {}).get('EXT_meshopt_compression')
            if e:
                e['byteOffset'] += delta
        newbin = avif + b'\0' * (n_end - len(avif)) + self.rest
        j['buffers'][0]['byteLength'] = len(newbin)
        jb = json.dumps(j, separators=(',', ':')).encode()
        jb += b' ' * ((4 - len(jb) % 4) % 4)
        body = struct.pack('<I4s', len(jb), b'JSON') + jb + struct.pack('<I4s', len(newbin), b'BIN\0') + newbin
        return struct.pack('<4sII', b'glTF', 2, 12 + len(body)) + body

    def fit(self, pic, cap, q_from=92, q_to=22, step=2):
        """Наибольшее quality AVIF, при котором файл ≤ cap байт. Возвращает (q, avif, glb)."""
        for q in range(q_from, q_to, -step):
            bio = io.BytesIO()
            pic.save(bio, 'AVIF', quality=q, speed=4)
            g = self.build(bio.getvalue())
            if len(g) <= cap:
                return q, bio.getvalue(), g
        raise RuntimeError('не уложился в потолок %d даже при quality=%d' % (cap, q_to))
