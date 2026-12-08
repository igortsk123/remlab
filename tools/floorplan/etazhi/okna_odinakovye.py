#!/usr/bin/env python3
"""Ч4 — окна одной стены у помещений одного назначения одной ширины (владелец TG 4404, 4452; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч4).
Без листа, по ответу нейросети.

Группа: окна на одной прямой (± `liniya_m`), помещение по одну и ту же сторону (одна сторона дома), помещения одного назначения по имени нейросети:
жилые (Гостиная, Кухня-гостиная, Спальня, Детская, Кабинет, Комната) / кухни / санузлы. За окном — улица (не помещение и не балкон).
Выравниваем ТОЛЬКО окна, ширины которых с допуском `dopusk_m` попадают в ОДИН стандарт ряда `rules/okna_tipovye.json` (`ryad_m`): им всем — эта ширина.
Не трогаем: разные стандарты; панорамные; окно вплотную к другому проёму (блок «дверь балкона + окно», угловое, сплошное остекление);
окно, которому новая ширина не влезает (конец стены, соседний проём, примыкающая перегородка) — оно не участвует.
Центр окна на месте. Помета изменённого окна — `src: chistka_Ch4`. Порядок и id проёмов не меняются.
Выключатель и пороги — `okna_odinakovye.json` (у каждого `_why`); `enabled: false` или нечего менять → план тот же объект. Вход не меняется — копия."""
import copy
import json
import math
from pathlib import Path

import okna_balkona as OB          # только геометрия и единицы
import tip_komnaty

HERE = Path(__file__).resolve().parent
PRAVILA = json.loads((HERE / 'okna_odinakovye.json').read_text(encoding='utf-8'))
RYAD_M = tuple(json.loads((HERE / 'rules' / 'okna_tipovye.json').read_text(encoding='utf-8'))['ryad_m'])
SRC = 'chistka_Ch4'
EPS = 1e-6
NAZNACHENIE = dict({t: 'жилые' for t in tip_komnaty.ZHILYE}, **{'Кухня': 'кухни', 'Санузел': 'санузлы'})


def _proyom(o, walls, k):
    """Проём в метрах: концы, направление стены, длина стены; битый — None."""
    w = walls.get(o.get('wall'))
    try:
        (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
        a, width = float(o['offset']) * k, float(o['width']) * k
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    L = math.hypot(bx - ax, by - ay)
    if L < 0.05 or width <= 0:
        return None
    u = ((bx - ax) / L, (by - ay) / L)
    p0 = (ax + u[0] * a, ay + u[1] * a)
    p1 = (ax + u[0] * (a + width), ay + u[1] * (a + width))
    return {'o': o, 'w': w, 'a': a, 'width': width, 'L': L, 'u': u, 'A': (ax, ay), 'p0': p0, 'p1': p1,
            'c': ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)}


def _storona_komnaty(g, rooms, pr):
    """→ (имя назначения, нормаль в помещение, имя помещения) или None: окно должно смотреть из помещения на улицу."""
    u, c = g['u'], g['c']
    got = []
    for n in ((-u[1], u[0]), (u[1], -u[0])):
        q = (c[0] + n[0] * pr['proba_m'], c[1] + n[1] * pr['proba_m'])
        r = next((r for r, P in rooms if OB._inside(q[0], q[1], P)), None)
        got.append((n, r))
    est = [(n, r) for n, r in got if r is not None]
    if len(est) != 1:
        return None                                   # с обеих сторон помещения (окно на балкон, внутреннее) или ни с одной
    n, r = est[0]
    naz = NAZNACHENIE.get(tip_komnaty.tip(r.get('name')))
    return (naz, n, r.get('name')) if naz else None


def _kollinearny(g, h, pr):
    """h лежит на той же прямой, что g (параллельно и не дальше liniya_m)."""
    if abs(g['u'][0] * h['u'][0] + g['u'][1] * h['u'][1]) < math.cos(math.radians(pr['parallel_deg'])):
        return False
    dx, dy = h['c'][0] - g['c'][0], h['c'][1] - g['c'][1]
    return abs(dx * g['u'][1] - dy * g['u'][0]) <= pr['liniya_m']


def _vdol(g, p):
    """Положение точки вдоль прямой окна g от его центра, м."""
    return (p[0] - g['c'][0]) * g['u'][0] + (p[1] - g['c'][1]) * g['u'][1]


def _vplotnuyu(g, vse, pr):
    """Окно вплотную к другому проёму: дверь балкона + окно, сплошное остекление, угловое окно."""
    for h in vse:
        if h['o'] is g['o']:
            continue
        if _kollinearny(g, h, pr):
            t = sorted((_vdol(g, h['p0']), _vdol(g, h['p1'])))
            if max(t[0] - g['width'] / 2, -g['width'] / 2 - t[1]) <= pr['sosed_m'] + EPS:
                return True
        elif min(math.dist(p, q) for p in (g['p0'], g['p1']) for q in (h['p0'], h['p1'])) <= pr['ugol_okno_m']:
            if h['o'].get('type') == 'window':
                return True
    return False


