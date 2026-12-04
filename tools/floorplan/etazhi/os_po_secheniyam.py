"""Где ось стены внутри нарисованной стены: смещение в долях ширины по сечениям (T-20261204-42; совет 211 § 2 шаг 4; план `try-mesto-plana-01`).

ЗАЧЕМ. Доля оси на чернилах врёт на пустотелых стенах (стена посередине двух линий получает почти ноль, T-40) и не отличает ось на краю полосы от оси на месте.
Здесь поперёк каждой стены берутся несколько сечений, на них ищется нарисованная полоса (заливка, две линии, штриховка) или одна линия, и считается t — положение
оси в долях ширины полосы: 0 — наружная грань, 0,5 — середина, 1 — внутренняя (определение «край» — вместе с T-20261204-36).

Чистая функция: план, лист и привязку не меняет, на диск не пишет (кроме CLI). Никто из сборки тура её не зовёт — включение отдельным шагом.
Пороги записаны ДО счёта (T-20261204-42/itog.md); по живым листам не подбирались.

Стена, которую сечениями не измерить (или «мимо»), но у обоих концов стоят косяки на её оси, — «проём с косяками» (считается как «на линии»).
Косяк — опора, идущая ВДОЛЬ оси; сечения, покрывающие меньше половины стены, — «не измерить» (две правки T-20261204-52, совет 216 § 2; записаны до прогона).

    izmerit(plan, g, fit) → {'steny': [{id, naruzhnaya, dlina_cm, vid, klass, t, shirina_cm, smeshchenie_cm, secheniy, stupen, v_schet, prichina}], итоги}
    python os_po_secheniyam.py --plan plan.json --sheet list.png --fit fit.json --out otvet.json"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import mesto_plana as MP  # noqa: E402
import podtyazhka as PT  # noqa: E402
import tolshchina as TL  # noqa: E402

OKNO_CM = 15.0              # длина сечения вдоль стены
SECHENIJ_MAX = 9
SECHENIJ_MIN = 3
KONEC_M, PROEM_M, STYK_M, STYK_RYADOM_M = 0.2, 0.05, 0.25, 0.3
KONTRAST_MIN = 25.0         # как tolshchina.json#min_contrast
PIK_DOLYA = 0.5             # тёмное — не слабее половины самого тёмного в окне
ZALIVKA_MIN_CM, ZALIVKA_MIN_PX = 6.0, 4.0
SHIRINA_OT_T, SHIRINA_DO_T = 0.5, 2.5       # ширина полосы к толщине стены из плана
SHTRIH_DOLYA = 0.15         # между гранями не бумага
T_KRAJ_DO, T_SEREDINA_DO, T_VNE = 0.25, 0.75, 1.25      # опорные точки 0 / 0,5 / 1 и середины между ними
SEREDINA_PX = 1.5           # точность пикселя
NA_LINII, KRAJ_NAR, KRAJ_VNUTR, KRAJ, MIMO, NE_IZMERIT = 'на линии', 'на наружном краю', 'на внутреннем краю', 'на краю', 'мимо', 'не измерить'
PROEM = 'проём с косяками'          # сечениями не измерить / мимо, но оба конца стоят на косяках — считается как «на линии»
STUPEN2 = {'end_skip_m': 0.08, 'junction_skip_m': 0.08}     # вторая ступень сечений, если с обычными вырезами окон меньше трёх
OKNO2_CM = 8.0
PROEM_MAX_CM = 350.0                # правило косяков — только для стен масштаба проёма
KOSYAK_NARUZHU_CM, KOSYAK_VNUTR_CM = 20.0, 60.0
KOSYAK_CM, KOSYAK_PX = 3.0, 4          # опора вдоль оси: не короче 3 см и 4 столбцов подряд (короче направление не измерить)
KOSYAK_NAKLON = math.tan(math.radians(10.0))   # середина полосы опоры — не круче 10° к оси
POKRYTIE_MIN = 0.5                  # от начала первого сечения до конца последнего — не меньше половины длины стены
STENY_D_VKL = os.environ.get('MESTO_STENY_D') == '1'    # ВЫКЛЮЧАТЕЛЬ режима Д (совет 219 § 2: новая мерка только добавляет стены); по умолчанию ВЫКЛ


def _kuski(P: np.ndarray, uroven: float) -> list:
    """тёмные куски профиля выше уровня: [(lo, hi)] с долями пикселя (в строках профиля); кусок, упёртый в край полоски, не берётся (ширина неизвестна)."""
    col = -P                                                            # _cross_lo/_cross_hi идут по яркости: тёмное — ниже уровня
    out = []
    for a, b in TL._runs(P >= uroven):
        lo, hi = TL._cross_lo(col, a, -uroven), TL._cross_hi(col, b, -uroven)
        if lo is not None and hi is not None and hi > lo:
            out.append((lo, hi))
    return out


def _sechenie(P: np.ndarray, half: int, s: float, lim_cm: float, t_cm: float) -> dict:
    """профиль поперёк стены → {'polosy': [(lo, hi, вид)], 'linii': [середина], 'pusto'}; координаты — px от оси."""
    lim = int(math.ceil(lim_cm * s))
    pik = float(P[max(0, half - lim):half + lim + 1].max())
    if pik < KONTRAST_MIN:
        return {'polosy': [], 'linii': [], 'pusto': True}
    uroven = max(KONTRAST_MIN, PIK_DOLYA * pik)
    K = [(lo, hi) for lo, hi in _kuski(P, uroven) if hi >= half - lim and lo <= half + lim]
    wmin = max(ZALIVKA_MIN_PX, SHIRINA_OT_T * t_cm * s)
    zmin = max(ZALIVKA_MIN_CM * s, wmin)                                # уже самой узкой стены кусок — это линия (грань), а не выброшенная «заливка»
    wmax = max(SHIRINA_DO_T * t_cm * s, zmin + 1.0)                     # ширину держит толщина плана; lim_cm — только как далеко искать от оси
    polosy, linii = [], []
    for i, (lo, hi) in enumerate(K):
        if hi - lo >= zmin:
            if hi - lo <= wmax:
                polosy.append((lo - half, hi - half, 'zalivka'))
            continue
        linii.append((lo + hi) / 2.0 - half)
        for lo2, hi2 in K[i + 1:]:
            if hi2 - lo2 >= zmin:                                       # между гранями сплошной кусок — это не пара линий
                break
            w = hi2 - lo
            if w > wmax:
                break
            if w < wmin or lo2 - hi < 1.0:
                continue
            vnutri = P[int(math.ceil(hi)) + 1:int(math.floor(lo2))]
            shtrih = vnutri.size > 0 and float(vnutri.mean()) > SHTRIH_DOLYA * pik
            polosy.append((lo - half, hi2 - half, 'shtrihovka' if shtrih else 'dve_linii'))
    return {'polosy': polosy, 'linii': linii, 'pusto': False}


def _t(lo: float, hi: float, naruzhu_plus: bool) -> float:
    """положение оси (0 px) в долях ширины: 0 — наружная грань."""
    return float((hi if naruzhu_plus else -lo) / (hi - lo))


def _u_osi(p, naruzhu_plus) -> bool:
    return -T_KRAJ_DO <= _t(p[0], p[1], naruzhu_plus) <= T_VNE


def _sovpala(p, q) -> bool:
    tol = max(2.0, 0.15 * (q[1] - q[0]))
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def _glavnaya(S: list, naruzhu_plus: bool, t_px: float):
    """полоса у оси, видная в наибольшем числе сечений → (полоса, {номер сечения: её грани там}) или (None, {})."""
    luchshaya = None
    for q in (p for s_ in S for p in s_['polosy'] if _u_osi(p, naruzhu_plus)):
        est = {}
        for j, s_ in enumerate(S):
            m = [p for p in s_['polosy'] if _sovpala(p, q)]
            if m:
                est[j] = min(m, key=lambda p: abs(p[0] - q[0]) + abs(p[1] - q[1]))
        kluch = (len(est), q[2] == 'zalivka', -abs(math.log((q[1] - q[0]) / max(t_px, 1e-6))), -abs(q[0] + q[1]))
        if luchshaya is None or kluch > luchshaya[0]:
            luchshaya = (kluch, q, est)
    return (None, {}) if luchshaya is None else (luchshaya[1], luchshaya[2])


def klass_po_secheniyam(S: list, s: float, t_cm: float, naruzhu_plus: bool, naruzhnaya: bool) -> dict:
    """сечения стены → класс, вид рисунка, t, ширина, смещение (см, + к внутренней грани от середины полосы), сколько сечений в счёте."""
    PAIR = PT._vf().PAIR_MIN_SHARE
    net = {'vid': None, 'klass': NE_IZMERIT, 't': None, 'shirina_cm': None, 'smeshchenie_cm': None, 'v_schet': 0, 'prichina': None}
    n = len(S)
    if n < SECHENIJ_MIN:
        return dict(net, prichina='сечений меньше %d' % SECHENIJ_MIN)
    tol_linii = PT._vf().TOL_MIN + 1.0
    q, est = _glavnaya(S, naruzhu_plus, t_cm * s)
    if q is not None and len(est) >= max(SECHENIJ_MIN, PAIR * n):
        ts, ws, seredina, nar, vnutr, pusto = [], [], 0, 0, 0, 0
        for j, s_ in enumerate(S):
            if j not in est:
                if not any(_u_osi(p, naruzhu_plus) for p in s_['polosy']) and not any(abs(c) <= tol_linii for c in s_['linii']):
                    pusto += 1
                continue                                                # иной рисунок (окно, мебель) — не в счёт
            lo, hi = est[j][0], est[j][1]
            t, w = _t(lo, hi, naruzhu_plus), hi - lo
            ts.append(t)
            ws.append(w)
            if T_KRAJ_DO <= t <= T_SEREDINA_DO or abs(t - 0.5) * w <= SEREDINA_PX:
                seredina += 1
            elif -T_KRAJ_DO <= t < T_KRAJ_DO:
                nar += 1
            elif T_SEREDINA_DO < t <= T_VNE:
                vnutr += 1
        v = len(ts) + pusto
        t_med, w_med = float(np.median(ts)), float(np.median(ws))
        vidy = [p[2] for p in est.values()]
        res = dict(net, vid=max(sorted(set(vidy)), key=vidy.count), t=round(t_med, 3), shirina_cm=round(w_med / s, 1),
                   smeshchenie_cm=round((t_med - 0.5) * w_med / s, 1), v_schet=v)
        if seredina >= PAIR * v:
            return dict(res, klass=NA_LINII)
        if nar >= PAIR * v:
            return dict(res, klass=KRAJ_NAR if naruzhnaya else KRAJ)
        if vnutr >= PAIR * v:
            return dict(res, klass=KRAJ_VNUTR if naruzhnaya else KRAJ)
        return dict(res, klass=MIMO, prichina='ни середина, ни край не устойчивы')
    # полосы из двух граней, идущей вдоль стены, у оси нет
    na_osi = [min((c for c in s_['linii']), key=abs, default=None) for s_ in S]
    est_linii = [c for c in na_osi if c is not None and abs(c) <= tol_linii]
    if len(est_linii) >= max(SECHENIJ_MIN, PAIR * n):
        return dict(net, vid='odna_liniya', klass=NA_LINII, smeshchenie_cm=round(float(np.median(est_linii)) / s, 1), v_schet=n)
    pusto = sum(1 for s_ in S if not any(_u_osi(p, naruzhu_plus) for p in s_['polosy']) and not any(abs(c) <= tol_linii for c in s_['linii']))
    if pusto >= PAIR * n:
        return dict(net, klass=MIMO, v_schet=n, prichina='у оси пусто')
    return dict(net, v_schet=n, prichina='рисунок по сечениям разный')


def _opora(P: np.ndarray, half: int, s: float, lim_cm: float, t_cm: float) -> list:
    """столбец поперёк → куски этой стены на оси: [(lo, hi)] полос с серединой на оси. Поперечная стена упирается в край полоски и полосы не даёт."""
    out = []
    for lo, hi, _vid in _sechenie(P, half, s, lim_cm, t_cm)['polosy']:
        t = _t(lo, hi, True)
        if T_KRAJ_DO <= t <= T_SEREDINA_DO or abs(t - 0.5) * (hi - lo) <= SEREDINA_PX:
            out.append((float(lo), float(hi)))
    return out


def _vdol_osi(stolbcy: list, nuzhno: int) -> bool:
    """stolbcy — полосы каждого столбца подряд. Есть ли полоса, прослеживаемая по соседним столбцам (грани не прыгают больше SEREDINA_PX) не меньше nuzhno подряд
    и идущая вдоль оси: прямая через её середину не круче KOSYAK_NAKLON. Косая и кривая стена, пересекающая ось, середину уводит."""
    def vdol(c):
        return len(c) >= nuzhno and abs(float(np.polyfit(np.arange(len(c)), [(lo + hi) / 2.0 for lo, hi in c], 1)[0])) <= KOSYAK_NAKLON

    cepi: list = []
    for polosy in stolbcy:
        dalshe, vzyaty = [], set()
        for c in cepi:
            ryadom = [(abs(lo - c[-1][0]) + abs(hi - c[-1][1]), i) for i, (lo, hi) in enumerate(polosy)
                      if i not in vzyaty and abs(lo - c[-1][0]) <= SEREDINA_PX and abs(hi - c[-1][1]) <= SEREDINA_PX]
            if ryadom:
                i = min(ryadom)[1]
                vzyaty.add(i)
                dalshe.append(c + [polosy[i]])
            elif vdol(c):
                return True
        cepi = dalshe + [[p] for i, p in enumerate(polosy) if i not in vzyaty]
    return any(vdol(c) for c in cepi)


def _kosyaki(g: np.ndarray, topx, A: np.ndarray, B: np.ndarray, s: float, half: int, paper: float, lim_cm: float, t_cm: float) -> list:
    """[есть ли косяк у конца A, у конца B]: кусок стены, идущий вдоль оси, — от 20 см наружу до 60 см внутрь."""
    L = float(np.hypot(*(B - A)))
    u = (B - A) / L
    pa, pb = topx([A - u * KOSYAK_NARUZHU_CM, B + u * KOSYAK_NARUZHU_CM])
    r = TL.poloska(g, pa, pb, half)
    if r is None:
        return [False, False]
    S, inside = r
    D = np.clip(paper - S, 0, None)
    nuzhno = max(KOSYAK_PX, int(round(KOSYAK_CM * s)))
    glub = min(KOSYAK_VNUTR_CM, L / 2.0)
    out = []
    for lo_cm, hi_cm in ((-KOSYAK_NARUZHU_CM, glub), (L - glub, L + KOSYAK_NARUZHU_CM)):
        a = max(0, int((lo_cm + KOSYAK_NARUZHU_CM) * s))
        b = min(D.shape[1], int(math.ceil((hi_cm + KOSYAK_NARUZHU_CM) * s)))
        out.append(_vdol_osi([_opora(D[:, c], half, s, lim_cm, t_cm) if inside[c] else [] for c in range(a, b)], nuzhno))
    return out


def _okna(svobodno: np.ndarray, dlina_px: int) -> list:
    """до SECHENIJ_MAX непересекающихся окон [a, b) длиной dlina_px по свободным столбцам, равномерно."""
    vse = []
    for a, b in TL._runs(svobodno):
        n = (b - a + 1) // dlina_px
        if n:
            zapas = (b - a + 1 - n * dlina_px) // 2
            vse += [(a + zapas + i * dlina_px, a + zapas + (i + 1) * dlina_px) for i in range(n)]
    if len(vse) > SECHENIJ_MAX:
        vse = [vse[int(i)] for i in np.linspace(0, len(vse) - 1, SECHENIJ_MAX).round()]
    return vse


def _naruzhu(plan: dict, walls_cm: list) -> list:
    """для каждой стены: направление наружу (единичный вектор плана) или None — стена не на наружном контуре (меньше половины точек)."""
    P, N = MP.naruzhnyj_kontur(plan)
    out = []
    for A, B in walls_cm:
        L = float(np.hypot(*(B - A)))
        if L <= 0 or not len(P):
            out.append(None)
            continue
        u = (B - A) / L
        d = P - A
        vdol, poperek = d @ u, d @ np.array([-u[1], u[0]])
        moi = (np.abs(poperek) <= 1.0) & (vdol >= -1.0) & (vdol <= L + 1.0) & (np.abs(N @ u) < 0.5)
        if moi.sum() < 0.5 * max(2, int(L / MP.SHAG_CM) + 1):
            out.append(None)
            continue
        v = N[moi].mean(0)
        out.append(v / np.hypot(*v) if np.hypot(*v) > 0.5 else None)
    return out


def izmerit(plan: dict, g: np.ndarray, fit: dict) -> dict:
    """план plan.v1 на сером листе `g` по привязке `fit` → по стенам и итоги. Нет масштаба — ValueError."""
    if 'scale_px_per_unit_cm' not in fit:
        raise ValueError('у привязки нет масштаба')
    vf = PT._vf()
    topx, s = TL.to_px_fn(fit)
    k = MP.M_NA_CM.get(plan.get('units', 'cm'), 1.0)
    chernila = int(vf.ink_mask(g).sum()) >= vf.EMPTY_INK_PX
    cfg = {'end_skip_m': KONEC_M, 'opening_pad_m': PROEM_M, 'junction_skip_m': STYK_M, 'junction_near_m': STYK_RYADOM_M}
    steny = []
    for lv in plan.get('levels', []):
        walls = lv.get('walls') or []
        ids = {w.get('id'): i for i, w in enumerate(walls)}
        wcm = [(np.array(w['from'], float) * k, np.array(w['to'], float) * k) for w in walls]
        opens = {}
        for o in lv.get('openings') or []:
            i = ids.get(o.get('wall'))
            if i is not None and o.get('offset') is not None and o.get('width') is not None:
                opens.setdefault(i, []).append((float(o['offset']) * k, float(o['width']) * k))
        naruzhu = _naruzhu({'units': 'cm', 'levels': [{'walls': [dict(w, **{'from': list(a), 'to': list(b), 'thickness': MP._tolshchina(w, k)}) for w, (a, b) in zip(walls, wcm)]}]}, wcm)
        for i, w in enumerate(walls):
            A, B = wcm[i]
            L = float(np.hypot(*(B - A)))
            nar = naruzhu[i]
            naruzhnaya = nar is not None
            t_cm = MP._tolshchina(w, k)
            lim_cm = vf.PAIR_EXT_CM if (w.get('kind') == 'exterior' or naruzhnaya) else vf.PAIR_INT_CM
            row = {'id': w.get('id'), 'naruzhnaya': naruzhnaya, 'dlina_cm': round(L, 1), 'secheniy': 0}
            pa, pb = topx([A, B])
            half = int(math.ceil(lim_cm * s)) + 3
            r = TL.poloska(g, pa, pb, half) if chernila else None
            paper, stupen, sech = None, 1, []
            if r is not None:
                S, inside = r
                paper = float(np.percentile(S, 95))
                D = np.clip(paper - S, 0, None)

                def okna_po(vyrezy, okno_cm):
                    svobodno = inside.copy()
                    for lo, hi in TL._bad_ranges(i, wcm, opens, vyrezy):
                        svobodno[max(0, int(math.floor(lo * 100 * s))):max(0, int(math.ceil(hi * 100 * s)))] = False
                    return _okna(svobodno, max(3, int(round(okno_cm * s))))
                okna = okna_po(cfg, OKNO_CM)
                if len(okna) < SECHENIJ_MIN:
                    o2 = okna_po(dict(cfg, **STUPEN2), OKNO2_CM)
                    if len(o2) >= SECHENIJ_MIN:
                        okna, stupen = o2, 2
                sech = [_sechenie(D[:, a:b].mean(1), half, s, lim_cm, t_cm) for a, b in okna]
                malo = bool(okna) and okna[-1][1] - okna[0][0] < POKRYTIE_MIN * D.shape[1]
            naruzhu_plus = False                                        # у внутренней стены сторона условна
            if r is None:
                res = dict(vid=None, klass=NE_IZMERIT, t=None, shirina_cm=None, smeshchenie_cm=None, v_schet=0,
                           prichina='стена коротка' if chernila else 'на листе нет чернил')
            else:
                if naruzhnaya:
                    upx = pb - pa
                    v = np.array([-upx[1], upx[0]])                     # +строка полоски
                    q = topx([(A + B) / 2.0, (A + B) / 2.0 + nar * 10.0])
                    naruzhu_plus = bool((q[1] - q[0]) @ v > 0)
                res = klass_po_secheniyam(sech, s, t_cm, naruzhu_plus, naruzhnaya)
                if malo:                                                # сечения сгрудились — по ним о стене не судим
                    res = dict(vid=None, klass=NE_IZMERIT, t=None, shirina_cm=None, smeshchenie_cm=None, v_schet=res['v_schet'],
                               prichina='сечения покрывают меньше половины стены')
            if chernila and res['klass'] in (NE_IZMERIT, MIMO) and 0 < L <= PROEM_MAX_CM:
                if paper is None:                                       # стена короче восьми px — бумага по всему листу
                    paper = float(np.percentile(g, 95))
                if all(_kosyaki(g, topx, A, B, s, half, paper, lim_cm, t_cm)):
                    res = dict(res, klass=PROEM, prichina=None)
                else:
                    res = dict(res, prichina='%s; нет визуальной поддержки' % res['prichina'])
            steny.append(dict(row, secheniy=len(sech), stupen=stupen, **res))
    vsego = sum(r['dlina_cm'] for r in steny) or 1.0
    kraevye = (KRAJ, KRAJ_NAR, KRAJ_VNUTR)
    return {'steny': steny, 'sten': len(steny),
            'sten_na_linii': sum(r['klass'] in (NA_LINII, PROEM) for r in steny),
            'sten_proem': sum(r['klass'] == PROEM for r in steny),
            'sten_na_krayu': sum(r['klass'] in kraevye for r in steny),
            'sten_ne_izmerit': sum(r['klass'] == NE_IZMERIT for r in steny),
            'na_linii': round(sum(r['dlina_cm'] for r in steny if r['klass'] in (NA_LINII, PROEM)) / vsego, 3),
            'na_linii_s_kraem': round(sum(r['dlina_cm'] for r in steny if r['klass'] in (NA_LINII, PROEM) + kraevye) / vsego, 3)}


def steny_na_linii(nyneshnie: dict, novye: list, vkl: bool | None = None) -> dict:
    """Какие стены засчитать «на линии» в счёте «≥ 80 % стен» (T-20261204-52, режим Д, совет 219 § 2). nyneshnie — {id стены: класс нынешней мерки}, novye — `izmerit(…)['steny']`.
    ВЫКЛ: только нынешняя «на линии». ВКЛ: ещё и стены, которые новая назвала «на линии» или «проём с косяками». Новая «край», «мимо», «не измерить» стену не снимает и не добавляет;
    стены, которых нет у нынешней, не считаются (знаменатель — её стены). Статус места («легло») это не трогает.
    → {'na_linii': [id], 'dobavleny': [id], 'vsego': n}"""
    vkl = STENY_D_VKL if vkl is None else vkl
    byli = [i for i, k in nyneshnie.items() if k == NA_LINII]
    dobavleny = []
    if vkl:
        po_novoj = {r['id'] for r in novye if r['klass'] in (NA_LINII, PROEM)}
        dobavleny = [i for i, k in nyneshnie.items() if k != NA_LINII and i in po_novoj]
    return {'na_linii': byli + dobavleny, 'dobavleny': dobavleny, 'vsego': len(nyneshnie)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    for a in ('--plan', '--sheet', '--fit', '--out'):
        ap.add_argument(a, required=True)
    a = ap.parse_args(argv)
    J = lambda p: json.loads(Path(p).read_text(encoding='utf-8'))  # noqa: E731
    res = izmerit(J(a.plan), PT._vf().load_gray(a.sheet), J(a.fit))
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({x: v for x, v in res.items() if x != 'steny'}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
