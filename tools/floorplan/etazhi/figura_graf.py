"""Фигура целиком по графу (T-20261202-14b; план try-podtyazhka-sten-01 § 21; владелец TG 3469–3513, советник 144/145).

Слово владельца: вектор = фигура; найти на листе такую же фигуру ЦЕЛИКОМ по смыслу — углы, развилки, что с чем соединено — и сказать, на сколько процентов
она похожа. Не по точным наклонам и толщинам, без перебора настроек, без нашей наводки (привязка fit и поиск формы не нужны).

  maska_lista(g)            → {'m': маска стен (полосовой фильтр по толщине), 't': толщина стены листа px, 'f': во сколько раз увеличили лист, ...}
  graf_lista(M)             → граф листа: узлы (px исходного листа), рёбра-стены (скелет → срез отростков → Дуглас–Пекер → узлы Г/Т/X → мосты через проёмы)
  graf_vektora(plan)        → граф вектора: узлы (м), рёбра-цепочки стен (соосные стены без развилки — одно ребро), стена → её цепочка
  sopostavit(Gv, Gs)        → пары узлов (RRWM → IPFP → венгерский, pygmtools) и «похожесть» = доля стен вектора ПО СЧЁТУ, у которых оба узла получили пару
                              и на листе эти узлы соединены стеной (путь ≤ gr_put_rebra рёбер); положение и длина в похожесть НЕ входят (владелец TG 3503)
  najti_figuru(g, plan)     → всё вместе + положение (подобие по парам, RANSAC) — для кадра и журнала `opus/figura.json`

Чистые функции: лист и план не меняют, на диск не пишут. Числа и выключатель — `rules/figura_graf.json` (`vkl_graf` ВЫКЛ)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'figura_graf.json'
UNIT_M = {'cm': 0.01, 'm': 1.0, 'mm': 0.001}


def load_rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def vklyucheno(R: dict) -> bool:
    return R.get('vkl_graf') is True


def _cv2():
    import cv2
    return cv2


def _odd(x) -> int:
    x = int(round(x))
    return max(3, x if x % 2 else x + 1)


def _ell(cv2, d):
    d = _odd(d)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


# ───────────────────────── 1. маска стен листа ─────────────────────────

def _chernila(g, R, blk):
    """тёмные чернила по адаптивному порогу (как direktor_maska.py): тень и неровный свет фото не мешают. blk — окно, px рабочего размера."""
    cv2 = _cv2()
    return cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, _odd(blk), R['gr_porog_c'])


_KERN = {}


def _kern_pryam(cv2, dlina, tolsh, grad):
    """повёрнутый прямоугольник-ядро dlina × tolsh под углом grad."""
    key = (round(dlina, 1), round(tolsh, 1), round(grad, 1))
    if key not in _KERN:
        S = _odd(dlina * 1.1) + 2
        k = np.zeros((S, S), np.uint8)
        box = cv2.boxPoints(((S // 2, S // 2), (float(dlina), float(max(tolsh, 1.0))), float(grad)))
        cv2.fillPoly(k, [np.round(box).astype(np.int32)], 1)
        _KERN[key] = k
    return _KERN[key]


def _polosa(b, t, R):
    """стена = длинная полоса толщины ≈ t, нарисованная ЛЮБЫМ способом: сплошная заливка, две кромки с проёмом между ними, штриховка, точечный растр.
    Для каждого угла φ: закрытие линией поперёк φ длиной ≈ 1,25 t (две кромки/штриховка → сплошная полоса) → открытие прямоугольником вдоль φ длиной gr_dlina_t·t и шириной 0,45 t
    (тонкая линия, мебель и текст не проходят, длинная полоса — да). Объединение по углам, срез шире 1,7 t (чёрные плашки)."""
    cv2 = _cv2()
    out = np.zeros_like(b)
    n = int(R['gr_uglov'])
    for q in range(n):
        phi = 180.0 * q / n
        kz = _kern_pryam(cv2, R['gr_zakr_dolya'] * t, 3, phi + 90.0)
        c = cv2.morphologyEx(b, cv2.MORPH_CLOSE, kz)
        ko = _kern_pryam(cv2, R['gr_dlina_t'] * t, R['gr_otkr_dolya'] * t, phi)
        out = cv2.bitwise_or(out, cv2.morphologyEx(c, cv2.MORPH_OPEN, ko))
    big = cv2.morphologyEx(out, cv2.MORPH_OPEN, _ell(cv2, R['gr_tolsto_dolya'] * t))
    big = cv2.dilate(big, _ell(cv2, 0.7 * t))
    return cv2.bitwise_and(out, cv2.bitwise_not(big))


def _skelet(m):
    from skimage.morphology import skeletonize
    return skeletonize(m > 0)


def kandidaty_t(shape, R) -> list:
    """гипотезы толщины стены листа в px ИСХОДНОГО листа: геометрическая сетка от gr_t_min_px до gr_t_max_dolya большей стороны."""
    side = max(shape[:2])
    lo, hi = R['gr_t_min_px'], max(R['gr_t_min_px'] * 2, R['gr_t_max_dolya'] * side)
    return [float(x) for x in np.geomspace(lo, hi, int(R['gr_t_kandidaty']))]


def maska_lista(g, R=None, t0=None) -> dict:
    """g — серый лист uint8. t0 — гипотеза толщины стены в px исходного листа (None — средняя из сетки). Лист масштабируется так, что стена = gr_t_rab px (8):
    дальше все ядра одного размера, счёт быстрый. → {'m' маска (рабочий размер), 't' = gr_t_rab, 'f' = рабочий px на px исходного листа, 't0'}"""
    R = R or load_rules()
    cv2 = _cv2()
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
    if t0 is None:
        c = kandidaty_t(g.shape, R)
        t0 = c[len(c) // 2]
    tw = float(R['gr_t_rab'])
    f = tw / float(t0)
    pre = max(1.0, 3.0 / float(t0))                      # чернила считаем на листе не мельче «линия ≥ 3 px»: тонкая кромка не должна пропасть при уменьшении
    gp = cv2.resize(g, None, fx=pre, fy=pre, interpolation=cv2.INTER_CUBIC) if pre > 1.0 else g
    b = _chernila(gp, R, R['gr_okno_t'] * t0 * pre)
    k = f / pre
    if abs(k - 1.0) > 1e-6:
        b = cv2.resize(b, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        b = ((b > 38).astype(np.uint8)) * 255            # тонкая линия после уменьшения — серая; порог 15 % её сохраняет
    m = _polosa(b, tw, R)
    return {'m': m, 'b': b, 't': tw, 'f': float(f), 't0': float(t0)}


# ───────────────────────── 2. граф листа ─────────────────────────

class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def f(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def u(self, a, b):
        a, b = self.f(a), self.f(b)
        if a != b:
            self.p[b] = a


def _trace(sk):
    """скелет (bool) → (узлы [[x,y]…], рёбра [{'a','b','p'}…]); узел — кластер пикселей степени ≠ 2, ребро — цепочка пикселей между узлами."""
    cv2 = _cv2()
    H, W = sk.shape
    ys, xs = np.nonzero(sk)
    n = len(ys)
    if n == 0:
        return [], []
    idx = -np.ones((H, W), np.int32)
    idx[ys, xs] = np.arange(n)
    nb = [[] for _ in range(n)]
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            y2, x2 = ys + dy, xs + dx
            ok = (y2 >= 0) & (y2 < H) & (x2 >= 0) & (x2 < W)
            j = np.full(n, -1, np.int32)
            j[ok] = idx[y2[ok], x2[ok]]
            for a in np.nonzero(j >= 0)[0]:
                nb[a].append(int(j[a]))
    deg = np.array([len(v) for v in nb])
    # в «лесенке» скелета у пикселя бывает 3 соседа, два из них смежны между собой — это не развилка
    for a in np.nonzero(deg >= 3)[0]:
        ns = nb[a]
        real = []
        for j in ns:
            if not any(k != j and k in nb[j] for k in real):
                real.append(j)
        if len(real) == 2:
            deg[a] = 2
    nodepix = (deg != 2) & (deg > 0)
    nm = np.zeros((H, W), np.uint8)
    nm[ys[nodepix], xs[nodepix]] = 1
    nl, lab = cv2.connectedComponents(nm, connectivity=8)
    cid = -np.ones(n, np.int32)
    cid[nodepix] = lab[ys[nodepix], xs[nodepix]] - 1
    ncl = nl - 1
    cent = np.zeros((ncl, 2))
    cnt = np.zeros(ncl)
    for a in np.nonzero(nodepix)[0]:
        cent[cid[a]] += (xs[a], ys[a])
        cnt[cid[a]] += 1
    nodes = [list(cent[i] / max(cnt[i], 1)) for i in range(ncl)]
    vis = np.zeros(n, bool)
    edges = []

    def walk(start, first, ca):
        path = [(xs[first], ys[first])]
        vis[first] = True
        prev, cur = start, first
        while True:
            nxt = None
            for j in nb[cur]:
                if j == prev or (cid[j] < 0 and vis[j]):
                    continue
                nxt = j
                break
            if nxt is None:
                return path, ca
            if cid[nxt] >= 0:
                return path, int(cid[nxt])
            vis[nxt] = True
            path.append((xs[nxt], ys[nxt]))
            prev, cur = cur, nxt

    for a in np.nonzero(nodepix)[0]:
        for j in nb[a]:
            if cid[j] >= 0 or vis[j]:
                continue
            path, cb = walk(a, j, int(cid[a]))
            pts = [nodes[int(cid[a])]] + [list(map(float, p)) for p in path] + [nodes[cb]]
            edges.append({'a': int(cid[a]), 'b': cb, 'p': np.array(pts, float)})
    for a in np.nonzero((deg == 2) & (cid < 0) & ~vis)[0]:   # кольца без развилок
        if vis[a]:
            continue
        nodes.append([float(xs[a]), float(ys[a])])
        k = len(nodes) - 1
        vis[a] = True
        path, cb = walk(a, nb[a][0], k)
        pts = [nodes[k]] + [list(map(float, p)) for p in path] + [nodes[k]]
        edges.append({'a': k, 'b': k, 'p': np.array(pts, float)})
    return nodes, edges


def _dlina(p):
    return float(np.hypot(*np.diff(p, axis=0).T).sum()) if len(p) > 1 else 0.0


def _stepen(nodes, edges):
    d = [0] * len(nodes)
    for e in edges:
        d[e['a']] += 1
        d[e['b']] += 1
    return d


def _srezat_otrostki(nodes, edges, spur):
    """отросток — ребро от конца (степень 1) до развилки (степень ≥ 3) короче spur: срезаем, пока есть."""
    edges = list(edges)
    while True:
        d = _stepen(nodes, edges)
        kill = [i for i, e in enumerate(edges)
                if e['a'] != e['b'] and _dlina(e['p']) < spur and ((d[e['a']] == 1 and d[e['b']] >= 3) or (d[e['b']] == 1 and d[e['a']] >= 3))]
        if not kill:
            return edges
        kill = set(kill)
        edges = [e for i, e in enumerate(edges) if i not in kill]


def _slit_stepen2(nodes, edges):
    """узлы степени 2 (две разные цепочки) растворяем: ломаные склеиваем."""
    edges = list(edges)
    while True:
        inc = {}
        for i, e in enumerate(edges):
            inc.setdefault(e['a'], []).append(i)
            if e['b'] != e['a']:
                inc.setdefault(e['b'], []).append(i)
        hit = None
        for v, lst in inc.items():
            if len(lst) == 2 and edges[lst[0]]['a'] != edges[lst[0]]['b'] and edges[lst[1]]['a'] != edges[lst[1]]['b']:
                hit = (v, lst)
                break
        if hit is None:
            return edges
        v, (i, j) = hit
        e1, e2 = edges[i], edges[j]
        p1, a1 = (e1['p'], e1['a']) if e1['b'] == v else (e1['p'][::-1], e1['b'])
        p2, b2 = (e2['p'], e2['b']) if e2['a'] == v else (e2['p'][::-1], e2['a'])
        new = {'a': a1, 'b': b2, 'p': np.vstack([p1, p2[1:]])}
        edges = [e for k, e in enumerate(edges) if k not in (i, j)] + [new]


def _dp(p, eps):
    """Дуглас–Пекер: индексы оставленных вершин."""
    n = len(p)
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    st = [(0, n - 1)]
    while st:
        i, j = st.pop()
        if j <= i + 1:
            continue
        a, b = p[i], p[j]
        ab = b - a
        L = np.hypot(*ab)
        seg = p[i + 1:j] - a
        if L < 1e-9:
            dist = np.hypot(*seg.T)
        else:
            dist = np.abs(ab[0] * seg[:, 1] - ab[1] * seg[:, 0]) / L
        k = int(np.argmax(dist))
        if dist[k] > eps:
            m = i + 1 + k
            keep[m] = True
            st.append((i, m))
            st.append((m, j))
    return np.nonzero(keep)[0]


def _ugol_povorota(p0, p1, p2):
    u, v = p1 - p0, p2 - p1
    nu, nv = np.hypot(*u), np.hypot(*v)
    if nu < 1e-9 or nv < 1e-9:
        return 0.0
    c = np.clip(float(u @ v) / (nu * nv), -1, 1)
    return math.degrees(math.acos(c))


def _uprostit(nodes, edges, eps, izlom):
    """каждое ребро — Дуглас–Пекер; вершины с поворотом > izlom становятся узлами (излом стены), остальные остаются изгибом ломаной."""
    nodes = [list(v) for v in nodes]
    out = []
    for e in edges:
        p = e['p']
        if len(p) < 3:
            out.append(e)
            continue
        ik = _dp(p, eps)
        q = p[ik]
        cuts = [0]
        for s in range(1, len(q) - 1):
            if _ugol_povorota(q[s - 1], q[s], q[s + 1]) > izlom:
                cuts.append(s)
        cuts.append(len(q) - 1)
        prev = e['a']
        for c0, c1 in zip(cuts[:-1], cuts[1:]):
            if c1 == len(q) - 1:
                nxt = e['b']
            else:
                nodes.append([float(q[c1][0]), float(q[c1][1])])
                nxt = len(nodes) - 1
            pts = q[c0:c1 + 1].copy()
            pts[0] = nodes[prev]
            pts[-1] = nodes[nxt]
            out.append({'a': prev, 'b': nxt, 'p': pts})
            prev = nxt
    return nodes, out


def _slit_blizkie(nodes, edges, dist):
    n = len(nodes)
    if n == 0:
        return nodes, edges
    from scipy.spatial import cKDTree
    P = np.array(nodes)
    uf = _UF(n)
    for a, b in cKDTree(P).query_pairs(dist):
        uf.u(a, b)
    grp = {}
    for i in range(n):
        grp.setdefault(uf.f(i), []).append(i)
    new_id, new_nodes = {}, []
    for r, mem in grp.items():
        c = P[mem].mean(0)
        for i in mem:
            new_id[i] = len(new_nodes)
        new_nodes.append([float(c[0]), float(c[1])])
    seen, out = set(), []
    for e in edges:
        a, b = new_id[e['a']], new_id[e['b']]
        if a == b:
            continue
        key = (min(a, b), max(a, b))
        p = e['p'].copy()
        p[0], p[-1] = new_nodes[a], new_nodes[b]
        if key in seen:
            continue
        seen.add(key)
        out.append({'a': a, 'b': b, 'p': p})
    return new_nodes, out


def _napravlenie_u_konca(p, t, konec):
    """единичный вектор ИЗ ребра НАРУЖУ в конце (0 — начало, -1 — конец ломаной); берём точку на расстоянии ≈ 2t вдоль ломаной."""
    q = p if konec == -1 else p[::-1]
    tip = q[-1]
    acc = 0.0
    for k in range(len(q) - 2, -1, -1):
        acc += float(np.hypot(*(q[k + 1] - q[k])))
        if acc >= 2 * t or k == 0:
            v = tip - q[k]
            n = np.hypot(*v)
            return v / n if n > 1e-9 else np.array([1.0, 0.0])
    return np.array([1.0, 0.0])


def _mosty(nodes, edges, t, R):
    """мост через проём: концы (степень 1) в разные стороны друг на друга ближе gr_most_t·t и почти на одной линии — соединяем (в векторе стена через дверь непрерывна)."""
    gap = R['gr_most_t'] * t
    amax = math.radians(R['gr_most_ugol_grad'])
    d = _stepen(nodes, edges)
    ends = [i for i, k in enumerate(d) if k == 1]
    info = {}
    for i, e in enumerate(edges):
        for conc, v in ((0, e['a']), (-1, e['b'])):
            if d[v] == 1:
                info[v] = _napravlenie_u_konca(e['p'], t, conc)
    cand = []
    for ai in range(len(ends)):
        for bi in range(ai + 1, len(ends)):
            a, b = ends[ai], ends[bi]
            va = np.array(nodes[b]) - np.array(nodes[a])
            L = float(np.hypot(*va))
            if L < 1e-9 or L > gap or a not in info or b not in info:
                continue
            u = va / L
            ca = math.acos(np.clip(float(info[a] @ u), -1, 1))
            cb = math.acos(np.clip(float(info[b] @ -u), -1, 1))
            if ca <= amax and cb <= amax:
                cand.append((L + 0.5 * t * (ca + cb), a, b))
    used, out = set(), list(edges)
    for _, a, b in sorted(cand):
        if a in used or b in used:
            continue
        used.add(a)
        used.add(b)
        out.append({'a': a, 'b': b, 'p': np.array([nodes[a], nodes[b]], float), 'most': True})
    return out


def _sobrat(nodes, edges, minL):
    """пустые узлы — прочь, компоненты короче minL — прочь, индексы сжать."""
    n = len(nodes)
    uf = _UF(n)
    for e in edges:
        uf.u(e['a'], e['b'])
    L = {}
    for e in edges:
        L[uf.f(e['a'])] = L.get(uf.f(e['a']), 0.0) + _dlina(e['p'])
    keep_e = [e for e in edges if L[uf.f(e['a'])] >= minL]
    used = sorted({e['a'] for e in keep_e} | {e['b'] for e in keep_e})
    remap = {v: i for i, v in enumerate(used)}
    nn = [nodes[v] for v in used]
    ee = [dict(e, a=remap[e['a']], b=remap[e['b']]) for e in keep_e]
    return nn, ee


def graf_lista(M: dict, R=None) -> dict:
    """M — результат maska_lista. → {'uzly': ndarray [n,2] (px ИСХОДНОГО листа), 'rebra': [(a, b, длина px, толщина px, мост)], 'poly': [ломаные px], 't': t px исходного листа}."""
    R = R or load_rules()
    cv2 = _cv2()
    t, f = M['t'], M['f']
    sk = _skelet(M['m'])
    nodes, edges = _trace(sk)
    spur = R['gr_otrostok_t'] * t
    edges = _srezat_otrostki(nodes, edges, spur)
    edges = _slit_stepen2(nodes, edges)
    nodes, edges = _uprostit(nodes, edges, R['gr_dp_eps_t'] * t, R['gr_izlom_grad'])
    nodes, edges = _sobrat(nodes, edges, 0.0)
    nodes, edges = _slit_blizkie(nodes, edges, R['gr_slit_t'] * t)
    edges = _mosty(nodes, edges, t, R)
    nodes, edges = _sobrat(nodes, edges, R['gr_dlinnyj_t'] * t)
    dt = cv2.distanceTransform((M['m'] > 0).astype(np.uint8), cv2.DIST_L2, 3)
    H, W = dt.shape
    rebra, poly = [], []
    for e in edges:
        p = e['p']
        if e.get('most'):
            th = 0.0
        else:
            seg = np.vstack([np.linspace(p[k], p[k + 1], 6)[:-1] for k in range(len(p) - 1)]) if len(p) > 1 else p
            xi = np.clip(np.round(seg[:, 0]).astype(int), 0, W - 1)
            yi = np.clip(np.round(seg[:, 1]).astype(int), 0, H - 1)
            th = float(2 * np.median(dt[yi, xi]))
        rebra.append((e['a'], e['b'], _dlina(p) / f, th / f, bool(e.get('most'))))
        poly.append(p / f)
    return {'uzly': (np.array(nodes) / f) if nodes else np.zeros((0, 2)), 'rebra': rebra, 'poly': poly, 't': t / f}


# ───────────────────────── 2б. стены листа как пары параллельных линий (LSD) ─────────────────────────

def otrezki_lista(g, R=None) -> dict:
    """все длинные прямые отрезки листа (LSD) → {'L': [n,4] x1,y1,x2,y2 в px ИСХОДНОГО листа, 'f': во сколько раз увеличили для детектора}. Лист мельче gr_lsd_storona увеличиваем (стена 3 px → 9 px)."""
    R = R or load_rules()
    cv2 = _cv2()
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
    side = float(max(g.shape))
    f = max(1.0, R['gr_lsd_storona'] / side)
    gw = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC) if f > 1.0 else g
    lsd = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
    L = lsd.detect(gw)[0]
    L = np.zeros((0, 4)) if L is None else np.asarray(L, float).reshape(-1, 4) / f
    return {'L': L, 'f': f, 'shape': g.shape}


def pary_parallelnyh(S: dict, R=None) -> list:
    """пары параллельных отрезков на расстоянии d ∈ [gr_d_min_px, gr_d_max_dolya·сторона] с перекрытием вдоль ≥ gr_perekr_min_dolya короткого: кромки одной стены.
    → список {'i','j','d','ov','a','b'}: a, b — концы осевой линии (px листа), d — расстояние между кромками (толщина стены на листе)."""
    R = R or load_rules()
    L = S['L']
    side = float(max(S['shape'][:2]))
    Lmin = R['gr_otrezok_min_dolya'] * side
    dmin, dmax = R['gr_d_min_px'], R['gr_d_max_dolya'] * side
    ln = np.hypot(L[:, 2] - L[:, 0], L[:, 3] - L[:, 1])
    keep = np.nonzero(ln >= Lmin)[0]
    if len(keep) > R['gr_max_otrezkov']:
        keep = keep[np.argsort(-ln[keep])[:int(R['gr_max_otrezkov'])]]
    L, ln = L[keep], ln[keep]
    n = len(L)
    P, Q = L[:, :2], L[:, 2:]
    u = (Q - P) / np.maximum(ln, 1e-9)[:, None]
    ang = np.arctan2(u[:, 1], u[:, 0]) % np.pi
    amax = math.radians(R['gr_para_ugol_grad'])
    out = []
    for i in range(n):
        j = np.arange(i + 1, n)
        if len(j) == 0:
            break
        da = np.abs(ang[j] - ang[i])
        da = np.minimum(da, np.pi - da)
        j = j[da <= amax]
        if len(j) == 0:
            continue
        nrm = np.array([-u[i, 1], u[i, 0]])
        pj, qj = P[j] - P[i], Q[j] - P[i]
        sd = 0.5 * ((pj + qj) @ nrm)
        d = np.abs(sd)
        s1, s2 = pj @ u[i], qj @ u[i]
        lo, hi = np.minimum(s1, s2), np.maximum(s1, s2)
        a0, a1 = np.maximum(0.0, lo), np.minimum(ln[i], hi)
        ov = a1 - a0
        ok = (d >= dmin) & (d <= dmax) & (ov >= np.maximum(Lmin, R['gr_perekr_min_dolya'] * np.minimum(ln[i], ln[j])))
        for q in np.nonzero(ok)[0]:
            c0 = P[i] + u[i] * a0[q] + nrm * sd[q] / 2
            c1 = P[i] + u[i] * a1[q] + nrm * sd[q] / 2
            out.append({'i': int(keep[i]), 'j': int(keep[j[q]]), 'd': float(d[q]), 'ov': float(ov[q]), 'a': c0, 'b': c1})
    return out


def kandidaty_t_pary(pary: list, R=None) -> list:
    """гипотезы толщины стены листа (px исходного листа) — пики гистограммы расстояний между парами кромок, вес — длина перекрытия (стены длинные, мебель короткая)."""
    R = R or load_rules()
    if not pary:
        return []
    d = np.array([p['d'] for p in pary])
    w = np.array([p['ov'] for p in pary])
    step = 0.12
    lo, hi = math.log(d.min()) - step, math.log(d.max()) + 2 * step
    bins = np.arange(lo, hi, step)
    h, _ = np.histogram(np.log(d), bins, weights=w)
    h = np.convolve(h, [0.25, 0.5, 0.25], mode='same')
    pk = [i for i in range(len(h)) if h[i] > 0 and (i == 0 or h[i] >= h[i - 1]) and (i == len(h) - 1 or h[i] > h[i + 1])]
    pk = sorted(pk, key=lambda i: -h[i])
    out = []
    for i in pk:
        if h[i] < R['gr_pik_min_dolya'] * h.max():
            continue
        tc = math.exp(bins[i] + step / 2)
        if all(abs(math.log(tc / x)) >= R['gr_pik_razvod'] for x in out):
            out.append(tc)
        if len(out) >= int(R['gr_t_kandidaty']):
            break
    return out


def steny_po_t(pary: list, t: float, R=None) -> list:
    """для гипотезы толщины t: пары с d ∈ [gr_t_nizh·t, gr_t_verh·t] → осевые линии; соосные (угол ≤ gr_sliv_ugol_grad, поперёк ≤ 0,4 t, зазор вдоль ≤ gr_most_t·t) склеены в одну стену.
    → [{'a','b','d','n'}]: оси стен в px листа."""
    R = R or load_rules()
    W = [p for p in pary if R['gr_t_nizh'] * t <= p['d'] <= R['gr_t_verh'] * t]
    if not W:
        return []
    # одинаковые кромки с разных пар (три параллельные линии) дают дубли — склеиваем и их тоже
    A = np.array([w['a'] for w in W])
    B = np.array([w['b'] for w in W])
    D = np.array([w['d'] for w in W])
    v = B - A
    ln = np.hypot(v[:, 0], v[:, 1])
    u = v / np.maximum(ln, 1e-9)[:, None]
    ang = np.arctan2(u[:, 1], u[:, 0]) % np.pi
    n = len(W)
    uf = _UF(n)
    am = math.radians(R['gr_sliv_ugol_grad'])
    gap = R['gr_most_t'] * t
    for i in range(n):
        for j in range(i + 1, n):
            da = abs(ang[i] - ang[j])
            da = min(da, np.pi - da)
            if da > am:
                continue
            nrm = np.array([-u[i, 1], u[i, 0]])
            off = abs(float(((A[j] + B[j]) / 2 - A[i]) @ nrm))
            if off > 0.4 * t:
                continue
            s = np.array([(A[j] - A[i]) @ u[i], (B[j] - A[i]) @ u[i]])
            lo, hi = s.min(), s.max()
            if lo - ln[i] > gap or -hi > gap:
                continue
            uf.u(i, j)
    grp = {}
    for i in range(n):
        grp.setdefault(uf.f(i), []).append(i)
    out = []
    for mem in grp.values():
        w = ln[mem]
        th = float(np.average(np.where(ang[mem] > np.pi / 2, ang[mem] - np.pi, ang[mem]), weights=w))
        d_ = np.array([math.cos(th), math.sin(th)])
        nr = np.array([-d_[1], d_[0]])
        pts = np.vstack([A[mem], B[mem]])
        off = float(np.average(pts @ nr, weights=np.concatenate([w, w])))
        sp = pts @ d_
        s0, s1 = float(sp.min()), float(sp.max())
        a, b = d_ * s0 + nr * off, d_ * s1 + nr * off
        out.append({'a': a, 'b': b, 'd': float(np.average(D[mem], weights=w)), 'n': len(mem)})
    return out


def graf_iz_sten(W: list, t: float, R=None) -> dict:
    """оси стен → граф: конец оси, подходящий к другой стене ближе gr_prod_t·t, прилипает к её линии (Г/Т), пересечения — узлы X; узлы ближе 0,6 t — один; рёбра — куски стен между узлами.
    → как graf_lista: {'uzly','rebra','poly','t', 'steny': оси}."""
    R = R or load_rules()
    if not W:
        return {'uzly': np.zeros((0, 2)), 'rebra': [], 'poly': [], 't': t, 'steny': []}
    n = len(W)
    A = np.array([w['a'] for w in W], float)
    B = np.array([w['b'] for w in W], float)
    u = (B - A) / np.maximum(np.hypot(*(B - A).T), 1e-9)[:, None]
    ln = np.hypot(*(B - A).T)
    prod = R['gr_prod_t'] * t
    amin = math.radians(R['gr_para_ugol_grad'] * 2)
    marks = [[] for _ in range(n)]          # (s вдоль стены, точка) — узлы на теле каждой стены
    A2, B2 = A.copy(), B.copy()
    for i in range(n):
        for e in (0, 1):
            E = A[i] if e == 0 else B[i]
            best = None
            for j in range(n):
                if j == i:
                    continue
                den = u[i, 0] * u[j, 1] - u[i, 1] * u[j, 0]
                if abs(den) < math.sin(amin):
                    continue
                r = A[j] - E
                si = (r[0] * u[j, 1] - r[1] * u[j, 0]) / den        # E + u_i·si — на линии j
                sj = (r[0] * u[i, 1] - r[1] * u[i, 0]) / den        # вдоль j от A[j]
                X = E + u[i] * si                                 # si > 0 — вдоль оси, < 0 — против; за конец вперёд — удлинение, назад — подрезка
                if abs(si) <= prod and -prod <= sj <= ln[j] + prod:
                    if best is None or abs(si) < best[0]:
                        best = (abs(si), j, X, sj)
            if best is not None:
                _, j, X, sj = best
                if e == 0:
                    A2[i] = X
                else:
                    B2[i] = X
                marks[j].append((float(np.clip(sj, 0, ln[j])), X))
    # пересечения «крестом» — оба отрезка пересечены внутри
    for i in range(n):
        for j in range(i + 1, n):
            den = u[i, 0] * u[j, 1] - u[i, 1] * u[j, 0]
            if abs(den) < math.sin(amin):
                continue
            r = A[j] - A[i]
            si = (r[0] * u[j, 1] - r[1] * u[j, 0]) / den
            sj = (r[0] * u[i, 1] - r[1] * u[i, 0]) / den
            if prod < si < ln[i] - prod and prod < sj < ln[j] - prod:
                X = A[i] + u[i] * si
                marks[i].append((float(si), X))
                marks[j].append((float(sj), X))
    # узлы: концы (после прилипания) + метки; близкие — в один
    pts, owner = [], []
    for i in range(n):
        pts.append(A2[i]); owner.append((i, 0.0))
        pts.append(B2[i]); owner.append((i, float(ln[i])))
        for s, X in marks[i]:
            pts.append(X); owner.append((i, s))
    P = np.array(pts)
    from scipy.spatial import cKDTree
    uf = _UF(len(P))
    for a, b in cKDTree(P).query_pairs(R['gr_uzel_slit_t'] * t):
        uf.u(a, b)
    grp = {}
    for k in range(len(P)):
        grp.setdefault(uf.f(k), []).append(k)
    nid, uz = {}, []
    for mem in grp.values():
        c = P[mem].mean(0)
        for k in mem:
            nid[k] = len(uz)
        uz.append(c)
    per = [[] for _ in range(n)]
    for k, (i, s) in enumerate(owner):
        per[i].append((s, nid[k]))
    edges, seen = [], set()
    for i in range(n):
        lst = sorted(per[i])
        chain = []
        for s, v in lst:
            if not chain or chain[-1] != v:
                chain.append(v)
        for a, b in zip(chain[:-1], chain[1:]):
            key = (min(a, b), max(a, b))
            if a == b or key in seen:
                continue
            Lab = float(np.hypot(*(np.array(uz[a]) - np.array(uz[b]))))
            if Lab < 0.8 * t:
                continue
            seen.add(key)
            edges.append({'a': a, 'b': b, 'p': np.array([uz[a], uz[b]], float), 'd': W[i]['d']})
    nodes, edges2 = _sobrat([list(x) for x in uz], edges, R['gr_dlinnyj_t'] * t)
    rebra = [(e['a'], e['b'], _dlina(e['p']), e['d'], False) for e in edges2]
    return {'uzly': np.array(nodes) if nodes else np.zeros((0, 2)), 'rebra': rebra, 'poly': [e['p'] for e in edges2], 't': t, 'steny': W}


def graf_lista_lsd(S, pary, t, R=None, t_med_m=None) -> dict:
    """t_med_m — медиана толщин стен вектора, м: даёт масштаб листа t/t_med_m (px/м), и мост через проём считается в метрах (gr_most_m), а не в долях t."""
    R = R or load_rules()
    if t_med_m:
        R = dict(R, gr_most_t=R['gr_most_m'] / t_med_m)
    return graf_iz_sten(steny_po_t(pary, t, R), t, R)


# ───────────────────────── 3. граф вектора ─────────────────────────

def graf_vektora(plan: dict, R=None, uroven: int = 0) -> dict:
    """стены вектора (м) → граф: узлы — концы стен (ближе gr_uzel_slit_m — один), конец стены на теле другой стены делит её (Т); соосные стены без развилки между ними — одно ребро.
    → {'uzly': [n,2] м, 'rebra': [(a, b, длина м, [id стен])], 'stena': {id: индекс ребра}, 'steny': [(id, a, b)]}"""
    R = R or load_rules()
    k = UNIT_M.get(plan.get('units', 'm'), 1.0)
    lv = (plan.get('levels') or [{}])[uroven]
    W = [(str(w.get('id')), np.array(w['from'], float) * k, np.array(w['to'], float) * k) for w in lv.get('walls') or []
         if w.get('from') is not None and w.get('to') is not None]
    tol = float(R['gr_uzel_slit_m'])
    pts = [p for _, a, b in W for p in (a, b)]
    uf = _UF(len(pts))
    from scipy.spatial import cKDTree
    for i, j in cKDTree(np.array(pts)).query_pairs(tol):
        uf.u(i, j)
    grp = {}
    for i in range(len(pts)):
        grp.setdefault(uf.f(i), []).append(i)
    nid = {}
    uz = []
    for r, mem in grp.items():
        c = np.array(pts)[mem].mean(0)
        for i in mem:
            nid[i] = len(uz)
        uz.append(c)
    seg = [(W[i][0], nid[2 * i], nid[2 * i + 1]) for i in range(len(W))]   # (id, a, b)
    seg = [(W[i][0], nid[2 * i], nid[2 * i + 1]) for i in range(len(W)) if nid[2 * i] != nid[2 * i + 1]]
    # Т: узел на теле стены (не у её концов) делит стену
    changed = True
    while changed:
        changed = False
        for si, (wid, a, b) in enumerate(seg):
            A, B = uz[a], uz[b]
            L = float(np.hypot(*(B - A)))
            if L < 1e-9:
                continue
            u = (B - A) / L
            for v in range(len(uz)):
                if v in (a, b):
                    continue
                s = float((uz[v] - A) @ u)
                if tol < s < L - tol and abs(float(u[0] * (uz[v] - A)[1] - u[1] * (uz[v] - A)[0])) <= tol:
                    seg[si] = (wid, a, v)
                    seg.append((wid, v, b))
                    changed = True
                    break
            if changed:
                break
    # цепочки: узел степени 2 с почти прямым стыком растворяем
    ch = [{'a': a, 'b': b, 'ids': [wid], 'L': float(np.hypot(*(uz[b] - uz[a]))), 'pts': [uz[a], uz[b]]} for wid, a, b in seg]
    izl = R['gr_izlom_grad']
    while True:
        inc = {}
        for i, c in enumerate(ch):
            inc.setdefault(c['a'], []).append(i)
            inc.setdefault(c['b'], []).append(i)
        hit = None
        for v, lst in inc.items():
            if len(lst) != 2 or lst[0] == lst[1]:
                continue
            c1, c2 = ch[lst[0]], ch[lst[1]]
            if c1['a'] == c1['b'] or c2['a'] == c2['b']:
                continue
            p1 = c1['pts'] if c1['b'] == v else c1['pts'][::-1]
            p2 = c2['pts'] if c2['a'] == v else c2['pts'][::-1]
            if _ugol_povorota(np.array(p1[-2]), np.array(p1[-1]), np.array(p2[1])) <= izl:
                hit = (v, lst, p1, p2, c1, c2)
                break
        if hit is None:
            break
        v, (i, j), p1, p2, c1, c2 = hit
        a0 = c1['a'] if c1['b'] == v else c1['b']
        b0 = c2['b'] if c2['a'] == v else c2['a']
        new = {'a': a0, 'b': b0, 'ids': (c1['ids'] if c1['b'] == v else c1['ids'][::-1]) + (c2['ids'] if c2['a'] == v else c2['ids'][::-1]),
               'L': c1['L'] + c2['L'], 'pts': list(p1) + list(p2[1:])}
        ch = [c for q, c in enumerate(ch) if q not in (i, j)] + [new]
    used = sorted({c['a'] for c in ch} | {c['b'] for c in ch})
    rm = {v: i for i, v in enumerate(used)}
    rebra = [(rm[c['a']], rm[c['b']], c['L'], c['ids']) for c in ch]
    stena = {}
    for ri, r in enumerate(rebra):
        for wid in r[3]:
            stena[wid] = ri
    steny = [(wid, a, b) for wid, a, b in seg]
    tw = {str(w.get('id')): float(w.get('thickness') or 0.0) * k for w in lv.get('walls') or []}
    tolsh = [float(np.mean([tw.get(i, 0.0) for i in r[3]])) for r in rebra]       # толщина цепочки, м
    tpos = [x for x in tw.values() if x > 0]
    return {'uzly': np.array([uz[v] for v in used]), 'rebra': rebra, 'stena': stena, 'steny': [(wid, rm.get(a), rm.get(b)) for wid, a, b in steny],
            'n_sten': len({s[0] for s in seg}), 'tolsh': tolsh, 't_med_m': float(np.median(tpos)) if tpos else 0.0}


# ───────────────────────── 4. сопоставление ─────────────────────────

def _napr_uzla(G, kind):
    """для каждого узла — углы (рад) исходящих рёбер. kind 'v' — вектор (ломаная pts?), 's' — лист (poly)."""
    n = len(G['uzly'])
    out = [[] for _ in range(n)]
    if kind == 's':
        t = G['t']
        for (a, b, L, th, most), p in zip(G['rebra'], G['poly']):
            out[a].append(_ugol_ot(p, 0, 2 * t))
            out[b].append(_ugol_ot(p[::-1], 0, 2 * t))
    else:
        for (a, b, L, ids) in G['rebra']:
            out[a].append(float(math.atan2(*(G['uzly'][b] - G['uzly'][a])[::-1])))
            out[b].append(float(math.atan2(*(G['uzly'][a] - G['uzly'][b])[::-1])))
    return out


def _ugol_ot(p, k0, dist):
    acc = 0.0
    q = p
    tip = q[0]
    for k in range(1, len(q)):
        acc += float(np.hypot(*(q[k] - q[k - 1])))
        if acc >= dist or k == len(q) - 1:
            v = q[k] - tip
            return float(math.atan2(v[1], v[0]))
    return 0.0


def _razn(a, b):
    d = (a - b + math.pi) % (2 * math.pi) - math.pi
    return abs(d)


def _srodstvo_uzla(av, as_, sig):
    """вид узла + углы между его рёбрами (не зависят от поворота листа и от зеркала). av — углы узла вектора, as_ — углы узла листа."""
    dv, ds = len(av), len(as_)
    if dv == 0 or ds == 0:
        return 0.0
    best = 1e9
    for m in (1.0, -1.0):
        for i in range(dv):
            for j in range(ds):
                th = as_[j] - m * av[i]
                used = set()
                cost = 0.0
                for q in range(dv):
                    tv = m * av[q] + th
                    bd, bj = None, None
                    for s in range(ds):
                        if s in used:
                            continue
                        dd = _razn(tv, as_[s])
                        if bd is None or dd < bd:
                            bd, bj = dd, s
                    if bj is None:
                        cost += 4.0
                    else:
                        used.add(bj)
                        cost += (bd / sig) ** 2
                best = min(best, cost / dv)
    val = math.exp(-0.5 * best)
    if ds > dv:
        val *= 0.75 ** (ds - dv)       # лишняя ветка на листе (мебель, соседняя стена) — мягкий штраф
    elif ds < dv:
        val *= 0.4 ** (dv - ds)        # на листе нет ветки вектора (стёрта, закрыта) — штраф сильнее
    return val


def _matr_uzlov(Gv, Gs, R):
    sig = math.radians(R['gr_sigma_ugol_grad'])
    av, as_ = _napr_uzla(Gv, 'v'), _napr_uzla(Gs, 's')
    S = np.zeros((len(av), len(as_)))
    for i, a in enumerate(av):
        for j, b in enumerate(as_):
            S[i, j] = _srodstvo_uzla(a, b, sig)
    return S


def _fi_reber(G, kind):
    """направление хорды каждого ребра, рад, по модулю π."""
    U = G['uzly']
    out = []
    for r in G['rebra']:
        v = U[r[1]] - U[r[0]]
        out.append(math.atan2(v[1], v[0]) % math.pi)
    return np.array(out)


def gipotezy_povorota(Gv, Gs, R) -> list:
    """поворот листа относительно вектора и зеркало — по перекрёстной корреляции гистограмм направлений стен (с весом по длине): топ gr_povorotov пиков (θ рад, μ=±1);
    угол ребра листа ≈ μ·угол ребра вектора + θ (по модулю π) — второй порядок сродства, без него граф «по виду узлов» путает похожие Г и Т."""
    def hist(G):
        h = np.zeros(180)
        for r, f in zip(G['rebra'], _fi_reber(G, '')):
            h[int(math.degrees(f)) % 180] += r[2]
        k = np.exp(-0.5 * (np.minimum(np.arange(180), 180 - np.arange(180)) / R['gr_sigma_ugol_grad']) ** 2)
        return np.real(np.fft.ifft(np.fft.fft(h) * np.fft.fft(k)))
    hv, hs = hist(Gv), hist(Gs)
    cand = []
    for mu in (1, -1):
        hvm = hv if mu == 1 else hv[(-np.arange(180)) % 180]
        corr = np.real(np.fft.ifft(np.conj(np.fft.fft(hvm)) * np.fft.fft(hs)))      # corr[th] = Σ hvm[φ]·hs[φ+th]
        for th in range(180):
            cand.append((float(corr[th]), th, mu))
    cand.sort(reverse=True)
    out = []
    for sc, th, mu in cand:
        if all(not (m == mu and min(abs(th - t), 180 - abs(th - t)) < 12) for t, m in out):
            out.append((th, mu))
        if len(out) >= int(R['gr_povorotov']):
            break
    return [(math.radians(th), mu) for th, mu in out]


def _sobrat_K(Gv, Gs, S, masht, R, rot=None):
    """матрица сродства: диагональ — вид узла, вне диагонали — рёбра: относительная длина (масштаб листа к вектору masht px/м) и, при гипотезе поворота rot=(θ, μ), направление."""
    n1, n2 = len(Gv['uzly']), len(Gs['uzly'])
    K = np.zeros((n1 * n2, n1 * n2), np.float32)
    K[np.arange(n1 * n2), np.arange(n1 * n2)] = (R['gr_uzel_vklad'] * S).reshape(-1)
    E1 = np.array([(a, b, L) for a, b, L, _ in Gv['rebra']], float).reshape(-1, 3)
    E2 = np.array([(a, b, L) for a, b, L, th, m in Gs['rebra']], float).reshape(-1, 3)
    if len(E1) == 0 or len(E2) == 0:
        return K
    sg = R['gr_sigma_dlina']
    fi1, fi2 = _fi_reber(Gv, 'v'), _fi_reber(Gs, 's')
    # толщина (владелец TG 3528): относительная толщина ребра листа к медиане листа против такой же у цепочки вектора — мягкий плюс, тонкая мебель и двери падают
    tv = np.array(Gv.get('tolsh') or [0.0] * len(E1), float)
    ts = np.array([r[3] for r in Gs['rebra']], float)
    kt = np.ones((len(E1), len(E2)))
    if tv.size and (tv > 0).any() and (ts > 0).any():
        rv = np.where(tv > 0, tv / np.median(tv[tv > 0]), 1.0)
        rs_ = np.where(ts > 0, ts / np.median(ts[ts > 0]), 1.0)
        kt = np.exp(-0.5 * (np.log(rs_[None, :] / rv[:, None]) / R['gr_sigma_tolsh']) ** 2)
    for d1 in (0, 1):
        a1, b1 = (E1[:, 0], E1[:, 1]) if d1 == 0 else (E1[:, 1], E1[:, 0])
        for d2 in (0, 1):
            a2, b2 = (E2[:, 0], E2[:, 1]) if d2 == 0 else (E2[:, 1], E2[:, 0])
            r = np.log((E2[None, :, 2] / masht) / np.maximum(E1[:, None, 2], 1e-6))
            val = R['gr_rebro_vklad'] * np.exp(-0.5 * (r / sg) ** 2) * kt
            if rot is not None:
                dang = (fi2[None, :] - (rot[1] * fi1[:, None] + rot[0]) + math.pi / 2) % math.pi - math.pi / 2
                val = val * np.exp(-0.5 * (dang / math.radians(R['gr_sigma_ugol_grad'])) ** 2)
            rows = (a1.astype(int)[:, None] * n2 + a2.astype(int)[None, :])
            cols = (b1.astype(int)[:, None] * n2 + b2.astype(int)[None, :])
            K[rows.ravel(), cols.ravel()] = val.ravel()
            K[cols.ravel(), rows.ravel()] = val.ravel()
    return K


def registraciya(Gv, Uk, rot, masht, R):
    """грубое наложение ВСЕЙ фигуры вектора на узлы листа при гипотезе поворота rot=(θ, μ) и масштабе masht: голосование по сдвигу (все пары узлов), затем взаимно ближайшие в допуске.
    → X0 (n1×n2) для начального приближения IPFP (не ответ: пары уточняет второй порядок K) и число узлов вектора с парой."""
    th, mu = rot
    P = Gv['uzly'].astype(float) * np.array([1.0, mu])
    c, s_ = math.cos(th), math.sin(th)
    P = masht * (P @ np.array([[c, s_], [-s_, c]]))                  # Rot(θ): x' = c·x − s·y, y' = s·x + c·y
    tol = R['gr_reg_dopusk_m'] * masht
    votes = (Uk[None, :, :] - P[:, None, :]).reshape(-1, 2)
    cell = tol
    keys = np.floor(votes / cell).astype(int)
    from collections import Counter
    cnt = Counter(map(tuple, keys))
    (kx, ky), _ = cnt.most_common(1)[0]
    cand = votes[(np.abs(keys[:, 0] - kx) <= 1) & (np.abs(keys[:, 1] - ky) <= 1)]
    t = np.median(cand, 0)
    D = np.hypot(*(P[:, None, :] + t - Uk[None, :, :]).transpose(2, 0, 1))
    n1, n2 = D.shape
    Pm = Gv['uzly'].astype(float)
    for it in range(4):                                  # уточнение: пары → подобие по МНК → пары заново (ICP по узлам), поворот/масштаб/сдвиг всей фигуры
        j_of = D.argmin(1)
        i_of = D.argmin(0)
        prs = [(i, int(j_of[i])) for i in range(n1) if D[i, j_of[i]] <= tol and i_of[j_of[i]] == i]
        if it == 3 or len(prs) < 3:
            break
        s2, R2, t2 = podobie_po_param(Pm[[i for i, _ in prs]], Uk[[j for _, j in prs]])
        Pt = s2 * (Pm @ R2.T) + t2
        D = np.hypot(*(Pt[:, None, :] - Uk[None, :, :]).transpose(2, 0, 1))
    X0 = np.zeros((n1, n2))
    for i, j in prs:
        X0[i, j] = 1.0
    return X0, len(prs)


def _resh(K, n1, n2, x0=None):
    """RRWM → IPFP → венгерский (pygmtools, numpy); x0 — начальное приближение (геометрия), вместо него RRWM."""
    import pygmtools as pygm
    pygm.set_backend('numpy')
    K = K.astype(np.float64)
    X = np.asarray(pygm.rrwm(K, n1, n2)).reshape(n1, n2) if x0 is None else x0 / max(1.0, x0.sum()) + 1e-3
    X1 = np.asarray(pygm.ipfp(K, n1, n2, x0=X.reshape(1, n1, n2))).reshape(n1, n2)
    X2 = np.asarray(pygm.hungarian(X1)).reshape(n1, n2)
    return X2


def _put_ok(adj, a, b, maxd):
    if a == b:
        return True
    front, seen = {a}, {a}
    for _ in range(maxd):
        nxt = set()
        for v in front:
            for w in adj.get(v, ()):
                if w == b:
                    return True
                if w not in seen:
                    seen.add(w)
                    nxt.add(w)
        front = nxt
        if not front:
            break
    return False


def sopostavit(Gv: dict, Gs: dict, R=None, masht0=None) -> dict:
    """→ {'pary': [(i_vektora, j_lista, srodstvo)], 'pohozhest': доля стен по счёту, 'steny': {id: засчитана}, 'masht': px/м, ...}"""
    R = R or load_rules()
    n1, n2 = len(Gv['uzly']), len(Gs['uzly'])
    if n1 < 3 or n2 < 3:
        return {'pary': [], 'pohozhest': 0.0, 'steny': {}, 'masht': None, 'prichina': 'мало узлов'}
    S = _matr_uzlov(Gv, Gs, R)
    ls = np.array([L for a, b, L, th, m in Gs['rebra']])
    lv = np.array([L for a, b, L, ids in Gv['rebra']])
    masht = masht0 or float(np.median(ls) / max(np.median(lv), 1e-6))
    res = None
    # матрица сродства — (n1·n2)²: оставляем узлы листа, лучше всего похожие на какой-то узел вектора (остальные — мебель и шум)
    keep = np.sort(np.argsort(-S.max(0))[:int(R['gr_max_uzlov_lista'])])
    pos = {int(j): q for q, j in enumerate(keep)}
    Gk = {'uzly': Gs['uzly'][keep], 'rebra': [(pos[a], pos[b], L, th, m) for a, b, L, th, m in Gs['rebra'] if a in pos and b in pos]}
    Sk = S[:, keep]
    n2k = len(keep)
    sadj = {}
    emap = {}
    for a, b, L, th, m in Gs['rebra']:
        sadj.setdefault(a, set()).add(b)
        sadj.setdefault(b, set()).add(a)
        emap[(a, b)] = emap[(b, a)] = L
    masht_0 = masht
    best = None
    variants = []
    for rot0 in gipotezy_povorota(Gv, Gs, R):
        for rot in (rot0, (rot0[0] + math.pi, rot0[1])):          # направления стен — по модулю π: поворот θ или θ+180°
            for kms in R['gr_masht_ks']:
                variants.append((rot, masht_0 * kms, True))
        variants.append((rot0, masht_0, False))
    for rot, masht, geom in variants:
        pairs = None
        for _ in range(2):                               # второй проход — масштаб по найденным парам рёбер
            K = _sobrat_K(Gv, Gk, Sk, masht, R, rot)
            if geom:
                X0, nreg = registraciya(Gv, Gk['uzly'], rot, masht, R)
                if nreg < 3:
                    break
                X = _resh(K, n1, n2k, x0=X0)
            else:
                X = _resh(K, n1, n2k)
            pairs = [(int(i), int(keep[j])) for i, j in zip(*np.nonzero(X > 0.5))]
            pairs = [(i, j) for i, j in pairs if S[i, j] >= R['gr_para_min_uzel']]
            pj = dict(pairs)
            rs = [emap[(pj[a], pj[b])] / L for a, b, L, ids in Gv['rebra'] if a in pj and b in pj and (pj[a], pj[b]) in emap]
            if geom:
                break                                    # масштаб задан гипотезой (толщина вектора и листа), не пересчитываем по шумным парам
            if rs:
                masht = float(np.median(rs))
        if pairs is None:
            continue
        cands = [('решатель', pairs)]
        if geom:                                         # геометрия всей фигуры как есть (взаимно ближайшие после ICP) — вторая заявка, решатель её только уточняет
            cands.append(('наложение', [(int(i), int(keep[j])) for i, j in zip(*np.nonzero(X0 > 0.5))]))
        for tag, prs_ in cands:
            pj = dict(prs_)
            steny = {}
            for wid, ri in Gv['stena'].items():          # стена засчитана по концам СВОЕЙ цепочки (соосные стены без развилки — одно ребро)
                a, b = Gv['rebra'][ri][0], Gv['rebra'][ri][1]
                steny[wid] = bool(a in pj and b in pj and _put_ok(sadj, pj[a], pj[b], int(R['gr_put_rebra'])))
            pohozh = float(sum(steny.values())) / max(1, len(steny))
            if R.get('_dbg'):
                print('  вариант θ=%.0f μ=%d geom=%s masht=%.1f %s → пар %d, стен %.0f%%' % (
                    math.degrees(rot[0]), rot[1], geom, masht, tag, len(prs_), 100 * pohozh), flush=True)
            cur = {'pary': [(i, j, float(S[i, j])) for i, j in prs_], 'pohozhest': pohozh, 'steny': steny, 'masht': masht, 'n_uzlov': (n1, n2),
                   'povorot': (round(math.degrees(rot[0]), 1), rot[1]), 'kak': tag}
            if best is None or (pohozh, len(prs_)) > (best['pohozhest'], len(best['pary'])):
                best = cur
    return best or {'pary': [], 'pohozhest': 0.0, 'steny': {}, 'masht': None, 'prichina': 'нет гипотез поворота'}


# ───────────────────────── 5. положение по парам ─────────────────────────

def podobie_po_param(P, Q):
    """подобие (с зеркалом или без) Q ≈ s·R·P + t по МНК (Umeyama) → (s, R 2×2, t)."""
    P, Q = np.asarray(P, float), np.asarray(Q, float)
    mp, mq = P.mean(0), Q.mean(0)
    X, Y = P - mp, Q - mq
    C = Y.T @ X / len(P)
    U, D, Vt = np.linalg.svd(C)
    Sg = np.eye(2)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        Sg[1, 1] = -1
    Rm = U @ Sg @ Vt
    var = (X ** 2).sum() / len(P)
    s = float(np.trace(np.diag(D) @ Sg) / max(var, 1e-12))
    return s, Rm, mq - s * Rm @ mp


def polozhenie(Gv, Gs, pary, R=None, dop_m=0.5):
    """RANSAC по парам узлов: подобие вектор(м) → лист(px); допуск — dop_m метров в масштабе листа. → {'s','R','t','inl':[…], 'dolya'} | None"""
    R = R or load_rules()
    if len(pary) < 3:
        return None
    P = np.array([Gv['uzly'][i] for i, j, _ in pary])
    Q = np.array([Gs['uzly'][j] for i, j, _ in pary])
    rng = np.random.default_rng(7)
    best = None
    n = len(pary)
    for _ in range(300):
        ix = rng.choice(n, 2, replace=False)
        if np.hypot(*(P[ix[0]] - P[ix[1]])) < 1e-6:
            continue
        s, Rm, t = podobie_po_param(P[ix], Q[ix])
        err = np.hypot(*(Q - (s * (P @ Rm.T) + t)).T)
        inl = err <= dop_m * s
        if best is None or inl.sum() > best[0].sum():
            best = (inl, s, Rm, t)
    if best is None or best[0].sum() < 3:
        return None
    inl = best[0]
    s, Rm, t = podobie_po_param(P[inl], Q[inl])
    err = np.hypot(*(Q - (s * (P @ Rm.T) + t)).T)
    inl = err <= dop_m * s
    return {'s': float(s), 'R': Rm, 't': t, 'inl': [int(i) for i in np.nonzero(inl)[0]], 'dolya': float(inl.mean())}


def najti_figuru(g, plan, R=None, t0=None, marshrut='lsd'):
    """лист (серый) + план → {'Gs','Gv','sop','poz','perebor','t0','S'}; ничего не двигает. Толщина стены листа неизвестна (fit не берём): t0 — одна гипотеза (px исходного листа),
    None — пики гистограммы расстояний между кромками; по каждой считаются граф и сопоставление, лучшей считается та, где выше похожесть, затем доля пар на одной карте."""
    import time
    R = R or load_rules()
    Gv = graf_vektora(plan, R)
    a = time.time()
    S = otrezki_lista(g, R)
    pary = pary_parallelnyh(S, R)
    tm0 = time.time() - a
    cands = [float(t0)] if t0 else kandidaty_t_pary(pary, R)
    best, perebor = None, []
    for tc in cands:
        tm = {'otrezki': tm0}
        a = time.time()
        Gs = graf_lista_lsd(S, pary, tc, R, Gv.get('t_med_m'))
        tm['graf_lista'] = time.time() - a
        a = time.time()
        sop = sopostavit(Gv, Gs, R, tc / Gv['t_med_m'] if Gv.get('t_med_m') else None)    # масштаб — по толщине: стена листа (гипотеза) ↔ медиана вектора (владелец TG 3532)
        tm['sopostavit'] = time.time() - a
        poz = polozhenie(Gv, Gs, sop['pary'], R)
        res = {'S': S, 'Gs': Gs, 'Gv': Gv, 'sop': sop, 'poz': poz, 'tm': tm, 't0': tc}
        key = (sop['pohozhest'], poz['dolya'] if poz else 0.0)
        perebor.append({'t0': round(tc, 2), 'uzlov_lista': len(Gs['uzly']), 'pohozhest': round(sop['pohozhest'], 3), 'par': len(sop['pary']),
                        'soglas': round(poz['dolya'], 3) if poz else None, 'sek': round(sum(tm.values()), 1)})
        if best is None or key > best[0]:
            best = (key, res)
    if best is None:
        return {'S': S, 'Gs': {'uzly': np.zeros((0, 2)), 'rebra': [], 'poly': [], 't': 0, 'steny': []}, 'Gv': Gv,
                'sop': {'pary': [], 'pohozhest': 0.0, 'steny': {}, 'masht': None, 'prichina': 'нет пар кромок'}, 'poz': None, 'tm': {'otrezki': tm0}, 't0': 0.0, 'perebor': []}
    best[1]['perebor'] = perebor
    return best[1]


# ───────────────────────── 6. каскад: грубое положение → трафарет → граф по вырезке ─────────────────────────

def trafaret_vektora(plan: dict, poz: dict, shape, shir_m: float):
    """полоса шириной shir_m вокруг каждой стены вектора, перенесённого найденным положением poz → маска uint8 листа."""
    cv2 = _cv2()
    k = UNIT_M.get(plan.get('units', 'm'), 1.0)
    s, Rm, t = poz['s'], poz['R'], poz['t']
    V = np.zeros(shape[:2], np.uint8)
    h = 0.5 * shir_m * s
    for w in plan['levels'][0]['walls']:
        p0 = s * (np.array(w['from'], float) * k @ Rm.T) + t
        p1 = s * (np.array(w['to'], float) * k @ Rm.T) + t
        u = (p1 - p0) / max(float(np.hypot(*(p1 - p0))), 1e-9)
        n = np.array([-u[1], u[0]]) * h
        e = u * h                                        # концы — тоже на половину ширины: стена у края трафарета не обрезается
        cv2.fillPoly(V, [np.round(np.array([p0 - e + n, p1 + e + n, p1 + e - n, p0 - e - n])).astype(np.int32)], 255)
    return V


def vyrezka_pod_trafaretom(g, V, t_px: float, R, Vyadro=None) -> np.ndarray:
    """вырезка стен листа под трафаретом V: адаптивный порог (окно 2,5 t) → закрытие 1,1 t → открытие (1−fg_tolsh_dopusk)·t (тонкое — мебель, кровати, двери — прочь ДО скелета)
    → компоненты ≥ 6 t² → ∧ трафарет → срез толще (1+fg_tolsh_dopusk)·t."""
    cv2 = _cv2()
    blk = int(min(151, max(15, round(R['fg_okno_t'] * t_px)))) | 1
    b = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, blk, R['fg_adapt_c'])
    z = max(3, int(round(R['fg_zakr_t'] * t_px))) | 1
    b = cv2.morphologyEx(b, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (z, z)))
    r = max(3, int(round((1.0 - R['fg_tolsh_dopusk']) * t_px)))
    m = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= R['fg_komp_t2'] * t_px * t_px
    m = np.where(keep[lab], 255, 0).astype(np.uint8)
    if Vyadro is not None and R.get('fg_myagkij'):
        # мягкий трафарет (совет владельца 2018 п. 2): трафарет — вес, не обрезка. Ядро (узкое) пропускает любую тушь вырезки, внешняя полоса — только то, что толстое как стена
        # (открытие 1,0·t): точечный растр, шторки, штриховка и тонкие линии вне ядра не попадают в граф, настоящая стена со сдвигом положения — попадает.
        tk = max(3, int(round(R['fg_tolsto_t'] * t_px))) | 1
        thick = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (tk, tk)))
        m = cv2.bitwise_or(cv2.bitwise_and(m, Vyadro), cv2.bitwise_and(thick, V))
    else:
        m = cv2.bitwise_and(m, V)
    if R.get('fg_tolsto_srez'):
        big = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int((1.0 + R['fg_tolsh_dopusk']) * t_px) | 1,) * 2))
        m = cv2.bitwise_and(m, cv2.bitwise_not(cv2.dilate(big, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(0.5 * t_px) | 1,) * 2))))
    return m


def kaskad(g, plan, R=None, t0=None, poz0=None) -> dict:
    """ступень 1: граф Б по всему листу → грубое положение (RANSAC по парам); ступень 2: трафарет fg_trafaret_shir_m вокруг вектора в этом положении;
    ступень 3: вырезка под трафаретом с фильтром толщины → граф А → сопоставление → похожесть. Fit не берётся. → {'b','poz','V','m','Gs','sop','poz2','t_px'} (при провале ступени 1 — только 'b')."""
    R = R or load_rules()
    b = najti_figuru(g, plan, R, t0)
    poz = poz0 or b['poz']                                   # poz0 — грубое положение другой ступени 1 (направленный chamfer), иначе граф Б + RANSAC
    out = {'b': b, 'poz': poz, 'ok': False}
    Gv = b['Gv']
    if not poz or not Gv.get('t_med_m'):
        return out
    t_px = Gv['t_med_m'] * poz['s']
    V = trafaret_vektora(plan, poz, g.shape, R['fg_trafaret_shir_m'])
    Vy = trafaret_vektora(plan, poz, g.shape, R['fg_yadro_shir_m']) if R.get('fg_myagkij') else None
    m = vyrezka_pod_trafaretom(g, V, t_px, R, Vy)
    Gs = graf_lista({'m': m, 't': t_px, 'f': 1.0}, R)
    sop = sopostavit(Gv, Gs, R, poz['s'])
    poz2 = polozhenie(Gv, Gs, sop['pary'], R)
    out.update({'V': V, 'm': m, 'Gs': Gs, 'sop': sop, 'poz2': poz2, 't_px': t_px, 'ok': True})
    return out
