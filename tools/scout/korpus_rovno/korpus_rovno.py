"""Z2374 (c4, 31.12.2026) · РОВНЫЙ ЦВЕТ КОРПУСНОЙ вместо брака «нового цвета» (владелец TG 1554–1556: пятна на корпусных товарах).
Живой код (cvet_po_chastyam*.py, etap4_cvet.py, gotovo-1230, страница) не меняется: это копия-надстройка, номеров товаров в коде нет — только аргументы и данные.

ЧТО НЕ ТАК БЫЛО (ответ Астры, сверка v2): сдвиг цвета на постоянный вектор Lab сохранял старые пятна и давал скачок на краю неполной маски; целостность детали не проверялась;
у деталей ОДНОЙ роли цель с фото разная (тень/свет на фото) — у одной панели две половины разного цвета.
ПРАВИЛО (границы заданы здесь, ДО прогона; после просмотра не меняются):
  1. Класс детали из f5-vybor-v3: корпусная → РОВНЫЙ альбедо; дерево → только тон со СОХРАНЕНИЕМ фактуры (ADR-0587), и только если деталь целая по f3; остальные классы не трогаются.
  2. Цвет цели — с фото, своей маской, уверенность высокая (как в cvet_po_chastyam_v2.cvet_s_foto); нейтральная цель — не трогаем (тон не определён).
  3. Целая однотонная панель = свои тексели (покрыты только ею) ≥ SVOI_MIN от всех её текселей (иначе маска неполная, края общие с чужими), их ≥ MIN_TEKS,
     доля текселей в ΔE00 ≤ ODNOTON_R от медианы ≥ ODNOTON_DOLYA. Подтверждение f3 «часть склеила несколько деталей» — НЕ целая. f4 «ВСЯ» разрешением на деталь не считается.
  4. Детали ОДНОЙ роли и вида (rol, vid) — один цвет: цель группы = медиана целей, взвешенная числом пикселей фото; если хоть одна значимая деталь группы не прошла — НЕ трогается вся группа
     (иначе половина панели нового цвета, половина старого — то самое пятно).
  5. ΔE00(медиана детали, цель) < DE_MIN — в норме; > DE_MAX — другой материал; клип гаммы > KLIP_MAX — не красим.
  6. Деталь заливается ровным цветом (текстура = цель / множитель материала), только свои тексели + KRAJ_PX пустого поля вокруг; освещение оставляет рендер.
  7. Детектор до сдачи: новая протяжённая граница на кадрах «после» (ΔE00 > GRANICA_DE там, где в «до» ≤ GRANICA_DE, связная длиной ≥ GRANICA_DLINA) → модель не сдаётся.
Вес — снаружи (vorota_vesa.py)."""
import numpy as np
from scipy import ndimage as ndi

KLASS_ROVNO = ('korpusnaya',)
KLASS_TON = ('derevo',)
SVOI_MIN = 0.90
MIN_TEKS = 300
ODNOTON_R = 12.0
ODNOTON_DOLYA = 0.85
NEITRAL_C = 6.0
DE_MAX = 25.0
DE_MIN = 2.0
KLIP_MAX = 0.01
KRAJ_PX = 2
GRUPPA_MIN_TEKS = 1000
GRANICA_DE = 3.0
GRANICA_DLINA = 30
RAZBROS_P90_MAX = 3.0
RING_PX = 3
SAME_DE = 8.0
# --- Z2551 (p9, 31.12): правила ДО прогона; после просмотра кадров не меняются
VYBROS_DE = 15.0          # тексель своей детали «другого цвета», если ΔE00 к медиане детали больше этого (тёмные заглушки на золотом каркасе)
VYBROS_MAX_TEKS = 30000   # такие пятна — «мелкая деталь» (заглушка, ручка), если связная группа не больше этого; большие области (тень, свет) красятся как раньше
VYBROS_KRAJ = 2           # вокруг мелкой детали ещё столько пикселей остаётся из «Было» (сглаженный край)


def vzv_mediana(vals, ves):
    """взвешенная медиана по каждому каналу (vals (N,3), ves (N,))"""
    vals = np.asarray(vals, float)
    ves = np.asarray(ves, float)
    out = []
    for c in range(vals.shape[1]):
        o = np.argsort(vals[:, c])
        cw = np.cumsum(ves[o])
        out.append(vals[o, c][np.searchsorted(cw, cw[-1] / 2.0)])
    return np.array(out)


