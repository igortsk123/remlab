"""Сравнение двух вариантов привязки А и Б на одном листе с ОДНИМ знаменателем и проверкой вреда (T-20261203-14j; советник 152 § 3, внешний разбор TG 4381 § 3).

Зачем: общий счёт S прячет вред — на L17 он вырос (78→81) при явном зигзаге, на №5 (48→49) при перекошенной комнате.
Перечень стен и участков замораживается ДО сравнения по плану агента `ref`: длины — из него, проёмы (участки, которые не смотрим) — его же, переложенные на А и Б долями длины стены.
Каждая стена в каждом варианте — один из трёх классов: подтверждена / противоречит / неопределённо (стены нет в плане, мало выборок, тень). Стена из отчёта не пропадает.
Пометка «смотреть глазом» Б против А (`vred`, считается отдельно от S): подтверждённая стена перестала быть подтверждённой (рядом — на сколько см её сдвинули; сдвиг меньше
porcha_sdvig_min_cm — не вред, а чувствительность порога, список `chuvstvitelnost`) и НОВАЯ порча формы против `ref`
(перекос стены, ступенька на прямой линии, испорченная или самопересекающаяся комната). Числа — `rules/sudya_balkony.json`, ключи `porcha_*`. Ничего не меняет в планах."""
from __future__ import annotations

import copy
import math

import numpy as np

import sudya_balkony as SB
import sudya_nezavisimyj as SN

KLASS = {'na_meste': 'podtverzhdena', 'okno_poteryano': 'podtverzhdena', 'mimo': 'protivorechit', 'isporchena': 'protivorechit', 'net_dannyh': 'neopredelenno', 'neopredelenno': 'neopredelenno'}
KLASSY = ('podtverzhdena', 'protivorechit', 'neopredelenno')


def _walls(plan: dict) -> dict:
    return {w['id']: w for w in plan['levels'][0]['walls']}


def _ab(w: dict, k: float) -> tuple[np.ndarray, np.ndarray]:
    return np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k


def _dlina(w: dict, k: float) -> float:
    a, b = _ab(w, k)
    return float(np.hypot(*(b - a)))


def zamorozit_proemy(plan: dict, ref: dict) -> dict:
    """копия плана, где на общих стенах стоят проёмы `ref`, переложенные долями длины: оба варианта смотрят одни и те же участки."""
    p = copy.deepcopy(plan)
    k, kr = SN.UNIT.get(p.get('units', 'cm'), 1.0), SN.UNIT.get(ref.get('units', 'cm'), 1.0)
    wp, wr = _walls(p), _walls(ref)
    ops = [o for o in p['levels'][0].get('openings') or [] if o.get('wall') not in wr]
    for o in ref['levels'][0].get('openings') or []:
        i = o.get('wall')
        if i not in wp or i not in wr or _dlina(wr[i], kr) < 1e-6:
            continue
        m = _dlina(wp[i], k) / _dlina(wr[i], kr) * kr / k
        ops.append(dict(o, offset=float(o.get('offset') or 0.0) * m, width=float(o.get('width') or 0.0) * m))
    p['levels'][0]['openings'] = ops
    return p


