"""Шаг «cvet» конвейера 2 (Pixal3D + Direct3D): цвет главного материала под свет тура (директор 12.12 22:06: «косые полосы тона, бока темнее фото — цвет по канону,
ΔL ≥ −5 и ΔE ≤ 5 при свете 0,9»).

Что делает, без машины и денег:
  1. Главный материал — самый большой по площади цвет модели (не меньше `dolya_min` площади). Тёмные щели ящиков, металл и прочие цвета в него не входят и не меняются;
     цвета той же светлоты чуть дальше по цветности сдвигаются частично (мягкий край `ab_kraj`, Z116) — иначе после сдвига они остаются светлыми островами.
  2. Если на фото этот материал РОВНЫЙ (краска, без рисунка дерева и ткани), разброс тона внутри него на модели убирается — это полосы генератора. Рисунок на фото есть — не трогаем.
  3. Сдвиг цвета материала по кадру при свете тура (тот же рисовальщик, что у листа) к основному цвету того же материала на фото (`etalon`='yadro': устойчивая медиана без бликов,
     пересветов и глубоких теней; прежний способ «светлые места» — 'svetlye'); сняли кадр — поправили — проверили. В отчёт — `merki`: «без света» (цвет краски файла) и «тур 0,9»,
     нужный сдвиг / применённый / сработавший предел (Z116 шаг 6).
     Кадр тура — перёд постановки (+z после forma): так покупатель открывает тур, а свет тура привязан к модели. Фото повёрнуто от переда дальше 60° — `ne_provereno`.
  4. Если под гранями главного материала на фото есть крупное сплошное пятно ДРУГОГО цвета, модель сверяется с фото и на нём (`pyatno_*`): не сошлось — брак.
Меток частей у конвейера 2 нет, поэтому меряется и правится только главный материал, и это записано в паспорт. Мерка не прошла → `ne_proshla` «брак: цвет», файл идёт дальше;
кадр не снялся или нет одного главного цвета → `ne_provereno`, дальше идёт краска генератора. Пороги — DEFAULTS (ID товаров в коде нет)."""
from __future__ import annotations

import json
import os
import sys
import tempfile

import numpy as np

from . import kontrakt as K
from . import nalezanie as NZ
from . import shag_cvet as C

DEFAULTS = {
    'dolya_min': 0.45,      # главный материал — не меньше этой доли площади, иначе не правим
    'dl_in': 14.0,          # принадлежность материалу: светлота не дальше этого от центра
    'ab_in': 8.0,           # и цветность (a*b*) не дальше этого
    # Мягкий край сдвига (Z116, директор 25.12): цвета той же светлоты чуть дальше ab_in — блики и проплешины той же ткани — сдвигаются вместе с материалом,
    # полностью внутри ab_in и плавно до нуля к ab_kraj. Жёсткая граница оставляла их как были: материал затемнили — остров стал светлым пятном (диван, ΔE 10 → 16).
    'ab_kraj': 16.0,
    'rovno_mad': 1.6,       # «ровная краска»: мелкий разброс светлоты материала на фото (1,48·MAD после вычитания размытия) меньше этого
    'ostatok': 0.15,        # сколько разброса тона оставить при выравнивании
    'dl_ok': -5.0,          # мерка владельца: не темнее фото больше чем на 5 L
    'de_ok': 5.0,           # и ΔE не больше 5
    'sdvig_l': 18.0,        # предел общего сдвига светлоты
    'sdvig_l_rovnaya': 40.0,  # ровную краску можно ОСВЕТЛИТЬ сильнее (рисунка нет): генератор красил серое почти чёрным, нужно было 27–36 (13.12); вниз предел прежний
    'sdvig_ab': 24.0,       # предел сдвига цветности (было 12: модель оставалась бледнее/жёлтее фото, 892446 ΔE 15 → 2,6; 30 уже давал «цвета нет на фото» 19 %)
    'kadrov': 3,            # не больше стольких кадров тура на товар
    # На фото под гранями главного материала бывает ВТОРОЙ цвет (модель покрасила серые ящики и тёмную нишу в один чёрный): мерка по срединному цвету фото берёт нишу
    # и сравнивает чёрное с чёрным (стеллаж 11342897777296896875, ночь 13.12). Крупное сплошное пятно другого цвета меряется отдельно.
    'pyatno_r': 6,          # пятно считается сплошным после открытия на столько точек кадра 384: блики и полоски фактуры уже этого отсеиваются
    'pyatno_dolya': 0.15,   # пятно меряется, если занимает не меньше этой доли видимого главного материала
    'sdvig_ab_uzkij': 12.0,  # прежний предел: к нему возврат, если на широком общая проверка «цвета нет на фото» браковала
    'ten_dl': 24.0,        # тень фото того же оттенка темнее материала не больше чем на столько L — вторым цветом не считается
    'pyatno_de': 15.0,     # и это брак, если модель на нём расходится с фото сильнее (ΔE); мягче de_ok — свет на больших гранях неровный
    # Эталон цвета (Z116 шаг 6б, Астра § 2.1–2.4): «светлые места» (перцентили 60–90) на глянцевом фасаде и дереве — это блики и подсветка: светлее и бледнее самой краски
    # (Маунт: L 68,3 / b 19,4 против основного цвета 62,9 / 25,4; шаг цвета осветлял модель на +9,2 L). 'yadro' — устойчивый основной цвет (медиана без пересветов, бликов и глубоких теней);
    # 'svetlye' — прежний способ (возврат одним ключом, `dop` не нужен: P передаётся в vypolnit).
    'etalon': 'yadro',
    'yadro_mad': 1.5,      # ядро: светлота не дальше стольких MAD от медианы (блики и глубокие тени вне ядра)
    'yadro_ab': 8.0,       # и цветность не дальше этого от медианы (блик бледнее краски)
    'svetlee_foto': 5.0,   # запись «модель светлее фото» (без света): ΔL больше этого — отмечается в отчёте, статус не меняет
}


