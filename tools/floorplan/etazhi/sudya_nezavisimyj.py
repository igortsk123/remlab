"""Независимый судья векторной планировки (T-20261203-14f; ответы 144, 147, 148).

НЕ `plastilin.nayti_liniyu` и не поиск полос подгонки: ни одной функции подтяжки, пластилина и подгонки здесь нет — подгонка не может подгонять «под это мерило».
Входы: лист (серый), план (plan.json, единицы плана → см), привязка fit (формат /try: поворот → зеркало → масштаб → сдвиг). Выход — по каждой стене и по листу.

1. Маска стен листа — по лист-вокруг-стены: адаптивный порог Саволы (окно ≫ толщины стены; серые стены и тёмные одинаково), затем закрытие ядром ≈ толщины стены:
   полая стена (две тонкие линии на расстоянии толщины) заливается в сплошную полосу.
2. Стена вектора «на месте», если поперёк неё на выборках вдоль (проёмы вычтены) цепочка маски ПОД центром стены имеет ширину как у стены (0,4–2,2 толщины)
   и центр цепочки отстоит от оси не дальше max(0,3 толщины, 1,5 px) — допуск «как глаз», по толщине, а не по пикселям; доля таких выборок ≥ 0,7.
3. Похожесть листа S (0–100, ответ pohozhest): точность P = длинно-взвешенная доля стен вектора на маске; полнота R = доля «длинных структур» маски
   (открытие линейными ядрами ≥ 0,6 м, под углами через 15°) в раме вектора, лежащая в полосе допуска вокруг стен вектора; S = 100·F1(P, R).
Числа — `sudya_nezavisimyj.json` (с `_why`): общие на все листы, на кадрах директора не подбирались по каждому листу."""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}


def load_rules(path=None) -> dict:
    return json.loads(Path(path or HERE / 'sudya_nezavisimyj.json').read_text(encoding='utf-8'))


def _sauvola(g: np.ndarray, win: int, k: float, R: float = 128.0) -> np.ndarray:
    f = g.astype(np.float32)
    win = int(win) | 1
    m = cv2.boxFilter(f, -1, (win, win), normalize=True, borderType=cv2.BORDER_REPLICATE)
    m2 = cv2.boxFilter(f * f, -1, (win, win), normalize=True, borderType=cv2.BORDER_REPLICATE)
    sd = np.sqrt(np.maximum(m2 - m * m, 0))
    return f < m * (1 + k * (sd / R - 1))


def kz_dlya(t_px: float, R: dict) -> int:
    """ядро закрытия для стены толщины t_px: ≈ её толщина (полая стена — две линии на этом расстоянии — заливается)."""
    return int(round(min(max(R['zakrytie_k_tolshchiny'] * float(t_px), 3), R['zakrytie_max_px'])))


class Maski:
    """маски стен листа по ядру закрытия (кэш: стены разной толщины дают несколько ядер; ядро выбирает ТОЛЩИНА СТЕНЫ вектора, а не общий порог)."""

    def __init__(self, g: np.ndarray, R: dict):
        self.g, self.R, self.kesh, self.ink = g, R, {}, {}

    def ink_(self, win: int) -> np.ndarray:
        if win not in self.ink:
            self.ink[win] = _sauvola(self.g, win, self.R['savola_k']) & (self.g < self.R['belyj_porog'])
        return self.ink[win]

    def get(self, kz: int) -> np.ndarray:
        """булева маска: Савола (окно ≫ толщины) + закрытие эллипсом kz."""
        if kz not in self.kesh:
            win = int(max(self.R['okno_min_px'], self.R['okno_k_tolshchiny'] * kz)) | 1
            ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kz, kz))
            cl = cv2.morphologyEx(self.ink_(win).astype(np.uint8), cv2.MORPH_CLOSE, ker)
            od = max(2, int(round(self.R['otkrytie_k_tolshchiny'] * kz)))                  # открытие: тонкое (сетка, размерные, контур мебели) уходит, стена толщины kz остаётся
            self.kesh[kz] = cv2.morphologyEx(cl, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (od, od))).astype(bool)
        return self.kesh[kz]

    def float_(self, kz: int, svet: bool = False) -> np.ndarray:
        """чернила листа (Савола, окно по толщине стены) как float — для профилей поперёк стены; svet — плюс светлые линии (для тонких перегородок)."""
        win = int(max(self.R['okno_min_px'], self.R['okno_k_tolshchiny'] * kz)) | 1
        k = ('f', win, bool(svet))
        if k not in self.kesh:
            self.kesh[k] = (self.ink_(win) | self.svetlaya_(win) if svet else self.ink_(win)).astype(np.float32)
        return self.kesh[k]

    def svetlaya_(self, win: int) -> np.ndarray:
        """светлые линии (тонкая перегородка светло-серым, 190–220 на белом): темнее местного белого фона на svetlaya_kontrast — Савола их не берёт (порог ≈ 0,7·фона)."""
        k = ('s', win)
        if k not in self.kesh:
            f = self.g.astype(np.float32)
            bg = cv2.dilate(f, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(win) | 1, int(win) | 1)))
            self.kesh[k] = ((bg - f) >= self.R['svetlaya_kontrast']) & (self.g < self.R['belyj_porog'])
        return self.kesh[k]


