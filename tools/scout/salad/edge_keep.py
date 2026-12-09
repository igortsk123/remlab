"""Кромка вырезки: возврат съеденного нашими чистками и снятие белой каймы (T-20261208-42, владелец голос 4948).

Беда 1: у белых вещей на белом фоне и у хрома край вырезки рвётся — щель в белой ножке, выкус столешницы, пропавшая боковина,
дыры в хромированной крестовине. Разбор по шагам: сеть эти места видит целыми, а режут их чистки после неё
(`studio_bg.contrast_cut` — «фон у тёмного тела», чистка ореола и островков в `defringe`, мягкий край).

Правило возврата (`eaten`, одно для всех товаров). Только точки, где сеть УВЕРЕНА, что это товар (α ≥ `net_sure`), а в готовой
вырезке их нет. Возвращаем, если выполнено хотя бы одно:
  • это выкус вглубь товара (глубже `min_depth_px` от края силуэта сети) — вместе с его устьем у края;
  • по цвету точка ближе к соседнему товару, чем к фону, либо сам товар рядом цвета фона (белое на белом — верим сети).
Не возвращаем: тонкий светлый слой у тёмного тела (это кайма, её чистка права); чистый цвет фона рядом с тёмным телом (просвет между
деталями); куски, не примыкающие к оставшемуся товару. Только студийный снимок с ровным белым фоном (на других эти чистки не работают).
Цвет возвращённых точек — из фото, прозрачность — от сети.
Типы `skip_roles` возврат пропускает: ковёр, картина, зеркало — свои правила; «стенка» — снята с декором на открытых полках, сеть там
принимает фон между мелочами за вещь, и возврат тащил бы белые клочки.

Беда 2: белая кайма — шаг уточнения (`hybrid_mask.refine`) нарастил поверх чистой маски сети полосу фона (картина в раме на
двухтоновом фоне). Правило (`halo`, только типы `halo_roles`): всё, что вне маски сети, снимаем, если это в основном цвет фона и
его немного.

Нечего делать — вырезка та же самая, байт-в-байт. Пороги и выключатель — `tools/scout/rules/cut-kromki.json`; выключить на один
запуск — `CUTOUT_EDGE_KEEP=0`.
"""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(os.path.dirname(HERE), 'rules', 'cut-kromki.json')


def load_rules(path: str = RULES_PATH) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def enabled(cfg: dict) -> bool:
    return bool(cfg.get('enabled')) and os.environ.get('CUTOUT_EDGE_KEEP', '1') != '0'


def local_colour(core: np.ndarray, f: np.ndarray, win: int) -> np.ndarray:
    """Цвет товара рядом: среднее по уверенному телу в окне; где тела в окне нет — ближайшая его точка."""
    w = core.astype(np.float32)
    den = ndimage.uniform_filter(w, size=win, mode='constant')
    num = np.stack([ndimage.uniform_filter(f[..., c] * w, size=win, mode='constant') for c in range(3)], axis=2)
    mean = num / np.maximum(den, 1e-4)[..., None]
    _, (iy, ix) = ndimage.distance_transform_edt(~core, return_indices=True)
    return np.where((den > 1e-4)[..., None], mean, f[iy, ix])


def eaten(rgb: np.ndarray, net: np.ndarray, alpha: np.ndarray, bg, cfg: dict) -> np.ndarray:
    """Маска точек, которые надо вернуть. rgb — весь кадр, net — альфа сети, alpha — готовая вырезка (0–255), bg — цвет фона."""
    solid = alpha > 127
    lost = (net >= cfg['net_sure']) & ~solid
    none = np.zeros_like(solid)
    if not lost.any() or not solid.any():
        return none
    silhouette = net > 127
    depth = ndimage.distance_transform_edt(np.pad(silhouette, 1))[1:-1, 1:-1]
    core = solid & silhouette & (depth > cfg['ref_depth_px'])
    if not core.any():
        core = solid & silhouette
    if not core.any():
        return none
    f = rgb.astype(np.float32)
    B = np.asarray(bg, np.float32)
    colour = local_colour(core, f, cfg['colour_window_px'])
    to_bg = np.abs(f - B).max(axis=2)
    to_item = np.abs(f - colour).max(axis=2)
    # прилегает ли здесь сама вещь цвета фона (белая столешница, блик хрома): смотрим БЛИЖАЙШИЕ точки уверенного тела —
    # белая дверца по другую сторону деревянной кромки не в счёт
    _, (iy, ix) = ndimage.distance_transform_edt(~core, return_indices=True)
    nearest_white = (to_bg[iy, ix] <= cfg['light_item']).astype(np.float32)
    white = ndimage.uniform_filter(nearest_white, size=cfg['white_window_px'], mode='nearest') >= cfg['white_share']

    deep_core = lost & (depth > cfg['min_depth_px'])
    deep = ndimage.binary_dilation(deep_core, iterations=int(cfg['min_depth_px']) + 1, mask=lost) if deep_core.any() else none
    back = lost & (deep | white | (to_item < to_bg))
    # цвет фона возвращаем, только где рядом белый материал вещи (белое на белом); иначе это просвет между деталями — настоящий фон
    back &= ~((to_bg <= cfg['pure_bg']) & ~white)
    if not back.any():
        return none
    lab, n = ndimage.label(back, structure=np.ones((3, 3), bool))
    touching = np.unique(lab[back & ndimage.binary_dilation(solid, iterations=2)])
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    keep = touching[(touching > 0) & (sizes[touching] >= cfg['min_piece_px'])]
    return np.isin(lab, keep)


