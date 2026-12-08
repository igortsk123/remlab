#!/usr/bin/env python3
"""Размеры сантехники и мебели для ванной из названия и описания (T-20261208-20, Санок).

ЗАЧЕМ ОТДЕЛЬНО. У сантехнических фидов нет размерных `param`: размер лежит только в названии («Ванна … 170x70»,
«Пенал … 35») и в тексте описания («Размер (Ш*В*Г): 700*875*340 мм»). Мебельные правила `dim_resolver` читают
`param`, их пороги и порядок осей для ванны или полотенцесушителя неверны. Вход — `dim_resolver.resolve(…, desc=…)`.

ОСИ (см): w — вдоль стены (у ванны — длина), d — от стены, h — высота, dia — диаметр.

ПРАВИЛА. Ничего не придумываем: нет числа — нет оси (дальше обычный карантин без размеров, ADR-0309). Значение вне
правдоподобных для типа пределов не берётся; неподписанная тройка с таким значением отбрасывается целиком — порядок
чисел в ней, значит, другой. Порядок источников: подписанное в описании → пара/тройка в названии → пара/тройка у слова
«Размер» в описании → одиночное число названия (только ванна, тумба, зеркало, пенал). Пара/тройка названия — это
конкретный вариант товара: подписанное в описании, расходящееся с ним больше чем на 15 %, — описание серии, не берётся.
"""
from __future__ import annotations

import html
import re

R_TOILET, R_BATH, R_VANITY, R_SINK = 'унитаз', 'ванна', 'тумба под раковину', 'раковина'
R_SHOWER, R_TOWEL, R_PENAL = 'душевая кабина', 'полотенцесушитель', 'пенал'
# НЕ «зеркало»: эта роль уже занята зеркалом гостиной/прихожей (её берёт сборщик комплектов, показ — плоскостью).
R_MIRROR = 'зеркало в ванную'
BATH_ROLES = (R_TOILET, R_BATH, R_VANITY, R_SINK, R_SHOWER, R_TOWEL, R_MIRROR, R_PENAL)

# Правдоподобные пределы, см: (мин, макс) по оси. `dia` — как `w`.
RANGES: dict[str, dict[str, tuple[float, float]]] = {
    R_TOILET: {'w': (25, 55), 'd': (40, 85), 'h': (20, 110)},
    R_BATH:   {'w': (90, 230), 'd': (50, 180), 'h': (30, 90)},
    R_VANITY: {'w': (25, 220), 'd': (18, 65), 'h': (15, 100)},
    R_SINK:   {'w': (22, 220), 'd': (18, 70), 'h': (5, 95)},
    R_SHOWER: {'w': (50, 200), 'd': (50, 200), 'h': (130, 250)},
    R_TOWEL:  {'w': (20, 120), 'd': (3, 40), 'h': (20, 200)},
    R_MIRROR: {'w': (25, 220), 'd': (1, 30), 'h': (30, 180)},
    R_PENAL:  {'w': (18, 70), 'd': (12, 60), 'h': (60, 220)},
}
# Одиночное число в названии = ширина (у ванны — длина). Остальным типам одно число ничего не говорит.
SINGLE_W = {R_BATH: (100, 200), R_VANITY: (30, 200), R_MIRROR: (30, 200), R_PENAL: (20, 70)}
# Полотенцесушители: «AxB» в названии = высота × ширина. Сверено с полями «Высота»/«Ширина» на страницах магазина
# (08.12). У прочих брендов порядок не установлен (у Terminus встречаются оба) — пара не берётся.
TOWEL_HW_BRANDS = re.compile(r'(?<![\w])(?:ника|двин|energy)(?![\w])', re.I)