def maska_sten(g: np.ndarray, t_px: float, R: dict) -> np.ndarray:
    """булева маска стен для одной толщины (кадр/полнота)."""
    return Maski(g, R).get(kz_dlya(max(float(t_px), 2.0), R))


def dlinnye(mask: np.ndarray, s_px_cm: float, R: dict) -> np.ndarray:
    """«длинные структуры» маски: открытие линейными ядрами длины ≥ R['dlina_struktury_m'] под углами через 15° (объединение)."""
    L = int(max(9, R['dlina_struktury_m'] * 100.0 * s_px_cm))
    L = min(L, 241)
    out = np.zeros(mask.shape, np.uint8)
    m8 = mask.astype(np.uint8)
    for a in range(0, 180, int(R['ugol_shag_grad'])):
        ker = np.zeros((L, L), np.uint8)
        c = L // 2
        dx, dy = math.cos(math.radians(a)) * c, math.sin(math.radians(a)) * c
        cv2.line(ker, (int(round(c - dx)), int(round(c - dy))), (int(round(c + dx)), int(round(c + dy))), 1, 1)
        out |= cv2.morphologyEx(m8, cv2.MORPH_OPEN, ker)
    return out.astype(bool)


def steny_px(plan: dict, fit: dict, R: dict) -> tuple[list[dict], float]:
    """стены плана в px листа: [{'id','p0','p1','u','n','L','t_px','t': доли длины выборок без проёмов}], масштаб s (px/см)."""
    sys_path_fix()
    import list_plana as LP
    import tolshchina as TL
    LP.trebovat_prostuyu(fit, 'судья')
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    topx, s = TL.to_px_fn(fit)
    out = []
    for lv in plan.get('levels') or []:
        ops = {}
        for o in lv.get('openings') or []:
            ops.setdefault(o.get('wall'), []).append((float(o.get('offset') or 0.0) * k, float(o.get('width') or 0.0) * k))
        for w in lv.get('walls') or []:
            a, b = np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k
            P = np.asarray(topx(np.array([a, b])), float)
            u = P[1] - P[0]
            L = float(np.hypot(*u))
            Lcm = float(np.hypot(*(b - a)))
            if L < 1e-6 or Lcm < 1e-6:
                continue
            u = u / L
            tcm = float(w.get('thickness') or 0.0) * k or 12.0
            n_s = max(int(L / R['shag_px']), 1)
            t = (np.arange(n_s) + 0.5) / n_s
            keep = np.ones(n_s, bool)
            for off, wd in ops.get(w.get('id'), []):
                lo, hi = (off - R['proem_zapas_cm']) / Lcm, (off + wd + R['proem_zapas_cm']) / Lcm
                keep &= ~((t >= lo) & (t <= hi))
            out.append({'id': w.get('id'), 'p0': P[0], 'p1': P[1], 'u': u, 'n': np.array([-u[1], u[0]]), 'L': L, 't_px': max(tcm * s, R['tolshchina_min_px']),
                        't': t[keep], 'vneshnyaya': (w.get('kind') == 'exterior')})
    return out, s


def sys_path_fix():
    """tolshchina.to_px_fn (геометрия привязки, не подбор) и list_plana (проверка, что привязку ею можно читать) — единственные чужие модули: лежат рядом с этим файлом."""
    import sys
    if str(HERE) not in sys.path:
        sys.path.append(str(HERE))