def halo(rgb: np.ndarray, net: np.ndarray, alpha: np.ndarray, cfg: dict) -> np.ndarray:
    """Белая кайма: то, что в вырезке есть сверх маски сети и в основном цвета фона. Маска точек, которые снять (пустая — не трогать)."""
    none = np.zeros(alpha.shape, bool)
    solid = alpha > 127
    inside = net > 127
    extra = solid & ~inside
    px = int(extra.sum())
    if px < cfg['halo_min_px'] or px > cfg['halo_max_share'] * int(solid.sum()):     # много сверх сети — это рост тела, а не кайма
        return none
    out_dist = ndimage.distance_transform_edt(alpha <= 40)
    around = (out_dist >= 3) & (out_dist <= 14)
    if not around.any():
        return none
    f = rgb.astype(np.float32)
    B = np.median(f[around], axis=0)
    if float((np.abs(f[extra] - B).max(axis=1) <= cfg['halo_bg_tol']).mean()) < cfg['halo_like_share']:
        return none
    return (alpha > 0) & ~inside


def apply(src: Image.Image, net: Image.Image, shape: Image.Image, role: str | None = None, info: dict | None = None,
          cfg: dict | None = None) -> tuple[Image.Image, dict]:
    """→ (вырезка, отчёт). Пустой отчёт — делать нечего, вырезка ТА ЖЕ (тот же объект). `info` — отчёт цепочки `cut_shape`."""
    cfg = cfg or load_rules()
    info = info or {}
    if not enabled(cfg):
        return shape, {}
    kind = ((role or '').split() or [''])[0]
    studio = info.get('studio') or {}
    returns = (kind not in cfg['skip_roles'] and studio.get('applied') and not info.get('dual_object_trimmed')
               and not (info.get('collage') or {}).get('verdict'))
    if not returns and kind not in cfg['halo_roles']:
        return shape, {}
    try:
        full = np.asarray(shape)
        rgb = np.asarray(src.convert('RGB'))
        alpha = full[..., 3]
        if rgb.shape[:2] != alpha.shape:
            return shape, {'applied': False, 'error': f'кадр {rgb.shape[:2]} и вырезка {alpha.shape} разного размера'}
        n = np.asarray(net.convert('RGBA') if net.size == src.size else net.convert('RGBA').resize(src.size, Image.LANCZOS))[..., 3]
        if kind in cfg['halo_roles']:
            peel = halo(rgb, n, alpha, cfg)
            if peel.any():
                out = full.copy()
                out[..., 3][peel] = 0
                return Image.fromarray(out, 'RGBA'), {'applied': True, 'halo_px': int(peel.sum()), 'returned_px': 0}
        if not returns:
            return shape, {}
        back = eaten(rgb, n, alpha, studio['bg'], cfg)
        # низ, где работали «тень на полу» (T-38) или «клин пола между ножками»: пол не возвращаем
        if (info.get('floor_shadow') or {}).get('applied') or studio.get('hw_px'):
            ys = np.where((alpha > 127).any(axis=1))[0]
            if len(ys):
                back[int(ys.max() - (ys.max() - ys.min()) * cfg['floor_zone']):] = False
    except Exception as e:  # noqa: BLE001 — шаг не роняет вырезку; отказ виден в отчёте
        return shape, {'applied': False, 'error': f'{type(e).__name__}: {str(e)[:120]}'}
    px = int(back.sum())
    if px < cfg['min_total_px']:
        return shape, {}
    if px > cfg['max_share'] * int((alpha > 127).sum()):      # столько «краем» не бывает — это спор о самом товаре: не трогаем
        return shape, {'applied': False, 'error': f'вернуть пришлось бы {px} точек (> {cfg["max_share"]:.0%} вырезки)'}
    out = full.copy()
    out[..., :3][back] = rgb[back]
    out[..., 3][back] = n[back]
    return Image.fromarray(out, 'RGBA'), {'applied': True, 'returned_px': px}