def ten_foto(pr_lab: np.ndarray, c: np.ndarray, P: dict) -> np.ndarray:
    """Тень на фото: тот же оттенок (цветность в ab_in), но темнее материала на dl_in…ten_dl. Чёрное на сером (ниша, ящики) далеко глубже — тенью не считается."""
    d_l = c[0] - pr_lab[..., 0]
    cab = np.asarray(c[1:], float)
    n2 = float(cab @ cab)
    ab = pr_lab[..., 1:]
    t = np.clip((ab @ cab) / n2, 0.4, 1.1) if n2 > 25.0 else 1.0       # в тени цветность падает вместе со светлотой: допустимо 0,4…1,1 от цветности материала на той же линии оттенка
    blizko = np.linalg.norm(ab - (t[..., None] * cab if n2 > 25.0 else cab), axis=-1) < P['ab_in']
    return (d_l >= P['dl_in']) & (d_l < P['ten_dl']) & blizko


def pyatno_drugogo_cveta(obl: np.ndarray, mf: np.ndarray, r: int, ten: np.ndarray | None = None) -> np.ndarray:
    """Сплошные области внутри `obl`, где на фото НЕ тот цвет, что взят меркой (`mf`); тени того же цвета (`ten`) вторым цветом не считаются."""
    from scipy import ndimage
    drugoj = obl & ~mf if ten is None else obl & ~mf & ~ten
    return ndimage.binary_opening(drugoj, structure=np.ones((2 * r + 1, 2 * r + 1), bool))


def centr_materiala(lab: np.ndarray, ves: np.ndarray) -> np.ndarray:
    """Самый «населённый» по площади цвет: взвешенный сдвиг среднего от нескольких стартов; лучший — с наибольшим весом вокруг."""
    q = np.linspace(0.15, 0.85, 5)
    order = np.argsort(lab[:, 0])
    cum = np.cumsum(ves[order])
    starty = [lab[order[min(np.searchsorted(cum, x * cum[-1]), len(order) - 1)]] for x in q]
    best, best_w = None, -1.0
    for c in starty:
        c = np.array(c, float)
        for _ in range(12):
            m = v_materiale(lab, c, DEFAULTS)
            if not m.any():
                break
            c = (lab[m] * ves[m, None]).sum(0) / ves[m].sum()
        w = float(ves[v_materiale(lab, c, DEFAULTS)].sum())
        if w > best_w:
            best, best_w = c, w
    return best


def v_materiale(lab: np.ndarray, c: np.ndarray, P: dict) -> np.ndarray:
    return (np.abs(lab[..., 0] - c[0]) < P['dl_in']) & (np.hypot(lab[..., 1] - c[1], lab[..., 2] - c[2]) < P['ab_in'])


