#!/usr/bin/env python3
"""T-98/14 п.10 (владелец TG 3449; правило директора 26.11 20:0x: «считать ИМЕНА СЛОВАМИ на листе»):
  words=True  (на листе есть имена словами) → имена с листа не трогаем; английские — перевод по словарю (Room→Комната, Kitchen→Кухня, Hall→Прихожая, Corridor→Коридор, Bathroom→Санузел, WC→Туалет,
                Balcony→Балкон, Loggia→Лоджия, Storage/Wardrobe/Closet→Кладовая/Гардеробная, Bedroom→Спальня);
  words=False (слов нет: только номера/площади/размеры или пусто) → «Комната N» (N = номер комнаты с листа, если он есть в имени: «3», «5 (room)», «17 Room»; иначе следующий свободный);
                исключения — только по видимому в ответе: плита/столешница → Кухня; унитаз+ванна → Санузел; ванна → Ванная; унитаз → Туалет; помещение без потолка/балкон (geometry: ceiling:false, use) → Лоджия/Балкон;
  words=None  (неизвестно) → только перевод английских имён, остальное не трогаем.
Геометрию не трогает. Выключатель в конвейере: CLEAN_NAMES=1; по умолчанию ВЫКЛ. $0.   Слова на листе пока даёт глаз (`words_eye.json`); распознаватель текста листа — отдельная задача.
  python3 -I neutral_names.py --plan plan.json --words 0|1|none [--out plan-names.json]"""
import argparse
import copy
import json
import re
import sys

from shapely.geometry import Point, Polygon

KITCHEN = {'stove', 'kitchen-counter', 'hob', 'cooker'}
TOILET = {'toilet', 'wc'}
BATH = {'bathtub', 'shower', 'bath'}
OUTDOOR_RE = re.compile(r'балкон|лодж|balcon|loggia|terrace', re.I)
# порядок важен: длинные раньше коротких
DICT = [('kitchen-living', 'Кухня-гостиная'), ('kitchen-living room', 'Кухня-гостиная'), ('kitchen living room', 'Кухня-гостиная'), ('living room', 'Гостиная'), ('living', 'Гостиная'),
        ('kitchen', 'Кухня'), ('hallway', 'Прихожая'), ('hall', 'Прихожая'), ('entrance', 'Прихожая'), ('corridor', 'Коридор'),
        ('bathroom', 'Санузел'), ('bath', 'Ванная'), ('wc', 'Туалет'), ('toilet', 'Туалет'), ('balcony', 'Балкон'), ('loggia', 'Лоджия'),
        ('storage', 'Кладовая'), ('pantry', 'Кладовая'), ('wardrobe', 'Гардеробная'), ('closet', 'Гардеробная'), ('dressing', 'Гардеробная'),
        ('bedroom', 'Спальня'), ('room', 'Комната')]
LATIN = re.compile(r'[A-Za-z]')
CYR = re.compile(r'[А-Яа-яЁё]')


def is_english(name):
    s = str(name or '')
    return bool(LATIN.search(s)) and not CYR.search(s)


def sheet_number(name):
    """номер комнаты с листа из имени: «3», «5 (room)», «17 Room», «1 Комната» → '3', '5', '17', '1'; иначе None."""
    m = re.match(r'^\s*(\d+)\b', str(name or ''))
    return m.group(1) if m else None


def translate(name):
    """→ (русское_имя, число|None). 'Комната' без числа — нужен номер."""
    s = str(name or '').strip()
    num = None
    m = re.match(r'^(\d+)\s*\((.+)\)$', s) or re.match(r'^(\d+)\s+(\D.*)$', s)
    if m:
        num, s = m.group(1), m.group(2)
    s = s.split('/')[0].strip()
    s = re.sub(r'\([^)]*\)', '', s).strip()
    m = re.match(r'^(.*?)[\s-]*(\d+)$', s)
    if m and m.group(1):
        s, num = m.group(1).strip(), m.group(2)
    low = s.lower()
    for en, ru in DICT:
        if low == en or low.startswith(en + ' ') or low.startswith(en + '-'):
            return ru, num
    return 'Комната', num


