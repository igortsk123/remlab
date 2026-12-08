#!/usr/bin/env python3
"""T-98/14 п.10 (владелец TG 3449; правило директора 26.11 20:0x: «считать ИМЕНА СЛОВАМИ на листе»):
  words=True  (на листе есть имена словами) → имена с листа не трогаем; английские — перевод по словарю (Room→Комната, Kitchen→Кухня, Hall→Прихожая, Corridor→Коридор, Bathroom→Санузел, WC→Туалет,
                Balcony→Балкон, Loggia→Лоджия, Storage/Wardrobe/Closet→Кладовая/Гардеробная, Bedroom→Спальня);
  words=False (слов нет: только номера/площади/размеры или пусто) → «Комната N» (N — следующий свободный). Номер листа в имени Opus («3», «5 (room)», «17 Room») —
                номер подписи, не имя: в имя НЕ ставится («Комната», одинаковые — «Комната 1», «Комната 2»); номер вернёт сверка номеров (`try_etazhi.imena_po_nomeram`),
                только если сверила его с этой комнатой — иначе на чужой квартире листа в итог шли чужие номера (bWQn3SF1, директор router 30.11, T-20261130-golaya-cifra);
                «Комната» меньше ZHILAYA_MIN_M2 — «Помещение» (жилой не бывает);
                исключения — только по видимому в ответе: плита/столешница → Кухня; унитаз+ванна → Санузел; ванна → Ванная; унитаз → Туалет; помещение без потолка/балкон (geometry: ceiling:false, use) → Лоджия/Балкон;
  words=None  (неизвестно) → только перевод английских имён, остальное не трогаем.
                правило по проёмам (T-try-E8, директор router 29.11, владелец TG 2176; на ВСЕ планы): «Комната N» — только помещению с ОКНОМ; без окна и касается входной двери квартиры → «Прихожая»;
                без окна, вытянутое (короткая сторона ≤ 1,5 м или длинная/короткая ≥ 2,5) и проходное (≥ CORRIDOR_MIN_DOORS = 2 двери) → «Коридор»; прочее без окна → «Помещение N»; гардероб/кладовую не выдумываем.
                Окно/вход — из проёмов ТОГО ЖЕ плана (как П3 сторожа: проём касается комнаты ≤ 0,30 м; входная дверь = дверь, касающаяся ровно одной комнаты). В плане нет ни одного окна
                (или нет стен/проёмов) → данных нет → прежнее «Комната N».
  Догадки «~» (T-v98-kod-d; владелец TG 2288 + TG 2310 «2. да»; Fable otvet-98 § 5 п.4, otvet-98b § 5 п.3): задание Opus v4 ставит безымянной комнате «~Тип»
                («~Bathroom», «~WC», «~Kitchen», «~Hall», «~Corridor», «~Balcony», «~Living room», «~Bedroom», «~Room»). При ЛЮБОМ флаге слов «~» снимается, тип принимается
                только с доказательством из плана (`guess_name`): сантехника/плита/кровать в `furniture` этой комнаты; поле ceiling:false/use → Балкон (Лоджия — если догадка
                «лоджия»); «~Balcony» узкое и вне оболочки остальных комнат → Балкон; входная дверь (без окна; при неизвестных окнах — только «~Hall») → Прихожая; узкое с
                дверями в ≥ CORRIDOR_MIN_ROOMS разных комнат (без окна; при неизвестных — только «~Corridor») → Коридор, «~Corridor» ещё и по правилу E8; кровать → Спальня и «~Living room» (самая большая без
                сантехники) → Гостиная — только при ≥ LIVING_MIN жилых, в однушке — «Комната». Нет доказательства → «Комната N» («Помещение N», если окна известны и окна нет;
                «~Balcony/~Loggia» без доказательства — всегда «Помещение N»: нежилое, мебель не ставится — директор router 29.11, цикл 2).
  Подписи РФ (`rf_label`, при любом флаге слов): «С/У», «с/у», «S/U», «C/У» → Санузел (bathroom, не wc); «1ж», «2ж» → «Комната 1/2» (жилая, номер с листа);
                римские I…XI → номер подсобного: «Помещение III» (по сантехнике — её имя).
ИМЯ ИЗ СПИСКА v3 (T-20261208-04, владелец TG 4466): комната, которую Opus назвал ровно словом списка заданий v3 (`rules/tipy_pomeshchenij.json`, «Помещение N» —
                с любым числом), остаётся с этим именем — без перевода, «Комната N» и номеров одинаковым («Одинаковые типы без номеров», PROMPT.md § 6). Имя вне списка —
                всё как выше. Выключатель `rules/imena.json → imena_v3_kak_u_opus`; тот же признак у правил плана и имён по номерам (`imena_opus`).
Геометрию не трогает. Выключатель в конвейере: CLEAN_NAMES=1; по умолчанию ВЫКЛ. $0.   Слова на листе пока даёт глаз (`words_eye.json`); распознаватель текста листа — отдельная задача.
  python3 -I neutral_names.py --plan plan.json --words 0|1|none [--out plan-names.json]"""
import argparse
import copy
import json
import os
import re
import sys

import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

