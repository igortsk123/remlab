"""Z3866 (p20, 01.01.2027) · три правила ровного цвета корпусной по решению Астры №7 §1 «p20» (`T-20261231-plan67/astra-7/otvet.md`, план `astra-5/otvet.md`).
Чистые функции (numpy/scipy/cv2), без GLB, файлов и сети; номеров товаров в коде нет — только роли, классы, маски и числа. Подключает их `run_korpus.py`.

1. ЗАГЛУШКИ ДРУГОГО ЦВЕТА И ФУРНИТУРА. Защита «ΔE00 > 15, до 30 000 текселей, кайма 2 px» (`korpus_rovno.vybros_maska`) остаётся ДОПОЛНИТЕЛЬНЫМ детектором.
   Фурнитура (роль `furnitura` в паке или класс `metall`) защищена НЕЗАВИСИМО от площади и цвета: её текселя (+ кайма 2 px) не пишет никто; после записи
   `izmeneno_tekselov(до, после, защита)` обязано быть 0 — иначе модель не сдаётся (запрещённых записей 0).
2. ШОВ ЯЩИКА — вариант (б). Ровная заливка может положить лицо (фасад ящика, рамку) в другой тон, чем соседняя НЕтронутая неоднотонная деталь — по контуру шов.
   Шов появился (новая протяжённая граница ≥ SHOV_DLINA пикселей около куска записи) → кусок остаётся из «Было» (исходное лицо), круг повторяется, пока швов нет;
   не сошлось за MAKS_KRUGOV кругов — вся запись детали снимается. Общий цвет группы (одна роль и вид) — только если однотонность КАЖДОЙ значимой детали подтверждена
   (`gruppa_razreshena`). Порог границ 30 px на каждом из шести видов — ворота `vidy_vorota`.
3. СТУПЕНЬКА У КРЫШКИ. Остров атласа, где вверх смотрит ≥ 50 % площади в UV (`steny.ostrova_kryshki`), не пишем целиком: ни деталь, ни кайма, ни «продолжение»
   (оно выключено); изменённых текселей крышки 0 (`izmeneno_tekselov`). Цель — медиана самой детали допустима для местного выравнивания, но итог сверяется с фото
   (`sverka_s_foto`). Дерево ровно не заливаем: только сдвиг тона с сохранением рисунка (`rezhim_po_klassu`), волокно проверяется (`volokno_vidno`).
Пороги названы здесь и заданы до прогона на 22; настроены на части «45» (Z3402) и не менялись после просмотра 22."""
import json
import os

import numpy as np
from scipy import ndimage as ndi

import korpus_rovno as K

# --- 1. фурнитура
FURNITURA_ROLI = ('furnitura',)
KLASS_ZASHCHITY = ('metall',)
ZASHCHITA_KRAJ_PX = 2

# --- 2. шов
SHOV_DLINA = K.GRANICA_DLINA      # 30: самая длинная новая граница ≥ этого — шов (на кадре — пикселей кадра, на атласе — текселей)
SHOV_KOLCO = 2                    # кольцо вокруг куска записи, где ищем новую границу
MAKS_KRUGOV = 6
VIDY = ('pk1', 'pk2', 'pk3', 'tel1', 'tel2', 'tel3')

# --- 3. крышка, фото, дерево
FOTO_DE_MAX = K.DE_MAX            # итог дальше этого от цвета фото — «другой цвет», не сдаём
VOLOKNO_STD_MIN = 0.8             # σ светлоты после / до ≥ этого: рисунок дерева сохранён
REZHIM_PO_KLASSU = {'korpusnaya': 'rovno', 'derevo': 'ton'}


# ---------------------------------------------------------------- 1. фурнитура
def zashchishchena(rol, klass):
    """деталь — фурнитура: роль из FURNITURA_ROLI или класс из KLASS_ZASHCHITY (площадь и цвет не смотрим)"""
    return (rol in FURNITURA_ROLI) or (klass in KLASS_ZASHCHITY)


