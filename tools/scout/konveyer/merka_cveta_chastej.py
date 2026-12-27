#!/usr/bin/env python3
"""Z167-n6 · МЕРКА ЦВЕТА ЧАСТЕЙ (совет Astra, otvet-itog §3; директор). Только мерка — без автоисправления (оно следующим шагом). Наш код, процессор, платного нет.

ЗАЧЕМ. У 788573 ножки серые вместо зелёных, а шаг цвета прошёл с ΔE 1,2: общая мерка (по материалу/по силуэту) пропускает неверный цвет ДЕТАЛИ. Здесь — по каждой части отдельно и
по ЦВЕТНОСТИ (a*, b*), без яркости: свет, тень и блик фото на оттенок почти не влияют.

КАК.
  1. Части. Есть метки PartLLM (`chasti/faces.npy` + `names.json`, грань → часть) — берём их. Нет — части по цвету и положению (`color_fidelity.part_map`: материал × k-средних по положению граней;
     пометка `источник_частей: по цвету и положению` — слабее, чем метки).
  2. Камера по силуэту фото (`color_fidelity.camera`, IoU). IoU < `iou_min` — сопоставление ненадёжно: цифры пишем справочно, статус `ne_provereno` (при IoU 0,77 нельзя доверять попиксельному переносу).
  3. Кадр модели БЕЗ света с картой частей (`render_flat2`) ↔ фото в тех же координатах (`align_photo_to_view`). Пиксели части — внутри пересечения силуэтов, отступ от края `edge_px`.
     ТОНКАЯ часть (ножки, каркас: после отступа осталось < `tonkaya_vyzhivanie` пикселей) — только ЦЕНТРАЛЬНАЯ ЛИНИЯ: пиксели, чьё расстояние до края части ≥ `os_dolya` × максимума (края смешаны с фоном и соседом).
  4. Медианы Lab фото и модели по части: пересвет (канал ≥ `clip_max`) вон; чужой оттенок на краю (a*b* дальше `ab_trim` от медианы) вон; яркость — окно перцентилей `okno_L` (без бликов и глубокой тени).
  5. Δab = √((a_мод − a_фото)² + (b_мод − b_фото)²). УСТОЙЧИВО = Δab по всей части И по левой, И по правой половине рамки части — все выше порога `dab_porog` (4,5; совет 4–5).
     Все выше → `ne_sovpalo` («цвет части не совпал»); все не выше → `sovpalo`; половины спорят, пикселей мало (`min_px`), нет видимых точек → `ne_provereno` с причиной.
  6. Итог: есть часть `ne_sovpalo` с долей ≥ `dolya_min` кадра → «цвет части не совпал» (признак, НЕ брак: бракует человек); иначе измерено меньше `pokrytie_min` площади или IoU низкий → `ne_provereno`; иначе `sovpalo`.
Пороги — DEFAULTS; ID товаров в коде нет.

  python merka_cveta_chastej.py <glb> <фото.rgba.png> [--chasti папка(faces.npy,names.json)] [--out папка] [--id имя]   → chasti-cvet-<id>.json + kadr-chasti-<id>.png"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULTS = dict(
    dab_porog=4.5,            # Δab выше — цвет части не совпал (совет: 4–5)
    iou_min=0.80,             # ниже — сопоставление фото↔модель ненадёжно (у CF-шага цвета 0,85; здесь мерка только подсказывает)
    edge_px=4,                # отступ от края силуэта
    tonkaya_vyzhivanie=0.3,   # после отступа уцелело меньше — часть тонкая → центральная линия
    os_dolya=0.6,             # центральная линия: расстояние до края части ≥ этой доли максимума
    clip_max=250,             # пересвет
    ab_trim=12.0,             # a*b* дальше этого от медианы — смесь с чужим цветом на краю
    okno_L=(15, 85),          # перцентили яркости: без бликов и глубокой тени
    min_px=120,               # пикселей части в мерке (после отбора)
    min_px_polovina=40,       # и в каждой половине для проверки устойчивости
    dolya_min=0.01,           # часть меньше этой доли пикселей модели в кадре — в итог не берём
    pokrytie_min=0.5,         # «sovpalo» — только если измерено не меньше этой доли площади частей
    iou_tonkaya_min=0.6,      # тонкой части хватает грубой камеры (привязка локальная); ниже — камера не найдена
    privyazka_r=8,            # тонкая часть: сдвиг оси к линии на фото, px кадра
    privyazka_min=0.85,       # доля оси, легшая внутрь силуэта фото, не меньше — иначе привязка ненадёжна → ne_provereno
    privyazka_min_px=15,      # полоса оси короче — не привязываем (шум)
    min_px_tonkaya=60,        # у тонкой части (только ось) пикселей меньше — порог ниже
    min_px_polovina_tonkaya=20,
)

ST_SOVPALO, ST_NE_SOVPALO, ST_NE_PROVERENO = 'sovpalo', 'ne_sovpalo', 'ne_provereno'


# ── чистые функции (тесты без геометрии) ───────────────────────────────────────────────────────────────────
def dab(a_lab, b_lab) -> float:
    """Расхождение ЦВЕТНОСТИ двух цветов Lab (яркость не входит)."""
    d = np.asarray(a_lab, float)[1:3] - np.asarray(b_lab, float)[1:3]
    return float(np.hypot(d[0], d[1]))


def os_tonkoj(maska: np.ndarray, dolya: float) -> np.ndarray:
    """Центральная линия тонкой части: пиксели, чьё расстояние до края маски ≥ dolya × максимума (тонкая ножка → её ось, а не края со смесью фона)."""
    from scipy import ndimage
    if not maska.any():
        return maska
    d = ndimage.distance_transform_edt(maska)
    return maska & (d >= max(1.0, dolya * d.max()))


def otobrat(pl: np.ndarray, ml: np.ndarray, P: dict):
    """Пиксели Lab фото и модели (n×3) → без пересвета/чужого оттенка/бликов-теней. Пересвет здесь уже отброшен вызывающим (маской); тут — оттенок и окно яркости."""
    out = []
    for x in (pl, ml):
        if len(x) == 0:
            out.append(x)
            continue
        x = x[np.hypot(*(x[:, 1:3] - np.median(x[:, 1:3], axis=0)).T) <= P['ab_trim']]
        if len(x):
            lo, hi = np.percentile(x[:, 0], list(P['okno_L']))
            x = x[(x[:, 0] >= lo) & (x[:, 0] <= hi)]
        out.append(x)
    return out[0], out[1]


def reshenie_chasti(pl: np.ndarray, ml: np.ndarray, xs_p: np.ndarray, xs_m: np.ndarray | None = None, P: dict | None = None) -> dict:
    """Одна часть. pl, ml — Lab пикселей фото и модели (n×3; НЕ обязательно попарно: сравниваются медианы), xs_p, xs_m — их столбцы (для левой/правой половины; xs_m=None — те же).
    → dict(статус, Δab, Δab_половины, фото_Lab, модель_Lab, n, причина)."""
    P = {**DEFAULTS, **(P or {})}
    xs_m = xs_p if xs_m is None else xs_m
    r: dict = {'n': int(min(len(pl), len(ml)))}
    if min(len(pl), len(ml)) < P['min_px']:
        r.update(статус=ST_NE_PROVERENO, причина=f'видимых точек {min(len(pl), len(ml))} < {P["min_px"]}')
        return r
    plo, mlo = otobrat(pl, ml, P)
    if len(plo) < P['min_px'] or len(mlo) < P['min_px']:
        r.update(статус=ST_NE_PROVERENO, причина=f'после отбора бликов/теней/чужого оттенка осталось {min(len(plo), len(mlo))} < {P["min_px"]}')
        return r
    fp, fm = np.median(plo, axis=0), np.median(mlo, axis=0)
    r['фото_Lab'], r['модель_Lab'] = [round(float(x), 1) for x in fp], [round(float(x), 1) for x in fm]
    r['Δab'] = round(dab(fm, fp), 1)
    mid_p, mid_m = (xs_p.min() + xs_p.max()) / 2, (xs_m.min() + xs_m.max()) / 2
    pol = []
    for sp, sm in ((xs_p <= mid_p, xs_m <= mid_m), (xs_p > mid_p, xs_m > mid_m)):
        a, b = otobrat(pl[sp], ml[sm], P)
        pol.append(round(dab(np.median(b, axis=0), np.median(a, axis=0)), 1) if len(a) >= P['min_px_polovina'] and len(b) >= P['min_px_polovina'] else None)
    r['Δab_половины'] = pol
    if None in pol:
        r.update(статус=ST_NE_PROVERENO, причина='в одной из половин части слишком мало точек — устойчивость не проверить')
        return r
    vyshe = [v > P['dab_porog'] for v in (r['Δab'], *pol)]
    if all(vyshe):
        r['статус'] = ST_NE_SOVPALO
    elif not any(vyshe):
        r['статус'] = ST_SOVPALO
    else:
        r.update(статус=ST_NE_PROVERENO, причина='расхождение неустойчиво: целиком и половины по разные стороны порога')
    return r


def privyazat_tonkuyu(os_modeli: np.ndarray, alpha_foto: np.ndarray, P: dict | None = None):
    """Локальная привязка тонкой части к ТОНКОЙ линии на фото: ось каждой связной полосы модели сдвигается (±privyazka_r px) так, чтобы лечь внутрь силуэта фото
    (альфа фото, отступ 1 px) — ножки на фото вырезаны тонкими линиями, глобальное выравнивание (IoU) на них врёт на несколько px.
    → (ys, xs пикселей ФОТО под сдвинутой осью, доля оси, легшая внутрь силуэта у лучшего сдвига — «надёжность привязки»)."""
    from scipy import ndimage
    P = {**DEFAULTS, **(P or {})}
    inner = ndimage.binary_erosion(alpha_foto, iterations=1)
    H, W = inner.shape
    lab, n = ndimage.label(os_modeli, structure=np.ones((3, 3)))
    ys_all, xs_all, vzves, vsego = [], [], 0.0, 0
    R = int(P['privyazka_r'])
    for c in range(1, n + 1):
        ys, xs = np.where(lab == c)
        if len(ys) < P['privyazka_min_px']:
            continue
        best = (-1.0, 0, 0, 0)
        for dy in range(-R, R + 1):
            for dx in range(-R, R + 1):
                yy, xx = ys + dy, xs + dx
                ok = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
                sc = float(inner[yy[ok], xx[ok]].sum()) / len(ys)
                key = (sc, -(abs(dy) + abs(dx)))
                if key > (best[0], best[3]):
                    best = (sc, dy, dx, -(abs(dy) + abs(dx)))
        sc, dy, dx, _ = best
        yy, xx = ys + dy, xs + dx
        ok = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W) & inner[np.clip(yy, 0, H - 1), np.clip(xx, 0, W - 1)]
        ys_all.append(yy[ok])
        xs_all.append(xx[ok])
        vzves += sc * len(ys)
        vsego += len(ys)
    if not vsego:
        return np.zeros(0, int), np.zeros(0, int), 0.0
    return np.concatenate(ys_all), np.concatenate(xs_all), vzves / vsego


def vorota_ploshchadi(iou: float, P: dict | None = None):
    """Часть-площадь: силуэты фото и модели расходятся — попиксельному сопоставлению не верим. → причина или None."""
    P = {**DEFAULTS, **(P or {})}
    return f'сопоставление ненадёжно: IoU {iou:.2f} < {P["iou_min"]} (Δab — справочно)' if iou < P['iou_min'] else None


def vorota_tonkoj(iou: float, nad: float, P: dict | None = None):
    """Тонкая часть: камера хоть грубо найдена и линия части на фото нашлась. → причина или None."""
    P = {**DEFAULTS, **(P or {})}
    if iou < P['iou_tonkaya_min']:
        return f'камера не найдена: IoU {iou:.2f} < {P["iou_tonkaya_min"]}'
    if nad < P['privyazka_min']:
        return f'линия части на фото не нашлась: легла внутрь силуэта лишь {nad:.0%} оси < {P["privyazka_min"]:.0%}'
    return None


def svertka(chasti: list, P: dict | None = None) -> dict:
    """Итог по товару. chasti — dicts от reshenie_chasti с 'имя', 'доля'. → dict(итог, причина, не_совпали)."""
    P = {**DEFAULTS, **(P or {})}
    plohie = [c for c in chasti if c['статус'] == ST_NE_SOVPALO and c.get('доля', 0) >= P['dolya_min']]
    izm = sum(c.get('доля', 0) for c in chasti if c['статус'] in (ST_SOVPALO, ST_NE_SOVPALO))
    if plohie:
        return {'итог': 'цвет части не совпал', 'причина': '; '.join(f"{c['имя']}: Δab {c['Δab']}" for c in plohie), 'не_совпали': [c['имя'] for c in plohie]}
    total = sum(c.get('доля', 0) for c in chasti)
    if total <= 0 or izm / total < P['pokrytie_min']:
        return {'итог': ST_NE_PROVERENO, 'причина': f'измерено {izm / total * 100 if total else 0:.0f} % площади частей < {P["pokrytie_min"] * 100:.0f} %', 'не_совпали': []}
    return {'итог': ST_SOVPALO, 'причина': '', 'не_совпали': []}


# ── части модели ───────────────────────────────────────────────────────────────────────────────────────────
def chasti_modeli(V, F, f_lab, papka, CF, R):
    """→ (метки граней ≥ 0, {метка: имя}, источник). papka — chasti/ с faces.npy и names.json; нет — по цвету и положению."""
    fp = os.path.join(papka, 'faces.npy') if papka else ''
    if fp and os.path.exists(fp):
        lab = np.load(fp).astype(np.int64)
        if lab.ndim == 1 and lab.shape[0] == len(F):
            names = {}
            npth = os.path.join(papka, 'names.json')
            if os.path.exists(npth):
                nj = json.load(open(npth, encoding='utf-8'))
                names = {int(k): str(v) for k, v in nj.items()} if isinstance(nj, dict) else {i: str(v) for i, v in enumerate(nj)}
            spare = int(lab.max()) + 1
            names.setdefault(spare, 'без метки')
            lab = np.where(lab < 0, spare, lab)
            return lab, {int(i): names.get(int(i), f'часть {int(i)}') for i in np.unique(lab)}, 'метки PartLLM'
    cent = CF.cluster_atlas(f_lab, R['k_max'], R['merge_de'])
    ids = CF.part_map(V, F, f_lab, cent, R)
    pk = int(R['parts_k'])
    return ids.astype(np.int64), {int(i): f'материал {int(i) // pk} · часть {int(i) % pk}' for i in np.unique(ids)}, 'по цвету и положению'


def _koord(ys, xs):
    """Координата для половин части: по большей протяжённости (ножка — вдоль высоты, спинка — вдоль ширины)."""
    if len(xs) == 0:
        return xs
    return ys if (ys.max() - ys.min()) > (xs.max() - xs.min()) else xs


# ── мерка по кадру ─────────────────────────────────────────────────────────────────────────────────────────
def izmerit(glb: str, foto: str, papka_chastej: str | None = None, P: dict | None = None, kamera: tuple | None = None) -> dict:
    """Мерка цвета частей. → dict(итог, причина, IoU, камера, источник_частей, части[…], _kadr — картинки для листа)."""
    import color_fidelity as CF
    P = {**DEFAULTS, **(P or {})}
    R = CF.rules()
    j, binc, ii, tex, V, F, uvc = CF.load_glb(glb)
    prgb, pmask = CF.load_photo(foto)
    f_rgb = CF.face_colors(tex, uvc)
    f_lab = CF.rgb_to_lab(f_rgb)
    ids, names, istochnik = chasti_modeli(V, F, f_lab, papka_chastej, CF, R)
    if kamera:
        key, iou_ = CF.fit_view(pmask, {tuple(kamera): CF.silhouette(V, F, kamera[0], kamera[1], 192)}, R['view_px'])
    else:
        key, iou_ = CF.camera(V, F, pmask, R)
    mrgb, lmap, mmask = CF.render_flat2(V, F, f_rgb, ids, key[0], key[1], CF.VIEW_PX)
    al_rgb, al_mask = CF.align_photo_to_view(prgb, pmask, mmask)
    obshchaya = mmask & al_mask
    vnutri = CF.erode(obshchaya, P['edge_px'])
    lab_m, lab_p = CF.rgb_to_lab(mrgb.reshape(-1, 3)).reshape(mrgb.shape), CF.rgb_to_lab(al_rgb.reshape(-1, 3)).reshape(al_rgb.shape)
    klip = ((mrgb >= P['clip_max']).any(-1)) | ((al_rgb >= P['clip_max']).any(-1))
    vsego = max(int(mmask.sum()), 1)
    chasti, kadr_masks = [], {}
    for pid in sorted(names):
        chast = (lmap - 1) == pid
        syroe = int((chast & obshchaya).sum())
        if syroe == 0:
            continue
        thick = chast & vnutri
        if int(thick.sum()) >= P['tonkaya_vyzhivanie'] * syroe:                       # обычная часть: площадь внутри пересечения силуэтов
            sel = thick & ~klip
            ys, xs = np.where(sel)
            r = reshenie_chasti(lab_p[sel], lab_m[sel], _koord(ys, xs), None, P) if len(xs) else {'n': 0, 'статус': ST_NE_PROVERENO, 'причина': 'часть не видна в кадре'}
            r['способ'] = 'площадь'
            pr = vorota_ploshchadi(iou_, P)
            if pr and r.get('Δab') is not None:
                r.update(статус=ST_NE_PROVERENO, причина=pr)
            kadr_masks[pid] = sel
        else:                                                                           # тонкая часть: ось модели → линия на фото (локальная привязка), пиксели без пересвета
            os_m = os_tonkoj(chast & obshchaya, P['os_dolya']) & ~klip
            yp, xp, nad = privyazat_tonkuyu(os_m, al_mask, P)
            ym, xm = np.where(os_m)
            r = {'n': int(len(xm)), 'способ': 'ось (тонкая) → линия на фото', 'привязка': round(float(nad), 2)}
            Pt = {**P, 'min_px': P['min_px_tonkaya'], 'min_px_polovina': P['min_px_polovina_tonkaya']}
            pr = vorota_tonkoj(iou_, nad, P)
            if pr:
                r.update(статус=ST_NE_PROVERENO, причина=pr)
            else:
                ok = ~klip[np.clip(yp, 0, klip.shape[0] - 1), np.clip(xp, 0, klip.shape[1] - 1)]
                yp, xp = yp[ok], xp[ok]
                r.update(reshenie_chasti(lab_p[yp, xp], lab_m[ym, xm], _koord(yp, xp), _koord(ym, xm), Pt))
            kadr_masks[pid] = os_m
        r.update(имя=names[pid], метка=int(pid), доля=round(syroe / vsego, 4))
        chasti.append(r)
    sv = svertka(chasti, P)
    otv = {'итог': sv['итог'], 'причина': sv['причина'], 'не_совпали': sv['не_совпали'], 'IoU': round(float(iou_), 3), 'камера': {'yaw': key[0], 'el': key[1]},
           'источник_частей': istochnik, 'части': chasti, 'пороги': {k: (list(v) if isinstance(v, tuple) else v) for k, v in P.items()}}
    otv['_kadr'] = dict(mrgb=mrgb, prgb=al_rgb, sel=kadr_masks, mmask=mmask, chasti=chasti)
    return otv


def kadr_lista(k: dict, put: str, zagolovok: str = '') -> str:
    """Лист: фото | модель без света | пиксели, по которым мерили (цвет = часть), подписи Δab."""
    from PIL import Image, ImageDraw
    palitra = [(255, 60, 60), (60, 200, 60), (70, 120, 255), (255, 200, 40), (200, 80, 255), (40, 220, 220), (255, 140, 40), (160, 160, 160)]
    H, W = k['mrgb'].shape[:2]
    over = (k['mrgb'] * 0.35).astype(np.uint8)
    for i, (pid, sel) in enumerate(k['sel'].items()):
        over[sel] = palitra[i % len(palitra)]
    sheet = Image.new('RGB', (W * 3, H + 18 + 14 * (len(k['chasti']) + 1)), (24, 24, 24))
    for x, im in enumerate((k['prgb'], k['mrgb'], over)):
        sheet.paste(Image.fromarray(im), (x * W, 18))
    dr = ImageDraw.Draw(sheet)
    try:
        from PIL import ImageFont
        dr.font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 11)
    except OSError:
        pass
    dr.text((4, 2), zagolovok or 'фото | модель без света | пиксели мерки', fill=(255, 255, 255))
    for i, c in enumerate(k['chasti']):
        s = f"{c['имя']}: {c['статус']} Δab {c.get('Δab', '—')} (половины {c.get('Δab_половины', '—')}) фото {c.get('фото_Lab', '—')} модель {c.get('модель_Lab', '—')} {c.get('способ', '')}"
        dr.text((6, H + 20 + 14 * i), s, fill=palitra[list(k['sel']).index(c['метка']) % len(palitra)] if c['метка'] in k['sel'] else (200, 200, 200))
    sheet.save(put)
    return put


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('glb')
    ap.add_argument('foto')
    ap.add_argument('--chasti', help='папка с faces.npy и names.json')
    ap.add_argument('--out', default='.')
    ap.add_argument('--id', default=None)
    a = ap.parse_args(argv)
    imya = a.id or os.path.splitext(os.path.basename(a.glb))[0]
    otv = izmerit(a.glb, a.foto, a.chasti)
    k = otv.pop('_kadr')
    os.makedirs(a.out, exist_ok=True)
    kadr_lista(k, os.path.join(a.out, f'kadr-chasti-{imya}.png'), f"{imya}: {otv['итог']} · IoU {otv['IoU']} · {otv['источник_частей']}")
    with open(os.path.join(a.out, f'chasti-cvet-{imya}.json'), 'w', encoding='utf-8') as f:
        json.dump(otv, f, ensure_ascii=False, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o))
    print(imya, '→', otv['итог'], '·', otv['причина'], '· IoU', otv['IoU'], '·', otv['источник_частей'])
    for c in otv['части']:
        print('  ', c['имя'], c['статус'], c.get('Δab', '—'), c.get('Δab_половины', ''), c['доля'], c.get('причина', ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
