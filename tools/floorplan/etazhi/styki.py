"""«Стыки Claude не рвём» (T-20261207-04 (г), совет 273 и поправки Astra 27; владелец TG 3906–3910).

ЗАЧЕМ. Шаги подгонки двигают стены по отдельности, и угол или Т-стык, который был у Claude, расходится. Это НАША порча — её и восстанавливаем; висячие концы самого
Claude не трогаются, чернила не читаются.

1. Починка ПЕРЕСЕЧЕНИЕМ прямых: угол — обе стены продлеваются/подрезаются каждая по своей прямой до общей точки; Т-стык — конец примыкающей до прямой другой стены,
   точка обязана попасть на её отрезок. Прямые стен не меняются. Правка отменяется, если она рвёт другой стык или цепочку, переворачивает стену, даёт новое
   пересечение стен, не оставляет места проёму или ставит примыкание в проём; также не чиним почти параллельные (`styki_ugol_min_grad`), дальше потолка
   min(`styki_potolok_cm`, `styki_potolok_dolya` × короче из двух стен) и стены, которые двигал человек.
2. Что так не восстановилось — ОТКАТ виновной правки: стены стыка возвращаются на положение прошлой стадии (после шага 1, затем — как у Claude), пока не останется
   порванных стыков и новых изломов. Порванный план дальше не идёт (кроме стен человека — они в журнале `ostalis`).

Разошедшийся стык определяет `pryamye_linii.narusheniya` (типы `ugol` и `styk`, допуск `pl_pryamo_px` точек листа). Выключатель — `rules/plastilin.json` → `vkl_styki_ne_rvem`."""
from __future__ import annotations

import copy
import math

import numpy as np

import pryamye_linii as PR

UNIT = PR.UNIT
STYKI = ('ugol', 'styk')


def _peresechenie(w, v):
    """точка пересечения прямых двух стен → (точка, угол между прямыми 0…90°) или (None, угол)."""
    d, e = w[1] - w[0], v[1] - v[0]
    z = float(d[0] * e[1] - d[1] * e[0])
    ugol = math.degrees(math.asin(min(1.0, abs(z) / max(float(np.hypot(*d) * np.hypot(*e)), 1e-9))))
    if abs(z) < 1e-9:
        return None, ugol
    r = v[0] - w[0]
    t = float(r[0] * e[1] - r[1] * e[0]) / z
    return w[0] + d * t, ugol


def _krest(a, b, eps=1.0):
    """отрезки пересекаются крест-накрест: точка дальше eps см от концов обоих."""
    P, _u = _peresechenie(a, b)
    if P is None:
        return False
    for w in (a, b):
        d = w[1] - w[0]
        L = float(np.hypot(*d))
        if L < 1e-6 or not (eps < float((P - w[0]) @ d) / L < L - eps):
            return False
    return True


def _klyuch(v):
    return (v['tip'], tuple(v['nomera']), tuple(v.get('koncy') or ()))


def _proemy(lv, i, k):
    """проёмы стены: [(начало, ширина) см]."""
    return [(float(o.get('offset') or 0.0) * k, float(o.get('width') or 0.0) * k) for o in lv.get('openings') or [] if o.get('wall') == i and o.get('offset') is not None]


def _vhod(lv_ref, lv, k0, k):
    """стены уровня, что есть в обоих планах: (стены по id, id, «до» — как у Claude, текущие концы см, проёмы {id: [(начало, ширина) см]})."""
    A = {w.get('id'): (np.asarray(w['from'], float) * k0, np.asarray(w['to'], float) * k0) for w in lv_ref.get('walls') or []}
    steny = {w.get('id'): w for w in lv.get('walls') or []}
    ids = [i for i in A if i in steny]
    cur = [[np.asarray(steny[i]['from'], float) * k, np.asarray(steny[i]['to'], float) * k] for i in ids]
    return steny, ids, [A[i] for i in ids], cur, {i: _proemy(lv, i, k) for i in ids}


def _off(n, c, ids, ishodnye, nachalo):
    """проёмы стены n в положении c: сдвиг начала стены вычтен (проём стоит на прежнем месте)."""
    u = (ishodnye[n][1] - ishodnye[n][0]) / max(PR._dlina(ishodnye[n]), 1e-9)
    nazad = float((c[n][0] - ishodnye[n][0]) @ u)
    return [(o - nazad, w) for o, w in nachalo[ids[n]]]


