"""Подтяжка стен плана агента к линиям листа — после чтения, до показа (T-20261130-podtyazhka-sten; план try-podtyazhka-sten-01 § 11, ответ советника 134,
слова владельца TG 2865–2867, 2873, 2876–2881). Ни одной верной стены не испортить.

Чистая функция: план, лист и привязку не меняет, на диск не пишет. Числа и выключатели — `rules/podtyazhka.json`.

  podtyanut(plan, g, fit, R=None, zamorozheny=()) → (план после, журнал)
    plan — plan.v1 (`opus/plan-clean.json` после правил, цифр человека и замера толщины); g — лист, серый uint8; fit — overlay/fit.json (или fit-ruki.json);
    zamorozheny — id стен, которые двигал человек (шаг Б `plan_ruki`): его цифры главнее, такие цепочки не трогаем.

Общая привязка листа (fit) не меняется — «не двигать весь чертёж, а стены по вероятностям» (TG 2877/2878): сдвиг только местный, по каждой стене.

Два правила, у каждого свой выключатель (оба ВЫКЛ — план тот же объект, журнал «выключено»):
  А (`vkl_a`) — «стена на пустой бумаге»: в окнах 0,3 м вдоль стены ближайшая к оси тёмная линия (край пары — вся пара), середины окон → прямая; двигаем, только если на старом
      месте пусто (< 0,30 оси на чернилах), на новом — линия (≥ 0,80, прирост ≥ 0,30); вторая сильная линия рядом — «неоднозначно», не двигаем.
  Б (`vkl_b`) — «ось на краю толстой полосы → к её середине» (ADR-0497 «обмер по осям»): только стены с `thickness_px_ok` замера `tolshchina.py` (rab-35): его нарезка, окна,
      вид стены (залитая/серая/контур/штриховка — у штриховки промежутки уже замкнуты) и толщина t.
      • КРИВАЯ «насколько похоже на стену» по сдвигу поперёк (TG 2876): средний тёмный профиль сечений; для сдвига x — средняя темнота в полосе шириной t с центром x
        минус темнота у её краёв (по `b_kraj_dolya`·t с каждой стороны). Положение — пик кривой (в пределах ±(t/2 + запас)), УВЕРЕННОСТЬ (0–1) =
        (пик − второй пик) / (пик − фон): второй пик — лучший другой максимум кривой дальше полтолщины от главного (поиск ±(t + запас)); нет его — фон.
        Двигаем только при уверенности ≥ `b_uverennost_min`; второй пик почти как главный (≥ `b_dva_pika`) — «вторая линия рядом», не двигаем.
      • Ещё два варианта новой оси — для мерки (гипотеза владельца TG 2873 «разбить на отрезки, подвинуть, выровнять»): по КАЖДОМУ сечению середина полосы (края по полуспаду,
        ширина ≈ t ±30 % — выбор по ширине, ответ 134 п. 4); «celikom» — медиана середин; «secheniya» — устойчивая прямая (RANSAC), перенос — её значение в середине стены.
        Разброс середин вокруг прямой — признак выгнутой страницы (`gnutaya`, в журнал; ломаную не строим). Положение берётся по `rezhim_b`.
      • 3 см ≤ |сдвиг| ≤ t/2 + запас. Ворот «на старом месте пусто» у Б нет.
  Б-вида (`vkl_b_vida`, при `vkl_b`; план § 12, ответ 138) — стены БЕЗ ok: толщина T вида листа (наружные / внутренние) — пик суммы кривых всех стен вида
      (полоса, накрывающая ось; формы «ящик» и «две грани»), положение — `krivaya` с T на профиле стены, уверенность 1 − второй пик / главный,
      предел сдвига min(T/2 + запас, 0,75·T); T вне пределов вида или спорит с медианой ok-стен — не применяем; в цепочке с ok-стеной стена вида идёт за ней.
  Б-полоса (`vkl_b_polosa`, при `vkl_b`; T-20261201-razmytaya-polosa, владелец TG 2941–2960) — МЕЛКИЙ лист (< `min_masshtab_px_cm`): лист увеличивается как для модели
      (`uvelich.for_model`, привязка × k), стенам без ok — ближайшая к оси Клода полоса, которая идёт как его стена (`polosa.py`: угол, длина самой полосы, изломы,
      толщина ±60 %, сторож «полоса не пересекает другую»); предел как у вида; стены с ok на мелком листе — «лист мелкий», как было; ветка вида на таком листе не работает.
ШАГ 0 (`vkl_shag0`, свой выключатель; владелец TG 2967/2971/2980, ADR-0527 «весь план → по стенам») — ДО всех веток: весь план закреплён, одно совмещение с листом
      (сдвиг, масштаб, поворот) по серединам полос (`sovmeshchenie.py`, сторож: согласие, поворот, масштаб, остаток); стены не двигаются, принятая привязка — для шага 1
      (журнал 'shag0', в нём 'fit'); не принят — привязка прежняя.
Все — только ПАРАЛЛЕЛЬНЫЙ перенос (без доворота). Дальше общее:
  • цепочка соосных стен (концы стык в стык, угол < 3°) — одно целое: цели измеренных кусков (и «на месте») в пределах 3 см → вся цепочка на медиану; иначе не двигаем;
  • ПОРЯДОК (TG 2880/2881): цепочки по убыванию уверенности; принятая закрепляется, следующая переносится уже по плану с закреплёнными соседями —
    `steny/hold_b.hold_fit` (стык — по пересечению осей, соседи держат свою линию, вершины комнат и проёмы едут со стеной) → `check_all` зелёная →
    чернила в коридоре стены (полтолщины + 4 px) не меньше, чем до (−0,02) → судья площадей. Иначе отказ этой цепочки;
  • СВЕРКА ФОРМЫ с исходным планом агента в конце: те же стены и соседства (`check_all` исходный → итог), направление каждой стены не изменилось (прямые углы прямые, косые
    в допуске), ни одна стена не ушла поперёк дальше своего предела (Б — t/2 + запас, А — `a_d_max_cm`, не двигавшиеся — 0), площади комнат с подписью не дальше от подписи,
    чем у агента (+0,1 м²). Не прошла — откат сдвига виновной цепочки (наименее уверенной), причина — в строке стены; перенос заново без неё.
  • судья площадей: площадь ВНУТРИ стен (контур минус полосы стен `try_sverka.wall_cut`, толщины `storozh_rules.json` p4 — один источник с ADR-0519) против подписи `area`.
Весь план мимо листа (доля стен ≤ 3 px < 0,40 или остаток > 7 px) — ни одной стены."""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'podtyazhka.json'
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
for _p in (str(HERE), str(HERE / 'steny')):
    if _p not in sys.path:
        sys.path.append(_p)
NE_IZMERENA = 'толщина не измерена (ok нет)'
NE_IZMERENA_VIDA = 'толщина не измерена, толщина вида листа не применена'


def load_rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def _privyazka():
    """общий сторож «план стянут в точку» из `steny/work/` (копия статуса наложения) — по пути файла: ту папку в sys.path не добавляем (там своя копия vetka_fit)."""
    spec = importlib.util.spec_from_file_location('podtyazhka_privyazka', str(HERE / 'steny' / 'work' / 'privyazka.py'))
    mod = importlib.util.module_from_spec(spec)
    wb, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = wb
    return mod


def vklyucheno(R: dict) -> tuple:
    """(А, Б): только булево true включает."""
    return R.get('vkl_a') is True, R.get('vkl_b') is True


def _cv2():
    import cv2
    return cv2


def _tl():
    import tolshchina as TL
    return TL


def _vf():
    import podgonka
    return podgonka._vf()


def _pl():
    import polosa
    return polosa


def _tch():
    import tochki
    return tochki


def _sp():
    import storozh_pachki
    return storozh_pachki


# ---------- общее ----------

def ink_dt(g):
    """расстояние до ближайших чернил (маска `vetka_fit.ink_mask` — та же, что у подгонки fit.json на /try)."""
    _sp().list_idet(g, sys._getframe(1).f_code.co_name)  # ≥ 50 разных листов в одном запуске — только Salad
    cv2 = _cv2()
    ink = _vf().ink_mask(g)
    return cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 3)


def share(dt, P0, P1, tol, skip_t):
    """доля точек отрезка P0–P1 (px; середина 5–95 %, шаг ≈ 2 px) с чернилами ближе tol; skip_t — [(t0, t1)] доли длины без счёта. Мало точек — None."""
    L = float(np.hypot(*(P1 - P0)))
    n = max(3, int(0.9 * L / 2))
    t = np.linspace(0.05, 0.95, n)
    keep = np.ones(n, bool)
    for a, b in skip_t:
        keep &= ~((t >= a) & (t <= b))
    if keep.sum() < 3:
        return None
    pts = P0 + (P1 - P0) * t[:, None]
    xi, yi = np.rint(pts[:, 0]).astype(int), np.rint(pts[:, 1]).astype(int)
    inb = (xi >= 0) & (xi < dt.shape[1]) & (yi >= 0) & (yi < dt.shape[0])
    ok = np.zeros(n, bool)
    ok[inb] = dt[yi[inb], xi[inb]] <= tol
    return float(ok[keep].mean())


def ves_mimo(fit: dict, R: dict) -> str | None:
    inl, res_ = fit.get('inliers_share_le_3px'), fit.get('residual_median_px')
    if inl is not None and inl < R['ves_mimo_dolya_min']:
        return 'весь план мимо листа'
    if res_ is not None and res_ > R['ves_mimo_ostatok_max_px']:
        return 'весь план мимо листа'
    return None


def nelzya_dvigat(fit: dict, g, R: dict) -> str | None:
    """Общий запрет шага 1 и пластилина (T-20261204-21, TG 4824/4826, 4846/4847): «мимо листа»; при `vkl_plastilin_ne_pri_mimo` — ещё и когда измерить нечем
    (у привязки нет чисел качества или маска чернил пуста по порогу самой подгонки, vetka_fit.EMPTY_INK_PX). ВЫКЛ — ровно ves_mimo."""
    why = ves_mimo(fit, R)
    if why or R.get('vkl_plastilin_ne_pri_mimo') is not True:
        return why
    if fit.get('inliers_share_le_3px') is None and fit.get('residual_median_px') is None:
        return 'измерить нечем: у привязки нет чисел качества'
    vf = _vf()
    if int(vf.ink_mask(g).sum()) < vf.EMPTY_INK_PX:
        return 'измерить нечем: чернил на листе почти нет'
    return None


def privyazka_ne_goditsya(plan, fit, ink, R) -> dict | None:
    """сторож привязки (директор 01.12, T-20261201-razmytaya-polosa; 015850/041610 — план 20 px в тёмном крае скана): None — годна; иначе {'prichina', числа}.
    (а) и (б) — «план стянут в точку»: общий сторож `steny/work/privyazka.py` (его же зовёт статус наложения, T-20261204-52);
    (в) рамка чернил уже `privyazka_ink_uzko` листа по стороне, а план по пропорциям в неё не ложится (сторона плана к другой больше чем втрое шире, чем у рамки чернил).
    ink — маска чернил листа (bool) или None — (в) не проверяется."""
    chisla, prichina, razmer = _privyazka().vyrozhdena(plan, fit, R)
    if chisla is None:
        return None
    if prichina:
        return dict(chisla, prichina=prichina)
    W, H = fit['sheet_px']
    pw, ph = razmer
    if ink is not None and ink.any():
        ys, xs = np.nonzero(ink)
        iw, ih = float(xs.max() - xs.min() + 1), float(ys.max() - ys.min() + 1)
        chisla['ink_ramka_px'] = [round(iw), round(ih)]
        for a, b, L_, pa, pb in ((iw, ih, W, pw, ph), (ih, iw, H, ph, pw)):
            if a < R['privyazka_ink_uzko'] * L_ and pa / max(pb, 1e-6) > 3.0 * a / max(b, 1e-6):
                return dict(chisla, prichina='чернила — узкая полоса %d×%d px (край скана?), план в неё не ложится' % (round(iw), round(ih)))
    return None


def d_min(R, s):
    """меньше этого не двигаем: 3 см, но не меньше 2 px листа (на мелком листе 1–2 px — шум замера: перегородка «на месте» уезжала на 3 см при 0,5 px/см)."""
    return max(R['d_min_cm'], R['d_min_px'] / s)


def _level_geom(lv, k):
    walls = lv.get('walls') or []
    ids = {w.get('id'): j for j, w in enumerate(walls)}
    wcm = [(np.array([w['from'][0] * k, w['from'][1] * k], float), np.array([w['to'][0] * k, w['to'][1] * k], float)) for w in walls]
    opens = {}
    for o in lv.get('openings') or []:
        j = ids.get(o.get('wall'))
        if j is not None and o.get('offset') is not None and o.get('width') is not None:
            opens.setdefault(j, []).append((float(o['offset']) * k, float(o['width']) * k))
    return walls, wcm, opens


class Stena:
    """геометрия одной стены в пикселях листа: pa, pb, s (px/см), sign (+1: смещение по нормали полосы `poloska` = по нормали плана), vpx."""

    def __init__(self, topx, s, A, B):
        self.A, self.B = A, B
        self.L = float(np.hypot(*(B - A)))
        self.u = (B - A) / max(self.L, 1e-9)
        self.nrm = np.array([-self.u[1], self.u[0]])
        P = topx([A, B])
        self.pa, self.pb, self.s = P[0], P[1], s
        self.Lpx = float(np.hypot(*(self.pb - self.pa)))
        upx = (self.pb - self.pa) / max(self.Lpx, 1e-9)
        self.vpx = np.array([-upx[1], upx[0]])
        q = topx([A, A + self.nrm * 10.0])
        self.sign = 1.0 if float((q[1] - q[0]) @ self.vpx) >= 0 else -1.0

    def cm(self, c_px):
        """смещение поперёк полосы (px) → сдвиг по нормали плана (см)."""
        return self.sign * c_px / self.s

    def px_line(self, d_cm):
        """концы оси в пикселях после параллельного сдвига на d_cm по нормали плана."""
        c = self.sign * d_cm * self.s
        return self.pa + self.vpx * c, self.pb + self.vpx * c


def _valid(S_inside, bad_m, s):
    valid = S_inside.copy()
    for lo, hi in bad_m:
        valid[max(0, int(math.floor(lo * 100 * s))):max(0, int(math.ceil(hi * 100 * s)))] = False
    return valid


# ---------- А: стена на пустой бумаге ----------

def _okno_a(Sw, half, s, kind, R):
    """окно (строки — поперёк, half — ось) → {'c','w','vid','amb'} или None (полосы нет). Полоса — ближайшая к оси линия; если она край пары — пара целиком."""
    TL, vf = _tl(), _vf()
    paper = float(np.percentile(Sw, 95))
    D = np.clip(paper - Sw, 0, None)
    Pm = D.mean(1)
    win = int(round(R['a_poisk_cm'] * s))
    lo_i, hi_i = max(0, half - win), min(len(Pm) - 1, half + win)
    if Pm[lo_i:hi_i + 1].max() < R['a_min_kontrast']:
        return None
    Dmax = float(Pm[lo_i:hi_i + 1].max())
    Pn = TL._smooth3(Pm / Dmax)
    col = Sw.mean(1)
    level = paper - 0.5 * Dmax
    runs = []
    for a, b in TL._runs(Pn >= 0.5):
        lo, hi = TL._cross_lo(col, a, level), TL._cross_hi(col, b, level)
        if lo is None or hi is None:
            continue
        c = (lo + hi) / 2.0
        if abs(c - half) > win:
            continue
        runs.append({'lo': lo, 'hi': hi, 'c': c, 'pk': float(Pn[a:b + 1].max())})
    if not runs:
        return None
    runs.sort(key=lambda r: r['c'])
    pair_max = (vf.PAIR_EXT_CM if kind == 'exterior' else vf.PAIR_INT_CM) * s
    opts = []
    for i, r in enumerate(runs):
        opts.append(('один', r['lo'], r['hi'], [i]))
        if i + 1 < len(runs):
            r2 = runs[i + 1]
            if r2['lo'] - r['hi'] >= 2 and r2['hi'] - r['lo'] <= pair_max and min(r['pk'], r2['pk']) >= 0.6 * max(r['pk'], r2['pk']):
                inner = Pn[int(math.ceil(r['hi'])):int(math.floor(r2['lo'])) + 1]
                if inner.size and float(inner.max()) < 0.35:
                    opts.append(('пара', r['lo'], r2['hi'], [i, i + 1]))
    singles = [o for o in opts if o[0] == 'один']
    on_line = [o for o in singles if o[1] - 1 <= half <= o[2] + 1]
    if on_line:
        o = on_line[0]
        used, inside = set(o[3]), True
    else:
        o = min(singles, key=lambda o: abs((o[1] + o[2]) / 2 - half))
        pairs = [p for p in opts if p[0] == 'пара' and o[3][0] in p[3]]
        if len(pairs) == 1:
            o = pairs[0]
        elif len(pairs) == 2:
            return {'c': 0.0, 'w': 0.0, 'vid': 'неясно', 'amb': True}
        used, inside = set(o[3]), False
    others = [r for j, r in enumerate(runs) if j not in used and r['pk'] >= R['a_vtoraya_liniya']]
    return {'c': (o[1] + o[2]) / 2.0 - half, 'w': o[2] - o[1], 'vid': o[0], 'amb': bool(others) and not inside}


