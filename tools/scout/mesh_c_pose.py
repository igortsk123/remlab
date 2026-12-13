#!/usr/bin/env python3
"""Конвейер С, этап «поза» — ПЕРЕД всеми этапами и до растяжки под карточку (T-20261210-a1-trapeciya, владелец TG 4483: «трапеции»).

Причина трапеций: Pixal3D строит модель в рамке камеры фото — корпус стоит повёрнутым (ракурс фото: ~15–30° вокруг вертикали) и
наклонённым (~8° — камера смотрит чуть сверху). Растяжка по осям X/Y/Z такого корпуса превращает прямой короб в параллелограмм.

Правило (общее, без чисел под товар; пороги — rules/mesh-c-pose.json):
  1. по нормалям граней ищется поворот, при котором плоскости корпуса ложатся на оси (поворот по ракурсу + наклон камеры);
  2. остаточный сдвиг плоскостей (не 90° между ними) снимается тем же линейным преобразованием;
  3. преобразование впечатывается в вершины/нормали полной несжатой модели — дальше все этапы видят прямой корпус;
  4. клин (противоположные грани не параллельны) линейно не лечится: у коробчатых ролей выше порога — «на переделку».
Нет выраженных плоскостей (круглое, мягкое) — модель не трогаем.

  mesh_c_pose.py <in.glb> <out.glb> [--role комод] [--json отчёт.json]
  mesh_c_pose.py --selftest
"""
import argparse
import json
import math
import os
import shutil
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_c_glb as G  # noqa: E402

RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'mesh-c-pose.json')
REWORK = 'скос: на переделку'


def load_rules(path=RULES_PATH):
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


