"""Размер торшера с САЙТА ПРОИЗВОДИТЕЛЯ по артикулу — в копию `products` (владелец/директор ❓73, 25.12; Z60).

ЗАЧЕМ. У торшеров tvoydom (чужие марки: Citilux, Arte Lamp…) в базе стоят размеры «по приору» — отбор их не берёт, на странице tvoydom числа без единицы. Но у производителя на странице
товара по артикулу размер записан с единицей («Высота, мм 1640 мм», «Диаметр, мм 420 мм»). Это настоящий явный размер, как «см» на странице магазина (`razmer_yavnyj.py`), только в мм: пересчёт ÷10 точный.
Подключены: Citilux (`citilux.ru/store/<артикул>/`, «Высота, мм 1640 мм»), Arte Lamp (адрес из карты сайта `sitemap-shop-1.xml`, блок «Размеры и вес», «Высота 1700 мм») и Divinare
(`divinare.ru/catalog/torsheryi/napolnyie/<артикул без «/»>`, блок «Габариты светильника», «Диаметр 23 см»). Vitaluce: карточки есть (vitaluce.ru/__torsheri/), но размеров на них нет ни у одной (проверка r11) — источника нет; De Markt: официальный сайт не открывается (demarkt.ru не находится, demarkt.com 403), честного источника нет — оба бренда не подключены. Новый бренд — одна запись в `ISTOCHNIKI` и тесты;
нет записи — «нет источника для бренда». Блок размеров обрезается до «… коробки»/«Вес»: упаковка не читается.

ПРАВИЛА (без номеров товаров).
  • Страница — только свой товар: адрес `<сайт>/<артикул>/`, после переходов путь тот же, артикул есть в тексте страницы; иначе отказ.
  • Только свой блок характеристик (у Citilux — от «Характеристики» до «Артикул: <артикул>»): блоки «похожие», описание и вкладки ниже не читаются, нет блока — отказ.
  • Берём строки характеристик вида «Высота, мм 1640 мм» (подпись оси, единица, число, та же единица). «Высота упаковки», «Высота светильника 1,64м» в тексте — не берём. Первая запись на оси,
    нули («Ширина — 0 мм» = нет) не считаются. Единицы мм и см; разные единицы в одной строке — отказ.
  • Торшер: высота обязательна. Горизонталь: только «Диаметр» → Ш = Г = диаметр; нет диаметра, но есть две из «Ширина/Длина/Глубина» → большая = ширина, меньшая = глубина (как консоль, ❓67);
    диаметр вместе с шириной/длиной — неоднозначно, отказ; одна горизонталь без диаметра — отказ.
  • Не пишем: уже настоящие размеры (`scrape`/`manual`), вне правдоподобия роли (`kopiya_razmerov.pravdopodobno`). Пишем ТОЛЬКО в копию `products_kopiya_*`
    (`kopiya_razmerov.dopisat`: `bylo` один раз, md5 живой `products` до/после); адрес страницы производителя — в `dims_evidence.url`, число из страницы — в `basis`.
Чистые функции не знают ни базы, ни сети — их проверяет `tests/test_razmer_izgotovitelya.py`.
Z142 (26.12, владелец ❓392 «автоматом»): типы — реестр `TIPY` (роль → сборка Ш×Г×В; сейчас торшер) и `tipy` у бренда; вместо списка — `--sam` (кандидатов находит шаг: в наличии, роль подключена, размер не настоящий);
каждая записанная ось получает `istochnik: 'izgotovitel'` в dims_evidence (+ `basis`, `url`, `checked`). Перенос копии в рабочий каталог — `perenos_razmerov.py`.
Z142 (26.12, директор «подключи тип»): ДИВАНЫ divan.ru — производитель и магазин в одном. Карточка находится по ссылке товара каталога (`url`: партнёрская `…goto=` → `https://www.divan.ru/product/<slug>`; другой сайт — отказ),
читается только строка «Размеры: Длина A см х Ширина|Глубина B см х Высота C см» (не «Спальное место», не «Посадочное место», не «В разложенном виде»); Ш = Длина, Г = Ширина или Глубина, В = Высота (оси каталога). Сверка с каталогом (`sverka`):
по любой оси расхождение больше 20 % — «конфликт» в отчёт, каталог не трогаем; в пределах — пишем с основанием «карточка производителя», ссылкой и датой (проба 30 карточек: 28 из 28 размеров равны каталогу, то есть запись добавляет источник, а не меняет число).
Запуск (pakardev): python -m tools.scout.konveyer.razmer_izgotovitelya <msid.json: ["магазин_id", …] | --sam> <папка вывода> [--tablica products_kopiya_1223] [--zapisat]
Без --zapisat — сухой прогон: читает базу и страницы производителя (не чаще 1 запроса в секунду), ничего не пишет."""
from __future__ import annotations

