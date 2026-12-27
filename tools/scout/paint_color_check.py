#!/usr/bin/env python3
"""Автопроверка ЦВЕТА готовых 3D-моделей (T-20261211-cvet-check, владелец: «конвейер сам ловит брак»; план `plans/paint-photo-fill-01.md`).

ЗАЧЕМ. Глаз директора ловил то, что автопроверка частей пропускала («проверки на часть: все в допуске» при видимом браке цвета): верх и низ пуфа разных цветов при одном цвете на фото,
серое непокрашенное место, розовый бок матраса. Здесь — отдельный разбор ИТОГОВОГО GLB: считаем цвет частей ПО МОДЕЛИ (текстура итогового GLB) и сверяем с фото.
Ничего не удаляет и не правит модель — пишет отчёт «проходит / брак + причина». Подключает его конвейер сам (файлы `parts_trial.py`/`konveyer.py` не трогаем).

ТРИ ПРОВЕРКИ (пороги — только `rules/paint-color-check.json`; ID товаров в коде нет):
  1. same_material — две части, которые на ФОТО одного цвета (ΔE фото ≤ photo_same_de), в МОДЕЛИ заметно разные (ΔE модели ≥ model_diff_de и больше фото на margin_de).
  (невидимое) почти чёрное там, где фото не видит (тыл, дальний бок, дно над полом), в 2 и 2б не сверяем (`color_excess.nevidimoe`); серое и цветное — всюду; у висящего — всё.
  2. color_excess  — цвет текстуры, которого НЕТ на фото (серое непокрашенное место, розовый бок, чёрный зад): масса цвета модели в радиусе radius_de против массы фото
                     в том же радиусе; сумма «лишнего» ≥ min_area_frac. Работает по всей модели, и по задней стороне, и без меток частей. Чистое белое при светлой фото — норма.
  3. part_vs_photo — цвет части в модели далёк от цвета ЭТОЙ части на фото (медиана ΔE > median_de или доля площади с ΔE > far_de выше far_frac).
Цвет сверяем БЕЗ СВЕТА: текстура базового цвета (albedo) итогового GLB в CIE L*a*b* (D65), фото — тоже в L*a*b*; вес разности светлоты `l_weight` (< 1: светлота на фото
зависит от света, оттенок и насыщенность — нет).

ВХОД (по одному товару, раскладка папки конвейера `konv/`): glb/<sku>.glb (итог; допускается сжатый meshopt — разжимаем gltfpack во временную папку), in/<sku>.glb (меш, на
котором стоят метки частей), parts/<sku>/{faces.npy,names.json} (метка части на грань меша in/), img/<sku>-f.jpg (фото), rec/<sku>.json (цвет частей на фото, `цвет.части[].фото_Lab`).
  (2б) color_missing — обратная к 2: цвет, который есть на фото (хроматический: дерево, красное…), а в модели его нет (белая непокрашенная модель при фото с деревом). Белое у модели
                     прощается не больше доли белого/нейтрального на фото, и только если фото вообще достигает белого (серый диван без светлых мест — не белый).
ВЫХОД: словарь `{sku, итог: 'проходит'|'проверено частично'|'брак'|'не измерено', причины: [...], измерено: {части: доля площади, чужой_цвет, нет_в_модели}, части, пары, чужой_цвет, нет_в_модели,
покрытие, пропущено?}` (+ json на диск через `--out`). «Проходит» — только когда метки легли, цвет на фото известен у частей ≥ cover.min_parts_frac площади, предмет на фото выделился и
стекла/зеркал нет; иначе «проверено частично» с долей измеренной площади (видна в таблице `all` и в json). Тёмное (L < dark.l_below) сверяется мягче по светлоте и оттенку;
части «стекло/зеркало» (exclude_parts.words) не считаются, но помечаются. Проверка только помечает «посмотреть глазом», перекраску не запускает.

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


def lab_w(lab, l_weight: float, dark_l: float | None = None, dark_weight: float | None = None, ab_weight: float = 1.0, ab_ramp: float = 15.0) -> np.ndarray:
    """Lab с весом светлоты: L' = l_weight·L; у тёмного (L < dark_l) вес мягче — dark_weight (в тёмном блик и свет на фото меняют L сильнее всего). Кусочно-линейно, непрерывно.
    Оттенок в тени тоже шумит (JPEG, тень на фото): у тёмного a, b умножаем на ab_weight, к нормальному весу 1 — плавно на ab_ramp единицах светлоты выше dark_l."""
    x = np.array(lab, dtype=np.float64, copy=True)
    L = x[..., 0].copy()
    if dark_l is not None and dark_weight is not None:
        x[..., 0] = np.where(L < dark_l, dark_weight * L + (l_weight - dark_weight) * dark_l, l_weight * L)
        if ab_weight != 1.0:
            f = ab_weight + (1.0 - ab_weight) * np.clip((L - dark_l) / max(ab_ramp, 1e-9), 0.0, 1.0)
            x[..., 1] *= f
            x[..., 2] *= f
    else:
        x[..., 0] = l_weight * L
    return x


def delta_e(a, b, l_weight: float = 1.0, dark_l: float | None = None, dark_weight: float | None = None) -> np.ndarray:
    """Разность цвета в Lab (CIE76), светлота с весом `l_weight` (цвет без света — светлота на фото зависит от освещения), у тёмного — мягче (`dark_*`)."""
    return np.linalg.norm(lab_w(a, l_weight, dark_l, dark_weight) - lab_w(b, l_weight, dark_l, dark_weight), axis=-1)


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


def _material_transforms(js: dict) -> list[tuple[str, list[float], list[float]]]:
    """По каждому материалу GLB: (имя, scale, offset) из KHR_texture_transform базового цвета (нет — единичное)."""
    out = []
    for m in js.get('materials') or []:
        try:
            t = m['pbrMetallicRoughness']['baseColorTexture'].get('extensions', {}).get('KHR_texture_transform', {})
        except (KeyError, TypeError, AttributeError):
            t = {}
        if t.get('rotation'):
            raise RuntimeError('неподдерживаемо: поворот в KHR_texture_transform')
        out.append((m.get('name') or '', list(t.get('scale', [1.0, 1.0])), list(t.get('offset', [0.0, 0.0]))))
    return out or [('', [1.0, 1.0], [0.0, 0.0])]


def _pick_transform(tr: list, name: str) -> tuple[list[float], list[float]]:
    """Преобразование UV материала этой части: по имени материала; имени нет и преобразования у материалов разные — честный отказ («не измерено»), а не чужое преобразование."""
    same = [t for t in tr if t[0] == name] if name else []
    if len(same) == 1:
        return same[0][1], same[0][2]
    if len({(tuple(t[1]), tuple(t[2])) for t in tr}) == 1:
        return tr[0][1], tr[0][2]
    raise RuntimeError('неподдерживаемо: у материалов разные UV-преобразования, материал части по имени не найден')


def _base_color_factor(mat) -> tuple[float, float, float]:
    """baseColorFactor материала (RGB, линейный, 0…1; в glTF по умолчанию 1,1,1). Читаем то, что отдал trimesh (uint8 0…255 = линейное ×255); не число — честный отказ."""
    f = getattr(mat, 'baseColorFactor', None)
    if f is None:
        return (1.0, 1.0, 1.0)
    raw = np.asarray(f).reshape(-1)
    a = raw.astype(np.float64)
    if a.size < 3 or not np.all(np.isfinite(a[:3])):
        raise RuntimeError('неподдерживаемо: baseColorFactor материала не прочитать')
    if raw.dtype.kind in 'iu':                                    # trimesh хранит uint8 (линейное значение ×255)
        a = a / 255.0
    return tuple(float(x) for x in np.clip(a[:3], 0.0, 1.0))


def _apply_factor(tex: np.ndarray, fac: tuple) -> np.ndarray:
    """Цвет, который видно в сцене: текстура × baseColorFactor, умножение в линейном свете (glTF), обратно в sRGB uint8. Множитель 1,1,1 — текстура как есть."""
    if all(abs(x - 1.0) < 1e-6 for x in fac):
        return tex
    c = tex.astype(np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) * np.array(fac)
    s = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * np.power(np.maximum(lin, 0.0), 1 / 2.4) - 0.055)
    return np.clip(np.rint(s * 255.0), 0, 255).astype(np.uint8)


def load_final(glb: str, tmp: str) -> dict:
    """Итоговый GLB → {'verts' (мир), 'faces', 'uv' (glTF: v вниз, с KHR_texture_transform материала своей части), 'texs' [RGB uint8], 'tid' (номер текстуры на грань)}.
    Сжатый meshopt разжимаем gltfpack (во временной папке). Часть без текстуры/UV или материал, чьё преобразование не определить, — RuntimeError → «не измерено»."""
    import trimesh
    js = _glb_json(glb)
    trs = _material_transforms(js)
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
    v, f, uv, tid, off = [], [], [], [], 0
    texs: list[np.ndarray] = []
    seen: dict[tuple, int] = {}
    for g in parts:                                              # у каждой части — СВОЯ текстура и своё UV-преобразование (материал части), а не первая найденная
        img = getattr(g.visual.material, 'baseColorTexture', None)
        if img is None or getattr(g.visual, 'uv', None) is None:
            raise RuntimeError('неподдерживаемо: у части итогового GLB нет текстуры цвета или UV')
        fac = _base_color_factor(g.visual.material)
        key = (id(img), tuple(fac))
        if key not in seen:
            seen[key] = len(texs)
            texs.append(_apply_factor(np.asarray(img.convert('RGB')), fac))
        scale, offset = _pick_transform(trs, getattr(g.visual.material, 'name', '') or '')
        u = np.asarray(g.visual.uv, dtype=np.float64)
        u = np.stack([u[:, 0], 1.0 - u[:, 1]], axis=1)             # trimesh переворачивает v при чтении — возвращаем глTF-порядок (v вниз)
        uv.append(u * np.array(scale) + np.array(offset))
        v.append(np.asarray(g.vertices))
        f.append(np.asarray(g.faces) + off)
        tid.append(np.full(len(g.faces), seen[key], dtype=np.int64))
        off += len(g.vertices)
    if not texs:
        raise RuntimeError('у итогового GLB нет текстуры цвета')
    return {'verts': np.concatenate(v), 'faces': np.concatenate(f), 'uv': np.concatenate(uv), 'texs': texs, 'tid': np.concatenate(tid)}


def face_colors(m: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Цвет текстуры в центре каждой грани (текстура — своя у каждой грани: `tid` → `texs`) → (Lab (F,3), площадь (F), центр (F,3))."""
    f, v, uv = m['faces'], m['verts'], m['uv']
    texs = m.get('texs') or [m['tex']]
    tid = m.get('tid')
    if tid is None:
        tid = np.zeros(len(f), dtype=np.int64)
    cuv = uv[f].mean(axis=1)
    rgb = np.zeros((len(f), 3), dtype=np.uint8)
    for k, tex in enumerate(texs):
        sel = tid == k
        if not sel.any():
            continue
        h, w = tex.shape[:2]
        x = np.clip((cuv[sel, 0] % 1.0) * w, 0, w - 1).astype(int)
        y = np.clip((cuv[sel, 1] % 1.0) * h, 0, h - 1).astype(int)
        rgb[sel] = tex[y, x]
    lab = srgb_to_lab(rgb)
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
def photo_lab(path: str, rules: dict, maska: str | None = None) -> np.ndarray:
    """Цвета предмета на фото (Lab, (N,3)): фон — медиана рамки, предмет — всё, что от фона отличается. `maska` — прозрачность вырезки: предмет по ней
    (без неё заливка дыр брала белый фон в просветах — между ножками стола 57 % «предмета», доли настоящих цветов вдвое занижались, 13.12)."""
    from PIL import Image
    from scipy import ndimage
    p = rules['photo']
    im = np.asarray(Image.open(path).convert('RGB')).astype(np.float64)
    b = max(2, int(p['border_px']))
    ring = np.concatenate([im[:b].reshape(-1, 3), im[-b:].reshape(-1, 3), im[:, :b].reshape(-1, 3), im[:, -b:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    if maska:
        fg = np.asarray(Image.open(maska).convert('L')) > 127
    else:
        fg = np.linalg.norm(im - bg, axis=2) > p['bg_dist']
        if int(p.get('close_px', 0)) > 0:                     # светлый предмет на светлом фоне: контур есть, середина «как фон» — замыкаем контур и заливаем (0 — не заливать)
            fg = ndimage.binary_fill_holes(ndimage.binary_closing(fg, iterations=int(p['close_px'])))
    fg = ndimage.binary_erosion(fg, iterations=int(p['erode_px']))
    px = im[fg]
    if len(px) < p['min_fg_px']:
        return np.zeros((0, 3))
    return srgb_to_lab(px.astype(np.uint8))


def color_excess(lab: np.ndarray, area: np.ndarray, photo_px: np.ndarray, rules: dict, vidimo: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Цвета модели, которых на фото нет или их на фото заметно меньше, чем в модели.

    Цвета модели складываем в клетки `cell` (Lab). Для цвета клетки: M — доля площади модели в радиусе `radius_de` (ΔE со взвешенной светлотой), P — доля предмета на фото в том же радиусе.
    Вес «лишнего» у граней клетки = 1 − ratio·P/M (не меньше 0, не больше 1): цвет, занимающий на модели не больше `ratio`-кратной доли того, что на фото, — норма
    (задний бок фото не видит, нужен запас). Явно цветной цвет, который на фото есть, — `est_na_foto` (`vidimo` — площадь граней, видимая камере фото).
    Возвращает (лишнее на грань в долях площади модели, «чужой» признак на грань: вес ≥ 0,5)."""
    c = rules['color_excess']
    wgt, _ = _excess_weights(lab, area, photo_px, rules, c['ratio'], c['white_forgive'], c['min_cluster_frac'], c['min_peak_frac'], vidimo=vidimo)
    tot = float(area.sum()) or 1.0
    return area / tot * wgt, wgt >= 0.5


def _coords(lab: np.ndarray, rules: dict) -> np.ndarray:
    """Координаты для сравнения цветов модели и фото: Lab с мягким весом светлоты, у тёмного — ещё мягче."""
    c = rules['color_excess']
    dk = rules['dark']
    return lab_w(lab, c.get('l_weight', rules['l_weight']), dk['l_below'], dk['l_weight'], dk['ab_weight'], dk['ab_ramp'])


def _bins(x: np.ndarray, wt: np.ndarray, cell: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Точки цвета → клетки: (центры клеток по взвешенному среднему, доля веса, номер клетки на точку)."""
    key = np.floor(x / cell).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.ravel()
    a = np.bincount(inv, weights=wt)
    cen = np.stack([np.bincount(inv, weights=wt * x[:, k]) / np.maximum(a, 1e-12) for k in range(3)], axis=1)
    return cen, a / max(float(wt.sum()), 1e-12), inv


def _photo_white_share(px: np.ndarray, c: dict) -> float:
    """Сколько предмета на фото «белое с тенями»: доля нейтральных (chroma ≤ white_photo_chroma_max) пикселей светлее white_shade_l_min, но только если фото вообще достигает белого
    (нейтральных пикселей с L ≥ white_photo_l_min не меньше white_reach_frac). Белый шкаф в тени — тёмные и светлые нейтральные оттенки одного белого; серый диван без светлых мест — не белый."""
    neutral = chroma(px) <= c['white_photo_chroma_max']
    if float(np.mean(neutral & (px[:, 0] >= c['white_photo_l_min']))) < c['white_reach_frac']:
        return 0.0
    return float(np.mean(neutral & (px[:, 0] >= c['white_shade_l_min'])))


def _est_na_foto(lab: np.ndarray, area: np.ndarray, vidimo: np.ndarray | None, inv: np.ndarray, m_near: np.ndarray, blizkie: list, p_ref: np.ndarray,
                 photo_px: np.ndarray, ratio: float, e: dict) -> tuple[np.ndarray, np.ndarray]:
    """Клетки явно цветных цветов, которые на фото ЕСТЬ → (каких клеток это касается, их вес «лишнего»). Приёмка к2 13.12: столешница, видная на фото почти с ребра,
    и зелёный кант, на фото в тени, шли в брак. 1) Доля на фото — большая из «в радиусе» и «того же оттенка, бледнее или чуть ярче» (тень и ворс гасят насыщенность).
    2) Сравниваем с долей, ВИДНОЙ камере фото (площадь × косинус), а не всей поверхности. Не касается: серого и слабоцветного; цвета меньше `photo_min` фото;
    цвета, которого по всей поверхности больше `surface_max` долей фото (целый бок цвета мелкой детали)."""
    a = np.bincount(inv, weights=area)
    cvet = np.stack([np.bincount(inv, weights=area * lab[:, k]) / np.maximum(a, 1e-12) for k in range(3)], axis=1)      # цвет клетки в Lab без весов светлоты
    step = max(1, len(photo_px) // 60000)
    px = photo_px[::step]
    c_px, h_px = chroma(px), np.arctan2(px[:, 2], px[:, 1])
    c_bin, h_bin = chroma(cvet), np.arctan2(cvet[:, 2], cvet[:, 1])
    p = np.asarray(p_ref, dtype=np.float64).copy()
    cvetnye = np.where(c_bin >= e['chroma_min'])[0]
    for i in cvetnye:
        ton = (np.abs(np.angle(np.exp(1j * (h_px - h_bin[i])))) <= np.radians(e['hue_deg'])) & (c_px >= c_bin[i] / e['chroma_ratio']) \
            & (c_px <= c_bin[i] * e['chroma_over']) & (np.abs(px[:, 0] - cvet[i, 0]) <= e['l_delta'])
        p[i] = max(p[i], float(ton.mean()))
    m_vid = m_near
    if vidimo is not None and vidimo.sum() > 0:
        v = np.bincount(inv, weights=vidimo, minlength=len(m_near)) / float(vidimo.sum())
        m_vid = np.array([v[nb].sum() for nb in blizkie])
    kasaetsya = (c_bin >= e['chroma_min']) & (p >= e['photo_min']) & (m_near <= e['surface_max'] * p)
    return kasaetsya, np.clip(1.0 - ratio * p / np.maximum(m_vid, 1e-12), 0.0, 1.0)


def _excess_weights(lab: np.ndarray, area: np.ndarray, ref_px: np.ndarray, rules: dict, ratio: float, white_forgive: float,
                    min_cluster: float, min_peak: float, ref_area: np.ndarray | None = None, ref_white_share: float | None = None,
                    vidimo: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """Вес «лишнего» на точку цвета `lab` (площади `area`) относительно опорного набора `ref_px` (для прямой проверки — цвета фото, для обратной — цвета модели)."""
    from scipy.spatial import cKDTree
    c = rules['color_excess']
    x = _coords(lab, rules)
    xr = _coords(ref_px, rules)
    cen, m, inv = _bins(x, area, c['cell'])
    r = float(c['radius_de'])
    if ref_area is None:                                              # опора — пиксели фото: считаем точно по выборке
        step = max(1, len(xr) // int(c['photo_sample']))
        tr = cKDTree(xr[::step])
        p_ref = np.asarray(tr.query_ball_point(cen, r=r, return_length=True), dtype=np.float64) / float(len(xr[::step]))
    else:                                                             # опора — грани модели с площадью: по клеткам
        cen_r, m_r, _ = _bins(xr, ref_area, c['cell'])
        tr = cKDTree(cen_r)
        p_ref = np.array([m_r[nb].sum() for nb in tr.query_ball_point(cen, r=r)])
    tm = cKDTree(cen)
    blizkie = list(tm.query_ball_point(cen, r=r))
    m_near = np.array([m[nb].sum() for nb in blizkie])
    wgt_bin = np.clip(1.0 - ratio * p_ref / np.maximum(m_near, 1e-12), 0.0, 1.0)
    if ref_area is None and c.get('est_na_foto'):                     # только прямая проверка: опора — пиксели фото
        kasaetsya, ves = _est_na_foto(lab, area, vidimo, inv, m_near, blizkie, p_ref, ref_px, ratio, c['est_na_foto'])
        wgt_bin = np.where(kasaetsya, np.minimum(wgt_bin, ves), wgt_bin)
    wgt = wgt_bin[inv]
    # Белое: светлота белого на фото зависит от света (тень, ракурс), у модели текстура чисто белая. Прощаем белое модели, но не больше доли белого на фото (× white_forgive):
    # непокрашенная белая модель при фото с деревом/цветом — не прощается (поправка по приёмке 305).
    if white_forgive > 0:
        ph_white = ref_white_share if ref_white_share is not None else _photo_white_share(ref_px, c)
        is_white = (lab[:, 0] >= c['white_model_l_min']) & (chroma(lab) <= c['white_model_chroma_max'])
        sw = float(area[is_white].sum() / (area.sum() or 1.0))
        if sw > 0:
            f = min(1.0, white_forgive * ph_white / sw)
            wgt = np.where(is_white, wgt * (1.0 - f), wgt)
    # Брак цвета — связное цветовое пятно (серый бок, розовая полоса). Россыпь мелких «чужих» цветов (книги, вазы, узор) — шум занятой фотографии: берём только скопления цветов
    # (клетки с лишним, связанные друг с другом в радиусе `radius_de`), у которых сумма лишнего не меньше `min_cluster_frac`, а самая тяжёлая клетка — не меньше `min_peak_frac`.
    tot = float(area.sum()) or 1.0
    bins_ex = np.bincount(inv, weights=area / tot * wgt)
    bw = np.bincount(inv, weights=wgt * area) / np.maximum(np.bincount(inv, weights=area), 1e-12)
    cand = np.where(bw > 0.05)[0]
    keep = np.zeros(len(cen), dtype=bool)
    if len(cand):
        import scipy.sparse as sp
        from scipy.sparse.csgraph import connected_components
        sub = cKDTree(cen[cand])
        pairs = sub.query_pairs(r=r, output_type='ndarray')
        g = sp.coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(cand), len(cand)))
        _, comp = connected_components(g, directed=False)
        tot_by = np.bincount(comp, weights=bins_ex[cand])
        peak_by = np.zeros(comp.max() + 1)
        np.maximum.at(peak_by, comp, bins_ex[cand])                 # самая «тяжёлая» клетка скопления: у брака есть ядро, у россыпи — одни крошки
        keep[cand] = (tot_by[comp] >= min_cluster) & (peak_by[comp] >= min_peak)
    wgt = np.where(keep[inv], wgt, 0.0)
    return wgt, {}


def photo_color_missing(lab: np.ndarray, area: np.ndarray, photo_px: np.ndarray, rules: dict) -> tuple[float, list[float] | None]:
    """Обратная проверка: цвет, который есть на фото, а в модели его нет (на фото — дерево/цвет, модель вся белая). Доля предмета на фото, чьего цвета в модели не хватает
    (масса модели в радиусе меньше 1/ratio_rev массы фото), и цвет этого пятна (Lab) либо None. Скопление с ядром — как в прямой проверке; белое модели не прощается."""
    c = rules['color_excess']
    # у фото каждый пиксель — единица площади, «опорный набор» — цвета модели с их площадью
    wgt, _ = _excess_weights(photo_px, np.ones(len(photo_px)), lab, rules, c['ratio_rev'], 0.0, c['min_cluster_frac_rev'], c['min_peak_frac_rev'], ref_area=area)
    wgt = np.where(chroma(photo_px) >= c['rev_chroma_min'], wgt, 0.0)           # нейтральные оттенки (тени, блики) от света зависят и от цвета модели не отличаются; ищем пропавший ЦВЕТ — дерево, красное, синее
    share = float(wgt.sum() / len(photo_px))
    if share <= 0:
        return 0.0, None
    sel = wgt >= 0.5
    return share, (wmedian_lab(photo_px[sel], np.ones(int(sel.sum()))) if sel.any() else None)


# ───────────────────────────── невидимое на фото ─────────────────────────────
def ne_vidno_na_foto(final: dict, rules: dict, rol: str = '', kamery=()) -> np.ndarray:
    """Грани, которых фото товара не показывает: дно и изнанка, поднятые над опорой, и (когда камера фото известна) всё, что от неё отвёрнуто — тыл, дальний бок.

    Генератор красит такие места почти чёрным, и это не брак: вызывающий не сверяет только ТЁМНОЕ из них (серое и цветное сверяем всюду). `kamery` — [(yaw, el, rx)] фото,
    как у `color_fidelity.project` (перёд +z, rx — наклон модели перед кадром). Не исключаем: у висящего (роль из `visyachie` — видно и снизу); у меша с вывернутыми
    нормалями («низ» был бы верхом); без камеры — только низ, и то не самый нижний (ниже `h_min_m` — плоское дно подвесного) и не выше уровня глаз (`h_max_m`)."""
    c = rules['color_excess'].get('nevidimoe') or {}
    f = np.asarray(final['faces'])
    none = np.zeros(len(f), dtype=bool)
    r = str(rol or '').strip().lower()
    if not c or any(w in r for w in c['visyachie']):
        return none
    v = np.asarray(final['verts'], dtype=np.float64)
    tri = v[f] - v.mean(axis=0)
    if float(np.einsum('ij,ij->i', tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) <= 0:      # знаковый объём: нормали наружу — положительный
        return none
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    h = v[f][:, :, 1].mean(axis=1) - v[:, 1].min()                                              # высота над опорой, м (итоговый GLB — в метрах, y вверх)
    niz = (n[:, 1] <= -c['normal_y']) & (h >= c['h_min_m']) & (h <= c['h_max_m'])
    if not kamery:
        return niz
    return niz | ~(_kosinusy(n, kamery) > float(c.get('kos_min', 0.0)))


def _kosinusy(n: np.ndarray, kamery) -> np.ndarray:
    """Косинус нормали грани с направлением на камеру фото — лучший по камерам `[(yaw, el, rx)]` (перёд +z, rx — наклон модели перед кадром)."""
    k = np.full(len(n), -1.0)
    for yaw, el, rx in kamery:
        yw, e, a = np.radians(yaw), np.radians(el), np.radians(rx)
        k_kamere = np.array([np.cos(e) * np.sin(yw), np.sin(e), np.cos(e) * np.cos(yw)])
        povorot = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
        k = np.maximum(k, n @ povorot.T @ k_kamere)
    return k


def vidimaya_ploshchad(final: dict, area: np.ndarray, kamery) -> np.ndarray | None:
    """Площадь граней, видимая камере фото (площадь × косинус, отвёрнутые — 0; заслонение не считаем). Нет камеры или нормали вывернуты — None."""
    if not kamery:
        return None
    v, f = np.asarray(final['verts'], dtype=np.float64), np.asarray(final['faces'])
    tri = v[f] - v.mean(axis=0)
    if float(np.einsum('ij,ij->i', tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) <= 0:
        return None
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    return area * np.clip(_kosinusy(n, kamery), 0.0, None)


# ───────────────────────────── разбор ─────────────────────────────
def _excluded(name: str, rules: dict) -> bool:
    low = name.lower()
    return any(w.lower() in low for w in rules['exclude_parts']['words'])


def chuzhie_grani(final: dict, lab: np.ndarray, area: np.ndarray, photo_px: np.ndarray, rules: dict, excl: np.ndarray, rol: str = '', kamery=(),
                  predmet_px: np.ndarray | None = None, tyl_ne_meryaem: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """«Цвет, которого нет на фото» по граням — ОДНО место для проверки (`measure`) и для правки краски (`konveyer/kraska_ochistka.py`, Г1 Z116): что мерка считает чужим,
    то правка и перекрашивает. `tyl_ne_meryaem` (Z167-n5): камера фото известна — тыл/дальний бок/дно любого цвета не сверяем (фото их не показывает); мерка (`measure`) так и зовёт, правка краски (`kraska_ochistka`) — False: выдуманный генератором цвет сзади она по-прежнему перекрашивает (тур крутит модель). → (доля площади ВСЕЙ модели на грань, «чужая» грань, тёмное невидимое не сверяли, сверяемые грани). `excl` — стекло/зеркало (не считаем)."""
    tot = float(area.sum()) or 1.0
    skryto = ne_vidno_na_foto(final, rules, rol, kamery) & ~excl
    if not (tyl_ne_meryaem and kamery and (rules['color_excess'].get('nevidimoe') or {}).get('vse_cveta')):
        skryto &= lab[:, 0] < rules['dark']['l_below']             # камеры фото нет — тыл неизвестен: прячем только почти чёрное (генератор красит невидимое чёрным)
    sub = ~excl & ~skryto
    ex = np.zeros(len(lab))
    alien = np.zeros(len(lab), dtype=bool)
    if sub.any():
        vid = vidimaya_ploshchad(final, area, kamery)
        ex_s, alien_s = color_excess(lab[sub], area[sub], photo_px if predmet_px is None or not len(predmet_px) else predmet_px, rules,
                                     None if vid is None else vid[sub])
        ex[sub] = ex_s * (area[sub].sum() / tot)               # доля площади ВСЕЙ модели (стекло/зеркало не считаем)
        alien[sub] = alien_s
    return ex, alien, skryto, sub


def measure(final: dict, labels: np.ndarray, names: dict, rec_parts: dict, photo_px: np.ndarray, rules: dict, labels_ok: bool = True, rol: str = '', kamery=(),
            predmet_px: np.ndarray | None = None) -> dict:
    """Числа по товару (без вердикта): части (цвет в модели / на фото / ΔE), пары частей, чужой цвет, цвет фото, которого нет в модели, покрытие проверок."""
    lab, area, centers = face_colors(final)
    lw = rules['l_weight']
    dk = rules['dark']
    tot = float(area.sum()) or 1.0
    by_name: dict[str, np.ndarray] = {}
    for pid in np.unique(labels):
        nm = names.get(str(int(pid)), 'part%d' % int(pid))
        by_name[nm] = (by_name[nm] | (labels == pid)) if nm in by_name else (labels == pid)
    excl = np.zeros(len(lab), dtype=bool)
    excluded = {}
    parts = {}
    for nm, msk in by_name.items():
        a = area[msk]
        if not len(a) or a.sum() <= 0:
            continue
        if _excluded(nm, rules):                                   # стекло и зеркало: цвет — отражение, с текстуры и с фото не сверить; не считаем, но говорим об этом
            excl |= msk
            excluded[nm] = round(float(a.sum()) / tot, 3)
            continue
        ml = np.array(wmedian_lab(lab[msk], a))
        rec = rec_parts.get(nm) or {}
        pl = rec.get('фото_Lab')
        d = {'доля_площади': round(float(a.sum()) / tot, 3), 'модель_Lab': ml.tolist(), 'граней': int(msk.sum())}
        if pl and (rec.get('голосов') or 0) >= rules['part']['min_votes']:
            pl = np.array(pl, dtype=np.float64)
            de = delta_e(lab[msk], pl, lw, dk['l_below'], dk['l_weight'])
            d['фото_Lab'] = pl.tolist()
            d['ΔE_медианы'] = round(float(delta_e(ml, pl, lw, dk['l_below'], dk['l_weight'])), 2)
            d['доля_далёких'] = round(float(a[de > rules['part_vs_photo']['far_de']].sum() / a.sum()), 3)
        parts[nm] = d
    names_ph = [k for k, v in parts.items() if 'фото_Lab' in v and v['доля_площади'] >= rules['part']['min_area_frac']]
    pairs = []
    sm = rules['same_material']
    for i, p in enumerate(names_ph):
        for q in names_ph[i + 1:]:
            lw_pair = sm.get('l_weight', lw)                      # «верх светлее низа» — это и есть брак: светлоту считаем почти полностью
            dp = float(delta_e(np.array(parts[p]['фото_Lab']), np.array(parts[q]['фото_Lab']), lw_pair, dk['l_below'], sm['dark_l_weight']))
            dm = float(delta_e(np.array(parts[p]['модель_Lab']), np.array(parts[q]['модель_Lab']), lw_pair, dk['l_below'], sm['dark_l_weight']))
            pairs.append({'части': [p, q], 'ΔE_фото': round(dp, 2), 'ΔE_модель': round(dm, 2)})
    ce = {'доля_площади': 0.0, 'na': True}
    miss = {'доля_фото': 0.0, 'na': True}
    if len(photo_px):
        ex, alien, skryto, sub = chuzhie_grani(final, lab, area, photo_px, rules, excl, rol, kamery, predmet_px)
        ce = {'доля_площади': round(float(ex.sum()), 4), 'na': False}
        if skryto.any():
            ce['тёмное_невидимое_не_сверяли'] = round(float(area[skryto].sum()) / tot, 3)
        if alien.any():
            ce['цвет_Lab'] = wmedian_lab(lab[alien], area[alien])
            ce['серый'] = bool(chroma(np.array(ce['цвет_Lab'])) <= rules['color_excess']['grey_chroma_max'])
            sel = [(nm, float(ex[m].sum())) for nm, m in by_name.items() if nm not in excluded]
            ce['по_частям'] = {nm: round(v, 4) for nm, v in sorted(sel, key=lambda t: -t[1]) if v > 0.0005}
        if excluded:                                                # отражение стекла/зеркала остаётся на фото, а выделить его область нельзя: «цвет с фото, которого нет в модели» не проверяем
            miss = {'доля_фото': 0.0, 'na': True, 'причина': 'стекло/зеркало: его отражение на фото не отделить'}
        elif sub.any():
            share, col = photo_color_missing(lab[sub], area[sub], photo_px, rules)
            miss = {'доля_фото': round(share, 4), 'na': False}
            if col:
                miss['цвет_Lab'] = col
    cover = float(sum(parts[k]['доля_площади'] for k in names_ph)) if labels_ok else 0.0
    return {'части': parts, 'пары': pairs, 'чужой_цвет': ce, 'нет_в_модели': miss,
            'покрытие': {'метки': bool(labels_ok), 'части': round(cover, 3), 'исключено': excluded, 'исключено_доля': round(float(sum(excluded.values())), 3)}}


def verdict(meas: dict, rules: dict) -> dict:
    """Числа + пороги → итог и причины (по-русски): брак / проверено частично / проходит / не измерено. Проверка только помечает «посмотреть глазом», перекраску сама не запускает."""
    why = []
    r1, r2, r3 = rules['same_material'], rules['color_excess'], rules['part_vs_photo']
    for pr in meas['пары']:
        if pr['ΔE_фото'] <= r1['photo_same_de'] and pr['ΔE_модель'] >= r1['model_diff_de'] and pr['ΔE_модель'] - pr['ΔE_фото'] >= r1['margin_de']:
            why.append({'проверка': 'same_material', 'части': pr['части'], 'причина': 'части %s и %s на фото одного цвета (ΔE %.1f), в модели разные (ΔE %.1f)' % (pr['части'][0], pr['части'][1], pr['ΔE_фото'], pr['ΔE_модель']), **pr})
    g = meas['чужой_цвет']
    if not g.get('na') and g['доля_площади'] >= r2['min_area_frac']:
        what = 'цвет'
        if g.get('серый'):                                        # почти чёрное «серым» не называем: по такому слову ищут не то место
            what = 'чёрное место' if g.get('цвет_Lab', [100.0])[0] < rules['dark']['l_below'] else 'серое непокрашенное место'
        why.append({'проверка': 'color_excess', 'причина': '%s, которого нет на фото (в том числе сзади): %.1f %% площади (%s)' % (what, 100 * g['доля_площади'], ', '.join('%s %.1f %%' % (k, 100 * v) for k, v in list(g.get('по_частям', {}).items())[:3])), **g})
    mi = meas['нет_в_модели']
    if not mi.get('na') and mi['доля_фото'] >= r2['min_area_frac_rev']:
        why.append({'проверка': 'color_missing', 'причина': 'цвет с фото, которого нет в модели: %.1f %% предмета на фото (Lab %s)' % (100 * mi['доля_фото'], mi.get('цвет_Lab')), **mi})
    n_meas = 0
    for nm, p in meas['части'].items():
        if 'ΔE_медианы' not in p or p['доля_площади'] < rules['part']['min_area_frac']:
            continue
        n_meas += 1
        if p['ΔE_медианы'] > r3['median_de'] or p['доля_далёких'] > r3['far_frac']:
            why.append({'проверка': 'part_vs_photo', 'часть': nm, 'причина': 'часть %s: цвет в модели далёк от цвета на фото (ΔE медианы %.1f, далёких %.0f %% площади)' % (nm, p['ΔE_медианы'], 100 * p['доля_далёких']), 'ΔE_медианы': p['ΔE_медианы'], 'доля_далёких': p['доля_далёких']})
    cov = meas['покрытие']
    out = {'измерено': {'части': cov['части'], 'чужой_цвет': not g.get('na', True), 'нет_в_модели': not mi.get('na', True)}}
    if why:
        return {'итог': 'брак', 'причины': why, **out}
    if n_meas == 0 and g.get('na'):
        return {'итог': 'не измерено', 'причины': [{'проверка': 'все', 'причина': 'нет ни цвета частей на фото, ни самого фото'}], **out}
    gaps = []
    if not cov['метки']:
        gaps.append('метки частей не легли на меш — проверки по частям (1, 3) не сделаны, измерено 0 % площади частей')
    elif cov['части'] < rules['cover']['min_parts_frac']:
        gaps.append('цвет на фото известен у частей на %.0f %% площади (нужно ≥ %.0f %%) — проверки по частям (1, 3) частичные' % (100 * cov['части'], 100 * rules['cover']['min_parts_frac']))
    if g.get('na'):
        gaps.append('предмет на фото не выделился (белый на белом фоне?) — проверки «чужой цвет» и «цвет с фото» не сделаны')
    if cov['исключено']:
        gaps.append('стекло/зеркало не сверяли (%s): %.0f %% площади; отражение на фото не отделить — проверка «цвет с фото, которого нет в модели» не делалась' % (', '.join(cov['исключено']), 100 * cov['исключено_доля']))
    if gaps:
        return {'итог': 'проверено частично', 'причины': [{'проверка': 'покрытие', 'причина': t} for t in gaps], **out}
    return {'итог': 'проходит', 'причины': [], **out}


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
        with tempfile.TemporaryDirectory(prefix='cvet-check-') as tmp:
            final = load_final(os.path.join(konv, 'glb', sku + '.glb'), tmp)
            _, _, centers = face_colors(final)
            labels_ok = True
            try:
                names = _read_json(os.path.join(konv, 'parts', sku, 'names.json'))
                labels = label_faces(centers, [os.path.join(konv, 'in', sku + '.glb'), (rec.get('форма') or {}).get('glb')], os.path.join(konv, 'parts', sku, 'faces.npy'))
            except Exception as e:  # noqa: BLE001 — метки не легли на меш: «чужой цвет» (проверка 2) от меток не зависит; проверки по частям не делаем и говорим об этом громко (итог «проверено частично»)
                labels = np.zeros(len(centers), dtype=np.int64)
                names, rec_parts, labels_ok = {'0': 'всё'}, {}, False
                out['пропущено'] = ['проверки по частям (1, 3) пропущены: %s' % ('меток частей нет (шаг chasti их не дал)' if not os.path.lexists(os.path.join(konv, 'parts', sku, 'names.json')) else '%s: %s' % (type(e).__name__, str(e)[:140]))]
            maska = os.path.join(konv, 'img', sku + '-a.png')
            px = photo_lab(photo, rules) if os.path.exists(photo) else np.zeros((0, 3))
            # «чужой цвет» — по предмету без просветов (маска вырезки); обратную проверку маска не трогает: её пороги калиброваны на прежнем наборе
            predmet = photo_lab(photo, rules, maska) if os.path.exists(maska) and os.path.exists(photo) else None
            meas = measure(final, labels, names, rec_parts, px, rules, labels_ok, rec.get('роль') or '', rec.get('камеры') or (), predmet)
        out.update(verdict(meas, rules))
        out.update({'части': meas['части'], 'пары': meas['пары'], 'чужой_цвет': meas['чужой_цвет'], 'нет_в_модели': meas['нет_в_модели'], 'покрытие': meas['покрытие']})
    except Exception as e:  # noqa: BLE001 — отчёт, не падение: «не измерено» с причиной
        out.update({'итог': 'не измерено', 'причины': [{'проверка': 'вход', 'причина': '%s: %s' % (type(e).__name__, str(e)[:200])}]})
    return out


def summary_line(sku: str, r: dict) -> str:
    """Строка таблицы: товар · итог · (измерено частей N %) · причины. «Проверено частично» видно всегда, с долей измеренной площади."""
    cov = r.get('измерено') or {}
    extra = ' (части %.0f %%)' % (100 * cov['части']) if r['итог'] in ('проверено частично', 'проходит') and 'части' in cov else ''
    return '%-34s %-18s %s' % (sku, r['итог'] + extra, '; '.join(x['причина'] for x in r['причины'])[:200])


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
    run_dir = None
    if argv[0] == 'all':
        run_dir = tempfile.mkdtemp(prefix='run-', dir=outd)         # отчёты ЭТОГО запуска — в своей папке: отчёт прежнего запуска за новый не принять и не стереть
    failed = 0
    for s in skus:
        if argv[0] == 'all':
            # каждый товар — своим процессом: память не копится от товара к товару (пик одного товара ≈ 0,4 ГБ; одним процессом за 20 товаров рос до 9 ГБ)
            cp = subprocess.run([sys.executable, '-W', 'ignore', os.path.abspath(__file__), 'run', konv, s, '--out', run_dir], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p = os.path.join(run_dir, s + '.json')
            if cp.returncode != 0 or not os.path.exists(p):
                failed += 1
                r = {'итог': 'не измерено', 'причины': [{'проверка': 'вход', 'причина': 'процесс разбора товара упал (код выхода %s), отчёта этого запуска нет' % cp.returncode}]}
            else:
                r = _read_json(p)
        else:
            r = check_sku(konv, s, rules)
            if outd:
                with open(os.path.join(outd, s + '.json'), 'w', encoding='utf-8') as f:
                    json.dump(r, f, ensure_ascii=False, indent=1)
        print(summary_line(s, r), flush=True)
    if run_dir:
        print('отчёты запуска: %s%s' % (run_dir, ' · упало процессов: %d' % failed if failed else ''), flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
