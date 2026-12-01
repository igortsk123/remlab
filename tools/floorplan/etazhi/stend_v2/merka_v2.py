"""Одна мерка для всех шагов подтяжки (план try-podtyazhka-sten-01 § 14.2, T-20261201-stend-v2).
Стена испорчена, если после хуже, чем до: ось дальше от истины > 3 см, или угол > 1° (у стен ≥ 1 м), или её стык разошёлся > 2 см,
или её проём ушёл со стены, или стену убрали. Лист испорчен — испорчена хоть одна стена. В каждом своде три числа, одно без другого не
считается: доля порчи + верхняя граница 95 % (точный Клоппер — Пирсон, односторонний), доля улучшенных, охват (доля стен, которые двигали)."""
import math

import numpy as np

import stend_geom as G


def _binom_cdf(x, n, p):
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if x >= n else 0.0
    lq, lp = math.log1p(-p), math.log(p)
    return min(1.0, sum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq) for i in range(x + 1)))


def cp_verh(x, n, dover=0.95):
    """верхняя граница доли (точный Клоппер — Пирсон, односторонний): наибольшее p, при котором P(X ≤ x | n, p) ≥ 1 − dover. 0/149 → 0,0199; 0/63 → 0,0464."""
    if n <= 0:
        return 1.0
    if x >= n:
        return 1.0
    a = 1.0 - dover
    lo, hi = x / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if _binom_cdf(x, n, mid) > a:
            lo = mid
        else:
            hi = mid
    return hi


def nuzhno_sluchaev(x, verh, dover=0.95):
    """сколько случаев нужно, чтобы при x порчах граница была ≤ verh (0 → 149 для 2 %, 1 → ~235, 2 → ~315)."""
    n = x + 1
    while cp_verh(x, n, dover) > verh:
        n += 1
    return n


def _do_otrezka(p, a, b):
    d = b - a
    L2 = float(np.dot(d, d))
    t = 0.0 if L2 < 1e-12 else min(1.0, max(0.0, float(np.dot(p - a, d)) / L2))
    return float(np.hypot(*(p - (a + t * d))))


def _styki(plan, tol):
    """стыки плана (≤ tol см): конец к концу ((id, конец), (id, конец)) и Т-стык — конец на теле чужой стены ((id, конец), (id, None))."""
    S = G.steny_cm(plan)
    out = []
    for i, ab in S.items():
        for j in (0, 1):
            for b, cd in S.items():
                if b == i:
                    continue
                kk = [jb for jb in (0, 1) if float(np.hypot(*(ab[j] - cd[jb]))) <= tol]
                if kk:
                    if (i, j) < (b, kk[0]):
                        out.append(((i, j), (b, kk[0])))
                elif _do_otrezka(ab[j], cd[0], cd[1]) <= tol:
                    out.append(((i, j), (b, None)))
    return out


def _styk_d(C, a, ja, b, jb):
    return float(np.hypot(*(C[a][ja] - C[b][jb]))) if jb is not None else _do_otrezka(C[a][ja], C[b][0], C[b][1])


def _proemy_ok(plan, dop):
    """{id проёма: (стена, проём на своей стене)} — смещение и ширина в пределах длины стены ± dop см."""
    k = G.k_plana(plan)
    S = G.steny_cm(plan)
    out = {}
    for o in plan['levels'][0].get('openings', []) or []:
        w = o.get('wall')
        if w not in S:
            out[o.get('id')] = (w, False)
            continue
        L = float(np.hypot(*(S[w][1] - S[w][0])))
        off, wd = float(o.get('offset') or 0) * k, float(o.get('width') or 0) * k
        out[o.get('id')] = (w, off >= -dop and off + wd <= L + dop)
    return out


def istina_px(case, plan_osnovy, fit_osnovy):
    """истинные стены на листе случая (px): стены основы по привязке основы, перенесённые точно (geom.karta)."""
    return {i: tuple(G.karta(case, np.array(ab))) for i, ab in G.steny_px(plan_osnovy, fit_osnovy).items()}


