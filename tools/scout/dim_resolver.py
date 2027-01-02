#!/usr/bin/env python3
"""Резолвер габаритов из фида — T1 мастер-плана truth-first (P0 аудита рефери).

Чем плоха была эвристика `>400 → /10` в load3 (пруф 08.08 по живым фидам):
  - П-образные диваны 440–442 СМ (mnogomebeli/divanboss) превращались в «диваны 44 см»
    (46 офферов); при этом tvoydom/gipfel реально шлют ММ (высота люстры 780, диаметр 490),
    а атрибута unit= Гдеслон не передаёт вовсе (0 вхождений во всех 10 фидах).
  - «350 мм» порог не делил (350 ≤ 400) — узкая тумба 35 см жила как 350 см.

Единица определяется НЕСКОЛЬКИМИ свидетельствами, по убыванию доверия (per-item сильнее приора):
  1. `param_name` — единица в ИМЕНИ параметра: «Ширина, мм» / «Ширина (см)».
  2. `title` — кросс-чек с «Ш×Г×В» из названия товара: значение или значение/10 совпало
     с числом из названия (названию верим как см — так пишут карточки RU-магазинов).
  3. `prior` — выученный приор (mid × роль × параметр) из unit-priors.json (--learn):
     доля значений >400 в группе ≥ LEARN_MM_SHARE → группа шлёт мм (и тогда делятся ВСЕ
     значения группы, включая ≤400 — случай «350 мм»).
  4. `plaus` — правдоподобие по роли: ≤ ROLE_MAX_CM → см; >порога, но /10 попадает → мм.
  5. Не разрешилось — значение НЕ пишется (лучше дыра, чем ложь), сырьё остаётся в
     params/evidence, товар получает флаг `unresolved`.

Provenance: на товар пишется dims_source (сводка, напр. "param:2 prior-mm:1") и
dims_evidence jsonb {dim: {raw, unit, source}}. Ручные/скрейпленные размеры
(dims_source scrape|manual) фид НЕ затирает (authority сильнее свежести — правка рефери).

Запуск:  --learn (построить unit-priors.json по фидам)  ·  --selftest  ·  --check <mid>
"""
import glob
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bath_dims  # noqa: E402 — размеры сантехники (T-20261208-20)
import dim_shop_rules as DSR  # noqa: E402 — правила размеров по магазинам, данные rules/razmery-pravila-magazinov.json (Z236; все выключены)
PRIORS_PATH = os.environ.get('SCOUT_PRIORS_PATH') or os.path.join(HERE, 'unit-priors.json')  # env — для селфтестов в CI без данных вне git
LEARN_MM_SHARE = 0.30   # доля значений >400 в группе, после которой группа считается мм-группой
LEARN_MIN_N = 8         # меньше наблюдений — приор не строим (шум)

# Ключи фида по осям (как в load3) + алиасы divan.ru (открыто T1: у divan.ru 5 283 товара
# лежали в БД БЕЗ размеров — параметры зовутся «Размеры: Длина габаритная» и т.д.; их оси:
# Длина = фронт (наша w), Ширина = глубина (наша d) — проверено на комодах/тумбах 08.08).
# У диванов и кресел divan.ru глубина — «Размеры: Глубина габаритная» (conv-14, 04.11): ключ только у 112923
# (диван 530, кресло 73; у комодов/шкафов/столов его нет — им остаётся «Ширина габаритная»); где есть оба,
# значения равны в 233 из 234. Без него у 353 активных карточек глубина пустовала или шла по приору роли, а
# угловые диваны банка падали DimsUnknown (экзамен set58/77/78). Порядок: «Глубина габаритная» РАНЬШЕ
# «Ширины габаритной». Исключение принято 04.11: у архивного «Винси Textile Ocean» опечатка 750 см → глубина пустая.
DIM_KEYS = {
    'w': ['Ширина', 'Ширина, см', 'Ширина, мм', 'Размеры: Длина габаритная'],
    'd': ['Глубина', 'Глубина, см', 'Глубина, мм', 'Размеры: Глубина габаритная', 'Размеры: Ширина габаритная'],
    'h': ['Высота', 'Высота, см', 'Высота, мм', 'Размеры: Высота габаритная'],
    'len': ['Длина', 'Длина, см', 'Длина, мм'],
    'dia': ['Диаметр', 'Диаметр, см', 'Диаметр, мм'],
}
# Максимальный правдоподобный размер в см по роли — И для fallback-ступени, И для обучения
# приоров. Дефолт 400 (крупная мебель); шире — только роли с реальными >400 см (модульные
# диваны); УЖЕ — декор и свет: ваза «200» при потолке 60 читается как 200 мм, а не 2 метра
# (найдено кросс-чеком T1: gipfel шлёт весь декор в мм, и значения ≤400 приор считал см).
# Оси ПО МАГАЗИНУ И РОЛИ (план catalog-load-hardening П3.1, ИСПРАВЛЕНО 03.09 вечером). У tvoydom
# предмет описан «Ширина / Длина / Высота» без «Глубины». Сверка с названиями «Ш×Г×В» на 1 100 карточках:
# у 85–95 % ролей «ДЛИНА» = ШИРИНА ФАСАДА (1-е число), а «ШИРИНА» = ГЛУБИНА (2-е число): стул 178:34,
# диван 49:5, комод 29:1, статуэтка 72:2, камин 5:0. Первая версия правила (по ОДНОМУ стулу 53х44х87)
# была перевёрнута — урок: конвенцию магазина мерить на выборке, не на примере. Глобальный DIM_KEYS клал
# «Длина» в len_cm, и глубины не было у 100 % мебели tvoydom. Один хелпер dim_keys_for() обслуживает и
# resolve(), и learn(). Название с тройкой «Ш×Г×В» сильнее любых параметров (см. resolve).
LIGHT_ROLES = frozenset({'люстра', 'бра', 'лампа', 'торшер', 'светильник', 'подвес', 'спот'})
FURNITURE_ROLES = frozenset({'диван', 'кресло', 'стул', 'стол', 'стол обеденный', 'столик', 'тумба', 'тв-тумба',
                             'комод', 'стеллаж', 'шкаф', 'стенка', 'пуф', 'банкетка', 'витрина', 'полка',
                             'камин', 'кашпо', 'ваза', 'торшер', 'растение', 'лампа', 'статуэтка'})
# У МАГАЗИНА МОЖЕТ БЫТЬ НЕСКОЛЬКО КОНВЕНЦИЙ — ПО ГРУППАМ РОЛЕЙ (11.10). Значение стало СПИСКОМ
# пар «роли → переопределения»: берётся первая группа, содержащая роль. Раньше запись была одна,
# и свет магазина 99272 падал на глобальную таблицу, где «Длина» уходит в неиспользуемую ось `len`
# — из-за этого у 1 223 люстр и 668 бра глубина оставалась пустой при ЗАПОЛНЕННОМ поле в фиде.
SHOP_DIM_KEYS = {
    99272: [
        (FURNITURE_ROLES, {'w': ['Длина', 'Ширина, см', 'Ширина, мм'],
                           'd': ['Глубина', 'Глубина, см', 'Глубина, мм', 'Ширина'],
                           'len': ['Длина, см', 'Длина, мм']}),
        # СВЕТ: «Ширина» — одна горизонталь, «Длина» — вторая. Замер 11.10 по 2 280 люстрам с
        # обоими полями: у 1 571 (69 %) они различаются менее чем на 10 %, то есть это две
        # горизонтали круглого плафона и выбор оси непринципиален; у 519 длина заметно больше
        # (вытянутые люстры-линии), у 126 наоборот. Ни одного случая, где значение неправдоподобно
        # как горизонталь, нет — поэтому footprint верен в обоих вариантах, а глубина наконец
        # перестаёт быть пустой. Высота у света — вылет/длина подвеса, она и так из «Высота».
        (LIGHT_ROLES, {'d': ['Глубина', 'Глубина, см', 'Глубина, мм',
                             'Длина', 'Длина, см', 'Длина, мм']}),
        # КОВЁР (T-20261107-22/3): «Ширина» и «Длина» — две стороны на полу. Замер 07.11 по 24 коврам: у 20 есть оба поля,
        # и пара всегда совпадает с парой в названии как множество («45x80»: Д 45 / Ш 80; «50х80»: Д 80 / Ш 50), длинная
        # сторона — то в «Ширине» (10), то в «Длине» (6). Раньше «Длина» уходила только в `len`, и глубины не было ни у
        # одного ковра магазина. Ось для ковра непринципиальна (сборщик берёт max/min сторон), `len` остаётся как был.
        (frozenset({'ковёр'}), {'d': ['Глубина', 'Глубина, см', 'Глубина, мм', 'Длина', 'Длина, см', 'Длина, мм'],
                                'len': ['Длина', 'Длина, см', 'Длина, мм']}),
    ],
    # ОРМАТЕК (подключён 11.10). Конвенция ОБРАТНА магазину 99272: «Ширина» — фасад, «Длина» —
    # глубина. Замер по выборке (правило шапки — не по примеру): комоды 27/27 совпали с первой
    # осью названия, кресла 42/42, зеркала 14/14, диваны 90/92; медианы внутри магазина это
    # подтверждают — комод Длина 53 / Ширина 92, шкаф 61/177, зеркало 6/100 (толщина!).
    # Без этой записи `d` оставалась пустой у 92 диванов, 42 кресел, 27 комодов и 27 пуфов: меш
    # им сделать можно, а честно расставить нельзя.
    # ДЛЯ СВЕТА конвенция НЕ вводится: шесть торшеров — не выборка, и среди них есть и
    # «Длина = глубина», и «Длина = высота» (Largo 59 против Paola 173).
    93965: [
        (FURNITURE_ROLES, {'d': ['Глубина', 'Глубина, см', 'Глубина, мм',
                                 'Длина', 'Длина, см', 'Длина, мм']}),
    ],
    # GIPFEL (T-20261107-22): декор описан «Длина / Ширина / Высота» без «Глубины», и «Длина» уходила в неиспользуемую
    # `len` — глубины не было у 44 из 45 ваз и 17 из 18 статуэток (замер 07.11 по всем карточкам в наличии). Это две
    # ИЗМЕРЕННЫЕ горизонтали, а не копия одной (разбор Codex): у ваз Длина ≈ Ширина у 42 из 45 (±10 %), какая из них
    # фронт — не важно, поэтому фронт оставлен прежним («Ширина»); у статуэток «Длина» — длинная сторона (бегемот 355 ×
    # 150, леопард 330 × 160; Длина ≥ Ширины у 15 из 17) — она и есть фронт, как у статуэток tvoydom (72 : 2 по названиям).
    # Пледы — НЕ сюда: их Д×Ш — размер полотна, а не след на полу. Единицы — мм; приор новой оси берётся от прежней оси
    # ключа (`_prior`), иначе «Длина 50» у вазы без своего приора прочлась бы сантиметрами.
    # «Длина» остаётся и в `len` (явно — иначе `dim_keys_for` убрал бы её оттуда): ни одна ось товара не пустеет (T-22).
    112098: [
        (frozenset({'ваза'}), {'d': ['Глубина', 'Глубина, см', 'Глубина, мм', 'Длина', 'Длина, см', 'Длина, мм'],
                               'len': ['Длина', 'Длина, см', 'Длина, мм']}),
        (frozenset({'статуэтка'}), {'w': ['Длина', 'Длина, см', 'Длина, мм'],
                                    'd': ['Глубина', 'Глубина, см', 'Глубина, мм', 'Ширина', 'Ширина, см', 'Ширина, мм'],
                                    'len': ['Длина', 'Длина, см', 'Длина, мм']}),
    ],
}
# Составные поля «две-три цифры в одной строке» → оси, по роли (П3.2). Порядок Д×Ш×В у «Габариты» tvoydom
# сверен на 5 люстрах/бра: первое число — размах (диаметр/длина), второе — высота; для трёх — Д, Ш, В.
# КАРТИНА И ЗЕРКАЛО divan.ru (T-20261107-22): единственное размерное поле — «Размеры» = «60x80», Ш×В. Замер 07.11 по
# параметру «Формат» на 89 карточках: «Вертикальный» 81 — все A<B, «Горизонтальный» 2 — все A>B, «Квадратный» 6 — A=B.
# Только этим ролям: у других ролей магазина смысл «Размеров» не мерили. Противоречит «Формату» — не пишем (`FORMAT_WH`).
COMPOSITE_KEYS = {
    'шторы': [('Размер штор', ('w', 'h'))],
    'картина': [('Размеры', ('w', 'h'))],
    'зеркало': [('Размеры', ('w', 'h'))],
    '*': [('Габариты (Д*Ш*В)', ('len', 'w', 'h')), ('Габариты (Д×Ш×В)', ('len', 'w', 'h')),
          ('Габариты (ДхШхВ)', ('len', 'w', 'h')), ('Размер, см', ('w', 'd', 'h'))],
}
# ПРАВИЛА ПАРСЕРА ПОД РУБИЛЬНИКОМ (Z308, a5, 29.12): `tools/scout/rules/dim-parser.json`, каждое правило — `vklyucheno` (по умолчанию false).
# Правило — условие на ПАРАМЕТРЫ карточки (магазин × роль × «есть ключ» × «нет ключа»), не артикулы: при выполнении ключ `klyuch`
# ложится в ось `os` (и уходит из других осей). Включение меняет геометрию товаров → отпечаток правил (`rules_fingerprint`) меняется
# ТОЛЬКО когда включено хоть одно правило — выключенное отпечаток не трогает (HASH_VERSION не поднимать, пока рубильник выкл).
PARSER_RULES_PATH = os.environ.get('SCOUT_DIM_PARSER_RULES') or os.path.join(HERE, 'rules', 'dim-parser.json')
_PARSER_RULES: dict | None = None


