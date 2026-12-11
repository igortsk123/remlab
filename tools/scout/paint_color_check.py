#!/usr/bin/env python3
"""Автопроверка ЦВЕТА готовых 3D-моделей (T-20261211-cvet-check, владелец: «конвейер сам ловит брак»; план `plans/paint-photo-fill-01.md`).

ЗАЧЕМ. Глаз директора ловил то, что автопроверка частей пропускала («проверки на часть: все в допуске» при видимом браке цвета): верх и низ пуфа разных цветов при одном цвете на фото,
серое непокрашенное место, розовый бок матраса. Здесь — отдельный разбор ИТОГОВОГО GLB: считаем цвет частей ПО МОДЕЛИ (текстура итогового GLB) и сверяем с фото.
Ничего не удаляет и не правит модель — пишет отчёт «проходит / брак + причина». Подключает его конвейер сам (файлы `parts_trial.py`/`konveyer.py` не трогаем).

ТРИ ПРОВЕРКИ (пороги — только `rules/paint-color-check.json`; ID товаров в коде нет):
  1. same_material — две части, которые на ФОТО одного цвета (ΔE фото ≤ photo_same_de), в МОДЕЛИ заметно разные (ΔE модели ≥ model_diff_de и больше фото на margin_de).
  2. color_excess  — цвет текстуры, которого НЕТ на фото (серое непокрашенное место, розовый бок, чёрный зад): масса цвета модели в радиусе radius_de против массы фото
                     в том же радиусе; сумма «лишнего» ≥ min_area_frac. Работает по всей модели, и по задней стороне, и без меток частей. Чистое белое при светлой фото — норма.
  3. part_vs_photo — цвет части в модели далёк от цвета ЭТОЙ части на фото (медиана ΔE > median_de или доля площади с ΔE > far_de выше far_frac).
Цвет сверяем БЕЗ СВЕТА: текстура базового цвета (albedo) итогового GLB в CIE L*a*b* (D65), фото — тоже в L*a*b*; вес разности светлоты `l_weight` (< 1: светлота на фото
зависит от света, оттенок и насыщенность — нет).

ВХОД (по одному товару, раскладка папки конвейера `konv/`): glb/<sku>.glb (итог; допускается сжатый meshopt — разжимаем gltfpack во временную папку), in/<sku>.glb (меш, на
котором стоят метки частей), parts/<sku>/{faces.npy,names.json} (метка части на грань меша in/), img/<sku>-f.jpg (фото), rec/<sku>.json (цвет частей на фото, `цвет.части[].фото_Lab`).
ВЫХОД: словарь `{sku, итог: 'проходит'|'брак'|'не измерено', причины: [...], части: {...}, пары: [...], чужой_цвет: {...}, пропущено?: [...]}` (+ json на диск через `--out`).
Метки частей не легли на меш (нет файла, на котором их ставили) — проверка 2 идёт без них, в отчёте `пропущено`.

  paint_color_check.py run <konv-папка> <sku> [--out dir]       один товар
  paint_color_check.py all <konv-папка> [--out dir]             все готовые GLB папки (glb/*.glb), каждый товар своим процессом (память ≈ 0,4 ГБ), таблица в stdout
Тесты на синтетике: tools/scout/tests/test_paint_color_check.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(HERE, 'rules', 'paint-color-check.json')
GLTFPACK = os.environ.get('GLTFPACK', os.path.expanduser('~/.local/bin/gltfpack'))


def load_rules(path: str | None = None) -> dict:
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


# ───────────────────────────── цвет ─────────────────────────────
_M = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
_WHITE = np.array([0.95047, 1.0, 1.08883])


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB uint8 (N,3) → CIE L*a*b* (D65), float (N,3)."""
    c = np.asarray(rgb, dtype=np.float64).reshape(-1, 3) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = lin @ _M.T / _WHITE
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def delta_e(a, b, l_weight: float = 1.0) -> np.ndarray:
    """Разность цвета в Lab (CIE76), светлота с весом `l_weight`: цвет без света — светлота на фото зависит от освещения."""
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    return np.sqrt((l_weight * d[..., 0]) ** 2 + d[..., 1] ** 2 + d[..., 2] ** 2)


