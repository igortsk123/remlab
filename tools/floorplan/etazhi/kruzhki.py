#!/usr/bin/env python3
"""Где рисовать кружок номера комнаты на листе Э2 (T-nomera-komnat, коммит 4; директор router 30.11: «кружок всегда ВНУТРИ своей комнаты»).

Точка подписи читателя (`nomera.json` → `pt`, сетка листа 0–1000) — на тексте подписи; кружок радиуса r (та же доля листа, что рисует страница,
`components/trial/KomnatyList.tsx`) должен стоять в ТОЙ ЖЕ комнате и не ближе r к стене. На Э2 плана Opus ещё нет, поэтому комната — по самому листу:
  стены  — тёмное (не фон) толще порога: открытие морфологией снимает тонкое — текст подписей, дуги дверей, контуры мебели, штриховку;
           «тёмное» — темнее порога фона: светлый лист — постоянный fon_porog; фото листа, цветной или серый фон (медиана листа близко к порогу
           или ниже) — порог от самого листа: Оцу, но не ближе fon_kontrast к фону (прод 30.11: сиреневое фото, медиана 165 — весь лист был «стеной»);
  сбой   — стен больше steny_max_dolya листа или у точки нет свободного места — кружка нет (None: страница ставит его в точку подписи), не [0, 0];
  место  — по порядку: над подписью (имя на листе остаётся видно) → сама точка → ближайшая к точке, где диск r не задевает стену;
           каждое — только если от точки подписи к нему видно, не пересекая стену (своя комната: в соседнюю через стену не уходим;
           дверной проём уже 2r диск не пропускает, а видимое через широкий проём дальше места в своей комнате);
  тесно  — в своей комнате диск не помещается нигде: самое удалённое от стен видимое место рядом с подписью (центр маленькой комнаты).
Пороги — `rules/nomera.json` → `kruzhok`. Чистая функция (картинка → точки), без сети и моделей, 0 долл.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'nomera.json'


def rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding='utf-8'))['kruzhok']


def radius_px(w: int, h: int, R: dict | None = None) -> float:
    """Радиус кружка в пикселях листа — как у страницы (`KomnatyList.tsx`: KRUZHOK_R_DOLYA, KRUZHOK_R_MIN_PX)."""
    R = R or rules()
    return max(float(R['r_min_px']), min(w, h) * float(R['r_dolya']))


def _vidno(walls, a, b) -> bool:
    """Отрезок a→b (пиксели уменьшенного листа) не проходит по стене."""
    import numpy as np
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) + 1
    xs = np.linspace(a[0], b[0], n + 1).round().astype(int)
    ys = np.linspace(a[1], b[1], n + 1).round().astype(int)
    return not walls[ys, xs].any()


def porog_fona(g, R: dict) -> int:
    """Порог «тёмного» для уменьшенного серого листа: светлый фон — fon_porog (как было); иначе min(Оцу, медиана − fon_kontrast)."""
    import cv2
    import numpy as np
    med = float(np.median(g))
    if med - float(R['fon_kontrast']) >= float(R['fon_porog']):
        return int(R['fon_porog'])
    otsu = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]
    return int(min(float(otsu), med - float(R['fon_kontrast'])))


def steny(img, R: dict | None = None):
    """Лист (BGR/серый массив или путь) → (маска стен на листе, уменьшенном до `masshtab_px`, масштаб s, порог фона); лист не прочитан —
    (None, None, None). Стена — темнее порога фона (`porog_fona`) и толще `stena_dolya` (тоньше — текст, дуги дверей, мебель — снято открытием).
    Одна маска на кружки (`mesta`) и зоны открытого пространства (`nomera.sverit`)."""
    import cv2
    import numpy as np
    R = R or rules()
    if isinstance(img, (str, Path)):
        img = cv2.imread(str(img), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return None, None, None
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    H0, W0 = gray.shape
    s = min(1.0, float(R['masshtab_px']) / max(W0, H0))               # считаем на уменьшенном листе: быстро, а точность — доли радиуса
    g = cv2.resize(gray, (max(1, round(W0 * s)), max(1, round(H0 * s))), interpolation=cv2.INTER_AREA) if s < 1 else gray
    porog = porog_fona(g, R)
    temn = (g < porog).astype(np.uint8)
    k = max(2, round(float(R['stena_dolya']) * min(W0, H0) * s))
    return cv2.morphologyEx(temn, cv2.MORPH_OPEN, np.ones((k, k), np.uint8)) > 0, s, porog


def stena_mezhdu(walls, a, b) -> bool:
    """Между точками a, b (сетка листа 0–1000) на листе есть стена (маска `steny`)."""
    H, W = walls.shape
    return not _vidno(walls, (min(max(a[0] / 1000 * W, 0), W - 1), min(max(a[1] / 1000 * H, 0), H - 1)),
                      (min(max(b[0] / 1000 * W, 0), W - 1), min(max(b[1] / 1000 * H, 0), H - 1)))


def mesta(img, pts: list, R: dict | None = None, log=None) -> list:
    """Лист (BGR/серый массив или путь) + точки подписей [[x, y]] в сетке 0–1000 → места кружков [[x, y]] в той же сетке (точка None → None;
    стены не выделились — все None, строка в `log`)."""
    import cv2
    import numpy as np
    R = R or rules()
    if isinstance(img, (str, Path)):
        img = cv2.imread(str(img), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return [None for _ in pts]
    H0, W0 = img.shape[:2]
    walls, s, porog = steny(img, R)
    H, W = walls.shape
    dolya = float(walls.mean())
    if dolya > float(R['steny_max_dolya']):                           # стены не выделились (фон не отделить) — кружков нет, не угадываем
        if log:
            log(f'кружки номеров: стены — {dolya:.0%} листа (порог фона {porog}) — кружки в точках подписей')
        return [None for _ in pts]
    walls[0, :] = walls[-1, :] = walls[:, 0] = walls[:, -1] = True     # край листа — тоже граница
    dist = cv2.distanceTransform((~walls).astype(np.uint8), cv2.DIST_L2, 5)
    r = radius_px(W0, H0, R) * s
    yy, xx = np.mgrid[0:H, 0:W]
    out = []
    for pt in pts:
        if not pt:
            out.append(None)
            continue
        p = (min(max(pt[0] / 1000 * W, 1), W - 2), min(max(pt[1] / 1000 * H, 1), H - 2))
        ip = (int(round(p[0])), int(round(p[1])))
        if walls[ip[1], ip[0]]:                                       # подпись легла на стену — от ближайшего свободного пикселя
            d2 = np.where(walls, np.inf, (xx - p[0]) ** 2 + (yy - p[1]) ** 2)
            if not np.isfinite(d2).any():                              # свободного пикселя нет — кружок в точке подписи, не в [0, 0]
                out.append(None)
                continue
            iy, ix = np.unravel_index(int(np.argmin(d2)), d2.shape)
            ip = (int(ix), int(iy))
        best = None
        for c in ((p[0], p[1] - float(R['nad_podpisyu']) * r), p):
            ic = (int(round(c[0])), int(round(c[1])))
            if 0 <= ic[0] < W and 0 <= ic[1] < H and dist[ic[1], ic[0]] >= r and _vidno(walls, ip, ic):
                best = ic
                break
        if best is None:
            lim = float(R['poisk_r']) * r
            d2 = (xx - p[0]) ** 2 + (yy - p[1]) ** 2
            for ok in (dist >= r, None):
                if ok is None:                                         # тесно: самое удалённое от стен видимое место рядом с подписью
                    cand = np.argwhere((d2 <= (2 * r) ** 2) & ~walls)
                    order = np.argsort(-dist[cand[:, 0], cand[:, 1]], kind='stable')
                else:
                    cand = np.argwhere(ok & (d2 <= lim * lim))
                    order = np.argsort(d2[cand[:, 0], cand[:, 1]], kind='stable')
                for q in order[:int(R['proverok_max'])]:
                    iy, ix = cand[q]
                    if _vidno(walls, ip, (int(ix), int(iy))):
                        best = (int(ix), int(iy))
                        break
                if best is not None:
                    break
        best = best or ip
        out.append([round(best[0] / W * 1000, 1), round(best[1] / H * 1000, 1)])
    return out
