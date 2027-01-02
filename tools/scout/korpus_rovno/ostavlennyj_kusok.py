"""Z3923 (p17, 01.01.2027) · ВТОРАЯ ПРОВЕРКА «оставленный кусок» для корпусной поверх Z3866 (решение Астры №9 п.1, `T-20261231-plan67/astra-9/otvet.md`).
Чистые функции (numpy/scipy/cv2) над кадрами «до» и «после» одного вида: ни GLB, ни файлов, ни сети; номеров товаров в коде нет.
Проверка границ 30 px на шести видах (`zashchita.vidy_vorota`) остаётся; эта — независимая от неё.

ЗАЧЕМ. Правило шва (вариант б, Z3866) оставляет куски из «Было», если покраска дала бы границу ≥ 30 px. Каждая граница короче порога, а вместе — светлый или тёмный прямоугольник
прежнего цвета посреди покрашенной плоскости (например, низ левой дверцы). Граница 30 px его не видит, глаз видит.

МЕРА (Астра №9 п.1). Кадр «после» режется на ОБЛАСТИ ОДНОГО ТОНА. Кадр сглаживается медианой SGLAZH_PX; пиксель — «край», если ΔE00 между точками в 2 px по обе стороны
(4 px друг от друга) больше KRAJ_DE: мягкая ступенька на 4–6 px шагом между соседями склейку обманывает, на масштабе 4 px — нет. Соседи (4 соседа, не край) склеиваются, если ΔE00 между
ними ≤ SHAG_DE — плавный свет и градиент плоскости проходят. Область — связная часть после открытия (нить ≤ 4 px — шов, рваный край — пропадает); затем края дорастают на DOROST_PX
сырыми пикселями того же тона (ΔE00 до медианы области ≤ DOROST_DE: вернуть полосу края и углы, срезанные медианой). Область — ≥ PLOSHCHAD_MIN px после доращивания.
Для каждой пары СОСЕДНИХ областей, обе стороны границы: медиана Lab в полосе шириной POLOSA_PX по обе стороны (отступ OTSTUP_PX от самой границы — сглаженный край) → ΔE00 между сторонами в «после».
Полосы у границы, не вся область: плавный градиент света и тень по плоскости их не раздувают.
«ТА ЖЕ ПЛОСКОСТЬ, ОДНОТОННАЯ»: те же две полосы в «до» различаются меньше PLOSKOST_DE. Иначе граница была и до покраски (шов между деталями, тень, фурнитура, другой материал) — не пятно.
Оставленный кусок прежнего цвета и перекрашенный, но не в тот тон, — оба дают ступеньку внутри плоскости, которая в «до» была одним тоном; поэтому области берутся по «после», а не по «изменено / не изменено».
ПЯТНО (Астра №11 §4.1, Z4253 p21, поверх Z3923): одновременно у одной пары соседних областей — площадь обеих ≥ PLOSHCHAD_MIN, ΔE00 «после» ≥ PYATNO_DE, ПРИРОСТ ΔE00 («после» − «до» между теми же полосами)
≥ PRIROST_DE и ступенька шириной ≤ SHIRINA_MAX_PX (`shirina_perekhoda`: 10–90 % подъёма цвета поперёк границы; плавный переход шире — не пятно) — на каком-то из шести видов → FAIL.
Границы 30 px (Z3866) и p90 ≤ 3 остаются как были. Пары, у которых контраст в «до» уже ≥ PLOSKOST_DE (шов, тень, фурнитура, другой материал), меру не решают — старые границы идут через R11–R13.
ЦЕЛАЯ ДЕТАЛЬ (Z4337, решение ведущей v2 по ❓ r11 Z4295): если меньшая из двух областей пары = ЦЕЛАЯ деталь паспорта (полка, держатель штанги), это разный тон деталей, а не заплата; тон детали ведёт этап «Цвет».
Нужна маска деталей вида — кадр меток (`detali`, (h, w) целые, 0 — нет детали; метка → деталь паспорта). Область «целая деталь», если ≥ CELAYA_V_DETALI её пикселей лежат в ОДНОЙ детали И область закрывает
≥ CELAYA_DETAL_V_OBLASTI видимой площади этой детали. Пятно на половине стойки (область закрывает долю детали) — заплата, как и раньше. Область на стыке двух деталей — не целая деталь. Маски нет — правило не действует (как до Z4337).
ФУРНИТУРА (Z4337): цвет детали роли `furnitura` сменён (медианный ΔE00 до→после ≥ FURN_DE по маске детали) — отдельная строка «фурнитура: цвет сменён» для этапа «Хром/фурнитура», ворота корпуса она не решает.
Нечего проверять (изменено < PLOSHCHAD_MIN px, областей ≥ PLOSHCHAD_MIN нет, кадра нет,
разные размеры) → UNKNOWN, никогда не «чисто»: «нечего красить» успехом не считается. Пороги заданы здесь ДО прогона и после просмотра кадров не меняются."""
import numpy as np
from scipy import ndimage as ndi
from scipy import sparse
from scipy.sparse.csgraph import connected_components