KITCHEN = {'stove', 'kitchen-counter', 'hob', 'cooker'}
TOILET = {'toilet', 'wc'}
BATH = {'bathtub', 'shower', 'bath'}
BED = {'bed-double', 'bed-single', 'bed'}           # кровать — доказательство «Спальни» (типы мебели задания Opus v4)
WET = KITCHEN | TOILET | BATH                       # «сантехника и плита»: комната с ними не жилая
GUESS = '~'                                         # Opus v4: «~» перед именем = тип угадан, не напечатан (T-v98-kod-d)
CORRIDOR_MIN_ROOMS = 3  # «Коридор» по догадке: узкое и с дверями в ≥ 3 РАЗНЫЕ комнаты (владелец TG 2288 «3+ комнат → внутренний коридор с дверями в комнаты»; бриф T-v98-kod-d)
LIVING_MIN = 2          # «Гостиная» (догадка «~Living room») и «Спальня» (кровать) — только при ≥ 2 жилых комнатах; в однушке — «Комната» (владелец TG 2310 «2. да», otvet-98b § 5 п.3)
BALCONY_MAX_W = 2.0     # «~Balcony» без поля ceiling:false: короткая сторона ≤ 2,0 м (или длинная/короткая ≥ ELONG) …
BALCONY_OUT = 0.25      # … и ≥ 25 % площади ВНЕ выпуклой оболочки остальных комнат («узкое за наружной стеной», TG 2288 п.7). Мера 29.11 на 49 настоящих балконах/лоджиях
#                         ответов Opus (/try + сотня P4): 44/49 проходят (1,5 м и 50 % — 30/49: угловой балкон выступает за оболочку на 25–50 %, лоджии бывают 1,6–2,0 м);
#                         порог действует ТОЛЬКО на догадку модели «~Balcony», обычную комнату балконом не сделает
SANUZEL_RE = re.compile(r'^[СсCcSs]\s*/\s*[УуYyUu]\.?$')                  # «С/У», «с/у», «S/U», «C/У» (латиница вперемешку — живые листы krasnodar/omsk) → Санузел
ZHILAYA_RE = re.compile(r'^(\d+)\s*[жЖ]\.?$')                              # «1ж», «2 ж» → жилая комната № 1, № 2
ROMAN = ('I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI')  # подсобные помещения I…XI (номер, не имя)
ROMAN_LOOK = str.maketrans('ІіХх', 'IiXx')                                  # кириллические двойники в подписи читателя
LIVING_RE = re.compile(r'комнат|(?<!не)жил|спальн|гостин|детск|кабинет|bedroom|living|^room\b', re.I)    # напечатанное имя жилой (кухня-гостиная — нет, см. is_living)
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001, 'ft': 0.3048, 'in': 0.0254}     # единицы plan.v1 → метры (как UNITS у storozh)
TOUCH_M = 0.30          # проём «касается» комнаты: расстояние от центра проёма до комнаты ≤ 0,30 м — как у П3 сторожа (storozh.TOUCH_M)
NARROW_M = 1.5          # «Коридор»: короткая сторона помещения ≤ 1,5 м — число из брифа директора (T-try-E8, TG 2176), не подбор
ELONG = 2.5             # «Коридор»: длинная/короткая сторона ≥ 2,5 — оттуда же
ZHILAYA_MIN_M2 = 4.0    # «Комната» (жилая) — не меньше 4 м², иначе «Помещение»: жилая по СП 54.13330 ≥ 8 м², половина — запас на неточный контур Opus (T-20261130-golaya-cifra)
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


# где лежат список v3 и выключатель: в снимке модуль в корне (папка tools/floorplan — рядом), в репо — в tools/floorplan/etazhi
V3_SPISOK = ('tools/floorplan/rules/tipy_pomeshchenij.json', '../rules/tipy_pomeshchenij.json')
V3_PRAVILA = ('tools/floorplan/etazhi/rules/imena.json', 'rules/imena.json')
V3_NOMER = 'Помещение N'                  # строка списка с числом: «Помещение 1», «Помещение 2»…


def _json_ryadom(puti):
    """Первый читаемый json из путей от папки модуля; нет — {}."""
    for p in puti:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), p), encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return {}


def iz_spiska_v3(name):
    """Имя ровно из списка v3 (после обрезки пробелов)."""
    s = str(name or '').strip()
    tipy = {t.get('tip') for t in _json_ryadom(V3_SPISOK).get('tipy') or []}
    if V3_NOMER in tipy:
        if re.fullmatch(r'Помещение [1-9]\d*', s):
            return True
        tipy.discard(V3_NOMER)
    return s in tipy


def imena_opus(plan):
    """{id комнаты: имя} для комнат ОТВЕТА агента, названных словом списка v3 — эти имена сайт не меняет. Выключатель выключен, нет файла — {}."""
    if not (_json_ryadom(V3_PRAVILA).get('imena_v3_kak_u_opus') or {}).get('enabled'):
        return {}
    return {r['id']: str(r['name']).strip() for lv in (plan or {}).get('levels') or [] for r in lv.get('rooms') or [] if r.get('id') and iz_spiska_v3(r.get('name'))}


def vernut_imena(plan, imena):
    """Комнатам `imena` ({id: имя Opus}) — их имя. → (копия плана, [(id, было, стало)]); нечего менять — (тот же объект, [])."""
    new = copy.deepcopy(plan)
    got = []
    for lv in new.get('levels') or []:
        for r in lv.get('rooms') or []:
            nm = (imena or {}).get(r.get('id'))
            if nm is not None and r.get('name') != nm:
                got.append((r.get('id'), r.get('name'), nm))
                r['name'] = nm
    return (new, got) if got else (plan, [])


def is_english(name):
    s = str(name or '')
    return bool(LATIN.search(s)) and not CYR.search(s)


def sheet_number(name):
    """номер комнаты с листа из имени: «3», «5 (room)», «17 Room», «1 Комната», «1ж» → '3', '5', '17', '1', '1'; иначе None."""
    m = re.match(r'^\s*(\d+)(?=\s*[жЖ]?\b)', str(name or ''))
    return m.group(1) if m else None


def is_guess(name):
    """Opus v4: имя «~Тип» — догадка модели, на листе не напечатано."""
    return str(name or '').lstrip().startswith(GUESS)


def guess_type(name):
    """«~Kitchen» → 'Кухня', «~Living room» → 'Гостиная', «~Кухня» → 'Кухня' (тип догадки по-русски, словарь `DICT`)."""
    s = str(name or '').strip().lstrip(GUESS).strip()
    if not s or is_english(s):
        return translate(s)[0] if s else 'Комната'
    return s[:1].upper() + s[1:]


