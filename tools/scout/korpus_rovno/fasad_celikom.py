"""Z4567 (p21, 02.01.2027) · «ФАСАД ЦЕЛИКОМ ИЛИ FAIL» для шага корпуса (5б Z4502: светлая заплатка на фасаде одного из шкафов; Codex 02.01: правило верное, но недостаточное —
нужны покрытие UV по островам, сохранность соседей и волокна, независимый детектор пятен по шести видам).
Чистые функции (numpy/scipy/cv2) над атласом и кадрами: ни GLB, ни файлов (кроме json правил), ни сети; номеров товаров в коде нет — только роли, маски, числа.
Все пороги — `fasad_celikom_pravila.json` (заданы ДО прогона, после просмотра кадров не меняются). Подключают `run_korpus.py` (атлас) и `detektor_kadry.py` (кадры).

(1) ПОКРЫТИЕ (`pokrytie_detali`). Правило шва Z3866 (вариант б) возвращает «Было» кусок записи, у которого появилась новая граница ≥ 30 текселей: каждая граница короче порога, а вместе —
    светлый прямоугольник посреди выровненной дверцы. Теперь на фасаде такой кусок не оставляют: своя поверхность детали (её текселя минус заглушки другого цвета и фурнитура)
    должна быть записана целиком. FAIL, если (а) осталась связная часть ≥ kusok_min_tekselej, (б) записано меньше pokrytie_min своей поверхности, (в) остров атласа
    (связная часть своей поверхности) ≥ ostrov_min_tekselej записан меньше ostrov_pokrytie_min. Деталь не выровнять целиком — модель не выдаётся, причина пишется.
(2) СОСЕДИ И ВОЛОКНО. `sosedi_detalej`: нетронутые детали «после» против «до» (оба через один AVIF) — доля текселей дальше шума кодека ≤ dolya_max.
    `volokno`: деталь в режиме «тон с фактурой» — σ высоких частот светлоты после / до, корреляция высоких частот до и после, поворот оси волокна (структурный тензор).
(3) ВТОРОЙ РУБЕЖ ПО КАДРАМ (`pyatno_kadra`, `itog_vidov`): внутри каждой детали фасада (маска деталей вида), которую правка изменила (типичное ΔE00 до/после — перцентиль tipichnoe_percentil — не меньше izmen_de),
    связная область, изменившаяся не больше чем на долю ne_izmen_otnoshenie от типичного (медианный фильтр sglazhivanie_px против шума) и отличающаяся от нового общего тона детали
    (медиана части, изменённой не меньше чем на tronuto_otnoshenie от типичного) на ≥ kontrast_de: кусок из «Было» посреди выровненной детали. Меры относительные: сдвиг «до»/«после»
    из-за рендера и кодека (на одних и тех же нетронутых деталях ΔE00 ≈ 2,4) в них входит и в типичное, и в область. Не зависит от `ostavlennyj_kusok` (области одного тона и границы) — там другая мера, здесь сравнение до/после внутри маски детали.
Нечего проверять (нет своей поверхности, нет маски деталей, нет деталей нужной роли) → None / UNKNOWN, никогда не «годно»."""
import json
import os

import numpy as np
from scipy import ndimage as ndi

_DIR = os.path.dirname(os.path.abspath(__file__))
STRUKT8 = np.ones((3, 3), int)


def pravila(path=None):
    with open(path or os.path.join(_DIR, 'fasad_celikom_pravila.json'), encoding='utf-8') as f:
        return json.load(f)


