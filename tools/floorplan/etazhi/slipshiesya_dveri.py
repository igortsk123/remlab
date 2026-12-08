#!/usr/bin/env python3
"""Ч2 — слипшиеся двери (владелец TG 4404; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч2). Без листа, по ответу нейросети.

Пара: две двери/прохода на одной прямой (оси ± `os_m`, по геометрии в метрах, не по id стены — Opus делит стену в узлах), которые налезают
или стоят с зазором < `zazor_m`. Окно в пару не берём (окно рядом с дверью балкона — так и должно быть). Налезание — `perekrytie`
(им же считает `celostnost` К3в `proyomy_nalezayut`).
Один проём на объединение:
  ≤ `dvustvorchataya_ot_m` — одна стандартная дверь по виду (вход / санузел / межкомнатная — вид как `dveri_min.vid`) по центру объединения;
                              не встаёт (стена короче, сосед) — минимум `dveri_min`; не встаёт и он — двери не трогаем;
  шире                     — двустворчатая дверь на всю ширину объединения (одна широкая дверь), только если помещается на одной стене.
Не трогаем (строка в журнал): новый проём не помещается; в него упирается перегородка (двери ведут в разные комнаты).
Цепочка из трёх и больше слипшихся — одна группа и один проём.
Объединённый проём — `src: chistka_Ch2`; прежние записи с той же пометкой — в `level.udaleno_chistkoj`.
Выключатель и пороги — `slipshiesya_dveri.json` (у каждого `_why`); `enabled: false` → план тот же объект. Вход не меняется — копия."""
import copy
import json
import math
from pathlib import Path

import dveri_min

PRAVILA = json.loads((Path(__file__).resolve().parent / 'slipshiesya_dveri.json').read_text(encoding='utf-8'))
SRC = 'chistka_Ch2'
VIDY = ('door', 'passage')
ZERKALO = {'left': 'right', 'right': 'left'}


def perekrytie(a0, a1, b0, b1):
    """Длина общей части двух отрезков одной прямой; отрицательная — зазор между ними."""
    return min(a1, b1) - max(a0, b0)


def _os(lv, wid, k):
    """Ось стены в метрах: (начало, единичный вектор, длина, толщина) или None."""
    w = next((w for w in lv.get('walls') or [] if w.get('id') == wid), None)
    try:
        a, b = [(float(c[0]) * k, float(c[1]) * k) for c in (w['from'], w['to'])]
        t = float(w.get('thickness') or 0.0) * k
    except (AttributeError, KeyError, TypeError, ValueError, IndexError):
        return None
    L = math.dist(a, b)
    return None if L == 0 else (a, ((b[0] - a[0]) / L, (b[1] - a[1]) / L), L, t)


def _koncy(lv, o, k):
    """Концы проёма в метрах или None."""
    os_ = _os(lv, o.get('wall'), k)
    try:
        s, w = float(o['offset']) * k, float(o['width']) * k
    except (KeyError, TypeError, ValueError):
        return None
    if os_ is None or w <= 0:
        return None
    (ax, ay), (ux, uy) = os_[0], os_[1]
    return [(ax + ux * v, ay + uy * v) for v in (s, s + w)]


def _na_osi(osnova, koncy, pr):
    """Проекции концов проёма на ось `osnova` → (t0, t1); не на этой прямой — None."""
    (ax, ay), (ux, uy) = osnova[0], osnova[1]
    if any(abs((x - ax) * uy - (y - ay) * ux) > pr['os_m'] + 1e-9 for x, y in koncy):
        return None
    return tuple(sorted((x - ax) * ux + (y - ay) * uy for x, y in koncy))


def _peregorodka(lv, osnova, t0, t1, k, pr):
    """id стены не вдоль этой прямой, чей конец упирается внутрь проёма [t0, t1]; нет — None."""
    (ax, ay), (ux, uy), _L, t_os = osnova
    for w in lv.get('walls') or []:
        os_ = _os(lv, w.get('id'), k)
        if os_ is None or abs(ux * os_[1][1] - uy * os_[1][0]) <= pr['sin_max']:
            continue
        (x0, y0), (vx, vy), L = os_[0], os_[1], os_[2]
        for x, y in ((x0, y0), (x0 + vx * L, y0 + vy * L)):
            t = (x - ax) * ux + (y - ay) * uy
            if abs((x - ax) * uy - (y - ay) * ux) <= t_os / 2 + pr['os_m'] and t0 + pr['os_m'] < t < t1 - pr['os_m']:
                return w.get('id')
    return None


