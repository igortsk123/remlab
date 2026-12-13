"""Зеркало на фото мебели — до генерации заливается ровным тоном (T-20261212-12; тип «фасад с зеркалом», plans/mesh-type-rules-01.md).

ДЕФЕКТ: отражение комнаты в зеркальной двери генератор принимает за сам предмет и вместо шкафа лепит комнату или открытую нишу
(`112923:17216640032394404411`: путь А 09.12 и к2 13.12).
ЧТО ЧИСТИТ: пиксели внутри прямоугольника зеркала и только по маске товара (альфа не меняется: силуэт тот же).
НЕ чистит: настенные зеркала-плоскости (делаются кодом, `kodom.py`), стекло витрин, глянцевые фасады, вход mv из нескольких видов.
Где зеркало — отвечает VLM (платно, лимит и журнал `openai_budget`). Зовётся только при `dop.zerkalo = true`, `on` в
rules/konveyer-zerkalo.json и не в `--suho`. Сбой вопроса товар не останавливает: вход остаётся как был, причина — в паспорте.
"""
from __future__ import annotations

import json
import os
import re

import cv2
import numpy as np
from PIL import Image

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'konveyer-zerkalo.json')


TONKOE = 0.05      # доля ширины товара: всё уже этого под прямоугольником — не зеркало


def config(path: str | None = None) -> dict:
    try:
        with open(path or RULES, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {'on': False}
    return {k: v for k, v in d.items() if not k.startswith('_')}


def aktiven(dop: dict | None, cfg: dict | None = None) -> bool:
    return bool((dop or {}).get('zerkalo') is True and (cfg or config()).get('on'))


def nuzhno(role: str, name: str, cfg: dict) -> bool:
    """Спрашивать ли про этот товар: мебель, у которой бывает зеркальный фасад, или «зеркал…» в названии."""
    return (role or '').lower().strip() in cfg.get('roli', []) or cfg.get('slovo', 'зеркал') in (name or '').lower()


def foto_dlya_voprosa(rgba: np.ndarray, px: int) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Вырезка по рамке товара на белом, длинная сторона ≤ px → (картинка, рамка x0, y0, x1, y1 в исходных пикселях)."""
    ys, xs = np.where(rgba[..., 3] > 16)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    im = Image.fromarray(rgba[box[1]:box[3], box[0]:box[2]])
    bg = Image.new('RGB', im.size, (255, 255, 255))
    bg.paste(im.convert('RGB'), (0, 0), im.getchannel('A'))
    bg.thumbnail((px, px))
    return bg, box


def razbor(txt: str) -> list | None:
    """Ответ VLM → прямоугольники в долях 0..1000; None — ответ не разобран (это не «зеркал нет»)."""
    try:
        d = json.loads(re.search(r'\{.*\}', txt or '', re.S).group(0))
        out = []
        for r in d['zerkala']:
            x0, y0, x1, y1 = (min(1000.0, max(0.0, float(v))) for v in r)
            if x1 > x0 and y1 > y0:
                out.append([x0, y0, x1, y1])
        return out
    except Exception:  # noqa: BLE001 — нет JSON или другой формы = нет ответа
        return None


def sprosit_vlm(foto: Image.Image, role: str, model: str) -> list | None:
    """Один платный запрос. None — не спросили (лимит денег) или ответ не разобран."""
    import urllib.request

    import draft_render as DR
    from openai_budget import allow, log_spend
    if not allow(model, 1, note=f'zerkalo vlm ({role})'):
        return None
    prompt = (f'Это фото товара мебели ({role}). Есть ли на нём зеркала: зеркальные двери, панели, полотна? Для каждого дай прямоугольник '
              'только самого зеркального полотна в долях 0..1000 от ширины и высоты изображения. Стекло витрины и глянцевый фасад зеркалом не считай. '
              'Ответь строго JSON: {"zerkala": [[x1, y1, x2, y2]]}; зеркал нет — {"zerkala": []}')
    body = {'model': model, 'max_tokens': 200, 'messages': [{'role': 'user', 'content': [
        {'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': DR._b64(foto, 85)}}]}]}
    req = urllib.request.Request(DR.CHAT_URL, json.dumps(body).encode(), {'Authorization': 'Bearer ' + DR.gw_key(), 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.loads(r.read())
    log_spend(model, out.get('usage'), 1, f'zerkalo vlm {role}')
    return razbor(out['choices'][0]['message']['content'] or '')


def zalit(rgba: np.ndarray, ramki: list, box: tuple, ton) -> tuple[np.ndarray, float]:
    """Ровный тон внутри прямоугольников по маске товара → (новая картинка, доля пикселей товара под заливкой)."""
    out = rgba.copy()
    x0, y0, x1, y1 = box
    m = np.zeros(rgba.shape[:2], bool)
    for a, b, c, d in ramki:
        m[y0 + round(b * (y1 - y0) / 1000):y0 + round(d * (y1 - y0) / 1000), x0 + round(a * (x1 - x0) / 1000):x0 + round(c * (x1 - x0) / 1000)] = True
    tovar = rgba[..., 3] > 16
    k = max(3, round((x1 - x0) * TONKOE))
    m &= cv2.morphologyEx(tovar.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8)) > 0     # тонкое (ножка под зеркалом) не красим
    out[..., :3][m] = ton
    return out, float(m.sum()) / max(int(tovar.sum()), 1)


def primenit(put_rgba: str, role: str, name: str, kontekst, sprosit=None) -> dict:
    """Точка входа из шага put: переписывает файл входа товара, если на нём зеркало. → {} — не спрашивали; иначе запись для паспорта."""
    dop = getattr(kontekst, 'dop', None) or {}
    cfg = config(dop.get('zerkalo_pravila'))
    if not aktiven(dop, cfg) or not nuzhno(role, name, cfg) or getattr(kontekst, 'suho', False):
        return {}
    try:
        rgba = np.asarray(Image.open(put_rgba).convert('RGBA'))
        foto, box = foto_dlya_voprosa(rgba, int(cfg.get('px', 768)))
        ramki = (sprosit or sprosit_vlm)(foto, role, cfg['model'])
        if ramki is None:
            return {'zalito': False, 'prichina': 'не проверено: ответа о зеркалах нет (лимит денег или не разобран)'}
        if not ramki:
            return {'zalito': False, 'prichina': 'зеркал не найдено', 'ramki': []}
        new, dolya = zalit(rgba, ramki, box, cfg['ton'])
        if not cfg.get('min_dolya', 0.03) <= dolya <= cfg.get('max_dolya', 0.9):
            return {'zalito': False, 'prichina': f'не залито: под прямоугольником {dolya:.0%} товара — вне допуска, решает глаз', 'ramki': ramki}
        Image.fromarray(new).save(put_rgba)
        return {'zalito': True, 'prichina': f'зеркало залито ровным тоном: {dolya:.0%} товара', 'ramki': ramki, 'dolya': round(dolya, 3)}
    except Exception as e:  # noqa: BLE001 — сбой вопроса не брак товара
        return {'zalito': False, 'prichina': f'не проверено: {type(e).__name__}: {str(e)[:100]}'}
