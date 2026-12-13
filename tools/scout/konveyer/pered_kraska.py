"""Перёд или зад по КРАСКЕ (T-20261213-peresmotr, бесплатно, без нейросети).

У коробчатой мебели силуэт спереди и сзади одинаков, а различает их только раскраска: фасад — как на фото, спина — фанера, пятна, гладкая стенка.
Раньше такую ничью решала нейросеть по СЕРЫМ кадрам без краски и угадывала (обувница …803707 встала спиной при уверенности 0,95).
Здесь каждая из двух сторон рисуется своим цветом текстуры с той же камеры, что нашёл сторож силуэта, и сравнивается с фото (ΔE по совмещённым рамкам).
Заметная разница — ответ; нет — None (решает нейросеть, уже по крашеным кадрам). ID товаров в коде нет.
"""
from __future__ import annotations

import io

import numpy as np

PX = 512          # сторона кадра
SETKA = 96        # сторона совмещённых рамок при сравнении
MAX_GRANEJ = 60000


def cveta_granej(glb: str) -> np.ndarray | None:
    """Цвет каждой грани (n, 3) из базовой текстуры — в порядке граней `mesh_c_pose.load`. Нет текстуры или UV — None."""
    from PIL import Image

    import mesh_c_pose as P
    G = P.G
    j, rest = G.read_glb(glb)
    bn = G.bin_chunk(rest)
    kartinki: dict[int, np.ndarray] = {}
    out = []
    for me in j['meshes']:
        for pr in me['primitives']:
            n = (j['accessors'][pr['indices']]['count'] if 'indices' in pr else j['accessors'][pr['attributes']['POSITION']]['count']) // 3
            mat = (j.get('materials') or [{}])[pr.get('material', 0)].get('pbrMetallicRoughness') or {}
            tex = mat.get('baseColorTexture')
            if tex is None or 'TEXCOORD_0' not in pr['attributes']:
                return None
            src = j['textures'][tex['index']].get('source')
            if src is None or 'bufferView' not in j['images'][src]:
                return None
            if src not in kartinki:
                v = j['bufferViews'][j['images'][src]['bufferView']]
                a = v.get('byteOffset', 0)
                kartinki[src] = np.asarray(Image.open(io.BytesIO(bytes(bn[a:a + v['byteLength']]))).convert('RGB'))
            img = kartinki[src]
            uv = np.asarray(G.accessor(j, bn, pr['attributes']['TEXCOORD_0']), float)
            idx = G.accessor(j, bn, pr['indices']).astype(np.int64).reshape(-1, 3) if 'indices' in pr else np.arange(n * 3).reshape(-1, 3)
            c = uv[idx].mean(1) % 1.0
            h, w = img.shape[:2]
            out.append(img[np.minimum((c[:, 1] * h).astype(int), h - 1), np.minimum((c[:, 0] * w).astype(int), w - 1)])
    return np.concatenate(out) if out else None


def perenesti(V_ot, F_ot, rgb, V_k, F_k) -> np.ndarray:
    """Цвета граней сетки (V_ot, F_ot) → на грани другой сетки той же системы координат (обрезанной или прореженной) по ближайшему центру."""
    from scipy.spatial import cKDTree
    i = cKDTree(V_ot[F_ot].mean(1)).query(V_k[F_k].mean(1))[1]
    return rgb[i]


def kadr(V, F, rgb, yaw: float, el: float, FC) -> tuple[np.ndarray, np.ndarray]:
    """Кадр модели своим цветом с лёгкой тенью → (rgb PX×PX×3, маска). Камера и сетка — как у сторожа силуэта (forma_check.project)."""
    import cv2
    cam = ((V.min(0) + V.max(0)) / 2, float(np.linalg.norm(V.max(0) - V.min(0)) / 2))
    Vl, Fl = FC.thin(V, F, MAX_GRANEJ)
    col = rgb if len(Fl) == len(F) else perenesti(V, F, rgb, Vl, Fl)
    xy, z = FC.project(Vl, yaw, el, PX, *cam)
    a, b, c = Vl[Fl[:, 0]], Vl[Fl[:, 1]], Vl[Fl[:, 2]]
    n = np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    ye, ee = np.radians(yaw), np.radians(el)
    k = np.array([np.cos(ee) * np.sin(ye), np.sin(ee), np.cos(ee) * np.cos(ye)])
    col = np.clip(col * (0.8 + 0.2 * np.abs(n @ k))[:, None], 0, 255).astype(np.uint8)
    pts = np.round(xy[Fl] * 16).astype(np.int32)
    m = np.zeros((PX, PX, 3), np.uint8)
    mask = np.zeros((PX, PX), np.uint8)
    for i in np.argsort(-z[Fl].mean(1)):
        cv2.fillConvexPoly(m, pts[i], tuple(int(x) for x in col[i]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(mask, pts[i], 255, lineType=cv2.LINE_8, shift=4)
    return m, mask > 0


def _ramka(rgb, mask) -> tuple[np.ndarray, np.ndarray]:
    import cv2
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    w = mask[y0:y1, x0:x1].astype(np.float32)
    c = rgb[y0:y1, x0:x1].astype(np.float32) / 255.0 * w[..., None]
    w = cv2.resize(w, (SETKA, SETKA), interpolation=cv2.INTER_AREA)
    c = cv2.resize(c, (SETKA, SETKA), interpolation=cv2.INTER_AREA) / np.maximum(w, 1e-6)[..., None]
    return cv2.cvtColor(c.astype(np.float32), cv2.COLOR_RGB2LAB), w > 0.5


def raznica(rgb, mask, foto_rgba) -> float | None:
    """Средняя ΔE76 между кадром и фото по общей части совмещённых рамок. Мало общего — None."""
    fm = foto_rgba[..., 3] > 127
    if not mask.any() or not fm.any():
        return None
    a, ma = _ramka(rgb, mask)
    b, mb = _ramka(foto_rgba[..., :3], fm)
    obsh = ma & mb
    if obsh.sum() < 0.25 * max(ma.sum(), mb.sum()):
        return None
    return float(np.linalg.norm(a[obsh] - b[obsh], axis=1).mean())


def vybrat(oshibki: dict, porog_de: float, porog_dolya: float) -> int | None:
    """{k: ΔE} → k с явно меньшей ошибкой (и на porog_de, и не больше porog_dolya от второй) | None."""
    if len(oshibki) < 2 or any(v is None for v in oshibki.values()):
        return None
    (k1, v1), (_, v2) = sorted(oshibki.items(), key=lambda kv: kv[1])[:2]
    return k1 if v2 - v1 >= porog_de and v1 <= porog_dolya * v2 else None
