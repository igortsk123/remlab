#!/usr/bin/env python3
"""Ч1 — столбики и обрывки стен (владелец TG 4404; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч1). Без листа, по ответу нейросети.

Удаляем:
  • стену, у которой ОБА конца свободны и к которой не примыкает ни одна другая стена. Конец свободен: до бока или торца любой другой стены
    дальше `kasanie_m` (бок — ось минус половина толщины) и до контура любой комнаты дальше `kontur_m`;
  • малый замкнутый контур из стен (< `kontur_max_m2`), который стоит внутри одной комнаты и ничего не касается.
Стену с ОДНИМ свободным концом не трогаем (настоящая стенка прихожей). Стену с проёмом не трогаем (строка в журнал): проём остался бы без стены.
Удалённое не теряется: копии стен с `src: chistka_Ch1` — в `level.udaleno_chistkoj` (в 3D-просмотрщик ключ не идёт: `plan_edits.ubrat_sluzhebnoe`).
Выключатель и пороги — `obryvki_sten.json` (у каждого `_why`); `enabled: false` → план тот же объект. Вход не меняется — копия."""
import copy
import json
import math
from pathlib import Path

import dveri_min

PRAVILA = json.loads((Path(__file__).resolve().parent / 'obryvki_sten.json').read_text(encoding='utf-8'))
SRC = 'chistka_Ch1'


def _steny(lv, k):
    """Стены с читаемыми концами: [{'i': номер в lv['walls'], 'id', 'a', 'b', 't'}] в метрах."""
    out = []
    for i, w in enumerate(lv.get('walls') or []):
        try:
            a, b = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
            t = float(w.get('thickness') or 0.0) * k
        except (AttributeError, KeyError, TypeError, ValueError, IndexError):
            continue
        out.append({'i': i, 'id': w.get('id'), 'a': a, 'b': b, 't': t})
    return out


def _komnaty(lv, k):
    out = []
    for r in lv.get('rooms') or []:
        try:
            poly = [(float(x) * k, float(y) * k) for x, y in r['polygon']]
        except (KeyError, TypeError, ValueError):
            continue
        if len(poly) >= 3:
            out.append((r, poly))
    return out


def _torec_kasaetsya(p, w, pr):
    """Точка касается стены w: торца или бока (расстояние до оси минус половина толщины)."""
    return dveri_min._dist_seg(p[0], p[1], *w['a'], *w['b']) - w['t'] / 2 <= pr['kasanie_m'] + 1e-9


