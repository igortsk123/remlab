"""Отладка 174, шаг «чистка балкона» + «лоджия не меньше своей цифры» (Fable otvet-77, директор router 28.11; условия до счёта — otladka/OZHIDANIE-lodzhiya-p7.md c60042cd).
Балкон/лоджия по имени с собственной цифрой листа входит в П7g: q = (площадь по внутренним граням / цифра) / норма листа (медиана — только по комнатам),
своя полоса storozh_rules.json p7g.band_balkon = 0,75…5,0 (низ — как у комнат; верх 1,50 / 0,3). Ключа нет → балконы не проверяются (как до шага).
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json. Геометрия настоящая (get_rooms → room_ratios → f7g), привязка подписей — тождественная T.
Запуск: python tools/floorplan/etazhi/test_lodzhiya_p7.py (нужны numpy, pillow, shapely)."""
import copy
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, этим проверкам они не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'      # правила — свои, из репо
os.environ['LABELS_SRC'] = 'labels5'
import storozh as S  # noqa: E402

assert os.path.abspath(S.__file__) == os.path.join(HERE, 'storozh.py'), 'импортирован не рабочий storozh: %s' % S.__file__

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + info) if info else ''))
    if not ok:
        fails.append(name)


T = {'ax': 1.0, 'bx': 0.0, 'ay': 1.0, 'by': 0.0}          # подписи уже в метрах плана
R0 = S.RULES


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def flat(log=(5, 3, 7, 4.2), log_name='Лоджия', extra=()):
    """3 комнаты (18 / 12 / 10 м², цифры листа = площадям → а = 1) + лоджия; стен нет → площадь по внутренним граням = площадь контура"""
    rooms = [{'id': 'A', 'name': 'Комната', 'polygon': box(0, 0, 6, 3)},
             {'id': 'B', 'name': 'Спальня', 'polygon': box(6, 0, 10, 3)},
             {'id': 'C', 'name': 'Кухня', 'polygon': box(0, 3, 5, 5)}]
    if log:
        rooms.append({'id': 'D', 'name': log_name, 'polygon': box(*log)})
    rooms += [{'id': 'E%d' % i, 'name': nm, 'polygon': box(*pg)} for i, (nm, pg) in enumerate(extra)]
    return {'units': 'm', 'levels': [{'rooms': rooms, 'walls': [], 'openings': []}]}


def p7(plan, labels, rules=None):
    S.RULES = rules or R0
    try:
        rooms = S.get_rooms(plan, 1.0)
        return S.f7g(plan, rooms, 1.0, labels, T)
    finally:
        S.RULES = R0


def lab(x0, y0, x1, y1, v):
    return ((x0 + x1) / 2.0, (y0 + y1) / 2.0, v)


ROOMS_LAB = [lab(0, 0, 6, 3, 18.0), lab(6, 0, 10, 3, 12.0), lab(0, 3, 5, 5, 10.0)]
NOBAL = copy.deepcopy(R0)
NOBAL['p7g'].pop('band_balkon', None)

# --- файл правил ---
bb = R0['p7g'].get('band_balkon') or {}
check('R1 storozh_rules.json: p7g.band_balkon = 0,75…5,0, _why с «otvet-77» и «OZHIDANIE-lodzhiya-p7», полоса комнат прежняя 0,75…1,50',
      bb.get('lo') == 0.75 and bb.get('hi') == 5.0 and 'otvet-77' in bb.get('_why', '') and 'OZHIDANIE-lodzhiya-p7' in bb.get('_why', '')
      and R0['p7g']['band'] == {'lo': 0.75, 'hi': 1.5}, json.dumps(bb, ensure_ascii=False)[:120])

# --- (+) случаи из условий ---
ok, txt, det = p7(flat(log=(5, 3, 7, 4.2)), ROOMS_LAB + [lab(5, 3, 7, 4.2, 3.4)])
q = det['qmap'][3]
check('L1 лоджия 2,4 при цифре 3,4 → тревога П7 (q ≈ 0,71 < 0,75), в тексте лоджия и полоса балкона', ok is False and abs(q - 2.4 / 3.4) < 1e-6
      and '«Лоджия»: на листе 3.4, в ответе 2.4' in txt and 'полоса балкона 0.75…5.00' in txt and det['балконов_проверено'] == 1, txt)
check('L1б в «вне» — только лоджия; комнаты в норме (q = 1)', [v[0] for v in det['вне']] == ['Лоджия'] and all(abs(det['qmap'][j] - 1.0) < 1e-6 for j in (0, 1, 2)), str(det['вне']))
ok, txt, det = p7(flat(log=(5, 3, 9.1, 4)), ROOMS_LAB + [lab(5, 3, 9.1, 4, 2.05)])
check('L2 лоджия 4,1 при цифре 2,05 (× 0,5) → нет тревоги (q ≈ 2,0 внутри 0,75…5,0), в тексте «не меньше своей цифры»',
      ok is True and abs(det['qmap'][3] - 2.0) < 1e-6 and 'балконов с цифрой 1 — не меньше своей цифры' in txt, txt)

# --- −КОНТРОЛЬ: ключа нет → как до шага (балкон не проверяется, текст и детали прежние) ---
ok, txt, det = p7(flat(log=(5, 3, 7, 4.2)), ROOMS_LAB + [lab(5, 3, 7, 4.2, 3.4)], NOBAL)
check('K1 −КОНТРОЛЬ: без p7g.band_balkon лоджия 2,4 при 3,4 → тревоги НЕТ (старое правило — балконы не в П7g)', ok is True, txt)
check('K2 −КОНТРОЛЬ: без ключа текст побайтно прежний, в деталях нет «балконов_проверено», «вне» пусто',
      txt == 'площадь по геометрии сходится с цифрами листа (3 комн., норма — медиана остальных комнат листа, полоса 0.75…1.50)'
      and 'балконов_проверено' not in det and det['вне'] == [], txt)