import collections
import datetime
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request

from tools.scout.konveyer import kopiya_razmerov as K

TIP = 'торшер'
NASTOYASHCHIE = ('scrape', 'manual')
KTO = 'Z60 ❓73/❓74'
KOGDA = datetime.date.today().isoformat()      # день записи, не зашитая дата
MM = {'мм': 0.1, 'см': 1.0}
OSI_RU = ('Высота', 'Диаметр', 'Ширина', 'Длина', 'Глубина')
# «Высота, мм 1 640 мм»: подпись оси, запятая, единица, число (пробелы тысяч, запятая-десятичная), та же единица
_STROKA = re.compile(r'(' + '|'.join(OSI_RU) + r')\s*,\s*(мм|см)\s*([0-9][0-9\s.,]*?)\s*(мм|см)(?![а-яa-z])')


def artikul_citilux(nazvanie: str) -> str:
    """Артикул Citilux из названия (CL402933, cl804011, CL402923T) в нижнем регистре; нет — ''."""
    m = re.search(r'(?<![A-Za-z0-9])CL\d{3,}[A-Za-z0-9]*', nazvanie or '', re.I)
    return m.group(0).lower() if m else ''


def blok_citilux(tekst: str, artikul: str) -> str:
    """Свой блок характеристик страницы Citilux: от последнего «Характеристики» до первой строки «Артикул: <артикул>» (дальше — описание, вкладки, чужие товары). Нет границ — ''."""
    i = tekst.lower().find('артикул: ' + artikul)
    seg = tekst[:i] if i >= 0 else ''
    j = seg.rfind('Характеристики')
    return seg[j:] if j >= 0 else ''


# Формы строк размера: «zap» — «Высота, мм 1640 мм» (Citilux); «bez» — «Высота 1700 мм», «Диаметр 23 см» (Arte Lamp, Divinare). Упаковка («Высота коробки …») ни в одну форму не попадает.
_STROKA_BEZ = re.compile(r'(' + '|'.join(OSI_RU) + r')\s+([0-9][0-9.,]*)\s*(мм|см)(?![а-яa-z])')
_KONEC_BLOKA = re.compile(r'(?:Длина|Ширина|Высота|Глубина)\s+коробки|Вес\b')
_KARTA_ARTE: dict = {}                    # {артикул нижним регистром: адрес товара}; наполняет `karta_artelamp()` из sitemap-shop-1.xml (категория в пути разная)


def artikul_arte(nazvanie: str) -> str:
    """Артикул Arte Lamp (A5822PN-1SS, a2589pn-1ss) из названия в нижнем регистре; нет — ''."""
    m = re.search(r'(?<![A-Za-z0-9])A\d{3,4}[A-Z]{1,3}-[A-Z0-9]+(?:-[A-Z0-9]+)*', nazvanie or '', re.I)
    return m.group(0).lower() if m else ''


def artikul_divinare(nazvanie: str) -> str:
    """Артикул Divinare («1243/06 pn-45», «2622/06 PN-8») из названия в нижнем регистре, пробел один; нет — ''."""
    m = re.search(r'(?<![0-9/])\d{4}/\d{2}\s+[A-Za-z]{1,3}-\d+', nazvanie or '')
    return re.sub(r'\s+', ' ', m.group(0)).lower() if m else ''


def slug_divinare(artikul: str) -> str:
    """Конец адреса Divinare: «1243/06 pn-45» → «124306-pn-45»."""
    return re.sub(r'\s+', '-', (artikul or '').replace('/', '')).lower()


def blok_po_zagolovku(tekst: str, zagolovok: str) -> str:
    """Свой блок размеров: от заголовка (первого, за которым сразу строка оси с числом) до «… коробки» или «Вес»; упаковка и вес не читаются. Нет такого заголовка — ''."""
    for m in re.finditer(re.escape(zagolovok), tekst or ''):
        konec = m.end()
        if re.match(r'\s*(?:' + '|'.join(OSI_RU) + r')\s+[0-9]', tekst[konec:konec + 30]):
            k = _KONEC_BLOKA.search(tekst, konec)
            return tekst[m.start():k.start() if k else len(tekst)]
    return ''