def rf_label(name):
    """Словарь подписей РФ-планов (T-v98-kod-d, TG 2288): → (слово, номер|None) или None.
    «С/У», «с/у», «S/U», «C/У», «4 (с/у)», «с/у 4» → ('Санузел', None|'4'); «1ж», «2 ж» → ('Комната', '1'|'2'); римские I…XI → ('Помещение', 'III')."""
    s = ' '.join(str(name or '').split())
    if not s:
        return None
    m = ZHILAYA_RE.match(s)
    if m:
        return 'Комната', m.group(1)
    r = s.translate(ROMAN_LOOK).upper()
    if r in ROMAN:
        return 'Помещение', r
    num = None
    m = re.match(r'^(\d+)\s*\((.+)\)$', s) or re.match(r'^(\d+)\s+(\D.*)$', s) or re.match(r'^(.*?\S)\s+(\d+)$', s)
    if m:
        num, s = (m.group(1), m.group(2)) if m.group(1).isdigit() else (m.group(2), m.group(1))
    return ('Санузел', num) if SANUZEL_RE.match(s.strip()) else None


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


TABLE_KINDS = ('bathroom', 'wc', 'kitchen')      # виды читателя, по которым голому номеру даём имя вида (не «Комната»: «Комната» = жилая): сантехника и плита видны на листе
OUTDOOR_KINDS = ('balcony', 'loggia', 'terrace')  # улица по ВИДУ читателя — догадка (T-20261202-10 ч.3, владелец 9000010/9000012: «нельзя называть балконом помещение, если оно не огорожено стеной»):
#                         имя «Балкон/Лоджия» — только слово на листе, две площади или доказательство в build (`ograzhdena`); без них — «Помещение N» (номер листа сохраняется)

OGR_DOLYA = 0.8         # «огорожена»: доля общей границы с остальными комнатами, закрытая полосой стен (толщина/2 + 5 см), ≥ 80 % (совет 02.12, мерка: 31 из 32 настоящих — 1,0; 5c2F44 — 0,29)
OGR_BLIZKO_M = 0.15     # общая граница = часть контура комнаты в ≤ 0,15 м от контура другой комнаты
OGR_MIN_M = 0.05        # общая граница короче — судить не по чему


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
    rf = rf_label(s)                                                   # подписи РФ (T-v98-kod-d): С/У → Санузел, 1ж → Комната 1, римские → подсобное
    if rf:
        word, num = rf
        k = str(kind or '').lower()
        if word == 'Помещение' and k in TABLE_KINDS:                   # «III» + вид читателя «санузел» → «Санузел III»
            word = translate(k)[0]
        return word + (f' {num}' if num else '')
    if re.fullmatch(r'\d+\s?[A-Za-zА-Яа-яЁё]?', s):
        num = s.replace(' ', '')
        k = str(kind or '').lower()
        if k in TABLE_KINDS:
            return f'{translate(k)[0]} {num}'
        if k in OUTDOOR_KINDS:                                         # «2а» + вид «балкон» без слова — догадка: «Помещение 2а», не «Балкон» и не жилая «Комната»
            return 'Помещение ' + num
        return 'Комната ' + num
    if is_english(s):
        ru, num = translate(s)
        k = str(kind or '').lower()
        if ru == 'Комната' and k in TABLE_KINDS:                       # слова нет в словаре («c/y» — латиницей «с/у»), а вид читателя есть → имя по виду
            return translate(k)[0] + (f' {num}' if num else '')
        if ru == 'Комната' and k in OUTDOOR_KINDS:                     # улица по виду без слова — «Помещение» (ч.3)
            return 'Помещение' + (f' {num}' if num else '')
        return ru + (f' {num}' if num and ru in ('Комната', 'Спальня') else '')
    return s


def imya_po_vidu(kind):
    """Имя комнаты БЕЗ подписи на листе по виду читателя (совет 123 § 2 п.2 и 6; `bez_podpisi_po_pravilam`): те же `TABLE_KINDS`, что у голого номера (`table_name`):
    bathroom → «Санузел», wc → «Туалет», kitchen → «Кухня»; прочие виды (гостиная, спальня, балкон/лоджия/терраса…) — '' (только догадка, имя не даём: балкон — только слово на листе,
    две площади или доказательство в build — `ograzhdena`, T-20261202-10 ч.3)."""
    k = str(kind or '').lower()
    if k not in TABLE_KINDS:
        return ''
    return translate(k)[0]


HALL_NAMES = ('Прихожая', 'Коридор', 'Холл')     # имена проходных помещений: у комнаты БЕЗ подписи на листе это догадка читателя/Opus по виду, пока план не подтвердил


def _svobodnoe_pomeshchenie(rooms):
    """«Помещение N» с первым свободным N на уровне (номера листа и уже выданные заняты)."""
    zanyato = set()
    for x in rooms:
        m = re.fullmatch(r'Помещение\s+(\d+)', str(x.get('name') or '').strip())
        if m:
            zanyato.add(int(m.group(1)))
    n = 1
    while n in zanyato:
        n += 1
    return f'Помещение {n}'


def _dokazano(name, fi, known):
    """Подтвердил ли план имя проходного помещения без подписи на листе (то же доказательство, что у `guess_name`; ответ советника T-20261202-10 ч.2):
    «Прихожая» — у входной двери квартиры и без окна (окно не опровергает, если окон в плане не прочитано вовсе — `known` False);
    «Коридор» — узкое, двери в ≥ CORRIDOR_MIN_ROOMS комнат, без окна. «Холл» ничем не подтверждается (входа нет у холла второго уровня — это не прихожая)."""
    if not fi:
        return False
    if name == 'Прихожая':
        return bool(fi['entry'] and not (known and fi['window']))
    if name == 'Коридор':
        return bool(fi['narrow'] and len(fi['nbrs']) >= CORRIDOR_MIN_ROOMS and not (known and fi['window']))
    return False


# слово сантехники в именах комнат и подписях листа («Санузел», «Сан. узел», «С/У», «С.у.», «СУ», «Уборная», «Ванная», «WC»…): есть — санузел назван, `sanuzel_malenkoe` молчит
SANTEHNIKA_SLOVO = re.compile(r'туал|ванн|сан\.?\s*уз|(?<![а-яёa-z])[сcs]\s*[/.]\s*[уyu](?![а-яёa-z])|^\s*су\s*$|уборн|\bwc\b|bath|toilet|душ|shower', re.I)
SLOVO_VANNA = re.compile(r'ванн|bath', re.I)                                                          # виды слов на листе: «Ванна»/«Ванная» — к имени «Ванная»
SLOVO_TUALET = re.compile(r'туал|\bwc\b|toilet', re.I)                                                  # «Туалет» — к имени «Туалет»
SLOVO_INOE = re.compile(r'санузел|с\s*/\s*у|душ|shower', re.I)                                           # «Санузел»/«С/У»/«Душ» — ни к одному имени пары не относятся: правило молчит
TUALET_VANNAYA = re.compile(r'^\s*(туалет|ванная)(\s+\d+)?\s*$', re.I)                              # имя Opus «Туалет 1», «Туалет 2», «Ванная»: пара без слова на листе — по площади


