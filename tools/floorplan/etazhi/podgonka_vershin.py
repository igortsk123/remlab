"""Подгонка ОБЩИХ вершин вектора по полосам листа — вместо MLS-«пластилина» (T-20261202-14c; план try-podtyazhka-sten-01 § 16–17, § 21; совет советника № 1 § 4 и № 2 § 3–5, 7;
владелец TG 3574 «ускоряйся»).

  podgonka_vershin(plan, g, fit, R=None, Rp=None, bez=(), chasy=time.monotonic) → (план после — тот же объект, если ничего не сдвинуто или шаг откачен; журнал {'steny', 'svodka', 'metriki'})

Чистая функция: план, лист и привязку не меняет, на диск не пишет. Положение квартиры на листе — ЗАДАННОЕ (после поиска формы/подтяжки). Числа и выключатель — `rules/podgonka_vershin.json`.
Переменные — координаты узлов (Г/Т/X — одна точка на все стены), `scipy.optimize.least_squares`, soft_l1 только на мягких невязках. Порядок:
 1. Полосы стен (`plastilin.nayti_liniyu`, допуск 0,6 м, до 22°) — ОДИН раз с начального положения; в следующих кругах — только для неуверенных стен, на текущем положении.
 2. «Уверенная» стена ДО подгонки (§ 3): поддержка в разнесённых участках (оба крайних участка и вся стена), нет равной соседней полосы, цена мала. Её несущая прямая — полоса — держится ПАРАМЕТРИЗАЦИЕЙ,
    не весом внутри soft_l1: узел с двумя непараллельными уверенными линиями — в их пересечении (переменных нет), с одной — скользит вдоль неё (одна переменная), прочие — две, в границах.
 3. Мягкие невязки: поперечное расстояние K точек вдоль неуверенной стены до оси её полосы (соответствие стена→полоса закреплено внутри решения, пересматривается между решениями),
    параллель/перпендикуляр там, где были у вектора (кроме стен с подтверждённым новым направлением), удержание узлов и длин. Якобиан — разреженный (`jac_sparsity`).
 4. После решения — переоценка на растре (§ 3 п. 4): ухудшилась уверенная или уже хорошая стена, новое пересечение, схлопнутая стена, контур комнаты — виновные стены: их ГРУППА общих вершин
    (оба узла каждой) возвращается на прежнее место и решение повторяется; не вышло — откат шага.
    `pv_otkat_pryamoj` (T-20261203-14i): сперва виновная стена не прибивается узлами, а держит прежнюю ПРЯМУЮ (узлы скользят по ней, Т-стыки тоже) и всё решается заново.
    `pv_bez_perekosa`: прямая стена вектора, повернувшаяся против общего поворота, выпрямляется — место прямой задают её ровные отрезки с линией листа; остальные узлы идут за соседями.
    `pv_dver_bez_naklona`: у стены с дверью наклонную линию (полотно, дуга) за стену не берём.
 5. Статусы (§ 4) «подтверждена / восстановлена по связям / неподтверждена» и метрики (§ 5: c_i, медиана и P90 поперечной ошибки в px и долях толщины, покрытие по комнатам, деформация) — в журнале."""
from __future__ import annotations

import collections
import copy
import heapq
import json
import math
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'podgonka_vershin.json'


def load_rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def vklyucheno(R: dict) -> bool:
    return R.get('vkl_podgonka') is True


def _pl():
    import plastilin
    return plastilin


class SrokIstek(Exception):
    """срок шага `pv_srok_s` вышел."""


def _affine(topx):
    """план (см) → px листа: px = J @ P + c (поворот, зеркало, масштаб, сдвиг — всё аффинное)."""
    q = np.asarray(topx([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]), float)
    return np.stack([q[1] - q[0], q[2] - q[0]], 1), q[0]


def _seg_cross(a, b, c, d, marg=1e-9):
    """собственное пересечение отрезков ab и cd: общие концы и касания не считаем; конец, зашедший за чужую стену меньше чем на marg (см), — касание (Т-стык без общего узла)."""
    def o(p, q, r):
        return ((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])) / max(float(np.hypot(q[0] - p[0], q[1] - p[1])), 1e-9)
    d1, d2, d3, d4 = o(a, b, c), o(a, b, d), o(c, d, a), o(c, d, b)
    return (d1 * d2 < 0) and (d3 * d4 < 0) and min(abs(d1), abs(d2), abs(d3), abs(d4)) > marg


def _poly_area(P):
    P = np.asarray(P, float)
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _poly_simple(P):
    n = len(P)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _seg_cross(P[i], P[(i + 1) % n], P[j], P[(j + 1) % n]):
                return False
    return True


def _zhestkie(wcm, idx, ids, zapret):
    """{узел: положение} концов стен из zapret (двигал человек): эти узлы не двигает ни один шаг, соседи по узлу присоединяются к ним."""
    return {idx[(i, e)]: np.array(wcm[i][e], float) for i in range(len(ids)) if ids[i] in zapret for e in (0, 1)}


def _uzly(wcm, cl):
    """узлы: концы стен ближе cl (см) — один узел. → (центры [m,2], {(i, 0|1): индекс})."""
    cent, idx = [], {}
    for i, (a, b) in enumerate(wcm):
        for e, p in ((0, a), (1, b)):
            j = next((q for q, c in enumerate(cent) if float(np.hypot(*(c - p))) <= cl), None)
            if j is None:
                cent.append(np.asarray(p, float).copy())
                j = len(cent) - 1
            idx[(i, e)] = j
    return np.array(cent), idx


def _plan_s_uzlami(plan, li, idx, X, k):
    """копия плана, у которой концы стен уровня li — по узлам X (см → единицы плана)."""
    out = copy.deepcopy(plan)
    lv = out['levels'][li]
    for i, w in enumerate(lv.get('walls') or []):
        w['from'] = [float(v) / k for v in X[idx[(i, 0)]]]
        w['to'] = [float(v) / k for v in X[idx[(i, 1)]]]
    return out


def _warp(P, cent, X):
    """точки (см) через карту MLS «узлы до → узлы после» (та же, что применяется к комнатам и мебели)."""
    PL = _pl()
    rr = PL.load_rules()
    return PL._mls(np.asarray(P, float).reshape(-1, 2), cent, X, max(float(rr['pl_mls_eps_cm']), 1e-3), float(rr['pl_mls_alpha']))


def _poisk_pravila(R):
    PL = _pl()
    return dict(PL.load_rules(), vkl_plastilin=True, plast_tol_m=float(R['pv_tol_m']), plast_tolshchina_dop=float(R['pv_tolshchina_dop']), pl_ugol_grad=float(R['pv_ugol_grad']),
                pl_ugol_px=0.0, pl_dolya_min=float(R['pv_dolya_min']), pl_cena_max_px=float(R['pv_cena_max_px']), pl_vtoraya_px=float(R['pv_vtoraya_px']))


def _stena_na(plan_cur, li, fit, RS):
    """геометрия стен уровня li в px листа: ([_Stena], k, topx, s)."""
    PL = _pl()
    k, topx, s, geo = PL._geo(plan_cur, fit, RS)
    _li, walls, wcm, opens = next(x for x in geo if x[0] == li)
    return [PL._Stena(w, wcm[i], opens.get(i), topx, s, k, RS) for i, w in enumerate(walls)], k, topx, s


def _korotkaya(st, s, RP):
    """короткая стена (совет 147; п. 5 директора): короче pv_korotkaya_cm или pv_korotkaya_t толщин — своей полосе не верим (мало точек), стена идёт только вместе с соседями по узлу (общий сдвиг группы), без полосы — по связям."""
    if not float(RP.get('pv_korotkaya_cm') or 0.0):
        return False
    tcm = float(st.t_px) / max(float(s), 1e-9)
    return float(st.Lcm) < max(float(RP['pv_korotkaya_cm']), float(RP['pv_korotkaya_t']) * tcm)


def _otrostki(n, idx, wcm, tcm, lin0, uv, ids, zapret, RP):
    """отросток (п. 6 директора; рабочий 8: из 79 лишних отростков 23 «приняты за стену», ни один не убран): короткая стена со свободным концом (к ней в этом конце не примыкает ни узел другой стены, ни ось другой стены),
    у которой нет своей полосы, либо полоса нашлась только после сдвига — на её собственном месте чернил мало (доля < pv_otr_dolya0): скорее всего это чужая полоса соседней стены. → множество номеров;
    они — «на листе нет»: своего требования нет, узлы идут за соседями, стена сама ничего не тянет."""
    if not RP.get('pv_otrostok'):
        return set()
    deg = {}
    for (i, e), q in idx.items():
        deg[q] = deg.get(q, 0) + 1
    seg = [(np.asarray(w[0], float), np.asarray(w[1], float)) for w in wcm]

    def dist_seg(P, a, b):
        d = b - a
        L2 = float(d @ d)
        t = 0.0 if L2 < 1e-9 else max(0.0, min(1.0, float((P - a) @ d) / L2))
        return float(np.hypot(*(P - (a + d * t))))
    out = set()
    for i in range(n):
        if ids[i] in zapret or float(np.hypot(*(seg[i][1] - seg[i][0]))) > float(RP['pv_otr_dlina_cm']):          # уверенной она может быть и от чужой полосы — отросток снимает уверенность
            continue
        svobodnyj = False
        for e in (0, 1):
            if deg.get(idx[(i, e)], 0) > 1:
                continue
            P = seg[i][e]
            if all(dist_seg(P, seg[j][0], seg[j][1]) > 0.5 * tcm[j] + float(RP['pv_uzel_cm']) for j in range(n) if j != i):
                svobodnyj = True
        if not svobodnyj:
            continue
        e0 = lin0[i]
        r = (e0 or {}).get('r') or {}
        if e0 is None or not e0['ok'] or float(r.get('dolya0') or 0.0) < float(RP['pv_otr_dolya0']):
            out.add(i)
    return out


