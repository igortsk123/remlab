"""Синтетический стенд толщины стен с ТОЧНЫМ ответом (T-20261130-tolshchina-po-pikselyam; ответ советника 129 п.2, 131).
Рисуем свои листы из готовых планов агента: толщины назначаем сами и записываем как правду. 4 вида рисовки × масштаб × порча.
Листы НЕ хранятся в репозитории (test_no_frozen_sheets_in_repo): здесь только генератор, seed — в аргументах. Агенту стенд не даём.

  render(plan, stil, s, truth, seed, ...) → серый лист uint8 (px = x_см·s + tx)
  portit(img, kak, seed) → лист после порчи (stretch | rot | blur | jpeg | tilt, можно списком)
Правда: толщина стены — расстояние между её НАРУЖНЫМИ краями (у контурной и штриховки перо рисуется ВНУТРИ границы стены, чтобы наружный край не уходил)."""
import math
import random

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon, MultiPolygon, box
from shapely.ops import unary_union
from shapely import affinity

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
PAPER, INK, GRAY = 245, 20, 170
STILI = ('zalivka', 'seraya', 'kontur', 'shtrihovka')
EXT_T = (0.25, 0.30, 0.40)
INT_T = (0.08, 0.12, 0.15)


def istina(plan, seed):
    """{id стены: толщина, м} по виду стены, одна на вид в плане (как у настоящих планов) + «грязные» (параллельные рядом, склеятся)."""
    rnd = random.Random(seed)
    te, ti = rnd.choice(EXT_T), rnd.choice(INT_T)
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    truth, geo = {}, {}
    for lv in plan['levels']:
        for w in lv.get('walls') or []:
            truth[w['id']] = te if w.get('kind') == 'exterior' else ti
            geo[w['id']] = (np.array(w['from'], float) * k, np.array(w['to'], float) * k)
    dirty = set()
    ids = list(geo)
    for i, a in enumerate(ids):
        A, B = geo[a]
        da = (B - A) / max(float(np.hypot(*(B - A))), 1e-9)
        for b in ids[i + 1:]:
            C, D = geo[b]
            db = (D - C) / max(float(np.hypot(*(D - C))), 1e-9)
            if abs(float(da @ db)) < math.cos(math.radians(10)):
                continue
            nrm = np.array([-da[1], da[0]])
            dist = abs(float((C - A) @ nrm))
            t1, t2 = sorted((float((C - A) @ da), float((D - A) @ da)))
            over = min(float((B - A) @ da), t2) - max(0.0, t1)
            if over > 30 and 1.0 < dist < 100 * (truth[a] + truth[b]) / 2 + 25:
                dirty.update((a, b))
    return truth, dirty


def _poly_mask(geom, shape, topx):
    m = np.zeros(shape, np.uint8)
    polys = [geom] if geom.geom_type == 'Polygon' else list(getattr(geom, 'geoms', []))
    for p in polys:
        if p.geom_type != 'Polygon' or p.is_empty:
            continue
        cv2.fillPoly(m, [np.round(topx(np.array(p.exterior.coords))).astype(np.int32)], 1)
        for h in p.interiors:
            cv2.fillPoly(m, [np.round(topx(np.array(h.coords))).astype(np.int32)], 0)
    return m.astype(bool)