def _pryamaya(items, Lpx):
    """items [(вес, x, c)] → (cA, cB, остаток p90−p10, угол°, c в середине) — взвешенный МНК."""
    w = np.array([t[0] for t in items], float)
    x = np.array([t[1] for t in items], float)
    c = np.array([t[2] for t in items], float)
    xm, cm = float((w * x).sum() / w.sum()), float((w * c).sum() / w.sum())
    den = float((w * (x - xm) ** 2).sum())
    k = float((w * (x - xm) * (c - cm)).sum() / den) if den > 1e-9 else 0.0
    res = c - (cm + k * (x - xm))
    sp = float(np.percentile(res, 90) - np.percentile(res, 10)) if len(res) > 1 else 0.0
    return cm + k * (0 - xm), cm + k * (Lpx - xm), sp, math.degrees(math.atan(k)), cm + k * (Lpx / 2 - xm)


def predlozhenie_a(g, dt, st: Stena, bad_m, kind, R):
    """→ {'reshenie': 'dvigat'|'na_meste'|'net', 'prichina', 'd_cm', 'uv', ...}"""
    TL, vf = _tl(), _vf()
    s = st.s
    if s < R['min_masshtab_px_cm']:
        return {'reshenie': 'net', 'prichina': 'лист мелкий'}
    half = max(12, int(round(R['a_polosa_cm'] * s)))
    r = TL.poloska(g, st.pa, st.pb, half)
    if r is None:
        return {'reshenie': 'net', 'prichina': 'коротка'}
    S, inside = r
    valid = _valid(inside, bad_m, s)
    win = max(12, int(round(R['a_okno_m'] * 100 * s)))
    wins = []
    for ra, rb in TL._runs(valid):
        a = ra
        while rb - a + 1 >= 8:
            b = min(rb, a + win - 1)
            if rb - b < win // 2:
                b = rb
            wins.append((b - a + 1, (a + b) / 2.0, _okno_a(S[:, a:b + 1], half, s, kind, R)))
            a = b + 1
    if len(wins) < R['a_min_okon']:
        return {'reshenie': 'net', 'prichina': 'мало свободных окон'}
    tot = sum(wl for wl, _, _ in wins)
    found = [(wl, x, wb) for wl, x, wb in wins if wb and not wb['amb']]
    amb = sum(wl for wl, _, wb in wins if wb and wb['amb']) / tot
    fs = sum(wl for wl, _, _ in found) / tot
    if amb >= R['a_neodnoznachno_max']:
        return {'reshenie': 'net', 'prichina': 'вторая линия рядом'}
    if fs < R['a_najdeno_min'] or len(found) < R['a_min_okon']:
        return {'reshenie': 'net', 'prichina': 'линия найдена в малой доле окон'}
    cA, cB, sp, ang, cmid = _pryamaya([(wl, x, wb['c']) for wl, x, wb in found], st.Lpx)
    ws = np.array([wb['w'] for _, _, wb in found])
    vids = [wb['vid'] for _, _, wb in found]
    # вид — по правилу, не по порядку множества: больше окон, при равенстве больше их суммарная длина, потом имя
    vid = max(set(vids), key=lambda v: (vids.count(v), sum(wl for wl, _, wb in found if wb['vid'] == v), v))
    d = st.cm(cmid)
    o = {'d_cm': round(d, 1), 'dA_cm': round(st.cm(cA), 1), 'dB_cm': round(st.cm(cB), 1), 'ugol': round(ang, 2), 'ostatok_cm': round(sp / s, 1)}
    if max(abs(st.cm(cA)), abs(st.cm(cB))) < d_min(R, s):
        return dict(o, reshenie='na_meste', prichina='на месте')
    if sp > max(R['a_ostatok_px'], R['a_ostatok_cm'] * s):
        return dict(o, reshenie='net', prichina='середины не на прямой')
    if abs(ang) > R['dovorot_max_grad']:
        return dict(o, reshenie='net', prichina='нужен доворот')
    if abs(d) > R['a_d_max_cm']:
        return dict(o, reshenie='net', prichina='сдвиг больше предела')
    skip_t = [(max(0.0, lo * 100 / st.L), min(1.0, hi * 100 / st.L)) for lo, hi in bad_m]
    tol = vf.TOL_MIN + 1.0
    before = share(dt, st.pa, st.pb, tol, skip_t)
    p0, p1 = st.px_line(d)
    after = share(dt, p0, p1, tol if vid == 'один' else max(tol, float(np.median(ws)) / 2.0 + 1.0), skip_t)
    o.update({'do': None if before is None else round(before, 2), 'posle': None if after is None else round(after, 2)})
    if before is None or after is None:
        return dict(o, reshenie='net', prichina='доля не считается (проёмы)')
    if before >= R['a_staroe_max']:
        return dict(o, reshenie='net', prichina='на старом месте чернила')
    if after < R['a_novoe_min'] or after - before < R['a_prirost_min']:
        return dict(o, reshenie='net', prichina='на новом месте линия слабая')
    return dict(o, reshenie='dvigat', prichina='А: с пустого места на линию', uv=round(after - before, 2), predel_cm=R['a_d_max_cm'])


# ---------- Б: ось к середине полосы ----------

def _krai_zalivka(col, level, half, tol):
    """как `tolshchina._width_filled`, но → (lo, hi) тёмного куска у оси (подпиксельно) или None."""
    TL = _tl()
    best = None
    for a, b in TL._runs(col < level):
        ov = min(b, half + tol) - max(a, half - tol)
        if ov >= 0 and (best is None or ov > best[0]):
            best = (ov, a, b)
    if best is None:
        return None
    lo, hi = TL._cross_lo(col, best[1], level), TL._cross_hi(col, best[2], level)
    return None if lo is None or hi is None else (lo, hi)


def _krai_kontur(col, level, half, tol, min_gap, max_sp):
    """как `tolshchina._width_kontur`, но → (lo, hi) наружных краёв пары линий или None."""
    TL = _tl()
    runs = TL._runs(col < level)
    best = None
    for i, (a1, b1) in enumerate(runs):
        for a2, b2 in runs[i + 1:]:
            if a2 - b1 - 1 < min_gap:
                continue
            lo, hi = TL._cross_lo(col, a1, level), TL._cross_hi(col, b2, level)
            if lo is None or hi is None or hi - lo > max_sp:
                continue
            if abs((lo + hi) / 2.0 - half) > tol or float(np.mean(col[b1 + 1:a2] > level)) < 0.8:
                continue
            key = (abs((lo + hi) / 2.0 - half), hi - lo)
            if best is None or key < best[0]:
                best = (key, lo, hi)
    return None if best is None else (best[1], best[2])


def zamer_b(g, st: Stena, bad_m, vid, t_px, TC, R):
    """Нарезка, окна и вид окна — как `tolshchina.izmerit_stenu` (окна ≈ 0,5 м, `opredelit_vid`; у штриховки промежутки замкнуты). Берутся окна вида стены.
    → (сечения [(x вдоль px, c поперёк px от оси, ширина px)], средний тёмный профиль D поперёк или None, half, темнота стены Dp — медиана окон)."""
    TL = _tl()
    s = st.s
    half = max(8, int(round(TC['strip_half_m'] * 100 * s)))
    r = TL.poloska(g, st.pa, st.pb, half)
    if r is None:
        return [], None, half
    S, inside = r
    valid = _valid(inside, bad_m, s)
    win = max(24, int(round(TC['window_m'] * 100 * s)))
    step = max(1, int(round(TC['section_step_m'] * 100 * s)))
    sec, Dsum, ncol, dps = [], np.zeros(S.shape[0]), 0, []
    for ra, rb in TL._runs(valid):
        a = ra
        while rb - a + 1 >= 16:
            b = min(rb, a + win - 1)
            if rb - b < 12:
                b = rb
            info = TL.opredelit_vid(S[:, a:b + 1], np.ones(b - a + 1, bool), s, TC)
            if info.get('vid') == vid:
                S2, level, tol = info['S2'], info['paper'] - 0.5 * info['Dp'], info['tol']
                Dsum += np.clip(info['paper'] - S2, 0, None).sum(1)
                ncol += S2.shape[1]
                dps.append(float(info['Dp']))
                for j in range(0, b - a + 1, step):
                    col = S2[:, j]
                    e = (_krai_kontur(col, level, half, tol, TC['contour_min_gap_px'], 0.8 * 100 * s) if vid == 'kontur'
                         else _krai_zalivka(col, level, half, tol))
                    if e is None:
                        continue
                    w = e[1] - e[0]
                    if abs(w - t_px) <= R['b_shirina_dopusk'] * t_px:
                        sec.append((a + j + 0.5, (e[0] + e[1]) / 2.0 - half, w))
            a = b + 1
    return sec, (Dsum / ncol if ncol else None), half, (float(np.median(dps)) if dps else 0.0)


def krivaya(D, half, t_px, zapas_px, vid, Dk, R):
    """Кривая «насколько похоже на стену» по сдвигу x поперёк (px от оси) — образец стены толщиной t против среднего тёмного профиля D (фон бумаги = 0):
      залитая / серая / штриховка — средняя темнота в полосе [x − t/2, x + t/2] минус темнота у её краёв (по `b_kraj_dolya`·t с каждой стороны);
      контур — слабейшая из двух линий на краях x ± t/2 (окно ± `b_pero_dolya`·t) минус темнота между ними и снаружи.
    Положение — пик в пределах ±(t/2 + запас) (подпиксельно — парабола). Уверенность (0–1) = (пик − max(второй пик, фон 0)) / Dk, где Dk — темнота самой
    стены (пик идеальной стены этой толщины): полоса не той ширины (толщина замерена неверно, линия-обманка рядом) даёт низкий пик и низкую уверенность.
    Второй пик — строгий местный максимум дальше полтолщины от главного (поиск ±(t + запас)). → (xs, кривая, x пика, уверенность, второй пик / главный)."""
    n = len(D)
    F = np.concatenate([[0.0], np.cumsum(D)])
    grid = np.arange(n + 1, dtype=float)

    def mean(a, b):
        a, b = min(max(a, 0.0), float(n)), min(max(b, 0.0), float(n))
        return (np.interp(b, grid, F) - np.interp(a, grid, F)) / (b - a) if b - a > 1e-6 else 0.0

    def pik(a, b):
        a, b = max(0, int(math.floor(a))), min(n - 1, int(math.ceil(b)))
        return float(D[a:b + 1].max()) if b >= a else 0.0
    m = max(2.0, R['b_kraj_dolya'] * t_px)
    w = max(1.5, R['b_pero_dolya'] * t_px)
    rng = int(math.ceil(t_px + zapas_px))
    xs = np.arange(-rng, rng + 1, dtype=float)
    sc = []
    for x in xs:
        lo, hi = half + x - t_px / 2, half + x + t_px / 2
        if vid == 'kontur':
            sc.append(min(pik(lo - w, lo + w), pik(hi - w, hi + w)) - max(mean(lo + w, hi - w), 0.5 * (mean(lo - w - m, lo - w) + mean(hi + w, hi + w + m))))
        else:
            sc.append(mean(lo, hi) - 0.5 * (mean(lo - m, lo) + mean(hi, hi + m)))
    sc = np.array(sc)
    lim = t_px / 2 + zapas_px
    sel = np.where(np.abs(xs) <= lim)[0]
    i1 = int(sel[np.argmax(sc[sel])])
    x1 = float(xs[i1])
    if 0 < i1 < len(sc) - 1:
        y0, y1, y2 = sc[i1 - 1], sc[i1], sc[i1 + 1]
        den = y0 - 2 * y1 + y2
        if abs(den) > 1e-9:
            x1 += float(np.clip(0.5 * (y0 - y2) / den, -0.5, 0.5))
    P1 = float(sc[i1])
    if P1 <= 0:
        return xs, sc, x1, 0.0, 1.0
    sep = max(t_px / 2.0, 3.0)
    loc = [i for i in range(1, len(sc) - 1) if sc[i] >= sc[i - 1] and sc[i] >= sc[i + 1] and (sc[i] > sc[i - 1] or sc[i] > sc[i + 1])
           and abs(xs[i] - xs[i1]) >= sep]
    P2 = max([float(sc[i]) for i in loc] + [0.0])
    return xs, sc, x1, float(np.clip((P1 - P2) / max(Dk, P1, 1e-9), 0.0, 1.0)), P2 / P1


def ustojchivaya_pryamaya(x, c, tol, iters, seed=0):
    """RANSAC: прямая c = k·x + b по большинству точек (в пределах tol), затем МНК по своим. → (k, b, маска своих)."""
    x, c = np.asarray(x, float), np.asarray(c, float)
    n = len(x)
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(iters):
        i, j = rng.choice(n, 2, replace=False)
        if abs(x[j] - x[i]) < 1e-6:
            continue
        k = (c[j] - c[i]) / (x[j] - x[i])
        m = np.abs(c - (c[i] + k * (x - x[i]))) <= tol
        if best is None or m.sum() > best.sum():
            best = m
    if best is None or best.sum() < 2:
        best = np.abs(c - np.median(c)) <= tol
    k, b = 0.0, float(np.median(c))
    for _ in range(2):
        if best.sum() >= 2 and np.ptp(x[best]) > 1e-6:
            k, b = (float(v) for v in np.polyfit(x[best], c[best], 1))
        best = np.abs(c - (k * x + b)) <= tol
    return k, b, best


def tolshchina_vida(walls):
    """{наружная?: медиана thickness_px (м) стен с ok этого вида} — только если таких стен ≥ 3 (как «толщина листа» tolshchina, ответ 133 § 1)."""
    v = {}
    for w in walls:
        if w.get('thickness_px_ok') is True and w.get('thickness_px'):
            v.setdefault(w.get('kind') == 'exterior', []).append(float(w['thickness_px']))
    return {kx: float(np.median(x)) for kx, x in v.items() if len(x) >= 3}