VIDY = ('pk1', 'pk2', 'pk3', 'tel1', 'tel2', 'tel3')
PYATNO_DE = 2.0           # Астра №9 п.1: медианный ΔE00 ≥ этого — пятно
PLOSHCHAD_MIN = 400       # Астра №9 п.1: обе области ≥ 400 экранных px (кадр ПК 640×640, телефон 375×667)
IZM_DE = 1.0              # пиксель «изменён», если ΔE00 «до»→«после» больше этого (ниже — шум рендера и сжатия); нужен только для «нечего красить»
SHAG_DE = 0.8             # соседние пиксели «после» одной области, если ΔE00 между ними ≤ этого (свет плавный, пятно — ступенька ≥ PYATNO_DE)
SGLAZH_PX = 5             # медиана кадра «после» перед поиском областей (нечётное, cv2.medianBlur)
KRAJ_DE = 1.0             # пиксель — «край», если ΔE00 между точками в 2 px по обе стороны (по строке или столбцу, 4 px друг от друга) больше этого
DOROST_PX = 4             # края области дорастают на столько px сырыми пикселями того же тона (вернуть полосу края KRAJ_DE и углы, срезанные медианой)
DOROST_DE = 1.0           # «того же тона»: ΔE00 сырого пикселя до медианы области не больше этого
PLOSKOST_DE = 3.0        # та же плоскость: ΔE00 между теми же полосами в «до» меньше этого (то же число, что GRANICA_DE: «шов был и до — не считается»)
PRIROST_DE = 1.0          # Астра №11 §4.1: прирост ΔE00 «после» − «до» между теми же полосами не меньше этого (контраст ВЫРОС из-за правки; старая граница прироста не даёт)
SHIRINA_MAX_PX = 6.0      # Астра №11 §4.1: выраженная ступенька — ширина перехода (от 10 % до 90 % подъёма цвета поперёк границы) не больше этого; плавный переход шире — не пятно
CELAYA_V_DETALI = 0.9     # Z4337: доля пикселей меньшей области, лежащая в одной детали паспорта, не меньше этого — область «внутри одной детали»
CELAYA_DETAL_V_OBLASTI = 0.9   # Z4337: доля видимой площади этой детали, закрытая областью, не меньше этого — область «вся деталь», а не кусок детали
FURN_DE = 3.0             # Z4337: медианный ΔE00 до→после по маске детали-фурнитуры не меньше этого — цвет сменён (то же число, что PLOSKOST_DE: меньшее глазом не видно)
FURN_MIN_PX = 30          # Z4337: фурнитура в кадре меньше стольких px — не меряем (держатель штанги на кадре телефона — десятки px)
ROLI_FURNITURY = ('furnitura',)   # роль паспорта деталей (`role`), которой измеряется сменённый цвет фурнитуры
PROFIL_PX = 12           # профиль поперёк границы берётся на столько px в каждую сторону
PROFIL_MIN_PX = 3         # в ячейке профиля меньше px — ячейка пустая
OTKRYTIE_PX = 2           # открытие 3×3 столько раз: нить ≤ 4 px (шов, рваный край) областью не считается
OTSTUP_PX = 2             # от границы отступ: сглаженный край
POLOSA_PX = 8             # ширина полосы у границы с каждой стороны
POLOSA_MIN = 100          # меньше px в полосе — соприкосновение по углу, сравнивать нечего
FON_BELYJ = 250


def _lab(a):
    import cv2
    return cv2.cvtColor(np.asarray(a).astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)