def maska_zashchity(masks, roli, klassy, forma, krm=None):
    """bool-маска атласа, куда писать нельзя: ВСЕ текселя (masks[i] — что покрыта гранями детали, не только «своё») фурнитуры + кайма ZASHCHITA_KRAJ_PX;
    krm — острова крышки (если даны) входят целиком (изменённых текселей крышки 0)."""
    z = np.zeros(forma, bool)
    for m, r, k in zip(masks, roli, klassy):
        if zashchishchena(r, k):
            z |= np.asarray(m, bool)
    if z.any() and ZASHCHITA_KRAJ_PX > 0:
        z = ndi.binary_dilation(z, structure=np.ones((3, 3), bool), iterations=ZASHCHITA_KRAJ_PX)   # квадрат, не ромб: углы каймы тоже защищены
    if krm is not None:
        z |= np.asarray(krm, bool)
    return z


def izmeneno_tekselov(do, posle, maska):
    """сколько текселей маски отличается («после» ≠ «до») — для фурнитуры и крышки обязано быть 0"""
    if maska is None or not np.asarray(maska).any():
        return 0
    return int((np.any(np.asarray(do) != np.asarray(posle), axis=-1) & np.asarray(maska, bool)).sum())


# ---------------------------------------------------------------- 2. шов ящика
def komponenty(maska):
    """связные (8 соседей) куски маски записи → (метки (h, w), число). Кусок ≈ остров/лицо детали."""
    return ndi.label(np.asarray(maska, bool), structure=np.ones((3, 3), int))


def _kadr(maska, kolco):
    """bbox маски с запасом kolco+1 → (slice, slice) или None"""
    ys, xs = np.where(maska)
    if len(ys) == 0:
        return None
    p = kolco + 1
    return (slice(max(int(ys.min()) - p, 0), int(ys.max()) + p + 1), slice(max(int(xs.min()) - p, 0), int(xs.max()) + p + 1))


def shov_kuska(do, posle, kusok, de00, kolco=SHOV_KOLCO, ignor=None):
    """самая длинная НОВАЯ граница цвета (ΔE00 > GRANICA_DE в «после», ≤ GRANICA_DE в «до»; `korpus_rovno.granica_pyatna`) в кольце шириной kolco вокруг куска записи.
    ignor — bool-маска атласа, которую не смотрим (пустое поле атласа вне поверхности модели: там «граница» — не шов на модели)."""
    sl = _kadr(kusok, kolco)
    if sl is None:
        return 0
    zona = ndi.binary_dilation(kusok, iterations=kolco)[sl]
    ign = ~zona if ignor is None else (~zona | np.asarray(ignor, bool)[sl])
    dl, _vs = K.granica_pyatna(np.asarray(do)[sl], np.asarray(posle)[sl], de00, ignor=ign)
    return int(dl)


def otsev_po_shvu(do, postroit, kuski, de00, porog=SHOV_DLINA, maks_krugov=MAKS_KRUGOV, ignor=None):
    """Вариант (б): куски записи, около которых появился шов ≥ porog, возвращаются «Было» (исходное лицо); круг повторяется на оставшихся.
    do — атлас «до» (RGB uint8); postroit(ostavit: frozenset ключей) → атлас «после» без этих кусков; kuski — {ключ: bool-маска записи куска}.
    → (ostavit: set ключей, dlini: {ключ: длина шва после последнего круга}, soshlos: bool). Не сошлось — все куски остаются прежними, soshlos False."""
    ostavit = set()
    dl = {}
    for _ in range(maks_krugov):
        posle = postroit(frozenset(ostavit))
        dl = {k: shov_kuska(do, posle, m, de00, ignor=ignor) for k, m in kuski.items() if k not in ostavit}
        plohie = {k for k, v in dl.items() if v >= porog}
        if not plohie:
            return ostavit, dl, True
        ostavit |= plohie
    return set(kuski), dl, False


