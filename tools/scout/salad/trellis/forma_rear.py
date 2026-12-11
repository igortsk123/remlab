#!/usr/bin/env python3
"""forma_rear.py — «задняя стенка есть» у корпусной мебели (шкаф, комод, тумба, купе): сзади должна быть плоскость на всю высоту и ширину.

Брак (Орматек 576403, приёмка 11.12): стенки нет — сзади видна изнанка дверей и боковин, бок оторван. Хороший шкаф (Орматек 125847) сзади — сплошной плоский ящик.
Как работает.
1. Ось корпуса — из самой геометрии: преобладающий азимут нормалей почти вертикальных граней (среднее по углу ×4, площадью). Корпуса в мире повёрнуты (у 576403 и 125847 на 30–40°),
   подгонка камеры по силуэту у ящиков поворот почти не чувствует — по ней ось не берём. Пара «перед/зад» — та, чьих граней больше по площади; передом из пары считается
   направление, ближайшее к камере фото (выбор между двумя противоположными направлениями, а не между осями).
2. Модель поворачивается так, что перед смотрит в +z, и смотрится ОТ ЗАДНЕЙ СТОРОНЫ: z-буфер граней, закрашенных от дальних к ближним.
3. Стенка есть — почти весь силуэт лежит на одной глубине (ближайшая к задней камере плоскость, допуск `eps` от глубины предмета). Стенки нет — силуэт лежит глубже (внутри корпуса).
Метрика: `доля_стенки` = пиксели с глубиной ≤ ближайшая плоскость (2-й процентиль) + eps·глубина / силуэт с заполненными дырами. Правила — `rules/forma-check.json` → `rear`.
"""
from __future__ import annotations

import numpy as np


def _wrap(a: np.ndarray) -> np.ndarray:
    return (a + 180.0) % 360.0 - 180.0


def front_azimuth(V: np.ndarray, F: np.ndarray, cam_yaw: float, axis_ratio: float = 1.12) -> float:
    """азимут (градусы, atan2(x, z)) направления «перед» корпуса: ось — из нормалей граней, пара перед/зад — по короткой стороне основания (если она заметно короче:
    отношение сторон ≥ axis_ratio), иначе по площади граней; сторона — ближайшая к камере фото."""
    e1, e2 = V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]
    n = np.cross(e1, e2)
    A = np.linalg.norm(n, axis=1) / 2
    n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)
    w = A * (np.abs(n[:, 1]) < 0.3)                          # почти вертикальные грани
    a = np.degrees(np.arctan2(n[:, 0], n[:, 2]))
    th = np.degrees(np.angle(np.sum(w * np.exp(1j * np.radians(4 * a))))) / 4.0       # ориентация корпуса по модулю 90°
    ext = []                                                 # размер основания вдоль нормали каждой пары (чем меньше — тем «уже» корпус в эту сторону)
    for k in (0, 1):
        t = np.radians(th + 90.0 * k)
        d = V[:, 0] * np.sin(t) + V[:, 2] * np.cos(t)
        ext.append(float(np.ptp(d)))
    if max(ext) / max(min(ext), 1e-9) >= axis_ratio:         # корпус заметно уже в одну сторону: фронт — широкая грань, т.е. нормаль вдоль КОРОТКОЙ стороны основания (обувница 275262: по площади выходила боковина)
        best = th + 90.0 * int(np.argmin(ext))
    else:
        best, best_area = th, -1.0
        for k in (0, 1):                                     # основание почти квадратное — пара перед/зад та, у которой площадь граней больше
            c = th + 90.0 * k
            s = float(w[(np.abs(_wrap(a - c)) < 22.5) | (np.abs(_wrap(a - c - 180.0)) < 22.5)].sum())
            if s > best_area:
                best, best_area = c, s
    return float(best if abs(_wrap(np.array(best - cam_yaw))) <= 90.0 else _wrap(np.array(best + 180.0)))


def rear_share(V: np.ndarray, F: np.ndarray, yaw: float, R: dict) -> dict:
    """V (N,3), F (M,3) — мировые координаты; yaw — камера фото. Вид сзади: доля силуэта на ближайшей к задней камере плоскости."""
    import cv2
    from scipy import ndimage
    phi = np.radians(front_azimuth(V, F, yaw, float(R.get("axis_ratio", 1.12))))
    c, s = np.cos(phi), np.sin(phi)
    Vr = np.stack([V[:, 0] * c - V[:, 2] * s, V[:, 1], V[:, 0] * s + V[:, 2] * c], axis=1)      # перед корпуса → +z
    px = int(R.get('px', 320))
    t = Vr[:, 2]                                             # больше = ближе к фронту = дальше от задней камеры
    u, v = Vr[:, 0], Vr[:, 1]
    sc = (px - 8) / max(float(np.ptp(u)), float(np.ptp(v)), 1e-9)
    X = (u.max() - u) * sc + 4                               # вид сзади: горизонталь зеркалим
    Y = (v.max() - v) * sc + 4
    W, H = int(np.ceil(X.max())) + 8, int(np.ceil(Y.max())) + 8
    tf = t[F].mean(1)
    order = np.argsort(-tf)                                  # сперва ближние к фронту, поверх — ближние к задней камере
    pts = np.round(np.stack([X[F[order]], Y[F[order]]], axis=2) * 16).astype(np.int32)
    m = np.zeros((H, W), np.uint8)
    zb = np.full((H, W), np.nan, np.float32)
    for k in range(len(order)):
        cv2.fillConvexPoly(m, pts[k], 255, lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(zb, pts[k], float(tf[order[k]]), lineType=cv2.LINE_8, shift=4)
    m = m > 0
    if m.sum() < 200:
        return {'проверяли': False, 'не_проверено': 'вид сзади пуст — стенку не оценить'}
    sil = ndimage.binary_fill_holes(ndimage.binary_closing(m, iterations=2))
    z = zb[m]
    E = float(np.ptp(t))                                     # глубина ВСЕГО предмета по оси фронта (а не видимого сзади: у целой стенки видимая глубина ≈ 0)
    z0 = float(np.percentile(z, R.get('plane_pct', 2)))      # ближайшая к задней камере плоскость (наименьшее tf); 2-й процентиль — одиночные выступы не считаются
    eps = R.get('eps', 0.06)
    return {'проверяли': True, 'азимут_фронта': round(float(np.degrees(phi)), 1),
            'глубина_доля_высоты': round(E / max(float(np.ptp(v)), 1e-9), 3),
            'доля_стенки': round(float(((zb <= z0 + eps * E) & m).sum() / sil.sum()), 3),
            'пусто': round(float((sil & ~m).sum() / sil.sum()), 3),
            'глубже_четверти': round(float(((zb > z0 + 0.25 * E) & m).sum() / sil.sum()), 3)}


def defect(V: np.ndarray, F: np.ndarray, yaw: float, R: dict) -> dict:
    r = rear_share(V, F, yaw, R)
    if not r.get('проверяли'):
        r['огрех'] = False
        return r
    r['огрех'] = r['глубже_четверти'] >= R.get('deep_min', 0.30)         # порог выбран до замера по двум примерам (контроль 0,02 / брак 0,96), середина с запасом
    if r['огрех']:
        r['причина'] = (f'нет задней стенки: {r["глубже_четверти"]:.0%} силуэта сзади лежит глубже четверти глубины корпуса (порог {R.get("deep_min", 0.30):.0%}) — '
                        f'сзади видна изнанка дверей и боковин (forma_rear.py)')
    return r
