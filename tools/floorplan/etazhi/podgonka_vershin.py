"""Подгонка ОБЩИХ вершин вектора по полосам листа — вместо MLS-«пластилина» (T-20261202-14c; план try-podtyazhka-sten-01 § 16–17, § 21; совет советника, § 4:
«совместная оптимизация координат вершин»; владелец TG 3574 «ускоряйся»).

  podgonka_vershin(plan, g, fit, R=None, Rp=None, bez=()) → (план после — тот же объект, если ничего не сдвинуто или шаг откачен; журнал {'steny': [...], 'svodka': {...}})

Чистая функция: план, лист и привязку не меняет, на диск не пишет. Положение квартиры на листе считаем ЗАДАННЫМ (после поиска формы и подтяжки). Числа и выключатель — `rules/podgonka_vershin.json`.
Переменные — координаты узлов (Г/Т/X — одна точка на все примыкающие стены), `scipy.optimize.least_squares`, потери soft_l1. Невязки (все в px листа):
  (а) поперечное расстояние K точек вдоль стены до оси СВОЕЙ полосы листа (полоса — `plastilin.nayti_liniyu`: толщина ±60 %, без поворота-перебора параметров; поиск заново с текущего
      положения, `pv_iter` кругов); поворот стены не ограничен 7°, если вдоль полосы подтверждено новое направление (доля чернил и цена — как у надёжной полосы);
  (б) параллель/перпендикуляр у пар стен, у которых они были у вектора (кроме стен с подтверждённым новым направлением);
  (в) удержание узлов (слабо поддержанные — сильнее) и длин стен.
После — проверки: нет новых пересечений стен, нет схлопнутых стен, контуры комнат целы (простые, площадь в пределах); виновные стены теряют свою полосу, счёт заново; не вышло — откат шага."""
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


def _plan_s_uzlami(plan, li, walls_ids, idx, X, k):
    """копия плана, у которой концы стен уровня li — по узлам X (см → единицы плана); для поиска полос на текущем положении."""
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


def _linii(plan_cur, li, fit, g_dt, RS, RP, srok):
    """полосы стен уровня li на текущем положении: [{'st': _Stena, 'r': ответ nayti_liniyu, 'novoe': bool} | None]; без перебора параметров: правила поиска — RS."""
    PL = _pl()
    k, topx, s, geo = PL._geo(plan_cur, fit, RS)
    _li, walls, wcm, opens = next(x for x in geo if x[0] == li)
    out = []
    for i, w in enumerate(walls):
        st = PL._Stena(w, wcm[i], opens.get(i), topx, s, k, RS)
        r = PL.nayti_liniyu(g_dt, st, s, RS, srok)
        novoe = False
        ok = r.get('status') in ('na_linii', 'tyanetsya')
        if ok:
            ang = float(r.get('ugol_grad') or 0.0) if r['status'] == 'tyanetsya' else 0.0
            if ang > float(RP['pv_ugol_podtv_grad']):
                novoe = r['dolya'] >= float(RP['pv_podtv_dolya']) and r['cena'] <= float(RP['pv_podtv_cena_px'])
                if not novoe:
                    ok = False                      # поворот без подтверждения вдоль полосы — не берём
        out.append({'st': st, 'r': r, 'ok': ok, 'novoe': novoe, 'ugol': float(r.get('ugol_grad') or 0.0)})
    return out, k, topx, s


def _pary(wcm, idx, n, RP, lin_novoe):
    """пары стен, у которых у вектора параллель/перпендикуляр (≤ pv_para_ishod_grad): стыкующиеся и соосные; пары со стеной нового направления не берём."""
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
    """→ (виновные индексы стен, причина) или ([], None)."""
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
            if _seg_cross(seg1[i][0], seg1[i][1], seg1[j][0], seg1[j][1], float(RP["pv_peresech_cm"])) and not _seg_cross(seg0[i][0], seg0[i][1], seg0[j][0], seg0[j][1], float(RP["pv_peresech_cm"])):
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


