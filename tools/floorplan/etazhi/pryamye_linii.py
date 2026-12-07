"""Прямая остаётся прямой (T-20261207-04; владелец TG 3875, 3877: «если клод нарисовал прямую линию, она такой должна остаться после наложения»).

Сравнивает стены плана ДО шага и ПОСЛЕ него (см плана, один порядок стен) и называет порчу:
  'povorot' — стена повернулась: концы разошлись поперёк неё больше порога (общий поворот всего плана не в счёт; выравнивание почти ровной стены по оси плана — не порча);
  'izlom'   — цепочка исходно соосных кусков (одна прямая, разбитая на стены) перестала быть прямой: излом или ступенька;
  'styk'    — конец стены, примыкавший к середине другой, от неё отошёл.
Пороги — `pl_pryamo_*` в rules/plastilin.json; `pl_pryamo_px` — в точках листа (так порчу видно на кадре наложения).

    narusheniya(do, posle, s, R) → [{'tip', 'nomera': [номера стен], 'px'}]       do/posle — [(a, b)] см; s — точек листа на см
    schet(plan_do, plan_posle, s, R) → {'krivyh', 'steny': [[уровень, id]], 'narusheniya', 'bez_pary'}   — стены сопоставляются по id
"""
from __future__ import annotations

import math

import numpy as np

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}


def _ugol(a, b):
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def _raznost(x, y, period=180.0):
    """x − y по кругу с периодом period, в (−period/2, period/2]."""
    return (x - y + period / 2.0) % period - period / 2.0


def _dlina(w):
    return float(np.hypot(*(w[1] - w[0])))


def _ot_otrezka(p, w):
    """→ (расстояние точки до прямой стены, доля вдоль стены)."""
    u = w[1] - w[0]
    L2 = float(u @ u) or 1.0
    t = float((p - w[0]) @ u) / L2
    return float(np.hypot(*(p - (w[0] + u * t)))), t


def shirina(P):
    """наименьшая ширина полосы, накрывающей точки: 0 — все на одной прямой; ступенька и излом дают свою высоту."""
    P = np.asarray(P, float)
    best = None
    for i in range(len(P)):
        for j in range(i + 1, len(P)):
            d = P[j] - P[i]
            h = float(np.hypot(*d))
            if h < 1e-6:
                continue
            v = P @ np.array([-d[1] / h, d[0] / h])
            r = float(v.max() - v.min())
            if best is None or r < best:
                best = r
    return best or 0.0


def cepochki(W, R):
    """цепочки исходно соосных кусков [[номера]]: угол ≤ pl_pryamo_ugol_grad, боковой разнос ≤ pl_pryamo_bok_cm, концы не дальше pl_pryamo_razryv_cm."""
    par = list(range(len(W)))

    def koren(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(W)):
        for j in range(i + 1, len(W)):
            A, B = W[i], W[j]
            if min(_dlina(A), _dlina(B)) < 1e-6 or abs(_raznost(_ugol(*A), _ugol(*B))) > float(R['pl_pryamo_ugol_grad']):
                continue
            dl, kor = (A, B) if _dlina(A) >= _dlina(B) else (B, A)
            if max(_ot_otrezka(p, dl)[0] for p in kor) > float(R['pl_pryamo_bok_cm']):
                continue
            if min(float(np.hypot(*(p - q))) for p in A for q in B) > float(R['pl_pryamo_razryv_cm']):
                continue
            par[koren(i)] = koren(j)
    gr = {}
    for i in range(len(W)):
        gr.setdefault(koren(i), []).append(i)
    return [v for v in gr.values() if len(v) > 1]


def _mediana(v):
    """медиана [(значение, вес)]."""
    v = sorted(v)
    pol, acc = sum(w for _, w in v) / 2.0, 0.0
    for d, w in v:
        acc += w
        if acc >= pol:
            return d
    return 0.0


def os_plana(W):
    """главный угол стен плана, град по модулю 90: взвешенная по длине медиана (среднее тянули бы сами кривые и косые стены)."""
    z = sum(_dlina(w) * complex(math.cos(math.radians(4 * _ugol(*w))), math.sin(math.radians(4 * _ugol(*w)))) for w in W)
    sred = math.degrees(math.atan2(z.imag, z.real)) / 4.0 if abs(z) > 1e-9 else 0.0
    return sred + _mediana([(_raznost(_ugol(*w), sred, 90.0), _dlina(w)) for w in W])


