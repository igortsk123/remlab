"""Z66 «фасадные стены одной толщиной» (владелец; директор 18.12): наружные стены с окнами в переходнике plan.v1 → result.json получают толщину самой толстой из них.
Не трогаем: линию входной двери (`d_entrance`), стены у балкона/лоджии, внутренние. Выброс (толще медианы окон листа больше чем в 1,5 раза) и значение вне предела 20–70 см
в максимум не идут. Меньше двух стен фасада — ничего не меняется. Фикстуры fixtures/fasad-z66/ — три листа сотни z47 (001, 040, 077) как их прочитала нейросеть.
  python tools/floorplan/etazhi/test_plan_to_result_fasad.py   (CI, job planner; PTR_FILE=<другой файл> — −контроль на старом: красный)"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PTR_FILE = os.environ.get('PTR_FILE') or os.path.join(HERE, 'plan_to_result.py')
_spec = importlib.util.spec_from_file_location('plan_to_result_fasad_under_test', PTR_FILE)
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)
FX = os.path.join(HERE, 'fixtures', 'fasad-z66')
ok = 0


def check(cond, msg):
    global ok
    if not cond:
        print('FAIL:', msg)
        sys.exit(1)
    ok += 1


def panel_of(plan):
    notes = []
    pan = P.convert_level(plan['levels'][0], P.UNIT.get(plan.get('units', 'cm'), 1.0), 0, notes)
    return pan, notes


def ts_of(plan):
    """{id стены: (t, fa)} по осям панели (оси идут в порядке стен плана, короткие <1 см пропускаются)."""
    pan, notes = panel_of(plan)
    ids = [w['id'] for w in plan['levels'][0]['walls']]
    return {i: (x.get('t'), bool(x.get('fa'))) for i, x in zip(ids, pan['wallAxes'])}, notes, pan


def load(n):
    return json.load(open(os.path.join(FX, 'z47-%s.json' % n), encoding='utf-8'))


# 1. три живых листа сотни
t, notes, _ = ts_of(load('077'))
check(hasattr(P, 'fasad_tolshchina'), 'в переходнике есть fasad_tolshchina')
check({i for i, v in t.items() if v[1]} == {'w_bot', 'w_l3', 'w_l2', 'w_l1'}, '077: фасад — 4 стены с окнами вне линии входа: %s' % t)
check(all(t[i] == (25.0, True) for i in ('w_bot', 'w_l3', 'w_l2', 'w_l1')), '077: все 25 см — l1 с 42 (выброс, медиана окон 22,5 × 1,5 = 33,75) в максимум не вошла, но стала как все: %s' % t)
check(t['w_top1'] == (30.0, False) and t['w_top2'] == (30.0, False), '077: линия входа (w_top1 с окном 30 и w_top2 с d_entrance) не тронута')
check(all(t[i] == (20.0, False) for i in ('w_r1', 'w_r2', 'w_r3', 'w_ljog')), '077: глухие наружные стены не тронуты')
check(len(notes) == 1 and 'фасад' in notes[0] and '25.0' in notes[0], '077: заметка про фасад: %s' % notes)
for n in ('001', '040'):
    plan = load(n)
    t, notes, _ = ts_of(plan)
    k = P.UNIT[plan['units']]
    check(not any(v[1] for v in t.values()) and not notes, '%s: у стен с окнами фасада меньше двух (остальные — у балкона/лоджии) — ничего не меняется: %s %s' % (n, notes, [i for i, v in t.items() if v[1]]))
    check(all(abs(t[w['id']][0] - w['thickness'] * k) < 0.06 for w in plan['levels'][0]['walls']), '%s: толщины как у нейросети' % n)

# 2. синтетика: прямоугольник 10×6 м (м), внешние стены разной толщины
def synth(thick, windows, entrance='top', balcony=False, interior_window=False, px=None):
    """Стены top/right/bottom/left (по одной); thick — {имя: метры}; windows — имена стен с окном; entrance — стена с d_entrance."""
    pts = {'top': ([0, 0], [10, 0]), 'right': ([10, 0], [10, 6]), 'bottom': ([10, 6], [0, 6]), 'left': ([0, 6], [0, 0])}
    walls = []
    for n, (a, b) in pts.items():
        w = {'id': 'w_' + n, 'from': a, 'to': b, 'kind': 'exterior', 'thickness': thick[n]}
        if px and n in px:
            w['thickness_px'], w['thickness_px_ok'] = px[n], True
        walls.append(w)
    walls.append({'id': 'w_mid', 'from': [5, 0], 'to': [5, 6], 'kind': 'interior', 'thickness': 0.1})
    ops = [{'id': 'win_' + n, 'wall': 'w_' + n, 'type': 'window', 'offset': 1.0, 'width': 1.2} for n in windows]
    if interior_window:
        ops.append({'id': 'win_mid', 'wall': 'w_mid', 'type': 'window', 'offset': 1.0, 'width': 1.0})
    if entrance:
        ops.append({'id': 'd_entrance', 'wall': 'w_' + entrance, 'type': 'door', 'offset': 3.0, 'width': 0.9})
    rooms = [{'id': 'r1', 'name': 'Гостиная', 'polygon': [[0, 0], [5, 0], [5, 6], [0, 6]]}, {'id': 'r2', 'name': 'Кухня', 'polygon': [[5, 0], [10, 0], [10, 6], [5, 6]]}]
    if balcony:
        rooms.append({'id': 'r3', 'name': 'Балкон', 'polygon': [[10, 1], [12, 1], [12, 5], [10, 5]]})
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


TH = {'top': 0.2, 'right': 0.3, 'bottom': 0.25, 'left': 0.2}
t, notes, _ = ts_of(synth(TH, ['right', 'bottom', 'left'], entrance='top'))
check(t['w_right'] == (30.0, True) and t['w_bottom'] == (30.0, True) and t['w_left'] == (30.0, True), 'синтетика: три стены с окнами → максимум 30: %s' % t)
check(t['w_top'] == (20.0, False) and t['w_mid'][1] is False, 'синтетика: сторона входа и внутренняя не тронуты: %s' % t)
t, _, _ = ts_of(synth(TH, ['top', 'right', 'bottom'], entrance='top'))
check(t['w_top'] == (20.0, False) and t['w_right'] == (30.0, True) and t['w_bottom'] == (30.0, True), 'окно на стороне входа не делает её фасадом и не тянет максимум: %s' % t)
t, _, _ = ts_of(synth(TH, ['right', 'bottom', 'left'], entrance='top', interior_window=True))
check(t['w_mid'] == (10.0, False), 'окно во внутренней стене — не фасад: %s' % t)
t, notes, _ = ts_of(synth(TH, ['right', 'bottom'], entrance='top', balcony=True))
check(not any(v[1] for v in t.values()) and not notes, 'правая стена — у балкона: из фасада выпадает, остаётся одна (bottom) — без изменений: %s' % t)
t, _, _ = ts_of(synth(TH, ['right', 'bottom', 'left'], entrance='top', balcony=True))
check(t['w_right'][1] is False and t['w_bottom'] == (25.0, True) and t['w_left'] == (25.0, True), 'стена у балкона не тронута и не входит в максимум (30): bottom и left → 25: %s' % t)
t, _, _ = ts_of(synth(TH, ['right'], entrance='top'))
check(not any(v[1] for v in t.values()), 'одна стена с окном — выравнивать не с чем: %s' % t)
t, _, _ = ts_of(synth(dict(TH, left=0.6), ['right', 'bottom', 'left'], entrance='top'))
check(t['w_left'] == (30.0, True) and t['w_right'] == (30.0, True), 'выброс 60 см (медиана окон 30, 60 > 45) в максимум не вошёл: 30: %s' % t)
t, _, _ = ts_of(synth(dict(TH, left=0.9), ['right', 'bottom', 'left'], entrance='top'))
check(t['w_left'] == (30.0, True), 'вне предела (90 см > 70) в максимум не идёт: %s' % t)
t, _, _ = ts_of(synth(dict(TH, right=0.4, bottom=0.4, left=0.25), ['right', 'bottom', 'left'], entrance='top'))
check(all(t[i] == (40.0, True) for i in ('w_right', 'w_bottom', 'w_left')), 'толстая сторона на двух окнах: максимум 40 (≤ 1,5 × медиана): %s' % t)
t, _, _ = ts_of(synth(TH, ['right', 'bottom', 'left'], entrance='top', px={'bottom': 0.34, 'right': 0.28}))
check(t['w_bottom'] == (34.0, True) and t['w_right'] == (34.0, True) and t['w_left'] == (34.0, True), 'толщина по пикселям (ok) считается вместо толщины агента: %s' % t)
t, _, _ = ts_of(synth(TH, ['right', 'bottom', 'left'], entrance=None))
check(t['w_right'] == (30.0, True) and t['w_top'] == (20.0, False), 'входа нет — линии входа нет, окна у стен без окон не меняют: %s' % t)

# 3. пределы — одно значение с правилом trial-room.json; контракт знает поле fa
rules = json.load(open(os.path.join(REPO, 'tools', 'scout', 'rules', 'trial-room.json'), encoding='utf-8'))['telo_sten']
check(P.FASAD_MIN_CM == rules['ext_min_cm'] and P.FASAD_MAX_CM == rules['ext_max_cm'], 'пределы фасада = telo_sten.ext_min_cm/ext_max_cm: %s %s' % (P.FASAD_MIN_CM, rules))
schema = json.load(open(os.path.join(REPO, 'tests', 'fixtures', 'trial-result.schema.json'), encoding='utf-8'))
props = schema['properties']['panels']['items']['properties']['wallAxes']['items']['properties']
check('fa' in props and props['fa']['type'] == 'boolean', 'схема результата знает wallAxes[].fa')
print('ВСЕ ПРОВЕРКИ ФАСАДА (Z66) ПРОШЛИ: %d' % ok)
