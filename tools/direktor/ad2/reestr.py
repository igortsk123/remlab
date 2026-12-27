#!/usr/bin/env python3
"""AD2 · ЧТЕНИЕ РЕЕСТРА ЗАДАЧ (zadachi.tsv) — одно правило для dozapis.py, import_tekushchee.py, progress.py и сверок (Z110 п. 3, аудит 17 раздел 2).

Строка реестра — от 7 до 9 полей через таб:
    Zn · раздел · суть · % · кто · TG владельца (числа и диапазоны через запятую) · где (бриф/план) · [8-е, необязательно: «что делаем» простыми словами — идёт в сводку владельцу, Z110 п. 4]
9-е, необязательное, — НАПРАВЛЕНИЕ: номер из шапки glavnye-zadachi.txt (TG 5841; пусто — задача «без направления»); код его не угадывает.
8-е поле — свободная пометка директора; AD2 его не толкует, но хранит дословно (строка в legacy целиком) и не теряет при записи %.
Не от 7 до 9 полей, Z не вида Zn, % не целое 0…100, TG не разбирается, число одной задачи уже было выше — ошибочная строка.

Ошибочная строка НЕ роняет весь реестр (до Z110 одна строка с 5 полями ронял шаг дозаписи сводки — «❗ AD2: шаг dozapis упал», №5771/№5776):
  • в legacy она лежит дословно под ref `error` — явная отметка, видна директору в каждом обходе, пока строку не исправят;
  • остальные строки читаются как обычно;
  • прежнее состояние задачи (если строка была раньше исправна) переносится в новую версию — задача не пропадает и не «исчезла»;
  • новая версия реестра принимается с этой отметкой, а не молча: счёт `reestr_oshibok`, событие `ad2.reestr_oshibka` (номер строки, причина, sha).
Реестр, где исправных строк нет вовсе (пустой/сломанный файл), по-прежнему отказ."""
import re

POLEJ = (7, 8, 9)
OSHIBKA = 'error'                     # ref строки legacy с ошибочной строкой реестра
PERENOS = 1_000_000                   # номер строки legacy для прежней исправной версии (line + PERENOS) — вне версии файла
Z_ID = re.compile(r'Z[0-9]+')
TG_CHAST = re.compile(r'([0-9]+)(?:[-–]([0-9]+))?')


class OshibkaStroki(ValueError):
    """Строка реестра не разобрана; текст — причина по-русски (без содержимого строки)."""


PUSTO_TG = ('', '-', '—', '–')        # Z166 п. 5 (Astra ошибка №5): задача директора без слова владельца — поле TG пустое; это не ошибка строки


def tg_ssylki(raw):
    """«7122», «7785,7786», «7711-7725» → множество номеров; пусто или прочерк — пустое множество (задача без слова владельца: Z147 27.12 выпадала из базы
    строкой «TG-ссылка не разобрана»). Не разобралось, диапазон ≥ 1000 или обратный — OshibkaStroki."""
    items = set()
    if str(raw).strip() in PUSTO_TG:
        return items
    for part in str(raw).split(','):
        m = TG_CHAST.fullmatch(part.strip())
        if not m:
            raise OshibkaStroki('TG-ссылка не разобрана')
        a = int(m[1])
        b = int(m[2] or m[1])
        if not 0 < a <= b < a + 1000:
            raise OshibkaStroki('диапазон TG-ссылок неверен')
        items.update(range(a, b + 1))
    return items


def stroka(line):
    """Строка реестра → dict(z, razdel, sut, pct, kto, tg, gde, dop, tg_nomera). Нельзя — OshibkaStroki (причина)."""
    f = line.rstrip('\n').split('\t')
    if len(f) not in POLEJ:
        raise OshibkaStroki(f'полей {len(f)}, нужно от 7 до 9')
    z, razdel, sut, pct, kto, tg, gde = f[:7]
    if not Z_ID.fullmatch(z):
        raise OshibkaStroki('номер задачи не вида Zn')
    if not re.fullmatch(r'[0-9]{1,3}', pct) or int(pct) > 100:
        raise OshibkaStroki('процент не целое 0…100')
    napr = f[8].strip() if len(f) == 9 else None
    if napr and not re.fullmatch(r'[0-9]{1,2}', napr):
        raise OshibkaStroki('направление не номер (1…99 из шапки glavnye-zadachi.txt)')
    return dict(z=z, razdel=razdel, sut=sut, pct=pct, kto=kto, tg=tg, gde=gde, dop=f[7] if len(f) >= 8 else None, napr=napr, tg_nomera=tg_ssylki(tg), polej=len(f))


def polya(x):
    """Разобранная строка (stroka()) → список полей для записи обратно: 7, 8 или 9 — ровно как были (9-е без 8-го пишется с пустым 8-м)."""
    f = [x['z'], x['razdel'], x['sut'], x['pct'], x['kto'], x['tg'], x['gde']]
    if x.get('napr') is not None:
        return f + [x['dop'] or '', x['napr']]
    return f + ([x['dop']] if x['dop'] is not None else [])


def razobrat(tekst):
    """Весь файл → список dict(i, line, vid, …): vid 'comment' (пусто/«#»), 'zadacha' (+ поля stroka()), 'oshibka' (+ z|None, prichina).
    Повтор номера задачи — ошибка второй строки (первая остаётся). Порядок и номера строк — как в файле."""
    out, videli = [], set()
    for i, line in enumerate(tekst.splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            out.append(dict(i=i, line=line, vid='comment'))
            continue
        z0 = line.split('\t', 1)[0]
        z0 = z0 if Z_ID.fullmatch(z0) else None
        try:
            r = stroka(line)
            if r['z'] in videli:
                raise OshibkaStroki('задача уже есть выше в реестре')
        except OshibkaStroki as e:
            out.append(dict(i=i, line=line, vid='oshibka', z=z0, prichina=str(e)))
            continue
        videli.add(r['z'])
        out.append(dict(r, i=i, line=line, vid='zadacha'))
    return out


def oshibki(tekst):
    return [x for x in razobrat(tekst) if x['vid'] == 'oshibka']


def zadachi(tekst):
    """{Zn: dict} исправных строк."""
    return {x['z']: x for x in razobrat(tekst) if x['vid'] == 'zadacha'}