def podgonka_vershin(plan, g, fit, R=None, Rp=None, bez=(), chasy=time.monotonic):
    """См. модуль. Rp — правила podtyazhka (не используются, сохранено для той же подписи, что у plastilin). bez — id стен, которые не трогаем."""
    R = R or load_rules()
    zh = {'steny': [], 'svodka': {'vsego': 0, 'uzlov': 0, 'iter': 0, 'stoit': 0, 'stala': 0, 'bez_polosy': 0, 'otkat': 0}}
    if not vklyucheno(R):
        zh['svodka']['vyklyucheno'] = True
        return plan, zh
    t0 = chasy()
    srok_s = float(R.get('pv_srok_s') or 0.0)

    def srok(chto):
        if srok_s > 0 and chasy() - t0 > srok_s:
            raise SrokIstek(chto)
    try:
        p2 = _telo(plan, g, fit, R, bez, zh, srok)
    except SrokIstek as e:
        sv = dict(zh['svodka'])
        sv.update(srok_istek=True, srok_s=srok_s, proshlo_s=round(chasy() - t0, 1), etap=str(e), otkat_celikom=True)
        return plan, {'steny': [], 'svodka': sv, 'srok_istek': True}
    zh['svodka']['sekund'] = round(chasy() - t0, 1)
    return p2, zh


def _poisk_pravila(R):
    PL = _pl()
    return dict(PL.load_rules(), vkl_plastilin=True, plast_tol_m=float(R['pv_tol_m']), plast_tolshchina_dop=float(R['pv_tolshchina_dop']), pl_ugol_grad=float(R['pv_ugol_grad']),
                pl_ugol_px=0.0, pl_dolya_min=float(R['pv_dolya_min']), pl_cena_max_px=float(R['pv_cena_max_px']), pl_vtoraya_px=float(R['pv_vtoraya_px']))


def _telo(plan, g, fit, R, bez, zh, srok):
    PL = _pl()
    RS0 = _poisk_pravila(R)
    dt = PL._dt(g)
    k = PL.UNIT.get(plan.get('units', 'cm'), 1.0)
    plan1 = plan
    for li, lv in enumerate(plan.get('levels') or []):
        walls = lv.get('walls') or []
        n = len(walls)
        if n < 3:
            continue
        k_, topx, s, geo = PL._geo(plan, fit, RS0)
        _l, walls, wcm, opens = next(x for x in geo if x[0] == li)
        J, c = _affine(topx)
        cent, idx = _uzly(wcm, float(R['pv_uzel_cm']))
        zapret = set(bez or ())
        otkat = {}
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
        X = cent.copy()
        info = {}
        lin_last = None
        novoe_ids = set()                                   # стены, которым хоть в одном круге подтверждено новое направление
        sv = zh['svodka']
        sv['vsego'] += n
        sv['uzlov'] += len(cent)
        for krug in range(int(R['pv_otkat_max']) + 1):
            X = cent.copy()
            for it in range(int(R['pv_iter'])):
                srok('круг %d, итерация %d' % (krug, it))
                RS = dict(RS0, plast_tol_m=float(R['pv_tol_m']) * (1.0 if it == 0 else float(R['pv_tol_dalee_dolya'])))
                cur = plan if it == 0 else _plan_s_uzlami(plan, li, None, idx, X, k)
                lin, _k, topx_c, s_c = _linii(cur, li, fit, dt, RS, R, srok)
                for i in range(n):
                    if walls[i].get('id') in zapret or walls[i].get('id') in otkat:
                        lin[i]['ok'] = False
                novoe = {i for i in range(n) if lin[i]['ok'] and lin[i]['novoe']}
                novoe_ids.update(walls[i].get('id') for i in novoe)
                pary = _pary(wcm, idx, n, R, {i for i in range(n) if walls[i].get('id') in novoe_ids})
                sts = [x['st'] for x in lin]
                # поиск шёл от текущего положения X; решаем от него же (узлы — текущие), удержание — к НАЧАЛЬНЫМ
                Xn, info = _reshit_core(X, cent, idx, n, sts, lin, zapret, wcm, J, c, s, R, pary, otkat)
                shift = float(np.max(np.hypot(*(Xn - X).T))) if len(X) else 0.0
                X = Xn
                lin_last = lin
                sv['iter'] += 1
                if shift < float(R['pv_stop_cm']):
                    break
            cul, why = _proverki(wcm, X, idx, n, rooms0, rooms_idx, cent, R, lambda P: _warp(P, cent, X))
            if not cul:
                break
            if krug >= int(R['pv_otkat_max']):
                sv['otkat_celikom'] = True
                sv['otkat_prichina'] = why
                X = cent.copy()
                break
            for i in cul:
                otkat[walls[i].get('id')] = why
            sv['otkat'] += len(cul)
        move = float(np.max(np.hypot(*(X - cent).T))) if len(X) else 0.0
        zh['svodka']['reshenie'] = info
        for i, w in enumerate(walls):
            r = (lin_last or [None] * n)[i]
            a0, b0, a1, b1 = wcm[i][0], wcm[i][1], X[idx[(i, 0)]], X[idx[(i, 1)]]
            ang0 = math.degrees(math.atan2(b0[1] - a0[1], b0[0] - a0[0]))
            ang1 = math.degrees(math.atan2(b1[1] - a1[1], b1[0] - a1[0]))
            dang = (ang1 - ang0 + 180.0) % 360.0 - 180.0
            sm = max(float(np.hypot(*(a1 - a0))), float(np.hypot(*(b1 - b0))))
            if w.get('id') in otkat:
                st_ = 'otkat'
            elif r is None or not r['ok']:
                st_ = 'bez_polosy' if sm < 0.5 else 'stala_sledom'
            else:
                st_ = 'stala' if sm >= 0.5 else 'stoit'
            zh['steny'].append({'id': w.get('id'), 'status': st_, 'smeshchenie_cm': round(sm, 1), 'povorot_grad': round(dang, 2), 'novoe_napravlenie': w.get('id') in novoe_ids, 'polosa': (r['r'].get('status') if r else None), 'prichina': otkat.get(w.get('id'))})
        for st_ in ('stoit', 'stala', 'bez_polosy'):
            sv[st_] += sum(1 for q in zh['steny'][-n:] if q['status'] == st_)
        if move < float(R['pv_stop_cm']):
            continue
        plan1 = _primenit(plan1, li, cent, X, idx, walls, k, R)
    return plan1