def proverka_chasti(pix_lab, svoi_dolya, de00):
    """вид детали без цели: → None (годна) или причина. pix_lab (N,3) Lab её СВОИХ текселей; svoi_dolya — доля своих текселей от всех текселей детали"""
    if svoi_dolya < SVOI_MIN:
        return 'маска детали неполная: своих текселей %.0f %% (нужно ≥ %.0f %%)' % (100 * svoi_dolya, 100 * SVOI_MIN)
    if len(pix_lab) < MIN_TEKS:
        return 'мало текселей'
    med = np.median(pix_lab, axis=0)
    dolya = float((de00(pix_lab, np.broadcast_to(med, pix_lab.shape)) <= ODNOTON_R).mean())
    if dolya < ODNOTON_DOLYA:
        return 'не однотонная: %.0f %% текселей в пределах %.0f ΔE00 (нужно ≥ %.0f %%)' % (100 * dolya, ODNOTON_R, 100 * ODNOTON_DOLYA)
    return None


def proverka_celi(med_lab, cel_lab, de00):
    """→ (решение 'ok'|'v_norme'|причина, ΔE00 до)"""
    cel = np.asarray(cel_lab, float)
    de = float(de00(np.asarray(med_lab, float)[None, :], cel[None, :])[0])
    if float(np.hypot(cel[1], cel[2])) < NEITRAL_C:
        return 'нейтральный цвет цели (тон не определён)', de
    if de > DE_MAX:
        return 'другой материал (ΔE00 %.1f > %.0f)' % (de, DE_MAX), de
    if de < DE_MIN:
        return 'v_norme', de
    return 'ok', de


def cel_gruppy(celi, px):
    """цель группы одной роли: взвешенная (пиксели фото) медиана Lab целей"""
    return vzv_mediana(np.asarray(celi, float), np.asarray(px, float))


def ploskij_teksel(cel_lab, fac3, lab_to_lin, lin_to_srgb255):
    """цвет текселя (uint8 (3,)) такой, что в сцене с множителем материала получается цель; → (rgb8, клип: цвет вне гаммы текстуры)"""
    lin = lab_to_lin(np.asarray(cel_lab, float)[None, :]) / np.maximum(np.asarray(fac3, float), 1e-3)[None, :]
    klip = bool(((lin < -1e-4) | (lin > 1 + 1e-4)).any())
    return np.rint(lin_to_srgb255(np.clip(lin, 0, 1)))[0].astype(np.uint8), klip


def zalit(arr, mask, rgb8):
    """копия arr, где mask = ровный rgb8"""
    out = arr.copy()
    out[mask] = np.asarray(rgb8, np.uint8)
    return out


def prichina_oshibki(e):
    """Причина для таблицы, когда модель не обработалась: понятными словами (без сырого KeyError), всегда UNKNOWN, никогда «годна»."""
    if isinstance(e, KeyError) and e.args and 'baseColorTexture' in str(e.args[0]):
        return 'у модели нет текстуры цвета (baseColorTexture) — красить нечего, способ неприменим'
    return 'ошибка: %s' % repr(e)[:200]


def maska_zapisi(excl, masks_i, cover, zanyato, zashchita=None):
    """свои тексели детали + KRAJ_PX пустого поля вокруг (без чужих и без уже занятых другой залитой деталью).
    Z3866: zashchita (bool-маска, `zashchita.maska_zashchity`) — фурнитура и крышка: туда не пишем НИКОГДА, ни своими текселями, ни каймой."""
    drugie = (cover - masks_i.astype(np.int16)) > 0
    mw = ndi.binary_dilation(excl, iterations=KRAJ_PX) & ~drugie & ~zanyato
    mw |= excl & ~zanyato
    if zashchita is not None:
        mw &= ~zashchita
    return mw


def granica_pyatna(do, posle, de00, ignor=None):
    """Новая протяжённая граница цвета на кадре/атласе «после» по сравнению с «до» (карта «после − до»).
    do, posle — RGB uint8 одного размера. Пара соседних пикселей — «новый шов», если ΔE00 между ними в «после» > GRANICA_DE, а в «до» ≤ GRANICA_DE
    (конструктивный шов был и до — не считается). Связные (8 соседей) группы таких пикселей; → (самая длинная, всего пикселей)."""
    nov = granica_karta(do, posle, de00, ignor)
    if not nov.any():
        return 0, 0
    lab, k = ndi.label(nov, structure=np.ones((3, 3), int))
    ss = np.bincount(lab.ravel())[1:]
    return int(ss.max()), int(nov.sum())


def granica_karta(do, posle, de00, ignor=None):
    """карта (bool, как кадр) пикселей «нового шва» — см. granica_pyatna; нужна и для листа, где они закрашены"""
    import cv2
    assert do.shape == posle.shape
    f = lambda a: cv2.cvtColor(a.astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)   # noqa: E731
    lb, la = f(do), f(posle)
    zona = np.ones(do.shape[:2], bool) if ignor is None else ~ignor
    nov = np.zeros(do.shape[:2], bool)
    for sl_a, sl_b in (((slice(None), slice(0, -1)), (slice(None), slice(1, None))), ((slice(0, -1), slice(None)), (slice(1, None), slice(None)))):
        za = zona[sl_a] & zona[sl_b]
        # считаем ΔE00 только там, где Lab «после» хоть чуть отличается — на остальном 0 (экономия на 4096²)
        d_a = np.zeros(za.shape, np.float32)
        d_b = np.zeros(za.shape, np.float32)
        sel = za & ((np.abs(la[sl_a] - la[sl_b]).sum(-1) > 0.5) | (np.abs(lb[sl_a] - lb[sl_b]).sum(-1) > 0.5))
        if sel.any():
            d_a[sel] = de00(la[sl_a][sel], la[sl_b][sel])
            d_b[sel] = de00(lb[sl_a][sel], lb[sl_b][sel])
        n = (d_a > GRANICA_DE) & (d_b <= GRANICA_DE)
        nov[sl_a] |= n
    return nov