def dva_tualeta(plan, podpisi):
    """Два помещения вида «туалет/ванная» в квартире без слов на листе → БОЛЬШЕЕ «Ванная», меньшее «Туалет» (T-20261202-10 ч.4; владелец 9000013: «если помещения 2 выглядят как
    2 туалета, надо то, которое больше, писать ванная, а меньше — туалет»; общее правило имён). Группа — комнаты уровня с именем «Туалет [N]» / «Ванная [N]» (слово дал Opus по виду);
    ≥ 2 в группе → по площади: самая большая «Ванная», остальные «Туалет» (≥ 2 остальных — «Туалет 1», «Туалет 2»…, по убыванию площади). НЕ трогаем: подписи листа `podpisi` (None — не знаем;
    на листе «Санузел»/«С/У»/«Душ» — подпись главнее; на листе «Ванна»/«Туалет», и комната пары это слово носит — главнее; слово есть, но ни одна комната его не носит (ч.5, job LIUSx2: живой
    читатель дал «Ванна» с pt, комнатам имя «Туалет 1/2», привязки к комнате нет) — подпись не привязана, правило работает как без слов; по pt не привязываю: точка в пикселях листа, преобразования
    в метры в `primenit` нет, а по площади выходит то же имя), группа, где в мебели плана видна ванна/душ (имя по ней — `po_pravilam_bez_podpisi`; унитазы в обоих
    помещениях — как раз «два туалета»: лист 0tK4D),
    равные по площади (разница < 5 % — оснований нет). → (копия плана, [(id, было, стало, почему)]); нечего менять — (тот же объект, [])."""
    if podpisi is None or SLOVO_INOE.search(str(podpisi)):
        return plan, []
    sheet = {k for k, rx in (('bath', SLOVO_VANNA), ('wc', SLOVO_TUALET)) if rx.search(str(podpisi))}   # какие слова сантехники напечатаны на листе
    new = copy.deepcopy(plan)
    got = []
    for lv in new.get('levels') or []:
        rooms = lv.get('rooms') or []
        grp = [(ri, r) for ri, r in enumerate(rooms) if TUALET_VANNAYA.match(str(r.get('name') or '')) and not _outdoor_field(r)]
        if len(grp) < 2:
            continue
        nosyat = {'bath' if str(r.get('name')).strip().lower().startswith('ванн') else 'wc' for _ri, r in grp}   # какие слова пары уже носят комнаты
        if sheet and not (sheet - nosyat):                                    # слово листа носит комната пары — подпись привязана, главнее; не носит ни одна («Ванна» на листе, комнаты «Туалет 1/2») — не привязана, как без слов
            continue
        fix = _fixtures(lv)
        if any(fix.get(ri, set()) & BATH for ri, _r in grp):                  # ванна/душ видны — имя по ним (`po_pravilam_bez_podpisi`); унитазы в обеих — как раз «2 туалета» владельца
            continue
        try:
            area = {ri: abs(Polygon(r['polygon']).area) for ri, r in grp}
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        grp.sort(key=lambda t: -area[t[0]])
        if area[grp[0][0]] <= 0 or (area[grp[0][0]] - area[grp[1][0]]) / area[grp[0][0]] < 0.05:
            continue
        rest = grp[1:]
        for j, (ri, r) in enumerate(grp):
            nm = 'Ванная' if j == 0 else ('Туалет' if len(rest) == 1 else f'Туалет {j}')
            if nm == r.get('name'):
                continue
            got.append((r.get('id'), r.get('name'), nm, f'{len(grp)} помещения вида «туалет/ванная» без привязанного слова на листе: площадь {area[ri]:.2f} — {"самая большая" if j == 0 else "меньше"}'))
            r['name'] = nm
    return (new, got) if got else (plan, [])


def po_pravilam_bez_podpisi(plan, ids, snyat_dogadku=False):
    """Имена комнатам плана БЕЗ подписи на листе (`ids` — их id; ответ советника 123 § 2 п.3–5, при ЛЮБОМ флаге слов; подписанное на листе не трогаем никогда):
    `snyat_dogadku` (T-20261202-10 ч.2): комната с именем из `HALL_NAMES` (Прихожая/Коридор/Холл — слово дал Opus по виду, на листе подписи нет), которой ни одно правило
    имени не подтвердило, получает «Помещение N» — нельзя называть прихожей то, чего не доказал план; подтверждённое (`_dokazano`) остаётся как есть.
    в комнате плита/столешница → «Кухня», унитаз и ванна → «Санузел», ванна → «Ванная», унитаз → «Туалет» (мебель плана, как у листа без слов);
    иначе при известных окнах (в плане есть хоть одно окно): без окна и касается входной двери квартиры → «Прихожая»; без окна, вытянутое, ≥ CORRIDOR_MIN_DOORS дверей → «Коридор».
    Не угадываем: санузел по размеру, спальню/гостиную без кровати, гардероб/кладовую по форме — имя остаётся как было. Уличные (`ceiling:false`/`use`) пропускаем (их ведёт
    `use: balcony`); имя, уже занятое другой комнатой уровня, не повторяем. → (копия плана, [(id, было, стало, почему)]); нечего менять — (тот же объект, [])."""
    ids = set(ids or ())
    new = copy.deepcopy(plan)
    got = []
    for lv in new.get('levels') or []:
        rooms = lv.get('rooms') or []
        mine = [ri for ri, r in enumerate(rooms) if r.get('id') in ids and not _outdoor_field(r)]
        if not mine:
            continue
        facts = room_facts(new, lv)
        signs = facts['rooms'] if facts and facts['windows'] else None
        fix = _fixtures(lv)
        for ri in mine:
            r, ins = rooms[ri], fix.get(ri, set())
            if ins & KITCHEN:
                nm, why = 'Кухня', 'видна плита/столешница'
            elif ins & TOILET and ins & BATH:
                nm, why = 'Санузел', 'видны унитаз и ванна'
            elif ins & BATH:
                nm, why = 'Ванная', 'видна ванна'
            elif ins & TOILET:
                nm, why = 'Туалет', 'виден унитаз'
            else:
                sg = (signs or {}).get(ri)
                if sg and not sg['window'] and sg['entry']:
                    nm, why = 'Прихожая', 'без окна, у входной двери'
                elif sg and not sg['window'] and sg['narrow'] and sg['doors'] >= CORRIDOR_MIN_DOORS:
                    nm, why = 'Коридор', 'без окна, вытянутое, проход'
                elif snyat_dogadku and r.get('name') in HALL_NAMES and not _dokazano(r.get('name'), (facts or {}).get('rooms', {}).get(ri), bool(facts and facts['windows'])):
                    nm, why = _svobodnoe_pomeshchenie(rooms), f'имя «{r.get("name")}» без доказательства на плане (нет входа без окна)'
                else:
                    continue
            if nm == r.get('name') or any(x.get('name') == nm for j, x in enumerate(rooms) if j != ri):
                continue
            got.append((r.get('id'), r.get('name'), nm, why))
            r['name'] = nm
    return (new, got) if got else (plan, [])