def obshchij_povorot(do, posle):
    """поворот плана целиком, град: медиана поворотов стен, взвешенная по длине."""
    return _mediana([(_raznost(_ugol(*b), _ugol(*a)), _dlina(a)) for a, b in zip(do, posle) if _dlina(a) > 1e-6 and _dlina(b) > 1e-6])


def narusheniya(do, posle, s, R):
    do = [(np.asarray(a, float), np.asarray(b, float)) for a, b in do]
    posle = [(np.asarray(a, float), np.asarray(b, float)) for a, b in posle]
    N = float(R['pl_pryamo_px'])
    out = []
    obshch = obshchij_povorot(do, posle)
    os0 = os_plana(do)
    for i, (a, b) in enumerate(zip(do, posle)):
        if _dlina(a) < 1e-6 or _dlina(b) < 1e-6:
            continue
        px = abs(math.sin(math.radians(_raznost(_ugol(*b), _ugol(*a)) - obshch))) * _dlina(b) * s
        if px <= N:
            continue
        bylo, stalo = abs(_raznost(_ugol(*a), os0, 90.0)), abs(_raznost(_ugol(*b), os0 + obshch, 90.0))
        if stalo <= float(R['pl_pryamo_os_grad']) and stalo < bylo <= float(R['pl_pryamo_vyravnivanie_grad']):
            continue
        out.append({'tip': 'povorot', 'nomera': [i], 'px': round(px, 1)})
    for m in cepochki(do, R):
        bylo = shirina([p for i in m for p in do[i]]) * s
        stalo = shirina([p for i in m for p in posle[i]]) * s
        if stalo > bylo + N:
            out.append({'tip': 'izlom', 'nomera': list(m), 'px': round(stalo, 1)})
    styk = float(R['pl_pryamo_styk_cm'])
    for i, a in enumerate(do):
        for e in (0, 1):
            for j, w in enumerate(do):
                if j == i or _dlina(w) < 1e-6:
                    continue
                d0, t = _ot_otrezka(a[e], w)
                if d0 > styk or not (styk / _dlina(w) < t < 1.0 - styk / _dlina(w)):          # у концов — это общий угол, не примыкание к середине
                    continue
                d1, t1 = _ot_otrezka(posle[i][e], posle[j])
                if t1 < 0.0 or t1 > 1.0:
                    d1 = min(float(np.hypot(*(posle[i][e] - q))) for q in posle[j])
                if (d1 - d0) * s > N:
                    out.append({'tip': 'styk', 'nomera': [i, j], 'px': round((d1 - d0) * s, 1), 'koncy': [e, None]})
    # общий угол (концы двух стен ближе styk): разошёлся — стык порван (T-20261207-04 (г), совет 273)
    for i, a in enumerate(do):
        for j in range(i + 1, len(do)):
            for e in (0, 1):
                for f in (0, 1):
                    d0 = float(np.hypot(*(a[e] - do[j][f])))
                    if d0 > styk or _dlina(a) < 1e-6 or _dlina(do[j]) < 1e-6:
                        continue
                    d1 = float(np.hypot(*(posle[i][e] - posle[j][f])))
                    if (d1 - d0) * s > N:
                        out.append({'tip': 'ugol', 'nomera': [i, j], 'px': round((d1 - d0) * s, 1), 'koncy': [e, f]})
    return out


def _steny(lv, k):
    return {w.get('id'): (np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k) for w in lv.get('walls') or []}


def schet(plan_do, plan_posle, s, R):
    """счётчик «стен, ставших кривыми» по всему плану; стены без пары по id (добавлены или разрезаны позже) не судятся и считаются отдельно."""
    k0, k1 = UNIT.get(plan_do.get('units', 'cm'), 1.0), UNIT.get(plan_posle.get('units', 'cm'), 1.0)
    steny, vse, bez_pary = set(), [], 0
    for li, (lv0, lv1) in enumerate(zip(plan_do.get('levels') or [], plan_posle.get('levels') or [])):
        A, B = _steny(lv0, k0), _steny(lv1, k1)
        ids = [i for i in A if i in B]
        bez_pary += len(set(A) ^ set(B))
        for v in narusheniya([A[i] for i in ids], [B[i] for i in ids], s, R):
            vid = [ids[n] for n in v['nomera']]
            steny.update((li, x) for x in vid)
            vse.append({'tip': v['tip'], 'uroven': li, 'steny': vid, 'px': v['px']})
    return {'krivyh': len(steny), 'steny': sorted([list(x) for x in steny], key=str), 'narusheniya': vse, 'bez_pary': bez_pary}