# --- границы полосы и имена ---
for a, want, nm in ((0.75, True, 'ровно 0,75'), (0.74, False, '0,74'), (5.0, True, 'ровно 5,0'), (5.05, False, '5,05')):
    area = round(a * 2.0, 6)                      # цифра 2,0; лоджия шириной 1 м и длиной area
    ok, txt, det = p7(flat(log=(5, 3, 5 + area, 4)), ROOMS_LAB + [lab(5, 3, 5 + area, 4, 2.0)])
    check('B %s → %s' % (nm, 'нет тревоги' if want else 'тревога'), ok is want and abs(det['qmap'][3] - a) < 1e-6, txt)
for nm in ('Балкон', 'Терраса', 'Лоджия 2'):
    ok, txt, _ = p7(flat(log=(5, 3, 7, 4.2), log_name=nm), ROOMS_LAB + [lab(5, 3, 7, 4.2, 3.4)])
    check('N «%s» — тоже балкон по имени (is_balcony) → тревога' % nm, ok is False and '«%s»' % nm in txt, txt)
ok, txt, det = p7(flat(log=(5, 3, 7, 4), log_name='Лоджия'), ROOMS_LAB + [lab(5, 3, 7, 4, 2.8)])
check('N2а лоджия 2,0 при цифре 2,8 → тревога (порога площади нет)', ok is False and '«Лоджия»' in txt, txt)
ok, txt, det = p7(flat(log=(5, 3, 7, 4), log_name='Гардероб'), ROOMS_LAB + [lab(5, 3, 7, 4, 2.8)])
check('N2б −КОНТРОЛЬ: та же малая комната «Гардероб» (не балкон, цифра 2,8 < 3 м²) → не проверяется, как раньше', ok is True and 'балконов' not in txt, txt)

# --- без цифры у лоджии и норма только по комнатам ---
ok, txt, det = p7(flat(log=(5, 3, 7, 4.2)), ROOMS_LAB)
check('C1 у лоджии нет своей цифры → не проверяется (балконов с цифрой 0)', ok is True and det['балконов_проверено'] == 0 and 'балконов' not in txt, txt)
ok, txt, det = p7(flat(log=(5, 3, 7, 3.2)), ROOMS_LAB + [lab(5, 3, 7, 3.2, 3.4)])
check('C2 норма — только по комнатам: лоджия с q ≈ 0,12 не сдвигает q комнат (= 1), тревога только у лоджии',
      ok is False and all(abs(det['qmap'][j] - 1.0) < 1e-6 for j in (0, 1, 2)) and [v[0] for v in det['вне']] == ['Лоджия'], txt)

# --- комната и лоджия вне полосы одновременно; лист с < 3 комнатами (общая медиана); лист без комнат для нормы ---
lab_bad = [lab(0, 0, 6, 3, 18.0), lab(6, 0, 10, 3, 6.0), lab(0, 3, 5, 5, 10.0), lab(5, 3, 7, 4.2, 3.4)]     # Спальня 12 при цифре 6 → q = 2
ok, txt, det = p7(flat(log=(5, 3, 7, 4.2)), lab_bad)
check('M1 комната вне полосы + лоджия меньше цифры → тревога, в тексте и в «вне» обе (лоджия — после комнат)', ok is False and '«Спальня»' in txt and '«Лоджия»' in txt
      and {'Лоджия', 'Спальня'} <= {v[0] for v in det['вне']} and det['вне'][-1][0] == 'Лоджия', txt)
pl = flat(log=(5, 3, 7, 4.2))
pl['levels'][0]['rooms'] = [r for r in pl['levels'][0]['rooms'] if r['id'] != 'C']
ok, txt, det = p7(pl, [lab(0, 0, 6, 3, 18.0), lab(6, 0, 10, 3, 12.0), lab(5, 3, 7, 4.2, 3.4)])
check('M2 2 комнаты → общая медиана %.3f: лоджия q = 0,706/%.3f ≈ 0,73 → тревога' % (R0['p7g']['glob_median'], R0['p7g']['glob_median']),
      ok is False and det['как'] == 'общая медиана' and abs(det['qmap'][2] - (2.4 / 3.4) / R0['p7g']['glob_median']) < 1e-6, txt)
pl = flat(log=(5, 3, 7, 4.2))
pl['levels'][0]['rooms'] = [r for r in pl['levels'][0]['rooms'] if r['id'] == 'D']
ok, txt, det = p7(pl, [lab(5, 3, 7, 4.2, 3.4)])
check('M3 на листе нет комнат для нормы (одна лоджия) → None, как до шага', ok is None and 'нет комнат с цифрой' in txt, txt)

# --- П10 не тронут; звонок по П7 для opus ---
ok, txt, det = p7(flat(log=(5, 3, 7, 4.2)), ROOMS_LAB + [lab(5, 3, 7, 4.2, 3.4)])
p10, r10 = S.f10(det)
check('F1 П10 не тронут: балкон в П10 по-прежнему не считается (лоджия вне полосы → П10 «да»)', p10 is True, r10)
bad, info = S.split_features([('П7', txt, False)], 'opus', 'легло', R0)
g = S.finish({'класс': 'с подписями'}, bad, info, 'легло', R0)
check('F2 П7 от лоджии у opus → звонок П7 (жёсткий, как у комнат)', g['звонки'] == ['П7'] and S.verdict(g).startswith('звонок П7'), S.verdict(g))

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))


def test_lodzhiya_p7():
    """для pytest: все проверки выше выполнены при импорте; красные — список"""
    assert not fails, fails


if __name__ == '__main__':
    sys.exit(1 if fails else 0)
