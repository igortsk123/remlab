#!/usr/bin/env python3
"""ПОПРАВКА ЦВЕТА ПОСЛЕ КРАСКИ (T-20261210-p-divan; совет sovet-cvet-1520, владелец TG 4739/4753/4764). Бесплатно, на процессоре (numpy + scipy + PIL), Salad не нужен.

ЗАЧЕМ. Шаблон Comfy/Pixal3D даёт верную форму, но цвет ткани у части товаров уезжает (оттенок, насыщенность тёплых; серия 15 товаров: сдвиг a* −19…+14). Модуль после краски
подтягивает КАЖДЫЙ МАТЕРИАЛ модели к цвету того же материала на фото. Шаблон, форма, UV, normal/ORM/AO не меняются — только картинка Base Color.

КАК (алгоритм владельца + совет):
  1. Части/материалы: 1–3 кластера по СОБСТВЕННОМУ цвету модели (`cluster_atlas`): сдвинут, но границы материалов в нём целы.
  2. Мерка — из КАМЕРЫ ФОТО и только по видимому: кадр модели без света (`render`, см. color_fidelity_run.py) подгоняется к силуэту фото (`fit_view`, IoU ворота ≥ 0,85; иначе откат —
     кадр не годен, модуль ничего не меняет), пиксели берутся внутри пересечения силуэтов с отступом от края (`EDGE_PX`), фото — только L* 15–85 % (свет и тень фото не переносим).
  3. Каждому кластеру — цвет фото голосованием его видимых пикселей (`vote`): видимых < 300 или голоса делятся хуже 70/30 → кластер НЕ трогаем, строка в отчёт.
  4. Форма поправки (`plan_shift`): сдвиг a*b* по медиане; насыщенность — только при C фото > 8, в пределах ×0,8…×1,5 от модельной; L* — сдвиг не больше ±6; ΔE76 ≤ 5 — не трогаем.
     Без матриц 3×3 и гистограмм (они переносят тени и шум фото). Разброс фактуры не меняется: ТОЛЬКО сдвиг (никаких «заливок» и растяжек).
  5. Тексель получает смесь сдвигов кластеров по мягким весам расстояния в Lab (`apply_shifts`).
Включается правилом `rules/color-fidelity.json` (`enabled`, пороги); выключено — GLB возвращается как есть.
ID товаров в код не попадают.
"""
from __future__ import annotations

import io
import json
import os
import sys
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE]

RULES_PATH = os.path.join(SCOUT, 'rules', 'color-fidelity.json')
DEFAULTS = {
    'enabled': False,            # выключатель: по слову владельца включается правкой rules/color-fidelity.json
    'iou_min': 0.85,             # ворота камеры: силуэт фото ↔ кадр модели
    'edge_px': 4,                # отступ от края силуэта, px (граница материалов/фона у кадра врёт на 2–3 px)
    'min_votes': 300,            # видимых пикселей на кластер
    'split_min_share': 0.70,     # голоса фото внутри кластера: доля большей моды
    'split_gap': 8.0,            # моды фото ближе этого ΔE a*b* — не «раскол», одна мода
    'l_window': [15, 85],        # перцентили L* фото внутри кластера
    'chroma_min': 8.0,           # усиление насыщенности только при C фото больше
    'gain_range': [0.8, 1.5],    # во сколько раз можно менять насыщенность относительно модели
    'dl_max': 6.0,               # |сдвиг L*| не больше
    'de_skip': 5.0,              # ΔE76 между моделью и фото в видимом не больше — кластер не трогаем
    'k_max': 3,                  # кластеров материалов
    'merge_de': 8.0,             # кластеры ближе — один материал
    'tau': 8.0,                  # мягкость весов тексель→кластер (Lab)
    'view_px': 256,              # сторона нормировки силуэтов для IoU
    'measure': 'light_parts',    # 'light_parts' — светлые места КАЖДОЙ ЧАСТИ × материала (владелец TG 4909); 'middle' — прежняя мерка по середине яркости
    'light_window': [60, 90],    # «светлые места»: окно перцентилей L* внутри части (отдельно на фото и на модели); не максимум — блики и пересвет выше окна
    'l_only': False,             # вариант «только яркость»: сдвигается L* светлых мест части, оттенок a*/b* не трогаем (владелец TG 4921); проверка — по |ΔL|, порог check_de
    'dark_l': 20.0,              # материал модели темнее (L*) — не трогаем: на фото его «светлые места» — блики лака
    'ab_trim': 12.0,             # пиксель части с a*b* дальше этого от медианы части — смесь с чужим материалом на краю, в мерку не входит
    'clip_max': 250,             # пиксель с любым каналом ≥ этого — пересвет, в мерку не входит (фото и модель)
    'parts_k': 4,                # частей на материал (по положению граней в пространстве)
    'min_votes_part': 150,       # видимых пикселей на часть в одном ракурсе
    'part_agree_de': 8.0,        # сдвиги частей/ракурсов одного материала ближе этого ΔE к медиане — «согласны»
    'check_dl': 4.0,             # то же по яркости: |ΔL*| светлых мест материала после поправки не больше (директор 10.12)
    'cluster_l_weight': 1.0,     # вес L* при делении модели на материалы; <1 — крапчатая ткань (букле) не рвётся на светлую и тёмную (Селтис: 0,3)
    'check_de': 5.0,            # автопроверка после поправки: ΔE76 по светлым местам не больше; иначе — в список «глазом», на сайт не идёт
}


def rules() -> dict:
    r = dict(DEFAULTS)
    try:
        r.update(json.load(open(RULES_PATH, encoding='utf-8')))
    except (OSError, ValueError):
        pass
    return r


# ── цвет ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
_M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
_W = np.array([0.95047, 1.0, 1.08883])


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """uint8 (...,3) sRGB → Lab (D65), float64."""
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = (c @ _M.T) / _W
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def lab_to_rgb(lab: np.ndarray) -> tuple[np.ndarray, float]:
    """Lab → sRGB float 0..255 (с обрезкой) и наибольший выход за гамму (в единицах 0..1)."""
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], axis=-1)
    xyz = np.where(f ** 3 > 0.008856, f ** 3, (f - 16 / 116) / 7.787) * _W
    lin = xyz @ np.linalg.inv(_M).T
    over = float(max(np.max(lin - 1.0, initial=0.0), np.max(-lin, initial=0.0)))
    lin = np.clip(lin, 0, 1)
    c = np.where(lin > 0.0031308, 1.055 * lin ** (1 / 2.4) - 0.055, 12.92 * lin)
    return np.clip(c * 255.0, 0, 255), over


