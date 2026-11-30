#!/usr/bin/env python3
"""Узкая дверь → минимум по виду (директор router 30.11; шапка мерки router-wt/dveri-min-merka/merka.md, md5 9d5fd1f1).

Дверь или проход (`door`, `passage`) уже `uzhe_m` (0,5 м) физически не бывает (СП 54: санузел ≥ 0,6, вход ≥ 0,8): Opus честно мерит мелко
нарисованную дверь, в 3D такой проём — дефект для покупателя. Ширина → минимум по виду: вход 0,8 · санузел 0,6 · межкомнатная 0,7.
Вид — как `neutral_names.room_facts` и П3 сторожа: центр проёма касается комнаты ≤ `touch_m`; вход = касается ровно одной комнаты;
санузел = касается комнаты с именем санузла (`sanuzel_re`); иначе межкомнатная.
Расширение — от центра поровну; не влезает — сдвиг вдоль стены в её пределах. Не трогаем (заметка с причиной): ширина < `ne_dver_m`
(0,2 м — не дверь, а прочтение: арка шириной 0); стена короче нового проёма; сторона комнаты, куда ведёт проём, минус `otstup_m` (0,1 м)
уже нового проёма (дверь ниши шире самой ниши); новый проём ближе `zazor_m` к другому проёму той же стены; нет стены / битые поля.
Окна не трогаем никогда.
Пороги и выключатель — `dveri_min.json` (у каждого `_why`); `enabled: false` → план тот же объект (байт в байт).
Модуль чистый (без shapely): вход не меняет — копия. Тест — tests/test_dveri_min.py."""
import copy
import json
import math
import re
from pathlib import Path

PRAVILA = json.loads((Path(__file__).resolve().parent / 'dveri_min.json').read_text(encoding='utf-8'))
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}
VID_RU = {'vhod': 'вход', 'sanuzel': 'санузел', 'mezhkomnatnaya': 'межкомнатная'}


def _dist_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _dist_poly(px, py, poly):
    """Расстояние от точки до многоугольника (0 внутри), м."""
    n = len(poly)
    inside = False
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
    if inside:
        return 0.0
    return min(_dist_seg(px, py, *poly[i], *poly[(i + 1) % n]) for i in range(n))


def _kasaniya(lv, pt_m, k, pr=PRAVILA):
    """Комнаты, которых касается центр проёма (м): [(комната, контур в м)]."""
    touch = []
    for r in lv.get('rooms') or []:
        try:
            poly = [(float(x) * k, float(y) * k) for x, y in r['polygon']]
        except (KeyError, TypeError, ValueError):
            continue
        if len(poly) >= 3 and _dist_poly(pt_m[0], pt_m[1], poly) <= pr['touch_m']:
            touch.append((r, poly))
    return touch


def vid(lv, pt_m, k, pr=PRAVILA):
    """Вид проёма по центру (м): 'vhod' | 'sanuzel' | 'mezhkomnatnaya'."""
    touch = [r for r, _p in _kasaniya(lv, pt_m, k, pr)]
    if len(touch) == 1:
        return 'vhod'
    if any(re.search(pr['sanuzel_re'], str(r.get('name') or ''), re.I) for r in touch):
        return 'sanuzel'
    return 'mezhkomnatnaya'


def storona(lv, pt_m, ux, uy, k, pr=PRAVILA):
    """Самая короткая сторона комнат, куда ведёт проём (м): у каждой касаемой комнаты — сторона контура вдоль стены проёма
    (параллельна, ≤ touch_m от центра). Нет такой стороны ни у одной — None (ограничения нет)."""
    best = None
    for r, poly in _kasaniya(lv, pt_m, k, pr):
        for i in range(len(poly)):
            (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
            L = math.hypot(x2 - x1, y2 - y1)
            if L == 0 or abs(((x2 - x1) * uy - (y2 - y1) * ux) / L) > 0.1:   # не вдоль стены (> ~6°)
                continue
            if _dist_seg(pt_m[0], pt_m[1], x1, y1, x2, y2) <= pr['touch_m']:
                best = L if best is None else min(best, L)
    return best


def primenit(plan, notes=None, pr=PRAVILA) -> dict:
    """→ план; заметки (по проёму строка) дописываются в `notes`. Выключено или нечего менять — тот же объект `plan`;
    иначе копия с новыми `offset`/`width` узких проёмов (`plan_pravila.primenit`, до переходника /try)."""
    notes = [] if notes is None else notes
    if not pr.get('enabled'):
        return plan
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        walls = {w.get('id'): w for w in lv.get('walls') or []}
        ops = lv.get('openings') or []
        for o in ops:
            if o.get('type') not in ('door', 'passage'):
                continue
            try:
                w = walls[o['wall']]
                (ax, ay), (bx, by) = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
                off, wid = float(o['offset']) * k, float(o['width']) * k
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if wid >= pr['uzhe_m']:
                continue
            if wid < pr['ne_dver_m']:
                notes.append(f'узкая дверь ур.{li} {o.get("id")} {wid:.2f} м < {pr["ne_dver_m"]} м: не дверь, а прочтение — не трогаю')
                continue
            ln = math.hypot(bx - ax, by - ay)
            if ln <= 0:
                continue
            ux, uy = (bx - ax) / ln, (by - ay) / ln
            c = off + wid / 2
            pt = (ax + ux * c, ay + uy * c)
            v = vid(lv, pt, k, pr)
            nw = float(pr['min_m'][v])
            tag = f'ур.{li} {o.get("id")} ({VID_RU[v]}) {wid:.2f} м'
            if ln < nw:
                notes.append(f'узкая дверь {tag}: стена {ln:.2f} м короче {nw} м — не трогаю')
                continue
            st = storona(lv, pt, ux, uy, k, pr)
            if st is not None and st - pr['otstup_m'] < nw:
                notes.append(f'узкая дверь {tag}: сторона комнаты {st:.2f} м − {pr["otstup_m"]} м уже {nw} м — не трогаю')
                continue
            no = min(max(c - nw / 2, 0.0), ln - nw)
            sosedi = []
            for o2 in ops:
                if o2 is o or o2.get('wall') != o.get('wall'):
                    continue
                try:
                    a2 = float(o2['offset']) * k
                    b2 = a2 + float(o2['width']) * k
                except (KeyError, TypeError, ValueError):
                    continue
                if a2 < no + nw + pr['zazor_m'] and b2 > no - pr['zazor_m']:
                    sosedi.append(o2.get('id'))
            if sosedi:
                notes.append(f'узкая дверь {tag}: до {nw} м заходит на {sosedi} — не трогаю')
                continue
            o['offset'], o['width'] = round(no / k, 6), round(nw / k, 6)
            changed = True
            notes.append(f'узкая дверь {tag} → {nw} м')
    return out if changed else plan