def _fon(a):
    return (np.asarray(a) > FON_BELYJ).all(-1)


def karta_izmeneniya(do, posle, de00, ignor=None):
    """→ (izm: bool «ΔE00 до→после > IZM_DE», tel: bool «поверхность модели» = не белый фон ни в «до», ни в «после», не ignor)"""
    do, posle = np.asarray(do)[..., :3], np.asarray(posle)[..., :3]
    assert do.shape == posle.shape
    tel = ~(_fon(do) & _fon(posle))
    if ignor is not None:
        tel &= ~np.asarray(ignor, bool)
    de = np.zeros(do.shape[:2], np.float32)
    sel = tel & (np.abs(do.astype(int) - posle.astype(int)).sum(-1) > 0)
    if sel.any():
        de[sel] = de00(_lab(do)[sel], _lab(posle)[sel])
    return (de > IZM_DE) & tel, tel


def oblasti(posle, tel, de00, min_pl=PLOSHCHAD_MIN):
    """Области одного тона на кадре «после». → (метки (h, w) int32, 0 — не область; список номеров; площадь каждой — после открытия ≥ min_pl).
    Склейка соседей по 4 сторонам при ΔE00 ≤ SHAG_DE; вне `tel` ничего не склеивается."""
    import cv2
    posle = np.ascontiguousarray(np.asarray(posle)[..., :3])
    h, w = tel.shape
    lab_syroj = _lab(posle)
    # шум рендера на ровной плоскости рвёт склейку по сырым пикселям (видно на реальных кадрах), поэтому области ищем на кадре, сглаженном медианой SGLAZH_PX;
    # медиана срезает углы — ниже края дорастают сырыми пикселями того же тона, площадь у границы 400 остаётся точной
    lab = _lab(cv2.medianBlur(posle, SGLAZH_PX))
    idx = np.arange(h * w).reshape(h, w)
    de_h = de00(lab[:, :-1].reshape(-1, 3), lab[:, 1:].reshape(-1, 3)).reshape(h, w - 1)
    de_v = de00(lab[:-1, :].reshape(-1, 3), lab[1:, :].reshape(-1, 3)).reshape(h - 1, w)
    # сила края на масштабе 4 px: мягкая ступенька (растянута на 4–6 px, шаг между соседями 0,5–1,2) даёт ≥ 2 на четырёх, плавный свет по плоскости — почти 0; такие пиксели не склеиваем
    kraj = np.zeros((h, w), bool)
    if w > 4:
        kraj[:, 2:-2] |= de00(lab[:, :-4].reshape(-1, 3), lab[:, 4:].reshape(-1, 3)).reshape(h, w - 4) > KRAJ_DE
    if h > 4:
        kraj[2:-2, :] |= de00(lab[:-4, :].reshape(-1, 3), lab[4:, :].reshape(-1, 3)).reshape(h - 4, w) > KRAJ_DE
    gl = tel & ~kraj
    ok_h = gl[:, :-1] & gl[:, 1:] & (de_h <= SHAG_DE)
    ok_v = gl[:-1, :] & gl[1:, :] & (de_v <= SHAG_DE)
    rows = np.concatenate([idx[:, :-1][ok_h], idx[:-1, :][ok_v]])
    cols = np.concatenate([idx[:, 1:][ok_h], idx[1:, :][ok_v]])
    g = sparse.coo_matrix((np.ones(len(rows), np.int8), (rows, cols)), shape=(h * w, h * w))
    _, komp = connected_components(g, directed=False)
    komp = np.where(gl, komp.reshape(h, w) + 1, 0)
    ss = np.bincount(komp.ravel())
    st3 = np.ones((3, 3), bool)
    out = np.zeros((h, w), np.int32)
    ids, nxt = [], 1
    predv = min_pl // 2                      # до доращивания порог вдвое ниже: медиана срезает углы, окончательный порог min_pl — после доращивания
    for k, sl in enumerate(ndi.find_objects(komp), start=1):
        if sl is None or k >= len(ss) or ss[k] < predv:
            continue
        m = ndi.binary_opening(komp[sl] == k, structure=st3, iterations=OTKRYTIE_PX)
        lab_m, n = ndi.label(m, structure=np.ones((3, 3), int))
        if n == 0:
            continue
        sz = np.bincount(lab_m.ravel())
        for j in range(1, n + 1):
            if sz[j] >= predv:
                out[sl][lab_m == j] = nxt
                ids.append(nxt)
                nxt += 1
    # дорастить края на DOROST_PX сырыми пикселями того же тона (ΔE00 до медианы области ≤ DOROST_DE), только в свободное место внутри `tel`
    svobodno = tel & (out == 0)
    for k in ids:
        rk = out == k
        kand = ndi.binary_dilation(rk, st3, iterations=DOROST_PX) & svobodno
        if not kand.any():
            continue
        med = np.median(lab_syroj[rk], axis=0)
        vzyat = np.zeros_like(kand)
        vzyat[kand] = de00(lab_syroj[kand], np.broadcast_to(med, (int(kand.sum()), 3))) <= DOROST_DE
        out[vzyat] = k
        svobodno &= ~vzyat
    ss2 = np.bincount(out.ravel(), minlength=nxt)
    malye = [k for k in ids if ss2[k] < min_pl]
    for k in malye:
        out[out == k] = 0
    return out, [k for k in ids if k not in malye]