def _zapisat(lv, steny, ids, ishodnye, cur, nachalo, k, R) -> bool:
    """новые концы → стены, проёмы, вершины комнат у сдвинутых концов. → меняли ли."""
    uzel = float(R['pl_uzel_cm'])
    sdvinuty = []
    for n, i in enumerate(ids):
        staroe, novoe = ishodnye[n], cur[n]
        if all(np.allclose(a, b) for a, b in zip(staroe, novoe)):
            continue
        w = steny[i]
        w['from'], w['to'] = ([round(float(x) / k, 4) for x in p] for p in novoe)
        novye_off = iter(_off(n, cur, ids, ishodnye, nachalo))
        for o in lv.get('openings') or []:
            if o.get('wall') == i and o.get('offset') is not None:
                a, shirina = next(novye_off)
                o['offset'] = round(min(max(a, 0.0), max(PR._dlina(novoe) - shirina, 0.0)) / k, 4)
        sdvinuty += [(a, b) for a, b in zip(staroe, novoe) if not np.allclose(a, b)]
    for r in lv.get('rooms') or []:
        Pg = r.get('polygon')
        for t, p in enumerate(Pg or []):
            q = np.asarray(p, float) * k
            d, b = min(((float(np.hypot(*(q - a))), b) for a, b in sdvinuty), key=lambda x: x[0], default=(1e18, None))
            if d <= uzel:
                Pg[t] = [round(float(x) / k, 4) for x in b]
    return bool(sdvinuty)


def _uroven(lv_ref, lv, lv_prezh, k0, k, kp, s, R, bez, li, zh):
    steny, ids, do, cur, nachalo = _vhod(lv_ref, lv, k0, k)
    ishodnye = [[p.copy() for p in w] for w in cur]
    N = float(R['pl_pryamo_px'])

    def vse(c):
        return PR.narusheniya(do, c, s, R)
    bylo = {_klyuch(v) for v in vse(cur) if v['tip'] not in STYKI}            # повороты и изломы, что были до нас, — не наше дело

    def plohie(c):
        return [v for v in vse(c) if v['tip'] in STYKI or _klyuch(v) not in bylo]

    def off(n, c):
        return _off(n, c, ids, ishodnye, nachalo)

    # 1. пересечения
    postavlen = set()
    for v in sorted([x for x in vse(cur) if x['tip'] in STYKI], key=lambda x: (x['tip'] != 'ugol', x['px'])):
        if _klyuch(v) not in {_klyuch(x) for x in vse(cur)}:
            continue                                                        # уже сошёлся от соседней починки
        i, j = v['nomera']
        e, f = v['koncy']
        P, ugol = _peresechenie(cur[i], cur[j])
        why = None
        if P is None or ugol < float(R['styki_ugol_min_grad']):
            why = 'почти параллельны'
        else:
            potolok = min(float(R['styki_potolok_cm']), float(R['styki_potolok_dolya']) * min(PR._dlina(cur[i]), PR._dlina(cur[j])))
            koncy = [(i, e)] + ([(j, f)] if v['tip'] == 'ugol' else [])
            dvigat = [(n, c) for n, c in koncy if float(np.hypot(*(P - cur[n][c]))) * s > 0.05]
            novoe = [[p.copy() for p in w] for w in cur]
            for n, c in dvigat:
                novoe[n][c] = P.copy()
            vdol = float((P - cur[j][0]) @ (cur[j][1] - cur[j][0])) / max(PR._dlina(cur[j]), 1e-9)
            if any(ids[n] in bez for n, _c in dvigat):
                why = 'стену двигал человек'
            elif any(x in postavlen for x in dvigat):
                why = 'конец уже в другом стыке'
            elif any(float(np.hypot(*(P - ishodnye[n][c]))) > potolok for n, c in koncy):
                why = 'дальше потолка'
            elif v['tip'] == 'styk' and not (-1e-6 <= vdol <= PR._dlina(cur[j]) + 1e-6):
                why = 'точка за концом принимающей стены'
            elif v['tip'] == 'styk' and any(o < vdol < o + w for o, w in off(j, novoe)):
                why = 'примыкание попало бы в проём'
            elif any(float((novoe[n][1] - novoe[n][0]) @ (cur[n][1] - cur[n][0])) <= 0 for n, _c in dvigat):
                why = 'стена перевернулась бы'
            elif any(o < -0.5 or o + w > PR._dlina(novoe[n]) + 0.5 for n, _c in dvigat for o, w in off(n, novoe)
                     if (oo := off(n, cur)) and all(a >= -0.5 and a + b <= PR._dlina(cur[n]) + 0.5 for a, b in oo)):
                why = 'не остаётся места проёму'
            elif any(_krest(novoe[n], novoe[m]) and not _krest(cur[n], cur[m]) for n, _c in dvigat for m in range(len(ids)) if m != n):
                why = 'новое пересечение стен'
            elif {_klyuch(x) for x in plohie(novoe)} - {_klyuch(x) for x in plohie(cur)}:
                why = 'порвал бы другой стык'
            else:
                for n, c in dvigat:
                    cur[n][c] = P.copy()
                postavlen.update(koncy)
                zh['pochineny'].append({'uroven': li, 'tip': v['tip'], 'steny': [ids[i], ids[j]], 'px': v['px']})
        if why:
            zh['ne_vosstanovleny'].append({'uroven': li, 'tip': v['tip'], 'steny': [ids[i], ids[j]], 'px': v['px'], 'prichina': why})

    # 2. откат виновных правок: прошлая стадия, затем положение Claude
    stadii = []
    if lv_prezh is not None:
        P1 = {w.get('id'): [np.asarray(w['from'], float) * kp, np.asarray(w['to'], float) * kp] for w in lv_prezh.get('walls') or []}
        stadii.append([P1.get(i) for i in ids])
    stadii.append([[do[n][0], do[n][1]] for n in range(len(ids))])
    stupen = [0] * len(ids)
    otkaty = {}
    while True:
        vinovnye = sorted({n for v in plohie(cur) for n in v['nomera'] if ids[n] not in bez and stupen[n] < len(stadii)})
        if not vinovnye:
            break
        for n in vinovnye:
            while stupen[n] < len(stadii):
                cel = stadii[stupen[n]][n]
                stupen[n] += 1
                if cel is not None and not all(np.allclose(a, b) for a, b in zip(cel, cur[n])):
                    cur[n] = [cel[0].copy(), cel[1].copy()]
                    otkaty[ids[n]] = 'claude' if stupen[n] == len(stadii) else 'shag1'
                    break
    zh['otkaty'].extend({'uroven': li, 'stena': i, 'k': k_} for i, k_ in sorted(otkaty.items(), key=str))
    zh['ostalis'].extend({'uroven': li, 'tip': v['tip'], 'steny': [ids[n] for n in v['nomera']], 'px': v['px']} for v in plohie(cur))

    _zapisat(lv, steny, ids, ishodnye, cur, nachalo, k, R)