def predlozhenie_b(g, st: Stena, bad_m, w: dict, TC, R, t_vida=None):
    """→ {'reshenie', 'prichina', 'd_cm', 'uv', 'varianty': {kriv, celikom, secheniya}, 'gnutaya', 'razbros_cm', ...} — все варианты считаются, решение по `rezhim_b`.
    t_vida — медиана толщины стен того же вида на листе (м): толщина этой стены дальше ±`b_tolshchina_vida_dopusk` → замер склеил стену с соседней линией, не двигаем."""
    s = st.s
    if w.get('thickness_px_ok') is not True or not w.get('thickness_px') or not w.get('thickness_px_vid'):
        return {'reshenie': 'net', 'prichina': NE_IZMERENA}
    if s < R['min_masshtab_px_cm']:
        return {'reshenie': 'net', 'prichina': 'лист мелкий'}
    if t_vida and abs(float(w['thickness_px']) - t_vida) > R['b_tolshchina_vida_dopusk'] * t_vida:
        return {'reshenie': 'net', 'prichina': 'толщина не как у стен того же вида', 't_cm': round(float(w['thickness_px']) * 100, 1), 't_vida_cm': round(t_vida * 100, 1)}
    t_cm = float(w['thickness_px']) * 100.0
    t_px = t_cm * s
    zapas_px = R['b_zapas_cm'] * s
    sec, D, half, Dk = zamer_b(g, st, bad_m, w['thickness_px_vid'], t_px, TC, R)
    if D is None:
        return {'reshenie': 'net', 'prichina': 'нет окон вида стены'}
    _xs, _sc, xk, uv, p2 = krivaya(D, half, t_px, zapas_px, w['thickness_px_vid'], Dk, R)
    var = {'kriv': round(float(st.cm(xk)), 1)}
    o = {'t_cm': round(t_cm, 1), 'uv': round(uv, 3), 'vtoroj_pik': round(p2, 2), 'sechenij': len(sec)}
    if len(sec) >= R['b_min_sechenij']:
        x = np.array([q[0] for q in sec])
        c = np.array([q[1] for q in sec])
        tol = max(R['b_svoi_px'], R['b_svoi_cm'] * s)
        med = float(np.median(c))
        var['celikom'] = round(st.cm(med), 1)
        k, b, m1 = ustojchivaya_pryamaya(x, c, tol, R['b_ransac_iter'])
        res = c - (k * x + b)
        razbros = float(np.percentile(res, 90) - np.percentile(res, 10)) / s
        var['secheniya'] = round(st.cm(k * st.Lpx / 2.0 + b), 1)
        o.update({'svoih': round(float(m1.mean()), 2), 'ugol_sechenij': round(math.degrees(math.atan(k)), 2), 'razbros_cm': round(razbros, 1),
                  'gnutaya': bool(razbros > R['b_gnutaya_cm'] or m1.mean() < R['b_gnutaya_svoih'])})
    o['varianty'] = var
    rezhim = R.get('rezhim_b', 'kriv')
    if rezhim not in var:
        return dict(o, reshenie='net', prichina='мало сечений шириной ≈ толщине')
    d = var[rezhim]
    o['d_cm'] = d
    if uv < R['b_uverennost_min']:
        return dict(o, reshenie='net', prichina='вторая линия рядом' if p2 >= R['b_dva_pika'] else 'уверенность мала')
    if rezhim == 'secheniya' and (o.get('svoih', 0) < R['b_svoih_min'] or abs(o.get('ugol_sechenij', 0)) > R['dovorot_max_grad']):
        return dict(o, reshenie='net', prichina='середины сечений не согласны')
    if R.get('b_soglasie_nuzhno') and 'secheniya' not in var:
        return dict(o, reshenie='net', prichina='мало сечений шириной ≈ толщине')
    if R.get('b_soglasie_nuzhno') and abs(var['kriv'] - var['secheniya']) > max(R['b_soglasie_cm'], R['b_soglasie_px'] / s):
        return dict(o, reshenie='net', prichina='кривая и сечения не согласны')
    if abs(d) < d_min(R, s):
        return dict(o, reshenie='na_meste', prichina='на месте')
    if abs(d) > t_cm / 2.0 + R['b_zapas_cm']:
        return dict(o, reshenie='net', prichina='сдвиг больше полтолщины + запас')
    return dict(o, reshenie='dvigat', prichina='Б: к середине полосы', predel_cm=round(t_cm / 2.0 + R['b_zapas_cm'], 1))


# ---------- Б-вида: толщина ВИДА листа для стен без ok (план § 12, ответ советника 138, T-20261201-tolshchina-vida) ----------
# Стена без своего ok (короткая на фото, ось на грани толстой заштрихованной стены — замер видел «вторую линию») получает толщину T своего вида
# (наружные / внутренние) — сводно по профилям всех стен вида листа, и положение полосы этой ширины, НАКРЫВАЮЩЕЙ ось. Выключатель `vkl_b_vida` (работает при `vkl_b`).

VIDA_KLASS = 'на линии'


def profil_steny(g, st: Stena, bad_m, TC, R):
    """средний тёмный профиль поперёк стены (бумага = 0) по свободным столбцам; → (D, half, столбцов) или None (меньше `vida_min_stolbcov`).
    Усреднение по столбцам превращает штриховку в ровное серое между гранями — полоса «край + штриховка + край» видна целиком."""
    TL = _tl()
    s = st.s
    half = max(8, int(round(TC['strip_half_m'] * 100 * s)))
    r = TL.poloska(g, st.pa, st.pb, half)
    if r is None:
        return None
    S, inside = r
    valid = _valid(inside, bad_m, s)
    n = int(valid.sum())
    if n < R['vida_min_stolbcov']:
        return None
    Sv = S[:, valid]
    paper = float(np.percentile(Sv, TC['paper_percentile']))
    return np.clip(paper - Sv, 0, None).mean(1), half, n


def _pik(xs, sc, lim_px):
    """высота пика кривой в окне ±lim_px — только если это местный максимум ВСЕЙ кривой (кривая на краю окна ещё растёт — полоса, накрывающая ось,
    не здесь: настоящая середина дальше, а край окна лишь задевает её; синтетика «с грани на грань» T 25 сдвигала на 17,5 к краю окна). Иначе 0."""
    sel = np.where(np.abs(xs) <= lim_px)[0]
    if not len(sel):
        return 0.0
    i = int(sel[np.argmax(sc[sel])])
    if (i > 0 and sc[i - 1] > sc[i] + 1e-9) or (i < len(sc) - 1 and sc[i + 1] > sc[i] + 1e-9):
        return 0.0
    return float(sc[i])


def _plato(ys, i, dolya=0.99):
    """границы плоской вершины вокруг индекса i (значения ≥ dolya·ys[i], подряд) → (lo, hi). Образец «две грани» берёт пик пера в окне ±10 % толщины:
    у контура и штриховки вершина по толщине и по сдвигу плоская, первый максимум занижает толщину (синтетика: штриховка 45 → 37, контур 45 → 40)."""
    lvl = dolya * ys[i]
    lo, hi = i, i
    while lo > 0 and ys[lo - 1] >= lvl:
        lo -= 1
    while hi < len(ys) - 1 and ys[hi + 1] >= lvl:
        hi += 1
    return lo, hi


def _t_plato(c):
    """толщина-пик кривой стены {t: (v, форма)} — середина плоской вершины, снятая на сетку."""
    ts = sorted(c)
    ys = [c[t][0] for t in ts]
    i = int(np.argmax(ys))
    if ys[i] <= 0:
        return ts[i]
    lo, hi = _plato(ys, i)
    mid = (ts[lo] + ts[hi]) / 2.0
    return min(ts, key=lambda t: abs(t - mid))


def _R_vida(R):
    """правила для `krivaya` в ветке вида: свои края образца `vida_kraj_dolya` (у Б — `b_kraj_dolya`)."""
    return dict(R, b_kraj_dolya=R['vida_kraj_dolya'])


def krivye_po_t(D, half, s, R):
    """{t см: (пик / темнота стены, форма)} — лучшая полоса ширины t, накрывающая ось (центр в ±(t/2 + запас)), по сетке t; формы образца — как у `krivaya`:
    zalivka (ящик: залитая, серая, штриховка) и kontur (две грани: контур, двойная линия, края + штриховка). Пусто — линии нет."""
    Dk = float(D.max())
    if Dk < R['vida_min_kontrast']:
        return {}
    out = {}
    t = max(R['vida_t_min_cm'], R['vida_t_min_px'] / s)
    step = max(1.0, 1.0 / s)
    zp = R['b_zapas_cm'] * s
    Rv = _R_vida(R)
    while t <= R['vida_t_max_cm'] + 1e-6:
        best = (-1.0, None)
        for forma in ('zalivka', 'kontur'):
            xs, sc, _x, _u, _p = krivaya(D, half, t * s, zp, forma, Dk, Rv)
            v = _pik(xs, sc, t * s / 2 + zp) / Dk
            if v > best[0]:
                best = (v, forma)
        out[round(t, 1)] = best
        t += step
    return out


def tolshchina_vida_lista(krivye, ok_med, R):
    """krivye — {вид: [кривые стен]} (вид: 'exterior' | 'interior'); ok_med — {вид: медиана thickness_px ok-стен (м)} (только при ≥ 3 таких, `tolshchina_vida`).
    → {вид: {'t_cm', 'forma', 'za', 'vsego'} или {'ne_primenena': причина}}. T — пик суммы нормированных кривых стен вида; за — стены, чей свой пик в ±`vida_golos_dolya`·T.
    Не применяем: стен < `vida_min_sten`; T вне пределов вида или на краю сетки (склейка с тенью / рамкой листа); за < `vida_min_sten`;
    T спорит с медианой ok-стен вида дальше ±`vida_sverka_ok_dopusk` (ответ 138 п. 1б — тот же источник, что `tolshchina_lista`)."""
    res = {}
    for kd, cs in krivye.items():
        cs = [c for c in cs if c]
        if len(cs) < R['vida_min_sten']:
            res[kd] = {'ne_primenena': 'стен вида с линией %d < %d' % (len(cs), R['vida_min_sten'])}
            continue
        ts = sorted(set().union(*[c.keys() for c in cs]))
        tot = {t: (sum(max(c.get(t, (0.0, None))[0], 0.0) for c in cs), None) for t in ts}
        T = _t_plato(tot)
        lo, hi = R['vida_t_ext_cm'] if kd == 'exterior' else R['vida_t_int_cm']
        if not (lo <= T <= hi) or T >= R['vida_t_max_cm'] - R['vida_kraj_setki_cm']:
            res[kd] = {'ne_primenena': 'толщина вида %.1f см вне %g–%g или на краю сетки' % (T, lo, hi), 't_cm': T}
            continue
        za = sum(1 for c in cs if abs(_t_plato(c) - T) <= R['vida_golos_dolya'] * T)
        if za < R['vida_min_sten']:
            res[kd] = {'ne_primenena': 'за толщину вида %d из %d стен' % (za, len(cs)), 't_cm': T}
            continue
        m = ok_med.get(kd)
        if m and abs(T / 100.0 - m) > R['vida_sverka_ok_dopusk'] * m:
            res[kd] = {'ne_primenena': 'толщина вида %.1f см спорит с замеренными стенами %.1f см' % (T, m * 100), 't_cm': T}
            continue
        formy = Counter(c[T][1] for c in cs if T in c)
        res[kd] = {'t_cm': T, 'forma': formy.most_common(1)[0][0], 'za': za, 'vsego': len(cs)}
    return res


def _srednee(D, a, b):
    a, b = max(0, int(round(a))), min(len(D), int(round(b)))
    return float(D[a:b].mean()) if b > a else 0.0


def predel_vida(t_cm, R):
    """предел сдвига ветки вида (ответ 138 п. 3, решение директора): min(T/2 + запас, `vida_sdvig_dolya`·T) — с грани к середине (0,5·T) проходит,
    с грани на грань (≈ T) — нет ни при какой T."""
    return min(t_cm / 2.0 + R['b_zapas_cm'], R['vida_sdvig_dolya'] * t_cm)


def predlozhenie_b_vida(st: Stena, prof, vida: dict, R):
    """Стена без ok: положение полосы толщины вида T на её профиле. Уверенность = 1 − второй пик / главный (не на темноту грани: у штриховки серое внутри
    не даёт пику подняться — Воронеж w7–w14 0,15–0,49 при верной полосе). → строка как у `predlozhenie_b` + 'vida': True."""
    s = st.s
    if s < R['min_masshtab_px_cm']:
        return {'reshenie': 'net', 'prichina': 'лист мелкий'}
    if prof is None:
        return {'reshenie': 'net', 'prichina': 'вида: мало свободных столбцов'}
    D, half, n = prof
    T, forma = vida['t_cm'], vida['forma']
    Dk = float(D.max())
    o = {'vida': True, 't_cm': T, 'stolbcov': n}
    if Dk < R['vida_min_kontrast']:
        return dict(o, reshenie='net', prichina='вида: линии нет')
    zp = R['b_zapas_cm'] * s
    xs, sc, xk, _uv, p2 = krivaya(D, half, T * s, zp, forma, Dk, _R_vida(R))
    pik = _pik(xs, sc, T * s / 2 + zp) / Dk
    i1 = int(np.argmin(np.abs(xs - round(xk))))
    if pik > 0 and sc[i1] > 0:
        lo, hi = _plato(list(sc), i1)
        if hi > lo:
            xk = (xs[lo] + xs[hi]) / 2.0                            # середина плоской вершины (контур: перо шире 1 px)
    uv = max(0.0, 1.0 - p2) if pik > 0 else 0.0
    d = round(float(st.cm(xk)), 1)
    c0, h = half + float(xk), T * s / 2.0                        # перекос полосы (половины разной темноты) — только в журнал, для ночного счёта:
    a_, b_ = _srednee(D, c0 - h, c0), _srednee(D, c0, c0 + h)    # воротами на стенде режет ~150 верных контурных ради 3 ложных (01.12)
    asim = abs(a_ - b_) / max(a_, b_, 1e-9)
    o.update({'uv': round(uv, 3), 'vtoroj_pik': round(p2, 2), 'pik': round(pik, 2), 'asim': round(asim, 2), 'd_cm': d, 'varianty': {'kriv': d}})
    if pik < R['vida_pik_min']:
        return dict(o, reshenie='net', prichina='вида: полосы такой толщины нет')
    if uv < R['vida_uverennost_min']:
        return dict(o, reshenie='net', prichina='вида: вторая линия рядом' if p2 >= R['b_dva_pika'] else 'вида: уверенность мала')
    if abs(d) < d_min(R, s):
        return dict(o, reshenie='na_meste', prichina='на месте')
    lim = predel_vida(T, R)
    if abs(d) > lim:
        return dict(o, reshenie='net', prichina='вида: сдвиг больше предела')
    return dict(o, reshenie='dvigat', prichina='Б-вида: к середине полосы', predel_cm=round(lim, 1))


def tolshchina_agenta(prof, t_agent_cm, kind, ok_med, s, R):
    """Толщина вида на листе не нашлась (владелец TG 2908 «ближайшая стена аналогичной толщины с погрешностью»; ключ `vida_t_agent`): T — по профилю САМОЙ
    стены, но только в ±`vida_t_agent_dopusk` от толщины стены у агента. → {'t_cm', 'forma'} или {'ne_primenena': причина}.
    Не применяем: у агента толщины нет; пик стены на краю окна допуска (полоса листа другой ширины — агент ошибся толщиной); T вне пределов вида;
    T спорит с медианой ok-стен вида (как правка 138 п. 1б)."""
    if prof is None:
        return {'ne_primenena': 'мало свободных столбцов'}
    if not t_agent_cm or t_agent_cm <= 0:
        return {'ne_primenena': 'у агента нет толщины'}
    c = krivye_po_t(prof[0], prof[1], s, R)
    dp = R['vida_t_agent_dopusk']
    cc = {t: v for t, v in c.items() if (1 - dp) * t_agent_cm <= t <= (1 + dp) * t_agent_cm}
    if len(cc) < 3:
        return {'ne_primenena': 'толщина агента %.0f см вне сетки' % t_agent_cm}
    T = _t_plato(cc)
    ts = sorted(cc)
    if cc[T][0] <= 0 or T in (ts[0], ts[-1]):
        return {'ne_primenena': 'полоса листа не той толщины, что у агента (%.0f см)' % t_agent_cm, 't_cm': T}
    lo, hi = R['vida_t_ext_cm'] if kind == 'exterior' else R['vida_t_int_cm']
    if not (lo <= T <= hi):
        return {'ne_primenena': 'толщина %.1f см вне %g–%g' % (T, lo, hi), 't_cm': T}
    m = ok_med.get(kind)
    if m and abs(T / 100.0 - m) > R['vida_sverka_ok_dopusk'] * m:
        return {'ne_primenena': 'толщина %.1f см спорит с замеренными стенами %.1f см' % (T, m * 100), 't_cm': T}
    return {'t_cm': T, 'forma': cc[T][1]}


# ---------- цепочки соосных стен ----------

def cepochki(wcm, R):
    """[[индексы]] — стены, соединённые конец в конец на одной прямой (угол < cep_ugol, конец к концу и поперёк ≤ cep_zazor_cm)."""
    n = len(wcm)
    par = list(range(n))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    sn = math.sin(math.radians(R['cep_ugol_grad']))
    sn_iz = math.sin(math.radians(R.get('cep_izlom_grad') or 0.0))
    for i in range(n):
        A, B = wcm[i]
        Li = float(np.hypot(*(B - A)))
        if Li < 1e-6:
            continue
        ui = (B - A) / Li
        ni = np.array([-ui[1], ui[0]])
        for j in range(i + 1, n):
            C, D = wcm[j]
            Lj = float(np.hypot(*(D - C)))
            if Lj < 1e-6:
                continue
            uj = (D - C) / Lj
            sx = abs(float(ui[0] * uj[1] - ui[1] * uj[0]))
            if (sx <= sn and max(abs(float((C - A) @ ni)), abs(float((D - A) @ ni))) <= R['cep_zazor_cm']
                    and min(float(np.hypot(*(p - q))) for p in (A, B) for q in (C, D)) <= R['cep_zazor_cm']):
                par[f(i)] = f(j)
            elif R.get('cep_izlom_grad') and sx <= sn_iz:
                # ломаная (`cep_izlom_grad`, Воронеж: изогнутая наружная стена у Клода — куски w7…w13 с изломом 1–5°, оси расходятся до 7,5 см): конец к концу
                # и излом мал — одна цепочка; едет одним вектором (`izlom_cepochki`), не сводится на одну прямую
                pq = min(((p, q, pf, qf) for p, pf in ((A, B), (B, A)) for q, qf in ((C, D), (D, C))), key=lambda z: float(np.hypot(*(z[0] - z[1]))))
                if float(np.hypot(*(pq[0] - pq[1]))) <= R['cep_zazor_cm'] and float(np.hypot(*(pq[2] - pq[3]))) >= max(Li, Lj):   # не сложены назад
                    par[f(i)] = f(j)
    groups = {}
    for i in range(n):
        groups.setdefault(f(i), []).append(i)
    return list(groups.values())


