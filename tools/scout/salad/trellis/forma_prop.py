#!/usr/bin/env python3
"""Пропорции модели против карточки (общее правило, без ID): отношения глубина/длина и высота/длина модели против размеров карточки.

Раньше forma_check брал из карточки только высоту (dims_h_cm), и диван Брера, вышедший глубоким «корытом», получал ok.
Оси по стороне фото не привязаны: у модели длинная горизонталь = «длина», короткая = «глубина» (запас на поворот на 90°);
у карточки — как в mesh_c_dims.card_dims_flat (основной разбор + запасной по плоским полям «Длина/Ширина/Глубина/Высота»; длина = наибольшая горизонталь, глубина — «глубина габаритная» или меньшая из длины/ширины).
Мера — отклонение отношения: во сколько раз отношение модели отличается от отношения карточки (худшее из двух), порог — rules/forma-check.json § prop.
Нет размеров в карточке (нет высоты или меньше двух горизонтальных) — «не измерено», не ok.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))   # tools/scout
import mesh_c_dims as MD  # noqa: E402


def model_dims(V) -> tuple[float, float, float]:
    """Вершины (мир, Y вверх) -> (длинная горизонталь, короткая, высота)."""
    V = np.asarray(V, float)
    best = None
    for deg in np.arange(0.0, 90.0, 1.0):                # модель в мире стоит повёрнутой (20–40° от осей): рамка по осям мира раздувает глубину в 1,5–2 раза — берём рамку минимальной площади
        t = np.radians(deg)
        u = V[:, 0] * np.cos(t) + V[:, 2] * np.sin(t)
        w = -V[:, 0] * np.sin(t) + V[:, 2] * np.cos(t)
        eu, ew = float(np.ptp(u)), float(np.ptp(w))
        if best is None or eu * ew < best[0]:
            best = (eu * ew, eu, ew)
    return max(best[1], best[2]), min(best[1], best[2]), float(np.ptp(V[:, 1]))


def limit(role: str | None, R: dict) -> float:
    """Порог отклонения: общий `max_dev`; при желании — свой по типу в `max_dev_by_role` (сейчас пусто). Замер 11.12 на 67 формах (габарит — рамка минимальной площади):
    годные по глазу 1,0–1,53, глубокий диван Брера 1,75, остальное выше (Вест 2,6, Моррис 2,2, шкаф-купе 1,95) — порог 1,65 между ними."""
    r = (role or '').strip()
    parts = r.rsplit(' ', 1)
    base = parts[0] if len(parts) == 2 and parts[1].isdigit() else r
    return float(R.get('max_dev_by_role', {}).get(base, R['max_dev']))


def report(V, params: dict | None, R: dict, role: str | None = None) -> dict:
    cm, why = MD.card_dims_flat(params)
    if cm is None:
        return {'проверяли': False, 'не_проверено': why}
    a, b, h = model_dims(V)
    if min(a, b, h) <= 1e-9:
        return {'проверяли': False, 'не_проверено': 'габарит модели вырожден'}
    L, G, H = max(cm[0], cm[1]), min(cm[0], cm[1]), cm[2]   # Z167-n25: card_dims_flat отдаёт Ш,Г как в карточке (Г > Ш бывает); модель мерим a ≥ b — пару упорядочиваем
    mod = {'глубина': b / a, 'высота': h / a}
    crd = {'глубина': G / L, 'высота': H / L}
    dev = {k: max(mod[k] / crd[k], crd[k] / mod[k]) for k in mod}
    worst = max(dev, key=dev.get)
    lim = limit(role, R)
    rep = {'проверяли': True, 'модель_Г:Д_В:Д': [round(mod['глубина'], 3), round(mod['высота'], 3)], 'карточка_Г:Д_В:Д': [round(crd['глубина'], 3), round(crd['высота'], 3)],
           'отклонение_глубина': round(dev['глубина'], 2), 'отклонение_высота': round(dev['высота'], 2), 'худшая_ось': worst, 'отклонение': round(dev[worst], 2),
           'порог': lim, 'огрех': bool(dev[worst] > lim)}
    if rep['огрех']:
        rep['причина'] = (f'пропорции не сходятся с карточкой: {worst}/длина у модели {mod[worst]:.2f}, у карточки {crd[worst]:.2f} '
                          f'(в {dev[worst]:.2f} раза; порог {lim}) (forma_prop.py)')
    return rep