_NUM = r'(\d{1,4}(?:[.,]\d{1,2})?)'
_X = r'\s*[xхXХ×*]\s*'
_UNIT = r'(?:\s*(см|мм|cm|mm)(?![а-яa-z]))?'
# пара/тройка: слева не буква/цифра/точка/дробь (артикулы «A890x…», «1.5x…»), справа не продолжение числа
_PAIR = re.compile(rf'(?<![\w.,/]){_NUM}{_UNIT}{_X}{_NUM}{_UNIT}(?:{_X}{_NUM}{_UNIT})?(?![\d.,]*\d)')
# «Ш36*Г55,4*В34,8 см»
_LETTERED = re.compile(rf'(?<![а-яa-z])([швгд])\s?{_NUM}{_UNIT}{_X}([швгд])\s?{_NUM}{_UNIT}(?:{_X}([швгд])\s?{_NUM}{_UNIT})?', re.I)
# «(Ш*В*Г): 700*875*340 мм»
_LEGEND = re.compile(rf'\(\s*([швгд]){_X}([швгд])(?:{_X}([швгд]))?\s*\)\s*[:\-—–]?\s*{_NUM}{_UNIT}{_X}{_NUM}{_UNIT}'
                     rf'(?:{_X}{_NUM}{_UNIT})?', re.I)
# «Ширина, мм: 577», «Длина - 170», «Высота: 220 см». Между словом и числом — только знаки и единица:
# «Высота поддона: 15» и «шириной 580 мм» сюда не попадают.
_WORD = re.compile(rf'(?<![а-я])(ширина|глубина|высота|длина|диаметр)(?:\s*,?\s*\(?\s*(см|мм)\s*\)?)?\s*[:\-—–=]?\s*{_NUM}{_UNIT}', re.I)
# слово «Размер(ы)»/«Габариты» перед неподписанной парой/тройкой описания
_SIZE_WORD = re.compile(r'(?:размер[ыа]?|габарит[ыа]?)(?:\s+(?:изделия|товара))?\s*(?:,\s*(см|мм))?\s*[:\-—–]?\s*$', re.I)
# одиночное число названия: отдельным словом; «50/С» можно, «35/80», «.35», «A890», «36W», «58 мм» — нет
_SINGLE = re.compile(r'(?<![\w.,/+\-№])(\d{2,3})(?:\s*(см))?(?=$|[\s,;()]|/(?!\d))(?!\s*(?:вт|w\b|мм|л\b|шт|ящ|двер|кг|мощн|град|°))', re.I)
_DIA = re.compile(rf'(?:диаметр(?:ом)?|(?<![\w])[dø⌀ф])\s*[:=]?\s*(\d{{2,3}}(?:[.,]\d)?){_UNIT}(?![\d\w])', re.I)


def flat_item(role: str, name: str) -> bool:
    """Плоский предмет роли, где другие объёмные: дверь/ограждение душа и зеркало без шкафа. Глубина кабин и
    зеркальных шкафов к ним не относится — типовую (`dim_prior`) не дописываем."""
    low = (name or '').lower()
    if role == R_SHOWER:
        return bool(re.search(r'двер|ограждени|перегородк', low)) and not re.search(r'кабин|уголок|бокс', low)
    return role == R_MIRROR and 'шкаф' not in low


def clean(text: str | None) -> str:
    """HTML-сущности (бывают двойные: «&amp;quot;»), теги и неразрывные пробелы."""
    t = html.unescape(html.unescape(text or ''))
    t = re.sub(r'<[^>]+>', ' ', t)
    return re.sub(r'\s+', ' ', t.replace('\xa0', ' ')).strip()


def _cm(raw: str, unit: str | None, mm: bool = False) -> float:
    v = float(raw.replace(',', '.'))
    u = (unit or '').lower()
    if u in ('мм', 'mm') or mm or (not u and v > 300):
        v /= 10
    return round(v, 1)


def _numbers(raws: list, units: list) -> list[float]:
    """Числа одной пары/тройки в см: единица у любого — общая; без единицы число от 300 делает всю группу мм."""
    unit = next((u for u in reversed(units) if u), None)
    mm = not unit and any(float(r.replace(',', '.')) >= 300 for r in raws)
    return [_cm(r, unit, mm) for r in raws]


def _ok(role: str, dim: str, v: float) -> bool:
    lo, hi = RANGES[role]['w' if dim == 'dia' else dim]
    return lo <= v <= hi