def _mediana(lab_kadra, maska):
    return np.median(lab_kadra[maska], axis=0)


def shirina_perekhoda(lp, ri, rn, mi, mn, telo):
    """Ширина перехода между двумя областями, px: расстояние поперёк границы между 10 % и 90 % подъёма цвета «после» от цвета области i к цвету области n (Астра №11 §4.1: «ступенька шириной ≤ 6 px»).
    lp — Lab кадра «после» (вырезка), ri/rn — маски областей, mi/mn — медианные Lab полос у границы (те же, по которым считается ΔE00 пары), telo — не фон и не чужая область.
    Профиль: ось x = знаковое расстояние до области i (внутри i ≤ 0, снаружи > 0), ячейка = медиана Lab пикселей на этом расстоянии (только рядом с областью n); подъём t = проекция на отрезок mi→mn, обрезанная до 0…1; ширину даёт ПЕРВОЕ пересечение уровней 10 % и 90 % (поэтому рябь после пересечения на ширину не влияет).
    Переход шире окна PROFIL_PX (t не дошёл до 90 %) → inf; ступенька без промежуточных пикселей → 1,0 (минимальный шаг сетки). Нет данных → None."""
    d_i = ndi.distance_transform_edt(~ri)
    e_i = ndi.distance_transform_edt(ri)
    d_n = ndi.distance_transform_edt(~rn)
    x = np.where(ri, 1 - e_i, d_i)                                   # граничный пиксель i — 0, первый пиксель за ним — 1
    vozle_n = d_n <= PROFIL_PX
    domen = ((ri & vozle_n) | (rn & (d_i <= PROFIL_PX)) | (telo & ~ri & ~rn & (d_i <= PROFIL_PX) & vozle_n))
    if not domen.any():
        return None
    otrezok = np.asarray(mn, float) - np.asarray(mi, float)
    dl2 = float(otrezok @ otrezok)
    if dl2 <= 0:
        return None
    t_px = ((lp - np.asarray(mi, float)) @ otrezok) / dl2
    xs = np.rint(x[domen]).astype(int)
    ts = t_px[domen]
    kluchi = sorted(set(xs.tolist()))
    profil = []
    for k in kluchi:
        sel = xs == k
        if int(sel.sum()) >= PROFIL_MIN_PX:
            profil.append((k, float(np.median(ts[sel]))))
    if len(profil) < 2:
        return None
    kx = np.array([p[0] for p in profil], float)
    kt = np.clip([p[1] for p in profil], 0.0, 1.0)
    def peresechenie(uroven):
        idx = np.nonzero(kt >= uroven)[0]
        if idx.size == 0:
            return None
        j = int(idx[0])
        if j == 0 or kt[j] == kt[j - 1]:
            return float(kx[j])
        return float(kx[j - 1] + (uroven - kt[j - 1]) / (kt[j] - kt[j - 1]) * (kx[j] - kx[j - 1]))
    x10, x90 = peresechenie(0.1), peresechenie(0.9)
    if x90 is None:
        return float('inf')
    if x10 is None:
        return None
    return max(x90 - x10, 1.0)


