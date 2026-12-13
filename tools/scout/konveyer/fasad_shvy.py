#!/usr/bin/env python3
"""Швы фасада кодом (T-fasad-shvy, план .memory_bank/plans/fasad-shvy-kodom-01.md; владелец TG 5389).

ЧТО ДЕЛАЕТ. Direct3D стирает тонкие линии фасада корпусной мебели (швы дверок, линия ящиков). Здесь швы ищутся на ФОТО товара (тёмные прямые линии на фасаде, выпрямленном по камере позы),
переносятся на переднюю плоскость модели и прорезаются канавками. Размеры канавки — доли ширины фасада из tools/scout/rules/fasad-shvy.json (по типу), ID товаров в коде нет.
ЧТО ЧИСТИТ. «Direct3D стёр шов / слил ящики в плиту / волна на фасаде». НЕ чистит: форму корпуса, ручки, цвет. Порядок конвейера: после формы, до цвета (геометрия без текстуры).
КАДР. Модель — в ракурсе фото (как после shape_align.align, камера Pixal3D: fov 0,35, камера на +Z); `--pose поза.json` — модель в своих осях: поворачивается в кадр фото и обратно.
ЯДРА. Наши ядра (CPU, numpy/cv2/trimesh), 0 долл.

    fasad_shvy.py --mesh форма.glb --photo товар.rgba.png --out готовая.glb --json паспорт.json [--preview превью.png] [--pose поза.json]
    fasad_shvy.py --selftest

КОД ВЫХОДА: 0 — швы прорезаны; 3 — не резали (причина в паспорте: поза не совпала, швов не найдено, проверка не прошла); 2 — ошибка входа.
Отказ — нормальный исход: сомнение → форма остаётся как была.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, '..', 'salad', 'trellis'))
RULES_PATH = os.path.join(_HERE, '..', 'rules', 'fasad-shvy.json')
FOV = 0.35                      # камера позы (как shape_align.FOV_RAD)
DIST = 0.5 / np.tan(FOV / 2.0)


def rules(path=None):
    with open(path or RULES_PATH, encoding='utf-8') as fh:
        return {k: v for k, v in json.load(fh).items() if not k.startswith('_')}


def _tolh(pl, R):
    """Допуск «на плоскости фасада», единицы куба: не меньше правила и не меньше 3σ волнистости самой формы (Pixal3D без нормалей — волны в сантиметр), не больше 0,02."""
    return float(min(0.02, max(R['ploskost_dolya'], 3.0 * pl.get('sigma_h', 0.0))))


def kategoriya_podhodit(rol, R=None):
    """Белый список ролей корпусной мебели с фасадами (rules `kategorii`, TG 5425): роль точно в списке; пустая/неизвестная роль — не подходит (fail-closed)."""
    R = R or rules()
    return (rol or '').strip().lower() in set(R.get('kategorii') or [])


def _W():
    import worker_trellis as W
    return W


# ---------- камера: форма ↔ фото ----------
def kamera(V, F, square, W):
    """→ dict(p, c, s, sb, tx, ty, iou): куб формы (to_cube), масштаб камеры и сдвиг фото, как делает поиск позы (fix_sigma)."""
    p, c, s, _ = W.to_cube(V, 0.0, 0.0)
    A = W.photo_mask(square, W.FIT_N)
    cache = {}

    def at(sc):
        k = round(float(sc), 5)
        if k not in cache:
            uu, vv, _d = W.project_cube(p, FOV, DIST, k)
            cache[k] = W.fit_similarity(A, W.surface_mask(uu, vv, F, W.FIT_N), fix_sigma=True)
        return cache[k][3]
    sb = max(np.geomspace(0.4, 2.5, 15), key=at)
    for step in (0.1, 0.03, 0.01):
        sb = max([sb * (1 + step * j) for j in (-2, -1, 0, 1, 2)], key=at)
    _sg, tx, ty, iou = cache[round(float(sb), 5)]
    return {'p': p, 'c': c, 's': s, 'sb': float(sb), 'tx': float(tx), 'ty': float(ty), 'iou': float(iou)}


def na_foto(P, cam):
    """Точки куба → координаты квадратной вырезки фото [0, 1]²."""
    W = _W()
    u, v, _d = W.project_cube(P, FOV, DIST, cam['sb'])
    return u - cam['tx'], v - cam['ty']


# ---------- передняя плоскость ----------
def perednyaya_ploskost(p, F, R):
    """Передняя плоскость: направление нормали — пик площади граней, смотрящих на камеру; смещение — внешний пик площади вдоль нормали.
    → dict(nf, ex, ey, off, a0, a1, b0, b1, sigma_h) или None."""
    tri = p[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ar = np.linalg.norm(n, axis=1) / 2.0
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    ok = n[:, 2] > 0.6
    if ok.sum() < 20:
        return None
    yaw = np.degrees(np.arctan2(n[ok, 0], n[ok, 2]))
    pit = np.degrees(np.arcsin(np.clip(n[ok, 1], -1, 1)))
    H, ye, pe = np.histogram2d(yaw, pit, bins=[np.arange(-90, 91, 1.0), np.arange(-90, 91, 1.0)], weights=ar[ok])
    iy, ip = np.unravel_index(np.argmax(H), H.shape)
    y0, p0 = ye[iy] + 0.5, pe[ip] + 0.5
    nd = np.stack([np.sin(np.radians(y0)) * np.cos(np.radians(p0)), np.sin(np.radians(p0)), np.cos(np.radians(y0)) * np.cos(np.radians(p0))])
    near = ok & (n @ nd > np.cos(np.radians(3.0)))
    nf = (n[near] * ar[near, None]).sum(0)
    nf /= np.linalg.norm(nf)
    near = n @ nf > np.cos(np.radians(R['ugol_grad'] if 'ugol_grad' in R else 5.0))
    cen = tri.mean(1)
    dd = cen @ nf
    # внешний пик: смещения граней с нормалью ≈ nf; бин 0,3 % габарита
    bins = np.arange(dd[near].min() - 1e-6, dd[near].max() + 0.003, 0.003)
    hh, be = np.histogram(dd[near], bins=bins, weights=ar[near])
    top = np.where(hh >= 0.25 * hh.max())[0].max()
    sel = near & (np.abs(dd - (be[top] + be[top + 1]) / 2) < 0.004)
    if sel.sum() < 10:
        return None
    dtop = float(np.average(dd[sel], weights=ar[sel]))
    # волнистый фасад (Pixal3D без нормалей): внешний пик — лишь выступающий клочок; плоскость и габарит — по всем граням в полосе под ним
    sel = near & (dd > dtop - R.get('polosa_ploskosti', 0.012)) & (dd < dtop + 0.004)
    off = float(np.average(dd[sel], weights=ar[sel]))
    band = near & (dd > dtop - 2 * R.get('polosa_ploskosti', 0.012)) & (dd < dtop + 0.006)
    up = np.array([0.0, 1.0, 0.0])
    ey = up - (up @ nf) * nf
    ey /= np.linalg.norm(ey)
    ex = np.cross(ey, nf)
    vi = np.unique(F[band].ravel())
    pv = p[vi][:: max(1, len(vi) // 20000)]
    # крен фасада в своей плоскости: поворот осей на угол с минимальным габаритным прямоугольником (вертикаль «вверх» кадра может стоять с креном, если поза без него)
    def _ploshchad(th):
        c, s_ = np.cos(th), np.sin(th)
        aa, bb = pv @ (c * ex + s_ * ey), pv @ (-s_ * ex + c * ey)
        la, ha = np.percentile(aa, [0.5, 99.5])
        lb, hb = np.percentile(bb, [0.5, 99.5])
        return (ha - la) * (hb - lb)
    ths = np.radians(np.arange(-8.0, 8.01, 0.25))
    th = float(ths[int(np.argmin([_ploshchad(t) for t in ths]))])
    ex, ey = np.cos(th) * ex + np.sin(th) * ey, -np.sin(th) * ex + np.cos(th) * ey
    A_, B_ = p[vi] @ ex, p[vi] @ ey
    a0, a1 = np.percentile(A_, [0.5, 99.5])
    b0, b1 = np.percentile(B_, [0.5, 99.5])
    return {'kren_grad': float(np.degrees(th)), 'pts': pv, 'nf': nf, 'ex': ex, 'ey': ey, 'off': off, 'a0': float(a0), 'a1': float(a1), 'b0': float(b0), 'b1': float(b1),
            'yaw_grad': float(np.degrees(np.arctan2(nf[0], nf[2]))), 'pitch_grad': float(np.degrees(np.arcsin(nf[1]))),
            'sigma_h': float(np.sqrt(np.average((dd[sel] - off) ** 2, weights=ar[sel])))}


def _naklon_linij(binr, R):
    """Медианный наклон длинных прямых линий выпрямленного фото, градусы (к ближайшей оси), и число отрезков; None — линий мало или разброс велик."""
    import cv2
    ny, nx = binr.shape
    ls = cv2.HoughLinesP((binr > 0).astype(np.uint8) * 255, 1, np.pi / 1800, threshold=int(0.15 * nx), minLineLength=int(0.25 * min(nx, ny)), maxLineGap=int(0.02 * nx))
    if ls is None:
        return None, 0
    an = []
    for x1, y1, x2, y2 in ls.reshape(-1, 4):
        a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        a = (a + 45.0) % 90.0 - 45.0
        if abs(a) < 12.0:
            an.append(a)
    if len(an) < 2:
        return None, len(an)
    m = float(np.median(an))
    if float(np.median(np.abs(np.array(an) - m))) > 1.0:
        return None, len(an)
    return m, len(an)


def povernut_ploskost(pl, dth_grad):
    """Поворот осей фасада в его плоскости на dth; границы по тем же вершинам фасада."""
    th = np.radians(dth_grad)
    ex, ey = np.cos(th) * pl['ex'] + np.sin(th) * pl['ey'], -np.sin(th) * pl['ex'] + np.cos(th) * pl['ey']
    A_, B_ = pl['pts'] @ ex, pl['pts'] @ ey
    a0, a1 = np.percentile(A_, [0.5, 99.5])
    b0, b1 = np.percentile(B_, [0.5, 99.5])
    q = dict(pl)
    q.update({'ex': ex, 'ey': ey, 'a0': float(a0), 'a1': float(a1), 'b0': float(b0), 'b1': float(b1), 'kren_grad': pl['kren_grad'] + dth_grad})
    return q


def vypryamit(square, pl, cam, nx):
    """Фото фасада по плоскости: сетка nx × ny (верх — b1) → (серый L 0..255, альфа 0..1)."""
    import cv2
    ny = max(8, int(round(nx * (pl['b1'] - pl['b0']) / (pl['a1'] - pl['a0']))))
    a = pl['a0'] + (np.arange(nx) + 0.5) / nx * (pl['a1'] - pl['a0'])
    b = pl['b1'] - (np.arange(ny) + 0.5) / ny * (pl['b1'] - pl['b0'])
    A_, B_ = np.meshgrid(a, b)
    P = A_[..., None] * pl['ex'] + B_[..., None] * pl['ey'] + pl['off'] * pl['nf']
    u, v = na_foto(P.reshape(-1, 3), cam)
    arr = np.asarray(square.convert('RGBA')).astype(np.float32)
    hh, ww = arr.shape[:2]
    mx = (u * ww - 0.5).reshape(ny, nx).astype(np.float32)
    my = (v * hh - 0.5).reshape(ny, nx).astype(np.float32)
    rgb = cv2.remap(arr[..., :3], mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    al = cv2.remap(arr[..., 3] / 255.0, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    gray = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    return gray, al


# ---------- поиск прямых линий ----------
def linii(binr, R):
    """Бинарная карта «линия» (ny × nx) → список {'vid': 'v'|'h', 'pos', 'lo', 'hi'} в пикселях. Вертикальные — вдоль y, горизонтальные — вдоль x."""
    import cv2
    ny, nx = binr.shape
    binr = binr.astype(np.uint8)
    out = []
    for vid in ('v', 'h'):
        thick = R['tolshchina_max_dolya'] * nx + 12 + 0.05 * (ny if vid == 'v' else nx)      # + допуск на остаточный наклон линии (~3°)
        if vid == 'v':
            Lk, ln = max(5, int(R['dlina_min_dolya'] * ny)), ny
            pre = cv2.dilate(binr, np.ones((1, 9), np.uint8))
            ker = cv2.getStructuringElement(cv2.MORPH_RECT, (1, Lk))
            edge = int(R['otstup_kraj_dolya'] * nx)
        else:
            Lk, ln = max(5, int(R['dlina_min_dolya'] * nx)), nx
            pre = cv2.dilate(binr, np.ones((9, 1), np.uint8))
            ker = cv2.getStructuringElement(cv2.MORPH_RECT, (Lk, 1))
            edge = int(R['otstup_kraj_dolya'] * nx)               # одинаково по осям: борт у кромки не шов
        op = cv2.morphologyEx(pre, cv2.MORPH_OPEN, ker)
        n, lab, st, _c = cv2.connectedComponentsWithStats(op)
        found = []
        for i in range(1, n):
            x, y, w, h, _ar = st[i]
            length, th = (h, w) if vid == 'v' else (w, h)
            if length < Lk or th > thick:
                continue
            ys, xs = np.nonzero((lab[y:y + h, x:x + w] == i) & (binr[y:y + h, x:x + w] > 0))
            if len(xs) == 0:
                continue
            pos = (xs.mean() + x) if vid == 'v' else (ys.mean() + y)
            lo, hi = (y, y + h) if vid == 'v' else (x, x + w)
            lim = nx if vid == 'v' else ny
            if pos < edge or pos > lim - edge:
                continue
            found.append({'vid': vid, 'pos': float(pos), 'lo': float(lo), 'hi': float(hi)})
        found.sort(key=lambda d: d['pos'])
        merged = []
        mg = R['sliyanie_dolya'] * nx
        for f in found:
            if merged and abs(f['pos'] - merged[-1]['pos']) < mg and f['lo'] < merged[-1]['hi'] and f['hi'] > merged[-1]['lo']:
                m = merged[-1]
                m['pos'] = (m['pos'] + f['pos']) / 2
                m['lo'], m['hi'] = min(m['lo'], f['lo']), max(m['hi'], f['hi'])
            else:
                merged.append(dict(f))
        out += merged
    return out


def shvy_foto(gray, al, R):
    """Выпрямленное фото → швы: тёмные тонкие линии внутри предмета (тёмнее локального фона на `kontrast_min`)."""
    import cv2
    nx = gray.shape[1]
    k = int(0.03 * nx) // 2 * 2 + 1
    bg = cv2.medianBlur(np.clip(gray, 0, 255).astype(np.uint8), k).astype(np.float32)
    dark = bg - gray
    inside = cv2.erode((al > 0.95).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    binr = (dark > R['kontrast_min']) & inside
    binr = cv2.morphologyEx(binr.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    light = (-dark > R['kontrast_min']) & inside                                   # светлее локального фона: край ниши/торец — только опора шва
    light = cv2.morphologyEx(light.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    ny = gray.shape[0]
    sv = [t for t in linii(light, R) if t['vid'] == 'v' and (t['hi'] - t['lo']) / ny >= R['opora_svetlaya_dlina_dolya']]     # только ВЕРТИКАЛИ достаточной длины: стенка ниши, торец ящика (ящичные швы упираются в них); светлые горизонтальные кромки и блики по дереву швы не держат
    return linii(binr, R), binr, sv


def opora(sh, nx, ny, R, extra=()):
    """Шов конструктивный, если оба конца упираются в кромку фасада или в другой (перпендикулярный) шов; отрезок посреди панели — рисунок дерева, тень, ручка, не шов.
    Повторяется до устойчивости (шов без опоры снимает опору у соседей). `extra` — опорные линии, которые сами не режутся и не снимаются (светлые края: стенка ниши, торец ящика — на фото
    они светлее фона, а не темнее, поэтому швом не видны, но ящичный шов в них упирается; 96864005, r4 12.12). → (оставшиеся, отброшенные)."""
    tol = R['opora_dolya'] * nx
    keep = list(sh)
    out = []
    while True:
        bad = None
        for s in keep:
            ends = [(s['pos'], s['lo']), (s['pos'], s['hi'])] if s['vid'] == 'v' else [(s['lo'], s['pos']), (s['hi'], s['pos'])]
            for (x, y) in ends:
                if x < tol or x > nx - tol or y < tol or y > ny - tol:
                    continue
                sup = False
                for t in keep + list(extra):
                    if t is s or t['vid'] == s['vid']:
                        continue
                    if t['vid'] == 'v':
                        sup |= abs(x - t['pos']) <= tol and t['lo'] - tol <= y <= t['hi'] + tol
                    else:
                        sup |= abs(y - t['pos']) <= tol and t['lo'] - tol <= x <= t['hi'] + tol
                if not sup:
                    bad = s
                    break
            if bad is not None:
                break
        if bad is None:
            return keep, out
        keep = [s for s in keep if s is not bad]
        out.append(bad)


def _normali(p, F):
    """Нормали вершин (по площади граней)."""
    fn = np.cross(p[F[:, 1]] - p[F[:, 0]], p[F[:, 2]] - p[F[:, 0]])
    vn = np.zeros_like(p)
    for k in range(3):
        np.add.at(vn, F[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)


# ---------- щель, уже нарисованная в текстуре ----------
_BARI = np.array([[1 / 3, 1 / 3, 1 / 3], [.6, .2, .2], [.2, .6, .2], [.2, .2, .6], [.45, .45, .1], [.1, .45, .45], [.45, .1, .45]])


def fasad_tekstury(p, F, uv, img, pl, R, nx):
    """Яркость текстуры модели на фасаде в пикселях выпрямленного кадра (ny×nx, строка 0 — верх). uv — по вершинам КАЖДОГО угла грани (n_граней×3×2, начало — левый верх, как в glTF).
    Где фасада нет — NaN."""
    import cv2
    Wf, Hf = pl['a1'] - pl['a0'], pl['b1'] - pl['b0']
    ny = max(8, int(round(nx * Hf / Wf)))
    h = p @ pl['nf'] - pl['off']
    sel = ((_normali(p, F) @ pl['nf'] > R['okno_shva_nz_min']) & (np.abs(h) < R['okno_shva_hmax_dolya'] * Wf))[F].all(1)      # тот же «фасад», что у окна шва
    seryj = np.asarray(img.convert('L'), np.float32)
    H, W_ = seryj.shape
    tochki = np.einsum('kj,fjc->fkc', _BARI, p[F[sel]]).reshape(-1, 3)
    u = np.einsum('kj,fjc->fkc', _BARI, uv[sel]).reshape(-1, 2) % 1.0
    znach = seryj[np.minimum((u[:, 1] * H).astype(int), H - 1), np.minimum((u[:, 0] * W_).astype(int), W_ - 1)]
    ix = ((tochki @ pl['ex'] - pl['a0']) / Wf * nx).astype(int)
    iy = ((pl['b1'] - tochki @ pl['ey']) / Hf * ny).astype(int)
    ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
    idx = iy[ok] * nx + ix[ok]
    summa = np.bincount(idx, weights=znach[ok], minlength=nx * ny).reshape(ny, nx).astype(np.float32)
    chislo = np.bincount(idx, minlength=nx * ny).reshape(ny, nx).astype(np.float32)
    summa, chislo = cv2.GaussianBlur(summa, (0, 0), 1.2), cv2.GaussianBlur(chislo, (0, 0), 1.2)
    return np.where(chislo > 0.05, summa / np.maximum(chislo, 1e-6), np.nan)


def shvy_po_shchelyam(sh, tx, R):
    """Шов фото сдвигается на тёмную линию текстуры рядом (±`shchel_poisk_dolya` ширины), чтобы канавка не легла второй линией рядом с нарисованной щелью. Линия берётся, только если
    она темнее окрестности на `shchel_kontrast_min` по середине отрезка и темна на большей части его длины (рисунок дерева рвётся). → (швы, [{vid, sdvig_px, temnee}])."""
    import warnings
    ny, nx = tx.shape
    lim = int(round(R.get('shchel_poisk_dolya', 0.0) * nx))
    kontr, dolya = R.get('shchel_kontrast_min', 14), R.get('shchel_dolya_dliny', 0.6)
    out, zhurnal = [], []
    for s in sh:
        t = tx if s['vid'] == 'v' else tx.T
        lo, hi = max(0, int(s['lo'])), min(t.shape[0], int(np.ceil(s['hi'])))
        pos = int(round(s['pos']))
        x0, x1 = max(0, pos - 2 * lim), min(t.shape[1], pos + 2 * lim + 1)
        blok = t[lo:hi, x0:x1]
        novyj = s
        if lim > 0 and blok.size and np.isfinite(blok).mean() > 0.5:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)                            # пустые столбцы дают NaN — они отсеиваются ниже
                prof, fon = np.nanmedian(blok, axis=0), np.nanmedian(blok, axis=1)
            okno = np.arange(max(x0, pos - lim), min(x1, pos + lim + 1)) - x0
            okno = okno[np.isfinite(prof[okno])]
            if len(okno):
                i = int(okno[np.argmin(prof[okno])])
                temnee = float(np.nanmedian(prof) - prof[i])
                stolb = blok[:, i]
                m = np.isfinite(stolb) & np.isfinite(fon)
                if temnee >= kontr and m.any() and float(np.mean(stolb[m] < fon[m] - kontr / 2)) >= dolya:
                    d = x0 + i - pos
                    novyj = {**s, 'pos': s['pos'] + d}
                    zhurnal.append({'vid': s['vid'], 'sdvig_px': int(d), 'temnee': round(temnee, 1)})
        out.append(novyj)
    return out, zhurnal


# ---------- сетка: локальное разбиение без разрывов и канавки ----------
def _dist_shvov(a, b, seg):
    """Расстояние точек (a, b) до ближайшего из отрезков seg=[(a0,b0,a1,b1)] в плоскости."""
    d = np.full(a.shape, np.inf)
    for a0, b0, a1, b1 in seg:
        da, db = a1 - a0, b1 - b0
        L2 = da * da + db * db
        t = np.clip(((a - a0) * da + (b - b0) * db) / max(L2, 1e-18), 0, 1)
        d = np.minimum(d, np.hypot(a - (a0 + t * da), b - (b0 + t * db)))
    return d


def razbit(V, F, isf, mark_fn, rounds=7):
    """Конформное разбиение рёбер (без «висячих» узлов): помеченное ребро режется пополам, грань — на 2/3/4. `isf` (флаг «на фасаде») наследуют середины."""
    for _ in range(rounds):
        key = np.sort(F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
        flat = key[:, 0].astype(np.int64) * len(V) + key[:, 1]
        uk, inv = np.unique(flat, return_inverse=True)
        e = np.stack([uk // len(V), uk % len(V)], axis=1)
        mark = mark_fn(V, e, isf)
        if not mark.any():
            break
        inv = inv.reshape(-1, 3)
        mid = np.full(len(uk), -1, np.int64)
        mid[mark] = len(V) + np.arange(int(mark.sum()))
        V = np.vstack([V, 0.5 * (V[e[mark, 0]] + V[e[mark, 1]])])
        isf = np.concatenate([isf, isf[e[mark, 0]] & isf[e[mark, 1]]])
        m = mark[inv]
        cnt = m.sum(1)
        new = [F[cnt == 0]]
        i3 = np.where(cnt == 3)[0]
        if len(i3):
            a, b, c = F[i3, 0], F[i3, 1], F[i3, 2]
            m0, m1, m2 = mid[inv[i3, 0]], mid[inv[i3, 1]], mid[inv[i3, 2]]
            new += [np.stack(x, 1) for x in ((a, m0, m2), (m0, b, m1), (m2, m1, c), (m0, m1, m2))]
        i1 = np.where(cnt == 1)[0]
        if len(i1):
            k = np.argmax(m[i1], axis=1)
            r = np.arange(len(i1))
            pp, qq, rr = F[i1, k], F[i1, (k + 1) % 3], F[i1, (k + 2) % 3]
            mm = mid[inv[i1, k]]
            new += [np.stack((pp, mm, rr), 1), np.stack((mm, qq, rr), 1)]
        i2 = np.where(cnt == 2)[0]
        if len(i2):
            k = np.argmin(m[i2], axis=1)
            a, b, c = F[i2, (k + 1) % 3], F[i2, (k + 2) % 3], F[i2, k]
            m0 = mid[inv[i2, (k + 1) % 3]]
            m1 = mid[inv[i2, (k + 2) % 3]]
            new += [np.stack((m0, b, m1), 1), np.stack((a, m0, m1), 1), np.stack((a, m1, c), 1)]
        F = np.vstack(new)
    return V, F, isf


def prorezat(p, F, pl, shvy_ab, R, sdvig=False):
    """Канавки по швам (отрезки в плоскости, единицы куба) на фасаде формы p (куб). → (p', F', отчёт).
    sdvig=True — для РАСКРАШЕННОЙ модели (к2, совет 318 P2): топология и порядок вершин не меняются (текстура и UV целы), канавка — только сдвиг существующих вершин по нормали фасада
    профилем «плавная впадина» шириной `sdvig_poluchirina_shag` шагов сетки фасада в каждую сторону и глубиной не меньше `sdvig_glubina_dolya` ширины фасада."""
    nf, ex, ey = pl['nf'], pl['ex'], pl['ey']
    Wf = pl['a1'] - pl['a0']
    w, d = R['shirina_dolya'] * Wf, R['glubina_dolya'] * Wf
    tolh = _tolh(pl, R)
    a, b, h = p @ ex, p @ ey, p @ nf - pl['off']
    inset = R['kraj_dolya'] * Wf                              # у кромки фасада (фаска, борт) сетку не трогаем: иначе рваный край
    def _ss(x):                                             # плавная ступень 0…1
        x = np.clip(x, 0.0, 1.0)
        return x * x * (3 - 2 * x)
    ed = np.minimum.reduce([a - pl['a0'], pl['a1'] - a, b - pl['b0'], pl['b1'] - b])      # расстояние до кромки фасада
    wh = _ss((tolh - np.abs(h)) / (0.5 * tolh))
    # окно у шва: волна формы (косые складки Direct3D) у самой канавки уходит в плоскость независимо от узкого допуска `tolh` — иначе от складки у шва остаётся тёмный косой «залом» (ТВ-тумба 96864005, r4/директор 12.12);
    # плоско в радиусе r1, плавно в ноль к r2, складки выше `okno_shva_hmax_dolya` (стенка ниши, нога) не трогаем
    r1, r2, hm_ = R['okno_shva_r1_dolya'] * Wf, R['okno_shva_r2_dolya'] * Wf, R['okno_shva_hmax_dolya'] * Wf
    dsh = _dist_shvov(a, b, shvy_ab)
    fn = np.cross(p[F[:, 1]] - p[F[:, 0]], p[F[:, 2]] - p[F[:, 0]])                      # нормали вершин: складка волны — наклон до ~60° к фасаду, стенка ниши/торец — почти поперёк (их не трогаем)
    vn = np.zeros_like(p)
    for k in range(3):
        np.add.at(vn, F[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)
    nz = np.abs(vn @ nf)
    wh = np.maximum(wh, _ss((r2 - dsh) / (r2 - r1)) * _ss((hm_ - np.abs(h)) / (0.25 * hm_)) * _ss((nz - R['okno_shva_nz_min']) / 0.2))
    wgt = wh * _ss((ed - inset) / (2 * inset))                                          # вес выравнивания: у кромки и у границы «плоского» плавно в ноль — без ступеньки
    ring = (dsh > r2) & (dsh < 1.6 * r2) & (np.abs(h) < hm_) & (ed > inset) & (nz > R['okno_shva_nz_min'])             # кольцо за окном: волна, которая остаётся рядом с выровненным — это и есть залом
    zalom = float(np.percentile(np.abs(h[ring]), 99) / Wf) if ring.sum() > 50 else 0.0
    isf = wgt > 0.5
    V = p.copy()
    if R['vyrovnyat'] and not sdvig:                        # раскрашенную не выравниваем: в текстуре запечена тень старой волны, а край выровненной зоны даёт валики (совет 325)
        V -= (h * wgt)[:, None] * nf                        # фасад — в одну плоскость: волна Direct3D уходит, остаются только прорезанные швы
    nv0 = len(V)
    if sdvig:
        ee = np.concatenate([F[:, [0, 1]], F[:, [1, 2]]])
        ob = isf[ee[:, 0]] & isf[ee[:, 1]]
        step = float(np.median(np.linalg.norm(p[ee[ob, 0]] - p[ee[ob, 1]], axis=1))) if ob.any() else 0.0
        hw = max(R['sdvig_poluchirina_shag'] * step, 0.5 * w)               # половина ширины канавки: не уже, чем сетка способна показать
        d = max(d, R['sdvig_glubina_dolya'] * Wf)
        dist = _dist_shvov(V @ ex, V @ ey, shvy_ab)
        t = np.clip(dist / hw, 0.0, 1.0)
        g = d * (1 - t * t * (3 - 2 * t))
        g[~isf] = 0.0
        V = V - g[:, None] * nf
        rep = {'rezhim': 'sdvig', 'shirina_w': float(2 * hw), 'glubina_d': float(d), 'shag_setki': step, 'vershin_bylo': int(nv0), 'vershin_stalo': int(nv0), 'prirost_dolya': 0.0,
               'vershin_na_fasade': int(isf.sum()), 'vershin_v_kanavke': int((g > 0.05 * d).sum()),
               'maks_smeshenie_dolya_fasada': round(float(np.abs(V - p).max() / Wf), 5), 'volna_za_oknom_dolya': 0.0}
        rep['_dlya_proverki'] = V - np.where(isf, p @ nf - pl['off'], 0.0)[:, None] * nf   # фасад без собственной волны: на нём остаются только канавки
        return V, F, rep

    def mark(Vc, e, isf_c):
        ea = Vc[e[:, 0]] - Vc[e[:, 1]]
        long_ = np.linalg.norm(ea, axis=1) > w / 2.0
        both = isf_c[e[:, 0]] & isf_c[e[:, 1]]
        mpt = 0.5 * (Vc[e[:, 0]] + Vc[e[:, 1]])
        near = np.zeros(len(e), bool)
        for pt in (Vc[e[:, 0]], Vc[e[:, 1]], mpt):           # ребро рядом со швом, если рядом шов у любого конца или середины (иначе длинные рёбра от вершин на шве дают широкую V-долину)
            near |= _dist_shvov(pt @ ex, pt @ ey, shvy_ab) < w * 1.2
        return long_ & both & near
    V, F2, isf = razbit(V, F, isf, mark)
    a, b = V @ ex, V @ ey
    dist = _dist_shvov(a, b, shvy_ab)
    t = np.clip((dist - w / 2) / (w / 2), 0, 1)
    g = d * (1 - t * t * (3 - 2 * t))                       # плоское дно до w/2, плавный склон до w
    g[~isf] = 0.0
    V = V - g[:, None] * nf
    rep = {'shirina_w': float(w), 'glubina_d': float(d), 'vershin_bylo': int(nv0), 'vershin_stalo': int(len(V)), 'prirost_dolya': round(len(V) / nv0 - 1, 4),
           'vershin_na_fasade': int(isf.sum()), 'maks_smeshenie_dolya_fasada': round(float(np.abs(V[:nv0] - p).max() / Wf), 5), 'volna_za_oknom_dolya': round(zalom, 5)}
    return V, F2, rep


def shvy_modeli(V, pl, R, nx):
    """Проверка: карта высоты фасада по ВЕРШИНАМ готовой формы → долины глубже половины канавки → те же прямые линии."""
    import cv2
    from scipy.interpolate import griddata
    Wf, Hf = pl['a1'] - pl['a0'], pl['b1'] - pl['b0']
    ny = max(8, int(round(nx * Hf / Wf)))
    a, b, h = V @ pl['ex'], V @ pl['ey'], V @ pl['nf'] - pl['off']
    d = R['glubina_dolya'] * Wf
    keep = (h > -3 * d) & (h < _tolh(pl, R)) & (a > pl['a0']) & (a < pl['a1']) & (b > pl['b0']) & (b < pl['b1'])
    ga = pl['a0'] + (np.arange(nx) + 0.5) / nx * Wf
    gb = pl['b1'] - (np.arange(ny) + 0.5) / ny * Hf
    GA, GB = np.meshgrid(ga, gb)
    hm = griddata(np.stack([a[keep], b[keep]], 1), h[keep], (GA, GB), method='linear', fill_value=0.0)
    deep = cv2.dilate((hm < -2.5 * d).astype(np.uint8), np.ones((41, 41), np.uint8)) > 0          # впадины глубже 2,5 глубин канавки (скос, нога, борт) — не шов, и канавка у них не склеивается с ними
    binr = (hm < -0.5 * d) & ~deep
    binr = cv2.morphologyEx(binr.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    return linii(binr, R), hm


def glubokie_linii(V, pl, R, nx):
    """Прямые ступени формы ДО прорезки: впадины глубже 2,5 глубин канавки (стенка ниши, торец ящика). Шов фото, совпавший с такой ступенью, уже есть в геометрии — канавку рядом
    не режем (24 px параллакса между краем ниши на фото и на форме давали двойную линию: ТВ-тумба 96864005, r4 12.12). → список линий в пикселях кадра."""
    import cv2
    from scipy.interpolate import griddata
    Wf, Hf = pl['a1'] - pl['a0'], pl['b1'] - pl['b0']
    ny = max(8, int(round(nx * Hf / Wf)))
    a, b, h = V @ pl['ex'], V @ pl['ey'], V @ pl['nf'] - pl['off']
    d = R['glubina_dolya'] * Wf
    keep = (h > -3 * d) & (h < _tolh(pl, R)) & (a > pl['a0']) & (a < pl['a1']) & (b > pl['b0']) & (b < pl['b1'])
    if keep.sum() < 10:
        return []
    ga = pl['a0'] + (np.arange(nx) + 0.5) / nx * Wf
    gb = pl['b1'] - (np.arange(ny) + 0.5) / ny * Hf
    GA, GB = np.meshgrid(ga, gb)
    hm = griddata(np.stack([a[keep], b[keep]], 1), h[keep], (GA, GB), method='linear', fill_value=0.0)
    deep = (hm < -2.5 * d).astype(np.uint8)
    # ниша/проём: вершины глубже 3 глубин канавки отброшены выше (keep) — на их месте «дыра» без вершин; её тоже считаем глубокой (иначе линейная интерполяция заливает нишу ровным склоном)
    cover = np.zeros((ny, nx), np.uint8)
    ix = np.clip(((a[keep] - pl['a0']) / Wf * nx).astype(int), 0, nx - 1)
    iy = np.clip(((pl['b1'] - b[keep]) / Hf * ny).astype(int), 0, ny - 1)
    cover[iy, ix] = 1
    cover = cv2.dilate(cover, np.ones((9, 9), np.uint8))
    hole = cv2.morphologyEx((cover == 0).astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    deep = deep | hole
    deep = cv2.morphologyEx(deep, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    kraj = deep & ~cv2.erode(deep, np.ones((3, 3), np.uint8), iterations=2)                    # край впадины — тонкая линия: ступень формы
    return linii(kraj > 0, R)


def sovpal_s_geometriej(s, gl, nx, ny, R):
    """Шов фото s лежит на ступени формы (та же ориентация, ≤ `est_v_modeli_dolya` ширины, перекрытие по длине ≥ 70 % шва) → (линия | None)."""
    lim = R['est_v_modeli_dolya'] * nx
    for g in gl:
        if g['vid'] != s['vid'] or abs(g['pos'] - s['pos']) > lim:
            continue
        ov = min(g['hi'], s['hi']) - max(g['lo'], s['lo'])
        if ov >= 0.7 * (s['hi'] - s['lo']):
            return g
    return None


def gotovye_kanavki(sh, p, F, pl, R, nx):
    """Узкая канавка, которую нейросеть уже вылепила у шва фото (мельче ступеней из glubokie_linii). Вторую рядом не режем — была бы двойная линия (комод 473120:
    вертикаль уже есть на 99 % длины, на 1–4 px в стороне и чуть под углом). Глубина — по каждой строке поперёк шва: середина ниже точек слева и справа,
    плавная волна фасада даёт ноль. → (швы без такой канавки, [{vid, pos_foto_dolya, dolya_dliny, glubina_dolya}])."""
    from scipy.interpolate import griddata
    Wf, Hf = pl['a1'] - pl['a0'], pl['b1'] - pl['b0']
    ny = max(8, int(round(nx * Hf / Wf)))
    a, b, h = p @ pl['ex'], p @ pl['ey'], p @ pl['nf'] - pl['off']
    keep = ((_normali(p, F) @ pl['nf'] > R['okno_shva_nz_min']) & (np.abs(h) < R['okno_shva_hmax_dolya'] * Wf)
            & (a > pl['a0']) & (a < pl['a1']) & (b > pl['b0']) & (b < pl['b1']))
    w = max(2, int(round(R['gotovaya_poluchirina_dolya'] * nx)))
    if keep.sum() < 10 or R['gotovaya_dolya_dliny'] > 1:
        return list(sh), []
    ga = pl['a0'] + (np.arange(nx) + 0.5) / nx * Wf
    gb = pl['b1'] - (np.arange(ny) + 0.5) / ny * Hf
    hm = griddata(np.stack([a[keep], b[keep]], 1), h[keep], tuple(np.meshgrid(ga, gb)), method='linear')
    lim = int(round(R['est_v_modeli_dolya'] * nx))
    rezat, est = [], []
    for s in sh:
        t = hm if s['vid'] == 'v' else hm.T
        pos = int(round(s['pos']))
        blok = t[max(0, int(s['lo'])):int(s['hi']), max(0, pos - lim - w):pos + lim + w + 1]
        if blok.shape[0] == 0 or blok.shape[1] <= 2 * w:
            rezat.append(s)
            continue
        yama = np.nan_to_num((blok[:, :-2 * w] + blok[:, 2 * w:]) / 2 - blok[:, w:-w]).max(1) / Wf
        dolya = float((yama >= R['gotovaya_glubina_dolya']).mean())
        if dolya < R['gotovaya_dolya_dliny']:
            rezat.append(s)
        else:
            est.append({'vid': s['vid'], 'pos_foto_dolya': round(s['pos'] / (nx if s['vid'] == 'v' else ny), 4),
                        'dolya_dliny': round(dolya, 2), 'glubina_dolya': round(float(np.median(yama)), 5)})
    return rezat, est


def v_ploskost(sh, pl, nx):
    """Швы в пикселях выпрямленного кадра → отрезки в плоскости (a0,b0,a1,b1) и доли для паспорта."""
    Wf, Hf = pl['a1'] - pl['a0'], pl['b1'] - pl['b0']
    ny = int(round(nx * Hf / Wf))
    out, dol = [], []
    for s in sh:
        if s['vid'] == 'v':
            a = pl['a0'] + (s['pos'] + 0.5) / nx * Wf
            b0, b1 = pl['b1'] - (s['hi']) / ny * Hf, pl['b1'] - (s['lo']) / ny * Hf
            out.append((a, b0, a, b1))
            dol.append({'vid': 'v', 'x_dolya': round((s['pos'] + 0.5) / nx, 4), 'y_ot': round(s['lo'] / ny, 4), 'y_do': round(s['hi'] / ny, 4)})
        else:
            b = pl['b1'] - (s['pos'] + 0.5) / ny * Hf
            a0, a1 = pl['a0'] + s['lo'] / nx * Wf, pl['a0'] + s['hi'] / nx * Wf
            out.append((a0, b, a1, b))
            dol.append({'vid': 'h', 'y_dolya': round((s['pos'] + 0.5) / ny, 4), 'x_ot': round(s['lo'] / nx, 4), 'x_do': round(s['hi'] / nx, 4)})
    return out, dol


def sovpalo(a_list, b_list, nx, ny, tol_dolya):
    """Швы фото и формы: каждому шву фото — шов формы того же вида в пределах tol_dolya ширины/высоты; и число равно."""
    if len(a_list) != len(b_list):
        return False
    used = set()
    for s in a_list:
        ok = False
        for j, t in enumerate(b_list):
            if j in used or t['vid'] != s['vid']:
                continue
            lim = tol_dolya * (nx if s['vid'] == 'v' else ny)
            if abs(s['pos'] - t['pos']) <= lim:
                used.add(j)
                ok = True
                break
        if not ok:
            return False
    return True


def proverka(sh, sm, hm, d, nx, ny, R):
    """Самопроверка «швы на фото = на форме, ±2 %»: каждый шов фото ПРОРЕЗАН (на ≥70 % длины в окне ±допуск глубже половины канавки), и на форме нет лишних линий (не из наших швов и с опорой на кромку/шов).
    → dict(ok, realizovano[], smeshenie_px[], lishnie)."""
    tol = R['provera_dopusk_dolya'] * nx
    real, shift = [], []
    for s in sh:
        t = np.linspace(s['lo'] + 0.05 * (s['hi'] - s['lo']), s['hi'] - 0.05 * (s['hi'] - s['lo']), 200)
        hit, offs = 0, []
        for q in t:
            if s['vid'] == 'v':
                x0, x1 = int(max(0, s['pos'] - tol)), int(min(nx, s['pos'] + tol + 1))
                y = int(min(ny - 1, max(0, q)))
                row = hm[y, x0:x1]
                j = int(np.argmin(row))
                if row[j] < -0.5 * d:
                    hit += 1
                    offs.append(abs(x0 + j - s['pos']))
            else:
                y0, y1 = int(max(0, s['pos'] - tol)), int(min(ny, s['pos'] + tol + 1))
                x = int(min(nx - 1, max(0, q)))
                col = hm[y0:y1, x]
                j = int(np.argmin(col))
                if col[j] < -0.5 * d:
                    hit += 1
                    offs.append(abs(y0 + j - s['pos']))
        real.append(round(hit / len(t), 3))
        shift.append(round(float(np.median(offs)), 1) if offs else None)
    extra = []
    for m in sm:
        if not any(m['vid'] == s['vid'] and abs(m['pos'] - s['pos']) <= tol for s in sh):
            extra.append(m)
    surv, _ = opora(list(sh) + extra, nx, ny, R) if extra else ([], [])
    extra_sup = [m for m in surv if any(m is e for e in extra)]
    # опора лишней линии — кромка или любой шов (наш или лишний)
    ok = all(r >= 0.7 for r in real) and not extra_sup
    return {'ok': bool(ok), 'realizovano': real, 'smeshenie_px': shift, 'lishnie_vsego': len(extra), 'lishnie_s_oporoj': len(extra_sup)}


# ---------- основной шаг ----------
def shag(V, F, square, R=None, preview=None, sdvig=False, tekstura=None):
    """V, F — форма в кадре фото; square — квадратная вырезка (crop_square_rgba). → (V', F', паспорт). V'=None — не резали. sdvig — см. prorezat (раскрашенная модель);
    tekstura=(uv по вершинам, картинка цвета) — шов фото садится на уже нарисованную щель."""
    R = R or rules()
    if not sdvig:
        return _shag(V, F, square, R, preview, False, None)
    Vs, kopii = np.unique(V, axis=0, return_inverse=True)                # повторы вершин на швах развёртки — одна точка: двигаются вместе, трещин нет
    kopii = kopii.reshape(-1)
    uv_ugly = None if tekstura is None else (np.asarray(tekstura[0], np.float64)[F], tekstura[1])
    V2s, _, pas = _shag(Vs, kopii[F], square, R, preview, True, uv_ugly)
    if V2s is None:
        return None, None, pas
    sdv = V2s - Vs
    sdv[np.linalg.norm(sdv, axis=1) < 1e-9 * float(np.ptp(Vs, axis=0).max())] = 0.0
    return V + sdv[kopii], F, pas


def _shag(V, F, square, R, preview, sdvig, tekstura):
    t0 = time.time()
    W = _W()
    pas = {'status': 'ne_rezano', 'prichina': '', 'versiya_pravil': R.get('version')}
    cam = kamera(V, F, square, W)
    pas['poza'] = {'iou': round(cam['iou'], 4), 'sb': round(cam['sb'], 4)}
    if cam['iou'] < R['poza_iou_min']:
        pas['prichina'] = f'не проверено: поза — IoU силуэта {cam["iou"]:.2f} < {R["poza_iou_min"]}'
        return None, None, pas
    p = cam['p']
    pl = perednyaya_ploskost(p, F, R)
    if pl is None:
        pas['prichina'] = 'не проверено: передняя плоскость не найдена'
        return None, None, pas
    nx = int(R['razmer_px'])
    pas['fasad'] = {'kren_grad': round(pl['kren_grad'], 2), 'yaw_grad': round(pl['yaw_grad'], 2), 'pitch_grad': round(pl['pitch_grad'], 2), 'shirina_kuba': round(pl['a1'] - pl['a0'], 4), 'vysota_kuba': round(pl['b1'] - pl['b0'], 4),
                    'sigma_ploskosti_dolya': round(pl['sigma_h'] / (pl['a1'] - pl['a0']), 5)}
    gray, al = vypryamit(square, pl, cam, nx)
    sh, binr, sv = shvy_foto(gray, al, R)
    # уточнение крена по самим швам: габарит формы (волнистый борт) может ошибиться на градусы; швы на выпрямленном фото должны лечь по осям
    naklon, nl = _naklon_linij(binr, R)
    pas['naklon_shvov_grad'] = None if naklon is None else round(naklon, 2)
    if naklon is not None and abs(naklon) > 0.5:
        best = None
        for sgn in (-1.0, 1.0):
            pl2 = povernut_ploskost(pl, sgn * naklon)
            g2, a2 = vypryamit(square, pl2, cam, nx)
            s2, b2, sv2 = shvy_foto(g2, a2, R)
            n2, _ = _naklon_linij(b2, R)
            if n2 is not None and (best is None or abs(n2) < best[0]):
                best = (abs(n2), pl2, g2, a2, s2, b2, sv2)
        if best is not None and best[0] < abs(naklon):
            _, pl, gray, al, sh, binr, sv = best
            pas['fasad']['kren_grad'] = round(pl['kren_grad'], 2)
            pas['naklon_posle_grad'] = round(best[0], 2)
    ny = gray.shape[0]
    pas['shvov_foto_syryh'] = len(sh)
    pas['syrye_spisok'] = [{'vid': o['vid'], 'pos': round(o['pos'], 1), 'lo': round(o['lo'], 1), 'hi': round(o['hi'], 1)} for o in sh]              # пиксели кадра nx×ny — для разбора отбросов
    pas['svetlye_opory'] = [{'vid': o['vid'], 'pos': round(o['pos'], 1), 'lo': round(o['lo'], 1), 'hi': round(o['hi'], 1)} for o in sv]
    pas['kadr_px'] = [nx, ny]
    sh, otbr = opora(sh, nx, ny, R, extra=sv)
    pas['otbrosheno_bez_opory'] = len(otbr)
    pas['opor_svetlyh'] = len(sv)
    # отброшенные швы — поимённо (вид, положение, длина — доли кадра): проверка идёт по списку после опоры, поэтому отброс виден отдельно и глазом (r4, 12.12)
    pas['otbrosheno_spisok'] = [{'vid': o['vid'], 'pos_dolya': round(o['pos'] / (nx if o['vid'] == 'v' else ny), 3),
                                 'dlina_dolya': round((o['hi'] - o['lo']) / (ny if o['vid'] == 'v' else nx), 3)} for o in otbr]
    korotkie = [t for t in sh if (t['hi'] - t['lo']) / (ny if t['vid'] == 'v' else nx) < R['shov_min_dolya']]
    sh = [t for t in sh if t not in korotkie]
    pas['korotkih_ne_rezhem'] = len(korotkie)                                                # обрезки у кромки (< 30 % стороны) — тень/кромка, не шов
    dlinnye = [o for o in pas['otbrosheno_spisok'] if o['dlina_dolya'] >= R['dlinnyj_otbros_dolya']]
    pas['otbrosheno_dlinnyh'] = len(dlinnye)
    pas['shvov_foto'] = len(sh)
    if preview:
        _preview(preview, gray, binr, sh, None)
    if not sh:
        pas['prichina'] = 'швов на фото не найдено — не режем'
        return None, None, pas
    if len(sh) > R['max_shvov']:
        pas['prichina'] = f'швов на фото {len(sh)} > {R["max_shvov"]} — похоже на узор, не режем'
        return None, None, pas
    gl = glubokie_linii(p, pl, R, nx)
    est = [(t, sovpal_s_geometriej(t, gl, nx, ny, R)) for t in sh]
    est = [(t, g) for t, g in est if g is not None]
    est_ids = {id(t) for t, _g in est}
    rezat = [t for t in sh if id(t) not in est_ids]
    pas['est_v_geometrii'] = [{'vid': t['vid'], 'pos_foto_dolya': round(t['pos'] / (nx if t['vid'] == 'v' else ny), 4), 'pos_formy_dolya': round(g['pos'] / (nx if g['vid'] == 'v' else ny), 4)} for t, g in est]
    if sdvig:                                                                  # без выравнивания готовая канавка остаётся в форме — вторую рядом не режем
        rezat, pas['uzhe_prorezany'] = gotovye_kanavki(rezat, p, F, pl, R, nx)
    if not rezat:
        pas['prichina'] = 'все швы фото уже есть в геометрии формы — не режем'
        return None, None, pas
    if tekstura is not None:
        rezat, pas['po_shcheli'] = shvy_po_shchelyam(rezat, fasad_tekstury(p, F, tekstura[0], tekstura[1], pl, R, nx), R)
    seg, dol = v_ploskost(rezat, pl, nx)
    pas['shvy'] = dol
    p2, F2, rep = prorezat(p, F, pl, seg, R, sdvig=sdvig)
    dlya_proverki = rep.pop('_dlya_proverki', p2)
    pas['prorezka'] = rep
    if rep['prirost_dolya'] > R['prirost_vershin_max']:
        pas['prichina'] = f'прирост вершин {rep["prirost_dolya"]:.2f} > {R["prirost_vershin_max"]} — не режем'
        return None, None, pas
    sm, hm = shvy_modeli(dlya_proverki, pl, R, nx)
    pass                                                     # у формы опору не требуем: канавка прорезана нами по найденному на фото шву, её конец может упереться в скос
    pas['shvov_modeli'] = len(sm)
    pas['shvy_modeli'] = v_ploskost(sm, pl, nx)[1]
    if preview:                                              # карта высоты формы после прорезки — для разбора отказов (красное — канавка глубже половины)
        import cv2
        hv = np.clip(hm / (2.0 * pas['prorezka']['glubina_d']) * 127 + 128, 0, 255).astype(np.uint8)
        cv2.imwrite(preview.replace('.png', '-hm.png'), cv2.applyColorMap(hv, cv2.COLORMAP_JET))
    pv = proverka(rezat, sm, hm, pas['prorezka']['glubina_d'], nx, ny, R)
    pv['est_v_geometrii'] = len(est) + len(pas.get('uzhe_prorezany') or [])                                                           # эти швы фото совпали со ступенью формы — реализованы геометрией, не канавкой
    pas['proverka'] = pv
    ok = pv['ok']
    pas['sovpalo_foto_forma'] = bool(ok)
    if preview:
        _preview(preview, gray, binr, sh, sm)
    if not ok:
        pas['prichina'] = f'проверка: швов на форме {len(sm)} против {len(sh)} на фото (прорезано {pv["realizovano"]}, лишних с опорой {pv["lishnie_s_oporoj"]}) — откат, форма без изменений'
        return None, None, pas
    V2 = p2 / cam['s'] + cam['c']
    pas['status'] = 'rezano'
    som = []
    if dlinnye:
        som.append(f'отброшено {len(dlinnye)} длинных линий без опоры (рисунок дерева или потерянный шов) — смотрит глаз: {dlinnye}')
    zal = (pas.get('prorezka') or {}).get('volna_za_oknom_dolya', 0.0)
    if zal > R['zalom_porog_dolya']:
        som.append(f'залом у шва: за выровненным окном шва волна формы {zal:.3f} ширины фасада (порог {R["zalom_porog_dolya"]}) — смотрит глаз')
    if som:
        pas['somnenie'] = '; '.join(som)
    pas['vremya_s'] = round(time.time() - t0, 1)
    return V2, F2, pas


def _preview(path, gray, binr, sh, sm):
    import cv2
    img = cv2.cvtColor(np.clip(gray, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    img[binr] = (0, 0, 255)
    for lst, col in ((sh, (0, 255, 0)), (sm or [], (255, 128, 0))):
        for s in lst:
            if s['vid'] == 'v':
                cv2.line(img, (int(s['pos']), int(s['lo'])), (int(s['pos']), int(s['hi'])), col, 2)
            else:
                cv2.line(img, (int(s['lo']), int(s['pos'])), (int(s['hi']), int(s['pos'])), col, 2)
    cv2.imwrite(path, img)


def turn(verts, M):
    v = np.asarray(verts, dtype=np.float64)
    c = (v.min(axis=0) + v.max(axis=0)) / 2.0
    return (v - c) @ np.asarray(M, dtype=np.float64).T + c


# ---------- самопроверка ----------
def selftest() -> int:
    import cv2
    R = rules()
    bad = 0

    def chk(ok, what):
        nonlocal bad
        print(('ok   ' if ok else 'ПРОВАЛ'), what)
        bad += 0 if ok else 1
    # 1. линии на синтетической карте
    m = np.zeros((600, 1400), np.uint8)
    m[:, 500:504] = 1
    m[:, 1040:1043] = 1
    m[300:304, 500:1040] = 1
    m[10:590, 5:9] = 1                                   # у самого края — не шов
    got = linii(m > 0, R)
    chk(sorted((g['vid'], round(g['pos'])) for g in got) == [('h', 302), ('v', 502), ('v', 1041)], 'линии: 2 вертикальных + 1 горизонтальная, кромка не шов')
    # 2. плоскость 1 × 0,4 в кадре, шов-канавка, разбиение без разрывов
    nxg, nyg = 40, 16
    gx, gy = np.meshgrid(np.linspace(-0.5, 0.5, nxg + 1), np.linspace(-0.2, 0.2, nyg + 1))
    P = np.stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)], 1)
    P[:, 2] += 0.0008 * np.sin(P[:, 0] * 30)             # волна
    Fq = []
    for j in range(nyg):
        for i in range(nxg):
            a = j * (nxg + 1) + i
            Fq += [(a, a + 1, a + nxg + 2), (a, a + nxg + 2, a + nxg + 1)]
    Fq = np.array(Fq)
    pl = {'nf': np.array([0, 0, 1.0]), 'ex': np.array([1.0, 0, 0]), 'ey': np.array([0, 1.0, 0]), 'off': 0.0, 'a0': -0.5, 'a1': 0.5, 'b0': -0.2, 'b1': 0.2}
    seg = [(0.1, -0.2, 0.1, 0.2), (-0.25, 0.0, 0.1, 0.0)]
    Rs = dict(R, ploskost_dolya=0.01)
    P2, F2, rep = prorezat(P, Fq, pl, seg, Rs)
    def bnd(F):
        e = np.sort(F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
        _u, cnt = np.unique(e, axis=0, return_counts=True)
        return int((cnt == 1).sum()), int((cnt > 2).sum())
    b0_, nm0 = bnd(Fq)
    b1_, nm1 = bnd(F2)
    chk(nm1 == 0, 'сетка без ребра больше чем у двух граней')
    # граница не должна «открыться»: число граничных рёбер растёт только от разбиения самого контура (его не режем — швы внутри)
    chk(b1_ == b0_, f'граничных рёбер {b0_} → {b1_}: разрывов нет (нет висячих узлов)')
    z = P2[:, 2]
    d = Rs['glubina_dolya']
    chk(abs(z.min() + d) < 1e-3 or z.min() < -0.5 * d, f'глубина канавки есть (min z {z.min():.4f}, d {d:.4f})')
    far = np.abs(P2[:, 0] - 0.1) > 0.05
    far &= (np.abs(P2[:, 1]) > 0.02) & (np.abs(P2[:, 0]) < 0.49) & (np.abs(P2[:, 1]) < 0.19)
    chk(np.abs(z[far]).max() < 1e-6, 'вдали от швов фасад плоский (волна выровнена)')
    sm, _hm = shvy_modeli(P2, dict(pl), Rs, 1400)
    chk(sorted((s['vid']) for s in sm) == ['h', 'v'], f'проверка по форме видит оба шва: {[(s["vid"], round(s["pos"])) for s in sm]}')
    # 3. нет швов → шаг не режет (проверка на пустой карте)
    chk(linii(np.zeros((600, 1400), bool), R) == [], 'пустая карта — швов нет')
    print('провалов:', bad)
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--mesh')
    ap.add_argument('--photo')
    ap.add_argument('--out')
    ap.add_argument('--json')
    ap.add_argument('--preview')
    ap.add_argument('--pose', help='json позы shape_align: форма в своих осях (иначе — уже в кадре фото)')
    ap.add_argument('--rules')
    ap.add_argument('--rol', help='роль товара каталога; вне белого списка rules `kategorii` — шаг пропускается («не корпусная»)')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not (a.mesh and a.photo and a.out):
        ap.print_usage(sys.stderr)
        return 2
    if a.rol is not None and not kategoriya_podhodit(a.rol, rules(a.rules)):
        pas = {'status': 'ne_primenyaetsya', 'prichina': f'не корпусная: роль «{a.rol}» вне белого списка kategorii'}
        if a.json:
            with open(a.json, 'w', encoding='utf-8') as fh:
                json.dump(pas, fh, ensure_ascii=False, indent=1)
        print(json.dumps(pas, ensure_ascii=False))
        return 3
    import trimesh
    from PIL import Image
    W = _W()
    parts = trimesh.load(a.mesh, force='scene').dump()
    mesh = parts[0] if len(parts) == 1 else trimesh.util.concatenate(parts)
    V, F = np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces)
    Rm = None
    if a.pose:
        Rm = np.array(json.load(open(a.pose, encoding='utf-8'))['R'])
        V = turn(V, Rm)
    im = Image.open(a.photo)
    if im.mode != 'RGBA':
        print('фото без альфы: нужна вырезка RGBA', file=sys.stderr)
        return 2
    square = W.crop_square_rgba(im)
    V2, F2, pas = shag(V, F, square, rules(a.rules), a.preview)
    pas['vershin_vhod'] = int(len(V))
    if V2 is not None:
        if Rm is not None:
            trimesh.Trimesh(vertices=V2, faces=F2, process=False).export(a.out.replace(".glb", "-kadr.glb"))      # форма с канавками в ракурсе фото — для листа
            trimesh.Trimesh(vertices=V, faces=F, process=False).export(a.out.replace(".glb", "-do-kadr.glb"))   # она же до прорезки
            V2 = turn(V2, Rm.T)
        trimesh.Trimesh(vertices=V2, faces=F2, process=False).export(a.out)
        pas['razmer_mb'] = round(os.path.getsize(a.out) / 1048576, 2)
        pas['bez_shvov_mb'] = None
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            json.dump(pas, fh, ensure_ascii=False, indent=1)
    print(json.dumps({k: pas[k] for k in pas if k in ('status', 'prichina', 'poza', 'shvov_foto', 'shvov_modeli', 'sovpalo_foto_forma', 'razmer_mb')}, ensure_ascii=False))
    return 0 if V2 is not None else 3


if __name__ == '__main__':
    sys.exit(main())