def _peresekaet_sebya(P: np.ndarray) -> bool:
    def side(a, b, c):
        return float((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    n = len(P)
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            a, b, c, d = P[i], P[(i + 1) % n], P[j], P[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < -1e-9 and side(c, d, a) * side(c, d, b) < -1e-9:
                return True
    return False


def porcha_formy(plan: dict, ref: dict, cfg: dict, R: dict) -> set:
    """→ {(вид, id)}: 'perekos' стена повернулась от осей; 'komnata' площадь/стороны комнаты; 'peresechenie' контур комнаты; 'stupenka' две стены одной прямой разошлись."""
    k, kr = SN.UNIT.get(plan.get('units', 'cm'), 1.0), SN.UNIT.get(ref.get('units', 'cm'), 1.0)
    fm = SN.forma(plan, ref, dict(R, forma_ugol_grad=cfg['porcha_ugol_grad']))
    wp, wr = _walls(plan), _walls(ref)
    out = {('perekos', i) for i in fm['isporcheny_os'] if _dlina(wp[i], k) >= cfg['porcha_min_dlina_cm']}
    out |= {('komnata', i) for i in fm['komnaty_isporcheny']}
    for r in plan['levels'][0].get('rooms') or []:
        if r.get('polygon') and _peresekaet_sebya(np.asarray(r['polygon'], float)):
            out.add(('peresechenie', r['id']))
    ids = [i for i in wr if i in wp and _dlina(wr[i], kr) >= cfg['porcha_min_dlina_cm']]
    for x, i in enumerate(ids):
        a, b = _ab(wr[i], kr)
        u = (b - a) / np.linalg.norm(b - a)
        nr = np.array([-u[1], u[0]])
        for j in ids[x + 1:]:
            c, d = _ab(wr[j], kr)
            v = (d - c) / np.linalg.norm(d - c)
            if abs(float(u[0] * v[1] - u[1] * v[0])) > math.sin(math.radians(cfg['porcha_pryamaya_grad'])):
                continue
            if max(abs(float((c - a) @ nr)), abs(float((d - a) @ nr))) > cfg['porcha_pryamaya_cm']:
                continue
            gap, e, f = min((float(np.linalg.norm(p_ - q_)), ei, fi) for ei, p_ in enumerate((a, b)) for fi, q_ in enumerate((c, d)))
            if gap > cfg['porcha_pryamaya_razryv_cm']:
                continue
            a2, b2 = _ab(wp[i], k)
            end_j = _ab(wp[j], k)[f]
            u2 = (b2 - a2) / max(float(np.linalg.norm(b2 - a2)), 1e-9)
            otstup = abs(float((end_j - a2) @ np.array([-u2[1], u2[0]])))
            t = float(wr[i].get('thickness') or 0.0) * kr or 12.0
            if otstup > max(cfg['porcha_stupenka_k'] * t, cfg['porcha_stupenka_cm']):
                out.add(('stupenka', '%s+%s' % (i, j)))
    return out


def _sdvig_cm(i, A: dict, fa: dict, B: dict, fb: dict) -> float | None:
    """на сколько см лист-координаты концов стены в Б отличаются от А."""
    SN.sys_path_fix()
    import list_plana as LP
    import tolshchina as TL
    LP.trebovat_prostuyu(fa, 'сводка судьи, А')
    LP.trebovat_prostuyu(fb, 'сводка судьи, Б')
    pts = []
    for plan, fit in ((A, fa), (B, fb)):
        w = _walls(plan).get(i)
        if w is None:
            return None
        topx, s = TL.to_px_fn(fit)
        pts.append((np.asarray(topx(np.array(_ab(w, SN.UNIT.get(plan.get('units', 'cm'), 1.0)))), float), s))
    (P, s), (Q, _s) = pts
    d = min(max(np.linalg.norm(P[0] - Q[0]), np.linalg.norm(P[1] - Q[1])), max(np.linalg.norm(P[0] - Q[1]), np.linalg.norm(P[1] - Q[0])))
    return round(float(d) / s, 1)


def sravnit(ref: dict, A: dict, fa: dict, B: dict, fb: dict, g: np.ndarray, R: dict | None = None, cfg: dict | None = None) -> dict:
    """→ {'znamenatel_cm', 'a': {класс: см}, 'b': {...}, 'poteri': [{id, было, стало, sdvig_cm}], 'priobreteny': [id], 'porcha_novaya': [(вид, id)], 'porcha_ushla': [...], 'vred': bool}."""
    R = R or SN.load_rules()
    cfg = SB.load_rules() if cfg is None else cfg
    kr = SN.UNIT.get(ref.get('units', 'cm'), 1.0)
    dliny = {i: _dlina(w, kr) for i, w in _walls(ref).items()}
    maski = SN.Maski(g, R)
    st = []
    for plan, fit in ((A, fa), (B, fb)):
        sd = SN.sudya(zamorozit_proemy(plan, ref), g, fit, R, maski=maski, plan_ref=ref, balkony=cfg)
        st.append({i: KLASS[sd['steny'][i]['status']] if i in sd['steny'] else 'neopredelenno' for i in dliny})
    a, b = st
    summa = [{c: round(sum(L for i, L in dliny.items() if s[i] == c)) for c in KLASSY} for s in st]
    poteri = [{'id': i, 'bylo': a[i], 'stalo': b[i], 'sdvig_cm': _sdvig_cm(i, A, fa, B, fb)} for i in dliny if a[i] == 'podtverzhdena' and b[i] != 'podtverzhdena']
    melkie = [p for p in poteri if p['sdvig_cm'] is not None and p['sdvig_cm'] < cfg['porcha_sdvig_min_cm']]   # стену почти не двигали — это порог судьи, а не вред
    poteri = [p for p in poteri if p not in melkie]
    pa, pb = porcha_formy(A, ref, cfg, R), porcha_formy(B, ref, cfg, R)
    return {'znamenatel_cm': round(sum(dliny.values())), 'a': summa[0], 'b': summa[1], 'poteri': poteri, 'chuvstvitelnost': melkie,
            'priobreteny': [i for i in dliny if a[i] != 'podtverzhdena' and b[i] == 'podtverzhdena'],
            'porcha_novaya': sorted(pb - pa, key=str), 'porcha_ushla': sorted(pa - pb, key=str), 'vred': bool(poteri or pb - pa)}
