#!/usr/bin/env python3
"""T-20261210-forma75, шаг 2 конвейера «75 → 1000»: проверка ФОРМЫ готового GLB кодом, один товар → `ok` или `огрех: <причина>`.
Общее правило для всех товаров, константы — в rules/forma-check.json (ничего «под товар»):
  1. подложка снизу — тонкая плита у самого пола шире тела товара (нейросеть формы дорисовывает «пол»; у Морриса: 3,7× площади тела, нижние 3 % высоты);
  2. лишние куски — отдельные связные куски сетки, заметные по числу граней и по габариту (острова);
  3. дыры — сквозные дыры в оболочке (контуры открытых рёбер после склейки вершин) крупнее доли габарита;
  4. силуэт против фото — камера подбирается по силуэту (как color_fidelity), дальше: часть фото-силуэта, которой в модели нет (провал, дыра насквозь),
     и часть силуэта модели вне фото (лишнее); низкий IoU — форма другая.
Запуск:  forma_check.py <model.glb> <photo.rgba.png> [--role шкаф] [--kadr out.jpg] → json в stdout; код выхода 0 = ok, 3 = огрех.
Только numpy/scipy/trimesh/cv2/PIL; платного нет, GPU не нужен."""
import argparse
import glob
import hashlib
import json
import os
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)                 # python -I не добавляет каталог скрипта — соседние модули (forma_niche) иначе не найти
RULES = os.path.join(HERE, '..', '..', 'rules', 'forma-check.json')
FOV_DEG = 25.0


def rules() -> dict:
    return json.load(open(RULES, encoding='utf-8'))


def _code_hash() -> str:
    h = hashlib.md5()
    for f in sorted(glob.glob(os.path.join(HERE, 'forma_*.py'))):
        with open(f, 'rb') as fh:
            h.update(os.path.basename(f).encode() + fh.read())
    return h.hexdigest()


CODE_HASH = _code_hash()        # один раз при загрузке модуля: долгий процесс, у которого дерево потом правили, отвечает тем кодом, что реально загружен (Холден 11.12: ok → огрех от правки дерева)


def code_version(R: dict | None = None) -> str:
    """Отпечаток (12 знаков) загруженного кода forma_*.py и порогов R, по которым считали ответ: один вход и два разных ответа → сравнить версии."""
    return hashlib.md5((CODE_HASH + json.dumps(R if R is not None else {}, sort_keys=True, ensure_ascii=False, default=str)).encode()).hexdigest()[:12]


# ── загрузка ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
PATCH_NAME = 'back_wall_patch'     # плоскость, которой forma_back закрыла дыру в задней стенке: у неё открытые края — в проверки оболочки (дыры, острова) не входит


def load_mesh(path: str, skip_patch: bool = False):
    import trimesh
    s = trimesh.load(path, force='scene')
    geoms = [g for n, g in s.geometry.items() if hasattr(g, 'faces') and len(g.faces) and not (skip_patch and n == PATCH_NAME)]
    V = np.concatenate([g.vertices for g in geoms]).astype(np.float64)
    off, F = 0, []
    for g in geoms:
        F.append(np.asarray(g.faces) + off)
        off += len(g.vertices)
    return V, np.concatenate(F).astype(np.int64)


def weld(V: np.ndarray, F: np.ndarray, tol: float) -> tuple[np.ndarray, np.ndarray]:
    """Склейка вершин по положению (шов развёртки режет вершины, но не поверхность)."""
    q = np.round(V / tol).astype(np.int64)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    Fw = inv[F]
    keep = (Fw[:, 0] != Fw[:, 1]) & (Fw[:, 1] != Fw[:, 2]) & (Fw[:, 0] != Fw[:, 2])
    return V[first], Fw[keep]


# ── 1. подложка снизу ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _hull_area(p: np.ndarray) -> float:
    from scipy.spatial import ConvexHull
    if len(p) < 20:
        return 0.0
    try:
        return float(ConvexHull(p).volume)
    except Exception:
        return 0.0


def podlozhka(V: np.ndarray, R: dict) -> dict:
    """Нижние срезы (по 1 % высоты) против тела (25–60 % высоты): площадь выпуклой оболочки в плане. Подложка = у самого низа (срезы 0–1 %) площадь ≥ plate_ratio×тела
    и она держится не выше plate_max_h (доля высоты), дальше срезы возвращаются к телу. Широкое место НЕ у самого низа (абажур лампы, столешница) — форма товара, не подложка."""
    h = V[:, 1]
    lo, hi = float(h.min()), float(h.max())
    H = max(hi - lo, 1e-9)
    t = (h - lo) / H
    rng = np.random.default_rng(0)

    def area(a: float, b: float) -> float:
        sel = V[(t >= a) & (t < b)][:, [0, 2]]
        if len(sel) > 60000:
            sel = sel[rng.choice(len(sel), 60000, replace=False)]
        return _hull_area(sel)

    body = area(R['body_from'], R['body_to'])
    if body <= 0:
        return {'есть': False, 'причина': 'тело не измерено', 'ratio': None}
    rows = [area(i * 0.01, (i + 1) * 0.01 + 0.005) / body for i in range(int(R['plate_scan'] * 100))]
    r0 = max(rows[:2]) if rows else 0.0
    thick = 0
    for r in rows:
        if r >= R['plate_ratio']:
            thick += 1
        else:
            break
    # плита: низ (срезы 0–1 %) ≥ порога, толщина ≤ plate_max_h, выше — возврат к телу (ниже порога/1,3)
    after = rows[thick] if thick < len(rows) else None
    is_plate = r0 >= R['plate_ratio'] and 1 <= thick <= int(R['plate_max_h'] * 100) and after is not None and after <= max(1.0 + (R['plate_ratio'] - 1) / 2, 1.15)
    return {'есть': bool(is_plate), 'ratio': round(float(r0), 2), 'толщина_доля_высоты': round(thick / 100, 2), 'после': None if after is None else round(float(after), 2)}