# ---------- судья площадей и сверка формы ----------

def _vnutri(plan, kk):
    """{(уровень, комната): (площадь внутри стен м², подпись м² | None, контур как строка)}."""
    import try_sverka as TS
    from shapely.geometry import Polygon
    SR = TS.storozh_rules()
    out = {}
    for li, lv in enumerate(plan.get('levels') or []):
        cut = TS.wall_cut({'levels': [lv]}, kk, SR)
        for ri, r in enumerate(lv.get('rooms') or []):
            pts = r.get('polygon') or []
            if len(pts) < 3:
                continue
            gm = Polygon([(float(x) * kk, float(y) * kk) for x, y in pts])
            gm = gm if gm.is_valid else gm.buffer(0)
            a = float((gm if cut is None else gm.difference(cut)).area)
            lab = float(r['area']) * kk * kk if isinstance(r.get('area'), (int, float)) and not isinstance(r.get('area'), bool) and r['area'] > 0 else None
            out[(li, ri)] = (a, lab, json.dumps(pts))
    return out


def sudya_ploshchadej(plan0, plan1, kk, slack):
    """→ [(уровень, комната, текст)] — комнаты с подписью, чей контур изменился и площадь внутри стен ушла от подписи дальше, чем была (+slack)."""
    a0, a1 = _vnutri(plan0, kk), _vnutri(plan1, kk)
    out = []
    for key, (s0, lab, poly0) in a0.items():
        if lab is None or key not in a1:
            continue
        s1, _l, poly1 = a1[key]
        if poly1 != poly0 and abs(s1 - lab) > abs(s0 - lab) + slack:
            out.append((key[0], key[1], '%.2f → %.2f м² при подписи %.2f' % (s0, s1, lab)))
    return out


def _napravleniya(plan, k):
    out = {}
    for li, lv in enumerate(plan.get('levels') or []):
        for w in lv.get('walls') or []:
            A, B = np.array(w['from'], float) * k, np.array(w['to'], float) * k
            out[(li, w.get('id'))] = (A, B)
    return out


def sverka_formy(plan0, plan1, k, predel, R, predel_ugol=None):
    """Сверка итога с исходным планом агента. predel — {(уровень, id): предел поперёк, см} у двигавшихся стен; predel_ugol — {(уровень, id): °} у повёрнутых по полосе (TG 3020/3033). → [(уровень, id | None, причина)]; пусто — сошлось."""
    import hold_b as HB
    bad = []
    chk = HB.check_all(plan0, plan1, k)
    if not chk['зелёная']:
        bad.append((None, None, 'соседства/контуры не как у агента'))
    W0, W1 = _napravleniya(plan0, k), _napravleniya(plan1, k)
    for key, (A0, B0) in W0.items():
        if key not in W1:
            bad.append((key[0], key[1], 'стена пропала'))
            continue
        A1, B1 = W1[key]
        L0 = float(np.hypot(*(B0 - A0)))
        if L0 < 1e-6:
            continue
        u0 = (B0 - A0) / L0
        L1 = float(np.hypot(*(B1 - A1)))
        if L1 < 1e-6:
            bad.append((key[0], key[1], 'стена схлопнулась'))
            continue
        u1 = (B1 - A1) / L1
        if abs(math.degrees(math.asin(max(-1.0, min(1.0, float(u0[0] * u1[1] - u0[1] * u1[0])))))) > R['forma_ugol_grad'] + (predel_ugol or {}).get(key, 0.0):
            bad.append((key[0], key[1], 'направление стены изменилось'))
        n0 = np.array([-u0[1], u0[0]])
        poperek = max(abs(float((A1 - A0) @ n0)), abs(float((B1 - A0) @ n0)))
        if poperek > predel.get(key, 0.0) + R['forma_poperek_dopusk_cm']:
            bad.append((key[0], key[1], 'ушла поперёк дальше предела'))
    for li, ri, txt in sudya_ploshchadej(plan0, plan1, k / 100.0, R['ploshchad_zapas_m2']):
        bad.append((li, ('komnata', ri), 'площадь ушла от подписи: ' + txt))
    return bad


def _obertka90(a):
    """угол направления стены (без знака стрелки) → [-90, 90)°."""
    return (float(a) + 90.0) % 180.0 - 90.0


def _obertka45(a):
    """отклонение от ближайшей кратной 90° → [-45, 45)°."""
    return (float(a) + 45.0) % 90.0 - 45.0


def _podobie(P0, P1):
    """МНК-подобие (один сдвиг, один поворот, один масштаб) точек P0 → P1 (N×2): (комплексный множитель a = масштаб·e^{iφ}, сдвиг t): z1 ≈ a·z0 + t."""
    z0, z1 = P0[:, 0] + 1j * P0[:, 1], P1[:, 0] + 1j * P1[:, 1]
    m0, m1 = z0.mean(), z1.mean()
    d0, d1 = z0 - m0, z1 - m1
    den = float((np.abs(d0) ** 2).sum())
    a = complex((np.conj(d0) * d1).sum() / den) if den > 1e-9 else 1.0 + 0j
    return a, m1 - a * m0


def strogo(R) -> bool:
    """`forma_strogo` (совет 275 § 4): env `FORMA_STROGO` 1/0 → ключ правил. Только булево true включает."""
    env = os.environ.get('FORMA_STROGO')
    return env == '1' if env in ('0', '1') else R.get('forma_strogo') is True


def _strogie_pary(ids, A0, B0, ang0, ang1, rel, R, ishod_grad):
    """строгая форма: угол между соседними (по стыку) и между параллельными/перпендикулярными стенами у Claude = после; мерка — в точках листа: поворот пары ×
    длина меньшей стены ≤ `forma_strogo_px`. Косые стены мерятся тоже. Пара, ставшая ровнее, — не искажение."""
    s, out = float(R['forma_strogo_s']), []
    L = [float(np.hypot(*(b - a))) for a, b in zip(A0, B0)]

    def do_otrezka(q, a, b):
        v = b - a
        t = max(0.0, min(1.0, float((q - a) @ v) / max(float(v @ v), 1e-9)))
        return float(np.hypot(*(q - a - t * v)))
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            if min(L[i], L[j]) <= 1e-6:
                continue
            para = abs(_obertka45(ang0[i] - ang0[j])) <= ishod_grad
            styk = min(do_otrezka(A0[i], A0[j], B0[j]), do_otrezka(B0[i], A0[j], B0[j]), do_otrezka(A0[j], A0[i], B0[i]), do_otrezka(B0[j], A0[i], B0[i])) <= float(R['forma_fasad_styk_cm'])
            if not (para or styk) or (para and abs(_obertka45(ang1[i] - ang1[j])) <= abs(_obertka45(ang0[i] - ang0[j]))):
                continue
            d = abs(_obertka90(rel[i] - rel[j]))
            if math.radians(d) * min(L[i], L[j]) * s > float(R['forma_strogo_px']):
                out.append((i, j, d))
    return out


def forma_iskazhenie(plan0, plan1, R, svoi_ugol=()):
    """Сохранилась ли форма плана (советник 143, владелец TG 3255: «не жёстко держать, но проверять искажения»). Чистая функция, план не меняет.
    Углы Клода — закон, места — гипотеза: общее подобие S (сдвиг, ОДИН поворот, ОДИН масштаб; МНК по концам всех стен, Клод → итог) — не искажение; искажение —
    что остаётся после S. 1) поворот каждой «ровной» стены за вычетом поворота S ≤ `forma_iskazh_ugol_grad` (ровная — стена, у которой у Клода есть параллельная
    или перпендикулярная пара в `forma_para_ishod_grad`; одинокая косая стена Клода — её законный поворот по полосе не мерим); 2) пары ровных стен, у Клода параллельных или
    перпендикулярных (≤ `forma_para_ishod_grad`), остаются такими с точностью `forma_iskazh_para_grad`; 3) фасад (`forma_fasad`): наружные стены одной линии
    фасада (соседи по стыку ≤ `forma_fasad_styk_cm`, или через одну стену излома) после S не расходятся поперёк больше `forma_fasad_cm` — стена с дверью и её
    соседи едут вместе. Остаток — RMS концов после S к диагонали плана — только в журнал.
    → {'ugly_narusheno': [{'uroven','tip':'stena'|'para','steny':[id…],'grad','vinovnye':[id по убыванию вины]}], 'fasad_narusheno': [{'uroven','steny','cm','vinovnye'}],
       'ostatok_rms_dolya', 'S': {'dx_cm','dy_cm','povorot_deg','masshtab'}, 'ugol_max_grad', 'para_max_grad', 'fasad_max_cm', 'sten', 'kosyh'}"""
    k = UNIT.get(plan0.get('units', 'cm'), 1.0)
    ugly, fasad, Ss = [], [], []
    ss_ost, n_ost, diag = 0.0, 0, 1.0
    u_max = p_max = f_max = 0.0
    n_st = n_kos = 0
    du, dp = float(R['forma_iskazh_ugol_grad']), float(R['forma_iskazh_para_grad'])
    for li, (lv0, lv1) in enumerate(zip(plan0.get('levels') or [], plan1.get('levels') or [])):
        w1 = {w.get('id'): w for w in lv1.get('walls') or []}
        ids, A0, B0, A1, B1 = [], [], [], [], []
        for w in lv0.get('walls') or []:
            v = w1.get(w.get('id'))
            if v is None or w.get('id') is None:
                continue
            ids.append(w['id'])
            A0.append(np.array(w['from'], float) * k)
            B0.append(np.array(w['to'], float) * k)
            A1.append(np.array(v['from'], float) * k)
            B1.append(np.array(v['to'], float) * k)
        if len(ids) < 2:
            continue
        P0, P1 = np.array(A0 + B0), np.array(A1 + B1)
        a, t = _podobie(P0, P1)
        th_s = math.degrees(math.atan2(a.imag, a.real))
        Ss.append({'dx_cm': round(float((P1 - P0).mean(axis=0)[0]), 2), 'dy_cm': round(float((P1 - P0).mean(axis=0)[1]), 2), 'povorot_deg': round(th_s, 3), 'masshtab': round(abs(a), 4)})
        Q = a * (P0[:, 0] + 1j * P0[:, 1]) + t
        r = np.hypot(Q.real - P1[:, 0], Q.imag - P1[:, 1])
        diag = max(float(np.hypot(*(P0.max(axis=0) - P0.min(axis=0)))), 1.0)
        ss_ost += float((r ** 2).sum())
        n_ost += len(r)
        vek = [b - c for b, c in zip(B0, A0)]
        ang0 = [math.degrees(math.atan2(d[1], d[0])) for d in vek]
        ang1 = [math.degrees(math.atan2(b[1] - c[1], b[0] - c[0])) for b, c in zip(B1, A1)]
        pary_k = {i for i in range(len(ids)) for j in range(len(ids)) if i != j and abs(_obertka45(ang0[i] - ang0[j])) <= float(R['forma_para_ishod_grad'])}   # у Клода есть параллельная/перпендикулярная пара
        rel, rovn = [], []
        for i in range(len(ids)):
            rel.append(_obertka90(_obertka90(ang1[i] - ang0[i]) - th_s))
            rovn.append(i in pary_k and float(np.hypot(*vek[i])) > 1e-6)
        n_st += len(ids)
        n_kos += len(ids) - sum(rovn)
        svoi = set(svoi_ugol or ())
        styk_s = float(R['forma_fasad_styk_cm'])
        for i in range(len(ids)):     # стена у стыка со «своей» косой (лесенка): её конец следует за угловой стеной — тоже не искажение
            if ids[i] not in svoi and any(ids[j] in svoi and min(float(np.hypot(*(p - q))) for p in (A0[i], B0[i]) for q in (A0[j], B0[j])) <= styk_s for j in range(len(ids)) if j != i):
                svoi.add(('u', ids[i]))
        svoi_i = {i for i in range(len(ids)) if ids[i] in svoi or ('u', ids[i]) in svoi}
        for i in range(len(ids)):
            if rovn[i]:
                u_max = max(u_max, abs(rel[i]))
                if R.get('forma_iskazh_stena') is True and abs(rel[i]) > du:         # по одной стене (директор 02.12: мера — отношения, по умолчанию ВЫКЛ)
                    ugly.append({'uroven': li, 'tip': 'stena', 'steny': [ids[i]], 'grad': round(rel[i], 2), 'vinovnye': [ids[i]]})
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                if i in svoi_i or j in svoi_i:       # стена повёрнута на угол рисунка своей полосы (косая по полосе, лесенка) или стоит у её стыка — не искажение (директор 02.12)
                    continue
                if rovn[i] and rovn[j] and abs(_obertka45(ang0[i] - ang0[j])) <= float(R['forma_para_ishod_grad']):
                    d = abs(_obertka90(rel[i] - rel[j]))
                    d1 = abs(_obertka45(ang1[i] - ang1[j]))    # отношение после: пара, которую поворот ДЕЛАЕТ ровнее (после ≤ как у Клода), — не искажение
                    d0 = abs(_obertka45(ang0[i] - ang0[j]))
                    p_max = max(p_max, d) if d1 > d0 else p_max
                    if d1 > dp and d1 > d0:
                        ugly.append({'uroven': li, 'tip': 'para', 'steny': [ids[i], ids[j]], 'grad': round(d, 2),
                                     'vinovnye': [ids[x] for x in sorted((i, j), key=lambda x: -abs(rel[x]))]})
        if R.get('forma_strogo') is True and R.get('forma_strogo_s'):
            uzhe = {frozenset(v['steny']) for v in ugly if v['uroven'] == li}
            for i, j, d in _strogie_pary(ids, A0, B0, ang0, ang1, rel, R, float(R['forma_para_ishod_grad'])):
                if frozenset((ids[i], ids[j])) not in uzhe:
                    ugly.append({'uroven': li, 'tip': 'para', 'steny': [ids[i], ids[j]], 'grad': round(d, 2), 'strogo': True,
                                 'vinovnye': [ids[x] for x in sorted((i, j), key=lambda x: -abs(rel[x]))]})
        if R.get('forma_fasad') is True:
            kind = {w.get('id'): w.get('kind') for w in lv0.get('walls') or []}
            nar = [i for i in range(len(ids)) if kind.get(ids[i]) == 'exterior' and float(np.hypot(*vek[i])) > 1e-6]
            styk = float(R['forma_fasad_styk_cm'])
            par = math.sin(math.radians(float(R['forma_fasad_par_grad'])))

            def sosedi(i, j):
                return min(float(np.hypot(*(p - q))) for p in (A0[i], B0[i]) for q in (A0[j], B0[j])) <= styk
            M0 = [(A0[i] + B0[i]) / 2.0 for i in range(len(ids))]
            M1 = [(A1[i] + B1[i]) / 2.0 for i in range(len(ids))]
            Dm = []
            for i in range(len(ids)):
                z = a * complex(M0[i][0], M0[i][1]) + t
                Dm.append(np.array([M1[i][0] - z.real, M1[i][1] - z.imag]))
            ui = [vek[i] / max(float(np.hypot(*vek[i])), 1e-9) for i in range(len(ids))]
            pary = set()
            for i in nar:
                for j in nar:
                    if j <= i or abs(float(ui[i][0] * ui[j][1] - ui[i][1] * ui[j][0])) > par:
                        continue
                    if sosedi(i, j):
                        pary.add((i, j))
                        continue
                    for m in range(len(ids)):                               # через одну наружную стену излома между двумя параллельными кусками фасада
                        if m not in (i, j) and kind.get(ids[m]) == 'exterior' and float(np.hypot(*vek[m])) <= float(R['forma_fasad_izlom_cm']) and sosedi(i, m) and sosedi(j, m):
                            pary.add((i, j))
                            break
            for i, j in sorted(pary):
                n = np.array([-ui[i][1], ui[i][0]])
                di, dj = float(Dm[i] @ n), float(Dm[j] @ n)
                f_max = max(f_max, abs(di - dj))
                if abs(di - dj) > float(R['forma_fasad_cm']):
                    fasad.append({'uroven': li, 'steny': [ids[i], ids[j]], 'cm': round(abs(di - dj), 1), 'vinovnye': [ids[x] for x in sorted((i, j), key=lambda x: -abs(float(Dm[x] @ n)))]})
    return {'ugly_narusheno': ugly, 'fasad_narusheno': fasad, 'ostatok_rms_dolya': round(math.sqrt(ss_ost / n_ost) / diag, 5) if n_ost else 0.0,
            'S': Ss[0] if Ss else {'dx_cm': 0.0, 'dy_cm': 0.0, 'povorot_deg': 0.0, 'masshtab': 1.0}, 'ugol_max_grad': round(u_max, 2), 'para_max_grad': round(p_max, 2),
            'fasad_max_cm': round(f_max, 1), 'sten': n_st, 'kosyh': n_kos, 'svoi_ugol': sorted(str(x) for x in (svoi_ugol or ()))}