def _grebeny_put(dt, pa, pb, tpx, RP):
    """гребень листа от якоря до якоря (ответ 150 § 1): кратчайший путь по маске чернил (цена шага растёт с расстоянием до чернил) только в полосе ±pv_cep_polosa_t толщин от прямой pa–pb (px).
    → ломаная [k,2] px или None: чернил на пути меньше pv_cep_dolya (дверь, засвет, сгиб без линии) — гребня нет."""
    pa, pb = np.asarray(pa, float), np.asarray(pb, float)
    d = pb - pa
    L = float(np.hypot(*d))
    if L < 4.0:
        return None
    u = d / L
    nrm = np.array([-u[1], u[0]])
    rad = max(2.0, float(RP['pv_cep_polosa_t']) * float(tpx))
    x0, y0 = int(max(0, math.floor(min(pa[0], pb[0]) - rad - 2))), int(max(0, math.floor(min(pa[1], pb[1]) - rad - 2)))
    x1, y1 = int(min(dt.shape[1], math.ceil(max(pa[0], pb[0]) + rad + 3))), int(min(dt.shape[0], math.ceil(max(pa[1], pb[1]) + rad + 3)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    ys, xs = np.mgrid[y0:y1, x0:x1]
    rel = np.stack([xs - pa[0], ys - pa[1]], -1).astype(float)
    along = rel @ u
    across = rel @ nrm
    mask = (np.abs(across) <= rad) & (along >= -1.0) & (along <= L + 1.0)
    cost = 1.0 + float(RP['pv_cep_shtraf']) * np.minimum(dt[y0:y1, x0:x1], 20.0)

    def pix(P):
        j = int(round(P[0])) - x0
        i = int(round(P[1])) - y0
        return (min(max(i, 0), y1 - y0 - 1), min(max(j, 0), x1 - x0 - 1))
    src, dst = pix(pa), pix(pb)
    mask[src] = mask[dst] = True
    H, W = mask.shape
    dist = np.full((H, W), np.inf)
    prev = {}
    dist[src] = 0.0
    hp = [(0.0, src)]
    nb = [(-1, -1, 1.414), (-1, 0, 1.0), (-1, 1, 1.414), (0, -1, 1.0), (0, 1, 1.0), (1, -1, 1.414), (1, 0, 1.0), (1, 1, 1.414)]
    while hp:
        dd, (i, j) = heapq.heappop(hp)
        if dd > dist[i, j]:
            continue
        if (i, j) == dst:
            break
        for di, dj, w in nb:
            a, b = i + di, j + dj
            if 0 <= a < H and 0 <= b < W and mask[a, b]:
                nd = dd + w * cost[a, b]
                if nd < dist[a, b]:
                    dist[a, b] = nd
                    prev[(a, b)] = (i, j)
                    heapq.heappush(hp, (nd, (a, b)))
    if not np.isfinite(dist[dst]):
        return None
    path = [dst]
    while path[-1] != src:
        path.append(prev[path[-1]])
    path = np.array(path[::-1], float)[:, ::-1] + np.array([x0, y0], float)         # (x, y) px
    on = np.mean([float(dt[int(q[1]), int(q[0])]) <= 1.5 for q in path])
    if on < float(RP['pv_cep_dolya']):
        return None
    path[0], path[-1] = pa, pb
    return path


def _cepochki(X, idx, n, m, ids, uv, net, zapret, wcm, cent, dt, J, c, Jinv, plan, li, k, fit, kts, RS0, R, rooms0, rooms_idx, tcm, sv, lin0):
    """цепочка между якорями (ответ 150 § 1): до pv_cep_max стен без своего подтверждения между двумя уверенными стыками (концы уверенных стен); вершины — по гребню листа от якоря до якоря в тех же долях длины.
    Принимается, только если по судье на растре цепочка не хуже (сумма доли чернил не меньше + pv_cep_vyigr) и проверки геометрии (схлопнутость, пересечения, контур комнаты) чисты. → (X, {номер стены: 'grebeny'})."""
    if not R.get('pv_cepochka') or not uv:
        return X, {}
    nw = collections.defaultdict(list)
    for (i, e), q in idx.items():
        nw[q].append(i)
    anchors = {idx[(i, e)] for i in uv for e in (0, 1)}
    cand = {i for i in range(n) if i not in uv and ids[i] not in zapret and i not in net}
    chains, used = [], set()
    for a in sorted(anchors):
        for i0 in nw[a]:
            if i0 not in cand or i0 in used:
                continue
            path, nodes, cur, node, end = [i0], [a], i0, a, None
            while True:
                o = idx[(cur, 1)] if idx[(cur, 0)] == node else idx[(cur, 0)]
                nodes.append(o)
                if o in anchors:
                    end = o
                    break
                if len(path) >= int(R['pv_cep_max']):
                    break
                vin = X[o] - X[node]
                best, bc = None, float(R['pv_cep_cos'])
                for j in set(nw[o]):
                    if j == cur or j not in cand or j in path:
                        continue
                    far = idx[(j, 1)] if idx[(j, 0)] == o else idx[(j, 0)]
                    vo = X[far] - X[o]
                    cs = float(vin @ vo) / max(float(np.hypot(*vin)) * float(np.hypot(*vo)), 1e-9)
                    if cs >= bc:
                        best, bc = j, cs
                if best is None:
                    break
                path.append(best)
                node, cur = o, best
            if end is not None and end != a and len(path) >= 2:
                chains.append((nodes, path))
                used.update(path)
    out = {}
    for nodes, path in chains:
        pa = J @ X[nodes[0]] + c
        pb = J @ X[nodes[-1]] + c
        tpx = float(np.median([float(J[0, 0] ** 2 + J[1, 0] ** 2) ** 0.5 * tcm[i] for i in path]))
        if any(lin0[i] is not None and lin0[i].get('r', {}).get('vtoraya') is not None for i in path):          # (б) две равноправные полосы — узлы как были
            sv['cepochki_neodnoznachno'] = sv.get('cepochki_neodnoznachno', 0) + 1
            out.update({i: 'neodnoznachno' for i in path})
            continue
        gp = _grebeny_put(dt, pa, pb, tpx, R)
        if gp is None:
            sv['cepochki_net_grebnya'] = sv.get('cepochki_net_grebnya', 0) + 1
            continue
        seg = np.hypot(*np.diff(gp, axis=0).T)
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        ln = [float(np.hypot(*(X[nodes[q + 1]] - X[nodes[q]]))) for q in range(len(nodes) - 1)]
        tot = max(sum(ln), 1e-9)
        X2 = X.copy()
        acc = 0.0
        for q in range(1, len(nodes) - 1):
            acc += ln[q - 1]
            if any(ids[w_] in zapret for w_ in nw[nodes[q]]):
                continue
            t = acc / tot * float(cum[-1])
            px = np.array([np.interp(t, cum, gp[:, 0]), np.interp(t, cum, gp[:, 1])])
            if float(dt[min(max(int(round(px[1])), 0), dt.shape[0] - 1), min(max(int(round(px[0])), 0), dt.shape[1] - 1)]) > 1.5:      # (в) гребня у вершины нет (дверь, засвет): только поперёк, вдоль — как было
                u = (pb - pa) / max(float(np.hypot(*(pb - pa))), 1e-9)
                p0 = J @ X[nodes[q]] + c
                al = float((p0 - pa) @ u)
                j = int(np.argmin(np.abs((gp - pa) @ u - al)))
                cr = float((gp[j] - pa) @ np.array([-u[1], u[0]]))
                px = pa + al * u + cr * np.array([-u[1], u[0]])
            X2[nodes[q]] = Jinv @ (px - c)
        cul, _why = _proverki(wcm, X2, idx, n, rooms0, rooms_idx, cent, R, lambda P, X2=X2: _warp(P, cent, X2), tcm)
        if cul:
            sv['cepochki_otkaz'] = sv.get('cepochki_otkaz', 0) + 1
            continue
        o1 = _ocenka(dt, _stena_na(_plan_s_uzlami(plan, li, idx, X, k), li, fit, RS0)[0], kts, RS0)
        o2 = _ocenka(dt, _stena_na(_plan_s_uzlami(plan, li, idx, X2, k), li, fit, RS0)[0], kts, RS0)
        if any(o1[i] is not None and (o2[i] is None or o2[i][1] < o1[i][1] - float(R['pv_cep_zashch_dop'])) for i in uv if i not in path):          # (а) защищённые соседи после правки — откат
            sv['cepochki_zashchishchennaya_ushla'] = sv.get('cepochki_zashchishchennaya_ushla', 0) + 1
            out.update({i: 'neodnoznachno' for i in path})
            continue
        d1 = sum((o1[i][1] if o1[i] else 0.0) for i in path)
        d2 = sum((o2[i][1] if o2[i] else 0.0) for i in path)
        sv.setdefault('cepochki_sudya', []).append([[ids[i] for i in path], round(d1, 3), round(d2, 3), [[round(float(v), 1) for v in (J @ X[q] + c)] for q in nodes], [[round(float(v), 1) for v in (J @ X2[q] + c)] for q in nodes], [(o1[i], o2[i]) for i in path]])
        if d2 < d1 + float(R['pv_cep_vyigr']):
            sv['cepochki_ne_luchshe'] = sv.get('cepochki_ne_luchshe', 0) + 1
            continue
        X = X2
        for i in path:
            out[i] = 'grebeny'
        sv['cepochki'] = sv.get('cepochki', 0) + 1
    return X, out


def _tol_steny_m(r, s, RS, RP):
    """допуск поиска этой стены (ответ 149 § 1): min(общий допуск, pv_tol_sopernica_k × дальность до параллельной полосы-соперницы той же толщины), не меньше pv_tol_min_m; соперницы нет — общий.
    → None, если сужать нечего."""
    vp = r.get('vtoraya_px')
    if vp is None or not RP.get('pv_tol_po_stene', True) or not float(RP.get('pv_tol_sopernica_k') or 0.0):
        return None
    tol0 = float(RS['plast_tol_m'])
    t = min(tol0, max(float(RP['pv_tol_min_m']), float(RP['pv_tol_sopernica_k']) * float(vp) / max(s, 1e-9) / 100.0))
    return t if t < tol0 - 1e-9 else None


def _poisk(sts, dt, s, RS, RP, srok, nuzhnye, uzko=()):
    """полоса каждой нужной стены → запись {'r', 'ok', 'novoe', 'q0', 'nl', 'kt'} (прочие — None). Без перебора параметров: правила поиска — RS.
    Допуск по стене: сперва общий допуск (видны соперницы); найденная полоса дальше допуска стены (`_tol_steny_m`) — не берётся (net_linii); стены из uzko (второй проход откаченных групп) — сразу узко (pv_povtor_tol_m, поворот ≤ pv_povtor_ugol_grad)."""
    PL = _pl()
    out = []
    for i, st in enumerate(sts):
        if i not in nuzhnye:
            out.append(None)
            continue
        if _korotkaya(st, s, RP):
            out.append(_bez_polosy('короткая стена (< %.0f см и < %.1f толщины) — только группой, своей полосы не ищет' % (float(RP['pv_korotkaya_cm']), float(RP['pv_korotkaya_t'])), 'korotkaya'))
            continue
        if i in uzko:
            r = PL.nayti_liniyu(dt, st, s, dict(RS, plast_tol_m=float(RP['pv_povtor_tol_m']), pl_ugol_grad=min(float(RS['pl_ugol_grad']), float(RP['pv_povtor_ugol_grad']))), srok)
            e = _zapis(st, r, RP)
            e['uzko'] = True
            out.append(e)
            continue
        r = PL.nayti_liniyu(dt, st, s, RS, srok)
        if i in RP.get('_dveri', ()) and r.get('status') == 'tyanetsya' and float(r.get('ugol_grad') or 0.0) > float(RP['pv_dver_porog_grad']):
            # стена с дверью не берёт заметно косую линию: это полотно или дуга двери, а не стена (T-20261203-14i, L17) — ищем снова только почти прямо.
            # Небольшой наклон настоящий (V3: изогнутый снимок, 4–5°) — его не трогаем
            r = PL.nayti_liniyu(dt, st, s, dict(RS, pl_ugol_grad=min(float(RS['pl_ugol_grad']), float(RP['pv_dver_ugol_grad']))), srok)
        t = _tol_steny_m(r, s, RS, RP)
        if t is not None and r.get('da') is not None and max(abs(float(r['da'])), abs(float(r['db']))) > t * 100.0 * s + 1e-9:
            r = dict(r, status='net_linii', tol_steny_m=round(t, 2), prichina='полоса дальше допуска по стене (соперница в %.2f м)' % (float(r['vtoraya_px']) / max(s, 1e-9) / 100.0))
        out.append(_zapis(st, r, RP))
    return out


def _zapis(st, r, RP):
    """ответ поиска полосы стены → запись {'r', 'ok', 'novoe', 'q0', 'q1', 'nl', 'kt'} (общая для `nayti_liniyu` и для правил T-14e, которые правят полосу)."""
    ok = r.get('status') in ('na_linii', 'tyanetsya')
    novoe = False
    if ok:
        ang = float(r.get('ugol_grad') or 0.0) if r['status'] == 'tyanetsya' else 0.0
        if ang > float(RP['pv_ugol_podtv_grad']):
            novoe = r['dolya'] >= float(RP['pv_podtv_dolya']) and r['cena'] <= float(RP['pv_podtv_cena_px'])
            ok = novoe                      # поворот сверх 7° — только с подтверждением вдоль полосы
    e = {'r': r, 'ok': ok, 'novoe': novoe, 'kt': float(r.get('kt') or 1.0), 'q0': None, 'nl': None}
    if ok:
        da, db = float(r['da']), float(r['db'])
        q0 = st.p0 + st.n * da
        d = (st.p1 + st.n * db) - q0
        L = float(np.hypot(*d))
        if L < 1e-6:
            e['ok'] = False
        else:
            e.update(q0=q0, q1=q0 + d, nl=np.array([-d[1], d[0]]) / L)
    return e


# ---------------------------------------------------------------- правила T-20261203-14e (совет 148): профиль поперёк стены, прямые углы, разрыв = проём, старт

def _profil(dt, st, da, db, half, RP):
    """доля выборок стены с чернилами в точках поперёк неё: смещения −half…+half px от полосы (da, db — смещения концов, px) → (offs, P) или None."""
    t = np.asarray(st.t, float)
    if len(t) < 5:
        return None
    offs = np.arange(-half, half + 1.0, 1.0)
    d0 = da * (1.0 - t) + db * t
    X = st.p0[0] + (st.p1[0] - st.p0[0]) * t[:, None] + st.n[0] * (d0[:, None] + offs[None, :])
    Y = st.p0[1] + (st.p1[1] - st.p0[1]) * t[:, None] + st.n[1] * (d0[:, None] + offs[None, :])
    v = _pl()._bilinear(dt, X, Y)
    return offs, (v <= float(RP['pv_prof_chern_px'])).mean(0)


def _piki(offs, P, RP):
    """непрерывные участки профиля с долей чернил ≥ порога → [(центр, ширина)]."""
    hi = P >= float(RP['pv_prof_porog'])
    out, i = [], 0
    while i < len(hi):
        if hi[i]:
            j = i
            while j + 1 < len(hi) and hi[j + 1]:
                j += 1
            out.append((float(offs[i] + offs[j]) / 2.0, float(j - i + 1)))
            i = j + 1
        else:
            i += 1
    return out


def _para_pikov(offs, P, tpx, RP):
    """полая стена: два узких пика на расстоянии d ∈ [kt_min, kt_max]·tpx, внутри светло → (середина, d) ближайшей к нулю пары или None."""
    uz = float(RP['pv_prof_uzkij_px'])
    pk = [p for p in _piki(offs, P, RP) if p[1] <= uz]
    lo, hi = float(RP['pv_prof_kt_min']) * tpx, float(RP['pv_prof_kt_max']) * tpx
    best = None
    for a in range(len(pk)):
        for b in range(a + 1, len(pk)):
            d = pk[b][0] - pk[a][0]
            if d < lo or d > hi:
                continue
            m = (offs > pk[a][0] + pk[a][1] / 2.0) & (offs < pk[b][0] - pk[b][1] / 2.0)
            if not m.any() or float(P[m].mean()) > float(RP['pv_prof_vnutri_max']):
                continue
            c = (pk[a][0] + pk[b][0]) / 2.0
            if best is None or abs(c) < abs(best[0]):
                best = (c, d)
    return best


def _vid(offs, P, tpx, RP):
    """вид стены по профилю: 'zalivka' (плато шире uzkij) | 'polaya' (два узких пика, внутри светло) | 'shtrihovka' (≥ 3 узких пика) | 'odinochnaya' (один узкий) | None."""
    pk = _piki(offs, P, RP)
    if not pk:
        return None
    uz = float(RP['pv_prof_uzkij_px'])
    if any(p[1] > uz for p in pk):
        return 'zalivka'
    if len(pk) >= 3:
        return 'shtrihovka'
    if len(pk) == 2:
        return 'polaya' if _para_pikov(offs, P, tpx, RP) is not None else None
    return 'odinochnaya'


def _vid_steny(dt, st, e, RP):
    """вид стены с найденной полосой e: профиль вдоль полосы в окне ±(kt_max·t/2 + 2) px."""
    half = int(math.ceil(float(RP['pv_prof_kt_max']) * st.t_px)) + 2
    pr = _profil(dt, st, float(e['r']['da']), float(e['r']['db']), half, RP)
    return None if pr is None else _vid(pr[0], pr[1], st.t_px, RP)


def _vid_lista(golosa, RP):
    """вид листа — большинство среди уверенных стен (golosa {стена: вид}; ≥ pv_vid_lista_min голосов); иначе None."""
    v = [x for x in golosa.values() if x]
    if len(v) < int(RP['pv_vid_lista_min']):
        return None
    k, c = collections.Counter(v).most_common(1)[0]
    return k if c > len(v) / 2.0 else None


def _polaya_polosa(dt, st, e, RS, RP):
    """полая стена: ось — середина между пиками, толщина — их расстояние (а не ±60 % от вектора). Есть полоса e — уточняем её (сдвиг вдоль нормали, kt); нет — ищем пару пиков поперёк вектора в допуске поиска.
    → новая запись или None (пары нет / хуже прежней)."""
    PL = _pl()
    s_tol = float(RS['plast_tol_m']) * 100.0 * float(RP['_s'])
    ok = e is not None and e['ok']
    half = int(math.ceil(float(RP['pv_prof_kt_max']) * st.t_px)) + 2
    da0, db0 = (float(e['r']['da']), float(e['r']['db'])) if ok else (0.0, 0.0)
    pr = _profil(dt, st, da0, db0, half + (0 if ok else int(math.ceil(s_tol))), RP)
    if pr is None:
        return None
    pp = _para_pikov(pr[0], pr[1], st.t_px, RP)
    if pp is None:
        return None
    c, d = pp
    da, db = da0 + c, db0 + c
    if max(abs(da), abs(db)) > s_tol + 1.0:
        return None
    cena, dol = PL._cena(dt, st, np.array([da]), np.array([db]), d, float(RS['pl_cap_px']))
    cena, dol = float(cena[0, 0]), float(dol[0, 0])
    if dol < float(RS['pl_dolya_min']) or cena > float(RS['pl_cena_max_px']):
        return None
    if ok and (dol < float(e['r']['dolya']) - 0.05 or cena > float(e['r']['cena']) + 0.3):
        return None
    r = dict(e['r']) if ok else {}
    ang = math.degrees(math.atan2(abs(db - da), st.L))
    r.update(da=float(da), db=float(db), cena=round(cena, 3), dolya=round(dol, 3), kt=float(d / st.t_px), ugol_grad=round(ang, 2), vid='polaya',
             status='na_linii' if max(abs(da), abs(db)) <= float(RS['pl_na_linii_px']) else 'tyanetsya')
    r.setdefault('cena0', round(cena, 3))
    r.setdefault('dolya0', round(dol, 3))
    r.pop('vtoraya', None)
    return _zapis(st, r, RP)


def _poisk_sdvig(dt, st, RS, RP, tg, kt):
    """полоса стены при ЗАДАННОМ повороте (db − da = tg·L, px): только поперечный сдвиг. → ответ как у `nayti_liniyu` (da, db, cena, dolya, status) — status 'net_linii', если полосы с чернилами нет."""
    PL = _pl()
    tol = float(RS['plast_tol_m']) * 100.0 * float(RP['_s'])
    gr = np.arange(-tol, tol + 1e-6, float(RS['pl_setka_px']))
    t = np.asarray(st.t, float)
    h = tg * st.L / 2.0
    tpx = st.t_px * kt
    cap = float(RS['pl_cap_px'])
    d = gr[:, None] + (2.0 * t[None, :] - 1.0) * h
    px = st.p0[0] + (st.p1[0] - st.p0[0]) * t[None, :] + st.n[0] * d
    py = st.p0[1] + (st.p1[1] - st.p0[1]) * t[None, :] + st.n[1] * d
    cs = 0.0
    both = np.ones(px.shape, bool)
    for q in (-0.5, 0.5):
        v = PL._bilinear(dt, px + st.n[0] * tpx * q, py + st.n[1] * tpx * q)
        cs = cs + np.minimum(v, cap)
        both &= v <= 1.8
    cena = (cs / 2.0).mean(-1) + float(RS['pl_shtraf_smeshcheniya']) * 2.0 * np.abs(gr) / max(tol, 1.0)
    dol = both.mean(-1)
    i = int(np.argmin(cena))
    i0 = int(np.argmin(np.abs(gr)))
    da, db = float(gr[i] - h), float(gr[i] + h)
    r = {'da': da, 'db': db, 'cena': round(float(cena[i]), 3), 'dolya': round(float(dol[i]), 3), 'cena0': round(float(cena[i0]), 3), 'dolya0': round(float(dol[i0]), 3),
         'ugol_grad': round(abs(math.degrees(math.atan(tg))), 2), 'kt': kt}
    if float(dol[i]) < float(RS['pl_dolya_min']) or float(cena[i]) > float(RS['pl_cena_max_px']):
        return dict(r, status='net_linii', prichina='при общем повороте полосы нет')
    return dict(r, status='na_linii' if max(abs(da), abs(db)) <= float(RS['pl_na_linii_px']) else 'tyanetsya')


def _bez_polosy(prichina, status='net_linii'):
    return {'r': {'status': status, 'prichina': prichina, 'dolya': None}, 'ok': False, 'novoe': False, 'kt': 1.0, 'q0': None, 'nl': None}


def _polye(ctx, sts, lin, uv, nachalo):
    """правило 1а: вид стены / листа; на листе с полыми стенами (и у стен с полым профилем) — ось по середине пиков, толщина по расстоянию пиков."""
    R, dt, RS = ctx['R'], ctx['dt'], ctx['RS']
    sv = ctx['sv']
    n = len(sts)
    if nachalo:
        ctx['vidy'] = {i: _vid_steny(dt, sts[i], lin[i], R) for i in range(n) if lin[i] is not None and lin[i]['ok']}
        gol = {i: v for i, v in ctx['vidy'].items() if i in uv}
        for i in range(n):                                   # стена без найденной полосы, но с хорошей полой парой пиков поперёк вектора (толщина вне ±60 %) — тоже голос «полая»
            if i in ctx['vidy'] or ctx['ids'][i] in R['_zapret'] or lin[i] is None or (lin[i].get('r') or {}).get('status') not in ('net_linii', 'nejasno') or sts[i].Lcm < float(R['pv_uv_dlina_cm']):
                continue
            e2 = _polaya_polosa(dt, sts[i], None, RS, dict(R, _s=ctx['s']))
            if e2 is not None and float(e2['r']['dolya']) >= float(R['pv_uv_dolya']) and float(e2['r']['cena']) <= float(R['pv_uv_cena_px']):
                gol[i] = 'polaya'
        ctx['vid_lista'] = _vid_lista(gol, R)
        sv['vid_lista'] = ctx['vid_lista']
        sv['vidy'] = dict(collections.Counter(v for v in ctx['vidy'].values() if v))
    vl = ctx['vid_lista']
    lin = list(lin)
    for i in range(n):
        if (i in uv and not nachalo) or ctx['ids'][i] in R['_zapret'] or lin[i] is None:
            continue
        e = lin[i]
        if e['ok']:
            own = ctx['vidy'].get(i) if nachalo else _vid_steny(dt, sts[i], e, R)
            polaya = own == 'polaya' or (own in (None, 'odinochnaya') and vl == 'polaya')
            kt_e = float(e.get('kt') or 1.0)
            if polaya and RS.get('pl_tolshchiny') and min(kt_e - min(RS['pl_tolshchiny']), max(RS['pl_tolshchiny']) - kt_e) > float(R['pv_prof_kraj_kt']):
                polaya = False                               # найденная полоса уже с вменяемой толщиной (не на краю допуска ±60 %) — её не подменяем парой пиков
        else:
            polaya = vl == 'polaya' and (e.get('r') or {}).get('status') in ('net_linii', 'nejasno')       # у полой стены поиск видит две равные тонкие полосы — 'nejasno'
        if not polaya:
            continue
        e2 = _polaya_polosa(dt, sts[i], e, RS, dict(R, _s=ctx['s']))
        if e2 is not None:
            lin[i] = e2
            sv['polyh_polos'] = sv.get('polyh_polos', 0) + 1
            ctx['polye'].add(ctx['ids'][i])
    return lin


def _isklyuchenie(ctx, sts, lin, uv):
    """правило 1б (исключающее назначение): одна пара линий — одной стене. Параллельные стены вектора дальше своей толщины друг от друга, пересекающиеся по длине и взявшие одну полосу: полоса — ближайшей к вектору
    (уверенная — всегда), у второй полосы нет."""
    lim_sin = math.sin(math.radians(float(_pl().load_rules()['pl_os_grad'])))
    n = len(sts)
    lin = list(lin)
    for i in range(n):
        for j in range(i + 1, n):
            ei, ej = lin[i], lin[j]
            if not ei or not ej or not ei['ok'] or not ej['ok'] or ei.get('q0') is None or ej.get('q0') is None:
                continue
            si, sj = sts[i], sts[j]
            ui, uj = si.u, sj.u
            if abs(ui[0] * uj[1] - ui[1] * uj[0]) > lim_sin:
                continue
            tw = max(si.t_px * ei['kt'], sj.t_px * ej['kt'])
            mi, mj = (ei['q0'] + ei['q1']) / 2.0, (ej['q0'] + ej['q1']) / 2.0
            if abs(float((mj - mi) @ ei['nl'])) > max(0.5 * tw, 2.0):
                continue                                           # полосы разные
            ci, cj = (si.p0 + si.p1) / 2.0, (sj.p0 + sj.p1) / 2.0
            if abs(float((cj - ci) @ si.n)) <= tw:
                continue                                           # одна прямая (соосные / одна стена) — не две стены на одной полосе
            a0, a1 = sorted((float((si.p0 - ci) @ ui), float((si.p1 - ci) @ ui)))
            b0, b1 = sorted((float((sj.p0 - ci) @ ui), float((sj.p1 - ci) @ ui)))
            if min(a1, b1) - max(a0, b0) < 0.3 * min(si.L, sj.L):
                continue                                           # не рядом по длине
            ui_ = i in uv and ctx['ids'][i] not in ctx['polye']      # «уверенность» по одной тонкой линии полой пары — не в счёт: полосу решает близость к вектору
            uj_ = j in uv and ctx['ids'][j] not in ctx['polye']
            if ui_ == uj_:
                if ui_:
                    continue                                       # две уверенные — оставляем, не наш случай
                lose = i if (abs(float(ei['r']['da'])) + abs(float(ei['r']['db']))) > (abs(float(ej['r']['da'])) + abs(float(ej['r']['db']))) else j
            else:
                lose = j if ui_ else i
            lin[lose] = _bez_polosy('чужая полоса: её занимает соседняя стена %s' % ctx['ids'][i if lose == j else j], 'polosa_zanyata')
            ctx['sv']['polosa_zanyata'] = ctx['sv'].get('polosa_zanyata', 0) + 1
            ctx['zanyata'].add(ctx['ids'][lose])
    return lin


def _semya(ctx, sts, lin):
    """семейство прямых углов: направление вектора mod 90° (средневзвешенное по длине); стена — в семействе, если ≤ pv_para_ishod_grad. Общий поворот θ — медиана (по длине) наклонов найденных полос семейства."""
    R = ctx['R']
    wcm = ctx['wcm']
    n = len(sts)
    phi = np.array([math.atan2(*(wcm[i][1] - wcm[i][0])[::-1]) for i in range(n)])
    Ln = np.array([float(np.hypot(*(wcm[i][1] - wcm[i][0]))) for i in range(n)])
    z = np.sum(Ln * np.exp(4j * phi))
    f0 = math.atan2(z.imag, z.real) / 4.0
    dev = np.abs((np.degrees(phi - f0) + 45.0) % 90.0 - 45.0)
    fam = {i for i in range(n) if dev[i] <= float(R['pv_para_ishod_grad']) and Ln[i] > 1e-6}
    ctx['fam'] = fam
    ctx['phi0'] = np.array([math.atan2(sts[i].u[1], sts[i].u[0]) for i in range(n)])
    sl, w = [], []
    for i in fam:
        e = lin[i]
        if e is None or not e['ok'] or ctx['ids'][i] in R['_zapret']:
            continue
        sl.append(math.degrees(math.atan2(float(e['r']['db']) - float(e['r']['da']), sts[i].L)))
        w.append(sts[i].L * min(1.0, float(e['r'].get('dolya') or 0.0)))
    th = 0.0
    if sl:
        o = np.argsort(sl)
        cw = np.cumsum(np.array(w)[o])
        th = float(np.array(sl)[o][int(np.searchsorted(cw, cw[-1] / 2.0))])
    lim = ctx['lim_ugol']
    ctx['theta'] = max(-lim, min(lim, th))
    # исключения: пары соседних уверенных стен семейства, угол между которыми по листу отличается от векторного
    isk = set()
    idx = ctx['idx']
    for i in fam:
        for j in fam:
            if j <= i:
                continue
            if not ({idx[(i, 0)], idx[(i, 1)]} & {idx[(j, 0)], idx[(j, 1)]}):
                continue
            ei, ej = lin[i], lin[j]
            if ei is None or ej is None or not ei['ok'] or not ej['ok'] or i not in ctx['uv0'] or j not in ctx['uv0']:
                continue
            if float(ei['r']['dolya']) < float(R['pv_isk_dolya']) or float(ej['r']['dolya']) < float(R['pv_isk_dolya']):
                continue
            si = math.degrees(math.atan2(float(ei['r']['db']) - float(ei['r']['da']), sts[i].L))
            sj = math.degrees(math.atan2(float(ej['r']['db']) - float(ej['r']['da']), sts[j].L))
            if abs(si - sj) > float(R['pv_isk_ugol_grad']):
                isk.update((i, j))
    ctx['isk'] = isk


def _ugly(ctx, sts, lin, uv, nachalo):
    """правило 2: стена семейства — общий поворот θ + свой поперечный сдвиг (ось полосы ищется заново только вдоль сдвига); отдельный поворот — только у пары соседних уверенных стен, угол которой подтверждён листом."""
    R, dt, RS = ctx['R'], ctx['dt'], ctx['RS']
    n = len(sts)
    if nachalo:
        _semya(ctx, sts, lin)
        ctx['sv']['semya_sten'] = len(ctx['fam'])
        ctx['sv']['obshchij_povorot_grad'] = round(ctx['theta'], 2)
        ctx['sv']['isklyucheniya'] = sorted(str(ctx['ids'][i]) for i in ctx['isk'])
    lin = list(lin)
    th = ctx['theta']
    for i in sorted(ctx['fam']):
        e = lin[i]
        if e is None or not e['ok'] or i in ctx['isk'] or ctx['ids'][i] in R['_zapret'] or (i in uv and not nachalo):
            continue
        st = sts[i]
        phi = math.atan2(st.u[1], st.u[0])
        cel = ((ctx['phi0'][i] + math.radians(th) - phi + math.pi) % (2 * math.pi)) - math.pi          # нужный наклон полосы к ТЕКУЩЕМУ направлению стены
        izm = math.atan2(float(e['r']['db']) - float(e['r']['da']), st.L)
        if abs(math.degrees(izm - cel)) <= float(R['pv_ugly_porog_grad']):
            continue                                               # наклон полосы уже в пределах порога от нужного — не трогаем
        r2 = _poisk_sdvig(dt, st, RS, dict(R, _s=ctx['s']), math.tan(cel), e['kt'])
        ctx['sv']['vypryamleno'] = ctx['sv'].get('vypryamleno', 0) + 1
        ctx['vypr'].add(ctx['ids'][i])
        if r2['status'] in ('na_linii', 'tyanetsya'):
            lin[i] = _zapis(st, dict(e['r'], **r2), dict(R, pv_ugol_podtv_grad=1e9))          # поворот сверх порога подтверждения тут задан общим правилом: запись с q0/nl (иначе ok без q0 — падение float − None)
            lin[i]['novoe'] = False
            lin[i]['ok'] = lin[i].get('q0') is not None
        else:
            lin[i] = _bez_polosy('при общем повороте %.1f° полосы с чернилами нет (прежний наклон %.1f°)' % (th, math.degrees(izm)))
    return lin


def _pravila_polosy(ctx, sts, lin, uv, RS, nachalo=False):
    """полосы после поиска: правило 1 (вид, полая, исключающее назначение), правило 2 (прямые углы). В кругах 2…: меняются только записи неуверенных стен."""
    ctx['RS'] = RS
    R = ctx['R']
    lin = list(lin)
    if nachalo:
        ctx['uv0'] = set(uv)
    if R.get('pv_profil'):
        lin = _polye(ctx, sts, lin, uv, nachalo)
    if R.get('pv_isklyuchayushchee'):
        lin = _isklyuchenie(ctx, sts, lin, uv)
    if R.get('pv_pryamye_ugly'):
        lin = _ugly(ctx, sts, lin, uv, nachalo)
    return lin


def _uverennaya(dt, st, e, RS, RP):
    """§ 3 п. 1: уверенная до подгонки — длинная, поддержка в разнесённых участках (оба крайних и вся стена), нет равной соседней полосы, цена мала."""
    PL = _pl()
    if e is None or not e['ok'] or e.get('q0') is None or e['r'].get('vtoraya') is not None:
        return False
    r = e['r']
    if (r.get('status') == 'na_linii' and float(r['dolya']) >= float(RP['pv_zasch_dolya']) and float(r['cena']) <= float(RP['pv_zasch_cena_px'])
            and len(st.t) >= int(RP['pv_zasch_vyborok_min'])):
        return True                                  # уже на своей линии с чернилами по всей длине — опорная и короткая (прямая — её нынешнее место)
    otl = float(r['dolya']) >= float(RP['pv_uv_dolya_otl']) and float(r['cena']) <= float(RP['pv_uv_cena_otl']) and len(st.t) >= int(RP['pv_uv_vyborok_otl'])
    if not otl and (st.Lcm < float(RP['pv_uv_dlina_cm']) or len(st.t) < int(RP['pv_uv_vyborok_min'])):
        return False
    if float(r['dolya']) < float(RP['pv_uv_dolya']) or float(r['cena']) > float(RP['pv_uv_cena_px']):
        return False
    nch = int(RP['pv_uv_uchastkov'])
    chunks = np.array_split(np.asarray(st.t, float), nch)
    tpx = st.t_px * e['kt']
    da, db = np.array([float(r['da'])]), np.array([float(r['db'])])
    for q in (chunks[0], chunks[-1]):
        if len(q) < 2:
            return False
        s2 = copy.copy(st)
        s2.t = q
        _c, share = PL._cena(dt, s2, da, db, tpx, float(RS['pl_cap_px']))
        if float(share[0, 0]) < float(RP['pv_uv_dolya_uch']):
            return False
    return True


def _linii_cm(e, Jinv, c):
    """линия полосы уверенной стены в плане: (точка A см, единичное направление u)."""
    A = Jinv @ (e['q0'] - c)
    B = Jinv @ (e['q1'] - c)
    d = B - A
    return A, d / max(float(np.hypot(*d)), 1e-9)


def _tipy_uzlov(m, idx, n, lin_cm, cent0, pinned, RP, dl, tcm, derzhim=(), t_styk=None):
    """тип узла: ('fix', P) — пересечение двух непараллельных уверенных линий или закреплён; ('line', A, u) — скользит вдоль одной линии; иначе свободный (нет записи)."""
    inc = [[] for _ in range(m)]
    for i in lin_cm:
        inc[idx[(i, 0)]].append(i)
        inc[idx[(i, 1)]].append(i)
    for j, steny in (t_styk or {}).items():
        inc[j] += [i for i in steny if i not in inc[j]]
    typ = {}
    smin = float(RP['pv_uv_sin_min'])
    predel = float(RP['pv_uzel_predel_cm'])
    for j in range(m):
        if j in pinned:
            typ[j] = ('fix', cent0[j].copy())
            continue
        L = inc[j]
        if not L:
            continue
        best = None
        for a in range(len(L)):
            for b in range(a + 1, len(L)):
                ua, ub = lin_cm[L[a]][1], lin_cm[L[b]][1]
                cr = abs(ua[0] * ub[1] - ua[1] * ub[0])
                klyuch = (cr >= smin, (L[a] in derzhim) + (L[b] in derzhim), cr)          # удержанные откатом прямые — первыми
                if best is None or klyuch > best[3]:
                    best = (cr, L[a], L[b], klyuch)
        der = [q for q in L if q in derzhim]
        if best is not None and best[0] >= smin and (not der or best[1] in derzhim or best[2] in derzhim):
            (A1, u1), (A2, u2) = lin_cm[best[1]], lin_cm[best[2]]
            M = np.array([[u1[0], -u2[0]], [u1[1], -u2[1]]])
            ts = np.linalg.solve(M, A2 - A1)
            P = A1 + u1 * ts[0]
            if float(np.hypot(*(P - cent0[j]))) <= predel:
                typ[j] = ('fix', P)
                continue
        i0 = max(der or L, key=lambda q: dl[q])          # узел скользит вдоль линии самой длинной из уверенных стен узла (удержанная откатом — первой)
        A, u = lin_cm[i0]
        typ[j] = ('line', A, u)                          # строго вдоль прямой; поперечный отход — только вариант «спорный узел» (_spornye_uzly)
    return typ


def _na_stene(p, a, b, tolsh_cm, cl):
    """точка на теле стены a–b (между концами, не дальше половины толщины + cl от оси) → отклонение поперёк со знаком, см; иначе None."""
    d = b - a
    L = float(np.hypot(*d))
    if L < 1e-6:
        return None
    u = d / L
    rel = p - a
    vdol, bok = float(rel @ u), float(rel[1] * u[0] - rel[0] * u[1])
    return bok if 0.0 <= vdol <= L and abs(bok) <= 0.5 * float(tolsh_cm) + float(cl) else None


def sshit_styki(X0, X, idx, n, tcm, RP, ids, bez=(), plohaya=None):
    """«конец стены на середине другой» без общего узла не теряется (T-20261203-14x). X0 — узлы исходного плана, X — новые. Узел, лежавший на теле стены-«хозяйки», после подгонки или смеси вариантов
    не должен ни отойти от неё, ни пройти насквозь: конец продлевается или подрезается вдоль своей стены (угол из двух стен — по перпендикуляру) до прежнего отклонения от оси хозяйки.
    Стены правки человека (`bez`) не двигаются. plohaya(Y) → True, если с узлами Y геометрия хуже. → (узлы, сшитые [(стены узла, хозяйка, см)], не сшитые [(стены узла, хозяйка, причина)])."""
    cl = float(RP['pv_uzel_cm'])
    steny = [[i for i in range(n) if q in (idx[(i, 0)], idx[(i, 1)])] for q in range(len(X0))]
    styki = {}
    for q in range(len(X0)):
        for h in range(n):
            a, b = idx[(h, 0)], idx[(h, 1)]
            if q in (a, b):
                continue
            o = _na_stene(X0[q], X0[a], X0[b], tcm[h], cl)
            if o is not None and (q not in styki or abs(o) < abs(styki[q][1])):
                styki[q] = (h, o)
    for q, (h, o) in sorted(styki.items()):          # концы на телах друг друга — угол со смещением, это ОДИН стык: сшиваем тот конец, что был ближе к оси, второй — сам угол
        for r in (idx[(h, 0)], idx[(h, 1)]):
            if q in styki and r in styki and styki[r][0] in steny[q]:
                del styki[q if (abs(o), q) > (abs(styki[r][1]), r) else r]
    X = X.copy()
    sshity, ne = {}, {}
    for _krug in range(3):
        menyali = False
        for q, (h, o) in sorted(styki.items()):
            a, b = idx[(h, 0)], idx[(h, 1)]
            d = X[b] - X[a]
            L = float(np.hypot(*d))
            if L < 1e-6:
                continue
            u = d / L
            nr = np.array([-u[1], u[0]])
            vdol, bok = float((X[q] - X[a]) @ u), float((X[q] - X[a]) @ nr)
            if abs(bok - o) <= cl and -cl <= vdol <= L + cl:
                continue
            kto = [ids[i] for i in steny[q]]
            if any(w in bez for w in kto):
                ne[q] = (kto, ids[h], 'правка человека')
                continue
            drugie = [X[idx[(i, 1)] if idx[(i, 0)] == q else idx[(i, 0)]] for i in steny[q]]
            napr = [(X[q] - p) / max(float(np.hypot(*(X[q] - p))), 1e-9) for p in drugie]
            glav = int(np.argmax([float(np.hypot(*(X[q] - p))) for p in drugie]))
            v = napr[glav]
            kos = float(v[0] * u[1] - v[1] * u[0])
            odna_pryamaya = all(abs(float(v[0] * w[1] - v[1] * w[0])) <= 0.17 for w in napr)          # ≈ 10°
            A = X[a] + nr * o
            if odna_pryamaya and abs(kos) >= float(RP['pv_uv_sin_min']):
                s = float(((A - drugie[glav])[0] * u[1] - (A - drugie[glav])[1] * u[0]) / kos)
                P = drugie[glav] + v * s
            else:
                P = X[q] - nr * (bok - o)
            t = float((P - X[a]) @ u)
            if not -cl <= t <= L + cl:                        # хозяйка короче — примыкаем к её концу
                P = A + u * min(max(t, 0.0), L)
            hod = float(np.hypot(*(P - X[q])))
            if hod > float(RP['pv_uzel_predel_cm']):
                ne[q] = (kto, ids[h], 'дальше %.0f см' % float(RP['pv_uzel_predel_cm']))
                continue
            if any(float((P - p) @ (X[q] - p)) <= 0.0 or float(np.hypot(*(P - p))) < min(10.0, 0.5 * float(np.hypot(*(X[q] - p)))) for p in drugie):
                ne[q] = (kto, ids[h], 'стена схлопнулась бы')
                continue
            Y = X.copy()
            Y[q] = P
            if plohaya is not None and plohaya(Y):
                ne[q] = (kto, ids[h], 'геометрия стала бы хуже')
                continue
            X = Y
            sshity[q] = (kto, ids[h], round(hod, 1))
            ne.pop(q, None)
            menyali = True
        if not menyali:
            break
    return X, [sshity[q] for q in sorted(sshity)], [ne[q] for q in sorted(ne)]


def _uderzhanie(m, idx, n, uv, lin, Jinv, c, cent0, pinned, dl, tcm, RP, derzhim=()):
    """несущие прямые уверенных стен без противоречий: → (uv_eff, lin_cm, typ). Стена, чьи узлы закреплены (откат) или чья прямая не проходит через узел, заданный другими линиями (линии узла не сходятся
    в точке — допуск pv_uv_nesovp_cm), перестаёт быть несущей и подгоняется мягко."""
    uv_eff = {i for i in uv if i not in derzhim and lin[i] is not None and lin[i]['ok'] and idx[(i, 0)] not in pinned and idx[(i, 1)] not in pinned}
    prezhnie = {}                                    # откатанная стена: жёстко держит свою ПРЕЖНЮЮ прямую (узлы скользят вдоль неё, соседи находят место заново)
    for i in derzhim:
        d = cent0[idx[(i, 1)]] - cent0[idx[(i, 0)]]
        if float(np.hypot(*d)) > 1e-6:
            prezhnie[i] = (cent0[idx[(i, 0)]].copy(), d / float(np.hypot(*d)))
    t_styk = collections.defaultdict(list)           # Т-стык без общего узла: конец стены на удержанной стене не уезжает с её прямой (иначе проходит сквозь неё)
    for i, (A, u) in prezhnie.items():
        a, b = idx[(i, 0)], idx[(i, 1)]
        for j in range(m):
            if j not in (a, b) and _na_stene(cent0[j], A, cent0[b], tcm[i], RP['pv_uzel_cm']) is not None:
                t_styk[j].append(i)
    tol = float(RP['pv_uv_nesovp_cm'])
    for _ in range(n + 1):
        lin_cm = {i: _linii_cm(lin[i], Jinv, c) for i in uv_eff}
        lin_cm.update(prezhnie)
        typ = _tipy_uzlov(m, idx, n, lin_cm, cent0, pinned, RP, dl, tcm, prezhnie, t_styk)
        bad = set()
        for i in uv_eff:
            A, u = lin_cm[i]
            for e in (0, 1):
                t_ = typ.get(idx[(i, e)])
                if t_ is None:
                    continue
                if t_[0] == 'fix':
                    pos = t_[1]
                else:
                    pos = t_[1] + t_[2] * float((cent0[idx[(i, e)]] - t_[1]) @ t_[2])
                d = abs(float((pos - A)[0] * u[1] - (pos - A)[1] * u[0]))
                if d > tol:
                    bad.add(i)
        if not bad:
            return uv_eff, lin_cm, typ
        uv_eff -= bad
    return uv_eff, {}, {}


def _reshit(X, cent0, idx, n, sts, lin, uv, typ, wcm, J, c, s, RP, pary, net=()):
    """least_squares по параметрам узлов: свободный — 2 координаты, скользящий — 1 (вдоль линии), закреплённый — 0. Мягкие невязки — soft_l1; жёсткое — параметризацией и границами."""
    from scipy.optimize import least_squares
    from scipy.sparse import csr_matrix, lil_matrix
    m = len(cent0)
    predel = float(RP['pv_uzel_predel_cm'])
    base = np.zeros(2 * m)
    cols = []            # (узел, 'xy'|'s', u)
    th0, lb, ub = [], [], []
    for j in range(m):
        t_ = typ.get(j)
        if t_ is None:
            base[2 * j:2 * j + 2] = 0.0
            cols.append((j, 'xy', None))
            th0 += [X[j][0], X[j][1]]
            lb += [cent0[j][0] - predel, cent0[j][1] - predel]
            ub += [cent0[j][0] + predel, cent0[j][1] + predel]
        elif t_[0] == 'fix':
            base[2 * j:2 * j + 2] = t_[1]
        else:
            A, u = t_[1], t_[2]
            base[2 * j:2 * j + 2] = A
            s0 = float((X[j] - A) @ u)
            sc = float((cent0[j] - A) @ u)
            th0.append(min(max(s0, sc - predel), sc + predel))
            lb.append(sc - predel)
            ub.append(sc + predel)
            cols.append((j, 's', u))
    nth = len(th0)
    Bm = np.zeros((2 * m, nth))                  # nth = 0 — все узлы закреплены: решать нечего
    q = 0
    for (j, kind, u) in cols:
        if kind == 'xy':
            Bm[2 * j, q] = 1.0
            Bm[2 * j + 1, q + 1] = 1.0
            q += 2
        else:
            Bm[2 * j, q] = u[0]
            Bm[2 * j + 1, q] = u[1]
            q += 1
    # мягкие невязки
    cels = []
    for i in range(n):
        e = lin[i]
        if e is None or not e['ok'] or e.get('q0') is None or e.get('nl') is None or i in uv or sts[i].id in RP['_zapret']:
            continue
        st = sts[i]
        t = np.asarray(st.t, float)
        K = int(RP['pv_k_tochek'])
        if len(t) > K:
            t = t[np.linspace(0, len(t) - 1, K).round().astype(int)]
        if len(t) < 3:
            continue
        conf = min(1.0, max(float(RP['pv_ves_min']), float(e['r'].get('dolya') or 0.0) / float(RP['pv_dolya_ves'])))
        cels.append((i, t, e['q0'], e['nl'], math.sqrt(float(RP['pv_ves_poperek']) ** 2 * conf * 10.0 / len(t))))
    L0 = np.array([float(np.hypot(*(wcm[i][1] - wcm[i][0]))) for i in range(n)])
    celi = {q_[0] for q_ in cels}
    podd = np.zeros(m, bool)
    for i in celi | set(uv):
        podd[idx[(i, 0)]] = podd[idx[(i, 1)]] = True
    jw = np.where(podd, float(RP['pv_ves_uzel']), float(RP['pv_ves_uzel_slabyj']))
    for i in net:                                              # «на листе нет»: своего требования нет (полосы нет), длина держится сильно; узлы идут за соседями, стена сама ничего не тянет
        for e_ in (0, 1):
            jw[idx[(i, e_)]] = max(float(jw[idx[(i, e_)]]), float(RP['pv_ves_uzel_slabyj']))
    wl = np.array([float(RP['pv_ves_dlina'] if ((i in celi or i in uv) and L0[i] >= float(RP['pv_uv_dlina_cm'])) else RP['pv_ves_dlina_bez']) for i in range(n)])
    ia = np.array([idx[(i, 0)] for i in range(n)])
    ib = np.array([idx[(i, 1)] for i in range(n)])
    Jt = J.T

    def uzly(th):
        return (base + Bm @ th).reshape(-1, 2)

    def fun(th):
        Xv = uzly(th)
        res = []
        for i, t, q0, nl, w in cels:
            P = Xv[idx[(i, 0)]][None, :] * (1 - t)[:, None] + Xv[idx[(i, 1)]][None, :] * t[:, None]
            res.append(((P @ Jt + c - q0) @ nl) * w)
        for (i, j, tip, wgt) in pary:
            ui = Xv[idx[(i, 1)]] - Xv[idx[(i, 0)]]
            uj = Xv[idx[(j, 1)]] - Xv[idx[(j, 0)]]
            ui = ui / (float(np.hypot(*ui)) + 1e-9)
            uj = uj / (float(np.hypot(*uj)) + 1e-9)
            v = (ui[0] * uj[1] - ui[1] * uj[0]) if tip == 'par' else float(ui @ uj)
            res.append(np.array([v * min(L0[i], L0[j]) * s * wgt]))
        res.append(((Xv - cent0) * (jw[:, None] * s)).ravel())
        Ln = np.hypot(*(Xv[ib] - Xv[ia]).T)
        res.append((Ln - L0) * s * wl)
        return np.concatenate(res)

    th0 = np.array(th0, float)
    novoe_ids = sorted(str(sts[i].id) for i in celi if lin[i]['novoe'])
    info = {'uzlov_fix': sum(1 for v in typ.values() if v[0] == 'fix'), 'uzlov_liniya': sum(1 for v in typ.values() if v[0] == 'line'), 'peremennyh': int(nth),
            'uverennyh': len(uv), 'steny_polosa': len(cels), 'novoe_napravlenie': novoe_ids}
    if nth == 0:
        info.update(nfev=0, cost=0.0)
        return uzly(th0), info
    nrow = sum(len(t) for _i, t, _q, _n, _w in cels) + len(pary) + 2 * m + n
    S = lil_matrix((nrow, m), dtype=np.int8)
    r0 = 0
    for i, t, _q, _nl, _w in cels:
        for rr in range(r0, r0 + len(t)):
            S[rr, idx[(i, 0)]] = 1
            S[rr, idx[(i, 1)]] = 1
        r0 += len(t)
    for (i, j, _tip, _w) in pary:
        for nd in (idx[(i, 0)], idx[(i, 1)], idx[(j, 0)], idx[(j, 1)]):
            S[r0, nd] = 1
        r0 += 1
    for nd in range(m):
        S[r0, nd] = 1
        S[r0 + 1, nd] = 1
        r0 += 2
    for i in range(n):
        S[r0, idx[(i, 0)]] = 1
        S[r0, idx[(i, 1)]] = 1
        r0 += 1
    S = csr_matrix(S.astype(float))
    from scipy.sparse import kron
    Sexp = kron(S, csr_matrix(np.ones((1, 2))))                      # строка зависит от обеих координат узла
    spt = csr_matrix((Sexp @ csr_matrix(np.abs(Bm))) != 0)
    kw = dict(jac_sparsity=spt) if RP.get('pv_jac_sparsity', True) else {}
    sol = least_squares(fun, np.clip(th0, lb, ub), bounds=(np.array(lb), np.array(ub)), loss=str(RP['pv_poteri']), f_scale=float(RP['pv_f_scale_px']),
                        x_scale=float(RP['pv_x_scale_cm']), max_nfev=int(RP['pv_nfev_max']), **kw)
    info.update(nfev=int(sol.nfev), cost=round(float(sol.cost), 3), status=int(sol.status))
    return uzly(sol.x), info


def _prodolzhenie(n, idx, wcm, sts0, lin0, uv, ids, zapret, RP):
    """правило продолжения (владелец TG 3647–3652): соседи по графу с углом ≈ 180° (в допуске pl_os_grad) — одна прямая; несущая стена отдаёт свою линию соседу, если у соседа линии нет
    (проём двери, чернил нет) или его линия лежит на той же прямой (≤ max(t/4, 1 px)); соседу со ступенькой на листе верим листу — линию не отдаём. → {j: i}."""
    lim = math.cos(math.radians(180.0 - float(_pl().load_rules()['pl_os_grad'])))        # порог «соосные» — один на весь пластилин/подгонку (rules/plastilin.json pl_os_grad), совет 147 п. 1
    prod = {}
    carriers = set(uv)
    for _ in range(n):
        new = {}
        for i in sorted(carriers):
            ei = lin0[i]
            if ei is None or not ei['ok'] or ei.get('q0') is None:
                continue
            d = (ei['q1'] - ei['q0'])
            d = d / max(float(np.hypot(*d)), 1e-9)
            for j in range(n):
                if j == i or j in carriers or j in new or ids[j] in zapret:
                    continue
                sh = [(a, b) for a in (0, 1) for b in (0, 1) if idx[(i, a)] == idx[(j, b)]]
                if not sh:
                    continue
                a, b = sh[0]
                vi = wcm[i][1 - a] - wcm[i][a]
                vj = wcm[j][1 - b] - wcm[j][b]
                ni, nj = float(np.hypot(*vi)), float(np.hypot(*vj))
                if ni < 1e-6 or nj < 1e-6 or float(vi @ vj) / (ni * nj) > lim:
                    continue
                ej = lin0[j]
                if ej is not None and not ej['ok'] and (ej.get('r') or {}).get('status') == 'nejasno':
                    continue                                       # лист показывает две равные полосы — это не проём, верим листу
                if ej is not None and ej['ok'] and ej.get('q0') is not None:
                    dist = [abs(float((q - ei['q0'])[0] * d[1] - (q - ei['q0'])[1] * d[0])) for q in (ej['q0'], ej['q1'])]
                    if max(dist) > max(sts0[i].t_px / 4.0, 1.0):          # допуск смещения = max(t/4, 1 px листа)
                        continue                                   # на листе ступенька — верим листу
                st = sts0[j]
                q0 = ei['q0'] + d * float((st.p0 - ei['q0']) @ d)
                q1 = ei['q0'] + d * float((st.p1 - ei['q0']) @ d)
                new[j] = (i, {'ok': True, 'novoe': False, 'kt': ei['kt'], 'ugol': 0.0, 'q0': q0, 'q1': q1, 'nl': ei['nl'], 'r': {'status': 'prodolzhenie', 'ot': ids[i], 'dolya': 0.0, 'cena': 0.0}})
        if not new:
            break
        for j, (i, e) in new.items():
            prod[j] = i
            lin0[j] = e
            carriers.add(j)
    return prod


def _v_polose(dt, st, s, RS):
    """стена на листе «в полосе» — как судья мерки: линия найдена и стена на ней, либо отход концов ≤ 0,5 толщины полосы (kt измеряется заново — как у судьи)."""
    r = _pl().nayti_liniyu(dt, st, s, RS, None)
    if r.get('status') in ('net_linii', 'korotkaya', 'zamorozhena') or 'kt' not in r:
        return False
    return r.get('status') == 'na_linii' or max(abs(float(r['da'])), abs(float(r['db']))) <= 0.5 * st.t_px * float(r['kt'])


def _spornye_uzly(X, cent, idx, n, ids, plan, li, k, fit, dt, RS0, R, posl, uv_k, typ, wcm, J, c, s, net, tcm, kts, ref, rooms0, rooms_idx, lin_last, sv, Jinv, ne_trogat=()):
    """второй проход (совет № 3 § 1 п. 3–4, «спорный узел»): стены с найденной линией, не вставшие в полосу после решения, — их узлы, где линии стыкующихся стен расходятся (ступенька на листе), получают вариант
    «узел посередине между линиями» (закрепляется в среднем проекций начального положения узла на найденные линии стен узла). Вариант принимается, только если число стен в полосе выросло, ни одна не выпала,
    защищённые не ухудшились, проверки чисты; иначе — исходное решение (в журнале — причина). Проверка «в полосе» — фиксированные признаки pv_prov_* (не оптимизатор)."""
    RSv = dict(RS0, pl_ugol_grad=float(R['pv_prov_ugol_grad']), pl_dolya_min=float(R['pv_prov_dolya_min']), pl_cena_max_px=float(R['pv_prov_cena_px']))
    sts1, _k, _t, _s = _stena_na(_plan_s_uzlami(plan, li, idx, X, k), li, fit, RS0)
    v1 = [_v_polose(dt, st, s, RSv) for st in sts1]
    bad = [i for i in range(n) if not v1[i] and i not in uv_k and i not in net and lin_last[i] is not None and lin_last[i]['ok'] and ids[i] not in R['_zapret'] and ids[i] not in R.get('_polye', ())]
    if not bad:
        return X
    tol = float(R['pv_uv_nesovp_cm'])
    typ2 = dict(typ)
    uzly = {}
    for i in bad:
        for e in (0, 1):
            j = idx[(i, e)]
            if j in uzly or j in ne_trogat or (j in typ2 and typ2[j][0] == 'fix'):
                continue
            pts = []
            for q in range(n):
                if j in (idx[(q, 0)], idx[(q, 1)]) and lin_last[q] is not None and lin_last[q]['ok']:
                    A, u = _linii_cm(lin_last[q], Jinv, c)
                    pts.append((A, u))
            if len(pts) < 2:
                continue
            gap = max(float(np.hypot(*((a[0] + a[1] * float((cent[j] - a[0]) @ a[1])) - (b[0] + b[1] * float((cent[j] - b[0]) @ b[1]))))) for a in pts for b in pts)
            if gap > tol:                                           # узел — точка с наименьшей суммой квадратов расстояний до линий стен узла (для двух параллельных — посередине)
                M = 1e-3 * np.eye(2)
                rhs = 1e-3 * cent[j]
                for A, u in pts:
                    Pn = np.eye(2) - np.outer(u, u)
                    M = M + Pn
                    rhs = rhs + Pn @ A
                uzly[j] = np.linalg.solve(M, rhs)
    if not uzly:
        return X
    for j, P in uzly.items():
        typ2[j] = ('fix', P)
    X0, sts_l, lin_l, pary = posl
    X2, _info = _reshit(X0, cent, idx, n, sts_l, lin_l, uv_k, typ2, wcm, J, c, s, R, pary, net)
    sv['spornyh_uzlov_proba'] = sv.get('spornyh_uzlov_proba', 0) + len(uzly)
    otk = sv.setdefault('spornye_otkaz', [])
    cul, _why = _proverki(wcm, X2, idx, n, rooms0, rooms_idx, cent, R, lambda P: _warp(P, cent, X2), tcm)
    if cul:
        otk.append('проверки: %s' % [ids[i] for i in cul])
        return X
    sts2, _k, _t, _s = _stena_na(_plan_s_uzlami(plan, li, idx, X2, k), li, fit, RS0)
    v2 = [_v_polose(dt, st, s, RSv) for st in sts2]
    if any(v1[i] and not v2[i] for i in range(n)) or sum(v2) <= sum(v1):
        for i in bad:
            rr = _pl().nayti_liniyu(dt, sts2[i], s, RSv, None)
            otk.append('%s после варианта: %s' % (ids[i], {q_: (round(rr[q_], 2) if isinstance(rr.get(q_), float) else rr.get(q_)) for q_ in ('status', 'da', 'db', 'ugol_grad', 'dolya', 'kt') if q_ in rr}))
        otk.append('узлы варианта: %s' % {int(j): [round(float(v_), 1) for v_ in (X2[j] - cent[j])] for j in uzly})
        otk.append('в полосе %d→%d, выпали %s, встали %s (хотели %s)' % (sum(v1), sum(v2), [ids[i] for i in range(n) if v1[i] and not v2[i]], [ids[i] for i in range(n) if v2[i] and not v1[i]], [ids[i] for i in bad]))
        return X
    ocn2 = _ocenka(dt, sts2, kts, RS0)
    for i, rf in ref.items():
        if ocn2[i] is None or (rf[2] == 'уверенная' and i not in uv_k):
            continue
        if (rf[1] - ocn2[i][1] > float(R['pv_uhud_dolya'])) or (ocn2[i][0] - rf[0] > float(R['pv_uhud_cena_px'])):
            otk.append('ухудшена защищённая %s' % ids[i])
            return X
    sv['spornyh_uzlov_prinyato'] = sv.get('spornyh_uzlov_prinyato', 0) + len(uzly)
    sv['spornye_stat'] = sv.get('spornye_stat', []) + [{'uzly': sorted(int(j) for j in uzly), 'steny': [ids[i] for i in bad], 'v_polose': [sum(v1), sum(v2)]}]
    return X2


def _povorot_sten(wcm, X, idx, stena):
    """поворот стены после подгонки против вектора, рад (−π…π)."""
    a = wcm[stena][1] - wcm[stena][0]
    b = X[idx[(stena, 1)]] - X[idx[(stena, 0)]]
    d = math.atan2(b[1], b[0]) - math.atan2(a[1], a[0])
    return (d + math.pi) % (2 * math.pi) - math.pi


def _bez_perekosa(X, cent, idx, n, m, wcm, lin, uv, net, pinned, isklyuch, s, ids, rooms0, rooms_idx, tcm, RP, sv, Jinv=None, c=None):
    """прямая стена вектора остаётся прямой (T-20261203-14i; №5, L17, L01 балкон). Прямые (оси семейства 0/90°, ≤ pv_para_ishod_grad) стены, повернувшиеся после подгонки против общего поворота
    квартиры больше чем на pv_kos_grad (и конец ушёл вбок дальше pv_kos_px), выпрямляются: все узлы одной прямой цепи получают общую поперечную координату. Её дают узлы стен с найденной
    полосой (уверенные — втрое весомее); узлы, прибитые откатом, и узлы стен без полосы («на листе нет», балкон) почти не голосуют — идут за соседями с прежними длинами.
    Не трогаем: настоящие косые (не в семействе, исключения, подтверждённое новое направление, цепочки по гребню), и наклон, который есть на самом листе — стена лежит обоими концами на своей
    найденной линии с долей ≥ pv_kos_svoj_dolya (L10, стена балкона). Новое пересечение / порча комнаты от выпрямления — цепь остаётся как была."""
    if n < 1:
        return X
    L = np.array([float(np.hypot(*(wcm[i][1] - wcm[i][0]))) for i in range(n)])
    phi = np.array([math.atan2(*(wcm[i][1] - wcm[i][0])[::-1]) for i in range(n)])
    z = np.sum(L * np.exp(4j * phi))
    f0 = math.atan2(z.imag, z.real) / 4.0
    dev = np.abs((np.degrees(phi - f0) + 45.0) % 90.0 - 45.0)
    fam = [i for i in range(n) if dev[i] <= float(RP['pv_para_ishod_grad']) and L[i] > 1e-6]
    if not fam:
        return X
    rot = np.array([_povorot_sten(wcm, X, idx, i) for i in fam])
    o = np.argsort(rot)
    cw = np.cumsum(L[fam][o])
    theta = float(rot[o][int(np.searchsorted(cw, cw[-1] / 2.0))])
    lim = math.radians(float(RP['pv_ugol_obshchij_grad']))
    theta = max(-lim, min(lim, theta))
    chlen = [i for i in fam if i not in isklyuch]
    os_ = {i: (1 if abs(math.cos(phi[i] - f0)) > abs(math.sin(phi[i] - f0)) else 0) for i in range(n)}          # какую координату узлов стена держит равной
    kosye = []
    for i in chlen:
        d = _povorot_sten(wcm, X, idx, i) - theta
        d = (d + math.pi) % (2 * math.pi) - math.pi
        bok = abs(math.sin(d)) * float(np.hypot(*(X[idx[(i, 1)]] - X[idx[(i, 0)]]))) * s
        if abs(math.degrees(d)) > float(RP['pv_kos_grad']) and bok > float(RP['pv_kos_px']):
            kosye.append(i)
    Ji = np.eye(2) if Jinv is None else Jinv
    c0 = np.zeros(2) if c is None else c

    def na_svoej_linii(i):                        # наклон есть на листе, а не выдуман подгонкой
        e = lin[i]
        if e is None or not e['ok'] or e.get('q1') is None or i in net or float(e['r'].get('dolya') or 0.0) < float(RP['pv_kos_svoj_dolya']):
            return False
        A, u = _linii_cm(e, Ji, c0)
        nl = np.array([-u[1], u[0]])
        return all(abs(float((X[idx[(i, k)]] - A) @ nl)) * s <= float(RP['pv_kos_px']) for k in (0, 1))
    svoi = {i for i in kosye if na_svoej_linii(i)}
    kosye = [i for i in kosye if i not in svoi]
    chlen = [i for i in chlen if i not in svoi]
    if not kosye:
        return X

    def osi(a):
        return np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])
    A, A0 = osi(f0 + theta), osi(f0)
    U = X @ A.T
    zhest = sorted(_zhestkie(wcm, idx, ids, RP.get('_zapret') or ()))
    D0 = np.array([A0 @ (wcm[i][1] - wcm[i][0]) for i in range(n)])
    gruppy = []                                    # (k, {узлы}, [стены цепи])
    for k in (0, 1):
        otec = list(range(m))

        def koren(j):
            while otec[j] != j:
                otec[j] = otec[otec[j]]
                j = otec[j]
            return j
        steny = [i for i in chlen if os_[i] == k]
        for i in steny:
            otec[koren(idx[(i, 0)])] = koren(idx[(i, 1)])
        for r in sorted({koren(idx[(i, 0)]) for i in kosye if os_[i] == k}):
            gruppy.append((k, {j for j in range(m) if koren(j) == r}, [i for i in steny if koren(idx[(i, 0)]) == r]))

    def reshit(vzyatye):
        V = U.copy()
        for k in (0, 1):
            g_ = [g for g in vzyatye if g[0] == k]
            if not g_:
                continue
            nom = {j: q for q, g in enumerate(g_) for j in g[1]}
            rows, rhs = [], []
            s_oporoj = set()                      # цепи, у которых положение задано листом
            for q, (_k, uzly, steny) in enumerate(g_):
                # ровные отрезки прямой с найденной линией решают, где она стоит; кривые не голосуют (№5: косой отрезок тянул хорошую стену на грань).
                # Медиана по длинам, а не среднее: стена встаёт на одну из настоящих линий, не между ними
                rovnye = sorted((float((U[idx[(i, 0)], k] + U[idx[(i, 1)], k]) / 2.0), float(L[i]) * min(1.0, max(0.3, float(lin[i]['r'].get('dolya') or 0.0))))
                                for i in steny if i not in kosye and i not in net and lin[i] is not None and lin[i]['ok'])
                tverdye = [float(U[j, k]) for j in sorted(uzly) if j in zhest]
                if tverdye:                       # в цепи узел стены человека — прямая идёт через него
                    row = np.zeros(len(g_))
                    row[q] = 1000.0
                    rows.append(row)
                    rhs.append(1000.0 * float(np.median(tverdye)))
                    s_oporoj.add(q)
                    continue
                if rovnye:
                    nakop = np.cumsum([w for _v, w in rovnye])
                    row = np.zeros(len(g_))
                    row[q] = 100.0
                    rows.append(row)
                    rhs.append(100.0 * rovnye[int(np.searchsorted(nakop, nakop[-1] / 2.0))][0])
                    s_oporoj.add(q)
                    continue
                for j in sorted(uzly):
                    # узел угла с чужой найденной стеной (угол дома у балкона) надёжнее свободного конца
                    w = 0.1 if j not in pinned and any(j in (idx[(i, 0)], idx[(i, 1)]) and lin[i] is not None and lin[i]['ok'] and i not in net for i in range(n)) else 0.01
                    for i in steny:
                        e = lin[i]
                        if j in (idx[(i, 0)], idx[(i, 1)]) and e is not None and e['ok'] and i not in net and j not in pinned:
                            w = max(w, min(1.0, max(0.3, float(e['r'].get('dolya') or 0.0))) * (3.0 if i in uv else 1.0))
                            s_oporoj.add(q)          # все отрезки кривые, но линия на листе есть
                    row = np.zeros(len(g_))
                    row[q] = math.sqrt(w)
                    rows.append(row)
                    rhs.append(math.sqrt(w) * U[j, k])
            wl = math.sqrt(float(RP['pv_kos_ves_dlina']))
            for i in range(n):                    # длины поперечных стен: узлы без поддержки листа идут за соседями
                a, b = idx[(i, 0)], idx[(i, 1)]
                if os_[i] == k or i not in fam or (a not in nom and b not in nom) or (a in nom and b in nom and nom[a] == nom[b]):
                    continue
                if all(nom[j] in s_oporoj for j in (a, b) if j in nom):
                    continue                          # цепь с опорой на листе длиной не тянем
                row = np.zeros(len(g_))
                prav = float(D0[i, k])
                if b in nom:
                    row[nom[b]] += 1.0
                else:
                    prav -= float(U[b, k])
                if a in nom:
                    row[nom[a]] -= 1.0
                else:
                    prav += float(U[a, k])
                rows.append(row * wl)
                rhs.append(prav * wl)
            val = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)[0]
            for q, (_k, uzly, _s) in enumerate(g_):
                for j in uzly:
                    V[j, k] = val[q]
        V[zhest] = U[zhest]
        return V @ A

    def vinovnye(Y):
        return set(_proverki(wcm, Y, idx, n, rooms0, rooms_idx, cent, RP, lambda P: _warp(P, cent, Y), tcm)[0])
    bylo = vinovnye(X)
    vzyatye = list(gruppy)
    otbrosheno = []
    Y = X
    while vzyatye:
        Y = reshit(vzyatye)
        novye = vinovnye(Y) - bylo
        if not novye:
            break
        uz = {idx[(i, e)] for i in novye for e in (0, 1)}
        plohie = [g for g in vzyatye if g[1] & uz] or vzyatye
        otbrosheno += [[ids[i] for i in g[2]] for g in plohie]
        vzyatye = [g for g in vzyatye if g not in plohie]
        Y = X
    sv.setdefault('perekos', []).append({'kosye': [ids[i] for i in kosye], 'vypryamleny': [[ids[i] for i in g[2]] for g in vzyatye], 'otbrosheno': otbrosheno,
                                         'obshchij_povorot_grad': round(math.degrees(theta), 2)})
    return Y