def chroma(lab: np.ndarray) -> np.ndarray:
    return np.hypot(lab[..., 1], lab[..., 2])


def wmedian(x: np.ndarray, w: np.ndarray) -> float:
    o = np.argsort(x)
    cw = np.cumsum(w[o])
    return float(x[o][min(int(np.searchsorted(cw, cw[-1] / 2)), len(x) - 1)])


def wmedian_lab(lab: np.ndarray, w: np.ndarray) -> list[float]:
    return [round(wmedian(lab[:, i], w), 2) for i in range(3)]


# ───────────────────────────── итоговый GLB ─────────────────────────────
def _glb_json(path: str) -> dict:
    import struct
    with open(path, 'rb') as f:
        h = f.read(20)
        n = struct.unpack('<I', h[12:16])[0]
        return json.loads(f.read(n))


def _texture_transform(js: dict) -> tuple[list[float], list[float]]:
    try:
        bt = js['materials'][0]['pbrMetallicRoughness']['baseColorTexture']
        t = bt.get('extensions', {}).get('KHR_texture_transform', {})
        return list(t.get('scale', [1.0, 1.0])), list(t.get('offset', [0.0, 0.0]))
    except (KeyError, IndexError, TypeError):
        return [1.0, 1.0], [0.0, 0.0]


def load_final(glb: str, tmp: str) -> dict:
    """Итоговый GLB → {'verts' (мир), 'faces', 'uv' (glTF: v вниз, с KHR_texture_transform), 'tex' RGB uint8}. Сжатый meshopt разжимаем gltfpack (во временной папке)."""
    import trimesh
    js = _glb_json(glb)
    scale, offset = _texture_transform(js)
    src = glb
    if 'EXT_meshopt_compression' in (js.get('extensionsUsed') or []):
        exe = GLTFPACK if os.path.exists(GLTFPACK) else None
        if exe is None:
            raise RuntimeError('нет gltfpack: сжатый GLB не разжать')
        src = os.path.join(tmp, 'dec.glb')
        r = subprocess.run([exe, '-i', glb, '-o', src, '-noq', '-kn', '-km'], capture_output=True, text=True, timeout=300)
        if r.returncode != 0 or not os.path.exists(src):
            raise RuntimeError('gltfpack: ' + (r.stderr or r.stdout)[-200:])
    sc = trimesh.load(src, force='scene', process=False)
    parts = sc.dump(concatenate=False)
    v, f, uv, off = [], [], [], 0
    tex = None
    for g in parts:
        v.append(np.asarray(g.vertices))
        f.append(np.asarray(g.faces) + off)
        off += len(g.vertices)
        u = np.asarray(g.visual.uv, dtype=np.float64).copy()
        uv.append(u)
        if tex is None and getattr(g.visual.material, 'baseColorTexture', None) is not None:
            tex = np.asarray(g.visual.material.baseColorTexture.convert('RGB'))
    if tex is None:
        raise RuntimeError('у итогового GLB нет текстуры цвета')
    uv = np.concatenate(uv)
    raw = np.stack([uv[:, 0], 1.0 - uv[:, 1]], axis=1)          # trimesh переворачивает v при чтении — возвращаем глTF-порядок (v вниз)
    raw = raw * np.array(scale) + np.array(offset)
    return {'verts': np.concatenate(v), 'faces': np.concatenate(f), 'uv': raw, 'tex': tex}