SANTEHNIKA_ZNACHKI = TOILET | BATH | {'basin'}       # значки сантехники в мебели плана; 'sink' не берём — мойка кухни
BEZ_PODPISI_RE = re.compile(r'^\s*(?:(?:комната|помещение)(?:\s+\d+)?|\d+\s?[A-Za-zА-Яа-яЁё]?)?\s*$', re.I)   # без слова вида: пусто, «2», «2а», «Комната 1», «Помещение»
SU_MIN_M2 = 0.9          # меньше — шахта, вентканал, ниша (мерка 07.12 на 200 планах: такие 0,3–0,8 м²); туалет 0,8 × 1,2 м ≈ 1 м²
SU_MIN_STORONA_M = 0.7   # уже — шахта или встроенный шкаф
SU_MAX_M2 = 8.0          # больше — это уже не санузел (жилая комната по СП 54.13330 — от 8 м²)


def sanuzel_malenkoe(plan, podpisi=None, krome=()):
    """Санузел не подписан и не нарисован → самое маленькое помещение квартиры «Санузел», не «Туалет» (T-20261207-16; владелец 07.12 TG 4025/4030:
    «если на плане не обозначен никак туалет то самое маленькое помещение на плане - туалет» · «пиши санузел»).
    Молчит: слово сантехники есть у любой комнаты или в подписях листа `podpisi`; значок сантехники есть в мебели любого уровня.
    Выбор — самое маленькое среди помещений без слова вида (`BEZ_PODPISI_RE`), кроме: улицы (`ceiling:false`/`use`, id из `krome`), с мебелью внутри
    (шкаф, плита, кровать — другое назначение), с окном, меньше SU_MIN_M2 или уже SU_MIN_STORONA_M (шахта, шкаф), больше SU_MAX_M2.
    Сперва — помещения, куда входят не только из комнат с окном (иначе это гардероб при спальне: вход в туалет из жилой комнаты и кухни не делают —
    СП 54.13330); других нет — берём и такое. «Маленькое» — по площади с листа (`room.area`), когда она есть у всех кандидатов очереди, иначе по контуру
    (контур идёт по осям стен: у spb-13668459 помещения 1,9 и 2,5 м² по контуру равны).
    → (копия плана, [(id, было, стало, почему)]); нечего менять — (тот же объект, [])."""
    levels = plan.get('levels') or []
    if podpisi and SANTEHNIKA_SLOVO.search(str(podpisi)):
        return plan, []
    for lv in levels:
        if any(SANTEHNIKA_SLOVO.search(str(r.get('name') or '')) for r in lv.get('rooms') or []):
            return plan, []
        if any(f.get('type') in SANTEHNIKA_ZNACHKI for f in lv.get('furniture') or []):
            return plan, []
    kand = []
    for li, lv in enumerate(levels):
        facts = room_facts(plan, lv)
        if not facts:
            continue
        fix = _fixtures(lv)
        for ri, r in enumerate(lv.get('rooms') or []):
            if not BEZ_PODPISI_RE.match(str(r.get('name') or '')) or _outdoor_field(r) or r.get('id') in krome or fix.get(ri):
                continue
            fi = facts['rooms'][ri]
            if fi['window']:
                continue
            g = facts['geoms'][ri]
            if not SU_MIN_M2 <= g.area <= SU_MAX_M2:
                continue
            xs, ys = g.minimum_rotated_rectangle.exterior.coords.xy
            if min(math.hypot(xs[j + 1] - xs[j], ys[j + 1] - ys[j]) for j in range(2)) < SU_MIN_STORONA_M:
                continue
            iz_zhiloj = bool(fi['nbrs']) and not fi['entry'] and all(facts['rooms'][j]['window'] for j in fi['nbrs'])
            s_lista = r.get('area')
            s_lista = float(s_lista) if isinstance(s_lista, (int, float)) and s_lista > 0 else None
            kand.append((iz_zhiloj, g.area, li, ri, s_lista))
    if not kand:
        return plan, []
    ochered = min(k[0] for k in kand)
    kand = [k for k in kand if k[0] == ochered]
    po_listu = all(k[4] is not None for k in kand)
    _iz_zhiloj, area, li, ri, s_lista = min(kand, key=lambda k: (k[4] if po_listu else k[1], k[1], k[2], k[3]))
    new = copy.deepcopy(plan)
    r = new['levels'][li]['rooms'][ri]
    got = [(r.get('id'), r.get('name'), 'Санузел', f'санузел не подписан и не нарисован: самое маленькое помещение, '
            + (f'{s_lista:.2f} м² по листу' if po_listu else f'{area:.2f} м² по контуру'))]
    r['name'] = 'Санузел'
    return new, got


