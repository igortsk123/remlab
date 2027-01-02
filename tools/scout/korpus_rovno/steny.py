"""Z2640 (p20): стенки корпуса по геометрии — какие грани лежат в вертикальной плоскости на краю габарита (±x, ±z). Номеров товаров в коде нет.
poz_granej(g, binb) → (F,3,3) мировые вершины граней в том же порядке, что uv_po_granyam (примитивы TRIANGLES, узлы по порядку).
steny(tri, grani) → {'+x'|'-x'|'+z'|'-z'|'verh'|'niz': индексы граней из grani}: нормаль почти вдоль оси (cos ≥ NORM_COS) и центр грани у края габарита всей модели (≤ KRAJ_DOLYA габарита)."""
import os

import numpy as np



NORM_COS = float(os.environ.get("Z_NORM_COS", "0.95"))
KRAJ_DOLYA = float(os.environ.get("Z_KRAJ", "0.06"))


def poz_granej(g, binb):
    import etap7_svetlota as E7   # N41 (только на cpu1, в тестах не нужен)
    out = []
    for mesh_i, M in E7._uzly_s_mesh(g):
        for prim in g['meshes'][mesh_i]['primitives']:
            if prim.get('mode', 4) != 4:
                continue
            P = E7.chitat_accessor(g, binb, prim['attributes']['POSITION']).astype(float)
            P = (np.c_[P, np.ones(len(P))] @ M.T)[:, :3]
            if 'indices' in prim:
                idx = E7.chitat_accessor(g, binb, prim['indices'])[:, 0].astype(np.int64)
            else:
                idx = np.arange(len(P))
            idx = idx[:len(idx) // 3 * 3].reshape(-1, 3)
            out.append(P[idx])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


KRYSHKA_DOLYA = float(os.environ.get("Z_KRYSHKA_DOLYA", "0.5"))


def ostrova(uvf):
    """Острова атласа: грани, связанные общими вершинами в UV (одна и та же пара координат). uvf (F,3,2) → номер острова каждой грани (F,)."""
    F = len(uvf)
    rod = np.arange(F)

    def nayti(a):
        while rod[a] != a:
            rod[a] = rod[rod[a]]
            a = rod[a]
        return a

    klyuch = np.round(np.asarray(uvf, float) * 1e5).astype(np.int64)
    pervaya = {}
    for f in range(F):
        for v in range(3):
            k = (int(klyuch[f, v, 0]), int(klyuch[f, v, 1]))
            g = pervaya.setdefault(k, f)
            if g != f:
                a, b = nayti(f), nayti(g)
                if a != b:
                    rod[a] = b
    return np.array([nayti(f) for f in range(F)], dtype=np.int64)


def ostrova_kryshki(uvf, verh):
    """Грани островов, которые в основном (по площади в UV, доля ≥ KRYSHKA_DOLYA) состоят из граней, смотрящих вверх. Эти острова — крышка: их не красим целиком,
    даже грани, которые геометрия не назвала крышкой (не отнесённые к детали, рамка, стык)."""
    uvf = np.asarray(uvf, float)
    if len(uvf) == 0 or len(verh) == 0:
        return np.zeros(0, np.int64)
    ost = ostrova(uvf)
    e1, e2 = uvf[:, 1] - uvf[:, 0], uvf[:, 2] - uvf[:, 0]
    pl = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2
    verh_m = np.zeros(len(uvf), bool)
    verh_m[np.asarray(verh, int)] = True
    vsego = np.bincount(ost, weights=pl, minlength=len(uvf))
    verhom = np.bincount(ost, weights=pl * verh_m, minlength=len(uvf))
    kr = (vsego > 0) & (verhom >= KRYSHKA_DOLYA * vsego)
    return np.where(kr[ost])[0]


def steny(tri, grani):
    grani = np.asarray(grani, int)
    lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
    ext = np.maximum(hi - lo, 1e-9)
    t = tri[grani]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-12
    n = n / np.where(ok, ln, 1.0)[:, None]
    c = t.mean(1)
    res = {}
    for ax, nm in ((0, 'x'), (2, 'z'), (1, 'y')):
        for sg in (1, -1):
            if nm == 'y':
                key = 'verh' if sg > 0 else 'niz'
            else:
                key = ('+' if sg > 0 else '-') + nm
            tochka = (hi[ax] - c[:, ax]) if sg > 0 else (c[:, ax] - lo[ax])
            sel = ok & (n[:, ax] * sg >= NORM_COS) & (tochka <= KRAJ_DOLYA * ext[ax])
            res[key] = grani[sel]
    return res