# ---------- главная ----------

def _bad(i, wcm, opens, TC, R):
    TL = _tl()
    return TL._bad_ranges(i, wcm, opens, dict(TC, end_skip_m=R['konec_m'], junction_skip_m=R['styk_m'], junction_near_m=R['styk_ryadom_m']))


def _vida_urovnya(g, walls, wcm, opens, topx, s, tv, klassy, TC, R):
    """Б-вида на уровне: профили стен «на линии» (по `klassy`, нет — все), толщина вида листа. → ({i: профиль}, {вид: итог tolshchina_vida_lista})."""
    prof, krivye = {}, {'exterior': [], 'interior': []}
    if s < R['min_masshtab_px_cm']:
        return prof, {}
    for i, w in enumerate(walls):
        if klassy is not None and klassy.get(w.get('id'), VIDA_KLASS) != VIDA_KLASS:
            continue
        st = Stena(topx, s, wcm[i][0], wcm[i][1])
        if st.L < R['min_dlina_cm']:
            continue
        p = profil_steny(g, st, _bad(i, wcm, opens, TC, R), TC, R)
        if p is None:
            continue
        prof[i] = p
        krivye['exterior' if w.get('kind') == 'exterior' else 'interior'].append(krivye_po_t(p[0], p[1], s, R))
    ok_med = {('exterior' if kx else 'interior'): v for kx, v in tv.items()}
    return prof, tolshchina_vida_lista(krivye, ok_med, R)


def _predlozheniya(plan, g, dt, topx, s, miss, on_a, on_b, k, TC, R, klassy=None, vida_zh=None, polosa=False, polosa_krupnyj=False, ishodnyj=None,
                   tochki=None, zam=(), tochki_zh=None):
    """по каждой стене каждого уровня → {(уровень, i): строка журнала}; плюс геометрия уровней. vida_zh — {уровень: итог толщины вида} (заполняется при `vkl_b_vida`).
    polosa — мелкий лист, увеличенный для Б-полосы (g, topx, s — увеличенные): стены без ok — `polosa.polosa_urovnya`, с ok — «лист мелкий», как без ветки.
    polosa_krupnyj — крупный лист (`polosa_krupnyj`, директор 01.12: Воронеж): стены без ok, где прежняя Б молчит («толщина не измерена»), — Б-полоса; с ok — прежняя Б.
    tochki — точки читателя в пикселях g (`tochki.dlya_lista`, только при `vkl_tochki`): Ш4 правит готовые строки (`tochki.vrezka`), дальше они идут через все прежние сторожа;
    zam — стены, двигавшиеся человеком; сводка точек — в tochki_zh."""
    pred, geo = {}, {}
    on_vida = on_b and R.get('vkl_b_vida') is True and not miss and not polosa
    for li, lv in enumerate(plan.get('levels') or []):
        walls, wcm, opens = _level_geom(lv, k)
        geo[li] = (walls, wcm, opens)
        tv = tolshchina_vida(walls)
        prof, vida = _vida_urovnya(g, walls, wcm, opens, topx, s, tv, klassy, TC, R) if on_vida else ({}, {})
        if on_vida and vida_zh is not None:
            vida_zh[li] = vida
        pp = {}
        if (polosa or polosa_krupnyj) and not miss:
            celi = [i for i, w in enumerate(walls) if w.get('thickness_px_ok') is not True and Stena(topx, s, wcm[i][0], wcm[i][1]).L >= R['min_dlina_cm']]
            sgp = None
            if ishodnyj is not None and li < len(ishodnyj.get('levels') or []):   # σ и перо листа — по исходному плану Клода (директор 01.12)
                w0, c0, o0 = _level_geom(ishodnyj['levels'][li], k)
                ce0 = [i for i, w in enumerate(w0) if w.get('thickness_px_ok') is not True and Stena(topx, s, c0[i][0], c0[i][1]).L >= R['min_dlina_cm']]
                sgp = _pl().sg_lista(g, w0, c0, o0, topx, s, k, ce0, TC, R)
            pp = _pl().polosa_urovnya(g, walls, wcm, opens, topx, s, k, celi, TC, R, sgp=sgp)
        for i, w in enumerate(walls):
            row = {'id': w.get('id'), 'kind': w.get('kind'), 'uroven': li}
            if miss:
                pred[(li, i)] = dict(row, reshenie='net', prichina=miss)
                continue
            st = Stena(topx, s, wcm[i][0], wcm[i][1])
            if st.L < R['min_dlina_cm']:
                pred[(li, i)] = dict(row, reshenie='net', prichina='коротка')
                continue
            if polosa:
                x = pp.get(i) or {'reshenie': 'net', 'prichina': 'лист мелкий'}
                pred[(li, i)] = dict(row, **(dict(x, ochered='Б') if x['reshenie'] == 'dvigat' else x))
                continue
            ra =predlozhenie_a(g, dt, st, _bad(i, wcm, opens, TC, R), w.get('kind', 'interior'), R) if on_a else None
            rb = predlozhenie_b(g, st, _tl()._bad_ranges(i, wcm, opens, TC), w, TC, R, tv.get(w.get('kind') == 'exterior')) if on_b else None
            if on_vida and rb is not None and rb.get('prichina') == NE_IZMERENA and (klassy is None or klassy.get(w.get('id'), VIDA_KLASS) == VIDA_KLASS):
                vd = vida.get('exterior' if w.get('kind') == 'exterior' else 'interior') or {}
                if 'forma' in vd:
                    rb = predlozhenie_b_vida(st, prof.get(i), vd, R)
                elif vd.get('ne_primenena'):
                    rb = dict(rb, prichina=NE_IZMERENA_VIDA, vida_detal=vd['ne_primenena'])
                    if R.get('vida_t_agent') is True:                  # TG 2908: T — толщина стены у агента ±30 %, подтверждённая её полосой на листе
                        kd = 'exterior' if w.get('kind') == 'exterior' else 'interior'
                        ta = tolshchina_agenta(prof.get(i), float(w.get('thickness') or 0.0) * k, kd,
                                               {('exterior' if kx else 'interior'): v for kx, v in tv.items()}, s, R)
                        if 'forma' in ta:
                            rb = dict(predlozhenie_b_vida(st, prof.get(i), ta, R), vida_agent=True)
                        else:
                            rb = dict(rb, vida_detal=vd['ne_primenena'] + '; по толщине агента: ' + ta['ne_primenena'])
            if i in pp and rb is not None and rb.get('prichina') in (NE_IZMERENA, NE_IZMERENA_VIDA):     # крупный лист: прежняя Б молчит — Б-полоса
                rb = pp[i]
            if ra and ra['reshenie'] == 'dvigat':
                x = dict(ra, ochered='А')
            elif rb and rb['reshenie'] == 'dvigat':
                x = dict(rb, ochered='Б')
            elif rb and rb['reshenie'] == 'na_meste':
                x = rb
            elif ra and ra['reshenie'] == 'na_meste':
                x = ra
            else:
                x = rb if (rb and rb.get('prichina') != NE_IZMERENA) else (ra or rb)
            pred[(li, i)] = dict(row, **x)
            if rb is not None and ra is not None and x is not rb:
                pred[(li, i)]['b'] = {kx: rb.get(kx) for kx in ('reshenie', 'prichina', 'uv', 'varianty', 'gnutaya', 'razbros_cm') if kx in rb}
    if tochki is not None and not miss and dt is not None:      # Ш4 (T-20261207-17): до _kandidaty — цепочки, перенос и сверка формы работают поверх без изменений
        sv = _tch().vrezka(pred, geo, lambda li, i: Stena(topx, s, geo[li][1][i][0], geo[li][1][i][1]), topx, dt, s, tochki, zam, R, d_min(R, s))
        if tochki_zh is not None:
            tochki_zh.update(sv)
    return pred, geo


def _tolsh_sovmestimy(wa, wb, R):
    """соосные куски одной толщины: обе толщины Клода есть — отношение ≤ `cep_tolsh_otnosh`; нет — оба наружные или оба нет. Куски разной толщины сходятся
    гранью, не осью: тонкий за серединой толстого не едет (стенд v2 rab-1, samara-10758870: внутренняя w17 за наружной w5 на 4,3 см с тёмной полосы на
    тонкую линию)."""
    ta, tb = wa.get('thickness'), wb.get('thickness')
    if ta and tb:
        return max(float(ta), float(tb)) <= R['cep_tolsh_otnosh'] * min(float(ta), float(tb))
    return (wa.get('kind') == 'exterior') == (wb.get('kind') == 'exterior')


def izlom_cepochki(ch, wcm, R):
    """цепочка — ломаная (собрана по `cep_izlom_grad`): хоть один кусок отходит от первого больше `cep_ugol_grad` или его конец — дальше `cep_zazor_cm`
    от прямой первого."""
    sn = math.sin(math.radians(R['cep_ugol_grad']))
    A, B = wcm[ch[0]]
    u0 = (B - A) / max(float(np.hypot(*(B - A))), 1e-9)
    n0 = np.array([-u0[1], u0[0]])
    for i in ch[1:]:
        C, D = wcm[i]
        u = (D - C) / max(float(np.hypot(*(D - C))), 1e-9)
        if abs(float(u0[0] * u[1] - u0[1] * u[0])) > sn or max(abs(float((C - A) @ n0)), abs(float((D - A) @ n0))) > R['cep_zazor_cm']:
            return True
    return False


def _kandidaty(pred, geo, topx, s, zam, R):
    """цепочки → кандидаты {'li','ch','d': {i: сдвиг вдоль n0}, 'n0', 'uv', 'predel': {i: см}}; отказы цепочек — в pred."""
    out = []
    for li, (walls, wcm, _o) in geo.items():
        for ch in cepochki(wcm, R):
            # стена со своим ok главнее толщины вида (ответ 138 п. 2): в цепочке есть замеренная стена — стены вида идут за ней и не голосуют
            # (замеренная не уверена / стоит — цепочку толщина вида не двигает: ложный сдвиг хуже несдвинутого)
            if any(walls[i].get('thickness_px_ok') is True for i in ch):
                for i in ch:
                    if (pred[(li, i)].get('vida') or pred[(li, i)].get('polosa') or pred[(li, i)].get('tochka')) and pred[(li, i)]['reshenie'] in ('dvigat', 'na_meste'):
                        pred[(li, i)].update(reshenie='net', prichina='идёт за замеренной соосной')
            dv = [i for i in ch if pred[(li, i)]['reshenie'] == 'dvigat']
            if not dv:
                continue
            if any(pred[(li, i)].get('zapret_tochki') for i in ch):      # сдвиг соосного куска спорит с точкой — вся цепочка стоит (иначе он уехал бы с соседом)
                for i in dv:
                    pred[(li, i)].update(reshenie='net', prichina='соосный кусок спорит с точкой Claude')
                continue
            if any(walls[i].get('id') in zam for i in ch):
                for i in dv:
                    pred[(li, i)].update(reshenie='net', prichina='стену двигал человек (его цифры главнее)')
                continue
            if not all(walls[i].get('id') for i in ch):
                for i in dv:
                    pred[(li, i)].update(reshenie='net', prichina='у стены нет id')
                continue
            if R.get('cep_tolsh_otnosh'):                            # попутчик другой толщины за лидером не едет — остаётся соседом (стык держит hold_fit / check_all)
                ch = [i for i in ch if i in dv or all(_tolsh_sovmestimy(walls[i], walls[j], R) for j in dv)]
            pv = [i for i in dv if pred[(li, i)].get('povorot')]     # поворот по полосе (TG 3020/3033) — только одиночная стена: соосные куски держат общую прямую
            if pv and len(ch) > 1:
                for i in pv:
                    pred[(li, i)].update(reshenie='net', prichina='поворот — только у одиночной стены (есть соосные куски)')
                dv = [i for i in dv if i not in pv]
                if not dv:
                    continue
            elif pv:
                i = ch[0]
                p = pred[(li, i)]
                dA, dB = np.array(p['povorot']['A'], float) - wcm[i][0], np.array(p['povorot']['B'], float) - wcm[i][1]
                out.append({'li': li, 'ch': ch, 'd': {i: float(p['d_cm'])}, 'n0': Stena(topx, s, wcm[i][0], wcm[i][1]).nrm, 'uv': float(p.get('uv') or 0.0),
                            'predel': {i: float(p.get('predel_cm') or 0.0)}, 'dv': [i], 'prichina': {i: p['prichina']}, 'dAB': {i: (dA, dB)}})
                continue
            A0 = wcm[ch[0]][0]
            n0 = Stena(topx, s, wcm[ch[0]][0], wcm[ch[0]][1]).nrm
            izl = izlom_cepochki(ch, wcm, R)                             # ломаная: голосуют сдвигом, едет одним вектором (форма ломаной сохраняется)
            celi = []
            for i in ch:
                p = pred[(li, i)]
                if p['reshenie'] not in ('dvigat', 'na_meste'):
                    continue
                d = float(p.get('d_cm') or 0.0) if p['reshenie'] == 'dvigat' else 0.0
                nrm = Stena(topx, s, wcm[i][0], wcm[i][1]).nrm
                celi.append((0.0 if izl else float((wcm[i][0] - A0) @ n0)) + d * (1.0 if float(nrm @ n0) >= 0 else -1.0))
            if max(celi) - min(celi) > R['cep_soglasie_cm']:
                for i in dv:
                    pred[(li, i)].update(reshenie='net', prichina='соосные куски не согласны')
                continue
            cel = float(np.median(celi))
            dd = {i: cel - (0.0 if izl else float((wcm[i][0] - A0) @ n0)) for i in ch}
            lim = min(float(pred[(li, i)].get('predel_cm') or 0.0) for i in dv)
            out.append({'li': li, 'ch': ch, 'd': dd, 'n0': n0, 'uv': max(float(pred[(li, i)].get('uv') or 0.0) for i in dv),
                        'predel': {i: lim for i in ch}, 'dv': dv, 'prichina': {i: pred[(li, i)]['prichina'] for i in dv}})
    out.sort(key=lambda c: -c['uv'])
    return out


def vedut_polosy(c, pred, li, R):
    """дверь едет со своей стеной (владелец TG 3145): все ведущие цепочки c — Б-полоса, прошедшая все проверки (решение «двигать»), с опорой
    ≥ `polosa_opora_min` на обеих гранях. Тогда попутчик без своей полосы и почти весь в проёмах едет за ними; иначе — сторож `cep_proemy_dolya`."""
    if R.get('cep_proemy_za_polosoj') is not True or not c['dv']:
        return False
    for j in c['dv']:
        p = pred[(li, j)]
        op = (p.get('polosa_zamer') or {}).get('opora')
        if not (p.get('polosa') and p.get('reshenie') == 'dvigat' and op and min(op) >= R['polosa_opora_min']):
            return False
    return True