def render(plan, stil, s, truth, seed, tx=60.0, ty=60.0, kontur_pen=2, shtrih_kontur=True):
    """Рисует лист плана: → (img uint8, (W, H)). Стены — прямоугольники ось±t/2, удлинённые на t/2 (углы сходятся), проёмы — белые разрывы."""
    rnd = random.Random(seed)
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    parts, gaps, texts, arcs = [], [], [], []
    for lv in plan['levels']:
        ws = {w['id']: w for w in lv.get('walls') or []}
        for w in ws.values():
            t = truth[w['id']] * 100.0
            A, B = np.array(w['from'], float) * k, np.array(w['to'], float) * k
            d = (B - A) / max(float(np.hypot(*(B - A))), 1e-9)
            parts.append(LineString([A - d * t / 2, B + d * t / 2]).buffer(t / 2, cap_style='flat'))
        for o in lv.get('openings') or []:
            w = ws.get(o.get('wall'))
            if w is None or o.get('offset') is None or o.get('width') is None:
                continue
            t = truth[w['id']] * 100.0
            A, B = np.array(w['from'], float) * k, np.array(w['to'], float) * k
            L = float(np.hypot(*(B - A)))
            d = (B - A) / max(L, 1e-9)
            n = np.array([-d[1], d[0]])
            o0, o1 = float(o['offset']) * k, (float(o['offset']) + float(o['width'])) * k
            c = [A + d * o0 + n * (t / 2 + 3), A + d * o1 + n * (t / 2 + 3), A + d * o1 - n * (t / 2 + 3), A + d * o0 - n * (t / 2 + 3)]
            gaps.append(Polygon(c))
            if o.get('type') == 'door':
                arcs.append((A + d * o0, float(o1 - o0), math.degrees(math.atan2(d[1], d[0]))))
        for r in lv.get('rooms') or []:
            pts = np.array(r['polygon'], float) * k
            texts.append((pts.mean(0), '%.1f' % (abs(Polygon(pts).area) / 1e4)))
    poly = unary_union(parts)
    if gaps:
        poly = poly.difference(unary_union(gaps))
    x0, y0, x1, y1 = poly.bounds
    W, H = int((x1 - x0 + 120) * s + 2 * tx), int((y1 - y0 + 120) * s + 2 * ty)
    # tx, ty — сдвиг начала координат плана; план приведён так, чтобы x0,y0 попали на (tx+60 s)
    ox, oy = tx - (x0 - 60) * s, ty - (y0 - 60) * s

    def topx(P):
        return np.asarray(P, float) * s + [ox, oy]
    img = np.full((H, W), PAPER, np.uint8)
    mask = _poly_mask(poly, (H, W), topx)
    pen = max(1, int(kontur_pen))
    if stil == 'zalivka':
        img[mask] = INK
    elif stil == 'seraya':
        img[mask] = GRAY
    else:
        img[mask] = INK
        inner = _poly_mask(poly.buffer(-pen / s, join_style='mitre'), (H, W), topx)
        if stil == 'kontur':
            img[inner] = PAPER
        else:
            h = max(3, int(round(4 * s)))
            yy, xx = np.mgrid[0:H, 0:W]
            pat = ((xx + yy) % h) < max(1, int(round(h / 3)))
            if shtrih_kontur:
                img[inner] = PAPER
                img[inner & pat] = INK
            else:
                img[mask] = PAPER
                img[mask & pat] = INK
    # шум: подписи площадей, дуги дверей, мебель тонкими серыми линиями
    for (cx, cy), tt in texts:
        p = topx([[cx, cy]])[0]
        cv2.putText(img, tt, (int(p[0] - 14 * s), int(p[1])), cv2.FONT_HERSHEY_SIMPLEX, 0.35 * max(s, 0.8) + 0.2, 60, 1, cv2.LINE_AA)
    for (pt, rad, ang) in arcs:
        p = topx([pt])[0]
        cv2.ellipse(img, (int(p[0]), int(p[1])), (int(rad * s), int(rad * s)), 0, ang, ang + 90, 90, 1, cv2.LINE_AA)
    return img, (W, H), (ox, oy)


def portit(img, kak, seed):
    """порча листа: kak — список из stretch | rot | blur | jpeg | tilt (jpeg возвращает уже сжатый-разжатый лист)."""
    rnd = random.Random(seed)
    out = img
    H, W = out.shape
    for k in kak:
        if k == 'stretch':
            f = 1.0 + rnd.choice((-1, 1)) * rnd.uniform(0.01, 0.03)
            out = cv2.resize(out, (int(W * f), H), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
        elif k == 'rot':
            a = rnd.choice((-1, 1)) * rnd.uniform(0.5, 2.0)
            Hh, Ww = out.shape
            M = cv2.getRotationMatrix2D((Ww / 2, Hh / 2), a, 1.0)
            out = cv2.warpAffine(out, M, (Ww, Hh), flags=cv2.INTER_LINEAR, borderValue=PAPER)
        elif k == 'blur':
            out = cv2.GaussianBlur(out, (0, 0), rnd.uniform(1.0, 2.0))
        elif k == 'jpeg':
            ok, buf = cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, rnd.randint(40, 70)])
            out = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
        elif k == 'tilt':
            Hh, Ww = out.shape
            d = rnd.uniform(0.01, 0.03)
            src = np.float32([[0, 0], [Ww, 0], [Ww, Hh], [0, Hh]])
            dst = np.float32([[Ww * d, Hh * d * rnd.random()], [Ww * (1 - d * rnd.random()), 0], [Ww, Hh * (1 - d)], [0, Hh]])
            out = cv2.warpPerspective(out, cv2.getPerspectiveTransform(src, dst), (Ww, Hh), borderValue=PAPER)
    return out


def vozmushchenie(plan, seed, sm=5.0):
    """Ось стен плана сдвигаем на ±sm см (агент так ошибается) — это план для привязки и замера; рисуем по точному."""
    rnd = random.Random(seed)
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    import copy
    p = copy.deepcopy(plan)
    for lv in p['levels']:
        for w in lv.get('walls') or []:
            for key in ('from', 'to'):
                w[key] = [w[key][0] + rnd.uniform(-sm, sm) / k, w[key][1] + rnd.uniform(-sm, sm) / k]
    return p


def naive_width_px(img, pa, pb, s):
    """Наивная мерка (ловушка контура): медиана ширины тёмного куска у оси. На контурной стене это перо, не стена."""
    from tolshchina import poloska, _runs
    r = poloska(img, pa, pb, max(8, int(0.6 * 100 * s)))
    if r is None:
        return None
    S, inside = r
    half = (S.shape[0] - 1) // 2
    lvl = float(np.percentile(S, 95)) * 0.5
    ws = []
    for j in range(0, S.shape[1], max(1, int(5 * s))):
        runs = _runs(S[:, j] < lvl)
        if runs:
            a, b = min(runs, key=lambda r: abs((r[0] + r[1]) / 2 - half))
            ws.append(b - a + 1)
    return float(np.median(ws)) if ws else None
