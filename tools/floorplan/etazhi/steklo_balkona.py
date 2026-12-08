#!/usr/bin/env python3
"""Ч3 — стекло балкона и лоджии, которое нейросеть не нарисовала (владелец TG 4404, 4452; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч3;
правило стекла — промпт владельца v3 § 5). Без листа, по ответу нейросети.

Какое помещение: нейросеть САМА назвала его «Балкон» или «Лоджия» (`tip_komnaty`) И есть признак формы — узкое, вытянутое или выступает за остальные
комнаты. Комнату не стеклим никогда (урок salavat-14712544: выключенный `okna_balkona` брал «улицу» по виду читателя).
Наружный участок — кусок стороны контура балкона, за которой по нормали нет другого помещения. Общее с квартирой не стеклим.
Балкон — фронт и наружные торцы; лоджия — только фронт, торцы глухие. Фронт — наружные стороны вдоль самой длинной общей с квартирой
(таких нет — самая длинная наружная). Торец толще `torec_stena_m` — стена дома: глухой и у балкона (совет 283). Участок, на котором нейросеть уже дала окно, не трогаем; остальные участки того же балкона стеклим.
Открытый балкон (`ceiling: false` или ограждение — низкая стена `wall.height` — хоть на одной наружной стороне) — без окон целиком (промпт v3 § 5),
выключатель `steklit_ograzhdenie`.
Окно — по всей длине участка минус `otstup_m` у каждого конца, привязано к стене ответа; внутренние стены и двери не занимает.
Помета окна — `src: chistka_Ch3`; окна дописываются в КОНЕЦ списка проёмов (`plan_edits` кладёт правки человека по порядку).
Выключатель и пороги — `steklo_balkona.json` (у каждого `_why`); `enabled: false` или нечего менять → план тот же объект. Вход не меняется — копия."""
import copy
import json
import math
from pathlib import Path

import okna_balkona as OB          # только геометрия и словарь (сам шаг okna_balkona выключен и здесь не зовётся)
import tip_komnaty

PRAVILA = json.loads((Path(__file__).resolve().parent / 'steklo_balkona.json').read_text(encoding='utf-8'))
SRC = 'chistka_Ch3'
STEP_M = 0.05


def _storony(P):
    """Стороны контура с наружной нормалью; соседние стороны на одной прямой слиты: [(a, b, длина, u, n)]."""
    pts = []
    for p in P:
        if not pts or math.dist(p, pts[-1]) > 0.01:
            pts.append(p)
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= 0.01:
        pts.pop()
    i = 0
    while len(pts) > 3 and i < len(pts):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(cross) <= 0.01 * math.dist(a, c):          # b отстоит от прямой a–c не дальше 1 см
            pts.pop(i)
        else:
            i += 1
    out = []
    for i, a in enumerate(pts):
        b = pts[(i + 1) % len(pts)]
        L = math.dist(a, b)
        if L < 0.05:
            continue
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = (u[1], -u[0])
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if OB._inside(mx + n[0] * 0.02, my + n[1] * 0.02, pts):
            n = (-n[0], -n[1])
        out.append((a, b, L, u, n))
    return out


def _intervaly(flags, s):
    out, i0 = [], None
    for i, v in enumerate(flags + [False]):
        if v and i0 is None:
            i0 = i
        elif not v and i0 is not None:
            out.append((s[i0], s[i - 1]))
            i0 = None
    return out


def _uchastki(P, others, pr):
    """→ (наружные участки [(сторона, s0, s1)], общие с другими помещениями [(сторона, длина)])."""
    naruzhu, obshchie = [], []
    for st in _storony(P):
        a, _b, L, u, n = st
        m = max(int(math.ceil(L / STEP_M)), 2)
        s = [min(max(L * i / m, 0.02), L - 0.02) for i in range(m + 1)]
        glub = [pr['obshchaya_m'] * (j + 1) / 9 for j in range(9)]
        sosed = [any(OB._inside(a[0] + u[0] * t + n[0] * d, a[1] + u[1] * t + n[1] * d, o) for d in glub for o in others) for t in s]
        for flags, kuda in (([not v for v in sosed], True), (sosed, False)):
            for s0, s1 in _intervaly(flags, s):
                s0, s1 = (0.0 if s0 <= 0.021 else s0), (L if s1 >= L - 0.021 else s1)
                if kuda:
                    naruzhu.append((st, s0, s1))
                else:
                    obshchie.append((st, s1 - s0))
    return naruzhu, obshchie


def _korotkaya_dlinnaya(P):
    """Стороны наименьшего повёрнутого прямоугольника (по направлениям сторон контура), м: (короткая, длинная)."""
    best = None
    for _a, _b, _L, u, _n in _storony(P):
        du = [x * u[0] + y * u[1] for x, y in P]
        dv = [y * u[0] - x * u[1] for x, y in P]
        w, h = max(du) - min(du), max(dv) - min(dv)
        if best is None or w * h < best[0]:
            best = (w * h, min(w, h), max(w, h))
    return (best[1], best[2]) if best else (0.0, 0.0)


