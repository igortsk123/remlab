"""Подгонка проёмов /try к стандарту (podgonka_proemov.py; владелец TG 7427, ❓102, 17.12.2026).
Запуск: python tools/floorplan/etazhi/tests/test_podgonka_proemov.py"""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plan_pravila as PP  # noqa: E402
import podgonka_proemov as PG  # noqa: E402

bad = []


def check(cond, msg):
    print(('ок: ' if cond else 'НЕ ОК: ') + msg)
    if not cond:
        bad.append(msg)


def plan(ops, units='m'):
    """Три комнаты 4×4 в ряд: A «Комната 1», B «Комната 2», C «Санузел»; наружная стена w_out (низ A, 0..4 м), w_ab (x=4), w_bc (x=8), w_top (верх A)."""
    s = {'m': 1.0, 'cm': 100.0}[units]

    def sq(x0):
        return [[x0 * s, 0], [(x0 + 4) * s, 0], [(x0 + 4) * s, 4 * s], [x0 * s, 4 * s]]
    walls = [{'id': 'w_out', 'from': [0, 0], 'to': [4 * s, 0]}, {'id': 'w_ab', 'from': [4 * s, 0], 'to': [4 * s, 4 * s]},
             {'id': 'w_bc', 'from': [8 * s, 0], 'to': [8 * s, 4 * s]}, {'id': 'w_top', 'from': [0, 4 * s], 'to': [4 * s, 4 * s]},
             {'id': 'w_c_out', 'from': [8 * s, 0], 'to': [12 * s, 0]}]
    ops = [dict(o, offset=o['offset'] * s, width=o['width'] * s) for o in ops]
    return {'version': 'plan.v1', 'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops,
            'rooms': [{'id': 'A', 'name': 'Комната 1', 'polygon': sq(0)}, {'id': 'B', 'name': 'Комната 2', 'polygon': sq(4)},
                      {'id': 'C', 'name': 'Санузел', 'polygon': sq(8)}]}]}


def run(ops, units='m'):
    p = plan(ops, units)
    notes = []
    q = PG.primenit(p, notes)
    s = {'m': 1.0, 'cm': 100.0}[units]
    return p, q, {o['id']: o for o in q['levels'][0]['openings']}, s, notes


vhod = {'id': 'd1', 'type': 'door', 'wall': 'w_out', 'offset': 1.0, 'width': 0.96}           # касается одной комнаты → вход
mezh = {'id': 'd2', 'type': 'door', 'wall': 'w_ab', 'offset': 1.0, 'width': 0.86}            # A и B → межкомнатная
sanu = {'id': 'd3', 'type': 'door', 'wall': 'w_bc', 'offset': 1.0, 'width': 0.8}             # B и C(Санузел) → санузел
okno = {'id': 'w1', 'type': 'window', 'wall': 'w_top', 'offset': 1.0, 'width': 1.43}

p, q, o, s, notes = run([vhod, mezh, sanu, okno])
check(abs(o['d1']['width'] / s - 0.9) < 1e-9 and abs(o['d2']['width'] / s - 0.8) < 1e-9 and abs(o['d3']['width'] / s - 0.7) < 1e-9,
      'двери по виду: вход 0,9 / межкомнатная 0,8 / санузел 0,7 (было 0,96 / 0,86 / 0,80)')
check(abs(o['w1']['width'] / s - 1.5) < 1e-9, 'окно 1,43 → ближайшее из ряда 1,5 (разница 7 см ≤ 10)')
for i in ('d1', 'd2', 'd3', 'w1'):
    c0 = next(x for x in p['levels'][0]['openings'] if x['id'] == i)
    check(abs((o[i]['offset'] + o[i]['width'] / 2) - (c0['offset'] + c0['width'] / 2)) < 1e-6 and o[i]['src'] == PG.SRC, '%s: центр на месте, пометка src' % i)
