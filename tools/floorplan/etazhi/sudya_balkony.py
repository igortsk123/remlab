"""Балконы и «окно потеряно» для независимого судьи наложения (T-20261203-14j; владелец TG 3843–3846: «балконы не находятся»).

ЗАЧЕМ. Ограждение балкона/лоджии на листе — тонкая линия или пара тонких линий (рейка, рама остекления), а судья ищет толстую чернильную стену и красит
правильно лежащую стену «мимо». Ещё два источника ложного красного у балконов: проёмы, которые дорисовал КОД (`src: …_kodom` — на листе их нет, а их зона
выбрасывалась из проверки), и куски стены внутри стыка с другой стеной (там своих линий нет). Отдельно: наша стена сплошная, а на листе в этом месте окно.

Правило А (`vkl_tonkaya`): балконные стены проверяются по всей длине кроме стыков и проёмов агента; ограждение принимается по тонкой линии (одной или парой/рамой).
Правило А2 (`vkl_privyazka`): ограждение, не лежащее на своей тонкой линии, переносится параллельно на неё (соседние стены удлиняются по своей прямой — углы те же).
Правило Б (`vkl_okno`): стена «мимо», а на сплошном по плану участке лист рисует окно (≥ 3 тонких линии вдоль стены) — статус «окно потеряно», не «мимо».
Правило Ф (`vkl_fon`): не принятая стена смотрится на выровненном фоне (лист / фон): бледная линия — «на месте» (`element` = blednaya), тёмный фон — «неопределённо».
Правила А и Ф только добавляют: принятую прежним расчётом стену не пересматривают и не двигают. Где граница — `status`, чем обозначена — `element`
(stena / ograzhdenie / okno / blednaya / net / neopredelenno). Сравнение двух привязок с одним знаменателем и проверкой вреда — `sudya_svodka.py`.

Числа — `rules/sudya_balkony.json` (`_описание` у каждого). Всё выключено → судья и план как без этого файла."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import cv2
import numpy as np

import sudya_nezavisimyj as SN

HERE = Path(__file__).resolve().parent
OUT_WORDS = ('балкон', 'лоджи', 'террас', 'веранд', 'тамбур', 'balcon', 'terrace', 'loggia', 'veranda')
KEYS = ('vkl_tonkaya', 'vkl_privyazka', 'vkl_okno', 'vkl_fon')


def load_rules(path=None) -> dict:
    return json.loads(Path(path or HERE / 'rules' / 'sudya_balkony.json').read_text(encoding='utf-8'))


def vklyucheno(cfg: dict | None) -> bool:
    return bool(cfg) and any(cfg.get(k) for k in KEYS)


def ulichnaya(room: dict) -> bool:
    return room.get('use') in ('balcony', 'outdoor') or room.get('ceiling') is False or any(w in str(room.get('name') or '').lower() for w in OUT_WORDS)


def _k_cm(plan: dict) -> float:
    return SN.UNIT.get(plan.get('units', 'cm'), 1.0)


def vidy_sten(plan: dict, cfg: dict) -> dict:
    """{id: {'balkon': стена на контуре уличной комнаты, 'ograzhdenie': это ограждение/остекление (тонкая линия листа), 'kod': проёмы дорисованы кодом}}."""
    k = _k_cm(plan)
    out = {}
    for lv in plan.get('levels') or []:
        rooms = [r for r in lv.get('rooms') or [] if r.get('polygon')]
        for w in lv.get('walls') or []:
            a, b = np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k
            L = float(np.hypot(*(b - a)))
            if L < 1e-6:
                continue
            adj = []
            for r in rooms:
                P = np.asarray(r['polygon'], float) * k
                n_on = sum(1 for f in (0.2, 0.5, 0.8) if min(SN._dist_otrezok(a + f * (b - a), P[i], P[(i + 1) % len(P)]) for i in range(len(P))) <= cfg['sosed_cm'])
                if n_on >= 2:
                    adj.append(r)
            ul = [r for r in adj if ulichnaya(r)]
            t_cm = float(w.get('thickness') or 0.0) * k or 12.0
            ops = [o for o in lv.get('openings') or [] if o.get('wall') == w.get('id')]
            okna = sum(float(o.get('width') or 0.0) * k for o in ops if o.get('type') == 'window')
            vneshnyaya = w.get('kind') != 'interior'
            nizkaya = w.get('height') is not None and float(w['height']) * k <= cfg['ograzhdenie_vysota_cm']
            tonkaya = t_cm <= cfg['ograzhdenie_tolshchina_cm']
            ogr = tonkaya and ((ul and (nizkaya or len(ul) == len(adj))) or (vneshnyaya and okna >= cfg['ograzhdenie_dolya_okon'] * L))
            out[w.get('id')] = {'balkon': bool(ul) or bool(ogr), 'ograzhdenie': bool(ogr)}
    return out


def stykovye(st: dict, S: list, cfg: dict) -> tuple[float, float]:
    """длины (px) у начала и конца стены, лежащие внутри стыка с неколлинеарной стеной: там у стены нет своих линий."""
    res = []
    for P in (st['p0'], st['p1']):
        trim = 0.0
        for o in S:
            if o is st or o['id'] == st['id'] or abs(float(st['u'][0] * o['u'][1] - st['u'][1] * o['u'][0])) < math.sin(math.radians(cfg['styk_ugol_grad'])):
                continue
            if SN._dist_otrezok(P, o['p0'], o['p1']) <= (o['t_px'] + st['t_px']) / 2 + cfg['styk_zapas_px']:
                trim = max(trim, o['t_px'] / 2 + cfg['styk_zapas_px'])
        res.append(min(trim, cfg['styk_max_dolya'] * st['L']))
    return res[0], res[1]


def _dolya_proemov(plan: dict, wid, s_px_cm: float, ts: np.ndarray, L_px: float, zapas_cm: float, berem) -> np.ndarray:
    """булева маска выборок (доли ts длины стены), попавших в проёмы стены wid, отобранные berem(o)."""
    k = _k_cm(plan)
    m = np.zeros(len(ts), bool)
    Lcm = L_px / s_px_cm
    for lv in plan.get('levels') or []:
        for o in lv.get('openings') or []:
            if o.get('wall') != wid or not berem(o):
                continue
            off, wd = float(o.get('offset') or 0.0) * k, float(o.get('width') or 0.0) * k
            m |= (ts >= (off - zapas_cm) / Lcm) & (ts <= (off + wd + zapas_cm) / Lcm)
    return m


def _iz_koda(o: dict) -> bool:
    return str(o.get('src') or '').endswith('_kodom')


def vyborki(plan: dict, st: dict, S: list, s: float, vid: dict, cfg: dict, R: dict) -> np.ndarray | None:
    """доли выборок балконной стены: вся длина кроме стыков и проёмов агента (у ограждения окна — это и есть рисунок листа, они проверяются). None — вышло меньше min_vyborok."""
    a, b = stykovye(st, S, cfg)
    n = max(int(st['L'] / R['shag_px']), 1)
    ts = (np.arange(n) + 0.5) / n
    keep = (ts * st['L'] >= a) & (ts * st['L'] <= st['L'] - b)
    if vid['ograzhdenie']:
        berem = lambda o: o.get('type') != 'window' and not _iz_koda(o)  # noqa: E731
    else:
        berem = lambda o: not _iz_koda(o)  # noqa: E731
    keep &= ~_dolya_proemov(plan, st['id'], s, ts, st['L'], R['proem_zapas_cm'], berem)
    return ts[keep] if int(keep.sum()) >= R['min_vyborok'] else None


def _tonkie(row: np.ndarray, off: np.ndarray, s: float, cfg: dict) -> bool:
    """поперёк стены есть тонкая линия или группа тонких линий (двойная линия, рама), и ось стены лежит в её пределах."""
    runs = SN._runs(row > 0.5, off, 0.0)
    thin = max(cfg['liniya_min_px'], cfg['liniya_max_cm'] * s)
    zazor = cfg['gruppa_zazor_cm'] * s
    span = max(cfg['liniya_min_px'], cfg['gruppa_max_cm'] * s)
    m = max(cfg['os_zapas_px'], cfg['os_zapas_cm'] * s)
    for i, (a, b) in enumerate(runs):
        if b - a > thin:
            continue
        end = b
        j = i
        while True:
            if a - m <= 0.0 <= end + m:
                return True
            j += 1
            if j >= len(runs) or runs[j][1] - runs[j][0] > thin or runs[j][0] - end > zazor or runs[j][1] - a > span:
                break
            end = runs[j][1]
    return False


def na_tonkoj(st: dict, maski, s: float, cfg: dict, R: dict, sdvig_px: float = 0.0) -> np.ndarray:
    """по выборкам st['t']: ограждение лежит на тонкой линии листа (тёмные и светлые чернила); sdvig_px — пробный параллельный перенос стены."""
    st2 = dict(st, p0=st['p0'] + sdvig_px * st['n'], p1=st['p1'] + sdvig_px * st['n'])
    kz = SN.kz_dlya(max(st['t_px'], cfg['okno_chernil_px']), R)
    st2['t_px'] = max(st['t_px'], cfg['gruppa_max_cm'] * s)                      # ширина профиля — под раму ограждения, а не под тонкую стену плана
    f = maski.float_(kz, svet=True)
    off, v = SN._profil(f, st2, R)
    ok = np.array([_tonkie(row, off, s, cfg) for row in v], bool)
    if ok.any() and _prodolzhaetsya(st2, f, s, cfg, R):                         # та же линия идёт дальше в обе стороны — это грань стены дома, а не ограждение
        ok[:] = False
    return ok


def _prodolzhaetsya(st: dict, f: np.ndarray, s: float, cfg: dict, R: dict) -> bool:
    """линия по оси стены продолжается ЗА обоими её концами (от prodolzhenie_ot_cm до prodolzhenie_do_cm): ограждение кончается на углах балкона, грань стены дома — нет."""
    d = np.arange(cfg['prodolzhenie_ot_cm'] * s, cfg['prodolzhenie_do_cm'] * s, R['shag_px']) / st['L']
    if not len(d):
        return False
    for ts in (-d, 1.0 + d):
        off, v = SN._profil(f, dict(st, t=ts), R)
        if np.mean([_tonkie(row, off, s, cfg) for row in v]) < cfg['prodolzhenie_dolya']:
            return False
    return True


def po_balkonu(plan: dict, st: dict, S: list, s: float, vid: dict, maski, cfg: dict, R: dict):
    """правило А для одной стены → (стена с новыми выборками, «на месте» по выборкам) или None."""
    ts = vyborki(plan, st, S, s, vid, cfg, R)
    if ts is None:
        return None
    st2 = dict(st, t=ts)
    if vid['ograzhdenie']:
        if st['L'] / s < cfg['a_min_dlina_cm']:                                # короткий кусок: любая случайная черта (откос окна) покрывает его целиком
            return None
        wide = dict(st2, t_px=max(st['t_px'], cfg['gruppa_max_cm'] * s))
        f = maski.float_(SN.kz_dlya(max(st['t_px'], cfg['okno_chernil_px']), R), svet=True)
        if _prodolzhaetsya(wide, f, s, cfg, R):                                # грань стены дома: не принимать ни как тонкую линию, ни как «сплошную» тонкую стену
            return None
    kz = SN.kz_dlya(st2['t_px'], R)
    off, v = SN._profil(maski.float_(kz), st2, R)
    ok = SN._po_vyborkam(maski, st2, kz, off, v, R)
    if vid['ograzhdenie']:
        ok = ok | na_tonkoj(st2, maski, s, cfg, R)
    return st2, ok


def _zelyonye(plan: dict, g: np.ndarray, fit: dict, cfg: dict, R: dict, maski) -> set:
    sd = SN.sudya(plan, g, fit, R, maski=maski, balkony=dict(cfg, vkl_privyazka=False, vkl_okno=False, vkl_tonkaya=True))
    return {i for i, q in sd['steny'].items() if q['status'] == 'na_meste'}


def _okonnaya_gruppa(lines: list, t: float, s: float, cfg: dict, R: dict) -> list | None:
    """окно на листе — ТЕСНАЯ группа линий (разрозненные черты: мебель, грани стены — не окно) шириной под стену и с серединой у оси (иначе стена сдвинута: это «мимо»)."""
    zazor = max(cfg['okno_zazor_px'], cfg['gruppa_zazor_cm'] * s)
    gruppy: list = []
    for x, y in lines:
        if gruppy and x - gruppy[-1][-1][1] <= zazor:
            gruppy[-1].append((x, y))
        else:
            gruppy.append([(x, y)])
    dopusk = max(min(cfg['okno_dopusk_k'] * t, cfg['okno_dopusk_cm'] * s), R['dopusk_min_px'])
    for g in gruppy:
        lo, hi = g[0][0], g[-1][1]
        if len(g) >= cfg['okno_min_linij'] and cfg['okno_razmah_min_k'] * t <= hi - lo <= cfg['okno_razmah_max_k'] * t + 3.0 and abs(0.5 * (lo + hi)) <= dopusk:
            return g
    return None


def _samyj_dlinnyj_chuzhoj(okno: np.ndarray, v_plane: np.ndarray) -> int:
    """самый длинный сплошной участок окна листа, НЕ задевающий проёмы плана: задевающий — это то же окно с другой шириной, а не потерянное."""
    best, i, n = 0, 0, len(okno)
    while i < n:
        if not okno[i]:
            i += 1
            continue
        j = i
        while j < n and okno[j]:
            j += 1
        if not v_plane[i:j].any():
            best = max(best, j - i)
        i = j
    return best


def po_fonu(st: dict, s: float, maski, cfg: dict, R: dict):
    """не принятая стена при выровненном фоне (лист / фон; фон — морфологическое закрытие + размытие): → ('blednaya', ok) — линия на месте, но бледнее чернил;
    ('neopredelenno', None) — фон вдоль стены заметно темнее основного фона ЭТОГО листа (тень, сгиб), «стены нет» сказать нельзя; None — фон читается, линии нет."""
    if 'fon' not in maski.kesh:
        k = int(max(cfg['fon_okno_cm'] * s, cfg['fon_okno_px'])) | 1
        fon = cv2.morphologyEx(maski.g, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
        fon = cv2.blur(fon, (k, k)).astype(np.float32)
        eq = np.clip(maski.g.astype(np.float32) * 255.0 / np.maximum(fon, 1.0), 0, 255)
        porog = max(cfg['fon_temnyj_otn'] * float(np.median(fon)), cfg['fon_temnyj_min'])   # серая бумага читается: тень — это темнее СВОЕГО листа
        maski.kesh['fon'] = (fon, (eq < 255.0 - cfg['fon_kontrast']).astype(np.float32), porog)
    fon, ink, porog = maski.kesh['fon']
    if not len(st['t']):
        return None
    _off, yarkost = SN._profil(fon, st, R)
    if float(np.median(yarkost[:, yarkost.shape[1] // 2])) < porog:
        return 'neopredelenno', None
    off, v = SN._profil(ink, st, R)
    ok = np.array([SN._na_meste(off, row, st['t_px'], R) for row in v], bool)
    if len(ok) >= R['min_vyborok'] and ok.mean() >= cfg['dolya_a']:
        return 'blednaya', ok
    return None


def okno_poteryano(plan: dict, st: dict, S: list, s: float, maski, cfg: dict, R: dict) -> dict | None:
    """стена «мимо»: на сплошном по плану участке лист рисует окно → {'dlina_cm', 'dolya_okno', 'dolya_vsego'}, иначе None."""
    a, b = stykovye(st, S, cfg)
    n = max(int(st['L'] / R['shag_px']), 1)
    ts = (np.arange(n) + 0.5) / n
    ts = ts[(ts * st['L'] >= a) & (ts * st['L'] <= st['L'] - b)]
    if len(ts) < R['min_vyborok']:
        return None
    t = st['t_px']
    off, v = SN._profil(maski.float_(SN.kz_dlya(t, R), svet=True), dict(st, t=ts), R)
    _off, vt = SN._profil(maski.float_(SN.kz_dlya(t, R)), dict(st, t=ts), R)
    seg = max(2, int(round(max(cfg['okno_otrezok_px'], cfg['okno_otrezok_cm'] * s) / R['shag_px'])))
    seg = min(seg, len(ts))
    thin = max(cfg['liniya_min_px'], cfg['liniya_max_cm'] * s)
    band = np.abs(off) <= cfg['okno_polosa_k'] * t + 2.0
    okno = np.zeros(len(ts), bool)
    starts = list(range(0, len(ts) - seg + 1, max(1, seg // 2))) + [len(ts) - seg]
    for i0 in starts:
        pers = (v[i0:i0 + seg] > 0.5).mean(axis=0)                                # линия окна идёт ВДОЛЬ стены: на каждой выборке отрезка в одном и том же смещении (штриховка стены так не стоит)
        lines = [(x, y) for x, y in SN._runs((pers >= cfg['okno_postoyanstvo']) & band, off, 0.0) if y - x <= thin]
        lines = _okonnaya_gruppa(lines, t, s, cfg, R)
        if lines is None:
            continue
        lo, hi = lines[0][0], lines[-1][1]
        mezhdu = (off >= lo) & (off <= hi)
        for x, y in lines:
            mezhdu &= ~((off >= x - 0.5) & (off <= y))
        if not mezhdu.any() or float(pers[mezhdu].mean()) > cfg['okno_mezhdu_max']:
            continue
        okno[i0:i0 + seg] = True
    if not okno.any():
        return None
    v_plane = _dolya_proemov(plan, st['id'], s, ts, st['L'], R['proem_zapas_cm'], lambda o: not _iz_koda(o))
    dlina_cm = float(_samyj_dlinnyj_chuzhoj(okno, v_plane)) * R['shag_px'] / s
    ok = np.array([SN._na_meste(off, row, t, R) for row in vt], bool)
    vsego = float((ok | okno).mean())
    if dlina_cm < cfg['okno_min_dlina_cm'] or vsego < R['dolya_na_meste']:
        return None
    return {'dlina_cm': round(dlina_cm, 1), 'dolya_okno': round(float(okno.mean()), 3), 'dolya_vsego': round(vsego, 3)}


def _peresechenie(p, d, q, e):
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 1e-9:
        return None
    return p + d * (((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den)


def _perenesti(plan: dict, wid, disp: np.ndarray, cfg: dict) -> dict | None:
    """план с параллельно перенесённой стеной wid (disp — в единицах плана): соседние стены удлиняются по своей прямой, комнаты и проёмы едут с концами.
    None — соседняя стена повернулась бы больше privyazka_ugol_grad или схлопнулась."""
    out = copy.deepcopy(plan)
    k = _k_cm(plan)
    tol = cfg['uzel_cm'] / k
    for lv in out['levels']:
        w = next((q for q in lv['walls'] if q.get('id') == wid), None)
        if w is None:
            continue
        a, b = np.asarray(w['from'], float), np.asarray(w['to'], float)
        d = (b - a) / max(float(np.hypot(*(b - a))), 1e-9)
        moves = []
        for end in (a, b):
            new = end + disp
            for o in lv['walls']:
                if o is w:
                    continue
                for key, other in (('from', 'to'), ('to', 'from')):
                    if float(np.hypot(*(np.asarray(o[key], float) - end))) > tol:
                        continue
                    e = np.asarray(o[key], float) - np.asarray(o[other], float)
                    e = e / max(float(np.hypot(*e)), 1e-9)
                    if abs(float(d[0] * e[1] - d[1] * e[0])) >= math.sin(math.radians(cfg['styk_ugol_grad'])):
                        x = _peresechenie(end + disp, d, np.asarray(o[key], float), e)
                        if x is not None and float(np.hypot(*(x - end))) <= cfg['privyazka_uzel_k'] * float(np.hypot(*disp)):
                            new = x
            moves.append((end, new))

        def nov(p):
            p = np.asarray(p, float)
            for old, new in moves:
                if float(np.hypot(*(p - old))) <= tol:
                    return p + (new - old)
            return None

        for o in lv['walls']:
            f0, t0 = np.asarray(o['from'], float), np.asarray(o['to'], float)
            f1, t1 = nov(f0), nov(t0)
            if f1 is None and t1 is None:
                continue
            f1, t1 = f0 if f1 is None else f1, t0 if t1 is None else t1
            u0, u1 = t0 - f0, t1 - f1
            L0, L1 = float(np.hypot(*u0)), float(np.hypot(*u1))
            if L1 * k < cfg['uzel_cm'] * 2 or L0 < 1e-9:
                return None
            ang = math.degrees(math.acos(float(np.clip(np.dot(u0, u1) / (L0 * L1), -1, 1))))
            if ang > cfg['privyazka_ugol_grad']:
                return None
            o['from'], o['to'] = [round(float(v), 4) for v in f1], [round(float(v), 4) for v in t1]
            sd = float(np.dot(f1 - f0, u0 / L0))                                  # начало уехало вдоль стены — проёмы остаются на месте листа
            for op in lv.get('openings') or []:
                if op.get('wall') == o.get('id') and op.get('offset') is not None and abs(sd) > 1e-6:
                    op['offset'] = round(max(float(op['offset']) - sd, 0.0), 4)
        for r in lv.get('rooms') or []:
            if r.get('polygon'):
                r['polygon'] = [p if nov(p) is None else [round(float(v), 4) for v in nov(p)] for p in r['polygon']]
        return out
    return None


def privyazat(plan: dict, g: np.ndarray, fit: dict, cfg: dict | None = None, R: dict | None = None, maski=None) -> tuple[dict, list]:
    """правило А2: ограждения, не лежащие на тонкой линии, переносятся параллельно на неё. → (план, [{'id','sdvig_cm','bylo','stalo'}]); выключено — тот же объект."""
    cfg = cfg or load_rules()
    if not cfg.get('vkl_privyazka'):
        return plan, []
    R = R or SN.load_rules()
    maski = maski or SN.Maski(g, R)
    zh = []
    zel = _zelyonye(plan, g, fit, cfg, R, maski)
    for wid, vid in vidy_sten(plan, cfg).items():
        if not vid['ograzhdenie'] or wid in zel:                                    # принятую судьёй стену не двигаем
            continue
        S, s = SN.steny_px(plan, fit, R)
        st = next((x for x in S if x['id'] == wid), None)
        if st is None:
            continue
        ts = vyborki(plan, st, S, s, vid, cfg, R)
        if ts is None or st['L'] / s < cfg['privyazka_min_dlina_cm']:
            continue
        st = dict(st, t=ts)
        bylo = float(na_tonkoj(st, maski, s, cfg, R).mean())
        if bylo >= cfg['dolya_a']:
            continue
        D = int(round(cfg['privyazka_poisk_cm'] * s))
        dd = np.arange(-D, D + 1)
        fr = np.array([na_tonkoj(st, maski, s, cfg, R, float(d)).mean() for d in dd])
        if not len(fr) or fr.max() < cfg['privyazka_dolya']:
            continue
        good = dd[fr >= max(cfg['privyazka_dolya'], fr.max() - cfg['privyazka_razbros'])]
        d0 = good[np.argmin(np.abs(good))]
        run = [d for d in good if abs(d - d0) <= max(2, int(round(cfg['gruppa_max_cm'] * s)))]
        d = float(np.mean(run))                                                   # середина полосы подходящих сдвигов — середина линии/рамы
        # px → единицы плана: линейная часть привязки
        import tolshchina as TL
        topx, _s = TL.to_px_fn(fit)
        P = np.asarray(topx(np.array([[0.0, 0.0], [100.0, 0.0], [0.0, 100.0]])), float)
        M = np.array([P[1] - P[0], P[2] - P[0]]).T / 100.0
        disp = np.linalg.solve(M, d * st['n']) / _k_cm(plan)
        novyj = _perenesti(plan, wid, disp, cfg)
        if novyj is None:
            zh.append({'id': wid, 'sdvig_cm': round(d / s, 1), 'bylo': round(bylo, 2), 'otkaz': 'форма соседней стены'})
            continue
        zel2 = _zelyonye(novyj, g, fit, cfg, R, maski)
        if zel - zel2:                                                                # перенос испортил принятую соседнюю стену — не переносим
            zh.append({'id': wid, 'sdvig_cm': round(d / s, 1), 'bylo': round(bylo, 2), 'otkaz': 'соседняя стена сошла с линии: ' + ','.join(sorted(map(str, zel - zel2)))})
            continue
        plan, zel = novyj, zel2
        zh.append({'id': wid, 'sdvig_cm': round(d / s, 1), 'bylo': round(bylo, 2), 'stalo': round(float(fr.max()), 2)})
    return plan, zh
