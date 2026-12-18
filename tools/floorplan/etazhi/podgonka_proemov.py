#!/usr/bin/env python3
"""Подгонка проёмов /try к стандарту (владелец TG 7427, ❓102 «да», 17.12.2026). Одно правило на все проёмы, без листа и без ID.

Дверь (`door`): ширина → стандарт по виду (вход 0,9 / санузел 0,7 / межкомнатная 0,8; числа — `slipshiesya_dveri.json` standart_m, вид — `dveri_min.vid`,
id `d_entrance` — вход). Двустворчатые (> `dvustvorchataya_ot_m`) и проходы (`passage`) не трогаем.
Окно (`window`): ширина → ближайшая из `okna_odinakovye.json` ryad_m, только если разница ≤ его dopusk_m (10 см); иначе — как дала нейросеть.
Центр проёма остаётся на месте. Новая ширина не влезает (конец стены, соседний проём вплотную, примыкающая перегородка — `okna_odinakovye._vlezaet`) —
проём не трогаем (строка в журнал). Помета изменённого проёма — `src: podgonka_proemov`. Порядок и id проёмов не меняются.
Выключатель — `podgonka_proemov.json` (`enabled: false` или нечего менять → план тот же объект). Вход не меняется — копия. Тест — tests/test_podgonka_proemov.py."""
import copy
import json
from pathlib import Path

import dveri_min
import okna_odinakovye as OO
import slipshiesya_dveri as SD

PRAVILA = json.loads((Path(__file__).resolve().parent / 'podgonka_proemov.json').read_text(encoding='utf-8'))
SRC = 'podgonka_proemov'


def _cel(g, lv, k, pr, ryad, standart):
    """→ (целевая ширина м, пояснение) или None — проём не наш/уже стандартный/вне допуска."""
    o = g['o']
    if o.get('src') in pr['ne_trogat_src']:
        return None
    if o.get('type') == 'door' and pr.get('dveri'):
        if g['width'] > pr['dvustvorchataya_ot_m'] + OO.EPS:
            return None
        vid = 'vhod' if o.get('id') == 'd_entrance' else dveri_min.vid(lv, g['c'], k)
        return float(standart[vid]), 'дверь, %s' % dveri_min.VID_RU[vid]
    if o.get('type') == 'window' and pr.get('okna'):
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
    standart = SD.PRAVILA['standart_m']
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        walls = {w.get('id'): w for w in lv.get('walls') or []}
        vse = [g for g in (OO._proyom(o, walls, k) for o in lv.get('openings') or []) if g]
        for g in list(vse):
            cel = _cel(g, lv, k, pr, ryad, standart)
            if cel is None:
                continue
            S, chto = cel
            o, bylo = g['o'], g['width']
            if abs(S - bylo) <= pr['ravno_m']:
                continue
            if not OO._vlezaet(g, S, vse, walls, k, OO.PRAVILA):
                notes.append('подгонка проёмов ур.%d: %s %s %.2f → %.2f м не влезает — не трогаю' % (li, o.get('id'), chto, bylo, S))
                continue
            o['offset'] = round(max(g['a'] + bylo / 2 - S / 2, 0.0) / k, 4)
            o['width'] = round(S / k, 4)
            o['src'] = SRC
            vse[vse.index(g)] = OO._proyom(o, walls, k) or g
            changed = True
            notes.append('подгонка проёмов ур.%d: %s %s %.2f → %.2f м (центр на месте)' % (li, o.get('id'), chto, bylo, S))
    return out if changed else plan