def rovnost_foto(foto_lab: np.ndarray, maska: np.ndarray, P: dict) -> float:
    """Мелкий разброс светлоты главного материала на фото: рисунок дерева и ткани — большой, гладкая краска — малый. Щели и кромки не входят (MAD, отступ от краёв)."""
    from scipy import ndimage as ndi
    c = np.median(foto_lab[maska], axis=0)
    m = ndi.binary_erosion(maska & v_materiale(foto_lab, c, P), iterations=3)
    if m.sum() < 200:
        return float('inf')
    L = foto_lab[..., 0].astype(np.float64)
    vch = (L - ndi.uniform_filter(L, 7))[m]
    return float(1.4826 * np.median(np.abs(vch - np.median(vch))))


def ves_sdviga(lab: np.ndarray, c: np.ndarray, P: dict) -> np.ndarray:
    """Доля общего сдвига материала для каждого цвета: 1 внутри материала (`v_materiale`), от ab_in до ab_kraj по цветности — плавно до 0, светлота — та же граница dl_in
    (тёмные щели, ножки и металл другой светлоты не трогаются, как и раньше)."""
    d_ab = np.hypot(lab[..., 1] - c[1], lab[..., 2] - c[2])
    shir = max(float(P['ab_kraj']) - float(P['ab_in']), 1e-6)
    w = np.clip((float(P['ab_kraj']) - d_ab) / shir, 0.0, 1.0)
    w[d_ab < P['ab_in']] = 1.0
    w[np.abs(lab[..., 0] - c[0]) >= P['dl_in']] = 0.0
    return w


def netronutye_ostrova(do_lab: np.ndarray, posle_lab: np.ndarray, c: np.ndarray, sdvig: np.ndarray, P: dict, blizko: float = 1.25) -> float:
    """Мерка для теста мягкого края: доля точек того же оттенка (светлота в dl_in, цветность ближе blizko·ab_in к материалу ДО шага), которым досталось
    меньше половины общего сдвига. Жёсткая граница — у дивана 947901 таких было около 8 % картинки; после мягкого края — около 0."""
    blizkie = (np.abs(do_lab[..., 0] - c[0]) < P['dl_in']) & (np.hypot(do_lab[..., 1] - c[1], do_lab[..., 2] - c[2]) < blizko * P['ab_in'])
    if not blizkie.any() or float(np.linalg.norm(sdvig)) < 1e-6:
        return 0.0
    s = np.asarray(sdvig, float)
    dolya = ((posle_lab - do_lab) @ s) / float(s @ s)            # какая доля сдвига досталась точке
    return float((blizkie & (dolya < 0.5)).sum() / blizkie.sum())


def vyrovnyat(tex_lab: np.ndarray, maska: np.ndarray, c: np.ndarray, P: dict) -> np.ndarray:
    out = tex_lab.copy()
    out[maska] = c + (tex_lab[maska] - c) * P['ostatok']
    return out


def ogranichit(sdvig: np.ndarray, P: dict) -> np.ndarray:
    lim = np.array([P['sdvig_l'], P['sdvig_ab'], P['sdvig_ab']])
    verh = lim.copy()
    verh[0] = max(verh[0], P.get('sdvig_l_vverh', 0.0))
    return np.clip(sdvig, -lim, verh)


