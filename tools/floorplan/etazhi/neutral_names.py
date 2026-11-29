#!/usr/bin/env python3
"""T-98/14 п.10 (владелец TG 3449; правило директора 26.11 20:0x: «считать ИМЕНА СЛОВАМИ на листе»):
  words=True  (на листе есть имена словами) → имена с листа не трогаем; английские — перевод по словарю (Room→Комната, Kitchen→Кухня, Hall→Прихожая, Corridor→Коридор, Bathroom→Санузел, WC→Туалет,
                Balcony→Балкон, Loggia→Лоджия, Storage/Wardrobe/Closet→Кладовая/Гардеробная, Bedroom→Спальня);
  words=False (слов нет: только номера/площади/размеры или пусто) → «Комната N» (N = номер комнаты с листа, если он есть в имени: «3», «5 (room)», «17 Room»; иначе следующий свободный);
                исключения — только по видимому в ответе: плита/столешница → Кухня; унитаз+ванна → Санузел; ванна → Ванная; унитаз → Туалет; помещение без потолка/балкон (geometry: ceiling:false, use) → Лоджия/Балкон;
  words=None  (неизвестно) → только перевод английских имён, остальное не трогаем.
                правило по проёмам (T-try-E8, директор router 29.11, владелец TG 2176; на ВСЕ планы): «Комната N» — только помещению с ОКНОМ; без окна и касается входной двери квартиры → «Прихожая»;
                без окна, вытянутое (короткая сторона ≤ 1,5 м или длинная/короткая ≥ 2,5) и проходное (≥ CORRIDOR_MIN_DOORS = 2 двери) → «Коридор»; прочее без окна → «Помещение N»; гардероб/кладовую не выдумываем.
                Окно/вход — из проёмов ТОГО ЖЕ плана (как П3 сторожа: проём касается комнаты ≤ 0,30 м; входная дверь = дверь, касающаяся ровно одной комнаты). В плане нет ни одного окна
                (или нет стен/проёмов) → данных нет → прежнее «Комната N».
Геометрию не трогает. Выключатель в конвейере: CLEAN_NAMES=1; по умолчанию ВЫКЛ. $0.   Слова на листе пока даёт глаз (`words_eye.json`); распознаватель текста листа — отдельная задача.
  python3 -I neutral_names.py --plan plan.json --words 0|1|none [--out plan-names.json]"""
import argparse
import copy
import json
import re
import sys

import math

from shapely.geometry import Point, Polygon

KITCHEN = {'stove', 'kitchen-counter', 'hob', 'cooker'}
TOILET = {'toilet', 'wc'}
BATH = {'bathtub', 'shower', 'bath'}
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001, 'ft': 0.3048, 'in': 0.0254}     # единицы plan.v1 → метры (как UNITS у storozh)
TOUCH_M = 0.30          # проём «касается» комнаты: расстояние от центра проёма до комнаты ≤ 0,30 м — как у П3 сторожа (storozh.TOUCH_M)
NARROW_M = 1.5          # «Коридор»: короткая сторона помещения ≤ 1,5 м — число из брифа директора (T-try-E8, TG 2176), не подбор
ELONG = 2.5             # «Коридор»: длинная/короткая сторона ≥ 2,5 — оттуда же
CORRIDOR_MIN_DOORS = 2  # «Коридор» — ещё и ПРОХОД: у вытянутого помещения ≥ 2 двери (одна дверь — кладовая/гардероб/туалет, их не называем коридором). Добавка рабочего к брифу по кадрам мерки
#                         (10 смен глазом 29.11: кладовые, гардеробные и туалеты 1,4–3,8 м² с одной дверью выходили «Коридором»); 1 — буква брифа (только форма); отчёт E8 даёт числа обоих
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


TABLE_KINDS = ('balcony', 'loggia', 'terrace', 'bathroom', 'wc', 'kitchen')      # виды читателя, по которым голому номеру даём имя вида (не «Комната»: «Комната» = жилая)


def table_name(name, kind=None):
    """Имя строки ТАБЛИЦЫ КОМНАТ /try (T-try-E8 (В), директор router 29.11) — тот же источник имён, что у плана. Таблица строится ДО стен и проёмов
    (шаг `komnaty`, плана ещё нет), поэтому правило по окнам/дверям здесь неприменимо — берём то, что знаем по листу: голый номер листа
    («2», «4», «2а») → «Комната 2» (номер сохраняется — человек находит свою комнату на листе); НО если читатель дал вид — балкон/лоджия/терраса,
    санузел, туалет, кухня (`kind`, поле type) — имя по виду из словаря `DICT` («Балкон 2а», «Санузел 4»): балкон жилой «Комнатой» не называем
    (приёмка менеджера 29.11); остальные виды читателя (гостиная, спальня, прихожая…) — только догадка, имя не даём. Английское имя → перевод
    `translate` («Hall» → «Прихожая», «5 (room)» → «Комната 5»); русское слово («Кухня», «Спальня 2») — как есть. Пусто → пусто."""
    s = ' '.join(str(name or '').split())
    if not s:
        return s
    if re.fullmatch(r'\d+\s?[A-Za-zА-Яа-яЁё]?', s):
        num = s.replace(' ', '')
        k = str(kind or '').lower()
        if k in TABLE_KINDS:
            ru = 'Лоджия' if k == 'terrace' else translate(k)[0]          # «терраса» — как у plan (OUTDOOR_RE): Лоджия
            return f'{ru} {num}'
        return 'Комната ' + num
    if is_english(s):
        ru, num = translate(s)
        k = str(kind or '').lower()
        if ru == 'Комната' and k in TABLE_KINDS:                       # слова нет в словаре («c/y» — латиницей «с/у»), а вид читателя есть → имя по виду
            ru = 'Лоджия' if k == 'terrace' else translate(k)[0]
            return ru + (f' {num}' if num else '')
        return ru + (f' {num}' if num and ru in ('Комната', 'Спальня') else '')
    return s


