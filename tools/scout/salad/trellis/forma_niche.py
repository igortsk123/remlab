#!/usr/bin/env python3
"""Глубина ниш и кадр СО СВЕТОМ для проверки формы (T-20261210-forma75, задание директора: «пустая коробка»).

ЗАЧЕМ. Кадр «модель в цвете» без света не показывает глубину: стеллаж с нарисованными на плоскости полками выглядит как настоящий. Две вещи:
1. `relief()` — лучи ВДОЛЬ фронта модели (ортогональная карта глубины, ближняя поверхность по 5-му перцентилу, чтобы ручки не считались): доля силуэта, где поверхность
   глубже ближней на ≥ `niche_depth` габарита по глубине. У настоящего стеллажа/открытого шкафа это десятки процентов (полки, задняя стенка далеко), у плиты с нарисованным — ≈ 0.
   «На фото ниша» определяется по ТИПУ (слово из `niche_words` в названии/роли — стеллаж, полка, гардероб, этажерка), не по артикулу: фото ниши по цвету не отличить от рисунка.
2. `render_lit()` — кадр с камеры, подобранной по силуэту, со светом: цвет × ламберт (свет сверху-слева-спереди) × затенение ниш по карте глубины (SSAO-lite).
Правила — `tools/scout/rules/forma-check.json` → `niche`.
"""
from __future__ import annotations

import numpy as np


def _load(glb: str):
    """V (N,3), F (M,3), C (M,3) uint8 — вершины, грани, цвет грани из текстуры (как в forma_check.render_color)."""
    import trimesh
    s = trimesh.load(glb, force='scene')
    geoms = [g for g in s.geometry.values() if hasattr(g, 'faces') and len(g.faces)]
    V = np.concatenate([g.vertices for g in geoms]).astype(np.float64)
    pf, pc, off = [], [], 0
    for g in geoms:
        F = np.asarray(g.faces)
        col = np.full((len(F), 3), 170, np.uint8)
        try:
            tex = np.array(g.visual.material.baseColorTexture.convert('RGB'))
            uv = np.asarray(g.visual.uv)[F].mean(1)
            hh, ww = tex.shape[:2]
            col = tex[np.clip(((1 - uv[:, 1]) * hh).astype(int), 0, hh - 1), np.clip((uv[:, 0] * ww).astype(int), 0, ww - 1)]
        except Exception:  # noqa: BLE001 — без текстуры: цвет материала (заплатка задней стенки), иначе серый
            try:
                col[:] = np.array(g.visual.material.baseColorFactor[:3], np.uint8)
            except Exception:  # noqa: BLE001
                pass
        pf.append(F + off)
        pc.append(col)
        off += len(g.vertices)
    return V, np.concatenate(pf), np.concatenate(pc)