def _primenit(plan0, kand, geo, topx, s, dt, k, TC, R, pred, cur0=None, prinyaty0=None, zam=()):
    """По очереди (уверенные первыми): перенос с закреплёнными соседями, ворота. cur0/prinyaty0 — продолжение после прежней очереди (наружные → внутренние).
    → (план, [принятые кандидаты: прежние + эти])."""
    import hold_b as HB
    kk = k / 100.0
    cur = plan0 if cur0 is None else cur0
    prinyaty = list(prinyaty0 or [])
    for c in kand:
        li = c['li']
        walls, wcm, opens = geo[li]
        lv_cur = cur['levels'][li]
        cw = {w.get('id'): w for w in lv_cur.get('walls') or []}
        exp = []
        for i in c['ch']:
            wid = walls[i]['id']
            wc = cw[wid]
            a, b = np.array(wc['from'], float) * k, np.array(wc['to'], float) * k
            th = float(wc['thickness']) * k if wc.get('thickness') else {'exterior': 30.0, 'partition': 8.0}.get(wc.get('kind'), 12.0)
            d = c['d'][i]
            exp.append({'id': wid, 'a': a, 'b': b, 'd': (float(c['n0'][0] * d), float(c['n0'][1] * d)), 'tol': max(th / 2, 5.0) + 2.0})
            if i in c.get('dAB', {}):                           # поворот: концы порознь (hold_b dA/dB)
                exp[-1].update(dA=tuple(float(v) for v in c['dAB'][i][0]), dB=tuple(float(v) for v in c['dAB'][i][1]))
        novyj = HB.hold_fit(cur, exp, k, fit=True)
        why = None
        if not HB.check_all(cur, novyj, k)['зелёная']:
            why = 'контуры/стыки не сошлись'
        if why is None and dt is not None:
            def _t(i):                                          # толщина стены: свой замер, у ветки вида — толщина вида листа, у Б-полосы — T Клода
                p = pred[(li, i)]
                return float(walls[i].get('thickness_px') or 0.0) or (float(p.get('t_cm') or 0.0) / 100.0 if (p.get('vida') or p.get('polosa')) else 0.0)
            t_ved = max(_t(i) for i in c['dv'])
            for i in c['ch']:                                   # каждый кусок цепочки, и попутчик без своего замера (линия дверей не едет к чужой полосе)
                st = Stena(topx, s, wcm[i][0], wcm[i][1])
                w = walls[i]
                t_m = _t(i) or t_ved or (float(w.get('thickness') or 0.0) * k / 100.0) or 0.1
                tol = t_m * 100.0 * s / 2.0 + _vf().TOL_MIN + 1.0
                skip_t = [(max(0.0, lo * 100 / st.L), min(1.0, hi * 100 / st.L)) for lo, hi in _bad(i, wcm, opens, TC, R)]
                sd = c['d'][i] * (1.0 if float(st.nrm @ c['n0']) >= 0 else -1.0)
                b0 = share(dt, st.pa, st.pb, tol, skip_t)
                p0, p1 = st.px_line(sd) if i not in c.get('dAB', {}) else topx([wcm[i][0] + c['dAB'][i][0], wcm[i][1] + c['dAB'][i][1]])
                b1 = share(dt, p0, p1, tol, skip_t)
                pred[(li, i)]['chernila'] = [None if b0 is None else round(b0, 2), None if b1 is None else round(b1, 2)]
                if i not in c['dv'] and b0 is None and sum(wd for _o, wd in opens.get(i, [])) >= R['cep_proemy_dolya'] * st.L:
                    if vedut_polosy(c, pred, li, R):                   # дверь едет со своей стеной за ведущими с полосой и опорой (TG 3145)
                        pred[(li, i)]['za_polosoj'] = True
                        continue
                    why = 'у соосной %s проёмы, проверить нечем' % w.get('id')      # ведущий без своей полосы: линия дверей не едет (мерка 471: 2 из 2 — порча)
                    break
                if b0 is not None and b1 is not None and b1 < b0 - R['chernila_zapas']:
                    why = 'в коридоре стены чернил меньше' + ('' if i in c['dv'] else ' (у соосной %s)' % w.get('id'))
                    break
        if why is None and any(pred[(li, i)].get('tochka') for i in c['dv']):         # сдвиг по подсказке: соседи и комнаты (совет 275 § 3)
            nelzya = set(zam) | {geo[li][0][i]['id'] for c_ in prinyaty if c_['li'] == li for i in c_['dv'] if pred[(li, i)].get('tochka')}
            why = _tch().zaprety_sdviga(cur, novyj, li, [walls[i]['id'] for i in c['ch']], max(abs(float(c['d'][i])) for i in c['ch']), k, nelzya, dt, topx, s)
        if why is None:
            sp = sudya_ploshchadej(cur, novyj, kk, R['ploshchad_zapas_m2'])
            if sp:
                why = 'площадь ушла от подписи'
                for i in c['dv']:
                    pred[(li, i)]['detal'] = 'комната %d: %s' % (sp[0][1], sp[0][2])
        if why:
            for i in c['dv']:
                pred[(li, i)].update(reshenie='net', prichina=why)
            continue
        for i in c['dv']:                                       # при повторном проходе (после отката) стена могла получить отказ прошлого прохода
            pred[(li, i)].update(reshenie='dvigat', prichina=c['prichina'][i])
            pred[(li, i)].pop('detal', None)
        c['komnaty'] = {(li, ri) for ri, (r0, r1) in enumerate(zip(cur['levels'][li].get('rooms') or [], novyj['levels'][li].get('rooms') or []))
                        if r0.get('polygon') != r1.get('polygon')}
        if R.get('polosa_lesenka') is True:                            # (3) толщина с листа (ступень 2) — в план стенам цепочки со своей полосой
            nw = {v.get('id'): v for v in novyj['levels'][li]['walls']}
            for i in c['dv']:
                tl_ = pred[(li, i)].get('tolshchina_lista_cm')
                if tl_ and walls[i].get('id') in nw:
                    nw[walls[i]['id']]['thickness'] = round(float(tl_) / k, 4)
        cur = novyj
        prinyaty.append(c)
    return cur, prinyaty


def _sdvig_najdennyh(prinyaty, geo):
    """{(уровень, i): (сдвиг начала, сдвиг конца)} — стены, прошедшие все проверки (принятые цепочки), в см."""
    out = {}
    for c in prinyaty:
        for i in c['ch']:
            if i in c.get('dAB', {}):
                out[(c['li'], i)] = tuple(np.array(v, float) for v in c['dAB'][i])
            else:
                v = np.array(c['n0'], float) * float(c['d'][i])
                out[(c['li'], i)] = (v, v)
    return out


def _ugol(u, v):
    return math.degrees(math.acos(min(1.0, abs(float(u @ v)))))


def konec_za_stykom(plan, cur, prinyaty, geo, pred, k, R, zam=()):
    """Владелец TG 3136: стена без своей полосы (или с отказом) идёт за сдвинутыми соседями, угол и пропорция сохраняются. Конец, пришитый (≤ T/2 + 2 см) к стене,
    прошедшей все проверки, переезжает на сдвиг соседа в этой точке; оба конца — сдвиг и поворот, один — только сдвиг вдоль своей нормали и только к соосному соседу
    (угол < hold_b.PAR_DEG: к поперечному конец уже скользит по своей линии). Концы — к пересечению с осями соседей (hold_fit), толщина Клода.
    Сторожа: длина ±`konec_dlina_dop` от Клода, угол к каждому соседу меняется ≤ `konec_ugol_grad`, комнаты/стыки (check_all), площадь; одна волна — двигают только
    найденные. → (план, [id подтянутых])."""
    import hold_b as HB
    sd = _sdvig_najdennyh(prinyaty, geo)
    if not sd:
        return cur, []
    kk = k / 100.0
    sn_par = math.sin(math.radians(HB.PAR_DEG))
    gotovo = []
    for li, (walls, wcm, _o) in geo.items():
        nash = [i for (l, i) in sd if l == li]
        for x, w in enumerate(walls):
            p = pred.get((li, x))
            if (li, x) in sd or not w.get('id') or w['id'] in zam or p is None or p['reshenie'] != 'net' or p.get('zapret_tochki'):
                continue
            A0, B0 = wcm[x]
            L0 = float(np.hypot(*(B0 - A0)))
            if L0 < 1e-6:
                continue
            ux = (B0 - A0) / L0
            nx = np.array([-ux[1], ux[0]])
            konec = []
            for E in (A0, B0):
                best = None
                for j in nash:
                    a, b = wcm[j]
                    th = float(walls[j]['thickness']) * k if walls[j].get('thickness') else {'exterior': 30.0, 'partition': 8.0}.get(walls[j].get('kind'), 12.0)
                    dist, t = HB._sd(E, a, b)
                    if dist <= max(th / 2, 5.0) + 2.0 and (best is None or dist < best[0]):
                        vA, vB = sd[(li, j)]
                        uj = HB._unit(a, b)
                        best = (dist, j, vA + (vB - vA) * max(0.0, min(1.0, t)), abs(float(ux[0] * uj[1] - ux[1] * uj[0])) < sn_par)
                konec.append(best)
            if konec[0] and konec[1]:
                dA, dB = konec[0][2], konec[1][2]
            elif konec[0] or konec[1]:
                kn = konec[0] or konec[1]
                if not kn[3]:
                    continue
                dA = dB = nx * float(kn[2] @ nx)
            else:
                continue
            if max(float(np.hypot(*dA)), float(np.hypot(*dB))) < R['konec_min_cm']:
                continue
            cw = next(v for v in cur['levels'][li]['walls'] if v.get('id') == w['id'])
            a, b = np.array(cw['from'], float) * k, np.array(cw['to'], float) * k
            th = float(cw['thickness']) * k if cw.get('thickness') else {'exterior': 30.0, 'partition': 8.0}.get(cw.get('kind'), 12.0)
            e = {'id': w['id'], 'a': a, 'b': b, 'd': tuple(float(v) for v in (dA + dB) / 2), 'tol': max(th / 2, 5.0) + 2.0,
                 'dA': tuple(float(v) for v in A0 + dA - a), 'dB': tuple(float(v) for v in B0 + dB - b)}
            novyj = HB.hold_fit(cur, [e], k, fit=True)
            nw = {v.get('id'): v for v in novyj['levels'][li]['walls']}
            A1, B1 = np.array(nw[w['id']]['from'], float) * k, np.array(nw[w['id']]['to'], float) * k
            L1 = float(np.hypot(*(B1 - A1)))
            why = None
            if abs(L1 - L0) > R['konec_dlina_dop'] * L0:
                why = 'по соседям: длина %.0f → %.0f см' % (L0, L1)
            else:
                u1 = (B1 - A1) / max(L1, 1e-9)
                for kn in konec:
                    if kn is None:
                        continue
                    j = kn[1]
                    a, b = wcm[j]
                    jw = nw[walls[j]['id']]
                    uj1 = HB._unit(np.array(jw['from'], float) * k, np.array(jw['to'], float) * k)
                    if abs(_ugol(u1, uj1) - _ugol(ux, HB._unit(a, b))) > R['konec_ugol_grad']:
                        why = 'по соседям: угол к %s меняется' % walls[j]['id']
                        break
            if why is None and not HB.check_all(cur, novyj, k)['зелёная']:
                why = 'по соседям: контуры/стыки не сошлись'
            if why is None and sudya_ploshchadej(cur, novyj, kk, R['ploshchad_zapas_m2']):
                why = 'по соседям: площадь ушла от подписи'
            if why:
                p['po_sosedyam_net'] = why
                continue
            cur = novyj
            p.update(reshenie='podtyanuta', ochered='по соседям', prichina='вычислена по соседям, не найдена', sdvig_cm=round(max(float(np.hypot(*dA)), float(np.hypot(*dB))), 1),
                     sosedi=[walls[kn[1]]['id'] for kn in konec if kn])
            gotovo.append(w['id'])
    return cur, gotovo


BEZ_POLOSY = {'cep_izlom_grad': 0, 'cep_tolsh_otnosh': 0, 'konec_za_stykom': False, 'izgib_lista': False, 'izgib_soosnye': False, 'uzel_po_polosam': False,
              'forma_iskazh': False, 'forma_fasad': False, 'forma_ocheredi': False}
"""выключатели правил шага 1 по полосам, которые иначе действовали бы и на Б без полосы (vkl_b ВКЛ на /try с 01.12): при vkl_b_polosa ВЫКЛ — эти значения,
журнал и план Б — как до ветки (стенд «равенство с main» ekviv.py на 20 копиях /try + ojmq: план и сводка совпали)."""


def uzel_tochka(linii, ugol_min):
    """(5) МНК-пересечение средних линий [(точка, единичное направление)] — точка, ближайшая ко всем прямым; None — у какой-то линии нет другой под углом
    ≥ ugol_min (почти параллельные дают «улетевший» узел)."""
    sn = math.sin(math.radians(ugol_min))
    for x, (_p, u) in enumerate(linii):
        if not any(abs(float(u[0] * v[1] - u[1] * v[0])) >= sn for y, (_q, v) in enumerate(linii) if y != x):
            return None
    M, v = np.zeros((2, 2)), np.zeros(2)
    for p, u in linii:
        n = np.array([-u[1], u[0]], float)
        N = np.outer(n, n)
        M += N
        v += N @ np.asarray(p, float)
    return np.linalg.solve(M, v)


def svobodnyj_konec(cur, li, walls, wcm, x, e, dal, U, k, HB):
    """(5) свободный конец стены узла (у него нет ни концов, ни тела других стен — проход между комнатами; Воронеж w26 между прихожей и кухней): новый конец —
    пересечение новой линии стены (U → dal) с линией кромки комнаты у старого конца (не параллельной стене), ближайшее к dal; туда же hold_fit ведёт вершину
    комнаты — кромка вдоль стены остаётся покрытой. Не свободный или кромки нет — dal."""
    P0 = wcm[x][e]
    for j in range(len(walls)):
        if j != x and HB._sd(P0, wcm[j][0], wcm[j][1])[0] <= max(float(walls[j].get('thickness') or 0.0) * k / 2, 5.0) + 2.0:
            return dal
    u1 = HB._unit(U, dal)
    c = []
    for r in cur['levels'][li].get('rooms') or []:
        pg = np.array(r['polygon'], float) * k
        for jv, v in enumerate(pg):
            if float(np.hypot(*(v - P0))) > 3.0:
                continue
            for q in (pg[jv - 1], pg[(jv + 1) % len(pg)]):
                ue = HB._unit(v, q)
                if HB._parallel(u1, ue):
                    continue
                X = HB._inter(dal, u1, v, ue)
                if X is not None:
                    c.append(X)
    return min(c, key=lambda X: float(np.hypot(*(X - dal)))) if c else dal


