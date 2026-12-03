"""Грубый поиск положения всей квартиры на листе — НАПРАВЛЕННЫЙ CHAMFER (план try-podtyazhka-sten-01 § 21; совет владельца 2018; T-20261202-14b).

Лист → карта краёв по направлениям (ch_bins корзин, два уровня пирамиды) → карты расстояний до краёв своего направления (усечённые на ch_tau_dolya). Шаблон — ОБЕ границы
каждой стены вектора (на толщина/2 от оси), точки с направлением стены. Перебор поворота (+зеркало) × масштаба (масштаб листа неизвестен — геометрическая сетка по размеру фигуры)
× переноса (matchTemplate по картам расстояний = среднее усечённое расстояние: ненайденное штрафуется ограниченно). Уточнение лучших кандидатов на втором уровне.
Поддержка: число четвертей фигуры, где найдено ≥ ch_podderzhka_tochek точек. Возвращает пространственно РАЗНЫЕ положения. fit не используется.
"""
from __future__ import annotations

import math
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from figura_graf import UNIT_M, load_rules

_G = {}


def _cv2():
    import cv2
    return cv2


def karty(g, storona: int, R) -> dict:
    """лист → {'DT': [ch_bins карт усечённых расстояний], 'k': масштаб к исходному px, 'shape', 'tau'}: края по направлениям (локально нормированный контраст, Canny)."""
    cv2 = _cv2()
    h, w = g.shape[:2]
    k = storona / max(h, w)
    a = cv2.resize(g, (max(8, int(round(w * k))), max(8, int(round(h * k)))), interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA).astype(np.float32)   # мелкий лист: bicubic вверх
    sg = max(6.0, storona / 40.0)
    mu = cv2.GaussianBlur(a, (0, 0), sg)
    sd = np.sqrt(np.maximum(cv2.GaussianBlur((a - mu) ** 2, (0, 0), sg), 25.0))
    n = np.clip(128 + 55 * (a - mu) / sd, 0, 255).astype(np.uint8)
    n = cv2.GaussianBlur(n, (0, 0), 1.0)
    e = cv2.Canny(n, 55, 140, L2gradient=True)
    gx = cv2.Sobel(n.astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(n.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)
    ang = (np.arctan2(gy, gx) + math.pi / 2) % math.pi               # направление края
    nb = int(R['ch_bins'])
    dop = math.radians(R['ch_ugol_dop'])
    tau = R['ch_tau_dolya'] * storona
    DT = []
    for b in range(nb):
        d = np.abs(ang - b * math.pi / nb)
        d = np.minimum(d, math.pi - d)
        m = (e > 0) & (d <= dop)
        dt = cv2.distanceTransform((255 * (~m)).astype(np.uint8), cv2.DIST_L2, 3)
        DT.append(np.minimum(dt, tau).astype(np.float32))
    return {'DT': DT, 'k': k, 'shape': a.shape, 'tau': float(tau), 'n_kraev': int((e > 0).sum())}


def shablon(plan: dict, shag_m: float = 0.04, odnoshtrih: bool = False):
    """точки обеих границ всех стен вектора (odnoshtrih — ОСЬ стены одним штрихом, для мелкого листа, где стена 2–3 px и две кромки не различаются; совет 2053 § 2 п. 3):
    P (n,2) м, F (n,) направление стены [0,π), четверть bbox фигуры (n,) 0..3."""
    k = UNIT_M.get(plan.get('units', 'm'), 1.0)
    P, F = [], []
    for w in plan['levels'][0]['walls']:
        a, b = np.array(w['from'], float) * k, np.array(w['to'], float) * k
        L = float(np.hypot(*(b - a)))
        if L < 0.15:
            continue
        u = (b - a) / L
        nrm = np.array([-u[1], u[0]])
        th = float(w.get('thickness') or 0.0) * k
        th = th if th > 0 else 0.2
        ts = np.arange(0.0, L, shag_m)
        for sg in ((0,) if odnoshtrih else (+1, -1)):
            P.append(a[None, :] + ts[:, None] * u[None, :] + sg * 0.5 * th * nrm[None, :])
            F.append(np.full(len(ts), math.atan2(u[1], u[0]) % math.pi))
    P, F = np.vstack(P), np.concatenate(F)
    mn, mx = P.min(0), P.max(0)
    c = (P - mn) / np.maximum(mx - mn, 1e-9)
    ch = (c[:, 0] > 0.5).astype(int) + 2 * (c[:, 1] > 0.5).astype(int)
    return P, F, ch


def _rot(th, mu):
    c, s = math.cos(th), math.sin(th)
    return np.array([[c, -s], [s, c]]) @ np.diag([1.0, mu])


def _templ(P, F, th, mu, s, nb):
    """шаблон при повороте th, зеркале mu, масштабе s px/м: → (картинки по корзинам, mn — угол шаблона, (w,h), Q — точки px, корзины). Лист = Q + trans."""
    Rm = _rot(th, mu)
    Q = s * (P @ Rm.T)
    ph = (mu * F + th) % math.pi
    bins = np.round(ph / (math.pi / nb)).astype(int) % nb
    mn = Q.min(0)
    U = np.round(Q - mn).astype(int)
    w, h = int(U[:, 0].max()) + 1, int(U[:, 1].max()) + 1
    T = np.zeros((nb, h, w), np.float32)
    np.add.at(T, (bins, U[:, 1], U[:, 0]), 1.0)
    return T, mn, (w, h), Q, bins


def _cost_map(DT, T, wh, tau):
    """карта средних усечённых расстояний по всем сдвигам; за краем листа — tau (ограниченный штраф). → (карта, padx, pady): индекс (xi, yi) ↔ левый верхний угол шаблона (xi−padx, yi−pady)."""
    cv2 = _cv2()
    w, h = wh
    n = float(T.sum())
    padx, pady = w // 2, h // 2
    acc = None
    for b in range(len(DT)):
        if T[b].sum() == 0:
            continue
        D = cv2.copyMakeBorder(DT[b], pady, h - pady, padx, w - padx, cv2.BORDER_CONSTANT, value=float(tau))
        r = cv2.matchTemplate(D, T[b], cv2.TM_CCORR)
        acc = r if acc is None else acc + r
    return acc / n, padx, pady


def _gipoteza(args):
    """одна гипотеза (th, mu, s) на грубом уровне → до 2 лучших положений (cost, th, mu, s, trans_x, trans_y)."""
    th, mu, s = args
    P, F, nb, DT, tau = _G['P'], _G['F'], _G['nb'], _G['DT0'], _G['tau0']
    T, mn, wh, Q, bins = _templ(P, F, th, mu, s, nb)
    H, W = DT[0].shape
    if wh[0] > 1.5 * W or wh[1] > 1.5 * H:
        return []
    cm, padx, pady = _cost_map(DT, T, wh, tau)
    cm = cm.copy()
    med = float(np.median(cm)) + 1e-6                        # цена того же шаблона «наугад»: мелкая фигура везде близко к какому-то краю — сравниваем с этим фоном
    out = []
    rad = max(4, int(0.25 * math.hypot(*wh)))
    for _ in range(2):
        y, x = divmod(int(np.argmin(cm)), cm.shape[1])
        out.append((float(cm[y, x]) / med, th, mu, s, float(x - padx - mn[0]), float(y - pady - mn[1])))
        cm[max(0, y - rad):y + rad + 1, max(0, x - rad):x + rad + 1] = 1e9
    return out


def _podderzhka(Q, ch, DT, bins, trans, nb, dop_px):
    """по четвертям фигуры — доля точек с расстоянием ≤ dop_px до края своего направления → (доли по четвертям, общая доля)."""
    H, W = DT[0].shape
    X = np.round(Q[:, 0] + trans[0]).astype(int)
    Y = np.round(Q[:, 1] + trans[1]).astype(int)
    inside = (X >= 0) & (X < W) & (Y >= 0) & (Y < H)
    ok = np.zeros(len(Q), bool)
    for b in range(nb):
        m = inside & (bins == b)
        if m.any():
            ok[m] = DT[b][Y[m], X[m]] <= dop_px
    parts = [float(ok[ch == q].mean()) if (ch == q).any() else 0.0 for q in range(4)]
    return parts, float(ok.mean())


def _poly_area(poly):
    p = np.asarray(poly, float)
    return 0.5 * abs(float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1))))


