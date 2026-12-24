"""Шаг «цвет к фото» для бесцветных товаров (Z116, пятна на тёмных глянцевых; владелец TG 5150/5158/5162; задача рабочего 5 common, ❓32).

Зачем. Нейросеть краски (UltraTex) на тёмном глянце иногда рисует оранжево-коричневые пятна рядом с бликом (Фитч, Роудс; пробой видов доказано: пятна уже в видах
нейросети, запекание их лишь переносит). У товара, чьё фото бесцветное (чёрное, серое, белое), любой заметный цвет на модели — чужой.

Что делает. Если фото бесцветное (медиана цветности ≤ `foto_hroma_med_max`, 95-й процентиль ≤ `foto_hroma_p95_max`), то у каждого текселя цвета, чья цветность (a*, b*) дальше `lo`…`hi`
от цветности фото (медиана a*, b* вырезки), цветность подтягивается к цветности фото; светлота L* НЕ меняется (блик остаётся бликом). Пиксели фото не переносятся.
Цветной товар шаг не трогает (`ne_primenyaetsya`): у него «чужой» цвет по одной цветности не отличить от настоящего (Теджонс — настоящее дерево).
Текселы, которые не дальше `lo` от цвета фото, остаются байт в байт.

Статусы: proshla (подогнано или и так чисто), ne_primenyaetsya (цветное фото), ne_provereno (подгонять пришлось слишком много — смотреть глазом, файл не меняем). В GLB меняется ТОЛЬКО картинка цвета (как у
`dozalivka_k3`): блеск, материал, нормали, сетка — как были. ВЫКЛЮЧЕНО: ни в одном `shagi-*.json` не подключено; подключить — после того, как владелец увидит «было | стало» (P-059).
Подключение (потом): в варианте `shagi-k6` шаг `"cvet": {"modul": "tools.scout.konveyer.cvet_k_foto", "vhod": ["glb_forma", "rgba"], "mashina": false, "ocenka_dollary": 0.0, "versiya": "1"}`
между `forma` и `upak` (выход `glb_cvet`, его уже берёт `upak`). Пороги — словарь DEFAULTS ниже (ID товаров в коде нет).
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), os.path.join(os.path.dirname(SCOUT), 'assets')):
    if _p not in sys.path:
        sys.path.append(_p)

ITOG_CHISTO, ITOG_PODOGNANO, ITOG_NE_CVET, ITOG_NE = 'chisto', 'podognano', 'cvetnoj', 'ne_provereno'

DEFAULTS = {
    'foto_hroma_med_max': 6.0,    # фото «бесцветное»: медиана цветности вырезки не больше этого (Lab chroma)
    'foto_hroma_p95_max': 14.0,   # и 95-й процентиль не больше этого (на фото нет настоящего цвета)
    'lo': 3.0,                    # дальше этого от цвета фото (+ разброс фото) цвет начинает подтягиваться
    'hi': 9.0,                    # дальше этого — подтянут полностью (между lo и hi — плавно)
    'zalivat_ot': 0.002,          # доля подтянутых текселов меньше — файл «чист», не трогаем
    'dolya_max': 0.5,             # подтянуто больше половины картинки — это не пятна, а цвет текстуры; смотреть глазом, файл не меняем
    'erozia_foto_px': 3,          # край вырезки (подпись, тень, кайма) в цвет фото не берём
    'svetlota': False,            # «стало 2»: в заплатке подтягивать и светлоту к соседним местам (по умолчанию выкл. — владелец выбирает по странице было | стало | стало 2)
    'svetlota_sigma_dolya': 1 / 128,   # размах «соседних мест» в долях стороны картинки (2048 → 16 px)
    'zaplata_kaima_px': 2,        # кайма заплаты, где светлота тоже подтягивается (плавно)
    'blok': 256,                 # строк за раз (4096² в float32 целиком в память не кладём)
}


def srgb_to_lab(rgb):
    import numpy as np
    c = rgb.astype(np.float32) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]], np.float32)
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883], np.float32)
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1).astype(np.float32)


def lab_to_srgb(lab):
    import numpy as np
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200

    def inv(t):
        return np.where(t ** 3 > 0.008856, t ** 3, (t - 16 / 116) / 7.787)
    xyz = np.stack([inv(fx) * 0.95047, inv(fy), inv(fz) * 1.08883], -1)
    m = np.array([[3.2404542, -1.5371385, -0.4985314], [-0.9692660, 1.8760108, 0.0415560], [0.0556434, -0.2040259, 1.0572252]], np.float32)
    c = np.clip(xyz @ m.T, 0, 1)
    c = np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)
    return np.clip(np.round(c * 255), 0, 255).astype(np.uint8)


def cvet_foto(rgba: str, R: dict | None = None) -> dict:
    """Цвет вырезки в Lab: {'ab': (a, b) — медиана, 'hroma_med', 'hroma_p95', 'razbros' — 95-й процентиль расстояния до медианы, 'bescvetnoe': bool} или {'oshibka': текст}."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    R = R or DEFAULTS
    im = np.asarray(Image.open(rgba).convert('RGBA'))
    vnutri = ndimage.binary_erosion(im[..., 3] > 200, iterations=int(R['erozia_foto_px']))
    if not vnutri.any():
        return {'oshibka': 'в вырезке нет товара — сверить не с чем'}
    px = im[..., :3][vnutri]
    if len(px) > 100000:
        px = px[np.random.RandomState(0).choice(len(px), 100000, replace=False)]
    lab = srgb_to_lab(px)
    ab = np.median(lab[:, 1:], axis=0)
    hr = np.hypot(lab[:, 1], lab[:, 2])
    razbros = float(np.percentile(np.hypot(lab[:, 1] - ab[0], lab[:, 2] - ab[1]), 95))
    med, p95 = float(np.median(hr)), float(np.percentile(hr, 95))
    return {'ab': (float(ab[0]), float(ab[1])), 'hroma_med': med, 'hroma_p95': p95, 'razbros': razbros,
            'bescvetnoe': med <= R['foto_hroma_med_max'] and p95 <= R['foto_hroma_p95_max']}