def _obolochka(pts):
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def half(seq):
        h = []
        for p in seq:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]

    return half(pts) + half(pts[::-1])


def _vne_ostalnyh(P, others):
    """Доля площади балкона вне выпуклой оболочки остальных помещений (по сетке 40×40)."""
    hull = _obolochka([p for o in others for p in o])
    if len(hull) < 3:
        return 0.0
    xs, ys = [p[0] for p in P], [p[1] for p in P]
    vsego = vne = 0
    for i in range(40):
        for j in range(40):
            x = min(xs) + (max(xs) - min(xs)) * (i + 0.5) / 40
            y = min(ys) + (max(ys) - min(ys)) * (j + 0.5) / 40
            if OB._inside(x, y, P):
                vsego += 1
                vne += not OB._inside(x, y, hull)
    return vne / vsego if vsego else 0.0


def forma_balkona(P, others, pr=PRAVILA):
    """Признак формы балкона (как `neutral_names`): узкое, вытянутое или выступает за остальные помещения → слово-причина, иначе None."""
    kor, dl = _korotkaya_dlinnaya(P)
    if kor <= pr['uzkoe_m']:
        return 'узкое (%.1f м)' % kor
    if kor > 0 and dl / kor >= pr['vytyanutoe']:
        return 'вытянутое (%.1f×%.1f м)' % (dl, kor)
    if _vne_ostalnyh(P, others) >= pr['vystup_dolya']:
        return 'выступает за остальные помещения'
    return None


