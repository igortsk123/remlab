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
 5. Статусы (§ 4) «подтверждена / восстановлена по связям / неподтверждена» и метрики (§ 5: c_i, медиана и P90 поперечной ошибки в px и долях толщины, покрытие по комнатам, деформация) — в журнале."""
from __future__ import annotations

import copy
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


def _poisk(sts, dt, s, RS, RP, srok, nuzhnye):
    """полоса каждой нужной стены → запись {'r', 'ok', 'novoe', 'q0', 'nl', 'kt'} (прочие — None). Без перебора параметров: правила поиска — RS."""
    PL = _pl()
    out = []
    for i, st in enumerate(sts):
        if i not in nuzhnye:
            out.append(None)
            continue
        r = PL.nayti_liniyu(dt, st, s, RS, srok)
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
        out.append(e)
    return out


def _uverennaya(dt, st, e, RS, RP):
    """§ 3 п. 1: уверенная до подгонки — длинная, поддержка в разнесённых участках (оба крайних и вся стена), нет равной соседней полосы, цена мала."""
    PL = _pl()
    if e is None or not e['ok'] or e['r'].get('vtoraya') is not None:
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


def _tipy_uzlov(m, idx, n, lin_cm, cent0, pinned, RP, dl, tcm):
    """тип узла: ('fix', P) — пересечение двух непараллельных уверенных линий или закреплён; ('line', A, u) — скользит вдоль одной линии; иначе свободный (нет записи)."""
    inc = [[] for _ in range(m)]
    for i in lin_cm:
        inc[idx[(i, 0)]].append(i)
        inc[idx[(i, 1)]].append(i)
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
                if best is None or cr > best[0]:
                    best = (cr, L[a], L[b])
        if best is not None and best[0] >= smin:
            (A1, u1), (A2, u2) = lin_cm[best[1]], lin_cm[best[2]]
            M = np.array([[u1[0], -u2[0]], [u1[1], -u2[1]]])
            ts = np.linalg.solve(M, A2 - A1)
            P = A1 + u1 * ts[0]
            if float(np.hypot(*(P - cent0[j]))) <= predel:
                typ[j] = ('fix', P)
                continue
        i0 = max(L, key=lambda q: dl[q])                 # узел скользит вдоль линии самой длинной из уверенных стен узла
        A, u = lin_cm[i0]
        typ[j] = ('line', A, u, 0.0)                     # строго вдоль прямой; поперечный отход — только вариант «спорный узел» (_spornye_uzly)
    return typ


def _uderzhanie(m, idx, n, uv, lin, Jinv, c, cent0, pinned, dl, tcm, RP):
    """несущие прямые уверенных стен без противоречий: → (uv_eff, lin_cm, typ). Стена, чьи узлы закреплены (откат) или чья прямая не проходит через узел, заданный другими линиями (линии узла не сходятся
    в точке — допуск pv_uv_nesovp_cm), перестаёт быть несущей и подгоняется мягко."""
    uv_eff = {i for i in uv if lin[i] is not None and lin[i]['ok'] and idx[(i, 0)] not in pinned and idx[(i, 1)] not in pinned}
    tol = float(RP['pv_uv_nesovp_cm'])
    for _ in range(n + 1):
        lin_cm = {i: _linii_cm(lin[i], Jinv, c) for i in uv_eff}
        typ = _tipy_uzlov(m, idx, n, lin_cm, cent0, pinned, RP, dl, tcm)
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
    dcol = []            # (номер параметра, узел): поперечный отход узла от несущей прямой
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
            A, u, dlt = t_[1], t_[2], t_[3]
            v = np.array([-u[1], u[0]])
            base[2 * j:2 * j + 2] = A
            s0 = float((X[j] - A) @ u)
            sc = float((cent0[j] - A) @ u)
            th0.append(min(max(s0, sc - predel), sc + predel))
            lb.append(sc - predel)
            ub.append(sc + predel)
            if dlt > 1e-9:
                cols.append((j, 'sd', (u, v)))
                th0.append(min(max(float((X[j] - A) @ v), -dlt), dlt))
                dcol.append((len(th0) - 1, j))
                lb.append(-dlt)
                ub.append(dlt)
            else:
                cols.append((j, 's', u))
    nth = len(th0)
    Bm = np.zeros((2 * m, max(nth, 1)))
    q = 0
    for (j, kind, u) in cols:
        if kind == 'xy':
            Bm[2 * j, q] = 1.0
            Bm[2 * j + 1, q + 1] = 1.0
            q += 2
        elif kind == 'sd':
            Bm[2 * j, q] = u[0][0]
            Bm[2 * j + 1, q] = u[0][1]
            Bm[2 * j, q + 1] = u[1][0]
            Bm[2 * j + 1, q + 1] = u[1][1]
            q += 2
        else:
            Bm[2 * j, q] = u[0]
            Bm[2 * j + 1, q] = u[1]
            q += 1
    # мягкие невязки
    cels = []
    for i in range(n):
        e = lin[i]
        if e is None or not e['ok'] or i in uv or sts[i].id in RP['_zapret']:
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
    dci = np.array([q_[0] for q_ in dcol], int)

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
        if dcol:
            res.append(th[dci] * (s * float(RP['pv_ves_polosa_uderzh'])))
        return np.concatenate(res)

    th0 = np.array(th0, float)
    novoe_ids = sorted(str(sts[i].id) for i in celi if lin[i]['novoe'])
    info = {'uzlov_fix': sum(1 for v in typ.values() if v[0] == 'fix'), 'uzlov_liniya': sum(1 for v in typ.values() if v[0] == 'line'), 'peremennyh': int(nth),
            'uverennyh': len(uv), 'steny_polosa': len(cels), 'novoe_napravlenie': novoe_ids}
    if nth == 0:
        info.update(nfev=0, cost=0.0)
        return uzly(th0), info
    nrow = sum(len(t) for _i, t, _q, _n, _w in cels) + len(pary) + 2 * m + n + len(dcol)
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
    for _q, nd in dcol:
        S[r0, nd] = 1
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


def _spornye_uzly(X, cent, idx, n, ids, plan, li, k, fit, dt, RS0, R, posl, uv_k, typ, wcm, J, c, s, net, tcm, kts, ref, rooms0, rooms_idx, lin_last, sv, Jinv):
    """второй проход (совет № 3 § 1 п. 3–4, «спорный узел»): стены с найденной линией, не вставшие в полосу после решения, — их узлы, где линии стыкующихся стен расходятся (ступенька на листе), получают вариант
    «узел посередине между линиями» (закрепляется в среднем проекций начального положения узла на найденные линии стен узла). Вариант принимается, только если число стен в полосе выросло, ни одна не выпала,
    защищённые не ухудшились, проверки чисты; иначе — исходное решение (в журнале — причина). Проверка «в полосе» — фиксированные признаки pv_prov_* (не оптимизатор)."""
    RSv = dict(RS0, pl_ugol_grad=float(R['pv_prov_ugol_grad']), pl_dolya_min=float(R['pv_prov_dolya_min']), pl_cena_max_px=float(R['pv_prov_cena_px']))
    sts1, _k, _t, _s = _stena_na(_plan_s_uzlami(plan, li, idx, X, k), li, fit, RS0)
    v1 = [_v_polose(dt, st, s, RSv) for st in sts1]
    bad = [i for i in range(n) if not v1[i] and i not in uv_k and i not in net and lin_last[i] is not None and lin_last[i]['ok'] and ids[i] not in R['_zapret']]
    if not bad:
        return X
    tol = float(R['pv_uv_nesovp_cm'])
    typ2 = dict(typ)
    uzly = {}
    for i in bad:
        for e in (0, 1):
            j = idx[(i, e)]
            if j in uzly or (j in typ2 and typ2[j][0] == 'fix'):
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
    cul, _why = _proverki(wcm, X2, idx, n, rooms0, rooms_idx, cent, R, lambda P: _warp(P, cent, X2))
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


def _proverki(wcm0, X, idx, n, rooms0, rooms_idx, cent0, RP, warp):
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
            if _seg_cross(seg1[i][0], seg1[i][1], seg1[j][0], seg1[j][1], float(RP['pv_peresech_cm'])) and not _seg_cross(seg0[i][0], seg0[i][1], seg0[j][0], seg0[j][1], float(RP['pv_peresech_cm'])):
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
        bad = (not _poly_simple(P1)) or (a0 * a1 <= 0) or abs(abs(a1) - abs(a0)) > dop_a
        if bad:
            why.append('контур комнаты %d (простой %s, площадь %.2f)' % (ri, _poly_simple(P1), a1 / (a0 or 1.0)))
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


def podgonka_vershin(plan, g, fit, R=None, Rp=None, bez=(), chasy=time.monotonic):
    """См. модуль. Rp — правила podtyazhka (не используются, сохранено для той же подписи, что у plastilin). bez — id стен, которые не трогаем."""
    R = R or load_rules()
    zh = {'steny': [], 'svodka': {'vsego': 0, 'uzlov': 0, 'iter': 0, 'stoit': 0, 'stala': 0, 'bez_polosy': 0, 'otkat': 0}, 'metriki': {}}
    if not vklyucheno(R):
        zh['svodka']['vyklyucheno'] = True
        return plan, zh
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
        # 1. полосы один раз, с начального положения
        tt = chasy()
        srok('полосы, начальное положение')
        lin0 = _poisk(sts0, dt, s, RS0, R, srok, {i for i in range(n) if ids[i] not in R['_zapret']})
        sv['sek']['poisk0'] += chasy() - tt
        uv = {i for i in range(n) if _uverennaya(dt, sts0[i], lin0[i], RS0, R)}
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
               and float(lin0[i]['r']['dolya']) < float(R['pv_net_dolya']) and float(lin0[i]['r'].get('dolya0') or 0.0) < float(R['pv_net_dolya'])}
        sv['na_liste_net'] = sv.get('na_liste_net', 0) + len(net)
        otkat = {}
        dlc = [float(st_.Lcm) for st_ in sts0]
        tcm = [float(st_.t_px) * kts[i_] / s for i_, st_ in enumerate(sts0)]               # толщина полосы в см (измерена до подгонки)
        uv_last = set()
        lin_last = lin0
        X = cent.copy()
        info = {}
        novoe_ids = set()
        for krug in range(int(R['pv_otkat_max']) + 1):
            X = cent.copy()
            lin = list(lin0)
            uv_k, lin_cm, typ = _uderzhanie(m, idx, n, uv, lin0, Jinv, c, cent, pinned, dlc, tcm, R)
            for it in range(int(R['pv_iter'])):
                srok('круг %d, итерация %d' % (krug, it))
                if it > 0:
                    RS = dict(RS0, plast_tol_m=float(R['pv_tol_m']) * float(R['pv_tol_dalee_dolya']))
                    cur = _plan_s_uzlami(plan, li, idx, X, k)
                    sts_c, _k, _t, _s = _stena_na(cur, li, fit, RS)
                    tt = chasy()
                    nov = _poisk(sts_c, dt, s, RS, R, srok, {i for i in range(n) if i not in uv_k and ids[i] not in R['_zapret']})
                    sv['sek']['poisk0'] += chasy() - tt
                    lin = [lin0[i] if i in uv_k else nov[i] for i in range(n)]
                    sts = sts_c
                else:
                    sts = sts0
                novoe = {i for i in range(n) if lin[i] and lin[i]['ok'] and lin[i]['novoe']}
                novoe_ids.update(ids[i] for i in novoe)
                pary = _pary(wcm, idx, n, R, {i for i in range(n) if ids[i] in novoe_ids} | net)
                tt = chasy()
                posl = (X.copy(), sts, list(lin), pary)
                Xn, info = _reshit(X, cent, idx, n, sts, lin, uv_k, typ, wcm, J, c, s, R, pary, net)
                sv['sek']['reshenie'] += chasy() - tt
                shift = float(np.max(np.hypot(*(Xn - X).T))) if len(X) else 0.0
                X = Xn
                lin_last = lin
                sv['iter'] += 1
                if shift < float(R['pv_stop_cm']):
                    break
            tt = chasy()
            cul, why = _proverki(wcm, X, idx, n, rooms0, rooms_idx, cent, R, lambda P: _warp(P, cent, X))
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
            cul = sorted(set(cul) | set(uhud))
            sv['sek']['proverki'] += chasy() - tt
            cul = [i for i in cul if not ({idx[(i, 0)], idx[(i, 1)]} <= pinned)]       # уже закреплённым в начальном положении откатывать нечего
            if not cul:
                break
            if krug >= int(R['pv_otkat_max']):
                sv['otkat_celikom'] = True
                sv['otkat_prichina'] = why
                X = cent.copy()
                break
            for i in cul:
                otkat[ids[i]] = why
                pinned.update((idx[(i, 0)], idx[(i, 1)]))                # откат ГРУППЫ общих вершин: оба узла каждой виновной стены возвращаются, решение повторяется
            sv['otkat'] += len(cul)
        sv['reshenie'] = info
        if not sv.get('otkat_celikom') and R.get('pv_spornye_uzly'):
            X = _spornye_uzly(X, cent, idx, n, ids, plan, li, k, fit, dt, RS0, R, posl, uv_k, typ, wcm, J, c, s, net, tcm, kts, ref, rooms0, rooms_idx, lin_last, sv, Jinv)
        move = float(np.max(np.hypot(*(X - cent).T))) if len(X) else 0.0
        _zhurnal_steny(zh, plan, li, X, cent, idx, walls, wcm, opens, ids, n, m, k, fit, dt, RS0, R, lin_last, uv, otkat, novoe_ids, rooms_idx, lv, chasy, net, prod)
        zh['svodka']['nesushchih'] = zh['svodka'].get('nesushchih', 0) + len(uv_last)
        if move < float(R['pv_stop_cm']):
            continue
        plan1 = _primenit(plan1, li, cent, X, idx, walls, k, R)
    return plan1


def _zhurnal_steny(zh, plan, li, X, cent, idx, walls, wcm, opens, ids, n, m, k, fit, dt, RS0, R, lin_last, uv, otkat, novoe_ids, rooms_idx, lv, chasy, net=(), prod=None):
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
        RSm = dict(RS0, plast_tol_m=tol_m, pl_tolshchiny=[kt], pl_dolya_min=0.0, pl_cena_max_px=1e9)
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
                            'oshibka_med_t': row['med_t'], 'oshibka_p90_t': row['p90_t'], 'na_liste_net': i in net, 'prodolzhenie_ot': (ids[(prod or {})[i]] if i in (prod or {}) else None)})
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


def _primenit(plan, li, cent, X, idx, walls, k, R):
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
    for o in lv.get('openings') or []:                       # проём не вылезает за стену после подгонки
        w = wl.get(o.get('wall'))
        if w is not None and o.get('offset') is not None and o.get('width') is not None:
            L = float(np.hypot(*(np.array(w['to'], float) - np.array(w['from'], float))))
            if float(o['offset']) + float(o['width']) > L:
                o['offset'] = round(max(0.0, L - float(o['width'])), 4)
    return out
