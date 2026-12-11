#!/usr/bin/env python3
"""Сквозная дыра в задней стенке шкафа/стеллажа: проверка и закрытие плоскостью (T-20261210-forma75, директор 11.12, гардероб Дели).

ЗАЧЕМ. Нейросеть формы у открытых шкафов иногда прорывает заднюю стенку — через модель видно фон (Дели: дыра под верхней полкой, 1,8 % силуэта). У гардеробов и
стеллажей стенка плоская, поэтому дыру можно закрыть кодом плоскостью на глубине стенки. Открытый стеллаж БЕЗ задней стенки (на фото тоже видно насквозь) закрывать нельзя:
такой случай определяется по ФОТО — в альфе вырезки замкнутые прозрачные окна внутри предмета (`foto_naskvoz_max`).

Как работает.
1. Модель проецируется вдоль оси фронта (ближайшая к подобранной камере ±x/±z) в маску; замкнутые «дыры» маски (fill_holes − маска) крупнее `dyra_min` силуэта — сквозные.
2. Тип должен ждать нишу (`forma_niche.expects_niches`) и на фото сквозного окна нет — иначе не огрех.
3. `close_holes()` — плоскость (квадратики по пикселям дыры, +`pad_px` на нахлёст) на глубине стенки (медиана глубины самых дальних пикселей кольца вокруг дыры), цвет — медиана цвета кольца.
Правила — `tools/scout/rules/forma-check.json` → `back`.
"""
from __future__ import annotations

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)            # python -I не добавляет каталог скрипта


def _axis(yaw_deg: float):
    """ось фронта (0=x, 2=z), знак к камере — как в forma_niche.relief."""
    yaw = np.radians(yaw_deg)
    if abs(np.sin(yaw)) > 0.7071:
        return 0, 2, (1.0 if np.sin(yaw) > 0 else -1.0)
    return 2, 0, (1.0 if np.cos(yaw) > 0 else -1.0)


