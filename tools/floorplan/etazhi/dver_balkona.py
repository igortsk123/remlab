#!/usr/bin/env python3
"""Дверь балкона/лоджии, которой нет на плане, ставит КОД (владелец TG 2730/2732/2744: «Надо автоматом исправлять если косяк и на служебной писать. Просто только если
двери нет делать и справа от окна делать, если места нет — тогда слева»). Рабочий rab-35, T-20261130-dver-balkona; решает директор router.

ПРАВИЛО (общее, на все планы; без модели и без ID). Уличная комната плана (как у `okna_balkona.ulichnaya`: `use` balcony|outdoor, `ceiling:false`, слово в имени; пометку `use`
по подписи листа ставит `plan_pravila.pometit_ulicu` ДО этого правила) имеет ОБЩИЕ участки стен с жилой частью — куски стен вдоль её контура, у которых рядом (≤ `obshchaya_m`)
контур другой комнаты (то же определение «общей», что у окон балкона, только наоборот). Если на общих участках НЕТ ни одной двери/прохода/проёма (дверь, которую нарисовал Opus,
остаётся как была — правило молчит) — ставим дверь `dver_balkona.json → shirina_m` (по умолчанию 0,7 м):
  1. на общем участке с окнами — ВПЛОТНУЮ СПРАВА от окна (взгляд из комнаты на балкон: справа от человека; окон несколько — справа от самого правого, потом справа от следующего…);
  2. не влезла (до угла/другого проёма меньше ширины) — слева от окна (от самого левого, дальше к правому); потом то же с узкой дверью (`min_shirina_m`, не уже 0,6 м);
  3. окна на общем участке нет или у окон места не нашлось — в середине самого длинного свободного куска;
  4. места нет совсем — не ставим, строка в заметки (читают служебный режим и разбор).
Общих участков несколько (балкон вдоль двух комнат) — начинаем с участка, где окна есть, затем по длине.
ПОМЕТКА: у двери `src: "dver_balkona_kodom"` и `storona` (right|left|middle); `try_etazhi` кладёт в итог флаг `dver_balkona_kodom` и строку служебного режима (`etazhi.ispravleno`).
Дверь добавляется в КОНЕЦ списка проёмов (индексы прежних не сдвигаются). Выключатель и пороги — `dver_balkona.json` (у каждого `_why`); `enabled:false` → тот же объект плана.
Модуль чистый (без shapely и сети): вход не меняет — копия. Зовёт `plan_pravila.primenit` после `okna_balkona`. Тест — tests/floorplan/test_dver_balkona.py."""
import copy
import json
import math
from pathlib import Path

import okna_balkona as OB

PRAVILA = json.loads((Path(__file__).resolve().parent / 'dver_balkona.json').read_text(encoding='utf-8'))
SRC = 'dver_balkona_kodom'                     # значение поля `src` поставленной двери и имя флага итога
DVERI = ('door', 'passage', 'opening')
EPS = 1e-6


ZONDY_M = (0.2, 0.5)                          # пробы вбок от оси стены: с какой стороны лежит контур комнаты (контуры по внутренним граням — ось может сидеть на полтолщины снаружи)


def _storony(poly_list, qx, qy, nx, ny) -> set:
    """{+1, −1}: по какую сторону стены (нормаль n) от точки q лежит внутренность любого из контуров."""
    return {s for s in (1, -1) if any(OB._inside(qx + s * nx * d, qy + s * ny * d, po) for d in ZONDY_M for po in poly_list)}