def podognat(tex, ab, razbros: float, R: dict | None = None):
    """tex: uint8 H×W×3 → (новая картинка, доля подтянутых текселов). Тексел ближе `lo` к цвету фото остаётся байт в байт.
    Светлота L* по умолчанию не меняется (блик остаётся). `R['svetlota']` = True («стало 2»): в самой заплатке светлота ещё и подтягивается к соседним местам картинки
    (блик рисовался нейросетью вместе с оранжевым — он такой же чужой); вне заплатки и её каймы — байт в байт."""
    import numpy as np
    from scipy import ndimage
    R = R or DEFAULTS
    lo, hi = R['lo'] + razbros, R['hi'] + razbros
    cel = np.asarray(ab, np.float32)
    H, W = tex.shape[:2]
    out = np.empty_like(tex)
    n = 0
    svet = bool(R.get('svetlota'))
    L = np.empty((H, W), np.float32) if svet else None
    wfull = np.empty((H, W), np.float32) if svet else None
    for y0 in range(0, H, int(R['blok'])):
        blk = tex[y0:y0 + int(R['blok'])]
        lab = srgb_to_lab(blk)
        d = np.hypot(lab[..., 1] - cel[0], lab[..., 2] - cel[1])
        w = np.clip((d - lo) / (hi - lo), 0, 1)[..., None]
        lab2 = lab.copy()
        lab2[..., 1:] = (1 - w) * lab[..., 1:] + w * cel
        out[y0:y0 + len(blk)] = np.where(w > 0, lab_to_srgb(lab2), blk)
        n += int((w[..., 0] > 0.5).sum())
        if svet:
            L[y0:y0 + len(blk)], wfull[y0:y0 + len(blk)] = lab[..., 0], w[..., 0]
    if svet and (wfull > 0).any():
        zaplata = ndimage.binary_dilation(wfull > 0, iterations=int(R['zaplata_kaima_px']))
        valid = (~zaplata).astype(np.float32)
        sigma = max(4.0, H * float(R['svetlota_sigma_dolya']))
        num = ndimage.gaussian_filter(L * valid, sigma)
        den = ndimage.gaussian_filter(valid, sigma)
        glob = float(np.median(L[~zaplata])) if (~zaplata).any() else float(np.median(L))
        Lsos = np.where(den > 0.05, num / np.maximum(den, 1e-6), glob)            # внутри большой заплаты соседей нет — берём медиану всей картинки вне заплат
        mix = np.maximum(zaplata.astype(np.float32), ndimage.gaussian_filter(zaplata.astype(np.float32), 1.5))   # внутри заплаты 1, наружу плавно к 0
        mix = np.where(mix < 0.05, 0.0, mix).astype(np.float32)                    # дальний хвост обрезан: вне каймы — байт в байт
        for y0 in range(0, H, int(R['blok'])):
            sl = slice(y0, min(y0 + int(R['blok']), H))
            m = mix[sl]
            if not (m > 0.001).any():
                continue
            lab = srgb_to_lab(out[sl])                                            # цвет уже подтянут — меняем только светлоту
            lab[..., 0] = lab[..., 0] + m * (Lsos[sl] - lab[..., 0])
            out[sl] = np.where((m > 0.001)[..., None], lab_to_srgb(lab), out[sl])
    return out, n / float(H * W)


