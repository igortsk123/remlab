"""Очистка краски на готовой модели ДО шага цвета: Г1 «нет на фото → краска своей части» и Г3 «снять блеск и рельеф в краске» (Z116, совет 25.12
`T-20261222-k6-clore/sovet-pyatna-ultratex.md`; слова владельца TG 5558/5560). Наш код, процессор, платного нет. Запекание (gen) не трогаем: хеш готовых не меняется,
это отдельный шаг над `glb_forma` (новый файл, исходный не правится).

Г1. Места, где генератор ВЫДУМАЛ краску (зад, верх, низ — дерево на белом шкафу, чёрные «окна» на тумбе), перекрашиваем в краску своей части с видимой с фото стороны.
  Что считаем выдуманным (две причины, объединяем):
    1) цвет, которого нет на фото, — тот же расчёт, что у мерки, ОДНО место `paint_color_check.chuzhie_grani` (что мерка зовёт чужим, то правка и красит);
    2) грань, которой фото не видит (косинус нормали с камерой фото ≤ `vid_cos`: зад, бок, верх, низ), и её краска дальше `de_chuzhoe` (ΔE) от ВСЕХ красок части на видимой стороне.
  Краски части на видимой стороне — «центры материалов» (та же мерка, что у доли пятен c7: медиана по площади, дальше — самый плотный круг ΔE `de_chuzhoe` среди не вошедших,
  если в нём ≥ `centr_min_dolya` площади, до `centr_max` центров): настоящий второй цвет, видный на фото, сзади не затираем; выдуманный — красим в ближайший центр.
  Видимой фото своей краски меньше `opora_min_dolya` площади части — опоры нет, часть не трогаем (пишем почему).
  Перекраска по текселям: a*, b* и светлота центра; мелкую светлотную фактуру (высокие частоты L) сохраняем с запасом `faktura_k`, не больше `faktura_cap`. Край смягчаем.
Г3. Свет и рельеф, ставшие краской. Светлота выше 97-й доли предмета НА ФОТО (+ запас) — блеск — сжимается к ней (мягко, коэффициент `blesk_k`); ниже 3-й доли фото
  (− запас) — то же вверх; тёмные пятна рельефа (темнее локальной медианы больше `relef_porog` L) тянутся к медиане. Всё это — только светлота, оттенок не трогаем.
Мерка (числа до/после, одной строкой в отчёте): доля пятен (по c7, `sh0/dolya_pyaten.py`: площадь дальше ΔE `pyatno_de` от всех центров материалов модели), «нет на фото»
  (та же мерка, что у шага цвета), доля светлее фото (тексели светлее 97-й доли фото + `svetlee_zapas`), доля тёмных выбросов рельефа.

Порядок (проба 25.12, директор, ❓64): Г1 ставим ПОСЛЕ шага цвета — цвет двигает видимое и невидимое по-разному, и перекраска до цвета расходится с ним
  (Венда: пятна после цвета 13,9 %, Г1 после цвета — 5,6 %, до цвета — 9,3 %). Вход — распакованный `glb_cvet.glb`; упаковка — в шаге, который это вызывает.
`--vidimoe` (только когда на фото таких пятен нет, решает человек по фото): цель — и ВИДИМАЯ грань дальше ΔE 20 от красок части (`vidimoe_de`).

  python kraska_ochistka.py <glb> <фото-rgba.png> <выход.glb> [--g1] [--g3] [--vidimoe] [--merka] [--otchet файл.json]
Без ключей — обе правки. `--merka` — только числа, выход не пишется. Не смогли найти ракурс фото — модель не трогаем, говорим «ne_provereno» и почему (копия входа в выход).
Пороги — `DEFAULTS` ниже; ID товаров в коде нет.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
KOREN = os.path.dirname(os.path.dirname(SCOUT))
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT, KOREN):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULTS = {
    'de_chuzhoe': 10.0,        # Г1: невидимая фото грань дальше этого ΔE от всех красок части на видимой стороне — перекрашиваем; радиус центра материала — тот же
    'vidimoe_de': 0.0,         # Г1, по слову директора и только когда на фото таких пятен нет: и ВИДИМАЯ грань дальше этого ΔE (обычно 20) от всех красок части — тоже цель; 0 — выключено
    'vid_cos': 0.15,          # грань «видна фото», если косинус нормали с направлением на камеру фото больше этого
    'opora_min_dolya': 0.03,   # опора части — не меньше этой доли её площади
    'centr_min_dolya': 0.08,   # настоящий материал: центр берём, если в его круге не меньше этой доли площади (как у мерки пятен c7)
    'centr_max': 3,            # центров материалов не больше
    'faktura_k': 0.6,          # сколько мелкой светлотной фактуры оставляем в перекрашенном месте
    'faktura_cap': 10.0,       # и не больше ± столько L
    'faktura_sigma': 6.0,      # «мелкая» — выше этой частоты (размытие в текселях)
    'kraj_px': 1,              # расширение маски на текселя (отступ развёртки и половинные текселя на шве острова)
    'pero_sigma': 1.2,         # смягчение края перекраски, текселей
    'blesk_percentil': 97.0,   # Г3: «светлее предмета на фото» — этот процентиль светлоты фото…
    'blesk_zapas': 3.0,        # …плюс запас, L
    'blesk_k': 0.15,           # что остаётся от превышения
    'temn_percentil': 3.0,     # снизу — тем же способом
    'temn_zapas': 5.0,
    'relef_okno': 31,          # окно локальной медианы светлоты, текселей (нечётное)
    'relef_porog': 15.0,       # тёмное пятно рельефа: темнее медианы окна больше этого L
    'relef_k': 0.25,           # что остаётся от глубины пятна
    'svet_vkl': 1,             # Г3: снимать блеск и рельеф (1) или нет (0): шаг цвета k6t берёт из Г3 только решётку (Z116, директор 25.12)
    'setka_vkl': 1,            # Г3б: снимать найденную решётку (1) или нет (0)
    'setka_sigma': 8.0,        # …размытие по ней, текселей (больше шага клеток), и зерно ткани сверху (шум σ0,9 текселя, размах как у ткани рядом — std L 6)
    'setka_zerno': 6.0,
    'setka_kolco': 40,         # ткань вокруг решётки (текселей) — по ней берём уровень, оттенок и зерно
    'setka_pero': 6.0,        # смягчение края решётки, текселей
    'setka_ds': 4,             # поиск решётки на уменьшенной в столько раз светлоте
    'setka_okno': 17,          # окно светлого уровня (уменьшенных текселей, нужно захватывать несколько клеток)
    'setka_percentil': 80.0,   # светлый уровень — эта доля окна
    'setka_porog': 8.0,        # «тёмный» (на уменьшенной светлоте) — темнее светлого уровня больше чем на столько L
    'setka_plotn_okno': 25,    # плотность тёмных — окно…
    'setka_plotnost': 0.2,     # …и решётка там, где их больше этой доли
    'setka_tolshina': 12,      # …и не рамка: после стирания этого числа уменьшенных текселей по краю остаётся не меньше setka_tolshina_dolya площади области
    'setka_tolshina_dolya': 0.3,
    'setka_min_dolya': 0.01,   # решётка — область не меньше этой доли текстуры (швы и точки меньше)
    'pyatno_de': 10.0,        # мерка: «пятно» — грань дальше этого ΔE от всех центров материалов модели
    'okno_granej': 32,        # мерка: цвет грани — среднее по этому числу ближайших граней (окно по ткани: крапинка букле, сетка, зерно — не пятно); 0/1 — по одной грани, как раньше
    'svetlee_zapas': 5.0,      # мерка: «светлее фото» — выше 97-й доли фото больше чем на столько L
    'vybros_porog': 15.0,      # мерка: «тёмный выброс» — темнее локальной медианы больше чем на столько L (на `relef_porog` — по умолчанию то же число)
}


# ─────────────────────────── вход ───────────────────────────
def preobrazovanie_uv(j: dict) -> tuple[float, float, float, float, float, float] | None:
    """`KHR_texture_transform` базовой текстуры первого материала (его пишет упаковщик: UV модели лежат в 0…0,0625, масштаб ×16 возвращает их в 0…1) →
    (a, b, c, d, ox, oy): u' = a·u + b·v + ox, v' = c·u + d·v + oy — как в glTF: сдвиг · поворот · масштаб. Нет расширения или оно единичное — None."""
    try:
        e = j['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['extensions']['KHR_texture_transform']
    except (KeyError, IndexError, TypeError):
        return None
    sx, sy = (e.get('scale') or [1.0, 1.0])[:2]
    ox, oy = (e.get('offset') or [0.0, 0.0])[:2]
    r = float(e.get('rotation') or 0.0)
    m = (math.cos(r) * sx, math.sin(r) * sy, -math.sin(r) * sx, math.cos(r) * sy, float(ox), float(oy))
    return None if all(abs(x - y) < 1e-12 for x, y in zip(m, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))) else m


def primenit_uv(uv: np.ndarray, m: tuple | None) -> np.ndarray:
    """UV (n,2) через `preobrazovanie_uv`; m=None — как есть."""
    if m is None:
        return uv
    a, b, c, d, ox, oy = m
    return np.stack([a * uv[:, 0] + b * uv[:, 1] + ox, c * uv[:, 0] + d * uv[:, 1] + oy], axis=1)


def proverka_uv(uv: np.ndarray, dopusk: float = 0.01) -> str:
    """Защита мерки: после загрузки UV обязаны лежать в 0…1 и занимать текстуру, а не угол. Вне 0…1 — «UV вне 0…1» (не применён сдвиг или файл с повтором текстуры);
    весь размах < 0,5 по обеим осям — «UV сидят в углу» (не применено `KHR_texture_transform`). Всё в порядке — пустая строка (иначе мерка и правка модель не трогают)."""
    lo, hi = uv.min(axis=0), uv.max(axis=0)
    if (lo < -dopusk).any() or (hi > 1.0 + dopusk).any():
        return 'UV вне 0…1: x %.3f…%.3f, y %.3f…%.3f' % (lo[0], hi[0], lo[1], hi[1])
    if hi[0] - lo[0] < 0.5 and hi[1] - lo[1] < 0.5:
        return 'UV сидят в углу текстуры (размах x %.3f, y %.3f): преобразование текстуры не применено' % (hi[0] - lo[0], hi[1] - lo[1])
    return ''


def zagruzit(glb: str) -> dict:
    """GLB (один примитив с UV, как у формы Comfy) → всё нужное: текстура, вершины, грани, UV вершин (glTF, v вниз), центры UV, площади, цвет граней.
    `KHR_texture_transform` применяем: без него UV упакованного файла сидят в углу текстуры, и цвет граней, пятна и «нет на фото» считаются по чужим текселям."""
    import a1_tone as A
    import color_fidelity as CF
    import paint_color_check as PCC
    j, binc, ii, tex, V, F, uvc = CF.load_glb(glb)
    prim = j['meshes'][0]['primitives'][0]
    uv = A.accessor_array(j, binc, prim['attributes']['TEXCOORD_0']).astype(np.float64)
    m = preobrazovanie_uv(j)
    uv, uvc = primenit_uv(uv, m), primenit_uv(uvc, m)
    p = V[F]
    area = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return {'j': j, 'binc': binc, 'tex': tex, 'V': V, 'F': F, 'uv': uv, 'uvc': uvc, 'area': area, 'lab': PCC.srgb_to_lab(CF.face_colors(tex, uvc))}


def kamera_foto(g: dict, foto: str) -> tuple[tuple | None, str]:
    """Ракурс фото на модели — теми же функциями, что у шага цвета. → ((yaw, el, rx=0), '') или (None, причина)."""
    import color_fidelity as CF
    from tools.scout.konveyer import shag_cvet as SC
    R = dict(CF.rules())
    R.update({'enabled': True, 'l_only': False, 'cluster_l_weight': 0.3, 'dark_l': 0})
    prgb, pmask = CF.load_photo(foto)
    key, iou = CF.camera(g['V'], g['F'], pmask, R)
    key, _ = SC.kamera_sverhu(g['V'], g['F'], pmask, key, iou, R, SC.DEFAULTS)
    yaw, otkaz, _zap = SC.rakurs_ot_pereda(g['V'], g['F'], CF.face_colors(g['tex'], g['uvc']), prgb, pmask, key[0], key[1], SC.DEFAULTS)
    if otkaz:
        return None, otkaz
    return (float(yaw), float(key[1]), 0.0), ''


def tsveta_foto(foto: str, rules: dict, papka: str) -> np.ndarray:
    """Цвета предмета на фото (Lab): по прозрачности вырезки, как в шаге цвета."""
    import paint_color_check as PCC
    from PIL import Image
    im = Image.open(foto).convert('RGBA')
    bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    rgb = os.path.join(papka, 'foto.jpg')
    bg.convert('RGB').save(rgb, quality=95)
    maska = None
    if im.getchannel('A').getextrema()[0] < 128:
        maska = os.path.join(papka, 'foto-a.png')
        im.getchannel('A').save(maska)
    return PCC.photo_lab(rgb, rules, maska)


# ─────────────────────────── грани → тексели ───────────────────────────
def kosinus_k_kamere(V: np.ndarray, F: np.ndarray, kamery) -> np.ndarray | None:
    """Косинус нормали грани с направлением на камеру фото. Нормали вывернуты (объём ≤ 0) — None: видимость не определить."""
    import paint_color_check as PCC
    tri = V[F] - V.mean(axis=0)
    if float(np.einsum('ij,ij->i', tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) <= 0:
        return None
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    return PCC._kosinusy(n, kamery)


def rastr_granej(uv: np.ndarray, F: np.ndarray, sel: np.ndarray, H: int, W: int) -> np.ndarray:
    """Маска текселей, закрытых выбранными гранями (развёртка glTF: v вниз, как у `face_colors`). Подпиксельная точность 1/16."""
    import cv2
    img = np.zeros((H, W), np.uint8)
    idx = np.where(sel)[0]
    px = uv * np.array([W, H], dtype=np.float64)
    for s in range(0, len(idx), 40000):
        tri = np.round(px[F[idx[s:s + 40000]]] * 16).astype(np.int32)
        cv2.fillPoly(img, list(tri), 255, lineType=cv2.LINE_8, shift=4)
    return img > 0


def maska_tekselej(uv, F, cel: np.ndarray, H: int, W: int, P: dict) -> np.ndarray:
    """Тексели целевых граней: грани, которые остаются, выигрывают на общем шве (их края не красим), а отступ вокруг островов красим на `kraj_px`."""
    import cv2
    t = rastr_granej(uv, F, cel, H, W)
    ostalnye = rastr_granej(uv, F, ~cel, H, W)
    m = t & ~ostalnye
    if P['kraj_px'] > 0:
        k = 2 * int(P['kraj_px']) + 1
        m = cv2.dilate(m.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool) & ~ostalnye
    return m


# ─────────────────────────── Г1 ───────────────────────────
def vybrat_celi(g: dict, kos: np.ndarray | None, chuzhie: np.ndarray, metki: np.ndarray, P: dict) -> tuple[np.ndarray, dict]:
    """Какие грани перекрашивать и в какую краску. `chuzhie` — «цвета нет на фото» (мерка), `metki` — часть на грань (у конвейера 6т одна).
    → (маска граней, {часть: отчёт с центрами «опоры»}, номер ближайшего центра своей части на каждую грань; −1 — не цель)."""
    lab, area = g['lab'], g['area']
    cel = np.zeros(len(lab), dtype=bool)
    celi_k = np.full(len(lab), -1, dtype=np.int64)
    opora_tbl: dict = {}
    vidna = np.zeros(len(lab), dtype=bool) if kos is None else kos > P['vid_cos']
    for p in np.unique(metki):
        msk = metki == p
        a_p = float(area[msk].sum()) or 1.0
        ok = msk & vidna & ~chuzhie
        rep: dict = {'площадь_доля': round(a_p / float(area.sum()), 4)}
        if float(area[ok].sum()) < P['opora_min_dolya'] * a_p:
            rep.update({'опоры': None, 'почему': 'видимой фото своей краски меньше %.0f %% части — опоры нет, часть не трогаем' % (100 * P['opora_min_dolya'])})
            opora_tbl[int(p)] = rep
            continue
        centry = tsentry_materialov(lab[ok], area[ok], P['de_chuzhoe'], P['centr_min_dolya'], int(P['centr_max']))
        d = np.linalg.norm(lab[:, None, :] - centry[None, :, :], axis=2)
        blizh = d.argmin(1)
        de = d.min(1)
        cel_p = msk & chuzhie
        if kos is not None:
            cel_p |= msk & ~vidna & (de > P['de_chuzhoe'])
            if P['vidimoe_de'] > 0:
                cel_p |= msk & vidna & (de > P['vidimoe_de'])
        cel |= cel_p
        celi_k[cel_p] = blizh[cel_p]
        rep.update({'опоры': [[round(float(x), 1) for x in c] for c in centry], 'перекрашено_доля_части': round(float(area[cel_p].sum()) / a_p, 4)})
        opora_tbl[int(p)] = rep
    return cel, opora_tbl, celi_k


def perekrasit(tex: np.ndarray, cel_tex: np.ndarray, ref_lab: np.ndarray, P: dict) -> np.ndarray:
    """Тексели маски → краска опоры (a*, b*, светлота) + мелкая светлотная фактура, край смягчён. Остальное — как было."""
    import cv2
    import color_fidelity as CF
    if not cel_tex.any():
        return tex
    ys, xs = np.where(cel_tex)
    y0, y1, x0, x1 = max(0, ys.min() - 16), min(tex.shape[0], ys.max() + 17), max(0, xs.min() - 16), min(tex.shape[1], xs.max() + 17)
    sub = tex[y0:y1, x0:x1]
    m = cel_tex[y0:y1, x0:x1].astype(np.float32)
    lab = CF.rgb_to_lab(sub).astype(np.float32)
    L = lab[..., 0]
    s = float(P['faktura_sigma'])
    dolya = cv2.GaussianBlur(m, (0, 0), s)
    L_gl = cv2.GaussianBlur(L * m, (0, 0), s) / np.maximum(dolya, 1e-4)
    hp = np.clip((L - L_gl) * float(P['faktura_k']), -P['faktura_cap'], P['faktura_cap'])
    nov = np.empty_like(lab)
    nov[..., 0] = np.clip(float(ref_lab[0]) + hp, 0.0, 100.0)
    nov[..., 1], nov[..., 2] = float(ref_lab[1]), float(ref_lab[2])
    alfa = m if P['pero_sigma'] <= 0 else np.where(m > 0, 1.0, np.clip(cv2.GaussianBlur(m, (0, 0), float(P['pero_sigma'])), 0.0, 1.0))
    out = lab * (1.0 - alfa[..., None]) + nov * alfa[..., None]
    rgb, _ = CF.lab_to_rgb(out.astype(np.float64))
    res = tex.copy()
    izm = alfa > 0.01
    sub_new = sub.copy()
    sub_new[izm] = np.round(rgb[izm]).astype(np.uint8)
    res[y0:y1, x0:x1] = sub_new
    return res


# ─────────────────────────── Г3 ───────────────────────────
def svetlota(tex: np.ndarray) -> np.ndarray:
    """L* каждого текселя, float32 (кусками по строкам — память)."""
    import color_fidelity as CF
    L = np.empty(tex.shape[:2], np.float32)
    for r in range(0, tex.shape[0], 512):
        L[r:r + 512] = CF.rgb_to_lab(tex[r:r + 512])[..., 0]
    return L


def relef_otklonenie(L: np.ndarray, okno: int) -> np.ndarray:
    """На сколько L темнее локальной медианы окна (≥ 0): рельеф, ставший тёмной краской."""
    import cv2
    L8 = np.clip(np.round(L * 2.55), 0, 255).astype(np.uint8)
    med = cv2.medianBlur(L8, int(okno)).astype(np.float32) / 2.55
    return np.maximum(med - L, 0.0), med


def snyat_svet(tex: np.ndarray, maska: np.ndarray, foto_L: np.ndarray, P: dict, relef: bool = True) -> tuple[np.ndarray, dict]:
    """Г3: светлота предмета ограничена снизу и сверху тем, что видно на фото; тёмные пятна рельефа — к локальной медиане. Меняется только L*; a*, b* — как были.
    `maska` — тексели, где красим (острова развёртки + отступ). → (новая текстура, числа)."""
    import color_fidelity as CF
    cap = float(np.percentile(foto_L, P['blesk_percentil'])) + P['blesk_zapas']
    pol = float(np.percentile(foto_L, P['temn_percentil'])) - P['temn_zapas']
    L = svetlota(tex)
    L1 = L.copy()
    verh = maska & (L > cap)
    niz = maska & (L < pol)
    L1[verh] = cap + (L[verh] - cap) * P['blesk_k']
    L1[niz] = pol - (pol - L[niz]) * P['blesk_k']
    chisla = {'потолок_L': round(cap, 1), 'пол_L': round(pol, 1), 'сжато_светлых_доля': round(float(verh.sum()) / max(int(maska.sum()), 1), 4),
              'подтянуто_тёмных_доля': round(float(niz.sum()) / max(int(maska.sum()), 1), 4)}
    if relef:
        dev, med = relef_otklonenie(L1, P['relef_okno'])
        w = np.clip((dev - P['relef_porog']) / max(P['relef_porog'], 1e-6), 0.0, 1.0) * maska
        cel = med - dev * P['relef_k']
        L1 = L1 + w * (cel - L1)
        chisla['рельеф_тёмных_доля'] = round(float((w > 0).sum()) / max(int(maska.sum()), 1), 4)
    izm = maska & (np.abs(L1 - L) > 0.05)
    if not izm.any():
        return tex, chisla
    out = tex.copy()
    ys, xs = np.where(izm)
    for r in range(ys.min(), ys.max() + 1, 512):
        r1 = min(r + 512, ys.max() + 1)
        sl = izm[r:r1]
        if not sl.any():
            continue
        lab = CF.rgb_to_lab(tex[r:r1])
        lab[..., 0] = np.where(sl, L1[r:r1], lab[..., 0])
        rgb, _ = CF.lab_to_rgb(lab)
        blok = out[r:r1]
        blok[sl] = np.round(rgb[sl]).astype(np.uint8)
    return out, chisla


def setka_maska(L: np.ndarray, P: dict) -> np.ndarray:
    """Решётка на текстуре (Риббл-7: на сиденье видна сетка тёмных клеток): большая плотная область, где много текселей темнее «светлого уровня» окна (80-я доля);
    одиночные тёмные точки (винты, ножки) и узкие швы — не решётка. Считаем на уменьшенной в `setka_ds` раз L. → маска решётки HxW bool."""
    import cv2
    from scipy import ndimage
    H, W = L.shape
    D = int(P['setka_ds'])
    Ld = cv2.resize(L, (max(W // D, 1), max(H // D, 1)), interpolation=cv2.INTER_AREA)
    ref = ndimage.percentile_filter(Ld, P['setka_percentil'], size=int(P['setka_okno']))
    tem = ((ref - Ld) > P['setka_porog']).astype(np.float32)
    gust = ndimage.uniform_filter(tem, int(P['setka_plotn_okno'])) > P['setka_plotnost']
    lab, n = ndimage.label(gust)
    if n:
        idx = np.arange(1, n + 1)
        razm = ndimage.sum(gust, lab, idx)
        tonk = ndimage.sum(ndimage.binary_erosion(gust, iterations=int(P['setka_tolshina'])), lab, idx)       # решётка — сплошная область; рамка из швов вокруг плиты после «стирания краёв» исчезает
        gust = np.isin(lab, np.nonzero((razm >= P['setka_min_dolya'] * Ld.size) & (tonk >= P['setka_tolshina_dolya'] * razm))[0] + 1)
    gust = ndimage.binary_closing(gust, iterations=3)
    dyry, nd = ndimage.label(ndimage.binary_fill_holes(gust) & ~gust)                      # дыры внутри решётки (клетки светлее порога) — тоже решётка…
    if nd:
        razm_d = ndimage.sum(np.ones_like(dyry), dyry, np.arange(1, nd + 1))
        gust |= np.isin(dyry, np.nonzero(razm_d <= int(P['setka_plotn_okno']) ** 2)[0] + 1)  # …но не большая «дыра» — сплошная тёмная плита в рамке из швов решёткой не считается
    gust = ndimage.binary_dilation(gust, iterations=3)
    return cv2.resize(gust.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR) > 0.5


def snyat_setku(tex: np.ndarray, maska: np.ndarray, P: dict) -> tuple[np.ndarray, dict]:
    """Г3б: найденную решётку (см. `setka_maska`) размываем по L*, a*, b* на `setka_sigma` (больше шага клеток) и возвращаем зерно ткани (шум со std `setka_zerno` L, как у ткани рядом);
    край смягчён `setka_pero`. Вне решётки текстура не меняется."""
    import cv2
    import color_fidelity as CF
    L = svetlota(tex)
    m = setka_maska(L, P) & maska
    chisla = {'решётка_доля_текстуры': round(float(m.sum()) / max(L.size, 1), 4)}
    if not m.any():
        return tex, chisla
    ys, xs = np.where(m)
    pad = int(4 * P['setka_sigma'])
    y0, y1 = max(ys.min() - pad, 0), min(ys.max() + 1 + pad, tex.shape[0])
    x0, x1 = max(xs.min() - pad, 0), min(xs.max() + 1 + pad, tex.shape[1])
    lab = CF.rgb_to_lab(tex[y0:y1, x0:x1]).astype(np.float32)
    mm = m[y0:y1, x0:x1].astype(np.float32)
    sg = float(P['setka_sigma'])
    gl = cv2.GaussianBlur(lab, (0, 0), sg)
    zerno = cv2.GaussianBlur(np.random.default_rng(0).standard_normal(lab.shape[:2]).astype(np.float32), (0, 0), 0.9)
    kolco = cv2.dilate(mm, np.ones((2 * int(P['setka_kolco']) + 1,) * 2, np.uint8)) > 0
    kolco &= (mm == 0) & maska[y0:y1, x0:x1]
    nov = gl.copy()
    if kolco.sum() > 100:                                    # ткань вокруг решётки: её уровень и зерно (по MAD) — решётку подгоняем под соседей, а не под среднее с тёмными клетками
        Lk = lab[..., 0][kolco]
        sred = float(np.median(Lk))
        zerno *= min(1.4826 * float(np.median(np.abs(Lk - sred))), float(P['setka_zerno'])) / max(float(zerno.std()), 1e-6)
        nov[..., 0] = sred + zerno
        nov[..., 1] = float(np.median(lab[..., 1][kolco]))
        nov[..., 2] = float(np.median(lab[..., 2][kolco]))
    else:
        zerno *= float(P['setka_zerno']) / max(float(zerno.std()), 1e-6)
        nov[..., 0] = gl[..., 0] + zerno
    alfa = cv2.GaussianBlur(mm, (0, 0), float(P['setka_pero'])) if P['setka_pero'] > 0 else mm
    alfa = np.clip(alfa, 0.0, 1.0) * (mm > 0)             # перо — только внутри решётки: снаружи ничего не меняем
    res = lab + alfa[..., None] * (nov - lab)
    rgb, _ = CF.lab_to_rgb(res)
    out = tex.copy()
    izm = alfa > 0.01
    blok = out[y0:y1, x0:x1]
    blok[izm] = np.round(rgb[izm]).astype(np.uint8)
    chisla['изменено_текселей_доля'] = round(float(izm.sum()) / max(L.size, 1), 4)
    return out, chisla


# ─────────────────────────── мерка ───────────────────────────
def tsentry_materialov(lab: np.ndarray, area: np.ndarray, de: float = 10.0, min_dolya: float = 0.08, maks: int = 3) -> np.ndarray:
    """Центры материалов (как у `sh0/dolya_pyaten.py` c7): 1-й — медиана Lab по площади; следующие — центр самого плотного круга ΔE `de` среди не вошедших,
    если в нём ≥ `min_dolya` площади (настоящий второй цвет, не пятно); до `maks` центров. → массив (k, 3)."""
    import paint_color_check as PCC
    S = float(area.sum())
    c1 = np.array(PCC.wmedian_lab(lab, area), float)
    centry = [c1]
    ok = np.linalg.norm(lab - c1, axis=1) <= de
    for _ in range(maks - 1):
        ost = np.where(~ok)[0]
        if len(ost) == 0 or float(area[ost].sum()) / max(S, 1e-12) < min_dolya:
            break
        kand = lab[ost][::max(1, len(ost) // 1500)]                    # кандидаты в центры: до 1500 точек остатка
        pods = ost[::max(1, len(ost) // 60000)]                         # плотность круга — по подвыборке не больше 60 тыс. граней
        k = len(ost) / len(pods)
        best, bd = None, 0.0
        for q in kand:
            dd = float(area[pods][np.linalg.norm(lab[pods] - q, axis=1) <= de].sum()) * k
            if dd > bd:
                best, bd = q, dd
        if best is None or bd / max(S, 1e-12) < min_dolya:
            break
        centry.append(np.asarray(best, float))
        ok |= np.linalg.norm(lab - best, axis=1) <= de
    return np.array(centry)


def dolya_pyaten(lab: np.ndarray, area: np.ndarray, de: float = 10.0, min_dolya: float = 0.08, maks: int = 3) -> float:
    """Доля площади, где краска дальше ΔE `de` от всех центров материалов модели (мерка «пятна» c7, цель ≤ 1 %)."""
    c = tsentry_materialov(lab, area, de, min_dolya, maks)
    d = np.linalg.norm(lab[:, None, :] - c[None, :, :], axis=2).min(1)
    return float(area[d > de].sum() / max(float(area.sum()), 1e-12))


def okno_srednee(lab: np.ndarray, area: np.ndarray, xyz: np.ndarray, k: int, kusok: int = 100000) -> np.ndarray:
    """Цвет грани, усреднённый по окну ткани: площадь-взвешенное среднее Lab по k ближайшим граням (центры граней xyz). Крапинка букле, сетка и зерно ткани —
    это рисунок мельче окна: в среднем по окну он даёт смесь красок материала, а не «пятно» (Z116, шаг 1: мерка метила фактуру). Пятно крупнее окна остаётся. k ≤ 1 — как есть."""
    if k <= 1 or len(lab) <= 1:
        return lab
    from scipy.spatial import cKDTree
    tr = cKDTree(xyz)
    k = min(int(k), len(lab))
    out = np.empty_like(lab, dtype=float)
    for i in range(0, len(lab), kusok):                                  # кусками: 700 тыс. граней × k × 3 — иначе гигабайты
        _d, nb = tr.query(xyz[i:i + kusok], k=k, workers=-1)
        w = area[nb]
        sw = np.maximum(w.sum(1), 1e-12)
        for q in range(3):
            out[i:i + kusok, q] = (lab[nb, q] * w).sum(1) / sw
    return out


def rasstoyanie_do_smesi(lab: np.ndarray, centry: np.ndarray) -> np.ndarray:
    """ΔE от цвета до ближайшей точки выпуклой оболочки центров материалов (1 центр — точка, 2 — отрезок, 3 — треугольник): окно, где перемешаны два материала
    ткани (чёрно-белое букле), лежит между их центрами и не пятно."""
    c = np.asarray(centry, float)
    d = np.linalg.norm(lab - c[0], axis=1)
    def otrezok(a, b):
        ab = b - a
        t = np.clip(((lab - a) @ ab) / max(float(ab @ ab), 1e-12), 0.0, 1.0)
        return np.linalg.norm(lab - (a + t[:, None] * ab), axis=1)
    for i in range(len(c)):
        for j in range(i + 1, len(c)):
            d = np.minimum(d, otrezok(c[i], c[j]))
    if len(c) >= 3:
        a, b, cc = c[0], c[1], c[2]
        n = np.cross(b - a, cc - a)
        nn = float(np.linalg.norm(n))
        if nn > 1e-9:
            n = n / nn
            h = (lab - a) @ n
            pr = lab - h[:, None] * n
            v0, v1 = b - a, cc - a
            d00, d01, d11 = float(v0 @ v0), float(v0 @ v1), float(v1 @ v1)
            v2 = pr - a
            d20, d21 = v2 @ v0, v2 @ v1
            den = d00 * d11 - d01 * d01
            if abs(den) > 1e-12:
                bv = (d11 * d20 - d01 * d21) / den
                bw = (d00 * d21 - d01 * d20) / den
                vnutri = (bv >= 0) & (bw >= 0) & (bv + bw <= 1)
                d = np.where(vnutri, np.minimum(d, np.abs(h)), d)
    return d


def dolya_pyaten_okno(lab: np.ndarray, area: np.ndarray, xyz: np.ndarray, k: int = 32, de: float = 10.0, min_dolya: float = 0.08, maks: int = 3) -> float:
    """Доля пятен без фактуры ткани: центры материалов — по краскам граней как есть (tsentry_materialov), а каждая грань сравнивается СВОИМ ОКНОМ из k ближайших граней
    (среднее Lab), и расстояние — до смеси центров (отрезок/треугольник), не до одного центра. Пятно = грань дальше ΔE от всех центров И её окно дальше от смеси: окно только снимает пятна, мерка не бывает выше прежней. Пятно крупнее окна остаётся. k ≤ 1 — прежняя мерка."""
    if k <= 1:
        return dolya_pyaten(lab, area, de, min_dolya, maks)
    c = tsentry_materialov(lab, area, de, min_dolya, maks)
    sm = okno_srednee(lab, area, xyz, k)
    d_okno = rasstoyanie_do_smesi(sm, c)
    d_gran = np.linalg.norm(lab[:, None, :] - c[None, :, :], axis=2).min(1)
    pyatno = (d_gran > de) & (d_okno > de)           # окно только СНИМАЕТ пятна (крапинку, сетку), не добавляет: грань у центра материала не станет пятном из-за соседей
    return float(area[pyatno].sum() / max(float(area.sum()), 1e-12))


def merka_pyaten(g: dict, lab: np.ndarray, P: dict) -> float:
    """Доля пятен для мерки шага: окно по ткани (P okno_granej граней) вокруг центра каждой грани g, пороги — из P."""
    return dolya_pyaten_okno(lab, g['area'], g['V'][g['F']].mean(1), int(P['okno_granej']), P['pyatno_de'], P['centr_min_dolya'], int(P['centr_max']))


def izmerit(g: dict, foto_px: np.ndarray, kamery, rules: dict, metki: np.ndarray, P: dict, tex: np.ndarray | None = None) -> dict:
    """Числа мерки на текстуре `tex` (по умолчанию — исходной): пятна, «нет на фото», светлее фото, тёмные выбросы рельефа."""
    import color_fidelity as CF
    import paint_color_check as PCC
    tex = g['tex'] if tex is None else tex
    lab = PCC.srgb_to_lab(CF.face_colors(tex, g['uvc']))
    final = {'verts': g['V'], 'faces': g['F']}
    excl = np.zeros(len(lab), dtype=bool)
    ex, alien, _sk, _sub = PCC.chuzhie_grani(final, lab, g['area'], foto_px, rules, excl, '', kamery, tyl_ne_meryaem=False)
    H, W = tex.shape[:2]
    vse = rastr_granej(g['uv'], g['F'], np.ones(len(g['F']), dtype=bool), H, W)
    L = svetlota(tex)
    cap = float(np.percentile(foto_px[:, 0], P['blesk_percentil'])) + P['svetlee_zapas']
    dev, _med = relef_otklonenie(L, P['relef_okno'])
    nv = max(int(vse.sum()), 1)
    return {'доля_пятен': round(merka_pyaten(g, lab, P), 4), 'нет_на_фото': round(float(ex.sum()), 4),
            'светлее_фото': round(float((vse & (L > cap)).sum()) / nv, 4), 'тёмных_выбросов': round(float((vse & (dev > P['vybros_porog'])).sum()) / nv, 4)}


# ─────────────────────────── шаг ───────────────────────────
def vypolnit(glb: str, foto: str, out_glb: str | None, g1: bool = True, g3: bool = True, P: dict | None = None, metki: np.ndarray | None = None) -> dict:
    """Одна модель: мерка «до» → Г1 → Г3 → мерка «после». out_glb=None — только мерка. Исходный glb не правится. → отчёт {статус, числа_до, числа_после, г1, г3, …}."""
    import a1_tone as A
    import color_fidelity as CF
    import paint_color_check as PCC
    P = {**DEFAULTS, **(P or {})}
    rules = PCC.load_rules()
    g = zagruzit(glb)
    rep: dict = {'glb': os.path.basename(os.path.dirname(os.path.abspath(glb))) + '/' + os.path.basename(glb)}
    plokho = proverka_uv(g['uv'])
    if plokho:
        rep.update({'статус': 'ne_provereno', 'причина': plokho})
        if out_glb:
            shutil.copyfile(glb, out_glb)
        return rep
    kam, otkaz = kamera_foto(g, foto)
    if kam is None:
        rep.update({'статус': 'ne_provereno', 'причина': 'ракурс фото не найден: ' + otkaz})
        if out_glb:
            shutil.copyfile(glb, out_glb)
        return rep
    kamery = [kam]
    rep['камера'] = [round(x, 1) for x in kam]
    metki = np.zeros(len(g['F']), dtype=np.int64) if metki is None else metki
    with tempfile.TemporaryDirectory(prefix='kraska-') as td:
        foto_px = tsveta_foto(foto, rules, td)
    if not len(foto_px):
        rep.update({'статус': 'ne_provereno', 'причина': 'предмет на фото не выделился'})
        if out_glb:
            shutil.copyfile(glb, out_glb)
        return rep
    rep['числа_до'] = izmerit(g, foto_px, kamery, rules, metki, P)
    tex = g['tex']
    H, W = tex.shape[:2]
    if g1:
        final = {'verts': g['V'], 'faces': g['F']}
        _ex, alien, _sk, _sub = PCC.chuzhie_grani(final, g['lab'], g['area'], foto_px, rules, np.zeros(len(g['lab']), dtype=bool), '', kamery, tyl_ne_meryaem=False)
        kos = kosinus_k_kamere(g['V'], g['F'], kamery)
        cel, tbl, celi_k = vybrat_celi(g, kos, alien, metki, P)
        rep['г1'] = {'части': tbl, 'граней_перекрашено_доля': round(float(g['area'][cel].sum() / max(float(g['area'].sum()), 1e-12)), 4)}
        for p, r in tbl.items():
            if r.get('опоры') is None:
                continue
            for k, ref in enumerate(r['опоры']):
                cp = cel & (metki == p) & (celi_k == k)
                if cp.any():
                    tex = perekrasit(tex, maska_tekselej(g['uv'], g['F'], cp, H, W, P), np.array(ref), P)
    if g3:
        vse = rastr_granej(g['uv'], g['F'], np.ones(len(g['F']), dtype=bool), H, W)
        tex, ch = snyat_svet(tex, vse, foto_px[:, 0], P) if P['svet_vkl'] > 0 else (tex, {})
        if P['setka_vkl'] > 0:
            tex, ch['решётка'] = snyat_setku(tex, vse, P)
        rep['г3'] = ch
    rep['числа_после'] = izmerit(g, foto_px, kamery, rules, metki, P, tex)
    rep['статус'] = 'ok'
    if out_glb:
        nj, nb = A.swap_texture(g['j'], g['binc'], CF.texture_png(tex))
        A.write_glb(out_glb, nj, nb)
    return rep


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    otchet = None
    if '--otchet' in a:
        i = a.index('--otchet')
        otchet = a[i + 1]
        del a[i:i + 2]
    merka = '--merka' in a
    kl = {k for k in a if k.startswith('--')}
    pos = [k for k in a if not k.startswith('--')]
    if len(pos) < 2 or (not merka and len(pos) < 3):
        print(__doc__)
        return 2
    g1 = '--g1' in kl or not ({'--g1', '--g3'} & kl)
    g3 = '--g3' in kl or not ({'--g1', '--g3'} & kl)
    rep = vypolnit(pos[0], pos[1], None if merka else pos[2], g1=g1, g3=g3, P={'vidimoe_de': 20.0} if '--vidimoe' in kl else None)
    txt = json.dumps(rep, ensure_ascii=False, indent=1)
    if otchet:
        with open(otchet, 'w', encoding='utf-8') as f:
            f.write(txt)
    print(txt)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