def blok_arte(tekst: str, artikul: str) -> str:
    return blok_po_zagolovku(tekst, 'Размеры и вес') if artikul in (tekst or '').lower() else ''


def blok_divinare(tekst: str, artikul: str) -> str:
    return blok_po_zagolovku(tekst, 'Габариты светильника') if artikul in (tekst or '').lower() else ''


TIP_DIVAN = 'диван'
_OSI_DIVAN = re.compile(r'(Длина|Ширина|Глубина|Высота)\s+([0-9][0-9.,]*)\s*см(?![а-яa-z])')
_BLOK_DIVAN = re.compile(r'Размеры:\s*((?:Длина|Ширина|Глубина|Высота)\s+[0-9][0-9.,]*\s*см(?:\s*[хxX×]\s*(?:Длина|Ширина|Глубина|Высота)\s+[0-9][0-9.,]*\s*см){1,2})')
PORIG_SVERKI = 0.20                    # каталог (фид) и карточка расходятся по любой оси больше 20 % — конфликт, не пишем (бриф Z142 п.4)


def adres_divanru(url: str) -> str:
    """Карточка divan.ru по ссылке товара каталога: прямая `divan.ru/product/<slug>` или партнёрская (`…goto=<карточка>`); чужой сайт, не товар, не https — ''."""
    u = urllib.parse.urlparse(url or '')
    if u.netloc.endswith('gdeslon.ru'):
        g = urllib.parse.parse_qs(u.query).get('goto', [''])[0]
        u = urllib.parse.urlparse(g)
    if u.scheme != 'https' or not (u.netloc == 'divan.ru' or u.netloc == 'www.divan.ru'):
        return ''
    p = u.path.rstrip('/').split('/')
    if len(p) != 3 or p[1] != 'product' or not re.fullmatch(r'[a-z0-9-]{3,120}', p[2]):
        return ''
    return 'https://www.divan.ru/product/' + p[2]


def artikul_divanru(url: str) -> str:
    return adres_divanru(url).rsplit('/', 1)[-1]


def svoya_divanru(final_url: str, razmetka: str, artikul: str, slug: str = '') -> bool:
    """Страница именно этого дивана: после переходов путь `/product/<slug>`; в тексте есть «Размеры:» (иначе каталог, поиск, 404-заглушка)."""
    u = urllib.parse.urlparse(final_url or '')
    return bool(artikul) and u.netloc in ('divan.ru', 'www.divan.ru') and u.path.rstrip('/').lower() == '/product/' + artikul and bool(_BLOK_DIVAN.search(tekst_stranicy(razmetka)))


def blok_divanru(tekst: str, artikul: str) -> str:
    """Строка «Размеры: Длина A см х Ширина|Глубина B см х Высота C см» — только она (не «Спальное место», «Посадочное место», «В разложенном виде»)."""
    m = _BLOK_DIVAN.search(tekst or '')
    return m.group(1) if m else ''


def karta_artelamp() -> dict:
    """{артикул: адрес} торшеров из карты сайта arte-lamp.ru (читается один раз за запуск)."""
    if not _KARTA_ARTE:
        _f, x = _fetch('https://arte-lamp.ru/sitemap-shop-1.xml', 6000000)
        for u in re.findall(r'<loc>([^<]+)</loc>', x):
            if '/torshery/' in u:
                _KARTA_ARTE[u.rstrip('/').rsplit('/', 1)[-1].lower()] = u
    return _KARTA_ARTE


ISTOCHNIKI = {
    'citilux': dict(imya='Citilux', artikul=artikul_citilux, adres=lambda a: f'https://citilux.ru/store/{a}/', blok=blok_citilux, forma='zap', slug=lambda a: a),
    'arte lamp': dict(imya='Arte Lamp', artikul=artikul_arte, adres=lambda a: karta_artelamp().get(a, ''), blok=blok_arte, forma='bez', slug=lambda a: a),
    'divinare': dict(imya='Divinare', artikul=artikul_divinare, adres=lambda a: 'https://divinare.ru/catalog/torsheryi/napolnyie/' + slug_divinare(a), blok=blok_divinare, forma='bez', slug=slug_divinare),
    # divan.ru — производитель и магазин в одном: карточка на его сайте; товар находим по ссылке каталога (`url`), а не по артикулу в названии (Z142, 26.12, директор: «подключи тип»).
    # `sverka`: размер фида (`param:3`) и карточка расходятся > 20 % по оси — конфликт, не пишем; совпали — пишем с основанием «карточка производителя» и ссылкой.
    'divan.ru': dict(imya='divan.ru', artikul=lambda n: '', adres=lambda a: '', adres_iz_url=adres_divanru, artikul_iz_url=artikul_divanru, svoya=svoya_divanru,
                     blok=blok_divanru, forma='divan', slug=lambda a: a, tipy=(TIP_DIVAN,), sverka=True),
}