def _poly_perim(poly):
    p = np.asarray(poly, float)
    return float(np.hypot(*(p - np.roll(p, -1, axis=0)).T).sum())


def _t_med_m(plan) -> float:
    k = UNIT_M.get(plan.get('units', 'm'), 1.0)
    tm = [float(w.get('thickness') or 0.0) * k for w in plan['levels'][0]['walls'] if (w.get('thickness') or 0) > 0]
    return float(np.median(tm)) if tm else 0.2


def sverka_podpisej(cand: dict, plan: dict, podpisi, R) -> dict:
    """проверка кандидата подписями площадей листа (совет 2053 § 6; OCR /try): подпись (x, y px листа; м²) ↔ комната вектора по ПОЛОЖЕНИЮ внутри кандидата (+ поле ch_ploshchad_pole_m);
    одна подпись — одна комната и одна комната — одна подпись (жадно по близости значений; лишние подписи в той же комнате не считаются противоречием);
    площадь комнаты — ВНУТРЕННЯЯ (по осям стен минус половина медианной толщины с каждой стороны), допуск max(ch_ploshchad_abs м², ch_ploshchad_rel · площадь подписи).
    → {'sovpalo', 'protivorechij', 'status', 'ocenka'}: status: 'podtverzhdeno' (≥ ch_ploshchad_min_sovp совпало, противоречий 0), 'chastichno' (совпало ≥ 2 и больше противоречий),
    'otkloneno' (противоречий ≥ ch_ploshchad_min_protiv и не меньше совпавших), иначе 'nejtralno' (нет читаемых подписей в фигуре — вклад нулевой, НЕ плюс и НЕ минус)."""
    import cv2
    k = UNIT_M.get(plan.get('units', 'm'), 1.0)
    s, Rm, t = cand['s'], cand['R'], cand['t']
    h = 0.5 * _t_med_m(plan)
    rooms = []
    for rm in plan['levels'][0].get('rooms') or []:
        pl = rm.get('polygon')
        if not pl or len(pl) < 3:
            continue
        pm = np.asarray(pl, float) * k
        ain = max(0.0, _poly_area(pm) - _poly_perim(pm) * h + 4.0 * h * h)
        rooms.append((np.round(s * (pm @ Rm.T) + t).astype(np.float32).reshape(-1, 1, 2), ain))
    pole = R['ch_ploshchad_pole_m'] * s
    pairs = []
    for i, (x, y, a) in enumerate(podpisi):
        for j, (poly, ain) in enumerate(rooms):
            if cv2.pointPolygonTest(poly, (float(x), float(y)), True) >= -pole:
                pairs.append((abs(ain - a) / max(a, 1e-6), i, j, ain, a))
    pairs.sort()
    ui, uj, sov, prot, par, rat, tch = set(), set(), 0, 0, [], [], []
    for _d, i, j, ain, a in pairs:
        if i in ui or j in uj:
            continue
        ui.add(i)
        uj.add(j)
        par.append((round(a, 2), round(ain, 2)))
        if abs(ain - a) <= R['ch_ploshchad_abs'] or abs(math.log(max(ain, 1e-6) / a)) <= R['ch_ploshchad_log']:
            sov += 1
            rat.append(ain / a)
            tch.append((float(podpisi[i][0]), float(podpisi[i][1])))
        else:
            prot += 1
    if prot >= int(R['ch_ploshchad_min_protiv']) and prot >= sov:
        st = 'otkloneno'
    elif sov >= int(R['ch_ploshchad_min_sovp']) and prot <= int(R['ch_ploshchad_max_protiv']) and R['ch_ploshchad_med'][0] <= float(np.median(rat)) <= R['ch_ploshchad_med'][1]:
        st = 'podtverzhdeno'
    elif sov >= 2 and sov > prot:
        st = 'chastichno'
    else:
        st = 'nejtralno'
    return {'sovpalo': sov, 'protivorechij': prot, 'pary': par, 'tochki': tch, 'status': st, 'ocenka': (sov - R['ch_ploshchad_shtraf'] * prot) / max(1, len(podpisi))}


