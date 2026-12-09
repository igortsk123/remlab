#!/usr/bin/env python3
"""Ч6 — входная дверь квартиры открывается наружу (владелец TG 4404; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч6). Без листа, по ответу нейросети.

Какая дверь: `d_entrance` (промпт: вход квартиры); нет — единственная дверь, центр которой касается ровно одной комнаты, и та не балкон/лоджия
(вид «вход» — как `dveri_min.vid`). Кандидатов больше одного — не трогаем (заметка).
«Наружу» — сторона стены, где нет пола квартиры: точка в `otstup_m` от центра двери по нормали стены не попала ни в одну комнату.
Обе стороны в комнатах или обе вне — не трогаем (заметка).
Поле `opens_to` уже есть (Opus видел дугу: промпт «omit any swing field you cannot determine»): при `vsegda` = false — оставляем как дал Opus; если оно внутрь —
строка в журнал «вход внутрь — как дал Opus». При `vsegda` = true (владелец TG 4267, 09.12: «страховку на входную дверь — наружную») входная ВСЕГДА наружу, даже
если нейросеть дала внутрь; остальные двери правило не трогает (петля `hinge` и межкомнатные — как дала нейросеть).
Поля нет — ставим `opens_to` наружу, пометка `src: chistka_Ch6`. Петлю (`hinge`) не ставим — её выберет расстановка.
`opens_to` — сторона открывания, если смотреть от "from" к "to" стены (ось x вправо, y вниз, как на листе).
Выключатель и пороги — `vhod_naruzhu.json` (у каждого `_why`); `enabled: false` → план тот же объект. Вход не меняется — копия."""
import copy
import json
import math
from pathlib import Path

import dveri_min
import okna_balkona

PRAVILA = json.loads((Path(__file__).resolve().parent / 'vhod_naruzhu.json').read_text(encoding='utf-8'))


def _k(plan):
    return dveri_min.UNIT_M.get(str(plan.get('units') or 'm'), 1.0)


def _v_komnate(lv, pt, k):
    for r in lv.get('rooms') or []:
        try:
            poly = [(float(x) * k, float(y) * k) for x, y in r['polygon']]
        except (KeyError, TypeError, ValueError):
            continue
        if len(poly) >= 3 and dveri_min._dist_poly(pt[0], pt[1], poly) == 0.0:
            return True
    return False


def _geom(lv, o, k):
    """Центр двери (м) и единичный вектор стены from→to; нет стены / битые поля — None."""
    w = next((w for w in lv.get('walls') or [] if w.get('id') == o.get('wall')), None)
    try:
        (x0, y0), (x1, y1) = [(float(a) * k, float(b) * k) for a, b in (w['from'], w['to'])]
        s = (float(o['offset']) + float(o['width']) / 2) * k
    except (KeyError, TypeError, ValueError):
        return None
    L = math.hypot(x1 - x0, y1 - y0)
    if L == 0:
        return None
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    return (x0 + ux * s, y0 + uy * s), (ux, uy)


def vhod(lv, k, pr=PRAVILA):
    """Входная дверь уровня: (проём, почему) или (None, почему)."""
    dveri = [o for o in lv.get('openings') or [] if o.get('type') == 'door']
    d = next((o for o in dveri if o.get('id') == 'd_entrance'), None)
    if d is not None:
        return d, 'd_entrance'
    kand = []
    for o in dveri:
        g = _geom(lv, o, k)
        if g is None:
            continue
        touch = dveri_min._kasaniya(lv, g[0], k, {'touch_m': pr['touch_m']})
        if len(touch) == 1 and not okna_balkona.ulichnaya(touch[0][0]):
            kand.append(o)
    if len(kand) == 1:
        return kand[0], 'единственная дверь в одну комнату'
    return None, 'входная не найдена' if not kand else 'кандидатов на вход %d — не трогаем' % len(kand)


def naruzhu(lv, o, k, pr=PRAVILA):
    """'left' | 'right' — сторона без пола квартиры; не определить — None."""
    g = _geom(lv, o, k)
    if g is None:
        return None
    (cx, cy), (ux, uy) = g
    h = float(pr['otstup_m'])
    levo = _v_komnate(lv, (cx + uy * h, cy - ux * h), k)          # слева от взгляда from→to при y вниз: (uy, −ux)
    pravo = _v_komnate(lv, (cx - uy * h, cy + ux * h), k)
    if levo == pravo:
        return None
    return 'right' if levo else 'left'


def primenit(plan, notes=None, pr=PRAVILA):
    if not pr.get('enabled'):
        return plan
    notes = notes if notes is not None else []
    k = _k(plan)
    p = None
    for li, lv in enumerate(plan.get('levels') or []):
        o, pochemu = vhod(lv, k, pr)
        if o is None:
            continue
        kuda = naruzhu(lv, o, k, pr)
        if kuda is None:
            notes.append('вход %s: сторону «наружу» не определить (с обеих сторон пол квартиры или нет) — не трогаем' % o.get('id'))
            continue
        if o.get('opens_to') in ('left', 'right'):
            if o['opens_to'] == kuda:
                continue
            if not pr.get('vsegda'):
                notes.append('вход %s открывается внутрь — как дал Opus (поле opens_to есть: дуга на листе), не меняем' % o.get('id'))
                continue
            # страховка (владелец TG 4267): входная — ВСЕГДА наружу, даже если нейросеть дала внутрь; петля `hinge` (конец стены) остаётся как дала нейросеть
            if p is None:
                p = copy.deepcopy(plan)
            q = next(x for x in p['levels'][li]['openings'] if x is not None and x.get('id') == o.get('id') and x.get('wall') == o.get('wall'))
            q['opens_to'], q['src'] = kuda, 'chistka_Ch6'
            notes.append('вход %s (%s): нейросеть дала внутрь — наружу (%s), страховка TG 4267' % (o.get('id'), pochemu, kuda))
            continue
        if p is None:
            p = copy.deepcopy(plan)
        q = next(x for x in p['levels'][li]['openings'] if x is not None and x.get('id') == o.get('id') and x.get('wall') == o.get('wall'))
        q['opens_to'], q['src'] = kuda, 'chistka_Ch6'
        notes.append('вход %s (%s): открывание не дано — наружу (%s), правило Ч6 TG 4404' % (o.get('id'), pochemu, kuda))
    return plan if p is None else p