check(p['levels'][0]['openings'][0]['width'] == 0.96 * s and len(notes) == 4, 'вход не испорчен (копия), в журнале 4 строки')

_, q2, o2, s, _n = run([dict(okno, id='w2', width=1.2 + 0.0)])
check(o2['w2']['width'] == 1.2 and 'src' not in o2['w2'] and q2 is not None, 'окно уже в ряду — не тронуто')
_, _q, o3, s, _n = run([dict(okno, id='w3', width=1.65)])
check(o3['w3']['width'] == 1.65 and 'src' not in o3['w3'], 'окно 1,65: до 1,5 и до 1,8 — по 15 см, вне допуска 10 → как дала нейросеть')
_, _q, o4, s, _n = run([dict(mezh, id='d4', width=1.5)])
check(o4['d4']['width'] == 1.5, 'двустворчатая (1,5 м) не тронута')
_, _q, o5, s, _n = run([dict(mezh, id='p1', type='passage', width=1.1)])
check(o5['p1']['width'] == 1.1, 'проход не тронут')
_, _q, o6, s, _n = run([dict(mezh, id='d5', width=0.5)])
check(abs(o6['d5']['width'] - 0.8) < 1e-9, 'узкая дверь 0,5 → 0,8 (стандарт по виду)')

# не влезает: окно у самого угла (ширина вырастет до 1,5, а до конца стены 0,05 м), и дверь вплотную к соседней
tight = {'id': 'w4', 'type': 'window', 'wall': 'w_top', 'offset': 0.0, 'width': 1.43}
p, q, o7, s, notes = run([tight])
check(o7['w4']['width'] == 1.43 and q is p and any('не влезает' in n for n in notes), 'не влезает — не трогаем, план тот же объект, строка в журнале')
a = {'id': 'a', 'type': 'door', 'wall': 'w_ab', 'offset': 0.5, 'width': 0.76}
b = {'id': 'b', 'type': 'door', 'wall': 'w_ab', 'offset': 1.26, 'width': 0.76}              # зазор 0 — расти нельзя
_, _q, o8, s, notes = run([a, b])
check(o8['a']['width'] == 0.76 and o8['b']['width'] == 0.76, 'двери вплотную друг к другу — обе остаются')

# единицы: те же числа в сантиметрах
p, q, o9, s, _n = run([vhod, mezh, sanu, okno], units='cm')
check(abs(o9['d1']['width'] - 90) < 1e-6 and abs(o9['w1']['width'] - 150) < 1e-6, 'единицы cm: 90 и 150')

# выключатель: ответ как есть
off = dict(PG.PRAVILA, enabled=False)
p = plan([vhod, okno])
check(PG.primenit(p, [], off) is p, 'enabled=false — тот же объект плана')
# код самого проёма (балкон) не трогаем
bal = dict(okno, id='wb', src='okna_balkona_kodom')
_, _q, o10, s, _n = run([bal])
check(o10['wb']['width'] == 1.43 and o10['wb']['src'] == 'okna_balkona_kodom', 'окно, поставленное кодом балкона, — не трогаем')

# в составе primenit: включено и работает вместе с остальными правилами
res = PP.primenit(plan([vhod, okno]))[0]
ops = {x['id']: x for x in res['levels'][0]['openings']}
check(abs(ops['d1']['width'] - 0.9) < 1e-9 and abs(ops['w1']['width'] - 1.5) < 1e-9, 'plan_pravila.primenit подгоняет проёмы (правило включено)')
check(PG.PRAVILA['enabled'] is True, 'правило включено в podgonka_proemov.json')
src = copy.deepcopy(plan([vhod, okno]))
check(PP.primenit(src)[0] is not src and src == plan([vhod, okno]), 'исходный план не изменён')

print('\nИТОГО: %s' % ('всё ок' if not bad else 'ПРОВАЛ %d' % len(bad)))
sys.exit(1 if bad else 0)