def vybor_po_ploshchadyam(kand: list, plan: dict, podpisi, R) -> list:
    """выбор кандидатов (владелец TG 3577, директор 2033/2056, совет 2053 § 6): подписи — независимое свидетельство; итоговая оценка = chamfer − ch_ploshchad_ves · сверка;
    отклонённые ('otkloneno') — в конец списка; нет подписей — порядок chamfer, статус у всех 'nejtralno'."""
    for c in kand:
        c['podpisi'] = sverka_podpisej(c, plan, podpisi, R) if podpisi else {'sovpalo': 0, 'protivorechij': 0, 'status': 'nejtralno', 'ocenka': 0.0}
        c['ocenka_chamfer'] = c['ocenka']
        c['ocenka'] = c['ocenka'] - R['ch_ploshchad_ves'] * c['podpisi']['ocenka'] + (10.0 if c['podpisi']['status'] == 'otkloneno' else 0.0)
    return sorted(kand, key=lambda c: c['ocenka'])


def odno_mesto(a: dict, b: dict, H, R) -> bool:
    """два положения — одно место на листе: та же зеркальность, поворот в пределах ch_odno_mesto_ugol и перекрытие силуэтов (выпуклая оболочка H плана, м) IoU ≥ ch_odno_mesto_iou.
    Поворот и зеркальность проверяются отдельно: у прямоугольной квартиры силуэты развёрнутой на 180° совпадают, а это разные положения — их и различают подписи."""
    cv2 = _cv2()
    if a['mu'] != b['mu'] or abs((a['theta'] - b['theta'] + 180.0) % 360.0 - 180.0) > float(R['ch_odno_mesto_ugol']):
        return False
    pa, pb = [(c['s'] * (H @ np.asarray(c['R'], float).T) + c['t']).astype(np.float32) for c in (a, b)]
    obshch = float(cv2.intersectConvexConvex(pa, pb)[0])
    vsego = abs(float(cv2.contourArea(pa))) + abs(float(cv2.contourArea(pb))) - obshch
    return vsego > 0 and obshch / vsego >= float(R['ch_odno_mesto_iou'])


