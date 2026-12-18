"""Подгонка проёмов /try к стандарту (podgonka_proemov.py; владелец TG 7427, ❓102, 17.12.2026).
Запуск: python tools/floorplan/etazhi/tests/test_podgonka_proemov.py"""
import copy
import json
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


def run(ops, units='m', pr=PG.PRAVILA):
    p = plan(ops, units)
    notes = []
    q = PG.primenit(p, notes, pr)
    s = {'m': 1.0, 'cm': 100.0}[units]
    return p, q, {o['id']: o for o in q['levels'][0]['openings']}, s, notes


vhod = {'id': 'd1', 'type': 'door', 'wall': 'w_out', 'offset': 1.0, 'width': 0.96}           # касается одной комнаты → вход
mezh = {'id': 'd2', 'type': 'door', 'wall': 'w_ab', 'offset': 1.0, 'width': 0.83}            # A и B → межкомнатная
sanu = {'id': 'd3', 'type': 'door', 'wall': 'w_bc', 'offset': 1.0, 'width': 0.74}            # B и C(Санузел): вид не важен — ближайшая из 0,7/0,8/0,9
okno = {'id': 'w1', 'type': 'window', 'wall': 'w_top', 'offset': 1.0, 'width': 1.43}

p, q, o, s, notes = run([vhod, mezh, sanu, okno])
check(abs(o['d1']['width'] / s - 0.9) < 1e-9 and abs(o['d2']['width'] / s - 0.8) < 1e-9 and abs(o['d3']['width'] / s - 0.7) < 1e-9,
      'двери к ближайшей из 0,7/0,8/0,9: вход 0,96 → 0,9, 0,83 → 0,8, 0,74 → 0,7 (вид комнаты не важен)')
for w, ожид in ((0.75, 0.8), (0.65, 0.7), (0.67, 0.7), (0.71, 0.7), (0.79, 0.8), (0.85, 0.9), (0.86, 0.9), (0.95, 0.9), (1.0, 0.9)):
    _, _q, oo, s, _n = run([dict(mezh, id='dd', width=w)])
    check(abs(oo['dd']['width'] - ожид) < 1e-9, 'дверь %.2f → %.1f (ровно посередине 0,75 — вверх, до 0,8)' % (w, ожид))
for w, ожид in ((0.5, 0.7), (0.59, 0.7), (1.01, 0.9), (1.1, 1.2), (1.5, 1.2), (1.6, 1.2), (2.0, 1.2)):
    _, _q, oo, s, _n = run([dict(mezh, id='dd', width=w)])
    check(abs(oo['dd']['width'] - ожид) < 1e-9, 'дверь %.2f → %.1f ВСЕГДА к ближайшей стандартной (двери 1,6 м не бывает; владелец TG 8026)' % (w, ожид))
for w, ожид in ((0.83, 0.9), (0.98, 0.9), (0.95, 0.9)):
    _, _q, oo, s, _n = run([dict(vhod, id='d_entrance', width=w)])
    check(abs(oo['d_entrance']['width'] - ожид) < 1e-9, 'входная %.2f → 0,9 (в пределах 10 см)' % w)
for w, ожид in ((0.68, 0.9), (0.79, 0.9), (0.5, 0.9), (1.3, 1.2), (1.6, 1.2)):
    _, _q, oo, s, _n = run([dict(vhod, id='d_entrance', width=w)])
    check(abs(oo['d_entrance']['width'] - ожид) < 1e-9, 'входная %.2f → %.1f (ближайшая из 0,9/1,2, без допуска; не 0,8 и не 0,7)' % (w, ожид))
_, _q, ow, s, _n = run([dict(okno, id='w5', width=2.1), dict(okno, id='w6', width=2.0, offset=0.0), dict(okno, id='w7', width=2.4, offset=0.0)])
check(ow['w5']['width'] == 2.1 and ow['w6']['width'] == 2.0 and ow['w7']['width'] == 2.4 and 'src' not in ow['w5'],
      'окна от 2,0 м не трогаем (ADR-0569: 2,0 / 2,1 / 2,4 как дала нейросеть)')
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
check(abs(o4['d4']['width'] - 1.2) < 1e-9 and o4['d4']['src'] == PG.SRC, 'дверь 1,5 м → 1,2 (двери 1,5 не бывает), помечена')
_, _q, o5, s, _n = run([dict(mezh, id='p1', type='passage', width=1.1)])
check(o5['p1']['width'] == 1.1, 'проход не тронут')
_, _q, o6, s, _n = run([dict(mezh, id='d5', width=0.5)])
check(abs(o6['d5']['width'] - 0.7) < 1e-9, 'узкая дверь 0,5 → 0,7')

