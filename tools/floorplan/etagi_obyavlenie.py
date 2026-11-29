"""Разбор страницы объявления etagi — КОПИЯ из сбора (срез С2 /try, rab5/try-S2, 29.11). Функции взяты БУКВА В БУКВУ (ast-сегменты), не переписаны:
  · parse_page, dlya_llm и помощники — из ~/remlab-logs/etazhi-walls/obyavlenie.py (sha256 753e65d51466);
  · parse_listing, addr_of, BLOCK_MAX, UA — из ~/remlab-logs/etazhi-walls/ru_collect_svezhie2h.py (sha256 cbe21519fa47);
  · is_blocked_bytes — признаки блока те же, что в is_blocked сбора (оба вида капчи, урок 1129), но по байтам, а не по файлу.
Почему копия: сбор лежит ВНЕ репозитория (на CI его нет), а тест на сохранённой странице должен идти в CI. Единый источник истины держит сторож расхождений:
tests/floorplan/test_try_ssylka.py::test_parser_same_as_sbor сверяет этот разбор с живым `obyavlenie.py` на сохранённых страницах (есть папка сбора — сверяет, на CI пропускает).
Менять разбор — ТОЛЬКО правкой исходника сбора и пересборкой этого файла: `python3 -I tools/floorplan/vendor_etagi.py tools/floorplan/etagi_obyavlenie.py` (на машине сбора), руками не править."""
import html as ihtml
import json  # noqa: F401  (нужен для совместимости копии)
import re

NUM = r'(\d+(?:[.,]\d+)?)'

WORDNUM = {'один': 1, 'одна': 1, 'одно': 1, 'два': 2, 'две': 2, 'три': 3, 'четыре': 4}

BLOCK_MAX = 60000

UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'

def is_blocked_bytes(head):
    """Страница-заглушка сайта: «Security check» ИЛИ русская капча «Проверка безопасности» (id=captcha-title); те же два признака, что в is_blocked сбора (урок 1129)."""
    return b'<title>Security check</title>' in head or b'id="captcha-title"' in head


def f2(s):
    return float(str(s).replace(',', '.').replace('\xa0', '').replace(' ', ''))