for _v in ISTOCHNIKI.values():
    _v.setdefault('tipy', (TIP,))      # какие роли обслуживает источник; новый тип — своя запись в `TIPY` и `tipy` у бренда (Z142)

METKA = 'izgotovitel'                  # `istochnik` в dims_evidence по каждой оси: размер с сайта производителя (Z142, «автоматом»)


def istochnik(nazvanie: str):
    """→ (ключ, описание) источника по бренду в названии; бренда нет в `ISTOCHNIKI` — (None, None)."""
    n = (nazvanie or '').lower()
    for k, v in ISTOCHNIKI.items():
        if v['imya'].lower() in n:
            return k, v
    return None, None


def tekst_stranicy(razmetka: str) -> str:
    """Видимый текст страницы: без скриптов и стилей, теги вырезаны, пробелы свёрнуты (неразрывный тоже)."""
    t = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', razmetka or '', flags=re.S | re.I)
    t = html.unescape(re.sub(r'<[^>]+>', ' ', t))
    return re.sub(r'\s+', ' ', t.replace('\xa0', ' ')).strip()


def razmery_stranicy(tekst: str, forma: str = 'zap') -> dict:
    """→ {ось: (см, строка как на странице)} по первой записи оси; нули и разные единицы в строке не берём. Строка — для основания записи."""
    out: dict = {}
    if forma == 'divan':
        zapisi = [(m.group(1), 'см', m.group(2), 'см', f'{m.group(1)} {m.group(2)} см') for m in _OSI_DIVAN.finditer(tekst or '')]
    elif forma == 'bez':
        zapisi = [(m.group(1), m.group(3), m.group(2), m.group(3), f'{m.group(1)} {m.group(2)} {m.group(3)}') for m in _STROKA_BEZ.finditer(tekst or '')]
    else:
        zapisi = [(m.group(1), m.group(2), m.group(3), m.group(4), f'{m.group(1)}, {m.group(2)} {m.group(3).strip()} {m.group(4)}') for m in _STROKA.finditer(tekst or '')]
    for os_, e1, chislo, e2, stroka in zapisi:
        if os_ in out or e1 != e2:
            continue
        try:
            x = float(chislo.replace(' ', '').replace(',', '.'))
        except ValueError:
            continue
        if x > 0:
            out[os_] = (round(x * MM[e1], 1), stroka)
    return out


def tri_osi(r: dict) -> tuple:
    """→ ((Ш, Г, В) | None, причина) для торшера по `razmery_stranicy`."""
    if 'Высота' not in r:
        return None, 'нет высоты на странице производителя'
    v = r['Высота'][0]
    gor = {k: r[k][0] for k in ('Ширина', 'Длина', 'Глубина') if k in r}
    if 'Диаметр' in r and gor:
        return None, 'неоднозначно: диаметр вместе с шириной/длиной/глубиной'
    if 'Диаметр' in r:
        d = r['Диаметр'][0]
        return (d, d, v), 'явный'
    if len(gor) >= 2:
        a = sorted(gor.values(), reverse=True)
        return (a[0], a[1], v), 'явный'
    return None, 'одна горизонталь без диаметра' if gor else 'нет диаметра и ширины/длины'


def tri_osi_divan(r: dict) -> tuple:
    """→ ((Ш, Г, В) | None, причина) для дивана: Длина → ширина (как в каталоге), «Ширина» или «Глубина» → глубина, Высота; нужны все три, обе «Ширина» и «Глубина» вместе — неоднозначно."""
    if 'Длина' not in r or 'Высота' not in r:
        return None, 'нет длины или высоты в строке «Размеры»'
    if 'Ширина' in r and 'Глубина' in r:
        return None, 'неоднозначно: и ширина, и глубина в строке «Размеры»'
    g = r.get('Ширина') or r.get('Глубина')
    if not g:
        return None, 'нет ширины/глубины в строке «Размеры»'
    return (r['Длина'][0], g[0], r['Высота'][0]), 'явный'


TIPY = {TIP: tri_osi, TIP_DIVAN: tri_osi_divan}                # роль → как из строк страницы собрать (Ш, Г, В); одно место, куда добавляют новый тип (Z142)


