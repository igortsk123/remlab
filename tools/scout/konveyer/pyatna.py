"""ПЯТНА И КРАП на крашеной модели — ворота шага «cvet» (канва, шаг 5; З16 плана konveyer-75-vse-01). Один модуль на все конвейеры.

Пятно = маленький связный остров граней РЕЗКО другого цвета, чем ближайшие грани вокруг, а те между собой ровные. Модель не правится и не выбрасывается:
по умолчанию в числа шага пишутся только счётчики; статус «брак: пятна …» ставится лишь при `brak: true` в порогах
(включать после сверки глазом по листу на ≥3 типах: в к1/к3/к4 отказ шага cvet запускает ПЛАТНУЮ перегенерацию текстуры). Модель идёт дальше. Узорная ткань и дерево не считаются (соседи неровные), стык двух частей — тоже.
Пороги — `tools/scout/rules/konveyer-pyatna.json`.
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
PRAVILA = os.path.join(SCOUT, 'rules', 'konveyer-pyatna.json')


def pravila() -> dict:
    with open(PRAVILA, encoding='utf-8') as f:
        return json.load(f)


def _smezhnye(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    """Пары граней с общим ребром (вершины склеены по положению: швы развёртки не должны резать остров)."""
    lo, hi = V.min(0), V.max(0)
    q = np.round((V - lo) / max(float((hi - lo).max()), 1e-9) * 1e5).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    W = inv.reshape(-1)[F]
    e = np.sort(np.concatenate([W[:, [0, 1]], W[:, [1, 2]], W[:, [2, 0]]]), axis=1)
    fid = np.tile(np.arange(len(F)), 3)
    kod = e[:, 0] * (int(W.max()) + 1) + e[:, 1]
    por = np.argsort(kod, kind='stable')
    kod, fid = kod[por], fid[por]
    odno = kod[1:] == kod[:-1]
    return np.stack([fid[:-1][odno], fid[1:][odno]], axis=1)


def naiti(V: np.ndarray, F: np.ndarray, lab: np.ndarray, P: dict | None = None) -> list:
    """Список пятен: {'grani': номера, 'de': насколько чужой цвет, 'dolya': доля площади, 'centr': xyz}. `lab` — цвет каждой грани (CIELAB)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    P = P or pravila()
    n = len(F)
    if n < 4 * P['sosedey']:
        return []
    T = V[F]
    centr = T.mean(1)
    pl = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
    vsya = max(float(pl.sum()), 1e-12)
    par = _smezhnye(V, F)
    par = par[np.linalg.norm(lab[par[:, 0]] - lab[par[:, 1]], axis=1) < P['de_sklejka']]
    g = coo_matrix((np.ones(len(par)), (par[:, 0], par[:, 1])), shape=(n, n))
    _, komp = connected_components(g, directed=False)
    razmer = np.bincount(komp)
    ploshchad = np.bincount(komp, weights=pl)
    melkie = np.nonzero((razmer <= P['grani_max']) & (ploshchad <= P['dolya_max'] * vsya))[0]
    if not len(melkie):
        return []
    por = np.argsort(komp, kind='stable')
    nachalo = np.concatenate([[0], np.cumsum(razmer)])
    derevo = cKDTree(centr)
    res = []
    for k in melkie:
        g_ = por[nachalo[k]:nachalo[k + 1]]
        c = centr[g_].mean(0)
        _, idx = derevo.query(c, k=min(n, len(g_) + 3 * P['sosedey']))
        sos = idx[komp[idx] != k]
        sos = sos[razmer[komp[sos]] > P['grani_max']][:P['sosedey']]      # окружение — не такие же крошки, а настоящая поверхность
        if len(sos) < P['sosedey']:
            continue
        D = centr[sos] - c                                                 # пятно — ВНУТРИ поверхности: соседи со всех сторон; наконечник ножки и кромка профиля — с одной
        U = D / np.maximum(np.linalg.norm(D, axis=1), 1e-12)[:, None]
        if float(np.linalg.norm(U.mean(0))) > P['odnobokost_max']:
            continue
        fon = np.median(lab[sos], axis=0)
        if float(np.percentile(np.linalg.norm(lab[sos] - fon, axis=1), 90)) > P['rovnost_max']:
            continue
        de = float(np.linalg.norm(np.median(lab[g_], axis=0) - fon))
        if de >= P['de_pyatna']:
            res.append({'grani': g_, 'de': round(de, 1), 'dolya': float(ploshchad[k] / vsya), 'centr': [round(float(x), 4) for x in c]})
    return res