# ---------------------------------------------------------------- (1) покрытие своей поверхности детали
def pokrytie_detali(svoya, zapisano, pr):
    """svoya — bool-маска атласа: целевая поверхность детали (её свои текселя без заглушек другого цвета и без защиты); zapisano — bool-маска: куда запись реально легла.
    → dict(ok True|False|None, prichina, svoya, pokrytie, kuski [{tekselov, bbox (y0, x0, y1, x1)}], ostrova [{tekselov, pokrytie, bbox}]). ok None — своей поверхности нет, нечего проверять."""
    p = pr['pokrytie']
    svoya = np.asarray(svoya, bool)
    zap = svoya & np.asarray(zapisano, bool)
    n = int(svoya.sum())
    if n == 0:
        return dict(ok=None, prichina='своей поверхности нет — нечего проверять', svoya=0, pokrytie=None, kuski=[], ostrova=[])
    pok = float(zap.sum()) / n
    kuski, ostrova = [], []
    lab, _k = ndi.label(svoya & ~zap, structure=STRUKT8)
    for j, sl in enumerate(ndi.find_objects(lab), start=1):
        a = int((lab[sl] == j).sum())
        if a >= p['kusok_min_tekselej']:
            kuski.append(dict(tekselov=a, bbox=(sl[0].start, sl[1].start, sl[0].stop, sl[1].stop)))
    lab_o, _ko = ndi.label(svoya, structure=STRUKT8)
    for j, sl in enumerate(ndi.find_objects(lab_o), start=1):
        m = lab_o[sl] == j
        a = int(m.sum())
        if a < p['ostrov_min_tekselej']:
            continue
        po = float((zap[sl] & m).sum()) / a
        if po < p['ostrov_pokrytie_min']:
            ostrova.append(dict(tekselov=a, pokrytie=round(po, 4), bbox=(sl[0].start, sl[1].start, sl[0].stop, sl[1].stop)))
    prich = []
    if kuski:
        kuski.sort(key=lambda x: -x['tekselov'])
        prich.append('кусок из «Было» на фасаде: %d текселей (самый большой; кусков ≥ %d текселей: %d)' % (kuski[0]['tekselov'], p['kusok_min_tekselej'], len(kuski)))
    if pok < p['pokrytie_min']:
        prich.append('записано %.1f %% своей поверхности (нужно ≥ %.1f %%)' % (100 * pok, 100 * p['pokrytie_min']))
    if ostrova:
        o = min(ostrova, key=lambda x: x['pokrytie'])
        prich.append('остров %d текселей записан на %.0f %% (нужно ≥ %.0f %%; островов не покрыто: %d)' % (o['tekselov'], 100 * o['pokrytie'], 100 * p['ostrov_pokrytie_min'], len(ostrova)))
    return dict(ok=not prich, prichina='; '.join(prich), svoya=n, pokrytie=round(pok, 4), kuski=kuski, ostrova=ostrova)


# ---------------------------------------------------------------- (2а) нетронутые соседи
def sosedi_detalej(maski, a_posle, a_kontrol, lab_fn, de00, pr):
    """maski — {имя: bool-маска атласа} нетронутых деталей; a_posle — атлас после записи и AVIF, a_kontrol — исходный атлас через тот же AVIF; lab_fn(uint8 (N,3)) → Lab (N,3).
    → {имя: dict(ok True|False|None, tekselov, dolya, de_p99)}; ok None — деталь меньше min_tekselej."""
    p = pr['sosedi']
    out = {}
    for imya, m in maski.items():
        m = np.asarray(m, bool)
        n = int(m.sum())
        if n < p['min_tekselej']:
            out[imya] = dict(ok=None, tekselov=n, dolya=None, de_p99=None)
            continue
        d = np.asarray(de00(lab_fn(np.asarray(a_posle)[m]), lab_fn(np.asarray(a_kontrol)[m])), float)
        dolya = float((d > p['shum_de']).mean())
        out[imya] = dict(ok=bool(dolya <= p['dolya_max']), tekselov=n, dolya=round(dolya, 5), de_p99=round(float(np.percentile(d, 99)), 2))
    return out


# ---------------------------------------------------------------- (2б) волокно детали
def _bbox(maska, pole):
    ys, xs = np.nonzero(maska)
    y0, y1 = max(int(ys.min()) - pole, 0), min(int(ys.max()) + 1 + pole, maska.shape[0])
    x0, x1 = max(int(xs.min()) - pole, 0), min(int(xs.max()) + 1 + pole, maska.shape[1])
    return slice(y0, y1), slice(x0, x1)


def _vysokie(L, maska, sigma):
    """высокие частоты светлоты: L минус гауссово сглаживание, нормированное внутри маски (соседи вне маски в среднее не входят)"""
    import cv2
    m = maska.astype(np.float32)
    num = cv2.GaussianBlur(L * m, (0, 0), sigma)
    den = cv2.GaussianBlur(m, (0, 0), sigma)
    return L - num / np.maximum(den, 1e-6)


