#!/usr/bin/env python3
"""AD2 · ВЫПУСК СТРОГО ПО 6 НАПРАВЛЕНИЯМ ВЛАДЕЛЬЦА (TG 5830/5833–5835/5841; Z76 помощь, план r6-ad2-napravleniya-plan.md).

Один источник списка (Z180-n2 К6, 28.12) — `tools/direktor/napravleniya/napravleniya.tsv` («N<TAB>название»: семь направлений по делению Astra; тот же файл читают карточки
направлений и проверки napravleniya). Шапка `glavnye-zadachi.txt` — только запасной источник, когда файла нет (старые копии, тесты); раньше список брался из неё
и расходился с 9-м полем реестра. Прежний текст: «Один источник списка — шапка `glavnye-zadachi.txt` (строка «# НАПРАВЛЕНИЯ сводки (…): 1 ИИ директор · 2 покраска моделей · …»):
номера и названия берёт код, не зашиты. Раскладка задач — 9-е необязательное поле реестра `zadachi.tsv` (номер из шапки); код её не угадывает:
открытая задача без номера (или с номером, которого нет в шапке) — в строке «Без направления».
Общая готовность проекта считается как прежде (`sostav.gotovnost`, веса), здесь — только «по 6». Модель не вызывается.

Режим выдачи — пункт `napravleniya6` (resheniya.py): по умолчанию «vkl» (resheniya.PO_UMOLCHANIYU, с 26.12) — «Детально» по этим шести вместо прежних d1–d6; тень («ten», владельцу текст прежний) — записью `resheniya.py vklyuchit napravleniya6 ten «основание»`.
Список не прочитался или сломан — выпуск остаётся прежним и в нём одна честная строка «❗ список направлений не прочитан: причина»."""
import os
import re

SHAPKA = re.compile(r'^\s*#\s*НАПРАВЛЕНИЯ')
CHAST = re.compile(r'^(\d{1,2})\s+(\S.*?)\s*$')
MAKS_STROK_BLOKOV = 18                # «Детально» владельцу: 6 направлений × (название, делаем, работники); больше — «Делаем» по одной задаче
MAKS_OTKRYTYH = 2                     # «Делаем:» — до двух открытых задач направления
MAKS_CHTO = 70
# Z166 п. 5 (Astra 27.12, ошибка №5): «Делаем» шло по убыванию % — почти законченные вытесняли срочные (Z163 в работе на 10 % скрыта за двумя по 90 %).
# Срочная — метка в реестре (🔥, ❗, «срочно», «приоритет» в разделе или сути) ИЛИ задача, которую сейчас держит живое окно рабочего (srochnye от сводки);
# порядок: срочные → прочие, внутри — по убыванию %, потом по номеру.
METKA_SROCHNO = re.compile(r'🔥|❗|срочн|приоритет', re.I)


def srochnaya(z, srochnye=()):
    return z['id'] in srochnye or any(METKA_SROCHNO.search(z.get(k) or '') for k in ('razdel', 'sut', 'chto'))


class Oshibka(ValueError):
    """Список направлений из шапки не разобран; текст — причина по-русски."""


def kanon_put():
    """Файл списка направлений: AD2_NAPRAVLENIYA или `../napravleniya/napravleniya.tsv` рядом с кодом AD2 (в копии проекта)."""
    return os.environ.get('AD2_NAPRAVLENIYA') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'napravleniya', 'napravleniya.tsv')


def proverit_spisok(out, kuda=''):
    if len(out) < 2:
        raise Oshibka(f'{kuda}в списке меньше двух направлений')
    if [n for n, _ in out] != list(range(1, len(out) + 1)):
        raise Oshibka(f'{kuda}номера направлений не 1…N подряд')
    if len({nazv.lower() for _, nazv in out}) != len(out):
        raise Oshibka(f'{kuda}название направления повторяется')