def _reshit_core(X, cent0, idx, n, sts, lin, zapret, wcm, J, c, s, RP, pary, otkat):
    from scipy.optimize import least_squares
    m = len(cent0)
    podd = np.zeros(m, bool)
    cels = []
    for i in range(n):
        li_ = lin[i]
        if not li_['ok'] or sts[i].id in zapret or sts[i].id in otkat:
            continue
        st, r = sts[i], li_['r']
        da, db = float(r['da']), float(r['db'])
        q0 = st.p0 + st.n * da
        d = (st.p1 + st.n * db) - q0
        L = float(np.hypot(*d))
        if L < 1e-6:
            continue
        nl = np.array([-d[1], d[0]]) / L
        t = np.asarray(st.t, float)
        K = int(RP['pv_k_tochek'])
        if len(t) > K:
            t = t[np.linspace(0, len(t) - 1, K).round().astype(int)]
        if len(t) < 3:
            continue
        conf = min(1.0, max(float(RP['pv_ves_min']), float(r.get('dolya') or 0.0) / float(RP['pv_dolya_ves'])))      # вес по доле чернил на полосе
        cels.append((i, t, q0, nl, math.sqrt(float(RP['pv_ves_poperek']) ** 2 * conf * 10.0 / len(t))))
        podd[idx[(i, 0)]] = podd[idx[(i, 1)]] = True
    L0 = np.array([float(np.hypot(*(wcm[i][1] - wcm[i][0]))) for i in range(n)])
    celi = {q[0] for q in cels}
    jw = np.where(podd, float(RP['pv_ves_uzel']), float(RP['pv_ves_uzel_slabyj']))
    for i, st in enumerate(sts):
        if st.id in zapret:
            jw[idx[(i, 0)]] = jw[idx[(i, 1)]] = float(RP['pv_ves_zamorozh'])
    wl = np.array([float(RP['pv_ves_dlina']) * (1.0 if i in celi else 2.0) for i in range(n)])
    ia = np.array([idx[(i, 0)] for i in range(n)])
    ib = np.array([idx[(i, 1)] for i in range(n)])

    def fun(x):
        Xv = x.reshape(-1, 2)
        res = []
        for i, t, q0, nl, w in cels:
            P = Xv[idx[(i, 0)]][None, :] * (1 - t)[:, None] + Xv[idx[(i, 1)]][None, :] * t[:, None]
            res.append(((P @ J.T + c - q0) @ nl) * w)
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

    sol = least_squares(fun, X.ravel(), loss=str(RP['pv_poteri']), f_scale=float(RP['pv_f_scale_px']), x_scale=float(RP['pv_x_scale_cm']), max_nfev=int(RP['pv_nfev_max']))
    novoe = sorted(str(sts[i].id) for i in celi if lin[i]['novoe'])
    return sol.x.reshape(-1, 2), {'cost': round(float(sol.cost), 3), 'nfev': int(sol.nfev), 'status': int(sol.status), 'poddershano_uzlov': int(podd.sum()), 'steny_polosa': len(cels), 'novoe_napravlenie': novoe}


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