def parser_rules(enabled_only: bool = True) -> dict[str, dict]:
    """Правила парсера из файла (имя → описание); по умолчанию только включённые. Файла нет/битый — пусто (прежний разбор)."""
    global _PARSER_RULES
    if _PARSER_RULES is None:
        try:
            with open(PARSER_RULES_PATH, encoding='utf-8') as f:
                raw = json.load(f)
        except (OSError, ValueError):
            raw = {}
        _PARSER_RULES = {k: v for k, v in raw.items() if not k.startswith('_') and isinstance(v, dict)}
    return {k: v for k, v in _PARSER_RULES.items() if v.get('vklyucheno') is True or not enabled_only}


def applied_parser_rules(mid: int | None, role: str | None, params: dict | None) -> list[tuple[str, dict]]:
    """Включённые правила, условия которых выполнены на этих параметрах (значение ключа «есть» — читаемое число)."""
    if not params:
        return []
    out = []
    for name, r in parser_rules().items():
        if r.get('vid', 'klyuch_v_os') != 'klyuch_v_os':
            continue
        if mid not in (r.get('magaziny') or ()) or role not in (r.get('roli') or ()):
            continue
        if not all(params.get(k) and _numval(params[k]) is not None for k in r.get('est_klyuch') or ()):
            continue
        if any(params.get(k) for k in r.get('net_klyucha') or ()):
            continue
        if not (params.get(r.get('klyuch')) and _numval(params[r['klyuch']]) is not None):
            continue
        out.append((name, r))
    return out


def needs_passport(mid: int | None, role: str | None, params: dict | None) -> bool:
    """Может ли включённое правило парсера сработать на этой карточке — тогда боевому вызывающему нужен паспорт (`dim_passport.passport_for`).
    Правил выключено/не подходит — False: паспорт не читают, разбор прежний."""
    if applied_parser_rules(mid, role, params):
        return True
    return any(r.get('vid') == 'diametr_v_shg' and mid in (r.get('magaziny') or ()) and role in (r.get('roli') or ())
               and bool((params or {}).get(r.get('klyuch'))) for r in parser_rules().values())


def round_diameter_dims(mid: int | None, role: str | None, dims: dict, evidence: dict, passport: dict | None = None):
    """Правило парсера вида `diametr_v_shg` (Z309): круглый в плане предмет (торшер, люстра, кашпо магазина из правила) — «Диаметр» даёт и Ш, и Г.
    Условие на ИТОГ разбора: диаметр прочитан из ключа правила (`klyuch`), а Ш и Г обе пусты — или одна пуста, а другая равна диаметру
    в пределах `dopusk_kruglogo` (круглое подтверждено самим фидом: «Ширина 30» при «Диаметр 30»). Обе заполнены — не трогаем.
    FAIL-CLOSED (Z326): нужен паспорт модели (`passport['dia']`, иначе `['w']`); нет паспорта — НЕ принимаем (ne_provereno); диаметр отличается
    от паспорта больше `dopusk_pasport` — НЕ принимаем (rejected). → None (правило не подошло) | (имя, {ось: см} к заполнению, статус ok|rejected|ne_provereno, диаметр, паспорт)."""
    for name, r in parser_rules().items():
        if r.get('vid') != 'diametr_v_shg' or mid not in (r.get('magaziny') or ()) or role not in (r.get('roli') or ()):
            continue
        dia, ev = dims.get('dia'), evidence.get('dia') or {}
        if dia is None or ev.get('param_key') != r.get('klyuch'):
            continue
        w, d = dims.get('w'), dims.get('d')
        tol = float(r.get('dopusk_kruglogo', 0.06))
        if not ((w is None and d is None)
                or (w is None and abs(d - dia) <= tol * dia) or (d is None and abs(w - dia) <= tol * dia)):
            continue
        axes = {a: dia for a in ('w', 'd') if dims.get(a) is None}
        pv = (passport or {}).get('dia') or (passport or {}).get('w')
        if not pv:
            return name, axes, 'ne_provereno', dia, None
        if abs(dia - pv) / pv > float(r.get('dopusk_pasport', 0.06)):
            return name, axes, 'rejected', dia, pv
        return name, axes, 'ok', dia, pv
    return None


def dim_keys_for(mid: int | None, role: str | None, params: dict | None = None) -> dict[str, list[str]]:
    """Имена параметров по осям для (магазин, роль): глобальные DIM_KEYS + переопределения магазина.
    С `params` — ещё и включённые правила парсера (Z308): ключ правила переходит в его ось."""
    groups = SHOP_DIM_KEYS.get(mid or 0) or []
    rule = next((g for g in groups if role in g[0]), None)
    if not rule:
        keys = DIM_KEYS
    else:
        keys = {k: list(v) for k, v in DIM_KEYS.items()}
        for dim, names in rule[1].items():
            keys[dim] = list(names)
        # ключ, отданный другой оси, из прежней оси убираем — иначе значение ляжет в обе
        moved = {n for names in rule[1].values() for n in names}
        for dim in keys:
            if dim not in rule[1]:
                keys[dim] = [n for n in keys[dim] if n not in moved]
    for _name, r in applied_parser_rules(mid, role, params):
        keys = {k: [n for n in v if n != r['klyuch']] for k, v in keys.items()}
        keys[r['os']] = keys[r['os']] + [r['klyuch']]
    return keys


def composite_dims(role: str | None, params: dict) -> dict[str, tuple[float, str]]:
    """Числа из составных полей («Размер штор» 120Х175, «Габариты (Д*Ш*В)» 80х56 см) → ось → (число, имя поля).
    Двух чисел для трёхосевого поля: первое — первая ось, второе — ВЫСОТА (так пишут карточки света)."""
    out: dict[str, tuple[float, str]] = {}
    for key, axes in COMPOSITE_KEYS.get(role or '', []) + COMPOSITE_KEYS['*']:
        v = params.get(key)
        if not v:
            continue
        m = _title_triple.search(v)
        if not m:
            continue
        nums = [float(g) for g in m.groups() if g]
        if len(nums) == 3 and len(axes) == 3:
            pairs = list(zip(axes, nums))
        elif len(nums) == 2:
            pairs = [(axes[0], nums[0]), (axes[-1], nums[1])]
        else:
            continue
        if axes == ('w', 'h') and not format_agrees(params, nums[0], nums[-1]):
            continue
        for ax, n in pairs:
            out.setdefault(ax, (n, key))
    return out


# «Формат» карточки против Ш×В составного поля (разбор Codex 07.11): «Вертикальный» — Ш < В, «Горизонтальный» — Ш > В,
# «Квадратный» — равны (±1 см). Нет «Формата» — согласие не требуется. Противоречие — поле не пишем: ориентация на стене
# неверна хуже, чем «размера нет» (ложная проверка «влезает на стену»).
FORMAT_WH = {'вертикальн': '<', 'горизонтальн': '>', 'квадрат': '='}   # строки, не лямбды: таблица входит в отпечаток


def format_agrees(params: dict, w: float, h: float) -> bool:
    f = str(params.get('Формат') or '').strip().lower()
    for k, rel in FORMAT_WH.items():
        if f.startswith(k):
            return w < h if rel == '<' else w > h if rel == '>' else abs(w - h) <= 1
    return True


def title_dims(role: str | None, name: str) -> dict[str, float]:
    """Размеры ТОЛЬКО из названия, когда параметров нет: «53х44х87 см» → Ш×Г×В (конвенция RU-карточек);
    два числа — по роли: шторы → Ш×В, свет → диаметр×В, остальным не верим."""
    m = _title_triple.search(name or '')
    if not m:
        return {}
    nums = [float(g) for g in m.groups() if g]
    if len(nums) == 3:
        return {'w': nums[0], 'd': nums[1], 'h': nums[2]}
    if role == 'шторы':
        return {'w': nums[0], 'h': nums[1]}
    if role in LIGHT_ROLES:
        return {'dia': nums[0], 'h': nums[1]}
    return {}


ROLE_MAX_CM = {
    'диван': 470, 'стенка': 430, 'ковёр': 500,
    'ваза': 60, 'статуэтка': 70, 'часы': 100, 'кашпо': 90,
    'лампа': 70, 'бра': 70, 'люстра': 150, 'подушка': 100, 'плед': 260,
}
# Потолок правдоподобной ВЫСОТЫ, см (для остального — 330, выше потолка мебель не бывает)
ROLE_MAX_H_CM = {'ваза': 120, 'статуэтка': 110, 'лампа': 100, 'бра': 80,
                 'люстра': 150, 'часы': 120, 'кашпо': 120, 'подушка': 80, 'плед': 260}
MIN_CM = 5.0    # меньше 5 см любая ось мебели/декора неправдоподобна
# НИЖНИЙ ПОРОГ ВЫСОТЫ ПО РОЛИ (catalog-holes-bank Н2б, 23.10) — зеркало `ROLE_MAX_H_CM` снизу. Накладной потолочный и
# настенный свет бывает плоским: панель 2,5 см, «таблетка» 3,6 см — 259 светильников теряли высоту как «неправдоподобную».
# Только люстра/бра: настольная лампа и торшер ниже 5 см не бывают, там это мусор. 0,1 см (6 штук) — мусор и для света.
ROLE_MIN_H_CM = {'люстра': 1.0, 'бра': 1.0}
# НИЖНИЙ ПОРОГ ГЛУБИНЫ ПО РОЛИ (T-20261107-22): у плоского на стене глубина — ТОЛЩИНА, 1,4–4,5 см (divan.ru «Размеры: Глубина
# габаритная» у 28 зеркал), и MIN_CM=5 отсекал её как «неправдоподобную». Порог лица (w, h) остаётся 5.
ROLE_MIN_D_CM = {'зеркало': 0.5, 'картина': 0.5}
# ДЛИННЫЙ ПОДВЕС (Н2в, этап 1): «Высота 230 см» у люстры — длина троса, а не мусор. Высоту `h_cm` по-прежнему не пишем
# (солвер, меш и сцена приняли бы её за рост предмета), но и в «нет высоты» не прячем: evidence `<источник>-suspension`
# с числом `cm` — подбор (`compose_gates.pendant_out`) исключает такой подвес из слота «люстра» с причиной.
PENDANT_MAX_CM = 600.0
# ВЫЛЕТ ПОДВЕСА — ОТДЕЛЬНЫЕ ПОЛЯ (Н2в этап 2, 23.10; без миграции — ключи в `dims_evidence.h`): `drop_min`/`drop_max` (см),
# `drop_adj` (регулируется: да/нет/неизвестно), `drop_from` (откуда максимум). Гейт прохода берёт `drop_min`
# (`compose_gates.pendant_out`): подвес укорачивают, не удлиняют. tvoydom 23.10: у 341 люстры «Высота» — диапазон «36/136»
# (нижняя граница = высота, верхняя — полный спуск, регулируемый), у 597 — «Длина цепи» (максимум = высота + цепь;
# входит ли цепь в «Высоту», фид не говорит — поэтому минимум остаётся высотой, это сторона «больше»), у 371 — флаг.
DROP_RANGE = re.compile(r'^\s*(\d+(?:[.,]\d+)?)\s*(?:см|мм|cm|mm)?\s*[/\-–—]\s*(\d+(?:[.,]\d+)?)')
DROP_CHAIN_KEY, DROP_ADJ_KEY = 'Длина цепи', 'Регулируемая высота'
# ВАЗА-ШАР БЕЗ ВЫСОТЫ (Н4): у шара высота = горизонтальный габарит (диаметр или Ш≈Г). Геометрия, не приор; ошибка
# до ~20 % (срез горла, ножка) — допустимо для гейта «влезает». Провенанс `shape_rule:sphere`.
SPHERE_ROLES = frozenset({'ваза', 'кашпо'})
SPHERE_RX = re.compile(r'(?<![а-яёa-z])шар(?![а-яёa-z])|сферическ', re.I)
SPHERE_WD_TOL = 0.10   # Ш и Г различаются не больше чем на 10 % — круглый в плане