def pochinit(plan_ref: dict, plan: dict, s: float, R: dict, bez=(), plan_prezh: dict | None = None) -> tuple[dict, dict]:
    """plan_ref — план Claude (вход подгонки), plan — после всех шагов геометрии, plan_prezh — после шага 1 (первая цель отката); s — точек листа на см.
    → (план — тот же объект, если не меняли; журнал: pochineny, ne_vosstanovleny, otkaty, ostalis)."""
    zh = {'pochineny': [], 'ne_vosstanovleny': [], 'otkaty': [], 'ostalis': []}
    out = copy.deepcopy(plan)
    k0, k = UNIT.get(plan_ref.get('units', 'cm'), 1.0), UNIT.get(plan.get('units', 'cm'), 1.0)
    kp = UNIT.get((plan_prezh or {}).get('units', 'cm'), 1.0)
    prezh = (plan_prezh or {}).get('levels') or []
    for li, (lv_ref, lv) in enumerate(zip(plan_ref.get('levels') or [], out.get('levels') or [])):
        _uroven(lv_ref, lv, prezh[li] if li < len(prezh) else None, k0, k, kp, s, R, set(bez), li, zh)
    return (out if zh['pochineny'] or zh['otkaty'] else plan), zh


def _porcha(plan_ref, plan, s, R):
    """порча прямых и стыков против Claude: [(уровень, вид, (id стен…))]."""
    k0, k = UNIT.get(plan_ref.get('units', 'cm'), 1.0), UNIT.get(plan.get('units', 'cm'), 1.0)
    out = []
    for li, (lv_ref, lv) in enumerate(zip(plan_ref.get('levels') or [], plan.get('levels') or [])):
        _steny, ids, do, cur, _nachalo = _vhod(lv_ref, lv, k0, k)
        out += [(li, v['tip'], tuple(ids[n] for n in v['nomera'])) for v in PR.narusheniya(do, cur, s, R)]
    return out