# не влезает: окно у самого угла (ширина вырастет до 1,5, а до конца стены 0,05 м), и дверь вплотную к соседней
tight = {'id': 'w4', 'type': 'window', 'wall': 'w_top', 'offset': 0.0, 'width': 1.43}
p, q, o7, s, notes = run([tight])
check(o7['w4']['width'] == 1.43 and q is p and any('не влезает' in n for n in notes), 'не влезает — не трогаем, план тот же объект, строка в журнале')
a = {'id': 'a', 'type': 'door', 'wall': 'w_ab', 'offset': 0.5, 'width': 0.76}
b = {'id': 'b', 'type': 'door', 'wall': 'w_ab', 'offset': 1.26, 'width': 0.76}              # зазор 0 — расти нельзя
_, _q, o8, s, notes = run([a, b])
check(abs(o8['a']['width'] - 0.8) < 1e-9 and abs(o8['b']['width'] - 0.8) < 1e-9 and o8['a']['offset'] + o8['a']['width'] <= o8['b']['offset'] + 1e-9,
      'двери вплотную друг к другу — растут наружу, не налезая друг на друга')

# дверь балкона вплотную к окну (зазор 2 см): центр расти не даёт — растёт в свободную сторону, край у окна на месте
bd = {'id': 'bd', 'type': 'door', 'wall': 'w_top', 'offset': 1.0, 'width': 0.65}
wn = {'id': 'wn', 'type': 'window', 'wall': 'w_top', 'offset': 1.67, 'width': 1.2}
_, _q, o11, s, _n = run([bd, wn])
check(abs(o11['bd']['width'] - 0.7) < 1e-9 and abs(o11['bd']['offset'] + o11['bd']['width'] - 1.65) < 1e-9 and o11['bd']['src'] == PG.SRC and o11['wn']['width'] == 1.2,
      'дверь балкона у окна: 0,65 → 0,7, правый край (у окна) на месте, окно не тронуто')
_, _q, o12, s, _n = run([bd, wn], pr=dict(PG.PRAVILA, dver_k_svobodnoj_storone=False))
check(o12['bd']['width'] == 0.65, '− контроль: без роста в свободную сторону та же дверь не влезает и остаётся 0,65')
_, _q, o13, s, _n = run([dict(bd, id='bw', type='window', width=1.43), dict(wn, offset=1.0 + 1.43 + 0.02)])
check(o13['bw']['width'] == 1.43, '− контроль: окно вплотную к соседу так не растёт (только центр на месте) — остаётся как дала нейросеть')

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

# реальные листы (Z72): 3 листа сотни v18 + 2 свежих /try — ширины дверей после правила, см
FIX = Path(__file__).resolve().parents[1] / 'fixtures' / 'proemy-z72'
OJIDAEM = {
    'z47-001': {'d_entrance': 90, 'd_store': 70, 'd_bath': 65, 'd_living': 80, 'd_kitchen': 80, 'd_balc': 70},
    'z47-040': {'d_entrance': 90, 'p_bed': 95, 'd_closet': 80, 'd_bath': 80, 'd_r7': 80, 'p_r6': 88, 'd_r5': 90, 'd_bal': 70},
    'z47-077': {'d_entrance': 90, 'd_4_5': 70, 'd_5_1': 70, 'd_3_1': 80, 'd_1_2': 70},
    'try-220229': {'d_entrance': 90, 'd_bath': 80, 'd_loggia': 80},
    'try-220232': {'d_entrance': 90, 'd_bal': 70, 'd_kitchen': 80, 'd_bath': 80, 'd_bed1': 80, 'd_bed2': 80},
}
for name, ож in OJIDAEM.items():
    sheet = json.loads((FIX / (name + '.json')).read_text(encoding='utf-8'))
    kk = {'m': 100.0, 'cm': 1.0, 'mm': 0.1}[sheet['units']]
    new = PG.primenit(sheet, [])
    got = {o['id']: round(o['width'] * kk) for o in new['levels'][0]['openings'] if o['type'] != 'window'}
    check(got == ож, 'лист %s: двери после правила %s' % (name, got if got != ож else 'как задумано'))
    pr_off = PG.primenit(sheet, [], dict(PG.PRAVILA, enabled=False))
    check(pr_off is sheet, 'лист %s: − контроль, выключено — ответ нейросети как есть' % name)
    for o0, o1 in zip(sheet['levels'][0]['openings'], new['levels'][0]['openings']):
        if o0['type'] == 'window':
            continue
        c0, c1 = (o0['offset'] + o0['width'] / 2), (o1['offset'] + o1['width'] / 2)
        check(abs(c1 - c0) * kk <= 5.0 + 1e-6, '%s %s: центр сдвинулся не больше 5 см' % (name, o0['id']))
        check(o0['width'] == o1['width'] or o1.get('src') == PG.SRC, '%s %s: изменённый проём помечен src' % (name, o0['id']))

print('\nИТОГО: %s' % ('всё ок' if not bad else 'ПРОВАЛ %d' % len(bad)))
sys.exit(1 if bad else 0)