def stranica_svoya(final_url: str, razmetka: str, artikul: str, slug: str = '') -> bool:
    """Страница именно этого товара: путь после переходов оканчивается артикулом (`slug` — как он записан в адресе, по умолчанию сам артикул) и артикул есть в тексте (иначе поиск/каталог/чужой товар)."""
    put = urllib.parse.urlparse(final_url or '').path.rstrip('/').lower()
    return bool(artikul) and put.endswith('/' + (slug or artikul)) and artikul in tekst_stranicy(razmetka).lower()


def osnovanie(r: dict, adres: str) -> str:
    """Основание записи (`basis` в `dims_evidence`): откуда и какие строки; адрес страницы уходит в `url`."""
    return 'габарит по карточке производителя, оси как указано на странице (мм÷10, см как есть): ' + '; '.join(r[k][1] for k in OSI_RU if k in r)


def raskhozhdenie(bylo, tro) -> float:
    """Наибольшее относительное расхождение по осям каталога `bylo` и карточки `tro` (доля от большего); нуль в каталоге — осей для сверки нет, 0."""
    if not bylo or not all(x and x > 0 for x in bylo):
        return 0.0
    return max(abs(a - b) / max(a, b) for a, b in zip(bylo, tro))


def reshenie(nazvanie: str, rol: str, ds: str, final_url: str, razmetka: str, url: str = '', bylo=None) -> tuple:
    """→ ((Ш, Г, В) | None, причина, строки-основание|''). Не пишем: роль не подключена, уже настоящие размеры, бренда нет, страница чужая, размер не явный, вне правдоподобия,
    у источника со сверкой (`sverka`, divan.ru) — расхождение с размером каталога `bylo` больше 20 % по любой оси («конфликт»: отчёт, каталог не трогаем). `url` — ссылка товара каталога
    (источники, которые находят карточку по ней, а не по артикулу в названии)."""
    if (rol or '') not in TIPY:
        return None, f'роль «{rol}» не подключена (' + ', '.join(TIPY) + ')', ''
    if any(s in (ds or '') for s in NASTOYASHCHIE):
        return None, 'уже настоящие размеры (' + ds + ')', ''
    k, ist = istochnik(nazvanie)
    if not ist:
        return None, 'нет источника для бренда', ''
    if rol not in ist['tipy']:
        return None, f'бренд {ist["imya"]} не подключён для роли «{rol}»', ''
    if 'artikul_iz_url' in ist:
        art = ist['artikul_iz_url'](url)
        if not art:
            return None, 'нет карточки производителя по ссылке товара', ''
    else:
        art = ist['artikul'](nazvanie)
        if not art:
            return None, 'нет артикула в названии', ''
    if not ist.get('svoya', stranica_svoya)(final_url, razmetka, art, ist['slug'](art)):
        return None, 'страница не этого товара (нет страницы или ушла в каталог)', ''
    blok = ist['blok'](tekst_stranicy(razmetka), art)
    if not blok:
        return None, 'нет блока характеристик товара на странице', ''
    r = razmery_stranicy(blok, ist['forma'])
    tro, prichina = TIPY[rol](r)
    if not tro:
        return None, prichina, ''
    if not K.pravdopodobno(rol, *tro):
        return None, 'вне правдоподобия роли ' + rol, ''
    if ist.get('sverka'):
        d = raskhozhdenie(bylo, tro)
        if d > PORIG_SVERKI:
            return None, 'конфликт: карточка %g×%g×%g, каталог %g×%g×%g, расхождение %.0f %%' % (*tro, *bylo, d * 100), ''
    return tro, 'явный', osnovanie(r, final_url)


def svodka(itogi: list) -> collections.Counter:
    c: collections.Counter = collections.Counter()
    for _m, tro, prichina, _o in itogi:
        c['всего'] += 1
        c['записать' if tro else prichina.split(':')[0].split(' (')[0]] += 1
    return c


def _fetch(url: str, predel: int = 900000) -> tuple:
    """→ (адрес после переходов, разметка); сбой — ('', '')."""
    time.sleep(1.0)
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'remlab-catalog/1.0 (size-check)'}), timeout=40)
        return r.geturl(), r.read(predel).decode('utf-8', 'replace')
    except Exception:  # noqa: BLE001 — сеть: товар остаётся без размера, причина «страница не этого товара»
        return '', ''


