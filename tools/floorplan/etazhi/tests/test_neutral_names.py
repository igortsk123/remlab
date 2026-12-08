#!/usr/bin/env python3
"""T-98/14 п.10: проверки neutral_names по правилу «имена СЛОВАМИ на листе» (директор 26.11): слова есть → имена с листа (перевод английских); слов нет → «Комната N» (N с листа), исключения по видимому в ответе;
слова неизвестны → только перевод; регресс 14823156 (русские слова строчными не стираются); геометрия и исходный план не меняются."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # модуль — в tools/floorplan/etazhi/, тест — в tests/
from neutral_names import is_english, neutral  # noqa: E402


def sq(x, y, s=3.0):
    return [[x, y], [x + s, y], [x + s, y + s], [x, y + s]]


def plan(names, furn=None, outdoor=()):
    rooms = [{'id': f'r{i}', 'name': n, 'polygon': sq(i * 4, 0), **({'ceiling': False} if i in outdoor else {})} for i, n in enumerate(names)]
    return {'levels': [{'rooms': rooms, 'furniture': furn or []}]}


def names(p):
    return [r['name'] for r in p['levels'][0]['rooms']]


ok = True


def check(label, cond):
    global ok
    print(f'{label}: {"ок" if cond else "НЕ ОК"}')
    ok &= bool(cond)


p = plan(['Room', 'Kitchen', 'Hall', 'Corridor', 'Bathroom', 'WC', 'Balcony', 'Loggia', 'Storage', 'Wardrobe', 'Bedroom'])
new, rep = neutral(p, True)
check('слова есть: перевод по словарю', names(new) == ['Комната 1', 'Кухня', 'Прихожая', 'Коридор', 'Санузел', 'Туалет', 'Балкон', 'Лоджия', 'Кладовая', 'Гардеробная', 'Спальня'] and rep['английских_имён_осталось'] == 0)
check('геометрия не тронута, исходный план цел', [r['polygon'] for r in new['levels'][0]['rooms']] == [r['polygon'] for r in p['levels'][0]['rooms']] and p['levels'][0]['rooms'][0]['name'] == 'Room')
src = plan(['кухня', 'ванная', 'коридор', 'комната', 'комната', 'кладовка'])
new, rep = neutral(src, True)
check('регресс 14823156: слова с листа не стираются; с большой буквы; одинаковые пронумерованы', names(new) == ['Кухня', 'Ванная', 'Коридор', 'Комната 1', 'Комната 2', 'Кладовка'])
check('текст листа (исходный план) не изменён', names(src) == ['кухня', 'ванная', 'коридор', 'комната', 'комната', 'кладовка'])
new, rep = neutral(plan(['Лоджия', 'Кухня', 'Кухня', 'Спальня', 'Спальня', 'с/у', 'с/у', 'Холл']), True, kak_u_opus=False)
check('одинаковые имена на листе со словами нумеруются, одиночные — нет; «с/у» → «Санузел» (словарь РФ-подписей, T-v98-kod-d, TG 2288)',
      names(new) == ['Лоджия', 'Кухня 1', 'Кухня 2', 'Спальня 1', 'Спальня 2', 'Санузел 1', 'Санузел 2', 'Холл'])
new, rep = neutral(plan(['Кухня', 'Комната', 'Санузел', 'Прихожая']), False, kak_u_opus=False)
check('слов нет: догадки по русски стираются → «Комната N»', names(new) == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната 4'])
new, rep = neutral(plan(['3', '2', '1', '5']), False)
check('голые номера → «Комната N» по порядку, номер листа в имя не идёт (T-20261130-golaya-cifra: вернёт сверка номеров, если сверит)',
      names(new) == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната 4'] and len(rep['номер_листа_снят']) == 4)
new, rep = neutral(plan(['5 (room)', '4 (kitchen)', '17 Room', 'Hall']), False)
check('«5 (room)», «4 (kitchen)», «17 Room», «Hall» без слов → номера листа не в имени; дубли — мимо занятой «Комната 1»', names(new) == ['Комната 2', 'Комната 3', 'Комната 4', 'Комната 1'])
f = [{'type': 'stove', 'center': [1.5, 1.5]}, {'type': 'toilet', 'center': [5.5, 1.5]}, {'type': 'bathtub', 'center': [5.5, 2.0]}, {'type': 'toilet', 'center': [9.5, 1.5]}, {'type': 'bathtub', 'center': [17.5, 1.5]}]
new, rep = neutral(plan(['Kitchen', 'Bathroom', 'WC', 'Room', 'Bath', 'Balcony'], f, outdoor=(5,)), False)
check('слов нет: плита→Кухня, унитаз+ванна→Санузел, унитаз→Туалет, пусто→Комната N, ванна→Ванная, без потолка→Балкон', names(new) == ['Кухня', 'Санузел', 'Туалет', 'Комната 1', 'Ванная', 'Балкон'])
new, rep = neutral(plan(['Room', 'Кухня', '1']), None)
check('слова неизвестны: только перевод английских, остальное не трогаем', names(new) == ['Комната 2', 'Кухня', '1'] or names(new) == ['Комната 1', 'Кухня', '1'] or names(new)[1:] == ['Кухня', '1'])
check('is_english', is_english('Room (left)') and not is_english('Комната') and not is_english('1 Комната') and not is_english('кухня'))
# (T-20261208-04) где ниже `kak_u_opus=False` — проверка чистки слов, которые ЕСТЬ в списке v3: при включённом правиле сайт их не меняет (test_imena_v3.py)
# --- 28.11 (T-171/хвост, чистка балкона): без слов на листе имя балкона/лоджии НЕ стирается — поле чертёжника ИЛИ слово в имени (OUTDOOR_RE)
OUT_NAMES = ['7 (лоджия)', 'Loggia', 'Balcony', '3 (балкон)']
for w in (False, None, True):
    new, rep = neutral(plan(OUT_NAMES), w)
    check(f'(+) слова={w}: «7 (лоджия)», Loggia, Balcony, «3 (балкон)» — ни одного «Комната N»', not any(n.startswith('Комната') for n in names(new)))
new, rep = neutral(plan(OUT_NAMES), False)
check('(+) слов нет: балкон по имени → «Балкон», лоджия → «Лоджия» (номера листа у улицы нет — как у поля ceiling:false), дубли пронумерованы',
      names(new) == ['Лоджия 1', 'Лоджия 2', 'Балкон 1', 'Балкон 2'])
new, rep = neutral(plan(['Лоджия', 'Кухня', 'Лоджия']), False, kak_u_opus=False)
check('(+) две лоджии → «Лоджия 1», «Лоджия 2»', names(new) == ['Лоджия 1', 'Комната 1', 'Лоджия 2'])
new, rep = neutral(plan(['Terrace', 'Room']), False)
check('(+) Terrace по имени — тоже улица', names(new)[0] == 'Лоджия')
new, rep = neutral(plan(['Прихожая', 'Hall', 'Кладовая', '5 (room)']), False, kak_u_opus=False)
check('(−) слов нет: прихожая, Hall, Кладовая → «Комната N» как раньше; «5 (room)» — без номера листа', names(new) == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната'])
new, rep = neutral(plan(['7 Комната', 'Room']), False)
check('«7 Комната» (номер с листа) → «Комната» без номера листа', names(new) == ['Комната', 'Комната 1'])
new, rep = neutral(plan(['Комната 7', 'Room']), False)
check('(−) «Комната 7» без слов → «Комната 1»: как и ДО правки (номер после слова не читается sheet_number; правка этого не меняет, см. отчёт)', names(new) == ['Комната 1', 'Комната 2'])
new, rep = neutral(plan(['Room', 'Kitchen'], outdoor=(0,)), False)
check('поле ceiling:false по-прежнему делает улицу при любом имени', names(new)[0] == 'Лоджия')
# --- 29.11 (T-try-E8, директор router, владелец TG 2176): «Комната N» — только с окном; без окна: у входной двери → «Прихожая», вытянутое → «Коридор», прочее → «Помещение N».
# Окно/вход — из проёмов того же плана; нет окон/проёмов → прежнее поведение. Плоский план: наружная стена y=0 (x 0…60), комнаты — квадраты 3×3 в ряд (шаг 4 м) под ней; проём i — по центру комнаты i.
def plan_o(names, windows=(), doors=(), polys=None, units='m', extra_open=(), walls=True):
    rooms = [{'id': f'r{i}', 'name': n, 'polygon': (polys or {}).get(i) or sq(i * 4, 0)} for i, n in enumerate(names)]
    k = {'m': 1.0, 'cm': 100.0}[units]
    for r in rooms:
        r['polygon'] = [[x * k, y * k] for x, y in r['polygon']]
    ops = [{'id': f'w{i}', 'wall': 'wext', 'type': 'window', 'offset': (i * 4 + 1.0) * k, 'width': 1.0 * k} for i in windows]
    ops += [{'id': f'd{i}', 'wall': 'wext', 'type': 'door', 'offset': (i * 4 + 1.0) * k, 'width': 1.0 * k} for i in doors] + list(extra_open)
    lv = {'rooms': rooms, 'furniture': [], 'openings': ops}
    if walls:
        lv['walls'] = [{'id': 'wext', 'from': [0, 0], 'to': [60 * k, 0], 'kind': 'exterior', 'thickness': 0.3 * k}]
    return {'units': units, 'levels': [lv]}


# комнаты: 0 — с окном; 1 — без окна, у входной двери; 2 — без окна, квадрат 3×3 без двери; 3 — без окна, 3×1,2 (короткая ≤ 1,5); 4 — без окна, 6×2 (отношение 3, короткая 2,0); 5 — без окна, 3×1,6 (не вытянутое)
P6 = {3: [[12, 0], [15, 0], [15, 1.2], [12, 1.2]], 4: [[16, 0], [22, 0], [22, 2], [16, 2]], 5: [[24, 0], [27, 0], [27, 1.6], [24, 1.6]]}
new, rep = neutral(plan_o(['Room'] * 6, windows=(0,), doors=(1,), polys=P6), False)
check('(E8) окно → «Комната 1»; без окна: у входной двери → Прихожая; прочее без окна → Помещение N (в т.ч. вытянутое БЕЗ двери-прохода: кладовая/туалет — не Коридор)',
      names(new) == ['Комната 1', 'Прихожая', 'Помещение 1', 'Помещение 2', 'Помещение 3', 'Помещение 4'])
check('(E8) в отчёте — все пять смен по проёмам с причиной', len(rep['по_проёмам']) == 5 and rep['по_проёмам'][0][2] == 'без окна, у входной двери')
new, rep = neutral(plan_o(['Прихожая', 'Спальня'], windows=(1,), doors=(0,)), False, kak_u_opus=False)
check('(E8) «Прихожая» от читателя без окна, у входа → Прихожая (по проёму, не по слову); «Спальня» с окном → «Комната N», не Прихожая', names(new) == ['Прихожая', 'Комната 1'])
new, rep = neutral(plan_o(['Room', 'Room'], windows=(0, 1), doors=(0,)), False)
check('(E8) (−) комната с окном, у которой ещё и входная дверь, остаётся «Комната N» (жилая с окном не Прихожая)', names(new) == ['Комната 1', 'Комната 2'])
adj = {1: [[4, 0], [7.5, 0], [7.5, 3], [4, 3]], 2: [[7.7, 0], [11, 0], [11, 3], [7.7, 3]]}      # комнаты 1 и 2 рядом (зазор 0,2 м), дверь на их стыке (центр x=7,6) касается обеих
new, rep = neutral(plan_o(['Room', 'Room', 'Room'], windows=(0,), doors=(), polys=adj, extra_open=[{'id': 'dm', 'wall': 'wext', 'type': 'door', 'offset': 7.1, 'width': 1.0}]), False)
check('(E8) дверь между двумя комнатами (касается обеих) — не входная: без окна → «Помещение N» (свой счёт: Комната 1, Помещение 1, Помещение 2)', names(new) == ['Комната 1', 'Помещение 1', 'Помещение 2'])
new, rep = neutral(plan_o(['Room', 'Room'], windows=(), doors=(1,)), False)
check('(E8) нет ни одного окна в плане → данных нет → прежнее «Комната N» (не Прихожая)', names(new) == ['Комната 1', 'Комната 2'])
p = plan_o(['Room', 'Room'], windows=(0,), doors=(1,))
del p['levels'][0]['openings']
new, rep = neutral(p, False)
check('(E8) в плане нет проёмов → прежнее «Комната N»', names(new) == ['Комната 1', 'Комната 2'])
new, rep = neutral(plan_o(['Room', 'Room'], windows=(0,), doors=(1,), walls=False), False)
check('(E8) проёмы есть, а стен нет (проём не привязать) → прежнее «Комната N»', names(new) == ['Комната 1', 'Комната 2'])
f1 = [{'type': 'stove', 'center': [5.5, 1.5]}, {'type': 'toilet', 'center': [9.5, 1.5]}]
p3 = plan_o(['Room', 'Room', 'Room'], windows=(0,), doors=(1,))
p3['levels'][0]['furniture'] = f1
new, rep = neutral(p3, False)
check('(E8) видимое главнее проёмов: без окна, но плита → Кухня, унитаз → Туалет', names(new) == ['Комната 1', 'Кухня', 'Туалет'])
new, rep = neutral(plan_o(['Room'] * 3, windows=(0,), doors=(1,), polys={2: [[8, 0], [11, 0], [11, 1.2], [8, 1.2]]}, units='cm'), False)
check('(E8) единицы плана — сантиметры: у входа → Прихожая, вытянутое без прохода → Помещение 1', names(new) == ['Комната 1', 'Прихожая', 'Помещение 1'])


def plan_p(rooms, opens, units='m'):
    """план из комнат (метры) и проёмов [(тип, (x, y))]: у каждого проёма своя короткая стена 1 м с центром в (x, y), offset 0, width 1 — центр проёма ровно в точке."""
    k = {'m': 1.0, 'cm': 100.0}[units]
    rs = [{'id': f'r{i}', 'name': 'Room', 'polygon': [[x * k, y * k] for x, y in poly]} for i, poly in enumerate(rooms)]
    ws = [{'id': f'w{j}', 'from': [(x - 0.5) * k, y * k], 'to': [(x + 0.5) * k, y * k], 'kind': 'interior'} for j, (_t, (x, y)) in enumerate(opens)]
    os_ = [{'id': f'o{j}', 'wall': f'w{j}', 'type': t, 'offset': 0, 'width': 1.0 * k} for j, (t, _p) in enumerate(opens)]
    return {'units': units, 'levels': [{'rooms': rs, 'walls': ws, 'openings': os_, 'furniture': []}]}


def rc(x0, y0, w, h):
    return [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]


# A, B — жилые с окном; C — 6×1,2 (короткая ≤ 1,5), две двери в A и B → Коридор; K — 1,2×2,0, ОДНА дверь в A → Помещение (кладовая/туалет не Коридор);
# D — 6×2,0 (короткая > 1,5, отношение 3), две двери в N1/N2 → Коридор по отношению сторон; E — 3×1,6 (не вытянутое: отношение 1,9), две двери в N3 → Помещение; N1–N3 — с окном
CORR = [rc(0, 1.4, 3, 3), rc(3.2, 1.4, 3, 3), rc(0, 0, 6, 1.2), rc(0, 4.7, 1.2, 2), rc(8, 0, 6, 2), rc(8, 2.2, 3, 3), rc(11.2, 2.2, 3, 3), rc(16, 0, 3, 1.6), rc(16, 1.8, 3, 3)]
CORR_O = [('window', (-0.1, 3.0)), ('window', (6.3, 3.0)), ('window', (7.9, 3.7)), ('window', (14.3, 3.7)), ('window', (15.9, 3.3)),
          ('door', (1.5, 1.3)), ('door', (4.5, 1.3)), ('door', (0.6, 4.6)), ('door', (9.5, 2.1)), ('door', (12.5, 2.1)), ('door', (17.0, 1.7)), ('door', (18.5, 1.7))]
CORR_NAMES = ['Комната 1', 'Комната 2', 'Коридор 1', 'Помещение 1', 'Коридор 2', 'Комната 3', 'Комната 4', 'Помещение 2', 'Комната 5']
new, rep = neutral(plan_p(CORR, CORR_O), False)
check('(E8) Коридор = без окна + вытянутое (≤ 1,5 м ИЛИ отношение ≥ 2,5) + ≥ 2 двери; одна дверь (кладовая) и «толстое» 3×1,6 — Помещение N; жилые с окном — Комната N', names(new) == CORR_NAMES)
new, rep = neutral(plan_p(CORR, CORR_O, 'cm'), False)
check('(E8) то же в сантиметрах — те же имена', names(new) == CORR_NAMES)
new, rep = neutral(plan_p(CORR, [o for o in CORR_O if o[0] == 'door'], 'm'), False)
check('(E8) окон в плане нет вовсе → данных нет, «Комната N» (коридор/кладовая не угадываются); 1,2×2 м — «Помещение» (golaya-cifra: жилой < 4 м² нет)',
      names(new) == ['Комната 1', 'Комната 2', 'Комната 3', 'Помещение 1', 'Комната 4', 'Комната 5', 'Комната 6', 'Комната 7', 'Комната 8'])
check('(E8) в отчёте по проёмам: 2 Коридор + 2 Помещение', sorted(w[1].split(' ')[0] for w in neutral(plan_p(CORR, CORR_O), False)[1]['по_проёмам']) == ['Коридор', 'Коридор', 'Помещение', 'Помещение'])
new, rep = neutral(plan_o(['Room'] * 3, windows=(0,), doors=(1,)), True)
check('(E8) слова на листе есть/неизвестны → правило по проёмам не работает, имена с листа как были', names(new) == ['Комната 1', 'Комната 2', 'Комната 3'] and not rep['по_проёмам'])
new, rep = neutral(plan_o(['Лоджия', 'Room', 'Room'], windows=(1,), doors=(2,)), False)
check('(E8) улица (балкон) по-прежнему по имени/полю, не по проёмам', names(new)[0] == 'Лоджия')
new, rep = neutral(plan_o(['3', '5', '2'], windows=(0,), doors=(1,)), False)
check('(E8) номер с листа и у «Помещение» не в имени, у Прихожей номера нет', names(new) == ['Комната', 'Прихожая', 'Помещение'])
_p = plan(['1', '5', 'Room'])
_p['levels'][0]['rooms'][1]['polygon'] = sq(4, 0, 1.0)
new, rep = neutral(_p, False)
check('(golaya-cifra) 1 м² → «Помещение» (жилой меньше 4 м² не бывает); 9 м² — «Комната»; свободный номер не обходит снятые номера листа',
      names(new) == ['Комната', 'Помещение', 'Комната 1'] and len(rep['малые']) == 1)
new, rep = neutral(plan(['1', '5']), None)
check('(golaya-cifra, −) слова неизвестны — голые номера не трогаем, как было', names(new) == ['1', '5'])
# --- 30.11 (директор router, мерка прихожей: kazan-13668456 — Opus нарисовал вход квартиры проходом `passage`, прихожая осталась «Помещение 1»)
PV = [{'id': 'pv', 'wall': 'wext', 'type': 'passage', 'offset': 5.0, 'width': 1.0}]                  # проход по центру комнаты 1, касается только её
new, rep = neutral(plan_o(['Room', 'Room'], windows=(0,), extra_open=PV), False)
check('(passage) вход квартиры проходом без двери, без окна → Прихожая', names(new) == ['Комната 1', 'Прихожая'])
new, rep = neutral(plan_o(['Room', 'Room', 'Room'], windows=(0,), polys=adj, extra_open=[{'id': 'pm', 'wall': 'wext', 'type': 'passage', 'offset': 7.1, 'width': 1.0}]), False)
check('(passage, −) проход между двумя комнатами (касается обеих) — не вход: «Помещение N»', names(new) == ['Комната 1', 'Помещение 1', 'Помещение 2'])
new, rep = neutral(plan_o(['Room', 'Room'], windows=(0, 1), extra_open=PV), False)
check('(passage, −) комната с окном и входом-проходом остаётся «Комната N»', names(new) == ['Комната 1', 'Комната 2'])
CORR_PV = [('passage', p) if t == 'door' and p in ((1.5, 1.3), (4.5, 1.3)) else (t, p) for t, p in CORR_O]      # у коридора C двери в A и B → проходы
new, rep = neutral(plan_p(CORR, CORR_PV), False)
check('(passage, −) проход дверью не считается: коридор C только с проходами — «Помещение N», остальное как было',
      names(new) == ['Комната 1', 'Комната 2', 'Помещение 1', 'Помещение 2', 'Коридор', 'Комната 3', 'Комната 4', 'Помещение 3', 'Комната 5'])
new, rep = neutral(plan_o(['Room', 'Room'], extra_open=PV), False)
check('(passage, −) окон в плане нет → данных нет, проход окна не заменяет: «Комната N»', names(new) == ['Комната 1', 'Комната 2'])
src = plan_o(['Room'] * 3, windows=(0,), doors=(1,))
before = json.dumps(src, sort_keys=True)
neutral(src, False)
check('(E8) исходный план не изменён', json.dumps(src, sort_keys=True) == before)

# --- (E8) запасное правило plan_to_result: Прихожая/Коридор гостиной не становятся; «Помещение N» (без окна) — кандидат, но самая большая жилая с окном побеждает
import importlib.util  # noqa: E402
_sp = importlib.util.spec_from_file_location('ptr_under_test', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'plan_to_result.py'))
PTR = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(PTR)
big = {0: [[0, 0], [5, 0], [5, 4], [0, 4]], 1: [[6, 0], [14, 0], [14, 6], [6, 6]], 2: [[15, 0], [18, 0], [18, 3], [15, 3]]}      # 0 — комната 5×4 с окном; 1 — БОЛЬШАЯ 8×6 без окна у входа; 2 — 3×3 без окна
p = plan_o(['Room'] * 3, windows=(0,), polys=big)
p['levels'][0]['openings'] += [{'id': 'dd', 'wall': 'wext', 'type': 'door', 'offset': 9.5, 'width': 1.0}]
new, rep = neutral(p, False)
notes = []
pan = PTR.convert_level(new['levels'][0], 100.0, 0, notes)      # метры → сантиметры (UNIT['m'] = 100)
kinds = {r['name']: r['kind'] for r in pan['rooms']}
check('(E8) после правила имён: Прихожая → hall, «Помещение N» → other, «Комната 1» → living (самая большая из кандидатов с окном)',
      names(new) == ['Комната 1', 'Прихожая', 'Помещение 1'] and kinds == {'Комната 1': 'living', 'Прихожая': 'hall', 'Помещение 1': 'other'})
check('(E8) запасное правило: Прихожая и Коридор — «никогда гостиная», даже будучи самыми большими', not PTR.living_candidate('Прихожая') and not PTR.living_candidate('Коридор 2')
      and PTR.living_candidate('Комната 3') and PTR.living_candidate('Помещение 2'))
print('ИТОГ:', 'всё ок' if ok else 'ЕСТЬ ОШИБКИ')
sys.exit(0 if ok else 1)