# ПЛОСКОЕ НА СТЕНЕ: ЛИЦО И ТОЛЩИНА (T-20261107-22; разбор Codex 07.11 — статическая таблица осей тут не годится). tvoydom
# пишет зеркало тремя полями, но толщина у него то в «Ширине» (43 из 80), то в «Высоте» (9 из 80: «Эфиопия 77х3х83» —
# Д 77 Ш 83 В 3); «Ширина» по общей таблице уходила в w и отсекалась как «2–4 см — неправдоподобно», лица не было у 53.
# Тонкая тройка в названии «A×t×B» (t < 5) задаёт лицо {A, B} и толщину; она согласна с параметрами в 42 случаях,
# в 7 перевёрнута («Glasar 125x4x74» при Д 74 / В 125). Поэтому ОРИЕНТАЦИЮ решают параметры: «Высота», совпавшая ровно с
# одним из A/B, — это h; иначе «Длина», совпавшая ровно с одним, — это w (у tvoydom «Длина» — фронт); иначе — порядок
# названия Ш×Г×В (`from: title-order`). Без тонкой тройки — по самим параметрам: тонкое поле — толщина, два других — лицо,
# w = «Длина». Правило ТОЛЬКО ДОПОЛНЯЕТ: работает, когда у товара нет лица (w или h); готовую пару w+h не трогает.
# Магазин — в таблице: тонкие тройки замерены только у tvoydom (по всем магазинам — все 75 в зеркалах 99272).
FLAT_FACE_SHOPS = {99272: 'tvoydom: толщина в «Ширине» (43/80) или «Высоте» (9/80), «Длина» — фронт; тройка «A×t×B» в названии'}
FLAT_WALL_ROLES = frozenset({'зеркало', 'картина'})
FLAT_THIN_TRIPLE = re.compile(r'(?<![\d.,])(\d{2,3}(?:[.,]\d{1,2})?)\s*[xхXХ×*]\s*(\d(?:[.,]\d{1,2})?)\s*[xхXХ×*]\s*'
                              r'(\d{2,3}(?:[.,]\d{1,2})?)(?![\d.,]|\s*[xхXХ×*])')
FLAT_TITLE_NUMS = re.compile(r'(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*[xхXХ×*]\s*(\d{1,3}(?:[.,]\d{1,2})?)'
                             r'(?:\s*[xхXХ×*]\s*(\d{1,3}(?:[.,]\d{1,2})?))?')   # любая пара/тройка в названии — сверка лица фида
FLAT_FACE_MIN = 10.0   # сторона лица в тонкой тройке — не меньше 10 см (иначе это не зеркало на стену, а мусор разбора)
FLAT_MATCH_CM = 1.0    # параметр «совпал» с числом названия — ±1 см (округления «36,8» / «37»)

# ОДНА ГОРИЗОНТАЛЬ У КРУГЛОГО ДЕКОРА tvoydom (T-20261107-22). В фиде одно горизонтальное поле («Ширина» без «Длины» или
# наоборот): по конвенции мебели магазина оно ложится в d (или w), вторая ось пуста — меша нет. Популяция замерена по
# названиям 07.11: растения — букеты, ветки и кусты «Конэко-О» (38 + 5), вазы «Etna 12х11», «Galio 15х8» (5 + 4) —
# в плане примерно круглые, поэтому вторая ось = первой (геометрия, как `shape_rule:sphere`, с пометкой `estimated`).
# Codex советовал растения исключить (у растений с ДВУМЯ полями Д≈Ш лишь в 46 %) — в этой популяции другой товар
# (букеты, не кашпо с кустом), решение ведущего. Лампа и статуэтка — нет: вытянутые основания, направленный вылет.
ONE_HZ_SHOPS = {99272: 'tvoydom: одна горизонталь у вазы/кашпо/растения — круглые в плане (букеты, ветки, вазы Etna)'}
ONE_HZ_ROLES = frozenset({'ваза', 'кашпо', 'растение'})

# ТРАНСФОРМЕР: В ФИДЕ СПАЛЬНОЕ МЕСТО — ПАТТЕРН ПРОИЗВОДИТЕЛЯ (catalog-holes-bank Н3; владелец 23.10: «если указан только размер
# спального места и это характерный паттерн производителя — достраивай размеры сам примерно; главное — чтобы влезло»).
# Орматек: у дивана/кресла с механизмом «Ширина × Длина» фида и хвост названия «80x200» — спальное место (98 из 98 трансформеров
# 23.10; собранных Ш×Г в фиде нет, сайт за антиботом). Магазин в таблице = его паттерн замерен, не список товаров.
SLEEP_IN_FEED = {93965: 'Орматек: «Ширина×Длина» и хвост названия «A×B» у трансформера — спальное место'}
# Как лежит спальное место относительно фронта: ВДОЛЬ (еврокнижка, пантограф, клик-кляк…: фронт ≈ длина места) или ВПЕРЁД
# (аккордеон, выкатной, каскад…: фронт ≈ ширина места). Замер на 962 трансформерах divan.ru (место + собранные размеры):
# еврокнижка 165/165 и пантограф 96/96 — вдоль, шагающий 128/128 и выкатной 25/25 — вперёд. Неизвестный механизм — вдоль:
# фронт выходит больше, это безопасная сторона.
FORWARD_MECH = ('аккордеон', 'выкатн', 'каскад', 'отелло', 'седафлекс', 'миксотойл', 'шагающ', 'раскладушк', 'французск')
NOT_TRANSFORMER = re.compile(r'^\s*(|нет|не раскладывается|без механизма)\s*$', re.I)
# (тип, как лежит место) → (прибавка к фронту, глубина собранного [у углового — боковая сторона], высота), см. Квантиль 0,75
# по 956 трансформерам divan.ru 23.10 — пересчёт и сверка с этой таблицей: `transformer_calib.py`. Ошибка — скорее в «больше».
# Доля товаров с недооценкой > 10 % по Ш/Г/В: прямой — 0–4 % / 0 % / 0–7 %; кресло — 13 / 0 / 9 %; угловой «вдоль» — Ш 12 %,
# сторона 22 % (форма «Г» ~160 или шезлонг/«П» 240+ по названию не видна); угловой «вперёд» — Ш 18 % (n=55, разброс большой).
TRANSFORMER_COEF = {('кресло', 'вперёд'): (24, 105, 89), ('прямой', 'вдоль'): (52, 115, 90),
                    ('прямой', 'вперёд'): (24, 105, 87), ('угловой', 'вдоль'): (66, 175, 90),
                    ('угловой', 'вперёд'): (122, 160, 95)}
# Спальное место короче 173 см у 962 трансформеров divan.ru не встретилось (длинное — бывает до 396 у модульных, фронт ≈ место
# + 0…70, правило это уже покрывает); хвост короче — габарит предмета, а не место.
SLEEP_MIN_LEN = 170
_TAIL_AXB = re.compile(r'(\d{2,3})\s*[xх×X]\s*(\d{2,3})\s*\)?\s*$')
_CORNER = re.compile(r'углов|шезлонг|оттоманк|п-образ|модульн', re.I)

_num = re.compile(r'\d+(?:[.,]\d+)?')
_title_triple = re.compile(r'(\d{2,4})\s*[x×хXХ*]\s*(\d{2,4})(?:\s*[x×хXХ*]\s*(\d{2,4}))?')

_PRIORS: dict | None = None


def _priors() -> dict:
    global _PRIORS
    if _PRIORS is None:
        try:
            _PRIORS = json.load(open(PRIORS_PATH))
        except (OSError, json.JSONDecodeError):
            _PRIORS = {}
    return _PRIORS


# ДВЕ ОСИ В ОДНОМ ПОЛЕ — НЕ ОДНА ОСЬ (11.10). «40*25», «80+40» — это два разных габарита или две
# детали, и `_numval` молча брал первое число, выдавая его за ось.
#
# ДИАПАЗОН «40/120» И «100-130» СЮДА НЕ ВХОДИТ, и это измерено, а не мнение: из 178 значений с
# разделителем 157 — диапазоны через «/» (у подвесов это min/max вылета), и только 21 — настоящие
# две оси («*×x» 12, «+» 9). Первая версия правила запрещала и диапазоны: она отняла бы высоту у
# 132 люстр, УЖЕ стоящих в пуле, то есть сама сломала бы прирост, ради которого делалась (поймал
# субагент `verify`). Диапазон читаем как прежде — по нижней границе: для гейта «влезает» это
# безопасная сторона.
# Скобочные пояснения («200 см (с подлокотниками 215)») — одна ось плюс комментарий, читаем.
# Заглавные `X`/`Х` включены: фиды так пишут (см. кейс «120Х175» в селфтесте).
_ambiguous = re.compile(r'\d\s*[xхXХ*×+]\s*\d')


def ambiguous_value(s: str | None) -> bool:
    """Значение описывает ДВЕ оси (или две детали) — читать его как одну ось нельзя.

    Диапазон (`40/120`, `100-130`) НЕ считается многозначным: это одна ось с допуском."""
    return bool(_ambiguous.search(s or ''))


def _numval(s: str) -> float | None:
    if ambiguous_value(s):
        return None
    m = _num.search(s or '')
    if not m:
        return None
    try:
        return float(m.group(0).replace(',', '.'))
    except ValueError:
        return None


def title_numbers(name: str) -> set[float]:
    """Числа из «Ш×Г×В» в названии — считаем сантиметрами (конвенция RU-карточек)."""
    out: set[float] = set()
    for m in _title_triple.finditer(name or ''):
        for g in m.groups():
            if g:
                out.add(float(g))
    return out


def role_min(role: str | None, dim: str) -> float:
    if dim == 'h':
        return ROLE_MIN_H_CM.get(role or '', MIN_CM)
    if dim == 'd':
        return ROLE_MIN_D_CM.get(role or '', MIN_CM)
    return MIN_CM


def sphere_height(role: str | None, name: str, dims: dict) -> tuple[float, str] | None:
    """(высота, из чего) для вазы/кашпо-шара без высоты; None — правило не применимо."""
    if role not in SPHERE_ROLES or dims.get('h') is not None or not SPHERE_RX.search(name or ''):
        return None
    dia, w, d = dims.get('dia'), dims.get('w'), dims.get('d')
    if dia:
        h, src = max(x for x in (dia, w, d) if x), 'dia'
    elif w and d and abs(w - d) <= SPHERE_WD_TOL * max(w, d):
        h, src = max(w, d), 'w=d'
    else:
        return None
    return (h, src) if role_min(role, 'h') <= h <= role_max(role, 'h') else None


def _param_cm(params: dict, key: str) -> float | None:
    """Число поля в см: явные «мм» в значении или имени — делим; многозначное — нет числа."""
    s = str(params.get(key) or '')
    v = _numval(s)
    if v is None:
        return None
    return round(v / 10, 1) if ('мм' in s.lower() or 'мм' in key) else v


