#!/usr/bin/env python3
"""Перекраска ТОНА готовой модели кодом, без генерации и без Salad (Z60, директор 23.12, владелец TG 4782 «просто цвет поправить»).

ЗАЧЕМ. У старых моделей Hunyuan (v2) покраска Hunyuan уводит цвет: графитовый корпус вышел светло-серым, оливковый — почти белым.
Форма и рисунок текстуры хорошие, врёт только цвет. Здесь цвет частей модели сдвигается к цвету тех же частей на фото магазина.

СПОСОБ (по частям — ADR-0554, урок 1323: одна медиана на всю модель ничего не доказывает):
  1. Фото магазина (вырезка по альфе или фото на фоне, фон — по рамке кадра) → K главных цветов (k-means в Lab): доля, средний L,a,b, разброс.
  2. Модель → K цветовых частей так же: цвет текстуры в центре каждой грани (вес — площадь), k-means в Lab.
  3. Пары «часть модели ↔ часть фото»: перебор перестановок, цена — разница долей площади и порядка по светлоте.
  4. Каждый пиксель текстуры: мягкое отнесение к частям модели (вес exp(−ΔE²/2τ²)); внутри части — перенос среднего L,a,b и масштаба
     разброса (как у фото, в границах 0,5…1,5), поэтому рисунок и яркостные детали текстуры остаются.
  5. Новая текстура — в КОПИЮ glb (только JSON-часть файла; геометрия, развёртка, MR-текстура — байт в байт). Исходный glb не трогаем.
МЕРКА «до/после»: ΔE (Lab, евклид) средних цветов модели и фото и по частям (худшая часть модели против ближайшей части фото).

  mesh_recolor_lab.py probe <glb> <фото> <выход.glb> [--k 3]      — одна модель, печать ΔE до/после
  mesh_recolor_lab.py --selftest
"""
from __future__ import annotations

import base64
import io
import itertools
import json
import math
import os
import struct
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mesh_color_check as MC  # noqa: E402  lab(), summary()

K = 3                       # частей цвета
TAU = 10.0                  # мягкость отнесения пикселя к части модели (ΔE)
SCALE = (0.5, 1.5)          # границы масштаба разброса внутри части
MAX_MB = 5.0                # модель на сайте ≤5 МБ (P-040)
CHUNK = 400_000


# ---------- Lab ----------
_M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
_MI = np.linalg.inv(_M)


def lab_to_rgb(L: np.ndarray) -> np.ndarray:
    """Lab D65 (N×3) → sRGB 0–255 (обратное `MC.lab`)."""
    L = np.asarray(L, np.float64)
    fy = (L[:, 0] + 16) / 116
    fx = fy + L[:, 1] / 500
    fz = fy - L[:, 2] / 200

    def fi(t):
        return np.where(t ** 3 > 216 / 24389, t ** 3, (116 * t - 16) / (24389 / 27))
    xyz = np.stack([fi(fx) * 0.95047, fi(fy), fi(fz) * 1.08883], axis=1)
    lin = np.clip(xyz @ _MI.T, 0, 1)
    s = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(s * 255, 0, 255)


def de(a, b) -> float:
    return float(np.linalg.norm(np.asarray(a, np.float64) - np.asarray(b, np.float64)))


DARK_L, DARK_TOL = 35.0, 10.0   # обе части темнее L 35 — «чёрное»: на фото блики, в рендере чёрный металл; ΔL до 10 не считаем (цветность — как есть)


def part_de(a, b) -> float:
    """ΔE двух частей (Lab). Обе части тёмные (L < 35) — разницу яркости до DARK_TOL прощаем: чёрные ножки на фото серые от бликов, глаз видит «чёрное» в обоих.
    Светлые и средние части — обычная ΔE (строго)."""
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    if a[0] < DARK_L and b[0] < DARK_L:
        dl = max(0.0, abs(a[0] - b[0]) - DARK_TOL)
        return float(np.hypot(dl, np.linalg.norm(a[1:] - b[1:])))
    return float(np.linalg.norm(a - b))


# ---------- k-means по частям ----------
def _wmed(v: np.ndarray, w: np.ndarray) -> float:
    o = np.argsort(v)
    c = np.cumsum(w[o])
    return float(v[o][min(int(np.searchsorted(c, c[-1] / 2)), len(v) - 1)])