def tselaya_detal(maska, detali):
    """Z4337: метка детали, если область `maska` — ЦЕЛАЯ деталь паспорта, иначе None. Условия оба: ≥ CELAYA_V_DETALI пикселей области лежат в одной детали (метка > 0) и область закрывает
    ≥ CELAYA_DETAL_V_OBLASTI видимой площади этой детали. `detali` — (h, w) целые метки деталей вида (0 — нет детали); другой размер, чем у маски, — None (не угадываем)."""
    maska = np.asarray(maska, bool)
    detali = np.asarray(detali)
    n = int(maska.sum())
    if n == 0 or detali.shape != maska.shape:
        return None
    metki, chisla = np.unique(detali[maska], return_counts=True)
    for m, c in zip(metki.tolist(), chisla.tolist()):
        if m <= 0 or c / n < CELAYA_V_DETALI:
            continue
        ploshchad_detali = int((detali == m).sum())
        if ploshchad_detali and c / ploshchad_detali >= CELAYA_DETAL_V_OBLASTI:
            return int(m)
    return None


def pary_oblastej(do, posle, de00, lab, ids, detali=None):
    """Все пары соседних областей, у которых по обе стороны границы есть полоса ≥ POLOSA_MIN px.
    → [dict(i, n метки, pl_i, pl_n, ploshchad=min, polosa_i, polosa_n, de_do, de_po, priros=de_po−de_do, shirina (px; None — не считалась: пара не дошла до порогов ΔE00/прироста), bbox_i, bbox_n)]; bbox — (y0, y1, x0, x1)."""
    lp, ld = _lab(posle), _lab(do)
    st = np.ones((3, 3), bool)
    h, w = lab.shape
    bb = {}
    for k, sl in enumerate(ndi.find_objects(lab), start=1):
        if sl is not None and k in ids:
            bb[k] = (sl[0].start, sl[0].stop, sl[1].start, sl[1].stop)
    out = []
    for a in range(len(ids)):
        for b in range(a + 1, len(ids)):
            i, n = ids[a], ids[b]
            (ay0, ay1, ax0, ax1), (by0, by1, bx0, bx1) = bb[i], bb[n]
            if ay0 - POLOSA_PX > by1 or by0 - POLOSA_PX > ay1 or ax0 - POLOSA_PX > bx1 or bx0 - POLOSA_PX > ax1:
                continue                       # рамки дальше полосы друг от друга — не соседи
            y0, y1 = max(min(ay0, by0) - POLOSA_PX - 1, 0), min(max(ay1, by1) + POLOSA_PX + 1, h)
            x0, x1 = max(min(ax0, bx0) - POLOSA_PX - 1, 0), min(max(ax1, bx1) + POLOSA_PX + 1, w)
            cr = (slice(y0, y1), slice(x0, x1))
            ri, rn = lab[cr] == i, lab[cr] == n
            # полоса Q у границы с P: пиксели Q в POLOSA_PX от P, но дальше OTSTUP_PX
            poloza_n = rn & ndi.binary_dilation(ri, st, iterations=POLOSA_PX) & ~ndi.binary_dilation(ri, st, iterations=OTSTUP_PX)
            if int(poloza_n.sum()) < POLOSA_MIN:
                continue
            poloza_i = ri & ndi.binary_dilation(rn, st, iterations=POLOSA_PX) & ~ndi.binary_dilation(rn, st, iterations=OTSTUP_PX)
            if int(poloza_i.sum()) < POLOSA_MIN:
                continue
            ldc, lpc = ld[cr], lp[cr]
            mi_po, mn_po = _mediana(lpc, poloza_i), _mediana(lpc, poloza_n)
            de_do = float(de00(_mediana(ldc, poloza_i)[None, :], _mediana(ldc, poloza_n)[None, :])[0])
            de_po = float(de00(mi_po[None, :], mn_po[None, :])[0])
            shirina = None
            if de_po >= PYATNO_DE and de_po - de_do >= PRIROST_DE:      # ширину считаем только там, где она может решить итог (дорогой профиль)
                telo = ~_fon(np.asarray(posle)[cr][..., :3]) & (lab[cr] == 0)
                shirina = shirina_perekhoda(lpc, ri, rn, mi_po, mn_po, telo)
            cel_detal = None
            if detali is not None and de_po >= PYATNO_DE and de_po - de_do >= PRIROST_DE:      # Z4337: только там, где пара иначе стала бы пятном; меньшая область — целая деталь?
                menshaya = lab == (i if int((lab == i).sum()) <= int((lab == n).sum()) else n)
                cel_detal = tselaya_detal(menshaya, detali)
            out.append(dict(cel_detal=cel_detal,i=int(i), n=int(n), pl_i=int((lab == i).sum()), pl_n=int((lab == n).sum()),
                            ploshchad=min(int((lab == i).sum()), int((lab == n).sum())),
                            polosa_i=int(poloza_i.sum()), polosa_n=int(poloza_n.sum()),
                            de_do=de_do, de_po=de_po, priros=de_po - de_do, shirina=shirina,
                            bbox_i=(int(ay0), int(ay1 - 1), int(ax0), int(ax1 - 1)), bbox_n=(int(by0), int(by1 - 1), int(bx0), int(bx1 - 1))))
    return out


