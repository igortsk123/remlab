#!/usr/bin/env python3
"""Рябь на плоских гранях корпусной мебели: замер и выравнивание (T-20261210-forma75, директор 11.12: Торвалль, Сайрис, Изи, Дигарс, Брисон; контроль — рифлёный Трейвис).

ЗАЧЕМ. Нейросеть формы рисует плоскую дверцу/заднюю стенку неровной: десятки тысяч мелких граней, нормали гуляют на 2–6° (у стола или картины — 0,1–0,6°). На свету видна рябь.
Правило типа: у корпусной мебели грани плоские — вершины плоской грани можно прижать к плоскости.

Как работает.
1. `facades()` — для 5 направлений (перед, зад, верх, бока; ось подбирается сдвигом среднего по нормалям, чтобы наклон модели не мешал) берутся грани с нормалью в `tol_deg` от оси;
   по смещению вдоль оси (шаг `bin_h` высоты) ищутся пики по площади ≥ `peak_min` площади всех таких граней — это плоскости (фасад, задняя стенка, полки, крышка).
   Пик с долей граней `rib_*` рифлёного фасада (нормали в среднем > `ribbed_med_deg` — волна, не рябь) не трогается: рифление — деталь товара.
2. `measure()` — на каждой плоскости: медианный и p90 угол нормали к оси, разброс смещения вершин (доля высоты). Рябь = медиана ≥ `ryab_med_deg` на плоскости ≥ `big_share` площади.
3. `flatten()` — вершины граней пика (с допуском `band_h` высоты) проецируются на плоскость пика (медиана смещения); топология и UV не меняются, текстура остаётся. Только роли `corpus_roles`;
   мягкую мебель, зеркала, картины не трогаем.
Правила — `tools/scout/rules/forma-check.json` → `flat`.
"""
from __future__ import annotations

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _load(glb: str):
    """V, F; материалы и UV не нужны для замера — для выравнивания сцену правим на месте (flatten_glb)."""
    import trimesh
    s = trimesh.load(glb, force='scene', process=False)
    geoms = [(n, g) for n, g in s.geometry.items() if hasattr(g, 'faces') and len(g.faces) and n != 'back_wall_patch']
    V = np.concatenate([g.vertices for _, g in geoms]).astype(np.float64)
    off, Fs = 0, []
    for _, g in geoms:
        Fs.append(np.asarray(g.faces) + off)
        off += len(g.vertices)
    return s, geoms, V, np.concatenate(Fs).astype(np.int64)