def ocenit(case, ist, s, plan_do, fit_do, plan_po, fit_po, M):
    """мерка одного случая. ist — {id: (A*, B*)} px листа случая, s — истинный масштаб px/см. → {'steny': {...}, 'porcha', 'prichiny', ...}."""
    Sd, Sp = G.steny_px(plan_do, fit_do), G.steny_px(plan_po, fit_po)
    Lc = {i: float(np.hypot(*(ab[1] - ab[0]))) for i, ab in G.steny_cm(plan_do).items()}
    st = {}
    for i, T in ist.items():
        if i not in Sd:
            continue
        ed, ad = G.os_oshibka(Sd[i], T, s)
        r = {'e_do': round(ed, 2), 'u_do': round(ad, 3)}
        if i not in Sp:
            r.update(ubrana=True, porcha=['убрана'], dvinuta=True)
            st[i] = r
            continue
        ep, ap = G.os_oshibka(Sp[i], T, s)
        dv = max(float(np.hypot(*(np.asarray(Sp[i][j]) - np.asarray(Sd[i][j])))) for j in (0, 1)) / s
        r.update(e_po=round(ep, 2), u_po=round(ap, 3), dvig_cm=round(dv, 2), dvinuta=dv > M['dvinuta_cm'], porcha=[])
        if ep > ed + M['porcha_os_cm']:
            r['porcha'].append('ось +%.1f см' % (ep - ed))
        if Lc[i] >= M['ugol_min_dlina_cm'] and ap > ad + M['porcha_ugol_deg']:
            r['porcha'].append('угол +%.1f°' % (ap - ad))
        st[i] = r
    Cd, Cp = G.steny_cm(plan_do), G.steny_cm(plan_po)
    for (a, ja), (b, jb) in _styki(plan_do, M['styk_poisk_cm']):
        if a in Cp and b in Cp:
            d0, d1 = _styk_d(Cd, a, ja, b, jb), _styk_d(Cp, a, ja, b, jb)
            if a in ist and b in ist:                          # истина сама может не сомкнуть прямые (изгиб: Т-стык к выгнутой стене) — от неё не строже
                Ti = {x: tuple(np.asarray(v, float) / s for v in ist[x]) for x in (a, b)}
                d0 = max(d0, _styk_d(Ti, a, ja, b, jb))
            if d1 > d0 + M['styk_cm']:
                for w in (a, b):
                    if w in st:
                        st[w]['porcha'].append('стык с %s +%.1f см' % (b if w == a else a, d1 - d0))
    P0, P1 = _proemy_ok(plan_do, M['proem_dopusk_cm']), _proemy_ok(plan_po, M['proem_dopusk_cm'])
    for oid, (w, ok0) in P0.items():
        w1, ok1 = P1.get(oid, (w, False))
        if ok0 and not ok1 and w in st:
            st[w]['porcha'].append('проём %s ушёл со стены' % oid)
    for i, r in st.items():
        r['uluchshena'] = (not r['porcha'] and 'e_po' in r and r['e_do'] >= M['oshibka_min_cm'] and r['e_po'] <= r['e_do'] - M['uluchshenie_cm'])
        r['s_oshibkoj'] = r['e_do'] >= M['oshibka_min_cm']
    por = {i: r['porcha'] for i, r in st.items() if r['porcha']}
    return {'steny': st, 'porcha': bool(por), 'prichiny': por, 'sten': len(st), 'dvinuto': sum(r['dvinuta'] for r in st.values()),
            's_oshibkoj': sum(r['s_oshibkoj'] for r in st.values()), 'uluchsheno': sum(r['uluchshena'] for r in st.values()),
            'e_do_max': round(max((r['e_do'] for r in st.values()), default=0.0), 2), 'e_do_med': round(float(np.median([r['e_do'] for r in st.values()])) if st else 0.0, 2)}


def svod(rows, dover=0.95):
    """строки мерки (по случаю) → три числа: доля порчи листов + граница, доля улучшенных стен (из стен с ошибкой), охват (доля двинутых стен)."""
    n = len(rows)
    x = sum(1 for r in rows if r['porcha'])
    se = sum(r['s_oshibkoj'] for r in rows)
    ul = sum(r['uluchsheno'] for r in rows)
    sten = sum(r['sten'] for r in rows)
    dv = sum(r['dvinuto'] for r in rows)
    ps = sum(len(r['prichiny']) for r in rows)
    return {'sluchaev': n, 'porcha': x, 'dolya_porchi': round(x / n, 4) if n else None, 'granica_95': round(cp_verh(x, n, dover), 4) if n else None,
            'sten_s_oshibkoj': se, 'uluchsheno': ul, 'dolya_uluchshennyh': round(ul / se, 4) if se else None,
            'sten': sten, 'dvinuto': dv, 'ohvat': round(dv / sten, 4) if sten else None, 'isporcheno_sten': ps}