def uzel_po_polosam(cur, kand, prinyaty, geo, pred, k, R, zam=()):
    """(5) «узел по полосам» (директор router 01.12, Воронеж a1-211010 w26–w27–w28): одиночные стены с полосой, чей кандидат (сдвиг или поворот на середину
    полосы) не прошёл «контуры/стыки не сошлись», сходятся концами в узле (концы ближе `uzel_styk_cm`; ≥ 3 стен, из них ≥ 2 с полосой) → узел = МНК-пересечение
    их новых средних линий; у стен с полосой конец в узле — в него, дальний — по своему кандидату; у стен узла без полосы конец в узле — в него, дальний на месте
    (как konec_za_stykom). Сторожа (директор router 01.12 — не предел узла, а то, что он дублирует): 1) середина каждой стены с полосой — в своём пределе
    сдвига (поперёк у узла не мерим: поворот законно добавляет); 2) угол между средними линиями ≥ `uzel_ugol_min_grad`; 3а) ход вдоль стены, объяснённый
    пересечением линий соседей, законен (TG 3136), необъяснённый — МНК-остаток ≤ `uzel_styk_cm`; 3б) стена не укорачивается больше доли
    `uzel_ukor_max_dolya` своей длины и не переворачивается; у стены без полосы угол ≤ `uzel_bez_polosy_ugol_grad`; комнаты/стыки
    (check_all) и площадь. → (план, [кандидаты узлов в формате принятых: 'dAB' от Клода]). Отказ — в журнал стен с полосой: uzel_net."""
    import hold_b as HB
    if R.get('uzel_po_polosam') is not True:
        return cur, []
    kk = k / 100.0
    tol = float(R['uzel_styk_cm'])
    prin = {(c['li'], i) for c in prinyaty for i in c['ch']}
    out = []
    for li, (walls, wcm, _o) in geo.items():
        sv = {}
        for c in kand:                                          # стены с полосой, отказ только по стыкам
            if c['li'] != li or len(c['ch']) != 1:
                continue
            i = c['ch'][0]
            p = pred[(li, i)]
            if (li, i) in prin or not p.get('polosa') or p.get('reshenie') != 'net' or p.get('prichina') != 'контуры/стыки не сошлись':
                continue
            if i in c.get('dAB', {}):
                dA, dB = (np.array(v, float) for v in c['dAB'][i])
            else:
                dA = dB = np.array(c['n0'], float) * float(c['d'][i])
            sv[i] = (c, dA, dB)
        if len(sv) < 2:
            continue
        cw = {v.get('id'): v for v in cur['levels'][li]['walls']}
        byli = set()
        for i in sorted(sv):
            for e in (0, 1):
                P0 = wcm[i][e]
                chl = [(x, ex) for x in range(len(walls)) for ex in (0, 1) if float(np.hypot(*(wcm[x][ex] - P0))) <= tol]
                xs = sorted({x for x, _ex in chl})
                pol = [x for x in xs if x in sv]
                if len(xs) < 3 or len(pol) < 2 or frozenset(xs) in byli:
                    continue
                byli.add(frozenset(xs))
                if len(xs) != len(chl) or any(walls[x].get('id') in zam or not walls[x].get('id') for x in xs):
                    why = 'стена узла двумя концами, без id или её двигал человек'
                else:
                    why = None
                lin = []
                for x in pol:
                    c_, dA, dB = sv[x]
                    if why is None and abs(float(c_['d'][x])) > float(c_['predel'][x]) + 1e-6:     # 1) середина — в своём пределе сдвига ступени
                        why = 'середина %s сдвигается на %.1f см > своего предела %.0f' % (walls[x]['id'], abs(float(c_['d'][x])), float(c_['predel'][x]))
                    a1, b1 = wcm[x][0] + dA, wcm[x][1] + dB
                    lin.append((a1, (b1 - a1) / max(float(np.hypot(*(b1 - a1))), 1e-9)))
                U = None if why else uzel_tochka(lin, float(R['uzel_ugol_min_grad']))          # 2) угол между средними линиями
                U0 = np.mean([wcm[x][ex] for x, ex in chl], axis=0)
                if why is None and U is None:
                    why = 'средние линии полос узла почти параллельны (< %g°)' % R['uzel_ugol_min_grad']
                sdv = float(np.hypot(*(U - U0))) if U is not None else None
                if why is None:
                    ost = max(abs(float((U - p_) @ np.array([-u_[1], u_[0]]))) for p_, u_ in lin)
                    if ost > float(R['uzel_styk_cm']):               # 3а) необъяснённая часть хода вдоль = МНК-остаток (при 2 линиях — 0)
                        why = 'МНК-остаток узла %.1f см > %g' % (ost, R['uzel_styk_cm'])
                exp, dab = [], {}
                for x, ex in chl:
                    if why:
                        break
                    if x in sv:
                        _c, dA, dB = sv[x]
                        do = wcm[x][ex] + (dA if ex == 0 else dB)       # конец у узла по своему кандидату
                        dal = wcm[x][1 - ex] + (dB if ex == 0 else dA)
                        dal = svobodnyj_konec(cur, li, walls, wcm, x, 1 - ex, dal, U, k, HB) if R.get('uzel_svobodnyj_konec') is True else dal
                    else:
                        do = wcm[x][ex]
                        dal = wcm[x][1 - ex]
                    nA, nB = (U, dal) if ex == 0 else (dal, U)
                    w = cw[walls[x]['id']]
                    th = float(w['thickness']) * k if w.get('thickness') else {'exterior': 30.0, 'partition': 8.0}.get(w.get('kind'), 12.0)
                    L_ref = float(np.hypot(*(do - dal)))               # 3б) ход вдоль от соседей законен (TG 3136), но не укорочение больше доли и не переворот
                    if float((U - dal) @ (do - dal)) <= 0.0:
                        why = '%s переворачивается (узел за другим концом)' % walls[x]['id']
                        break
                    if L_ref - float(np.hypot(*(U - dal))) > float(R['uzel_ukor_max_dolya']) * L_ref:
                        why = '%s укорачивается на %.0f из %.0f см > доли %g' % (walls[x]['id'], L_ref - float(np.hypot(*(U - dal))), L_ref, R['uzel_ukor_max_dolya'])
                        break
                    if x not in sv:                             # без полосы — концом за узлом: угол почти как у Клода
                        if _ugol(HB._unit(wcm[x][0], wcm[x][1]), HB._unit(nA, nB)) > R['uzel_bez_polosy_ugol_grad']:
                            why = 'у %s без полосы угол меняется больше %g°' % (walls[x]['id'], R['uzel_bez_polosy_ugol_grad'])
                            break
                    a, b = np.array(w['from'], float) * k, np.array(w['to'], float) * k
                    exp.append({'id': w['id'], 'a': a, 'b': b, 'd': tuple(float(v) for v in ((nA - a) + (nB - b)) / 2), 'tol': max(th / 2, 5.0) + 2.0,
                                'dA': tuple(float(v) for v in nA - a), 'dB': tuple(float(v) for v in nB - b)})
                    dab[x] = (nA - wcm[x][0], nB - wcm[x][1])
                novyj = None
                if why is None:
                    novyj = HB.hold_fit(cur, exp, k, fit=True, nofit=[walls[x]['id'] for x in xs if x not in sv])   # без полосы: дальний конец на месте, соседей к ней не тянем
                    if not HB.check_all(cur, novyj, k)['зелёная']:
                        why = 'узел: контуры/стыки не сошлись'
                    elif sudya_ploshchadej(cur, novyj, kk, R['ploshchad_zapas_m2']):
                        why = 'узел: площадь ушла от подписи'
                ids = [walls[x]['id'] for x in xs]
                if why:
                    for x in pol:
                        pred[(li, x)]['uzel_net'] = '%s (%s)' % (why, ', '.join(ids))
                    continue
                if R.get('polosa_lesenka') is True:             # толщина с листа (ступень 2) — в план, как у одиночного кандидата
                    nw = {v.get('id'): v for v in novyj['levels'][li]['walls']}
                    for x in pol:
                        tl_ = pred[(li, x)].get('tolshchina_lista_cm')
                        if tl_:
                            nw[walls[x]['id']]['thickness'] = round(float(tl_) / k, 4)
                cur = novyj
                uz = {'tochka_cm': [round(float(v), 1) for v in U], 'sdvig_cm': round(sdv, 1), 'steny': ids, 's_polosoj': [walls[x]['id'] for x in pol]}
                for x in xs:
                    p = pred[(li, x)]
                    sm = round(max(float(np.hypot(*v)) for v in dab[x]), 1)
                    if x in sv:
                        p.update(reshenie='podtyanuta', prichina='Б-полоса: узел по полосам', sdvig_cm=sm, uzel=uz)
                    else:
                        p.update(reshenie='podtyanuta', ochered='по соседям', prichina='конец — в узел по полосам', sdvig_cm=sm, uzel=uz)
                out.append({'li': li, 'ch': xs, 'dv': pol, 'dAB': dab, 'd': {x: 0.0 for x in xs}, 'n0': np.zeros(2), 'uv': 0.0,
                            'predel': {x: (float(sv[x][0]['predel'][x]) if x in sv else 0.0) for x in xs}, 'prichina': {x: pred[(li, x)]['prichina'] for x in xs}, 'uzel': uz})
    return cur, out


def menshij_povorot(p, a0, b0, dolya):
    """предложение с поворотом (`povorot` A, B — новые концы, см) → то же с долей поворота: общий сдвиг поперёк исходной стены a0–b0 остаётся целиком,
    всё сверх него (поворот и скольжение концов) берётся долей; 0 — только сдвиг без поворота. Правило `vkl_forma_lestnica`."""
    a0, b0 = np.array(a0, float), np.array(b0, float)
    u = (b0 - a0) / max(float(np.hypot(*(b0 - a0))), 1e-9)
    n = np.array([-u[1], u[0]])
    pv = p["povorot"]
    dA, dB = np.array(pv["A"], float) - a0, np.array(pv["B"], float) - b0
    sd = n * float((dA + dB) / 2.0 @ n)
    return dict(p, povorot=dict(pv, A=[float(v) for v in a0 + sd + dolya * (dA - sd)], B=[float(v) for v in b0 + sd + dolya * (dB - sd)],
                                ugol_deg=round(float(pv["ugol_deg"]) * dolya, 2), ugol_polnyj_deg=pv["ugol_deg"]), forma_dolya_povorota=dolya)