def _para(lv, a, b, k, pr):
    """Слиплись ли проёмы a и b: одна прямая и налезают или зазор < zazor_m."""
    osnova, os_b = _os(lv, a.get('wall'), k), _os(lv, b.get('wall'), k)
    ka, kb = _koncy(lv, a, k), _koncy(lv, b, k)
    if osnova is None or os_b is None or ka is None or kb is None or abs(osnova[1][0] * os_b[1][1] - osnova[1][1] * os_b[1][0]) > pr['sin_max']:
        return False
    ia, ib = _na_osi(osnova, ka, pr), _na_osi(osnova, kb, pr)
    return ia is not None and ib is not None and perekrytie(*ia, *ib) > -pr['zazor_m'] + 1e-9


def _gruppy(lv, k, pr):
    """Группы слипшихся дверей/проходов уровня (цепочка из трёх — одна группа)."""
    ostalos, out = [o for o in lv.get('openings') or [] if o.get('type') in VIDY], []
    while ostalos:
        gruppa, ochered = [], [ostalos.pop(0)]
        while ochered:
            a = ochered.pop()
            gruppa.append(a)
            sosedi = [b for b in ostalos if _para(lv, a, b, k, pr)]
            ostalos = [b for b in ostalos if not any(b is x for x in sosedi)]
            ochered += sosedi
        if len(gruppa) > 1:
            out.append(sorted(gruppa, key=lambda o: lv['openings'].index(o)))
    return out


def _vstaet(lv, gruppa, wall, s0, s1, k, pr):
    """Отрезок [s0, s1] стены `wall` не задевает других проёмов той же прямой."""
    osnova = _os(lv, wall, k)
    for o in lv.get('openings') or []:
        if any(o is x for x in gruppa):
            continue
        kon = _koncy(lv, o, k)
        iv = None if kon is None else _na_osi(osnova, kon, pr)
        if iv is not None and perekrytie(s0, s1, *iv) > 1e-6:
            return False
    return True


def _mesto(lv, gruppa, osnova, lo, hi, shiriny, po_centru, k, pr):
    """Куда поставить проём: (стена, offset м, ширина м) или (None, причина). Стены — только те, на которых стояли двери группы."""
    (ax, ay), (ux, uy) = osnova[0], osnova[1]
    prichina = 'не помещается ни на одной стене этих дверей'
    for wid in dict.fromkeys(o.get('wall') for o in gruppa):
        os_w = _os(lv, wid, k)
        (x0, y0), (vx, vy), L = os_w[0], os_w[1], os_w[2]
        znak = 1.0 if vx * ux + vy * uy > 0 else -1.0
        nachalo = (x0 - ax) * ux + (y0 - ay) * uy                      # начало этой стены на общей оси
        w0, w1 = sorted(znak * (t - nachalo) for t in (lo, hi))         # объединение в координатах стены
        c = (w0 + w1) / 2
        if po_centru and not -pr['os_m'] <= c <= L + pr['os_m']:
            continue
        for shirina in shiriny:
            if shirina > L + pr['os_m']:
                continue
            if po_centru:
                s0 = min(max(c - shirina / 2, 0.0), max(L - shirina, 0.0))
            elif w0 < -pr['os_m'] or w1 > L + pr['os_m']:
                continue
            else:
                s0 = max(w0, 0.0)
            s1 = min(s0 + shirina, L)
            if not _vstaet(lv, gruppa, wid, s0, s1, k, pr):
                prichina = 'задевает соседний проём'
                continue
            t0, t1 = sorted(nachalo + znak * s for s in (s0, s1))
            per = _peregorodka(lv, osnova, t0, t1, k, pr)
            if per is not None:
                prichina = 'в проём упирается перегородка %s' % per
                continue
            return (wid, s0, s1 - s0), None
    return None, prichina