def _razryvy_stena(dt, st, kt, Lcm, RS, RP):
    """правило 3: разрывы листа вдоль стены в её нынешнем положении — участки ≥ pv_razryv_dlina_cm, где доля чернил на полосе < pv_razryv_dolya (оба края полосы на чернилах, с допуском поперёк
    max(1,5 px, t/4)); края участка обрезаются по чернилам (нарисованное полотно двери в разрыве не мешает). → [(от, до)] в см вдоль стены от её начала."""
    PL = _pl()
    step_px = max(1.0, float(RS['pl_shag_px']) / 2.0)
    N = max(int(st.L * 0.92 / step_px), 8)
    t = np.linspace(0.04, 0.96, N)
    px = st.p0[0] + (st.p1[0] - st.p0[0]) * t
    py = st.p0[1] + (st.p1[1] - st.p0[1]) * t
    tpx = st.t_px * kt
    tol = max(1.5, tpx / 4.0)
    both = np.zeros(N, bool)
    for sh in np.linspace(-tol, tol, 5):
        ok = np.ones(N, bool)
        for q in (-0.5, 0.5):
            v = PL._bilinear(dt, px + st.n[0] * (tpx * q + sh), py + st.n[1] * (tpx * q + sh))
            ok &= v <= 1.8
        both |= ok
    step = Lcm * 0.92 / N
    W = max(3, int(round(float(RP['pv_razryv_dlina_cm']) / step)))
    if N < W:
        return []
    c = np.convolve(both.astype(float), np.ones(W) / W, mode='valid')
    flag = np.zeros(N, bool)
    for k in np.where(c < float(RP['pv_razryv_dolya']))[0]:
        flag[k:k + W] = True
    out, i = [], 0
    while i < N:
        if flag[i]:
            j = i
            while j + 1 < N and flag[j + 1]:
                j += 1
            a, b = i, j
            while a < b and both[a]:
                a += 1
            while b > a and both[b]:
                b -= 1
            if (b - a + 1) * step >= 0.8 * float(RP['pv_razryv_dlina_cm']):
                pos = lambda q: (0.04 + 0.92 * q / (N - 1)) * Lcm      # noqa: E731
                out.append((pos(a) - step / 2.0, pos(b) + step / 2.0))
            i = j + 1
        else:
            i += 1
    return out