def rovnyj_blesk(j: dict, binc: bytes, maska: np.ndarray) -> tuple[dict, bytes, bool]:
    """Ровная краска — ровный матовый блеск в тех же точках: у генератора «металл» ≈ 0,4 и шероховатость пятнами, при свете тура это косые полосы. Прочее (металл опор) не трогаем."""
    import io

    import a1_tone as A
    from PIL import Image
    mr = ((j.get('materials') or [{}])[0].get('pbrMetallicRoughness') or {}).get('metallicRoughnessTexture')
    if not mr:
        return j, binc, False
    ii = j['textures'][mr['index']]['source']
    a = np.array(Image.open(io.BytesIO(A.image_bytes(j, binc, ii))).convert('RGB'))
    m = maska if a.shape[:2] == maska.shape else np.array(Image.fromarray(maska).resize((a.shape[1], a.shape[0]), Image.NEAREST))
    m = m & (a[..., 2] <= NZ.METALL)                       # настоящий металл (штанга, ножки) не красим матовым, даже если по цвету он «главный материал»
    if not m.any():
        return j, binc, False
    a[m] = (255, int(np.median(a[..., 1][m])), 0)          # R — затенение, G — шероховатость, B — металл
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, 'PNG')
    iv = j['images'][ii]['bufferView']
    out, views = bytearray(), []
    for i, v in enumerate(j['bufferViews']):
        data = buf.getvalue() if i == iv else A.view_bytes(j, binc, i)
        out += b'\0' * ((4 - len(out) % 4) % 4)
        views.append({**v, 'byteOffset': len(out), 'byteLength': len(data)})
        out += data
    nj = json.loads(json.dumps(j))
    nj['bufferViews'] = views
    nj['buffers'] = [dict(j['buffers'][0], byteLength=len(out))]
    nj['images'][ii]['mimeType'] = 'image/png'
    return nj, bytes(out), True


def tablica_cvetov(tex: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """→ (разные цвета картинки [N,3], номер цвета у каждого пикселя). Всё, что зависит только от цвета пикселя (Lab, принадлежность материалу, выравнивание, сдвиг),
    считается по таблице один раз на цвет: картинка 4096×4096 — это 16,7 млн пикселей и лишь тысячи разных цветов; результат тот же, что по пикселям."""
    klyuch = (tex[..., 0].astype(np.uint32) << 16) | (tex[..., 1].astype(np.uint32) << 8) | tex[..., 2]
    cveta = np.flatnonzero(np.bincount(klyuch.ravel(), minlength=1 << 24))
    nomer = np.zeros(1 << 24, np.int32)
    nomer[cveta] = np.arange(len(cveta), dtype=np.int32)
    return np.stack([(cveta >> 16) & 255, (cveta >> 8) & 255, cveta & 255], axis=1).astype(np.uint8), nomer[klyuch]


def png_bystro(rgb: np.ndarray) -> bytes:
    """Картинка промежуточного кадра: те же пиксели, слабое сжатие (быстро). Итоговый файл пишется обычным `color_fidelity.texture_png`."""
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, 'PNG', compress_level=1)
    return buf.getvalue()


def yadro_cveta(rgb: np.ndarray, R: dict, P: dict):
    """Устойчивый основной цвет точек: Lab-медиана точек без пересвета, светлота не дальше `yadro_mad` MAD от медианы и цветность не дальше `yadro_ab` (блики, подсветка
    и глубокие тени остаются вне ядра). → (Lab ядра, число точек без пересвета) или None — как `shag_cvet._svetlye`."""
    import color_fidelity as CF
    if len(rgb) < 30:
        return None
    ok = ~(rgb >= R['clip_max']).any(1)
    if ok.sum() < 30:
        return None
    lab = CF.rgb_to_lab(rgb[ok])
    med = np.median(lab, axis=0)
    mad = max(1.4826 * float(np.median(np.abs(lab[:, 0] - med[0]))), 1.0)
    yadro = (np.abs(lab[:, 0] - med[0]) < P['yadro_mad'] * mad) & (np.hypot(lab[:, 1] - med[1], lab[:, 2] - med[2]) < P['yadro_ab'])
    if yadro.sum() < 30:
        yadro = np.ones(len(lab), bool)
    return np.median(lab[yadro], axis=0), int(ok.sum())


def tochka_cveta(rgb: np.ndarray, R: dict, P: dict):
    """Цвет, по которому сравниваются фото и модель: способ задаёт `P['etalon']`, у фото и у кадра тура — один и тот же."""
    if P['etalon'] == 'svetlye':
        return C._svetlye(rgb, R, C.DEFAULTS['win'])
    return yadro_cveta(rgb, R, P)


def mediana_po_ves(lab: np.ndarray, ves: np.ndarray) -> np.ndarray:
    """Взвешенная по площади медиана каждой координаты Lab."""
    out = []
    for k in range(lab.shape[1]):
        o = np.argsort(lab[:, k])
        cum = np.cumsum(ves[o])
        out.append(lab[o[min(int(np.searchsorted(cum, cum[-1] / 2)), len(o) - 1)], k])
    return np.array(out, float)