def neutral(plan, words):
    rep = {'слова_на_листе': words, 'переименовано': [], 'оставлено_по_видимому': [], 'переведено': 0, 'нейтральных': 0}
    new = copy.deepcopy(plan)
    for lv in new['levels']:
        furn = lv.get('furniture', [])
        rooms = lv.get('rooms', [])
        used = {sheet_number(r.get('name')) for r in rooms} - {None}
        nxt = 0
        for r in rooms:
            old = r.get('name')
            nm = old
            outdoor = (r.get('ceiling') is False or r.get('use') in ('balcony', 'outdoor')
                       or bool(OUTDOOR_RE.search(str(old or ''))))      # поле чертёжника ИЛИ слово «балкон/лоджия» в имени (28.11: без слов на листе имя балкона не стирается)
            if words is False:
                why = None
                if outdoor:
                    nm, why = ('Балкон' if re.search(r'балкон|balcon', str(old or ''), re.I) else 'Лоджия'), 'помещение без потолка (геометрия)'
                else:
                    poly = Polygon(r['polygon'])
                    if not poly.is_valid:
                        poly = poly.buffer(0)
                    inside = {f.get('type') for f in furn if f.get('center') and poly.contains(Point(f['center']))}
                    if inside & KITCHEN:
                        nm, why = 'Кухня', 'видна плита/столешница'
                    elif inside & TOILET and inside & BATH:
                        nm, why = 'Санузел', 'видны унитаз и ванна'
                    elif inside & BATH:
                        nm, why = 'Ванная', 'видна ванна'
                    elif inside & TOILET:
                        nm, why = 'Туалет', 'виден унитаз'
                if why:
                    rep['оставлено_по_видимому'].append((r.get('id'), nm, why))
                else:
                    num = sheet_number(old)
                    if not num:
                        nxt += 1
                        while str(nxt) in used:
                            nxt += 1
                        num = str(nxt)
                        used.add(num)
                    nm = f'Комната {num}'
                    rep['нейтральных'] += 1
            elif is_english(old):                                   # слова есть или неизвестно: только перевод
                ru, num = translate(old)
                if ru == 'Комната':
                    if not num:
                        nxt += 1
                        while str(nxt) in used:
                            nxt += 1
                        num = str(nxt)
                        used.add(num)
                    nm = f'Комната {num}'
                else:
                    nm = ru + (f' {num}' if num and ru in ('Спальня',) else '')
                rep['переведено'] += 1
            if nm != old:
                rep['переименовано'].append((r.get('id'), old, nm))
            r['name'] = nm
    for lv in new['levels']:                                         # (а) с большой буквы при показе: «кухня» → «Кухня» (текст листа в ответе не меняем, только чистый план)
        for r in lv.get('rooms', []):
            nm = r.get('name')
            if isinstance(nm, str) and nm and nm[0].islower():
                r['name'] = nm[0].upper() + nm[1:]
                rep['переименовано'].append((r.get('id'), nm, r['name']))
        names = [r.get('name') for r in lv.get('rooms', [])]       # (б) одинаковые имена нумеруем: «Комната, Комната» → «Комната 1», «Комната 2»
        for nm in {n for n in names if names.count(n) > 1}:
            k = 0
            for r in lv['rooms']:
                if r.get('name') == nm:
                    k += 1
                    r['name'] = f'{nm} {k}'
                    rep['переименовано'].append((r.get('id'), nm, r['name']))
    rep['применено'] = bool(rep['переименовано'])
    rep['английских_имён_осталось'] = sum(1 for lv in new['levels'] for r in lv.get('rooms', []) if is_english(r.get('name')))
    return new, rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plan', required=True)
    ap.add_argument('--words', required=True, help='1 — слова на листе есть, 0 — нет, none — неизвестно')
    ap.add_argument('--out')
    a = ap.parse_args()
    words = {'1': True, '0': False}.get(a.words)
    plan = json.load(open(a.plan, encoding='utf-8'))
    new, rep = neutral(plan, words)
    if a.out:
        json.dump(new, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