# ---------------- геометрия ----------------
def rx(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def ry(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rz(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def compose(yaw, pitch, roll):
    """v' = ry(yaw)·rx(pitch)·rz(roll)·v: сперва снимается крен и наклон камеры, потом ракурс."""
    return ry(yaw) @ rx(pitch) @ rz(roll)


def face_normals(v, f):
    v, f = np.asarray(v, float), np.asarray(f)
    cr = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    ln = np.linalg.norm(cr, axis=1)
    keep = ln > 0
    return cr[keep] / ln[keep, None], ln[keep] / 2


def bin_normals(n, w, step=0.035):
    """Одинаково направленные грани складываются: поиск поворота идёт по тысячам направлений, а не по миллиону граней."""
    key = np.round(n / step).astype(np.int64)
    key = (key[:, 0] + 100) * 40000 + (key[:, 1] + 100) * 200 + (key[:, 2] + 100)
    _, inv = np.unique(key, return_inverse=True)
    ws = np.bincount(inv, weights=w)
    d = np.stack([np.bincount(inv, weights=w * n[:, k]) for k in range(3)], 1)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
    return d, ws


def score(d, w, M, sigma):
    c = np.abs(d @ M.T).max(1)
    ang = np.degrees(np.arccos(np.clip(c, 0, 1)))
    return float((w * np.exp(-(ang / sigma) ** 2)).sum() / w.sum())


def share_on_axes(d, w, M, deg):
    """Доля площади граней, чья нормаль (после преобразования M) ближе deg к одной из осей."""
    t = d @ np.linalg.inv(M)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    return float(w[np.abs(t).max(1) >= math.cos(math.radians(deg))].sum() / w.sum())


def search(d, w, R):
    ys = np.arange(-R['max_yaw_deg'], R['max_yaw_deg'] + 1, 3)
    ps = np.arange(-R['max_pitch_deg'], R['max_pitch_deg'] + 1, 3)
    rs = np.arange(-R['max_roll_deg'], R['max_roll_deg'] + 1, 3)
    best = (-1.0, 0, 0, 0)
    for p in ps:
        for r in rs:
            t = d @ (rx(p) @ rz(r)).T
            for y in ys:
                s = score(t, w, ry(y), R['sigma_deg']) - 1e-5 * (abs(y) + abs(p) + abs(r))
                if s > best[0]:
                    best = (s, int(y), int(p), int(r))
    return best


def families(d, w, M, window, min_share):
    """Средние нормали трёх семейств плоскостей (в исходной рамке) вокруг преобразования M. -> (3×3 строки, [есть ли опора по оси])."""
    t = d @ np.linalg.inv(M)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    k = np.abs(t).argmax(1)
    top = t[np.arange(len(t)), k]
    sel = np.abs(top) >= math.cos(math.radians(window))
    N, have = np.zeros((3, 3)), [False] * 3
    for a in range(3):
        m = sel & (k == a)
        if w[m].sum() < min_share * w.sum():
            continue
        s = (w[m] * np.sign(top[m])) @ d[m]
        N[a], have[a] = s / np.linalg.norm(s), True
    for a in range(3):
        if not have[a]:
            b, c = (a + 1) % 3, (a + 2) % 3
            if have[b] and have[c]:
                v = np.cross(N[b], N[c])
                N[a] = v / np.linalg.norm(v)
            else:
                N[a] = M[a] / np.linalg.norm(M[a])
    return N, have


def nearest_rotation(N):
    u, _, vt = np.linalg.svd(N)
    if np.linalg.det(u @ vt) < 0:
        u[:, -1] *= -1
    return u @ vt


def shear_deg(N, have):
    out = 0.0
    for a, b in ((0, 1), (1, 2), (0, 2)):
        if have[a] and have[b]:
            out = max(out, abs(90 - math.degrees(math.acos(float(np.clip(N[a] @ N[b], -1, 1))))))
    return out


def taper_deg(d, w, M, min_share):
    """Клин по осям после преобразования: угол между средней нормалью «+» граней и обратной средней нормалью «−» граней."""
    t = d @ np.linalg.inv(M)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    out = {}
    for a, name in enumerate(('бока', 'верх-низ', 'перед-зад')):
        m = []
        for s in (1, -1):
            sel = s * t[:, a] >= math.cos(math.radians(40))      # окно шире: у клина вторая грань уходит далеко от оси
            if w[sel].sum() < min_share * w.sum():
                break
            v = w[sel] @ t[sel]
            m.append(v / np.linalg.norm(v))
        if len(m) == 2:
            out[name] = round(math.degrees(math.acos(float(np.clip(-(m[0] @ m[1]), -1, 1)))), 1)
    return out


def estimate(v, f, role=None, R=None):
    """-> (M 3×3: v' = M·v, отчёт). M = единичная, если выраженных плоскостей нет или выпрямление ничего не даёт."""
    R = R or load_rules()
    n, area = face_normals(v, f)
    d, w = bin_normals(n, area)
    I = np.eye(3)
    rep = {'роль': role or '', 'доля_на_осях_до': round(share_on_axes(d, w, I, R['sigma_deg']), 3)}
    s0 = score(d, w, I, R['sigma_deg'])
    _, yaw, pitch, roll = search(d, w, R)
    # ракурс (поворот вокруг вертикали) берём, только если он сам даёт выигрыш: у круглого он случаен
    if score(d, w, compose(yaw, pitch, roll), R['sigma_deg']) < score(d, w, compose(0, pitch, roll), R['sigma_deg']) * R['yaw_min_gain']:
        yaw = 0
    M = compose(yaw, pitch, roll)
    for window in (14, 10, 8):
        N, have = families(d, w, M, window, R['min_axis_share'])
        M = nearest_rotation(N)
    N, have = families(d, w, M, 10, R['min_axis_share'])
    conf = share_on_axes(d, w, M, R['sigma_deg'])
    gain = score(d, w, M, R['sigma_deg']) / max(s0, 1e-9)
    rep.update({'ракурс_град': yaw, 'наклон_камеры_град': pitch, 'крен_град': roll, 'сдвиг_плоскостей_град': round(shear_deg(N, have), 1),
                'доля_на_осях_поворот': round(conf, 3), 'выигрыш': round(gain, 3), 'сдвиг_снят': False})
    if conf < R['min_conf'] or gain < R['min_gain']:
        M = I
        rep['действие'] = 'не трогаем: нет выраженных плоскостей' if conf < R['min_conf'] else 'не трогаем: уже по осям'
        if conf >= R['min_conf']:
            N, have = families(d, w, I, 10, R['min_axis_share'])
    else:
        rep['действие'] = 'выпрямлено'
    sh = shear_deg(N, have)
    boxy = (role or '').strip().lower() in R['boxy_roles']
    if boxy and conf >= R['min_conf'] and R['shear_fix_min_deg'] < sh <= R['shear_fix_max_deg']:
        M, rep['сдвиг_снят'], rep['действие'] = N.copy(), True, 'выпрямлено, сдвиг снят'
    rep['доля_на_осях_после'] = round(share_on_axes(d, w, M, R['sigma_deg']), 3)
    rep['клин_град'] = taper_deg(d, w, M, R['min_axis_share'])
    skew = max([x / 2 for x in rep['клин_град'].values()] + [0.0 if rep['сдвиг_снят'] else (sh if conf >= R['min_conf'] else 0.0)])
    rep['скос_после_град'] = round(skew, 1)
    rep['переделка'] = bool(boxy and skew > R['skew_max_deg'])
    if rep['переделка']:
        rep['статус'] = REWORK
    return M, rep


# ---------------- GLB ----------------
def _identity_nodes(j):
    for nd in j.get('nodes', []):
        if 'matrix' in nd and not np.allclose(nd['matrix'], np.eye(4).T.ravel()):
            return False
        if any(not np.allclose(nd.get(k, d), d) for k, d in (('translation', [0, 0, 0]), ('rotation', [0, 0, 0, 1]), ('scale', [1, 1, 1]))):
            return False
    return True


def load(path):
    """Вершины и грани всех примитивов полной несжатой модели с единичными узлами."""
    j, rest = G.read_glb(path)
    if not _identity_nodes(j):
        raise ValueError('у модели не единичные узлы — этап «поза» идёт первым, по сырой модели')
    bn = G.bin_chunk(rest)
    vs, fs, off = [], [], 0
    for me in j['meshes']:
        for pr in me['primitives']:
            p = G.accessor(j, bn, pr['attributes']['POSITION'])
            idx = G.accessor(j, bn, pr['indices']).astype(np.int64) if 'indices' in pr else np.arange(len(p))
            vs.append(p)
            fs.append(idx.reshape(-1, 3) + off)
            off += len(p)
    return np.concatenate(vs), np.concatenate(fs)


def bake(src, dst, M, shift=None, tochki=None):
    """Впечатывает M в POSITION / NORMAL / TANGENT (float32); карты и UV не трогаются. shift (3 числа) — сдвиг только вершин, после M.
    tochki(xyz) → xyz — нелинейная правка только вершин, после M и до shift (снятие растяжки под камеру кадра, konveyer/poza.py)."""
    j, rest = G.read_glb(src)
    head, bn = rest[:8], bytearray(G.bin_chunk(rest))
    tail = rest[8 + len(bn):]
    Mn = np.linalg.inv(M).T
    done = set()
    ishod = bytes(bn)                                                  # вершины ДО правки — для производной tochki (нормали и касательные)
    for me in j['meshes']:
        for pr in me['primitives']:
            for sem, i in pr['attributes'].items():
                if sem not in ('POSITION', 'NORMAL', 'TANGENT') or i in done:
                    continue
                done.add(i)
                a = j['accessors'][i]
                if a['componentType'] != 5126 or 'sparse' in a:
                    raise ValueError(sem + ': не float32 — нужна полная несжатая модель')
                val = G.accessor(j, bytes(bn), i)
                xyz = val[:, :3] @ (Mn if sem == 'NORMAL' else M).T
                if sem == 'POSITION' and tochki is not None:
                    xyz = tochki(xyz)
                elif tochki is not None:                                    # нормаль — обратной транспонированной производной, касательная — производной
                    x0 = G.accessor(j, ishod, pr['attributes']['POSITION'])[:, :3] @ M.T
                    h = 1e-4 * float(np.ptp(x0, axis=0).max())
                    J = np.stack([(tochki(x0 + h * e) - tochki(x0 - h * e)) / (2 * h) for e in np.eye(3)], axis=2)
                    xyz = np.linalg.solve(J.transpose(0, 2, 1), xyz[:, :, None])[:, :, 0] if sem == 'NORMAL' else np.einsum('nij,nj->ni', J, xyz)
                if sem == 'POSITION' and shift is not None:
                    xyz = xyz + np.asarray(shift, float)
                if sem != 'POSITION':
                    xyz /= np.maximum(np.linalg.norm(xyz, axis=1, keepdims=True), 1e-12)
                val[:, :3] = xyz
                out = val.astype('<f4')
                bv = j['bufferViews'][a['bufferView']]
                size = 4 * out.shape[1]
                stride = bv.get('byteStride') or size
                off = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
                raw = np.frombuffer(bn, np.uint8, count=stride * (len(out) - 1) + size, offset=off)
                view = np.lib.stride_tricks.as_strided(raw, shape=(len(out), size), strides=(stride, 1), writeable=True)
                view[:] = out.view(np.uint8).reshape(len(out), size)
                if sem == 'POSITION':
                    a['min'], a['max'] = [float(x) for x in out.min(0)], [float(x) for x in out.max(0)]
    G.write_glb(dst, j, head + bytes(bn) + tail)


def apply(src, dst, role=None, R=None):
    """Этап «поза»: пишет dst (выпрямленную или копию байт в байт) и возвращает отчёт."""
    R = R or load_rules()
    if not R.get('enabled', True):
        shutil.copyfile(src, dst)
        return {'действие': 'выключено', 'переделка': False}
    v, f = load(src)
    M, rep = estimate(v, f, role, R)
    ext0 = v.max(0) - v.min(0)
    t = v @ M.T
    rep['габарит_до'] = [round(float(x), 4) for x in ext0]
    rep['габарит_после'] = [round(float(x), 4) for x in t.max(0) - t.min(0)]
    if np.allclose(M, np.eye(3)):
        shutil.copyfile(src, dst)
    else:
        bake(src, dst, M)
    return rep


# ---------------- проверка себя ----------------
def _box(ext, cells=6):
    """Коробка из мелких треугольников, нормали наружу."""
    ex = np.asarray(ext, float) / 2
    vs, fs = [], []
    g = np.linspace(-1, 1, cells + 1)
    for a in range(3):
        for s in (1, -1):
            b, c = (a + 1) % 3, (a + 2) % 3
            base = len(vs)
            for u in g:
                for w in g:
                    p = np.zeros(3)
                    p[a], p[b], p[c] = s, u, w
                    vs.append(p * ex)
            for i in range(cells):
                for k in range(cells):
                    q = base + i * (cells + 1) + k
                    tri = [[q, q + cells + 1, q + cells + 2], [q, q + cells + 2, q + 1]]
                    fs += tri if s > 0 else [t[::-1] for t in tri]
    return np.array(vs), np.array(fs)


def _sphere(n=40):
    th, ph = np.meshgrid(np.linspace(0.02, math.pi - 0.02, n), np.linspace(0, 2 * math.pi, 2 * n, endpoint=False), indexing='ij')
    v = np.stack([np.sin(th) * np.cos(ph), np.cos(th), np.sin(th) * np.sin(ph)], -1).reshape(-1, 3)
    fs = []
    for i in range(n - 1):
        for k in range(2 * n):
            a, b = i * 2 * n + k, i * 2 * n + (k + 1) % (2 * n)
            fs += [[a, b, a + 2 * n], [b, b + 2 * n, a + 2 * n]]
    return v, np.array(fs)


def _glb(path, v, f):
    f, a = np.asarray(f), np.asarray(v, float)
    f = f[np.linalg.norm(np.cross(a[f[:, 1]] - a[f[:, 0]], a[f[:, 2]] - a[f[:, 0]]), axis=1) > 0]   # вырожденные грани: face_normals их выбрасывает, длины расходились
    p, nrm = v.astype('<f4'), np.zeros_like(v, dtype='<f4')
    fn, ar = face_normals(v, f)
    for k in range(3):
        np.add.at(nrm, f[:, k], (fn * ar[:, None]).astype('<f4'))
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    idx = f.astype('<u4').ravel()
    blob = p.tobytes() + nrm.tobytes() + idx.tobytes()
    j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'NORMAL': 1}, 'indices': 2}]}],
         'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': len(p), 'type': 'VEC3', 'min': p.min(0).tolist(), 'max': p.max(0).tolist()},
                       {'bufferView': 1, 'componentType': 5126, 'count': len(p), 'type': 'VEC3'},
                       {'bufferView': 2, 'componentType': 5125, 'count': len(idx), 'type': 'SCALAR'}],
         'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': p.nbytes}, {'buffer': 0, 'byteOffset': p.nbytes, 'byteLength': nrm.nbytes},
                         {'buffer': 0, 'byteOffset': p.nbytes + nrm.nbytes, 'byteLength': idx.nbytes}],
         'buffers': [{'byteLength': len(blob)}]}
    G.write_glb(path, j, len(blob).to_bytes(4, 'little') + b'BIN\x00' + blob)


