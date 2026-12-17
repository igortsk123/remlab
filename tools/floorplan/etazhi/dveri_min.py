#!/usr/bin/env python3
"""Общие помощники «вид двери» (вход / санузел / межкомнатная) — их берут `obryvki_sten`, `slipshiesya_dveri`, `vhod_naruzhu`.

Вид — как `neutral_names.room_facts` и П3 сторожа: центр проёма касается комнаты ≤ `touch_m`; вход = касается ровно одной комнаты;
санузел = касается комнаты с именем санузла (`sanuzel_re`); иначе межкомнатная. Ширины стандартной двери по виду — `min_m` (читает `slipshiesya_dveri`).
Правило «узкая дверь < 0,5 м → минимум по виду» (`primenit`, правило 3 плана) УБРАНО 17.12.2026 (владелец TG 6354; было выключено).
Настройки — `dveri_min.json` (у каждой `_why`). Тест — tests/test_dveri_min.py."""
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