def de76(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.sqrt(((np.asarray(a, float) - np.asarray(b, float)) ** 2).sum()))


# ── кластеры материалов по цвету модели ─────────────────────────────────────────────────────────────────────────────────────
_LW = np.array([1.0, 1.0, 1.0])      # вес осей Lab при делении на материалы; L* < 1 — крапчатая ткань (букле) не рвётся на «светлую» и «тёмную»; ставит correct_glb из `cluster_l_weight`


def cluster_atlas(lab: np.ndarray, k_max: int = 3, merge_de: float = 8.0, iters: int = 25) -> np.ndarray:
    """k-средних в Lab по образцам модели (детерминированно: старт — самые далёкие точки); близкие центры (ΔE < merge_de) сливаются. Возвращает центры (k,3)."""
    pts = lab.reshape(-1, 3) * _LW
    if len(pts) > 40000:
        pts = pts[np.linspace(0, len(pts) - 1, 40000).astype(int)]
    cent = [np.median(pts, axis=0)]
    for _ in range(1, k_max):
        d = np.min(np.stack([((pts - c) ** 2).sum(-1) for c in cent]), axis=0)
        cent.append(pts[int(np.argmax(d))])
    cent = np.array(cent)
    for _ in range(iters):
        d = ((pts[:, None] - cent[None]) ** 2).sum(-1)
        lb = np.argmin(d, axis=1)
        new = np.array([pts[lb == i].mean(0) if (lb == i).sum() else cent[i] for i in range(len(cent))])
        if np.allclose(new, cent, atol=1e-3):
            break
        cent = new
    d = ((pts[:, None] - cent[None]) ** 2).sum(-1)
    lb = np.argmin(d, axis=1)
    keep = [i for i in range(len(cent)) if (lb == i).sum() >= max(30, 0.02 * len(pts))]      # кластер меньше 2 % образцов — не материал, а шум
    cent = cent[keep] if keep else cent[:1]
    merged: list[np.ndarray] = []
    for c in cent:
        if all(de76(c, m) >= merge_de for m in merged):
            merged.append(c)
    return np.array(merged) / _LW


def assign(lab: np.ndarray, cent: np.ndarray) -> np.ndarray:
    return np.argmin((((lab[..., None, :] - cent) * _LW) ** 2).sum(-1), axis=-1)


# ── камера: силуэты ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _norm_mask(mask: np.ndarray, px: int) -> np.ndarray:
    """Силуэт → квадрат px×px: вырезка по рамке, масштаб по большей стороне (пропорции сохраняются), по центру."""
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return np.zeros((px, px), bool)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = crop.shape
    s = (px - 2) / max(h, w)
    im = Image.fromarray((crop * 255).astype(np.uint8)).resize((max(1, round(w * s)), max(1, round(h * s))), Image.BILINEAR)
    out = np.zeros((px, px), bool)
    a = np.array(im) > 127
    y0, x0 = (px - a.shape[0]) // 2, (px - a.shape[1]) // 2
    out[y0:y0 + a.shape[0], x0:x0 + a.shape[1]] = a
    return out


def iou(a: np.ndarray, b: np.ndarray) -> float:
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else 0.0


def silhouette_iou(photo_mask: np.ndarray, view_mask: np.ndarray, px: int = 256) -> float:
    return iou(_norm_mask(photo_mask, px), _norm_mask(view_mask, px))


def fit_view(photo_mask: np.ndarray, views: dict, px: int = 256) -> tuple[object, float]:
    """Из набора кадров модели (ключ → маска силуэта) — тот, чей силуэт ближе к фото (IoU после выравнивания рамок)."""
    best, bi = None, -1.0
    for k, m in views.items():
        v = silhouette_iou(photo_mask, m, px)
        if v > bi:
            best, bi = k, v
    return best, bi