def _thin(V, F, C, max_faces):
    if len(F) > max_faces:
        st = -(-len(F) // max_faces)
        F, C = F[::st], C[::st]
    return V, F, C


def relief(glb: str, yaw_deg: float, R: dict, px: int = 360) -> dict:
    """Доля силуэта, где поверхность глубже ближней на ≥ niche_depth·D; ось фронта — ближайшая к направлению подобранной камеры (±x или ±z), ось вверх — y."""
    import cv2
    V, F, C = _load(glb)
    V, F, C = _thin(V, F, C, 120000)
    yaw = np.radians(yaw_deg)
    if abs(np.sin(yaw)) > 0.7071:            # камера смотрит сбоку: фронт — ось x
        ax, other, sgn = 0, 2, (1.0 if np.sin(yaw) > 0 else -1.0)
    else:
        ax, other, sgn = 2, 0, (1.0 if np.cos(yaw) > 0 else -1.0)
    t = -sgn * V[:, ax]                       # растёт от камеры вглубь
    u, v = V[:, other], V[:, 1]
    # u слева направо при взгляде вдоль +t: у камеры по +ось ax (sgn>0) вправо — это +other при ax=2? знак на долю не влияет — считаем только по глубине
    sc = (px - 8) / max(float(u.max() - u.min()), float(v.max() - v.min()), 1e-9)
    X = (u - u.min()) * sc + 4
    Y = (v.max() - v) * sc + 4
    W, H = int(np.ceil((u.max() - u.min()) * sc)) + 8, int(np.ceil((v.max() - v.min()) * sc)) + 8
    tf = t[F].mean(1)
    order = np.argsort(-tf)                   # дальние первыми, ближние поверх
    pts = np.round(np.stack([X[F[order]], Y[F[order]]], axis=2) * 16).astype(np.int32)
    zb = np.full((H, W), np.nan, np.float32)
    m = np.zeros((H, W), np.uint8)
    tv = tf[order].astype(np.float32)
    for k in range(len(order)):
        cv2.fillConvexPoly(zb, pts[k], float(tv[k]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(m, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    mk = m > 0
    D = float(t.max() - t.min())
    if mk.sum() < 100 or D <= 0:
        return {'глубина_габарит_доля_высоты': 0.0, 'ниши_доля': 0.0}
    z = zb[mk]
    z = z[np.isfinite(z)]
    front = float(np.percentile(z, 5))
    rel = (z - front) / D
    return {'ниши_доля': round(float((rel >= R['niche_depth']).mean()), 3), 'ниши_глубже_пол_доля': round(float((rel >= 0.5).mean()), 3),
            'габарит_глубина_доля_высоты': round(D / float(v.max() - v.min()), 3), 'ось_фронта': 'xz'[ax // 2] if ax in (0, 2) else '?'}


def expects_niches(role: str | None, name: str | None, R: dict) -> bool:
    import re
    s = f'{role or ""} {name or ""}'.lower()
    s = re.sub(r'\b(?:с|со|без|на)\s+(?:\w+\s+){0,2}?полк\w*', ' ', s)         # «шкаф с полками», «тумба со стеклянной полкой» — закрытая мебель, не открытый стеллаж
    return any(w in s for w in R['niche_words'])


def render_lit(glb: str, yaw: float, el: float, px: int = 640) -> np.ndarray:
    """RGBA-кадр со светом: цвет × (0,40 + 0,60·ламберт) × затенение ниш (глубже соседей). Камера — как у `forma_check.project`."""
    import cv2
    import forma_check as FC
    V, F, C = _load(glb)
    V, F, C = _thin(V, F, C, 900000)
    xy, z = FC.project(V, yaw, el, px)
    # нормали граней и направление света в системе камеры: свет сверху-слева-спереди относительно взгляда
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    nl = np.linalg.norm(n, axis=1, keepdims=True)
    n = n / np.maximum(nl, 1e-12)
    yr, er = np.radians(yaw), np.radians(el)
    toward_cam = np.array([np.cos(er) * np.sin(yr), np.sin(er), np.cos(er) * np.cos(yr)])
    right = np.cross(-toward_cam, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, -toward_cam)
    light = toward_cam * 0.6 + up * 0.7 - right * 0.5
    light /= np.linalg.norm(light)
    lam = np.abs(n @ light)                    # сетка без согласованного обхода — берём модуль (двусторонний свет)
    shade = 0.40 + 0.60 * lam
    zf = z[F].mean(1)
    order = np.argsort(-zf)
    pts = np.round(xy[F[order]] * 16).astype(np.int32)
    col = (C[order].astype(np.float32) * shade[order][:, None]).clip(0, 255).astype(np.uint8)
    img = np.zeros((px, px, 3), np.uint8)
    m = np.zeros((px, px), np.uint8)
    zb = np.full((px, px), np.nan, np.float32)
    zv = zf[order].astype(np.float32)
    for k in range(len(order)):
        cv2.fillConvexPoly(img, pts[k], tuple(int(x) for x in col[k]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(m, pts[k], 255, lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(zb, pts[k], float(zv[k]), lineType=cv2.LINE_8, shift=4)
    # щели между тонкими гранями (после прореживания) — не «дырки»: закрываем маску и берём цвет/глубину из соседей
    mc = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
    gap = mc & (m == 0)
    if gap.any():
        w = cv2.blur((m > 0).astype(np.float32), (5, 5))
        for ch in range(3):
            fill = cv2.blur(img[..., ch].astype(np.float32) * (m > 0), (5, 5)) / np.maximum(w, 1e-3)
            img[..., ch][gap] = fill[gap].clip(0, 255).astype(np.uint8)
        zfill = cv2.blur(np.nan_to_num(zb, nan=0.0) * (m > 0), (5, 5)) / np.maximum(w, 1e-3)
        zb[gap] = zfill[gap]
        m[gap] = 255
    mk = m > 0
    if mk.any():
        zz = np.where(mk, zb, np.nanmax(zb[mk]))
        zz = np.nan_to_num(zz, nan=float(np.nanmax(zb[mk])))
        rng = float(np.nanmax(zb[mk]) - np.nanmin(zb[mk])) or 1.0
        blur = cv2.GaussianBlur(zz.astype(np.float32), (0, 0), px / 40)
        occ = np.clip((zz - blur) / (rng * 0.08), 0, 1)       # глубже усреднённых соседей → ниша → темнее
        img = (img.astype(np.float32) * (1 - 0.55 * occ)[..., None]).clip(0, 255).astype(np.uint8)
    return np.dstack([img, m])
