"""Общий шаг «цвет с фото, текстура — только рисунок» (дерево и ткань; слово владельца TG 459, 29.12): итоговый цвет детали = цвет фото (ΔE00 ≤ 3), текстура даёт лишь рисунок/зерно.
В Lab: L = L_фото + (L_текстуры − средний L текстуры), a*, b* = как на фото (N60_AB_VAR=k возвращает долю k отклонений a*b* самой текстуры, по умолчанию 0).
Функция покраски плитки — pokrasit(tile_rgb_uint8, target_lab, ab_var=0.0) -> (плитка uint8, ΔE00 среднего цвета к цвету фото, доля пикселей, у которых цвет пришлось обрезать по гамме sRGB).
Без номеров товаров, без привязки к породе/ткани."""
import numpy as np

M = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
MI = np.linalg.inv(M)
WP = np.array([0.95047, 1.0, 1.08883])


def s2l(c):
    c = np.asarray(c, np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def l2s(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055) * 255.0


def rgb2lab(rgb):
    xyz = (s2l(rgb) @ M.T) / WP
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def lab2lin(lab, clip=False):
    fy = (lab[..., 0] + 16) / 116
    fx, fz = fy + lab[..., 1] / 500, fy - lab[..., 2] / 200
    f3 = lambda f: np.where(f ** 3 > 216 / 24389, f ** 3, (116 * f - 16) / (24389 / 27))
    xyz = np.stack([f3(fx), f3(fy), f3(fz)], -1) * WP
    lin = xyz @ MI.T
    return np.clip(lin, 0, 1) if clip else lin


def de00(l1, l2):
    L1, a1, b1 = l1
    L2, a2, b2 = l2
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dh = h2p - h1p
    if C1p * C2p == 0:
        dh = 0
    elif dh > 180:
        dh -= 360
    elif dh < -180:
        dh += 360
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh) / 2)
    Lb, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hb = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hb = (h1p + h2p) / 2
    else:
        hb = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    Tt = 1 - 0.17 * np.cos(np.radians(hb - 30)) + 0.24 * np.cos(np.radians(2 * hb)) + 0.32 * np.cos(np.radians(3 * hb + 6)) - 0.2 * np.cos(np.radians(4 * hb - 63))
    Sl = 1 + 0.015 * (Lb - 50) ** 2 / np.sqrt(20 + (Lb - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cbp, 1 + 0.015 * Cbp * Tt
    Rt = -2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) * np.sin(np.radians(60 * np.exp(-(((hb - 275) / 25) ** 2))))
    return float(np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh)))


def de00_arr(l1, l2):
    """ΔE00 поэлементно для массивов Lab (..., 3) — тот же расчёт, что de00, без ветвлений по скаляру."""
    L1, a1, b1 = l1[..., 0], l1[..., 1], l1[..., 2]
    L2, a2, b2 = l2[..., 0], l2[..., 1], l2[..., 2]
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dh = h2p - h1p
    dh = np.where(C1p * C2p == 0, 0, np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh)))
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh) / 2)
    Lb, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    hs = h1p + h2p
    hb = np.where(C1p * C2p == 0, hs, np.where(np.abs(h1p - h2p) <= 180, hs / 2, np.where(hs < 360, (hs + 360) / 2, (hs - 360) / 2)))
    Tt = 1 - 0.17 * np.cos(np.radians(hb - 30)) + 0.24 * np.cos(np.radians(2 * hb)) + 0.32 * np.cos(np.radians(3 * hb + 6)) - 0.2 * np.cos(np.radians(4 * hb - 63))
    Sl = 1 + 0.015 * (Lb - 50) ** 2 / np.sqrt(20 + (Lb - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cbp, 1 + 0.015 * Cbp * Tt
    Rt = -2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) * np.sin(np.radians(60 * np.exp(-(((hb - 275) / 25) ** 2))))
    return np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def lab2rgb8(lab):
    """Lab (..., 3) -> sRGB uint8 (обрезка по гамме)."""
    return np.clip(np.round(l2s(lab2lin(lab, True))), 0, 255).astype(np.uint8)


def pokrasit(tile_rgb, target_lab, ab_var=0.0):
    """Плитка с рисунком текстуры и средним цветом детали = target_lab. Среднее считается по линейному RGB (как его считает рендер при сворачивании в миплевелы), поэтому
    несколько итераций подправляют сдвиг L, чтобы после обрезки по гамме цвет остался на цели."""
    lab = rgb2lab(np.asarray(tile_rgb, np.uint8))
    L0 = lab[..., 0]
    dL = L0 - L0.mean()
    da, db = (lab[..., 1] - lab[..., 1].mean()) * ab_var, (lab[..., 2] - lab[..., 2].mean()) * ab_var
    shift = 0.0
    out = None
    for _ in range(6):
        cur = np.stack([np.clip(target_lab[0] + shift + dL, 0, 100), target_lab[1] + da, target_lab[2] + db], -1)
        lin = lab2lin(cur)
        out_clip = np.clip(lin, 0, 1)
        out = np.clip(np.round(l2s(out_clip)), 0, 255).astype(np.uint8)
        mean_lin = s2l(out).reshape(-1, 3).mean(0)
        mean_lab = rgb2lab(l2s(mean_lin)[None, :])[0]
        err = float(target_lab[0] - mean_lab[0])
        if abs(err) < 0.15:
            break
        shift += err
    de = de00(tuple(mean_lab), tuple(target_lab))
    gam = float(((lab2lin(cur) < -1e-4) | (lab2lin(cur) > 1 + 1e-4)).any(-1).mean())
    return out, de, gam