def po_mestam(kand: list, plan: dict, R) -> list:
    """подписи выбирают только между РАЗНЫМИ положениями (T-20261203-14h; совет 152 «Попутно — L02»): kand уже упорядочены с учётом подписей; почти одинаковые сводятся в одно место,
    его очередь — по лучшему из них, а КАКОЕ из них взять, решают линии листа (доля точек плана на линиях, затем оценка формы); отклонённое подписями берётся, только если других нет."""
    cv2 = _cv2()
    H = cv2.convexHull(shablon(plan)[0].astype(np.float32)).reshape(-1, 2).astype(float)
    mesta = []
    for c in kand:
        m = next((m for m in mesta if odno_mesto(m[0], c, H, R)), None)
        if m is None:
            mesta.append([c])
        else:
            m.append(c)
    return [min(m, key=lambda c: (c['podpisi']['status'] == 'otkloneno', -float(c['dolya']), c['ocenka_chamfer'])) for m in mesta]


def _poisk(g, plan, R=None, podpisi=None) -> dict:
    """→ {'kand': [{'s','R','t','cost','parts','dolya','chetvertej','ocenka','mu','theta','cen'}…] (разные места, лучшие первыми), 'sek', 'n_gipotez'}; подобие вектор(м) → лист(px исходный): s·R·p + t."""
    R = R or load_rules()
    t00 = time.time()
    P, F, CH = shablon(plan, odnoshtrih=bool(R.get('ch_odnoshtrih')))
    nb = int(R['ch_bins'])
    K0 = karty(g, int(R['ch_storona_gr']), R)
    K1 = karty(g, int(R['ch_storona_utoch']), R)
    h0, w0 = K0['shape']
    ext = float(np.hypot(*(P.max(0) - P.min(0))))              # диагональ фигуры, м
    L0 = max(h0, w0)
    smin, smax = R['ch_masht_min_dolya'] * L0 / ext, R['ch_masht_max_dolya'] * L0 / ext
    scales = []
    s = smin
    while s <= smax * 1.0001:
        scales.append(s)
        s *= R['ch_masht_shag']
    kk = UNIT_M.get(plan.get('units', 'm'), 1.0)
    tm = [float(w.get('thickness') or 0.0) * kk for w in plan['levels'][0]['walls'] if (w.get('thickness') or 0) > 0]
    t_med = float(np.median(tm)) if tm else 0.2
    # физический нижний предел масштаба: стена вектора толщиной t_med должна занимать на ИСХОДНОМ листе ≥ ch_tolsh_min_px (иначе «квартира» размером с штамп — шум везде)
    scales = [s for s in scales if t_med * s / K0['k'] >= R['ch_tolsh_min_px']] or scales[-3:]
    hyp = [(math.radians(a), mu, s) for a in range(0, 360, int(R['ch_ugol_shag'])) for mu in (1.0, -1.0) for s in scales]
    _G.update({'P': P, 'F': F, 'nb': nb, 'DT0': K0['DT'], 'tau0': K0['tau']})
    import multiprocessing
    with ProcessPoolExecutor(max_workers=int(R['ch_processov']), mp_context=multiprocessing.get_context('fork')) as ex:
        res = [c for r in ex.map(_gipoteza, hyp, chunksize=6) for c in r]
    res.sort(key=lambda x: x[0])
    pm = P.mean(0)
    sel = []
    for c in res:                                            # разнесённые по месту/масштабу кандидаты грубого уровня
        cost, th, mu, s, tx, ty = c
        cen = np.array([tx, ty]) + s * (_rot(th, mu) @ pm)
        diag = s * ext
        if all(np.hypot(*(cen - o[0])) > R['ch_raznos_dolya'] * max(diag, o[1]) or abs(math.log(s / o[2])) > 0.4 for o in sel):
            sel.append((cen, diag, s, c))
        if len(sel) >= int(R['ch_utoch']):
            break
    r = K1['k'] / K0['k']
    dth0 = math.radians(R['ch_ugol_shag']) / 2
    ms = R['ch_masht_shag'] ** 0.5
    out = []
    for cen, diag, s, c in sel:
        cost, th, mu, s, tx, ty = c
        best = None
        for dth in (-dth0, 0.0, dth0):
            for ds in (1.0 / ms, 1.0, ms):
                t_, s_ = th + dth, s * r * ds
                T, mn, wh, Q, bins = _templ(P, F, t_, mu, s_, nb)
                cmp_, padx, pady = _cost_map(K1['DT'], T, wh, K1['tau'])
                win = int(0.12 * s_ * ext) + 4
                cx, cy = int(round(tx * r + mn[0] + padx)), int(round(ty * r + mn[1] + pady))
                x1, y1 = max(0, cx - win), max(0, cy - win)
                sub = cmp_[y1:cy + win + 1, x1:cx + win + 1]
                if sub.size == 0:
                    continue
                yy, xx = divmod(int(np.argmin(sub)), sub.shape[1])
                val = float(sub[yy, xx]) / (float(np.median(cmp_)) + 1e-6)
                trans = np.array([x1 + xx - padx - mn[0], y1 + yy - pady - mn[1]])
                if best is None or val < best[0]:
                    best = (val, t_, s_, trans, Q, bins)
        if best is None:
            continue
        val, t_, s_, trans, Q, bins = best
        parts, dolya = _podderzhka(Q, CH, K1['DT'], bins, trans, nb, 0.5 * K1['tau'])
        out.append({'s': float(s_ / K1['k']), 'R': _rot(t_, mu), 't': trans / K1['k'], 'cost': val, 'parts': parts, 'dolya': dolya,
                    'chetvertej': int(sum(p >= R['ch_podderzhka_tochek'] for p in parts)), 'mu': mu, 'theta': math.degrees(t_) % 360,
                    'cen': (trans + s_ * (_rot(t_, mu) @ pm)) / K1['k']})
    for c in out:
        c['ocenka'] = c['cost'] + R['ch_shtraf_podderzhki'] * max(0, 3 - c['chetvertej'])
    out = vybor_po_ploshchadyam(out, plan, podpisi, R)       # подписи площадей листа (OCR /try) — по ВСЕМ уточнённым кандидатам, до отбора разнесённых
    out.sort(key=lambda c: c['ocenka'])
    if podpisi and R.get('ch_zamena_tolko_luchshe'):                  # условие 1: между почти одинаковыми положениями выбирают линии листа, не подписи
        out = po_mestam(out, plan, R)
    top = []
    for c in out:                                            # топ-N пространственно разных
        if all(np.hypot(*(c['cen'] - o['cen'])) > R['ch_raznos_dolya'] * c['s'] * ext or abs(math.log(c['s'] / o['s'])) > 0.4 for o in top):
            top.append(c)
        if len(top) >= int(R['ch_topn']):
            break
    return {'kand': top, 'sek': time.time() - t00, 'n_gipotez': len(hyp), 'n_kraev': (K0['n_kraev'], K1['n_kraev']), 'ext_m': ext}