def _profil(mask_f: np.ndarray, st: dict, R: dict) -> tuple[np.ndarray, np.ndarray]:
    """профили маски поперёк стены: (offsets (K,), значения (n, K)) в выборках st['t']."""
    W = R['okno_poperek_k'] * st['t_px'] + R['okno_poperek_px']
    off = np.arange(-W, W + 1e-6, 0.5)
    ts = st['t']
    if not len(ts):
        return off, np.zeros((0, len(off)), np.float32)
    P = st['p0'][None, :] + ts[:, None] * (st['p1'] - st['p0'])[None, :]
    X = P[:, 0:1] + off[None, :] * st['n'][0]
    Y = P[:, 1:2] + off[None, :] * st['n'][1]
    v = cv2.remap(mask_f, X.astype(np.float32), Y.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return off, v


def _runs(on: np.ndarray, off: np.ndarray, zazor: float) -> list[tuple[float, float]]:
    """цепочки чернил в профиле [(начало, конец)] в px; цепочки через зазор ≤ zazor склеиваются (штриховка стены режет её поперёк мелкими зазорами)."""
    if not on.any():
        return []
    idx = np.flatnonzero(np.diff(np.concatenate(([0], on.astype(np.int8), [0]))))
    runs = [[off[idx[i]], off[idx[i + 1] - 1] + 0.5] for i in range(0, len(idx), 2)]
    out = [runs[0]]
    for a, b in runs[1:]:
        if a - out[-1][1] <= zazor:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _na_meste(off: np.ndarray, row: np.ndarray, t_px: float, R: dict) -> bool:
    """профиль ЧЕРНИЛ поперёк стены (без закрытия — ничего не склеиваем с соседней линией). Два вида стены:
    сплошная/штриховая — одна цепочка шириной (0,4…2,5)·t; полая — две ТОНКИЕ цепочки (каждая ≤ 0,35·t + 2 px), внешний размах ≈ толщине стены (0,6…1,5)·t, внутри светло.
    Берётся кандидат, чей центр ближе всего к оси; стена на месте, если центр не дальше max(0,4·t, 1,5 px)."""
    runs = _runs(row > 0.5, off, max(1.5, R['sklejka_k_tolshchiny'] * t_px))
    m = R['os_zapas_px']
    tol = max(R['dopusk_k_tolshchiny'] * t_px, R['dopusk_min_px'])
    for a, b in runs:                                                  # сплошная / штриховая: ось в пределах цепочки (вектор мог быть тоньше нарисованной стены) или центр рядом с осью
        w = b - a
        lo = R['shirina_min_k'] * t_px
        if t_px <= R['tonkaya_stena_px']:                              # у тонкой перегородки линия на листе бывает тоньше 0,4·t (светлая, размытая): нижняя граница — абсолютная
            lo = min(lo, R['shirina_min_px'])
        if lo <= w <= R['shirina_max_k'] * t_px + R['shirina_max_px']:
            if abs(0.5 * (a + b)) <= tol:
                return True
            if t_px <= R['tonkaya_stena_px'] and w <= R['soderzhit_max_k'] * t_px + R['shirina_max_px'] and a - m <= 0.0 <= b + m:
                return True
    for i in range(len(runs) - 1):                                     # полая: пара тонких линий, ось между внешними краями пары (полоса вектора лежит между ними)
        (a1, b1), (a2, b2) = runs[i], runs[i + 1]
        thin = R['tonkaya_k_tolshchiny'] * t_px + R['tonkaya_px']
        w = b2 - a1
        if (b1 - a1) <= thin and (b2 - a2) <= thin and R['polaya_min_k'] * t_px <= w <= R['polaya_max_k'] * t_px + R['shirina_max_px'] and (a2 - b1) >= 1.5:
            if a1 - m <= 0.0 <= b2 + m:
                return True
    return False


def _po_vyborkam(maski: 'Maski', st: dict, kz_: int, off: np.ndarray, v: np.ndarray, R: dict) -> np.ndarray:
    """«на месте» по каждой выборке стены; тонкая перегородка может быть нарисована светло-серой: строка, не принятая по тёмным чернилам, смотрится ещё и по светлым (только добавляет)."""
    ok = np.array([_na_meste(off, row, st['t_px'], R) for row in v], bool)
    if st['t_px'] <= R['tonkaya_stena_px'] and len(ok) and not ok.all():
        _, vl = _profil(maski.float_(kz_, svet=True), st, R)
        ok = ok | np.array([_na_meste(off, row, st['t_px'], R) for row in vl])
    return ok


def _ugol180(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0


def _pl_area(poly) -> float:
    P = np.asarray(poly, float)
    x, y = P[:, 0], P[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _dist_otrezok(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    ab = b - a
    t = float(np.clip(np.dot(p - a, ab) / max(float(np.dot(ab, ab)), 1e-12), 0.0, 1.0))
    return float(np.hypot(*(p - (a + t * ab))))


def forma(plan: dict, ref: dict, R: dict) -> dict:
    """изменение ФОРМЫ плана против вектора агента `ref` (чернила листа не смотрим): стена испорчена, если её направление сменилось больше чем на 5° (после вычета общего поворота плана —
    медианы по стенам), комната — если площадь сменилась больше чем на 10 % (или угол любой её стороны > 5° после вычета того же поворота); стена комнаты-«испорченной» (оба конца у её границы ≤ 10 см) — тоже.
    → {'steny': {id: dugol}, 'isporcheny': {id стен}, 'komnaty': {id: (dS, dugol_max)}, 'komnaty_isporcheny': [id]}. Единицы — плана; допуск 10 см переводится через plan['units']."""
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    lv, lr = plan['levels'][0], ref['levels'][0]
    rw = {w['id']: w for w in lr['walls']}
    d = {}
    for w in lv['walls']:
        q = rw.get(w['id'])
        if q is None:
            continue
        a = _ugol180(np.asarray(w['from'], float), np.asarray(w['to'], float)) - _ugol180(np.asarray(q['from'], float), np.asarray(q['to'], float))
        d[w['id']] = (a + 90.0) % 180.0 - 90.0
    med = float(np.median(list(d.values()))) if d else 0.0
    dw = {i: round(v - med, 2) for i, v in d.items()}
    bad = {i for i, v in dw.items() if abs(v) > R['forma_ugol_grad']}
    # уход от осей: вектор агента задаёт главную ориентацию (длинно-взвешенная круговая средняя угла×4); стена «ушла от оси», если сменилась больше допуска И стала дальше от оси, чем была
    ang_ref, wts = [], []
    for w in lr['walls']:
        a_, b_ = np.asarray(w['from'], float), np.asarray(w['to'], float)
        ang_ref.append(math.radians(4.0 * _ugol180(a_, b_)))
        wts.append(float(np.hypot(*(b_ - a_))))
    th0 = (math.degrees(math.atan2(np.dot(wts, np.sin(ang_ref)), np.dot(wts, np.cos(ang_ref)))) / 4.0) if ang_ref else 0.0

    def dev(a):
        x = (a - th0) % 90.0
        return min(x, 90.0 - x)
    os_bad = set()
    for w in lv['walls']:
        q = rw.get(w['id'])
        if q is None or w['id'] not in dw:
            continue
        a_new = _ugol180(np.asarray(w['from'], float), np.asarray(w['to'], float)) - med
        a_old = _ugol180(np.asarray(q['from'], float), np.asarray(q['to'], float))
        if abs(dw[w['id']]) > R['forma_ugol_grad'] and dev(a_new) > dev(a_old) + R['forma_os_gain_grad']:
            os_bad.add(w['id'])
    rr = {r['id']: r for r in lr.get('rooms') or []}
    rooms, rbad = {}, []
    for r in lv.get('rooms') or []:
        q = rr.get(r['id'])
        if q is None or not r.get('polygon') or not q.get('polygon') or len(r['polygon']) != len(q['polygon']):
            continue
        A0, A1 = _pl_area(q['polygon']), _pl_area(r['polygon'])
        dS = (A1 / A0 - 1.0) if A0 > 1e-9 else 0.0
        P1, P0 = np.asarray(r['polygon'], float), np.asarray(q['polygon'], float)
        da = []
        for i in range(len(P1)):
            j = (i + 1) % len(P1)
            a = _ugol180(P1[i], P1[j]) - _ugol180(P0[i], P0[j])
            a = (a + 90.0) % 180.0 - 90.0 - med
            a_new = _ugol180(P1[i], P1[j]) - med
            a_old = _ugol180(P0[i], P0[j])
            # сторона комнаты «испорчена» по углу, только если сменилась > допуска И ушла от осей плана (как стена; шум порога 5° не считается)
            da.append(abs(a) if (abs(a) > R['forma_ugol_grad'] and dev(a_new) > dev(a_old) + R['forma_os_gain_grad']) else 0.0)
        rooms[r['id']] = (round(dS, 3), round(max(da), 2))
        if abs(dS) > R['forma_ploshchad_dolya'] or max(da) > R['forma_ugol_grad']:
            rbad.append(r['id'])
    # стены «испорченных» комнат (оба конца у границы ≤ 10 см) — только справочно: штраф стене даёт её собственный угол, неизменная стена виноватой не становится
    tol = R['forma_dopusk_cm'] / k
    steny_komnat = set()
    for r in lv.get('rooms') or []:
        if r['id'] not in rbad:
            continue
        P = np.asarray(r['polygon'], float)
        for w in lv['walls']:
            ends = [np.asarray(w['from'], float), np.asarray(w['to'], float)]
            if all(min(_dist_otrezok(e, P[i], P[(i + 1) % len(P)]) for i in range(len(P))) <= tol for e in ends):
                steny_komnat.add(w['id'])
    return {'steny': dw, 'isporcheny': bad, 'isporcheny_os': os_bad, 'komnaty': rooms, 'komnaty_isporcheny': rbad, 'steny_isporchennyh_komnat': steny_komnat, 'obshchij_povorot': round(med, 2), 'glavnyj_ugol': round(th0, 2)}


def struktura(g: np.ndarray, maski: 'Maski', S_ref: list, s_ref: float, R: dict, ref: tuple) -> np.ndarray:
    """общая для путей «длинная структура» листа в раме ref: маска по ядру медианной толщины опорного пути + открытие линейными ядрами длины ≥ 0,6 м."""
    kz = kz_dlya(float(np.median([x['t_px'] for x in S_ref])) if S_ref else 6.0, R)
    x0, y0, x1, y1 = ref
    sub = maski.get(kz)[y0:y1, x0:x1]
    return dlinnye(sub, s_ref, R) if sub.size else sub


def sudya(plan: dict, g: np.ndarray, fit: dict, R: dict | None = None, maski: 'Maski | None' = None, struct: np.ndarray | None = None, ref=None, plan_ref: dict | None = None, balkony: dict | None = None, bez=()) -> dict:
    """→ {'steny': {id: {'dolya','status','L_px'}}, 'list': {'P','R','S','steny_na_meste','steny_vsego'}}.
    maski — кэш масок листа (одна на оба пути); struct, ref — общая «длинная структура» и рама для полноты (общие для А и Б).
    balkony — числа и выключатели `rules/sudya_balkony.json` (по умолчанию из файла; всё выключено — расчёт как без правил): стене добавляются поля `ograzhdenie`, `okno`,
    статус `okno_poteryano`, в списке — `steny_okno_poteryano`. bez — id стен, которые не оцениваются и в P/S и счётчики не входят (двигал человек); в полноте R они остаются стенами плана."""
    R = R or load_rules()
    sys_path_fix()
    import sudya_balkony as SB
    cfg = SB.load_rules() if balkony is None else balkony
    vidy = SB.vidy_sten(plan, cfg) if SB.vklyucheno(cfg) else {}
    S, s = steny_px(plan, fit, R)
    if not S:
        return {'steny': {}, 'list': {'P': 0.0, 'R': 0.0, 'S': 0.0, 'steny_na_meste': 0, 'steny_vsego': 0}}
    maski = maski or Maski(g, R)
    fm = forma(plan, plan_ref, R) if plan_ref is not None else None
    steny, sumL, sumLon, sumLink, sumLstrogo = {}, 0.0, 0.0, 0.0, 0.0
    for st in S:
        if st['id'] in bez:
            continue
        vid = vidy.get(st['id']) or {}
        kz_ = kz_dlya(st['t_px'], R)
        off, v = _profil(maski.float_(kz_), st, R)
        n = len(v)
        ok = _po_vyborkam(maski, st, kz_, off, v, R)
        po_a = False
        if cfg.get('vkl_tonkaya') and vid.get('balkon') and (n < R['min_vyborok'] or ok.mean() < R['dolya_na_meste']):   # правило А: только для не принятой балконной стены
            alt = SB.po_balkonu(plan, st, S, s, vid, maski, cfg, R)
            if alt is not None and (n < R['min_vyborok'] or alt[1].mean() >= cfg['dolya_a']):
                st, ok = alt
                n, po_a = len(ok), True
        if n < R['min_vyborok']:
            steny[st['id']] = {'dolya': None, 'status': 'net_dannyh', 'L_px': round(st['L'], 1)}
            continue
        d = float(ok.mean())
        stat = 'na_meste' if d >= (cfg['dolya_a'] if po_a else R['dolya_na_meste']) else 'mimo'
        okno = None
        if cfg.get('vkl_okno') and stat == 'mimo':                          # правило Б: на сплошном по плану участке лист рисует окно — не «мимо»
            okno = SB.okno_poteryano(plan, st, S, s, maski, cfg, R)
            if okno:
                stat = 'okno_poteryano'
        fon = None
        if cfg.get('vkl_fon') and stat == 'mimo':                           # бледная линия на выровненном фоне — на месте; тень — «неопределённо», а не «стены нет»
            r_ = SB.po_fonu(st, s, maski, cfg, R)
            if r_:
                fon, stat = r_[0], 'na_meste' if r_[0] == 'blednaya' else 'neopredelenno'
                d = float(r_[1].mean()) if r_[1] is not None else d
        d_itog = d_strogo = d
        if fm is not None and st['id'] in fm['isporcheny_os']:              # чернила совпали, но стена ушла от осей против вектора агента — форма испорчена, не «на месте»
            stat, d_itog = 'isporchena', 0.0
        if fm is not None and st['id'] in fm['isporcheny_os']:
            d_strogo = 0.0
        steny[st['id']] = {'dolya': round(d, 3), 'status': stat, 'L_px': round(st['L'], 1), 'forma_ugol': (fm or {}).get('steny', {}).get(st['id']),
                           'strogo_isporchena': fm is not None and (st['id'] in fm['isporcheny_os']), 'ugol_gt5': fm is not None and (st['id'] in fm['isporcheny'])}
        if vid.get('ograzhdenie'):
            steny[st['id']]['ograzhdenie'] = True
        if okno:
            steny[st['id']]['okno'] = okno
        if SB.vklyucheno(cfg):                                              # где граница — status; чем обозначена — element
            tonkaya = po_a and vid.get('ograzhdenie')
            steny[st['id']]['element'] = fon or ('okno' if okno else {'na_meste': 'ograzhdenie' if tonkaya else 'stena', 'mimo': 'net'}.get(stat, stat))
        Lw = st['L'] * n / max(1, int(st['L'] / R['shag_px']))
        sumL += Lw
        sumLon += Lw * d_itog
        sumLink += Lw * d
        sumLstrogo += Lw * d_strogo
    P_ = sumLon / sumL if sumL > 0 else 0.0
    P_ink = sumLink / sumL if sumL > 0 else 0.0
    # полнота: длинные структуры маски в раме (общей) — доля, лежащая в полосе допуска вокруг стен вектора
    H, Wd = g.shape
    if ref is None:
        pts = np.array([q for st in S for q in (st['p0'], st['p1'])])
        m_ = 4.0 * float(np.median([x['t_px'] for x in S]))
        ref = (int(max(pts[:, 0].min() - m_, 0)), int(max(pts[:, 1].min() - m_, 0)), int(min(pts[:, 0].max() + m_, Wd)), int(min(pts[:, 1].max() + m_, H)))
    x0, y0, x1, y1 = ref
    if struct is None:
        struct = struktura(g, maski, S, s, R, ref)
    band = np.zeros(struct.shape, np.uint8)
    for st in S:
        p0, p1 = (st['p0'] - [x0, y0]), (st['p1'] - [x0, y0])
        cv2.line(band, tuple(np.round(p0).astype(int)), tuple(np.round(p1).astype(int)), 1, int(max(2, round(st['t_px'] * (1 + 2 * R['dopusk_k_tolshchiny']) + R['dopusk_min_px']))))
    ns = int(struct.sum())
    R_ = float((struct & band.astype(bool)).sum() / ns) if ns else 0.0
    F = 2 * P_ * R_ / (P_ + R_) if (P_ + R_) > 0 else 0.0
    na = sum(1 for v_ in steny.values() if v_['status'] == 'na_meste')
    lst = {'P': round(P_, 3), 'R': round(R_, 3), 'F1': round(100 * F, 1), 'S': round(100 * P_, 1), 'S_chernila': round(100 * P_ink, 1), 'steny_na_meste': na, 'steny_vsego': len(steny)}
    if cfg.get('vkl_okno'):
        lst['steny_okno_poteryano'] = sum(1 for v_ in steny.values() if v_['status'] == 'okno_poteryano')
    if fm is not None:
        lst.update({'S_strogo': round(100 * (sumLstrogo / sumL if sumL > 0 else 0.0), 1), 'steny_isporcheny': sum(1 for v_ in steny.values() if v_['status'] == 'isporchena'),
                    'steny_strogo': sum(1 for v_ in steny.values() if v_.get('strogo_isporchena')), 'komnat_isporcheno_strogo': len(fm['komnaty_isporcheny']), 'komnat_vsego': len(fm['komnaty']),
                    'obshchij_povorot': fm['obshchij_povorot']})
    return {'steny': steny, 'ref': ref, 'forma': fm, 'list': lst}