def pyatna_kadra(do, posle, de00, ignor=None, detali=None):
    """Проверка одного вида. → dict(itog 'ok'|'FAIL'|'UNKNOWN', de (макс. ΔE00 пары в «после» среди пар «той же плоскости», 0 если пар нет), ploshchad (меньшая из двух областей у худшей пары),
    izmeneno (px), par (сколько пар сравнено), primechanie, celye_detali (Z4337: сколько пар, где меньшая область — целая деталь паспорта, исключено из пятен; 0 и без маски)).
    `detali` — необязательная маска деталей вида (см. `tselaya_detal`); без неё проверка работает как до Z4337."""
    do, posle = np.asarray(do)[..., :3], np.asarray(posle)[..., :3]
    if do.shape != posle.shape:
        return dict(itog='UNKNOWN', de=None, ploshchad=0, izmeneno=0, par=0, primechanie='размеры кадров разные')
    izm, tel = karta_izmeneniya(do, posle, de00, ignor)
    n_izm = int(izm.sum())
    if n_izm < PLOSHCHAD_MIN:
        return dict(itog='UNKNOWN', de=None, ploshchad=0, izmeneno=n_izm, par=0, primechanie='нечего проверять: изменено %d px (< %d) — «нечего красить» не успех' % (n_izm, PLOSHCHAD_MIN))
    lab, ids = oblasti(posle, tel, de00)
    if not ids:
        return dict(itog='UNKNOWN', de=None, ploshchad=0, izmeneno=n_izm, par=0, primechanie='областей одного тона ≥ %d px нет (рваная или пёстрая заливка)' % PLOSHCHAD_MIN)
    pary = pary_oblastej(do, posle, de00, lab, ids, detali=detali)
    par = len(pary)
    odnoj = [p for p in pary if p['de_do'] < PLOSKOST_DE]      # граница была и до покраски (шов детали, тень, фурнитура, другой материал) — не эта мера, старые границы проверяют R11–R13 (Астра №11 §4.1)
    if not odnoj:
        return dict(itog='ok', de=0.0, ploshchad=0, izmeneno=n_izm, par=par, priros=None, shirina=None, primechanie='областей %d; пар одной плоскости нет (одна область, границы были и до покраски или соприкосновение по углу)' % len(ids))
    # Астра №11 §4.1: FAIL, только если у одной пары одновременно: обе области ≥ 400 px (области и так ≥ PLOSHCHAD_MIN), ΔE00 «после» ≥ 2,0, прирост ΔE00 ≥ 1,0, ступенька шириной ≤ 6 px
    pyatna = [p for p in odnoj if p['de_po'] >= PYATNO_DE and p['priros'] >= PRIROST_DE and p['shirina'] is not None and p['shirina'] <= SHIRINA_MAX_PX]
    celye = [p for p in pyatna if p.get('cel_detal')]      # Z4337: меньшая область — целая деталь паспорта: разный тон деталей, не заплата (тон детали — этап «Цвет»)
    pyatna = [p for p in pyatna if not p.get('cel_detal')]
    dop = '; целая деталь исключена из пятен: %d' % len(celye) if celye else ''
    if pyatna:
        p = max(pyatna, key=lambda q: q['de_po'])
        return dict(itog='FAIL', de=round(p['de_po'], 2), ploshchad=p['ploshchad'], izmeneno=n_izm, par=par, priros=round(p['priros'], 2), shirina=round(p['shirina'], 1), celye_detali=len(celye), primechanie='областей %d%s' % (len(ids), dop))
    p = max(celye or odnoj, key=lambda q: q['de_po'])      # диагностика: самая контрастная пара одной плоскости (целые детали — первыми: они главная причина «не пятно») и почему она не пятно
    if p.get('cel_detal'):
        pochemu = 'меньшая область — целая деталь паспорта (метка %d), разный тон деталей, не заплата' % p['cel_detal']
    elif p['de_po'] < PYATNO_DE:
        pochemu = 'ΔE00 после %.2f < %.1f' % (p['de_po'], PYATNO_DE)
    elif p['priros'] < PRIROST_DE:
        pochemu = 'прирост ΔE00 %.2f < %.1f (контраст был и до правки: до %.2f)' % (p['priros'], PRIROST_DE, p['de_do'])
    elif p['shirina'] is None:
        pochemu = 'ширину перехода не измерить'
    else:
        pochemu = 'плавный переход шириной %s px > %.0f' % ('более %d' % PROFIL_PX if p['shirina'] == float('inf') else '%.1f' % p['shirina'], SHIRINA_MAX_PX)
    return dict(itog='ok', de=round(p['de_po'], 2), ploshchad=p['ploshchad'], izmeneno=n_izm, par=par, priros=round(p['priros'], 2), shirina=None if p['shirina'] is None or p['shirina'] == float('inf') else round(p['shirina'], 1),
                celye_detali=len(celye), primechanie='областей %d; не пятно: %s' % (len(ids), pochemu))