def kmeans_parts(lab_px: np.ndarray, w: np.ndarray | None = None, k: int = K, seed: int = 1, h: np.ndarray | None = None) -> list:
    """Части цвета: [{'share','mu':[L,a,b],'sd':[..],'h'}] по убыванию доли. mu — медиана, sd — робастный разброс (1,4826·MAD):
    мерка сравнивает медианы, и перенос должен совпасть именно по ним. h — средняя высота части 0…1 (низ…верх), если дана.
    Фиксированное зерно — повтор даёт то же."""
    X = np.asarray(lab_px, np.float64)
    w = np.ones(len(X)) if w is None else np.asarray(w, np.float64)
    h = None if h is None else np.asarray(h, np.float64)
    rng = np.random.default_rng(seed)
    if len(X) > 30000:
        ix = rng.choice(len(X), 30000, replace=False)
        X, w = X[ix], w[ix]
        h = None if h is None else h[ix]
    k = max(1, min(k, len(X)))
    cent = [X[rng.integers(len(X))]]
    for _ in range(1, k):                                       # k-means++
        d2 = np.min([((X - c) ** 2).sum(1) for c in cent], axis=0) * w
        cent.append(X[rng.choice(len(X), p=d2 / d2.sum())] if d2.sum() > 0 else X[rng.integers(len(X))])
    cent = np.array(cent)
    for _ in range(40):
        lab_ = np.argmin(((X[:, None, :] - cent[None]) ** 2).sum(2), 1)
        for j in range(k):
            m = lab_ == j
            if m.any():
                cent[j] = np.average(X[m], 0, w[m])
    tot = max(float(w.sum()), 1e-9)
    out = []
    for j in range(k):
        m = lab_ == j
        if not m.any():
            continue
        mu = np.array([_wmed(X[m][:, c], w[m]) for c in range(3)])
        sd = np.array([1.4826 * _wmed(np.abs(X[m][:, c] - mu[c]), w[m]) for c in range(3)])
        out.append({'share': float(w[m].sum() / tot), 'mu': mu.tolist(), 'sd': sd.tolist(),
                    'h': None if h is None else float(np.average(h[m], weights=w[m]))})
    return sorted(out, key=lambda p: -p['share'])


MIN_SHARE = 0.05


def pair_parts(mp: list, pp: list) -> list:
    """Пары (индекс части модели, индекс части фото). Значимые части (доля ≥ 5 %) — перестановка с наименьшей ценой: разница долей
    площади + разница высоты части (низ/верх: ножки и корпус не путаются, даже когда цвет модели врёт). Нет высоты — по порядку светлоты.
    Мелкая часть модели берёт пару ближайшей по цвету значимой части модели."""
    sm = [i for i, p in enumerate(mp) if p['share'] >= MIN_SHARE] or [0]
    sp = [j for j, p in enumerate(pp) if p['share'] >= MIN_SHARE] or [0]

    def hfeat(ps, idx):
        if all(ps[i].get('h') is not None for i in idx):
            return {i: ps[i]['h'] for i in idx}
        order = sorted(idx, key=lambda i: ps[i]['mu'][0])
        return {i: pos / max(len(idx) - 1, 1) for pos, i in enumerate(order)}
    hm, hp = hfeat(mp, sm), hfeat(pp, sp)
    n = min(len(sm), len(sp))
    best, bc = None, 1e9
    for sel in itertools.permutations(sp, n):
        c = sum(2 * abs(mp[sm[a]]['share'] - pp[sel[a]]['share']) + 1.0 * abs(hm[sm[a]] - hp[sel[a]]) for a in range(n))
        if c < bc:
            best, bc = sel, c
    pair_of = {sm[a]: best[a] for a in range(n)}
    for a in range(n, len(sm)):
        pair_of[sm[a]] = min(sp, key=lambda j: abs(mp[sm[a]]['mu'][0] - pp[j]['mu'][0]))
    for i in range(len(mp)):
        if i not in pair_of:
            near = min(pair_of, key=lambda q: de(mp[i]['mu'], mp[q]['mu']))
            pair_of[i] = pair_of[near]
    return sorted(pair_of.items())


# ---------- фото ----------
def _hrows(msk: np.ndarray) -> np.ndarray:
    """Высота каждого пикселя маски (в порядке `a[msk]`) 0…1: низ товара … верх, по рамке самой маски."""
    ys = np.nonzero(msk)[0]
    y0, y1 = ys.min(), ys.max()
    return 1.0 - (ys - y0) / max(y1 - y0, 1)


