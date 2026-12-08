"""АВТОПРОВЕРКИ ВХОДА И ВЫРЕЗКИ (T-20261208-36, доп.1 директора, владелец TG 4825): правила по свойствам маски, без ID товаров. Строятся ПОВЕРХ того, что вырезка уже считает
(`salad/components.py`: fill_holes_unlike_bg закрывает только ЗАМКНУТЫЕ дыры ≤ 25 %, clean ставит suspect при крупном отброшенном). Фото комнат
здесь НЕ ловим: это фильтр фото `photo_bg.cut_check` (T-20261208-28).

  ДЫРКИ      — у сплошных плоских типов (ковёр, зеркало, картина) это ИСПРАВЛЕНИЕ маски («стекло и светлое поле узора — не фон»): внутри контура
               всё непрозрачно, а разорванную маску достраиваем по силуэту фото; у прочих типов доля просветов — только повод посмотреть глазом.
  КУСКИ      — несколько крупных несвязных кусков маски или маска у края кадра → посмотреть глазом.

Пороги и список плоских типов — `rules/cut-checks.json`; выключатели там же, по умолчанию всё ВЫКЛЮЧЕНО (поведение конвейера прежнее).
Без БД и сети; нужны numpy и scipy.
"""
from __future__ import annotations

import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'cut-checks.json')
FILL_STEP = 32          # на сколько должна вырасти непрозрачность (из 255), чтобы точка считалась восстановленной


def load_rules(path: str | None = None) -> dict:
    """Конфиг проверок; нет файла или битый — всё выключено."""
    try:
        r = json.load(open(path or RULES, encoding='utf-8'))
        return r if isinstance(r, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def is_flat(role: str | None, rules: dict) -> bool:
    return bool(role) and role in ((rules.get('holes') or {}).get('flat_roles') or [])


def fill_flat(rgb: np.ndarray, alpha: np.ndarray, rules: dict) -> tuple[np.ndarray, dict]:
    """Плоский сплошной предмет, два шага; маску только расширяем.
    1) Всегда: внутри внешнего контура маски (fill holes) всё непрозрачно — швы и замкнутые дыры.
    2) Только если маска РАЗОРВАНА (силуэт фото больше контура маски на min_missing_share и более): добавляем силуэт с ФОТО — фон это то, что того же
       цвета, что кайма кадра, И связано с краем кадра; всё остальное (стекло внутри рамы, светлое поле узора) — предмет. Берём только куски силуэта,
       которых касается маска сети. Светлую бесцветную тень карточки у наружного края снимаем (не глубже shadow_px). Целую маску шаг 2 не трогает —
       иначе к хорошему ковру прирастала кайма тени. Предохранитель: силуэт занял почти весь кадр или упёрся в край (фон не отделился) → шаг 2 пропускаем."""
    from scipy import ndimage
    c = rules.get('holes') or {}
    rgb = np.asarray(rgb)[..., :3].astype(np.float32)
    a = np.asarray(alpha).astype(np.uint8)
    outline = ndimage.binary_fill_holes(a > 127)
    base = np.where(ndimage.binary_erosion(outline, np.ones((3, 3)), iterations=2), 255, a).astype(np.uint8)
    b = max(2, int(min(a.shape) * 0.02))
    ring = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3), rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
    med = np.median(ring, axis=0)
    like_bg = np.linalg.norm(rgb - med, axis=2) <= c.get('bg_tolerance', 6.0)
    lab, _ = ndimage.label(like_bg)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    outside = np.isin(lab, border[border > 0])
    obj = ndimage.binary_fill_holes(~outside)
    obj = ndimage.binary_opening(obj, np.ones((3, 3)))
    ol, _ = ndimage.label(obj)
    touched = np.unique(ol[(a > 127) & obj])
    obj = np.isin(ol, touched[touched > 0])
    info = {'rebuilt': False}
    edge = np.concatenate([obj[0], obj[-1], obj[:, 0], obj[:, -1]])
    out = base
    if not obj.any() or obj.mean() > c.get('max_object_share', 0.95) or edge.mean() > c.get('max_edge_share', 0.2):
        info['skipped'] = 'фон не отделился'
    else:
        shadow = (rgb.min(axis=2) >= c.get('shadow_level', 215)) & (rgb.max(axis=2) - rgb.min(axis=2) < 18) & ~outline
        for _ in range(int(c.get('shadow_px', 10))):
            peel = obj & shadow & ndimage.binary_dilation(~obj, np.ones((3, 3)))
            if not peel.any():
                break
            obj &= ~peel
        missing = float((obj & ~outline).sum() / max(obj.sum(), 1))
        info['missing_share'] = round(missing, 3)
        if missing >= c.get('min_missing_share', 0.05):
            core = ndimage.binary_erosion(obj, np.ones((3, 3)))         # кромку оставляем мягкой, как у сети
            out = np.where(core, 255, base).astype(np.uint8)
            info['rebuilt'] = True
    info['filled_px'] = int((out.astype(np.int16) - a > FILL_STEP).sum())      # заметно уплотнённые точки: и вырванное, и полупрозрачные швы
    return out, info


