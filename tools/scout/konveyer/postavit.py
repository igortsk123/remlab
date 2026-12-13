"""Шаг «поставить» после формы (владелец TG 5453/5523/5525): модель стоит ровно на полу, передом к камере фото.

Pixal3D строит сетку в камере фото: верх наклонён к зрителю на угол съёмки. Это поза, а не брак формы.
1) низ — опорная грань выпуклой оболочки под серединой модели: поворот до горизонтали;
2) перёд и поворот в плане — `postanovka.postanovka` (план forma-postanovka-01, камера фото); здесь берётся только угол вокруг вертикали.
Брак — только если после поворота модель всё ещё наклонена; опорную грань найти нечем — «проверить глазом». Пороги — `rules/postavit.json`.
"""
from __future__ import annotations

import json
import math
import os
import tempfile

import numpy as np

from . import na_polu as NP

PRAVILA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'postavit.json')


def pravila(put: str = PRAVILA) -> dict:
    with open(put, encoding='utf-8') as f:
        return json.load(f)


def _k_vertikali(n: np.ndarray) -> np.ndarray:
    """Поворот, ставящий нормаль n строго вниз (кратчайший, без вращения вокруг вертикали сверх нужного)."""
    cel = np.array([0.0, -1.0, 0.0])
    os_, c = np.cross(n, cel), float(n @ cel)
    k = np.array([[0, -os_[2], os_[1]], [os_[2], 0, -os_[0]], [-os_[1], os_[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def k_polu(v: np.ndarray, R: dict) -> tuple[np.ndarray, float | None]:
    """→ (поворот до опорной грани внизу, наклон до поворота в градусах; None — опоры нет). Повторяет, пока после поворота опора не горизонтальна."""
    M, do = np.eye(3), None
    for krug in range(3):
        n = NP.opora(v @ M.T, R['opora_max_grad'])
        if n is None:
            break
        ugol = math.degrees(math.acos(min(1.0, -n[1])))
        if krug == 0:
            do = ugol
        elif ugol > R['dovodka_grad']:                                               # после поворота — только доводка: большой угол значит другую грань
            break
        if ugol < R['rovno_grad']:
            break
        M = _k_vertikali(n) @ M
    if M[1, 1] < 1 and math.degrees(math.acos(max(-1.0, M[1, 1]))) <= R['dovodka_grad']:
        from . import postanovka as PO
        if PO.nozhki_na_polu(v) and not PO.nozhki_na_polu(v @ M.T):     # доворот по грани из трёх ножек оторвал бы остальные (З22, комод 15473120)
            return np.eye(3), do
    return M, do


def yaw_iz(M: np.ndarray) -> float:
    """Угол вокруг вертикали из матрицы постановки (скос и наклон отброшены)."""
    u, _, vt = np.linalg.svd(M)
    r = u @ vt
    return math.atan2(r[0, 2] - r[2, 0], r[0, 0] + r[2, 2])


def vokrug_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def povorot_v_plane(v: np.ndarray, f: np.ndarray, rgba: str, kar: dict, modul) -> tuple[float, dict]:
    """Перёд к камере фото: постановка a1 на уже выровненной сетке. → (угол, сведения); не решено — 0 и причина."""
    import trimesh

    with tempfile.TemporaryDirectory(prefix='postavit-') as d:
        glb = os.path.join(d, 'rovno.glb')
        trimesh.Trimesh(vertices=v, faces=f, process=False).export(glb)
        o = modul.postanovka(glb, rgba, kar)
    pered = (o.get('shagi') or {}).get('pered') or {}
    if 'M' not in o:
        return 0.0, {'pered': None, 'pochemu': '; '.join(o.get('ne_provereno') or [])[:160]}
    return yaw_iz(o['M']), {'pered': pered.get('reshen') or 'foto', 'kamera_grad': pered.get('kamera_grad')}


def povorot(v: np.ndarray, f: np.ndarray | None = None, rgba: str | None = None, kar: dict | None = None, modul=None, R: dict | None = None) -> dict:
    """→ {povorot: матрица 3×3, naklon_do, naklon_posle, proverit, pered, pochemu}. naklon_* = None — опорной грани нет."""
    R = R or pravila()
    M, do = k_polu(v, R)
    out = {'pered': None}
    if do is not None and modul is not None and f is not None and rgba and kar and kar.get('card_cm'):
        ugol, svedeniya = povorot_v_plane(v @ M.T, f, rgba, kar, modul)
        M = vokrug_y(ugol) @ M
        out.update(svedeniya, yaw_grad=round(math.degrees(ugol), 1))
    posle = NP.ugol_opory(v @ M.T, R['opora_max_grad'])
    if posle is not None and posle > R['dovodka_grad']:                              # середина мимо той грани, на которую поставили: опору измерить нечем
        posle = None
    out.update(povorot=np.round(M, 6).tolist(), naklon_do=None if do is None else round(do, 1), naklon_posle=None if posle is None else round(posle, 1),
               proverit=do is not None and do > R['proverit_grad'])
    return out