# ── 2. острова, 3. дыры ────────────────────────────────────────────────────────────────────────────────────────────────────
def _surface_samples(V: np.ndarray, F: np.ndarray, n: int) -> np.ndarray:
    """n точек на гранях (по площади, зерно фиксировано) + вершины: чтобы расстояние между кусками считалось по поверхностям."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    ar = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if ar.sum() <= 0:
        return V[np.unique(F)]
    rng = np.random.default_rng(0)
    idx = rng.choice(len(F), size=n, p=ar / ar.sum())
    u, v = rng.random(n), rng.random(n)
    f = u + v > 1
    u[f], v[f] = 1 - u[f], 1 - v[f]
    pts = a[idx] + (b[idx] - a[idx]) * u[:, None] + (c[idx] - a[idx]) * v[:, None]
    return np.concatenate([pts, V[np.unique(F)]])


def islands(Vw: np.ndarray, Fw: np.ndarray, R: dict) -> dict:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    n = len(Vw)
    e = np.concatenate([Fw[:, [0, 1]], Fw[:, [1, 2]]])
    g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
    nc, lab = connected_components(g, directed=False)
    fl = lab[Fw[:, 0]]
    cnt = np.bincount(fl, minlength=nc)
    order = np.argsort(-cnt)
    main = order[0]
    diag_all = float(np.linalg.norm(Vw.max(0) - Vw.min(0)))
    mv = np.unique(Fw[fl == main])
    mlo, mhi = Vw[mv].min(0), Vw[mv].max(0)
    pad = R['island_pad'] * diag_all
    extra = []
    gap_min, gap_share, gap_size = R.get('gap_min'), R.get('gap_min_share', 0.0005), R.get('gap_min_size', 0.05)
    tree = None
    for c in order[1:]:
        share = cnt[c] / cnt[main]
        if share < (min(R['island_min_share'], gap_share) if gap_min else R['island_min_share']):
            break
        vi = np.unique(Fw[fl == c])
        P = Vw[vi]
        size = float(np.linalg.norm(P.max(0) - P.min(0))) / diag_all
        inside = bool(np.all(P.min(0) <= mhi + pad) and np.all(P.max(0) >= mlo - pad))     # коробка куска пересекает коробку тела: часть изделия (плинтус, абажур, дверца), не «остров»
        if share >= R['island_min_share'] and size >= R['island_min_size'] and not inside:
            extra.append({'граней': int(cnt[c]), 'доля_к_главному': round(float(share), 4), 'габарит_доля': round(size, 3)})
        elif gap_min and size >= gap_size and share >= gap_share:        # оторванный кусок в стороне от тела (директор 11.12, п.2): доля площади мала, но зазор виден — коробка куска может лежать «внутри» коробки тела
            if tree is None:
                from scipy.spatial import cKDTree
                tree = cKDTree(_surface_samples(Vw, Fw[fl == main], 40000))
            gap = float(tree.query(_surface_samples(Vw, Fw[fl == c], 3000))[0].min()) / diag_all      # расстояние между ПОВЕРХНОСТЯМИ (точки на гранях), а не вершин: касающиеся плиты и створки зазором не считаются
            if gap >= gap_min:
                extra.append({'граней': int(cnt[c]), 'доля_к_главному': round(float(share), 4), 'габарит_доля': round(size, 3), 'зазор_доля': round(gap, 3)})
    return {'кусков_всего': int(nc), 'лишних': extra}


def bez_dyr(Vw: np.ndarray, R: dict, role: str | None, card_params: dict | None = None) -> bool:
    """Лист (зеркало, картина, постер): открытый край — это сам край предмета, а не дыра. По типу или по КАРТОЧКЕ (меньшая сторона ≪ большей).
    По форме модели — только когда размеров в карточке нет: плоская «открытка» вместо объёмной вещи — сам дефект, он не должен снимать проверку дыр."""
    if any((role or '').lower().startswith(w) for w in R.get('bez_dyr_roli', [])):
        return True
    if card_params:
        import forma_prop as FPR
        cm = FPR.MD.card_dims_flat(card_params)[0]
        if cm is not None:
            return bool(min(cm) < R.get('list_tolshchina', 0.08) * max(cm))
    Q = Vw - Vw.mean(0)
    ext = np.ptp(Q @ np.linalg.svd(Q, full_matrices=False)[2].T, axis=0)
    return bool(ext.min() < R.get('list_tolshchina', 0.08) * ext.max())


def holes(Vw: np.ndarray, Fw: np.ndarray, R: dict, role: str | None = None, card_params: dict | None = None) -> dict:
    """Открытые рёбра (ребро в одной грани) после склейки → контуры. Дыра = контур, чей габарит ≥ hole_min_size от габарита модели."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    ed = np.concatenate([Fw[:, [0, 1]], Fw[:, [1, 2]], Fw[:, [2, 0]]])
    ed.sort(axis=1)
    _, first, cnt = np.unique(ed, axis=0, return_index=True, return_counts=True)
    bd = ed[first[cnt == 1]]
    if len(bd) == 0:
        return {'открытых_рёбер': 0, 'контуров': 0, 'крупные': []}
    if bez_dyr(Vw, R, role, card_params):
        return {'открытых_рёбер': int(len(bd)), 'контуров': 0, 'крупные': [], 'лист': True}
    vi = np.unique(bd)
    remap = -np.ones(len(Vw), np.int64)
    remap[vi] = np.arange(len(vi))
    g = coo_matrix((np.ones(len(bd)), (remap[bd[:, 0]], remap[bd[:, 1]])), shape=(len(vi), len(vi)))
    nc, lab = connected_components(g, directed=False)
    diag_all = float(np.linalg.norm(Vw.max(0) - Vw.min(0)))
    big = []
    for c in range(nc):
        P = Vw[vi[lab == c]]
        size = float(np.linalg.norm(P.max(0) - P.min(0))) / diag_all
        if len(P) < R['hole_min_edges']:            # мало вершин — дыра, только если контур широк в обе стороны (квад); щель и шов вытянуты в нитку
            if len(P) < 3:
                continue
            Q = P - P.mean(0)
            if float(np.ptp(Q @ np.linalg.svd(Q, full_matrices=False)[2][1])) / diag_all < R['hole_min_size']:
                continue
        if size >= R['hole_min_size']:
            big.append({'вершин': int(len(P)), 'габарит_доля': round(size, 3)})
    big.sort(key=lambda x: -x['габарит_доля'])
    return {'открытых_рёбер': int(len(bd)), 'контуров': int(nc), 'крупные': big[:8]}