def flat_face(mid: int, role: str | None, name: str, params: dict, dims: dict):
    """Лицо и толщина плоского на стене (`FLAT_FACE_SHOPS`) → ({w,h,d}, from) или None — правило молчит."""
    if mid not in FLAT_FACE_SHOPS or role not in FLAT_WALL_ROLES or (dims.get('w') and dims.get('h')):
        return None
    L, W, H = (_param_cm(params, k) for k in ('Длина', 'Ширина', 'Высота'))
    thin = lambda x: x is not None and ROLE_MIN_D_CM[role] <= x < MIN_CM
    face_ok = lambda x: x is not None and FLAT_FACE_MIN <= x <= role_max(role, 'w') * 1.15
    near = lambda x, y: x is not None and abs(x - y) <= FLAT_MATCH_CM
    m = FLAT_THIN_TRIPLE.search(name or '')
    out = None
    if m:
        a, t, b = (float(g.replace(',', '.')) for g in m.groups())
        if face_ok(a) and face_ok(b) and thin(t):
            if face_ok(H) and near(H, a) != near(H, b):
                out = ({'w': b, 'h': a, 'd': t} if near(H, a) else {'w': a, 'h': b, 'd': t}, 'title+param-h')
            elif near(L, a) != near(L, b):
                out = ({'w': a if near(L, a) else b, 'h': b if near(L, a) else a, 'd': t}, 'title+param-len')
            else:
                out = ({'w': a, 'h': b, 'd': t}, 'title-order')
    elif face_ok(L):
        if thin(W) and face_ok(H) and not thin(H):
            out = ({'w': L, 'h': H, 'd': W}, 'params-thin-width')
        elif thin(H) and face_ok(W) and not thin(W):
            out = ({'w': L, 'h': W, 'd': H}, 'params-thin-height')
        # в названии свои размеры, и лицо фида с ними не сходится (Intco «22x22х3» при Длина/Ширина 50) — кому верить, неясно: молчим
        nums = [float(x.replace(',', '.')) for g in FLAT_TITLE_NUMS.finditer(name or '') for x in g.groups() if x]
        if out and nums and not all(any(near(v, n) for n in nums) for v in (out[0]['w'], out[0]['h'])):
            out = None
    if out and not out[0]['h'] <= role_max(role, 'h') * 1.15:
        return None
    return out


def one_horizontal(mid: int, role: str | None, params: dict, dims: dict, keys: dict):
    """Одна горизонталь у круглого декора (`ONE_HZ_SHOPS`) → (ось-приёмник, значение, ось-источник) или None."""
    if mid not in ONE_HZ_SHOPS or role not in ONE_HZ_ROLES or dims.get('dia') is not None:
        return None
    w, d = dims.get('w'), dims.get('d')
    if (w is None) == (d is None):
        return None
    hz = {k for ax in ('w', 'd', 'len', 'dia') for k in keys.get(ax, []) if _numval(str(params.get(k) or '')) is not None}
    if len(hz) != 1:
        return None                                   # горизонталей в фиде две и больше (или ни одной) — это не наш случай
    return ('d', w, 'w') if d is None else ('w', d, 'd')


def transformer_dims(mid: int, role: str | None, name: str, params: dict, dims: dict):
    """Собранные Ш×Г×В трансформера по спальному месту (паттерн магазина `SLEEP_IN_FEED`); None — правило не применимо.
    → ({w,d,h}, {ось: evidence}, тип, ориентация). Измеренная высота фида остаётся (её не трогаем); фронт не меньше «Ширины»
    фида, если магазин прислал её больше места (Орматек Berlin: место 120, «Ширина» 180 — это собранный фронт)."""
    if mid not in SLEEP_IN_FEED or role not in ('диван', 'кресло'):
        return None
    mech = str(params.get('Механизм трансформации') or '')
    # трансформер — как у гейта банка (`bank_ready.TRANSFORMER_SQL`): механизм, «Раскладная конструкция» или «кровать» в названии
    if NOT_TRANSFORMER.match(mech) and str(params.get('Раскладная конструкция') or '').strip().lower() != 'да' \
            and not re.search(r'кроват', name or '', re.I):
        return None
    m = _TAIL_AXB.search(name or '')
    if not m:
        return None
    sw, sl = sorted((float(m.group(1)), float(m.group(2))))
    if sl < SLEEP_MIN_LEN:
        return None                          # «89x83» у кресла — его габарит, не спальное место
    typ = 'кресло' if (role == 'кресло' or re.search(r'кресло', name or '', re.I)) else \
          'угловой' if _CORNER.search(name or '') else 'прямой'
    orient = 'вперёд' if any(k in mech.lower() for k in FORWARD_MECH) else 'вдоль'
    if typ == 'кресло':
        orient = 'вперёд'                    # кресло-кровать раскладывается вперёд всегда (место 70–80 по фронту)
    add, d, h = TRANSFORMER_COEF.get((typ, orient), TRANSFORMER_COEF[(typ, 'вдоль')] if (typ, 'вдоль') in TRANSFORMER_COEF
                                     else TRANSFORMER_COEF[('прямой', 'вдоль')])
    w = (sl if orient == 'вдоль' else sw) + add
    feed_w = _numval(str(params.get('Ширина') or ''))
    if feed_w and feed_w > sw + 5 and feed_w > w:
        w = feed_w
    base = {'unit': 'cm', 'source': 'shape_rule:transformer', 'sleep': [sw, sl], 'mech': mech or None, 'type': typ,
            'orient': orient}
    out_d = {'w': w, 'd': float(d)}
    ev = {'w': dict(base, raw=w), 'd': dict(base, raw=float(d))}
    if dims.get('h') is None:
        out_d['h'] = float(h)
        ev['h'] = dict(base, raw=float(h))
    return out_d, ev, typ, orient


def pendant_drop(role: str | None, params: dict, dims: dict, ev_h: dict | None, h_str: str) -> dict | None:
    """Поля вылета люстры {drop_min, drop_max, drop_adj, drop_from} по уже разобранной высоте; None — нет высоты/не люстра."""
    if role != 'люстра' or not ev_h:
        return None
    src = ev_h.get('source') or ''
    lo = ev_h.get('cm') if src.endswith('-suspension') else dims.get('h')
    if lo is None:
        return None
    k = 10.0 if ev_h.get('unit') == 'mm' else 1.0
    a_s = str(params.get(DROP_ADJ_KEY) or '').strip().lower()
    adj = True if a_s.startswith('да') else False if a_s.startswith('нет') else None
    hi, frm = lo, 'height'
    m = DROP_RANGE.match(h_str or '')
    if m:
        a, b = (float(x.replace(',', '.')) / k for x in m.groups())
        if b > a and abs(a - lo) < 0.05 and b <= PENDANT_MAX_CM:
            hi, frm, adj = round(b, 1), 'range', True        # диапазон — это и есть регулировка
    if frm == 'height':
        c_s = str(params.get(DROP_CHAIN_KEY) or '').lower()
        c = _numval(c_s)
        if c and c > 0:
            mm = 'мм' in c_s or ('см' not in c_s and (k == 10.0 or c > 400))
            c = c / 10 if mm else c
            if lo + c <= PENDANT_MAX_CM:
                hi, frm = round(lo + c, 1), 'chain'
    return {'drop_min': lo, 'drop_max': hi, 'drop_adj': adj, 'drop_from': frm}


# Магазины, где ключ перенесён на ось без своего приора (T-22). Не для всех: у tvoydom перенос «Ширины» в d давний, и
# запасной приор сменил бы метку источника у тысяч товаров при тех же числах (поймал селфтест «Комод Лофт» 07.11).
PRIOR_BY_KEY_HOME = {112098: 'gipfel: «Длина» вазы — из len в d, «Ширина» статуэтки — из w в d; приор выучен по старой разметке'}


def _prior(priors: dict, mid: int, role: str | None, dim: str, key: str | None) -> dict | None:
    """Приор единицы группы (магазин × роль × ось). Нет своего у оси — приор ПРЕЖНЕЙ оси этого ключа (общая `DIM_KEYS`):
    приор описывает значения поля фида, а не ось. Нужно, когда магазинное правило переносит ключ («Длина» gipfel: len → d,
    T-22): `unit-priors.json` выучен по старой разметке и не пересобирается ночью (Codex 07.11)."""
    pr = priors.get(f'{mid}:{role or "?"}:{dim}')
    if pr or not key or mid not in PRIOR_BY_KEY_HOME:
        return pr
    home = next((ax for ax, ks in DIM_KEYS.items() if key in ks), None)
    return priors.get(f'{mid}:{role or "?"}:{home}') if home and home != dim else None


def role_max(role: str | None, dim: str) -> float:
    if dim == 'h':
        return ROLE_MAX_H_CM.get(role or '', 330.0)
    return ROLE_MAX_CM.get(role or '', 400.0)


# ВТОРОЕ ПОДТВЕРЖДЕНИЕ ЕДИНИЦЫ «plaus → мм» (Z4542; сверка Z4514: из 18 осей, принятых за мм по одному правдоподобию, 4 оказались
# сантиметрами — высота подвеса 157–225 см читалась как 15,7–22,5 см, верных подтверждено 0). «Значение больше потолка роли и /10
# попадает в границы» — не доказательство мм: у подвеса в высоту входят цепь/штанга. Мм по правдоподобию принимается, только если
# (а) явная единица в названии/описании, или (б) см невозможны с запасом, или (в) остальные оси карточки тоже читаются только как мм
# (и ни одна не читается только как см). Иначе ось остаётся пустой: `unresolved`, причина `unit-ne-podtverzhdena`.
CM_IMPOSSIBLE_X = 2.0            # (б) см невозможны: значение > CM_IMPOSSIBLE_X × потолок роли (люстра, h — потолок подвеса PENDANT_MAX_CM)
PENDANT_CM_KEYS = ('Высота максимальная', DROP_ADJ_KEY, DROP_CHAIN_KEY)   # признаки подвеса: высота у него в см (цепь/штанга)
DESC_AXIS_WORD = {'h': 'высот', 'w': 'ширин', 'd': 'глубин', 'len': 'длин', 'dia': 'диаметр'}


def desc_unit(dim: str, raw: float, *texts: str | None) -> str | None:
    """Явная единица оси в названии/описании («высота – 225 см», «высота – 1570 мм» при сыром 157): 'cm' | 'mm' | None.
    Число рядом со словом оси должно совпасть с сырым значением (прямо или ×10) — иначе это другая величина."""
    word = DESC_AXIS_WORD.get(dim)
    if not word:
        return None
    rx = re.compile(word + r'[а-яё]*(?:\s+максимальн[а-яё]*)?[^\d\n]{0,12}(\d+(?:[.,]\d+)?)\s*(см|мм|cm|mm)\b', re.I)
    for t in texts:
        for m in rx.finditer(t or ''):
            n, u = float(m.group(1).replace(',', '.')), m.group(2).lower()
            cm_ = u in ('см', 'cm')
            if abs(n - raw) < 0.05:
                return 'cm' if cm_ else 'mm'
            if not cm_ and abs(n - raw * 10) < 0.5:
                return 'cm'            # «1570 мм» при сыром 157: это и есть 157 см
            if cm_ and abs(n * 10 - raw) < 0.5:
                return 'mm'
    return None


def pendant_cm_signal(role: str | None, dim: str, raw: float, params: dict) -> bool:
    """Люстра, ось h, значение в (потолок; PENDANT_MAX_CM]: есть признак подвеса — «Высота максимальная», «Регулируемая высота»,
    «Длина цепи». Тогда значение — высота подвеса в см, а не мм."""
    if role != 'люстра' or dim != 'h' or not (role_max(role, dim) < raw <= PENDANT_MAX_CM):
        return False
    return any(str(v or '').strip() and str(k).strip().lower().startswith(pk.lower())
               for k, v in params.items() for pk in PENDANT_CM_KEYS)


def mm_second_confirmation(role: str | None, dim: str, raw: float, others: dict) -> str | None:
    """Второе подтверждение «plaus → мм»: 'cm-impossible' | 'axes' | None. `others` — {ось: (сырое, строка значения)} ДРУГИХ осей карточки."""
    cap = PENDANT_MAX_CM if (role == 'люстра' and dim == 'h') else CM_IMPOSSIBLE_X * role_max(role, dim)
    if raw > cap:
        return 'cm-impossible'
    mm_only = cm_only = 0
    for ax, (r2, s2) in others.items():
        lo2, hi2 = role_min(role, ax), role_max(role, ax)
        low = (s2 or '').lower()
        if 'см' in low or 'cm' in low:
            cm_only += 1
        elif 'мм' in low or 'mm' in low:
            mm_only += 1
        elif r2 > hi2 and lo2 <= r2 / 10 <= hi2:
            mm_only += 1
        elif lo2 <= r2 <= hi2 and r2 / 10 < lo2:
            cm_only += 1
    return 'axes' if mm_only and not cm_only else None


_SPLIT_TABLE = re.compile(r'(?<![\d.,])(\d{2,3}(?:[.,]\d)?)\s*\+\s*(\d{2,3}(?:[.,]\d)?)\s*[xхXХ×*]\s*(\d{2,3}(?:[.,]\d)?)\s*[xхXХ×*]\s*(\d{2,3}(?:[.,]\d)?)')