def predely_sdviga(nuzhnyj: np.ndarray, primenennyj: np.ndarray, P: dict) -> list:
    """Какие пределы сдвига сработали: компонента, которую нужно было сдвинуть дальше, чем применено, названа ключом предела."""
    nz, pr = np.asarray(nuzhnyj, float), np.asarray(primenennyj, float)
    out = []
    for i, (n, p) in enumerate(zip(nz, pr)):
        if abs(n - p) <= 0.05:
            continue
        if i == 0:
            out.append('sdvig_l_rovnaya' if n > 0 and P.get('sdvig_l_vverh', 0.0) > P['sdvig_l'] else 'sdvig_l')
        else:
            out.append('sdvig_ab')
    return sorted(set(out))


def merka(foto: np.ndarray, model: np.ndarray, P: dict) -> dict:
    d = model - foto
    dl, de = float(d[0]), float(np.sqrt((d ** 2).sum()))
    return {'ΔL': round(dl, 1), 'ΔE': round(de, 1), 'ok': dl >= P['dl_ok'] and de <= P['de_ok']}


def kadr_tura(glb: str, foto: str, yaw: float, el: float, px: int) -> np.ndarray:
    """Кадр модели при свете тура с той же камерой, что и кадр без света (`color_fidelity.project`): рисует `tools/assets/sides_sheet` — тот же, что у листа."""
    import color_fidelity as CF
    from PIL import Image
    assets = os.path.join(os.path.dirname(C.SCOUT), 'assets')
    if assets not in sys.path:
        sys.path.append(assets)
    import sides_sheet as SS
    sh = SS.load_rules()
    sh = dict(sh, size=px, radius='98%', views=[{'name': '0', 'dtheta': yaw, 'elev': el}], site=dict(sh['site'], fov=CF.FOV_DEG, distance_k=1.0))
    with tempfile.TemporaryDirectory(prefix='cvet-k2-tur-') as tmp:
        t = SS.batch([{'id': 'm', 'glb': os.path.abspath(C.kak_otdaem(glb, tmp)), 'photo': foto, 'az': 0.0}], tmp, rules=sh, light='site', keep_work=True)
        st = t.get('m') or {}
        if not st.get('ok'):
            raise RuntimeError('кадр тура не снят: ' + '; '.join(str(x) for x in st.get('notes', []))[:200])
        return np.array(Image.open(os.path.join(tmp, '_work', 'm', '0.png')).convert('RGB').resize((px, px)))


def dve_merki(out_glb: str, V, F, ids: np.ndarray, plosh: np.ndarray, cel: np.ndarray, m_tur: dict, nuzhnyj: np.ndarray, sdvig: np.ndarray, predel: list, uzkij: bool, P: dict) -> dict:
    """Две независимые мерки в отчёт (Z116 шаг 6а, Астра § 2.2): «без света» — цвет краски готового файла (медиана по площади граней главного материала, рендера нет)
    против цвета фото; «тур» — кадр при свете тура 0,9 против цвета фото (мерка владельца, она и решает статус). И строка «нужный сдвиг / применённый / сработавший предел»."""
    import color_fidelity as CF
    _j, _b, _ii, tex2, _V, _F, uvc2 = CF.load_glb(out_glb)
    fa2_lab = CF.rgb_to_lab(np.asarray(CF.face_colors(tex2, uvc2), np.uint8))
    g = np.asarray(ids).astype(bool)
    model = mediana_po_ves(fa2_lab[g], plosh[g])
    bez = merka(cel, model, P)
    bez['svetlee_foto'] = bool(bez['ΔL'] > P['svetlee_foto'])
    predel = sorted(set(predel) | ({'sdvig_ab_uzkij'} if uzkij else set()))
    return {'способ_эталона': P['etalon'], 'эталон_фото_Lab': [round(float(x), 1) for x in cel],
            'без_света': {**bez, 'модель_Lab': [round(float(x), 1) for x in model]},
            'тур_0.9': {k: m_tur[k] for k in ('ΔL', 'ΔE', 'ok')},
            'сдвиг': {'нужный': [round(float(x), 1) for x in nuzhnyj], 'применённый': [round(float(x), 1) for x in sdvig], 'сработавший_предел': predel}}


