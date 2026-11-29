"""П11т · «толщина стены не из своих» (владелец TG 2312, совет Fable 98в § «Проверка кодом»): замер толщины каждой стены ответа по листу,
кластеры толщин листа и пометка «подозрение: мебель». Только СПРАВКА в guard.json — без звонка, стены не убираются. $0, без сети.

Правило владельца: стены на плане одной толщины, самое большее двух (несущие и перегородки, или стены дома и более тонкая балконная);
полоса внутри квартиры другой толщины или нарисованная иначе — мебель (чаще встроенный шкаф: две тонкие линии ≈ 0,5–0,7 м без заливки стены).

Замер (шаг 1). Стена ответа переводится на лист привязкой tf (масштаб px/см, сдвиг, поворот — fit.json наложения). Вдоль стены (10–90 % длины)
куски по `chunk_cm`; кусок под проёмом ответа (окно, дверь ± opening_margin_cm) и кусок, где ось ± near_cm выходит за край картинки, не мерится.
В каждом куске — средний по длине профиль ПОПЕРЁК оси: доля «кромки» (тёмное, rel < edge_rel) и доля «заливки» (fill_map: темнее местной
бумаги, рябь штриховки или темнее fill_abs бумаги листа; rel — яркость относительно местной бумаги). Кромка — отрезок профиля с долей ≥ edge_min.
Кандидаты в куске:
  • сплошная полоса: одна кромка шириной ≥ solid_min_cm (залитая стена) — толщина = её ширина;
  • пара кромок: внешняя грань — внешняя грань, pair_min_cm…pair_max_cm; между ними заливка ≥ fill_min → «стена» (штриховка/заливка);
    между ними пусто (≤ empty_max, других кромок нет), кромки тонкие (≤ thin_max_cm), ширина shkaf_cm → «шкаф»;
  • одна тонкая линия на оси (≤ thin_max_cm) без пары — «линия» (толщина = ширина линии); тёмная масса шире — кусок пустой.
Ось может лежать на любой кромке: кандидат годен, если ось внутри него (± axis_tol_px) или ближняя кромка не дальше near_cm.
Выбор: ось внутри — раньше; «стена»/сплошная — раньше «шкафа»; затем ближе к оси; среди «стен» — шире (внешние кромки).
Стена измерена, если годных кусков ≥ min_valid_share (и ≥ min_valid_n); вид — «шкаф», если таких кусков ≥ shkaf_share, иначе толщина — медиана.
Сдвиг: в большинстве кусков ось ВНЕ выбранной полосы стены — медиана расстояния до неё (сдвиг_см). Пусто: доля кусков без кандидата.

Кластеры (шаг 2): измеренные толщины (не «шкаф»), взвешенные длиной, режутся по разрыву > max(gap_abs_cm, gap_rel · предыдущей).
«Свои» — не больше max_own групп, у каждой ≥ own_min_share длины; группа, целиком из стен у балкона (outdoor), — своя третьей.

Годность листа: пометки ставятся, только если привязка точная — измерено ≥ min_measured_n стен и на своей полосе ≥ min_on_band из них
(сбитая привязка двигает все стены разом, ошибка Opus — одну-две).
Пометка (шаг 3) «подозрение: мебель», стены балкона/лоджии — никогда (правило — о полосе внутри квартиры):
  • «шкаф»; • сдвиг ≥ shift_min_cm от полосы стены (стена проведена по мебели или мимо стены, как wR3E на h0wE);
  • пусто ≥ empty_share кусков на читаемом листе (измерено ≥ empty_sheet_min_measured стен) — на листе здесь стены нет (wQ2Q3);
  • не наружная стена с толщиной вне своих групп больше чем на max(off_abs_cm, off_rel · толщины) — при off_own_flag, иначе «на заметку».
На заметку: наружная стена, у которой снаружи в outside_cm от оси лежит полоса-«стена» своей толщины (стена проведена по шкафу).
Замер не удался — стена не помечается. Все пороги — storozh_rules.json (p11t), здесь только счёт."""
import math

import cv2
import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

UNIT_CM = {'m': 100.0, 'cm': 1.0, 'mm': 0.1, 'ft': 30.48, 'in': 2.54}