def _ploshchad_m2(plan, r):
    """Площадь контура комнаты, м² (единицы плана — UNIT_M); контур не прочитать — бесконечность (правило «малой» не срабатывает)."""
    try:
        k = UNIT_M.get(str(plan.get('units') or 'm'), 1.0)
        pg = Polygon([(x * k, y * k) for x, y in r['polygon']])
        return float(pg.area if pg.is_valid else pg.buffer(0).area)
    except Exception:  # noqa: BLE001
        return float('inf')


_OKNO = None


def _okno():
    """Модуль «окно через лоджию» — по пути файла (модуль грузится и как скрипт с `-I`, и из `nomera`/`komnaty_tablica` по пути)."""
    global _OKNO
    if _OKNO is None:
        import importlib.util
        import os
        sp = importlib.util.spec_from_file_location('okno_lodzhiya', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'okno_lodzhiya.py'))
        _OKNO = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(_OKNO)
    return _OKNO


def room_facts(plan, lv):
    """Факты помещений уровня из ЕГО стен и проёмов → {'rooms': {индекс: {'window', 'entry', 'narrow', 'doors', 'nbrs'}}, 'geoms': [Polygon, м], 'windows': bool}
    или None (нет комнат / контур не читается). window — окно касается комнаты (≤ TOUCH_M); entry — входная дверь = дверь, касающаяся РОВНО одной комнаты
    (определение П3 сторожа, вид стены не важен); вход проёмом без двери (`passage`, касается РОВНО одной комнаты) — тоже entry (директор router 30.11,
    мерка прихожей: Opus рисует вход квартиры то дверью, то проходом); прочие `passage` (между комнатами) не считаются ни дверью, ни входом, как раньше; doors — число дверей; nbrs — РАЗНЫЕ комнаты по ту сторону её дверей (T-v98-kod-d, «коридор с дверями в 3+ комнат»);
    narrow — вытянутое: короткая сторона ≤ NARROW_M или длинная/короткая ≥ ELONG (по минимальному повёрнутому прямоугольнику, м) — от проёмов не зависит.
    windows — в плане есть хоть одно окно (нет = окна не прочитаны, «без окна» судить нельзя). Проёмы не читаются (нет стен, битые поля) → проёмов нет."""
    try:
        k = UNIT_M.get(plan.get('units') or 'm', 1.0)
        rooms = lv.get('rooms') or []
        geoms = []
        for r in rooms:
            pg = Polygon([(x * k, y * k) for x, y in r['polygon']])
            geoms.append(pg if pg.is_valid else pg.buffer(0))
        if not rooms:
            return None
        out = {i: {'window': False, 'entry': False, 'narrow': False, 'doors': 0, 'nbrs': set()} for i in range(len(rooms))}
        for i, g in enumerate(geoms):
            xs, ys = g.minimum_rotated_rectangle.exterior.coords.xy
            sd = sorted(math.hypot(xs[j + 1] - xs[j], ys[j + 1] - ys[j]) for j in range(2))
            out[i]['narrow'] = bool(sd[0] <= NARROW_M or (sd[0] > 0 and sd[1] / sd[0] >= ELONG))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None
    try:
        walls = {w.get('id'): w for w in (lv.get('walls') or [])}
        pts = []                                              # (тип, центр проёма, м)
        for o in lv.get('openings') or []:
            w = walls.get(o.get('wall'))
            if not w or o.get('type') not in ('door', 'window', 'passage'):
                continue
            (ax, ay), (bx, by) = [(c[0] * k, c[1] * k) for c in (w['from'], w['to'])]
            ln = math.hypot(bx - ax, by - ay)
            if ln < 0.01:
                continue
            t = (float(o['offset']) + float(o['width']) / 2) * k
            pts.append((o['type'], Point(ax + (bx - ax) / ln * t, ay + (by - ay) / ln * t)))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        pts = []
    for typ, pt in pts:
        touch = [i for i, g in enumerate(geoms) if g.distance(pt) <= TOUCH_M]
        if typ == 'window':
            for i in touch:
                out[i]['window'] = True
        elif typ == 'passage':                                # проход: только как вход квартиры (касается одной комнаты); дверью не считается
            if len(touch) == 1:
                out[touch[0]]['entry'] = True
        else:
            for i in touch:
                out[i]['doors'] += 1
                out[i]['nbrs'] |= set(touch) - {i}
            if len(touch) == 1:
                out[touch[0]]['entry'] = True
    # ОКНО ЧЕРЕЗ ЛОДЖИЮ (T-20261130-okno-cherez-lodzhiyu): окно лоджии/балкона, куда из комнаты ведёт дверь или проём, — окно комнаты (одно правило с мебелью, `okno_lodzhiya.py`)
    outdoor = [i for i, r in enumerate(rooms) if _outdoor_field(r) or OUTDOOR_RE.search(str(r.get('name') or ''))]
    if outdoor and pts and _okno().vklyucheno():
        ok = _okno()
        doors, wins, ul = [p for t, p in pts if t in ok.DOOR_KINDS], [p for t, p in pts if t == 'window'], [geoms[j] for j in outdoor]
        for i, g in enumerate(geoms):
            if i not in outdoor and not out[i]['window'] and ok.okno_cherez_lodzhiyu(g, ul, doors, wins, TOUCH_M, True):
                out[i]['window'] = True
    return {'rooms': out, 'geoms': geoms, 'windows': any(t == 'window' for t, _p in pts)}


def room_signs(plan, lv):
    """T-try-E8: признаки помещений уровня (`room_facts`) → {индекс комнаты: {...}} или None, когда данных о проёмах нет
    (нет комнат/стен/окон: ни одного окна в плане = окна не прочитаны, судить «без окна» нельзя → прежнее поведение)."""
    f = room_facts(plan, lv)
    return f['rooms'] if f and f['windows'] else None


def _fixtures(lv):
    """{индекс комнаты: типы мебели с центром внутри} — в единицах плана (как раньше в neutral)."""
    furn = lv.get('furniture') or []
    out = {}
    for ri, r in enumerate(lv.get('rooms') or []):
        try:
            poly = Polygon(r['polygon'])
            if not poly.is_valid:
                poly = poly.buffer(0)
            out[ri] = {f.get('type') for f in furn if f.get('center') and poly.contains(Point(f['center']))}
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            out[ri] = set()
    return out