def strip_tags(s):
    s = re.sub(r'<svg.*?</svg>', '', s, flags=re.S)
    s = re.sub(r'<br\s*/?>', '\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    return ihtml.unescape(s).replace('\xa0', ' ')


PHONE = re.compile(r'(?:\+?\d[\d\-\s()]{8,}\d)')

DROP_LINE = re.compile(r'(звоните|звонит|whats\s*app|вацап|ватсап|telegram|телеграм|меня зовут|ваш (?:риелтор|риэлтор|агент|специалист)|тел[.:]|т\.\s*\d)', re.I)

def clean_text(lines):
    out = []
    for ln in lines:
        ln = ln.strip()
        if not ln or DROP_LINE.search(ln):
            continue
        ln = PHONE.sub('', ln)
        ln = re.sub(r'\S+@\S+', '', ln)
        ln = re.sub(r'https?://\S+|www\.\S+', '', ln)
        ln = re.sub(r'@\w+', '', ln)
        ln = ln.strip()
        if ln:
            out.append(ln)
    return out


def description_lines(h):
    i = h.find('data-testid="object_description"')
    if i < 0:
        return []
    seg = h[i:i + 30000]
    j = seg.find('class="tv2WS"')
    if j < 0:
        j = seg.find('Объявление изменено')
    seg = seg[j:] if j >= 0 else seg
    k = re.search(r'Подробнее о районе|id="characteristics"', seg)
    if k:
        seg = seg[:k.start()]
    lines = [strip_tags(m).strip() for m in re.findall(r'<div><span>(.*?)</span></div>', seg, flags=re.S)]
    if not lines:                                           # другая разметка: весь текст блока
        lines = [x.strip() for x in strip_tags(seg).split('\n')]
    return lines


def snippets(text, pat, n=3):
    out = []
    for m in re.finditer(pat, text, flags=re.I):
        a = max(text.rfind('\n', 0, m.start()), text.rfind('. ', 0, m.start()))
        b = text.find('\n', m.end())
        b = len(text) if b < 0 else b
        sn = text[a + 1:b].strip(' .-—')[:200]
        if sn and sn not in out:
            out.append(sn)
        if len(out) >= n:
            break
    return out


def parse_bathroom(text, chars):
    for k, v in chars.items():
        if 'санузел' in k.lower():
            return {'type': v, 'count': None, 'source': 'характеристики', 'text': [f'{k}: {v}']}
    t = text.lower()
    typ, cnt = None, None
    if re.search(r'раздельн\w*\s*(?:с[/\\]у|санузел|сан\.?\s*узел)|(?:санузел|с[/\\]у)\s*[-—:]?\s*раздельн', t):
        typ = 'раздельный'
    elif re.search(r'совмещ\w*\s*(?:с[/\\]у|санузел|сан\.?\s*узел)|(?:санузел|с[/\\]у)\s*[-—:]?\s*совмещ', t):
        typ = 'совмещённый'
    m = re.search(r'(\d|один|два|две|три)\s*(?:раздельн\w*\s*|совмещ\w*\s*)?(?:санузл\w*|с[/\\]у)', t)
    if m:
        cnt = int(m.group(1)) if m.group(1).isdigit() else WORDNUM.get(m.group(1))
    sn = snippets(text, r'санузел|санузл|с[/\\]у|сан\.?\s*узел|ванн')
    if typ is None:                                          # «Ванная комната совмещенная», «санузел: раздельный» — слово рядом в той же строке
        for x in sn:
            xl = x.lower()
            if re.search(r'совмещ', xl) and not re.search(r'раздельн', xl):
                typ = 'совмещённый'
            elif re.search(r'раздельн', xl) and not re.search(r'совмещ', xl):
                typ = 'раздельный'
            if typ:
                break
    if typ is None and cnt is None and not sn:
        return {'type': None, 'count': None, 'source': None, 'text': []}
    return {'type': typ, 'count': cnt, 'source': 'описание', 'text': sn}


def parse_balcony(text, chars):
    b = {'balcony': None, 'loggia': None, 'count': None, 'source': None, 'text': []}
    for k, v in chars.items():
        if re.search(r'балкон|лоджи', k, re.I):
            b['text'].append(f'{k}: {v}')
            b['source'] = 'характеристики'
    t = text.lower()
    nb = re.search(r'(\d|один|одним|два|две|три)\s*(?:больш\w+\s*)?(балкон\w*)', t)
    nl = re.search(r'(\d|один|одна|одной|два|две|три)\s*(?:больш\w+\s*|застеклённ\w+\s*|остеклённ\w+\s*)?(лоджи\w*)', t)
    has_b = re.search(r'балкон', t) and not re.search(r'без\s+балкон|нет\s+балкон', t)
    has_l = re.search(r'лоджи', t) and not re.search(r'без\s+лоджи|нет\s+лоджи', t)

    def num(m):
        g = m.group(1)
        return int(g) if g.isdigit() else {'один': 1, 'одним': 1, 'два': 2, 'две': 2, 'три': 3, 'одна': 1, 'одной': 1}.get(g)
    if has_b:
        b['balcony'] = num(nb) if nb and num(nb) else 1
    if has_l:
        b['loggia'] = num(nl) if nl and num(nl) else 1
    if b['balcony'] is not None or b['loggia'] is not None:
        b['count'] = (b['balcony'] or 0) + (b['loggia'] or 0)
        if b['source'] is None:
            b['source'] = 'описание'
        b['text'] += snippets(text, r'балкон|лоджи')
    return b


CTRL = re.compile('[\x00-\x08\x0b-\x1f\x7f-\x9f]')


def strip_ctrl(h):
    """T-sbor-x00: сайт вставляет \\x00 (и теоретически другие управляющие) в слова описания случайно при каждом запросе — защита от копирования.
    Убираем ДО разбора полей, иначе «сан\\x00узел» не находится регулярками. \\xa0 и обычные пробелы не трогаем."""
    return CTRL.sub('', h)


def parse_page(h, listing):
    h = strip_ctrl(h)
    h = h.replace('\\u002F', '/')
    chars = {}
    i = h.find('id="characteristics"')
    if i >= 0:
        seg = h[i:i + 40000]
        j = seg.find('</ul>')
        for lab, val in re.findall(r'<span class="[^"]*">([^<]{2,60})</span><span class="[^"]*"><span class="[^"]*">([^<]{0,120})</span>', seg[:j if j > 0 else None]):
            chars[ihtml.unescape(lab).strip()] = ihtml.unescape(val).replace('\xa0', ' ').strip()
    if not chars:                                            # страница ЖК/застройщика (новостройки), а не объявления: данных квартиры на ней нет
        ob = {'source': 'страница ЖК (не объявление): данных квартиры нет, взяты поля listing.json', 'tip': 'zhk-stranitsa', 'fetched_at': None,
              'harakteristiki': {}, 'total_area': listing.get('square_total'), 'kitchen_area': None, 'living_area': None, 'living_area_source': None,
              'ceiling_height': None, 'bathroom': {'type': None, 'count': None, 'source': None, 'text': []},
              'balcony': {'balcony': None, 'loggia': None, 'count': None, 'source': None, 'text': []}, 'rooms_areas': {}, 'kitchen_area_description': None,
              'floor': listing.get('floor'), 'floors': listing.get('floors'), 'rooms_text': 'студия' if listing.get('studio') else None, 'description': ''}
        ob['dlya_llm'] = dlya_llm(ob, listing)
        return ob
    lines = clean_text(description_lines(h))
    text = '\n'.join(lines)
    ob = {'source': 'etagi-объявление (HTML страницы + текст описания)', 'fetched_at': None, 'harakteristiki': chars}

    def pick(*keys):
        for k, v in chars.items():
            if any(x in k.lower() for x in keys):
                return v
        return None
    ta = pick('общая площадь')
    ob['total_area'] = f2(re.search(NUM, ta).group(1)) if ta and re.search(NUM, ta) else None
    ka = pick('площадь кухни')
    ob['kitchen_area'] = f2(re.search(NUM, ka).group(1)) if ka and re.search(NUM, ka) else None
    la = pick('жилая площадь')
    living = f2(re.search(NUM, la).group(1)) if la and re.search(NUM, la) else None
    lsrc = 'характеристики' if living is not None else None
    if living is None:
        m = re.search(r'жил\w*\s+площад\w*\s*[-—:]?\s*' + NUM, text, flags=re.I)
        if m:
            living, lsrc = f2(m.group(1)), 'описание'
    ob['living_area'] = living
    ob['living_area_source'] = lsrc
    ob['repair'] = pick('ремонт')
    yr = pick('год постройки')
    ob['year'] = int(re.search(r'\d{4}', yr).group()) if yr and re.search(r'\d{4}', yr) else None
    fl = pick('этаж/этажность')
    m = re.search(r'(\d+)\s*/\s*(\d+)', fl or '')
    ob['floor'], ob['floors'] = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    ob['walls'] = pick('стены')
    ob['ceiling_height'] = None
    ch = pick('высота потолк')
    if ch and re.search(NUM, ch):
        ob['ceiling_height'] = {'m': f2(re.search(NUM, ch).group(1)), 'source': 'характеристики'}
    else:
        m = re.search(r'(?:высот\w*\s+потолк\w*|потолк\w*)\s*[-—:]?\s*(?:до|от|около)?\s*' + NUM + r'\s*(?:м\b|метр)', text, flags=re.I)
        if m and 2.0 <= f2(m.group(1)) <= 6.0:
            ob['ceiling_height'] = {'m': f2(m.group(1)), 'source': 'описание'}
    ob['bathroom'] = parse_bathroom(text, chars)
    ob['balcony'] = parse_balcony(text, chars)
    ra = {}
    unit = r'(?:м²|м2|кв\.?\s*м\.?|квадратн\w*\s*метр\w*)'
    names = r'(кухня-гостиная|кухня-студия|кухня|гостиная|спальня|детская|прихожая|холл|коридор|кабинет|гардеробная|кладовая|санузел|ванная|лоджия|балкон|комната)'
    for m in re.finditer(names + r'\w*[\s:—\-]{0,6}(?:площадью|площадь|около|более|от)?[\s:—\-]{0,6}' + NUM + r'\s*' + unit, text, flags=re.I):
        nm = m.group(1).lower()
        ra.setdefault(nm, f2(m.group(2)))                    # первое упоминание комнаты с площадью (в тексте их может быть несколько — берём первое)
    ob['rooms_areas'] = ra
    m = re.search(r'кухн\w*[^.\n]{0,40}?' + NUM + r'\s*(?:м²|м2|кв\.?\s*м)', text, flags=re.I)
    ob['kitchen_area_description'] = f2(m.group(1)) if m else None      # если расходится с характеристиками — видно по двум полям
    # шапка: комнатность, цена, район, адрес
    head = re.sub(r'<svg.*?</svg>', '', h, flags=re.S)
    m = re.search(r'(\d)-комн\.?\s*квартира|Студия|(\d)\s*к\b', head)
    ob['rooms_text'] = m.group(0) if m else None
    m = re.search(r'>(\d[\d\s\xa0]{3,})\s*</span>\s*(?:<!--.*?-->)?\s*<span[^>]*>\s*руб', head)
    flat = re.sub(r'\|+', '|', re.sub(r'<[^>]+>', '|', re.sub(r'<!--.*?-->', '', head)))
    pr = re.findall(r'(\d{1,3}(?:[ \xa0]\d{3})+)[\s|]*руб\.', flat)
    ob['price_rub'] = int(re.sub(r'\D', '', pr[0])) if pr else None
    m = re.search(r'(\d{1,3}(?:[ \xa0]\d{3})+)[\s|]*руб\.[\s|]*/[\s|]*м', flat)
    ob['price_m2'] = int(re.sub(r'\D', '', m.group(1))) if m else None
    m = re.search(r'Подробнее о районе\s*(?:<!--.*?-->)?\s*([^<]{2,40})<', head)
    ob['district'] = ihtml.unescape(m.group(1)).strip() if m else None
    ob['address'] = (listing.get('title') or '').split(',', 3)[-1].strip() or None
    ob['description'] = text
    ob['dlya_llm'] = dlya_llm(ob, listing)
    return ob


def dlya_llm(ob, listing):
    """Готовая строка для нейросети: ТОЛЬКО числа и признаки (общая, жилая, кухня, комнаты, санузел, балкон/лоджия, потолки). Без адреса, цены, района, описания. р.1 и р.5 берут её, сами не собирают."""
    def n(x):
        return ('%g' % x).replace('.', ',')
    parts = []
    rooms = listing.get('rooms')
    if isinstance(rooms, (int, float)) and rooms:
        parts.append('комнат %d' % rooms)
    elif listing.get('studio') or rooms == 0:
        parts.append('комнат студия')
    elif ob.get('rooms_text'):
        parts.append('комнат ' + ('студия' if 'туди' in ob['rooms_text'] else ob['rooms_text'].rstrip('к').strip()))
    if ob.get('total_area'):
        parts.append('общая %s м²' % n(ob['total_area']))
    if ob.get('living_area'):
        parts.append('жилая %s м²' % n(ob['living_area']))
    if ob.get('kitchen_area'):
        parts.append('кухня %s м²' % n(ob['kitchen_area']))
    ra = {k: v for k, v in ob.get('rooms_areas', {}).items() if k not in ('кухня', 'санузел', 'ванная', 'лоджия', 'балкон')}
    if ra:
        parts.append('помещения: ' + ', '.join('%s %s м²' % (k, n(v)) for k, v in ra.items()))
    bt = ob.get('bathroom') or {}
    if bt.get('type') or bt.get('count'):
        parts.append('санузел ' + ' '.join(x for x in (bt.get('type'), ('×%d' % bt['count']) if bt.get('count') else None) if x))
    bc = ob.get('balcony') or {}
    if bc.get('balcony'):
        parts.append('балкон %d' % bc['balcony'])
    if bc.get('loggia'):
        parts.append('лоджия %d' % bc['loggia'])
    ch = ob.get('ceiling_height')
    if ch:
        parts.append('потолки %s м' % n(ch['m']))
    return '; '.join(parts)


def parse_listing(html):
    t = html
    d = {}
    m = re.search(r'<title>(.*?)</title>', t)
    d['title'] = m.group(1) if m else None
    for k in ('square_total', 'square', 'square_living', 'square_kitchen', 'rooms', 'floor', 'floors', 'studio'):
        m = re.search(r'"%s":("?[\d.]+"?|true|false|null)' % k, t)
        d[k] = m.group(1).strip('"') if m else None
    m = re.search(r'"newcomplex":(null|\d+|"[^"]*")', t)
    d['newcomplex'] = m.group(1) if m else None
    m = re.search(r'"layouts":\[(.*?)\]\}', t)
    lay = re.findall(r'"fname":"(https?://[^"]+)","size":\{"width":(\d+),"height":(\d+)', m.group(1)) if m else []
    d['layouts'] = [{'url': u, 'w': int(w), 'h': int(h)} for u, w, h in lay]
    d['room_areas_text'] = re.findall(r'(?:Комната|Кухня|Спальня|Гостиная|Санузел|Ванная|Прихожая|Коридор)[^<"]{0,20}?\d+[.,]?\d*\s*м', t)[:12]
    return d


def addr_of(title):
    m = re.search(r'этаж,\s*(.*?)(?:,\s*(?:квартира|студия|комната|апартаменты).*)?$', title or '')
    return (m.group(1) if m else (title or '')).strip().lower()
