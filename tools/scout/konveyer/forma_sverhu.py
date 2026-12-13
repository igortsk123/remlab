"""Корпус сверху — прямоугольник (комод Дигарс: передние углы срезаны, директор 13.12; T-20261213-peresmotr, бесплатно).

Берём силуэт сверху ВЕРХНЕЙ половины готовой модели (ножки не мешают), находим четыре его угла и сравниваем переднюю кромку с задней.
Мерка не зависит от поворота модели в плане и от ручек посередине фасада; скругление, одинаковое спереди и сзади, браком не считается.
ID товаров в коде нет.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

PIKS = 600           # пикселей на большую сторону силуэта
SEKTOR = 20.0        # доворот модели в плане, градусы


def siluet(V, F, verh: float = 0.5) -> np.ndarray | None:
    """Контур силуэта сверху (точки X, Z в единицах модели) из граней верхней части."""
    y = V[:, 1]
    T = F[V[F][:, :, 1].mean(1) > y.max() - verh * (y.max() - y.min())]
    if not len(T):
        return None
    P = V[:, [0, 2]]
    lo, hi = P[np.unique(T)].min(0), P[np.unique(T)].max(0)
    k = PIKS / max(float((hi - lo).max()), 1e-9)
    img = Image.new('L', (PIKS + 5, PIKS + 5), 0)
    d = ImageDraw.Draw(img)
    for t in ((P - lo) * k + 2)[T]:
        d.polygon([tuple(p) for p in t], fill=255, outline=255)
    yx = np.argwhere(np.asarray(ImageChops.subtract(img, img.filter(ImageFilter.MinFilter(3)))) > 0)
    return yx[:, ::-1].astype(float) / k


def kromki(V, F) -> dict | None:
    """V, F — поставленная модель (X ширина, Y вверх, Z вперёд). → {'pered': на сколько передняя кромка короче задней (доля), 'zad': наоборот} | None."""
    P = siluet(V, F)
    if P is None or len(P) < 20:
        return None
    best = None
    for grad in np.arange(-SEKTOR, SEKTOR + 1e-9, 0.5):
        a = np.radians(grad)
        Q = P @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        S = float(np.prod(Q.max(0) - Q.min(0)))
        if best is None or S < best[0]:
            best = (S, float(grad), Q)
    _, grad, Q = best
    lo, hi = Q.min(0), Q.max(0)
    N = (Q - (lo + hi) / 2) / np.maximum(hi - lo, 1e-9)      # в долях ширины и глубины; угол — самая дальняя точка по диагонали

    def ugol(sx, sz):
        return Q[int(np.argmax(sx * N[:, 0] + sz * N[:, 1]))]

    pered = float(np.linalg.norm(ugol(1, 1) - ugol(-1, 1)))
    zad = float(np.linalg.norm(ugol(1, -1) - ugol(-1, -1)))
    shir = max(pered, zad, 1e-9)
    return {'pered': round(1 - pered / shir, 4), 'zad': round(1 - zad / shir, 4), 'povorot_grad': grad}


def korpus(kar: dict, R: dict) -> bool:
    """Правило только для корпусной мебели с прямыми углами: тип — из rules, угловые и круглые не судим."""
    t = f'{kar.get("role") or ""} {kar.get("name") or ""}'.lower()
    return any(w in t for w in R.get('korpus_sverhu_tipy', [])) and not any(w in t for w in R.get('korpus_sverhu_krome', []))


def prigovor(s: dict | None, porog: float) -> str | None:
    """→ причина брака | None."""
    if s is None or max(s['pered'], s['zad']) <= porog:
        return None
    kto = 'передние' if s['pered'] >= s['zad'] else 'задние'
    return f'корпус сверху не прямоугольник: {kto} углы срезаны, кромка уже на {max(s["pered"], s["zad"]) * 100:.0f} %'