def _outdoor_field(r):
    return r.get('ceiling') is False or r.get('use') in ('balcony', 'outdoor')


def ograzhdena(plan, room_id):
    """Огорожена ли «улица» стеной (T-20261202-10 ч.3; владелец 9000010/9000012: «нельзя называть балконом помещение, если оно не отгорожено стеной», совет 02.12).
    Комната `room_id` плана → {'ok': bool, 'dolya': доля общей границы с остальными комнатами в полосе стен (толщина/2 + 5 см), 'za_konturom': доля площади вне выпуклой оболочки остальных}
    или None — судить нельзя (нет комнаты/стен/остальных комнат, общей границы короче OGR_MIN_M, контур не читается): правило молчит, как было.
    ok = dolya ≥ OGR_DOLYA. «За контуром остальных» (как у `guess_name`) — только справка `za_konturom`, условием не берём: мерка 02.12 на 32 настоящих — вдавленный в корпус балкон
    XXd6E3 (стена 100 %) даёт 22 % < BALCONY_OUT и терялся бы (цель совета «на 31 — 0 потерь»)."""
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    for lv in plan.get('levels') or []:
        rooms = lv.get('rooms') or []
        if not any(r.get('id') == room_id for r in rooms):
            continue
        try:
            me, oth = None, []
            for r in rooms:
                g = Polygon([(float(x) * k, float(y) * k) for x, y in r['polygon']]).buffer(0)
                if g.is_empty:
                    continue
                if r.get('id') == room_id:
                    me = g
                else:
                    oth.append(g)
            ws = [LineString([(float(w['from'][0]) * k, float(w['from'][1]) * k), (float(w['to'][0]) * k, float(w['to'][1]) * k)])
                  .buffer(max(float(w.get('thickness') or 0.1) * k / 2, 0.05) + 0.05) for w in lv.get('walls') or []]
            if me is None or not oth or not ws or me.area <= 0:
                return None
            sh = me.boundary.intersection(unary_union(oth).buffer(OGR_BLIZKO_M))
            if sh.length <= OGR_MIN_M:
                return None
            dolya = sh.intersection(unary_union(ws)).length / sh.length
            za = me.difference(unary_union(oth).convex_hull).area / me.area
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            return None
        return {'ok': dolya >= OGR_DOLYA, 'dolya': round(dolya, 3), 'za_konturom': round(za, 3)}
    return None


def living_rooms(lv, facts, fix):
    """Индексы ЖИЛЫХ комнат уровня (otvet-98b § 5 п.3): напечатанные «комната», «жилая», «спальня», «гостиная», «1ж»…, догадки «~Living room/~Bedroom/~Room»
    и голые номера листа с окном (не узкие) — без плиты/сантехники, не балкон; при известных окнах — только с окном (кроме напечатанных имён)."""
    out = set()
    for i, r in enumerate(lv.get('rooms') or []):
        nm = str(r.get('name') or '')
        if _outdoor_field(r) or OUTDOOR_RE.search(nm) or fix.get(i, set()) & WET or re.search(r'кухн|kitchen', nm, re.I):
            continue
        fi = (facts or {}).get('rooms', {}).get(i)
        known = bool(facts and facts['windows'] and fi)
        if is_guess(nm):
            ok = guess_type(nm) in ('Гостиная', 'Спальня', 'Комната') and not (known and not fi['window'])
        else:
            rf = rf_label(nm)
            ok = (rf[0] == 'Комната') if rf else bool(LIVING_RE.search(nm) or (re.fullmatch(r'\s*\d+\s*', nm) and known and fi['window'] and not fi['narrow']))
        if ok:
            out.add(i)
    return out


def guess_name(lv, ri, facts, fix, living):
    """Догадка «~Тип» → (имя, почему) по доказательству из плана, или (None, None) — доказательства нет (→ «Комната N» / «Помещение N»)."""
    rooms = lv.get('rooms') or []
    r = rooms[ri]
    old = str(r.get('name') or '')
    g = guess_type(old)
    ins = fix.get(ri, set())
    fi = (facts or {}).get('rooms', {}).get(ri)
    known = bool(facts and facts['windows'] and fi)
    no_window, has_window = known and not fi['window'], known and fi['window']
    if _outdoor_field(r):
        return ('Лоджия' if re.search(r'лодж|loggia', old, re.I) else 'Балкон'), 'поле ceiling:false/use (улица)'
    if ins & KITCHEN:
        return ('Кухня-гостиная' if g in ('Гостиная', 'Кухня-гостиная') else 'Кухня'), 'видна плита/столешница'
    if ins & TOILET and ins & BATH:
        return 'Санузел', 'видны унитаз и ванна'
    if ins & BATH:
        return 'Ванная', 'видна ванна/душ'
    if ins & TOILET:
        return 'Туалет', 'виден унитаз'
    if g in ('Балкон', 'Лоджия') and fi:
        me = facts['geoms'][ri]
        xs, ys = me.minimum_rotated_rectangle.exterior.coords.xy
        sd = sorted(math.hypot(xs[j + 1] - xs[j], ys[j + 1] - ys[j]) for j in range(2))
        others = [facts['geoms'][j] for j in range(len(rooms)) if j != ri and not _outdoor_field(rooms[j]) and not OUTDOOR_RE.search(str(rooms[j].get('name') or ''))]
        if (sd[0] <= BALCONY_MAX_W or (sd[0] > 0 and sd[1] / sd[0] >= ELONG)) and others and me.area > 0 \
                and me.difference(unary_union(others).convex_hull).area / me.area >= BALCONY_OUT:
            return g, 'узкое, за пределами остальных комнат'
    if fi and fi['entry'] and (no_window or (g == 'Прихожая' and not has_window)):
        return 'Прихожая', 'у входной двери' + (', без окна' if no_window else '')
    if fi and fi['narrow'] and len(fi['nbrs']) >= CORRIDOR_MIN_ROOMS and (no_window or (g == 'Коридор' and not has_window)):
        return 'Коридор', f'узкое, двери в {len(fi["nbrs"])} комнат'
    if g == 'Коридор' and fi and no_window and fi['narrow'] and fi['doors'] >= CORRIDOR_MIN_DOORS:     # догадка + правило E8 (без окна, вытянутое, проход) — как у безымянной
        return 'Коридор', 'догадка + без окна, вытянутое, проход (E8)'
    if len(living) >= LIVING_MIN:
        if ins & BED:
            return 'Спальня', f'видна кровать, жилых {len(living)}'
        if g == 'Гостиная' and ri in living:
            dry = [facts['geoms'][j].area if facts else 0 for j in range(len(rooms))
                   if not fix.get(j, set()) & WET and not _outdoor_field(rooms[j])]
            if facts and facts['geoms'][ri].area >= max(dry):
                return 'Гостиная', f'самая большая без сантехники, жилых {len(living)}'
    return None, None


