#!/usr/bin/env python3
"""«Рисунок не как на фото» — только НАБЛЮДЕНИЕ: число в паспорт (`chisla.risunok`), статус шага цвета не меняет, браком не является (T-20261213-k3-brak, совет 13 вопрос В).

1. Кадр модели без света и фото уже в одних координатах (их готовит шаг цвета). Силуэты совпали хуже `color_fidelity.iou_min` → «не проверено».
2. Крупные клетки по рамке силуэта; клетка считается, только если большая её часть внутри ОБЕИХ масок.
3. Сравниваются признаки рисунка, а не пиксели. `rasklad` — клетка относительно всего предмета: общий сдвиг цвета и света вычитается (средний цвет — дело шага цвета).

Замер 13.12 на 46 товарах к3: различает только `rasklad` (выше 10 — один настоящий случай, печать другого цвета), остальные числа записываются для накопления."""
from __future__ import annotations

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULTS = {
    'kletok': 5,            # клеток по стороне рамки силуэта (совет: 4×4 – 6×6)
    'zapolnenie': 0.6,      # клетка считается, если внутри обеих масок не меньше этой доли её площади
    'min_kletok': 6,        # меньше сравнимых клеток — «не проверено»
    'edge_px': 4,           # отступ от кромки силуэта
    'sigma': 1.5,           # сглаживание перед признаками: крап и шум краски не считаются рисунком
    'vtoroj_de': 12.0,      # точка дальше этого от медианы клетки — «второй цвет»
    'l_ves': 0.5,           # вес светлоты в расстоянии цвета: свет фото и кадра разный
}


def _sgladit(lab: np.ndarray, maska: np.ndarray, sigma: float) -> np.ndarray:
    """Размытие внутри маски (фон не подмешивается)."""
    from scipy import ndimage as ndi
    w = ndi.gaussian_filter(maska.astype(np.float64), sigma)
    return np.stack([ndi.gaussian_filter(np.where(maska, lab[..., i], 0.0), sigma) / np.maximum(w, 1e-6) for i in range(3)], -1)


def priznaki(rgb: np.ndarray, maska: np.ndarray, kletki: list, P: dict) -> list:
    """По клеткам `kletki` [(срез y, срез x)] → признаки рисунка одной картинки; точки — только из `maska`."""
    import color_fidelity as CF
    lab = _sgladit(CF.rgb_to_lab(rgb.reshape(-1, 3)).reshape(rgb.shape).astype(np.float64), maska, P['sigma'])
    gy, gx = np.gradient(lab[..., 0])
    grad = np.hypot(gx, gy)
    obshchee = np.median(lab[maska], axis=0)
    ves = np.array([P['l_ves'], 1.0, 1.0])
    out = []
    for ys, xs in kletki:
        m = maska[ys, xs]
        v = lab[ys, xs][m]
        med = np.median(v, axis=0)
        out.append({'kontrast': float(np.percentile(v[:, 0], 90) - np.percentile(v[:, 0], 10)),
                    'perepady': float(grad[ys, xs][m].mean()),
                    'vtoroj': float((np.sqrt((((v - med) * ves) ** 2).sum(-1)) > P['vtoroj_de']).mean()),
                    'rasklad': (med - obshchee) * ves})
    return out


def kletki_siluyeta(obshchaya: np.ndarray, ramka: np.ndarray, P: dict) -> list:
    """Клетки по рамке `ramka` (силуэт модели), в которых `obshchaya` (обе маски) занимает не меньше `zapolnenie`."""
    ys, xs = np.where(ramka)
    if len(ys) == 0:
        return []
    n = int(P['kletok'])
    gy = np.linspace(ys.min(), ys.max() + 1, n + 1).round().astype(int)
    gx = np.linspace(xs.min(), xs.max() + 1, n + 1).round().astype(int)
    out = []
    for i in range(n):
        for j in range(n):
            s = (slice(gy[i], gy[i + 1]), slice(gx[j], gx[j + 1]))
            c = obshchaya[s]
            if c.size and c.sum() >= max(20, P['zapolnenie'] * c.size):
                out.append(s)
    return out


def sravnit(foto_rgb: np.ndarray, foto_maska: np.ndarray, model_rgb: np.ndarray, model_maska: np.ndarray, P: dict | None = None) -> dict | None:
    """Картинки УЖЕ в одних координатах (тот же ракурс). → числа расхождения рисунка по клеткам или None, когда сравнимых клеток мало."""
    from scipy import ndimage as ndi
    P = {**DEFAULTS, **(P or {})}
    obshchaya = ndi.binary_erosion(foto_maska & model_maska, iterations=int(P['edge_px']))
    kl = kletki_siluyeta(obshchaya, model_maska, P)
    if len(kl) < P['min_kletok']:
        return None
    a, b = priznaki(foto_rgb, obshchaya, kl, P), priznaki(model_rgb, obshchaya, kl, P)
    raz = {k: np.array([abs(x[k] - y[k]) for x, y in zip(a, b)]) for k in ('kontrast', 'perepady', 'vtoroj')}
    rasklad = np.array([float(np.sqrt(((x['rasklad'] - y['rasklad']) ** 2).sum())) for x, y in zip(a, b)])
    ra, rb = np.stack([x['rasklad'] for x in a]), np.stack([y['rasklad'] for y in b])
    razmah = float(np.sqrt((ra ** 2).sum(-1)).mean())
    return {'kletok': len(kl),
            'rasklad': round(float(rasklad.mean()), 1),
            'rasklad_foto': round(razmah, 1),
            'shodstvo': round(float((ra * rb).sum() / max(np.sqrt((ra ** 2).sum() * (rb ** 2).sum()), 1e-9)), 2),
            'kontrast': round(float(raz['kontrast'].mean()), 1),
            'perepady': round(float(raz['perepady'].mean()), 2),
            'vtoroj': round(float(raz['vtoroj'].mean()), 3)}


def nablyudenie(foto_rgb: np.ndarray, foto_maska: np.ndarray, model_rgb: np.ndarray, model_maska: np.ndarray, P: dict | None = None) -> dict:
    """Число для паспорта. → {iou, rasklad, …} или {iou?, ne_provereno: причина}. Не падает: сбой наблюдения не должен менять исход шага цвета."""
    try:
        import color_fidelity as CF
        porog = CF.rules()['iou_min']
        sovpalo = float(CF.iou(foto_maska, model_maska))
        out = {'iou': round(sovpalo, 3)}
        if sovpalo < porog:
            return {**out, 'ne_provereno': f'силуэты фото и модели совпали хуже {porog}'}
        chisla = sravnit(foto_rgb, foto_maska, model_rgb, model_maska, P)
        return {**out, **chisla} if chisla else {**out, 'ne_provereno': 'мало сравнимых клеток'}
    except Exception as e:  # noqa: BLE001 — наблюдение не ворота
        return {'ne_provereno': f'сбой: {type(e).__name__}: {str(e)[:120]}'}
