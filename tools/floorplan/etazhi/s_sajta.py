"""Данные объявления по ссылке Этажей в тексте объявления (T-try-imya-fajla, владелец TG 2247 и поправка TG 2267/2268, 29.11).

Владелец: «смотри название файла … автоматом загружай данные, какие есть на сайте … пиши, что загружено с сайта»; поправка: «при загрузке файла
автоматом ссылку подставлять, чтоб всё было натурально». Страница /try по имени файла `<город>-<номер>.*` сама вписывает в поле объявления
`https://<город>.etagi.com/realty/<номер>/` (`lib/trial/etagi-link.ts`; человек видит и может стереть). Здесь — сторона воркера: в тексте
объявления задания ищем ссылку Этажей (и вписанную страницей, и вставленную руками), по городу и номеру — строку в наших собранных `index.csv`
(корни — `rules/s-sajta.json`, один источник) и собираем из её НЕпустых полей (`url, rooms, square_total, square_living, square_kitchen,
room_areas`) текст объявления. Воркер отдаёт его процессу (`try_etazhi.py --sajt-file`): в таблицу комнат — столбцом «объявление» (тот же разбор
кодом `listing.py`, без модели, $0), слова человека рядом со ссылкой — главнее; к экрану Э2 — строка «Взято с сайта» (`sajt` документа).
Не нашли — None, молча. Ничего не пишет на диск, сеть не зовёт.

Библиотека, не запускатель (своего `__main__` нет — карточки run_card не нужно). Проверка руками:
`python -c "import sys; sys.path.append('tools/floorplan/etazhi'); import s_sajta; print(s_sajta.dlya_teksta('https://voronezh.etagi.com/realty/9786631/'))"`.
"""
from __future__ import annotations

import csv
import glob
import gzip
import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 's-sajta.json'
M2_MAX = 10_000.0
ROOMS_MAX = 50
URL_MAX = 300
OPISANIE_MAX = 12                  # чисел описания в строке «Взято с сайта» (contracts/trial.ts trialKomnatySajt.opisanie .max)
_CHAST = re.compile(r'^(?P<imya>.+?)\s*[—–:\-]*\s*(?P<v>\d+(?:[.,]\d+)?)\s*(?:м²|м2|кв\.?\s*м|м)\.?$', re.I)


def rules(path: str | Path | None = None) -> dict:
    return json.loads(Path(path or os.environ.get('S_SAJTA_RULES') or RULES_PATH).read_text(encoding='utf-8'))


def ssylki(text: str | None, R: dict | None = None) -> list[tuple[str, str]]:
    """Ссылки Этажей в тексте объявления → [(город, номер)] по порядку, без повторов (шаблон — правила)."""
    R = R or rules()
    out: list[tuple[str, str]] = []
    for m in re.finditer(R['ssylka_shablon'], str(text or ''), re.I):
        ci = (m.group(1).lower(), m.group(2))
        if ci not in out:
            out.append(ci)
    return out


def bez_ssylok(text: str | None, R: dict | None = None) -> str:
    """Текст человека без ссылок Этажей: цифры адреса — не размеры (иначе разбор зовёт модель на номер объявления)."""
    R = R or rules()
    return re.sub(R['ssylka_shablon'], ' ', str(text or ''), flags=re.I).strip()


def fajly(R: dict | None = None) -> list[str]:
    R = R or rules()
    out: list[str] = []
    for pat in R.get('korni') or []:
        out += sorted(glob.glob(os.path.expanduser(pat)))
    return out


def najti_stroku(city: str, nomer: str, R: dict | None = None) -> dict | None:
    """Первая строка `city,id` по файлам корней (порядок — по правилам, внутри шаблона — по имени). Битый файл пропускается."""
    for f in fajly(R):
        try:
            with open(f, encoding='utf-8', newline='') as fh:
                for row in csv.DictReader(fh):
                    if (row.get('city') or '').strip().lower() == city and (row.get('id') or '').strip() == nomer:
                        return {**row, '_fajl': f}
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
    return None