def _otkatit(plan_ref, plan, s, R, bez, ostavit):
    """откат поворотов и изломов (кроме стен человека `bez` и разрешённых поворотов `ostavit` — {(уровень, id)}), затем стыки `pochinit`."""
    otkaty = []
    out = copy.deepcopy(plan)
    k0, k = UNIT.get(plan_ref.get('units', 'cm'), 1.0), UNIT.get(plan.get('units', 'cm'), 1.0)
    menyali = False
    for li, (lv_ref, lv) in enumerate(zip(plan_ref.get('levels') or [], out.get('levels') or [])):
        steny, ids, do, cur, nachalo = _vhod(lv_ref, lv, k0, k)
        ishodnye = [[p.copy() for p in w] for w in cur]
        vzyaty = set()
        while True:
            vinovnye = {n for v in PR.narusheniya(do, cur, s, R) if v['tip'] not in STYKI for n in v['nomera'] if ids[n] not in bez and (li, ids[n]) not in ostavit} - vzyaty
            if not vinovnye:
                break
            for n in vinovnye:
                cur[n] = [do[n][0].copy(), do[n][1].copy()]
            vzyaty |= vinovnye
        menyali = _zapisat(lv, steny, ids, ishodnye, cur, nachalo, k, R) or menyali
        otkaty += [{'uroven': li, 'stena': ids[n]} for n in sorted(vzyaty)]
    itog, zh = pochinit(plan_ref, out if menyali else plan, s, R, bez=bez)
    return itog, dict(zh, pryamye_otkaty=otkaty)


def derzhat(plan_ref: dict, plan: dict, s: float, R: dict, bez=(), na_linii=None) -> tuple[dict, dict]:
    """после ОДНОГО шага геометрии: прямая Claude остаётся прямой (T-20261207-04 (а), после шага 1; TG 3877). Стены с поворотом или изломом цепочки против Claude
    возвращаются на положение Claude (пока такие есть), затем стыки, разошедшиеся от шага или отката, — `pochinit`. Стены человека не трогаются (журнал `ostalis`).
    `na_linii(план) → {id стен «на линии» листа}` (поправка директора 07.12): поворот прямой стены (не излом) НЕ откатывается, если после шага она на линии, а с углом
    Claude — нет, порванных стыков не прибавилось и стен на линии не стало меньше. Угол Claude бывает неточен — прямая на чернилах остаётся прямой.
    → (план — тот же объект, если не меняли; журнал `pochinit` + `pryamye_otkaty`, `povorot_na_chernila`)."""
    bez = set(bez)
    itog, zh = _otkatit(plan_ref, plan, s, R, bez, set())
    if na_linii is None or not zh['pryamye_otkaty']:
        return itog, zh
    porcha = _porcha(plan_ref, plan, s, R)
    gnutye = {(li, i) for li, tip, ids in porcha if tip == 'izlom' for i in ids}
    povernuty = {(li, ids[0]) for li, tip, ids in porcha if tip == 'povorot'} - gnutye
    otkacheny = {(x['uroven'], x['stena']) for x in zh['pryamye_otkaty']}
    posle_shaga, s_uglom_claude = na_linii(plan), na_linii(itog)
    kand = sorted(k for k in povernuty & otkacheny if k[1] in posle_shaga and k[1] not in s_uglom_claude)
    ostavleny, luchshij = set(), (itog, zh, s_uglom_claude)
    for gruppa in ([set(kand)] if len(kand) > 1 else []) + [{k} for k in kand]:      # сперва все разом (соосные куски), потом по одной
        if gruppa <= ostavleny:
            continue
        proba = ostavleny | gruppa
        p, z = _otkatit(plan_ref, plan, s, R, bez, proba)
        novaya = _porcha(plan_ref, p, s, R)
        if sum(tip in STYKI for _l, tip, _i in novaya) > sum(tip in STYKI for _l, tip, _i in _porcha(plan_ref, luchshij[0], s, R)):
            continue
        if any(tip not in STYKI and any(i not in bez and not (tip == 'povorot' and (li, i) in proba) for i in ids) for li, tip, ids in novaya):
            continue
        m = na_linii(p)
        if any(i not in m for _l, i in proba) or len(m) < len(luchshij[2]):
            continue
        ostavleny, luchshij = proba, (p, z, m)
    itog, zh, _m = luchshij
    return itog, dict(zh, povorot_na_chernila=[{'uroven': li, 'stena': i} for li, i in sorted(ostavleny)])
