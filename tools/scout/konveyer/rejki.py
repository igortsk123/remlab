"""Кромки реек на фасаде корпусной мебели (шкаф-купе 93965:14065369684880576403: рейки дверей волнистые). Рейка в модели нарисована краской — по форме
её не видно, поэтому меряем ортоснимок фасада (перёд поставленной модели — +z): у длинной тонкой полосы, светлее или темнее фона, обе кромки должны быть прямыми.
Числа и пороги — `rules/forma-postanovka.json` (`rejki_*`, `korpus_roli`). Итог — пометка «глазом», не брак."""
import numpy as np
from scipy import ndimage

PROB_NA_PIKSEL = 4                                  # выборка точек поверхности на пиксель снимка; зерно постоянное — снимок один и тот же
PACHKA = 1_000_000


def _tekstura(mesh):
    mat = getattr(mesh.visual, 'material', None)
    tex = getattr(mat, 'baseColorTexture', None) or getattr(mat, 'image', None)
    uv = getattr(mesh.visual, 'uv', None)
    return (None, None) if tex is None or uv is None else (np.asarray(tex.convert('L')), np.asarray(uv, float))


def fasad(meshi: list, vys_sm: float, mm: float):
    """→ (снимок спереди: яркость, покрытие) с шагом `mm` мм на пиксель; высота предмета — по карточке. Нет краски — None."""
    import trimesh
    V = np.vstack([m.vertices for m in meshi])
    lo, hi = V.min(0), V.max(0)
    k = vys_sm * 10.0 / (hi[1] - lo[1])               # мм на единицу модели
    W, H = int((hi[0] - lo[0]) * k / mm) + 1, int((hi[1] - lo[1]) * k / mm) + 1
    zbuf, img = np.full(W * H, -np.inf), np.zeros(W * H)
    for n_m, m in enumerate(meshi):
        T, uv = _tekstura(m)
        if T is None:
            return None
        speredi = np.flatnonzero(m.face_normals[:, 2] > 0.3)
        if not len(speredi):
            continue
        chast = trimesh.Trimesh(m.vertices, m.faces[speredi], process=False)
        nado = int(chast.area * (k / mm) ** 2 * PROB_NA_PIKSEL)
        for n_p in range(0, nado, PACHKA):
            P, fi = trimesh.sample.sample_surface(chast, min(PACHKA, nado - n_p), seed=n_m * 1000 + n_p // PACHKA)
            bary = trimesh.triangles.points_to_barycentric(chast.triangles[fi], P)
            t = np.nan_to_num((uv[chast.faces[fi]] * bary[:, :, None]).sum(1)) % 1.0
            yarkost = T[((1 - t[:, 1]) * (T.shape[0] - 1)).astype(int), (t[:, 0] * (T.shape[1] - 1)).astype(int)]
            idx = np.clip(((hi[1] - P[:, 1]) * k / mm).astype(int), 0, H - 1) * W + np.clip(((P[:, 0] - lo[0]) * k / mm).astype(int), 0, W - 1)
            o = np.argsort(P[:, 2], kind='stable')                                # ближняя точка пикселя — последней: она и остаётся
            idx, z, yarkost = idx[o], P[o, 2], yarkost[o]
            vyshe = z > zbuf[idx]
            zbuf[idx[vyshe]] = z[vyshe]
            img[idx[vyshe]] = yarkost[vyshe]
    est = np.isfinite(zbuf).reshape(H, W)
    if not est.any():
        return None
    img = img.reshape(H, W)
    ryadom = ndimage.distance_transform_edt(~est, return_distances=False, return_indices=True)      # дырки выборки — цветом соседа
    return ndimage.median_filter(img[tuple(ryadom)], 3), ndimage.binary_closing(est, iterations=4)


def _polosy(img, vnutri, mm: float, R: dict):
    """Горизонтальные тонкие длинные полосы: по столбцам — верхняя и нижняя кромки (половина пика отклика, с долями пикселя)."""
    k = int(R['rejki_shirina_max_mm'] / mm) | 1
    T = img - ndimage.grey_opening(img, size=(k, 1))                                 # что светлее фона и уже k
    mask = ndimage.binary_opening((T > R['rejki_kontrast']) & vnutri, structure=np.ones((1, int(30 / mm))))
    lab, _ = ndimage.label(mask, structure=np.ones((3, 3)))
    dlina = R['rejki_dlina_min_mm'] / mm
    for i, (ys, xs) in enumerate(ndimage.find_objects(lab), 1):
        if xs.stop - xs.start < dlina:
            continue
        x, verh, niz = [], [], []
        for c in range(xs.start, xs.stop):
            r = np.flatnonzero(lab[ys, c] == i) + ys.start
            if not len(r) or r[-1] - r[0] + 1 > k:
                continue
            a, b = max(r[0] - 3, 0), min(r[-1] + 4, T.shape[0])
            p = T[a:b, c]
            pol = 0.5 * np.percentile(p, 90)
            j = np.flatnonzero(p >= pol)
            if not len(j):
                continue
            j0, j1 = j[0], j[-1]
            verh.append(a + j0 - ((p[j0] - pol) / max(p[j0] - p[j0 - 1], 1e-6) if j0 > 0 else 0))
            niz.append(a + j1 + ((p[j1] - pol) / max(p[j1] - p[j1 + 1], 1e-6) if j1 + 1 < len(p) else 0))
            x.append(c)
        if len(x) < dlina:
            continue
        x, verh, niz = np.array(x), np.array(verh), np.array(niz)
        t = niz - verh
        rovno = (t > 0.6 * np.median(t)) & (t < 1.5 * np.median(t))                  # стыки и слияния с соседним светлым — не кромка рейки
        if rovno.sum() >= 0.7 * dlina:
            yield x[rovno], verh[rovno], niz[rovno]


def _ot_pryamoj(x, y, mm: float) -> float:
    """95-й процентиль отклонения кромки от прямой, мм. Зубчатость мельче 2 см сглажена, по 2 см у концов (стыки) не судим; прямая — Тейла–Сена."""
    y = ndimage.median_filter(y, int(20 / mm) | 1)
    kraj = int(20 / mm)
    x, y = x[kraj:-kraj].astype(float), y[kraj:-kraj]
    i = np.arange(0, len(x), max(1, len(x) // 120))
    dx = x[i][:, None] - x[i][None, :]
    k = np.median(((y[i][:, None] - y[i][None, :]) / np.where(dx == 0, 1, dx))[dx > 0])
    r = y - k * x
    return float(np.percentile(np.abs(r - np.median(r)), 95) * mm)


def otrezki(img, vnutri, mm: float, R: dict) -> list:
    """Все длинные рейки снимка: {'napravlenie', 'dlina_sm', 'ot_niza_sm' | 'ot_levogo_sm', 'otklonenie_mm'}. Отклонение — меньшее из двух кромок:
    кривая рейка гнётся обеими, а одна рваная кромка — обычно слияние с соседним пятном."""
    itog = []
    H = img.shape[0]
    for napr, I, M in (('горизонтальная', img, vnutri), ('вертикальная', img.T, vnutri.T)):
        for znak in (1.0, -1.0):                                                     # светлые на тёмном и тёмные на светлом
            for x, v, n in _polosy(I * znak, M, mm, R):
                d = min(_ot_pryamoj(x, v, mm), _ot_pryamoj(x, n, mm))
                seredina = float(np.median((v + n) / 2))
                mesto = {'ot_niza_sm': round((H - seredina) * mm / 10)} if napr == 'горизонтальная' else {'ot_levogo_sm': round(seredina * mm / 10)}
                itog.append({'napravlenie': napr, 'dlina_sm': round(len(x) * mm / 10), **mesto, 'otklonenie_mm': round(d, 1)})
    return itog


def proverit(glb: str, kar: dict, R: dict):
    """→ (шаг для паспорта, текст «глазом» или None). Только корпусные роли (`korpus_roli`); нет краски или высоты — не проверено."""
    if not R.get('rejki_vorota', True):
        return {'status': 'vyklyuchen'}, None
    try:
        from . import postanovka as PO
    except ImportError:                               # боевой запуск зовёт соседей коротко
        import postanovka as PO
    if not PO.korpusnaya(kar.get('role'), R):
        return {'status': 'ne_primenimo'}, None
    karta = kar.get('card_cm')
    if not karta or not karta[1]:
        return {'status': 'ne_provereno', 'pochemu': 'нет высоты по карточке'}, None
    import trimesh
    sc = trimesh.load(glb, process=False)
    meshi = sc.dump(concatenate=False) if isinstance(sc, trimesh.Scene) else [sc]
    mm = float(R['rejki_mm_na_piksel'])
    snimok = fasad(list(meshi), float(karta[1]), mm)
    if snimok is None:
        return {'status': 'ne_provereno', 'pochemu': 'в файле нет краски спереди'}, None
    img, pokryto = snimok
    vnutri = ndimage.binary_erosion(np.pad(pokryto, 1), iterations=int(20 / mm))[1:-1, 1:-1]          # ближе 2 см к контуру — край самой мебели, не рейка
    vse = otrezki(img, vnutri, mm, R)
    krivye = sorted((o for o in vse if o['otklonenie_mm'] > R['rejki_porog_mm']), key=lambda o: -o['otklonenie_mm'])
    shag = {'status': 'ne_proshla' if krivye else 'proshla', 'chisla': {'reek': len(vse), 'krivyh': len(krivye), 'krivye': krivye[:8]}}
    if not krivye:
        return shag, None
    return shag, (f'кривые рейки на фасаде: {len(krivye)} из {len(vse)} длинных, кромка уходит от прямой до {krivye[0]["otklonenie_mm"]:g} мм '
                  f'(порог {R["rejki_porog_mm"]:g}) — смотрит глаз (пометка, не брак)')