def face_colors(m: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Цвет текстуры в центре каждой грани → (Lab (F,3), площадь (F), центр (F,3))."""
    f, v, uv, tex = m['faces'], m['verts'], m['uv'], m['tex']
    h, w = tex.shape[:2]
    cuv = uv[f].mean(axis=1)
    x = np.clip((cuv[:, 0] % 1.0) * w, 0, w - 1).astype(int)
    y = np.clip((cuv[:, 1] % 1.0) * h, 0, h - 1).astype(int)
    lab = srgb_to_lab(tex[y, x])
    p = v[f]
    area = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return lab, area, p.mean(axis=1)


# ───────────────────────────── части ─────────────────────────────
def label_faces(centers: np.ndarray, labeled_glbs: list[str], faces_npy: str) -> np.ndarray:
    """Метка части на грань итога: ближайшая по центру грань меша, на котором стоят метки (оба — в одной системе координат).
    Меш меток — первый из `labeled_glbs`, у которого число граней = числу меток (метки ставили на форму, у части товаров её копия лежит не в `in/`)."""
    import trimesh
    from scipy.spatial import cKDTree
    lab = np.load(faces_npy)
    seen = []
    for path in labeled_glbs:
        if not path or not os.path.exists(path):
            continue
        g = trimesh.load(path, force='scene', process=False).to_geometry()
        if len(g.faces) == len(lab):
            c = np.asarray(g.vertices)[np.asarray(g.faces)].mean(axis=1)
            _, idx = cKDTree(c).query(centers)
            return lab[idx]
        seen.append(len(g.faces))
    raise RuntimeError('нет меша меток: граней у кандидатов %s, меток %d' % (seen or 'нет файлов', len(lab)))


# ───────────────────────────── фото ─────────────────────────────
def photo_lab(path: str, rules: dict) -> np.ndarray:
    """Цвета предмета на фото (Lab, (N,3)): фон — медиана рамки, предмет — всё, что от фона отличается."""
    from PIL import Image
    from scipy import ndimage
    p = rules['photo']
    im = np.asarray(Image.open(path).convert('RGB')).astype(np.float64)
    b = max(2, int(p['border_px']))
    ring = np.concatenate([im[:b].reshape(-1, 3), im[-b:].reshape(-1, 3), im[:, :b].reshape(-1, 3), im[:, -b:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    fg = np.linalg.norm(im - bg, axis=2) > p['bg_dist']
    if int(p.get('close_px', 0)) > 0:                         # светлый предмет на светлом фоне: контур есть, середина «как фон» — замыкаем контур и заливаем (0 — не заливать)
        fg = ndimage.binary_fill_holes(ndimage.binary_closing(fg, iterations=int(p['close_px'])))
    fg = ndimage.binary_erosion(fg, iterations=int(p['erode_px']))
    px = im[fg]
    if len(px) < p['min_fg_px']:
        return np.zeros((0, 3))
    return srgb_to_lab(px.astype(np.uint8))


def color_excess(lab: np.ndarray, area: np.ndarray, photo_px: np.ndarray, rules: dict) -> tuple[np.ndarray, np.ndarray]:
    """Цвета модели, которых на фото нет или их на фото заметно меньше, чем в модели.

    Цвета модели складываем в клетки `cell` (Lab). Для цвета клетки: M — доля площади модели в радиусе `radius_de` (ΔE со взвешенной светлотой), P — доля предмета на фото в том же радиусе.
    Вес «лишнего» у граней клетки = 1 − ratio·P/M (не меньше 0, не больше 1): цвет, занимающий на модели не больше `ratio`-кратной доли того, что на фото, — норма
    (задний бок фото не видит, нужен запас). Возвращает (лишнее на грань в долях площади модели, «чужой» признак на грань: вес ≥ 0,5)."""
    from scipy.spatial import cKDTree
    c = rules['color_excess']
    lw = c.get('l_weight', rules['l_weight'])
    tot = float(area.sum()) or 1.0
    w = np.array([lw, 1.0, 1.0])
    step = max(1, len(photo_px) // int(c['photo_sample']))
    tp = cKDTree(photo_px[::step] * w)
    n_ph = float(len(photo_px[::step]))
    key = np.floor(lab / c['cell']).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.ravel()
    a = np.bincount(inv, weights=area)
    m = a / tot
    cen = np.stack([np.bincount(inv, weights=area * lab[:, k]) / np.maximum(a, 1e-12) for k in range(3)], axis=1)
    r = float(c['radius_de'])
    p_ph = np.asarray(tp.query_ball_point(cen * w, r=r, return_length=True), dtype=np.float64) / n_ph
    tm = cKDTree(cen * w)
    m_near = np.array([m[nb].sum() for nb in tm.query_ball_point(cen * w, r=r)])
    wgt = np.clip(1.0 - c['ratio'] * p_ph / np.maximum(m_near, 1e-12), 0.0, 1.0)[inv]
    # Брак цвета — связное цветовое пятно (серый бок, розовая полоса). Россыпь мелких «чужих» цветов (книги, вазы, узор) — шум занятой фотографии: берём только скопления цветов
    # (клетки с лишним, связанные друг с другом в радиусе `radius_de`), у которых сумма лишнего не меньше `min_cluster_frac`.
    bins_ex = np.bincount(inv, weights=area / tot * wgt)
    cand = np.where(np.bincount(inv, weights=wgt * area) / np.maximum(a, 1e-12) > 0.05)[0]
    keep = np.zeros(len(a), dtype=bool)
    if len(cand):
        import scipy.sparse as sp
        from scipy.sparse.csgraph import connected_components
        sub = cKDTree(cen[cand] * w)
        pairs = sub.query_pairs(r=r, output_type='ndarray')
        g = sp.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(cand), len(cand)))
        _, comp = connected_components(g, directed=False)
        tot_by = np.bincount(comp, weights=bins_ex[cand])
        peak_by = np.zeros(comp.max() + 1)
        np.maximum.at(peak_by, comp, bins_ex[cand])                 # самая «тяжёлая» клетка скопления: у брака есть ядро, у россыпи — одни крошки
        keep[cand] = (tot_by[comp] >= c['min_cluster_frac']) & (peak_by[comp] >= c['min_peak_frac'])
    wgt = np.where(keep[inv], wgt, 0.0)
    # белое на светлой фото: светлота белого на фото зависит от света (тень, ракурс), у модели текстура — чистая белая; это не брак цвета
    ph_white = float(np.mean((photo_px[:, 0] >= c['white_photo_l_min']) & (chroma(photo_px) <= c['white_photo_chroma_max'])))
    if ph_white >= c['white_photo_frac_min']:
        wgt = np.where((lab[:, 0] >= c['white_model_l_min']) & (chroma(lab) <= c['white_model_chroma_max']), 0.0, wgt)
    return area / tot * wgt, wgt >= 0.5


# ───────────────────────────── разбор ─────────────────────────────
def measure(final: dict, labels: np.ndarray, names: dict, rec_parts: dict, photo_px: np.ndarray, rules: dict) -> dict:
    """Числа по товару (без вердикта): части (цвет в модели / на фото / ΔE), пары частей, серое пятно."""
    lab, area, centers = face_colors(final)
    lw = rules['l_weight']
    tot = float(area.sum()) or 1.0
    by_name: dict[str, np.ndarray] = {}
    for pid in np.unique(labels):
        nm = names.get(str(int(pid)), 'part%d' % int(pid))
        by_name[nm] = (by_name[nm] | (labels == pid)) if nm in by_name else (labels == pid)
    parts = {}
    for nm, msk in by_name.items():
        a = area[msk]
        if not len(a) or a.sum() <= 0:
            continue
        ml = np.array(wmedian_lab(lab[msk], a))
        rec = rec_parts.get(nm) or {}
        pl = rec.get('фото_Lab')
        d = {'доля_площади': round(float(a.sum()) / tot, 3), 'модель_Lab': ml.tolist(), 'граней': int(msk.sum())}
        if pl and (rec.get('голосов') or 0) >= rules['part']['min_votes']:
            pl = np.array(pl, dtype=np.float64)
            de = delta_e(lab[msk], pl, lw)
            d['фото_Lab'] = pl.tolist()
            d['ΔE_медианы'] = round(float(delta_e(ml, pl, lw)), 2)
            d['доля_далёких'] = round(float(a[de > rules['part_vs_photo']['far_de']].sum() / a.sum()), 3)
        parts[nm] = d
    names_ph = [k for k, v in parts.items() if 'фото_Lab' in v and v['доля_площади'] >= rules['part']['min_area_frac']]
    pairs = []
    for i, p in enumerate(names_ph):
        for q in names_ph[i + 1:]:
            lw_pair = rules['same_material'].get('l_weight', lw)      # «верх светлее низа» — это и есть брак: светлоту считаем полностью
            dp = float(delta_e(np.array(parts[p]['фото_Lab']), np.array(parts[q]['фото_Lab']), lw_pair))
            dm = float(delta_e(np.array(parts[p]['модель_Lab']), np.array(parts[q]['модель_Lab']), lw_pair))
            pairs.append({'части': [p, q], 'ΔE_фото': round(dp, 2), 'ΔE_модель': round(dm, 2)})
    ce = {'доля_площади': 0.0, 'na': True}
    if len(photo_px):
        ex, alien = color_excess(lab, area, photo_px, rules)
        ce = {'доля_площади': round(float(ex.sum()), 4), 'na': False}
        if alien.any():
            ce['цвет_Lab'] = wmedian_lab(lab[alien], area[alien])
            ce['серый'] = bool(chroma(np.array(ce['цвет_Lab'])) <= rules['color_excess']['grey_chroma_max'])
            sel = [(nm, float(ex[m].sum())) for nm, m in by_name.items()]
            ce['по_частям'] = {nm: round(v, 4) for nm, v in sorted(sel, key=lambda t: -t[1]) if v > 0.0005}
    return {'части': parts, 'пары': pairs, 'чужой_цвет': ce}


def verdict(meas: dict, rules: dict) -> dict:
    """Числа + пороги → итог и причины (по-русски). Нет ни одной измеримой проверки — «не измерено», не «проходит»."""
    why = []
    r1, r2, r3 = rules['same_material'], rules['color_excess'], rules['part_vs_photo']
    for pr in meas['пары']:
        if pr['ΔE_фото'] <= r1['photo_same_de'] and pr['ΔE_модель'] >= r1['model_diff_de'] and pr['ΔE_модель'] - pr['ΔE_фото'] >= r1['margin_de']:
            why.append({'проверка': 'same_material', 'части': pr['части'], 'причина': 'части %s и %s на фото одного цвета (ΔE %.1f), в модели разные (ΔE %.1f)' % (pr['части'][0], pr['части'][1], pr['ΔE_фото'], pr['ΔE_модель']), **pr})
    g = meas['чужой_цвет']
    if not g.get('na') and g['доля_площади'] >= r2['min_area_frac']:
        what = 'серое непокрашенное место' if g.get('серый') else 'цвет'
        why.append({'проверка': 'color_excess', 'причина': '%s, которого нет на фото (в том числе сзади): %.1f %% площади (%s)' % (what, 100 * g['доля_площади'], ', '.join('%s %.1f %%' % (k, 100 * v) for k, v in list(g.get('по_частям', {}).items())[:3])), **g})
    n_meas = 0
    for nm, p in meas['части'].items():
        if 'ΔE_медианы' not in p or p['доля_площади'] < rules['part']['min_area_frac']:
            continue
        n_meas += 1
        if p['ΔE_медианы'] > r3['median_de'] or p['доля_далёких'] > r3['far_frac']:
            why.append({'проверка': 'part_vs_photo', 'часть': nm, 'причина': 'часть %s: цвет в модели далёк от цвета на фото (ΔE медианы %.1f, далёких %.0f %% площади)' % (nm, p['ΔE_медианы'], 100 * p['доля_далёких']), 'ΔE_медианы': p['ΔE_медианы'], 'доля_далёких': p['доля_далёких']})
    if why:
        return {'итог': 'брак', 'причины': why}
    if n_meas == 0 and meas['чужой_цвет'].get('na'):
        return {'итог': 'не измерено', 'причины': [{'проверка': 'все', 'причина': 'нет ни цвета частей на фото, ни самого фото'}]}
    return {'итог': 'проходит', 'причины': []}


def _read_json(p: str):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def check_sku(konv: str, sku: str, rules: dict | None = None) -> dict:
    """Один товар папки конвейера `konv/` → отчёт."""
    rules = rules or load_rules()
    out = {'sku': sku}
    try:
        photo = os.path.join(konv, 'img', sku + '-f.jpg')
        rec = _read_json(os.path.join(konv, 'rec', sku + '.json')) if os.path.exists(os.path.join(konv, 'rec', sku + '.json')) else {}
        rec_parts = {p['часть']: p for p in (rec.get('цвет') or {}).get('части', [])}
        names = _read_json(os.path.join(konv, 'parts', sku, 'names.json'))
        with tempfile.TemporaryDirectory(prefix='cvet-check-') as tmp:
            final = load_final(os.path.join(konv, 'glb', sku + '.glb'), tmp)
            _, _, centers = face_colors(final)
            skipped = []
            try:
                labels = label_faces(centers, [os.path.join(konv, 'in', sku + '.glb'), (rec.get('форма') or {}).get('glb')], os.path.join(konv, 'parts', sku, 'faces.npy'))
            except Exception as e:  # noqa: BLE001 — метки не легли на меш: «чужой цвет» (проверка 2) от меток не зависит, проверки по частям пропускаем и говорим об этом
                labels = np.zeros(len(centers), dtype=np.int64)
                names, rec_parts = {'0': 'всё'}, {}
                skipped = ['проверки по частям (1, 3) пропущены: %s' % str(e)[:140]]
            px = photo_lab(photo, rules) if os.path.exists(photo) else np.zeros((0, 3))
            meas = measure(final, labels, names, rec_parts, px, rules)
        out.update(verdict(meas, rules))
        if skipped:
            out['пропущено'] = skipped
        out.update({'части': meas['части'], 'пары': meas['пары'], 'чужой_цвет': meas['чужой_цвет']})
    except Exception as e:  # noqa: BLE001 — отчёт, не падение: «не измерено» с причиной
        out.update({'итог': 'не измерено', 'причины': [{'проверка': 'вход', 'причина': '%s: %s' % (type(e).__name__, str(e)[:200])}]})
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ('run', 'all'):
        print(__doc__)
        return 2
    konv = argv[1]
    outd = argv[argv.index('--out') + 1] if '--out' in argv else None
    skus = [argv[2]] if argv[0] == 'run' else sorted(f[:-4] for f in os.listdir(os.path.join(konv, 'glb')) if f.endswith('.glb') and not f.endswith('.tmp.glb'))
    rules = load_rules()
    tmp_out = None
    if argv[0] == 'all' and not outd:
        tmp_out = tempfile.TemporaryDirectory(prefix='cvet-check-out-')
        outd = tmp_out.name
    if outd:
        os.makedirs(outd, exist_ok=True)
    for s in skus:
        if argv[0] == 'all':
            # каждый товар — своим процессом: память не копится от товара к товару (пик одного товара ≈ 0,4 ГБ; одним процессом за 20 товаров рос до 9 ГБ)
            subprocess.run([sys.executable, '-W', 'ignore', os.path.abspath(__file__), 'run', konv, s, '--out', outd], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p = os.path.join(outd, s + '.json')
            r = _read_json(p) if os.path.exists(p) else {'итог': 'не измерено', 'причины': [{'проверка': 'вход', 'причина': 'процесс разбора товара упал без отчёта'}]}
        else:
            r = check_sku(konv, s, rules)
            if outd:
                with open(os.path.join(outd, s + '.json'), 'w', encoding='utf-8') as f:
                    json.dump(r, f, ensure_ascii=False, indent=1)
        print('%-34s %-12s %s' % (s, r['итог'], '; '.join(x['причина'] for x in r['причины'])[:200]), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
