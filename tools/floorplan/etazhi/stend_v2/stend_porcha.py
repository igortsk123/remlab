"""Стенд v2 — основы и случаи с известной истиной (план try-podtyazhka-sten-01 § 14.3, T-20261201-stend-v2).
Основа — хороший лист с принятой привязкой (критерий — stend_v2.json `osnova`). Случай = основа + одна порча известного вида; истина — стены
основы на листе основы, перенесённые на лист случая точно (geom.karta). 0 — чистая основа (стена против своей же основы), 1 — привязка
сдвинута/масштаб/поворот, 2 — мелкий лист + размытие + JPEG, 3 — обманки (размерная цепочка, мебель, штриховка), 4 — изгиб листа,
5 — ошибки Клода (одна стена поперёк / косая группа). Сид фиксирован — генерация воспроизводима байт в байт."""
import copy
import hashlib
import json
import math
import os
import random
from pathlib import Path

import cv2
import numpy as np

import stend_geom as G

HERE = Path(__file__).resolve().parent


def load_rules(path=None):
    return json.loads(Path(path or HERE / 'stend_v2.json').read_text(encoding='utf-8'))


def _json(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def kandidaty(R):
    """все листы источников: (ключ, лист, план, привязка) — копии /try (fit-ruki — принятая руками, иначе fit; план — до подтяжки) и экзамен."""
    src = R['istochniki']
    J = Path(src['try_jobs'])
    if J.is_dir():
        for j in sorted(p.name for p in J.iterdir()):
            o = J / j / 'opus'
            sh = next((J / j / n for n in ('sheet.png', 'sheet.jpg') if (J / j / n).is_file()), None)
            pl = next((o / n for n in ('plan-clean.do-podtyazhki.json', 'plan-clean.json', 'plan.json') if (o / n).is_file()), None)
            ft = next((o / 'overlay' / n for n in ('fit-ruki.json', 'fit.json') if (o / 'overlay' / n).is_file()), None)
            if sh and pl and ft:
                yield j, str(sh), str(pl), str(ft)
    E = Path(src['ekz'])
    if E.is_dir():
        for j in sorted(p.name for p in E.iterdir() if p.is_dir()):
            o = E / j / 'opus'
            pl = next((o / n for n in ('plan-clean.json', 'plan.json') if (o / n).is_file()), None)
            ft = o / 'overlay' / 'fit.json'
            sh = next((Path(src['ekz_listy_koren']) / b / j / n for b in src['ekz_listy'] for n in ('plan.png', 'plan.jpg', 'plan.jpeg', 'plan.webp')
                       if (Path(src['ekz_listy_koren']) / b / j / n).is_file()), None)
            if pl and ft.is_file() and sh:
                yield 'ekz-' + j, str(sh), str(pl), str(ft)


def dhash(g):
    m = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA).astype(np.int16)
    return int(''.join('1' if v else '0' for v in (m[:, 1:] > m[:, :-1]).ravel()), 2)


def godnost(plan, fit, g, R):
    """почему основа не годится (None — годится): привязка принята, без зеркала, доля точек стен в 3 px ≥ порога, один уровень, стен ≥ N, лист = sheet_px."""
    o = R['osnova']
    if not fit or fit.get('found') != 'fit' or not fit.get('scale_px_per_unit_cm'):
        return 'привязки нет'
    if fit.get('flipy'):
        return 'привязка с зеркалом'
    if (fit.get('inliers_share_le_3px') or 0) < o['min_doli_3px']:
        return 'доля в 3 px < %s' % o['min_doli_3px']
    if not plan or len(plan.get('levels') or []) != 1:
        return 'не один уровень'
    if len(plan['levels'][0].get('walls') or []) < o['min_sten']:
        return 'стен < %d' % o['min_sten']
    if g is None:
        return 'лист не читается'
    if fit.get('sheet_px') and [g.shape[1], g.shape[0]] != [int(v) for v in fit['sheet_px']]:
        return 'лист не того размера, что у привязки'
    q = G.v_px(fit, np.array([v for ab in G.steny_cm(plan).values() for v in ab]))
    if float((q.max(0) - q.min(0)).max()) < o['min_dolya_ramki'] * max(g.shape):     # схлопнутая привязка (доля в 3 px у неё 1,0)
        return 'план меньше %s листа (схлопнутая привязка)' % o['min_dolya_ramki']
    return None


