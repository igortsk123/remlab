#!/usr/bin/env python3
"""Кадры для зрячего судьи (Z4408, Астра №14 §3): шесть видов (спереди, справа, сзади, слева, сверху, снизу), «Фото | Было» (ДО) и «Фото | Было | Стало» (ПОСЛЕ).

Камера, свет и масштаб — те же, что у кадров этапов (frames_stage: light, viewer, libs, radius); меняется только азимут и наклон (`rules.json:vidy`).
Рендер идёт на cpu1 (render_frames.js, Playwright), здесь только сборка spec и склейка панелей одинакового размера (вес файла из оценки исключён: панели без подписей веса).
Склейка — PIL: каждая панель вписывается в квадрат px×px (белые поля), подписи — отдельными текстовыми блоками в запросе, не на картинке (судья читает порядок из подписи)."""
from __future__ import annotations

import base64
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def orbit(fr: dict, vid: dict) -> str:
    """Строка camera-orbit для вида: азимут и наклон из правил, радиус — из условий кадров этапа."""
    return f"{int(vid['theta'])}deg {int(vid['polar'])}deg {fr['camera']['radius']}"


def spec(fr: dict, out: str, glbs: list[tuple[str, str]], vid: dict) -> dict:
    """spec для render_frames.js: по одному виду на GLB из glbs [(метка, путь)] при одной камере (orbit вида)."""
    return {'out': out, 'orbit': orbit(fr, vid), 'light': fr['light'], 'viewer': fr['viewer'],
            'libs': {k: v for k, v in fr['libs'].items() if not k.startswith('_')}, 'chromium_args': fr['chromium_args'],
            'views': [{'tag': t, 'glb': g, 'transparent': False} for t, g in glbs]}


def panel(im, px: int):
    """Вписать картинку в белый квадрат px×px."""
    from PIL import Image
    im = im.convert('RGB')
    k = px / max(im.width, im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))))
    bg = Image.new('RGB', (px, px), 'white')
    bg.paste(im, ((px - im.width) // 2, (px - im.height) // 2))
    return bg


def sklejka(paneli: list, px: int = 768, kachestvo: int = 88) -> bytes:
    """Склеить панели в одну строку (Фото | Было [| Стало]) → jpeg-байты. Высота = px, ширина = px × число панелей."""
    from PIL import Image
    if not 2 <= len(paneli) <= 3:
        raise ValueError('панелей должно быть 2 (ДО) или 3 (ПОСЛЕ)')
    lst = Image.new('RGB', (px * len(paneli), px), 'white')
    for i, p in enumerate(paneli):
        lst.paste(panel(p, px), (i * px, 0))
    buf = io.BytesIO()
    lst.save(buf, 'JPEG', quality=kachestvo)
    return buf.getvalue()


def podpis(vid: dict, faza: str, zerkalo: bool = False) -> str:
    """Подпись кадра в запросе: вид и порядок панелей (во втором вызове порядок обратный — подпись это говорит явно)."""
    if faza == 'before' and zerkalo:
        return f"Вид «{vid['_ru']}» ({vid['id']}). Панели слева направо: МОДЕЛЬ (БЫЛО) | ФОТО."
    if faza == 'before':
        return f"Вид «{vid['_ru']}» ({vid['id']}). Панели слева направо: ФОТО | МОДЕЛЬ (БЫЛО)."
    if zerkalo:
        return f"Вид «{vid['_ru']}» ({vid['id']}). Панели слева направо: ФОТО | СТАЛО | БЫЛО."
    return f"Вид «{vid['_ru']}» ({vid['id']}). Панели слева направо: ФОТО | БЫЛО | СТАЛО."


def v_base64(jpeg: bytes) -> str:
    return base64.b64encode(jpeg).decode('ascii')