def bez_linij(pyatna: list, diagonal: float, P: dict | None = None) -> list:
    """Убрать то, что лежит ЛИНИЕЙ: щель ящика, кромка профиля, шов — это не крап. Пятно «на линии», если через него и соседнее пятно проходит прямая,
    у которой сидит не меньше liniya_shtuk соседей и не меньше liniya_dolya всех соседей в радиусе (на стыке двух щелей каждая рука — около половины)."""
    from scipy.spatial import cKDTree
    P = P or pravila()
    if len(pyatna) <= P['liniya_shtuk']:
        return pyatna
    C = np.array([p['centr'] for p in pyatna], float)
    derevo = cKDTree(C)
    rad, tol = P['liniya_radius'] * diagonal, P['liniya_tolshchina'] * diagonal
    napravlenie = {}                                                     # номер пятна на линии → направление линии
    sosedi = []
    for i in range(len(pyatna)):
        _, idx = derevo.query(C[i], k=min(len(C), 61), distance_upper_bound=rad)
        J = [j for j in np.atleast_1d(idx) if j < len(C) and j != i]
        sosedi.append(J)
        if len(J) < P['liniya_shtuk']:
            continue
        D = C[J] - C[i]
        L = np.linalg.norm(D, axis=1)
        U = D[L > tol] / L[L > tol][:, None]
        if len(U):
            po_linii = [int((np.linalg.norm(np.cross(D, u), axis=1) < tol).sum()) for u in U]
            k = int(np.argmax(po_linii))
            if po_linii[k] >= P['liniya_shtuk'] and po_linii[k] >= P['liniya_dolya'] * len(J):
                napravlenie[i] = U[k]
    ochered = list(napravlenie)                                          # концы линии: соседей мало, но лежат на той же прямой
    while ochered:
        i = ochered.pop()
        for j in sosedi[i]:
            if j not in napravlenie and np.linalg.norm(np.cross(C[j] - C[i], napravlenie[i])) < tol:
                napravlenie[j] = napravlenie[i]
                ochered.append(j)
    return [p for i, p in enumerate(pyatna) if i not in napravlenie]


def krap(V: np.ndarray, F: np.ndarray, lab: np.ndarray, P: dict | None = None) -> list:
    """Пятна без линий — то, что и считается крапом."""
    return bez_linij(naiti(V, F, lab, P), float(np.linalg.norm(V.max(0) - V.min(0))), P)


def itog(pyatna: list, P: dict | None = None) -> tuple[bool, str, dict]:
    """(брак?, причина, числа для паспорта)."""
    P = P or pravila()
    sht, dolya = len(pyatna), sum(p['dolya'] for p in pyatna)
    chisla = {'пятен': sht, 'пятна_доля_площади': round(dolya, 5), 'пятна_ΔE_медиана': round(float(np.median([p['de'] for p in pyatna])), 1) if pyatna else 0.0}
    brak = (sht >= P['brak_shtuk'] and dolya >= P['brak_min_dolya']) or dolya >= P['brak_dolya']   # горсть точек меньше brak_min_dolya глазом не видна
    return brak, (f'брак: пятна — {sht} шт., {dolya * 100:.2f} % площади' if brak else ''), chisla


def cveta_grani(glb: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """GLB → вершины, грани, цвет каждой грани (Lab): среднее по трём точкам внутри грани — один случайный тексель не пятно."""
    for p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
        if p not in sys.path:
            sys.path.insert(0, p)
    import a1_tone as A
    import color_fidelity as CF
    j, binc = A.read_glb(glb)
    tex = CF.load_glb(glb)[3]
    prim = j['meshes'][0]['primitives'][0]
    V = A.accessor_array(j, binc, prim['attributes']['POSITION']).astype(np.float64)
    F = A.accessor_array(j, binc, prim['indices']).reshape(-1, 3).astype(np.int64)
    uv = A.accessor_array(j, binc, prim['attributes']['TEXCOORD_0']).astype(np.float64)[F]
    summa = np.zeros((len(F), 3), np.float32)
    for w in ((0.6, 0.2, 0.2), (0.2, 0.6, 0.2), (0.2, 0.2, 0.6)):
        summa += CF.rgb_to_lab(CF.face_colors(tex, np.tensordot(w, uv, axes=([0], [1])))).astype(np.float32)
    return V, F, summa / 3


def proverit_glb(glb: str, P: dict | None = None) -> tuple[bool, str, dict]:
    P = P or pravila()
    V, F, lab = cveta_grani(glb)
    brak, prichina, chisla = itog(krap(V, F, lab, P), P)
    return brak, prichina, {**chisla, 'граней': int(len(F))}


def vorota(rez):
    """Ворота шага cvet: пятна на отданной краске. `brak: false` — только числа (статус не меняется); `brak: true` — «брак: пятна …» поверх итога мерки цвета. Сбой проверки — не брак."""
    glb = (getattr(rez, 'vyhod', None) or {}).get('glb_cvet')
    if not glb:
        return rez
    try:
        P = pravila()
        brak, prichina, chisla = proverit_glb(glb, P)
    except Exception as e:  # noqa: BLE001
        rez.chisla = {**(rez.chisla or {}), 'пятна': f'не измерено: {type(e).__name__}: {str(e)[:120]}'}
        return rez
    rez.chisla = {**(rez.chisla or {}), **chisla}
    if brak and not P.get('brak', False):
        rez.chisla['пятна_сработали_бы'] = prichina
    elif brak:
        rez.status = 'ne_proshla'
        rez.prichina = f'{rez.prichina}; {prichina}' if rez.prichina else prichina
    return rez


if __name__ == '__main__':                                                 # разбор готовых моделей: python -m tools.scout.konveyer.pyatna a.glb b.glb …
    for put in sys.argv[1:]:
        try:
            print(json.dumps({'glb': put, **proverit_glb(put)[2]}, ensure_ascii=False), flush=True)
        except Exception as e:  # noqa: BLE001
            print(json.dumps({'glb': put, 'сбой': f'{type(e).__name__}: {str(e)[:120]}'}, ensure_ascii=False), flush=True)