def osnovy(R, log=print):
    """30 основ: обязательные (Воронеж, владелец TG 3091/3114) — без порога доли; остальные — годные, без дублей картинки (dhash), в порядке сида."""
    o = R['osnova']
    vse = list(kandidaty(R))
    obyaz = [x for x in vse if x[0] in o['obyazatelno']]
    rest = [x for x in vse if x[0] not in o['obyazatelno']]
    random.Random(R['seed']).shuffle(rest)
    out, hs, otkaz = [], [], {}
    for key, sh, pl, ft in obyaz + rest:
        if len(out) >= o['n']:
            break
        plan, fit = _json(pl), _json(ft)
        g = cv2.imread(sh, cv2.IMREAD_GRAYSCALE)
        why = godnost(plan, dict(fit or {}, inliers_share_le_3px=1.0) if key in o['obyazatelno'] else fit, g, R)
        if why is None:
            h = dhash(g)
            if any(bin(h ^ x).count('1') <= o['dhash_max'] for x in hs):
                why = 'дубль картинки'
            else:
                hs.append(h)
        if why:
            otkaz[why] = otkaz.get(why, 0) + 1
            continue
        out.append({'key': key, 'sheet': sh, 'plan': pl, 'fit': ft, 'in3': fit.get('inliers_share_le_3px'), 'sten': len(plan['levels'][0]['walls']),
                    's': fit['scale_px_per_unit_cm']})
    log('основ %d из %d кандидатов; отказы: %s' % (len(out), len(vse), otkaz))
    return out, otkaz


def _u(rnd, ab):
    return rnd.uniform(float(ab[0]), float(ab[1]))


def _pm(rnd, ab):
    return _u(rnd, ab) * rnd.choice((-1.0, 1.0))


def _dlinnye(plan, mn):
    return [i for i, (a, b) in G.steny_cm(plan).items() if float(np.hypot(*(b - a))) >= mn]


def _pero(g):
    """тон пера = самые тёмные чернила листа (1-й процентиль): обманка не бледнее линий чертежа."""
    return int(np.percentile(g, 1))


# --- 1: привязка ---
def vid1(base, plan, fit, g, rnd, R):
    p = R['vid1']
    S = G.steny_cm(plan)
    Pc = np.array([v for ab in S.values() for v in ab])
    q = G.v_px(fit, Pc)
    s = float(fit['scale_px_per_unit_cm'])
    m = 1.0 + _pm(rnd, p['masshtab'])
    th = _pm(rnd, p['povorot_deg'])
    t = np.array([_pm(rnd, p['sdvig_cm']), _pm(rnd, p['sdvig_cm'])]) * s
    c = q.mean(0)
    a = math.radians(th)
    Rm = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    q2 = c + m * (q - c) @ Rm.T + t
    fc = G.fit_po_tochkam(fit, Pc, q2)
    return {'fit': fc, 'karta': {'tip': 'id'}, 'zadano': {'masshtab': round(m, 4), 'povorot_deg': round(th, 3), 'sdvig_cm': [round(v / s, 1) for v in t]}}