BG_NEAR = 5.0        # пиксель ближе к цвету фона (ΔE) — «как фон»
BG_PURE = 1.5        # «ровно фон» (ΔE)
BG_BIG = 0.01        # связная область «ровно фон» больше 1 % кадра — фон, даже если не касается края (просвет между ножками)


def _product_mask(a: np.ndarray, bg_lab) -> np.ndarray:
    """Маска товара на фото с фоном. Белый товар на белом фоне не пропадает: фон — связные области «как фон» (ΔE ≤ 5), что касаются
    края кадра, и крупные просветы «ровно фон» (ΔE ≤ 1,5); всё остальное — товар (прежний порог ΔE>12 от фона выбрасывал белые корпуса).
    Кромка в 1 пиксель (смесь с фоном) снимается, если от товара остаётся больше половины."""
    from scipy import ndimage
    h, w = a.shape[:2]
    d = np.linalg.norm(MC.lab(a.reshape(-1, 3)) - np.asarray(bg_lab), axis=1).reshape(h, w)
    near = d <= BG_NEAR
    lab_, n = ndimage.label(near)
    bgm = np.zeros((h, w), bool)
    if n:
        edge = set(np.unique(np.concatenate([lab_[0], lab_[-1], lab_[:, 0], lab_[:, -1]]))) - {0}
        bgm = np.isin(lab_, list(edge))
    pure = d <= BG_PURE                                       # просвет: фон виден насквозь — ровно цвет фона, у товара такой ровности нет
    lab2, n2 = ndimage.label(pure)
    if n2:
        sizes = ndimage.sum(pure, lab2, range(1, n2 + 1))
        bgm |= np.isin(lab2, [i + 1 for i, s in enumerate(sizes) if s > BG_BIG * h * w])
    prod = ~bgm
    er = ndimage.binary_erosion(prod, structure=np.ones((3, 3)))
    return er if er.sum() > 0.5 * prod.sum() else prod


def photo_pixels(path: str, with_h: bool = False):
    """sRGB-пиксели товара: вырезка — альфа > 50 %; фото на фоне — пиксели дальше ΔE 12 от медианы рамки (как `MC.photo_colour`).
    with_h → (пиксели, высота каждого 0…1); нет товара на кадре — None."""
    im = Image.open(path)
    msk = None
    if im.mode in ('RGBA', 'LA', 'P'):
        a = np.asarray(im.convert('RGBA'), np.float64)
        if (a[..., 3] < 128).mean() > 0.02:
            msk = a[..., 3] > 128
            a = a[..., :3]
    if msk is None:
        a = np.asarray(im.convert('RGB'), np.float64)
        h, w = a.shape[:2]
        k = max(1, int(min(h, w) * 0.03))
        border = np.concatenate([a[:k].reshape(-1, 3), a[-k:].reshape(-1, 3), a[:, :k].reshape(-1, 3), a[:, -k:].reshape(-1, 3)])
        bg = MC.lab(np.median(border, axis=0))[0]
        msk = _product_mask(a, bg)
    px = a[msk]
    if len(px) < MC.MIN_PX:
        return None
    return (px, _hrows(msk)) if with_h else px


# ---------- glb ----------
def read_glb(path: str):
    b = open(path, 'rb').read()
    if b[:4] != b'glTF':
        raise ValueError('не glb')
    jl = struct.unpack('<I', b[12:16])[0]
    return json.loads(b[20:20 + jl]), b[20 + jl:]