def _na_stene(w, st, s0, s1, k, pr):
    """Кусок стены `w` вдоль участка стороны: (a, b, длина стены, перевод «м стороны → м стены») — м от `from`; стена не вдоль стороны → None."""
    try:
        (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    L = math.hypot(bx - ax, by - ay)
    if L < 0.05:
        return None
    (px, py), _b, _l, u, n = st
    wu = ((bx - ax) / L, (by - ay) / L)
    if abs(u[0] * wu[0] + u[1] * wu[1]) < math.cos(math.radians(pr['parallel_deg'])):
        return None
    mx, my = (ax + bx) / 2, (ay + by) / 2
    dist = abs((mx - px) * n[0] + (my - py) * n[1])
    if dist > pr['blizko_m']:
        return None
    ta, tb = ((ax - px) * u[0] + (ay - py) * u[1]), ((bx - px) * u[0] + (by - py) * u[1])
    lo, hi = max(s0, min(ta, tb)), min(s1, max(ta, tb))
    if hi - lo < 0.05:
        return None
    sign = 1.0 if tb > ta else -1.0
    a, b = sorted(((lo - ta) * sign, (hi - ta) * sign))
    return max(a, 0.0), min(b, L), L, dist


def _vychest(a, b, zanyato):
    """Отрезок [a, b] минус занятые куски → свободные куски."""
    out = [(a, b)]
    for z0, z1 in zanyato:
        out = [(x, y) for p, q in out for x, y in ((p, min(q, z0)), (max(p, z1), q)) if y - x > 1e-6]
    return out


def _proyomy(ops, wid, k, tipy):
    out = []
    for o in ops:
        if o.get('wall') != wid or o.get('type') not in tipy:
            continue
        try:
            a = float(o['offset']) * k
            out.append((a, a + float(o['width']) * k))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _ograzhdenie(w, k, pr):
    """Стена — открытое ограждение (низкая)."""
    try:
        return w.get('height') is not None and float(w['height']) * k <= pr['ograzhdenie_m']
    except (TypeError, ValueError):
        return False


def primenit(plan, notes=None, pr=PRAVILA):
    if not pr.get('enabled'):
        return plan
    notes = [] if notes is None else notes
    k = OB.UNIT_M.get(str(plan.get('units') or 'm'), 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        ops = lv.get('openings')
        if not isinstance(ops, list):
            continue
        rooms = [(r, OB._poly(r, k)) for r in lv.get('rooms') or []]
        walls = [w for w in lv.get('walls') or [] if isinstance(w.get('from'), list) and isinstance(w.get('to'), list)]
        ids = {o.get('id') for o in ops}
        okna_otveta = list(ops)                                # проёмы ответа: свои добавленные окна «уже застеклённым» не считаем
        for ri, (r, P) in enumerate(rooms):
            t = tip_komnaty.tip(r.get('name'))
            if P is None or t not in tip_komnaty.NARUZHNYE:
                continue
            kto = 'стекло балкона ур.%d «%s» (%s)' % (li, r.get('name'), r.get('id') or ri)
            others = [p for rj, (_r, p) in enumerate(rooms) if rj != ri and p is not None]
            kvartira = [p for rj, (x, p) in enumerate(rooms) if rj != ri and p is not None and tip_komnaty.tip(x.get('name')) not in tip_komnaty.NARUZHNYE]
            if not forma_balkona(P, kvartira, pr):
                notes.append(kto + ': форма не балконная (широкое, не выступает) — не трогаю')
                continue
            if r.get('ceiling') is False and not pr.get('steklit_ograzhdenie'):
                notes.append(kto + ': открытый — не стеклю (ceiling:false, промпт v3 § 5)')
                continue
            naruzhu, obshchie = _uchastki(P, others, pr)
            if not obshchie:
                notes.append(kto + ': не примыкает к другим помещениям — фронт не определить, не трогаю')
                continue
            ograzhdeniya = sorted({str(w.get('id')) for st, s0, s1 in naruzhu for w in walls if _ograzhdenie(w, k, pr) and _na_stene(w, st, s0, s1, k, pr)})
            if ograzhdeniya and not pr.get('steklit_ograzhdenie'):
                notes.append(kto + ': открытый — не стеклю (ограждение на стенах %s, промпт v3 § 5)' % ', '.join(ograzhdeniya))
                continue
            glavnaya = max(obshchie, key=lambda x: x[1])[0][3]
            cos45 = math.cos(math.radians(45))
            dlinnye = [x for x in naruzhu if x[2] - x[1] >= pr['min_okno_m']]
            front = [x for x in dlinnye if abs(x[0][3][0] * glavnaya[0] + x[0][3][1] * glavnaya[1]) >= cos45]
            if not front and dlinnye:
                front = [max(dlinnye, key=lambda x: x[2] - x[1])]
            zanyato_okon = {}                                  # стена → куски, уже занятые добавленным здесь стеклом
            dobavleno, dlina = 0, 0.0
            for x in dlinnye:
                st, s0, s1 = x
                if t == 'Лоджия' and x not in front:
                    notes.append(kto + ': торец лоджии %.1f м — глухой' % (s1 - s0))
                    continue
                kuski = []
                for w in walls:
                    g = _na_stene(w, st, s0, s1, k, pr)
                    if g:
                        kuski.append((g[3], w, g))
                kuski.sort(key=lambda z: z[0])                 # ближняя к стороне стена первой
                if not kuski:
                    notes.append(kto + ': на наружной стороне %.1f м нет стены в ответе — не трогаю' % (s1 - s0))
                    continue
                if any(min(b, q) - max(a, p) > 0.1 for _d, w, (a, b, _L, _x) in kuski for p, q in _proyomy(okna_otveta, w.get('id'), k, ('window',))):
                    continue                                   # на участке уже есть окно нейросети — как было
                pokryto = []                                   # куски участка (в м стороны), уже застеклённые другой стеной
                for _d, w, (a, b, _L, _x) in kuski:
                    if w.get('kind') in OB.NE_NARUZHNAYA:
                        notes.append(kto + ': стена %s помечена внутренней — не стеклю' % w.get('id'))
                        continue
                    if x not in front and float(w.get('thickness') or 0) * k > pr['torec_stena_m'] + 1e-6:
                        notes.append(kto + ': торец %s толщиной %.2f м — стена дома, глухой' % (w.get('id'), float(w['thickness']) * k))
                        continue
                    storona = _v_metry_storony(w, st, a, b, k)
                    if any(min(storona[1], q) - max(storona[0], p) > 0.1 for p, q in pokryto):
                        continue                               # двойная стена на том же куске
                    pokryto.append(storona)
                    dveri = [(p - pr['prostenok_m'], q + pr['prostenok_m']) for p, q in _proyomy(ops, w.get('id'), k, ('door', 'passage', 'opening'))]
                    for p, q in _vychest(a + pr['otstup_m'], b - pr['otstup_m'], dveri + zanyato_okon.get(w.get('id'), [])):
                        if q - p < pr['min_okno_m']:
                            continue
                        oid = 'win_ch3_%d_%d' % (li, len(ids))
                        while oid in ids:
                            oid += '_'
                        ids.add(oid)
                        okno = {'id': oid, 'type': 'window', 'wall': w['id'], 'offset': round(p / k, 4), 'width': round((q - p) / k, 4), 'src': SRC}
                        if _ograzhdenie(w, k, pr):
                            okno['sill'] = w['height']          # стекло над ограждением
                        ops.append(okno)
                        zanyato_okon.setdefault(w['id'], []).append((p - pr['prostenok_m'], q + pr['prostenok_m']))
                        dobavleno += 1
                        dlina += q - p
            if dobavleno:
                changed = True
                notes.append(kto + ': %s без стекла на наружной стороне — добавлено окон %d, %.1f м (%s)' %
                             (t, dobavleno, dlina, 'фронт и торцы' if t == 'Балкон' else 'только фронт'))
    return out if changed else plan


def _v_metry_storony(w, st, a, b, k):
    """Кусок [a, b] стены (м от `from`) → тот же кусок в метрах вдоль стороны контура."""
    (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
    L = math.hypot(bx - ax, by - ay)
    (px, py), u = st[0], st[3]
    t = [(ax + (bx - ax) * s / L - px) * u[0] + (ay + (by - ay) * s / L - py) * u[1] for s in (a, b)]
    return min(t), max(t)