def shop_rule_dims(mid: int, role: str | None, name: str, params: dict, force=None):
    """Правила размеров по магазинам (`rules/razmery-pravila-magazinov.json`, Z236) → ({ось: (см, evidence)}, id правила) или None — правило молчит.
    Включённых правил нет (всё выключено по умолчанию) — всегда None. Правило применяется только когда ВСЕ нужные поля есть и числа правдоподобны для роли.
    Значения — из полей карточки магазина (`source` param), поэтому форма и приёмка считают их измеренными, а не выведенными (не `shape_rule:*`)."""
    for rid, r in DSR.active(force).items():
        if r['tip'] == 'ne_brat_trojku' or not DSR.applies_to(r, mid, role) or not DSR.model_ok(r, params):
            continue

        def sane(ax, v):
            return v is not None and role_min(role, ax) <= v <= role_max(role, ax) * 1.15
        out: dict[str, tuple[float, dict]] = {}
        if r['tip'] == 'osi_iz_poley':
            for ax, key in r['osi'].items():
                v = _param_cm(params, key)
                if not sane(ax, v):
                    out = {}
                    break
                out[ax] = (v, {'raw': v, 'unit': 'cm', 'source': 'param', 'unit_source': 'param', 'param_key': key, 'value_source': 'param', 'shop_rule': rid})
        elif r['tip'] == 'razdvizhnoj_a_plus_b':
            m = _SPLIT_TABLE.search(name or '')
            if not m:
                continue
            a, b, c, d = (float(g.replace(',', '.')) for g in m.groups())
            f = r['polya']
            tol = float(r.get('dopusk_cm', 1.0))
            length, width, height = (_param_cm(params, f[k]) for k in ('dlina', 'shirina', 'vysota'))
            if None in (length, width, height) or abs(length - (a + b)) > tol or abs(width - c) > tol or abs(height - d) > tol:
                continue                                  # карточка не повторяет название (A+B = Длина, C = Ширина, D = Высота) — кому верить, неясно: молчим
            if sane('w', a) and sane('d', width) and sane('h', height):
                eyes = {'needs_eyes': True} if r.get('glazami') else {}
                out = {'w': (a, {'raw': a, 'unit': 'cm', 'source': 'title', 'unit_source': 'title', 'shop_rule': rid, 'from': 'A+B×C×D: A — сложенный стол, B — вставка', **eyes}),
                       'd': (width, {'raw': width, 'unit': 'cm', 'source': 'param', 'unit_source': 'param', 'param_key': f['shirina'], 'value_source': 'param', 'shop_rule': rid, **eyes}),
                       'h': (height, {'raw': height, 'unit': 'cm', 'source': 'param', 'unit_source': 'param', 'param_key': f['vysota'], 'value_source': 'param', 'shop_rule': rid, **eyes})}
        if out:
            return out, rid
    return None


def resolve(mid: int, name: str, params: dict, role: str | None, desc: str | None = None, passport: dict | None = None, shop_rules=None):
    """→ (dims {w,d,h,len,dia → см|None}, evidence {dim: {raw,unit,source}}, source_summary).
    `passport` — необязательно: {ось: см} паспорта модели; значение оси из ПРАВИЛА парсера (Z308), отличающееся от паспорта
    больше `dopusk_pasport` правила, не принимается (ось остаётся пустой, evidence `rule-rejected-passport`). Без паспорта — как есть.
    `shop_rules` — только для сухого прогона/тестов (`None` — как в файле правил, где всё выключено; 'all' — все правила; {id,…} — названные)."""
    if role in bath_dims.BATH_ROLES:
        return bath_dims.parse(name, desc, role)     # сантехника: размер только в названии и описании
    skip_t = DSR.skip_title(mid, role, name, shop_rules)   # R1 (tvoydom «разобранный»): тройка названия — упаковка, не берём
    tnums = set() if skip_t else title_numbers(name)
    priors = _priors()
    dims: dict[str, float | None] = {}
    evidence: dict[str, dict] = {}
    counts: dict[str, int] = {}
    axis_tag: dict[str, str] = {}           # ось → тег счётчика (чтобы отказ правила снял её из сводки `dims_source`)

    comp = composite_dims(role, params)
    h_str = ''
    # РАЗБИРАЕМЫЕ, а не просто присутствующие: товар, у которого размерные поля ТОЛЬКО
    # многозначные, иначе терял бы и фолбэк из названия (находка `verify` 11.10).
    keys_by_dim = dim_keys_for(mid, role, params)
    has_params = any(params.get(k) and not ambiguous_value(params.get(k))
                     for ks in keys_by_dim.values() for k in ks)
    tdims = title_dims(role, name) if not has_params and not skip_t else {}
    # ТРОЙКА «Ш×Г×В» В НАЗВАНИИ — АВТОРИТЕТ ПО ОСЯМ (03.09): параметры магазинов называют оси
    # непоследовательно (у tvoydom «Длина» — то фасад, то глубина), а порядок чисел в названии RU-карточек
    # стабилен. Значения из названия — см (title_numbers); единица параметров при этом не трогается.
    ttriple = title_dims(role, name) if not skip_t and _title_triple.search(name or '') and len([g for g in _title_triple.search(name or '').groups() if g]) == 3 else {}
    raw_by_dim: dict[str, tuple[float, str]] = {}      # сырые значения осей карточки — для второго подтверждения единицы (Z4542)
    for dim0, keys0 in keys_by_dim.items():
        for k0 in keys0:
            v0 = params.get(k0)
            if v0 and _numval(v0) is not None:
                raw_by_dim[dim0] = (_numval(v0), str(v0))
                break
    for dim, keys in keys_by_dim.items():
        raw, key_used, val_str = None, None, ''
        if dim in ttriple and dim in ('w', 'd', 'h'):
            val = ttriple[dim]
            if role_min(role, dim) <= val <= role_max(role, dim) * 1.15:
                dims[dim] = val
                evidence[dim] = {'raw': val, 'unit': 'cm', 'source': 'title-triple'}
                counts['title-triple'] = counts.get('title-triple', 0) + 1
                continue
        for k in keys:
            v = params.get(k)
            if v:
                raw, key_used, val_str = _numval(v), k, v
                if raw is not None:
                    break
        if dim == 'h':
            h_str = val_str
        value_source = 'param'
        if raw is None and dim in comp:
            raw, key_used, val_str = comp[dim][0], comp[dim][1], params.get(comp[dim][1], '')
            value_source = 'composite'
        if raw is None and dim in tdims:
            # название — единственный источник; числа в нём считаем сантиметрами (см. title_numbers)
            dims[dim] = tdims[dim] if role_min(role, dim) <= tdims[dim] <= role_max(role, dim) * 1.15 else None
            if dims[dim] is not None:
                evidence[dim] = {'raw': tdims[dim], 'unit': 'cm', 'source': 'title-only'}
                counts['title-only'] = counts.get('title-only', 0) + 1
            continue
        if raw is None:
            dims[dim] = None
            continue

        unit, source, unconfirmed = None, None, False
        # 1. Явная единица в ЗНАЧЕНИИ («47см», «470 мм») или в ИМЕНИ параметра («Ширина, мм»)
        low = val_str.lower()
        if 'мм' in low or 'mm' in low:
            unit, source = 'mm', 'param'
        elif 'см' in low or 'cm' in low:
            unit, source = 'cm', 'param'
        elif key_used and 'мм' in key_used:
            unit, source = 'mm', 'param'
        elif key_used and 'см' in key_used:
            unit, source = 'cm', 'param'
        # 2. Кросс-чек с названием. Асимметрия: «param/10 совпал с названием» доказывает мм
        # всегда (название при этом в см); «param совпал с названием» доказывает см только
        # для правдоподобных значений — название «1200x300x1800» само в мм, и точное
        # совпадение 1200==1200 единицу НЕ раскрывает (уйдёт на ступени 3–4).
        if unit is None and tnums:
            if round(raw / 10, 1) in tnums or raw / 10 in tnums:
                unit, source = 'mm', 'title'
            elif raw in tnums and raw <= role_max(role, dim):
                unit, source = 'cm', 'title'
        # 3. Выученный приор группы (mid × роль × ось). Приор — групповое знание и НЕ
        # перебивает неправдоподобие конкретного значения: cm-приор применим, только если
        # значение правдоподобно как см (иначе это per-item мм-выброс смешанного магазина —
        # люстра «780» в cm-группе tvoydom), мм-приор — только если /10 даёт ≥ MIN_CM.
        if unit is None:
            pr = _prior(priors, mid, role, dim, key_used)
            if pr and pr['n'] >= LEARN_MIN_N:
                if pr['unit'] == 'mm' and raw / 10 >= role_min(role, dim):
                    unit, source = 'mm', 'prior'
                elif pr['unit'] == 'cm' and role_min(role, dim) <= raw <= role_max(role, dim):
                    unit, source = 'cm', 'prior'
        # 4. Правдоподобие по роли
        if unit is None:
            mx, mn = role_max(role, dim), role_min(role, dim)
            if mn <= raw <= mx:
                unit, source = 'cm', 'plaus'
            elif raw > mx and mn <= raw / 10 <= mx:
                # мм по одному правдоподобию — только со вторым подтверждением (Z4542): явная единица в названии/описании,
                # признак подвеса (высота в см), см невозможны с запасом или остальные оси карточки тоже только в мм
                du = desc_unit(dim, raw, desc, name)
                if du:
                    unit, source = du, 'desc'
                elif pendant_cm_signal(role, dim, raw, params):
                    unit, source = 'cm', 'pendant'
                elif mm_second_confirmation(role, dim, raw, {ax: v for ax, v in raw_by_dim.items() if ax != dim}):
                    unit, source = 'mm', 'plaus'
                else:
                    unconfirmed = True

        # ПРОИСХОЖДЕНИЕ ЗНАЧЕНИЯ (T-20261107-25/7, Codex): `source` — как определена ЕДИНИЦА (param/title/prior/plaus),
        # а не откуда число; число — из ключа фида `param_key` (`value_source` param | composite). Числа и `source` прежние,
        # хеш геометрии их не видит (HASH_VERSION не поднимаем) — поля только для читателей (привязка: «d — копия ширины»)
        prov = {'param_key': key_used, 'value_source': value_source}
        if unit is None:
            dims[dim] = None
            evidence[dim] = {'raw': raw, 'unit': None, 'source': 'unresolved', **prov,
                             **({'prichina': 'unit-ne-podtverzhdena', 'kandidat_mm_cm': round(raw / 10, 1)} if unconfirmed else {})}
            counts['unresolved'] = counts.get('unresolved', 0) + 1
            continue
        val = round(raw / 10, 1) if unit == 'mm' else raw
        if source == 'pendant' or (source == 'desc' and unit == 'cm' and role == 'люстра' and dim == 'h'
                                   and role_max(role, dim) < val <= PENDANT_MAX_CM):
            # признак подвеса / явные см в описании: высота подвеса в см, в размер предмета не пишем — ветка «вылет» (Н2в)
            dims[dim] = None
            evidence[dim] = {'raw': raw, 'unit': 'cm', 'source': f'{source}-suspension', 'cm': val, **prov}
            counts['suspension'] = counts.get('suspension', 0) + 1
            continue
        # Ролевой sanity-clamp итога: даже правильно разрешённая единица не спасает от
        # мусорного сырья (объём/артикул в размерном поле) — ваза «190 см» невозможна
        if not (role_min(role, dim) <= val <= role_max(role, dim) * 1.15):
            dims[dim] = None
            if role == 'люстра' and dim == 'h' and role_max(role, dim) * 1.15 < val <= PENDANT_MAX_CM:
                evidence[dim] = {'raw': raw, 'unit': unit, 'source': f'{source}-suspension', 'cm': val, **prov}
                counts['suspension'] = counts.get('suspension', 0) + 1
                continue
            evidence[dim] = {'raw': raw, 'unit': unit, 'source': f'{source}-insane', **prov}
            counts['unresolved'] = counts.get('unresolved', 0) + 1
            continue
        dims[dim] = val
        evidence[dim] = {'raw': raw, 'unit': unit, 'source': source, 'unit_source': source, **prov}
        tag = source if unit == 'cm' else f'{source}-mm'
        counts[tag] = counts.get(tag, 0) + 1
        axis_tag[dim] = tag

    # ПРАВИЛА ПАРСЕРА (Z308/Z309) — FAIL-CLOSED (Z326, просмотр a9): значение из правила принимается, только если паспорт модели есть и
    # сходится (≤ dopusk_pasport); нет паспорта (боевой вызов без него) или не сошлось — ось пустая, отказ ОКОНЧАТЕЛЕН: последующие
    # shape-правила её не заполняют (`_relock`), счётчик `dims_source` отказанную ось не считает.
    locked: dict[str, dict] = {}

    def _count(k: str, n: int = 1) -> None:
        counts[k] = counts.get(k, 0) + n
        if counts[k] <= 0:
            del counts[k]

    def _refuse(ax: str, ev_new: dict, why: str) -> None:
        t = axis_tag.pop(ax, None)
        if t:
            _count(t, -1)
        dims[ax] = None
        evidence[ax] = ev_new
        locked[ax] = ev_new
        _count(why)

    def _relock(tag: str) -> None:
        for ax, ev_l in locked.items():
            if dims.get(ax) is not None:
                dims[ax] = None
                evidence[ax] = ev_l
                _count(tag, -1)

    for rname, r in applied_parser_rules(mid, role, params):
        ax = r['os']
        ev = evidence.get(ax)
        if not ev or ev.get('param_key') != r['klyuch'] or dims.get(ax) is None:
            continue
        pv = (passport or {}).get(ax)
        if not pv:
            _refuse(ax, {**ev, 'source': 'rule-ne-provereno', 'parser_rule': rname, 'rejected_cm': dims[ax]}, 'rule-ne-provereno')
            continue
        if abs(dims[ax] - pv) / pv > float(r.get('dopusk_pasport', 0.06)):
            _refuse(ax, {**ev, 'source': 'rule-rejected-passport', 'parser_rule': rname, 'passport': pv, 'rejected_cm': dims[ax]}, 'rule-rejected')
            continue
        ev['parser_rule'] = rname
        _count('rule:' + rname)
    rd = round_diameter_dims(mid, role, dims, evidence, passport)
    if rd:
        rname, axes, status, dia_v, pv = rd
        if status == 'ok':
            for ax, v in axes.items():
                dims[ax] = v
                evidence[ax] = {'raw': v, 'unit': 'cm', 'source': 'parser_rule:' + rname, 'from': 'dia', 'param_key': parser_rules()[rname]['klyuch']}
            _count('rule:' + rname)
        else:
            why = 'rule-ne-provereno' if status == 'ne_provereno' else 'rule-rejected'
            for ax in axes:
                locked[ax] = evidence[ax] = {'raw': None, 'unit': None, 'parser_rule': rname, 'rejected_cm': dia_v, 'passport': pv,
                                             'source': 'rule-ne-provereno' if status == 'ne_provereno' else 'rule-rejected-passport'}
            _count(why)
    drop = pendant_drop(role, params, dims, evidence.get('h'), h_str)
    if drop:
        evidence['h'].update(drop)          # в сводку источников (`dims_source`) не пишем: высота та же, поля — рядом
    tr = transformer_dims(mid, role, name, params, dims)
    if tr:
        dims.update(tr[0])
        evidence.update(tr[1])
        dims['len'] = None                   # спальное место — не «длина» предмета
        counts['shape-transformer'] = counts.get('shape-transformer', 0) + 1
        _relock('shape-transformer')
    ff = flat_face(mid, role, name, params, dims)
    if ff:
        for ax, v in ff[0].items():
            dims[ax] = v
            evidence[ax] = {'raw': v, 'unit': 'cm', 'source': 'shape_rule:flat_face', 'from': ff[1]}
        counts['shape-flat-face'] = counts.get('shape-flat-face', 0) + 1
        _relock('shape-flat-face')
    oh = one_horizontal(mid, role, params, dims, keys_by_dim)
    if oh:
        dims[oh[0]] = oh[1]
        evidence[oh[0]] = {'raw': oh[1], 'unit': 'cm', 'source': 'shape_rule:one_horizontal', 'from': oh[2], 'estimated': True}
        counts['shape-one-hz'] = counts.get('shape-one-hz', 0) + 1
        _relock('shape-one-hz')
    sph = sphere_height(role, name, dims)
    if sph:
        dims['h'] = sph[0]
        evidence['h'] = {'raw': sph[0], 'unit': 'cm', 'source': 'shape_rule:sphere', 'from': sph[1]}
        counts['shape-sphere'] = counts.get('shape-sphere', 0) + 1
    sr = shop_rule_dims(mid, role, name, params, shop_rules)
    if sr:
        # fail-closed (Z326/Z388): ось, которую отверг паспорт (`locked`), правило магазина не возвращает — отказ окончателен для любого источника
        put = {ax: (v, ev) for ax, (v, ev) in sr[0].items() if ax not in locked}
        for ax, (v, ev) in put.items():
            dims[ax] = v
            evidence[ax] = ev
        if put:
            counts['shop-rule'] = counts.get('shop-rule', 0) + 1
    summary = ' '.join(f'{k}:{v}' for k, v in sorted(counts.items())) or None
    return dims, evidence, summary