def podtyanut(plan, g, fit, R=None, zamorozheny=(), TC=None, klassy=None, sheet=None, ishodnyj=None, zapret=None, tochki=None):
    """См. модуль. → (план — тот же объект, если ничего не подтянуто; журнал {'steny': [...], 'svodka': {...}}).
    zapret — причина «стены не двигать» (все стены «оставлены» с ней); None — как обычно.
    klassy — {id стены: класс overlay/walls.csv}: ветка вида (`vkl_b_vida`) берёт только стены «на линии»; None — все.
    sheet — путь листа (Б-полоса увеличивает его так же, как перед моделью; нет — серый g).
    ishodnyj — исходный план Клода, если plan — уже подтянутый (повторный прогон): σ и перо листа Б-полосы — по нему (директор 01.12).
    tochki — точки читателя в пикселях g (`tochki.dlya_lista`); нет — всё как раньше. ВЫКЛ `vkl_tochki` — только диагностика в svodka['tochki'], стены те же."""
    R = R or load_rules()
    if not R.get('vkl_b_polosa'):                                # правила шага 1 по полосам (T-20261201-razmytaya-polosa) — только с полосой: Б без полосы (боевой /try) как в main
        R = dict(R, **{kl: v for kl, v in BEZ_POLOSY.items() if kl in R})
    on_a, on_b = vklyucheno(R)
    zh = {'steny': [], 'svodka': {'podtyanuto': 0, 'ostavleno': 0, 'na_meste': 0, 'vsego': 0, 'prichiny': {}, 'gnutye': 0, 'a': 0, 'b': 0, 'otkat_formy': 0}}
    if not (on_a or on_b):
        zh['svodka']['vyklyucheno'] = True
        return plan, zh
    TL = _tl()
    TC = TC or TL.load_cfg()
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    topx, s = TL.to_px_fn(fit)
    miss = zapret or nelzya_dvigat(fit, g, R)              # zapret — допуск места из места вызова (try_etazhi.dopusk_mesta)
    if not miss and (R.get('vkl_shag0') is True or R.get('vkl_b_polosa') is True):     # сторож привязки — при новых выключателях (ВЫКЛ — прежнее)
        bad = privyazka_ne_goditsya(plan, fit, _vf().ink_mask(g), R)
        if bad:
            zh['svodka']['privyazka_ne_goditsya'] = bad
            miss = 'привязка не годна: ' + bad['prichina']
    if R.get('vkl_shag0') is True and not miss:                  # шаг 0: весь план — одно совмещение по полосам; стены не двигаются, меняется привязка шага 1
        import sovmeshchenie
        fit1, z0 = sovmeshchenie.sovmestit(plan, g, fit, R, TC, sheet)
        zh['shag0'] = dict(z0, fit=fit1) if fit1 else z0
        zh['svodka']['shag0'] = {kl: z0.get(kl) for kl in ('prinyat', 'prichina', 'dx_cm', 'dy_cm', 'povorot_deg', 'masshtab', 'v_soglasii', 'sten_s_polosoj') if kl in z0}
        if fit1:                                                 # привязка уточнена — у шага 1 малый предел (TG 2971)
            fit = fit1
            topx, s = TL.to_px_fn(fit)
            R = dict(R, polosa_predel_max_cm=R['shag1_predel_cm'])
    polosa = False
    if on_b and R.get('vkl_b_polosa') is True and not miss and s < R['min_masshtab_px_cm']:
        up = _pl().uvelichit(g, fit, sheet)                     # мелкий лист — та же увеличенная картинка, что видел Клод; привязка × k
        if up is None:
            zh['svodka']['polosa'] = {'ne_uvelichen': True}
        else:
            g, fit_up, kk = up
            topx, s = TL.to_px_fn(fit_up)
            polosa = True
            if tochki is not None:                             # точки — на ту же увеличенную картинку
                tochki = dict(tochki, steny=[dict(w, q=[None if q is None else [q[0] * kk, q[1] * kk] for q in w['q']]) for w in tochki['steny']],
                              koncy=[dict(d, p=[[q[0] * kk, q[1] * kk] for q in d['p']]) for d in tochki.get('koncy') or []])
            zh['svodka']['polosa'] = {'k': round(kk, 3)}
    krup = on_b and R.get('vkl_b_polosa') is True and R.get('polosa_krupnyj') is True and not miss and not polosa and s >= R['min_masshtab_px_cm']
    if krup:
        zh['svodka']['polosa'] = {'k': 1.0, 'krupnyj': True}
    if strogo(R):                                               # совет 275 § 4: поворот по полосе ВЫКЛ, форма — в точках листа и у косых
        R = dict(R, forma_strogo=True, forma_strogo_s=float(s), polosa_povorot=False)
        zh['svodka']['forma_strogo'] = True
    dt = ink_dt(g) if not miss else None
    vida_zh, tochki_zh = {}, {}
    vkl_t = tochki is not None and _tch().vklyucheno(R)
    pred, geo = _predlozheniya(plan, g, dt, topx, s, miss, on_a, on_b, k, TC, R, klassy=klassy, vida_zh=vida_zh, polosa=polosa, polosa_krupnyj=krup,
                              ishodnyj=ishodnyj, tochki=tochki if vkl_t else None, zam=set(zamorozheny or ()), tochki_zh=tochki_zh)
    if vida_zh:
        zh['svodka']['tolshchina_vida'] = {str(li): v for li, v in vida_zh.items()}
    pred0 = pred
    zam0 = set(zamorozheny or ())
    forma_on = R.get('forma_iskazh') is True
    ocheredi = R.get('forma_ocheredi') is True
    lestnica = [float(x) for x in R['forma_lestnica_doli']] if R.get('vkl_forma_lestnica') is True else []
    stup = {}                                                    # {id стены: номер ступени лестницы поворота} — «полный → половина → только сдвиг»

    def _naruzhnaya(c):                                          # цепочка — наружная, если хоть одна её двигающаяся стена наружная (kind == exterior)
        wl = geo[c['li']][0]
        return any(wl[i].get('kind') == 'exterior' for i in c['dv'])

    def _ochered(cur, prinyaty, kq, pred, otk):
        """одна очередь кандидатов: перенос (уверенные первыми) + сверка формы с исходным планом; не прошла — откат наименее уверенной виновной цепочки этой очереди."""
        kq = list(kq)
        n_prev = len(prinyaty)
        cur1, pr1 = cur, prinyaty
        for _ in range(len(kq) + 1):
            cur1, pr1 = _primenit(plan, kq, geo, topx, s, dt, k, TC, R, pred, cur0=cur, prinyaty0=prinyaty, zam=zam0)
            novye = pr1[n_prev:]
            if not novye:
                break
            predel, predel_ugol = {}, {}
            for c in pr1:
                walls = geo[c['li']][0]
                for i in c['ch']:
                    predel[(c['li'], walls[i]['id'])] = c['predel'][i]
                    if i in c.get('dAB', {}):                       # повёрнутая: концы уходят поперёк дальше середины, направление — на угол поворота
                        pv = pred[(c['li'], i)]['povorot']
                        import hold_b as HB
                        dm = max(float(np.hypot(*v)) for v in c['dAB'][i])   # + конец скользит по новой линии к соседу (≤ SLIDE_CAP·dm + 5 см) — поперёк старой на sin угла
                        predel[(c['li'], walls[i]['id'])] = max(c['predel'][i], dm + (HB.SLIDE_CAP * dm + 5.0) * math.sin(math.radians(abs(float(pv['ugol_deg'])))))
                        predel_ugol[(c['li'], walls[i]['id'])] = abs(float(pv['ugol_deg']))
            bad = sverka_formy(plan, cur1, k, predel, R, predel_ugol)
            if not bad:
                break
            c = None
            for li, wid, why in bad:
                if isinstance(wid, tuple):                       # комната: виновна наименее уверенная цепочка, менявшая её контур
                    cands = [c_ for c_ in novye if (li, wid[1]) in c_.get('komnaty', set())]
                elif wid is not None:
                    cands = [c_ for c_ in novye if c_['li'] == li and any(geo[li][0][i]['id'] == wid for i in c_['ch'])]
                else:
                    cands = []
                c = min(cands or novye, key=lambda c_: c_['uv'])
                break
            kq = [x for x in kq if x is not c]
            otk[0] += 1
            for i in c['dv']:
                pred[(c['li'], i)].update(reshenie='net', prichina='сверка формы: ' + why.split(':')[0])
        return cur1, pr1

    def _sbor(zap, tolko_naruzhnye):
        """весь перенос заново от исходного плана: цепочки (наружные → внутренние, `forma_ocheredi`), узел, «по соседям»; zap — стены, которым форма запретила ехать."""
        pr = copy.deepcopy(pred0)
        for (li_, i_), p_ in list(pr.items()):                   # стены, которым защита формы оставила меньший поворот
            k_ = stup.get(geo[li_][0][i_].get('id'))
            if k_ is not None and p_.get('povorot'):
                pr[(li_, i_)] = menshij_povorot(p_, geo[li_][1][i_][0], geo[li_][1][i_][1], lestnica[k_])
        zm = zam0 | set(zap)
        kand = _kandidaty(pr, geo, topx, s, zm, R)
        otk = [0]
        if ocheredi:
            kn = [c for c in kand if _naruzhnaya(c)]
            idn = {id(c) for c in kn}
            kv = [c for c in kand if id(c) not in idn]
        else:
            kn, kv = kand, []
        cur, prinyaty = _ochered(plan, [], kn, pr, otk)
        if not tolko_naruzhnye:
            cur, prinyaty = _ochered(cur, prinyaty, kv, pr, otk)
        for c in prinyaty:
            for i in c['ch']:
                p = pr[(c['li'], i)]
                if i in c['dv']:
                    p.update(reshenie='podtyanuta', sdvig_cm=round(c['d'][i], 1))
                else:
                    p.update(reshenie='podtyanuta', ochered='цепочка', prichina='вместе с соосной', sdvig_cm=round(c['d'][i], 1))
        uzly, ps = [], []
        if not tolko_naruzhnye:
            if R.get('uzel_po_polosam') is True:                 # (5) узел по полосам: стены с полосой, не сошедшиеся порознь, — узлом (директор router 01.12); вторая очередь
                cur, uzly = uzel_po_polosam(cur, kand, prinyaty, geo, pr, k, R, zm)
                prinyaty = prinyaty + uzly
            if R.get('konec_za_stykom') and prinyaty:            # стены без своей полосы — за сдвинутыми соседями (TG 3136), одна волна
                cur, ps = konec_za_stykom(plan, cur, prinyaty, geo, pr, k, R, zm)
        return {'cur': cur, 'prinyaty': prinyaty, 'pred': pr, 'uzly': uzly, 'ps': ps, 'otk': otk[0]}

    def _edinicy(st):
        """что в итоге двигало: цепочки, узлы, «по соседям» → [{'li','ids','ban','uv','ext'}]."""
        uz = {id(c) for c in st['uzly']}
        out = []
        for c in st['prinyaty']:
            wl = geo[c['li']][0]
            out.append({'li': c['li'], 'ids': {wl[i]['id'] for i in c['ch']}, 'ban': [wl[i]['id'] for i in (c['dv'] if id(c) in uz else c['ch'])], 'uv': float(c.get('uv') or 0.0),
                        'ext': any(wl[i].get('kind') == 'exterior' for i in c['dv'])})
        for wid in st['ps']:
            for li, (wl, _w, _o) in geo.items():
                for w in wl:
                    if w.get('id') == wid:
                        out.append({'li': li, 'ids': {wid}, 'ban': [wid], 'uv': -1.0, 'ext': w.get('kind') == 'exterior'})
        return out

    def _vinovnik(nar, st, faza):
        """виновная единица: у худшего нарушения — единица, двигавшая виновную стену; нет — соседняя по стыку; при равенстве наименее уверенная; во второй фазе
        сперва внутренние (наружный контур уже прошёл сверку)."""
        units = _edinicy(st)
        styk = float(R['forma_fasad_styk_cm'])
        for v in nar:
            li = v['uroven']
            wl, wcm, _o = geo[li]
            ix = {w.get('id'): j for j, w in enumerate(wl)}
            for wid in v['vinovnye']:
                direct = [u for u in units if u['li'] == li and wid in u['ids']]
                j = ix[wid]
                sos = {wl[x].get('id') for x in range(len(wl)) if x != j and min(float(np.hypot(*(p - q))) for p in wcm[j] for q in wcm[x]) <= styk}
                adj = [u for u in units if u['li'] == li and u not in direct and u['ids'] & sos]
                grp = ([[u for u in direct if not u['ext']], [u for u in adj if not u['ext']], direct, adj] if faza == 'vse' else [direct, adj])
                for g_ in grp:
                    if g_:
                        return min(g_, key=lambda u: u['uv']), v
        return (min(units, key=lambda u: u['uv']) if units else None), nar[0]

    def _svoi_ugol(st):
        """стены, повёрнутые на угол рисунка своей полосы (косая по полосе или лесенка на углу) — их поворот пару не ломает (директор router 02.12)."""
        out = set()
        for p in st['pred'].values():
            pv = p.get('povorot')
            if p.get('reshenie') == 'podtyanuta' and p.get('id') is not None and ((pv and pv.get('kosaya')) or p.get('ugol_risunka_stupen')):
                out.add(p['id'])
        return out

    def _stupen_nizhe(wid, st):
        """следующая ступень лестницы для стены с поворотом по своей полосе; False — ступеней нет (или стена не поворачивается)."""
        est = any(p.get('id') == wid and p.get('povorot') for p in st['pred'].values())
        k_ = stup.get(wid, -1) + 1
        if not est or k_ >= len(lestnica):
            return False
        stup[wid] = k_
        return True

    def _pochemu(v):
        if 'grad' in v:
            return 'сверка формы: %s %s повернулась на %.1f° сверх общего поворота' % ('стена' if v['tip'] == 'stena' else 'пара стен', '–'.join(v['steny']), abs(v['grad']))
        return 'сверка формы: фасад %s разъехался на %.0f см' % ('–'.join(v['steny']), v['cm'])

    zap, otkaty, fm, stupeni = {}, [], None, []
    for faza in (('naruzhnye', 'vse') if (forma_on and ocheredi) else ('vse',)):
        _it = 0
        while True:                                              # откатов не больше forma_otkat_max; ступени лестницы поворота в этот счёт не идут (их ≤ 2 на стену)
            st = _sbor(zap, faza == 'naruzhnye')
            if not forma_on:
                break
            ne_vzyata = [w_ for w_ in sorted(stup) if w_ not in zap and any(p.get('id') == w_ and p['reshenie'] == 'net' for p in st['pred'].values())]
            if any(_stupen_nizhe(w_, st) for w_ in ne_vzyata):   # эта ступень не прошла ворота — следующая (any берёт первую, у кого ступень есть)
                continue
            fm = forma_iskazhenie(plan, st['cur'], R, _svoi_ugol(st))
            nar = sorted(fm['ugly_narusheno'], key=lambda v: -abs(v['grad'])) + sorted(fm['fasad_narusheno'], key=lambda v: -v['cm'])
            if not nar:
                break
            u, v = _vinovnik(nar, st, faza)
            if u is None or _it >= int(R['forma_otkat_max']):    # откатывать нечего или цикл не сходится — шаг 1 не держит форму, план как у Клода
                for lv_ in geo.values():
                    for w in lv_[0]:
                        if w.get('id') is not None:
                            zap.setdefault(w['id'], 'сверка формы: форму не удержать — шаг откачен целиком')
                otkaty.append({'faza': faza, 'steny': 'все', 'prichina': _pochemu(v)})
                st = _sbor(zap, False)
                fm = forma_iskazhenie(plan, st['cur'], R, _svoi_ugol(st))
                break
            if lestnica and 'grad' in v and len(u['ban']) == 1 and _stupen_nizhe(u['ban'][0], st):   # повернулась сверх общего — меньший поворот вместо отказа
                stupeni.append({'faza': faza, 'stena': u['ban'][0], 'dolya': lestnica[stup[u['ban'][0]]], 'prichina': _pochemu(v)})
                continue
            _it += 1
            for wid in u['ban']:
                zap.setdefault(wid, _pochemu(v))
            otkaty.append({'faza': faza, 'steny': sorted(u['ban']), 'prichina': _pochemu(v)})
        if otkaty and otkaty[-1]['steny'] == 'все':
            break
    cur, prinyaty, pred, uz, ps = st['cur'], st['prinyaty'], st['pred'], st['uzly'], st['ps']
    zh['svodka']['otkat_formy'] += st['otk'] + len(otkaty)
    if uz:
        zh['svodka']['uzly'] = [c['uzel'] for c in uz]
    if ps:
        zh['svodka']['po_sosedyam'] = len(ps)
    for (li, i), p in pred.items():
        wid = geo[li][0][i].get('id')
        if wid in zap and p['reshenie'] == 'net' and not str(p.get('prichina') or '').startswith('сверка формы'):
            p['prichina'] = zap[wid]
    if forma_on and fm is not None:
        zh['svodka']['forma'] = dict(fm, otkat=otkaty)
        if stupeni:
            zh['svodka']['forma']['lestnica'] = stupeni
    for key in sorted(pred):
        p = pred[key]
        if p['reshenie'] == 'dvigat':                            # предложение, не дошедшее до переноса (на всякий случай)
            p.update(reshenie='net', prichina='не перенесена')
        zh['steny'].append(p)
    if tochki is not None:                                   # диагностика точек листа (при ВЫКЛ — только сверка, без вмешательства)
        if not tochki_zh:
            tochki_zh = _tch().svodka_sverki(_tch().sverit(tochki['steny']))
        po = {(r.get('uroven'), r.get('id')): r for r in zh['steny'] if r.get('tochka') and r['reshenie'] == 'podtyanuta'}
        zh['svodka']['tochki'] = dict(tochki_zh, vkl=vkl_t, sdvinuto_b=sum(r['tochka'] == 'b' for r in po.values()), sdvinuto_v=sum(r['tochka'] == 'v' for r in po.values()),
                                      derzhat=[d for d in tochki_zh.get('derzhat', []) if (d['uroven'], d['id']) in po])
    sv = zh['svodka']
    pr = Counter()
    for r in zh['steny']:
        sv['vsego'] += 1
        if r['reshenie'] == 'podtyanuta':
            sv['podtyanuto'] += 1
            if r.get('ochered') == 'А':
                sv['a'] += 1
            elif r.get('ochered') == 'Б':
                sv['b'] += 1
            if r.get('vida'):
                sv['vida'] = sv.get('vida', 0) + 1
            if r.get('polosa'):
                sv['polosa']['podtyanuto'] = sv['polosa'].get('podtyanuto', 0) + 1
        elif r['reshenie'] == 'na_meste':
            sv['na_meste'] += 1
        else:
            sv['ostavleno'] += 1
            pr[r.get('prichina') or '—'] += 1
        sv['gnutye'] += bool(r.get('gnutaya') or (r.get('b') or {}).get('gnutaya'))
    sv['prichiny'] = dict(pr.most_common())
    if R.get('izgib_lista'):
        sv['izgib'] = izgib_lista(zh['steny'], R)
    if R.get('izgib_soosnye'):
        sv.setdefault('izgib', {}).update(soosnye_razoshlis(plan, cur if prinyaty else plan, pred, k, R))
    return (cur if prinyaty else plan), zh


def _soosnye_gruppy(wcm, R):
    """[[индексы]] — стены одной прямой Клода (не обязательно смежные): угол ≤ izgib_soosnye_ugol_grad, оба конца в cep_zazor_cm от прямой другой."""
    n = len(wcm)
    sn = math.sin(math.radians(R['izgib_soosnye_ugol_grad']))
    par = list(range(n))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(n):
        A, B = wcm[i]
        Li = float(np.hypot(*(B - A)))
        if Li < 1e-6:
            continue
        ui = (B - A) / Li
        ni = np.array([-ui[1], ui[0]])
        for j in range(i + 1, n):
            C, D = wcm[j]
            Lj = float(np.hypot(*(D - C)))
            if Lj < 1e-6:
                continue
            uj = (D - C) / Lj
            if abs(float(ui[0] * uj[1] - ui[1] * uj[0])) <= sn and max(abs(float((C - A) @ ni)), abs(float((D - A) @ ni))) <= R['cep_zazor_cm']:
                par[f(i)] = f(j)
    gr = {}
    for i in range(n):
        gr.setdefault(f(i), []).append(i)
    return [g for g in gr.values() if len(g) > 1]


def _razoshlis_cm(ab, cd):
    """насколько две стены не на одной прямой, см: наибольшее удаление концов одной от прямой другой (меньшее из двух направлений) — и уступ, и разворот."""
    def ot(p, q):
        (A, B), (C, D) = p, q
        u = (B - A) / max(float(np.hypot(*(B - A))), 1e-9)
        nn = np.array([-u[1], u[0]])
        return max(abs(float((C - A) @ nn)), abs(float((D - A) @ nn)))
    return min(ot(ab, cd), ot(cd, ab))


def soosnye_razoshlis(plan0, plan1, pred, k, R):
    """второй признак листа «изгиб» — «соосные разошлись» (директор router 01.12, TG 3149; Воронеж: правая наружная одной линии Клода легла w7–w8 на 24 см,
    w10–w11 на 18–19 см — огрех у двери): стены одной прямой Клода, обе найденные на листе (подтянута своей полосой/цепочкой или «на месте»; «по соседям»
    и оставленные не в счёт — их место не с листа), после подтяжки на разных параллелях или углах больше izgib_soosnye_cm. Уступ, который у Клода есть,
    — не одна прямая, не в счёт. → {'soosnye_cm' — наибольшее расхождение, 'soosnye_pary' — пар больше порога, 'soosnye_steny' — пара с наибольшим, 'soosnye_est'}."""
    hud, par, steny = 0.0, 0, []
    for li, (lv0, lv1) in enumerate(zip(plan0.get('levels') or [], plan1.get('levels') or [])):
        walls, w0, _o = _level_geom(lv0, k)
        _w, w1, _o = _level_geom(lv1, k)

        def nashli(i):
            p = pred.get((li, i)) or {}
            return p.get('reshenie') == 'na_meste' or (p.get('reshenie') == 'podtyanuta' and p.get('ochered') != 'по соседям')
        for gr in _soosnye_gruppy(w0, R):
            ok = [i for i in gr if nashli(i)]
            for a in range(len(ok)):
                for b in range(a + 1, len(ok)):
                    i, j = ok[a], ok[b]
                    d = _razoshlis_cm(w1[i], w1[j])
                    par += d > R['izgib_soosnye_cm']
                    if d > hud:
                        hud, steny = d, [walls[i].get('id'), walls[j].get('id')]
    return {'soosnye_cm': round(hud, 1), 'soosnye_pary': int(par), 'soosnye_steny': steny, 'soosnye_est': par > 0}


def izgib_lista(steny, R):
    """признак листа «изгиб» (владелец TG 3149: изгиб не лечим, людям — «план нужен ровный»; сперва детекция): стены, легшие ТОЛЬКО по кускам
    (полоса целиком не прошла, `polosa_kuski`), и наибольший прогиб дуги у них, см. `est` — стен ≥ izgib_sten_min и прогиб ≥ izgib_progib_cm_min.
    Служебное поле журнала и итога /try, текста человеку нет. → {'sten', 'progib_cm', 'est'}."""
    ku = [r for r in steny if r.get('reshenie') == 'podtyanuta' and (r.get('polosa_zamer') or {}).get('kandidat') == 'куски']
    pg = max((float(r['polosa_zamer'].get('progib_cm') or 0.0) for r in ku), default=0.0)
    return {'sten': len(ku), 'progib_cm': round(pg, 1), 'est': len(ku) >= int(R['izgib_sten_min']) and pg >= float(R['izgib_progib_cm_min'])}


def stroka(svodka: dict) -> str:
    """«Стены подтянуты к линиям листа: 2 из 31; на месте 20; оставлены 9 (вторая линия рядом 7, …)» — служебная строка."""
    if svodka.get('vyklyucheno'):
        return 'Подтяжка стен выключена'
    pr = ', '.join('%s %d' % (k, v) for k, v in list(svodka.get('prichiny', {}).items())[:4])
    z0 = svodka.get('shag0')
    s0 = ''
    if z0:
        s0 = ('Привязка уточнена по полосам: %+.1f, %+.1f см, поворот %+.2f°, масштаб %.3f. ' % (z0['dx_cm'], z0['dy_cm'], z0['povorot_deg'], z0['masshtab'])
              if z0.get('prinyat') else 'Привязка не уточнена (%s). ' % z0.get('prichina'))
    return s0 + 'Стены подтянуты к линиям листа: %d из %d; на месте %d; оставлены %d%s' % (
        svodka['podtyanuto'], svodka['vsego'], svodka['na_meste'], svodka['ostavleno'], ' (%s)' % pr if pr else '')
