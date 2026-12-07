"""Тест ± правила «узкая дверь < 0,5 м → минимум по виду» (dveri_min.py; директор router 30.11). Запуск: python tools/floorplan/etazhi/tests/test_dveri_min.py"""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dveri_min as DM  # noqa: E402
import plan_pravila as PP  # noqa: E402
import vhod_naruzhu as VN  # noqa: E402

VKL = dict(DM.PRAVILA, enabled=True)
bad = []


def check(cond, msg):
    print(('ок: ' if cond else 'НЕ ОК: ') + msg)
    if not cond:
        bad.append(msg)


def plan(ops, units='m', s=1.0):
    """Три комнаты в ряд 4×4 м: A (0..4) — Комната 1, B (4..8) — Комната 2, C (8..12) — Санузел; наружная стена w_out (низ A, y=0)."""
    def sq(x0):
        return [[x0 * s, 0], [(x0 + 4) * s, 0], [(x0 + 4) * s, 4 * s], [x0 * s, 4 * s]]
    walls = [{'id': 'w_out', 'from': [0, 0], 'to': [4 * s, 0]},
             {'id': 'w_ab', 'from': [4 * s, 0], 'to': [4 * s, 4 * s]},
             {'id': 'w_bc', 'from': [8 * s, 0], 'to': [8 * s, 4 * s]},
             {'id': 'w_short', 'from': [0, 4 * s], 'to': [0.6 * s, 4 * s]}]
    return {'version': 'plan.v1', 'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops,
            'rooms': [{'id': 'A', 'name': 'Комната 1', 'polygon': sq(0)}, {'id': 'B', 'name': 'Комната 2', 'polygon': sq(4)},
                      {'id': 'C', 'name': 'Санузел', 'polygon': sq(8)}]}]}


def op(i, wall, off, w, t='door', s=1.0):
    return {'id': i, 'type': t, 'wall': wall, 'offset': off * s, 'width': w * s}


def get(p, i):
    return next(o for o in p['levels'][0]['openings'] if o['id'] == i)


# (−) выкл (как в репо): тот же объект, байт в байт
src = plan([op('d1', 'w_out', 1.0, 0.35), op('d2', 'w_ab', 1.0, 0.4)])
raw = json.dumps(src, ensure_ascii=False, sort_keys=True)
check(DM.PRAVILA['enabled'] is False, 'в репо правило выключено (dveri_min.json enabled: false)')
check(DM.primenit(src) is src and json.dumps(src, ensure_ascii=False, sort_keys=True) == raw, 'выкл: тот же объект, план не изменён')
VN.PRAVILA['enabled'] = False                                               # Ч6 (вход наружу) пишет opens_to — здесь проверяем только dveri_min
p, h, _s, _n = PP.primenit(src)
check(p is src, 'выкл: plan_pravila.primenit возвращает тот же план')

# (+) вкл: вход 0,35 → 0,8 от центра; межкомнатная 0,4 → 0,7; проход в санузел 0,45 → 0,6
src = plan([op('d1', 'w_out', 1.0, 0.35), op('d2', 'w_ab', 1.0, 0.4), op('d3', 'w_bc', 2.0, 0.45, 'passage')])
notes = []
p = DM.primenit(src, notes, VKL)
check(p is not src and json.dumps(src, sort_keys=True) == json.dumps(plan([op('d1', 'w_out', 1.0, 0.35), op('d2', 'w_ab', 1.0, 0.4),
                                                                           op('d3', 'w_bc', 2.0, 0.45, 'passage')]), sort_keys=True), 'вкл: вход не меняется (копия)')
d1, d2, d3 = get(p, 'd1'), get(p, 'd2'), get(p, 'd3')
check(abs(d1['width'] - 0.8) < 1e-9 and abs(d1['offset'] + 0.4 - (1.0 + 0.175)) < 1e-9, 'вход 0,35 → 0,8, центр на месте')
check(abs(d2['width'] - 0.7) < 1e-9, 'межкомнатная 0,4 → 0,7')
check(abs(d3['width'] - 0.6) < 1e-9, 'проход в санузел 0,45 → 0,6')
check(len(notes) == 3 and all('→' in n for n in notes), 'заметки по каждому проёму')

# (−) 0,5 и шире не трогаем; окна не трогаем никогда
src = plan([op('d1', 'w_out', 1.0, 0.5), op('o1', 'w_ab', 1.0, 0.3, 'window')])
check(DM.primenit(src, [], VKL) is src, '0,5 м и окно 0,3 — без изменений')

# сдвиг в пределах стены: у самого края
p = DM.primenit(plan([op('d1', 'w_out', 0.0, 0.3)]), [], VKL)
d1 = get(p, 'd1')
check(d1['offset'] == 0.0 and abs(d1['width'] - 0.8) < 1e-9, 'у края стены: сдвиг внутрь стены, offset ≥ 0')
p = DM.primenit(plan([op('d1', 'w_out', 3.8, 0.2)]), [], VKL)
d1 = get(p, 'd1')
check(abs(d1['offset'] + d1['width'] - 4.0) < 1e-9, 'у другого края: конец проёма = конец стены')

