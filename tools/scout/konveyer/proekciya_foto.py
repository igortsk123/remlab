#!/usr/bin/env python3
"""К5.2 · P3 «краска»: фото → развёртка (UV) покрашенной модели + согласование цвета материала на 360° (план `k5-2-dorabotka-01.md` § P3, план владельца § 5).

Что делает. На СТАРОЙ покрашенной сетке (`k3/<k>.pokr.glb`, в позе камеры графа, до `v_komnatu`) строит две карты в её атласе:
  P — RGB фото, перенесённый в UV; W — доверие 0..1 (видимость по z-буферу × альфа с эрозией и растушёвкой × нормаль к камере (cos ≥ 0,65 полный вес) ×
  разрыв глубины × несовпадение освещения с краской). Потом:
  A. группы материала = части PartLLM, сведённые по цвету исходной текстуры (`shag_cvet.gruppy_materialov` — своей копии нет);
  B. по текселям группы с W > 0,7 — ОДИН робастный сдвиг Lab фото↔краска (`shag_cvet.ogranichit_sdvig`, L ограничена сильнее a*b*);
  C. сдвиг на ВСЮ группу, в том числе сзади (W = 0 там остаётся «гармонизированная генеративная база», не фото);
  D. спереди подмешивание `alpha = 0,8·W` в линейном цвете;
  E. края: растушёвка W по поверхности, отступ вокруг островов закрашивается цветом острова (без белых швов в mip).
Меняется ТОЛЬКО Base Color (`a1_tone.swap_texture`): геометрия, UV, normal, roughness, metallic, альфа — те же байты.

Варианты пробы: A — краска как есть; B — простая проекция (жёсткая маска, без сдвига); C — сдвиг по материалам + подмешивание.
Выключатель: `tools/scout/rules/k5-2.json` → `proekciya_foto` (по умолчанию ВЫКЛ; сам модуль вызывается только явно/шагом `proekciya`).
Камера: граф Pixal3D (куб `preprocess_mesh`, fov 0,1, расстояние по `fill` фото — как `T-20261216-k52-p0/kamera_sverka.py`) + 2D-приведение (масштаб, сдвиг)
по силуэту фото (`registraciya`), потому что рамка графа и фото расходятся на 1–7 px при 512 (P0).
Без CUDA: растеризация — cv2 (painter по глубине, z-буфер float32), барицентрики — numpy.
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(SCOUT, 'salad', 'trellis'), SCOUT, os.path.dirname(os.path.dirname(SCOUT))):
    if _p not in sys.path:
        sys.path.insert(0, _p)

def _pravila() -> dict:
    """Числа проекции — `rules/k5-2.json` → блок `proekciya` (ключи с `_` — пояснения). В коде значений нет."""
    with open(os.path.join(SCOUT, 'rules', 'k5-2.json'), encoding='utf-8') as fh:
        return json.load(fh)


DEFAULTS = {k: v for k, v in _pravila()['proekciya'].items() if not k.startswith('_')}
FOV = DEFAULTS['fov']


# ───────────────────────────── цвет ─────────────────────────────
def srgb_lin(x):
    x = np.asarray(x, np.float32) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def lin_srgb(x):
    x = np.clip(x, 0, 1)
    return (np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055) * 255.0 + 0.5).clip(0, 255).astype(np.uint8)


def _lab(rgb_u8):
    import color_fidelity as CF
    sh = rgb_u8.shape
    return CF.rgb_to_lab(rgb_u8.reshape(-1, 3)).reshape(sh).astype(np.float32)


def _rgb(lab):
    import color_fidelity as CF
    sh = lab.shape
    out, _ = CF.lab_to_rgb(lab.reshape(-1, 3))
    return np.asarray(out).reshape(sh).astype(np.uint8)


# ───────────────────────────── фото и камера ─────────────────────────────
def kadr_foto(rgba_path: str, max_side: int = 2048, pad: float = 1.1):
    """Квадратная вырезка как у графа (`crop_square_rgba`: альфа > 0,8, поле 1,1), но из максимального разрешения. → (RGBA uint8 S×S×4, fill)."""
    from PIL import Image
    im = Image.open(rgba_path).convert('RGBA')
    ms = max(im.size)
    if ms > max_side:
        sc = max_side / ms
        im = im.resize((int(im.width * sc), int(im.height * sc)), Image.Resampling.LANCZOS)
    a = np.asarray(im)[:, :, 3]
    bb = np.argwhere(a > 0.8 * 255)
    x0, y0, x1, y1 = bb[:, 1].min(), bb[:, 0].min(), bb[:, 1].max(), bb[:, 0].max()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    size = int(max(x1 - x0, y1 - y0) * pad)
    X0, Y0 = int(cx - size // 2), int(cy - size // 2)
    cr = im.crop((X0, Y0, X0 + size, Y0 + size))
    arr = np.asarray(cr).copy()
    aa = arr[:, :, 3]
    ys, xs = np.nonzero(aa > 0.8 * 255)
    fill = max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1) / size
    return arr, float(fill)


def kamera_graf(Vn: np.ndarray, fill: float, fov: float = FOV):
    """Куб `preprocess_mesh` (вход УЖЕ нормирован: центр рамки, длинная ось 0,99999). → f, D (кадр 512)."""
    f = 256.0 / math.tan(fov / 2)
    D = f * 0.5 / (fill * 256)
    return f, D


def proekciya(Pn: np.ndarray, f: float, D: float, reg=(1.0, 0.0, 0.0), S: int = 512):
    z = D - Pn[..., 2]
    u = 256 + f * Pn[..., 0] / z
    v = 256 - f * Pn[..., 1] / z
    s, tx, ty = reg
    u = 256 + s * (u - 256) + tx
    v = 256 + s * (v - 256) + ty
    return np.stack([u, v], -1) * (S / 512.0), z


def normirovat(V: np.ndarray) -> np.ndarray:
    lo, hi = V.min(0), V.max(0)
    return (V - (lo + hi) / 2) * (0.99999 / (hi - lo).max())


def _silhuet(xy, F, S, max_faces=150000):
    import cv2
    Ft = F[:: -(-len(F) // max_faces)] if len(F) > max_faces else F
    m = np.zeros((S, S), np.uint8)
    pts = np.round(xy[Ft] * 16).astype(np.int32)
    for t in pts:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0


def registraciya_po_siluetu(Pn, F, f, D, foto_mask512: np.ndarray, S: int = 512):
    """(s, tx, ty) в кадре 512: перебор вокруг рамок. Силуэт растрируется один раз, дальше warpAffine."""
    import cv2
    from scipy.optimize import minimize
    xy, _ = proekciya(Pn, f, D, (1.0, 0, 0), 512)
    m0 = _silhuet(xy, F, 512).astype(np.uint8)
    ph = foto_mask512.astype(bool)

    def iou(p):
        s, tx, ty = math.exp(p[0]), p[1], p[2]
        M = np.array([[s, 0, 256 - 256 * s + tx], [0, s, 256 - 256 * s + ty]], np.float32)
        w = cv2.warpAffine(m0, M, (512, 512), flags=cv2.INTER_LINEAR) > 0
        return 1 - float((w & ph).sum() / max(1, (w | ph).sum()))
    ys, xs = np.nonzero(m0)
    yp, xp = np.nonzero(ph)
    s0 = math.sqrt(((xp.max() - xp.min() + 1) * (yp.max() - yp.min() + 1)) / ((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)))
    x0 = [math.log(s0), ((xp.min() + xp.max()) - (xs.min() + xs.max())) / 2 - 0.0, ((yp.min() + yp.max()) - (ys.min() + ys.max())) / 2]
    iou0 = 1 - iou([0.0, 0.0, 0.0])
    r = minimize(iou, x0, method='Powell', options={'xtol': 0.05, 'ftol': 1e-5, 'maxiter': 400})
    return (math.exp(r.x[0]), float(r.x[1]), float(r.x[2])), {'iou_do': round(iou0, 4), 'iou_posle': round(1 - float(r.fun), 4)}


# ───────────────────────────── растр: z-буфер и текселя ─────────────────────────────
def zbufer(xy, z, F, S):
    """Painter по глубине грани: дальние первыми; в буфере — глубина центра ближней грани (float32), 1e9 — пусто."""
    import cv2
    zf = z[F].mean(1).astype(np.float32)
    order = np.argsort(-zf)
    pts = np.round(xy[F[order]] * 16).astype(np.int32)
    zs = zf[order]
    zb = np.full((S, S), 1e9, np.float32)
    for k in range(len(order)):
        cv2.fillConvexPoly(zb, pts[k], float(zs[k]), lineType=cv2.LINE_8, shift=4)
    return zb


def karta_granej_uv(uv_px, F, H, W):
    """Номер грани на каждом текселе атласа (−1 — отступ)."""
    import cv2
    tris = np.round(uv_px[F] * 16).astype(np.int32)
    idm = np.zeros((H, W, 3), np.uint8)
    for k in range(len(F)):
        i = k + 1
        cv2.fillConvexPoly(idm, tris[k], (i & 255, (i >> 8) & 255, (i >> 16) & 255), lineType=cv2.LINE_8, shift=4)
    return (idm[..., 0].astype(np.int64) | (idm[..., 1].astype(np.int64) << 8) | (idm[..., 2].astype(np.int64) << 16)) - 1


def _bary(uv_px, F, f, xs, ys):
    a, b, c = uv_px[F[f, 0]], uv_px[F[f, 1]], uv_px[F[f, 2]]
    px, py = xs + 0.5, ys + 0.5
    v0, v1 = b - a, c - a
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    ok = np.abs(den) > 1e-9
    den = np.where(ok, den, 1.0)
    v2x, v2y = px - a[:, 0], py - a[:, 1]
    u = (v2x * v1[:, 1] - v1[:, 0] * v2y) / den
    v = (v0[:, 0] * v2y - v2x * v0[:, 1]) / den
    w = 1 - u - v
    B = np.stack([w, u, v], 1)
    B = np.clip(B, 0, None)
    B /= np.maximum(B.sum(1, keepdims=True), 1e-9)
    B[~ok] = 1 / 3
    return B


def karty_pw(glb: str, rgba: str, P: dict | None = None) -> dict:
    """P, W и служебные слои в атласе покрашенной сетки. Не пишет файлов."""
    import cv2
    from scipy import ndimage
    import color_fidelity as CF
    P = {**DEFAULTS, **(P or {})}
    j, binc, ii, tex, V, F, uvc = CF.load_glb(glb)
    import a1_tone as A
    prim = j['meshes'][0]['primitives'][0]
    uv = A.accessor_array(j, binc, prim['attributes']['TEXCOORD_0']).astype(np.float64)
    H, Wd = tex.shape[:2]
    uv_px = uv * np.array([Wd, H])
    Vn = normirovat(V)
    foto, fill = kadr_foto(rgba)
    S = foto.shape[0]
    f, D = kamera_graf(Vn, fill, P['fov'])
    fm512 = cv2.resize((foto[:, :, 3] > 0.8 * 255).astype(np.uint8) * 255, (512, 512), interpolation=cv2.INTER_AREA) > 127
    reg, regi = (1.0, 0.0, 0.0), {}
    if P['registraciya'] == 'ramka':
        reg, regi = registraciya_po_siluetu(Vn, F, f, D, fm512)
    xy, z = proekciya(Vn, f, D, reg, S)
    zb = zbufer(xy, z, F, S)
    fid = karta_granej_uv(uv_px, F, H, Wd)
    ys, xs = np.nonzero(fid >= 0)
    fi = fid[ys, xs]
    n = len(fi)
    Bc = np.zeros((n, 3), np.float32)
    CH = 600000
    pxy = np.zeros((n, 2), np.float32)
    zt = np.zeros(n, np.float32)
    cosv = np.zeros(n, np.float32)
    for a0 in range(0, n, CH):
        sl = slice(a0, a0 + CH)
        Bw = _bary(uv_px, F, fi[sl], xs[sl].astype(np.float64), ys[sl].astype(np.float64))
        p3 = (Bw[:, :1] * Vn[F[fi[sl], 0]] + Bw[:, 1:2] * Vn[F[fi[sl], 1]] + Bw[:, 2:3] * Vn[F[fi[sl], 2]])
        q, zz = proekciya(p3, f, D, reg, S)
        pxy[sl], zt[sl] = q, zz
        nr = np.cross(Vn[F[fi[sl], 1]] - Vn[F[fi[sl], 0]], Vn[F[fi[sl], 2]] - Vn[F[fi[sl], 0]])
        nr /= np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-12)
        tc = np.array([0.0, 0.0, D]) - p3
        tc /= np.linalg.norm(tc, axis=1, keepdims=True)
        cosv[sl] = np.abs((nr * tc).sum(1))
    # видимость
    zmin3 = cv2.erode(zb, np.ones((3, 3), np.uint8))
    zfin = np.where(zb < 1e8, zb, np.nan)
    zmx = cv2.dilate(np.where(zb < 1e8, zb, -1e9).astype(np.float32), np.ones((5, 5), np.uint8))
    zmn = cv2.erode(np.where(zb < 1e8, zb, 1e9).astype(np.float32), np.ones((5, 5), np.uint8))
    jump = ((zmx - zmn) > P['razryv_glubiny']) & (zb < 1e8)
    jump = cv2.dilate(jump.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    ix = np.clip(np.round(pxy[:, 0] - 0.5).astype(int), 0, S - 1)
    iy = np.clip(np.round(pxy[:, 1] - 0.5).astype(int), 0, S - 1)
    inside = (pxy[:, 0] >= 0) & (pxy[:, 0] < S) & (pxy[:, 1] >= 0) & (pxy[:, 1] < S)
    vis = inside & (zt <= zmin3[iy, ix] + P['zbuf_tol'])
    w_depth = np.where(jump[iy, ix], 0.0, 1.0).astype(np.float32)
    # альфа: расстояние до края предмета на кадре фото
    k1024 = S / 1024.0
    ad = ndimage.distance_transform_edt(foto[:, :, 3] > 127).astype(np.float32)
    w_a = np.clip((ad - P['alpha_erode_px'] * k1024) / (P['alpha_feather_px'] * k1024), 0, 1)
    mapx = np.zeros((H, Wd), np.float32)
    mapy = np.zeros((H, Wd), np.float32)
    mapx[ys, xs] = pxy[:, 0] - 0.5
    mapy[ys, xs] = pxy[:, 1] - 0.5
    w_alpha = cv2.remap(w_a, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)[ys, xs]
    w_cos = np.clip((cosv - P['cos_zero']) / (P['cos_full'] - P['cos_zero']), 0, 1)
    w_cos = w_cos * w_cos * (3 - 2 * w_cos)
    W0 = (vis.astype(np.float32) * w_cos * w_alpha * w_depth).astype(np.float32)
    # цвет фото на текселях
    prgb = foto[:, :, :3]
    Pimg = cv2.remap(np.ascontiguousarray(prgb), mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    Pimg[fid < 0] = 0
    W0img = np.zeros((H, Wd), np.float32)
    W0img[ys, xs] = W0
    vimg = np.zeros((H, Wd), bool)
    vimg[ys, xs] = vis
    cimg = np.zeros((H, Wd), np.float32)
    cimg[ys, xs] = cosv
    if P.get('po_granyam', 1):
        # Просмотрщик берёт цвет грани в тексele её центра (floor(uv·размер)), а этот тексель по карте граней часто принадлежит ДРУГОЙ грани (грани ≈ 2–3 тексела,
        # границы закрашены вторым) — фото и вес в нём были из чужого места: на ящиках стола крапина. Считаем фото и вес в центре самой грани и пишем в тот тексель.
        cen = Vn[F].mean(1)
        nrf = np.cross(Vn[F[:, 1]] - Vn[F[:, 0]], Vn[F[:, 2]] - Vn[F[:, 0]])
        nrf /= np.maximum(np.linalg.norm(nrf, axis=1, keepdims=True), 1e-12)
        qf, zf = proekciya(cen, f, D, reg, S)
        tcf = np.array([0.0, 0.0, D]) - cen
        tcf /= np.linalg.norm(tcf, axis=1, keepdims=True)
        cosf = np.abs((nrf * tcf).sum(1))
        ixf = np.clip(np.round(qf[:, 0] - 0.5).astype(int), 0, S - 1)
        iyf = np.clip(np.round(qf[:, 1] - 0.5).astype(int), 0, S - 1)
        insf = (qf[:, 0] >= 0) & (qf[:, 0] < S) & (qf[:, 1] >= 0) & (qf[:, 1] < S)
        visf = insf & (zf <= zmin3[iyf, ixf] + P['zbuf_tol'])
        nf = len(qf)
        LW = 1024
        pad = (-nf) % LW
        def _rm(img, borderMode, bv=0):
            mxx = np.pad((qf[:, 0] - 0.5).astype(np.float32), (0, pad)).reshape(-1, LW)
            myy = np.pad((qf[:, 1] - 0.5).astype(np.float32), (0, pad)).reshape(-1, LW)
            r = cv2.remap(img, mxx, myy, cv2.INTER_LINEAR, borderMode=borderMode, borderValue=bv)
            return r.reshape(-1, *r.shape[2:])[:nf]
        wal = _rm(w_a, cv2.BORDER_CONSTANT)
        wcs = np.clip((cosf - P['cos_zero']) / (P['cos_full'] - P['cos_zero']), 0, 1)
        wcs = wcs * wcs * (3 - 2 * wcs)
        wdp = np.where(jump[iyf, ixf], 0.0, 1.0).astype(np.float32)
        w0f = (visf.astype(np.float32) * wcs * wal * wdp).astype(np.float32)
        pf = _rm(np.ascontiguousarray(prgb), cv2.BORDER_REPLICATE).astype(np.float32)
        tx = np.clip((uvc[:, 0] * Wd).astype(int), 0, Wd - 1)
        ty = np.clip((uvc[:, 1] * H).astype(int), 0, H - 1)
        flat = ty * Wd + tx
        cn = np.bincount(flat, minlength=H * Wd).astype(np.float32)
        got = np.nonzero(cn > 0)[0]
        gy, gx = got // Wd, got % Wd
        W0img[gy, gx] = (np.bincount(flat, weights=w0f, minlength=H * Wd)[got] / cn[got]).astype(np.float32)
        for c in range(3):
            Pimg[gy, gx, c] = np.clip(np.round(np.bincount(flat, weights=pf[:, c], minlength=H * Wd)[got] / cn[got]), 0, 255).astype(Pimg.dtype)
        vimg[gy, gx] = (np.bincount(flat, weights=visf.astype(np.float32), minlength=H * Wd)[got] / cn[got]) > 0.5
        cimg[gy, gx] = (np.bincount(flat, weights=cosf, minlength=H * Wd)[got] / cn[got]).astype(np.float32)
        cover_f = np.zeros((H, Wd), bool)
        cover_f[gy, gx] = True
        fid = np.where(cover_f & (fid < 0), 0, fid)            # тексель, который читает грань, — покрытый (у граней-осколков дыры карты граней — не дыры для просмотрщика)
    return {'j': j, 'binc': binc, 'tex': tex, 'V': V, 'F': F, 'uvc': uvc, 'uv': uv, 'fid': fid, 'P': Pimg, 'W0': W0img, 'vis': vimg, 'cos': cimg,
            'foto': foto, 'S': S, 'fill': fill, 'reg': reg, 'reg_info': regi, 'cover': fid >= 0, 'pxy': pxy, 'xs': xs, 'ys': ys, 'zb': zb}


# ───────────────────────────── материалы и сдвиг ─────────────────────────────
def gruppy_tekselej(glb: str, chasti: dict | None, tex, uvc, F, P: dict | None = None):
    """Тексель → номер группы материала (−1 — без группы). Части PartLLM → `shag_cvet.gruppy_materialov`. Нет частей — весь предмет одна группа."""
    import shag_cvet as SC
    H, Wd = tex.shape[:2]
    if not chasti:
        return np.zeros((H, Wd), np.int32), [{'группа': 0, 'части': ['весь предмет'], 'доля': 1.0}], {}
    import cv2
    S = min(max(H, Wd), 2048)
    names = json.load(open(chasti['names'], encoding='utf-8'))
    atlas, lab_f, uniq = SC.atlas_chastei(chasti['mesh'], np.load(chasti['faces']), S, H, Wd, uvc)
    atlas_t = cv2.resize(atlas.astype(np.uint8), (Wd, H), interpolation=cv2.INTER_NEAREST).astype(np.int32) if (S, S) != (H, Wd) else atlas
    NP = len(uniq)
    cnt = np.bincount(atlas_t.ravel(), minlength=NP)
    share = [float(cnt[p] / atlas_t.size) for p in range(NP)]
    nmx = [str(names.get(str(uniq[p]), uniq[p])) for p in range(NP)]
    tex_lab = _lab(tex)
    mean_lab = [tex_lab[atlas_t == p].mean(0) if cnt[p] else np.zeros(3) for p in range(NP)]
    gm = SC.gruppy_materialov(mean_lab, share, nmx, P)
    gmap = np.full(NP, -1, np.int32)
    inf = []
    for g, ps in enumerate(gm['группы']):
        for p in ps:
            gmap[p] = g
        inf.append({'группа': g, 'части': [nmx[p] for p in ps], 'доля': round(sum(share[p] for p in ps), 4)})
    return gmap[atlas_t], inf, gm['без_сдвига']


def sdvigi_grupp(B_lab, P_lab, W0, gmap, ngr, P):
    """Один робастный сдвиг Lab на группу по текселям W0 > w_vysokij. → [(dL,da,db)], инфо."""
    import shag_cvet as SC
    dels, info = [], []
    for g in range(ngr):
        m = (gmap == g) & (W0 > P['w_vysokij'])
        nm = int(m.sum())
        if nm < P['min_tekseley']:
            dels.append(np.zeros(3, np.float32))
            info.append({'тексели_W': nm, 'сдвиг': [0, 0, 0], 'почему': 'нет надёжных образцов'})
            continue
        mb, mp = np.median(B_lab[m], axis=0), np.median(P_lab[m], axis=0)
        # устойчивость: выбросы по расстоянию до медианы разности
        d = P_lab[m] - B_lab[m]
        med = np.median(d, axis=0)
        mad = np.median(np.abs(d - med), axis=0) + 1e-3
        keep = (np.abs(d - med) <= 3.5 * 1.4826 * mad).all(1)
        if keep.sum() >= P['min_tekseley'] // 2:
            mb, mp = np.median(B_lab[m][keep], axis=0), np.median(P_lab[m][keep], axis=0)
        sd, fl = SC.ogranichit_sdvig(mp, mb, {k: P[k] for k in ('dl_max', 'dl_max_vverh', 'ab_max', 'sat_max', 'hue_max_deg', 'chroma_min')})
        dels.append(np.asarray(sd, np.float32))
        info.append({'тексели_W': nm, 'сдвиг': [round(float(x), 1) for x in sd], 'обрезано': fl, 'фото_Lab': [round(float(x), 1) for x in mp], 'краска_Lab': [round(float(x), 1) for x in mb]})
    return dels, info


# ───────────────────────────── варianты ─────────────────────────────
def vykhod_otstup(newtex, base, cover, px):
    """Тексели вне граней в пределах px от острова получают цвет ближайшего текселя острова (mip без белых швов)."""
    from scipy import ndimage
    d, (iy, ix) = ndimage.distance_transform_edt(~cover, return_indices=True)
    out = base.copy()
    out[cover] = newtex[cover]
    near = (~cover) & (d <= px)
    out[near] = newtex[iy[near], ix[near]]
    return out


def zakryt_dyry(Pimg, W0, cover, P):
    """Мелкие дыры растра (чёрные тексели, где фото не попало, среди валидных): закрыть морфологией и залить цветом P/весом W соседей —
    иначе в дырах остаётся база, а вокруг подмешано фото: крапина. → (P, W0, доля закрытых от валидных)."""
    import cv2
    r = int(P['dyry_px'])
    if r <= 0:
        return Pimg, W0, 0.0
    m = ((W0 > 0.05) & cover).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    dyra = (cv2.morphologyEx(m, cv2.MORPH_CLOSE, k) > 0) & (m == 0) & cover
    if not dyra.any():
        return Pimg, W0, 0.0
    mf = m.astype(np.float32)
    s = P['dyry_sigma']
    den = np.maximum(cv2.GaussianBlur(mf, (0, 0), s), 1e-3)
    P2, W2 = Pimg.copy(), W0.copy()
    for c in range(3):
        P2[..., c][dyra] = np.clip(cv2.GaussianBlur(Pimg[..., c].astype(np.float32) * mf, (0, 0), s) / den, 0, 255)[dyra].astype(P2.dtype)
    W2[dyra] = (cv2.GaussianBlur(W0 * mf, (0, 0), s) / den)[dyra]
    return P2, W2, float(dyra.sum() / max(1, m.sum()))


def filtr_dispersii(W, P_lab, W0, P):
    """Локальная дисперсия фото-карты (Lab, окно sigma): выше `disp_max` — шум/край чужого предмета, вес гасится до 0 за `disp_spad`.
    → (W, доля отсечённых от валидных). Волокно дерева (sd ≈ 6–11) под порогом."""
    import cv2
    if P['disp_max'] <= 0:
        return W, 0.0
    m = (W0 > 0.05).astype(np.float32)
    s = P['disp_sigma']
    mm = np.maximum(cv2.GaussianBlur(m, (0, 0), s), 1e-3)
    var = np.zeros(m.shape, np.float32)
    for c in range(3):
        x = P_lab[..., c].astype(np.float32)
        mu = cv2.GaussianBlur(x * m, (0, 0), s) / mm
        var += np.maximum(cv2.GaussianBlur(x * x * m, (0, 0), s) / mm - mu * mu, 0)
    sd = np.sqrt(var)
    plohoj = np.clip((sd - P['disp_max']) / max(P['disp_spad'], 1e-3), 0, 1)
    plohoj = np.maximum(plohoj, cv2.dilate(plohoj, np.ones((3, 3), np.uint8)))
    dolya = float(((plohoj > 0.5) & (m > 0)).sum() / max(1, (m > 0).sum()))
    return W * (1.0 - plohoj), dolya


def rastushevka_kraya(W, cover, P):
    """Край области подмешивания (граница W > 0.05 внутри покрытой развёртки) — плавно за `kraj_px` текселей (smoothstep): без квадрата-заплаты.
    Границу острова развёртки краем не считаем."""
    import cv2
    px = P['kraj_px']
    if px <= 0:
        return W
    kraj = (cover & (W <= 0.05)).astype(np.uint8)
    mn = int(P.get("kraj_min_plosh", 0))
    if mn > 0 and kraj.any():                              # мелкие дырки веса (крапина) краем не считаем — иначе каждая растушёвывается в пятно
        n, lab, st, _c = cv2.connectedComponentsWithStats(kraj, connectivity=8)
        malo = np.nonzero(st[:, cv2.CC_STAT_AREA] < mn)[0]
        kraj[np.isin(lab, malo[malo > 0])] = 0
    if not kraj.any() or not (W > 0.05).any():
        return W
    d = cv2.distanceTransform(1 - kraj, cv2.DIST_L2, 5)
    t = np.clip(d / px, 0, 1)
    return W * (t * t * (3 - 2 * t))


def sosedi_granej(V, F):
    """Разреженная матрица смежности граней по общему ребру (вершины сварены по положению — швы развёртки не разрывают сетку)."""
    from scipy import sparse
    key = np.round(V.astype(np.float64) * 1e5).astype(np.int64)
    _, vid = np.unique(key, axis=0, return_inverse=True)
    vid = np.asarray(vid).reshape(-1)
    f = vid[F]
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    nf = len(F)
    fi = np.tile(np.arange(nf), 3)
    e.sort(axis=1)
    k = e[:, 0].astype(np.int64) * (int(vid.max()) + 1) + e[:, 1]
    o = np.argsort(k, kind='stable')
    k, fi = k[o], fi[o]
    same = np.nonzero(k[1:] == k[:-1])[0]
    a, b = fi[same], fi[same + 1]
    ok = a != b
    a, b = a[ok], b[ok]
    return sparse.coo_matrix((np.ones(len(a) * 2, np.float32), (np.concatenate([a, b]), np.concatenate([b, a]))), shape=(nf, nf)).tocsr()


def gladko_popravku_po_granyam(texC, tex, K, P):
    """Поправка цвета (C − исходная) — один цвет на грань (тексель её центра, как берёт просмотрщик) и сглажена по соседним граням СЕТКИ `graf_iter` раз,
    затем записана в тексели, которые эти грани читают. Развёртка из осколков (ящики стола): соседний тексель — чужая грань, поэтому крапину не убрать
    ни растушёвкой, ни дисперсией в текселях; сосед по сетке — настоящий. Исходная текстура и тексели без поправки не трогаются (байты). → texC."""
    n = int(P['graf_iter'])
    if n <= 0:
        return texC
    H, Wd = tex.shape[:2]
    uvc = K['uvc']
    ix = np.clip((uvc[:, 0] * Wd).astype(int), 0, Wd - 1)                # так же берёт цвет грани просмотрщик/мерка (color_fidelity.face_colors)
    iy = np.clip((uvc[:, 1] * H).astype(int), 0, H - 1)
    D = texC[iy, ix].astype(np.float32) - tex[iy, ix].astype(np.float32)
    if not np.abs(D).any():
        return texC
    A = sosedi_granej(K['V'], K['F'])
    deg = (np.asarray(A.sum(1)).reshape(-1) + 1.0)[:, None].astype(np.float32)
    for _ in range(n):
        D = (D + A @ D) / deg
    flat = iy * Wd + ix
    cnt = np.bincount(flat, minlength=H * Wd).astype(np.float32)
    got = np.nonzero(cnt > 0)[0]
    out = texC.copy()
    ys, xs = got // Wd, got % Wd
    for c in range(3):
        s = np.bincount(flat, weights=D[:, c], minlength=H * Wd)[got].astype(np.float32) / cnt[got]
        out[ys, xs, c] = np.clip(np.round(tex[ys, xs, c].astype(np.float32) + s), 0, 255).astype(texC.dtype)
    return out


def _kontekst_3d(tex, texC, K, gmap, ngr, P):
    """Общее для «только цвет»: поправка к краске (Lab, C − исходная) в центрах граней, основной материал каждой группы (оттенок в пределах `yark_ab` от медианного; другой материал — ножки —
    не трогается) и гауссово сглаживание по ТРЁХМЕРНОЙ сетке (σ в долях диагонали габарита предмета, по центрам граней: осколочная развёртка не мешает)."""
    from scipy.ndimage import gaussian_filter
    H, Wd = tex.shape[:2]
    ix = np.clip((K['uvc'][:, 0] * Wd).astype(int), 0, Wd - 1)
    iy = np.clip((K['uvc'][:, 1] * H).astype(int), 0, H - 1)
    lab0 = _lab(tex)[iy, ix].astype(np.float64)
    D = _lab(texC)[iy, ix].astype(np.float64) - lab0
    g = gmap[iy, ix]
    Pc = K['V'][K['F']].mean(1).astype(np.float64)
    diag = float(np.linalg.norm(Pc.max(0) - Pc.min(0)))
    mains = []
    if diag > 0:
        for gi in range(ngr):
            fg = g == gi
            if int(fg.sum()) < 50:
                continue
            med = np.median(lab0[fg][:, 1:], axis=0)
            main = fg & (np.linalg.norm(lab0[:, 1:] - med, axis=1) <= P['yark_ab'])
            if int(main.sum()) >= 50:
                mains.append(main)
        cell = P['tolko_cvet_cell'] * diag
        idx = np.floor((Pc - Pc.min(0)) / cell).astype(int) + 1
        shp = idx.max(0) + 3
        flat = np.ravel_multi_index(idx.T, shp)
        nc = int(np.prod(shp))

    def sglad(X, w, sg):
        """взвешенное среднее X (n,k) гауссом σ = sg·диагональ; значение — в ячейке каждой грани"""
        cs = gaussian_filter(np.bincount(flat, weights=w, minlength=nc).reshape(shp), sg * diag / cell, mode='constant').reshape(-1)[flat]
        out = np.zeros_like(X)
        for c in range(X.shape[1]):
            sc = gaussian_filter(np.bincount(flat, weights=X[:, c] * w, minlength=nc).reshape(shp), sg * diag / cell, mode='constant').reshape(-1)[flat]
            out[:, c] = np.where(cs > 1e-6, sc / np.maximum(cs, 1e-6), 0.0)
        return out
    return ix, iy, lab0, D, mains, sglad


def tolko_cvet(texC, tex, K, gmap, ngr, P, W0=None):
    """Мягкое: фото несёт цвет, а не свет (стул Лион, директор 17.12: складки и блики фото «переехали» в текстуру — спинка и сиденье в полосах, хуже краски; вырез узкой полосы частот
    не помог — у складок спектр широкий). Поправка к краске по основному материалу каждой группы сглаживается целиком (`tolko_cvet_sigma`): остаётся оттенок и крупная яркость, деталей и
    высоких частот фото нет — мелкую фактуру ворса даёт сама краска. Включает `run` для мягких ролей (`myagkie_roli`); у корпусных и столов швы и ручки фасада нужны, там не вызывается.
    Заодно снимает запечённую тень краски (`yark_*`, по граням). Пишет в тексели центров граней (их читает просмотрщик и мерка). → (texC, доля граней основного материала, среднее |снятое| L, доля граней, где снято, σ_L мелких деталей поправки до и после)."""
    if not P['tolko_cvet']:
        return texC, 0.0, 0.0, 0.0, 0.0, 0.0
    ix, iy, lab0, D, mains, sglad = _kontekst_3d(tex, texC, K, gmap, ngr, P)
    if not mains:
        return texC, 0.0, 0.0, 0.0, 0.0, 0.0
    H, Wd = tex.shape[:2]
    new = D.copy()
    sel = np.zeros(len(D), bool)
    snyato, hf_do, hf_posle = [], [], []
    for main in mains:
        w = main.astype(np.float64)
        new[main] = sglad(D, w, P['tolko_cvet_sigma'])[main]
        sel |= main
        sp = P['tolko_cvet_sigma_proverka']                  # автопроверка: σ яркости мелких деталей поправки (мельче sp) — до и после сглаживания
        hf_do.append(float((D[:, 0] - sglad(D[:, :1], w, sp)[:, 0])[main].std()))
        hf_posle.append(float((new[:, 0] - sglad(new[:, :1], w, sp)[:, 0])[main].std()))
        if P['yark_k'] > 0:                                   # запечённая тень краски (выравнивание яркости) — только у мягкого и по граням (у корпусного внутренняя тень настоящая: проверка 17.12, шкаф)
            Lc = (lab0[:, 0] + new[:, 0])[:, None]
            low = sglad(Lc, w, P['yark_sigma3d'])[:, 0]
            ref = main & (W0[iy, ix] > P['w_vysokij']) if W0 is not None else main       # эталон — по граням с надёжным фото
            if int(ref.sum()) < 50:
                ref = main
            d = np.clip(low - float(np.median(Lc[ref, 0])), -P['yark_max'], P['yark_max']) * P['yark_k']
            d = np.where(np.abs(d) >= 0.5, d, 0.0)
            new[main, 0] -= d[main]
            snyato.append(np.abs(d[main]))
    rgb = _rgb((lab0 + new)[sel].astype(np.float32))
    fl = iy[sel] * Wd + ix[sel]
    cnt = np.bincount(fl, minlength=H * Wd).astype(np.float32)
    got = np.nonzero(cnt > 0)[0]
    ys, xs = got // Wd, got % Wd
    out = texC.copy()
    for c in range(3):
        sm = np.bincount(fl, weights=rgb[:, c].astype(np.float64), minlength=H * Wd)[got].astype(np.float32) / cnt[got]
        out[ys, xs, c] = np.clip(np.round(sm), 0, 255).astype(texC.dtype)
    sn = np.concatenate(snyato) if snyato else np.zeros(1)
    return (out, float(sel.mean()), float(sn[sn > 0].mean()) if (sn > 0).any() else 0.0, float((sn > 0).sum() / max(1, len(D))), max(hf_do), max(hf_posle))


def vorota_po_granyam(P_lab, Bh_lab, W0, cover, K, P):
    """Ворота «цвет фото далёк от краски» — по граням СЕТКИ, а не по текселям. У развёртки-осколков соседний тексель — чужая грань, и решение по текселю на плоской
    однотонной панели (ящики стола) рваное: крапина, C хуже A (директор 17.12). Здесь: плохая грань = ΔE между фото и краской в её тексele > `gate_dE`; доля плохих среди
    видимых соседей (сглаживание по смежности граней `gate_graf_iter` раз) ниже `gate_dolya_nizhe` — ворота открыты, выше на `gate_dolya_shirina` — закрыты, между — плавно.
    Грань целиком идёт или не идёт: панель красится ровно. → (W0 после ворот, доля отсечённых от видимых)."""
    n = int(P['gate_graf_iter'])
    H, Wd = W0.shape
    uvc, F, V = K['uvc'], K['F'], K['V']
    tx = np.clip((uvc[:, 0] * Wd).astype(int), 0, Wd - 1)
    ty = np.clip((uvc[:, 1] * H).astype(int), 0, H - 1)
    w0f = W0[ty, tx]
    vw = (w0f > 0.05).astype(np.float32)
    bad = ((np.linalg.norm(P_lab[ty, tx] - Bh_lab[ty, tx], axis=-1) > P['gate_dE']) & (w0f > 0.05)).astype(np.float32)
    A = sosedi_granej(V, F)
    num, den = bad.copy(), vw.copy()
    for _ in range(n):
        num = num + A @ num
        den = den + A @ den
        s = np.maximum(den.max(), 1e-6)
        num, den = num / s, den / s                         # масштаб — только чтобы числа не росли; доля = num/den
    frac = num / np.maximum(den, 1e-6)
    frac = np.where(den > 1e-6, frac, 0.0)
    m_f = (1.0 - np.clip((frac - P['gate_dolya_nizhe']) / max(P['gate_dolya_shirina'], 1e-3), 0, 1)).astype(np.float32)
    fid = K['fid']
    mimg = np.ones((H, Wd), np.float32)
    ok = fid >= 0
    mimg[ok] = m_f[fid[ok]]
    flat = ty * Wd + tx
    cn = np.bincount(flat, minlength=H * Wd).astype(np.float32)
    got = np.nonzero(cn > 0)[0]
    mimg[got // Wd, got % Wd] = (np.bincount(flat, weights=m_f, minlength=H * Wd)[got] / cn[got]).astype(np.float32)
    return W0 * mimg, float((m_f[vw > 0] < 0.5).mean()) if (vw > 0).any() else 0.0


def varianty(K: dict, chasti: dict | None, glb: str, P: dict | None = None) -> dict:
    """→ {'B': tex_B, 'C': tex_C, 'gruppy': [...], 'chisla': {...}}; A = исходная текстура."""
    from scipy import ndimage
    import cv2
    P = {**DEFAULTS, **(P or {})}
    tex, cover, W0, Pimg, vis = K['tex'], K['cover'], K['W0'], K['P'], K['vis']
    H, Wd = tex.shape[:2]
    # B — простая проекция: жёсткая маска без сдвига и растушёвки
    mB = (W0 > 0.5) & cover
    texB = tex.copy()
    texB[mB] = Pimg[mB]
    texB = vykhod_otstup(texB, tex, cover, P['otstup_px'])
    # C
    gmap, ginf, bez = gruppy_tekselej(glb, chasti, tex, K['uvc'], K['F'], P)
    ngr = len(ginf)
    Pimg, W0, dyr_dolya = zakryt_dyry(Pimg, W0, cover, P)
    B_lab, P_lab = _lab(tex), _lab(Pimg)
    dels, sinf = sdvigi_grupp(B_lab, P_lab, W0, gmap, ngr, P)
    Bh_lab = B_lab.copy()
    for g in range(ngr):
        m = (gmap == g) & cover
        if np.abs(dels[g]).max() > 0:
            Bh_lab[m] += dels[g]
    Bh_lab[..., 0] = np.clip(Bh_lab[..., 0], 0, 100)
    Bh = tex.copy()                                   # группа без сдвига (или тексели вне групп) — цвет краски БАЙТ В БАЙТ, без круга Lab→RGB (округление ±1)
    for g in range(ngr):
        if np.abs(dels[g]).max() > 0:
            mg = (gmap == g) & cover
            Bh[mg] = _rgb(Bh_lab[mg])
    # остаток освещения: фото против гармонизированной базы (низкая частота)
    sg = P['ostatok_sigma']
    dl = np.where(W0 > 0.05, P_lab[..., 0] - Bh_lab[..., 0], 0).astype(np.float32)
    ww = (W0 > 0.05).astype(np.float32)
    num = cv2.GaussianBlur(dl * ww, (0, 0), sg)
    den = cv2.GaussianBlur(ww, (0, 0), sg)
    rl = np.abs(num / np.maximum(den, 1e-3))
    w_res = np.clip(1 - (rl - P['ostatok_l']) / P['ostatok_spad'], 0, 1)
    gate_dolya = 0.0
    W0g = W0
    if P.get('gate_dE', 0) > 0 and P.get('gate_po_granyam', 0):
        W0g, gate_dolya = vorota_po_granyam(P_lab, Bh_lab, W0, cover, K, P)
    elif P.get('gate_dE', 0) > 0:
        Pb = cv2.GaussianBlur(P_lab, (0, 0), P['gate_sigma'])
        Bb = cv2.GaussianBlur(Bh_lab, (0, 0), P['gate_sigma'])
        bad = ((np.linalg.norm(Pb - Bb, axis=-1) > P['gate_dE']) & (W0 > 0.05)).astype(np.uint8)
        k = 2 * int(P['gate_dilate']) + 1
        bad = cv2.dilate(bad, np.ones((k, k), np.uint8)).astype(np.float32)
        W0g = W0 * (1.0 - bad)
        gate_dolya = float(((bad > 0) & (W0 > 0.05)).sum() / max(1, (W0 > 0.05).sum()))
    W = W0g * w_res
    W, shum_dolya = filtr_dispersii(W, P_lab, W0, P)
    W = cv2.GaussianBlur(W * cover, (0, 0), P['w_sigma']) / np.maximum(cv2.GaussianBlur(cover.astype(np.float32), (0, 0), P['w_sigma']), 1e-3)
    W = np.clip(W, 0, 1) * cover
    W = rastushevka_kraya(W, cover, P)
    al = (P['alpha_smes'] * W)[..., None]
    out_lin = (1 - al) * srgb_lin(Bh) + al * srgb_lin(Pimg)
    texC = lin_srgb(out_lin)
    texC = np.where((al > 0)[..., :1] if al.ndim == 3 else (al > 0), texC, Bh)   # без подмешивания (W = 0) — база как есть, без круга sRGB↔линейный
    texC[~cover] = tex[~cover]
    texC = vykhod_otstup(texC, tex, cover, P['otstup_px'])
    # учёт: на текселях с W = 0 и группой без сдвига цвет не должен меняться (байты)
    nodel = np.zeros_like(cover)
    for g in range(ngr):
        if np.abs(dels[g]).max() == 0:
            nodel |= (gmap == g)
    zad = cover & (W < 1e-6) & nodel
    teksely_zad = int(zad.sum())
    zad_bajt = int((texC[zad] != tex[zad]).any(-1).sum()) if teksely_zad else 0
    ch = {'доля_W07_от_покрытия': round(float(((W0 > 0.7) & cover).sum() / max(1, cover.sum())), 4),
          'доля_видимых_текселей': round(float((vis & cover).sum() / max(1, cover.sum())), 4),
          'доля_W_текст': round(float((W > 0.5).sum() / max(1, cover.sum())), 4),
          'ворота_доля_отсечено': round(gate_dolya, 4), 'дыры_закрыто_доля': round(dyr_dolya, 4), 'шум_доля_отсечено': round(shum_dolya, 4), 'групп': ngr, 'без_сдвига_частей': len(bez), 'тексели_W0_без_изменений_байт_ошибок': zad_bajt, 'тексели_W0_без_сдвига': teksely_zad,
          'камера': {'reg': [round(float(x), 3) for x in K['reg']], **K['reg_info']}}
    texC, tc_dolya, yark_sn, yark_dolya, hf_do, hf_posle = tolko_cvet(texC, tex, K, gmap, ngr, P, W0)
    ch['только_цвет'] = bool(P['tolko_cvet'])
    ch['только_цвет_граней_доля'] = round(tc_dolya, 4)
    ch['детали_проекции_до_L'] = round(hf_do, 2)                                  # σ яркости мелких деталей поправки к краске (фото: складки, блики) до сглаживания
    ch['детали_проекции_после_L'] = round(hf_posle, 2)
    ch['детали_проекции_не_больше_допуска'] = bool(hf_posle <= P['tolko_cvet_dopusk'])   # автопроверка (P-034): у мягкого (только_цвет) после сглаживания деталей нет; у корпусного не считается
    ch['яркость_снято_L'] = round(yark_sn, 2)
    ch['яркость_тронуто_доля'] = round(yark_dolya, 4)
    texC = gladko_popravku_po_granyam(texC, tex, K, P)       # после учёта байт: сглаживание сознательно переносит поправку на соседние грани
    ch['сглаживание_по_граням_шагов'] = int(P['graf_iter'])
    # автопроверка (P-034, директор 17.12): разброс яркости C на текселях с надёжным фото не больше, чем у самого фото (панель плоская — и после проекции ровная)
    L_C, L_P = _lab(texC)[..., 0], _lab(Pimg)[..., 0]
    rz = []
    for g in range(ngr):
        mg = (gmap == g) & cover & (W0 > P['w_vysokij'])
        if int(mg.sum()) >= P['min_tekseley']:
            sc, sp = float(L_C[mg].std()), float(L_P[mg].std())
            rz.append({'группа': g, 'разброс_L_C': round(sc, 2), 'разброс_L_фото': round(sp, 2), 'не_больше_фото': bool(sc <= sp + P['razbros_dopusk'])})
    ch['разброс_групп'] = rz
    ch['разброс_C_не_больше_фото'] = all(r['не_больше_фото'] for r in rz)
    return {'B': texB, 'C': texC, 'W': W, 'gruppy': ginf, 'sdvigi': sinf, 'chisla': ch, 'gmap': gmap}


def zapisat_glb(K: dict, tex_rgb: np.ndarray, out: str) -> str:
    """Новый GLB: заменён только Base Color (`a1_tone.swap_texture`)."""
    import a1_tone as A
    import color_fidelity as CF
    j2, b2 = A.swap_texture(K['j'], K['binc'], CF.texture_png(tex_rgb))
    A.write_glb(out, j2, b2)
    return out


def na_glb_formy(K: dict, tex_rgb: np.ndarray, forma: str, out: str) -> str | None:
    """Новая текстура — в `glb_forma` (та же сетка, что покрашенная в позе камеры, но уже повёрнутая/поставленная): меняется только Base Color.
    Развёртка формы обязана совпасть с развёрткой краски (число вершин, UV, размер текстуры) — иначе None (шаг скажет «не проверено»)."""
    import a1_tone as A
    import color_fidelity as CF
    j, binc, _ii, tex, V, _F, _uvc = CF.load_glb(forma)
    prim = j['meshes'][0]['primitives'][0]
    uv = A.accessor_array(j, binc, prim['attributes']['TEXCOORD_0']).astype(np.float64)
    if tex.shape != K['tex'].shape or len(V) != len(K['V']) or uv.shape != K['uv'].shape or not np.allclose(uv, K['uv'], atol=1e-6):
        return None
    j2, b2 = A.swap_texture(j, binc, CF.texture_png(tex_rgb))
    A.write_glb(out, j2, b2)
    return out


def vklyuchena(kontekst) -> bool:
    """Выключатель шага: `rules/k5-2.json: proekciya_foto` (по умолчанию выкл.) или слово директора в `dop['proekciya_foto']`."""
    dop = getattr(kontekst, 'dop', None) or {}
    return bool(dop.get('proekciya_foto')) or bool(_pravila().get('proekciya_foto'))


def run(tovar, kontekst):
    """Шаг «proekciya» (К5.2 P3) по договору `kontrakt.py`: покрашенная сетка в позе камеры (`k3/<k>.pokr.glb`) + `rgba` + части → `glb_proekciya`
    (`glb_forma` с новым Base Color: фото в развёртке, сдвиг по группам материала, подмешивание спереди). Выключен — `ne_primenyaetsya`, файлов не пишет.
    Цвет после него только меряется (`shag_cvet`, ключ `cvet_tolko_merka_posle_proekcii`). Бесплатно, на наших ядрах."""
    import glob
    import time

    from tools.scout.konveyer import kodom as KD
    from tools.scout.konveyer import kontrakt as K
    if KD.est(tovar):
        return K.ne_primenyaetsya('модель строит код — краски генератора нет')
    if not vklyuchena(kontekst):
        return K.ne_primenyaetsya('проекция фото выключена (rules/k5-2.json: proekciya_foto)')
    t0 = time.time()
    try:
        forma, foto = tovar.fayl('glb_forma'), tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    pokr = sorted(glob.glob(os.path.join(tovar.papka, 'k3', '*.pokr.glb')))
    if not pokr:
        return K.ne_provereno('нет покрашенной сетки в позе камеры (k3/*.pokr.glb) — проекцию строить не на чем')
    d = os.path.join(tovar.papka, 'chasti')
    chasti = {'mesh': d + '/mesh.glb', 'faces': d + '/faces.npy', 'names': d + '/names.json'} if os.path.isfile(d + '/faces.npy') else None
    try:
        from tools.scout.konveyer.shag_cvet import _rol_tovara
        rol = str(_rol_tovara(tovar, kontekst) or '').strip().lower()
        tc = int(rol in DEFAULTS['myagkie_roli'])              # мягкое (стул, диван, подушка…) — проекция только цвет; роль не найдена или иная — как раньше
        Kk = karty_pw(pokr[0], foto)
        Vr = varianty(Kk, chasti, pokr[0], {'tolko_cvet': tc})
        dst = tovar.novyj_put('glb_proekciya')
        if na_glb_formy(Kk, Vr['C'], forma, dst) is None:
            return K.ne_provereno('развёртка формы не совпала с развёрткой краски — проекцию в форму переносить нельзя', vremya_s=round(time.time() - t0, 1))
        import cv2
        cv2.imwrite(os.path.join(tovar.papka, 'proekciya-P.png'), Kk['P'][:, :, ::-1])
        cv2.imwrite(os.path.join(tovar.papka, 'proekciya-W.png'), (Vr['W'] * 255).astype(np.uint8))
    except Exception as e:  # noqa: BLE001 — сбой шага ≠ брак товара: «не проверено» с причиной
        return K.ne_provereno(f'сбой проекции: {type(e).__name__}: {str(e)[:160]}', vremya_s=round(time.time() - t0, 1))
    chisla = {**Vr['chisla'], 'сдвиги_групп': Vr['sdvigi'], 'группы': Vr['gruppy'], 'роль': rol}
    return K.Rezultat(status='proshla', prichina='', chisla=chisla, vyhod={'glb_proekciya': dst}, vremya_s=round(time.time() - t0, 1))


if __name__ == '__main__':
    print(__doc__)