def neutral(plan, words, kak_u_opus=True):
    """`kak_u_opus=False` — без правила «имя из списка v3» (сторож П6 мерит догадки модели, а не то, что увидит человек)."""
    derzhim = imena_opus(plan) if kak_u_opus else {}
    rep = {'слова_на_листе': words, 'переименовано': [], 'оставлено_по_видимому': [], 'по_проёмам': [], 'переведено': 0, 'нейтральных': 0,
           'догадки': [], 'подписи_рф': [], 'номер_листа_снят': [], 'малые': []}
    new = copy.deepcopy(plan)
    for lv in new['levels']:
        furn = lv.get('furniture', [])
        rooms = lv.get('rooms', [])
        used = {sheet_number(r.get('name')) for r in rooms if not is_guess(r.get('name'))         # номера листа, что останутся в именах (без слов — только «1ж»)
                and (words is not False or rf_label(r.get('name')))} - {None}
        has_guess = any(is_guess(r.get('name')) for r in rooms)
        facts = room_facts(plan, lv) if (words is False or has_guess) else None
        signs = (facts['rooms'] if facts and facts['windows'] else None) if words is False else None      # = room_signs(plan, lv)
        fix = _fixtures(lv) if has_guess else {}
        living = living_rooms(lv, facts, fix) if has_guess else set()
        cnt, taken = {'Комната': 0, 'Помещение': 0}, {'Комната': set(used), 'Помещение': set(used)}      # счёт «Комната N» / «Помещение N» (номера листа заняты в обоих)
        taken['Помещение'] |= {nm.split()[1] for r in rooms for nm in [derzhim.get(r.get('id'), '')] if nm.startswith('Помещение ')}   # номера Opus заняты: второго такого не выдаём

        def take(word, num=None):
            if not num:
                cnt[word] += 1
                while str(cnt[word]) in taken[word]:
                    cnt[word] += 1
                num = str(cnt[word])
            taken[word].add(num)
            return f'{word} {num}'

        for ri, r in enumerate(rooms):
            old = r.get('name')
            nm = old
            if is_guess(old):                                          # T-v98-kod-d: догадка Opus «~Тип» — при любом флаге слов, только по доказательству
                nm, why = guess_name(lv, ri, facts, fix, living)
                if not nm:
                    fi = (facts or {}).get('rooms', {}).get(ri)
                    if guess_type(old) in ('Балкон', 'Лоджия'):         # директор router 29.11 (цикл 2): балкон без доказательства — нежилое «Помещение N», мебель не ставится
                        word, why = 'Помещение', 'догадка балкона без доказательства → нежилое'
                    else:
                        word = 'Помещение' if (facts and facts['windows'] and fi and not fi['window']) else 'Комната'
                        why = 'догадка без доказательства'
                    nm = take(word)
                    rep['нейтральных'] += 1
                rep['догадки'].append((r.get('id'), old, nm, why))
                if nm != old:
                    rep['переименовано'].append((r.get('id'), old, nm))
                r['name'] = nm
                continue
            rf = rf_label(old)
            if rf:                                                     # T-v98-kod-d: подписи РФ — при любом флаге слов
                word, num = rf
                why = 'подпись РФ'
                if word == 'Санузел':
                    nm = 'Санузел'
                elif word == 'Комната':
                    nm = take('Комната', num)
                else:                                                  # римский номер подсобного: имя — только по сантехнике/плите
                    ins = _fixtures(lv).get(ri, set())
                    nm = ('Кухня' if ins & KITCHEN else 'Санузел' if ins & TOILET and ins & BATH else 'Ванная' if ins & BATH else 'Туалет' if ins & TOILET
                          else f'Помещение {num}')
                rep['подписи_рф'].append((r.get('id'), old, nm, why))
                if nm != old:
                    rep['переименовано'].append((r.get('id'), old, nm))
                r['name'] = nm
                continue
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
                    if word == 'Комната' and _ploshchad_m2(plan, r) < ZHILAYA_MIN_M2:     # жилой меньше 4 м² не бывает
                        word = 'Помещение'
                        rep['малые'].append((r.get('id'), old))
                    if sheet_number(old):                   # номер листа — не имя: без номера, номер вернёт сверка номеров, если сверит
                        nm = word
                        rep['номер_листа_снят'].append((r.get('id'), old))
                    else:
                        nm = take(word)                     # «Помещение» — без окна, не вход и не вытянутое: жилой не назовём; «Комната» — с окном или данных о проёмах нет
                    if word == 'Помещение' and sg and not sg['window']:
                        rep['по_проёмам'].append((r.get('id'), nm, 'без окна'))
                    rep['нейтральных'] += 1
            elif is_english(old):                                   # слова есть или неизвестно: только перевод
                ru, num = translate(old)
                if ru == 'Комната':
                    nm = take('Комната', num)                       # счёт общий с догадками и «1ж» — без «Комната 1» дважды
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
                    while f'{nm} {k}' in names:                     # «Комната 1» уже есть (следующий свободный) — номер дальше, без двух одинаковых
                        k += 1
                    r['name'] = f'{nm} {k}'
                    rep['переименовано'].append((r.get('id'), nm, r['name']))
    if derzhim:                                                      # имя из списка v3 — как написал Opus (T-20261208-04)
        new, _ = vernut_imena(new, derzhim)
        rep['переименовано'] = [x for x in rep['переименовано'] if x[0] not in derzhim]
        rep['как_у_opus'] = sorted(derzhim)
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