def _peresekayutsya(u, v):
    def storona(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (storona(u['a'], u['b'], v['a']) * storona(u['a'], u['b'], v['b']) < 0
            and storona(v['a'], v['b'], u['a']) * storona(v['a'], v['b'], u['b']) < 0)


def _svyazany(u, v, pr):
    return (any(_torec_kasaetsya(p, v, pr) for p in (u['a'], u['b']))
            or any(_torec_kasaetsya(p, u, pr) for p in (v['a'], v['b']))
            or _peresekayutsya(u, v))


def _na_konture(p, komnaty, pr):
    return any(dveri_min._dist_seg(p[0], p[1], *poly[i], *poly[(i + 1) % len(poly)]) <= pr['kontur_m'] + 1e-9
               for _r, poly in komnaty for i in range(len(poly)))


def _komnata(p, komnaty):
    return next((str(r.get('name') or r.get('id') or '?') for r, poly in komnaty if dveri_min._dist_poly(p[0], p[1], poly) == 0.0), None)


def _kuski(steny, pr):
    """Связные куски стен: списки стен, связанных касанием или пересечением."""
    ostalos, out = list(range(len(steny))), []
    while ostalos:
        kusok, ochered = [], [ostalos.pop(0)]
        while ochered:
            i = ochered.pop()
            kusok.append(i)
            sosedi = [j for j in ostalos if _svyazany(steny[i], steny[j], pr)]
            for j in sosedi:
                ostalos.remove(j)
            ochered += sosedi
        out.append([steny[i] for i in sorted(kusok)])
    return out


def _ploshchad_obolochki(tochki):
    """Площадь выпуклой оболочки точек, м² (для прямоугольного короба — площадь по осям стен)."""
    pts = sorted(set(tochki))
    if len(pts) < 3:
        return 0.0

    def polovina(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]

    h = polovina(pts) + polovina(pts[::-1])
    return abs(sum(h[i][0] * h[(i + 1) % len(h)][1] - h[(i + 1) % len(h)][0] * h[i][1] for i in range(len(h)))) / 2


def _zamknut(kusok, pr):
    """Каждый торец каждой стены куска касается другой стены куска."""
    return len(kusok) >= 3 and all(any(_torec_kasaetsya(p, v, pr) for v in kusok if v is not u) for u in kusok for p in (u['a'], u['b']))


def najti(lv, k, pr=PRAVILA):
    """→ (на удаление, оставленные с причиной): [([стены], помещение, что, почему)], [str]."""
    steny, komnaty = _steny(lv, k), _komnaty(lv, k)
    s_proyomom = {o.get('wall') for o in lv.get('openings') or []}
    udalit, ostavit = [], []
    for kusok in _kuski(steny, pr):
        tochki = [p for w in kusok for p in (w['a'], w['b'])]
        if any(_na_konture(p, komnaty, pr) for p in tochki):                # лежит на контуре комнаты — оформляет помещение
            continue
        mid = (sum(p[0] for p in tochki) / len(tochki), sum(p[1] for p in tochki) / len(tochki))
        gde = _komnata(mid, komnaty)
        ids = ', '.join(str(w['id']) for w in kusok)
        if len(kusok) == 1:
            w = kusok[0]
            chto = 'стена %s длиной %.2f м' % (ids, math.dist(w['a'], w['b']))
            pochemu = 'оба конца свободны: не касается ни стен, ни контура комнат'
        else:
            s = _ploshchad_obolochki(tochki)
            if not (_zamknut(kusok, pr) and 0 < s < pr['kontur_max_m2']):
                continue
            if gde is None or any(_komnata(p, komnaty) != gde for p in tochki):
                continue
            chto = 'замкнутый контур стен %s площадью %.2f м²' % (ids, s)
            pochemu = 'стоит внутри комнаты и ничего не касается'
        if any(w['id'] in s_proyomom for w in kusok):
            ostavit.append('%s (%s): %s, но на нём проём — не трогаю' % (chto, gde or 'вне комнат', pochemu))
            continue
        udalit.append((kusok, gde or 'вне комнат', chto, pochemu))
    return udalit, ostavit


def primenit(plan, notes=None, pr=PRAVILA) -> dict:
    """→ план; строка на срабатывание дописывается в `notes`. Выключено или нечего удалять — тот же объект `plan`."""
    if not pr.get('enabled'):
        return plan
    notes = notes if notes is not None else []
    k = dveri_min.UNIT_M.get(str(plan.get('units') or 'm'), 1.0)
    out = None
    for li, lv in enumerate(plan.get('levels') or []):
        udalit, ostavit = najti(lv, k, pr)
        notes += ['Ч1 ур.%d: %s' % (li, s) for s in ostavit]
        if not udalit:
            continue
        if out is None:
            out = copy.deepcopy(plan)
        novyj = out['levels'][li]
        nomera = set()
        for kusok, gde, chto, pochemu in udalit:
            nomera |= {w['i'] for w in kusok}
            notes.append('Ч1 ур.%d, помещение «%s»: удалено — %s; %s (TG 4404)' % (li, gde, chto, pochemu))
        novyj.setdefault('udaleno_chistkoj', []).extend(dict(novyj['walls'][i], src=SRC) for i in sorted(nomera))
        novyj['walls'] = [w for i, w in enumerate(novyj['walls']) if i not in nomera]
    return plan if out is None else out
