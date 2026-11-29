"""Отладка 174, шаг В (Fable otvet-75; условия otladka/OZHIDANIE-shag-A-V.md): П7с не считает границу двух комнат без стены между ними (ключ p7s.open_shared).
Отрезок контура, общий с соседней комнатой (≤ tol 0,15 м от её контура), без стены под ним — не в числителе и не в знаменателе; остаток < 1 м → комната не считается.
Синтетика, $0, без сети и чужих папок; правила — свой storozh_rules.json.
Проверки: (не звонит) кухня-гостиная — две комнаты без стены между ними, прочий контур на стенах → П7с «да»; −контроль: ключ выкл → та же планировка звонит;
(звонит) комната раздута ×1,25 поверх стены к соседу → П7с «нет» и с ключом; граница соседа без стены, но комната и снаружи без стен → звонит; остаток < 1 м → не считается.
Запуск: python tools/floorplan/etazhi/test_shag_v_p7s.py (нужны numpy, pillow, shapely)."""
import copy
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, этим проверкам они не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'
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


def W(i, a, b):
    return {'id': i, 'from': list(a), 'to': list(b), 'thickness': 0.2, 'kind': 'interior'}


def plan(rooms, walls):
    return {'units': 'm', 'levels': [{'rooms': [{'id': 'r%d' % i, 'name': nm, 'polygon': p} for i, (nm, p) in enumerate(rooms)], 'walls': walls, 'openings': []}]}


def f7s(p, rules=None):
    if rules is not None:
        old = S.RULES
        S.RULES = rules
    try:
        return S.f7s(p, S.get_rooms(p, 1.0), 1.0)
    finally:
        if rules is not None:
            S.RULES = old


# кухня-гостиная: 0..4 × 0..4 и 4..5,5 × 0..4, внешний контур 5,5×4 — стены, между комнатами (x = 4) стены НЕТ
# кухня без ключа: на стенах 1,5 + 4 + 1,5 + 0,3 (углы x = 4 в полосе стен y) = 7,3 из 11 = 66 % < 70 % — звонит; с ключом граница x = 4 (3,7 м) не в счёте → 100 %
OUTER = [W('a', (0, 0), (5.5, 0)), W('b', (5.5, 0), (5.5, 4)), W('c', (5.5, 4), (0, 4)), W('d', (0, 4), (0, 0))]
KG = plan([('Гостиная', [[0, 0], [4, 0], [4, 4], [0, 4]]), ('Кухня', [[4, 0], [5.5, 0], [5.5, 4], [4, 4]])], OUTER)

c = S.RULES['p7s'].get('open_shared') or {}
check('V0 файл правил: p7s.open_shared вкл, min_rest_m 1,0, _why с «шаг В», «otvet-75», датой; порог 0,70 и tol 0,15 не тронуты',
      c.get('enabled') is True and c.get('min_rest_m') == 1.0 and 'шаг В' in c.get('_why', '') and 'otvet-75' in c['_why'] and '28.11' in c['_why']
      and S.RULES['p7s']['min_share'] == 0.7 and S.RULES['p7s']['tol_m'] == 0.15)

p, r = f7s(KG)
check('V1 (не звонит) кухня-гостиная без стены между комнатами → П7с «да», в тексте исключённые 7,4 м (3,7 у каждой)', p is True and 'не в счёте: 7.4 м' in r, r)
r2 = copy.deepcopy(S.RULES)
r2['p7s']['open_shared']['enabled'] = False
p, r = f7s(KG, r2)
check('V2 −КОНТРОЛЬ: ключ выкл → та же кухня-гостиная ЗВОНИТ (кухня 66 %), текст прежний без хвоста', p is False and 'Кухня' in r and 'не в счёте' not in r, r)

# (звонит) раздутая как на стенде: Гостиная ×1,25 по площади вокруг центра (2, 2), край ушёл со стен на 0,236 м и залез на кухню поверх стены x = 4
WALLED = OUTER + [W('e', (4, 0), (4, 4))]
h = 2 * 1.25 ** 0.5
INFL = plan([('Гостиная', [[2 - h, 2 - h], [2 + h, 2 - h], [2 + h, 2 + h], [2 - h, 2 + h]]), ('Кухня', [[4, 0], [5.5, 0], [5.5, 4], [4, 4]])], WALLED)
p, r = f7s(INFL)
check('V3 (звонит) раздутая ×1,25 вылезла на соседа поверх стены → П7с «нет» у гостиной и с ключом', p is False and 'Гостиная' in r, r)
p0, _r0 = f7s(INFL, r2)
check('V4 раздутая звонит и при выкл ключе (ловля не потеряна, тот же исход)', p0 is False)

# (звонит) граница с соседом без стены не в счёте, но и остальной контур без стен (стена только снизу у гостиной)
FREE = plan([('Гостиная', [[0, 0], [4, 0], [4, 4], [0, 4]]), ('Кухня', [[4, 0], [5.5, 0], [5.5, 4], [4, 4]])], [W('a', (0, 0), (4, 0))])
p, r = f7s(FREE)
check('V5 (звонит) открытая граница не в счёте, но остальной контур без стен → П7с «нет»', p is False, r)

# остаток контура < min_rest_m → комната не считается (порог поднят в копии правил, чтобы сработал на синтетике)
r3 = copy.deepcopy(S.RULES)
r3['p7s']['open_shared']['min_rest_m'] = 8.0                  # кухня: остаток 7,3 м < 8 — не считается; гостиная 12,3 м — считается
p, r = f7s(KG, r3)
check('V6 остаток < min_rest_m: кухня не считается (в тексте «не считал: «Кухня»»), гостиная держится → «да»', p is True and 'не считал: «Кухня»' in r and '1 комн.' in r, r)
r3['p7s']['open_shared']['min_rest_m'] = 13.0                 # обе меньше — П7с не считается
p, r = f7s(KG, r3)
check('V7 остаток < min_rest_m у всех → П7с не считается (None, справка в тексте)', p is None and 'не считал' in r, r)

print('ИТОГ: %d проверок, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