def _project(glb: str, yaw_deg: float, px: int):
    """маска, z-буфер глубины (больше = дальше от камеры), цвет и геометрия отображения пикселей в координаты модели."""
    import cv2
    import forma_niche as FN
    V, F, C = FN._load(glb)
    V, F, C = FN._thin(V, F, C, 400000)
    ax, other, sgn = _axis(yaw_deg)
    t = -sgn * V[:, ax]
    u, v = V[:, other], V[:, 1]
    sc = (px - 8) / max(float(np.ptp(u)), float(np.ptp(v)), 1e-9)
    X = (u - u.min()) * sc + 4
    Y = (v.max() - v) * sc + 4
    W, H = int(np.ceil(np.ptp(u) * sc)) + 8, int(np.ceil(np.ptp(v) * sc)) + 8
    tf = t[F].mean(1)
    order = np.argsort(-tf)
    pts = np.round(np.stack([X[F[order]], Y[F[order]]], axis=2) * 16).astype(np.int32)
    m = np.zeros((H, W), np.uint8)
    zb = np.full((H, W), np.nan, np.float32)
    img = np.zeros((H, W, 3), np.uint8)
    for k in range(len(order)):
        cv2.fillConvexPoly(m, pts[k], 255, lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(zb, pts[k], float(tf[order[k]]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(img, pts[k], tuple(int(x) for x in C[order[k]]), lineType=cv2.LINE_8, shift=4)
    geo = {'ax': ax, 'other': other, 'sgn': sgn, 'sc': sc, 'u0': float(u.min()), 'v1': float(v.max())}
    return m > 0, zb, img, geo


def through_holes(glb: str, yaw_deg: float, R: dict, px: int = 500) -> dict:
    """сквозные окна в проекции модели вдоль фронта: список (доля силуэта, bbox в пикселях)."""
    from scipy import ndimage as ndi
    m, zb, img, geo = _project(glb, yaw_deg, px)
    filled = ndi.binary_fill_holes(m)
    sil = int(filled.sum())
    h = filled & ~m
    lab, n = ndi.label(h)
    out = []
    for i in range(1, n + 1):
        a = int((lab == i).sum())
        if sil and a / sil >= R['dyra_noise']:
            ys, xs = np.nonzero(lab == i)
            out.append({'доля': round(a / sil, 4), 'bbox_px': [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]})
    out.sort(key=lambda d: -d['доля'])
    return {'силуэт_px': sil, 'окна': out, 'крупнейшее': out[0]['доля'] if out else 0.0}


def _windows(m: np.ndarray, R: dict):
    """замкнутые окна проекции модели ≥ dyra_noise силуэта: список (маска, доля) и заполненный силуэт."""
    from scipy import ndimage as ndi
    filled = ndi.binary_fill_holes(m)
    sil = int(filled.sum())
    lab, n = ndi.label(filled & ~m)
    out = []
    for i in range(1, n + 1):
        a = int((lab == i).sum())
        if sil and a / sil >= R['dyra_noise']:
            out.append((lab == i, a / sil))
    out.sort(key=lambda w: -w[1])
    return out, filled


def window_on_photo(win: np.ndarray, filled: np.ndarray, photo_rgba: np.ndarray, share: float = 0.5) -> bool:
    """окно модели есть и на фото: его пиксели в нормированных координатах габарита силуэта попадают в прозрачное внутри предмета на фото
    (открытая секция стеллажа; на фото-вырезке стенка непрозрачна — окна нет)."""
    from scipy import ndimage as ndi
    a = photo_rgba[..., 3] > 128
    pf = ndi.binary_fill_holes(a)
    py, px_ = np.nonzero(pf)
    if not len(py):
        return False
    ys, xs = np.nonzero(filled)
    wy, wx = np.nonzero(win)
    fy = (wy - ys.min()) / max(1, np.ptp(ys))
    fx = (wx - xs.min()) / max(1, np.ptp(xs))
    qy = np.clip((py.min() + fy * np.ptp(py)).astype(int), 0, a.shape[0] - 1)
    qx = np.clip((px_.min() + fx * np.ptp(px_)).astype(int), 0, a.shape[1] - 1)
    inside = pf[qy, qx] & ~a[qy, qx]
    return bool(inside.mean() >= share)


def photo_see_through(photo_rgba: np.ndarray, R: dict) -> float:
    """доля силуэта фото, занятая замкнутыми прозрачными окнами внутри предмета (открытый стеллаж без задней стенки)."""
    from scipy import ndimage as ndi
    a = photo_rgba[..., 3] > 128
    sil = int(ndi.binary_fill_holes(a).sum())
    if not sil:
        return 0.0
    h = ndi.binary_fill_holes(a) & ~a
    lab, n = ndi.label(h)
    big = [int((lab == i).sum()) for i in range(1, n + 1)]
    big = [b for b in big if b / sil >= R['dyra_noise']]
    return round(sum(big) / sil, 4)


def defect(glb: str, yaw_deg: float, photo_rgba: np.ndarray | None, expects: bool, R: dict) -> dict:
    """итог проверки: {'окна', 'фото_насквозь', 'огрех', 'не_проверено'}. Огрех — тип ждёт нишу и есть окно ≥ dyra_min, которого НЕТ на фото (окно считается по месту,
    не «одно окно на фото снимает огрех со всего товара»). Нет фото — «не проверено», не огрех."""
    th = through_holes(glb, yaw_deg, R)
    if photo_rgba is None:
        return {'окна': th['окна'][:3], 'крупнейшее': th['крупнейшее'], 'фото_насквозь': None, 'огрех': False, 'не_проверено': 'нет фото: стенка не сверена с фото', 'окна_без_фото': []}
    ph = photo_see_through(photo_rgba, R)
    m, zb, img, geo = _project(glb, yaw_deg, 500)
    wins, filled = _windows(m, R)
    off = [round(share, 4) for w, share in wins if share >= R['dyra_min'] and not window_on_photo(w, filled, photo_rgba)]
    bad = bool(expects and off)
    return {'окна': th['окна'][:3], 'крупнейшее': th['крупнейшее'], 'фото_насквозь': ph, 'огрех': bad, 'не_проверено': None, 'окна_без_фото': off}


def close_holes(glb: str, out_glb: str, yaw_deg: float, R: dict, px: int = 500, photo_rgba: np.ndarray | None = None, expects: bool = False) -> dict:
    """закрыть плоскостью на глубине стенки сквозные окна, которых НЕТ на фото; пишет out_glb. Закрывает только при defect()['огрех'] (тип ждёт стенку, окно ≥ dyra_min);
    без фото — отказ (приёмка 11.12: стеллаж без стенки или ниша модуля не должны закрываться)."""
    import cv2
    import trimesh
    from scipy import ndimage as ndi
    if photo_rgba is None:
        return {'закрыто': 0, 'отказ': 'нет фото: не закрываем без сверки с фото'}
    d = defect(glb, yaw_deg, photo_rgba, expects, R)
    if not d['огрех']:
        return {'закрыто': 0, 'отказ': 'проверка не нашла дыры в задней стенке (нет окна без пары на фото или тип не ждёт стенку)'}
    m, zb, img, geo = _project(glb, yaw_deg, px)
    wins, filled = _windows(m, R)
    keep = np.zeros_like(m)
    for w, share in wins:
        if not window_on_photo(w, filled, photo_rgba):
            keep |= w
    if not keep.any():
        return {'закрыто': 0}
    ring = cv2.dilate(keep.astype(np.uint8), np.ones((2 * R['ring_px'] + 1,) * 2, np.uint8)) > 0
    ring &= m & ~keep
    zr = zb[ring]
    zr = zr[np.isfinite(zr)]
    far = zr[zr >= np.percentile(zr, 50)]
    t_back = float(np.median(far))
    col = np.median(img[ring][zb[ring] >= np.percentile(zr, 50)], axis=0).astype(np.uint8)
    patch = cv2.dilate(keep.astype(np.uint8), np.ones((2 * R['pad_px'] + 1,) * 2, np.uint8)) > 0
    ys, xs = np.nonzero(patch)
    sc = geo['sc']
    n_ = len(xs)
    # квадрат на пиксель: углы (x,y),(x+1,y),(x+1,y+1),(x,y+1)
    cx = np.stack([xs, xs + 1, xs + 1, xs], 1).astype(np.float64)
    cy = np.stack([ys, ys, ys + 1, ys + 1], 1).astype(np.float64)
    uu = (cx - 4) / sc + geo['u0']
    vv = geo['v1'] - (cy - 4) / sc
    tt = np.full_like(uu, t_back)
    P = np.zeros((n_ * 4, 3))
    P[:, geo['other']] = uu.ravel()
    P[:, 1] = vv.ravel()
    P[:, geo['ax']] = (-geo['sgn'] * tt).ravel()           # t = −sgn·координата → координата = −sgn·t
    base = (np.arange(n_) * 4)[:, None]
    Fq = np.concatenate([base + [0, 1, 2], base + [0, 2, 3]]).astype(np.int64)
    mat = trimesh.visual.material.PBRMaterial(baseColorFactor=[int(col[0]), int(col[1]), int(col[2]), 255], metallicFactor=0.0, roughnessFactor=0.9, doubleSided=True)
    plane = trimesh.Trimesh(vertices=P, faces=Fq, process=False)
    plane.visual = trimesh.visual.TextureVisuals(material=mat)
    sc_ = trimesh.load(glb, force='scene')
    sc_.add_geometry(plane, geom_name='back_wall_patch')
    sc_.export(out_glb)
    return {'закрыто': int(keep.sum()), 'глубина_стенки_t': round(t_back, 4), 'цвет': [int(x) for x in col], 'квадратов': n_}


def main(argv=None) -> int:
    """python forma_back.py <in.glb> <out.glb> --yaw N — закрыть сквозные окна задней стенки (правила — forma-check.json → back)."""
    import argparse
    import json
    import os
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("out")
    ap.add_argument("--yaw", type=float, required=True)
    ap.add_argument("--photo", default=None, help="вырезка фото RGBA: без неё закрытие отказывает")
    ap.add_argument("--expects", action="store_true", help="тип ждёт заднюю стенку (стеллаж, шкаф, гардероб): без флага закрытие отказывает")
    a = ap.parse_args(argv)
    R = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "rules", "forma-check.json"), encoding="utf-8"))["back"]
    from PIL import Image
    ph = np.array(Image.open(a.photo).convert("RGBA")) if a.photo and os.path.exists(a.photo) else None
    print(json.dumps(close_holes(a.glb, a.out, a.yaw, R, photo_rgba=ph, expects=a.expects), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