def _os_volokna(L, maska):
    """ось волокна по структурному тензору градиента L в маске → (угол градусов 0…180, когерентность 0…1)"""
    import cv2
    Ls = cv2.GaussianBlur(L, (0, 0), 1.0)
    gx = cv2.Sobel(Ls, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(Ls, cv2.CV_32F, 0, 1, ksize=3)
    jxx, jyy, jxy = float((gx[maska] ** 2).sum()), float((gy[maska] ** 2).sum()), float((gx[maska] * gy[maska]).sum())
    s = jxx + jyy
    if s <= 0:
        return 0.0, 0.0
    return float(np.degrees(0.5 * np.arctan2(2 * jxy, jxx - jyy)) % 180.0), float(np.hypot(jxx - jyy, 2 * jxy) / s)


def volokno(L_do, L_posle, maska, pr):
    """рисунок волокна детали «тон с фактурой» против «Было». L_do, L_posle — светлота L* атласа (float, одного размера); maska — bool-маска текселей детали.
    → dict(ok True|False|None, prichina, sigma_do, sigma_posle, otnoshenie, korrelyaciya, ugol). ok None — мало текселей; ok True без измерений — у «Было» рисунка нет (σ < sigma_do_min), нечего сохранять."""
    import cv2
    v = pr['volokno']
    maska = np.asarray(maska, bool)
    if int(maska.sum()) == 0:
        return dict(ok=None, prichina='маски нет', sigma_do=None, sigma_posle=None, otnoshenie=None, korrelyaciya=None, ugol=None)
    sl = _bbox(maska, v['kraj_px'] + 8)
    m = maska[sl]
    l0 = np.asarray(L_do, np.float32)[sl]
    l1 = np.asarray(L_posle, np.float32)[sl]
    vnutri = ndi.binary_erosion(m, structure=np.ones((3, 3), bool), iterations=v['kraj_px'])
    if int(vnutri.sum()) < v['min_tekselej']:
        return dict(ok=None, prichina='текселей детали без кромки %d < %d — волокно не мерили' % (int(vnutri.sum()), v['min_tekselej']), sigma_do=None, sigma_posle=None, otnoshenie=None, korrelyaciya=None, ugol=None)
    h0 = _vysokie(l0, m, v['sigma_px'])[vnutri]
    h1 = _vysokie(l1, m, v['sigma_px'])[vnutri]
    s0, s1 = float(h0.std()), float(h1.std())
    if s0 < v['sigma_do_min']:
        return dict(ok=True, prichina='в «Было» рисунка нет (σ %.2f < %.2f) — нечего сохранять' % (s0, v['sigma_do_min']), sigma_do=round(s0, 3), sigma_posle=round(s1, 3), otnoshenie=None, korrelyaciya=None, ugol=None)
    otn = s1 / s0
    kor = float(np.corrcoef(h0, h1)[0, 1]) if s1 > 1e-6 else 0.0
    a0, c0 = _os_volokna(l0, vnutri)
    a1, _c1 = _os_volokna(l1, vnutri)
    ugol = abs((a1 - a0 + 90.0) % 180.0 - 90.0) if c0 >= v['koherentnost_min'] else None
    prich = []
    if otn < v['sigma_otnoshenie_min']:
        prich.append('σ волокна после / до = %.2f < %.2f' % (otn, v['sigma_otnoshenie_min']))
    if kor < v['korrelyaciya_min']:
        prich.append('рисунок волокна изменился: корреляция до/после %.2f < %.2f' % (kor, v['korrelyaciya_min']))
    if ugol is not None and ugol > v['ugol_max_grad']:
        prich.append('ось волокна повернулась на %.0f° > %.0f°' % (ugol, v['ugol_max_grad']))
    return dict(ok=not prich, prichina='; '.join(prich), sigma_do=round(s0, 3), sigma_posle=round(s1, 3), otnoshenie=round(otn, 3), korrelyaciya=round(kor, 3), ugol=None if ugol is None else round(ugol, 1))


# ---------------------------------------------------------------- (3) второй рубеж по кадрам
def _lab_kadra(a):
    import cv2
    return cv2.cvtColor(np.asarray(a)[..., :3].astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)


def pyatno_kadra(do, posle, detali, roli, de00, pr):
    """Один вид. do, posle — RGB uint8 (h, w, 3) одного размера; detali — метки деталей (h, w) целые (0 — нет детали); roli — {метка: роль паспорта}.
    → dict(itog 'ok'|'FAIL'|'UNKNOWN', pyatna [{metka, rol, ploshchad, de_posle, de_do, bbox}], izmereno (сколько деталей измерено), primechanie)."""
    p = pr['pyatno_kadra']
    do, posle, detali = np.asarray(do)[..., :3], np.asarray(posle)[..., :3], np.asarray(detali)
    if do.shape != posle.shape or detali.shape != posle.shape[:2]:
        return dict(itog='UNKNOWN', pyatna=[], izmereno=0, primechanie='размеры кадров или маски деталей разные')
    lab0, lab1 = _lab_kadra(do), _lab_kadra(posle)
    izm, pyatna = 0, []
    metki = [int(k) for k in np.unique(detali) if k > 0 and roli.get(int(k)) in p['roli']]
    for k in metki:
        reg = detali == k
        if int(reg.sum()) < p['detal_min_px']:
            continue
        reg = ndi.binary_erosion(reg, structure=np.ones((3, 3), bool), iterations=p['kraj_px'])
        if int(reg.sum()) < p['detal_min_px'] // 2:
            continue
        dch = np.zeros(reg.shape, float)
        dch[reg] = np.asarray(de00(lab0[reg], lab1[reg]), float)
        if p['sglazhivanie_px'] > 1:
            dch = ndi.median_filter(dch, size=p['sglazhivanie_px'])      # пиксельный шум кодека и текстуры «Было» — не область
            dch[~reg] = 0.0
        tip = float(np.percentile(dch[reg], p['tipichnoe_percentil']))   # типичное изменение детали правкой (верхний перцентиль: заплатка не должна тянуть его вниз)
        if tip < p['izmen_de']:
            continue        # деталь правкой почти не изменена (цель близка к «Было») — оставленного куска от выровненной части не отличить
        izm += 1
        tron = reg & (dch >= p['tronuto_otnoshenie'] * tip)
        cel = np.median(lab1[tron], axis=0)
        dc = np.zeros(reg.shape, float)
        dc[reg] = np.asarray(de00(lab1[reg], np.broadcast_to(cel, lab1[reg].shape)), float)
        if p['sglazhivanie_px'] > 1:
            dc = ndi.median_filter(dc, size=p['sglazhivanie_px'])
        cand = reg & (dch <= p['ne_izmen_otnoshenie'] * tip) & (dc >= p['kontrast_de'])
        if p['otkrytie_px'] > 0:
            cand = ndi.binary_opening(cand, structure=np.ones((3, 3), bool), iterations=p['otkrytie_px'])
        lab, _n = ndi.label(cand, structure=STRUKT8)
        for j, sl in enumerate(ndi.find_objects(lab), start=1):
            m = lab[sl] == j
            a = int(m.sum())
            if a >= p['ploshchad_min_px']:
                pyatna.append(dict(metka=k, rol=roli.get(k), ploshchad=a, de_posle=round(float(np.median(dc[sl][m])), 2),
                                   de_do=round(float(np.median(dch[sl][m])), 2), bbox=(sl[1].start, sl[0].start, sl[1].stop, sl[0].stop)))
    if izm == 0:
        return dict(itog='UNKNOWN', pyatna=[], izmereno=0, primechanie='деталей роли %s ≥ %d px, тронутых правкой, на виде нет — нечего проверять' % ('/'.join(p['roli']), p['detal_min_px']))
    if pyatna:
        w = max(pyatna, key=lambda q: q['ploshchad'])
        return dict(itog='FAIL', pyatna=pyatna, izmereno=izm, primechanie='пятен %d; самое большое %d px, ΔE00 от нового тона детали %.2f, при правке изменилась на %.2f (типичное изменение детали выше)' % (len(pyatna), w['ploshchad'], w['de_posle'], w['de_do']))
    return dict(itog='ok', pyatna=[], izmereno=izm, primechanie='деталей измерено %d, нетронутых кусков ≥ %d px посреди выровненной детали нет' % (izm, p['ploshchad_min_px']))


def itog_vidov(po_vidam, pr):
    """→ ('FAIL'|'ok'|'UNKNOWN', [виды с пятном]). FAIL — пятно на ≥ vidov_min видах; ok — хоть один вид измерен и пятен нет; иначе UNKNOWN (ничего не измерено)."""
    plohie = [v for v, r in po_vidam.items() if r.get('itog') == 'FAIL']
    if len(plohie) >= pr['pyatno_kadra']['vidov_min']:
        return 'FAIL', plohie
    if any(r.get('itog') == 'ok' for r in po_vidam.values()):
        return 'ok', []
    return 'UNKNOWN', []