def vypolnit(glb: str, foto: str, out_glb: str, P: dict | None = None, tur=None, pcc=None, rol: str = '') -> dict:
    """→ {статус, причина, числа}; `out_glb` пишется, если статус proshla/ne_proshla. `tur(glb, foto, yaw, el, px)` — подмена рисовальщика для тестов, `pcc(glb, foto, chasti)` — проверки «цвета нет на фото»."""
    import a1_tone as A
    import color_fidelity as CF
    P = {**DEFAULTS, **(P or {})}
    R = dict(CF.rules())
    j, binc, _ii, tex, V, F, uvc = CF.load_glb(glb)
    prgb, pmask = CF.load_photo(foto)
    key, iou = CF.camera(V, F, pmask, R)
    (yaw, el), _zap_k = C.kamera_sverhu(V, F, pmask, key, iou, R)
    PX = CF.VIEW_PX
    fa = CF.face_colors(tex, uvc)
    yaw, otkaz, zap = C.rakurs_ot_pereda(V, F, fa, prgb, pmask, yaw, el)
    if otkaz:
        return {'статус': C.NE_PROVERENO, 'причина': otkaz, 'числа': {'ракурс': [round(float(yaw), 1), float(el)], 'yaw_журнал': zap}}
    plosh = np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 2
    fa_lab = CF.rgb_to_lab(np.asarray(fa, np.uint8))
    c = centr_materiala(fa_lab, plosh)
    grani = v_materiale(fa_lab, c, P)
    dolya = float(plosh[grani].sum() / plosh.sum())
    chisla = {'доля_материала': round(dolya, 3), 'ракурс': [float(yaw), float(el)], 'IoU': round(float(iou), 3), 'по_частям': 'меток частей нет: мерка и правка только главного материала'}
    if dolya < P['dolya_min']:
        return {'статус': C.NE_PROVERENO, 'причина': f'нет одного главного цвета (самый большой — {dolya:.0%} площади): цвет не правился', 'числа': chisla}

    ids = grani.astype(np.int32)
    _img, idm, msk = CF.render_flat2(V, F, fa, ids, yaw, el, PX)
    pr, pm = CF.align_photo_to_view(prgb, pmask, msk)
    from tools.scout.konveyer import risunok as RS
    chisla['risunok'] = RS.nablyudenie(pr, pm, _img, msk)                        # только число, статус не меняет
    obl = CF.erode(CF.erode(msk & pm, R['edge_px']) & (idm == 2), 1)     # render_flat2 кладёт номер+1: 2 = главный материал
    if obl.sum() < C.DEFAULTS['min_px']:
        return {'статус': C.NE_PROVERENO, 'причина': 'главный материал на кадре камеры фото почти не виден', 'числа': chisla}
    pr_lab = CF.rgb_to_lab(pr)
    c_foto = np.median(pr_lab[obl], axis=0)
    mf = obl & v_materiale(pr_lab, c_foto, P)
    svet_foto = tochka_cveta(pr[mf], R, P)
    if svet_foto is None:
        return {'статус': C.NE_PROVERENO, 'причина': 'на фото мало светлых точек главного материала', 'числа': chisla}
    cel = np.asarray(svet_foto[0], float)

    # Ворота и подбор — на переде постановки: так покупатель открывает тур. Свет тура привязан к модели, и та же краска на ракурсе фото темнее или светлее на 3–8 L (совет 324).
    _img, idm_p, msk_p = CF.render_flat2(V, F, fa, ids, 0.0, el, PX)
    obl_p = CF.erode(CF.erode(msk_p, R['edge_px']) & (idm_p == 2), 1)
    if obl_p.sum() < C.DEFAULTS['min_px']:
        return {'статус': C.NE_PROVERENO, 'причина': 'главный материал спереди почти не виден', 'числа': chisla}

    mad = rovnost_foto(pr_lab, pm, P)
    cveta, nomer = tablica_cvetov(tex)
    cveta_lab = CF.rgb_to_lab(cveta).astype(np.float64)
    tm_c = v_materiale(cveta_lab, c, P)
    ves = ves_sdviga(cveta_lab, c, P)[:, None]                    # мягкий край: 1 в материале, плавно к 0 у ab_kraj
    baza =vyrovnyat(cveta_lab, tm_c, c, P) if mad < P['rovno_mad'] else cveta_lab
    chisla.update(разброс_фото=round(mad, 2), выровнено=bool(mad < P['rovno_mad']), фото_Lab=[round(float(x), 1) for x in cel])
    jb, bb = j, binc
    if chisla['выровнено']:                                     # карта блеска от сдвига не зависит — один раз на товар
        jb, bb, chisla['блеск_выровнен'] = rovnyj_blesk(j, binc, tm_c[nomer])
        P['sdvig_l_vverh'] = P['sdvig_l_rovnaya']

    ispolz = np.zeros(tex.shape[:2], bool)                        # занятые краской точки картинки (пустое поле развёртки в долю не идёт)
    ispolz[np.clip((uvc[:, 1] * tex.shape[0]).astype(int), 0, tex.shape[0] - 1), np.clip((uvc[:, 0] * tex.shape[1]).astype(int), 0, tex.shape[1] - 1)] = True
    mm = NZ.metall(j, binc, tex.shape[:2])
    cel_detali = mm if NZ.detal(mm, ispolz).any() else None       # мелкий металл остаётся своего цвета

    def zapisat(sdvig, png=None):
        t = baza.copy()
        t += ves * sdvig
        rgb = np.round(CF.lab_to_rgb(t)[0]).astype(np.uint8)[nomer]
        if cel_detali is not None:
            rgb[cel_detali] = tex[cel_detali][:, :3]
        nj, nb = A.swap_texture(jb, bb, (png or png_bystro)(rgb))
        A.write_glb(out_glb, nj, nb)

    sdvig, luchshij, ist = np.zeros(3), None, []
    for _ in range(int(P['kadrov'])):
        zapisat(sdvig)
        try:
            kadr = (tur or kadr_tura)(out_glb, foto, 0.0, el, PX)
        except Exception as e:  # noqa: BLE001 — сбой съёмки ≠ брак товара
            return {'статус': C.NE_PROVERENO, 'причина': f'кадр при свете тура не снят: {type(e).__name__}: {str(e)[:160]}', 'числа': chisla}
        svet = tochka_cveta(kadr[obl_p], R, P)
        if svet is None:
            return {'статус': C.NE_PROVERENO, 'причина': 'на кадре тура мало светлых точек материала', 'числа': chisla}
        mdl = np.asarray(svet[0], float)
        m = merka(cel, mdl, P)
        nuzhnyj = sdvig + (cel - mdl)                                  # сдвиг, который свёл бы этот кадр с фото, без пределов
        sleduyushchij = ogranichit(nuzhnyj, P)
        ist.append({'сдвиг': [round(float(x), 1) for x in sdvig], 'ΔL': m['ΔL'], 'ΔE': m['ΔE'], 'нужный': [round(float(x), 1) for x in nuzhnyj],
                    'предел': predely_sdviga(nuzhnyj, sleduyushchij, P)})
        if luchshij is None or m['ΔE'] < luchshij[0]['ΔE']:
            luchshij = (m, sdvig.copy(), kadr, nuzhnyj.copy(), ist[-1]['предел'])
        if m['ΔE'] <= P['de_ok'] * 0.6:
            break
        if np.allclose(sleduyushchij, sdvig, atol=0.5):
            break
        sdvig = sleduyushchij
    m, sdvig, kadr, nuzhnyj, predel = luchshij
    zapisat(sdvig, CF.texture_png)

    def proverka_cveta():
        return (pcc or C._pcc_na_foto)(out_glb, foto, None, rol=rol, kamery=[(yaw, el, 0.0)])      # «цвета нет на фото» по всей модели, как в общем cvet: мерка одного материала полку-короб не видит

    pc = proverka_cveta()
    uzkij_vzyat = False
    if pc.get('итог') == 'брак' and float(np.abs(sdvig[1:]).max()) > P['sdvig_ab_uzkij']:
        # Широкий предел цветности подгоняет главный цвет, но сдвиг один на всю краску: части другого оттенка уходят мимо фото (619522: ΔE 4,0 → 0,9, зато «цвета нет на фото» 15 %).
        # Раз общая проверка браковала — пробуем прежний узкий предел и берём его, если она на нём не браковала.
        uzkij = sdvig.copy()
        uzkij[1:] = np.clip(uzkij[1:], -P['sdvig_ab_uzkij'], P['sdvig_ab_uzkij'])
        zapisat(uzkij, CF.texture_png)
        try:
            kadr_u = (tur or kadr_tura)(out_glb, foto, 0.0, el, PX)
            svet_u = tochka_cveta(kadr_u[obl_p], R, P)
        except Exception:  # noqa: BLE001 — сбой съёмки: остаётся широкий
            svet_u = None
        pc_u = proverka_cveta() if svet_u is not None else {}
        if svet_u is not None and pc_u.get('итог') != 'брак':
            m, sdvig, kadr, pc = merka(cel, np.asarray(svet_u[0], float), P), uzkij, kadr_u, pc_u
            uzkij_vzyat = True
            ist.append({'сдвиг': [round(float(x), 1) for x in sdvig], 'ΔL': m['ΔL'], 'ΔE': m['ΔE'], 'причина': 'узкий предел: на широком paint_color_check — брак'})
        else:
            zapisat(sdvig, CF.texture_png)
    chisla.update(ΔL=m['ΔL'], ΔE=m['ΔE'], сдвиг=[round(float(x), 1) for x in sdvig], кадры=ist)
    chisla['merki'] = dve_merki(out_glb, V, F, ids, plosh, cel, m, nuzhnyj, sdvig, predel, uzkij_vzyat, P)
    pyatno, brak_pyatna = pyatno_drugogo_cveta(obl, mf, int(P['pyatno_r']), ten_foto(pr_lab, c_foto, P)), ''
    dolya_p = float(pyatno.sum() / obl.sum())
    if dolya_p >= P['pyatno_dolya']:
        # пятно сверяется по точкам камеры фото: краска готового файла без света плюс поправка света тура, снятая с переда
        _j, _b, _ii, tex2, _V, _F, uvc2 = CF.load_glb(out_glb)
        fa2 = CF.face_colors(tex2, uvc2)
        s_kamery, s_pereda = (CF.rgb_to_lab(CF.render_flat2(V, F, fa2, ids, a, el, PX)[0].astype(np.uint8)) for a in (yaw, 0.0))
        popravka = np.median(CF.rgb_to_lab(kadr)[obl_p], axis=0) - np.median(s_pereda[obl_p], axis=0)
        mp = merka(np.median(pr_lab[pyatno], axis=0), np.median(s_kamery[pyatno], axis=0) + popravka, P)
        chisla['второй_цвет_фото'] = {'доля': round(dolya_p, 2), 'ΔL': mp['ΔL'], 'ΔE': mp['ΔE']}
        if mp['ΔE'] > P['pyatno_de']:
            brak_pyatna = f'брак: на фото {dolya_p:.0%} видимого материала другого цвета, на модели его нет — ΔL {mp["ΔL"]}, ΔE {mp["ΔE"]}'
    chisla['paint_color_check'] = {k: pc[k] for k in ('итог', 'причины', 'ошибка') if pc and k in pc}      # причины и ошибка — для сверки с глазом
    if chisla['paint_color_check'].get('итог') not in C.PCC_IZMERENO:
        chisla['ne_izmereno'] = [f'цвет, которого нет на фото (paint_color_check): {chisla["paint_color_check"].get("ошибка") or chisla["paint_color_check"].get("итог") or "не запускалась"}']
    why = [] if m['ok'] else [f'брак: цвет при свете тура — ΔL {m["ΔL"]}, ΔE {m["ΔE"]} (нужно ΔL ≥ −5 и ΔE ≤ 5)']
    if brak_pyatna:
        why.append(brak_pyatna)
    if chisla['paint_color_check'].get('итог') == 'брак':
        why.append('paint_color_check: брак — ' + '; '.join(str(x.get('причина', x)) if isinstance(x, dict) else str(x) for x in (pc.get('причины') or [])[:3]))
    return {'статус': C.NE_PROSHLA if why else C.PROSHLA, 'причина': ' | '.join(why), 'числа': chisla}


def bez_mashiny(tovar) -> bool:
    return C.bez_mashiny(tovar)


def run(tovar, kontekst):
    """Шаг «cvet» по договору `kontrakt.py`: `glb_forma` + `rgba` → `glb_cvet`."""
    from . import kodom as KD
    if KD.est(tovar):
        return KD.propustit(tovar, 'glb_forma', 'glb_cvet', 'цвет')
    try:
        glb, foto = C._forma_vhod(tovar, K), tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    return C.po_glavnomu_cvetu(tovar, kontekst, glb, foto)