def gruppa_razreshena(odnoton):
    """Общий цвет группы разрешён, только если однотонность КАЖДОЙ значимой детали подтверждена (True). None (не проверена), False, пустая группа — нет.
    odnoton: список True/False/None по значимым деталям группы."""
    return len(odnoton) > 0 and all(isinstance(x, (bool, np.bool_)) and bool(x) for x in odnoton)


def vidy_vorota(dliny, porog=SHOV_DLINA):
    """Ворота по шести видам (три ПК, три телефона): → ('ok'|'FAIL'|'UNKNOWN', [виды, где шов ≥ порога]). Нет вида или число не число — UNKNOWN (не «чисто»)."""
    plohie, neizv = [], []
    for v in VIDY:
        d = (dliny or {}).get(v)
        if d is None or isinstance(d, bool) or not isinstance(d, (int, float, np.integer, np.floating)) or d != d or d < 0:
            neizv.append(v)
        elif d >= porog:
            plohie.append(v)
    if plohie:                       # найденный шов важнее нехватки вида
        return 'FAIL', plohie
    return ('UNKNOWN', neizv) if neizv else ('ok', [])


# ---------------------------------------------------------------- 3. крышка, фото, дерево
def sverka_s_foto(med_posle_lab, cel_foto_lab, de00):
    """итоговый цвет детали (медиана Lab после) против цвета с фото → (ok, ΔE00). Цвета фото нет — (None, None): не сверено, а не «хорошо»."""
    if cel_foto_lab is None:
        return None, None
    de = float(de00(np.asarray(med_posle_lab, float)[None, :], np.asarray(cel_foto_lab, float)[None, :])[0])
    return de <= FOTO_DE_MAX, de


# ---------------------------------------------------------------- 4. малая деталь не гасит группу (Z4625)
MALAYA_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gruppa_malaya_pravila.json')


def pravila_maloj(path=None):
    with open(path or MALAYA_JSON, encoding='utf-8') as f:
        return json.load(f)


def malye_vne_gruppy(tekselov, px, meds, celi, de00, pr, de_max=None, foto_max=None):
    """Z4625: какие детали группы вывести из неё, когда группа получила цветовой отказ (вызывать только после него).
    tekselov, px — числа (тексели детали в атласе; пиксели фото), meds — медианы Lab деталей, celi — их цели с фото (Lab), de00 — функция ΔE00, pr — gruppa_malaya_pravila.json.
    → {номер в списке: dict(dolya, dolya_px, de_med, de_foto)} — выводимые; пусто — группа как раньше.
    Деталь выводится, если (а) малая по текселям И по пикселям фото (строго меньше порогов), (б) все выводимые вместе не больше summa_dolej_max,
    (в) остаток группы не меньше ostatok_min_tekselej, (г) деталь далека от цели ОСТАЛЬНЫХ (цель считается без всех кандидатов сразу — результат не зависит от порядка):
    ΔE00 её медианы > de_max или цели с фото от цели остальных > foto_max. Веса пикселей недостоверны (≤ 1 — заглушка чтения) — не выводим никого."""
    de_max = K.DE_MAX if de_max is None else de_max
    foto_max = FOTO_DE_MAX if foto_max is None else foto_max
    n = len(tekselov)
    if not pr.get('vklyucheno', True) or n < 2 or len(px) != n:
        return {}
    tek = np.asarray(tekselov, float)
    pik = np.asarray(px, float)
    if (pik <= 1.0).any() or tek.sum() <= 0:
        return {}
    dt = tek / tek.sum()
    dp = pik / pik.sum()
    kand = [k for k in range(n) if dt[k] < pr['dolya_tekselov_max'] and dp[k] < pr['dolya_pikselej_max']]
    if not kand or float(dt[kand].sum()) > pr['summa_dolej_max']:
        return {}
    ost = [k for k in range(n) if k not in kand]
    if not ost or float(tek[ost].sum()) < pr['ostatok_min_tekselej']:
        return {}
    cg = K.cel_gruppy([celi[k] for k in ost], [px[k] for k in ost])
    out = {}
    for k in kand:
        de_m = float(de00(np.asarray(meds[k], float)[None, :], np.asarray(cg, float)[None, :])[0])
        de_f = None if celi[k] is None else float(de00(np.asarray(cg, float)[None, :], np.asarray(celi[k], float)[None, :])[0])      # цель с фото от цели остальных (как sverka_s_foto, но с переданным пределом)
        if de_m > de_max or (de_f is not None and de_f > foto_max):
            out[k] = dict(dolya=float(dt[k]), dolya_px=float(dp[k]), de_med=de_m, de_foto=de_f)
    return out