# ---------------------------------------------------------------- learn / check / selftest

def learn() -> None:
    """Построить unit-priors.json: (mid × роль × ось) → инференс единицы по доле >400.
    Логика: реальные >400 см в мебели — редкость (только модульные диваны/стенки), поэтому
    доля >400 ≥ LEARN_MM_SHARE в группе означает «группа шлёт мм» — и делить надо ВСЕ её
    значения (включая ≤400, случай «350 мм»). Evidence ledger — по правке рефери §15."""
    sys.path.insert(0, HERE)
    catrole = {}
    try:
        cr = json.load(open(os.path.join(HERE, 'category-roles.json')))
        for rec in cr.values():          # ключ «mid:cid», значение {mid,id,role,...}
            if rec.get('role'):
                catrole[(int(rec['mid']), str(rec['id']))] = rec['role']
    except (OSError, json.JSONDecodeError, ValueError, KeyError):
        print('category-roles.json не читается — приоры без ролей не строим', file=sys.stderr)
        sys.exit(1)
    import xml.etree.ElementTree as ET
    groups: dict[str, list[float]] = {}
    for zp in sorted(glob.glob(os.path.join(HERE, 'feeds2', '*.xml.zip'))):
        with zipfile.ZipFile(zp) as z:
            for nm in z.namelist():
                with z.open(nm) as f:
                    for _, el in ET.iterparse(f):
                        if el.tag != 'offer':
                            continue
                        url = el.findtext('url') or ''
                        m = re.search(r'mid=(\d+)|mid%3D(\d+)', url)
                        if not m:
                            el.clear(); continue
                        mid = int(m.group(1) or m.group(2))
                        cid = el.findtext('categoryId')
                        role = catrole.get((mid, str(cid)))
                        if not role:
                            el.clear(); continue
                        params = {p.get('name'): (p.text or '') for p in el.findall('param')}
                        for dim, keys in dim_keys_for(mid, role).items():
                            for k in keys:
                                if 'мм' in k or 'см' in k:
                                    continue      # явная единица — не сырьё для приора
                                v = _numval(params.get(k, ''))
                                if v is not None:
                                    groups.setdefault(f'{mid}:{role}:{dim}', []).append(v)
                                    break
                        el.clear()
    priors = {}
    for key, vals in groups.items():
        n = len(vals)
        if n < LEARN_MIN_N:
            continue
        _, role, dim = key.split(':')
        mx = role_max(role, dim)     # ролезависимый порог: ваза >60 «см» уже неправдоподобна
        share = sum(1 for v in vals if v > mx) / n
        unit = 'mm' if share >= LEARN_MM_SHARE else 'cm'
        priors[key] = {'unit': unit, 'n': n, 'share_implaus_cm': round(share, 3),
                       'role_max_cm': mx, 'version': 'v2',
                       'generated_by': 'dim_resolver --learn'}
    json.dump(priors, open(PRIORS_PATH, 'w'), ensure_ascii=False, indent=1)
    mm = [k for k, p in priors.items() if p['unit'] == 'mm']
    print(f'групп: {len(priors)}, мм-групп: {len(mm)}')
    for k in sorted(mm)[:20]:
        print('  mm:', k, priors[k])