def sql_kandidatov(tab: str) -> str:
    """Кандидаты «автоматом»: в наличии, роль подключена, размер не настоящий (не scrape/manual) — по таблице-копии `tab`."""
    roli = ','.join(K.q(r) for r in TIPY)
    return (f"select shop_mid||'_'||external_id, regexp_replace(name,'[[:space:]]+',' ','g'), coalesce(cat_role,'') from {tab} "
            f"where in_stock and cat_role in ({roli}) and coalesce(dims_source,'') !~ '({'|'.join(NASTOYASHCHIE)})' order by 1")


def kandidaty(vyvod: str) -> list:
    """→ msid кандидатов: бренд есть в `ISTOCHNIKI` и роль в его `tipy` (остальные не гоняем по сети впустую)."""
    out = []
    for ln in vyvod.splitlines():
        m, name, rol = ln.split('\t')
        _k, ist = istochnik(name)
        if ist and rol in ist['tipy']:
            out.append(m)
    return out


def main(argv: list) -> int:
    out = argv[1]
    tab = argv[argv.index('--tablica') + 1] if '--tablica' in argv else K.TABLICA
    if not tab.startswith('products_kopiya_'):      # живая `products` — только директор после pg_dump; даже сухой прогон с таким именем не начинаем
        raise SystemExit('пишем только в копию products_kopiya_*, а не в «' + tab + '»')
    # вход: список msid или `--sam` — кандидатов находит сам шаг (Z142: «автоматом»; повторный запуск не берёт уже записанных — у них scrape)
    msids = kandidaty(K.psql(sql_kandidatov(tab))) if argv[0] == '--sam' else json.load(open(argv[0], encoding='utf-8'))
    ids = ','.join(K.q(i) for i in msids)
    rows = {}
    for ln in K.psql("select shop_mid||'_'||external_id, coalesce(dims_source,''), coalesce(cat_role,''), regexp_replace(name,'[[:space:]]+',' ','g'), coalesce(w_cm,0), coalesce(d_cm,0), coalesce(h_cm,0), coalesce(url,'') "
                     f"from products where shop_mid||'_'||external_id in ({ids})").splitlines():
        c = ln.split('\t')
        rows[c[0]] = dict(ds=c[1], rol=c[2], name=c[3], bylo=(float(c[4]), float(c[5]), float(c[6])), url=c[7] if len(c) > 7 else '')
    if set(rows) != set(msids):
        raise SystemExit(f'в базе нет {len(set(msids) - set(rows))} товаров из списка')
    itogi, nov, adresa, osn = [], {}, {}, {}
    for msid in msids:
        r = rows[msid]
        k, ist = istochnik(r['name'])
        adres = ''
        if ist and r['rol'] in ist['tipy'] and r['rol'] in TIPY and not any(s in r['ds'] for s in NASTOYASHCHIE):
            if 'adres_iz_url' in ist:                       # divan.ru: карточка — по ссылке товара каталога
                adres = ist['adres_iz_url'](r['url'])
            elif ist['artikul'](r['name']):
                adres = ist['adres'](ist['artikul'](r['name']))
        final, razmetka = _fetch(adres) if adres else ('', '')
        tro, prichina, o = reshenie(r['name'], r['rol'], r['ds'], final, razmetka, r['url'], r['bylo'])
        itogi.append((msid, tro, prichina, o))
        if tro:
            nov[msid], adresa[msid], osn[msid] = tro, final, o
    st = svodka(itogi)
    lines = ['msid\tназвание\tбыло Ш×Г×В\tисточник было\tстало Ш×Г×В\tрешение\tоснование'] + [
        '\t'.join([m, rows[m]['name'], '%g×%g×%g' % rows[m]['bylo'], rows[m]['ds'], ('%g×%g×%g' % tro) if tro else '—', p, o]) for m, tro, p, o in itogi]
    open(f'{out}/izgotovitel-resheniya.tsv', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    itog = [f'кандидатов {len(msids)}; можно записать {len(nov)}'] + [f'  {k} = {v}' for k, v in sorted(st.items())]
    if '--zapisat' in argv and nov:
        n = K.dopisat(nov, adresa, osn, KTO, tab, KOGDA, METKA)
        itog.append(f'записано в копию {tab}: {n}; живая products не менялась (md5 до/после совпал)')
    else:
        itog.append('сухой прогон: в базу ничего не писали')
    open(f'{out}/izgotovitel-itogi.txt', 'w', encoding='utf-8').write('\n'.join(itog) + '\n')
    print('\n'.join(itog))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