def rel_map(gray, frac=0.12):
    """яркость относительно местной бумаги (бумага ≈ 1, чернила < 1): фон = медиана в окне ≈ frac короткой стороны листа (линий в окне меньше половины —
    медиана = бумага; фото с тенью и перегибом листа выравнивается). Считается на уменьшенной вдвое копии (медиана большим окном — дорого)."""
    g = gray.astype(np.float32)
    small = cv2.resize(gray, (max(1, gray.shape[1] // 2), max(1, gray.shape[0] // 2)), interpolation=cv2.INTER_AREA)
    k = max(15, int(round(min(small.shape) * frac)) | 1)
    bg = cv2.medianBlur(small, k)
    bg = cv2.resize(bg, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    return g / np.maximum(bg, 1.0)


def fill_map(rel, cfg, gray):
    """«заливка» стены: тёмное (rel < fill_rel) или рябь — перепад яркости (Собель по rel) > fill_grad. Бледная штриховка фото-листа по тёмности
    не отличается от бумаги (rel ≈ 0,95 против 1,00), а по ряби — отличается (h0wE: штриховка 0,24–0,56, бумага ≤ 0,07).
    Третье — темнее fill_abs бумаги ВСЕГО листа (90-й перцентиль яркости): толстая стена, залитая ровным серым, сама поднимает «местную бумагу»
    медианы и по rel выглядит пустой (kazan-14291079: залитая стена 51 см была «шкафом»)."""
    gx = cv2.Sobel(rel, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(rel, cv2.CV_32F, 0, 1, ksize=3)
    paper = max(float(np.percentile(gray, 90)), 1.0)
    return ((rel < cfg['fill_rel']) | (np.hypot(gx, gy) > cfg['fill_grad']) | (gray.astype(np.float32) < cfg['fill_abs'] * paper)).astype(np.float32)


def walls_cm(plan):
    """→ [{'id','kind','a','b','проёмы'}] в см плана (все уровни); проёмы — [(от, до)] см от начала стены (двери, окна, проходы ответа)."""
    k = UNIT_CM.get(plan.get('units') or 'm', 100.0)
    out = []
    for lv in plan.get('levels') or []:
        ops = {}
        for o in lv.get('openings') or []:
            try:
                off, wd = float(o.get('offset') or 0.0) * k, float(o.get('width') or 0.0) * k
            except (TypeError, ValueError):
                continue
            if wd > 0:
                ops.setdefault(o.get('wall'), []).append((off, off + wd))
        for w in lv.get('walls') or []:
            if isinstance(w.get('from'), list) and isinstance(w.get('to'), list):
                out.append({'id': w.get('id', ''), 'kind': w.get('kind') or 'interior',
                            'a': np.array(w['from'][:2], float) * k, 'b': np.array(w['to'][:2], float) * k, 'проёмы': ops.get(w.get('id'), [])})
    return out


def to_px(tf, p):
    """точка плана (см) → пиксели листа: tf = {'s' (px/см), 'tx','ty', 'rot_deg' (0), 'rot_center' (см или None), 'flipy' (False)}."""
    q = np.array(p, float).copy()
    if tf.get('flipy'):
        q[1] = -q[1]
    rd = float(tf.get('rot_deg') or 0.0)
    if rd:
        c = np.array(tf.get('rot_center') or [0.0, 0.0], float)
        t = math.radians(rd)
        R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
        q = c + R @ (q - c)
    return q * float(tf['s']) + np.array([float(tf['tx']), float(tf['ty'])])


def _runs(mask):
    """непрерывные куски True → [(i0, i1)] включительно."""
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


def _merge(runs, gap):
    out = []
    for r in runs:
        if out and r[0] - out[-1][1] - 1 <= gap:
            out[-1] = (out[-1][0], r[1])
        else:
            out.append(r)
    return out


def chunk_pick(e, f, c, s, cfg):
    """Один кусок: e/f — доли кромки/заливки по смещению поперёк (индекс c — ось), s — px/см. → кандидат {'вид','см','от','до','зазор_см','заливка'} или None."""
    runs = _merge(_runs(e >= cfg['edge_min']), int(cfg.get('edge_merge_px', 1)))
    tol = float(cfg['axis_tol_px'])
    cands = []

    def gap_of(a, b):
        if a - tol <= c <= b + tol:
            return 0.0
        return (min(abs(c - a), abs(c - b))) / s

    for (a, b) in runs:
        w = (b - a + 1) / s
        if w >= cfg['solid_min_cm'] and w <= cfg['pair_max_cm']:
            cands.append({'вид': 'стена', 'как': 'сплошная', 'см': w, 'от': a, 'до': b, 'зазор_см': gap_of(a, b), 'заливка': float(np.mean(f[a:b + 1]))})
    for i in range(len(runs) - 1):                       # пара — СОСЕДНИЕ кромки (между ними других линий нет): иначе стена «прихватывает» мебель рядом
        j = i + 1
        a, b = runs[i][0], runs[j][1]
        D = (b - a + 1) / s
        if D > cfg['pair_max_cm'] or D < cfg['pair_min_cm']:
            continue
        tr = int(cfg.get('trim_px', 2))                  # у самих линий рябь всегда есть (их края) — заливку считаем без tr px у кромок
        ins = f[runs[i][1] + 1 + tr:runs[j][0] - tr]
        if len(ins) == 0:
            continue
        fill = float(np.mean(ins))
        g = gap_of(a, b)
        if fill >= cfg['fill_min']:
            cands.append({'вид': 'стена', 'как': 'пара', 'см': D, 'от': a, 'до': b, 'зазор_см': g, 'заливка': fill})
        elif (fill <= cfg['empty_max'] and cfg['shkaf_cm'][0] <= D <= cfg['shkaf_cm'][1]
              and (runs[i][1] - runs[i][0] + 1) / s <= cfg['thin_max_cm'] and (runs[j][1] - runs[j][0] + 1) / s <= cfg['thin_max_cm']):
            cands.append({'вид': 'шкаф', 'как': 'пара', 'см': D, 'от': a, 'до': b, 'зазор_см': g, 'заливка': fill})
    cands = [x for x in cands if x['зазор_см'] <= cfg['near_cm']]
    if cands:
        cands.sort(key=lambda x: (x['зазор_см'] > 0, x['вид'] != 'стена', round(x['зазор_см'], 1), -x['заливка']))
        return cands[0]
    on = [(a, b) for (a, b) in runs if a - tol <= c <= b + tol and (b - a + 1) / s <= cfg['thin_max_cm']]     # линия — тонкая; тёмная масса шире — не стена, кусок пустой
    if on:
        a, b = on[0]
        return {'вид': 'линия', 'как': 'линия', 'см': (b - a + 1) / s, 'от': a, 'до': b, 'зазор_см': 0.0, 'заливка': float(np.mean(f[a:b + 1]))}
    return None


def profiles(rel, fil, pa, pb, s, cfg, R):
    """куски стены pa→pb (px): для каждого — (e, f) средние по длине куска доли кромки/заливки (fil = fill_map) на смещениях −R…R (px, шаг 1). → (список (e, f), центр c)"""
    L = float(np.hypot(*(pb - pa)))
    u = (pb - pa) / L
    n = np.array([-u[1], u[0]])
    offs = np.arange(-R, R + 1, dtype=np.float32)
    ts = np.arange(0.1 * L, 0.9 * L, 1.0, dtype=np.float32)
    if len(ts) == 0:
        return [], R
    X = (pa[0] + u[0] * ts[:, None] + n[0] * offs[None, :]).astype(np.float32)
    Y = (pa[1] + u[1] * ts[:, None] + n[1] * offs[None, :]).astype(np.float32)
    V = cv2.remap(rel, X, Y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=1.0)
    E = (V < cfg['edge_rel']).astype(np.float32)
    F = cv2.remap(fil, X, Y, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
    H, W = rel.shape
    near = int(math.ceil(cfg['near_cm'] * s))
    lo, hi = max(0, R - near), min(2 * R + 1, R + near + 1)
    inside = (X[:, lo:hi] >= 0) & (X[:, lo:hi] <= W - 1) & (Y[:, lo:hi] >= 0) & (Y[:, lo:hi] <= H - 1)     # ось ± near_cm в пределах картинки
    step = max(int(round(cfg['chunk_cm'] * s)), int(cfg.get('chunk_min_px', 8)))
    out = []
    for i0 in range(0, len(ts), step):
        if len(ts) - i0 < step // 2 and out:
            break
        t0, t1 = float(ts[i0]), float(ts[min(i0 + step, len(ts)) - 1])
        out.append((E[i0:i0 + step].mean(0), F[i0:i0 + step].mean(0), (t0 / L, t1 / L), bool(inside[i0:i0 + step].all())))
    return out, R


def _in_openings(span, Lcm, ops, margin):
    """кусок (доли длины стены) больше чем наполовину под проёмом ответа (± margin см) — в замер не идёт: у окна и двери полоса стены другая."""
    a, b = span[0] * Lcm, span[1] * Lcm
    if b <= a:
        return False
    cov = sum(max(0.0, min(b, hi + margin) - max(a, lo - margin)) for lo, hi in ops)
    return cov > 0.5 * (b - a)


def outside_dir(w, rooms_u):
    """+1/−1 — сторона нормали, где НЕТ комнат ответа (снаружи); None — не понять."""
    if rooms_u is None:
        return None
    m = (w['a'] + w['b']) / 2.0
    L = float(np.hypot(*(w['b'] - w['a'])))
    if L < 1e-6:
        return None
    u = (w['b'] - w['a']) / L
    n = np.array([-u[1], u[0]])
    ins = [rooms_u.contains(Point(*(m + n * sg * 40.0))) for sg in (1, -1)]
    if ins[0] and not ins[1]:
        return -1
    if ins[1] and not ins[0]:
        return 1
    return None


def rooms_union_cm(plan):
    k = UNIT_CM.get(plan.get('units') or 'm', 100.0)
    gs = []
    for lv in plan.get('levels') or []:
        for r in lv.get('rooms') or []:
            pg = r.get('polygon') or []
            if len(pg) >= 3:
                g = Polygon([(float(x) * k, float(y) * k) for x, y in pg])
                g = g if g.is_valid else g.buffer(0)
                if not g.is_empty:
                    gs.append(g)
    return unary_union(gs) if gs else None


def outdoor_walls(plan, cfg):
    """id стен у балкона/лоджии (комната kind outdoor или имя со словами balcony_words): оба конца стены ≤ outdoor_touch_cm от контура такой комнаты."""
    k = UNIT_CM.get(plan.get('units') or 'm', 100.0)
    words = [x.lower() for x in cfg.get('balcony_words') or []]
    polys = []
    for lv in plan.get('levels') or []:
        for r in lv.get('rooms') or []:
            nm = str(r.get('name') or '').lower()
            if (r.get('kind') == 'outdoor' or any(x in nm for x in words)) and len(r.get('polygon') or []) >= 3:
                polys.append(Polygon([(float(x) * k, float(y) * k) for x, y in r['polygon']]).buffer(0))
    out = set()
    if not polys:
        return out
    tch = float(cfg['outdoor_touch_cm'])
    for w in walls_cm(plan):
        for g in polys:
            if g.exterior.distance(Point(*w['a'])) <= tch and g.exterior.distance(Point(*w['b'])) <= tch:
                out.add(w['id'])
    return out


def measure(plan, gray, tf, cfg):
    """Шаг 1 → [{'стена','вид_стены','длина_см','толщина_см' | None,'вид' ('стена'|'линия'|'шкаф'|None),'кусков','годных','шкаф_кусков','снаружи_полоса_см'}]."""
    rel = rel_map(gray)
    fil = fill_map(rel, cfg, gray)
    s = float(tf['s'])
    R = int(math.ceil(max(cfg['near_cm'] + cfg['pair_max_cm'], cfg['outside_cm'][1] + cfg['pair_max_cm']) * s)) + 2
    ru = rooms_union_cm(plan)
    rows = []
    for w in walls_cm(plan):
        L_cm = float(np.hypot(*(w['b'] - w['a'])))
        pa, pb = to_px(tf, w['a']), to_px(tf, w['b'])
        Lpx = float(np.hypot(*(pb - pa)))
        row = {'стена': w['id'], 'вид_стены': w['kind'], 'длина_см': round(L_cm, 1), 'толщина_см': None, 'вид': None, 'кусков': 0, 'годных': 0, 'шкаф_кусков': 0,
               'под_проёмом': 0, 'у_края': 0, 'пусто_доля': None, 'сдвиг_см': None, 'снаружи_полоса_см': None}
        if Lpx < cfg['min_len_px']:
            rows.append(row)
            continue
        prof, c = profiles(rel, fil, pa, pb, s, cfg, R)
        keep = [p for p in prof if not _in_openings(p[2], L_cm, w['проёмы'], cfg['opening_margin_cm'])]
        row['под_проёмом'] = len(prof) - len(keep)
        prof = [p for p in keep if p[3]]                                   # полоса у края картинки обрезана — кусок не мерим
        row['у_края'] = len(keep) - len(prof)
        picks = [chunk_pick(e, f, c, s, cfg) for e, f, _, _ in prof]
        good = [p for p in picks if p is not None]
        sk = [p for p in good if p['вид'] == 'шкаф']
        row.update(кусков=len(picks), годных=len(good), шкаф_кусков=len(sk), пусто_доля=round(1.0 - len(good) / len(picks), 2) if picks else None)
        if len(good) >= cfg['min_valid_n'] and len(good) >= cfg['min_valid_share'] * len(picks):
            if len(sk) >= cfg['shkaf_share'] * len(good):
                row.update(вид='шкаф', толщина_см=round(float(np.median([p['см'] for p in sk])), 1))
            else:
                st = [p for p in good if p['вид'] != 'шкаф']
                vids = [p['вид'] for p in st]
                row.update(вид='стена' if vids.count('стена') >= vids.count('линия') else 'линия', толщина_см=round(float(np.median([p['см'] for p in st])), 1))
                band = [p['зазор_см'] for p in st if p['вид'] == 'стена']
                if band and sum(1 for g in band if g > 0) * 2 > len(band):      # ось ВНЕ полосы стены в большинстве кусков — сколько до неё
                    row['сдвиг_см'] = round(float(np.median([g for g in band if g > 0])), 1)
        if w['kind'] == 'exterior':
            sg = outside_dir(w, ru)
            if sg is not None:
                row['снаружи_полоса_см'] = outside_strip(prof, c, s, sg, cfg)
        rows.append(row)
    return rows


def outside_strip(prof, c, s, sg, cfg):
    """медиана по кускам: ширина полосы-«стены» (пара с заливкой или сплошная), чья ближняя кромка снаружи в outside_cm от оси; нет в ≥ половине кусков — None."""
    lo, hi = cfg['outside_cm']
    found = []
    for e, f, _, _ in prof:
        runs = _merge(_runs(e >= cfg['edge_min']), int(cfg.get('edge_merge_px', 1)))
        best = None
        for i in range(len(runs)):
            for j in range(i, min(i + 2, len(runs))):     # сплошная (i = j) или пара соседних кромок
                a, b = runs[i][0], runs[j][1]
                D = (b - a + 1) / s
                if D > cfg['pair_max_cm']:
                    break
                if i == j:
                    if D < cfg['solid_min_cm']:
                        continue
                    fill = 1.0
                else:
                    if D < cfg['pair_min_cm']:
                        continue
                    tr = int(cfg.get('trim_px', 2))
                    ins = f[runs[i][1] + 1 + tr:runs[j][0] - tr]
                    fill = float(np.mean(ins)) if len(ins) else 0.0
                if fill < cfg['fill_min']:
                    continue
                near = (a - c) / s if sg > 0 else (c - b) / s
                if lo <= near <= hi and (best is None or near < best[0]):
                    best = (near, D)
        found.append(best)
    ok = [x for x in found if x is not None]
    if len(ok) < 0.5 * max(len(found), 1):
        return None
    return round(float(np.median([x[1] for x in ok])), 1)


def clusters(rows, cfg, outdoor=()):
    """Шаг 2: группы толщин листа (взвешено длиной). → {'группы': [{'от','до','доля','стен','своя','балкон'}], 'свои': [(от, до)]}"""
    ms = sorted([(r['толщина_см'], r['длина_см'], r['стена']) for r in rows if r['толщина_см'] is not None and r['вид'] in ('стена', 'линия')])
    tot = sum(x[1] for x in ms)
    groups = []
    for t, L, wid in ms:
        if groups and t - groups[-1]['до'] <= max(cfg['gap_abs_cm'], cfg['gap_rel'] * groups[-1]['до']):
            g = groups[-1]
            g['до'], g['длина'] = t, g['длина'] + L
            g['стены'].append(wid)
        else:
            groups.append({'от': t, 'до': t, 'длина': L, 'стены': [wid]})
    for g in groups:
        g['доля'] = round(g['длина'] / tot, 3) if tot else 0.0
        g['балкон'] = bool(outdoor) and all(w in outdoor for w in g['стены'])
    big = sorted([g for g in groups if g['доля'] >= cfg['own_min_share']], key=lambda g: -g['доля'])[:int(cfg['max_own'])]
    for g in groups:
        g['своя'] = (g in big) or g['балкон']
    return {'группы': [{'от': g['от'], 'до': g['до'], 'доля': g['доля'], 'стен': len(g['стены']), 'своя': g['своя'], 'балкон': g['балкон']} for g in groups],
            'свои': [(g['от'], g['до']) for g in groups if g['своя']]}


def off_own(t, own, cfg):
    """толщина t вне всех своих групп больше чем на max(off_abs_cm, off_rel · t)?"""
    if not own:
        return False
    d = min(0.0 if lo <= t <= hi else min(abs(t - lo), abs(t - hi)) for lo, hi in own)
    return d > max(cfg['off_abs_cm'], cfg['off_rel'] * t)


def flags(rows, cl, cfg, outdoor=()):
    """Шаг 3 → [{'стена','почему'}] — «подозрение: мебель»; «на заметку» — отдельным списком.
    Стены балкона/лоджии (outdoor) не помечаются: правило владельца — о полосе ВНУТРИ квартиры, у балкона ограждение, а не стена.
    «Толщина не как у своих» — только у не наружных стен (наружная толще перегородок по устройству дома; простенки между окнами, бетон).
    Наружные ловятся «шкафом», сдвигом от полосы стены и пустым местом."""
    own = cl['свои']
    out, note = [], []
    n_meas = sum(1 for r in rows if r['толщина_см'] is not None)
    readable = bool(rows) and n_meas >= cfg['empty_sheet_min_measured'] * len(rows)
    for r in rows:
        if r['стена'] in outdoor:
            continue
        t = r['толщина_см']
        if t is None:
            pe = r.get('пусто_доля')
            if readable and pe is not None and r['кусков'] >= cfg['min_valid_n'] and pe >= cfg['empty_share']:
                out.append({'стена': r['стена'], 'почему': 'на листе здесь нет стены: пусто в %d из %d кусков (лист читается: измерено %d из %d стен)' % (
                    round(pe * r['кусков']), r['кусков'], n_meas, len(rows))})
            continue
        if r.get('сдвиг_см') is not None and r['сдвиг_см'] >= cfg['shift_min_cm']:
            out.append({'стена': r['стена'], 'почему': 'стена проведена в %.0f см от полосы стены листа (%.0f см) — по мебели?' % (r['сдвиг_см'], t)})
            continue
        if r['вид'] == 'шкаф':
            out.append({'стена': r['стена'], 'почему': 'похоже на шкаф: две тонкие линии %.0f см без заливки стены' % t})
        elif r['вид_стены'] != 'exterior' and off_own(t, own, cfg):
            (out if cfg['off_own_flag'] else note).append({'стена': r['стена'], 'почему': 'толщина %.0f см не как у стен листа (%s)' % (t, ', '.join('%.0f–%.0f' % g for g in own))})
        so = r.get('снаружи_полоса_см')
        if so is not None and own and not off_own(so, own, cfg):
            note.append({'стена': r['стена'], 'почему': 'снаружи рядом полоса стены %.0f см — стена проведена по мебели?' % so})
    return out, note


def spravka(plan, gray, tf, cfg):
    """Всё вместе → {'стены': rows, 'группы': …, 'свои': …, 'мебель': [...], 'на_заметку': [...], 'измерено': n, 'стен': N}."""
    rows = measure(plan, gray, tf, cfg)
    od = outdoor_walls(plan, cfg)
    cl = clusters(rows, cfg, od)
    ok, why = sheet_ok(rows, cfg)
    fl, note = flags(rows, cl, cfg, od) if ok else ([], [])
    return {'стены': rows, 'группы': cl['группы'], 'свои': cl['свои'], 'мебель': fl, 'на_заметку': note, 'лист_годен': ok, 'привязка': why,
            'измерено': sum(1 for r in rows if r['толщина_см'] is not None), 'стен': len(rows)}


def sheet_ok(rows, cfg):
    """Лист годен для пометок? Сдвиг и «пусто» верны только при точной привязке плана к листу. Привязка сбита — сдвинуты ВСЕ стены разом
    (сдвиг, поворот листа); ошибка Opus — одна-две стены, а соседние лежат на своих полосах. Годен: измерено ≥ min_measured_n стен и из них
    на своей полосе (сдвиг < shift_min_cm) ≥ min_on_band. Статус наложения тут не судья: на листе со стенами по шкафам оно как раз «не легло».
    → (годен?, причина словами)."""
    meas = [r for r in rows if r['толщина_см'] is not None and r['вид'] != 'шкаф']
    if len(meas) < cfg['min_measured_n']:
        return False, 'измерено стен %d < %d' % (len(meas), cfg['min_measured_n'])
    on = sum(1 for r in meas if r.get('сдвиг_см') is None or r['сдвиг_см'] < cfg['shift_min_cm'])
    if on < cfg['min_on_band'] * len(meas):
        return False, 'на своей полосе %d из %d измеренных стен (< %.0f %%) — привязка плана к листу сбита, сдвиг и «пусто» не считаю' % (on, len(meas), 100 * cfg['min_on_band'])
    return True, 'на своей полосе %d из %d измеренных стен' % (on, len(meas))


def load_gray(path):
    """лист → серый uint8; прозрачный фон — белая бумага (как vetka_fit.load_gray: пиксели те же, по ним считалась привязка наложения)."""
    from PIL import Image
    im = Image.open(path)
    if im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info):
        rgba = im.convert('RGBA')
        bg = Image.new('RGBA', rgba.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, rgba)
    return np.array(im.convert('L'))


def tf_from_fit(fj):
    """fit.json наложения (vetka_fit) → tf; нет масштаба — None."""
    s = (fj or {}).get('scale_px_per_unit_cm')
    sh = (fj or {}).get('shift_px')
    if not isinstance(s, (int, float)) or s <= 0 or not isinstance(sh, list) or len(sh) < 2:
        return None
    return {'s': float(s), 'tx': float(sh[0]), 'ty': float(sh[1]), 'rot_deg': float(fj.get('rot_deg') or 0.0), 'rot_center': fj.get('rot_center_cm'), 'flipy': bool(fj.get('flipy'))}


COLS = ('стена', 'вид_стены', 'длина_см', 'толщина_см', 'вид', 'кусков', 'годных', 'шкаф_кусков', 'под_проёмом', 'у_края', 'пусто_доля', 'сдвиг_см', 'снаружи_полоса_см', 'пометка')


def write_csv(path, out):
    """walls-thick.csv: строка на стену ответа — толщина по листу, вид, куски, пометка («мебель: …» / «на заметку: …»)."""
    import csv
    why = {x['стена']: 'мебель: ' + x['почему'] for x in out['мебель']}
    for x in out['на_заметку']:
        why.setdefault(x['стена'], 'на заметку: ' + x['почему'])
    with open(path, 'w', encoding='utf-8', newline='') as f:
        wr = csv.writer(f)
        wr.writerow(COLS)
        for r in out['стены']:
            wr.writerow([r.get(c, '') if c != 'пометка' else why.get(r['стена'], '') for c in COLS])


def plain(x):
    """числа numpy → обычные (для guard.json)"""
    import json
    return json.loads(json.dumps(x, ensure_ascii=False, default=lambda v: v.item() if hasattr(v, 'item') else str(v)))


def main(argv):
    """python tolshchina.py <plan-clean.json> <лист> <fit.json наложения> <walls-thick.csv> [правила storozh_rules.json] → толщина каждой стены + пометки (печать итога)."""
    import json
    import os
    if len(argv) < 4:
        print(main.__doc__)
        return 2
    plan = json.load(open(argv[0], encoding='utf-8'))
    rp = argv[4] if len(argv) > 4 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'storozh_rules.json')
    cfg = json.load(open(rp, encoding='utf-8'))['p11t']
    tf = tf_from_fit(json.load(open(argv[2], encoding='utf-8')))
    if tf is None:
        print('нет привязки в fit.json — не меряю')
        return 1
    out = spravka(plan, load_gray(argv[1]), tf, cfg)
    write_csv(argv[3], out)
    print('измерено %d из %d стен · свои %s · подозрение: мебель %d' % (out['измерено'], out['стен'], out['свои'], len(out['мебель'])))
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