def _sopostavit_proemy(gaps, opens, Lcm, RP):
    """проёмы вектора стены (от, ширина) ↔ разрывы листа: совпавшие (перекрытие ≥ половины меньшего) остаются; несовпавший проём — к ближайшему несовпавшему разрыву, если сдвиг центра ≤ max(ширина, pv_razryv_sdvig_min_cm).
    → ({индекс проёма: новое смещение}, [индексы проёмов, до разрыва которых дальше допуска], число проёмов без разрыва на листе)."""
    def ov(a0, a1, b0, b1):
        return max(0.0, min(a1, b1) - max(a0, b0))
    mo, mg = set(), set()
    for k, (o, w) in enumerate(opens):
        for q, (a, b) in enumerate(gaps):
            if ov(o, o + w, a, b) >= 0.5 * min(w, b - a):
                mo.add(k)
                mg.add(q)
    free_o = [k for k in range(len(opens)) if k not in mo]
    free_g = [q for q in range(len(gaps)) if q not in mg]
    pairs = sorted((abs(opens[k][0] + opens[k][1] / 2.0 - (gaps[q][0] + gaps[q][1]) / 2.0), k, q) for k in free_o for q in free_g)
    sdv, far, uo, ug = {}, [], set(), set()
    for dist, k, q in pairs:
        if k in uo or q in ug:
            continue
        uo.add(k)
        ug.add(q)
        w = opens[k][1]
        if dist <= max(w, float(RP['pv_razryv_sdvig_min_cm'])):
            sdv[k] = max(0.0, min(Lcm - w, (gaps[q][0] + gaps[q][1]) / 2.0 - w / 2.0))
        else:
            far.append(k)
    return sdv, far, len([k for k in free_o if k not in uo])


