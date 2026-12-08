"""Тень на полу внутри вырезки — «состав» (T-20261208-38, владелец TG 4933).

Основа — наша вырезка. Три ступени ищут тень: (1) тип товара вообще стоит на полу; (2) на фото под предметом есть серое пятно;
(3) это пятно попало внутрь маски. Только тогда нижняя зона маски берётся у BiRefNet-matting (он не тащит тень и не рвёт тонкие
опоры). Нет тени — вырезка та же самая, байт-в-байт, и matting не грузится.

Только студийный снимок (светлый ровный край кадра); если matting добавляет больше `max_added_share` маски — вырезка остаётся прежней.
Куски matting, не касающиеся нашего предмета, не берутся: убранный «второй стул» или посторонний предмет не возвращается.
Пороги и выключатель — `tools/scout/rules/cut-floor-shadow.json`; выключить на один запуск — `CUTOUT_FLOOR_SHADOW=0`.
Белая и серая мебель не проверяется вовсе (предохранитель в `shadow_px`): тень от неё по цвету не отличить.
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(os.path.dirname(HERE), 'rules', 'cut-floor-shadow.json')

_MODEL = None


def load_rules(path: str = RULES_PATH) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def enabled(cfg: dict) -> bool:
    return bool(cfg.get('enabled')) and os.environ.get('CUTOUT_FLOOR_SHADOW', '1') != '0'


def skipped_role(role: str | None, cfg: dict) -> bool:
    """Настенное, подвесное и плоское: тени на полу под ним нет (ковры и зеркала — отдельное правило cut_checks)."""
    return ((role or '').split() or [''])[0] in cfg['skip_roles']


def studio_background(rgb: np.ndarray, cfg: dict) -> bool:
    """Тень лечим только на студийном снимке: край кадра светлый и ровный. На фото комнаты matting тащит соседние предметы."""
    import cv2
    light = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[..., 0].astype(np.float32)
    edge = np.concatenate([light[:4].ravel(), light[:, :4].ravel(), light[:, -4:].ravel()])
    median = float(np.median(edge))
    return median >= cfg['studio_light_min'] and float((np.abs(edge - median) <= 10).mean()) >= cfg['studio_flat_share']


def shadow_spot(rgb: np.ndarray, alpha: np.ndarray, cfg: dict):
    """Ступень 2 — есть ли тень на фото: пятно под предметом темнее фона, без цвета, связанное с низом маски. → (есть, маска пятна)."""
    import cv2
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    light, chroma = lab[..., 0], np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    bg_light = float(np.median(np.concatenate([light[:4].ravel(), light[:, :4].ravel(), light[:, -4:].ravel()])))
    solid = (alpha > 128).astype(np.uint8)
    ys, xs = np.where(solid)
    top, bot, left, right = ys.min(), ys.max(), xs.min(), xs.max()
    h, w = bot - top + 1, right - left + 1
    zone = np.zeros(solid.shape, bool)
    zone[max(0, int(bot - h * cfg['spot_above_bottom'])):int(bot + h * cfg['spot_below_bottom']) + 1,
         max(0, int(left - w * cfg['spot_side'])):int(right + w * cfg['spot_side']) + 1] = True
    near = cv2.dilate(solid, np.ones((3, 3), np.uint8), iterations=2) > 0        # кайма сглаженного края — не пятно
    spot = zone & ~near & (light <= bg_light - cfg['spot_darker_than_bg']) & (chroma <= cfg['spot_chroma_max'])
    _, cc = cv2.connectedComponents(spot.astype(np.uint8), connectivity=8)
    touch = cv2.dilate(solid, np.ones((9, 9), np.uint8)) > 0
    keep = np.unique(cc[touch & spot])
    spot &= np.isin(cc, keep[keep > 0])
    return float(spot.sum()) / w >= cfg['spot_min_thickness_px'], spot


def shadow_px(rgb: np.ndarray, alpha: np.ndarray, cfg: dict) -> int:
    """Ступени 2–3: сколько точек тени лежит ВНУТРИ маски (0 — не трогать). rgb и alpha — весь кадр одного размера."""
    import cv2
    solid = alpha > 128
    if int(solid.sum()) < cfg['min_mask_px'] or not studio_background(rgb, cfg):
        return 0
    found, spot = shadow_spot(rgb, alpha, cfg)
    if not found:
        return 0
    k3 = np.ones((3, 3), np.uint8)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    light = lab[..., 0]
    edge = np.concatenate([lab[:4].reshape(-1, 3), lab[:, :4].reshape(-1, 3), lab[:, -4:].reshape(-1, 3)])
    chroma = np.hypot(lab[..., 1] - np.median(edge[:, 1]), lab[..., 2] - np.median(edge[:, 2]))
    blur = cv2.GaussianBlur(light, (3, 3), 0)
    grad = np.hypot(cv2.Sobel(blur, cv2.CV_32F, 1, 0), cv2.Sobel(blur, cv2.CV_32F, 0, 1)) / 4
    ys = np.where(solid.any(axis=1))[0]
    top, bot = ys.min(), ys.max()
    zone = np.zeros_like(solid)
    zone[int(bot - (bot - top) * cfg['zone_from_bottom']):min(rgb.shape[0], bot + 6)] = True

    upper = solid & ~zone                       # предохранитель: у товара есть бело-серые части — цветом тень не отличить
    if upper.any() and float(((chroma[upper] <= cfg['guard_chroma']) & (light[upper] >= cfg['light_min'])).mean()) > cfg['guard_share']:
        return 0

    spot_top = float(np.percentile(np.where(spot)[0], 5))
    shade = zone & (chroma <= cfg['chroma_max']) & (light >= cfg['light_min']) & (light <= cfg['light_max'])
    grow = shade & (grad <= cfg['grad_max']) & solid
    void = ~solid
    while True:                                 # растим прозрачное внутрь маски только по гладкой тени
        nxt = void | (cv2.dilate(void.astype(np.uint8), k3) > 0) & grow
        if nxt.sum() == void.sum():
            break
        void = nxt
    removed = void & solid
    for _ in range(cfg['cleanup_px']):
        removed |= (cv2.dilate(removed.astype(np.uint8), k3) > 0) & shade & solid
    bg_light = float(np.median(edge[:, 0]))     # кусок должен быть заметно темнее фона и на высоте пятна: белый декор и блики — не тень
    count, cc = cv2.connectedComponents(removed.astype(np.uint8), connectivity=8)
    for i in range(1, count):
        piece = cc == i
        if (float(np.median(light[piece])) > bg_light - cfg['piece_darker_than_bg'] or float(np.median(np.where(piece)[0])) < spot_top - cfg['above_spot_px']
                or int(piece.sum()) < cfg['piece_min_share'] * int(solid.sum())):
            removed[piece] = False
    return int(removed.sum())


def matting_alpha(src: Image.Image, cfg: dict) -> np.ndarray:
    """Маска BiRefNet-matting на процессоре (ревизия закреплена). Грузится только когда тень найдена."""
    global _MODEL
    import torch
    if _MODEL is None:
        from transformers import AutoModelForImageSegmentation
        _MODEL = AutoModelForImageSegmentation.from_pretrained(cfg['matting_repo'], revision=cfg['matting_revision'], trust_remote_code=True).float().eval()
    rgb = src.convert('RGB')
    x = np.asarray(rgb.resize((1024, 1024), Image.BILINEAR), np.float32) / 255.0
    x = (x - np.array((0.485, 0.456, 0.406), np.float32)) / np.array((0.229, 0.224, 0.225), np.float32)
    with torch.no_grad():
        y = _MODEL(torch.from_numpy(x.transpose(2, 0, 1))[None].float())[-1].sigmoid().squeeze().clamp(0, 1).numpy()
    return np.asarray(Image.fromarray((y * 255).astype(np.uint8), 'L').resize(rgb.size, Image.BILINEAR))


def compose(alpha: np.ndarray, net: np.ndarray, cfg: dict) -> np.ndarray:
    """Наша маска выше зоны; в зоне — matting, но только куски, касающиеся нашего предмета."""
    from scipy import ndimage
    ys = np.where((alpha > 128).any(axis=1))[0]
    top = int(ys.max() - (ys.max() - ys.min()) * cfg['zone_from_bottom'])
    out = alpha.copy()
    out[top:] = net[top:]
    lab, n = ndimage.label(out > 128)
    if n:
        ours = np.unique(lab[(alpha > 128) & (out > 128)])
        stray = (lab > 0) & ~np.isin(lab, ours)
        stray[:top] = False
        out[stray] = 0
    return out


def apply(src: Image.Image, shape: Image.Image, role: str | None = None, matting=None, cfg: dict | None = None) -> tuple[Image.Image, dict]:
    """→ (вырезка, отчёт). Пустой отчёт — тени внутри нет, вырезка ТА ЖЕ (тот же объект). `matting` — подмена сети (тесты)."""
    cfg = cfg or load_rules()
    if not enabled(cfg) or skipped_role(role, cfg):
        return shape, {}
    try:
        full = np.asarray(shape)
        rgb = np.ascontiguousarray(np.asarray(src.convert('RGB')))
        alpha = np.ascontiguousarray(full[..., 3])
        if rgb.shape[:2] != alpha.shape:
            return shape, {'applied': False, 'error': f'кадр {rgb.shape[:2]} и вырезка {alpha.shape} разного размера'}
        px = shadow_px(rgb, alpha, cfg)
        if not px:
            return shape, {}
        new = compose(alpha, (matting or matting_alpha)(src, cfg), cfg)
    except Exception as e:  # noqa: BLE001 — шаг не роняет вырезку; отказ виден в отчёте
        return shape, {'applied': False, 'error': f'{type(e).__name__}: {str(e)[:120]}'}
    grown = int(((alpha <= 128) & (new > 128)).sum())
    if grown > cfg['max_added_share'] * int((alpha > 128).sum()):       # matting нашёл «лишний предмет» — это уже не чистка тени
        return shape, {'applied': False, 'shadow_px': px, 'error': f'matting добавил слишком много: {grown} точек'}
    colour = full[..., :3].copy()
    added = (alpha <= 128) & (new > 0)
    colour[added] = rgb[added]
    report = {'applied': True, 'shadow_px': px, 'removed_px': int(((alpha > 128) & (new <= 128)).sum()), 'added_px': int(((alpha <= 128) & (new > 128)).sum()),
              'matting': f'{cfg["matting_repo"]}@{cfg["matting_revision"][:8]}'}
    return Image.fromarray(np.dstack([colour, new]), 'RGBA'), report
