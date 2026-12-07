"""Сторож наклона листа: после выпрямления длинные прямые листа не должны стоять кривее, чем до (T-20261207-04; владелец TG 3877 — «прямая должна остаться прямой»).

ЗАЧЕМ. `vypryamlenie.poisk_formy` подбирает наклон так, чтобы ПЛАН лёг на чернила; если в плане ошибки, он компенсирует их перекосом всего листа
(B3 kazan-14704918: грань стены на исходном −0,3°, на «выправленном» −3,5°). Здесь наклон проверяется по самому листу, без плана.

Мерка: длинные отрезки исходного листа в рамке плана, идущие по ОСНОВНОМУ направлению стен этого листа или поперёк него (± `storozh_naklona_osi_grad`; настоящие косые стены не в счёт); для каждого — отклонение от ближайшей оси
ДО и ПОСЛЕ переноса на выправленный лист (обратная гомография), веса — длины. Не принимаем, если среднее отклонение выросло больше чем на
`storozh_naklona_sred_grad` ИЛИ доля длины, ставшей кривее на `storozh_naklona_huzhe_grad` и более, выше `storozh_naklona_dolya`."""
from __future__ import annotations

import math

import cv2
import numpy as np


def otrezki(g: np.ndarray, Rv: dict) -> np.ndarray:
    """длинные прямые отрезки листа (n, 4): x0, y0, x1, y1."""
    najd = cv2.createLineSegmentDetector().detect(g)[0]
    if najd is None:
        return np.zeros((0, 4))
    S = np.asarray(najd, float).reshape(-1, 4)
    dlina = max(float(Rv['storozh_naklona_min_px']), float(Rv['storozh_naklona_min_dolya']) * math.hypot(*g.shape[:2]))
    return S[np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]) >= dlina]


def _naklon(p0: np.ndarray, p1: np.ndarray) -> np.ndarray:
    """отклонение отрезков от ближайшей оси кадра, градусы 0…45."""
    d = p1 - p0
    a = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
    return np.abs((a + 45.0) % 90.0 - 45.0)


def osnovnoe_napravlenie(ugly: np.ndarray, dliny: np.ndarray) -> float:
    """основное направление стен листа, градусы (по модулю 90): угол отрезка, вокруг которого (± 2°) собрано больше всего длины."""
    raznost = np.abs((ugly[:, None] - ugly[None, :] + 45.0) % 90.0 - 45.0)
    return float(ugly[int(np.argmax((raznost <= 2.0) @ dliny))])


def schet(S: np.ndarray, Hm, bb, Rv: dict) -> dict:
    """S — `otrezki(лист)`; Hm — гомография «выправленный лист → исходный»; bb = (x0, y0, x1, y1) рамка плана на выправленном листе. → числа мерки (отрезков 0 — мерить нечего)."""
    Hi = np.linalg.inv(np.asarray(Hm, float))

    def perenos(P):
        v = np.c_[P, np.ones(len(P))] @ Hi.T
        return v[:, :2] / v[:, 2:3]
    pusto = {'otrezkov': 0, 'sred_do': None, 'sred_posle': None, 'dolya_huzhe': None, 'napravlenie': None}
    if not len(S):
        return pusto
    a, b = S[:, :2], S[:, 2:]
    x0, y0, x1, y1 = (float(v) for v in bb)
    pole = float(Rv['storozh_naklona_pole_dolya']) * max(x1 - x0, y1 - y0)
    m = perenos((a + b) / 2.0)
    d0 = _naklon(a, b)
    v_ramke = (m[:, 0] >= x0 - pole) & (m[:, 0] <= x1 + pole) & (m[:, 1] >= y0 - pole) & (m[:, 1] <= y1 + pole)
    if not v_ramke.any():
        return pusto
    d = b - a
    ugly = (np.degrees(np.arctan2(d[:, 1], d[:, 0])) + 45.0) % 90.0 - 45.0
    osn = osnovnoe_napravlenie(ugly[v_ramke], np.hypot(*d[v_ramke].T))
    svoi = np.abs((ugly - osn + 45.0) % 90.0 - 45.0) <= float(Rv['storozh_naklona_osi_grad'])      # косые стены в счёт не идут
    berem = v_ramke & svoi
    if not berem.any():
        return pusto
    a, b, d0 = a[berem], b[berem], d0[berem]
    d1 = _naklon(perenos(a), perenos(b))
    L = np.hypot(*(b - a).T)
    huzhe = d1 - d0 >= float(Rv['storozh_naklona_huzhe_grad'])
    return {'otrezkov': int(len(L)), 'sred_do': round(float((d0 * L).sum() / L.sum()), 3), 'sred_posle': round(float((d1 * L).sum() / L.sum()), 3),
            'dolya_huzhe': round(float(L[huzhe].sum() / L.sum()), 3), 'napravlenie': round(osn, 2)}


def prichina(s: dict, Rv: dict) -> str | None:
    """None — наклон принимаем (в том числе когда мерить нечего: меньше `storozh_naklona_min_otrezkov` отрезков)."""
    if s['otrezkov'] < int(Rv['storozh_naklona_min_otrezkov']):
        return None
    if s['sred_posle'] - s['sred_do'] > float(Rv['storozh_naklona_sred_grad']) or s['dolya_huzhe'] > float(Rv['storozh_naklona_dolya']):
        return 'линии листа стали кривее: среднее отклонение от осей %.2f° → %.2f°, кривее стало %d %% длины' % (s['sred_do'], s['sred_posle'], round(100 * s['dolya_huzhe']))
    return None


def otsev(g: np.ndarray, kandidaty: list, bb, Rv: dict, homografiya) -> tuple[list, list]:
    """кандидаты поиска (словари с 'fun') → (прошедшие, отклонённые); каждому пишется 'naklon' (числа), отклонённому — 'naklon_prichina'. Подобие того же старта
    остаётся своим кандидатом: перекошенную гомографию сменяет поворот с масштабом, если он сам линий не портит. homografiya(fun) → 3×3."""
    S = otrezki(g, Rv)
    proshli, net = [], []
    for a in kandidaty:
        a['naklon'] = schet(S, homografiya(a['fun']), bb, Rv)
        why = prichina(a['naklon'], Rv)
        if why:
            a['naklon_prichina'] = why
            net.append(a)
        else:
            proshli.append(a)
    return proshli, net
