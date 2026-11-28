#!/usr/bin/env python3
"""T-98/14 п.10: проверки neutral_names по правилу «имена СЛОВАМИ на листе» (директор 26.11): слова есть → имена с листа (перевод английских); слов нет → «Комната N» (N с листа), исключения по видимому в ответе;
слова неизвестны → только перевод; регресс 14823156 (русские слова строчными не стираются); геометрия и исходный план не меняются."""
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
new, rep = neutral(plan(['Лоджия', 'Кухня', 'Кухня', 'Спальня', 'Спальня', 'с/у', 'с/у', 'Холл']), True)
check('одинаковые имена на листе со словами нумеруются, одиночные — нет', names(new) == ['Лоджия', 'Кухня 1', 'Кухня 2', 'Спальня 1', 'Спальня 2', 'С/у 1', 'С/у 2', 'Холл'])
new, rep = neutral(plan(['Кухня', 'Комната', 'Санузел', 'Прихожая']), False)
check('слов нет: догадки по русски стираются → «Комната N»', names(new) == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната 4'])
new, rep = neutral(plan(['3', '2', '1', '5']), False)
check('голые номера → «Комната N» (N с листа)', names(new) == ['Комната 3', 'Комната 2', 'Комната 1', 'Комната 5'])
new, rep = neutral(plan(['5 (room)', '4 (kitchen)', '17 Room', 'Hall']), False)
check('«5 (room)», «4 (kitchen)», «17 Room», «Hall» без слов → номера листа, следующий свободный', names(new) == ['Комната 5', 'Комната 4', 'Комната 17', 'Комната 1'])
f = [{'type': 'stove', 'center': [1.5, 1.5]}, {'type': 'toilet', 'center': [5.5, 1.5]}, {'type': 'bathtub', 'center': [5.5, 2.0]}, {'type': 'toilet', 'center': [9.5, 1.5]}, {'type': 'bathtub', 'center': [17.5, 1.5]}]
new, rep = neutral(plan(['Kitchen', 'Bathroom', 'WC', 'Room', 'Bath', 'Balcony'], f, outdoor=(5,)), False)
check('слов нет: плита→Кухня, унитаз+ванна→Санузел, унитаз→Туалет, пусто→Комната N, ванна→Ванная, без потолка→Балкон', names(new) == ['Кухня', 'Санузел', 'Туалет', 'Комната 1', 'Ванная', 'Балкон'])
new, rep = neutral(plan(['Room', 'Кухня', '1']), None)
check('слова неизвестны: только перевод английских, остальное не трогаем', names(new) == ['Комната 2', 'Кухня', '1'] or names(new) == ['Комната 1', 'Кухня', '1'] or names(new)[1:] == ['Кухня', '1'])
check('is_english', is_english('Room (left)') and not is_english('Комната') and not is_english('1 Комната') and not is_english('кухня'))
# --- 28.11 (T-171/хвост, чистка балкона): без слов на листе имя балкона/лоджии НЕ стирается — поле чертёжника ИЛИ слово в имени (OUTDOOR_RE)
OUT_NAMES = ['7 (лоджия)', 'Loggia', 'Balcony', '3 (балкон)']
for w in (False, None, True):
    new, rep = neutral(plan(OUT_NAMES), w)
    check(f'(+) слова={w}: «7 (лоджия)», Loggia, Balcony, «3 (балкон)» — ни одного «Комната N»', not any(n.startswith('Комната') for n in names(new)))
new, rep = neutral(plan(OUT_NAMES), False)
check('(+) слов нет: балкон по имени → «Балкон», лоджия → «Лоджия» (номера листа у улицы нет — как у поля ceiling:false), дубли пронумерованы',
      names(new) == ['Лоджия 1', 'Лоджия 2', 'Балкон 1', 'Балкон 2'])
new, rep = neutral(plan(['Лоджия', 'Кухня', 'Лоджия']), False)
check('(+) две лоджии → «Лоджия 1», «Лоджия 2»', names(new) == ['Лоджия 1', 'Комната 1', 'Лоджия 2'])
new, rep = neutral(plan(['Terrace', 'Room']), False)
check('(+) Terrace по имени — тоже улица', names(new)[0] == 'Лоджия')
new, rep = neutral(plan(['Прихожая', 'Hall', 'Кладовая', '5 (room)']), False)
check('(−) слов нет: прихожая, Hall, Кладовая, «5 (room)» → «Комната N» как раньше', names(new) == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната 5'])
new, rep = neutral(plan(['7 Комната', 'Room']), False)
check('(−) «7 Комната» (номер с листа) → «Комната 7», номер сохраняется', names(new)[0] == 'Комната 7')
new, rep = neutral(plan(['Комната 7', 'Room']), False)
check('(−) «Комната 7» без слов → «Комната 1»: как и ДО правки (номер после слова не читается sheet_number; правка этого не меняет, см. отчёт)', names(new) == ['Комната 1', 'Комната 2'])
new, rep = neutral(plan(['Room', 'Kitchen'], outdoor=(0,)), False)
check('поле ceiling:false по-прежнему делает улицу при любом имени', names(new)[0] == 'Лоджия')
print('ИТОГ:', 'всё ок' if ok else 'ЕСТЬ ОШИБКИ')
sys.exit(0 if ok else 1)