def _razryvy(dt, sts, kts, ocn, ok_steny, opens, RS, RP):
    """правило 3 по всем подтверждённым стенам (ok_steny, на их месте доля чернил ≥ pv_razryv_podtv_dolya): → ({(стена, номер проёма на стене): новое смещение, см}, {стены, у которых проём не достать до разрыва},
    {стена: число проёмов на сплошной линии})."""
    sdv, daleko, sploshnoj = {}, set(), {}
    for i in ok_steny:
        if ocn[i] is None or ocn[i][1] < float(RP['pv_razryv_podtv_dolya']):
            continue
        op = opens.get(i) or []
        gaps = _razryvy_stena(dt, sts[i], kts[i], sts[i].Lcm, RS, RP)
        if not gaps and not op:
            continue
        s_, far, nosp = _sopostavit_proemy(gaps, op, sts[i].Lcm, RP)
        for k, v in s_.items():
            sdv[(i, k)] = v
        if far:
            daleko.add(i)
        if nosp:
            sploshnoj[i] = nosp
    return sdv, daleko, sploshnoj


def _pary(wcm, idx, n, RP, lin_novoe):
    """пары стен, у которых у вектора параллель/перпендикуляр (≤ pv_para_ishod_grad): стыкующиеся; пары со стеной нового направления не берём."""
    out = []
    lim = math.radians(float(RP['pv_para_ishod_grad']))
    for i in range(n):
        for j in range(i + 1, n):
            if i in lin_novoe or j in lin_novoe:
                continue
            sh = {idx[(i, 0)], idx[(i, 1)]} & {idx[(j, 0)], idx[(j, 1)]}
            if not sh:
                continue
            ui = wcm[i][1] - wcm[i][0]
            uj = wcm[j][1] - wcm[j][0]
            ni, nj = float(np.hypot(*ui)), float(np.hypot(*uj))
            if ni < 1e-6 or nj < 1e-6:
                continue
            cr = abs(ui[0] * uj[1] - ui[1] * uj[0]) / (ni * nj)
            dt_ = abs(float(ui @ uj)) / (ni * nj)
            if cr <= math.sin(lim):
                out.append((i, j, 'par', float(RP['pv_ves_para'])))
            elif dt_ <= math.sin(lim):
                out.append((i, j, 'perp', float(RP['pv_ves_para'])))
    return out