def smezhnyj_ostatok(own, ostatok, lab_ostatka, med, de00, kolco=RING_PX):
    """Целость детали (Астра, :163–173): рядом с её текселями лежит поверхность, которую пак НЕ отнёс ни к одной детали, и она того же цвета (ΔE00 к медиане детали ≤ SAME_DE) —
    значит деталь отрезана от своего продолжения; ровная заливка оставит ступеньку на стыке (ровный цвет против старой текстуры).
    own, ostatok — bool-маски атласа; lab_ostatka(mask) → Lab текселей маски; → доля колец-текселей (кольцо шириной kolco вокруг детали), занятых таким остатком."""
    k = ndi.binary_dilation(own, iterations=kolco) & ~own
    vse = int(k.sum())
    sos = k & ostatok
    if vse == 0 or not sos.any():
        return 0.0
    pix = lab_ostatka(sos)
    return float((de00(pix, np.broadcast_to(np.asarray(med, float), pix.shape)) <= SAME_DE).sum()) / vse


def prodolzhenie_ostatka(own, ostatok, lab_ostatka, med, de00, kolco=RING_PX):
    """Z2551: поверхность, которую пак не отнёс ни к одной детали (ostatok), того же цвета, что деталь (ΔE00 к медиане ≤ SAME_DE),
    и связная с кольцом вокруг детали — продолжение этой детали; её красим вместе с деталью, иначе на стыке остаётся ступенька
    (ровный цвет против старой текстуры). → bool-маска (как own), без самих текселей детали."""
    pr = np.zeros(own.shape, bool)
    if not ostatok.any():
        return pr
    k = ndi.binary_dilation(own, iterations=kolco) & ~own
    if not (k & ostatok).any():
        return pr
    pix = lab_ostatka(ostatok)
    same = np.zeros(own.shape, bool)
    same[ostatok] = de00(pix, np.broadcast_to(np.asarray(med, float), pix.shape)) <= SAME_DE
    lab_, nlab = ndi.label(same, structure=np.ones((3, 3), bool))
    if nlab == 0:
        return pr
    kasaet = np.unique(lab_[k & same])
    kasaet = kasaet[kasaet > 0]
    if len(kasaet) == 0:
        return pr
    return np.isin(lab_, kasaet)


def razbros_p90(arr_rgb, mask, de00, lab_fn):
    """разброс на однотоне после сжатия: p90 ΔE00 текселей маски к их медиане"""
    pix = lab_fn(arr_rgb[mask])
    if len(pix) == 0:
        return None
    med = np.median(pix, axis=0)
    return float(np.percentile(de00(pix, np.broadcast_to(med, pix.shape)), 90))


def vybros_maska(own, lab_own, med, de00):
    """Z2551: мелкие детали другого цвета ВНУТРИ детали (заглушки ножек, ручки): их не заливаем, они остаются из «Было».
    own — bool-маска текселей детали (атлас), lab_own (N,3) — Lab её текселей в порядке arr[own], med — медиана детали;
    → bool-маска (как own): связные (8 соседей) группы текселей с ΔE00 к медиане > VYBROS_DE, не больше VYBROS_MAX_TEKS, + VYBROS_KRAJ пикселей вокруг."""
    dev = np.zeros(own.shape, bool)
    if len(lab_own) == 0:
        return dev
    d = de00(np.asarray(lab_own, float), np.broadcast_to(np.asarray(med, float), np.asarray(lab_own).shape))
    dev[own] = d > VYBROS_DE
    if not dev.any():
        return dev
    lab, _k = ndi.label(dev, structure=np.ones((3, 3), int))
    ss = np.bincount(lab.ravel())
    ok = ss <= VYBROS_MAX_TEKS
    ok[0] = False
    mal = ok[lab]
    if not mal.any():
        return mal
    return ndi.binary_dilation(mal, iterations=VYBROS_KRAJ)


def gruppy(chasti):
    """chasti: [{'id','rol','vid',...}] → {(rol, vid): [индексы]}"""
    g = {}
    for i, c in enumerate(chasti):
        g.setdefault((c.get('rol'), c.get('vid')), []).append(i)
    return g