def selftest():
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('mesh_c_pose-selftest')
    ok = []

    def check(name, cond):
        ok.append(bool(cond))
        print(('ok   ' if cond else 'FAIL ') + name)

    R = load_rules()
    ext = np.array([1.0, 0.42, 0.28])
    v, f = _box(ext)
    tilted = v @ (rx(8) @ ry(21)).T          # корпус повёрнут ракурсом, потом наклонён камерой
    e = tilted.max(0) - tilted.min(0)
    check('повёрнутый корпус по осям «толще»: глубина %.2f против %.2f' % (e[2], ext[2]), e[2] > 1.8 * ext[2])
    with tempfile.TemporaryDirectory() as td:
        a, b = os.path.join(td, 'a.glb'), os.path.join(td, 'b.glb')
        _glb(a, tilted, f)
        rep = apply(a, b, 'комод', R)
        v2, f2 = load(b)
        e2 = v2.max(0) - v2.min(0)
        check('ракурс 21° и наклон 8° сняты: габарит %s' % np.round(e2, 3).tolist(), np.allclose(e2, ext, rtol=0.02))
        check('минимум и максимум в файле = вершинам', np.allclose(G.extent(G.read_glb(b)[0]), e2, atol=1e-5))
        check('прямой короб: скос после %s°, не на переделку' % rep['скос_после_град'], rep['скос_после_град'] < 1 and not rep['переделка'])
        j2, rest2 = G.read_glb(b)
        nr = G.accessor(j2, G.bin_chunk(rest2), 1)
        check('нормали повёрнуты вместе с вершинами', abs(np.linalg.norm(nr, axis=1).mean() - 1) < 1e-4 and (np.abs(nr).max(1) > 0.999).mean() > 0.5)
        shear = v.copy()
        shear[:, 2] += math.tan(math.radians(7)) * shear[:, 1]
        _glb(a, shear @ ry(15).T, f)
        rep = apply(a, b, 'комод', R)
        v2, f2 = load(b)
        n2, w2 = face_normals(v2, f2)
        check('сдвиг 7° снят: все грани по осям (%s)' % rep['действие'], rep['сдвиг_снят'] and w2[np.abs(n2).max(1) > math.cos(math.radians(1.5))].sum() / w2.sum() > 0.98)
        wedge = v.copy()
        wedge[:, 2] *= 1 - 0.8 * (wedge[:, 1] / ext[1] + 0.5)      # к верху глубина сходит почти в клин
        _glb(a, wedge, f)
        rep = apply(a, b, 'комод', R)
        check('клин: скос после %s° → на переделку' % rep['скос_после_град'], rep['переделка'] and rep['скос_после_град'] > R['skew_max_deg'])
        rep = apply(a, b, 'диван', R)
        check('клин у некоробчатой роли — не на переделку', not rep['переделка'])
        sv, sf = _sphere()
        _glb(a, sv, sf)
        rep = apply(a, b, 'пуф', R)
        check('круглое не трогаем (%s), файл байт в байт' % rep['действие'], rep['действие'].startswith('не трогаем') and open(a, 'rb').read() == open(b, 'rb').read())
        _glb(a, v, f)
        rep = apply(a, b, 'комод', R)
        check('уже прямой — байт в байт', open(a, 'rb').read() == open(b, 'rb').read())
        rep = apply(a, b, 'комод', {**R, 'enabled': False})
        check('выключатель в правиле', rep['действие'] == 'выключено')
    print('ИТОГ: %d из %d' % (sum(ok), len(ok)))
    return 0 if all(ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src', nargs='?')
    ap.add_argument('dst', nargs='?')
    ap.add_argument('--role', default='')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.src or not a.dst:
        ap.error('нужны <in.glb> <out.glb>')
    rep = apply(a.src, a.dst, a.role)
    line = json.dumps(rep, ensure_ascii=False)
    print(line)
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            fh.write(line + '\n')
    return 2 if rep.get('переделка') else 0


if __name__ == '__main__':
    sys.exit(main())