def base_image_index(j: dict) -> int:
    t = j['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['index']
    return j['textures'][t]['source']


def image_bytes(j: dict, rest: bytes, i: int) -> bytes:
    im = j['images'][i]
    if 'uri' in im and im['uri'].startswith('data:'):
        return base64.b64decode(im['uri'].split(',', 1)[1])
    bv = j['bufferViews'][im['bufferView']]
    off = 8 + bv.get('byteOffset', 0)                      # у BIN-куска 8 байт заголовка
    return rest[off:off + bv['byteLength']]


def write_glb(j: dict, rest: bytes, out: str) -> None:
    js = json.dumps(j, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    js += b' ' * (-len(js) % 4)
    total = 12 + 8 + len(js) + len(rest)
    open(out, 'wb').write(b'glTF' + struct.pack('<II', 2, total) + struct.pack('<I', len(js)) + b'JSON' + js + rest)


ENV_REFL = 0.27      # полностью металлическая грань в нашем просмотрщике светит около 0,27 яркости цвета текстуры (линейный свет; кадр №7, 23.12)
GAMMA = 2.2


def apparent_rgb(rgb: np.ndarray, metal: np.ndarray) -> np.ndarray:
    """Каким цвет ВИДИТ человек в рендере: цвет текстуры × (1 − металл) + цвет × металл × ENV_REFL (металл отражает окружение, а не свой цвет).
    rgb N×3 (0…255), metal N (0…1). Металла нет — цвет как был."""
    lin = (np.clip(rgb, 0, 255) / 255.0) ** GAMMA
    k = (1.0 - metal) + metal * ENV_REFL
    return 255.0 * (lin * k[:, None]) ** (1.0 / GAMMA)


def face_samples(glb: str, appearance: bool = False, with_metal: bool = False):
    """Цвета модели по граням: (RGB N×3, площадь N, высота грани 0…1) — текстура в центре грани, как `MC.surface_colour`.
    appearance=True — цвет, каким он виден в рендере (с поправкой на металл материала: фактор × канал B текстуры MR); with_metal — добавить металл по граням.
    Мерка «цвет модели против фото» берёт appearance=True: цвет текстуры при металле ≠ цвет на экране (Линвуд бежевый глянец: текстура беж, на экране тёмно-серый)."""
    import trimesh
    sc = trimesh.load(glb, force='scene')
    cols, ws, ys, mets = [], [], [], []
    lo, hi = 1e18, -1e18
    for m in sc.geometry.values():
        area = np.asarray(m.area_faces, np.float64)
        vis = getattr(m, 'visual', None)
        uv = getattr(vis, 'uv', None)
        mat = getattr(vis, 'material', None)
        img = (getattr(mat, 'baseColorTexture', None) or getattr(mat, 'image', None)) if mat is not None else None
        if not len(area) or img is None or uv is None:
            continue
        t = img.convert('RGB')
        t.thumbnail((1024, 1024))
        tex = np.asarray(t)
        c = np.asarray(uv, np.float32)[np.asarray(m.faces)].mean(axis=1)
        th, tw = tex.shape[:2]
        tx = np.clip((c[:, 0] % 1.0) * (tw - 1), 0, tw - 1).astype(int)
        ty = np.clip((1.0 - (c[:, 1] % 1.0)) * (th - 1), 0, th - 1).astype(int)
        col = tex[ty, tx].astype(np.float64)
        mf = getattr(mat, 'metallicFactor', None)
        mf = 1.0 if mf is None else float(mf)                  # glTF: фактор по умолчанию 1
        mrt = getattr(mat, 'metallicRoughnessTexture', None)
        if mrt is not None:
            mt = mrt.convert('RGB')
            mt.thumbnail((1024, 1024))
            mx = np.asarray(mt)
            mh, mw = mx.shape[:2]
            met = mf * mx[np.clip((1.0 - (c[:, 1] % 1.0)) * (mh - 1), 0, mh - 1).astype(int),
                          np.clip((c[:, 0] % 1.0) * (mw - 1), 0, mw - 1).astype(int), 2] / 255.0
        else:
            met = np.full(len(area), mf)
        met = np.clip(met, 0.0, 1.0)
        mets.append(met)
        cols.append(apparent_rgb(col, met) if appearance else col)
        ws.append(area)
        vy = np.asarray(m.vertices)[:, 1]                     # glb — Y вверх
        ys.append(vy[np.asarray(m.faces)].mean(axis=1))
        lo, hi = min(lo, float(vy.min())), max(hi, float(vy.max()))
    if not cols:
        raise ValueError('у модели нет текстуры с развёрткой')
    H = (np.concatenate(ys) - lo) / max(hi - lo, 1e-9)
    if with_metal:
        return np.concatenate(cols), np.concatenate(ws), H, np.concatenate(mets)
    return np.concatenate(cols), np.concatenate(ws), H


# ---------- мерка ----------
def measure(glb: str, photo: tuple, k: int = K) -> dict:
    """ΔE до фото (`photo` = (пиксели, высоты)): целиком (медианы Lab) и по частям (худшая часть модели ≥8 % площади против
    ближайшей значимой части фото)."""
    C, W, Hm, Mt = face_samples(glb, appearance=True, with_metal=True)
    mp = kmeans_parts(MC.lab(C), W, k, h=Hm)
    pp = kmeans_parts(MC.lab(photo[0]), None, k, h=photo[1])
    ms = MC.summary(C, W)
    ps = MC.summary(photo[0])
    parts = []
    for p in mp:
        if p['share'] >= 0.08:
            parts.append(round(min(part_de(p['mu'], q['mu']) for q in pp if q['share'] >= 0.05), 1))
    return {'de_all': round(de(ms['lab'], ps['lab']), 1), 'dL_all': round(ms['lab'][0] - ps['lab'][0], 1),
            'de_part_max': max(parts) if parts else None, 'de_parts': parts, 'metal': round(float((Mt * W).sum() / max(W.sum(), 1e-12)), 2),
            'model_rgb': ms['rgb'], 'photo_rgb': ps['rgb']}


# ---------- перекраска ----------
def recolor_texture(tex_rgb: np.ndarray, mp: list, pp: list, pairs: list) -> np.ndarray:
    """Текстура H×W×3 uint8 → новая: на каждый пиксель смесь переносов «часть модели → часть фото» (мягкие веса)."""
    H, W = tex_rgb.shape[:2]
    flat = tex_rgb.reshape(-1, 3)
    out = np.empty_like(flat)
    mu_m = np.array([p['mu'] for p in mp])
    T = []
    for i, j in pairs:
        s = np.clip(np.array(pp[j]['sd']) / np.maximum(np.array(mp[i]['sd']), 1e-3), *SCALE)
        T.append((np.array(mp[i]['mu']), np.array(pp[j]['mu']), s))
    for a in range(0, len(flat), CHUNK):
        x = MC.lab(flat[a:a + CHUNK])
        d2 = ((x[:, None, :] - mu_m[None]) ** 2).sum(2)
        wgt = np.exp(-(d2 - d2.min(1, keepdims=True)) / (2 * TAU * TAU))
        wgt /= wgt.sum(1, keepdims=True)
        y = np.zeros_like(x)
        for n, (m0, p0, s) in enumerate(T):
            y += wgt[:, [n]] * (p0 + (x - m0) * s)
        out[a:a + CHUNK] = lab_to_rgb(y).round().astype(np.uint8)
    return out.reshape(H, W, 3)


def recolor_glb(src: str, photo: tuple, dst: str, k: int = K) -> dict:
    """Копия `src` с перекрашенной базовой текстурой → `dst` (≤5 МБ). Возвращает мерку до/после и пары частей."""
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError('исходный glb не перезаписываем')
    j, rest = read_glb(src)
    ii = base_image_index(j)
    tex = np.asarray(Image.open(io.BytesIO(image_bytes(j, rest, ii))).convert('RGB'))
    C, W, Hm = face_samples(src)
    mp = kmeans_parts(MC.lab(C), W, k, h=Hm)
    pp = kmeans_parts(MC.lab(photo[0]), None, k, h=photo[1])
    pairs = pair_parts(mp, pp)
    before = measure(src, photo, k)
    new = recolor_texture(tex, mp, pp, pairs)
    for q in (92, 88, 84, 80, 75, 70):
        buf = io.BytesIO()
        Image.fromarray(new).save(buf, 'JPEG', quality=q, subsampling=0 if q >= 88 else 2)
        j2 = json.loads(json.dumps(j))
        j2['images'][ii] = {'uri': 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()}
        write_glb(j2, rest, dst)
        if os.path.getsize(dst) <= MAX_MB * 1e6:
            break
    after = measure(dst, photo, k)
    return {'before': before, 'after': after, 'mb': round(os.path.getsize(dst) / 1e6, 2), 'jpeg_q': q,
            'pairs': [{'доля_модель': round(mp[i]['share'], 2), 'высота_модель': round(mp[i]['h'], 2), 'L_модель': round(mp[i]['mu'][0]),
                       'доля_фото': round(pp[j]['share'], 2), 'высота_фото': round(pp[j]['h'], 2), 'L_фото': round(pp[j]['mu'][0])}
                      for i, j in pairs]}


def selftest() -> int:
    bad = 0

    def check(name, ok):
        nonlocal bad
        print(('ok   ' if ok else 'FAIL ') + name)
        bad += 0 if ok else 1
    rng = np.random.default_rng(0)
    # модель: светлый корпус (210) + тёмные ножки (30); фото: графитовый корпус (85) + чёрные ножки (15)
    a = np.concatenate([np.full((600, 3), 210.0), np.full((400, 3), 30.0)]) + rng.normal(0, 3, (1000, 3))
    p = np.concatenate([np.full((600, 3), 85.0), np.full((400, 3), 15.0)]) + rng.normal(0, 2, (1000, 3))
    mp, pp = kmeans_parts(MC.lab(a), None, 2), kmeans_parts(MC.lab(p), None, 2)
    pr = pair_parts(mp, pp)
    check('пары: светлое с светлым по порядку и доле', all((mp[i]['mu'][0] > 50) == (pp[j]['mu'][0] > 20) for i, j in pr))
    tex = np.clip(a.reshape(25, 40, 3), 0, 255).astype(np.uint8)
    new = recolor_texture(tex, mp, pp, pr)
    check('перекраска: корпус стал около 85', abs(float(new.reshape(-1, 3)[:600].mean()) - 85) < 6)
    check('перекраска: ножки около 15', abs(float(new.reshape(-1, 3)[600:].mean()) - 15) < 6)
    check('Lab туда-обратно', np.abs(lab_to_rgb(MC.lab(np.array([[120.0, 80.0, 40.0]]))) - [120, 80, 40]).max() < 1.0)
    try:
        recolor_glb('/x/a.glb', p, '/x/a.glb')
        check('исходный glb не перезаписывается', False)
    except ValueError:
        check('исходный glb не перезаписывается', True)
    # маска: белый корпус с серой кромкой на белом фоне не пропадает; просвет между ножками — фон
    img = np.full((200, 200, 3), 255.0)
    img[40:90, 40:160] = 245.0                                   # светлый корпус
    img[40:42, 40:160] = 200.0; img[88:90, 40:160] = 200.0; img[40:90, 40:42] = 200.0; img[40:90, 158:160] = 200.0   # кромка
    img[90:180, 40:46] = 60.0; img[90:180, 154:160] = 60.0       # ножки
    img[100:130, 80:120] = 253.0                                 # просвет между ножками (почти фон, не у края кадра)
    m = _product_mask(img, MC.lab(np.array([255.0, 255.0, 255.0]))[0])
    check('маска: белый корпус остался', m[60:80, 60:140].mean() > 0.9)
    check('маска: просвет между ножками — фон', m[105:125, 90:110].mean() < 0.1)
    check('маска: фон по краю — фон', m[:20, :].mean() == 0)
    # металл: бежевый цвет текстуры при полном металле на экране тёмный (№7 Линвуд бежевый глянец: текстура 183,176,158 → в кадре 100,94,78)
    beige = np.array([[183.0, 176.0, 158.0]])
    check('металл 0 — цвет как в текстуре', np.abs(apparent_rgb(beige, np.array([0.0])) - beige).max() < 0.5)
    ap = apparent_rgb(beige, np.array([1.0]))[0]
    check('металл 1 — как в кадре (около 100,94,78)', np.abs(ap - [100, 94, 78]).max() < 12)
    check('металл 1: ΔE до фото-бежевого больше порога 5', de(MC.lab(ap[None])[0], MC.lab(beige)[0]) > 25)
    check('металл 0,5 — между', apparent_rgb(beige, np.array([1.0]))[0][0] < apparent_rgb(beige, np.array([0.5]))[0][0] < 183)
    check('тёмные части: графит L 16 против фото L 28 — не брак', part_de([16, 0, 0], [28, 0, 1]) < 5)
    check('тёмные части: чёрный против тёмно-красного — брак', part_de([16, 0, 0], [28, 25, 10]) > 20)
    check('светлые части: строго (L 70 против 40)', part_de([70, 2, 8], [40, 2, 8]) > 25)
    print('ошибок', bad)
    return bad


def main(argv: list) -> int:
    if argv[:1] == ['--selftest']:
        return selftest()
    if argv[:1] == ['probe'] and len(argv) >= 4:
        k = int(argv[argv.index('--k') + 1]) if '--k' in argv else K
        px = photo_pixels(argv[2], with_h=True)
        r = recolor_glb(argv[1], px, argv[3], k)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