# --- 2: мелкий лист ---
def vid2(base, plan, fit, g, rnd, R, col):
    p = R['vid2']
    H, W = g.shape
    Ld = _u(rnd, p['dlinnaya_storona_px'])
    kk = Ld / max(H, W)
    W2, H2 = max(8, int(round(W * kk))), max(8, int(round(H * kk)))
    kx, ky = W2 / W, H2 / H
    sg = _u(rnd, p['sigma_px'])
    qj = int(round(_u(rnd, p['jpeg'])))
    im = cv2.resize(col, (W2, H2), interpolation=cv2.INTER_AREA)
    im = cv2.GaussianBlur(im, (0, 0), sg)
    ok, buf = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, qj])
    im = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    case = {'karta': {'tip': 'umen', 'k': [kx, ky]}}
    S = G.steny_cm(plan)
    Pc = np.array([v for ab in S.values() for v in ab])
    fc = G.fit_po_tochkam(fit, Pc, G.karta(case, G.v_px(fit, Pc)))     # привязка, какую дал бы /try на этом листе: подобие, лучшее к истине
    fc['sheet_px'] = [W2, H2]
    case.update(fit=fc, img=im, zadano={'dlinnaya_px': W2 if W2 >= H2 else H2, 'sigma_px': round(sg, 2), 'jpeg': qj, 's_px_cm': round(fc['scale_px_per_unit_cm'], 4)})
    return case


# --- 3: обманки ---
def _otrezok(img, a, b, col, th):
    cv2.line(img, tuple(int(round(v)) for v in a), tuple(int(round(v)) for v in b), col, th, cv2.LINE_8)    # без сглаживания: тонкая линия в полный тон


def vid3(base, plan, fit, g, rnd, R, col):
    p = R['vid3']
    img = col.copy()
    s = float(fit['scale_px_per_unit_cm'])
    pen = _pero(g)
    cl = (pen, pen, pen)
    th = 1 if s < p['pero2_ot_s'] else 2
    S = G.steny_cm(plan)
    T = {w['id']: float(w.get('thickness') or 0.15) * G.k_plana(plan) for w in plan['levels'][0]['walls']}
    dl = _dlinnye(plan, p['min_dlina_cm'])
    rnd.shuffle(dl)
    obm = []
    it = iter(dl)

    def vzyat():
        return next(it, None)

    def ramka(i):
        a, b = S[i]
        L = float(np.hypot(*(b - a)))
        u = (b - a) / L
        return a, b, L, u, np.array([-u[1], u[0]])

    for _ in range(p['cepochek']):                       # размерная цепочка: линия ∥ стене за гранью на 3–20 см, засечки 45°, число
        i = vzyat()
        if i is None:
            break
        a, b, L, u, n = ramka(i)
        sd = rnd.choice((-1.0, 1.0))
        d = _u(rnd, p['razmer_cm'])
        off = sd * (T[i] / 2 + d)
        A, B = a + n * off, b + n * off
        _otrezok(img, G.v_px(fit, A)[0], G.v_px(fit, B)[0], cl, th)
        zs = [0.0, 1.0] + sorted(rnd.uniform(0.2, 0.8) for _ in range(rnd.choice((1, 2))))
        for z in zs:
            c = A + (B - A) * z
            dd = (u + n) / math.sqrt(2) * p['zasechka_cm']
            _otrezok(img, G.v_px(fit, c - dd)[0], G.v_px(fit, c + dd)[0], cl, th)
        tp = G.v_px(fit, (A + B) / 2 + n * sd * p['tekst_otstup_cm'])[0]
        cv2.putText(img, str(int(round(L * 10))), (int(tp[0]), int(tp[1])), cv2.FONT_HERSHEY_SIMPLEX, max(0.3, s * 0.012), cl, 1, cv2.LINE_AA)
        obm.append({'stena': i, 'vid': 'цепочка', 'ot_grani_cm': round(d, 1), 'storona': sd})
    for _ in range(p['mebeli']):                         # мебель: прямоугольник стороной ∥ стене, зазор от грани 5–30 см
        i = vzyat()
        if i is None:
            break
        a, b, L, u, n = ramka(i)
        sd = rnd.choice((-1.0, 1.0))
        gap = _u(rnd, p['mebel_zazor_cm'])
        dln = min(_u(rnd, p['mebel_dlina_cm']), 0.8 * L)
        gl = _u(rnd, p['mebel_glubina_cm'])
        t0 = rnd.uniform(0.05, max(0.06, 0.95 - dln / L)) * L
        c0 = a + u * t0 + n * sd * (T[i] / 2 + gap)
        pts = [c0, c0 + u * dln, c0 + u * dln + n * sd * gl, c0 + n * sd * gl]
        Q = G.v_px(fit, np.array(pts)).astype(np.int32)
        cv2.polylines(img, [Q], True, cl, th, cv2.LINE_8)
        obm.append({'stena': i, 'vid': 'мебель', 'zazor_cm': round(gap, 1), 'storona': sd})
    for _ in range(p['shtrih_sten']):                    # штриховка 45° внутри полосы стены (как БТИ) и пятно пола у соседней грани
        i = vzyat()
        if i is None:
            break
        a, b, L, u, n = ramka(i)
        mask = np.zeros(g.shape, np.uint8)
        poly = G.v_px(fit, np.array([a + n * T[i] / 2, b + n * T[i] / 2, b - n * T[i] / 2, a - n * T[i] / 2])).astype(np.int32)
        cv2.fillPoly(mask, [poly], 255)
        sd = rnd.choice((-1.0, 1.0))
        t0 = rnd.uniform(0.0, 0.5) * L
        ps = p['pyatno_cm']
        c0 = a + u * t0 + n * sd * (T[i] / 2 + _u(rnd, p['pyatno_zazor_cm']))
        poly2 = G.v_px(fit, np.array([c0, c0 + u * min(ps, L - t0), c0 + u * min(ps, L - t0) + n * sd * ps, c0 + n * sd * ps])).astype(np.int32)
        cv2.fillPoly(mask, [poly2], 255)
        sh = np.zeros_like(img)
        step = max(3, int(round(p['shtrih_shag_cm'] * s)))
        H, W = g.shape
        for x0 in range(-H, W + H, step):
            cv2.line(sh, (x0, 0), (x0 + H, H), (255, 255, 255), 1, cv2.LINE_8)
        m = (sh[:, :, 0] > 0) & (mask > 0)
        img[m] = cl
        obm.append({'stena': i, 'vid': 'штриховка', 'pyatno_storona': sd})
    return {'fit': dict(fit), 'karta': {'tip': 'id'}, 'img': img, 'zadano': {'obmanki': obm}}


