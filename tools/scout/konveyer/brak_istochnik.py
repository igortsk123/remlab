#!/usr/bin/env python3
"""Z168-n1 · ГДЕ РОДИЛСЯ ДЕФЕКТ модели и какое действие нужно (владелец TG 6770) — чтобы не слать на платную перегенерацию без нужды.
Наш код, процессор, платного нет, файлы моделей не правит. Подсказывает источник; БРАКУЕТ ТОЛЬКО ЧЕЛОВЕК (ADR-0578).

Пять источников (строки таблицы владельца) и что по ним меряем — БЕЗ GL-рендера (рендер на процессоре нельзя): всё по сетке, текстуре и PNG видов, numpy:
  1. ФОРМА      — дефект виден на ГОЛОЙ сетке: у плоских кусков (грани с нормалью в `plosk_ugol`°, связные, ≥ `plosk_min` площади) остаток от плоскости ПОСЛЕ
                  снятия гладкого изгиба (квадратичная поверхность) P95 / диагональ > `volna`  («волна»), либо дыры (граничные рёбра) > `dyry` длины рёбер.
                  Краска при этом ни при чём → правка формы.
  2. ВИД k      — «плохие грани» итоговой текстуры (грань дальше `pyatno_de` ΔE от смеси цветов материалов и её окно по поверхности тоже — тот же детектор,
                  что у мерки пятен, `kraska_ochistka`) видны виду k главным (наибольший косинус, z-буфер) и в vidK.png в проекции грани детектор тоже даёт
                  выброс (окно `png_okno` px) → частичная перекраска вида k.
  3. ЗАПЕКАНИЕ  — плохие грани есть в текстуре, их главный вид в PNG ЧИСТ (или грань не видна ни одному из 6 видов — краска дорисована) → перезапекание.
  4. УПАКОВКА   — доля плохих граней у файла ПОСЛЕ upak выше, чем до, на ≥ `upak_prirost` и в `upak_krat` раз → правка упаковки (текстура/упрощение).
  5. НОРМАЛИ    — в GLB нет NORMAL и сетка «гранёная» (угол грань ↔ сглаженная нормаль, P90 по гладким граням, > `norm_ugol`°) при ЧИСТОМ альбедо (плохих
                  граней < `plohie_min`) → дефект зависит от света: нормали (`normali.py`, излом 35°).
Камеры ночных видов — модель Pixal (r13 `fitfov.py`): камера на расстоянии d = 0,5/tan(fov/2), 4 вида по кругу + верх/низ; fov подбирается по силуэтам
(IoU). Не совпало (< `kamery_iou_min`) — различить вид/запекание нельзя, пишем честно «камеры не подобраны».
Приоритет главного: упаковка → нормали → форма → вид → запекание; найденное — списком, у каждого оценка 0–1 и числа. Пороги — DEFAULTS; ID товаров в коде нет.

  python brak_istochnik.py <model.glb> [--vidy vidy.zip] [--posle upak.glb] [--fov N] [--out папка] [--id имя]   → brak.json (+ kadr-<id>.png)"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (HERE, SCOUT, os.path.join(SCOUT, 'salad', 'trellis')):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

IMENA = ['front', 'x+', 'back', 'x-', 'top', 'bottom']                          # vid0…vid5
PORYADKI = {'lr': IMENA, 'rl': ['front', 'x-', 'back', 'x+', 'top', 'bottom']}
DIRS = {'front': ([0, 0, 1], [0, 1, 0]), 'x+': ([1, 0, 0], [0, 1, 0]), 'back': ([0, 0, -1], [0, 1, 0]), 'x-': ([-1, 0, 0], [0, 1, 0]),
        'top': ([0, 1, 0], [0, 0, -1]), 'bottom': ([0, -1, 0], [0, 0, 1])}       # (от предмета к камере, верх кадра) — как в r13 fitfov.py

DEFAULTS = dict(
    pyatno_de=10.0, okno_granej=32, centr_min_dolya=0.08, centr_max=3,        # как у kraska_ochistka / merka5
    plohie_min=0.01,                                                         # ниже — альбедо чистое
    png_okno=9, png_s=512,                                                   # окно px и размер вида при разборе
    vid_cos=0.3, z_dop=0.02, proekciya_px=4,                                 # грань видна виду: косинус, допуск глубины (единичный куб), допуск проекции в px
    kategoriya_min=0.25,                                                     # категория — находка, если ≥ 25 % площади плохих граней
    kamery_iou_min=0.75,
    plosk_ugol=12.0, plosk_min=0.03, volna=0.004, dyry=0.003, plosk_tochek=20000,
    upak_prirost=0.005, upak_krat=1.5,
    norm_ugol=2.5, norm_izlom=35.0,
)

DEJSTVIE = {'forma': 'правка формы', 'vid': 'частичная перекраска вида {k}', 'zapekanie': 'перезапекание (visualbruno two_band + hole_fill=mesh, без новой генерации)',
            'upak': 'правка упаковки (текстура/упрощение в upak)', 'normali': 'нормали (normali.py, излом 35°)',
            'kamery': 'вид или запекание — камеры не подобраны, решает человек по кадру', 'ne_opredeleno': 'источник не определён — нет vidy.zip'}
FORMA_NE_PROVERENO = 'форма: не проверено (порог по синтетике) — «не сработала» не значит «формы дефекта нет», смотрит человек'
PRIORITET = ['upak', 'normali', 'forma', 'vid', 'zapekanie', 'kamery', 'ne_opredeleno']


# ── цвет ───────────────────────────────────────────────────────────────────────────────────────────────────
def srgb_v_lab(rgb):
    """uint8/float 0–255 (…,3) → Lab D65 (…,3)."""
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
    xyz = (c @ M.T) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _ko():
    import kraska_ochistka as KO
    return KO


# ── плохие грани ───────────────────────────────────────────────────────────────────────────────────────────
def tsentry(lab, area, P):
    return _ko().tsentry_materialov(lab, area, P['pyatno_de'], P['centr_min_dolya'], int(P['centr_max']))


def maska_plohih(lab, area, xyz, P, centry=None):
    """bool на грань: дальше ΔE от всех центров материалов И окно по поверхности (k граней) дальше от смеси центров — как `dolya_pyaten_okno`, но маской.
    → (маска, центры)."""
    KO = _ko()
    c = tsentry(lab, area, P) if centry is None else centry
    sm = KO.okno_srednee(lab, area, xyz, int(P['okno_granej']))
    d_okno = KO.rasstoyanie_do_smesi(sm, c)
    d_gran = np.linalg.norm(lab[:, None, :] - c[None, :, :], axis=2).min(1)
    return (d_gran > P['pyatno_de']) & (d_okno > P['pyatno_de']), c


def dolya(maska, area):
    return float(area[maska].sum() / max(float(area.sum()), 1e-12))


# ── геометрия ──────────────────────────────────────────────────────────────────────────────────────────────
def geometriya(V, F):
    p = V[F]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-18)[:, None], 0.5 * ln, p.mean(1)


def svarit(V, F, tol=1e-6):
    """Склеить совпавшие по месту вершины (развёртка рвёт их по швам) → (индексы вершин граней, число вершин)."""
    diag = float(np.linalg.norm(V.max(0) - V.min(0))) or 1.0
    key = np.round(V / (diag * tol)).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    return inv[F], int(inv.max()) + 1


def rebra(F2, nv):
    """Рёбра склеенной сетки → (коды, число граней на ребро, пара граней для рёбер из двух граней)."""
    a = np.concatenate([F2[:, 0], F2[:, 1], F2[:, 2]])
    b = np.concatenate([F2[:, 1], F2[:, 2], F2[:, 0]])
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    kod = lo.astype(np.int64) * nv + hi
    gran = np.tile(np.arange(len(F2)), 3)
    por = np.argsort(kod, kind='stable')
    kod, gran, lo, hi = kod[por], gran[por], lo[por], hi[por]
    nach = np.r_[True, kod[1:] != kod[:-1]]
    idx = np.cumsum(nach) - 1
    chislo = np.bincount(idx)
    return dict(kod=kod, gran=gran, lo=lo, hi=hi, nach=nach, idx=idx, chislo=chislo)


def smezhnost(R, nf):
    """Разреженная симметричная смежность граней по рёбрам ровно из двух граней."""
    from scipy.sparse import coo_matrix
    dv = np.where(R['chislo'] == 2)[0]
    pervaya = np.where(R['nach'])[0][dv]
    g1, g2 = R['gran'][pervaya], R['gran'][pervaya + 1]
    A = coo_matrix((np.ones(len(g1)), (g1, g2)), shape=(nf, nf))
    return (A + A.T).tocsr(), g1, g2


def dyry_dolya(V, R):
    """Доля длины рёбер, у которых только одна грань (граница = дыра/разрыв) — по склеенной сетке."""
    nach = np.where(R['nach'])[0]
    ch = R['chislo']
    L = np.linalg.norm(V[R['hi'][nach]] - V[R['lo'][nach]], axis=1)
    return float(L[ch == 1].sum() / max(float(L.sum()), 1e-12))


def forma_na_golom(V, F, P):
    """Признак «форма»: волна плоских кусков и дыры на ГОЛОЙ сетке. → dict(volna, dyry, kuskov, ocenka)."""
    from scipy.sparse.csgraph import connected_components
    diag = float(np.linalg.norm(V.max(0) - V.min(0))) or 1.0
    N, A, C = geometriya(V, F)
    # склеенная сетка — для дыр и смежности; вершины координат — исходные
    Vs = V.copy()
    F2, nv = svarit(Vs, F)
    # координаты склеенных вершин — по первой вершине
    Vw = np.zeros((nv, 3))
    Vw[F2.reshape(-1)] = Vs[F.reshape(-1)]
    R = rebra(F2, nv)
    dyry = dyry_dolya(Vw, R)
    S, g1, g2 = smezhnost(R, len(F))
    total = max(float(A.sum()), 1e-12)
    cosmin = np.cos(np.radians(P['plosk_ugol']))
    # семена — самые «весомые» направления нормалей
    fib = _fibonacci(400)
    bins = np.concatenate([(N[i:i + 50000] @ fib.T).argmax(1) for i in range(0, len(N), 50000)])
    zanyato = np.zeros(len(F), bool)
    luchshaya, kuskov = 0.0, 0
    for _ in range(8):
        ostalos = np.bincount(bins[~zanyato], weights=A[~zanyato], minlength=len(fib))
        if ostalos.max() < P['plosk_min'] * total:
            break
        sid = fib[int(ostalos.argmax())]
        sel = (~zanyato) & (N @ sid >= cosmin)
        nsid = (N[sel] * A[sel][:, None]).sum(0)
        nsid /= max(float(np.linalg.norm(nsid)), 1e-12)
        sel = (~zanyato) & (N @ nsid >= cosmin)
        zanyato |= sel
        idx = np.where(sel)[0]
        if len(idx) == 0:
            continue
        sub = S[idx][:, idx]
        nc, lab = connected_components(sub, directed=False)
        for c in range(nc):
            ids = idx[lab == c]
            if float(A[ids].sum()) < P['plosk_min'] * total:
                continue
            kuskov += 1
            luchshaya = max(luchshaya, _volna_kuska(C[ids], A[ids], P) / diag)
    return {'volna': round(luchshaya, 5), 'dyry': round(dyry, 5), 'kuskov': kuskov,
            'ocenka': round(min(1.0, max(luchshaya / (2 * P['volna']), dyry / (2 * P['dyry']))), 3)}


def _fibonacci(n):
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = np.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1)


def _volna_kuska(Cc, Aa, P):
    """P95 |остатка| куска после плоскости и гладкого изгиба (квадратичная поверхность) — остаётся только «рябь/волна»."""
    if len(Cc) > P['plosk_tochek']:
        sh = np.random.RandomState(0).choice(len(Cc), int(P['plosk_tochek']), replace=False)
        Cc = Cc[sh]
    c0 = Cc.mean(0)
    X = Cc - c0
    _u, _s, vt = np.linalg.svd(X, full_matrices=False)
    x, y, z = X @ vt[0], X @ vt[1], X @ vt[2]
    M = np.stack([x * x, x * y, y * y, x, y, np.ones_like(x)], 1)
    coef, *_ = np.linalg.lstsq(M, z, rcond=None)
    r = z - M @ coef
    return float(np.percentile(np.abs(r), 95))


def gran_normali(V, F, P):
    """Признак «нормали»: P90 угла между нормалью грани и сглаженной нормалью вершин (по склеенной сетке) на гладких гранях (без излома > norm_izlom°)."""
    N, A, _C = geometriya(V, F)
    F2, nv = svarit(V, F)
    vn = np.zeros((nv, 3))
    for k in range(3):
        np.add.at(vn, F2[:, k], N * A[:, None])
    vn /= np.maximum(np.linalg.norm(vn, axis=1), 1e-18)[:, None]
    sm = vn[F2].mean(1)
    sm /= np.maximum(np.linalg.norm(sm, axis=1), 1e-18)[:, None]
    ugol = np.degrees(np.arccos(np.clip((N * sm).sum(1), -1, 1)))
    R = rebra(F2, nv)
    S, g1, g2 = smezhnost(R, len(F))
    ostryj = np.degrees(np.arccos(np.clip((N[g1] * N[g2]).sum(1), -1, 1))) > P['norm_izlom']
    bad_edge_faces = np.zeros(len(F), bool)
    bad_edge_faces[g1[ostryj]] = True
    bad_edge_faces[g2[ostryj]] = True
    gladkie = ~bad_edge_faces
    if gladkie.sum() < 10:
        return {'ugol_p90': 0.0, 'gladkih': int(gladkie.sum())}
    return {'ugol_p90': round(float(np.percentile(ugol[gladkie], 90)), 3), 'gladkih': int(gladkie.sum())}


# ── камеры и виды ──────────────────────────────────────────────────────────────────────────────────────────
def proekciya(P3, nm, fov, S):
    dirn, up = DIRS[nm]
    f = 0.5 / np.tan(np.radians(fov) / 2)
    back = np.array(dirn, float)
    right = np.cross(up, back)
    right /= np.linalg.norm(right)
    u = np.cross(back, right)
    p = P3 - f * back
    x, y, depth = p @ right, p @ u, -(p @ back)
    ok = depth > 0.05
    d = np.where(ok, depth, 1.0)
    return S / 2 + f * S * x / d, S / 2 - f * S * y / d, depth, ok


def vidimost(C, N, nm, fov, S, P):
    """Грань видна виду: в кадре, ближе всех в своём пикселе (z-буфер по центрам граней, минимум 3×3) и косинус нормали с камерой > vid_cos.
    → (видна, пиксель x, пиксель y, косинус)."""
    from scipy import ndimage
    px, py, depth, ok = proekciya(C, nm, fov, S)
    ix, iy = np.floor(px).astype(int), np.floor(py).astype(int)
    v = ok & (ix >= 0) & (ix < S) & (iy >= 0) & (iy < S)
    cos = N @ np.array(DIRS[nm][0], float)
    zb = np.full(S * S, np.inf)
    flat = np.where(v, iy * S + ix, 0)
    np.minimum.at(zb, flat[v], depth[v])
    zb = ndimage.minimum_filter(zb.reshape(S, S), size=3).reshape(-1)
    vid = v & (depth <= zb[flat] + P['z_dop']) & (cos > P['vid_cos'])
    return vid, np.clip(ix, 0, S - 1), np.clip(iy, 0, S - 1), cos


def chitat_vidy(vidy, S):
    """vidy.zip (или dict {i: bytes|ndarray}) → список 6 RGB uint8 (S×S×3)."""
    from PIL import Image
    out = []
    z = zipfile.ZipFile(vidy) if isinstance(vidy, (str, os.PathLike)) else None
    for i in range(6):
        if z is not None:
            im = Image.open(io.BytesIO(z.read(f'vid{i}.png'))).convert('RGB')
        else:
            v = vidy[i]
            im = Image.fromarray(np.asarray(v, np.uint8)) if not isinstance(v, bytes) else Image.open(io.BytesIO(v)).convert('RGB')
        out.append(np.asarray(im.resize((S, S), Image.Resampling.BILINEAR)))
    return out


def predmet_v_vide(im):
    """Маска предмета: всё, кроме тёмного фона, связного с краем кадра (как r13 fitfov.py)."""
    from scipy import ndimage
    dark = im.astype(int).sum(-1) < 60
    lab, _ = ndimage.label(dark)
    kraj = set(lab[0].tolist()) | set(lab[-1].tolist()) | set(lab[:, 0].tolist()) | set(lab[:, -1].tolist())
    bg = np.isin(lab, [x for x in kraj if x])
    return ~bg


def silhouet(V, nm, fov, S):
    from scipy import ndimage
    px, py, _d, ok = proekciya(V, nm, fov, S)
    ix, iy = px[ok].astype(int), py[ok].astype(int)
    g = (ix >= 0) & (ix < S) & (iy >= 0) & (iy < S)
    mk = np.zeros((S, S), bool)
    mk[iy[g], ix[g]] = True
    mk = ndimage.binary_closing(ndimage.binary_dilation(mk, iterations=1), iterations=2)
    return ndimage.binary_fill_holes(mk)


def podobrat_fov(V, ims, S=256, poryadki=('lr', 'rl'), fovs=None):
    """fov и порядок видов по силуэтам (как r13 fitfov.py): max среднего IoU. ims — 6 RGB (любой размер; уменьшим). → dict(fov, poryadok, iou, iou_po_vidam)."""
    from PIL import Image
    from scipy import ndimage
    if len(V) > 150000:
        V = V[np.random.RandomState(0).choice(len(V), 150000, replace=False)]
    OUT = [predmet_v_vide(np.asarray(Image.fromarray(np.asarray(im)).resize((S, S), Image.Resampling.BILINEAR))) for im in ims]

    def ocenki(names, fov):
        r = []
        for k, nm in enumerate(names):
            mk = silhouet(V, nm, fov, S)
            best = 0.0
            for h in (1, 2, 3, 4, 5, 6):
                d = ndimage.binary_dilation(mk, iterations=h)
                best = max(best, float((d & OUT[k]).sum()) / max(float((d | OUT[k]).sum()), 1))
            r.append(best)
        return r

    res = None
    for on in poryadki:
        names = PORYADKI[on]
        best = (-1.0, None)
        for fov in (fovs if fovs is not None else range(15, 95, 4)):
            s = float(np.mean(ocenki(names, fov)))
            if s > best[0]:
                best = (s, float(fov))
        if fovs is None:
            for fov in np.arange(best[1] - 4, best[1] + 4.01, 1.0):
                s = float(np.mean(ocenki(names, fov)))
                if s > best[0]:
                    best = (s, float(fov))
        po = ocenki(names, best[1])
        cand = dict(fov=best[1], poryadok=on, iou=round(best[0], 3), iou_po_vidam=[round(x, 3) for x in po])
        if res is None or cand['iou'] > res['iou']:
            res = cand
    return res


# ── разбор по видам ────────────────────────────────────────────────────────────────────────────────────────
def plohie_v_vide(im, maska_predmeta, centry, P):
    """Выбросы в PNG вида: пиксель предмета дальше ΔE от смеси цветов материалов (центры — из ТЕКСТУРЫ модели) и окно png_okno px — тоже."""
    from scipy import ndimage
    KO = _ko()
    lab = srgb_v_lab(im)
    m = maska_predmeta.astype(float)
    k = int(P['png_okno'])
    den = np.maximum(ndimage.uniform_filter(m, k), 1e-6)
    sm = np.stack([ndimage.uniform_filter(lab[..., q] * m, k) / den for q in range(3)], -1)
    flat_sm = sm.reshape(-1, 3)
    d_okno = KO.rasstoyanie_do_smesi(flat_sm, centry).reshape(m.shape)
    d_pix = np.linalg.norm(lab.reshape(-1, 1, 3) - centry[None, :, :], axis=2).min(1).reshape(m.shape)
    return (d_pix > P['pyatno_de']) & (d_okno > P['pyatno_de']) & maska_predmeta


def razbor_po_vidam(M, maska, centry, ims, kam, P):
    """Каждая плохая грань → её главный вид (наибольший косинус из видимых) → в PNG этого вида в проекции грани (±proekciya_px) выброс (vid k) или чисто
    (запекание); не видна никому — «скрыто» (запекание). → dict по категориям с долями площади плохих граней и сэмплом координат для кадра."""
    from scipy import ndimage
    S = ims[0].shape[0]
    names = PORYADKI[kam['poryadok']]
    N, A, C = M['N'], M['area'], M['C']
    plohie = np.where(maska)[0]
    glavnyj = np.full(len(plohie), -1)
    luchshij = np.full(len(plohie), -2.0)
    pix = np.zeros((len(plohie), 2), int)
    for k, nm in enumerate(names):
        vid, ix, iy, cos = vidimost(C[plohie], N[plohie], nm, kam['fov'], S, P)
        luchshe = vid & (cos > luchshij)
        glavnyj[luchshe] = k
        luchshij[luchshe] = cos[luchshe]
        pix[luchshe, 0], pix[luchshe, 1] = ix[luchshe], iy[luchshe]
    bad_png = []
    for k in range(6):
        obj = predmet_v_vide(ims[k])
        pb = plohie_v_vide(ims[k], obj, centry, P)
        bad_png.append(ndimage.binary_dilation(pb, iterations=int(P['proekciya_px'])) if P['proekciya_px'] > 0 else pb)
    kat = np.full(len(plohie), 'skryto', dtype=object)
    for k in range(6):
        sel = glavnyj == k
        if sel.any():
            plohoj = bad_png[k][pix[sel, 1], pix[sel, 0]]
            kat[np.where(sel)[0][plohoj]] = f'vid{k}'
            kat[np.where(sel)[0][~plohoj]] = 'zapekanie'
    total = max(float(A[plohie].sum()), 1e-12)
    dol = {}
    for kk in sorted(set(kat.tolist())):
        dol[kk] = round(float(A[plohie][kat == kk].sum()) / total, 4)
    return {'dolya_po_kategoriyam': dol, 'kat': kat, 'plohie': plohie, 'glavnyj': glavnyj, 'pix': pix}


# ── загрузка модели ────────────────────────────────────────────────────────────────────────────────────────
def model_iz_glb(path):
    """GLB (один примитив с UV) → M для diagnoz()."""
    KO = _ko()
    g = KO.zagruzit(path)
    V, F = np.asarray(g['V'], float), np.asarray(g['F'])
    N, A, C = geometriya(V, F)
    prim = g['j']['meshes'][0]['primitives'][0]
    return dict(V=V, F=F, N=N, area=g['area'], C=C, lab=g['lab'], est_normal='NORMAL' in prim['attributes'], bajt=os.path.getsize(path),
                tekstura=list(np.asarray(g['tex']).shape[:2]), granej=int(len(F)), uvc=g.get('uvc'))


def model_iz_massivov(V, F, lab, est_normal=False):
    """Для тестов и своих вызовов: вершины, грани, Lab цвета каждой грани."""
    V, F = np.asarray(V, float), np.asarray(F)
    N, A, C = geometriya(V, F)
    return dict(V=V, F=F, N=N, area=A, C=C, lab=np.asarray(lab, float), est_normal=est_normal, bajt=None, tekstura=None, granej=int(len(F)), uvc=None)


# ── главное ────────────────────────────────────────────────────────────────────────────────────────────────
def nahodka(gde, ocenka, chisla, vid=None, kadr=None):
    d = {'gde': gde, 'dejstvie': DEJSTVIE[gde].format(k=vid) if vid is not None else DEJSTVIE[gde], 'ocenka': round(float(ocenka), 3), 'chisla': chisla}
    if vid is not None:
        d['vid'] = vid
    if kadr:
        d['kadr'] = kadr
    return d


def diagnoz(M, vidy=None, fov=None, poryadok=None, posle=None, P=None):
    """M — модель (model_iz_glb / model_iz_massivov), vidy — vidy.zip или {i: ndarray}, fov/poryadok — камеры, если известны, posle — M того же товара после upak.
    → dict(priznaki, nahodki[…], glavnoe, zametki). Модель не меняется."""
    P = dict(DEFAULTS, **(P or {}))
    otvet = {'priznaki': {}, 'nahodki': [], 'zametki': []}
    maska, centry = maska_plohih(M['lab'], M['area'], M['C'], P)
    dol = dolya(maska, M['area'])
    chisto = dol < P['plohie_min']
    pr = otvet['priznaki']
    pr['plohie_dolya'] = round(dol, 4)
    pr['centry_materialov'] = int(len(centry))
    # 1. форма
    fm = forma_na_golom(M['V'], M['F'], P)
    pr['forma'] = fm
    if fm['volna'] > P['volna'] or fm['dyry'] > P['dyry']:
        fm['proverka'] = 'srabotala'
        otvet['nahodki'].append(nahodka('forma', fm['ocenka'], {'volna': fm['volna'], 'volna_porog': P['volna'], 'dyry': fm['dyry'], 'dyry_porog': P['dyry'], 'kuskov': fm['kuskov']}))
    else:                                                            # «не сработала» ≠ «формы нет»: порог подобран по синтетике, на реальной форме с дефектом не проверен
        fm['proverka'] = 'ne_provereno'
        fm['prichina'] = FORMA_NE_PROVERENO
        otvet['zametki'].append(FORMA_NE_PROVERENO)
    # 5. нормали
    gn = gran_normali(M['V'], M['F'], P)
    pr['normali'] = dict(gn, est_normal=bool(M['est_normal']))
    if not M['est_normal'] and gn['ugol_p90'] > P['norm_ugol']:
        sc = min(1.0, gn['ugol_p90'] / (2 * P['norm_ugol']))
        otvet['nahodki'].append(nahodka('normali', sc if chisto else sc * 0.5, dict(gn, albedo_chistoe=bool(chisto), porog=P['norm_ugol'])))
    # 4. упаковка
    if posle is not None:
        mp, _c = maska_plohih(posle['lab'], posle['area'], posle['C'], P)
        dp = dolya(mp, posle['area'])
        pr['posle_upak'] = {'plohie_dolya': round(dp, 4), 'bylo': round(dol, 4), 'granej': posle.get('granej'), 'bajt': posle.get('bajt'), 'tekstura': posle.get('tekstura')}
        if dp - dol >= P['upak_prirost'] and dp >= P['upak_krat'] * max(dol, 1e-6):
            otvet['nahodki'].append(nahodka('upak', min(1.0, (dp - dol) / (4 * P['upak_prirost'])), {'do': round(dol, 4), 'posle': round(dp, 4), 'prirost_porog': P['upak_prirost']}))
    # 2–3. вид / запекание
    if dol >= P['plohie_min']:
        if vidy is None:
            otvet['nahodki'].append(nahodka('ne_opredeleno', 0.3, {'plohie_dolya': round(dol, 4)}))
        else:
            S = int(P['png_s'])
            ims = chitat_vidy(vidy, S)
            kam = podobrat_fov(M['V'], ims) if fov is None else dict(fov=float(fov), poryadok=poryadok or 'lr', iou=None, iou_po_vidam=None)
            pr['kamery'] = kam
            if kam['iou'] is not None and kam['iou'] < P['kamery_iou_min']:
                otvet['nahodki'].append(nahodka('kamery', 0.4, {'iou': kam['iou'], 'porog': P['kamery_iou_min'], 'plohie_dolya': round(dol, 4)}))
            else:
                rz = razbor_po_vidam(M, maska, centry, ims, kam, P)
                pr['plohie_po_kategoriyam'] = rz['dolya_po_kategoriyam']
                otvet['_razbor'] = rz
                for kk, sh in rz['dolya_po_kategoriyam'].items():
                    if sh < P['kategoriya_min']:
                        continue
                    if kk.startswith('vid'):
                        otvet['nahodki'].append(nahodka('vid', min(1.0, sh), {'dolya_plohih': sh, 'plohie_dolya_modeli': round(dol, 4)}, vid=int(kk[3:])))
                    else:
                        otvet['nahodki'].append(nahodka('zapekanie', min(1.0, sh), {'dolya_plohih': sh, 'kategoriya': kk, 'plohie_dolya_modeli': round(dol, 4)}))
    # «нормали» — главное лишь при чистом альбедо (свет, а не краска); при грязном альбедо стоят после видов/запекания (у сетки Trellis NORMAL нет всегда)
    otvet['nahodki'].sort(key=lambda x: (PRIORITET.index('zapekanie') + 0.5 if x['gde'] == 'normali' and not x['chisla'].get('albedo_chistoe') else PRIORITET.index(x['gde']),
                                         -x['ocenka']))
    otvet['glavnoe'] = otvet['nahodki'][0] if otvet['nahodki'] else None
    if not otvet['nahodki']:
        otvet['zametki'].append('дефекта по этим признакам нет: источник не определён (или дефект вне признаков — смотрит человек)')
    return otvet


# ── кадр-доказательство ────────────────────────────────────────────────────────────────────────────────────
def kadr_dokazatelstvo(M, ims, rz, kam, put, P=None):
    """Лист: 6 видов (512) с точками плохих граней — красные = выброс и в PNG (вид), синие = PNG чист (запекание), белые = скрыты (проекция на главный вид нет)."""
    from PIL import Image, ImageDraw
    S = ims[0].shape[0]
    sheet = Image.new('RGB', (S * 3, S * 2 + 24), (30, 30, 30))
    dr = ImageDraw.Draw(sheet)
    names = PORYADKI[kam['poryadok']]
    for k in range(6):
        x0, y0 = (k % 3) * S, (k // 3) * S + 24
        sheet.paste(Image.fromarray(ims[k]), (x0, y0))
        dr.text((x0 + 4, y0 - 20), f'vid{k} {names[k]}', fill=(255, 255, 255))
        sel = np.where(rz['glavnyj'] == k)[0]
        for j in sel[::max(1, len(sel) // 1500)]:
            x, y = rz['pix'][j]
            c = (255, 0, 0) if rz['kat'][j].startswith('vid') else (60, 120, 255)
            dr.point((x0 + int(x), y0 + int(y)), fill=c)
            dr.point((x0 + int(x) + 1, y0 + int(y)), fill=c)
    sheet.save(put)
    return put


def stroka_main(imya, otv):
    """Итоговая строка в консоль: главное + честная пометка, если форма не проверена."""
    g = otv['glavnoe']
    s = f"{imya} → " + ((g['gde'] + ('' if 'vid' not in g else f" {g['vid']}") + f" · {g['dejstvie']} · {g['ocenka']}") if g else 'источник не найден')
    if otv['priznaki']['forma'].get('proverka') == 'ne_provereno':
        s += ' · форма: не проверено (порог по синтетике)'
    return s


# ── командная строка ───────────────────────────────────────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('glb')
    ap.add_argument('--vidy')
    ap.add_argument('--posle', help='файл того же товара после upak')
    ap.add_argument('--fov', type=float)
    ap.add_argument('--poryadok', choices=['lr', 'rl'])
    ap.add_argument('--out', default='.')
    ap.add_argument('--id', default=None)
    a = ap.parse_args(argv)
    P = dict(DEFAULTS)
    M = model_iz_glb(a.glb)
    pos = model_iz_glb(a.posle) if a.posle else None
    otv = diagnoz(M, a.vidy, a.fov, a.poryadok, pos)
    imya = a.id or os.path.splitext(os.path.basename(os.path.dirname(os.path.abspath(a.glb))) or 'model')[0]
    os.makedirs(a.out, exist_ok=True)
    rz = otv.pop('_razbor', None)
    if rz is not None and a.vidy:
        ims = chitat_vidy(a.vidy, int(P['png_s']))
        p = kadr_dokazatelstvo(M, ims, rz, otv['priznaki']['kamery'], os.path.join(a.out, f'kadr-{imya}.png'))
        for x in otv['nahodki']:
            if x['gde'] in ('vid', 'zapekanie'):
                x['kadr'] = os.path.basename(p)
    otv['model'] = os.path.abspath(a.glb)
    otv['id'] = imya
    with open(os.path.join(a.out, f'brak-{imya}.json'), 'w', encoding='utf-8') as f:
        json.dump(otv, f, ensure_ascii=False, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
    print(stroka_main(imya, otv))
    return 0


if __name__ == '__main__':
    sys.exit(main())