def _obshchie_uchastki(P, others, w, k, g, pr):
    """Общие с другой комнатой участки стены `w` у контура балкона P (м от `from`): [(s0, s1)] длиной ≥ `obshchij_uchastok_min_m`.
    Общий — только если балкон и другая комната лежат по РАЗНЫЕ стороны стены (T-20261202-10 ч.3, 5c2F44: наружная стена вдоль обеих комнат с одной стороны — не общая, дверь в неё не ставим);
    сторону балкона определить нельзя (контур далеко от оси) — как раньше."""
    (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
    L = math.hypot(bx - ax, by - ay)
    if L < pr['obshchij_uchastok_min_m']:
        return []
    ux, uy = (bx - ax) / L, (by - ay) / L
    n = int(math.ceil(L / OB.STEP_M))
    cos_min = math.cos(math.radians(g['parallel_deg']))
    ok = []
    for i in range(n + 1):
        s = min(i * OB.STEP_M, L)
        qx, qy = ax + ux * s, ay + uy * s
        near = OB._vdol(P, qx, qy, ux, uy, g['blizko_m'], cos_min)
        okq = near and any(OB._inside(qx, qy, o) or OB._kontur(o, qx, qy)[0] <= g['obshchaya_m'] for o in others)
        if okq:
            sp = _storony([P], qx, qy, -uy, ux)
            so = _storony(others, qx, qy, -uy, ux)
            okq = not sp or any(-s in so for s in sp)
        ok.append(okq)
    out, i0 = [], None
    for i, v in enumerate(ok + [False]):
        if v and i0 is None:
            i0 = i
        elif not v and i0 is not None:
            s0, s1 = i0 * OB.STEP_M, min((i - 1) * OB.STEP_M, L)
            if s1 - s0 >= pr['obshchij_uchastok_min_m']:
                out.append((s0, s1))
            i0 = None
    return out


def _zanyato(ops, w, k):
    """[(a, b, тип)] проёмы стены `w` в метрах от `from`."""
    out = []
    for o in ops:
        if o.get('wall') != w.get('id'):
            continue
        try:
            a = float(o['offset']) * k
            out.append((a, a + float(o['width']) * k, o.get('type')))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _znak_prava(w, s0, s1, k, bal_c):
    """+1: «справа» (взгляд из комнаты на балкон) = в сторону УВЕЛИЧЕНИЯ расстояния от `from` стены; −1 — уменьшения. План: x вправо, y вниз.
    Взгляд — нормаль к стене в сторону центра балкона; справа от смотрящего (экранные оси, y вниз) вектор (−ny, nx)."""
    (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
    L = math.hypot(bx - ax, by - ay) or 1.0
    ux, uy = (bx - ax) / L, (by - ay) / L
    mx, my = ax + ux * (s0 + s1) / 2, ay + uy * (s0 + s1) / 2
    nx, ny = -uy, ux
    if nx * (bal_c[0] - mx) + ny * (bal_c[1] - my) < 0:
        nx, ny = -nx, -ny
    rx, ry = -ny, nx
    return 1 if ux * rx + uy * ry >= 0 else -1


def _vlezet(a, b, lo, hi, zan):
    """[a, b] в пределах [lo, hi] и не пересекает занятые проёмы."""
    return a >= lo - EPS and b <= hi + EPS and all(b <= za + EPS or a >= zb - EPS for za, zb, _t in zan)


def _mesto(w, s0, s1, k, bal_c, ops, pr):
    """→ (offset_m, ширина_м, сторона, было_окно) на общем участке [s0, s1] стены `w` или None."""
    zan = _zanyato(ops, w, k)
    wins = sorted([(a, b) for a, b, t in zan if t == 'window' and a < s1 and b > s0])
    lo, hi = s0 + pr['otstup_m'], s1 - pr['otstup_m']
    sg = _znak_prava(w, s0, s1, k, bal_c) * (-1 if pr.get("storona_pervaya", "right") == "left" else 1)
    gap = pr['zazor_okna_m']
    right_first = sorted(wins, reverse=(sg > 0))      # самое «правое» окно — первым
    left_first = list(reversed(right_first))
    for W in (pr['shirina_m'], pr['min_shirina_m']):
        for storona, seq in (('right', right_first), ('left', left_first)):
            for a, b in seq:
                if (storona == 'right') == (sg > 0):          # дверь по ходу роста расстояния: от конца окна
                    st = b + gap
                else:
                    st = a - gap - W
                if _vlezet(st, st + W, lo, hi, zan):
                    return st, W, storona, True
    free, cur = [], lo                                   # свободные куски участка (без окон и дверей)
    for za, zb, _t in sorted(zan):
        if zb <= lo or za >= hi:
            continue
        if za > cur:
            free.append((cur, min(za, hi)))
        cur = max(cur, zb)
    if cur < hi:
        free.append((cur, hi))
    free = [(a, b) for a, b in free if b - a >= pr['min_shirina_m'] - EPS]
    if free:
        a, b = max(free, key=lambda x: x[1] - x[0])
        W = min(pr['shirina_m'], b - a)
        return (a + b) / 2 - W / 2, W, 'middle', bool(wins)
    return None


def primenit(plan, notes=None, pr=PRAVILA, ulichnye=None) -> dict:
    """→ план; заметки (по балкону строка) дописываются в `notes`. Выключено или нечего менять — тот же объект `plan`;
    иначе копия с добавленной в конец `openings` дверью (`type: door`, `src: dver_balkona_kodom`, `storona`). `ulichnye` — id комнат, уличных по подписи листа."""
    notes = [] if notes is None else notes
    if not pr.get('enabled'):
        return plan
    g = OB.PRAVILA
    k = OB.UNIT_M.get(plan.get('units') or 'm', 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        rooms = [(r, OB._poly(r, k)) for r in lv.get('rooms') or []]
        walls = [w for w in lv.get('walls') or [] if isinstance(w.get('from'), list) and isinstance(w.get('to'), list)]
        ops = lv.get('openings')
        if not isinstance(ops, list):
            continue
        ids = {o.get('id') for o in ops}
        for ri, (r, P) in enumerate(rooms):
            if P is None or not (OB.ulichnaya(r) or (ulichnye and r.get('id') in ulichnye)):
                continue
            name = r.get('name') or r.get('id') or f'комната {ri}'
            others = [p for rj, (_r2, p) in enumerate(rooms) if rj != ri and p is not None]
            bal_c = (sum(x for x, _y in P) / len(P), sum(y for _x, y in P) / len(P))
            uch = []                                           # [(стена, s0, s1)]
            for w in walls:
                try:
                    for s0, s1 in _obshchie_uchastki(P, others, w, k, g, pr):
                        uch.append((w, s0, s1))
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
            if not uch:
                notes.append(f'дверь балкона ур.{li} «{name}»: общей стены с комнатой в плане нет — не трогаю')
                continue
            pad = pr['dver_est_pripusk_m']
            if any(a < s1 + pad and b > s0 - pad and t in DVERI for w, s0, s1 in uch for a, b, t in _zanyato(ops, w, k)):
                continue                                       # дверь/проход на общей стене уже есть (с листа) — молчим
            uch.sort(key=lambda u: (-sum(1 for a, b, t in _zanyato(ops, u[0], k) if t == 'window' and a < u[2] and b > u[1]), -(u[2] - u[1])))
            got = None
            for w, s0, s1 in uch:
                try:
                    m = _mesto(w, s0, s1, k, bal_c, ops, pr)
                except (KeyError, TypeError, ValueError, IndexError):
                    m = None
                if m:
                    got = (w, m)
                    break
            if not got:
                notes.append(f'дверь балкона ур.{li} «{name}»: двери не было, но места на общей стене нет — не ставлю')
                continue
            w, (st, W, storona, bylo_okno) = got
            oid = f'door_balkon_{li}_{ri}'
            while oid in ids:
                oid += '_'
            ids.add(oid)
            ops.append({'id': oid, 'type': 'door', 'wall': w['id'], 'offset': round(st / k, 6), 'width': round(W / k, 6), 'src': SRC, 'storona': storona, 'komnata': r.get('id')})
            changed = True
            slova = {'right': 'справа от окна', 'left': 'слева от окна', 'middle': 'посередине общей стены' if not bylo_okno else 'посередине свободного места'}[storona]
            notes.append(f'дверь балкона ур.{li} «{name}»: двери не было — добавлена кодом {slova}, ширина {W:.2f} м (стена {w["id"]})')
    return out if changed else plan


def dobavlennye(plan) -> list:
    """Двери, поставленные кодом: [{'storona', 'komnata'?}] в порядке плана — для флага и строки служебного режима (`etazhi.ispravleno`); `komnata` — имя уличной комнаты."""
    out = []
    try:
        for lv in plan.get('levels') or []:
            nm = {r.get('id'): str(r.get('name') or '').strip() for r in lv.get('rooms') or []}
            for o in lv.get('openings') or []:
                if o.get('src') == SRC:
                    d = {'storona': o.get('storona') if o.get('storona') in ('right', 'left', 'middle') else 'middle'}
                    if nm.get(o.get('komnata')):
                        d['komnata'] = nm[o['komnata']][:80]
                    out.append(d)
    except AttributeError:
        return []
    return out