def _sovpadaet(a: dict, b: dict, ext_m: float, R) -> bool:
    """два кандидата — одно положение: центры ближе ch_soglasie_dolya диагонали фигуры и масштабы в пределах ch_soglasie_masht."""
    return float(np.hypot(*(a['cen'] - b['cen']))) <= R['ch_soglasie_dolya'] * a['s'] * ext_m and 1.0 / R['ch_soglasie_masht'] <= a['s'] / b['s'] <= R['ch_soglasie_masht']


def itog(top: list, R, ext_m: float, soglasie: bool | None = None, melkij: bool = False) -> dict:
    """итог поиска положения для /try (директор 2056): {'status': 'uverenno' | 'predpolozhitelno' | 'ne_udalos', 'prichina', 'kand': лучший живой кандидат | None}.
    uverenno — подписи площадей ПОДТВЕРДИЛИ (≥ ch_ploshchad_min_sovp, противоречий 0), у лучшего ≥ 3 частей фигуры поддержаны, нет равного соперника по подписям, варианты согласны;
    predpolozhitelno — подписей нет/нечитаемы (нейтрально), но форма сильная: оценка ≤ ch_predp_ocenka и отрыв от второго ≥ ch_predp_otryv;
    иначе ne_udalos с причиной (честный отказ — ничего не двигаем)."""
    live = [c for c in top if c['podpisi']['status'] != 'otkloneno']
    if not top:
        return {'status': 'ne_udalos', 'prichina': 'нет кандидатов положения', 'kand': None}
    if not live:
        return {'status': 'ne_udalos', 'prichina': 'подписи площадей противоречат всем кандидатам', 'kand': None}
    c, rivals = live[0], live[1:]
    if c['chetvertej'] < 3:
        return {'status': 'ne_udalos', 'prichina': 'форма поддержана менее чем тремя частями фигуры', 'kand': c}
    if soglasie is False:
        return {'status': 'ne_udalos', 'prichina': 'варианты поиска на мелком листе дают разные положения', 'kand': c}
    st = c['podpisi']['status']
    strong = [r for r in rivals if r['podpisi']['status'] in ('podtverzhdeno', 'chastichno') and r['podpisi']['sovpalo'] >= c['podpisi']['sovpalo'] - 1]
    if st == 'podtverzhdeno' and c['ocenka_chamfer'] > R['ch_uverenno_ocenka']:
        return {'status': 'ne_udalos', 'prichina': 'подписи сходятся, но форма слабая (оценка %.2f > %.2f)' % (c['ocenka_chamfer'], R['ch_uverenno_ocenka']), 'kand': c}
    if st == 'podtverzhdeno':
        if strong:
            return {'status': 'ne_udalos', 'prichina': 'два положения подтверждены подписями одинаково — нужен ещё признак (номер квартиры, вход, лестница)', 'kand': c}
        if melkij:                                           # мелкий лист (стены 2–3 px): «уверенно» строже — подписи в разных частях фигуры, ни одного противоречия, отрыв от второго
            cen = np.asarray(c['cen'], float)
            kv = len({(x >= cen[0], y >= cen[1]) for x, y in c['podpisi']['tochki']})
            gap = (rivals[0]['ocenka_chamfer'] - c['ocenka_chamfer']) if rivals else 1.0
            if c['podpisi']['protivorechij'] > 0 or kv < int(R['ch_melkij_kvadrantov']) or gap < R['ch_melkij_otryv']:
                return {'status': 'ne_udalos', 'prichina': 'мелкий лист: подтверждение слабое (частей фигуры с подписями %d из 4, противоречий %d, отрыв от второго %.2f)' % (kv, c['podpisi']['protivorechij'], gap), 'kand': c}
        return {'status': 'uverenno', 'prichina': 'подписи площадей подтверждают положение (%d)' % c['podpisi']['sovpalo'], 'kand': c}
    gap = (rivals[0]['ocenka_chamfer'] - c['ocenka_chamfer']) if rivals else 1.0
    if st == 'nejtralno' and c['ocenka_chamfer'] <= R['ch_predp_ocenka'] and gap >= R['ch_predp_otryv'] and not strong:
        return {'status': 'predpolozhitelno', 'prichina': 'подписей для проверки нет, форма сильная и отрыв от второго %.2f' % gap, 'kand': c}
    return {'status': 'ne_udalos', 'prichina': 'форма не подтверждена подписями и недостаточно сильна (оценка %.2f, отрыв %.2f, подписи: %s)' % (c['ocenka_chamfer'], gap, st), 'kand': c}


