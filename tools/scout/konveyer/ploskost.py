"""Выровнять по самой большой горизонтальной плоскости (T-20261213-peresmotr, бесплатно).

Низ (mesh_rovno_razmer.bottom) берёт только нижние грани: у столика с наклоном 29° он «выше порога» и не выравнивает, у модели с неровным
низом — выравнивает не туда. Плоские горизонтальные части (столешница, диск опоры, крышка, полки) говорят о наклоне всей модели надёжнее: ищем направление,
вдоль которого лежит наибольшая площадь граней. Нет выраженной плоскости (диван, подушка) — не трогаем. ID товаров в коде нет.
"""
from __future__ import annotations

import numpy as np

DOPUSK = 4.0        # грань «в плоскости»: нормаль отклонена от направления не больше, градусы
SEKTOR = 40.0       # ищем направление не дальше этого от вертикали


def _napravleniya(shag: float) -> np.ndarray:
    g = np.radians(np.arange(-SEKTOR, SEKTOR + 1e-9, shag))
    ax, az = np.meshgrid(g, g)
    d = np.stack([np.tan(ax).ravel(), np.ones(ax.size), np.tan(az).ravel()], 1)
    return d / np.linalg.norm(d, axis=1, keepdims=True)


def ploskost(V, F) -> tuple[np.ndarray, float, float, float]:
    """→ (направление «вверх» главной плоскости, наклон от Y в градусах, доля площади в нём, доля площади при нынешней вертикали)."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    s = np.linalg.norm(n, axis=1)
    vsego = s.sum()
    ok = s > 0
    n, s = n[ok] / s[ok, None], s[ok]
    blizko = np.abs(n[:, 1]) > np.cos(np.radians(SEKTOR + DOPUSK))
    n, s = n[blizko], s[blizko]
    Y = np.array([0.0, 1.0, 0.0])
    if not len(s):
        return Y, 0.0, 0.0, 0.0
    cos = np.cos(np.radians(DOPUSK))

    def dolya(d):
        return float(s[np.abs(n @ d) > cos].sum() / vsego)

    # гистограмма по направлениям: грубая сетка → уточнение средним взвешенным по попавшим граням
    kand = _napravleniya(2.5)
    if len(s) > 40000:
        i = np.random.default_rng(0).choice(len(s), 40000, p=s / s.sum())
        nn, ss = n[i], np.full(40000, s.sum() / 40000)
    else:
        nn, ss = n, s
    ochki = np.array([ss[np.abs(nn @ d) > cos].sum() for d in kand])
    d = kand[int(ochki.argmax())]
    for _ in range(4):
        m = np.abs(n @ d) > cos
        if not m.any():
            break
        v = (n[m] * np.sign(n[m] @ d)[:, None] * s[m, None]).sum(0)
        d = v / np.linalg.norm(v)
    return d, float(np.degrees(np.arccos(np.clip(d[1], -1, 1)))), dolya(d), dolya(Y)


def ostatok(V, F, R) -> tuple[np.ndarray, dict] | None:
    """Главная горизонтальная плоскость выражена (доля ≥ ploskost_dolya), наклонена (≥ ploskost_min_grad) и при нынешней вертикали в ней заметно
    меньше площади (в ploskost_vo_skolko раз) → (её «верх», отчёт) | None. Один признак и для выравнивания, и для проверки «годен»."""
    d, grad, dolya, dolya_y = ploskost(V, F)
    if grad < R['ploskost_min_grad'] or dolya < R['ploskost_dolya'] or dolya < R['ploskost_vo_skolko'] * dolya_y:
        return None
    return d, {'naklon_grad': round(grad, 1), 'dolya': round(dolya, 3), 'dolya_do': round(dolya_y, 3)}


def popravka(V, F, M, R, rot_to_down) -> tuple[np.ndarray, dict] | None:
    """Поворот постановки M довыровнять по главной плоскости (`ostatok`). → (новый M, отчёт) | None."""
    o = ostatok(V @ M.T, F, R)
    return None if o is None else (rot_to_down(-o[0]) @ M, o[1])