def _storozh_komnaty(P0, P1, t_cm, RP):
    """сторож комнаты (ответ 149 § 2): → (расхождение противоположных стен, град; остаток аффинной карты, см; допуск остатка, см). Комната плохая, если расхождение > pv_komn_par_grad или остаток > допуска.
      (1) противоположные стены комнаты, параллельные у вектора (до подгонки ≤ pv_komn_par0_grad, обе длиннее pv_komn_dlina_cm), после подгонки расходятся не больше pv_komn_par_grad;
      (2) остаток углов комнаты от лучшей аффинной карты вектор→итог (6 чисел, по ВСЕМ углам: Г-образные и треугольные тоже) не больше pv_komn_ost_t × толщина стены."""
    P0, P1 = np.asarray(P0, float), np.asarray(P1, float)
    m = len(P0)
    e0 = np.roll(P0, -1, axis=0) - P0
    e1 = np.roll(P1, -1, axis=0) - P1
    L0 = np.hypot(e0[:, 0], e0[:, 1])
    L1 = np.hypot(e1[:, 0], e1[:, 1])
    dmin = float(RP['pv_komn_dlina_cm'])
    razh = 0.0
    for a in range(m):
        for b in range(a + 1, m):
            if L0[a] < dmin or L0[b] < dmin or L1[a] < 1e-6 or L1[b] < 1e-6:
                continue
            c0 = float(e0[a] @ -e0[b]) / (L0[a] * L0[b])                              # противоположные: направления против друг друга
            if math.degrees(math.acos(max(-1.0, min(1.0, c0)))) > float(RP['pv_komn_par0_grad']):
                continue
            c1 = float(e1[a] @ -e1[b]) / (L1[a] * L1[b])
            razh = max(razh, math.degrees(math.acos(max(-1.0, min(1.0, c1)))))
    A = np.hstack([P0, np.ones((m, 1))])
    M, *_ = np.linalg.lstsq(A, P1, rcond=None)
    ost = float(np.max(np.hypot(*(A @ M - P1).T))) if m > 3 else 0.0
    return razh, ost, float(RP['pv_komn_ost_t']) * float(t_cm)


def _proverki(wcm0, X, idx, n, rooms0, rooms_idx, cent0, RP, warp, tcm=None):
    """геометрия после: → (виновные индексы стен, причина) или ([], None)."""
    cul, why = set(), []
    seg0 = [(wcm0[i][0], wcm0[i][1]) for i in range(n)]
    seg1 = [(X[idx[(i, 0)]], X[idx[(i, 1)]]) for i in range(n)]
    for i in range(n):
        L0 = float(np.hypot(*(seg0[i][1] - seg0[i][0])))
        L1 = float(np.hypot(*(seg1[i][1] - seg1[i][0])))
        if L0 >= float(RP['pv_dlina_min_cm']) and (L1 < float(RP['pv_shodka_dolya']) * L0 or L1 < float(RP['pv_dlina_min_cm']) * 0.5):
            cul.add(i)
            why.append('схлопнута %d' % i)
    for i in range(n):
        for j in range(i + 1, n):
            if {idx[(i, 0)], idx[(i, 1)]} & {idx[(j, 0)], idx[(j, 1)]}:
                continue
            mg = float(RP['pv_peresech_cm']) + (float(RP.get('pv_peresech_t', 0.0)) * max(tcm[i], tcm[j]) if tcm is not None else 0.0)       # допуск «зашёл за чужую ось» = см + доля толщины
            if _seg_cross(seg1[i][0], seg1[i][1], seg1[j][0], seg1[j][1], mg) and not _seg_cross(seg0[i][0], seg0[i][1], seg0[j][0], seg0[j][1], mg):
                cul.update((i, j))
                why.append('пересекаются %d–%d' % (i, j))
    for ri, (P0, ids_) in enumerate(zip(rooms0, rooms_idx)):
        if ids_ is None:
            continue
        P1 = np.array(warp(P0), float)
        for ii, q in enumerate(ids_):
            if q is not None:
                P1[ii] = X[q]
        a0, a1 = _poly_area(P0), _poly_area(P1)
        per = float(np.sum(np.hypot(*(P0 - np.roll(P0, -1, axis=0)).T)))
        dop_a = float(RP['pv_ploshchad_dop']) * abs(a0) + float(RP['pv_kontur_sdvig_cm']) * per     # допуск площади: доля + полоса вдоль периметра шириной «сдвиг стены»
        razh, ost, ost_dop = _storozh_komnaty(P0, P1, float(np.median(tcm)) if tcm else float(RP['pv_komn_t_cm']), RP) if RP.get('pv_pryamye_ugly') and RP.get('pv_storozh_komnaty', True) and not (set(q for q in ids_ if q is not None) & RP.get('_isk_uzly', set())) else (0.0, 0.0, 1e9)     # комната с настоящей косой (исключение) — угол ей не ставим в вину
        bad = (not _poly_simple(P1)) or (a0 * a1 <= 0) or abs(abs(a1) - abs(a0)) > dop_a or razh > float(RP['pv_komn_par_grad']) or ost > ost_dop
        if bad:
            why.append('контур комнаты %d (простой %s, площадь %.2f, противоположные стены расходятся %.1f°, остаток аффинной карты %.1f см при допуске %.1f)' % (ri, _poly_simple(P1), a1 / (a0 or 1.0), razh, ost, ost_dop))
            mv = [(float(np.hypot(*(X[q] - cent0[q]))), q) for q in ids_ if q is not None]
            for _d, q in sorted(mv, reverse=True)[:2]:
                for i in range(n):
                    if q in (idx[(i, 0)], idx[(i, 1)]):
                        cul.add(i)
    return sorted(cul), ('; '.join(why) if why else None)


def _ocenka(dt, sts, kts, RS):
    """переоценка на растре: для каждой стены (цена px, доля чернил у обоих краёв) на её собственном месте, толщина = измеренная × kt; None — стена слишком короткая для оценки."""
    PL = _pl()
    out = []
    for st, kt in zip(sts, kts):
        if len(st.t) < 5:
            out.append(None)
            continue
        c, d = PL._cena(dt, st, np.array([0.0]), np.array([0.0]), st.t_px * kt, float(RS['pl_cap_px']))
        out.append((float(c[0, 0]), float(d[0, 0])))
    return out


def _dolya_dlina_a(pa, fa, g):
    """«А положил квартиру на её место»: доля ДЛИНЫ стен итога А, стоящих на своей линии листа (судья — `nayti_liniyu` по правилам пластилина, привязка А). Короткие и без линии — в знаменателе, не в числителе."""
    PL = _pl()
    RSd = dict(PL.load_rules(), vkl_plastilin=True)
    dt = PL._dt(g)
    k, topx, s, geo = PL._geo(pa, fa, RSd)
    vse = na = 0.0
    for _li, walls, wcm, opens in geo:
        for i, w in enumerate(walls):
            st = PL._Stena(w, wcm[i], opens.get(i), topx, s, k, RSd)
            vse += float(st.Lcm)
            if PL.nayti_liniyu(dt, st, s, RSd).get('status') == 'na_linii':
                na += float(st.Lcm)
    return na / vse if vse > 0 else 0.0


def _polozhenie(plan, fit):
    """положение плана на листе: (центр стен в px, поворот привязки в градусах, px на см)."""
    PL = _pl()
    RSd = PL.load_rules()
    k, topx, s, geo = PL._geo(plan, fit, RSd)
    mid = [(np.asarray(wc[0], float) + np.asarray(wc[1], float)) / 2.0 for _li, walls, wcm, _o in geo for wc in wcm]
    if not mid:
        return None
    J, c = _affine(topx)
    return np.asarray(topx(np.mean(mid, axis=0)[None, :]), float).reshape(-1)[:2], math.degrees(math.atan2(J[1, 0], J[0, 0])), float(s)


def _a_protivorechit_chamfer(plan, fit, pa, fa, R):
    """положение А против уверенного chamfer: → (противоречит?, центры разошлись м, поворот разошёлся град)."""
    a, c = _polozhenie(pa, fa), _polozhenie(plan, fit)
    if a is None or c is None:
        return False, None, None
    dm = float(np.hypot(*(a[0] - c[0]))) / max(c[2], 1e-9) / 100.0
    da = abs((a[1] - c[1] + 180.0) % 360.0 - 180.0)
    return (dm >= float(R['pv_a_centr_m']) or da > float(R['pv_a_ugol_grad'])), round(dm, 2), round(da, 2)