def _by_letters(role: str, letters: list[str], vals: list[float]) -> dict:
    """Подписанные буквами оси. Ш+Г — ширина и глубина; Д и Ш без Г: у унитаза Д — вглубь, у ванны Д — вдоль стены,
    у остальных первая названная горизонталь — вдоль стены."""
    m = dict(zip((c.lower() for c in letters), vals))
    out = {}
    if 'в' in m:
        out['h'] = m['в']
    flat = [c for c in (x.lower() for x in letters) if c != 'в']
    if role == R_BATH:
        if 'д' in m:
            out['w'] = m['д']
        if 'ш' in m:
            out['d' if 'д' in m else 'w'] = m['ш']      # «Г» у ванны — глубина чаши, не пятно
    elif 'ш' in m and 'г' in m:
        out['w'], out['d'] = m['ш'], m['г']
    elif 'ш' in m and 'д' in m:
        if role == R_TOILET:
            out['w'], out['d'] = m['ш'], m['д']
        else:
            out['w'], out['d'] = m[flat[0]], m[flat[1]]
    elif flat:
        out['d' if flat[0] == 'г' else 'w'] = m[flat[0]]
    return out


def _by_words(role: str, found: dict) -> dict:
    """Подписи словами («Длина», «Ширина», «Глубина», «Высота», «Диаметр») → оси типа."""
    length, width, depth = found.get('длина'), found.get('ширина'), found.get('глубина')
    out = {'h': found.get('высота')}
    if role == R_BATH:                      # «Глубина» у ванны — глубина чаши
        out['w'], out['d'] = length, width
    elif role == R_TOILET:                  # «Длина» унитаза — вглубь
        out['w'], out['d'] = width, length if length is not None else depth
    elif role in (R_SINK, R_SHOWER):
        if length is not None and width is not None:
            out['w'], out['d'] = length, width
        else:
            out['w'], out['d'] = width, depth
    else:
        out['w'], out['d'] = width, depth
    if role in (R_SINK, R_MIRROR) and found.get('диаметр') is not None and out.get('w') is None:
        out['dia'] = found['диаметр']
    if role == R_SINK and out.get('d') is not None and out['d'] == depth and out['d'] < 22:
        out['d'] = None                     # это глубина чаши
    return {k: v for k, v in out.items() if v is not None and _ok(role, k, v)}


def described(role: str, desc: str) -> dict:
    """Подписанное в описании: буквенная легенда и «Ш36*Г55» (согласованный набор), недостающее — словами."""
    out: dict[str, float] = {}
    for rx in (_LEGEND, _LETTERED):
        m = rx.search(desc)
        if not m:
            continue
        g = m.groups()
        if rx is _LEGEND:
            letters = [c for c in g[:3] if c]
            raws, units = [g[3], g[5], g[7]], [g[4], g[6], g[8]]
        else:
            letters = [c for c in (g[0], g[3], g[6]) if c]
            raws, units = [g[1], g[4], g[7]], [g[2], g[5], g[8]]
        raws = raws[:len(letters)]
        if any(r is None for r in raws):
            continue
        got = _by_letters(role, letters, _numbers(raws, units[:len(letters)]))
        out = {k: v for k, v in got.items() if _ok(role, k, v)}
        if out:
            break
    words: dict[str, float] = {}
    for m in _WORD.finditer(desc):
        name = m.group(1).lower()
        if name not in words:
            words[name] = _cm(m.group(3), m.group(4) or m.group(2))
    for k, v in _by_words(role, words).items():
        out.setdefault(k, v)
    return out


def _by_order(role: str, vals: list[float], name: str) -> dict:
    """Неподписанная пара/тройка → оси; {} — порядок не читается или значение вне пределов типа."""
    if role == R_TOWEL:
        if len(vals) != 2 or not TOWEL_HW_BRANDS.search(name):
            return {}
        out = {'h': vals[0], 'w': vals[1]}
    elif len(vals) == 3:
        if role == R_TOILET:                # унитаз всегда глубже, чем шире
            out = {'w': min(vals[:2]), 'd': max(vals[:2]), 'h': vals[2]}
        else:
            out = {'w': vals[0], 'd': vals[1], 'h': vals[2]}
    else:
        a, b = vals
        if role == R_TOILET:
            out = {'w': min(a, b), 'd': max(a, b)}
        elif role == R_MIRROR:
            out = {'w': a, 'h': b}
        elif role == R_SHOWER and b >= 180 > a:
            out = {'w': a, 'h': b}          # дверь/ограждение: «100x200»
        elif role == R_PENAL and b >= 100:
            out = {'w': a, 'h': b}
        else:
            out = {'w': a, 'd': b}
    return out if all(_ok(role, k, v) for k, v in out.items()) else {}


