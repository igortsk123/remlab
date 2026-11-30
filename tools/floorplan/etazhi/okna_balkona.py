#!/usr/bin/env python3
"""Окна балкона/лоджии, которых нет на плане, дорисовывает КОД по наружным стенам (владелец 30.11, комментарий на /try cS1uqgrzI0bAZwRYD2QUjQ:
«если у балкона или лоджии на плане нет окон, рисовать самому по внешней стене их»). Рабочий algor, T-20261130-balkon-okna; решает директор router.

ПРАВИЛО (общее, на все планы; без модели). Уличная комната плана (балкон / лоджия / терраса: `use` balcony|outdoor, `ceiling: false` или слово в имени —
то же определение, что у переходника `plan_to_result`) без единого окна на НАРУЖНЫХ стенах получает остекление по этим стенам.
  наружный участок стены — кусок стены ответа, который (а) идёт вдоль контура комнаты (≤ `blizko_m`, почти параллельно), (б) не общий с квартирой:
  рядом (≤ `obshchaya_m`) нет контура другой комнаты, он не у двери/прохода (± `obshchaya_m`), вид стены не `interior`/`partition`;
  окно — на весь участок минус `otstup_m` у каждого края (угол), не уже `min_okno_m`; верх и низ окна — как у любого окна переходника (SILL/LINTEL).
НЕ трогаем: балкон, у которого на наружном участке уже есть окно (то, что прочитал Opus, остаётся как было); общие с квартирой стены (дверь/окно из комнаты
на балкон); балкон без наружных стен в плане (нечего остеклять — строка в заметки).
ПОМЕТКА: у каждого дорисованного окна в плане поле `src: "okna_balkona_kodom"` (не с листа); `etazhi/try_etazhi.build_result` кладёт в итог флаг
`okna_balkona_kodom`, когда такие окна есть. Дорисованное окно дальше — обычное окно плана (3D, 2D-панель, правила имён/мебели, правка человеком).
Выключатель и пороги — `okna_balkona.json` (у каждого `_why`); `enabled: false` → план тот же объект (байт в байт). Окна добавляются в КОНЕЦ списка
проёмов уровня (индексы прежних проёмов не сдвигаются: `plan_edits` кладёт правки человека по порядку).
Модуль чистый (без shapely и сети): вход не меняет — копия. Зовёт `plan_pravila.primenit` (фаза build, до переходника). Тест — tests/test_okna_balkona.py."""
import copy
import json
import math
import re
from pathlib import Path

PRAVILA = json.loads((Path(__file__).resolve().parent / 'okna_balkona.json').read_text(encoding='utf-8'))
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}
SRC = 'okna_balkona_kodom'                     # значение поля `src` дорисованного окна и имя флага итога
OUT_RE = re.compile(r'балкон|лодж|balcon|loggia|terrace|террас', re.I)   # = plan_to_result.NAME_USE['outdoor']
NE_NARUZHNAYA = ('interior', 'partition')      # вид стены: внутренняя — общая с квартирой, не наружная
STEP_M = 0.05                                  # шаг выборки точек вдоль стены


def ulichnaya(r) -> bool:
    return r.get('use') in ('balcony', 'outdoor') or r.get('ceiling') is False or bool(OUT_RE.search(str(r.get('name') or '')))


def _seg(px, py, ax, ay, bx, by):
    """(расстояние от точки до отрезка, единичный вектор отрезка)."""
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    L = math.sqrt(L2) or 1.0
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)), (dx / L, dy / L)


def _inside(px, py, poly) -> bool:
    ins = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            ins = not ins
    return ins


def _kontur(poly, px, py):
    """(расстояние до контура, направление ближайшей стороны)."""
    best = (1e18, (1.0, 0.0))
    for i in range(len(poly)):
        d, u = _seg(px, py, *poly[i], *poly[(i + 1) % len(poly)])
        if d < best[0]:
            best = (d, u)
    return best


def _vdol(poly, px, py, ux, uy, blizko, cos_min) -> bool:
    """Точка у какой-то стороны контура (≤ blizko) и эта сторона почти параллельна направлению стены (u). Любая сторона, не ближайшая: в углу ближайших две."""
    for i in range(len(poly)):
        d, u = _seg(px, py, *poly[i], *poly[(i + 1) % len(poly)])
        if d <= blizko and abs(ux * u[0] + uy * u[1]) >= cos_min:
            return True
    return False


def _poly(r, k):
    try:
        p = [(float(x) * k, float(y) * k) for x, y in r['polygon']]
    except (KeyError, TypeError, ValueError):
        return None
    return p if len(p) >= 3 else None