def align_photo_to_view(photo_rgb: np.ndarray, photo_mask: np.ndarray, view_mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Фото → координаты кадра модели: рамка силуэта фото накладывается на рамку силуэта кадра (равномерный масштаб по большей стороне, центр на центр).
    Возвращает (rgb фото в кадре, маска фото в кадре)."""
    H, W = view_mask.shape
    pys, pxs = np.where(photo_mask)
    vys, vxs = np.where(view_mask)
    if len(pys) == 0 or len(vys) == 0:
        return np.zeros((H, W, 3), np.uint8), np.zeros((H, W), bool)
    ph, pw = pys.max() - pys.min() + 1, pxs.max() - pxs.min() + 1
    vh, vw = vys.max() - vys.min() + 1, vxs.max() - vxs.min() + 1
    s = min(vh / ph, vw / pw)
    pcy, pcx = (pys.max() + pys.min()) / 2, (pxs.max() + pxs.min()) / 2
    vcy, vcx = (vys.max() + vys.min()) / 2, (vxs.max() + vxs.min()) / 2
    # аффин: кадр ← фото:  x_v = s (x_p − pcx) + vcx
    M = (1 / s, 0, pcx - vcx / s, 0, 1 / s, pcy - vcy / s)
    rgb = np.array(Image.fromarray(photo_rgb).transform((W, H), Image.AFFINE, M, Image.BILINEAR))
    msk = np.array(Image.fromarray((photo_mask * 255).astype(np.uint8)).transform((W, H), Image.AFFINE, M, Image.BILINEAR)) > 127
    return rgb, msk


def erode(mask: np.ndarray, n: int) -> np.ndarray:
    from scipy import ndimage
    return ndimage.binary_erosion(mask, iterations=n) if n > 0 else mask


# ── голосование и поправка ──────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Vote:
    n: int = 0
    model: list = field(default_factory=list)      # медиана Lab модели по тем же пикселям
    photo: list = field(default_factory=list)      # медиана Lab фото (L* — окно 15–85 %)
    split: float = 1.0                              # доля большей моды фото
    skip: str | None = None                         # причина, почему кластер не правим


def vote(model_lab: np.ndarray, photo_lab: np.ndarray, cent: np.ndarray, R: dict | None = None) -> list[Vote]:
    """Пиксели кадра (модель, фото — в одних координатах, уже внутри маски) → по кластеру цвет фото и цвет модели на ТЕХ ЖЕ пикселях."""
    R = R or rules()
    lb = assign(model_lab, cent)
    out = []
    for i in range(len(cent)):
        m = lb == i
        v = Vote(n=int(m.sum()))
        if v.n < R['min_votes']:
            v.skip = f'видимых {v.n} < {R["min_votes"]}'
            out.append(v)
            continue
        pl, ml = photo_lab[m], model_lab[m]
        lo, hi = np.percentile(pl[:, 0], R['l_window'])
        k = (pl[:, 0] >= lo) & (pl[:, 0] <= hi)                      # свет и тень фото не переносим: берём середину по L*
        pl, ml = pl[k], ml[k]
        v.model = np.median(ml, axis=0).tolist()
        v.photo = np.median(pl, axis=0).tolist()
        v.split = _major_share(pl[:, 1:], R['split_gap'])
        if v.split < R['split_min_share']:
            v.skip = f'голоса фото делятся {v.split:.2f} < {R["split_min_share"]}'
        out.append(v)
    return out


def _major_share(ab: np.ndarray, gap: float) -> float:
    """Две моды a*b* (2-средних); если их центры ближе gap — одна мода (доля 1). Иначе — доля большей."""
    if len(ab) < 20:
        return 1.0
    c = np.array([ab[0], ab[int(np.argmax(((ab - ab[0]) ** 2).sum(-1)))]], float)
    for _ in range(15):
        lb = np.argmin(((ab[:, None] - c[None]) ** 2).sum(-1), axis=1)
        c = np.array([ab[lb == i].mean(0) if (lb == i).any() else c[i] for i in range(2)])
    if np.hypot(*(c[0] - c[1])) < gap:
        return 1.0
    return float(max((lb == 0).mean(), (lb == 1).mean()))


def plan_shift(v: Vote, R: dict | None = None) -> tuple[np.ndarray, str]:
    """Сдвиг Lab кластера и пояснение. Нет голоса / ΔE76 ≤ порога → нулевой сдвиг."""
    R = R or rules()
    z = np.zeros(3)
    if v.skip:
        return z, v.skip
    m, p = np.array(v.model), np.array(v.photo)
    if m[0] < R.get('dark_l', 20.0):                                       # тёмный материал (чёрный металл, рамы): блики лака на студийном фото — не цвет; не трогаем (совет sovet-yarkost)
        return z, f'тёмный материал: L {m[0]:.1f} < {R.get("dark_l", 20.0)} — не трогаем'
    if R.get('l_only'):                                                  # «только яркость»: a*/b* не трогаем
        dl = float(np.clip(p[0] - m[0] + (R.get('l_add', 0.0) if np.hypot(*p[1:]) > R['chroma_min'] else 0.0), -R['dl_max'], R['dl_max']))      # l_add — добавка под свет тура для цветной ткани (рама и серое — без неё)
        if abs(p[0] - m[0]) <= R['de_skip'] / 2:
            return z, f'|ΔL| {abs(p[0] - m[0]):.1f} ≤ {R["de_skip"] / 2} — не трогаем'
        return np.array([dl, 0.0, 0.0]), f'только яркость: сдвиг L {dl:+.1f}'
    de = de76(m, p)
    if de <= R['de_skip']:
        return z, f'ΔE76 {de:.1f} ≤ {R["de_skip"]} — не трогаем'
    dl = float(np.clip(p[0] - m[0], -R['dl_max'], R['dl_max']))
    cm, cp = float(np.hypot(*m[1:])), float(np.hypot(*p[1:]))
    if cp > R['chroma_min'] and cm > 1e-6:
        c_t = float(np.clip(cp, R['gain_range'][0] * cm, R['gain_range'][1] * cm))      # насыщенность — не дальше ×0,8…×1,5 от модельной
        tgt = p[1:] / cp * c_t
    else:
        tgt = p[1:]                                                                      # у фото почти серое — просто сдвиг к его a*b*
    return np.array([dl, tgt[0] - m[1], tgt[1] - m[2]]), f'ΔE76 {de:.1f}: сдвиг L {dl:+.1f}, a {tgt[0] - m[1]:+.1f}, b {tgt[1] - m[2]:+.1f}'


def apply_shifts(tex_lab: np.ndarray, cent: np.ndarray, shifts: np.ndarray, tau: float = 8.0) -> np.ndarray:
    """Каждому тексель — смесь сдвигов кластеров по мягким весам exp(−d²/τ²) расстояния в Lab (ближайший кластер — при нулевой сумме). Только сдвиг: фактура сохраняется."""
    d2 = ((tex_lab[..., None, :] - cent) ** 2).sum(-1)
    w = np.exp(-d2 / tau ** 2)
    s = w.sum(-1, keepdims=True)
    one = np.eye(len(cent))[np.argmin(d2, -1)]
    w = np.where(s < 1e-9, one, w / np.maximum(s, 1e-12))
    return tex_lab + (w[..., None] * shifts).sum(-2)


def correct_texture(tex_rgb: np.ndarray, cent: np.ndarray, votes: list[Vote], R: dict | None = None) -> tuple[np.ndarray, dict]:
    """Картинка Base Color (uint8 RGB) → исправленная и отчёт. Кластеры без голоса/в допуске — без сдвига."""
    R = R or rules()
    shifts, notes = [], []
    for i, v in enumerate(votes):
        s, why = plan_shift(v, R)
        shifts.append(s)
        notes.append({'кластер': i, 'центр_Lab': [round(float(x), 1) for x in cent[i]], 'видимых': v.n, 'доля_моды': round(v.split, 2),
                      'модель_Lab': [round(x, 1) for x in v.model] if v.model else None, 'фото_Lab': [round(x, 1) for x in v.photo] if v.photo else None,
                      'сдвиг_Lab': [round(float(x), 1) for x in s], 'итог': why})
    shifts = np.array(shifts)
    out = np.empty_like(tex_rgb)
    over = 0.0
    for y0 in range(0, tex_rgb.shape[0], 512):
        lab = rgb_to_lab(tex_rgb[y0:y0 + 512])
        lab2 = apply_shifts(lab, cent, shifts, R['tau'])
        rgb, o = lab_to_rgb(lab2)
        over = max(over, o)
        out[y0:y0 + 512] = np.round(rgb).astype(np.uint8)
    return out, {'кластеры': notes, 'вне_гаммы_макс': round(over, 4), 'изменено': bool(np.any(np.abs(shifts) > 0))}


def texture_png(rgb: np.ndarray) -> bytes:
    b = io.BytesIO()
    Image.fromarray(rgb).save(b, 'PNG')
    return b.getvalue()


# ── свой растр кадра модели: без света, плоский цвет грани по развёртке (без браузера и GPU: шаг конвейера идёт на процессоре) ────
FOV_DEG = 25.0                     # как у кадров тура и render.mjs: те же углы обзора, чтобы кадры можно было сверить глазом


def mesh_arrays(j: dict, binc: bytes) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """GLB → вершины (n,3), грани (m,3), UV-центры граней (m,2). Один примитив с TEXCOORD_0 (форма Comfy)."""
    import a1_tone as A
    prim = j['meshes'][0]['primitives'][0]
    V = A.accessor_array(j, binc, prim['attributes']['POSITION']).astype(np.float64)
    F = A.accessor_array(j, binc, prim['indices']).reshape(-1, 3).astype(np.int64)
    uv = A.accessor_array(j, binc, prim['attributes']['TEXCOORD_0']).astype(np.float64)
    return V, F, uv[F].mean(1)


def face_colors(tex: np.ndarray, uv_c: np.ndarray) -> np.ndarray:
    H, W = tex.shape[:2]
    return tex[np.clip((uv_c[:, 1] * H).astype(int), 0, H - 1), np.clip((uv_c[:, 0] * W).astype(int), 0, W - 1)]


def project(V: np.ndarray, yaw_deg: float, el_deg: float, px: int, center: np.ndarray | None = None, radius: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Камера как у render.mjs: ось Y вверх, смотрит в центр рамки, расстояние по радиусу рамки при FOV 25°. Возвращает (xy в пикселях, глубина)."""
    lo, hi = V.min(0), V.max(0)
    c = (lo + hi) / 2 if center is None else center
    rad = float(np.linalg.norm(hi - lo) / 2) if radius is None else radius
    dist = rad / np.sin(np.radians(FOV_DEG / 2)) * 0.98
    yaw, el = np.radians(yaw_deg), np.radians(el_deg)
    cam = c + dist * np.array([np.cos(el) * np.sin(yaw), np.sin(el), np.cos(el) * np.cos(yaw)])
    fwd = (c - cam) / np.linalg.norm(c - cam)
    right = np.cross(fwd, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    d = V - cam
    z = d @ fwd
    f = (px / 2) / np.tan(np.radians(FOV_DEG / 2))
    x = px / 2 + f * (d @ right) / z
    y = px / 2 - f * (d @ up) / z
    return np.stack([x, y], axis=1), z


def render_flat(V: np.ndarray, F: np.ndarray, fcol: np.ndarray, yaw_deg: float, el_deg: float, px: int = 384) -> tuple[np.ndarray, np.ndarray]:
    """Кадр без света: грани от дальних к ближним, плоский цвет грани. Возвращает (rgb uint8, маска силуэта)."""
    import cv2
    xy, z = project(V, yaw_deg, el_deg, px)
    order = np.argsort(-z[F].mean(1))                       # далёкие первыми — ближние перекрывают
    pts = np.round(xy[F[order]] * 16).astype(np.int32)       # субпиксель 1/16
    cols = fcol[order]
    img = np.zeros((px, px, 3), np.uint8)
    msk = np.zeros((px, px), np.uint8)
    for k in range(len(order)):
        cv2.fillConvexPoly(img, pts[k], tuple(int(c) for c in cols[k]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(msk, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    return img, msk > 0


def silhouette(V: np.ndarray, F: np.ndarray, yaw_deg: float, el_deg: float, px: int, max_faces: int = 120000) -> np.ndarray:
    """Силуэт для подбора камеры: часть граней (равномерно) + закрытие щелей — в десятки раз быстрее полного кадра."""
    import cv2
    if len(F) > max_faces:
        F = F[:: -(-len(F) // max_faces)]
    xy, _ = project(V, yaw_deg, el_deg, px)
    pts = np.round(xy[F] * 16).astype(np.int32)
    msk = np.zeros((px, px), np.uint8)
    for k in range(len(F)):
        cv2.fillConvexPoly(msk, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    return cv2.morphologyEx(msk, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0


# ── весь шаг: GLB + фото → исправленный GLB и отчёт ─────────────────────────────────────────────────────────────────────────
YAWS = list(range(-50, 51, 10))
ELS = [0, 8, 16, 24]
VIEW_PX = 384


def load_glb(path: str):
    import a1_tone as A
    j, binc = A.read_glb(path)
    ii = A.base_color_image(j)
    tex = np.array(Image.open(io.BytesIO(A.image_bytes(j, binc, ii))).convert('RGB'))
    V, F, uvc = mesh_arrays(j, binc)
    return j, binc, ii, tex, V, F, uvc


def load_photo(path: str) -> tuple[np.ndarray, np.ndarray]:
    ph = np.array(Image.open(path).convert('RGBA'))
    return ph[..., :3], ph[..., 3] > 200


def pairs(model_rgb: np.ndarray, model_mask: np.ndarray, photo_rgb: np.ndarray, photo_mask: np.ndarray, R: dict, half: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Пиксели кадра модели и фото в ОДНИХ координатах — внутри пересечения силуэтов с отступом от края. half 'L'/'R' — левая/правая половина по рамке (проверка на не участвовавшей части)."""
    prgb, pmask = align_photo_to_view(photo_rgb, photo_mask, model_mask)
    both = erode(model_mask & pmask, R['edge_px'])
    if half:
        xs = np.where(model_mask.any(0))[0]
        mid = (xs.min() + xs.max()) // 2
        cols = np.arange(model_mask.shape[1])[None, :]
        both = both & ((cols <= mid) if half == 'L' else (cols > mid))
    return rgb_to_lab(model_rgb[both]), rgb_to_lab(prgb[both])


def camera(V: np.ndarray, F: np.ndarray, photo_mask: np.ndarray, R: dict, wide: bool = False) -> tuple[tuple, float]:
    """Подбор камеры по силуэту: сетка угол × высота, IoU после выравнивания рамок (`fit_view`). wide — несколько ракурсов фото: круг 360° и доводка вокруг лучшего."""
    if not wide:
        views = {(y, e): silhouette(V, F, y, e, 192) for y in YAWS for e in ELS}
        return fit_view(photo_mask, views, R['view_px'])
    views = {(y, e): silhouette(V, F, y, e, 192) for y in range(-180, 180, 15) for e in (4, 12)}
    key, best = fit_view(photo_mask, views, R['view_px'])
    fine = {(key[0] + dy, max(0, key[1] + de)): silhouette(V, F, key[0] + dy, max(0, key[1] + de), 192) for dy in (-9, -6, -3, 0, 3, 6, 9) for de in (-4, 0, 4)}
    key2, iou2 = fit_view(photo_mask, fine, R['view_px'])
    return (key2, iou2) if iou2 > best else (key, best)


# ── светлые места по частям × материалам (владелец TG 4909: «самые светлые на конкретном материале, на конкретной части»), несколько ракурсов ─────
def part_map(V: np.ndarray, F: np.ndarray, f_lab: np.ndarray, cent: np.ndarray, R: dict) -> np.ndarray:
    """Грань → глобальный номер части = материал × часть. Материал — кластер цвета грани; часть — k-средних по положению центра грани в пространстве (сиденье/спинка/ножки…
    без имён: правило общее для всех товаров)."""
    mat = assign(f_lab, cent)
    pk = int(R['parts_k'])
    lo, hi = V.min(0), V.max(0)
    cn = (V[F].mean(1) - lo) / max(float(np.max(hi - lo)), 1e-9)
    ids = np.zeros(len(F), np.int32)
    for mi in range(len(cent)):
        idx = np.where(mat == mi)[0]
        if len(idx) == 0:
            continue
        pts = cn[idx]
        sub = pts[np.linspace(0, len(pts) - 1, min(len(pts), 20000)).astype(int)]
        cs = [np.median(sub, axis=0)]
        for _ in range(1, pk):
            d = np.min(np.stack([((sub - c) ** 2).sum(-1) for c in cs]), axis=0)
            cs.append(sub[int(np.argmax(d))])
        cs = np.array(cs)
        for _ in range(20):
            lb = np.argmin(((sub[:, None] - cs[None]) ** 2).sum(-1), axis=1)
            new = np.array([sub[lb == i].mean(0) if (lb == i).any() else cs[i] for i in range(len(cs))])
            if np.allclose(new, cs, atol=1e-4):
                break
            cs = new
        lbl = np.empty(len(idx), np.int32)
        for s in range(0, len(idx), 150000):
            lbl[s:s + 150000] = np.argmin(((pts[s:s + 150000, None] - cs[None]) ** 2).sum(-1), axis=1)
        ids[idx] = mi * pk + lbl
    return ids


def render_flat2(V: np.ndarray, F: np.ndarray, fcol: np.ndarray, ids: np.ndarray, yaw_deg: float, el_deg: float, px: int = 384) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Один проход растра: кадр без света И карта номеров частей (0 — фон, номер+1). Возвращает (rgb, карта, маска)."""
    import cv2
    xy, z = project(V, yaw_deg, el_deg, px)
    order = np.argsort(-z[F].mean(1))
    pts = np.round(xy[F[order]] * 16).astype(np.int32)
    cols, lab = fcol[order], (ids[order] + 1)
    img = np.zeros((px, px, 3), np.uint8)
    idm = np.zeros((px, px, 3), np.uint8)
    msk = np.zeros((px, px), np.uint8)
    for k in range(len(order)):
        cv2.fillConvexPoly(img, pts[k], tuple(int(c) for c in cols[k]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(idm, pts[k], (int(lab[k]) % 256, int(lab[k]) // 256, 0), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(msk, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    return img, idm[..., 0].astype(np.int32) + 256 * idm[..., 1].astype(np.int32), msk > 0


def _wmed(x: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Взвешенная медиана по столбцам."""
    out = []
    for c in range(x.shape[1]):
        o = np.argsort(x[:, c])
        cw = np.cumsum(w[o])
        out.append(x[o, c][int(np.searchsorted(cw, cw[-1] / 2))])
    return np.array(out)


def part_entries(vd: list, key: str, R: dict, half: str | None = None) -> list[dict]:
    """По каждой паре (ракурс × часть): светлые места (окно перцентилей L* `light_window`, без пересвета) отдельно на фото и на модели → медианы Lab. key — 'm_lab' (модель) или 'a_lab' (после поправки)."""
    pk, out = int(R['parts_k']), []
    for vi, v in enumerate(vd):
        sel = np.ones(len(v['ids']), bool) if half is None else ((v['xs'] <= v['mid']) if half == 'L' else (v['xs'] > v['mid']))
        for pid in np.unique(v['ids'][sel]):
            m = sel & (v['ids'] == pid)
            if m.sum() < R['min_votes_part']:
                continue
            okp, okm = m & ~v['p_clip'], m & ~v['m_clip']                      # пересвет (канал ≥ clip_max) в мерку не берём ни на фото, ни на модели
            if okp.sum() < R['min_votes_part'] or okm.sum() < R['min_votes_part']:
                continue
            pl, ml = v['p_lab'][okp], v[key][okm]
            pl = pl[np.hypot(*(pl[:, 1:] - np.median(pl[:, 1:], axis=0)).T) <= R['ab_trim']]      # края тонких частей смешаны с соседним материалом/фоном: чужой оттенок (далеко от медианы a*b*) — вон
            ml = ml[np.hypot(*(ml[:, 1:] - np.median(ml[:, 1:], axis=0)).T) <= R['ab_trim']]
            if len(pl) < R['min_votes_part'] or len(ml) < R['min_votes_part']:
                continue
            lo, hi = R['light_window']                                       # окно перцентилей яркости (не максимум: блики и пересвет выше окна)
            plo, phi = np.percentile(pl[:, 0], [lo, hi])
            mlo, mhi = np.percentile(ml[:, 0], [lo, hi])
            kp = (pl[:, 0] >= plo) & (pl[:, 0] <= phi)
            km = (ml[:, 0] >= mlo) & (ml[:, 0] <= mhi)
            out.append({'вид': vi, 'часть': int(pid) % pk, 'материал': int(pid) // pk, 'n': int(m.sum()),
                        'модель': np.median(ml[km], axis=0), 'фото': np.median(pl[kp], axis=0)})
    return out


def material_votes(ents: list[dict], n_mat: int, R: dict) -> list[Vote]:
    """Части и ракурсы одного материала → один голос: взвешенная (по пикселям) медиана светлых мест; согласие частей — доля веса со сдвигом, близким к медиане."""
    votes = []
    for mi in range(n_mat):
        es = [e for e in ents if e['материал'] == mi]
        v = Vote(n=sum(e['n'] for e in es))
        if v.n < R['min_votes']:
            v.skip = f'видимых {v.n} < {R["min_votes"]}'
            votes.append(v)
            continue
        w = np.array([e['n'] for e in es], float)
        M, P = np.array([e['модель'] for e in es]), np.array([e['фото'] for e in es])
        S = P - M
        sm = _wmed(S, w)
        v.model = _wmed(M, w).tolist()
        v.photo = (np.array(v.model) + sm).tolist()
        agree = np.array([(abs(s[0] - sm[0]) if R.get('l_only') else de76(s, sm)) <= R['part_agree_de'] for s in S])      # «только яркость» — согласие по L* (a*b* не трогаем)
        v.split = float(w[agree].sum() / w.sum())
        if v.split < R['split_min_share'] and not R.get('l_only'):      # «только яркость»: поправка простая (медиана по частям), разброс частей — в отчёте
            v.skip = f'части/ракурсы расходятся: согласны {v.split:.2f} < {R["split_min_share"]}'
        votes.append(v)
    return votes


def _after_lab(lab: np.ndarray, cent: np.ndarray, shifts: np.ndarray, tau: float) -> np.ndarray:
    """Цвет пикселей модели после поправки (как кадр исправленной текстуры: Lab → sRGB 8 бит → Lab)."""
    rgb, _ = lab_to_rgb(apply_shifts(lab, cent, shifts, tau))
    return rgb_to_lab(np.round(rgb))


def _mat_check(ents_a: list[dict], n_mat: int, l_only: bool = False) -> dict[int, float]:
    """ΔE76 светлых мест модель↔фото по материалу: взвешенная медиана по частям и ракурсам."""
    out = {}
    for mi in range(n_mat):
        es = [e for e in ents_a if e['материал'] == mi]
        if es:
            d = np.array([[abs(e['фото'][0] - e['модель'][0]) if l_only else de76(e['модель'], e['фото'])] for e in es])
            out[mi] = float(_wmed(d, np.array([e['n'] for e in es], float))[0])
    return out


_CAM_CACHE: dict = {}


def _correct_light(glb: str, photos: list[str], out_glb: str | None, R: dict) -> dict:
    """Шаг «светлые места по частям», один или несколько ракурсов фото. Автопроверка после поправки; не сошлось — `глазом: True`, на сайт не идёт."""
    import a1_tone as A
    j, binc, ii, tex, V, F, uvc = load_glb(glb)
    rep: dict = {'glb': os.path.basename(glb), 'фото': [os.path.basename(p) for p in photos], 'мерка': 'светлые места по частям'}
    if R.get('rx'):                                                          # модель стоит наклонённой (выход MV «в кадре главного ракурса»): для камеры — выправить поворотом вокруг X
        c_, s_ = np.cos(np.radians(R['rx'])), np.sin(np.radians(R['rx']))
        V = V @ np.array([[1, 0, 0], [0, c_, -s_], [0, s_, c_]]).T
    f_rgb = face_colors(tex, uvc)
    f_lab = rgb_to_lab(f_rgb)
    cent = cluster_atlas(f_lab, R['k_max'], R['merge_de'])
    ids = part_map(V, F, f_lab, cent, R)
    wide = len(photos) > 1
    vd, vrep = [], []
    for pth in photos:
        prgb, pmask = load_photo(pth)
        ck = (os.path.realpath(glb), os.path.realpath(pth), wide)                  # камера одного (модель, фото) не пересчитывается между вариантами поправки
        if ck not in _CAM_CACHE:
            _CAM_CACHE[ck] = camera(V, F, pmask, R, wide=wide)
        key, iou_ = _CAM_CACHE[ck]
        if R.get('cams') and os.path.basename(pth) in R['cams']:                  # поза известна (из a3 poses.json): камера без поиска, IoU — для отчёта и ворот
            kc = tuple(R['cams'][os.path.basename(pth)])
            key, iou_ = fit_view(pmask, {kc: silhouette(V, F, kc[0], kc[1], 192)}, R['view_px'])
        r = {'фото': os.path.basename(pth), 'камера': {'yaw': key[0], 'el': key[1]}, 'IoU': round(iou_, 3)}
        if iou_ < R['iou_min']:
            r['итог'] = f'ракурс не годен: IoU {iou_:.2f} < {R["iou_min"]}'
            vrep.append(r)
            continue
        mrgb, lmap, mmask = render_flat2(V, F, f_rgb, ids, key[0], key[1], VIEW_PX)
        al_rgb, al_mask = align_photo_to_view(prgb, pmask, mmask)
        both = erode(mmask & al_mask, R['edge_px'])
        xs = np.where(mmask.any(0))[0]
        vd.append({'p_clip': (al_rgb[both] >= R['clip_max']).any(-1), 'm_clip': (mrgb[both] >= R['clip_max']).any(-1), 'ids': lmap[both] - 1, 'm_lab': rgb_to_lab(mrgb[both]), 'p_lab': rgb_to_lab(al_rgb[both]), 'xs': np.where(both)[1], 'mid': (xs.min() + xs.max()) // 2})
        r['итог'] = f'годен: {int(both.sum())} пикселей'
        vrep.append(r)
    rep['ракурсы'] = vrep
    rep['ракурсов_в_мерке'] = len(vd)
    if not vd:
        rep['итог'] = 'откат: ни один ракурс не прошёл ворота камеры — GLB не меняется'
        rep['глазом'], rep['причины_глазом'], rep['на_сайт'] = True, ['цвет не проверен: камера не нашлась'], False
        return rep
    n_mat = len(cent)
    ents = part_entries(vd, 'm_lab', R)
    votes = material_votes(ents, n_mat, R)
    shifts = np.array([plan_shift(v, R)[0] for v in votes])
    new_tex, crep = correct_texture(tex, cent, votes, R)
    rep.update(crep)
    rep['части'] = [{'материал': e['материал'], 'часть': e['часть'], 'вид': e['вид'], 'n': e['n'],
                     'модель_Lab': [round(float(x), 1) for x in e['модель']], 'фото_Lab': [round(float(x), 1) for x in e['фото']]} for e in ents]
    for v in vd:
        v['a_lab'] = _after_lab(v['m_lab'], cent, shifts, R['tau'])
    before, after = _mat_check(ents, n_mat, R['l_only']), _mat_check(part_entries(vd, 'a_lab', R), n_mat, R['l_only'])
    rep['светлые_места_ΔE76'] = {str(mi): {'было': round(before[mi], 1), 'стало': round(after[mi], 1)} for mi in before}
    hold = []
    for calib, test in (('L', 'R'), ('R', 'L')):                       # независимая проверка: считаем по одной половине кадра, меряем на другой
        vc = material_votes(part_entries(vd, 'm_lab', R, calib), n_mat, R)
        sh = np.array([plan_shift(v, R)[0] for v in vc])
        saved = [v['a_lab'] for v in vd]
        for v in vd:
            v['a_lab'] = _after_lab(v['m_lab'], cent, sh, R['tau'])
        b_t, a_t = _mat_check(part_entries(vd, 'm_lab', R, test), n_mat, R['l_only']), _mat_check(part_entries(vd, 'a_lab', R, test), n_mat, R['l_only'])
        for v, s in zip(vd, saved):
            v['a_lab'] = s
        for mi in b_t:
            hold.append({'материал': mi, 'считали_по': calib, 'меряли_на': test, 'было': round(b_t[mi], 1), 'стало': round(a_t.get(mi, float('nan')), 1)})
    rep['независимая_проверка'] = hold
    eye = []
    for mi, v in enumerate(votes):
        if v.skip and v.n >= R['min_votes'] and 'расходятся' in v.skip:
            eye.append(f'материал {mi}: {v.skip}')
    for mi, d in after.items():
        if d > R['check_de'] and cent[mi][0] >= R['dark_l'] and not (votes[mi].skip and votes[mi].n < R['min_votes']):      # тёмные материалы по правилу не трогаем — и не проверяем
            eye.append(f'материал {mi}: ΔE76 по светлым местам {d:.1f} > {R["check_de"]}')
    if not R['l_only']:                                                  # второй порог по каждому материалу: |ΔL*| светлых мест после поправки (директор, 10.12)
        after_l = _mat_check(part_entries(vd, 'a_lab', R), n_mat, True)
        rep['светлые_места_|ΔL|_после'] = {str(mi): round(d, 1) for mi, d in after_l.items()}
        for mi, d in after_l.items():
            if d > R['check_dl'] and cent[mi][0] >= R['dark_l'] and not (votes[mi].skip and votes[mi].n < R['min_votes']):
                eye.append(f'материал {mi}: |ΔL*| по светлым местам {d:.1f} > {R["check_dl"]}')
    rep['глазом'], rep['причины_глазом'] = bool(eye), eye
    rep['на_сайт'] = not eye
    if not crep['изменено']:
        rep['итог'] = 'без изменений: все материалы в допуске или без голосов'
        return rep
    nj, nb = A.swap_texture(j, binc, texture_png(new_tex))
    guard = A.geometry_guard(j, binc, nj, nb)
    others = {str(i): A.image_bytes(j, binc, i) == A.image_bytes(nj, nb, i) for i in range(len(j['images'])) if i != ii}
    guard['другие_картинки_(normal/ORM/AO)_без_изменений'] = all(others.values()) if others else True
    guard['материалы_json_без_изменений'] = j['materials'] == nj['materials']
    rep['guard'] = guard
    if not all(v for k, v in guard.items() if k != 'max_abs_diff' and isinstance(v, bool)):
        rep['итог'] = 'откат: проверка неизменности геометрии/материалов не прошла'
        rep['глазом'], rep['на_сайт'] = True, False
        return rep
    rep['итог'] = 'исправлено'
    if out_glb:
        A.write_glb(out_glb, nj, nb)
    rep['_new_tex'] = new_tex
    return rep


def correct_glb(glb: str, photo, out_glb: str | None, R: dict | None = None, half: str | None = None) -> dict:
    """ШАГ КОНВЕЙЕРА. photo — путь к фото или список путей (несколько ракурсов). Мерка по правилу `measure`: 'light_parts' (светлые места по частям) или 'middle' (прежняя, один ракурс)."""
    R = R or rules()
    _LW[0] = float(R.get('cluster_l_weight', 1.0))
    photos = [photo] if isinstance(photo, str) else list(photo)
    if R.get('measure') == 'light_parts':
        return _correct_light(glb, photos, out_glb, R)
    return _correct_mid(glb, photos[0], out_glb, R, half)


def _correct_mid(glb: str, photo: str, out_glb: str | None, R: dict | None = None, half: str | None = None) -> dict:
    """ПРЕЖНЯЯ мерка по середине яркости, один ракурс. Возвращает отчёт; при `out_glb` и пройденных воротах пишет исправленный GLB (иначе файл не пишется — режим мерки).
    Откат (GLB не меняется, `итог` начинается с «откат»): выключатель выкл., IoU ниже ворот, нет голосов ни у одного кластера."""
    import a1_tone as A
    R = R or rules()
    j, binc, ii, tex, V, F, uvc = load_glb(glb)
    prgb, pmask = load_photo(photo)
    rep: dict = {'glb': os.path.basename(glb), 'фото': os.path.basename(photo)}
    key, v_iou = camera(V, F, pmask, R)
    rep['камера'] = {'yaw': key[0], 'el': key[1]}
    rep['IoU'] = round(v_iou, 3)
    if v_iou < R['iou_min']:
        rep['итог'] = f'откат: IoU {v_iou:.2f} < {R["iou_min"]} — камере не верим, GLB не меняется'
        return rep
    cent = cluster_atlas(rgb_to_lab(face_colors(tex, uvc)), R['k_max'], R['merge_de'])
    mrgb, mmask = render_flat(V, F, face_colors(tex, uvc), key[0], key[1], VIEW_PX)
    ml, pl = pairs(mrgb, mmask, prgb, pmask, R, half)
    votes = vote(ml, pl, cent, R)
    new_tex, crep = correct_texture(tex, cent, votes, R)
    rep.update(crep)
    rep['пикселей_в_мерке'] = int(len(ml))
    if not crep['изменено']:
        rep['итог'] = 'без изменений: все материалы в допуске или без голосов'
        return rep
    nj, nb = A.swap_texture(j, binc, texture_png(new_tex))
    guard = A.geometry_guard(j, binc, nj, nb)
    others = {str(i): A.image_bytes(j, binc, i) == A.image_bytes(nj, nb, i) for i in range(len(j['images'])) if i != ii}
    guard['другие_картинки_(normal/ORM/AO)_без_изменений'] = all(others.values()) if others else True
    guard['материалы_json_без_изменений'] = j['materials'] == nj['materials']
    rep['guard'] = guard
    if not all(v for k, v in guard.items() if k != 'max_abs_diff' and isinstance(v, bool)):
        rep['итог'] = 'откат: проверка неизменности геометрии/материалов не прошла'
        return rep
    rep['итог'] = 'исправлено'
    if out_glb:
        A.write_glb(out_glb, nj, nb)
    rep['_new_tex'] = new_tex
    return rep


def holdout_check(glb: str, photo: str, R: dict | None = None) -> dict:
    """НЕЗАВИСИМАЯ проверка: поправка считается по одной половине кадра (L или R), ΔE меряется на ДРУГОЙ половине, не участвовавшей в расчёте (и наоборот).
    Кластеры пикселей берутся по цвету модели «до» (одни и те же пиксели до и после)."""
    R = dict(R or rules())
    j, binc, ii, tex, V, F, uvc = load_glb(glb)
    prgb, pmask = load_photo(photo)
    key, v_iou = camera(V, F, pmask, R)
    cent = cluster_atlas(rgb_to_lab(face_colors(tex, uvc)), R['k_max'], R['merge_de'])
    mrgb, mmask = render_flat(V, F, face_colors(tex, uvc), key[0], key[1], VIEW_PX)
    out = {'камера': {'yaw': key[0], 'el': key[1]}, 'IoU': round(v_iou, 3), 'проверки': []}
    for calib, test in (('L', 'R'), ('R', 'L')):
        ml, pl = pairs(mrgb, mmask, prgb, pmask, R, calib)
        new_tex, _ = correct_texture(tex, cent, vote(ml, pl, cent, R), R)
        argb, _am = render_flat(V, F, face_colors(new_tex, uvc), key[0], key[1], VIEW_PX)
        pm_l, pp_l = pairs(mrgb, mmask, prgb, pmask, R, test)            # тест-половина, модель «до»
        pa_l, _ = pairs(argb, mmask, prgb, pmask, R, test)               # те же пиксели, модель «после» (маска силуэта прежняя)
        lb = assign(pm_l, cent)
        for i in range(len(cent)):
            m = lb == i
            if m.sum() < R['min_votes']:
                continue
            lo, hi = np.percentile(pp_l[m][:, 0], R['l_window'])
            k = m & (pp_l[:, 0] >= lo) & (pp_l[:, 0] <= hi)
            ph = np.median(pp_l[k], axis=0)
            out['проверки'].append({'кластер': i, 'считали_по': calib, 'меряли_на': test, 'пикселей': int(k.sum()),
                                    'было_ΔE76': round(de76(np.median(pm_l[k], axis=0), ph), 1), 'стало_ΔE76': round(de76(np.median(pa_l[k], axis=0), ph), 1)})
    return out


def run_step(glb: str, photo: str, R: dict | None = None) -> dict:
    """Вызов конвейера: исправленный GLB пишется РЯДОМ (`<имя>.cf.glb`) и отчёт `<имя>.cf.json`; исходный GLB не трогается. Выключено правилом — ничего не пишет."""
    R = R or rules()
    base = glb[:-4] if glb.endswith('.glb') else glb
    if not R.get('enabled'):
        return {'итог': 'откат: выключено правилом rules/color-fidelity.json (enabled=false)'}
    rep = correct_glb(glb, photo, base + '.cf.glb', R)
    rep.pop('_new_tex', None)
    rep['файл'] = (os.path.basename(base) + '.cf.glb') if rep.get('итог') == 'исправлено' else None
    json.dump(rep, open(base + '.cf.json', 'w'), ensure_ascii=False, indent=1, default=str)
    return rep


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) != 2:
        print('color_fidelity.py <glb> <фото .rgba.png>   → <glb>.cf.glb + .cf.json рядом (если правило включено)')
        return 2
    rep = run_step(a[0], a[1])
    print(json.dumps({k: rep.get(k) for k in ('итог', 'камера', 'IoU', 'файл')}, ensure_ascii=False))
    return 0


def measure_glb(glb: str, photo: str, R: dict | None = None, cam: tuple | None = None) -> dict:
    """Мерка без поправки: по материалам цвет модели и фото на видимых парах (на всех и на половинах) — для сравнения вариантов/зёрен."""
    R = R or rules()
    j, binc, ii, tex, V, F, uvc = load_glb(glb)
    prgb, pmask = load_photo(photo)
    key, v_iou = (cam, 1.0) if cam else camera(V, F, pmask, R)
    cent = cluster_atlas(rgb_to_lab(face_colors(tex, uvc)), R['k_max'], R['merge_de'])
    mrgb, mmask = render_flat(V, F, face_colors(tex, uvc), key[0], key[1], VIEW_PX)
    out = {'камера': {'yaw': key[0], 'el': key[1]}, 'IoU': round(v_iou, 3), 'материалы': []}
    for half in (None, 'L', 'R'):
        ml, pl = pairs(mrgb, mmask, prgb, pmask, R, half)
        for i, v in enumerate(vote(ml, pl, cent, R)):
            if not v.model:
                out['материалы'].append({'кластер': i, 'половина': half or 'все', 'видимых': v.n, 'пропуск': v.skip})
                continue
            out['материалы'].append({'кластер': i, 'половина': half or 'все', 'видимых': v.n, 'модель_Lab': [round(x, 1) for x in v.model],
                                     'фото_Lab': [round(x, 1) for x in v.photo], 'ΔE76': round(de76(v.model, v.photo), 1)})
    return out


if __name__ == "__main__":
    sys.exit(main())
