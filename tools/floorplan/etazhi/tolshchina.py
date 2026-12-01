"""Толщина каждой стены — по пикселям листа после привязки (T-20261130-tolshchina-po-pikselyam; план try-tolshchina-po-pikselyam-01; ответы советника 126, 129, 131).

Нейросеть даёт, какие стены и где. Толщину можно измерить по картинке там, где стена легла на линию листа. Чистая функция: план и лист не меняет, на диск не пишет.

  tolshchina_v_plan(plan, g, fit, rows=None, cfg=None) → (план с полями, отчёт)
    plan — plan.v1 (plan-clean.json после правил и правок человека); g — лист, серый uint8; fit — overlay/fit.json (или fit-ruki.json);
    rows — walls.csv как {id стены: класс} (нет — «на линии» решает сам замер).

Что пишется в каждую измеренную стену (поле `thickness` нейросети НЕ трогаем; договор — ответ 128 п.5):
  thickness_px      — метры (всегда метры, независимо от plan.units), медиана сечений, до 1 см;
  thickness_px_n    — сколько сечений смерено;
  thickness_px_ok   — True: n ≥ min_sections, разброс p90−p10 ≤ max_spread_m, вид стены определён, значение в общем пределе 0,06–0,70 м, стена на линии;
  thickness_px_vid  — zalivka | seraya | kontur | shtrihovka (необязательное, для отчёта и кадров).
Вид не определён → только thickness_px_n=0 и thickness_px_ok=False (читатель берёт агента). Стена не мерилась (короткая, нет листа, не на линии) — полей нет.

Четыре вида стен на листе (ответ 129 п.1), каждый мерится своим способом:
  залитая      — сплошная тёмная полоса: ширина тёмного участка через ось;
  серая        — ровная серая заливка (светлее порога чернил): ширина на середине между серым и бумагой;
  контурная    — две тонкие линии граней, внутри бумага: расстояние между НАРУЖНЫМИ краями пары линий (ширина тёмного — это перо, не стена);
  штриховка    — между штрихами белое: сначала замкнуть промежутки вдоль стены (период — автокорреляция), потом как залитая."""
import copy
import json
import math
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
VIDY = ('zalivka', 'seraya', 'kontur', 'shtrihovka')


def load_cfg(path=None):
    return json.load(open(path or os.path.join(HERE, 'tolshchina.json'), encoding='utf-8'))


def _cv2():
    import cv2
    return cv2


VIDY_LISTOV = ('foto', 'plohoj', 'skan', 'prochij')     # виды листа для `vidy_listov_vyklyucheny` в tolshchina.json (ответ 133 п.2)


def vid_lista(bgr, rules=None):
    """Вид листа по `kachestvo_lista` (он же работает в /try живьём): foto — флаги photo/photo_bg; plohoj — прочий плохой вердикт; skan — ровный светлый фон
    (чистый скан ИЛИ цифровой план: различить программа не может); prochij — остальное. Как в мерке 3 (`rab-tolshchina/izmerit.py`). Нужен `etazhi` в sys.path."""
    import kachestvo_lista as KL
    R = rules or KL.load_rules()
    cv = KL.classify_image(bgr, R)
    keys = {x['key'] for x in cv['flags']}
    if keys & {'photo', 'photo_bg'}:
        return 'foto'
    if cv['verdict'] == 'плохой':
        return 'plohoj'
    return 'skan' if KL.flat_scan(cv['features'], R['flags']) else 'prochij'


def rot_about(Q, deg, c):
    """Как vetka_fit.rot_about: повернуть точки плана (N×2, см) на deg градусов вокруг c."""
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    d = np.asarray(Q, float) - np.array(c, float)
    return np.stack([c[0] + d[:, 0] * ca - d[:, 1] * sa, c[1] + d[:, 0] * sa + d[:, 1] * ca], 1)


def to_px_fn(fit):
    """план (см) → пиксели листа: тот же порядок, что в vetka_fit.main (поворот, зеркало по y, масштаб, сдвиг)."""
    s = float(fit['scale_px_per_unit_cm'])
    tx, ty = fit['shift_px']
    rot, rc = fit.get('rot_deg') or 0.0, fit.get('rot_center_cm')
    flip = bool(fit.get('flipy'))

    def f(P):
        P = np.asarray(P, float).reshape(-1, 2)
        if rot and rc:
            P = rot_about(P, rot, rc)
        if flip:
            P = P * [1.0, -1.0]
        return P * s + [tx, ty]
    return f, s