def cena_polozheniya(g, plan, polozheniya, R=None) -> list:
    """цена каждого положения «лист = M·p + t» (M — px исходного листа на метр, возможно с зеркалом) по краям листа: среднее усечённое расстояние точек обеих границ стен до края СВОЕГО направления,
    доля усечения 0..1. Карты крупнее и с узким усечением, чем у грубого поиска (ch_zamena_storona, ch_zamena_tau_dolya): здесь сравниваются положения в нескольких px друг от друга."""
    cv2 = _cv2()
    R = R or load_rules()
    K = karty(g, min(int(R['ch_zamena_storona']), max(g.shape[:2])), dict(R, ch_tau_dolya=R['ch_zamena_tau_dolya']))
    P, F, _ = shablon(plan)
    nb = len(K['DT'])
    out = []
    for M, t in polozheniya:
        Q = (P @ np.asarray(M, float).T + t) * K['k']
        D = np.column_stack([np.cos(F), np.sin(F)]) @ np.asarray(M, float).T
        bins = np.round((np.arctan2(D[:, 1], D[:, 0]) % math.pi) / (math.pi / nb)).astype(int) % nb
        val = np.full(len(P), K['tau'], np.float32)
        for b in range(nb):
            m = bins == b
            if m.any():
                mx, my = Q[m, 0].astype(np.float32)[None, :], Q[m, 1].astype(np.float32)[None, :]
                val[m] = cv2.remap(K['DT'][b], mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=float(K['tau']))[0]
        out.append(float(val.mean() / K['tau']))
    return out