def _kartinka_cveta(glb: str):
    """Единственная картинка базового цвета GLB → uint8 H×W×3."""
    import io

    import numpy as np
    from PIL import Image

    import material_stage as MS
    doc, binb = MS.read_glb(glb)
    bazy = {doc['textures'][m['pbrMetallicRoughness']['baseColorTexture']['index']]['source']
            for m in doc.get('materials', []) if 'baseColorTexture' in m.get('pbrMetallicRoughness', {})}
    if len(bazy) != 1:
        raise ValueError(f'картинок цвета {len(bazy)}, ждём одну')
    v = doc['bufferViews'][doc['images'][bazy.pop()]['bufferView']]
    o = v.get('byteOffset', 0)
    Image.MAX_IMAGE_PIXELS = None
    return np.asarray(Image.open(io.BytesIO(binb[o:o + v['byteLength']])).convert('RGB'))


def proverit(glb: str, rgba: str, R: dict | None = None) -> dict:
    """Меряет и при нужде подгоняет цвет `glb` НА МЕСТЕ → {'itog': chisto | podognano | cvetnoj | ne_provereno, 'prichina', 'chisla'}. Файл меняется только при `podognano`."""
    R = R or DEFAULTS
    chisla = {}

    def itog(kod, prichina=''):
        chisla['cvet_k_foto_itog'] = kod
        return {'itog': kod, 'prichina': prichina, 'chisla': chisla}

    f = cvet_foto(rgba, R)
    if 'oshibka' in f:
        return itog(ITOG_NE, f['oshibka'])
    chisla.update(foto_hroma_med=round(f['hroma_med'], 2), foto_hroma_p95=round(f['hroma_p95'], 2), foto_razbros=round(f['razbros'], 2))
    if not f['bescvetnoe']:
        return itog(ITOG_NE_CVET, f"фото цветное (цветность медиана {f['hroma_med']:.1f}, p95 {f['hroma_p95']:.1f}) — по одной цветности чужой цвет не отличить")
    try:
        tex = _kartinka_cveta(glb)
    except Exception as e:  # noqa: BLE001 — не прочли файл ≠ чисто
        return itog(ITOG_NE, f'не прочитал картинку цвета: {type(e).__name__}: {str(e)[:120]}')
    novaya, dolya = podognat(tex, f['ab'], f['razbros'], R)
    chisla['podtyanuto_dolya'] = round(dolya, 4)
    if dolya < R['zalivat_ot']:
        return itog(ITOG_CHISTO)
    if dolya > R['dolya_max']:
        return itog(ITOG_NE, f"подтягивать пришлось {dolya * 100:.0f} % картинки (порог {R['dolya_max'] * 100:.0f} %) — это цвет текстуры, не пятна: посмотреть глазом, файл не меняю")
    from tools.scout.konveyer import dozalivka_k3 as DZ
    DZ._zamenit_cvet(glb, glb + '.cvf', novaya)                                  # меняется только картинка цвета, остальное — байт в байт
    os.replace(glb + '.cvf', glb)
    return itog(ITOG_PODOGNANO, f'подтянуто к цвету фото {dolya * 100:.1f} % картинки')


def run(tovar, kontekst):
    """Шаг «cvet» по договору `kontrakt.py`: `glb_forma` + `rgba` → `glb_cvet` (только если подогнано). ВЫКЛЮЧЕН: ни в одном `shagi-*.json` не подключён."""
    import shutil

    from tools.scout.konveyer import kodom as KD
    from tools.scout.konveyer import kontrakt as K
    if KD.est(tovar):
        return K.ne_primenyaetsya('модель строит код — краски генератора нет')
    try:
        src = tovar.fayl('glb_forma')
        foto = tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    dst = tovar.novyj_put('glb_cvet')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    try:
        r = proverit(dst, foto)
    except Exception as e:  # noqa: BLE001 — сбой проверки не брак товара: «не проверено» ≠ «чисто»
        r = {'itog': ITOG_NE, 'prichina': f'сбой: {type(e).__name__}: {str(e)[:120]}', 'chisla': {'cvet_k_foto_itog': ITOG_NE}}
    izmeneno = r['itog'] == ITOG_PODOGNANO and K.sha_fayla(dst) != K.sha_fayla(src)
    if not izmeneno:
        os.remove(dst)                                                           # без изменений дальше идёт прежний файл
    if r['itog'] == ITOG_NE:
        return K.ne_provereno('цвет к фото не проверен: ' + r['prichina'], chisla=r['chisla'])
    if r['itog'] == ITOG_NE_CVET:
        return K.ne_primenyaetsya(r['prichina'])
    return K.Rezultat(status='proshla', prichina=r['prichina'], chisla=r['chisla'], vyhod={'glb_cvet': dst} if izmeneno else {})