def _start(plan, g, fit, R, start):
    """правило 4 (совет 148 § 4, ответ 149 § 1, 3): откуда стартует подгонка. start = {'plan_a': план после А | None, 'fit_a': привязка А | None, 'najdena': квартира найдена chamfer'ом, 'dolya_dlina_a': необязательно — готовая доля}.
    → (рабочий план, рабочая привязка, правила, запись для журнала). Без start — режим 'obychnyj'.
      • А принят (≥ pv_a_dolya_dlina ДЛИНЫ стен А «на линии» И положение А не противоречит уверенному chamfer: центры < pv_a_centr_m, поворот ≤ pv_a_ugol_grad) → старт с итога А и его привязки,
        стены «на линии» у А — уверенные (закреплены своей линией);
      • иначе квартира найдена chamfer'ом → от chamfer (план и привязка как переданы);
      • иначе — как обычно: допуск по стене (pv_tol_sopernica_k), поворот > pv_ugol_podtv_grad — только при подтверждённой полосе. Лёгкого режима по листу нет."""
    if not start:
        return plan, fit, R, {'rezhim': 'obychnyj'}
    pa, fa = start.get('plan_a'), start.get('fit_a')
    inf = {'plan_a': pa is not None, 'najdena': bool(start.get('najdena'))}
    if pa is not None and R.get('pv_a_start', True):
        dl = start.get('dolya_dlina_a')
        dl = float(dl) if dl is not None else _dolya_dlina_a(pa, fa or fit, g)
        inf['dolya_dlina_a'] = round(dl, 3)
        prot = False
        if dl >= float(R['pv_a_dolya_dlina']) and start.get('najdena'):
            prot, dm, dg = _a_protivorechit_chamfer(plan, fit, pa, fa or fit, R)
            inf['a_vs_chamfer'] = {'centry_m': dm, 'povorot_grad': dg, 'protivorechit': bool(prot)}
        if dl >= float(R['pv_a_dolya_dlina']) and not prot:
            return pa, (fa or fit), dict(R, _ot_a=True), dict(inf, rezhim='ot_a')
    if start.get('najdena'):
        return plan, fit, R, dict(inf, rezhim='ot_chamfer')
    return plan, fit, R, dict(inf, rezhim='obychnyj')


def podgonka_vershin(plan, g, fit, R=None, Rp=None, bez=(), chasy=time.monotonic, start=None):
    """См. модуль. Rp — правила podtyazhka (не используются, сохранено для той же подписи, что у plastilin). bez — id стен, которые не трогаем. start — вход А и chamfer (правило 4, см. _start)."""
    R = R or load_rules()
    zh = {'steny': [], 'svodka': {'vsego': 0, 'uzlov': 0, 'iter': 0, 'stoit': 0, 'stala': 0, 'bez_polosy': 0, 'otkat': 0}, 'metriki': {}}
    if not vklyucheno(R):
        zh['svodka']['vyklyucheno'] = True
        return plan, zh
    import list_plana as LP
    LP.trebovat_prostuyu(fit, 'подгонка вершин')
    LP.trebovat_prostuyu((start or {}).get('fit_a'), 'подгонка вершин, привязка сайта')
    plan, fit, R, zh['svodka']['start'] = _start(plan, g, fit, R, start)
    t0 = chasy()
    srok_s = float(R.get('pv_srok_s') or 0.0)

    def srok(chto):
        if srok_s > 0 and chasy() - t0 > srok_s:
            raise SrokIstek(chto)
    try:
        p2 = _telo(plan, g, fit, R, bez, zh, srok, chasy)
    except SrokIstek as e:
        sv = dict(zh['svodka'])
        sv.update(srok_istek=True, srok_s=srok_s, proshlo_s=round(chasy() - t0, 1), etap=str(e), otkat_celikom=True)
        return plan, {'steny': [], 'svodka': sv, 'srok_istek': True, 'metriki': {}}
    zh['svodka']['sekund'] = round(chasy() - t0, 1)
    return p2, zh


def _telo(plan, g, fit, R, bez, zh, srok, chasy):
    PL = _pl()
    RS0 = _poisk_pravila(R)
    dt = PL._dt(g)
    k = PL.UNIT.get(plan.get('units', 'cm'), 1.0)
    plan1 = plan
    R = dict(R, _zapret=set(bez or ()))
    sv = zh['svodka']
    sv['sek'] = {'poisk0': 0.0, 'reshenie': 0.0, 'proverki': 0.0, 'metriki': 0.0}
    for li, lv in enumerate(plan.get('levels') or []):
        k_, topx, s, geo = PL._geo(plan, fit, RS0)
        _l, walls, wcm, opens = next(x for x in geo if x[0] == li)
        n = len(walls)
        if n < 3:
            continue
        sts0 = [PL._Stena(w, wcm[i], opens.get(i), topx, s, k_, RS0) for i, w in enumerate(walls)]
        J, c = _affine(topx)
        Jinv = np.linalg.inv(J)
        cent, idx = _uzly(wcm, float(R['pv_uzel_cm']))
        m = len(cent)
        ids = [w.get('id') for w in walls]
        for j, p_ in _zhestkie(wcm, idx, ids, R['_zapret']).items():          # правка человека: узел — ровно конец его стены, не среднее группы
            cent[j] = p_
        pinned = {idx[(i, e)] for i in range(n) if ids[i] in R['_zapret'] for e in (0, 1)}
        rooms0, rooms_idx = [], []
        for r in lv.get('rooms') or []:
            P = np.array(r.get('polygon') or [], float).reshape(-1, 2) * k
            if len(P) < 3:
                rooms0.append(P)
                rooms_idx.append(None)
                continue
            ids_ = []
            for p in P:
                d = [float(np.hypot(*(cc - p))) for cc in cent]
                q = int(np.argmin(d))
                ids_.append(q if d[q] <= float(R['pv_uzel_cm']) else None)
            rooms0.append(P)
            rooms_idx.append(ids_)
        sv['vsego'] += n
        sv['uzlov'] += m
        s_dverju = {o.get('wall') for o in lv.get('openings') or [] if o.get('type') == 'door'}
        R['_dveri'] = {i for i in range(n) if ids[i] in s_dverju} if R.get('pv_dver_bez_naklona') else set()
        # 1. полосы один раз, с начального положения
        tt = chasy()
        srok('полосы, начальное положение')
        lin0 = _poisk(sts0, dt, s, RS0, R, srok, {i for i in range(n) if ids[i] not in R['_zapret']})
        sv['sek']['poisk0'] += chasy() - tt
        uv = {i for i in range(n) if _uverennaya(dt, sts0[i], lin0[i], RS0, R)}
        tcm0 = [float(st_.t_px) / s for st_ in sts0]
        ctx = {'R': R, 'dt': dt, 's': s, 'RS': RS0, 'ids': ids, 'wcm': wcm, 'idx': idx, 'sv': sv, 'zanyata': set(), 'vypr': set(), 'polye': set(), 'vidy': {}, 'vid_lista': None,
               'lim_ugol': float(R['pv_ugol_obshchij_grad'])}
        R['_polye'] = ctx['polye']                         # id стен с полой полосой (толщина вне ±60 %): судья «в полосе» второго прохода их не оценивает
        if R.get('pv_profil') or R.get('pv_isklyuchayushchee') or R.get('pv_pryamye_ugly'):
            srok('правила полос (профиль, исключающее назначение, прямые углы)')
            lin0 = _pravila_polosy(ctx, sts0, lin0, uv, RS0, nachalo=True)
            uv = {i for i in range(n) if _uverennaya(dt, sts0[i], lin0[i], RS0, R)}
        otr = _otrostki(n, idx, wcm, tcm0, lin0, uv, ids, R['_zapret'], R)          # п. 6: отросток без полосы и без поддержки листа — «на листе нет»
        for i in otr:
            lin0[i] = _bez_polosy('отросток: свободный конец, нет своей полосы и поддержки листа')
        uv -= otr
        sv['otrostki'] = sv.get('otrostki', []) + sorted(str(ids[i]) for i in otr)
        R['_isk_uzly'] = {idx[(i_, e_)] for i_ in ctx.get('isk', ()) for e_ in (0, 1)}      # узлы стен-исключений (настоящая косая): их комнаты сторожем угла не проверяются
        if R.get('_ot_a'):                                  # старт с итога А: стены «на линии» у А — уверенные, закреплены своей линией (совет 148 § 4)
            ota = {i for i in range(n) if lin0[i] is not None and lin0[i]['ok'] and lin0[i]['r'].get('status') == 'na_linii' and ids[i] not in R['_zapret']}
            sv['zakrepleno_a'] = sv.get('zakrepleno_a', 0) + len(ota)
            uv |= ota
        sv['uverennyh'] = sv.get('uverennyh', 0) + len(uv)
        kts = [(lin0[i]['kt'] if lin0[i] else 1.0) for i in range(n)]
        ocn0 = _ocenka(dt, sts0, kts, RS0)
        ref = {}                                         # эталон «не хуже»: уверенная — её линия; уже хорошая до шага — её прежнее место
        for i in range(n):
            if i in uv:
                e = lin0[i]
                c_, d_ = PL._cena(dt, sts0[i], np.array([float(e['r']['da'])]), np.array([float(e['r']['db'])]), sts0[i].t_px * e['kt'], float(RS0['pl_cap_px']))
                ref[i] = (float(c_[0, 0]), float(d_[0, 0]), 'уверенная')
            elif ocn0[i] is not None and ocn0[i][1] >= float(R['pv_zasch_dolya']) and ocn0[i][0] <= float(R['pv_zasch_cena_px']):
                ref[i] = (ocn0[i][0], ocn0[i][1], 'уже хорошая')
        prod = _prodolzhenie(n, idx, wcm, sts0, lin0, uv, ids, R['_zapret'], R)
        uv |= set(prod)
        sv['prodolzhenie'] = sv.get('prodolzhenie', 0) + len(prod)
        net = {i for i in range(n) if i not in uv and ids[i] not in R['_zapret'] and lin0[i] is not None and not lin0[i]['ok'] and lin0[i]['r'].get('dolya') is not None
               and float(lin0[i]['r']['dolya']) < float(R['pv_net_dolya']) and float(lin0[i]['r'].get('dolya0') or 0.0) < float(R['pv_net_dolya'])} | otr
        sv['na_liste_net'] = sv.get('na_liste_net', 0) + len(net)
        daleko0 = set()
        if R.get('pv_razryv'):                               # правило 3: расхождения проём↔разрыв, бывшие ДО подгонки, откатом группы не лечатся (стена не виновата)
            daleko0 = _razryvy(dt, sts0, kts, ocn0, [i for i in range(n) if lin0[i] is not None and lin0[i]['ok'] and i not in net], opens, RS0, R)[1]
        otkat = {}
        derzhim = set()                                  # откатанные стены, держащие прежнюю прямую (pv_otkat_pryamoj)
        krugov = int(R['pv_otkat_max']) * (2 if R.get('pv_otkat_pryamoj') else 1)          # сперва удержание прямой, не помогло — прежняя заморозка узлов
        dlc = [float(st_.Lcm) for st_ in sts0]
        tcm = [float(st_.t_px) * kts[i_] / s for i_, st_ in enumerate(sts0)]               # толщина полосы в см (измерена до подгонки)
        uv_last = set()
        lin_last = lin0
        uzko = set()                                     # стены, ищущие полосу во второй раз узко (откат группы → второй шанс)
        X = cent.copy()
        info = {}
        novoe_ids = set()
        for krug in range(krugov + 1):
            X = cent.copy()
            lin = list(lin0)
            uv_k, lin_cm, typ = _uderzhanie(m, idx, n, uv, lin0, Jinv, c, cent, pinned, dlc, tcm, R, derzhim)
            for it in range(int(R['pv_iter'])):
                srok('круг %d, итерация %d' % (krug, it))
                if it > 0:
                    RS = dict(RS0, plast_tol_m=float(R['pv_tol_m']) * float(R['pv_tol_dalee_dolya']))
                    cur = _plan_s_uzlami(plan, li, idx, X, k)
                    sts_c, _k, _t, _s = _stena_na(cur, li, fit, RS)
                    tt = chasy()
                    nov = _poisk(sts_c, dt, s, RS, R, srok, {i for i in range(n) if i not in uv_k and ids[i] not in R['_zapret']}, uzko)
                    sv['sek']['poisk0'] += chasy() - tt
                    lin = [lin0[i] if i in uv_k else nov[i] for i in range(n)]
                    if R.get('pv_profil') or R.get('pv_isklyuchayushchee') or R.get('pv_pryamye_ugly'):
                        lin = _pravila_polosy(ctx, sts_c, lin, uv_k, RS)
                    sts = sts_c
                else:
                    sts = sts0
                novoe = {i for i in range(n) if lin[i] and lin[i]['ok'] and lin[i]['novoe']}
                novoe_ids.update(ids[i] for i in novoe)
                pary = _pary(wcm, idx, n, R, {i for i in range(n) if ids[i] in novoe_ids} | net)
                tt = chasy()
                posl = (X.copy(), sts, list(lin), pary)
                Xn, info = _reshit(X, cent, idx, n, sts, lin, uv_k | derzhim, typ, wcm, J, c, s, R, pary, net)
                sv['sek']['reshenie'] += chasy() - tt
                shift = float(np.max(np.hypot(*(Xn - X).T))) if len(X) else 0.0
                X = Xn
                lin_last = lin
                sv['iter'] += 1
                if shift < float(R['pv_stop_cm']):
                    break
            tt = chasy()
            cul, why = _proverki(wcm, X, idx, n, rooms0, rooms_idx, cent, R, lambda P: _warp(P, cent, X), tcm)
            # переоценка на растре: ухудшение защищённой стены
            sts1, _k, _t, _s = _stena_na(_plan_s_uzlami(plan, li, idx, X, k), li, fit, RS0)
            ocn1 = _ocenka(dt, sts1, kts, RS0)
            uhud = []
            uv_last = uv_k
            for i, rf in ref.items():
                if ocn1[i] is None or (rf[2] == 'уверенная' and i not in uv_k):          # несущая прямая снята (откат или противоречие) — эталона «на линии» нет
                    continue
                if (rf[1] - ocn1[i][1] > float(R['pv_uhud_dolya'])) or (ocn1[i][0] - rf[0] > float(R['pv_uhud_cena_px'])):
                    uhud.append(i)
                    why = ((why + '; ') if why else '') + 'ухудшена %s %s (доля %.2f→%.2f, цена %.2f→%.2f)' % (rf[2], ids[i], rf[1], ocn1[i][1], rf[0], ocn1[i][0])
            if R.get('pv_razryv'):                           # правило 3: подгонка увела стену так, что проём вектора не достать до разрыва листа — откат группы этой стены
                ok_k = [i for i in range(n) if i not in net and lin_last[i] is not None and lin_last[i]['ok'] and ids[i] not in R['_zapret']]
                dal = _razryvy(dt, sts1, kts, ocn1, ok_k, opens, RS0, R)[1] - daleko0
                if dal:
                    why = ((why + '; ') if why else '') + 'проём не достаёт до разрыва листа: %s' % sorted(str(ids[i]) for i in dal)
                    uhud = list(uhud) + sorted(dal)
            cul = sorted(set(cul) | set(uhud))
            sv['sek']['proverki'] += chasy() - tt
            cul = [i for i in cul if not ({idx[(i, 0)], idx[(i, 1)]} <= pinned)]       # уже закреплённым в начальном положении откатывать нечего
            if not cul:
                break
            if krug >= krugov:
                sv['otkat_celikom'] = True
                sv['otkat_prichina'] = why
                X = cent.copy()
                break
            for i in cul:
                otkat[ids[i]] = why
                if R.get('pv_uzkij_prohod', True) and float(R.get('pv_povtor_tol_m') or 0.0) > 0.0 and i not in uzko and i not in uv_k and lin0[i] is not None and lin0[i]['ok'] and not lin0[i].get('uzko'):
                    en = _poisk(sts0, dt, s, RS0, R, srok, {i}, {i})[i]       # второй шанс: узкий допуск (0,30 м, ≤ 3°); не нашла — откат группы, как раньше
                    if en['ok']:
                        uzko.add(i)
                        lin0[i] = en
                        sv['povtor_uzko'] = sv.get('povtor_uzko', 0) + 1
                        continue
                if R.get('pv_otkat_pryamoj') and i not in derzhim and krug < int(R['pv_otkat_max']):
                    derzhim.add(i)                                       # совет 152 § 2: держать прежнюю прямую и решить ВСЁ заново, соседей не замораживать
                    continue
                pinned.update((idx[(i, 0)], idx[(i, 1)]))                # откат ГРУППЫ общих вершин: оба узла каждой виновной стены возвращаются, решение повторяется
            sv['otkat'] += len(cul)
        sv['reshenie'] = info
        if not sv.get('otkat_celikom') and R.get('pv_spornye_uzly'):
            X = _spornye_uzly(X, cent, idx, n, ids, plan, li, k, fit, dt, RS0, R, posl, uv_k | derzhim, typ, wcm, J, c, s, net, tcm, kts, ref, rooms0, rooms_idx, lin_last, sv, Jinv,
                              {idx[(i, e)] for i in derzhim for e in (0, 1)})
        sv['derzhim_pryamuyu'] = sv.get('derzhim_pryamuyu', []) + sorted(str(ids[i]) for i in derzhim)
        cep = {}
        if not sv.get('otkat_celikom'):
            srok('цепочки между якорями')
            X, cep = _cepochki(X, idx, n, m, ids, uv_k | derzhim, net, R['_zapret'], wcm, cent, dt, J, c, Jinv, plan, li, k, fit, kts, RS0, R, rooms0, rooms_idx, tcm, sv, lin0)
            ctx['cepochka'] = cep
        if R.get('pv_bez_perekosa') and not sv.get('otkat_celikom'):          # прямая стена вектора остаётся прямой (T-20261203-14i)
            isklyuch = set(ctx.get('isk', ())) | {i for i in range(n) if ids[i] in novoe_ids or cep.get(i) == 'grebeny' or ids[i] in R['_zapret']}
            X = _bez_perekosa(X, cent, idx, n, m, wcm, lin_last, uv_last, net, pinned, isklyuch, s, ids, rooms0, rooms_idx, tcm, R, sv, Jinv, c)
        if R.get('pv_styk_seredina') and not sv.get('otkat_celikom'):          # конец стены на середине другой не теряется (T-20261203-14x)
            def narush(Y):
                return set(_proverki(wcm, Y, idx, n, rooms0, rooms_idx, cent, R, lambda P: _warp(P, cent, Y), tcm)[0])
            bylo_pl = narush(X)
            X, sshity, ne_sshity = sshit_styki(cent, X, idx, n, tcm, R, ids, R['_zapret'], lambda Y: bool(narush(Y) - bylo_pl))
            sv.setdefault('styki_sshity', []).extend(sshity)
            sv.setdefault('styki_ne_sshity', []).extend(ne_sshity)
        move = float(np.max(np.hypot(*(X - cent).T))) if len(X) else 0.0
        proemy = []
        if R.get('pv_razryv') and not sv.get('otkat_celikom'):          # правило 3: проёмы вектора — к разрывам листа (подтверждённые стены, итоговое положение)
            sts_f, _k, _t, _s = _stena_na(_plan_s_uzlami(plan, li, idx, X, k), li, fit, RS0)
            ocn_f = _ocenka(dt, sts_f, kts, RS0)
            ok_f = [i for i in range(n) if i not in net and lin_last[i] is not None and lin_last[i]['ok'] and ids[i] not in R['_zapret']]
            sdv, _dal, sploshn = _razryvy(dt, sts_f, kts, ocn_f, ok_f, opens, RS0, R)
            for (i, kk), v in sorted(sdv.items()):
                was = opens[i][kk][0]
                if abs(v - was) >= 1.0:
                    proemy.append({'stena': ids[i], 'nomer': kk, 'bylo_cm': round(was, 1), 'stalo_cm': round(v, 1)})
            sv['proemy_sdvinuto'] = sv.get('proemy_sdvinuto', 0) + len(proemy)
            sv['proemy_na_sploshnoj'] = sv.get('proemy_na_sploshnoj', 0) + sum(sploshn.values())
            sv.setdefault('proemy', []).extend(proemy)
        _zhurnal_steny(zh, plan, li, X, cent, idx, walls, wcm, opens, ids, n, m, k, fit, dt, RS0, R, lin_last, uv, otkat, novoe_ids, rooms_idx, lv, chasy, net, prod, ctx)
        zh['svodka']['nesushchih'] = zh['svodka'].get('nesushchih', 0) + len(uv_last)
        if move < float(R['pv_stop_cm']) and not proemy:
            continue
        plan1 = _primenit(plan1, li, cent, X, idx, walls, k, R, proemy)
    return plan1