# ── 4. силуэт против фото ──────────────────────────────────────────────────────────────────────────────────────────────────
def project(V, yaw_deg, el_deg, px, center=None, radius=None):
    lo, hi = V.min(0), V.max(0)
    c = (lo + hi) / 2 if center is None else center
    rad = float(np.linalg.norm(hi - lo) / 2) if radius is None else radius
    dist = rad / np.sin(np.radians(FOV_DEG / 2)) * 0.98
    yaw, el = np.radians(yaw_deg), np.radians(el_deg)
    cam = c + dist * np.array([np.cos(el) * np.sin(yaw), np.sin(el), np.cos(el) * np.cos(yaw)])
    fwd = (c - cam) / np.linalg.norm(c - cam)
    right = np.cross(fwd, [0.0, 1.0, 0.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    d = V - cam
    z = d @ fwd
    f = (px / 2) / np.tan(np.radians(FOV_DEG / 2))
    return np.stack([px / 2 + f * (d @ right) / z, px / 2 - f * (d @ up) / z], axis=1), z


def thin(V, F, max_faces):
    """Равномерно прореженная сетка (грани через шаг) с переиндексацией вершин — для быстрых силуэтов. Центр и радиус камеры берутся с ПОЛНОЙ сетки (ctr, rad)."""
    if len(F) > max_faces:
        F = F[:: -(-len(F) // max_faces)]
    u, inv = np.unique(F, return_inverse=True)
    return V[u], inv.reshape(F.shape)


def sil(V, F, yaw, el, px, close=True, cam=None):
    import cv2
    xy, _ = project(V, yaw, el, px, *(cam or (None, None)))
    pts = np.round(xy[F] * 16).astype(np.int32)
    m = np.zeros((px, px), np.uint8)
    for k in range(len(F)):
        cv2.fillConvexPoly(m, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    if close:
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return m > 0


def norm_box(mask, px):
    """Силуэт → (квадрат px×px по рамке, рамка (y0,x0,h,w), масштаб) — как color_fidelity._norm_mask."""
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return np.zeros((px, px), bool)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = crop.shape
    s = (px - 2) / max(h, w)
    im = Image.fromarray((crop * 255).astype(np.uint8)).resize((max(1, round(w * s)), max(1, round(h * s))), Image.BILINEAR)
    out = np.zeros((px, px), bool)
    a = np.array(im) > 127
    y0, x0 = (px - a.shape[0]) // 2, (px - a.shape[1]) // 2
    out[y0:y0 + a.shape[0], x0:x0 + a.shape[1]] = a
    return out


def iou(a, b):
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else 0.0


def _disk(r: int) -> np.ndarray:
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    return (xx * xx + yy * yy) <= r * r


def kromka(c: np.ndarray, M: np.ndarray, P: np.ndarray, R: dict) -> bool:
    """Кусок `c` провала — длинная узкая полоса вдоль кромки: одной стороной по контуру фото, другой по модели, толщина мала против предмета.
    Это расхождение контура (перспектива, лёгкое сужение), а не дыра. Дыра внутри, выемка куском и нет отдельной ножки/полки сюда не проходят."""
    from scipy import ndimage
    g = R['edge_px'] + 2
    c, M, P = (np.pad(x, g + 1) for x in (c, M, P))
    ys, xs = np.nonzero(P)
    storona = min(ys.max() - ys.min(), xs.max() - xs.min()) + 1
    cy, cx = np.nonzero(c)
    tolschina = 2 * ndimage.distance_transform_edt(c).max()
    dlina = np.hypot(cy.max() - cy.min() + 1, cx.max() - cx.min() + 1)
    if tolschina > R.get('kromka_tolschina', 0) * storona or dlina < R.get('kromka_dlina', 0) * tolschina:
        return False
    gran = c & ~ndimage.binary_erosion(c)
    po_konturu = gran & ndimage.binary_dilation(~P, iterations=2)
    po_modeli = gran & ndimage.binary_dilation(M, iterations=g)
    nado = R.get('kromka_kasanie', 1.1) * gran.sum()
    return bool(po_konturu.sum() >= nado and po_modeli.sum() >= nado)


def tonkie_sdvigi(miss: np.ndarray, extra: np.ndarray, M: np.ndarray, P: np.ndarray, R: dict) -> tuple[np.ndarray, np.ndarray]:
    """Куски провала и лишнего от тонкой трубки, сдвинутой подгонкой камеры (совет 327): тоньше tonkaya_detal габарита фото и на главной
    связной части силуэта. Прощается только пара «двойников» рядом (tonkaya_ryadom габарита): провал — если рядом такое лишнее, лишнее — если
    рядом прощённый провал. Пропавшая целиком ножка остаётся дырой, лишняя приросшая ножка — лишним. Плита, толстая деталь и висящий отдельно
    кусок не прощаются."""
    from scipy import ndimage
    pust = np.zeros_like(P), np.zeros_like(P)
    porog = R.get('tonkaya_detal', 0)
    ys, xs = np.nonzero(P)
    if not porog or not len(ys):
        return pust
    gabarit = max(int(np.ptp(ys)), int(np.ptp(xs))) + 1

    def tonkie(maska, siluet):
        chasti, n = ndimage.label(siluet, structure=np.ones((3, 3)))
        if not n:
            return []
        glavnaya = 1 + int(np.argmax(np.bincount(chasti.ravel())[1:]))
        kuski, k = ndimage.label(maska)
        res = []
        for i in range(1, k + 1):
            c = kuski == i
            tolschina = 2 * float(ndimage.distance_transform_edt(np.pad(c, 1)).max())
            if tolschina <= porog * gabarit and (chasti[c] == glavnaya).mean() > 0.9:
                res.append(c)
        return res

    def s_dvojnikom(kuski, drugie):                               # куски, больше половины которых лежит рядом с `drugie`
        res = np.zeros_like(P)
        if drugie.any():
            do = ndimage.distance_transform_edt(~drugie)
            for c in kuski:
                if (do[c] <= R.get('tonkaya_ryadom', 0) * gabarit).mean() >= 0.5:
                    res |= c
        return res

    tonkoe_lishnee = tonkie(extra, M)
    proval = s_dvojnikom(tonkie(miss, P), np.logical_or.reduce(tonkoe_lishnee) if tonkoe_lishnee else pust[1])
    lishnee = s_dvojnikom(tonkoe_lishnee, proval)
    return proval, lishnee


def sravnit_siluety(M: np.ndarray, P: np.ndarray, R: dict) -> dict:
    """M — силуэт модели, P — силуэт фото в одной рамке. Числа: IoU с допуском, провал и лишнее (доля и самый большой кусок).
    Тонкий предмет (доля силуэта фото тоньше 2·tonkoe_r ≥ tonkoe_dolya: вешалка из труб): сдвиг на пару px съедает IoU — допуск шире (tonkoe_edge_px),
    а куски провала и лишнего считаются тоньше (tonkoe_open_r), чтобы пропавшая труба всё равно ловилась."""
    from scipy import ndimage
    body = max(int(P.sum()), 1)
    tonkost = 0.0
    if R.get('tonkoe_r'):
        pad = R['tonkoe_r'] + 1
        tonkost = 1 - float(ndimage.binary_opening(np.pad(P, pad), structure=_disk(R['tonkoe_r'])).sum()) / body
    tonkoe = tonkost >= R.get('tonkoe_dolya', 2.0)
    k = R['tonkoe_edge_px'] if tonkoe else R['edge_px']                    # допуск на тонкие детали и перспективу: сдвиг до k px (при 400 px рамки) — не огрех
    rr = R['tonkoe_open_r'] if tonkoe else R['open_r']                     # открытие диском радиуса rr убирает всё уже 2·rr
    Md = ndimage.binary_dilation(M, iterations=k)
    Pd = ndimage.binary_dilation(P, iterations=k)
    miss = ndimage.binary_opening(P & ~Md, structure=_disk(rr))           # фото есть — модели нет (даже с допуском)
    extra = ndimage.binary_opening(M & ~Pd, structure=_disk(rr))          # модель есть — фото нет (даже с допуском)
    iou_tol = float(((P & Md).sum() + (M & Pd).sum()) / max(P.sum() + M.sum(), 1))
    sdvig_m, sdvig_e = tonkie_sdvigi(miss, extra, M, P, R)              # в доли и картинку они входят, в «самый большой кусок» — нет
    lm, nm = ndimage.label(miss & ~sdvig_m)
    kuski = [(int((lm == i).sum()), not tonkoe and kromka(lm == i, M, P, R)) for i in range(1, nm + 1)]
    mx_miss = max([n for n, kr in kuski if not kr] or [0]) / body
    mx_kromka = max([n for n, kr in kuski if kr] or [0]) / body
    le, ne = ndimage.label(extra & ~sdvig_e)
    mx_extra = max([int((le == i).sum()) for i in range(1, ne + 1)] or [0]) / body
    return {'iou_допуск': round(iou_tol, 3), 'тонкость': round(tonkost, 2), 'провал_доля': round(float(miss.sum() / body), 4), 'провал_макс_кусок': round(float(mx_miss), 4),
            'кромка_макс_кусок': round(float(mx_kromka), 4), 'лишнее_доля': round(float(extra.sum() / body), 4), 'лишнее_макс_кусок': round(float(mx_extra), 4),
            'тонкий_сдвиг_доля': round(float((sdvig_m.sum() + sdvig_e.sum()) / body), 4),
            '_M': M, '_P': P, '_miss': miss, '_extra': extra}


def tonkoe_glazom(s: dict, S: dict) -> bool:
    """Тонкий предмет (трубки, прутья): камера по фото ложится неточно, и целая рамка читается как провал рядом с лишним. Пока куски не крупнее tonkoe_glaz_max
    и силуэт в целом совпадает (tonkoe_glaz_iou_min) — это не брак, а «решает глаз» (вешалка …35271, 13.12: 0,095/0,106 при IoU 0,843, модель как на фото)."""
    return (s.get('тонкость', 0) >= S.get('tonkoe_dolya', 2.0) and s.get('iou_допуск', 0) >= S.get('tonkoe_glaz_iou_min', 2.0)
            and max(s.get('провал_макс_кусок', 1), s.get('лишнее_макс_кусок', 1)) <= S.get('tonkoe_glaz_max', 0))


def siluet_pravila(R: dict, role: str | None) -> dict:
    """Правила силуэта под роль: лежащее мягкое (подушка стоит по карточке плашмя) с фото спереди совпадает только при взгляде сверху — камере разрешён подъём до 90°."""
    if any((role or '').lower().startswith(w) for w in R.get('sverhu_roli', [])):
        return dict(R, elevacii=R['elevacii_sverhu'])
    return R


def silhouette_check(V: np.ndarray, F: np.ndarray, photo: np.ndarray, R: dict) -> dict:
    """photo — RGBA фото-вырезка. Камера — сетка угол × высота, лучший IoU рамок. Дальше на лучшем ракурсе (px_hi): провал = пиксели фото-силуэта, которых нет у модели
    (после erosion края), лишнее = пиксели модели вне фото (после opening)."""
    import cv2
    from scipy import ndimage
    pm = photo[..., 3] > 200
    px = R['view_px']
    cam = ((V.min(0) + V.max(0)) / 2, float(np.linalg.norm(V.max(0) - V.min(0)) / 2))
    Vl, Fl = thin(V, F, 25000)
    Vh, Fh = thin(V, F, 150000)
    best, bi = None, -1.0
    pn = norm_box(pm, px)
    for y in range(-50, 51, 10):
        for e in R.get('elevacii') or (0, 8, 16, 24):
            v = iou(pn, norm_box(sil(Vl, Fl, y, e, 192, cam=cam), px))
            if v > bi:
                best, bi = (y, e), v
    yaw, el = best
    for dy in (-6, -3, 3, 6):                                   # доводка
        for de in (-4, 0, 4):
            v = iou(pn, norm_box(sil(Vl, Fl, yaw + dy, max(0, el + de), 192, cam=cam), px))
            if v > bi:
                best, bi = (yaw + dy, max(0, el + de)), v
    yaw, el = best
    hi = R['view_px_hi']
    mm = sil(Vh, Fh, yaw, el, 512, close=False, cam=cam)
    mmc = cv2.morphologyEx(mm.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
    # выровнять фото и модель по рамке: рамка фото → рамка модели
    ys, xs = np.where(mmc)
    yp, xp = np.where(pm)
    if len(ys) == 0 or len(yp) == 0:
        return {'iou': 0.0, 'камера': best}
    mcrop = mmc[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    pcrop = pm[yp.min():yp.max() + 1, xp.min():xp.max() + 1]
    H = hi
    s = (H - 2) / max(mcrop.shape)
    def fit(m):
        im = Image.fromarray((m * 255).astype(np.uint8)).resize((max(1, round(m.shape[1] * s)), max(1, round(m.shape[0] * s))), Image.BILINEAR)
        out = np.zeros((H, H), bool)
        a = np.array(im) > 127
        out[:a.shape[0], :a.shape[1]] = a
        return out
    # фото растягиваем под рамку модели (одна рамка — один масштаб по каждой оси), чтобы сравнить форму
    pim = Image.fromarray((pcrop * 255).astype(np.uint8)).resize((mcrop.shape[1], mcrop.shape[0]), Image.BILINEAR)
    pa = np.array(pim) > 127
    M, P = fit(mcrop), fit(pa)
    return {'iou': round(bi, 3), 'камера': best, **sravnit_siluety(M, P, R)}


# ── итог ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def check(glb: str, photo_path: str | None, role: str | None = None, R: dict | None = None, name: str | None = None, dims_h_cm: float | None = None, card_params: dict | None = None) -> dict:
    R = R or rules()
    if R.get('enabled') is False:           # выключатель правила (приёмка 11.12): выключено — не «ok», а «не проверено»
        return {'итог': 'не проверено', 'причины': [], 'не_проверено': ['проверка формы выключена правилом (forma-check.json: enabled=false)'], 'версия': code_version(R)}
    V, F = load_mesh(glb)
    diag = float(np.linalg.norm(V.max(0) - V.min(0)))
    Vn, Fn = load_mesh(glb, skip_patch=True)           # оболочка без «заплатки» задней стенки — для дыр и островов
    Vw, Fw = weld(Vn, Fn, diag * R['weld_tol'])
    rep = {'вершин': int(len(V)), 'граней': int(len(F))}
    why = []
    unchecked = []                         # что проверить НЕ удалось: итог «не проверено», не «ok» (приёмка 11.12: пустая вырезка/нет фото/тело не измерено проходили молча)
    p = podlozhka(V, R['podlozhka'])
    if role in R['podlozhka'].get('skip_roles', []):        # у лампы широкий диск-основание — норма, не подложка
        p = dict(p, есть=False)
    rep['подложка'] = p
    if p.get('причина'):
        unchecked.append(f'подложка не проверена: {p["причина"]}')
    if p['есть']:
        why.append(f'подложка снизу: плита {p["ratio"]}× площади тела, толщина {p["толщина_доля_высоты"]} высоты')
    isl = islands(Vw, Fw, R['ostrova'])
    rep['острова'] = isl
    if isl['лишних']:
        why.append(f'лишние куски: {len(isl["лишних"])} (самый крупный {isl["лишних"][0]["граней"]} граней, {isl["лишних"][0]["габарит_доля"]} габарита)')
    hs = holes(Vw, Fw, R['dyry'], role, card_params)
    rep['дыры'] = hs
    if len(hs['крупные']) >= 1:
        why.append(f'дыры в оболочке: {len(hs["крупные"])} контуров ≥ {R["dyry"]["hole_min_size"]} габарита (крупнейший {hs["крупные"][0]["габарит_доля"]})')
    Ry = R.get('pryamo') or {}
    Rm = None                                  # поворот выпрямления (если сторож углов считал) — пропорции меряем по выпрямленным вершинам
    if Ry.get('enabled') and role not in Ry.get('skip_roles', []):        # сторож углов (T-20261211-rovno): сырая форма ровная, но повёрнута и наклонена; снимаем это и меряем углы — косая сама по себе форма дальше не идёт
        import forma_pryamo as FPY
        Rm, info = FPY.orientation(Vn, Fn)
        ang = FPY.angles(Vn @ Rm.T, Fn, Ry)
        rep['углы'] = dict(ang, снято=info)
        k_polu = info['наклон'] if info['доля_верха'] >= FPY.TOP_SHARE_MIN else None          # наклон верха до выпрямления = наклон к полу поставленной модели
        kind = FPY.role_kind(role, name, Ry)
        if kind in ('soft', 'eye') and not ang['круглое'] and (ang.get('перед_бок') is None or ang.get('перед_бок_по')):     # по типу, заранее (rules: soft_roles, eye_roles): это не «не проверено»
            rep['неприменимо'] = ['угол перед–бок: у мягкой мебели, стула и лампы боковых граней по природе нет']
        bad, unm = FPY.guard(ang, Ry, straightened=True, kind=kind, naklon_k_polu=k_polu)
        if bad and Ry.get('refuse'):
            why.extend(bad)
        elif bad:
            rep.setdefault('подсказки', []).extend(bad)
        unchecked.extend('углы: ' + u for u in unm)               # неизмеренный угол — «не проверено», не «ок» (приёмка 11.12)
        if info.get('глазом'):
            unchecked.append('углы: глазом: ' + info['глазом'])
    if photo_path and os.path.exists(photo_path):
        Vs, Fs = V, F
        if p['есть']:                     # плита растягивает рамку модели и даёт ложные «провалы» — силуэт считаем без неё (она уже названа огрехом)
            ycut = V[:, 1].min() + (p['толщина_доля_высоты'] + 0.015) * (V[:, 1].max() - V[:, 1].min())
            Fs = F[V[F][:, :, 1].mean(1) > ycut]
        s = silhouette_check(Vs, Fs, np.array(Image.open(photo_path).convert('RGBA')), siluet_pravila(R['siluet'], role))
        rep['силуэт'] = {k: v for k, v in s.items() if not k.startswith('_')}
        rep['_sil'] = s
        S = R['siluet']
        po_siluetu = []
        if 'iou_допуск' not in s:
            unchecked.append('силуэт не измерен: пустая вырезка фото или пустая модель (IoU 0,0)')
        if s.get('iou_допуск', 1) < S['iou_tol_min']:
            po_siluetu.append(f'силуэт не совпадает с фото: IoU с допуском {s.get("iou_допуск")} < {S["iou_tol_min"]} (IoU {s["iou"]})')
        miss_min = S.get('miss_min_soft', S['miss_min']) if role in S.get('soft_roles', []) else S['miss_min']   # у мягкой скруглённой мебели подгонка камеры даёт тонкие полоски по краю — порог выше
        if s.get('провал_макс_кусок', 0) >= miss_min:
            po_siluetu.append(f'в модели провал там, где в фото предмет: кусок {s["провал_макс_кусок"]} площади')
        if s.get('лишнее_макс_кусок', 0) >= S['extra_min']:
            po_siluetu.append(f'в модели лишнее вне силуэта фото: кусок {s["лишнее_макс_кусок"]} площади')
        if po_siluetu and tonkoe_glazom(s, S):
            unchecked.append('силуэт: глазом: тонкие трубки — ' + '; '.join(po_siluetu))
        else:
            why.extend(po_siluetu)
    Rr = R.get('rear') or {}
    if Rr.get('enabled') and role in Rr.get('roles', []):       # корпус без задней стенки (Орматек 576403): сзади видна изнанка — у закрытой мебели с задником такого нет
        cam_r = (rep.get('силуэт') or {}).get('камера')
        if cam_r is None:
            unchecked.append('задняя стенка: камера не подогнана по фото — сторону «зад» не определить')
        else:
            import forma_rear as FR
            zr = FR.defect(V, F, float(cam_r[0]), Rr)
            rep['задняя_стенка'] = zr
            if zr.get('не_проверено'):
                unchecked.append('задняя стенка: ' + zr['не_проверено'])
            elif zr['огрех']:
                if Rr.get('refuse'):
                    why.append(zr['причина'])
                else:
                    rep.setdefault('подсказки', []).append(zr['причина'])       # не отказ, пока замер даёт > 1 ложного (директор 11.12)
    Rp = R.get('prop') or {}
    if Rp.get('enabled') and role not in Rp.get('skip_roles', []):    # пропорции против карточки (диван Брера — глубокое «корыто» при ok): отношения глубина/длина и высота/длина
        import forma_prop as FPR
        pr = FPR.report(V @ Rm.T if Rm is not None else V, card_params, Rp, role)     # по выпрямленным вершинам (приёмка 11.12): наклон формы не раздувает высоту/глубину
        rep['пропорции'] = pr
        if pr.get('не_проверено'):
            unchecked.append('пропорции: ' + pr['не_проверено'])
        elif pr['огрех']:
            if Rp.get('refuse'):
                why.append(pr['причина'])
            else:
                rep.setdefault('подсказки', []).append(pr['причина'])
    if 'niche' in R:                         # глубина ниш (лучи вдоль фронта): считаем всегда, огрех — только там, где по типу на фото ниша
        import forma_niche as FN
        cam = (rep.get('силуэт') or {}).get('камера') or (0, 8)
        nr = FN.relief(glb, cam[0], R['niche'])
        nr['ждём_ниши'] = FN.expects_niches(role, name, R['niche'])
        rep['ниши'] = nr
        if nr['ждём_ниши'] and nr['ниши_доля'] < R['niche']['niche_min']:
            why.append(f'пустая коробка: ниши глубже {R["niche"]["niche_depth"]} габарита занимают {nr["ниши_доля"]} силуэта (< {R["niche"]["niche_min"]}), а по типу на фото ниши')
    if R.get('back', {}).get('enabled') and 'ниши' in rep:      # сквозная дыра в задней стенке шкафа/стеллажа (Дели): окно в проекции вдоль фронта, на фото стенка есть
        import forma_back as FB
        ph = np.array(Image.open(photo_path).convert('RGBA')) if photo_path and os.path.exists(photo_path) else None
        br = FB.defect(glb, (rep.get('силуэт') or {}).get('камера', (0, 8))[0], ph, rep['ниши']['ждём_ниши'], R['back'])
        rep['стенка'] = br
        if br.get('не_проверено'):
            unchecked.append(br['не_проверено'])
        if br['огрех']:
            why.append(f'дыра в задней стенке: сквозное окно {br["крупнейшее"]} силуэта (≥ {R["back"]["dyra_min"]}), на фото стенка целая — закрыть плоскостью (forma_back.py)')
    if R.get('flat', {}).get('enabled') and role in R['flat'].get('corpus_roles', []):   # рябь/вмятины на плоских гранях корпусной мебели (forma_flat); рифлёные фасады не считаются
        import forma_flat as FL
        fm = FL.measure(glb, (rep.get('силуэт') or {}).get('камера', (0, 8))[0], R['flat'])
        rep['грани'] = fm
        for p_ in fm['рябь']:
            kind = 'вмятины/волна' if p_['нормаль_мед°'] >= R['flat']['dent_med_deg'] else 'рябь'
            why.append(f'{kind} на плоской грани «{p_["сторона"]}»: нормали гуляют на {p_["нормаль_мед°"]}° (медиана; порог {R["flat"]["ryab_med_deg"]}°), грань {p_["доля_площади"]} площади — выровнять (forma_flat.py)')
    if R.get('soft', {}).get('enabled') and ((role or '').split() or [''])[0] in R['soft']['soft_roles']:      # диван/кресло: спинка есть, внутри не пусто (forma_soft; Мелоу)
        import forma_soft as FS
        if (rep.get('силуэт') or {}).get('iou_допуск') is None:
            unchecked.append('мягкая мебель: камера не подогнана по фото — спинку и пустоту внутри не проверить')
        else:
            sf = FS.defect(glb, rep['силуэт']['камера'][0], role, name, R['soft'], dims_h_cm)
            rep['спинка'] = sf
            if sf.get('не_проверено'):
                unchecked.append(sf['не_проверено'])
            if sf['огрех']:
                why.append(sf['причина'])
    if not (photo_path and os.path.exists(photo_path)):
        unchecked.append('нет фото-вырезки: силуэт против фото не сверён')
    rep['итог'] = 'огрех' if why else ('не проверено' if unchecked else 'ok')
    rep['причины'] = why
    rep['не_проверено'] = unchecked
    rep['версия'] = code_version(R)
    return rep


def render_color(glb: str, yaw: float, el: float, px: int = 512) -> np.ndarray:
    """Кадр модели без света: цвет грани = текстура в центре грани; от дальних к ближним. RGBA uint8 (фон прозрачный)."""
    import cv2
    import trimesh
    s = trimesh.load(glb, force='scene')
    geoms = [g for g in s.geometry.values() if hasattr(g, 'faces') and len(g.faces)]
    V = np.concatenate([g.vertices for g in geoms]).astype(np.float64)
    parts_f, parts_c, off = [], [], 0
    for g in geoms:
        F = np.asarray(g.faces)
        col = np.full((len(F), 3), 170, np.uint8)
        try:
            tex = np.array(g.visual.material.baseColorTexture.convert('RGB'))
            uv = np.asarray(g.visual.uv)[F].mean(1)
            hh, ww = tex.shape[:2]
            col = tex[np.clip(((1 - uv[:, 1]) * hh).astype(int), 0, hh - 1), np.clip((uv[:, 0] * ww).astype(int), 0, ww - 1)]
        except Exception:
            try:                              # без текстуры (заплатка задней стенки) — цвет материала
                col[:] = np.array(g.visual.material.baseColorFactor[:3], np.uint8)
            except Exception:
                pass
        parts_f.append(F + off)
        parts_c.append(col)
        off += len(g.vertices)
    F, C = np.concatenate(parts_f), np.concatenate(parts_c)
    xy, z = project(V, yaw, el, px)
    order = np.argsort(-z[F].mean(1))
    pts = np.round(xy[F[order]] * 16).astype(np.int32)
    C = C[order]
    img = np.zeros((px, px, 3), np.uint8)
    m = np.zeros((px, px), np.uint8)
    for k in range(len(order)):
        cv2.fillConvexPoly(img, pts[k], tuple(int(c) for c in C[k]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(m, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    return np.dstack([img, m])


def crop_box(rgba: np.ndarray, h: int) -> Image.Image:
    a = rgba[..., 3] > 0
    ys, xs = np.where(a)
    if len(ys) == 0:
        return Image.new('RGB', (h, h), (240, 244, 248))
    c = rgba[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    bg = Image.new('RGBA', (c.shape[1], c.shape[0]), (240, 244, 248, 255))
    bg.alpha_composite(Image.fromarray(c))
    im = bg.convert('RGB')
    return im.resize((max(1, int(im.width * h / im.height)), h))


def kadr(glb: str, photo_path: str, rep: dict, out: str) -> None:
    """Кадр «фото | модель (цвет, с камеры, подобранной по силуэту) | силуэт: провал красным, лишнее синим»."""
    h = 512
    s = rep.get('_sil')
    left = crop_box(np.array(Image.open(photo_path).convert('RGBA')), h)
    cam = (rep.get('силуэт') or {}).get('камера') or (0, 8)
    mid = crop_box(render_color(glb, cam[0], cam[1], 640), h)
    panels = [left, mid]
    try:                                     # кадр СО СВЕТОМ: ниши темнее, глубина видна (forma_niche.render_lit)
        import forma_niche as FN
        panels.append(crop_box(FN.render_lit(glb, cam[0], cam[1], 640), h))
    except Exception as e:  # noqa: BLE001 — кадр со светом не должен ронять проверку
        print(f'кадр со светом: {type(e).__name__}: {str(e)[:80]}', file=sys.stderr)
    if s and '_M' in s:
        M, miss, extra = s['_M'], s['_miss'], s['_extra']
        img = np.full(M.shape + (3,), 240, np.uint8)
        img[M] = (150, 150, 160)
        img[miss] = (230, 40, 40)
        img[extra] = (40, 80, 230)
        panels.append(Image.fromarray(img).resize((int(M.shape[1] * h / M.shape[0]), h)))
    w = Image.new('RGB', (sum(p.width for p in panels), h), (255, 255, 255))
    x = 0
    for p in panels:
        w.paste(p, (x, 0))
        x += p.width
    w.save(out, quality=88)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('glb')
    ap.add_argument('photo')
    ap.add_argument('--role', default=None)
    ap.add_argument('--name', default=None)
    ap.add_argument('--kadr', default=None)
    ap.add_argument('--dims-h', type=float, default=None, help='высота по каталогу, см: у низкой мягкой мебели (< back_min_h_cm) спинку не ждём')
    ap.add_argument('--params', default=None, help='JSON полей карточки («Размеры: … габаритная»): пропорции модели сверяются с карточкой; нет — «не проверено»')
    a = ap.parse_args(argv)
    rep = check(a.glb, a.photo, a.role, name=a.name, dims_h_cm=a.dims_h, card_params=json.loads(a.params) if a.params else None)
    if a.kadr:
        kadr(a.glb, a.photo, rep, a.kadr)
    rep.pop('_sil', None)
    print(json.dumps(rep, ensure_ascii=False))
    return {'ok': 0, 'огрех': 3, 'не проверено': 4}.get(rep['итог'], 3)      # 4 = не проверено: годным не считается


if __name__ == '__main__':
    sys.exit(main())