def _dveri(ops, w, k, pr):
    """Куски стены `w` (м от `from`), занятые дверью/проходом/проёмом ± `obshchaya_m`: там стена общая с квартирой (дверь ведёт на балкон из комнаты)."""
    out = []
    for o in ops:
        if o.get('wall') != w.get('id') or o.get('type') not in ('door', 'passage', 'opening'):
            continue
        try:
            a = float(o['offset']) * k
            out.append((a - pr['obshchaya_m'], a + float(o['width']) * k + pr['obshchaya_m']))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _uchastki(P, others, w, k, pr, dveri=()):
    """Наружные участки стены `w` у контура P (м): [(s0, s1)] вдоль стены от `from`, длиной ≥ min_okno + 2·otstup; `dveri` — занятые дверью куски."""
    (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
    L = math.hypot(bx - ax, by - ay)
    if L < pr['min_okno_m']:
        return []
    ux, uy = (bx - ax) / L, (by - ay) / L
    n = int(math.ceil(L / STEP_M))
    cos_min = math.cos(math.radians(pr['parallel_deg']))
    ok = []
    for i in range(n + 1):
        s = min(i * STEP_M, L)
        qx, qy = ax + ux * s, ay + uy * s
        near = _vdol(P, qx, qy, ux, uy, pr['blizko_m'], cos_min)
        shared = near and any(_inside(qx, qy, o) or _kontur(o, qx, qy)[0] <= pr['obshchaya_m'] for o in others)
        ok.append(near and not shared and not any(a <= s <= b for a, b in dveri))
    out, i0 = [], None
    for i, v in enumerate(ok + [False]):
        if v and i0 is None:
            i0 = i
        elif not v and i0 is not None:
            s0, s1 = i0 * STEP_M, min((i - 1) * STEP_M, L)
            if s1 - s0 >= pr['min_okno_m'] + 2 * pr['otstup_m']:
                out.append((s0, s1))
            i0 = None
    return out


def primenit(plan, notes=None, pr=PRAVILA, ulichnye=None) -> dict:
    """→ план; заметки (по балкону строка) дописываются в `notes`. Выключено или нечего менять — тот же объект `plan`;
    иначе копия с добавленными в конец `openings` окнами (`type: window`, `src: okna_balkona_kodom`).
    `ulichnye` — id комнат плана, которые ЧИТАТЕЛЬ ЛИСТА назвал балконом/лоджией/террасой (тип в подписях листа), хотя в плане у них нет ни `use`, ни
    `ceiling:false`, ни слова в имени (имя Opus — «5.53 м²»): считаются уличными для этого правила (`try_etazhi.ulichnye_po_chitatelyu`)."""
    notes = [] if notes is None else notes
    if not pr.get('enabled'):
        return plan
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        rooms = [(r, _poly(r, k)) for r in lv.get('rooms') or []]
        walls = [w for w in lv.get('walls') or [] if isinstance(w.get('from'), list) and isinstance(w.get('to'), list)]
        ops = lv.get('openings')
        if not isinstance(ops, list):
            continue
        ids = {o.get('id') for o in ops}
        for ri, (r, P) in enumerate(rooms):
            if P is None or not (ulichnaya(r) or (ulichnye and r.get('id') in ulichnye)):
                continue
            name = r.get('name') or r.get('id') or f'комната {ri}'
            others = [p for rj, (_r2, p) in enumerate(rooms) if rj != ri and p is not None]
            uch = []                                           # [(стена, s0, s1)]
            for w in walls:
                try:
                    if w.get('kind') in NE_NARUZHNAYA:
                        continue                               # внутренняя стена: общая с квартирой
                    for s0, s1 in _uchastki(P, others, w, k, pr, _dveri(ops, w, k, pr)):
                        uch.append((w, s0, s1))
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
            if not uch:
                notes.append(f'окна балкона ур.{li} «{name}»: наружных стен в плане нет — не трогаю')
                continue
            have = False
            for w, s0, s1 in uch:
                for o in ops:
                    if o.get('wall') != w.get('id') or o.get('type') != 'window':
                        continue
                    try:
                        a, b = float(o['offset']) * k, (float(o['offset']) + float(o['width'])) * k
                    except (KeyError, TypeError, ValueError):
                        continue
                    if a < s1 and b > s0:
                        have = True
            if have:
                continue                                       # окно на наружной стене уже есть (с листа) — как было
            tot, nn = 0.0, 0
            for w, s0, s1 in uch:
                a, b = s0 + pr['otstup_m'], s1 - pr['otstup_m']
                oid = f'win_balkon_{li}_{ri}_{nn + 1}'
                while oid in ids:
                    oid += '_'
                ids.add(oid)
                ops.append({'id': oid, 'type': 'window', 'wall': w['id'], 'offset': round(a / k, 6), 'width': round((b - a) / k, 6), 'src': SRC})
                tot += b - a
                nn += 1
            changed = True
            notes.append(f'окна балкона ур.{li} «{name}»: на плане нет — дорисованы кодом по наружным стенам, {nn} шт., {tot:.1f} м')
    return out if changed else plan


def chislo_dorisovannyh(plan) -> int:
    """Сколько окон в плане дорисовано кодом (`src: okna_balkona_kodom`) — для флага итога."""
    try:
        return sum(1 for lv in plan.get('levels') or [] for o in lv.get('openings') or [] if o.get('src') == SRC)
    except AttributeError:
        return 0