def _m2(v) -> float | None:
    try:
        x = float(str(v).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None
    return x if 0 < x <= M2_MAX else None


def _komnat(v) -> int | None:
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return None
    return n if 0 < n <= ROOMS_MAX else None


def _url(v, R: dict) -> str | None:
    u = str(v or '').strip()
    if not u or len(u) > URL_MAX or re.search(r'[\s"\'<>]', u):
        return None
    if R.get('ssylka_https', True) and not u.startswith('https://'):
        return None
    return u


def _ru(v: float) -> str:
    s = f'{round(v, 2):g}'
    return s.replace('.', ',')


def komnaty(room_areas: str | None, est_kuhnya: bool, R: dict) -> list[tuple[str, float]]:
    """`room_areas` сбора («Спальня — 12,31 м | Кухня-гостиная — 38,15 м | …», знак ² потерян) → [(название, м²)] без повторов;
    кухня — только если отдельного поля кухни нет (иначе две «кухни»)."""
    out: list[tuple[str, float]] = []
    ne_kuh = re.compile(R.get('komnaty_ne_kuhnya') or r'^кух', re.I)
    for part in str(room_areas or '').split('|'):
        t = ' '.join(part.replace('\xa0', ' ').split())
        m = _CHAST.match(t)
        if not m:
            continue
        imya = m.group('imya').strip(' -—–:')
        v = _m2(m.group('v'))
        if not imya or v is None or not re.search(r'[A-Za-zА-Яа-яЁё]', imya) or (est_kuhnya and ne_kuh.search(imya)):
            continue
        if (imya.lower(), v) not in {(a.lower(), b) for a, b in out}:
            out.append((imya, v))
    return out


def stranica(row: dict, R: dict | None = None) -> str | None:
    """Сохранённая сбором страница объявления рядом с его index.csv: `<папка index.csv>/<raw_papka>/<город>-<номер>.html[.gz]` → HTML или None."""
    R = R or rules()
    f = row.get('_fajl')
    city, nomer = (row.get('city') or '').strip().lower(), (row.get('id') or '').strip()
    if not f or not re.fullmatch(r'[a-z-]{1,40}', city) or not nomer.isdigit():
        return None
    for ext in ('.html', '.html.gz'):
        p = Path(f).parent / (R.get('raw_papka') or '_raw') / f'{city}-{nomer}{ext}'
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
        return data.decode('utf-8', errors='ignore')
    return None


def _etagi_obyavlenie():
    """Разбор страницы сбора (`tools/floorplan/etagi_obyavlenie.py`, один источник с try_ssylka) — по пути файла, под своим именем."""
    import importlib.util
    sp = importlib.util.spec_from_file_location('s_sajta_etagi_obyavlenie', HERE.parent / 'etagi_obyavlenie.py')
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def opisanie(row: dict, R: dict | None = None) -> list[tuple[str, float]]:
    """Числа из ТЕКСТА ОПИСАНИЯ объявления (владелец TG 2357: «описание часто правильнее характеристик — характеристики человек просто тыкает»)
    → [(название, м²)]: (1) сохранённая страница — `etagi_obyavlenie.parse_page`: `rooms_areas` (первое упоминание помещения с площадью) и
    `kitchen_area_description` (только если в описании нет «кухни-гостиной/студии» — иначе это она); (2) `room_areas` index.csv — тоже текст страницы
    (регэксп сбора по «Кухня/Спальня/… N м», заглавные), повторы по виду и числу убраны. Без страницы — только (2)."""
    R = R or rules()
    out: list[tuple[str, float]] = []

    def dob(imya: str, v) -> None:
        v = _m2(v)
        if v is None or not imya:
            return
        koren = imya.lower().replace('ё', 'е')[:4]
        if not any(a.lower().replace('ё', 'е')[:4] == koren and abs(b - v) < 0.01 for a, b in out):
            out.append((imya, v))
    html = stranica(row, R)
    if html:
        try:
            ob = _etagi_obyavlenie().parse_page(html, {'rooms': _komnat(row.get('rooms')), 'square_total': _m2(row.get('square_total')),
                                                       'title': row.get('title')})
        except Exception:  # noqa: BLE001 — битая страница: описание только из index.csv
            ob = {}
        ra = ob.get('rooms_areas') or {}
        for imya, v in ra.items():
            dob(imya[:1].upper() + imya[1:], v)
        if ob.get('kitchen_area_description') is not None and not any(k.startswith('кухня') for k in ra):
            dob('Кухня', ob['kitchen_area_description'])
    for imya, v in komnaty(row.get('room_areas'), False, R):
        dob(imya, v)
    return out


def chasti(tekst: str | None, R: dict | None = None) -> tuple[str, str]:
    """Текст объявления с сайта (`iz_stroki`) → (характеристики, описание): описание — строки после строки-метки `slova.opisanie`.
    Таблица комнат ставит описание выше листа, характеристики — ниже (TG 2357). Метки нет — всё характеристики (старый текст, слова человека)."""
    R = R or rules()
    metka = R['slova']['opisanie']
    lines = str(tekst or '').split('\n')
    if metka not in lines:
        return str(tekst or ''), ''
    i = lines.index(metka)
    return '\n'.join(lines[:i]), '\n'.join(lines[i + 1:])


def iz_stroki(row: dict, R: dict | None = None) -> dict | None:
    """Строка index.csv → {'tekst': текст объявления, 'sajt': {url, rooms, total, living, kitchen, opisanie}}; ни одного числа — None (по одной
    ссылке таблице нечего взять). Текст — характеристики карточки (общая, жилая, кухня), затем строка-метка `slova.opisanie` и числа из описания
    (`opisanie`) — их таблица ставит выше листа, характеристики — ниже (TG 2357); `chasti` разделяет."""
    R = R or rules()
    S = R['slova']
    url = _url(row.get('url'), R)
    n = _komnat(row.get('rooms'))
    total, living, kitchen = _m2(row.get('square_total')), _m2(row.get('square_living')), _m2(row.get('square_kitchen'))
    kk = opisanie(row, R)
    if total is None and living is None and kitchen is None and not kk:
        return None
    lines = []
    if url:
        lines.append(S['ssylka'].format(url=url))
    if n is not None:
        lines.append(S['komnat'].format(n=n))
    if total is not None:
        lines.append(S['obshchaya'].format(v=_ru(total)))
    if living is not None:
        lines.append(S['zhilaya'].format(v=_ru(living)))
    if kitchen is not None:
        lines.append(S['kuhnya'].format(v=_ru(kitchen)))
    if kk:
        lines.append(S['opisanie'])
        lines += [f'{imya} {_ru(v)} м²' for imya, v in kk]
    sajt = {'url': url, 'rooms': n, 'total': total, 'living': living, 'kitchen': kitchen}
    if kk:                                       # чисел описания нет — поля нет (документ Э2 как раньше)
        sajt['opisanie'] = [{'name': imya[:60], 'v': v} for imya, v in kk[:OPISANIE_MAX]]
    return {'tekst': '\n'.join(lines), 'sajt': sajt}


def dlya_teksta(listing_text: str | None, R: dict | None = None) -> dict | None:
    """Текст объявления задания → данные с сайта по первой найденной ссылке Этажей или None (ссылки нет / не нашли / нечего взять).
    Ответ: {'tekst', 'sajt', 'gorod', 'nomer', 'fajl'}. Слова человека рядом со ссылкой не трогает: в таблице они главнее (столбец «человек»)."""
    R = R or rules()
    for city, nomer in ssylki(listing_text, R):
        row = najti_stroku(city, nomer, R)
        got = iz_stroki(row, R) if row is not None else None
        if got is not None:
            return {**got, 'gorod': city, 'nomer': nomer, 'fajl': row.get('_fajl')}
    return None