# --- 4: изгиб ---
def vid4(base, plan, fit, g, rnd, R, col):
    p = R['vid4']
    s = float(fit['scale_px_per_unit_cm'])
    S = G.steny_cm(plan)
    q = G.v_px(fit, np.array([v for ab in S.values() for v in ab]))
    lo, hi = q.min(0), q.max(0)
    dg = float(np.hypot(*(hi - lo)))
    pad = 0.2 * (hi - lo)
    gs = []
    for _ in range(p['gaussov']):
        ang = rnd.uniform(0, 2 * math.pi)
        gs.append([rnd.uniform(lo[0] - pad[0], hi[0] + pad[0]), rnd.uniform(lo[1] - pad[1], hi[1] + pad[1]), _u(rnd, p['sigma_dolya']) * dg,
                   math.cos(ang), math.sin(ang)])
    X, Y = np.meshgrid(np.linspace(lo[0], hi[0], 40), np.linspace(lo[1], hi[1], 40))
    dx, dy = G.pole(gs, X, Y)
    A = _u(rnd, p['amplituda_cm']) * s
    kf = A / max(1e-9, float(np.hypot(dx, dy).max()))
    gs = [[c[0], c[1], c[2], c[3] * kf, c[4] * kf] for c in gs]
    H, W = g.shape
    Xg, Yg = np.meshgrid(np.arange(W, dtype=np.float64), np.arange(H, dtype=np.float64))
    dx, dy = G.pole(gs, Xg, Yg)
    img = cv2.remap(col, (Xg - dx).astype(np.float32), (Yg - dy).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return {'fit': dict(fit), 'karta': {'tip': 'izgib', 'gaussy': gs}, 'img': img, 'zadano': {'amplituda_cm': round(A / s, 1), 'gaussov': len(gs)}}


# --- 5: ошибки Клода ---
def _sdvinut_konec(plan, wid, kon, v, k):
    """конец стены wid (0 — from, 1 — to) сдвинуть на v (см); проёмы стены держат место на листе (смещение от from — поправка вдоль)."""
    for w in plan['levels'][0]['walls']:
        if w['id'] != wid:
            continue
        key = ('from', 'to')[kon]
        a0, b0 = np.array(w['from'], float) * k, np.array(w['to'], float) * k
        w[key] = [float(x) for x in (np.array(w[key], float) + v / k)]
        if kon == 0:
            u = (b0 - a0) / max(1e-9, float(np.hypot(*(b0 - a0))))
            for o in plan['levels'][0].get('openings', []):
                if o.get('wall') == wid:
                    o['offset'] = float(o.get('offset') or 0) - float(np.dot(v, u)) / k


def _sosedi(plan, pt, krome, tol):
    S = G.steny_cm(plan)
    return [(i, j) for i, ab in S.items() if i not in krome for j in (0, 1) if float(np.hypot(*(ab[j] - pt))) <= tol]


def kosye_gruppy(plan, p, tol):
    """косые группы плана: стены, чьё направление отходит от главных осей плана (по длине, mod 90°) больше kosaya_min_deg, связанные стыками
    конец-к-концу; группа годится, если её длина ≥ kosaya_min_dlina_cm. → [[id, …], …] по убыванию длины (директор 01.12: +13° — только таким листам)."""
    S = G.steny_cm(plan)
    L = {i: float(np.hypot(*(b - a))) for i, (a, b) in S.items()}
    th = {i: float(np.degrees(np.arctan2(*(b - a)[::-1]))) for i, (a, b) in S.items()}
    z = sum(L[i] * np.exp(4j * np.radians(th[i])) for i in S)
    os0 = float(np.degrees(np.angle(z))) / 4.0                          # главная ось mod 90°
    otk = {i: abs(((th[i] - os0 + 45.0) % 90.0) - 45.0) for i in S}
    kos = {i for i in S if otk[i] > p['kosaya_min_deg'] and L[i] > 0}
    gr, vis = [], set()
    for i in sorted(kos):
        if i in vis:
            continue
        st, comp = [i], []
        vis.add(i)
        while st:
            x = st.pop()
            comp.append(x)
            for y in kos - vis:
                if any(float(np.hypot(*(S[x][a] - S[y][b]))) <= tol for a in (0, 1) for b in (0, 1)):
                    vis.add(y)
                    st.append(y)
        if sum(L[x] for x in comp) >= p['kosaya_min_dlina_cm']:
            gr.append(sorted(comp))
    return sorted(gr, key=lambda c: -sum(L[x] for x in c))


def vid5(base, plan, fit, g, rnd, R, nomer):
    p = R['vid5']
    k = G.k_plana(plan)
    pc = copy.deepcopy(plan)
    dl = _dlinnye(plan, p['min_dlina_cm'])
    S = G.steny_cm(plan)
    tol = R['merka']['styk_poisk_cm']
    kg = kosye_gruppy(plan, p, tol)
    if not kg:                                           # нет косой группы: одна стена поперёк на ±5…30 см, соседи у её концов — следом (стыки целы)
        i = rnd.choice(dl or list(S))
        a, b = S[i]
        u = (b - a) / max(1e-9, float(np.hypot(*(b - a))))
        dlt = _pm(rnd, p['sdvig_cm'])
        v = np.array([-u[1], u[0]]) * dlt
        for j, ab in S.items():                          # Т-стыки: конец соседа на теле стены — тоже следом
            for kj in (0, 1):
                if j != i and min(float(np.hypot(*(ab[kj] - a))), float(np.hypot(*(ab[kj] - b)))) > tol:
                    t = float(np.dot(ab[kj] - a, u))
                    if 0.0 < t < float(np.hypot(*(b - a))) and abs(float(np.dot(ab[kj] - a, np.array([-u[1], u[0]])))) <= tol:
                        _sdvinut_konec(pc, j, kj, v, k)
        for kon in (0, 1):
            for j, kj in _sosedi(plan, S[i][kon], {i}, tol):
                _sdvinut_konec(pc, j, kj, v, k)
            _sdvinut_konec(pc, i, kon, v, k)
        _pochinit_styki(plan, pc, {i}, tol, k)
        return {'plan': pc, 'fit': dict(fit), 'karta': {'tip': 'id'}, 'zadano': {'tip': 'стена', 'stena': i, 'sdvig_cm': round(dlt, 1)}}
    gr = rnd.choice(kg)                                  # косая группа плана целиком — поворот на ±13° вокруг её центра, стыки целы
    cen = np.mean([S[j][kj] for j in gr for kj in (0, 1)], axis=0)
    ug = float(p['gruppa_deg']) * rnd.choice((-1.0, 1.0))
    rot = lambda pt: G.rot_about(np.asarray(pt, float), ug, cen)[0]  # noqa: E731
    novye = {}
    for j in gr:                                         # концы группы: повёрнуты; конец на теле чужой стены (Т-стык) — скользит по ней
        for kj in (0, 1):
            pt = S[j][kj]
            nw = rot(pt)
            hozyain = [h for h, ab in S.items() if h not in gr and min(float(np.hypot(*(pt - ab[0]))), float(np.hypot(*(pt - ab[1])))) > tol
                       and _do_otr(pt, ab[0], ab[1]) <= tol]
            if hozyain:
                h0, h1 = S[hozyain[0]]
                q0, q1 = rot(S[j][0]), rot(S[j][1])
                nw = _peresechenie(q0, q1, h0, h1, nw)
            novye[(j, kj)] = nw
    for (j, kj), nw in novye.items():
        v = nw - S[j][kj]
        for jj, kk2 in _sosedi(plan, S[j][kj], set(gr), tol):   # соседи конец-к-концу — следом
            _sdvinut_konec(pc, jj, kk2, v, k)
        _sdvinut_konec(pc, j, kj, v, k)
    for jj, ab in S.items():                             # Т-стыки чужих стен на теле группы — их конец следом за телом
        if jj in gr:
            continue
        for kk2 in (0, 1):
            pt = ab[kk2]
            for j in gr:
                a, b = S[j]
                if min(float(np.hypot(*(pt - a))), float(np.hypot(*(pt - b)))) > tol and _do_otr(pt, a, b) <= tol:
                    _sdvinut_konec(pc, jj, kk2, rot(pt) - pt, k)
                    break
    _pochinit_styki(plan, pc, set(gr), tol, k)
    return {'plan': pc, 'fit': dict(fit), 'karta': {'tip': 'id'}, 'zadano': {'tip': 'группа', 'steny': gr, 'povorot_deg': ug, 'centr_cm': [round(float(x), 1) for x in cen]}}


def _pochinit_styki(plan, pc, fixed, tol, k, krugov=4):
    """стыки исходного плана, разошедшиеся после порчи (цепочкой: сосед соседа), — снова сомкнуть: конец не-главной стены — к концу соседа
    или на прямую стены-хозяина (Т-стык, по перпендикуляру). fixed — стены порчи, их не трогаем. Клод ошибается связным планом."""
    S0 = G.steny_cm(plan)
    styki = []
    for i, ab in S0.items():
        for j in (0, 1):
            for b, cd in S0.items():
                if b == i:
                    continue
                kk = [jb for jb in (0, 1) if float(np.hypot(*(ab[j] - cd[jb]))) <= tol]
                if kk:
                    styki.append(((i, j), (b, kk[0])))
                elif _do_otr(ab[j], cd[0], cd[1]) <= tol:
                    styki.append(((i, j), (b, None)))
    for _ in range(krugov):
        ok = True
        for (a, ja), (b, jb) in styki:
            if a in fixed and (jb is None or b in fixed):
                continue
            S = G.steny_cm(pc)
            if jb is not None:
                d = S[b][jb] - S[a][ja]
                if float(np.hypot(*d)) > tol / 2:
                    if a in fixed:
                        _sdvinut_konec(pc, b, jb, -d, k)
                    else:
                        _sdvinut_konec(pc, a, ja, d, k)
                    ok = False
            else:
                p, (h0, h1) = S[a][ja], S[b]
                if _do_otr(p, h0, h1) > tol / 2:
                    u = (h1 - h0) / max(1e-9, float(np.hypot(*(h1 - h0))))
                    q = h0 + u * float(np.dot(p - h0, u))
                    _sdvinut_konec(pc, a, ja, q - p, k)
                    ok = False
        if ok:
            break


def _do_otr(p, a, b):
    d = b - a
    L2 = float(np.dot(d, d))
    t = 0.0 if L2 < 1e-12 else min(1.0, max(0.0, float(np.dot(p - a, d)) / L2))
    return float(np.hypot(*(p - (a + t * d))))


def _peresechenie(p0, p1, q0, q1, zapas):
    """точка пересечения прямых p0p1 и q0q1; параллельны — zapas."""
    d1, d2 = p1 - p0, q1 - q0
    den = float(d1[0] * d2[1] - d1[1] * d2[0])
    if abs(den) < 1e-9:
        return zapas
    t = float((q0 - p0)[0] * d2[1] - (q0 - p0)[1] * d2[0]) / den
    return p0 + t * d1


def sobrat(R, out, log=print):
    """основы → out/osnovy.json; случаи → out/sluchai/<id>/case.json (+ sheet.png, если лист меняется). Воспроизводимо: сид R.seed."""
    os.makedirs(out, exist_ok=True)
    osn, otkaz = osnovy(R, log)
    Path(out, 'osnovy.json').write_text(json.dumps({'osnovy': osn, 'otkazy': otkaz, 'kriterij': R['osnova']}, ensure_ascii=False, indent=1), encoding='utf-8')
    ids = []
    for bi, b in enumerate(osn):
        plan, fit = _json(b['plan']), _json(b['fit'])
        col = cv2.imread(b['sheet'], cv2.IMREAD_COLOR)
        g = cv2.cvtColor(col, cv2.COLOR_BGR2GRAY)
        for vid in R['vidy']:
            seed = int(hashlib.sha256(('%s|%s|%d' % (R['seed'], b['key'], vid)).encode()).hexdigest()[:8], 16)
            rnd = random.Random(seed)
            if vid == 0:
                c = {'fit': dict(fit), 'karta': {'tip': 'id'}, 'zadano': {}}
            elif vid == 1:
                c = vid1(b, plan, fit, g, rnd, R)
            elif vid == 2:
                c = vid2(b, plan, fit, g, rnd, R, col)
            elif vid == 3:
                c = vid3(b, plan, fit, g, rnd, R, col)
            elif vid == 4:
                c = vid4(b, plan, fit, g, rnd, R, col)
            else:
                c = vid5(b, plan, fit, g, rnd, R, bi)
            cid = 'v%d-%s' % (vid, b['key'])
            d = Path(out, 'sluchai', cid)
            d.mkdir(parents=True, exist_ok=True)
            img = c.pop('img', None)
            sheet = b['sheet']
            if img is not None:
                sheet = str(d / 'sheet.png')
                cv2.imwrite(sheet, img)
                c['fit']['sheet_px'] = [int(img.shape[1]), int(img.shape[0])]
            case = dict(c, id=cid, vid=vid, seed=seed, osnova=b, sheet=sheet)
            Path(d, 'case.json').write_text(json.dumps(case, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
            ids.append(cid)
        log('%d/%d %s' % (bi + 1, len(osn), b['key']))
    return ids