def _normals(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    ar = np.linalg.norm(n, axis=1)
    return n / np.maximum(ar[:, None], 1e-12), ar, (a + b + c) / 3


def _axes(yaw_deg: float) -> dict:
    yw = np.radians(yaw_deg)
    f = np.array([np.sin(yw), 0.0, np.cos(yw)])
    up = np.array([0.0, 1.0, 0.0])
    r = np.cross(up, f)
    return {'перед': f, 'зад': -f, 'верх': up, 'право': r, 'лево': -r}


def facades(V, F, yaw_deg: float, R: dict) -> list[dict]:
    """плоскости модели: [{'сторона', 'нормаль', 'd' (смещение медианой), 'доля_площади', 'нормаль_мед°', 'нормаль_p90°', 'разброс_доля_высоты', 'грани': маска, 'рифлёная': bool}]."""
    n, ar, ctr = _normals(V, F)
    H = float(np.ptp(V[:, 1]))
    out = []
    tol = np.radians(R['tol_deg'])
    for side, nb in _axes(yaw_deg).items():
        nb = nb / np.linalg.norm(nb)
        for _ in range(8):                                     # сдвиг среднего: наклон модели к осям не мешает
            sel = (n @ nb) > np.cos(tol)
            if sel.sum() < 100:
                break
            nb = (n[sel] * ar[sel, None]).sum(0)
            nb /= np.linalg.norm(nb)
        sel = (n @ nb) > np.cos(tol)
        if sel.sum() < 100:
            continue
        d = ctr @ nb
        step = R['bin_h'] * H
        edges = np.arange(d[sel].min(), d[sel].max() + step, step)
        hist, edges = np.histogram(d[sel], bins=edges, weights=ar[sel])
        tot = float(hist.sum())
        used = np.zeros(len(hist), bool)
        for k in np.argsort(-hist):
            if hist[k] < R['peak_min'] * tot or used[k]:
                continue
            lo, hi = k, k
            while lo > 0 and hist[lo - 1] >= 0.25 * hist[k]:
                lo -= 1
            while hi < len(hist) - 1 and hist[hi + 1] >= 0.25 * hist[k]:
                hi += 1
            used[lo:hi + 1] = True
            band = sel & (d >= edges[lo] - step) & (d <= edges[hi + 1] + step)
            if band.sum() < 50:
                continue
            ang = np.degrees(np.arccos(np.clip(n[band] @ nb, -1, 1)))
            w = ar[band]
            o = np.argsort(ang)
            cw = np.cumsum(w[o]) / w.sum()
            med, p90 = float(ang[o][np.searchsorted(cw, .5)]), float(ang[o][min(np.searchsorted(cw, .9), len(o) - 1)])
            out.append({'сторона': side, 'нормаль': nb.copy(), 'd': float(np.median(d[band])), 'доля_площади': round(float(w.sum() / ar.sum()), 3),
                        'нормаль_мед°': round(med, 2), 'нормаль_p90°': round(p90, 2), 'разброс_доля_высоты': round(float(np.std(d[band]) / H), 5),
                        'грани': band, 'рифлёная': med > R['ribbed_med_deg']})
    return out


def _rep(p: dict) -> dict:
    return {k: v for k, v in p.items() if k not in ('нормаль', 'грани', 'd')}


def measure(glb: str, yaw_deg: float, R: dict) -> dict:
    """замер плоскостей: самая большая плоскость на стороне 'перед'/'зад'/'верх'/… ≥ big_share площади; рябь — медиана ≥ ryab_med_deg."""
    _, _, V, F = _load(glb)
    pl = [p for p in facades(V, F, yaw_deg, R) if p['доля_площади'] >= R['big_share']]
    worst = {}
    for p in pl:
        if p['рифлёная']:
            continue
        k = p['сторона']
        if k not in worst or p['нормаль_мед°'] > worst[k]['нормаль_мед°']:
            worst[k] = p
    rip = [dict(_rep(p)) for p in worst.values() if p['нормаль_мед°'] >= R['ryab_med_deg']]
    dent = [dict(_rep(p)) for p in worst.values() if p['нормаль_мед°'] >= R['dent_med_deg']]
    return {'плоскостей': len(pl), 'рифлёных': sum(p['рифлёная'] for p in pl), 'по_сторонам': {k: _rep(p) for k, p in worst.items()},
            'рябь': rip, 'вмятины': dent, 'худшая_мед°': max((p['нормаль_мед°'] for p in worst.values()), default=0.0)}


def flatten_glb(glb: str, out_glb: str, yaw_deg: float, R: dict) -> dict:
    """прижать вершины граней каждой нерифлёной плоскости ≥ big_share площади к плоскости пика; топология и UV те же. Возвращает сведения «было → стало»."""
    s, geoms, V, F = _load(glb)
    pl = [p for p in facades(V, F, yaw_deg, R) if p['доля_площади'] >= R['big_share'] and not p['рифлёная']]
    pl.sort(key=lambda p: -p['доля_площади'])
    V2 = V.copy()
    taken = np.zeros(len(V), bool)
    H = float(np.ptp(V[:, 1]))
    moved, maxmove = 0, 0.0
    for p in pl:
        vs = np.unique(F[p['грани']].ravel())
        vs = vs[~taken[vs]]
        sh = (V[vs] @ p['нормаль']) - p['d']
        lim = (R['move_max_h'] if p['сторона'] == 'зад' else R.get('move_max_front_h', R['move_max_h'])) * H     # задняя стенка — плоская доска, любая вмятина лишняя; перед/бока/верх — филёнка 4–8 мм настоящая: двигаем только рябь
        keep = np.abs(sh) <= lim           # далеко от плоскости (кромка, ручка, филёнка) — не трогаем
        vs, sh = vs[keep], sh[keep]
        V2[vs] = V[vs] - sh[:, None] * p['нормаль'][None, :]
        taken[vs] = True
        moved += len(vs)
        maxmove = max(maxmove, float(np.abs(sh).max()) / H if len(sh) else 0.0)
    off = 0
    for n, g in geoms:
        g.vertices = V2[off:off + len(g.vertices)]
        off += len(g.vertices)
    s.export(out_glb)
    return {'плоскостей': len(pl), 'сдвинуто_вершин': int(moved), 'макс_сдвиг_доля_высоты': round(maxmove, 5)}


def main(argv=None) -> int:
    """python forma_flat.py <in.glb> <out.glb> --yaw N — выровнять плоские грани (правила — forma-check.json → flat); печатает было → стало."""
    import argparse
    import json
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("out")
    ap.add_argument("--yaw", type=float, required=True)
    a = ap.parse_args(argv)
    R = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "rules", "forma-check.json"), encoding="utf-8"))["flat"]
    before = measure(a.glb, a.yaw, R)
    info = flatten_glb(a.glb, a.out, a.yaw, R)
    after = measure(a.out, a.yaw, R)
    print(json.dumps({"было": before["по_сторонам"], "стало": after["по_сторонам"], "правка": info}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