def furnitura_smenena(do, posle, de00, detali, roli):
    """Z4337: сменён ли цвет фурнитуры на одном виде. `detali` — маска деталей вида ((h, w), метка > 0 — деталь), `roli` — {метка: роль детали паспорта}.
    По каждой детали роли из ROLI_FURNITURY (видимых ≥ FURN_MIN_PX px) — медианный ΔE00 «до»→«после» по её пикселям; ≥ FURN_DE — цвет сменён.
    → dict(smenena True|False|None (None — фурнитуры на виде нет или она мелче FURN_MIN_PX: не измерить, не «цела»), detali [dict(metka, px, de, smenena)])."""
    do, posle, detali = np.asarray(do)[..., :3], np.asarray(posle)[..., :3], np.asarray(detali)
    if do.shape != posle.shape or detali.shape != do.shape[:2]:
        return dict(smenena=None, detali=[])
    lab_d, lab_p = _lab(do), _lab(posle)
    rez = []
    for m, rol in sorted((int(k), v) for k, v in (roli or {}).items()):
        if rol not in ROLI_FURNITURY:
            continue
        maska = detali == m
        n = int(maska.sum())
        if n < FURN_MIN_PX:
            continue
        de = float(np.median(de00(lab_d[maska], lab_p[maska])))
        rez.append(dict(metka=m, px=n, de=round(de, 2), smenena=de >= FURN_DE))
    if not rez:
        return dict(smenena=None, detali=[])
    return dict(smenena=any(r['smenena'] for r in rez), detali=rez)


def vidy_pyatno(po_vidam):
    """Ворота пятна по шести видам. po_vidam: {вид: dict результата `pyatna_kadra`}. → ('ok'|'FAIL'|'UNKNOWN', [виды, где пятно], [виды без данных]).
    FAIL на любом виде важнее нехватки данных; иначе хоть один вид без данных (нет кадра, нечего проверять) — UNKNOWN, не «чисто»."""
    plohie, neizv = [], []
    for v in VIDY:
        r = (po_vidam or {}).get(v)
        it = r.get('itog') if isinstance(r, dict) else None
        if it == 'FAIL':
            plohie.append(v)
        elif it != 'ok':
            neizv.append(v)
    if plohie:
        return 'FAIL', plohie, neizv
    return ('UNKNOWN', [], neizv) if neizv else ('ok', [], [])


def itog_vorot(*itogi):
    """худший из итогов ворот: FAIL > UNKNOWN > ok. Пустой набор — UNKNOWN (проверки не было)."""
    if not itogi:
        return 'UNKNOWN'
    if 'FAIL' in itogi:
        return 'FAIL'
    if any(i != 'ok' for i in itogi):
        return 'UNKNOWN'
    return 'ok'