def ocenit_gruppu(px, meds, celi, de00, mediana=False):
    """цель группы по её членам и проверки: → (цель cg (Lab), res [(k, 'ok'|'v_norme'|причина, ΔE00 медианы до цели)], bad — те из res, что не ok и не v_norme, а если их нет — первая деталь, чей итог (цель группы)
    дальше FOTO_DE_MAX от цвета с фото: [(k, причина, ΔE00)]). k — номер члена в переданных списках. mediana=True — цель = среднее медиан деталей (Z2640, цвет страницы не меняем)."""
    if mediana:
        cg = np.mean([np.asarray(m, float) for m in meds], axis=0)
        res = [(k, 'ok', 0.0) for k in range(len(meds))]
    else:
        cg = K.cel_gruppy(celi, px)
        res = [(k,) + K.proverka_celi(meds[k], cg, de00) for k in range(len(meds))]
    bad = [x for x in res if x[1] not in ('ok', 'v_norme')]
    if not bad:
        for k in range(len(meds)):
            okf, de_f = sverka_s_foto(cg, celi[k], de00)
            if okf is False:
                bad = [(k, 'цвет итога далеко от фото: ΔE00 %.1f > %.0f' % (de_f, FOTO_DE_MAX), de_f)]
                break
    return cg, res, bad


def reshit_gruppu(tekselov, px, meds, celi, de00, pr, mediana=False, mozhno_vyvodit=True):
    """Z4625: решение по группе — цель, проверки и, при цветовом отказе, вывод малых деталей, далёких от остальных (`malye_vne_gruppy`); после вывода цель и ВСЕ проверки считаются заново по остальным.
    → dict(cg, res, bad, ostayutsya [k], vyvedeny {k: dict(...)}, bad_do — отказ до вывода). Группа, которая и раньше проходила, не меняется; вывод не помог (остаток тоже не прошёл) — как раньше (vyvedeny пуст)."""
    cg, res, bad = ocenit_gruppu(px, meds, celi, de00, mediana)
    n = len(meds)
    out = dict(cg=cg, res=res, bad=bad, ostayutsya=list(range(n)), vyvedeny={}, bad_do=bad)
    if not bad or mediana or not mozhno_vyvodit:
        return out
    vyv = malye_vne_gruppy(tekselov, px, meds, celi, de00, pr)
    if not vyv:
        return out
    ost = [k for k in range(n) if k not in vyv]
    cg2, res2, bad2 = ocenit_gruppu([px[k] for k in ost], [meds[k] for k in ost], [celi[k] for k in ost], de00)
    if bad2:
        return out
    return dict(cg=cg2, res=[(ost[j], rs, de) for j, rs, de in res2], bad=[], ostayutsya=ost, vyvedeny=vyv, bad_do=bad)


def rezhim_po_klassu(klass):
    """'rovno' — корпусная (ровная заливка), 'ton' — дерево (только сдвиг тона с рисунком), иначе None (не трогаем)"""
    return REZHIM_PO_KLASSU.get(klass)


def volokno_vidno(l_do, l_posle, minimum=VOLOKNO_STD_MIN):
    """рисунок (волокно) сохранён: σ светлоты текселей детали после ≥ minimum × σ до. До без рисунка (σ < 0,5 L*) — нечего сохранять, True."""
    l_do, l_posle = np.asarray(l_do, float), np.asarray(l_posle, float)
    if l_do.size == 0 or l_posle.size == 0:
        return False
    s0 = float(l_do.std())
    if s0 < 0.5:
        return True
    return float(l_posle.std()) >= minimum * s0