# (−) не влезает: соседний проём ближе зазора; стена короче нового проёма
n = []
src = plan([op('d1', 'w_out', 1.0, 0.3), op('o1', 'w_out', 1.5, 1.2, 'window')])
check(DM.primenit(src, n, VKL) is src and 'не трогаю' in n[0], 'расширение зашло бы на окно той же стены — не трогаю')
n = []
src = plan([op('d1', 'w_short', 0.1, 0.3)])
check(DM.primenit(src, n, VKL) is src and 'короче' in n[0], 'стена 0,6 м короче 0,8 — не трогаю')

# единицы см: 35 см → 80 см
p = DM.primenit(plan([op('d1', 'w_out', 1.0, 0.35, s=100)], units='cm', s=100), [], VKL)
check(abs(get(p, 'd1')['width'] - 80) < 1e-6, 'единицы см: 35 → 80')

# Кадры мерки (ответы Opus как были, фикстуры fixtures/dveri_min/): №09 арка шириной 0 → не дверь; №03 дверь ниши 0,69 м → не шире ниши − 0,1
FX = Path(__file__).resolve().parent / 'fixtures' / 'dveri_min'


def fx(name):
    return json.loads((FX / name).read_text(encoding='utf-8'))


src, n = fx('kazan-14168446.json'), []
check(DM.primenit(src, n, VKL) is src and any('arch_k' in x and 'не дверь' in x for x in n), '№09 kazan-14168446: arch_k 0,0001 м < 0,2 — не трогаю')
src = fx('kazan-14168446.json')
get(src, 'arch_k')['width'] = 0.25                                           # −контроль: та же арка 0,25 м — уже дверь, расширяется
p = DM.primenit(src, [], VKL)
check(p is not src and abs(get(p, 'arch_k')['width'] - 0.6) < 1e-9, '№09 −контроль: арка 0,25 м → 0,6 (санузел)')
src, n = fx('kazan-12601364.json'), []
check(DM.primenit(src, n, VKL) is src and any('d_c2' in x and 'сторона комнаты' in x for x in n), '№03 kazan-12601364: ниша 0,69 − 0,1 < 0,7 — не трогаю')
src = fx('kazan-12601364.json')
for r in src['levels'][0]['rooms']:                                           # −контроль: та же ниша шириной 1,0 м — дверь 0,7 влезает
    if r['name'] == 'Комната 2':
        r['polygon'] = [[4.68, 5.99], [5.68, 5.99], [5.68, 6.56], [4.68, 6.56]]
p = DM.primenit(src, [], VKL)
check(p is not src and abs(get(p, 'd_c2')['width'] - 0.7) < 1e-9, '№03 −контроль: ниша 1,0 м → дверь 0,7')

# −контроль (совет 113): вкл — широкие проёмы и арки не сужаются, двери ≥ 0,5 м и окна не тронуты (синтетика и оба кадра мерки целиком)
src = plan([op('d1', 'w_out', 1.0, 0.35), op('a1', 'w_ab', 0.5, 1.6, 'passage'), op('d2', 'w_bc', 1.0, 0.9), op('d3', 'w_bc', 2.5, 0.5),
            op('o1', 'w_out', 2.5, 1.2, 'window')])
p = DM.primenit(src, [], VKL)
check(all(get(p, i) == get(src, i) for i in ('a1', 'd2', 'd3', 'o1')) and get(p, 'd1') != get(src, 'd1'),
      'арка 1,6, двери 0,9 и 0,5, окно — без изменений; рядом узкая 0,35 расширена')
for name in ('kazan-12601364.json', 'kazan-14168446.json'):
    src = fx(name)
    p = DM.primenit(src, [], VKL)
    k = DM.UNIT_M.get(src.get('units') or 'm', 1.0)
    ploho = [o['id'] for li, lv in enumerate(src['levels']) for o in lv.get('openings') or []
             for o2 in [next(x for x in p['levels'][li]['openings'] if x['id'] == o['id'])]
             if float(o2['width']) < float(o['width']) or ((o['type'] == 'window' or float(o['width']) * k >= 0.5) and o2 != o)]
    check(not ploho, f'{name}: сужений 0, двери ≥ 0,5 / арки / окна не тронуты {ploho or ""}')

# −контроль кода: без правила (порог 0) вкл ничего не меняет
src = plan([op('d1', 'w_out', 1.0, 0.35)])
check(DM.primenit(src, [], dict(VKL, uzhe_m=0.0)) is src, 'порог 0 — правило не срабатывает (контроль)')

print('ИТОГ:', 'всё ок' if not bad else 'ЕСТЬ ОШИБКИ (%d)' % len(bad))
sys.exit(1 if bad else 0)
