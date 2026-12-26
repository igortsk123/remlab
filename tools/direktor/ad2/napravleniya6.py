#!/usr/bin/env python3
"""AD2 · ВЫПУСК СТРОГО ПО 6 НАПРАВЛЕНИЯМ ВЛАДЕЛЬЦА (TG 5830/5833–5835/5841; Z76 помощь, план r6-ad2-napravleniya-plan.md).

Один источник списка — шапка `glavnye-zadachi.txt` (строка «# НАПРАВЛЕНИЯ сводки (…): 1 ИИ директор · 2 покраска моделей · …»):
номера и названия берёт код, не зашиты. Раскладка задач — 9-е необязательное поле реестра `zadachi.tsv` (номер из шапки); код её не угадывает:
открытая задача без номера (или с номером, которого нет в шапке) — в строке «Без направления».
Общая готовность проекта считается как прежде (`sostav.gotovnost`, веса), здесь — только «по 6». Модель не вызывается.

Режим выдачи — пункт `napravleniya6` (resheniya.py): по умолчанию «ten» — владельцу текст прежний; «vkl» — «Детально» по этим шести вместо прежних d1–d6.
Список не прочитался или сломан — выпуск остаётся прежним и в нём одна честная строка «❗ список направлений не прочитан: причина»."""
import re

SHAPKA = re.compile(r'^\s*#\s*НАПРАВЛЕНИЯ')
CHAST = re.compile(r'^(\d{1,2})\s+(\S.*?)\s*$')
MAKS_OTKRYTYH = 2                     # «Делаем:» — до двух открытых задач направления
MAKS_CHTO = 70


class Oshibka(ValueError):
    """Список направлений из шапки не разобран; текст — причина по-русски."""


def spisok_iz_shapki(tekst):
    """Текст файла `glavnye-zadachi.txt` → [(1, 'ИИ директор'), …, (6, 'Azure контроль расходов')] или Oshibka(причина).
    Скобки (пояснения) выбрасываются, название кончается на «.» (после списка идёт пояснение про стенд и копии прода)."""
    stroka = next((x for x in (tekst or '').splitlines() if SHAPKA.match(x)), None)
    if stroka is None:
        raise Oshibka('в шапке нет строки «# НАПРАВЛЕНИЯ …»')
    i = stroka.find('): ')
    tel = stroka[i + 3:] if i >= 0 else stroka.split(':', 1)[-1]
    tel = re.sub(r'\([^()]*\)', '', tel)
    chasti = [x for x in re.split(r'\s·\s', tel) if x.strip()]
    out = []
    for k, x in enumerate(chasti):
        if k == len(chasti) - 1:
            x = x.split('.')[0]                                         # «6 Azure контроль расходов. Стенд …» — пояснение после точки не название
        m = CHAST.match(re.sub(r'\s+', ' ', x).strip())
        if not m:
            raise Oshibka(f'часть списка «{x.strip()[:30]}» не вида «N название»')
        out.append((int(m[1]), m[2].strip()))
    if len(out) < 2:
        raise Oshibka('в списке меньше двух направлений')
    if [n for n, _ in out] != list(range(1, len(out) + 1)):
        raise Oshibka('номера направлений не 1…N подряд')
    if len({nazv.lower() for _, nazv in out}) != len(out):
        raise Oshibka('название направления повторяется')
    return out


def iz_bazy(c):
    """Список из последней версии `glavnye-zadachi.txt` в базе AD2 (legacy D02) → (список|None, причина|None)."""
    try:
        import nablyudeniya as nab
        b = nab.posl_batch(c, 'D02')
        if not b:
            return None, 'файла glavnye-zadachi.txt в базе нет'
        tekst = '\n'.join(r[0] for r in c.execute("SELECT raw FROM legacy WHERE batch=? AND source='D02' ORDER BY line", (b,)))
        return spisok_iz_shapki(tekst), None
    except Oshibka as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001 — база не читается: выпуск прежний
        return None, f'база не читается ({e.__class__.__name__})'


def raskladka(zz, spisok):
    """({номер: [задачи]}, [открытые без направления или с неизвестным номером]) — по 9-му полю реестра (`napr`); закрытая без номера никуда не просится."""
    est = {n for n, _ in spisok}
    po = {n: [] for n in est}
    bez = []
    for z in zz:
        s = (z.get('napr') or '').strip()
        if s.isdigit() and int(s) in est:
            po[int(s)].append(z)
        elif z['pr'] < 100:
            bez.append(z)
    return po, bez


def _obr(t, n):
    t = ' '.join((t or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def _chto(z):
    return _obr(z.get('chto') or z.get('sut') or z['id'], MAKS_CHTO).rstrip('.')


def blok(n, nazv, zadachi, podrobno=False):
    """Строки одного направления: «N. Название — X% · принято A из B» + «Делаем: …» (без работников — их добавляет вызывающий)."""
    if not zadachi:
        return [f'{n}. {nazv} — задач пока нет'], []
    pct = round(sum(z['pr'] for z in zadachi) / len(zadachi))
    prinyato = sum(1 for z in zadachi if z['pr'] >= 100)
    otkr = sorted((z for z in zadachi if z['pr'] < 100), key=lambda z: (-z['pr'], z['id']))
    s1 = f'{n}. {nazv} — {pct}% · принято {prinyato} из {len(zadachi)}'
    lim = len(otkr) if podrobno else MAKS_OTKRYTYH
    s2 = ('Делаем: ' + '; '.join(f"{z['id']} {_chto(z)}" for z in otkr[:lim]) + (f' … ещё {len(otkr) - lim}' if len(otkr) > lim else '') + '.') if otkr else 'Всё принято.'
    return [s1, s2], otkr


def stroki(zz, spisok, rabotniki, podrobno=False):
    """Блоки «Детально» по 6: всегда все направления по номерам. rabotniki(ids) → строка «👷 …» для направления (её даёт вызывающий: базу и время знает он)."""
    po, bez = raskladka(zz, spisok)
    out = []
    for n, nazv in spisok:
        zs = po[n]
        b, _ = blok(n, nazv, zs, podrobno)
        out += b + ([rabotniki([z['id'] for z in zs])] if zs else []) + ['']
    if bez:
        sp = ', '.join(z['id'] for z in sorted(bez, key=lambda z: z['id'])[: (None if podrobno else 8)])
        out += [f'Без направления: {sp}' + (f' … ещё {len(bez) - 8}' if (len(bez) > 8 and not podrobno) else '') + f' ({len(bez)} шт.) — раскладка в реестре, 9-е поле', '']
    return out[:-1] if out and out[-1] == '' else out


def prostoi(prostoi_spisok):
    """«Простои с причиной» — по строке на окно, не бывающее в ходе; пусто — одна строка «Простоев нет»."""
    if not prostoi_spisok:
        return ['Простоев нет']
    return ['Простои с причиной:'] + [f'• {m} · {o} — {p}' + (f' {mn} мин' if mn is not None else '') for m, o, p, mn in prostoi_spisok]