def apply_flat(src, shape, rules: dict):
    """PIL: фото RGB + вырезка полного холста RGBA → (вырезка с заполненным силуэтом, info). Цвет добавленных точек — с фото."""
    from PIL import Image
    rgb = np.asarray(src.convert('RGB'))
    rgba = np.array(shape.convert('RGBA'))
    out, info = fill_flat(rgb, rgba[..., 3], rules)
    added = out.astype(np.int16) - rgba[..., 3] > FILL_STEP      # цвет с фото — только там, где было заметно прозрачно
    rgba[..., :3] = np.where(added[..., None], rgb, rgba[..., :3])
    rgba[..., 3] = out
    return Image.fromarray(rgba, 'RGBA'), info


def holes_share(alpha: np.ndarray) -> float:
    """Доля прозрачного внутри внешнего контура маски (замкнутые просветы)."""
    from scipy import ndimage
    m = np.asarray(alpha) > 127
    f = ndimage.binary_fill_holes(m)
    return float((f & ~m).sum() / max(f.sum(), 1))


def pieces(alpha: np.ndarray, min_share: float) -> int:
    """Число крупных несвязных кусков: площадь ≥ min_share от самого большого."""
    from scipy import ndimage
    lab, n = ndimage.label(np.asarray(alpha) > 127, structure=np.ones((3, 3)))
    if not n:
        return 0
    s = np.bincount(lab.ravel())[1:]
    return int((s >= min_share * s.max()).sum())


def edges_touched(alpha: np.ndarray) -> list[str]:
    m = np.asarray(alpha) > 127
    return [n for n, line in (('верх', m[0]), ('низ', m[-1]), ('лево', m[:, 0]), ('право', m[:, -1])) if line.any()]


def look(alpha: np.ndarray, role: str | None, rules: dict, comp: dict | None = None) -> list[str]:
    """Поводы посмотреть вырезку глазом (не отказ)."""
    out = []
    if (comp or {}).get('suspect'):                                   # уже считает вырезка (components.clean)
        out.append(f'вырезка отбросила крупный кусок: {100 * comp.get("dropped_share", 0):.1f} % маски')
    h = rules.get('holes') or {}
    if not is_flat(role, rules):
        s = holes_share(alpha)
        if s > h.get('look_share', 1.0):
            out.append(f'просветы внутри контура {100 * s:.1f} %')
    n = pieces(alpha, (rules.get('pieces') or {}).get('min_share', 0.05))
    if n > 1:
        out.append(f'крупных несвязных кусков {n}')
    e = edges_touched(alpha)
    if e:
        out.append('маска у края кадра: ' + ', '.join(e))
    return out