def sravnit_s_privyazkoj(g, plan, kand, privyazka, R=None) -> dict:
    """заменять ли уже имеющуюся привязку /try (privyazka — fit-словарь) положением сверки (T-20261203-14h; владелец TG 3729: включённое не должно ухудшать другие листы).
    Найденное положение грубое (жёсткое: сдвиг, поворот, масштаб всего плана), а привязка сайта уже подтянута по линиям, поэтому заменяет оно привязку при ДВУХ условиях сразу:
    это ДРУГОЕ место (не odno_mesto — одно место решает привязка по линиям) и по линиям листа оно лучше заметно (цена ≤ ch_zamena_dolya цены привязки).
    Между кандидатами самого поиска одно место тоже решают линии, а не подписи (po_mestam в _poisk)."""
    from list_plana import trebovat_prostuyu
    from tolshchina import to_px_fn
    R = R or load_rules()
    q = to_px_fn(trebovat_prostuyu(privyazka, 'сверка положения'))[0](np.array([[0.0, 0.0], [100.0, 0.0], [0.0, 100.0]]))                   # план в см → px; M — px на метр
    M0 = np.column_stack([q[1] - q[0], q[2] - q[0]])
    cp, ck = cena_polozheniya(g, plan, [(M0, q[0]), (kand['s'] * np.asarray(kand['R'], float), kand['t'])], R)
    H = _cv2().convexHull(shablon(plan)[0].astype(np.float32)).reshape(-1, 2).astype(float)
    s0 = math.sqrt(abs(np.linalg.det(M0)))
    bylo = {'s': s0, 'R': M0 / s0, 't': q[0], 'mu': -1 if np.linalg.det(M0) < 0 else 1, 'theta': math.degrees(math.atan2(M0[1, 0], M0[0, 0]))}
    mesto = bool(odno_mesto(bylo, kand, H, R))
    return {'cena_privyazki': round(cp, 4), 'cena_sverki': round(ck, 4), 'zamenit': bool(not mesto and ck <= float(R['ch_zamena_dolya']) * cp), 'odno_mesto': mesto}