def rules_fingerprint() -> str:
    """Отпечаток таблиц разбора размеров. Правишь их — меняется `geometry_hash` у тысяч товаров, а
    `load3` помечает их обогащение `stale` → платное переобогащение (13.10: +3 761 карточка после правил
    осей 11.10, сняты вручную). Поэтому смена правил = подъём `load3.HASH_VERSION` (baseline без stale) и
    новый `load3.RULES_FINGERPRINT`; селфтест сверяет одно с другим."""
    import hashlib

    def norm(x):
        if isinstance(x, dict):
            return {str(k): norm(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
        if isinstance(x, (set, frozenset)):
            return sorted(norm(v) for v in x)
        if isinstance(x, (list, tuple)):
            return [norm(v) for v in x]
        return x if isinstance(x, (str, int, float, bool)) or x is None else str(x)
    # Пороги правдоподобия тоже меняют `geometry_hash` (Н2б/Н2в/Н4, 23.10: высота у 259 плоских светильников) — в отпечатке
    on = parser_rules()          # выключенные правила отпечаток не меняют (рубильник выкл = прежняя геометрия); включил — отпечаток меняется
    fp = ({**({'parser_rules': on} if on else {}), 'dim': DIM_KEYS, 'shop': SHOP_DIM_KEYS, 'comp': COMPOSITE_KEYS,
                            'max': ROLE_MAX_CM, 'max_h': ROLE_MAX_H_CM, 'min': MIN_CM, 'min_h': ROLE_MIN_H_CM,
                            'pendant': PENDANT_MAX_CM, 'sphere': [sorted(SPHERE_ROLES), SPHERE_RX.pattern, SPHERE_WD_TOL],
                            'drop': [DROP_RANGE.pattern, DROP_CHAIN_KEY, DROP_ADJ_KEY], 'transformer': [SLEEP_IN_FEED, SLEEP_MIN_LEN, FORWARD_MECH, NOT_TRANSFORMER.pattern, TRANSFORMER_COEF,
                                            _TAIL_AXB.pattern, _CORNER.pattern],
                            # T-22 (07.11): тройка названия, толщина плоских, «Формат», лицо+толщина, одна горизонталь, приор по ключу
                            'title': _title_triple.pattern, 'min_d': ROLE_MIN_D_CM, 'format': FORMAT_WH,
                            'flat': [FLAT_FACE_SHOPS, FLAT_WALL_ROLES, FLAT_THIN_TRIPLE.pattern, FLAT_TITLE_NUMS.pattern, FLAT_FACE_MIN,
                                     FLAT_MATCH_CM],
                            'one_hz': [ONE_HZ_SHOPS, ONE_HZ_ROLES], 'prior_by_key_home': PRIOR_BY_KEY_HOME})
    sig = DSR.signature()      # Z236: ВКЛЮЧЁННЫЕ правила размеров по магазинам; нет включённых — ключа нет, отпечаток прежний
    if sig:
        fp['shop_rules'] = sig
    blob = json.dumps(norm(fp), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def _fingerprint_guard() -> bool:
    """Отпечаток в load3.py совпадает с текущими правилами? load3 НЕ импортируем — он исполняет прогон."""
    import re as _re
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'load3.py'), encoding='utf-8').read()
    m = _re.search(r"^RULES_FINGERPRINT\s*=\s*'([0-9a-f]+)'", src, _re.M)
    now = rules_fingerprint()
    if m and m.group(1) == now:
        print(f'ok   отпечаток правил размеров {now} = load3.RULES_FINGERPRINT')
        return True
    print(f'FAIL правила размеров изменились ({now} ≠ {m.group(1) if m else "нет"}): подними load3.HASH_VERSION '
          f'(иначе тысячи товаров уйдут в платное переобогащение) и запиши RULES_FINGERPRINT = \'{now}\'')
    return False


PRIORS_NOT_SET_MSG = 'приоры не заданы: нужен SCOUT_PRIORS_PATH=tools/scout/tests/fixtures/unit-priors-mini.json'


def selftest() -> None:
    # Z377 (ошибка → сразу защита, Z371): unit-priors.json — данные вне git (`--learn` из базы); без него 13 случаев «ждали …/prior» получают plaus —
    # ложная тревога. Нет файла приоров → одна строка и rc=2 (CI/prepush задают SCOUT_PRIORS_PATH на фикстуру — для них ничего не меняется).
    if not os.path.isfile(PRIORS_PATH):
        print(PRIORS_NOT_SET_MSG)
        sys.exit(2)
    cases = [
        # (mid, name, params, role, ось, ожидание_см, ожид_source)
        (114667, 'П-образный диван Босс Софт', {'Ширина': '440', 'Высота': '88'},
         'диван', 'w', 440.0, 'prior'),   # реальные см НЕ делятся (cm-приор группы диванов)
        (99272, 'Люстра подвесная', {'Высота': '780'}, 'люстра', 'h', 78.0, 'plaus'),
        (99272, 'Тумба узкая', {'Ширина, мм': '350'}, 'тв-тумба', 'w', 35.0, 'param'),
        (116933, 'Диван Тунне 145x82x86', {'Ширина': '145'}, 'диван', 'w', 145.0, 'title-triple'),   # тройка в названии — авторитет
        # название само в мм: точное совпадение 1200==1200 единицу не раскрывает → plaus
        (116933, 'Стеллаж 1200x300x1800', {'Ширина': '1200'}, 'стеллаж', 'w', 120.0, 'plaus'),
        (99272, 'Ваза', {'Высота': '4'}, 'ваза', 'h', None, None),   # < 5 см — не пишем
        # divan.ru: свои имена параметров, единица в значении, Длина габаритная = наш фронт w
        (112923, 'Комод Монблан 185x76', {'Размеры: Длина габаритная': '185см',
         'Размеры: Ширина габаритная': '50см', 'Размеры: Высота габаритная': '76см'},
         'комод', 'w', 185.0, 'param'),
        # conv-14: угловой диван divan.ru — глубина из «Глубина габаритная»; при обоих ключах она первая
        (112923, 'Диван угловой divan.ru Биани-1 Велюр', {'Размеры: Длина габаритная': '246см',
         'Размеры: Глубина габаритная': '164см', 'Размеры: Высота габаритная': '85см'}, 'диван', 'd', 164.0, 'param'),
        (112923, 'Кресло divan.ru Дилан', {'Размеры: Глубина габаритная': '90см',
         'Размеры: Ширина габаритная': '80см'}, 'кресло', 'd', 90.0, 'param'),
        (112923, 'Комод Монблан 185x76', {'Размеры: Длина габаритная': '185см',
         'Размеры: Ширина габаритная': '50см', 'Размеры: Высота габаритная': '76см'},
         'комод', 'd', 50.0, 'param'),
        # П3.1 (исправлено 03.09): tvoydom — «Длина» = фасад (w), «Ширина» = глубина (d); тройка в названии
        # сильнее параметров (этот стул — редкий случай, где параметры перевёрнуты относительно названия)
        (99272, 'Стул TC Breeze 53х44х87 см', {'Ширина': '53', 'Длина': '44', 'Высота': '87'}, 'стул', 'd', 44.0, 'title-triple'),
        (99272, 'Стул TC Breeze 53х44х87 см', {'Ширина': '53', 'Длина': '44', 'Высота': '87'}, 'стул', 'w', 53.0, 'title-triple'),
        (99272, 'Комод Лофт', {'Ширина': '45', 'Длина': '120', 'Высота': '80'}, 'комод', 'w', 120.0, 'prior'),   # мини-приор 99272:комод:w есть
        (99272, 'Комод Лофт', {'Ширина': '45', 'Длина': '120', 'Высота': '80'}, 'комод', 'd', 45.0, 'plaus'),
        (99272, 'Стул TC Breeze', {'Ширина': '53', 'Длина': '44', 'Высота': '87'}, 'стул', 'len', None, None),
        # …а у ковра tvoydom «Длина» остаётся длиной
        (99272, 'Ковёр', {'Ширина': '160', 'Длина': '230'}, 'ковёр', 'len', 230.0, 'prior'),   # для ковра «Длина» остаётся длиной
        # T-22/3: …и она же — вторая сторона на полу (глубина); название «A×B» с парой полей сходится как множество
        (99272, 'Ковёр', {'Ширина': '160', 'Длина': '230'}, 'ковёр', 'd', 230.0, 'plaus'),
        (99272, 'Коврик интерьерный Hometex 50х80 см', {'Ширина': '50', 'Длина': '80'}, 'ковёр', 'w', 50.0, 'title'),
        (99272, 'Коврик интерьерный Hometex 50х80 см', {'Ширина': '50', 'Длина': '80'}, 'ковёр', 'd', 80.0, 'title'),
        (99272, 'Коврик Hometex Goa 45x80 см', {'Ширина': '80', 'Длина': '45'}, 'ковёр', 'd', 45.0, 'title'),
        (99272, 'Коврик Hometex Ivory 90 см', {'Длина': '90', 'Форма': 'Овальная'}, 'ковёр', 'w', None, None),  # одна сторона
        # П3.2: составные поля и название как единственный источник
        (99272, 'Роллета Уют', {'Размер штор': '120Х175'}, 'шторы', 'w', 120.0, 'plaus'),
        (99272, 'Люстра', {'Габариты (Д*Ш*В)': '80х56 см'}, 'люстра', 'h', 56.0, 'param'),
        (99272, 'Кресло Progarden 86х76х86 см', {}, 'кресло', 'd', 76.0, 'title-triple'),
        (99272, 'Светильник трековый 65*20', {}, 'светильник', 'dia', 65.0, 'title-only'),
        (99272, 'Стол 120x80', {}, 'стол', 'w', None, None),   # два числа без роли-конвенции — не верим
        # МНОГОЗНАЧНОЕ ЗНАЧЕНИЕ ПАРАМЕТРА — НЕ ОСЬ (11.10). «40*25» в «Диаметре» — две оси или
        # две детали; прежний `_numval` молча брал 40 и выдавал его за диаметр.
        (99272, 'Торшер Зета', {'Диаметр': '40*25', 'Высота': '150 см'}, 'торшер', 'dia', None, None),
        (99272, 'Торшер Зета', {'Диаметр': '40*25', 'Высота': '150 см'}, 'торшер', 'h', 150.0, 'param'),
        # Диапазон — ОДНА ось с допуском: читаем нижнюю границу. Бра — не мебельная роль, поэтому
        # конвенция магазина 99272 на него не распространяется и «Ширина» идёт в w (глобально).
        (99272, 'Бра Омега', {'Ширина': '16/26 см', 'Высота': '30 см'}, 'бра', 'w', 16.0, 'param'),
        # Заглавный разделитель фиды тоже пишут — он обязан отбрасываться наравне со строчным.
        (112923, 'Полка Вита', {'Ширина': '120Х175'}, 'полка', 'w', None, None),
        # Скобочное пояснение — ОДНА ось плюс комментарий: первое число верно, читаем.
        # Магазин без своей конвенции осей: «Ширина» идёт в w по глобальному DIM_KEYS.
        (112923, 'Диван Альфа', {'Ширина': '200 см (с подлокотниками 215)'}, 'диван', 'w', 200.0, 'param'),
        # Ноль уже отсекается правдоподобием (MIN_CM=5) — фиксируем контрактом, а не надеждой.
        (99272, 'Люстра Ноль', {'Диаметр': '0', 'Высота': '40 см'}, 'люстра', 'dia', None, None),
        # СВЕТ МАГАЗИНА 99272: «Длина» — вторая горизонталь, то есть ГЛУБИНА (замер 11.10).
        # Та же «Длина» у мебели этого магазина означает фасад — две конвенции в одном магазине.
        (99272, 'Люстра Рим', {'Ширина': '40 см', 'Длина': '50 см', 'Высота': '60 см'},
         'люстра', 'd', 50.0, 'param'),
        (99272, 'Люстра Рим', {'Ширина': '40 см', 'Длина': '50 см', 'Высота': '60 см'},
         'люстра', 'w', 40.0, 'param'),
        (99272, 'Комод Рим', {'Ширина': '45 см', 'Длина': '90 см', 'Высота': '80 см'},
         'комод', 'w', 90.0, 'param'),
        (99272, 'Комод Рим', {'Ширина': '45 см', 'Длина': '90 см', 'Высота': '80 см'},
         'комод', 'd', 45.0, 'param'),
        # ОРМАТЕК — КОНВЕНЦИЯ ОБРАТНА: «Ширина» фасад, «Длина» глубина (замер 11.10).
        (93965, 'Комод Орма', {'Ширина': '92 см', 'Длина': '53 см', 'Высота': '80 см'},
         'комод', 'w', 92.0, 'param'),
        (93965, 'Комод Орма', {'Ширина': '92 см', 'Длина': '53 см', 'Высота': '80 см'},
         'комод', 'd', 53.0, 'param'),
        # Н2б (23.10): НИЖНИЙ ПОРОГ ВЫСОТЫ СВЕТА — 1 см. Плоский накладной светильник — с высотой, а не «неправдоподобный»
        (99272, 'Светильник настенно-потолочный Плато', {'Высота': '2.5 см'}, 'люстра', 'h', 2.5, 'param'),
        (99272, 'Бра Таблетка', {'Высота': '45 мм'}, 'бра', 'h', 4.5, 'param'),
        (99272, 'Люстра Панель', {'Высота': '3'}, 'люстра', 'h', 3.0, 'prior'),   # cm-приор группы 99272
        (99272, 'Люстра Край', {'Высота': '1 см'}, 'люстра', 'h', 1.0, 'param'),    # ровно 1 см — берём
        (99272, 'Люстра Мусор', {'Высота': '0.9 см'}, 'люстра', 'h', None, None),   # ниже 1 см — нет
        (99272, 'Люстра Мусор', {'Высота': '0.1 см'}, 'люстра', 'h', None, None),   # 6 таких в каталоге — мусор
        (99272, 'Лампа настольная', {'Высота': '3 см'}, 'лампа', 'h', None, None),   # лампа ниже 5 см не бывает
        (99272, 'Торшер', {'Высота': '3 см'}, 'торшер', 'h', None, None),
        (99272, 'Люстра Плато', {'Диаметр': '3 см', 'Высота': '3 см'}, 'люстра', 'dia', None, None),   # порог 1 см — только высота
        # Н2в: подвес длиннее ROLE_MAX_H — высоту не пишем (рост предмета), но и не «нет высоты» (проверка ниже)
        (99272, 'Люстра Каскад', {'Высота': '230 см'}, 'люстра', 'h', None, None),
        # Н4: ваза-шар без высоты — высота = горизонталь; не шар / не круглая в плане / высота есть — правило молчит
        (99272, 'Ваза-шар Неман 260 мм', {'Длина': '26', 'Ширина': '26'}, 'ваза', 'h', 26.0, 'shape_rule:sphere'),
        (99272, 'Ваза Неман шар 140 мм', {'Длина': '14', 'Ширина': '14'}, 'ваза', 'h', 14.0, 'shape_rule:sphere'),
        (99272, 'Кашпо сферическое Луна', {'Диаметр': '30 см'}, 'кашпо', 'h', 30.0, 'shape_rule:sphere'),
        (99272, 'Ваза Шарм', {'Длина': '26', 'Ширина': '26'}, 'ваза', 'h', None, None),
        (99272, 'Ваза-шар овальная', {'Длина': '26', 'Ширина': '15'}, 'ваза', 'h', None, None),
        (99272, 'Ваза-шар Неман 18 см', {'Длина': '18', 'Ширина': '18', 'Высота': '15'}, 'ваза', 'h', 15.0, 'prior'),
        (99272, 'Статуэтка Шар', {'Длина': '26', 'Ширина': '26'}, 'статуэтка', 'h', None, None),
        # T-22 П1: divan.ru «Размеры» A×B у картины/зеркала = Ш×В; у другой роли поле не трогаем; «Формат» против — не пишем
        (112923, 'Картина divan.ru Панорама 50x70', {'Размеры': '50x70'}, 'картина', 'w', 50.0, 'title'),
        (112923, 'Картина divan.ru Панорама 50x70', {'Размеры': '50x70'}, 'картина', 'h', 70.0, 'title'),
        (112923, 'Картина Река', {'Размеры': '60x40', 'Формат': 'Горизонтальный'}, 'картина', 'w', 60.0, 'prior'),
        (112923, 'Картина Река', {'Размеры': '60x40', 'Формат': 'Вертикальный'}, 'картина', 'w', None, None),
        (112923, 'Картина Квадрат', {'Размеры': '60x50', 'Формат': 'Квадратный'}, 'картина', 'h', None, None),
        (112923, 'Комод Ривьера', {'Размеры': '60x80'}, 'комод', 'w', None, None),
        # T-22 П2: толщина плоского на стене 1,4–4,5 см — не «неправдоподобна»; у вазы порог глубины прежний
        (112923, 'Зеркало Далия 50x70', {'Размеры': '50x70', 'Размеры: Глубина габаритная': '2.5см'}, 'зеркало', 'd', 2.5, 'param'),
        (112923, 'Зеркало Далия 50x70', {'Размеры': '50x70', 'Размеры: Глубина габаритная': '0.3см'}, 'зеркало', 'd', None, None),
        (99272, 'Ваза плоская', {'Ширина': '3 см', 'Длина': '20 см', 'Высота': '30 см'}, 'ваза', 'd', None, None),
        # T-22 П3/П4: tvoydom зеркало — тонкая тройка в названии; ориентацию решает «Высота», затем «Длина», затем порядок
        (99272, 'Зеркало Glasar с бантом 28х3х40 см', {'Длина': '28', 'Ширина': '3', 'Высота': '40'}, 'зеркало', 'w', 28.0,
         'shape_rule:flat_face'),
        (99272, 'Зеркало Glasar 125x4x74см', {'Длина': '74', 'Ширина': '4', 'Высота': '125'}, 'зеркало', 'h', 125.0,
         'shape_rule:flat_face'),     # название перевёрнуто (В×Г×Ш) — параметр высоты сильнее порядка
        (99272, 'Зеркало Glasar 125x4x74см', {'Длина': '74', 'Ширина': '4', 'Высота': '125'}, 'зеркало', 'w', 74.0,
         'shape_rule:flat_face'),
        (99272, 'Зеркало Glasar Эфиопия 80х2х87 см', {'Длина': '80', 'Ширина': '80', 'Высота': '2'}, 'зеркало', 'h', 87.0,
         'shape_rule:flat_face'),     # «Высота» тонкая, «Длина» = A — лицо 80×87
        (99272, 'Зеркало Glasar Эфиопия 97х4х97 см', {'Ширина': '4', 'Высота': '97'}, 'зеркало', 'w', 97.0,
         'shape_rule:flat_face'),     # квадрат: совпало с обоими — порядок названия
        (99272, 'Зеркало Glasar Эфиопия 97х4х97 см', {'Ширина': '4', 'Высота': '97'}, 'зеркало', 'd', 4.0,
         'shape_rule:flat_face'),
        # без тройки: тонкое поле — толщина; толщина в «Высоте» → лицо «Длина × Ширина»
        (99272, 'Зеркало Kimberley', {'Длина': '77', 'Ширина': '83', 'Высота': '3'}, 'зеркало', 'h', 83.0, 'shape_rule:flat_face'),
        (99272, 'Зеркало Kimberley', {'Длина': '60', 'Ширина': '2', 'Высота': '90'}, 'зеркало', 'w', 60.0, 'shape_rule:flat_face'),
        # в названии своё лицо, с фидом не сходится (Intco «22x22х3», в фиде 50×50, упаковка 22×22) — правило молчит
        (99272, 'Зеркало Intco пластиковое 22x22х3 см', {'Длина': '50', 'Ширина': '50', 'Высота': '3'}, 'зеркало', 'h', None, None),
        (99272, 'Зеркало Kimberley 60x90', {'Длина': '60', 'Ширина': '2', 'Высота': '90'}, 'зеркало', 'h', 90.0,
         'shape_rule:flat_face'),     # сходится с названием — работает
        # только дополняет: у напольного зеркала лицо уже есть («84х7х180» — не тонкая тройка, 7 ≥ 5) — правило молчит
        (99272, 'Зеркало Glasar дворцовое 84х7х180', {'Длина': '84', 'Ширина': '7', 'Высота': '180'}, 'зеркало', 'w', 7.0, 'prior'),
        (112923, 'Зеркало 50х3х70', {'Высота': '70'}, 'зеркало', 'w', None, None),   # чужой магазин — правило молчит
        # T-22 П5: gipfel — «Длина» вазы = d (мм по приору прежней оси `len`), статуэтки — фронт w; `len` остаётся
        (112098, 'Ваза Gipfel Topaz 43164', {'Длина': '190', 'Ширина': '190', 'Высота': '400'}, 'ваза', 'd', 19.0, 'prior'),
        (112098, 'Ваза Gipfel Topaz 43164', {'Длина': '190', 'Ширина': '190', 'Высота': '400'}, 'ваза', 'len', 19.0, 'prior'),
        (112098, 'Ваза Gipfel Topaz 43164', {'Длина': '190', 'Ширина': '190', 'Высота': '400'}, 'ваза', 'w', 19.0, 'prior'),
        (112098, 'Статуэтка Gipfel Golden Hippo', {'Длина': '355', 'Ширина': '150', 'Высота': '240'}, 'статуэтка', 'w', 35.5,
         'prior'),
        (112098, 'Статуэтка Gipfel Golden Hippo', {'Длина': '355', 'Ширина': '150', 'Высота': '240'}, 'статуэтка', 'd', 15.0,
         'prior'),
        (112098, 'Плед Gipfel', {'Длина': '2000', 'Ширина': '1500'}, 'плед', 'd', None, None),   # плед — не сюда
        # T-22 П6: tvoydom одна горизонталь у круглого декора — вторая ось = первой; две горизонтали / лампа — молчит
        (99272, 'Букет герани Конэко-О', {'Ширина': '30', 'Высота': '40'}, 'растение', 'w', 30.0, 'shape_rule:one_horizontal'),
        (99272, 'Ваза Gipfel Etna 12х22 см', {'Длина': '12', 'Высота': '22'}, 'ваза', 'd', 12.0, 'shape_rule:one_horizontal'),
        (99272, 'Лампа настольная', {'Ширина': '30', 'Высота': '40'}, 'лампа', 'w', None, None),
        (99272, 'Кашпо Арт', {'Ширина': '30', 'Длина': '40', 'Высота': '40'}, 'кашпо', 'w', 40.0, 'prior'),
    ]
    bad = 0
    for mid, name, params, role, dim, want, want_src in cases:
        dims, ev, _ = resolve(mid, name, params, role)
        got, src = dims.get(dim), (ev.get(dim) or {}).get('source')
        ok = (got == want) and (want is None or src == want_src)
        bad += 0 if ok else 1
        print(f'{"ok " if ok else "FAIL"} {name[:32]:34} {dim}={got} (src={src}, ждали {want}/{want_src})')
    # Н2в: длинный подвес помечен «вылет» с числом — подбор исключит его из слота с причиной; мусор остаётся мусором
    _, ev, summ = resolve(99272, 'Люстра Каскад', {'Высота': '230 см'}, 'люстра')
    ok = ev['h'].get('source') == 'param-suspension' and ev['h'].get('cm') == 230.0 and 'suspension:1' in (summ or '')
    _, ev2, _ = resolve(99272, 'Люстра Мусор', {'Высота': '900 см'}, 'люстра')
    _, ev3, _ = resolve(99272, 'Бра Длинное', {'Высота': '230 см'}, 'бра')
    ok = ok and ev2['h']['source'].endswith('-insane') and ev3['h']['source'].endswith('-insane')
    bad += 0 if ok else 1
    print(f'{"ok " if ok else "FAIL"} подвес 230 см → suspension с числом; 900 см и бра 230 — мусор')
    # T-25/7: происхождение значения — ключ фида рядом с источником единицы; числа и `source` прежние
    dm, ev, _ = resolve(112923, 'Стул divan.ru Марти-2 Велюр', {'Размеры: Длина габаритная': '49см',
                        'Размеры: Ширина габаритная': '49см', 'Размеры: Высота габаритная': '82см'}, 'стул')
    ok = (dm['w'], dm['d'], dm['h']) == (49.0, 49.0, 82.0) and ev['d']['source'] == 'param' \
        and ev['w']['param_key'] == 'Размеры: Длина габаритная' and ev['d']['param_key'] == 'Размеры: Ширина габаритная' \
        and ev['d']['value_source'] == 'param' and ev['d']['unit_source'] == 'param'
    _, evt, _ = resolve(99272, 'Стул Glasar Олень 48х46х96 см', {'Длина': '48', 'Ширина': '46'}, 'стул')
    ok = ok and 'param_key' not in evt['d']                       # тройка в названии — значение не из ключа
    bad += 0 if ok else 1
    print(f'{"ok " if ok else "FAIL"} происхождение: param_key «Ширина габаритная» у d стула divan.ru; тройка в названии — без ключа')
    # Н2в этап 2: поля вылета люстры — (params) → (drop_min, drop_max, drop_adj, drop_from); None — полей нет
    drop_cases = [
        ({'Высота': '36/136'}, 'люстра', (36.0, 136.0, True, 'range')),          # диапазон = регулировка
        ({'Высота': '59,8-142,3', 'Регулируемая высота': 'да'}, 'люстра', (59.8, 142.3, True, 'range')),
        ({'Высота': '36', 'Длина цепи': '52'}, 'люстра', (36.0, 88.0, None, 'chain')),   # минимум — высота: сторона «больше»
        ({'Высота': '1435', 'Длина цепи': '1000'}, 'люстра', (143.5, 243.5, None, 'chain')),   # мм у высоты → и у цепи
        ({'Высота': '230 см', 'Регулируемая высота': 'Да'}, 'люстра', (230.0, 230.0, True, 'height')),   # подвес
        ({'Высота': '32', 'Регулируемая высота': 'нет'}, 'люстра', (32.0, 32.0, False, 'height')),
        ({'Высота': '136/36'}, 'люстра', (136.0, 136.0, None, 'height')),        # «наоборот» — не диапазон
        ({'Высота': '36/136'}, 'бра', None),                                      # только люстра
        ({'Высота': '900 см'}, 'люстра', None),                                   # мусор — полей нет
    ]
    for params, role, want in drop_cases:
        _, ev, _ = resolve(99272, 'Светильник', params, role)
        h = ev.get('h') or {}
        got = (h.get('drop_min'), h.get('drop_max'), h.get('drop_adj'), h.get('drop_from')) if 'drop_min' in h else None
        ok = got == want
        bad += 0 if ok else 1
        print(f'{"ok " if ok else "FAIL"} вылет {role} {params} → {got} (ждали {want})')
    # Н3: трансформер Орматек — собранные Ш×Г×В по спальному месту из хвоста названия; ошибка — в сторону «больше»
    tr_cases = [   # (магазин, название, params, роль) → ожидаемые w, d, h (None — правило молчит, размеры фида как есть)
        (93965, 'Кресло-кровать Berlin (80x200)', {'Механизм трансформации': 'Аккордеон', 'Ширина': '80'}, 'кресло',
         (104.0, 105.0, 89.0)),
        (93965, 'Диван-кровать Berlin (120x200)', {'Механизм трансформации': 'Аккордеон', 'Ширина': '180'}, 'диван',
         (180.0, 105.0, 87.0)),   # «Ширина» фида больше места — это собранный фронт, берём её
        (93965, 'Угловой диван Фиант (137x200)', {'Механизм трансформации': 'Еврокнижка'}, 'диван', (266.0, 175.0, 90.0)),
        (93965, 'Диван Easy Home (150x200)', {'Механизм трансформации': 'Пантограф', 'Высота': '99'}, 'диван',
         (252.0, 115.0, 99.0)),   # измеренная высота фида остаётся
        (93965, 'Угловой диван Verona (215x334)', {'Механизм трансформации': 'Не раскладывается', 'Ширина': '215',
                                                  'Длина': '334', 'Высота': '80'}, 'диван', None),
        (99272, 'Диван-кровать Berlin (120x200)', {'Механизм трансформации': 'Аккордеон'}, 'диван', None),  # чужой магазин
        (93965, 'Диван-кровать Berlin', {'Механизм трансформации': 'Аккордеон'}, 'диван', None),   # нет места в названии
        (93965, 'Кресло-кровать Tokio Middle (Велюр) 100x157', {'Ширина': '100см'}, 'кресло', None),   # 157 — не длина места
        (93965, 'Кресло Fiji (Велюр) 89x83', {'Раскладная конструкция': 'Да'}, 'кресло', None),   # габарит кресла
        (93965, 'Угловой диван-кровать Tokio Middle (левый, правый) 157x296', {}, 'диван', (362.0, 175.0, 90.0)),  # «кровать»
    ]
    for mid, name, params, role, want in tr_cases:
        dims, ev, _ = resolve(mid, name, params, role)
        got = (dims.get('w'), dims.get('d'), dims.get('h'))
        is_tr = (ev.get('w') or {}).get('source') == 'shape_rule:transformer'
        ok = (got == want and is_tr) if want else not is_tr
        bad += 0 if ok else 1
        print(f'{"ok " if ok else "FAIL"} трансформер {name[:32]:34} w/d/h={got} (ждали {want or "без правила"})')
    if not _fingerprint_guard():
        bad += 1
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    if '--learn' in sys.argv:
        learn()
    elif '--selftest' in sys.argv:
        selftest()
    else:
        print(__doc__)
