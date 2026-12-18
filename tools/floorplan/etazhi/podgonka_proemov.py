#!/usr/bin/env python3
"""Подгонка проёмов /try к стандарту (владелец TG 7427, ❓102 «да», 17.12.2026). Одно правило на все проёмы, без листа и без ID.

Дверь (`door`): ширина → ближайшая из 0,7/0,8/0,9/1,2 (`dveri_m`; ровно посередине — большая: 0,75 → 0,8; балкон/лоджия 0,65 → 0,7 — тем же правилом) ВСЕГДА, при любой
разнице: двери 1,6 м не бывает (владелец TG 8026, ❓147, 18.12; до этого — только 0,6…1,0). Входная (id `d_entrance`) — к ближайшей из `vhod_m` (0,9/1,2).
Проходы (`passage`) не трогаем — как дала нейросеть. Дверь остаётся дверью: «широкая дверь → проход» в коде убрано (`trial_room._kind_rules`).
Окно (`window`): ширина → ближайшая из `okna_odinakovye.json` ryad_m, только если разница ≤ его dopusk_m (10 см); иначе — как дала нейросеть;
окно от `panorama_m` (2,0 м) не трогаем (ADR-0569).
Центр проёма остаётся на месте. Новая ширина не влезает (конец стены, соседний проём вплотную, примыкающая перегородка — `okna_odinakovye._vlezaet`) —
проём не трогаем (строка в журнал). Помета изменённого проёма — `src: podgonka_proemov`. Порядок и id проёмов не меняются.
Выключатель — `podgonka_proemov.json` (`enabled: false` или нечего менять → план тот же объект). Вход не меняется — копия. Тест — tests/test_podgonka_proemov.py."""
import copy
import json
from pathlib import Path

import dveri_min
import okna_odinakovye as OO

PRAVILA = json.loads((Path(__file__).resolve().parent / 'podgonka_proemov.json').read_text(encoding='utf-8'))
SRC = 'podgonka_proemov'


def _cel(g, pr, ryad):
    """→ (целевая ширина м, пояснение) или None — проём не наш/уже стандартный/вне допуска."""
    o = g['o']
    if o.get('src') in pr['ne_trogat_src']:
        return None
    if o.get('type') == 'door' and pr.get('dveri'):
        w = g['width']
        vhod = o.get('id') == 'd_entrance'
        ryad_d = pr['vhod_m'] if vhod else pr['dveri_m']
        S = min(sorted(ryad_d, reverse=True), key=lambda s: round(abs(s - w), 6))
        return float(S), 'входная дверь' if vhod else 'дверь'
    if o.get('type') == 'window' and pr.get('okna'):
        if g['width'] >= OO.PRAVILA['panorama_m'] - OO.EPS:          # окно от 2,0 м — не трогаем (ADR-0569, владелец TG 8026)
            return None
        S = min(ryad, key=lambda s: abs(s - g['width']))
        if abs(S - g['width']) > OO.PRAVILA['dopusk_m'] + OO.EPS:
            return None
        return float(S), 'окно, ряд'
    return None


def primenit(plan, notes=None, pr=PRAVILA):
    if not pr.get('enabled'):
        return plan
    notes = [] if notes is None else notes
    k = dveri_min.UNIT_M.get(str(plan.get('units') or 'm'), 1.0)
    ryad = tuple(OO.PRAVILA['ryad_m'])
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        walls = {w.get('id'): w for w in lv.get('walls') or []}
        vse = [g for g in (OO._proyom(o, walls, k) for o in lv.get('openings') or []) if g]
        for g in list(vse):
            cel = _cel(g, pr, ryad)
            if cel is None:
                continue
            S, chto = cel
            o, bylo = g['o'], g['width']
            if abs(S - bylo) <= pr['ravno_m']:
                continue
            sdvig = _mesto(g, S, vse, walls, k, pr)
            if sdvig is None:
                notes.append('подгонка проёмов ур.%d: %s %s %.2f → %.2f м не влезает — не трогаю' % (li, o.get('id'), chto, bylo, S))
                continue
            o['offset'] = round(max(g['a'] + sdvig + bylo / 2 - S / 2, 0.0) / k, 4)
            o['width'] = round(S / k, 4)
            o['src'] = SRC
            vse[vse.index(g)] = OO._proyom(o, walls, k) or g
            changed = True
            notes.append('подгонка проёмов ур.%d: %s %s %.2f → %.2f м (%s)' % (li, o.get('id'), chto, bylo, S, 'центр на месте' if not sdvig else 'один край на месте'))
    return out if changed else plan


def _mesto(g, S, vse, walls, k, pr):
    """Сдвиг центра (м), при котором ширина S влезает: 0 — центр на месте. Дверь, которой центр мешает (балкон: окно в 2 см от двери), —
    растёт в свободную сторону (центр уходит на (S − было)/2 ≤ 5 см, край у соседа не двигается). Окно — только центр на месте. None — не влезает."""
    if OO._vlezaet(g, S, vse, walls, k, OO.PRAVILA):
        return 0.0
    if g['o'].get('type') != 'door' or S <= g['width'] + OO.EPS or not pr.get('dver_k_svobodnoj_storone'):
        return None
    drugie = [h for h in vse if h is not g]
    bez_zazora = dict(OO.PRAVILA, sosed_m=0.0)                         # зазор до соседа уже такой — край не двигаем; нельзя только налезть
    for d in ((S - g['width']) / 2, -(S - g['width']) / 2):
        g2 = OO._proyom(dict(g['o'], offset=(g['a'] + d) / k), walls, k)
        if g2 and abs(g2['a'] - (g['a'] + d)) < OO.EPS and OO._vlezaet(g2, S, drugie, walls, k, bez_zazora):
            return d
    return None