def _zhurnal_steny(zh, plan, li, X, cent, idx, walls, wcm, opens, ids, n, m, k, fit, dt, RS0, R, lin_last, uv, otkat, novoe_ids, rooms_idx, lv, chasy, net=(), prod=None, ctx=None):
    """статусы стен (движение; подтверждена / восстановлена по связям / неподтверждена) и метрики приёмки (§ 4–5)."""
    PL = _pl()
    sv = zh['svodka']
    tt = chasy()
    plan_f = _plan_s_uzlami(plan, li, idx, X, k)
    sts_f, _k, _t, s = _stena_na(plan_f, li, fit, RS0)
    tol_m = float(R['pv_tol_metrika_m'])
    rows = []
    errs_px, errs_t = [], []
    for i in range(n):
        st = sts_f[i]
        kt = lin_last[i]['kt'] if lin_last[i] else 1.0
        RSm = dict(RS0, plast_tol_m=tol_m, pl_tolshchiny=[kt], plast_tolshchina_dop=max(float(RS0['plast_tolshchina_dop']), abs(kt - 1.0) + 0.01), pl_dolya_min=0.0, pl_cena_max_px=1e9)
        r = PL.nayti_liniyu(dt, st, s, RSm, None)
        row = {'i': i, 'id': ids[i], 'ci': None, 'med_px': None, 'p90_px': None, 'med_t': None, 'p90_t': None}
        if r.get('status') != 'korotkaya' and 'da' in r:
            row['ci'] = round(float(r['dolya0']), 3)
            t = np.asarray(st.t, float)
            e = np.abs(float(r['da']) * (1 - t) + float(r['db']) * t)
            tw = max(st.t_px * kt, 1e-9)
            row.update(med_px=round(float(np.median(e)), 2), p90_px=round(float(np.percentile(e, 90)), 2), med_t=round(float(np.median(e)) / tw, 3), p90_t=round(float(np.percentile(e, 90)) / tw, 3), tw=tw, vyborok=len(t))
            if float(r['dolya']) >= float(R['pv_dolya_min']):                # линия найдена — ошибка в сводную
                errs_px += list(e)
                errs_t += list(e / tw)
        rows.append(row)
    pod = set()
    for row in rows:
        if row['ci'] is None or row.get('tw') is None:
            continue
        tw = row['tw']
        if row['ci'] >= float(R['pv_ci_min']) and row['med_px'] <= max(float(R['pv_med_t']) * tw, float(R['pv_oshibka_min_px'])) and row['p90_px'] <= max(float(R['pv_p90_t']) * tw, float(R['pv_oshibka_min_px'])):
            pod.add(row['i'])

    def tverdyj(j):
        L = [i for i in pod if j in (idx[(i, 0)], idx[(i, 1)])]
        for a in range(len(L)):
            for b in range(a + 1, len(L)):
                ua = wcm[L[a]][1] - wcm[L[a]][0]
                ub = wcm[L[b]][1] - wcm[L[b]][0]
                cr = abs(ua[0] * ub[1] - ua[1] * ub[0]) / max(float(np.hypot(*ua)) * float(np.hypot(*ub)), 1e-9)
                if cr >= float(R['pv_uv_sin_min']):
                    return True
        return False
    firm = {j for j in range(m) if tverdyj(j)}
    vis = []
    for i in range(n):
        Lcm = float(np.hypot(*(wcm[i][1] - wcm[i][0])))
        op = sum(wd for _o, wd in (opens.get(i) or []))
        vis.append(max(0.0, Lcm - op))
    stat = {}
    for row in rows:
        i = row['i']
        if i in net:
            stat[i] = ('na_liste_net', 'полосы нет ни на одном участке (c_i ≈ 0): стена не двигается, в знаменатель метрик не входит')
        elif ((ctx or {}).get('cepochka') or {}).get(i) == 'neodnoznachno':
            stat[i] = ('nepodtverzhdena', 'неоднозначно: две равноправные полосы или конфликт с защищённой стеной — стена как была')
        elif ((ctx or {}).get('cepochka') or {}).get(i) == 'grebeny':
            stat[i] = ('vosstanovlena_po_svyazyam', 'цепочка между якорями: вершины по гребню листа (не подтверждена сама)')
        elif i in pod:
            stat[i] = ('podtverzhdena', None)
        elif idx[(i, 0)] in firm and idx[(i, 1)] in firm:
            stat[i] = ('vosstanovlena_po_svyazyam', 'нет подтверждённой полосы, оба стыка заданы подтверждёнными соседями')
        elif row['ci'] is None:
            stat[i] = ('nepodtverzhdena', 'слишком мало видимой длины')
        else:
            stat[i] = ('nepodtverzhdena', 'нет подтверждения: c_i %.2f, ошибка %.1f px' % (row['ci'], row['med_px']))
    base0 = len(zh['steny'])
    for i in range(n):
        a0, b0, a1, b1 = wcm[i][0], wcm[i][1], X[idx[(i, 0)]], X[idx[(i, 1)]]
        ang0 = math.degrees(math.atan2(b0[1] - a0[1], b0[0] - a0[0]))
        ang1 = math.degrees(math.atan2(b1[1] - a1[1], b1[0] - a1[0]))
        dang = (ang1 - ang0 + 180.0) % 360.0 - 180.0
        sm = max(float(np.hypot(*(a1 - a0))), float(np.hypot(*(b1 - b0))))
        e = lin_last[i]
        if ids[i] in otkat:
            st_ = 'otkat'
        elif i in net:
            st_ = 'na_liste_net'
        elif e is None or not e['ok']:
            st_ = 'bez_polosy' if sm < 0.5 else 'stala_sledom'
        else:
            st_ = 'stala' if sm >= 0.5 else 'stoit'
        row = rows[i]
        zh['steny'].append({'id': ids[i], 'status': st_, 'smeshchenie_cm': round(sm, 1), 'povorot_grad': round(dang, 2), 'novoe_napravlenie': ids[i] in novoe_ids,
                            'polosa': (e['r'].get('status') if e else None), 'uverennaya': i in uv, 'prichina': otkat.get(ids[i]),
                            'podtverzhdenie': stat[i][0], 'podtverzhdenie_prichina': stat[i][1], 'ci': row['ci'], 'oshibka_med_px': row['med_px'], 'oshibka_p90_px': row['p90_px'],
                            'oshibka_med_t': row['med_t'], 'oshibka_p90_t': row['p90_t'], 'na_liste_net': i in net, 'prodolzhenie_ot': (ids[(prod or {})[i]] if i in (prod or {}) else None),
                            'vid': ((ctx or {}).get('vidy') or {}).get(i), 'polaya_polosa': ids[i] in (ctx or {}).get('polye', ()), 'polosa_zanyata': ids[i] in (ctx or {}).get('zanyata', ()),
                            'vypryamlena': ids[i] in (ctx or {}).get('vypr', ()), 'isklyuchenie_ugla': i in (ctx or {}).get('isk', ()), 'cepochka': ((ctx or {}).get('cepochka') or {}).get(i)})
    for st_ in ('stoit', 'stala', 'bez_polosy'):
        sv[st_] += sum(1 for q in zh['steny'][base0:] if q['status'] == st_)
    # метрики квартиры
    n_pod = sum(1 for v in stat.values() if v[0] == 'podtverzhdena')
    n_vos = sum(1 for v in stat.values() if v[0] == 'vosstanovlena_po_svyazyam')
    n_net = sum(1 for v in stat.values() if v[0] == 'na_liste_net')
    nz = max(n - n_net, 1)                                   # знаменатель — без стен «на листе нет»
    vis_all = sum(vis[i] for i in range(n) if i not in net)
    vis_pod = sum(vis[i] * min(1.0, rows[i]['ci'] or 0.0) for i in pod)
    disp = np.hypot(*(X - cent).T)
    dl = [abs(float(np.hypot(*(X[idx[(i, 1)]] - X[idx[(i, 0)]]))) - float(np.hypot(*(wcm[i][1] - wcm[i][0])))) / max(float(np.hypot(*(wcm[i][1] - wcm[i][0]))), 1e-9) for i in range(n)]
    komn = []
    for ri, (r, ids_) in enumerate(zip(lv.get('rooms') or [], rooms_idx)):
        if ids_ is None:
            continue
        nodes = {q for q in ids_ if q is not None}
        ws = [i for i in range(n) if idx[(i, 0)] in nodes and idx[(i, 1)] in nodes]
        if not ws:
            continue
        lv_ = sum(vis[i] for i in ws)
        komn.append({'komnata': r.get('name') or r.get('id') or str(ri), 'sten': len(ws), 'podtv_sten_dolya': round(sum(1 for i in ws if i in pod) / len(ws), 3),
                     'podtv_dlina_dolya': round(sum(vis[i] for i in ws if i in pod) / lv_, 3) if lv_ > 0 else None})
    zh['metriki'] = {
        'po_chislu': {'podtverzhdena': n_pod, 'vosstanovlena_po_svyazyam': n_vos, 'nepodtverzhdena': n - n_net - n_pod - n_vos, 'na_liste_net': n_net, 'vsego': n},
        'podtverzhdeno_sten_dolya': round(n_pod / nz, 3), 'podtverzhdena_dlina_dolya': round(vis_pod / vis_all, 3) if vis_all > 0 else None,
        'oshibka_px': {'mediana': round(float(np.median(errs_px)), 2) if errs_px else None, 'p90': round(float(np.percentile(errs_px, 90)), 2) if errs_px else None},
        'oshibka_dolya_tolshchiny': {'mediana': round(float(np.median(errs_t)), 3) if errs_t else None, 'p90': round(float(np.percentile(errs_t, 90)), 3) if errs_t else None},
        'pokrytie_komnat': komn,
        'deformaciya_cm': {'mediana': round(float(np.median(disp)), 1), 'p90': round(float(np.percentile(disp, 90)), 1), 'max': round(float(np.max(disp)), 1)},
        'izmenenie_dlin_max_dolya': round(float(max(dl)), 3),
    }
    sv['sek']['metriki'] += chasy() - tt


def _primenit(plan, li, cent, X, idx, walls, k, R, proemy=()):
    """план после: концы стен — ровно по узлам; комнаты, мебель, проёмы — по карте MLS узлов (так же, как у пластилина)."""
    PL = _pl()
    eps = max(float(PL.load_rules()['pl_mls_eps_cm']), 1e-3)
    alpha = float(PL.load_rules()['pl_mls_alpha'])
    out = PL._gnut(plan, None, li, cent, X, k, eps, alpha, None)
    lv = out['levels'][li]
    for i, w in enumerate(lv.get('walls') or []):
        w['from'] = [round(float(v) / k, 4) for v in X[idx[(i, 0)]]]
        w['to'] = [round(float(v) / k, 4) for v in X[idx[(i, 1)]]]
    wl = {w.get('id'): w for w in lv.get('walls') or []}
    sd = {(q['stena'], q['nomer']): q['stalo_cm'] for q in proemy}           # правило 3: проём вектора — к разрыву листа (k-й проём стены — в порядке списка, как в _level_geom)
    seen = collections.Counter()
    for o in lv.get('openings') or []:
        if o.get('wall') in wl and o.get('offset') is not None and o.get('width') is not None:
            kk = seen[o['wall']]
            seen[o['wall']] += 1
            if (o['wall'], kk) in sd:
                o['offset'] = round(sd[(o['wall'], kk)] / k, 4)
    for o in lv.get('openings') or []:                       # проём не вылезает за стену после подгонки
        w = wl.get(o.get('wall'))
        if w is not None and o.get('offset') is not None and o.get('width') is not None:
            L = float(np.hypot(*(np.array(w['to'], float) - np.array(w['from'], float))))
            if float(o['offset']) + float(o['width']) > L:
                o['offset'] = round(max(0.0, L - float(o['width'])), 4)
    return out