def kanon_spisok(put=None):
    """[(1, 'ИИ директор'), …] из napravleniya.tsv; файла нет — None (запасной источник — шапка); файл сломан — Oshibka с причиной (молча подменять нельзя)."""
    put = put or kanon_put()
    try:
        tekst = open(put, encoding='utf-8').read()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Oshibka(f'файл направлений не читается: {e.strerror}')
    out = []
    for k, line in enumerate(tekst.splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        p = line.split('\t')
        if len(p) != 2 or not p[0].isdigit() or not p[1].strip() or p[1] != p[1].strip():
            raise Oshibka(f'napravleniya.tsv:{k}: нужно «N<TAB>название»')
        out.append((int(p[0]), p[1]))
    proverit_spisok(out, 'napravleniya.tsv: ')
    return out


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
        kanon = kanon_spisok()
        if kanon:                                                      # Z180-n2 К6: единый список направлений (napravleniya.tsv); шапка — запасной
            return kanon, None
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


def zakryto(zz, spisok):
    """(K, M): M — направлений в списке, K — закрытых: у направления есть задачи (9-е поле реестра) и все на 100 %. Считает и «Закрыто направлений: K из M» в выпуске."""
    po, _ = raskladka(zz, spisok)
    return sum(1 for n, _ in spisok if po[n] and all(z['pr'] >= 100 for z in po[n])), len(spisok)


def _obr(t, n):
    t = ' '.join((t or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def _chto(z):
    return _obr(z.get('chto') or z.get('sut') or z['id'], MAKS_CHTO).rstrip('.')


def pct(zadachi):
    """% направления «по 6» — среднее % его задач (одна формула и для «N. Название — X%» в выпуске, и для разбора обходов razbor_obhodov); нет задач — None."""
    return round(sum(z['pr'] for z in zadachi) / len(zadachi)) if zadachi else None


def blok(n, nazv, zadachi, podrobno=False, lim=None, srochnye=()):
    """Строки одного направления (без работников — их добавляет вызывающий).
    podrobno (/plan, директору): «N. Название — X% · принято A из B» + «Делаем: Zx что; …».
    Коротко (владельцу, ответ Astra 26.12): «N. Название» + «Делаем: что; что …» — без процентов, без номеров задач; пусто — «задач пока нет»."""
    if not zadachi:
        return [f'{n}. {nazv} — задач пока нет'], []
    otkr = sorted((z for z in zadachi if z['pr'] < 100), key=lambda z: (not srochnaya(z, srochnye), -z['pr'], z['id']))
    if podrobno:
        prinyato = sum(1 for z in zadachi if z['pr'] >= 100)
        s1 = f'{n}. {nazv} — {pct(zadachi)}% · принято {prinyato} из {len(zadachi)}'
        s2 = ('Делаем: ' + '; '.join(f"{z['id']} {_chto(z)}" for z in otkr) + '.') if otkr else 'Всё принято.'
        return [s1, s2], otkr
    lim = lim or MAKS_OTKRYTYH
    s2 = ('Делаем: ' + '; '.join(_chto(z) for z in otkr[:lim]) + (f' … ещё {len(otkr) - lim}' if len(otkr) > lim else '') + '.') if otkr else 'Всё принято.'
    return [f'{n}. {nazv}', s2], otkr


def _stroki_odin(po, bez, spisok, rabotniki, podrobno, lim, srochnye=()):
    out = []
    for n, nazv in spisok:
        zs = po[n]
        b, _ = blok(n, nazv, zs, podrobno, lim, srochnye)
        out += b + ([rabotniki([z['id'] for z in zs])] if zs else []) + ([''] if podrobno else [])
    if bez:
        sp = ', '.join(z['id'] for z in sorted(bez, key=lambda z: z['id'])[: (None if podrobno else 8)])
        out += [f'❗ Без направления (раскладка в реестре, 9-е поле): {sp}' + (f' … ещё {len(bez) - 8}' if (len(bez) > 8 and not podrobno) else '') + f' — {len(bez)} шт.', '']
    return out[:-1] if out and out[-1] == '' else out


def stroki(zz, spisok, rabotniki, podrobno=False, maks=MAKS_STROK_BLOKOV, srochnye=()):
    """Блоки «Детально» по 6: всегда все направления по номерам. rabotniki(ids) → строка «👷 …» для направления (её даёт вызывающий: базу и время знает он).
    Коротко — не больше maks строк: «Делаем» сперва до MAKS_OTKRYTYH задач, не умещается — по одной."""
    po, bez = raskladka(zz, spisok)
    out = _stroki_odin(po, bez, spisok, rabotniki, podrobno, None, srochnye)
    if not podrobno and len(out) > maks:
        out = _stroki_odin(po, bez, spisok, rabotniki, podrobno, 1, srochnye)
    return out


# порог показа владельцу, мин: меньше — мелочь, в строку «и ещё N мелких»; причины без минут (лимит, оплата, окно пропало) показываются всегда
PORYOG = {'свободен без задачи': 10, 'был свободен без задачи, уже занят': 10, 'ждёт ответа директора': 15}
NE_POKAZYVAT = ('ждёт ввода', 'свободен без задачи (меньше')           # не доказанный простой: только в счёт «мелких»
MAKS_PROSTOEV = 3
VOPROS_MIN = 10                                  # порог строки «вопрос окна без ответа директора» — тот же, что rabochie.VOPROS_BEZ_OTVETA_MIN (тест сверяет)


def prostoi(prostoi_spisok, voprosy=None):
    """«⏸ Потери» для владельца (Astra 26.12, владелец TG 5914): первой строкой — «❓ вопрос окна без ответа директора > 10 мин: c6 (router) 14 мин, …»
    (voprosy — rabochie.rab_zhdut на свежем снимке; None — не считали); дальше до трёх самых долгих простоев «• c6 (router) — свободен без задачи 12 мин»,
    остальное — «и ещё N мелких»; нет заметных — «Заметных простоев не было». «Ждёт ответа директора» из простоев убрано: его считает строка вопросов (не дважды)."""
    pokaz, melk = [], 0
    for m, o, p, mn in prostoi_spisok:
        if voprosy is not None and p == 'ждёт ответа директора':
            continue
        if mn is not None and mn >= PORYOG.get(p, 10) or mn is None and not p.startswith(NE_POKAZYVAT):
            pokaz.append((m, o, p, mn))
        else:
            melk += 1
    pokaz.sort(key=lambda x: -(x[3] or 0))
    out = []
    if voprosy:
        out.append(f'❓ Вопрос окна без ответа директора > {VOPROS_MIN} мин: ' + ', '.join(f'{x[1]} ({x[0]}) {x[2]} мин' for x in voprosy[:MAKS_PROSTOEV]) + (f' и ещё {len(voprosy) - MAKS_PROSTOEV}' if len(voprosy) > MAKS_PROSTOEV else ''))
    out += [f'• {o} ({m}) — {p}' + (f' {mn} мин' if mn is not None else '') for m, o, p, mn in pokaz[:MAKS_PROSTOEV]]
    ostalo = len(pokaz) - MAKS_PROSTOEV + melk
    if not out:
        return ['Заметных простоев не было' + (f' (мелких: {melk})' if melk else '')]
    return ['⏸ Потери:'] + out + ([f'и ещё {ostalo} мелких'] if ostalo > 0 else [])