def poloska(g, pa, pb, half_px):
    """Полоса вдоль стены (u — вдоль, v — поперёк, ось в строке half_px): → (S float32 [2·half+1, n], u) или None."""
    cv2 = _cv2()
    pa, pb = np.asarray(pa, float), np.asarray(pb, float)
    L = float(np.hypot(*(pb - pa)))
    n = int(L)
    if n < 8:
        return None
    u = (pb - pa) / L
    v = np.array([-u[1], u[0]])
    ii = np.arange(n, dtype=np.float32)[None, :] + 0.5
    jj = (np.arange(2 * half_px + 1, dtype=np.float32) - half_px)[:, None]
    mx = (pa[0] + u[0] * ii + v[0] * jj).astype(np.float32)
    my = (pa[1] + u[1] * ii + v[1] * jj).astype(np.float32)
    S = cv2.remap(g.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    inside = (mx[half_px] >= 0) & (mx[half_px] < g.shape[1]) & (my[half_px] >= 0) & (my[half_px] < g.shape[0])
    return S, inside


def _runs(mask):
    """[(a, b)] включительно — непрерывные куски True."""
    out, a = [], None
    for i, m in enumerate(mask):
        if m and a is None:
            a = i
        elif not m and a is not None:
            out.append((a, i - 1))
            a = None
    if a is not None:
        out.append((a, len(mask) - 1))
    return out


def _cross_lo(col, a, level):
    """левая граница тёмного куска, начинающегося в a: подпиксельный переход через level между a−1 и a (a == 0 — на границе полосы)."""
    if a == 0:
        return None
    c0, c1 = float(col[a - 1]), float(col[a])
    t = 0.5 if c0 == c1 else (c0 - level) / (c0 - c1)
    return (a - 1) + min(max(t, 0.0), 1.0)


def _cross_hi(col, b, level):
    if b >= len(col) - 1:
        return None
    c0, c1 = float(col[b]), float(col[b + 1])
    t = 0.5 if c0 == c1 else (level - c0) / (c1 - c0)
    return b + min(max(t, 0.0), 1.0)


def _smooth3(x):
    y = np.convolve(x, [0.25, 0.5, 0.25], mode='same')
    y[0], y[-1] = x[0], x[-1]
    return y


def _peak_width(P, a):
    """ширина вершины a на половине её высоты (идём в стороны, пока не ниже половины)."""
    h = 0.5 * P[a]
    lo = a
    while lo > 0 and P[lo - 1] >= h:
        lo -= 1
    hi = a
    while hi < len(P) - 1 and P[hi + 1] >= h:
        hi += 1
    return hi - lo + 1


def _period(sigs, cfg):
    """(период, CV): период по автокорреляции яркости вдоль стены, СРЕДНЕЙ по отдельным строкам у оси (усреднять строки нельзя: диагональные штрихи
    при высоте полосы больше периода дают почти ровную сумму и периодичность исчезает). CV — среднее по строкам."""
    sigs = np.atleast_2d(sigs)
    n = sigs.shape[1]
    if n < 24:
        return None, 0.0
    acs, cvs = [], []
    for sg in sigs:
        m, sd = float(sg.mean()), float(sg.std())
        if m <= 1e-6:
            continue
        x = sg - m
        ac = np.correlate(x, x, 'full')[n - 1:]
        if ac[0] <= 1e-9:
            continue
        acs.append(ac / ac[0])
        cvs.append(sd / m)
    if not acs:
        return None, 0.0
    ac, cv = np.mean(acs, 0), float(np.mean(cvs))
    for p in range(2, n // 3):
        if ac[p] >= cfg['hatch_corr_min'] and ac[p] >= ac[p - 1] and ac[p] >= ac[p + 1]:
            return p, cv
    return None, cv


def opredelit_vid(S, valid, s_px_cm, cfg):
    """Вид стены по средней поперечной картине полосы S (строки — поперёк). → dict(vid, S2, paper, ...) или {'vid': None, 'prichina': …}.
    Нет линии, нет ровной полосы, нет пары линий — вид не определён (честнее, чем гадать)."""
    cv2 = _cv2()
    half = (S.shape[0] - 1) // 2
    tol = max(2, int(round(cfg['axis_tol_m'] * 100 * s_px_cm)))
    if int(valid.sum()) < 8:
        return {'vid': None, 'prichina': 'мало столбцов'}
    paper = float(np.percentile(S[:, valid], cfg['paper_percentile']))
    D = np.clip(paper - S, 0, None)
    Pm = D[:, valid].mean(1)
    if Pm.max() < cfg['min_contrast']:
        return {'vid': None, 'prichina': 'нет линии (контраст мал)', 'paper': paper}
    # штриховка: яркость вдоль оси периодична
    S2, hatch, per = S, False, None
    bnd = max(1, int(round(cfg['hatch_band_m'] * 100 * s_px_cm)))
    runs = _runs(valid)
    if runs:
        a, b = max(runs, key=lambda r: r[1] - r[0])
        sig = D[half - bnd:half + bnd + 1, a:b + 1]
        p98 = float(np.percentile(D[:, a:b + 1], 99))
        per, cvv = _period(sig, cfg)
        if per and cvv >= cfg['hatch_cv_min'] and float(sig.mean()) >= 0.1 * p98:
            k = max(3, int(round(cfg['hatch_open_k'] * per)) | 1)
            S2 = cv2.morphologyEx(S, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, 1)))
            hatch = True
            D = np.clip(paper - S2, 0, None)
            Pm = D[:, valid].mean(1)
    Dmax = float(Pm.max())
    Pn = _smooth3(Pm / Dmax) if Dmax > 0 else Pm
    # контур: две узкие вершины, между ними бумага, ось между ними
    if not hatch:
        from scipy.signal import find_peaks
        pk, _ = find_peaks(Pn, height=cfg['contour_peak_min'], prominence=0.3)
        best = None
        for i, a in enumerate(pk):
            for b in pk[i + 1:]:
                sp = int(b - a)
                if sp < cfg['contour_min_gap_px'] + 2 or sp > 0.8 * 100 * s_px_cm:
                    continue
                mid = (a + b) / 2.0
                if abs(mid - half) > tol:
                    continue
                inner = Pn[a + 1 + sp // 5:b - sp // 5] if sp >= 6 else Pn[a + 1:b]
                if inner.size == 0 or float(inner.max()) > cfg['contour_interior_max']:
                    continue
                # узость вершин: ширина на половине высоты
                wa, wb = _peak_width(Pn, int(a)), _peak_width(Pn, int(b))
                if max(wa, wb) > max(3.0, cfg['contour_pen_max_share'] * sp):
                    continue
                key = (abs(mid - half), sp)
                if best is None or key < best[0]:
                    best = (key, int(a), int(b))
        if best is not None:
            _, a, b = best
            Dpen = float(min(Pm[a], Pm[b]))
            return {'vid': 'kontur', 'S2': S2, 'paper': paper, 'Dp': Dpen, 'half': half, 'tol': tol, 'period': None}
    # залитая / серая / штриховка: ровная полоса у оси
    grp = [(a, b) for a, b in _runs(Pn >= 0.5) if b >= half - tol and a <= half + tol]
    if not grp:
        return {'vid': None, 'prichina': 'нет полосы у оси', 'paper': paper}
    a, b = max(grp, key=lambda r: min(r[1], half + tol) - max(r[0], half - tol))
    w = b - a + 1
    near_px = int(cfg['neighbor_m'] * 100 * s_px_cm)
    for a2, b2 in _runs(Pn >= cfg['neighbor_peak_min']):
        if (a2, b2) == (a, b) or (a2 >= a and b2 <= b):
            continue
        if (a2 > b and a2 - b <= near_px) or (b2 < a and a - b2 <= near_px):
            return {'vid': None, 'prichina': 'рядом вторая линия (двойная линия или перо контура)', 'paper': paper}
    if w < cfg['min_plateau_px']:
        return {'vid': None, 'prichina': 'линия тоньше стены (%d px)' % w, 'paper': paper}
    core = Pn[a + w // 5:b - w // 5 + 1] if w >= 5 else Pn[a:b + 1]
    if float(core.std()) > cfg['plateau_flat']:
        return {'vid': None, 'prichina': 'полоса неровная', 'paper': paper}
    Dp = float(Pm[a + w // 5:b - w // 5 + 1].mean() if w >= 5 else Pm[a:b + 1].mean())
    if Dp < cfg['min_contrast']:
        return {'vid': None, 'prichina': 'полоса слишком бледная', 'paper': paper}
    vid = 'shtrihovka' if hatch else ('zalivka' if Dp >= cfg['fill_dark'] else 'seraya')
    return {'vid': vid, 'S2': S2, 'paper': paper, 'Dp': Dp, 'half': half, 'tol': tol, 'period': per}


def _width_filled(col, level, half, tol):
    """ширина тёмного куска (ниже level), ближайшего к оси: подпиксельно; кусок на границе полосы — None."""
    runs = _runs(col < level)
    best = None
    for a, b in runs:
        ov = min(b, half + tol) - max(a, half - tol)
        if ov >= 0:
            if best is None or ov > best[0]:
                best = (ov, a, b)
    if best is None:
        return None
    _, a, b = best
    lo, hi = _cross_lo(col, a, level), _cross_hi(col, b, level)
    if lo is None or hi is None:
        return None
    return hi - lo


def _width_kontur(col, level, half, tol, min_gap, max_sp):
    """расстояние между НАРУЖНЫМИ краями пары линий, внутри — бумага, середина пары у оси."""
    runs = _runs(col < level)
    best = None
    for i, (a1, b1) in enumerate(runs):
        for a2, b2 in runs[i + 1:]:
            gap = a2 - b1 - 1
            if gap < min_gap:
                continue
            lo, hi = _cross_lo(col, a1, level), _cross_hi(col, b2, level)
            if lo is None or hi is None or hi - lo > max_sp:
                continue
            mid = (lo + hi) / 2.0
            if abs(mid - half) > tol:
                continue
            if float(np.mean(col[b1 + 1:a2] > level)) < 0.8:
                continue
            key = (abs(mid - half), hi - lo)
            if best is None or key < best[0]:
                best = (key, hi - lo)
    return None if best is None else best[1]


def izmerit_stenu(g, pa, pb, s_px_cm, bad_m, cfg):
    """Одна стена: концы pa, pb — пиксели листа; bad_m — [(от, до)] метры вдоль стены, где не мерим (концы, проёмы, стыки).
    → dict(vid, n, widths_px (список), ...) ; vid None — не определён; None — не мерилась (коротка / нет листа)."""
    L_px = float(np.hypot(*(np.asarray(pb, float) - np.asarray(pa, float))))
    L_m = L_px / s_px_cm / 100.0
    if L_m < cfg['min_wall_m']:
        return None
    half = max(8, int(round(cfg['strip_half_m'] * 100 * s_px_cm)))
    r = poloska(g, pa, pb, half)
    if r is None:
        return None
    S, inside = r
    n = S.shape[1]
    valid = inside.copy()
    for lo, hi in bad_m:
        i0, i1 = int(math.floor(lo * 100 * s_px_cm)), int(math.ceil(hi * 100 * s_px_cm))
        valid[max(0, i0):max(0, i1)] = False
    if int(valid.sum()) < 8:
        return {'vid': None, 'n': 0, 'prichina': 'нет свободных столбцов', 'L_m': L_m}
    # вид — по окнам ≈ 0,5 м вдоль стены (ось плана ±5 см ошибается и чуть наклонена: средний профиль по всей стене размазывается, пара линий контура пропала бы)
    win = max(24, int(round(cfg['window_m'] * 100 * s_px_cm)))
    wins = []
    for ra, rb in _runs(valid):
        a = ra
        while rb - a + 1 >= 16:
            b = min(rb, a + win - 1)
            if rb - b < 12:
                b = rb
            sub = np.ones(b - a + 1, bool)
            info = opredelit_vid(S[:, a:b + 1], sub, s_px_cm, cfg)
            wins.append((a, b, info))
            a = b + 1
    if not wins:
        return {'vid': None, 'n': 0, 'prichina': 'нет окон', 'L_m': L_m}
    votes = {}
    for _, _, info in wins:
        if info['vid'] is not None:
            votes[info['vid']] = votes.get(info['vid'], 0) + 1
    if not votes:
        return {'vid': None, 'n': 0, 'prichina': wins[0][2].get('prichina'), 'L_m': L_m}
    vid, cnt = max(votes.items(), key=lambda kv: kv[1])
    if cnt < cfg['vid_majority'] * len(wins):
        return {'vid': None, 'n': 0, 'prichina': 'вид нестабилен %s из %d окон' % (votes, len(wins)), 'L_m': L_m}
    step = max(1, int(round(cfg['section_step_m'] * 100 * s_px_cm)))
    widths = []
    for a, b, info in wins:
        if info['vid'] != vid:
            continue
        S2, paper, Dp, tol = info['S2'], info['paper'], info['Dp'], info['tol']
        level = paper - 0.5 * Dp
        for j in range(0, b - a + 1, step):
            col = S2[:, j]
            if vid == 'kontur':
                w = _width_kontur(col, level, half, tol, cfg['contour_min_gap_px'], 0.8 * 100 * s_px_cm)
            else:
                w = _width_filled(col, level, half, tol)
            if w is not None and w > 0:
                widths.append(w)
    dps = [info['Dp'] for _, _, info in wins if info['vid'] == vid]
    return {'vid': vid, 'n': len(widths), 'widths_px': widths, 'L_m': L_m, 'okna': '%d/%d' % (cnt, len(wins)), 'Dp': float(np.median(dps)) if dps else 0.0}


def _seg_pt_dist(P, A, B):
    d = B - A
    L2 = float(d @ d)
    t = 0.0 if L2 == 0 else min(max(float((P - A) @ d) / L2, 0.0), 1.0)
    return float(np.hypot(*(P - (A + t * d)))), t


def _seg_cross_t(A, B, C, D):
    """параметр t на A→B пересечения отрезков A→B и C→D, или None."""
    r, q = B - A, D - C
    den = r[0] * q[1] - r[1] * q[0]
    if abs(den) < 1e-9:
        return None
    w = C - A
    t = (w[0] * q[1] - w[1] * q[0]) / den
    u = (w[0] * r[1] - w[1] * r[0]) / den
    return t if 0 <= t <= 1 and 0 <= u <= 1 else None


def _bad_ranges(i, walls_cm, opens_cm, cfg):
    """[(от, до)] метры вдоль стены i: концы, проёмы, стыки с другими стенами."""
    A, B = walls_cm[i]
    L = float(np.hypot(*(B - A)))
    Lm = L / 100.0
    bad = [(0.0, cfg['end_skip_m']), (Lm - cfg['end_skip_m'], Lm + 1)]
    for off, wd in opens_cm.get(i, []):
        bad.append(((off - 0.0) / 100.0 - cfg['opening_pad_m'], (off + wd) / 100.0 + cfg['opening_pad_m']))
    near = cfg['junction_near_m'] * 100.0
    for j, (C, D) in enumerate(walls_cm):
        if j == i:
            continue
        ts = []
        for P in (C, D):
            d, t = _seg_pt_dist(P, A, B)
            if d <= near:
                ts.append(t)
        tc = _seg_cross_t(A, B, C, D)
        if tc is not None:
            ts.append(tc)
        for t in ts:
            bad.append((t * Lm - cfg['junction_skip_m'], t * Lm + cfg['junction_skip_m']))
    return bad


def tolshchina_v_plan(plan, g, fit, rows=None, cfg=None):
    """См. модуль. Копия плана с полями + отчёт по стенам [{id, vid, n, thickness_m, spread_m, ok, prichina}]."""
    cfg = cfg or load_cfg()
    plan2 = copy.deepcopy(plan)
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    topx, s = to_px_fn(fit)
    otchet = []
    for lv in plan2.get('levels', []):
        walls = lv.get('walls') or []
        ids = {w.get('id'): i for i, w in enumerate(walls)}
        wcm = [(np.array([w['from'][0] * k, w['from'][1] * k], float), np.array([w['to'][0] * k, w['to'][1] * k], float)) for w in walls]
        opens = {}
        for o in lv.get('openings') or []:
            i = ids.get(o.get('wall'))
            if i is not None and o.get('offset') is not None and o.get('width') is not None:
                opens.setdefault(i, []).append((float(o['offset']) * k, float(o['width']) * k))
        for w in walls:                                  # повторный проход по плану с прежними полями: устаревшее не оставляем
            for key in ('thickness_px', 'thickness_px_n', 'thickness_px_ok', 'thickness_px_vid'):
                w.pop(key, None)
        for i, w in enumerate(walls):
            cls = (rows or {}).get(w.get('id'))
            if rows is not None and cls is not None and cls != 'на линии':
                otchet.append({'id': w.get('id'), 'vid': None, 'n': 0, 'ok': None, 'prichina': 'класс: %s' % cls})
                continue
            pa, pb = topx([wcm[i][0], wcm[i][1]])
            r = izmerit_stenu(g, pa, pb, s, _bad_ranges(i, wcm, opens, cfg), cfg)
            if r is None:
                otchet.append({'id': w.get('id'), 'vid': None, 'n': 0, 'ok': None, 'prichina': 'не мерилась (коротка)'})
                continue
            row = {'id': w.get('id'), 'vid': r['vid'], 'n': r['n'], 'ok': False, 'prichina': r.get('prichina')}
            if r['vid'] is None or r['n'] == 0:
                w['thickness_px_n'] = 0
                w['thickness_px_ok'] = False
                otchet.append(row)
                continue
            wd = np.array(r['widths_px'], float) / s / 100.0
            med = float(np.median(wd))
            spread = float(np.percentile(wd, 90) - np.percentile(wd, 10)) if len(wd) > 1 else 0.0
            ok = r['n'] >= cfg['min_sections'] and spread <= cfg['max_spread_m'] and cfg['limit_min_m'] <= med <= cfg['limit_max_m']
            wpx = med * 100.0 * s
            slabo = r.get('Dp', 0.0) < cfg['min_contrast_ok'] or wpx < cfg['min_width_px']
            ok = ok and not slabo
            if not ok:
                row['prichina'] = ('n<%d' % cfg['min_sections'] if r['n'] < cfg['min_sections'] else ('разброс %.3f' % spread if spread > cfg['max_spread_m'] else
                                   ('вне предела %.2f' % med if not (cfg['limit_min_m'] <= med <= cfg['limit_max_m']) else
                                    'слабо: контраст %.0f (нужно ≥ %d) или стена %.1f px (нужно ≥ %d)' % (r.get('Dp', 0.0), cfg['min_contrast_ok'], wpx, cfg['min_width_px']))))
            w['thickness_px'] = round(med, 2)
            w['thickness_px_n'] = int(r['n'])
            w['thickness_px_ok'] = bool(ok)
            w['thickness_px_vid'] = r['vid']
            row.update({'thickness_m': med, 'spread_m': spread, 'ok': bool(ok)})
            otchet.append(row)
    plan2.pop('tolshchina_lista', None)
    lista = tolshchina_lista(plan2, cfg)
    if lista:
        plan2['tolshchina_lista'] = lista
    return plan2, otchet


def tolshchina_lista(plan, cfg):
    """Толщина ЛИСТА по виду стены (ответ советника 133 § 1): медиана `thickness_px` у ok-стен вида — exterior; interior (+ partition), если таких стен ≥ lista_min_walls и
    их разброс p90−p10 ≤ lista_max_spread_m. Нужна читателю А3 (rab-33), чтобы в одной квартире не было ступенек 0,22 (по пикселям) / 0,40 (типовая): порядок читателя —
    своя thickness_px → tolshchina_lista своего вида → thickness агента → типовая. → {exterior, n_ext, interior, n_int} (только выполнившие условие) или {}."""
    groups = {'exterior': [], 'interior': []}
    for lv in plan.get('levels', []):
        for w in lv.get('walls') or []:
            if w.get('thickness_px_ok') is True and w.get('thickness_px') is not None:
                groups['exterior' if w.get('kind') == 'exterior' else 'interior'].append(float(w['thickness_px']))
    out = {}
    for kd, key_n in (('exterior', 'n_ext'), ('interior', 'n_int')):
        xs = groups[kd]
        if len(xs) >= cfg['lista_min_walls'] and float(np.percentile(xs, 90) - np.percentile(xs, 10)) <= cfg['lista_max_spread_m']:
            out[kd] = round(float(np.median(xs)), 2)
            out[key_n] = len(xs)
    return out