def poisk(g, plan, R=None, podpisi=None, privyazka=None) -> dict:
    """поиск положения для /try: обычный лист — один проход; мелкий (большая сторона < ch_melkij_px; совет 2053 § 2) — ветка: одноштриховая стена (ось вместо двух кромок), старт пирамиды выше
    (кубическое увеличение при построении карт), мельче шаги поворота/масштаба, толщина почти без веса, два варианта пирамиды: расхождение их положений — неоднозначность.
    privyazka — имеющаяся привязка /try (fit): при ch_zamena_tolko_luchshe положение того же места или без заметного выигрыша против неё отдаётся статусом 'ostavit_privyazku'.
    → {'itog': {...}, 'kand', 'sek', 'melkij', …}."""
    from list_plana import trebovat_prostuyu
    trebovat_prostuyu(privyazka, 'поиск положения')          # до долгого поиска, а не после
    R = R or load_rules()
    t00 = time.time()
    melkij = max(g.shape[:2]) < R['ch_melkij_px']
    if not melkij:
        r = _poisk(g, plan, R, podpisi)
        soglasie = None
    else:
        runs = [_poisk(g, plan, dict(R, ch_odnoshtrih=True, **ov), podpisi) for ov in R['ch_melkij_varianty']]
        r = runs[0]
        soglasie = None
        if len(runs) > 1 and r['kand'] and all(x['kand'] for x in runs):
            soglasie = all(_sovpadaet(r['kand'][0], x['kand'][0], r['ext_m'], R) for x in runs[1:])
        elif len(runs) > 1:
            soglasie = False
    r['melkij'] = melkij
    r['itog'] = itog(r['kand'], R, r['ext_m'], soglasie, melkij)
    if privyazka and R.get('ch_zamena_tolko_luchshe') and r['itog']['status'] != 'ne_udalos' and r['itog']['kand'] is not None:
        sr = sravnit_s_privyazkoj(g, plan, r['itog']['kand'], privyazka, R)
        r['zamena'] = sr
        if not sr['zamenit']:
            r['itog'] = {'status': 'ostavit_privyazku', 'prichina': 'остаётся имеющаяся привязка: %s (цена по линиям %.3f, найденного %.3f)' % ('то же место' if sr['odno_mesto'] else 'другое место, но не заметно лучше', sr['cena_privyazki'], sr['cena_sverki']), 'kand': r['itog']['kand']}
    r['sek'] = time.time() - t00
    return r