def _vlezaet(g, novaya, vse, walls, k, pr):
    """Можно ли дать окну ширину `novaya` (м) вокруг прежнего центра."""
    if novaya <= g['width'] + EPS:
        return True                                   # уже — внутри прежнего проёма
    s = g['a'] + g['width'] / 2
    lo, hi = s - novaya / 2, s + novaya / 2
    if lo < pr['ot_ugla_m'] - EPS or hi > g['L'] - pr['ot_ugla_m'] + EPS:
        return False
    for h in vse:
        if h['o'] is not g['o'] and _kollinearny(g, h, pr):
            t = sorted((_vdol(g, h['p0']), _vdol(g, h['p1'])))
            if max(t[0] - novaya / 2, -novaya / 2 - t[1]) < pr['sosed_m'] - EPS:
                return False
    (ax, ay), u = g['A'], g['u']
    for w in walls.values():                           # перегородка, примыкающая к этой стене внутри новой ширины
        if w is g['w']:
            continue
        try:
            konci = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        for i, (x, y) in enumerate(konci):
            t = (x - ax) * u[0] + (y - ay) * u[1]
            d = abs((x - ax) * u[1] - (y - ay) * u[0])
            ox, oy = konci[1 - i][0] - x, konci[1 - i][1] - y
            L2 = math.hypot(ox, oy) or 1.0
            poperek = abs(ox * u[1] - oy * u[0]) / L2 > 0.5
            if poperek and d <= pr['liniya_m'] and lo - pr['ot_ugla_m'] < t < hi + pr['ot_ugla_m']:
                return False
    return True


def _fasady(okna, pr):
    """Окна одной прямой, одной стороны дома и одного назначения."""
    gruppy = []
    for g in okna:
        for gr in gruppy:
            e = gr[0]
            if g['naz'] == e['naz'] and _kollinearny(e, g, pr) and g['n'][0] * e['n'][0] + g['n'][1] * e['n'][1] > 0:
                gr.append(g)
                break
        else:
            gruppy.append([g])
    return gruppy


def _mediana(v):
    v = sorted(v)
    return (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2


def primenit(plan, notes=None, pr=PRAVILA, ryad=RYAD_M):
    if not pr.get('enabled'):
        return plan
    notes = [] if notes is None else notes
    k = OB.UNIT_M.get(str(plan.get('units') or 'm'), 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        walls = {w.get('id'): w for w in lv.get('walls') or []}
        rooms = [(r, P) for r, P in ((r, OB._poly(r, k)) for r in lv.get('rooms') or []) if P]
        vse = [g for g in (_proyom(o, walls, k) for o in lv.get('openings') or []) if g]
        okna = []
        for g in vse:
            o = g['o']
            if o.get('type') != 'window':
                continue
            nizko = o.get('sill') is not None and float(o['sill']) * k <= pr['panorama_niz_m']
            if g['width'] >= pr['panorama_m'] - EPS or nizko or _vplotnuyu(g, vse, pr):
                continue
            st = _storona_komnaty(g, rooms, pr)
            if st:
                g['naz'], g['n'], g['komnata'] = st
                okna.append(g)
        for gr in _fasady(okna, pr):
            ostalis = list(gr)
            while len(ostalis) > 1:
                luchshij = None
                for S in ryad:
                    m = [g for g in ostalis if abs(g['width'] - S) <= pr['dopusk_m'] + EPS and _vlezaet(g, S, vse, walls, k, pr)]
                    if len(m) < 2 or max(g['width'] for g in m) - min(g['width'] for g in m) <= pr['raznye_m']:
                        continue
                    klyuch = (len(m), -abs(S - _mediana([g['width'] for g in m])))
                    if luchshij is None or klyuch > luchshij[0]:
                        luchshij = (klyuch, S, m)
                if luchshij is None:
                    break
                _kl, S, m = luchshij
                vysoty = {(g['o'].get('height'), g['o'].get('sill')) for g in m}
                stroka = []
                for g in m:
                    o, bylo = g['o'], g['width']
                    stroka.append('%s «%s» %.2f' % (o.get('id'), g['komnata'], bylo))
                    if len(vysoty) > 1:                       # высота и подоконник разные — как у переходника по умолчанию
                        o.pop('height', None)
                        o.pop('sill', None)
                    if abs(bylo - S) <= EPS and len(vysoty) == 1:
                        continue
                    o['offset'] = round(max(g['a'] + bylo / 2 - S / 2, 0.0) / k, 4)
                    o['width'] = round(S / k, 4)
                    o['src'] = SRC
                    changed = True
                notes.append('окна одной стены ур.%d (%s): %s → все %.2f м (один стандарт, допуск %.2f)' % (li, m[0]['naz'], ', '.join(stroka), S, pr['dopusk_m']))
                ostalis = [g for g in ostalis if g not in m]
    return out if changed else plan