def _imena(lv, pt, k):
    return '–'.join(str(r.get('name') or r.get('id') or '?') for r, _p in dveri_min._kasaniya(lv, pt, k)) or 'вне комнат'


def _slit(lv, gruppa, k, li, notes, pr):
    """Заменяет группу в lv['openings'] одним проёмом; True — заменил."""
    osnova = _os(lv, gruppa[0].get('wall'), k)
    (ax, ay), (ux, uy) = osnova[0], osnova[1]
    iv = [tuple(sorted((x - ax) * ux + (y - ay) * uy for x, y in _koncy(lv, o, k))) for o in gruppa]
    lo, hi = min(t[0] for t in iv), max(t[1] for t in iv)
    obedinenie = hi - lo
    pt = (ax + ux * (lo + hi) / 2, ay + uy * (lo + hi) / 2)
    vid = 'vhod' if any(o.get('id') == 'd_entrance' for o in gruppa) else dveri_min.vid(lv, pt, k)
    kto = 'ур.%d, помещение «%s»: %s' % (li, _imena(lv, pt, k), ' + '.join('%s %.2f м' % (o.get('id'), t[1] - t[0]) for o, t in zip(gruppa, iv)))
    po_poryadku = sorted(iv)
    n = min(perekrytie(*a, *b) for a, b in zip(po_poryadku, po_poryadku[1:]))
    pochemu = 'налезают на %.2f м' % n if n > 0 else 'зазор %.2f м' % abs(n)
    dvustvorchataya = obedinenie > pr['dvustvorchataya_ot_m'] + 1e-9
    if dvustvorchataya:
        mesto, prichina = _mesto(lv, gruppa, osnova, lo, hi, [obedinenie], False, k, pr)
    else:
        shiriny = [float(pr['standart_m'][vid]), float(dveri_min.PRAVILA['min_m'][vid])]
        mesto, prichina = _mesto(lv, gruppa, osnova, lo, hi, shiriny, True, k, pr)
    if mesto is None:
        notes.append('Ч2 %s — %s, объединение %.2f м: %s — не трогаю' % (kto, pochemu, obedinenie, prichina))
        return False
    wall, s0, shirina = mesto
    # основа записи: входная; иначе дверь раньше прохода; из двух — шире
    osn = max(gruppa, key=lambda o: (o.get('id') == 'd_entrance', o.get('type') == 'door', float(o['width'])))
    novyj = dict(osn, wall=wall, offset=round(s0 / k, 6), width=round(shirina / k, 6), type='door', src=SRC)
    novyj.pop('hinge', None)                                              # петля прежней узкой створки к новой двери не относится
    if novyj.get('opens_to') in ZERKALO:
        u0, u1 = _os(lv, osn.get('wall'), k)[1], _os(lv, wall, k)[1]
        if u0[0] * u1[0] + u0[1] * u1[1] < 0:                             # новая стена идёт навстречу — сторона зеркальна
            novyj['opens_to'] = ZERKALO[novyj['opens_to']]
    lv.setdefault('udaleno_chistkoj', []).extend(dict(o, src=SRC) for o in gruppa)
    lv['openings'] = [novyj if o is osn else o for o in lv['openings'] if o is osn or not any(o is x for x in gruppa)]
    chto = 'двустворчатая дверь' if dvustvorchataya else 'одна дверь (%s)' % dveri_min.VID_RU[vid]
    notes.append('Ч2 %s — %s → %s %.2f м, %s на стене %s (TG 4404)' % (kto, pochemu, chto, shirina, novyj.get('id'), wall))
    return True


def primenit(plan, notes=None, pr=PRAVILA) -> dict:
    """→ план; строка на группу дописывается в `notes`. Выключено или нечего менять — тот же объект `plan`."""
    if not pr.get('enabled'):
        return plan
    notes = notes if notes is not None else []
    k = dveri_min.UNIT_M.get(str(plan.get('units') or 'm'), 1.0)
    out = copy.deepcopy(plan)
    changed = False
    for li, lv in enumerate(out.get('levels') or []):
        for gruppa in _gruppy(lv, k, pr):
            changed = _slit(lv, gruppa, k, li, notes, pr) or changed
    return out if changed else plan