def grouped(role: str, text: str, name: str, need_word: bool) -> dict:
    """Первая пара/тройка текста, читаемая для типа. `need_word` (описание) — только сразу после «Размер»/«Габариты»;
    унитазу и раковине хватает и написанной единицы («609 x 442 мм»): у них в тексте речь об одном предмете, а у тумбы —
    ещё и о раковине сверху."""
    for m in _PAIR.finditer(text):
        word = _SIZE_WORD.search(text[max(0, m.start() - 40):m.start()]) if need_word else None
        if need_word and not word and not (role in (R_TOILET, R_SINK) and any(m.group(2, 4, 6))):
            continue
        g = m.groups()
        raws = [r for r in (g[0], g[2], g[4]) if r is not None]
        units = [g[1], g[3], g[5]]
        if word and word.group(1) and not any(units):
            units = [word.group(1)] * 3
        got = _by_order(role, _numbers(raws, units), name)
        if got:
            return got
    return {}


def single(role: str, name: str) -> float | None:
    """Одиночное число названия = ширина; два разных кандидата — не гадаем."""
    if role not in SINGLE_W:
        return None
    lo, hi = SINGLE_W[role]
    found = {float(m.group(1)) for m in _SINGLE.finditer(name) if lo <= float(m.group(1)) <= hi}
    return found.pop() if len(found) == 1 else None


def parse(name: str, desc: str | None, role: str):
    """→ (dims {w,d,h,len,dia → см|None}, evidence {ось: {raw,unit,source}}, сводка источников) — контракт `dim_resolver.resolve`."""
    name, desc = clean(name), clean(desc)
    dims: dict[str, float | None] = {'w': None, 'd': None, 'h': None, 'len': None, 'dia': None}
    evidence: dict[str, dict] = {}

    def take(got: dict, source: str) -> None:
        for k, v in got.items():
            if dims[k] is None and not (k == 'w' and dims['dia'] is not None) and not (k == 'dia' and dims['w'] is not None):
                dims[k] = v
                evidence[k] = {'raw': v, 'unit': 'cm', 'source': source}

    title = grouped(role, name, name, False)
    labeled = described(role, desc)

    def near(a: float, b: float) -> bool:
        return abs(a - b) <= 0.05 * b

    # те же два числа, но подписи описания ставят их наоборот («45*60» при «Ш60*Г45») — верим подписям
    if all(k in title and k in labeled for k in ('w', 'd')) and not near(title['w'], title['d']) \
            and near(title['w'], labeled['d']) and near(title['d'], labeled['w']):
        title = {}
    # раковина: «Длина 470 / Ширина 609» при «… 60» в названии — вдоль стены то, что названо числом
    if role == R_SINK and not title and labeled.get('w') and labeled.get('d') and labeled['w'] < labeled['d']:
        nums = [float(m.group(1)) for m in _SINGLE.finditer(name)]
        if any(abs(n - labeled['d']) <= 0.05 * n for n in nums):
            labeled['w'], labeled['d'] = labeled['d'], labeled['w']
    if title:
        labeled = {k: v for k, v in labeled.items() if k not in title or abs(v - title[k]) <= 0.15 * title[k]}
    one = None if title else single(role, name)
    if one is not None and 'w' in labeled and abs(labeled['w'] - one) > 0.15 * one:
        labeled = {}                        # описание про другой вариант серии
    take(labeled, 'desc-labeled')
    take(title, 'title-size')
    take(grouped(role, desc, name, True) if not title else {}, 'desc-size')
    if one is not None:
        take({'w': one}, 'title-single')
    if role in (R_SINK, R_MIRROR) and dims['w'] is None:
        m = _DIA.search(name) or _DIA.search(desc)
        if m:
            v = _cm(m.group(1), m.group(2))
            if _ok(role, 'dia', v) and (m.group(2) or role == R_MIRROR):
                take({'dia': v}, 'dia')
    counts: dict[str, int] = {}
    for e in evidence.values():
        counts[e['source']] = counts.get(e['source'], 0) + 1
    summary = ' '.join(f'{k}:{n}' for k, n in sorted(counts.items())) or None
    return dims, evidence, summary