def room_signs(plan, lv):
    """T-try-E8: признаки помещений уровня из ЕГО проёмов и стен → {индекс комнаты: {'window', 'entry', 'narrow'}} или None, когда данных о проёмах нет
    (нет комнат/стен/окон: ни одного окна в плане = окна не прочитаны, судить «без окна» нельзя → прежнее поведение).
    window — окно касается комнаты (≤ TOUCH_M); entry — входная дверь = дверь, касающаяся РОВНО одной комнаты (определение П3 сторожа, вид стены не важен);
    narrow — вытянутое: короткая сторона ≤ NARROW_M или длинная/короткая ≥ ELONG (по минимальному повёрнутому прямоугольнику, м)."""
    try:
        k = UNIT_M.get(plan.get('units') or 'm', 1.0)
        rooms = lv.get('rooms') or []
        walls = {w.get('id'): w for w in (lv.get('walls') or [])}
        geoms = []
        for r in rooms:
            pg = Polygon([(x * k, y * k) for x, y in r['polygon']])
            geoms.append(pg if pg.is_valid else pg.buffer(0))
        pts = []                                              # (тип, центр проёма, м)
        for o in lv.get('openings') or []:
            w = walls.get(o.get('wall'))
            if not w or o.get('type') not in ('door', 'window'):
                continue
            (ax, ay), (bx, by) = [(c[0] * k, c[1] * k) for c in (w['from'], w['to'])]
            ln = math.hypot(bx - ax, by - ay)
            if ln < 0.01:
                continue
            t = (float(o['offset']) + float(o['width']) / 2) * k
            pts.append((o['type'], Point(ax + (bx - ax) / ln * t, ay + (by - ay) / ln * t)))
        if not rooms or not any(t == 'window' for t, _p in pts):
            return None
        out = {i: {'window': False, 'entry': False, 'narrow': False, 'doors': 0} for i in range(len(rooms))}
        for typ, pt in pts:
            touch = [i for i, g in enumerate(geoms) if g.distance(pt) <= TOUCH_M]
            if typ == 'window':
                for i in touch:
                    out[i]['window'] = True
            else:
                for i in touch:
                    out[i]['doors'] += 1
                if len(touch) == 1:
                    out[touch[0]]['entry'] = True
        for i, g in enumerate(geoms):
            xs, ys = g.minimum_rotated_rectangle.exterior.coords.xy
            sd = sorted(math.hypot(xs[j + 1] - xs[j], ys[j + 1] - ys[j]) for j in range(2))
            out[i]['narrow'] = bool(sd[0] <= NARROW_M or (sd[0] > 0 and sd[1] / sd[0] >= ELONG))
        return out
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None


def neutral(plan, words):
    rep = {'слова_на_листе': words, 'переименовано': [], 'оставлено_по_видимому': [], 'по_проёмам': [], 'переведено': 0, 'нейтральных': 0}
    new = copy.deepcopy(plan)
    for lv in new['levels']:
        furn = lv.get('furniture', [])
        rooms = lv.get('rooms', [])
        used = {sheet_number(r.get('name')) for r in rooms} - {None}
        nxt = 0
        signs = room_signs(plan, lv) if words is False else None
        cnt, taken = {'Комната': 0, 'Помещение': 0}, {'Комната': set(used), 'Помещение': set(used)}      # слов нет: счёт «Комната N» / «Помещение N» (номера листа заняты в обоих)
        for ri, r in enumerate(rooms):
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
                sg = (signs or {}).get(ri)
                if why:
                    rep['оставлено_по_видимому'].append((r.get('id'), nm, why))
                elif sg and not sg['window'] and sg['entry']:
                    nm = 'Прихожая'                                       # без окна, касается входной двери квартиры
                    rep['по_проёмам'].append((r.get('id'), nm, 'без окна, у входной двери'))
                elif sg and not sg['window'] and sg['narrow'] and sg['doors'] >= CORRIDOR_MIN_DOORS:
                    nm = 'Коридор'                                        # без окна, вытянутое, проходное (≥ 2 двери)
                    rep['по_проёмам'].append((r.get('id'), nm, 'без окна, вытянутое, проход'))
                else:
                    word = 'Помещение' if (sg and not sg['window']) else 'Комната'     # у каждого слова свой счёт: «Комната 1», «Помещение 1»
                    num = sheet_number(old)
                    if not num:
                        cnt[word] += 1
                        while str(cnt[word]) in taken[word]:
                            cnt[word] += 1
                        num = str(cnt[word])
                    taken[word].add(num)
                    nm = f'{word} {num}'           # «Помещение» — без окна, не вход и не вытянутое: жилой не назовём; «Комната» — с окном или данных о проёмах нет
                    if word == 'Помещение':
                        rep['по_проёмам'].append((r.get('id'), nm, 'без окна'))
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
