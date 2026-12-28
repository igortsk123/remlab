#!/usr/bin/env python3
"""AD2 · D: СВОДКА ВЛАДЕЛЬЦУ ИЗ БАЗЫ в формате действующей (T-20261217-ai-director-2 D; директор 17.12 22:35:
«сводка из базы = моей без ручных строк»).

Те же правила, что `tools/direktor/bin/svodka-zadachi` (шапка — plan_dnya и shapka ниже: принятое по плану дня, не среднее; аудит 16 п. 7), 🎨 к5, 👷 рабочие,
разделы реестра, «⏳/🕓/✅ N. суть — P %», «❗ стоит N ч» при ходе старше 3 ч, ✅ один раз), но каждый факт — из теневой базы:
реестр и «показанные» — legacy последнего импорта, ход и к5 — observations, рабочие — workers, Salad/Clore — источник operations
последнего цикла. Нет факта — «?» (как сводка при недоступной машине), не выдумывается.
`sravnit` — построчно с `svodka-obhoda.md` того же момента: расхождения списком.

    python svodka_iz_bazy.py БАЗА [--seychas ISO] [--md] [--sravnit svodka-obhoda.md]

Z104 (владелец TG 3960, директор 21.12): КОРОТКАЯ сводка (kratkaya) — функциональная: «✅/⏳/❗/⏸ ZNN · что · % · дальше/мешает», ❓ только
«❓ N · вопрос — советую …» (без номера задачи; не больше MAKS_VOPROSOV, прочие — в /plan). Счётчики (принято N из M, состав, не видно, решения,
сбои шагов) владельцу не идут: `proch` → журнал obhod-schetchiki.jsonl и строки «ДИРЕКТОРУ» (dostavka.py). Полный /plan — без счётчиков.
"""
import argparse
import json
import re
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
import pokazano as pk  # noqa: E402  — «готовое показать один раз»
from nablyudeniya import MASHINY, k5_papka, oshibki_reestra, papka, posl_batch, zadachi  # noqa: E402

LONDON = ZoneInfo('Europe/London')
SPEC = '_*[]()~`>#+-=|{}.!\\'
SVEZHO_CH = 3
SVEZHO_DOSTAVKI_CH = 1
DNI = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс']


def esc(t, md):
    return ''.join('\\' + ch if md and ch in SPEC else ch for ch in t)


def _stroka_deneg_osnova(c, na=None):
    """Аудит 17 п. 4 и доработка по Astra: перед сводкой — действующие слова владельца про деньги из базы (vladelec.py) и, если платное сейчас стоит, строка
    «⛔ платное стоит: причина» (proverka.py: журналы, неразобранные финансовые слова, неясное). Событий владельца нет — строки нет. Обе сводки берут её
    отсюда — одним расчётом (Astra P0-1)."""
    try:
        import proverka
        import vladelec
        k = vladelec.kratko(c, na)
        if not k:
            return ''
        why = proverka.stop_obshchij(c, na)
        return k + ('\n⛔ платное стоит: ' + '; '.join(why[:3]) + (f' (и ещё {len(why) - 3})' if len(why) > 3 else '') if why else '')
    except Exception as e:  # noqa: BLE001
        return f'💰 слова владельца про деньги: ? не прочитаны ({type(e).__name__}) — платное не начинать'


def stroka_deneg(c, na=None):
    """Строка про деньги + подозрения по текстам брифов и указаний (доработка-9: `proverka.stroki_podozrenij`, «🔎 бриф Zn: … — проверь»): подсказка директору, не блок."""
    osn = _stroka_deneg_osnova(c, na)
    try:
        import proverka
        pod = proverka.stroki_podozrenij(c)
    except Exception as e:  # noqa: BLE001
        pod = f'🔎 подозрения по брифам: ? не прочитаны ({type(e).__name__})'
    return '\n'.join(x for x in (osn, pod) if x)


def stroki_dostavki(now):
    """Z150-n7: «дорога сдач» — 5–7 строк (этап каждой готовой сдачи: очередь → main → тест-сайт → «тест зелёный» → основной; ❗ с причиной, если застряла).
    Блок считает сторож доставки (dostavka_svodka.py, раз в 10 мин из будильника) и кладёт в файл; здесь только читаем. Файла нет — []; старше SVEZHO_DOSTAVKI_CH — одна строка «нет данных с …»."""
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return []
    f = os.environ.get('AD2_DOSTAVKA_SVODKA') or os.path.expanduser('~/.local/state/remlab/ad2/dostavka-svodka.json')
    try:
        z = json.load(open(f, encoding='utf-8'))
        t, stroki = datetime.fromisoformat(z['vremya']), [str(x) for x in z['stroki']]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if (now - t).total_seconds() / 3600 > SVEZHO_DOSTAVKI_CH:
        return [f'🚚 Дорога сдач: ? нет данных с {t.astimezone(LONDON):%d.%m %H:%M} — сторож доставки не писал']
    return stroki


def stroka_vykladki(now):
    """Z85: «на каком этапе выкладка» — одна строка из файла шага vykladka обхода (vykladka.py); сводка не падает из-за неё."""
    try:
        import vykladka
        return vykladka.stroka_svodki(now)
    except Exception as e:  # noqa: BLE001
        return f'🚀 Выкладка: ? строка не собрана ({type(e).__name__})'


def posl_nabl(c, task, metric):
    return c.execute("""SELECT value,observed,status FROM observations WHERE task=? AND metric=? ORDER BY rowid DESC LIMIT 1""",
                     (task, metric)).fetchone()


SROK_ZAVERSHENIJ_CH = 168     # Z110 п. 1: приёмка старше недели при правке истории автоматически не рассылается — директору, один раз в строке


def priyomki(c, now, poluchatel=None):
    """Z110 п. 1 (аудит 17, Z96): приёмка — это состояние accepted ТЕКУЩЕЙ ревизии + verdict pass этой ревизии + событие accepted с этим вердиктом; процент реестра
    приёмки не определяет (20.12 Z96 принята в 19:47, в реестре 69 снимков подряд 90 % — «принято» не показывалось). poluchatel — получатель выпусков (None — любой).
    → dict: prinyatye {задача: {verdikt, rev, at}} — принятые сейчас; k_vypusku — из них ещё не названные в ПОДТВЕРЖДЁННОМ выпуске и не старше срока (одна приёмка —
    один выпуск: связь report_items ставится только при включении в текст, а выпуск считается доставленным лишь по квитанции); starye — не названные, но старше срока;
    bez_sobytiya — вердикт и состояние есть, события accepted нет (история правилась) — не рассылать, показать директору; pereotkryty — {задача: (было, стало)}:
    приёмка старой ревизии, задача снова открыта (rev выше, state не accepted) — прежняя приёмка не действует."""
    prin, k_vyp, starye, bez = {}, {}, [], []
    q = """SELECT v.task,v.id,v.rev FROM verdicts v JOIN tasks t ON t.id=v.task AND t.rev=v.rev WHERE v.result='pass' AND t.state='accepted' ORDER BY v.task"""
    for task, vid, rev in c.execute(q).fetchall():
        ev = c.execute("SELECT at FROM history WHERE kind='accepted' AND subject=? AND json_extract(details,'$.completion')=? ORDER BY seq LIMIT 1",
                       (task, vid)).fetchone()
        if not ev:
            bez.append(task)
            continue
        prin[task] = dict(verdikt=vid, rev=rev, at=ev[0])
        sql = """SELECT 1 FROM report_items i JOIN deliveries x ON x.report=i.report JOIN reports r ON r.id=i.report
                 WHERE i.completion=? AND x.state='confirmed'""" + (' AND r.recipient=?' if poluchatel else '')
        if c.execute(sql, (vid, poluchatel) if poluchatel else (vid,)).fetchone():
            continue
        try:
            vozr = (now - datetime.fromisoformat(ev[0].replace('Z', '+00:00'))).total_seconds() / 3600
        except (ValueError, TypeError):
            vozr = 0
        (starye.append(task) if vozr > SROK_ZAVERSHENIJ_CH else k_vyp.__setitem__(task, prin[task]))
    pere = {}
    for task, rev_t, st in c.execute("SELECT id,rev,state FROM tasks WHERE state<>'accepted' AND rev>1").fetchall():
        r = c.execute("SELECT max(rev) FROM verdicts WHERE task=? AND result='pass' AND rev<?", (task, rev_t)).fetchone()[0]
        if r:
            pere[task] = (r, rev_t)
    return dict(prinyatye=prin, k_vypusku=k_vyp, starye=starye, bez_sobytiya=bez, pereotkryty=pere)


def rashozhdeniya_priemki(zz, pr):
    """Строки директору: приёмка и реестр говорят разное (владельцу не идут). zz — реестр, pr — результат priyomki."""
    reestr = {z['id']: z['pr'] for z in zz}
    out = [f"приёмка и реестр расходятся: {z} принята (ревизия {i['rev']}), в реестре {reestr[z]} % — реестр поправить или приёмку пересмотреть"
           for z, i in sorted(pr['prinyatye'].items()) if z in reestr and reestr[z] < 100]
    out += [f'{z}: вердикт «принято» есть, события accepted нет — в выпуски не беру, показать директору' for z in sorted(pr['bez_sobytiya'])]
    out += [f"{z}: приёмка старше {SROK_ZAVERSHENIJ_CH // 24} сут — автоматически не рассылаю (правка истории?), решает директор" for z in sorted(pr['starye'])]
    out += [f"{z}: открыта снова (ревизия {a} → {b}), прежняя приёмка не действует — нужна новая" for z, (a, b) in sorted(pr['pereotkryty'].items())]
    return out


def stroki_oshibok_reestra(c):
    """Строки директору (владельцу не идут): ошибочные строки реестра последней принятой версии (Z110 п. 3) — висят, пока строку не исправят."""
    return [f"реестр: строка {x['i']}{' (' + x['z'] + ')' if x['z'] else ''} не прочитана — {x['prichina']}; "
            + ('задача осталась с прежними данными, % по факту не пишу' if x['perenos'] else 'задачи в базе нет')
            for x in oshibki_reestra(c)]


def stroki_utro_zhurnala(c):
    """Строки директору (владельцу не идут): тревоги журнала задач, на которые за час нет квитанции (T-20261223-zhurnal-budilnik); только текущего режима budilnik_v1."""
    try:
        import rabochie
        baza = next((f for _, n, f in c.execute('PRAGMA database_list') if n == 'main'), None) if c is not None else None
        return ['журнал задач, без квитанции: ' + x for x in rabochie.utro_dlya_svodki(baza)] if baza else []
    except Exception:  # noqa: BLE001 — сводка не падает из-за журнала задач
        return []


def stroki_lozhnye_zhurnala(c):
    """Строка директору (владельцу не идёт): доля ложных тревог журнала за сутки по отметкам `zadacha kvit … lozhnaya` (план Astra-2, 8.2; мерило ≤ 10 %)."""
    try:
        import epizody
        import sqlite3
        baza = next((f for _, n, f in c.execute('PRAGMA database_list') if n == 'main'), None) if c is not None else None
        if not baza:
            return []
        import rabochie
        p = rabochie.put(baza)
        if not os.path.isfile(p):
            return []
        cc = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
        try:
            x = epizody.stroka_lozhnyh(cc, datetime.now(timezone.utc))
        finally:
            cc.close()
        return ['журнал задач, ' + x] if x else []
    except Exception:  # noqa: BLE001 — сводка не падает из-за журнала задач
        return []


def salad_ne_vidno(operations):
    """Что писать в «не видно» про Salad по источнику `operations` цикла (nablyudeniya.salad_tekst):
    «Salad машин N …» — прочитан, ничего не пишем; «Salad не прочитался: причина» — эта фраза как есть (честная строка, без «?» и нулей);
    иного нет (старые циклы, тесты без сети: «Salad не прочитан (по слову директора)») — прежнее «Salad»."""
    if re.search(r'Salad машин \d+', operations):
        return []
    m = re.search(r'Salad не прочитался: ([^;]+)', operations)
    return [f'Salad не прочитался: {m[1].strip()}'] if m else ['Salad']


def plan_dnya(c, now, zz):
    """План дня = открытые задачи реестра в первом цикле лондонского дня: днём состав не подгоняется (аудит 16 п. 7).
    prinyato — из плана дня с записью приёмки (verdict pass, accepted); bez_proverki — 100 % в реестре без такой записи;
    zhdut — на приёмке; dobavleno/ubrano — задачи, появившиеся и пропавшие с утра; ne_vidno — чего этот обход не прочитал."""
    den = now.astimezone(LONDON).date()
    cikly = [(json.loads(x), slot) for x, slot in c.execute('SELECT snapshot,slot_utc FROM cycles ORDER BY slot_utc DESC LIMIT 100')]
    segodnya = [x['reestr'] for x, slot in cikly if x.get('reestr') is not None and datetime.fromisoformat(slot).astimezone(LONDON).date() == den]
    tek = {z['id']: z['pr'] for z in zz}
    utro = segodnya[-1] if segodnya else tek
    plan = {z for z, pr in utro.items() if pr < 100}
    sost = {z: st for z, st in c.execute('SELECT id,state FROM tasks')}
    pass_ = {z for (z,) in c.execute("SELECT v.task FROM verdicts v JOIN tasks t ON t.id=v.task AND t.rev=v.rev WHERE v.result='pass' AND t.state='accepted'")}
    src = cikly[0][0].get('sources', {}) if cikly else {}
    ne_vidno = [m for m, _ in MASHINY if f'{m} ?' in src.get('workers', '')]
    return dict(vsego=len(plan), prinyato=len(plan & pass_), bez_proverki=len({z for z in plan if tek.get(z) == 100} - pass_),
                zhdut=len([z for z in tek if sost.get(z) == 'review']), dobavleno=len(set(tek) - set(utro)), ubrano=len(set(utro) - set(tek)),
                otkryto=sum(pr < 100 for pr in tek.values()), zadach=len(tek),
                ne_vidno=(['рабочие ' + ', '.join(ne_vidno)] if ne_vidno else []) + salad_ne_vidno(src.get('operations', ''))
                + ([] if re.search(r'Clore заказов \d', src.get('operations', '')) else ['Clore']))


def shapka(p, now):
    """Две строки: что принято из плана дня; остальное — отдельно и честно."""
    loc = now.astimezone(LONDON)
    z0 = f'Обход {loc:%H:%M} {DNI[loc.weekday()]} · '
    if not p['zadach']:
        return [z0 + 'реестр задач пуст', '❗ судить о готовности не по чему — проверить реестр']
    chasti = [f"открыто {p['otkryto']}"]
    chasti += [f"{imya} {p[k]}" for k, imya in (('bez_proverki', 'на 100 % без проверки'), ('zhdut', 'ждут приёмки')) if p[k]]
    if p['dobavleno'] or p['ubrano']:
        chasti.append(f"состав +{p['dobavleno']} −{p['ubrano']}")
    if p['ne_vidno']:
        chasti.append('не видно: ' + ', '.join(p['ne_vidno']))
    return [z0 + (f"принято {p['prinyato']} из {p['vsego']} по плану дня" if p['vsego'] else 'на день открытых задач не было'), '📋 ' + ' · '.join(chasti)]


def zagolovok(now):
    loc = now.astimezone(LONDON)
    return f'Обход {loc:%H:%M} {DNI[loc.weekday()]}'


def ocenki_otkrytyh(c, now, otkr, okna):
    """Z113: ход задачи — новейшее из пяти мест (hod.txt, окно рабочего, время в реестре, коммит с Zn, закрытие слова владельца с Zn), «стоит» — только если все
    старше порога. {Z: оценка hod_zadachi.ocenit}. Z127: ОДИН счёт и для шапки/короткой сводки, и для хвоста «❗ стоит N ч» в /plan — раньше хвост считался только
    по hod.txt и писал «Z99 стоит 71 ч», когда шапка и журнал показывали свежий ход."""
    import hod_zadachi as hz
    zhur = hz.zhurnal_zakrytiya(c)

    def ocenka(z, kom):
        h = posl_nabl(c, z['id'], 'hod_last')
        hod_txt = h[1] if h and h[2] == 'measured' else None
        dop = {'reestr': hz.vremya_reestra(z.get('kto'), now), 'zhurnal': zhur.get(z['id']), 'kommit': kom.get(z['id']), 'zz': z.get('zz_ts')}   # Z76 п. 2: + событие журнала задач
        if okna:
            import rabochie
            return hz.ocenit(hod_txt, okna['hod'].get(z['id']), z['id'] in okna['zanyaty'], dop, now, porog=rabochie.STOIT_CH, okna=True)
        return hz.ocenit(hod_txt, None, False, dop, now, porog=SVEZHO_CH, okna=False)

    ocenki = {z['id']: ocenka(z, {}) for z in otkr}
    kom = hz.kommity(now) if any(o['stoit'] is not None for o in ocenki.values()) and not os.environ.get('AD2_BEZ_SETI') else {}   # git — только когда есть кому «стоять»; тесты AD2 его не зовут
    if kom:
        ocenki = {z['id']: (ocenka(z, kom) if ocenki[z['id']]['stoit'] is not None else ocenki[z['id']]) for z in otkr}
    for z in ne_v_rabote_zhurnalom():                                # закрытая/в очереди/на паузе по журналу — не «стоит» (ни в шапке, ни в хвосте /plan)
        if z in ocenki and ocenki[z]['stoit'] is not None:
            ocenki[z] = dict(ocenki[z], stoit=None, ist=None)
    return ocenki


def sobrat(c, now, md=True, schetchiki=True, poluchatel=None):
    """Полная сводка. schetchiki=False — для /plan владельцу (Z104): только заголовок, без «принято N из M», «состав», «не видно», Salad/Clore;
    True — прежний вид для сверки с svodka-obhoda.md (sravnit)."""
    batch, rows = zadachi(c)
    bp = posl_batch(c, 'D04p')
    pok = {r for (r,) in c.execute("SELECT ref FROM legacy WHERE batch=? AND source='D04p'", (bp,))}
    zz = [dict(id=z, razdel=f[1], sut=f[2], pr=int(f[3]), kto=f[4], gde=f[6], chto=(f[7].strip() if len(f) > 7 else ''), napr=(f[8].strip() if len(f) > 8 else '')) for z, f, _ in rows]
    zhurnal_vmesto_reestra(zz, now)                                   # Z76 п. 2: тот же счёт, что в короткой сводке (/plan и короткий текст не расходятся)
    pri = None if schetchiki else priyomki(c, now, poluchatel)         # Z110 п. 1: полный /plan показывает приёмку (та же, что в коротком тексте); сверка с ручной — прежняя
    if schetchiki:
        z0, z1 = shapka(plan_dnya(c, now, zz), now)
        out = [('*' + esc(z0, md) + '*') if md else z0, esc(z1, md)]
    else:
        z0 = zagolovok(now)
        out = [('*' + esc(z0, md) + '*') if md else z0]
    k5p = k5_papka(rows)
    k5n = next((posl_nabl(c, z['id'], 'k5_status') for z in zz if papka(z['gde']) == k5p), None)
    if k5n and k5n[0] and k5n[1]:
        vozr = (now - datetime.fromisoformat(k5n[1])).total_seconds() / 3600
        k5 = k5n[0] if vozr <= SVEZHO_CH else \
            f'хода нет с {datetime.fromisoformat(k5n[1]).astimezone(LONDON):%d.%m %H:%M} ({round(vozr)} ч)'   # старое содержимое не выдавать за текущее
    else:
        k5 = 'хода ещё нет'
    k5 = k5 if len(k5) <= 90 else k5[:k5.rfind(' ', 0, 88)] + ' …'
    cyc = c.execute("SELECT snapshot FROM cycles ORDER BY slot_utc DESC LIMIT 1").fetchone()
    src = json.loads(cyc[0])['sources'] if cyc else {}
    chasti, vsego, net = [], 0, False
    for imya, _ in MASHINY:                                 # все машины kto.MASHINY, как в наблюдениях (20.12: было только algor и pakardev)
        n = c.execute("SELECT count(*) FROM workers WHERE node=? AND status<>'offline' AND session GLOB 'рабочий*'", (imya,)).fetchone()[0]
        if f'{imya} ?' in src.get('workers', '') or not cyc:
            net = True
            chasti.append(f'{imya} ?')
            continue
        vsego += n
        if n:
            chasti.append(f'{imya} {n}')
    rab = f'{vsego}+?' if net else vsego
    m = re.search(r'Salad машин (\d+)', src.get('operations', ''))
    salad = m[1] if m else '?'                              # прочитан (обход с 22.12) — число машин; нет — «?»
    m = re.search(r'Clore заказов (\d+)', src.get('operations', ''))
    clore = m[1] if m else '?'
    out += [esc(f'🎨 к5 · 100 товаров под этажи: {k5}', md),
            esc(f'👷 Рабочих {rab}: {" · ".join(chasti) or "нет"}' + (f' · 🖥 Salad {salad} машин · Clore {clore}' if schetchiki else ''), md)]
    v = stroka_vykladki(now)
    if v:
        out.append(esc(v, md))
    d = stroka_deneg(c)
    if d:
        out.append(esc(d, md))
    razdely = {}
    ocenki = ocenki_otkrytyh(c, now, [z for z in zz if z['pr'] < 100], shablon_okna(c, now))        # Z127: хвост «стоит» — по тому же счёту, что и шапка
    for z in zz:
        if z['pr'] >= 100 and z['id'] in pok:
            continue
        if pri and z['id'] in pri['prinyatye']:
            if z['id'] not in pri['k_vypusku']:                        # принята и уже названа в подтверждённом выпуске — как «показано», в плане не нужна
                continue
            z = dict(z, pr=100, prin=True)                             # принята по ревизии: в плане — «принято», что бы ни стояло в реестре
        razdely.setdefault(z['razdel'], []).append(z)
    for r, spis in razdely.items():
        out.append(('*' + esc(r, md) + '*') if md else r)
        for z in spis:
            znak = '✅' if z['pr'] >= 100 else ('🕓' if z['kto'].startswith('очередь') else '⏳')
            stroka = f"{znak} {z['id'].lstrip('Zz')}. {z['sut']} — " + ('принято' if z.get('prin') else f"{z['pr']} %")
            vozrast = (ocenki.get(z['id']) or {}).get('stoit') if z['pr'] < 100 else None
            if vozrast:
                stroka += f' · ❗ стоит {round(vozrast)} ч'
            out.append(esc(stroka, md))
    return out


# «кто» говорит, что задача ждёт внешнего (выкладки, пачки, кадров, проверки, владельца) — хода и не должно быть: не ❗, а строка ⏸
# (директор 18.12 14:07: «не прятать: одной строкой ⏸ ждут выкладки/владельца: N (номера)»). Тот же признак — у счётчика ложных ❗.
ZHDYOT = re.compile(r'выклад|в пачке|пачк|в main|жд[её]т|жду|пауз|владел|кадр|проверк|на сайте|приёмк', re.I)
MAKS_STROK_SHABLON = 45   # Z110 п. 4: сводка по образцу владельца (шапка, работники, ⛔️, ❓, 🎯, «Детально») длиннее строки на задачу; ещё и ≤ MAKS_ZNAKOV_SHABLON; /plan — без предела
MAKS_ZNAKOV_SHABLON = 3800  # лимит Telegram 4096 с запасом на экранирование
MAKS_STROK = 10         # Z104: строка на задачу; было 8 (владелец 18.12 «5–8 строк»); ❓14 директору — советую 10, лишнее «ещё N — в /plan»
MAKS_VOPROSOV = 3       # ❓ в сообщении — НОВЫЕ (с большими номерами) первыми, старые неотвеченные — в /plan (слово директора 28.12, ❓21: владелец старые уже видел)
KTO_ZNAKOV = 55
VOPROS = re.compile(r'^❓ \d+ · \S.* — советую \S.*$')   # Z110 п. 6: «❓ N · вопрос — советую …» — без номера задачи (владелец TG 4037); разбор и реестр — voprosy.py
SUT_ZNAKOV = 60


def kratko(sut):
    sut = sut.replace('🔥 ', '').strip()
    return sut if len(sut) <= SUT_ZNAKOV else sut[:sut.rfind(' ', 0, SUT_ZNAKOV - 1)].rstrip(' ,;:—') + ' …'


GOTOVYH_STROK = 3       # завершения с сутью; остальные — номерами одной строкой, чтобы ни одно не пропало в «ещё N»
ESHCHE_GOTOVY = '✅ ещё готовы: '


def gotovye_v_tekste(tekst):
    """Номера задач, чьё завершение названо в тексте сводки: «✅ Z53 · …», прежнее «✅ 53. …» и «✅ ещё готовы: Z39, Z40» → {'Z53', 'Z39', 'Z40'}."""
    out = set()
    for x in tekst.replace('\\', '').splitlines():
        m = re.match(r'✅ (?:Z(\d+[а-я]?) · |(\d+[а-я]?)\. )', x)    # Z104: новый вид; старый — в уже подтверждённых выпусках базы
        nom = [m[1] or m[2]] if m else re.findall(r'\d+[а-я]?', x) if x.startswith(ESHCHE_GOTOVY) else []
        out |= {'Z' + n for n in nom}
    return out


def soobshcheny(c):
    """Завершения, о которых владелец уже знает: список показанных (D04p) и тексты ПОДТВЕРЖДЁННЫХ выпусков (аудит 16 п. 6: 20.12 из 78
    готовых 28 ни разу не были названы в сводке — терялись в «ещё N» и в неотправленных выпусках)."""
    out = {r for (r,) in c.execute("SELECT ref FROM legacy WHERE batch=? AND source='D04p'", (posl_batch(c, 'D04p'),))}
    for (x,) in c.execute("SELECT r.text FROM reports r JOIN deliveries d ON d.report=r.id WHERE d.state='confirmed'"):
        out |= gotovye_v_tekste(x)
    return out


def kto_kratko(t):
    """Первая часть записи «кто» реестра (до «;», « — », «. »), ≤ KTO_ZNAKOV знаков: «что дальше / что мешает»."""
    t = re.split(r';| — |\. ', (t or '').replace('🔥 ', '').strip())[0].strip(' ,;:—')
    if len(t) <= KTO_ZNAKOV:
        return t
    cut = t.rfind(' ', 0, KTO_ZNAKOV - 1)
    return t[:cut if cut > 0 else KTO_ZNAKOV - 1].rstrip(' ,;:—') + ' …'


def hod_kratko(h):
    """Последняя строка хода без даты/времени в начале — запасной «дальше», когда «кто» пусто."""
    return kto_kratko(re.sub(r'^(?:\d{1,2}\.\d{2} )?\d{1,2}:\d{2} ', '', (h or '').strip()))


def hvost_zadachi(z, stoit_ch):
    """«дальше: …» / «ждёт: …» / «стоит N ч — …» одной фразой; пусто — нечего сказать честно."""
    kto = z.get('kto', '')
    x = kto_kratko(kto) or hod_kratko(z.get('hod'))
    if ZHDYOT.search(kto):
        x = re.sub(r'^(?:ждёт|жду|ждут)\s+', '', x)
        return f'ждёт: {x}' if x else 'ждёт внешнего'
    if kto.startswith('очередь'):
        return 'в очереди' if x == 'очередь' else x
    if stoit_ch:
        return f'стоит {round(stoit_ch)} ч' + (f' (последнее: {z["stoit_ist"]})' if z.get('stoit_ist') else '') + (f' — {x}' if x else '')
    return f'дальше: {x}' if x else ''


def razdelit_voprosy(voprosy):
    """→ (в сообщение ≤ MAKS_VOPROSOV — с БОЛЬШИМИ номерами, новые; в /plan — остальные; не по формату). Формат — «❓ N · вопрос — советую …» (старое «❓ N · ZNN · …» принимается, номер задачи убирается; без номера N
    или с номером задачи в тексте — не по формату); прочее владельцу не уходит."""
    import voprosy as vp
    horoshie, plohie = [], []
    for x in voprosy:
        if not x.strip():
            continue
        r = vp.razobrat(x)
        if r and r[0] is not None:
            horoshie.append(vp.stroka(*r))
        else:
            plohie.append(x)
    horoshie.sort(key=lambda x: int(re.match(r'❓ (\d+)', x)[1]))              # по номеру; в сообщение — последние MAKS_VOPROSOV (новые), в /plan — прежние, старые первыми
    return horoshie[-MAKS_VOPROSOV:], horoshie[:-MAKS_VOPROSOV], plohie


def kratkaya(zz, prezhde, stoit, now, voprosy=(), maks=MAKS_STROK, dop=(), soobshch=None, plan=None):
    """Короткая сводка (чистая функция). zz — задачи реестра [{id,sut,pr,kto,hod?}] (% только отсюда); prezhde — % реестра прошлого обхода
    {Z: %} (None — прошлого нет); soobshch — завершения, уже названные владельцу (None — считать по prezhde); stoit — {Z: часов без хода > SVEZHO_CH};
    voprosy — УЖЕ отобранные строки ❓ (razdelit_voprosy); dop — строки для владельца перед ❓ (❗ не видно рабочих, 🚀 выкладка идёт/красная). plan — не используется
    (счётчики владельцу не идут, Z104); оставлен в подписи для прежних вызовов.
    Строка на открытую задачу: «ЗНАК ZNN · суть · % · дальше/ждёт/стоит». Порядок: ✅ названные впервые → ❗ стоят → изменившиеся за обход
    (🆕, «было → стало») → ⏸ ждут → ⏳ прочие по порядку реестра → 🕓 очередь. Шапка + строки + ❓ ≤ maks; не влезло — «… ещё N — в /plan»."""
    loc = now.astimezone(LONDON)
    out = [f"*Обход {loc:%H:%M} {DNI[loc.weekday()]}*"]
    nom = lambda z: 'Z' + z['id'].lstrip('Zz')                                    # noqa: E731
    if not zz:
        return out + ['❗ реестр задач пуст — судить о готовности не по чему, проверить реестр'] + list(dop) + list(voprosy)
    stali = {z['id'] for z in zz if prezhde and z['pr'] == 100 and prezhde.get(z['id'], 0) < 100}   # в т. ч. переоткрытые и снова готовые
    nov = lambda z: z.get('prin') == 'novoe'                                      # noqa: E731 — принята по ревизии (приёмка), владельцу ещё не названа
    gotovy = [z for z in zz if nov(z) or (z['pr'] == 100 and not z.get('prinyata') and (z['id'] in stali or (soobshch is not None and z['id'] not in soobshch)))]
    gotovy.sort(key=lambda z: not (nov(z) or z['id'] in stali))                   # свежие — с сутью, прежние несообщённые — номерами
    gst = [f"✅ {nom(z)} · {kratko(z['sut'])} · " + ('принято' if nov(z) else 'принято (журнал задач)' if z.get('zakryta_zhurnal') and not z.get('prinyata') else '100 % без проверки' if z.get('prinyata') is False else '100 %')
           for z in gotovy[:GOTOVYH_STROK]]
    if len(gotovy) > GOTOVYH_STROK:
        gst.append(ESHCHE_GOTOVY + ', '.join(nom(z) for z in gotovy[GOTOVYH_STROK:]))
    otkr = []
    for n, z in enumerate(zz):
        if z['pr'] >= 100 or z.get('prinyata'):                                    # принятая по ревизии — не «открытая», что бы ни стояло в реестре
            continue
        was = prezhde.get(z['id']) if prezhde is not None else None
        zhdet = bool(ZHDYOT.search(z.get('kto', '')))
        ch = stoit.get(z['id'])
        izmen = prezhde is not None and (was is None or z['pr'] != was)
        if ch and not zhdet:
            znak, rang, kl = '❗', 1, -ch
        elif izmen:
            znak, rang, kl = ('🆕' if was is None else '⏸' if zhdet else '⏳'), 2, (0 if was is None else -abs(z['pr'] - was))
        elif zhdet:
            znak, rang, kl = '⏸', 3, 0
        elif z.get('kto', '').startswith('очередь'):
            znak, rang, kl = '🕓', 5, 0
        else:
            znak, rang, kl = '⏳', 4, 0
        pr = f"{was} → {z['pr']} %" if izmen and was is not None else f"{z['pr']} %"
        hv = hvost_zadachi(z, ch if not zhdet else None)
        otkr.append((rang, kl, n, f"{znak} {nom(z)} · {kratko(z['sut'])} · {pr}" + (f' · {hv}' if hv else '')))
    otkr.sort()
    stroki = gst + [x[3] for x in otkr]
    izm_net = not gotovy and not any(x[0] <= 2 for x in otkr)
    if prezhde is not None and izm_net and otkr:
        stroki = ['за обход без изменений'] + stroki
    if not stroki:
        stroki = ['открытых задач нет']
    q = list(dop) + list(voprosy)
    mesto = max(0, maks - len(out) - len(q))
    if len(gotovy) > 1 and len(stroki) > mesto and mesto - 1 < min(len(gotovy), GOTOVYH_STROK + 1):   # тесно — все готовые одной строкой
        stroki = [ESHCHE_GOTOVY + ', '.join(nom(z) for z in gotovy)] + [x for x in stroki[len(gst):]]
    if len(stroki) > mesto:
        stroki = stroki[:max(0, mesto - 1)] + [f'… ещё {len(stroki) - max(0, mesto - 1)} — в /plan']
    return out + stroki + q


def rezhim_po_napravleniyam():
    """Шаг 3 плана советника: «Детально» по направлениям (2–4 строки на направление) — только в режиме svodka_napravleniya=vkl (включает директор после тени); иначе — как было."""
    try:
        import resheniya
        return resheniya.rezhimy().get('svodka_napravleniya', 'ten') == 'vkl'
    except Exception:  # noqa: BLE001 — не прочитался режим: сводка прежняя
        return False


def napravleniya6_dlya_vypuska(c):
    """Пункт napravleniya6=vkl → (список [(№, название)], None) | (None, причина: не прочитан) | (None, None) — режим не vkl, выпуск прежний."""
    try:
        import resheniya
        if resheniya.rezhimy().get('napravleniya6', 'ten') != 'vkl':
            return None, None
    except Exception:  # noqa: BLE001 — режим не прочитался: прежний выпуск
        return None, None
    import napravleniya6 as n6
    return n6.iz_bazy(c)


def rezhim_razbora():
    """Шаг 4 плана советника: строка «Разбор 4 обходов» (razbor.py). off — нет; ten (по умолчанию) — владельцу ничего, строка идёт директору; vkl — строка в сводке владельцу."""
    try:
        import resheniya
        r = resheniya.rezhimy().get('svodka_razbor', 'ten')
        return r if r in ('off', 'ten', 'vkl') else 'ten'
    except Exception:  # noqa: BLE001 — не прочитался режим: владельцу ничего
        return 'off'


def shablon_okna(c, now):
    """Окна рабочих кодом для сводки (Z76): None — режим не vkl или данных нет; сводка не падает из-за них."""
    try:
        import svodka_shablon as shb
        return shb.okna_rabochih(c, now)
    except Exception:  # noqa: BLE001
        return None


def zakrytye_zhurnalom(d=None):
    """Z104 п. 4: задачи, ЗАКРЫТЫЕ в журнале задач (`zadacha zakryt … --proverka`, проверка обязательна) — приёмка идёт не через базу AD2 (verdicts/accepted),
    а через журнал; без этого «100 % без проверки» писалось и по закрытым с проверкой. Журнал не читается — пустое множество (сводка не падает)."""
    try:
        sys.path[:0] = [os.path.join(HERE, '..')]
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie(d)
        return {z for z, zs in st['z'].items() if zs['status'] == 'ZAKRYT'}
    except Exception:  # noqa: BLE001
        return set()


NE_V_RABOTE_ZHURNAL = ('ZAKRYT', 'OTMENENA', 'OCHERED', 'NOVAYA', 'PAUZA')   # по журналу задача НЕ в работе: закрыта, снята, в очереди, на паузе — «стоять» ей не за кем


def ne_v_rabote_zhurnalom(d=None):
    """Z127 (разбор сводки 16:32, TG 5570): {Z} задач, которые в журнале задач не в работе. «Стоит N ч» про такую — ложь: закрытую (Z129) показывали «стоит 2 ч» по
    СТАРОМУ проценту реестра, освобождённую/в очереди (Z90, Z102) — по последнему окну рабочего. Журнал не читается / сети нет (тесты) — пусто: как раньше."""
    if os.environ.get('AD2_BEZ_SETI'):
        return set()
    try:
        sys.path[:0] = [os.path.join(HERE, '..')]
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie(d)
        return {z for z, zs in st['z'].items() if zs['status'] in NE_V_RABOTE_ZHURNAL}
    except Exception:  # noqa: BLE001
        return set()


def zhurnal_vmesto_reestra(zz, now):
    """Z76 п. 2 (выпуск 25.12 21:31: Z60 «ждёт: отбор r5…» при возврате и SHA в main, Z130 «стоит 3 ч» при ПОМОЩИ r6): у каждой задачи со словарём zz — время последнего события
    журнала задач (`zz_ts`, считается ходом) и, если оно НОВЕЕ строки реестра, строка «кто» по журналу (hod_zadachi.kto_iz_zhurnala) вместо реестровой. Журнала нет — как раньше."""
    import hod_zadachi as hz
    ev = hz.sobytiya_zhurnala()
    for z in zz:
        e = ev.get(z['id'])
        if e:
            z['zz_ts'] = e['ts']
        nk = hz.kto_iz_zhurnala(z['kto'], e, now)
        if nk:
            z['kto'], z['kto_iz_zhurnala'] = nk, True


def kratkaya_iz_bazy(c, now, voprosy=(), md=True, proch=None, poluchatel=None, shablon=False, gotovoe='off', pokaz=None):
    """Короткая сводка из базы: реестр — последняя версия; прошлый обход — % из последней ДОШЕДШЕЙ сводки; застрявшие — ход > SVEZHO_CH.
    voprosy — строки ❓ директора: по формату — в текст (≤ MAKS_VOPROSOV), прочие — в /plan. proch — словарь-приёмник (None — не нужен) для того, что
    владельцу НЕ идёт: plan (plan_dnya — счётчики), direktoru (строки сбоев, 🤖 решения, выкладка в покое), voprosy_plan, voprosy_ne_po_formatu.
    shablon (Z110 п. 4–5): True — вид по образцу владельца (svodka_shablon.py: время, общая готовность из состава проекта, работники по серверам, ⛔️, ❓, 🎯, «Детально»);
    'plan' — тот же вид для /plan (+ этапы с весами и «как считается»). False — прежний вид Z104 (строка на задачу).
    gotovoe (pokazano.py, пункт svodka_gotovoe): 'off' — как раньше; 'ten' — текст прежний, но считается и кладётся в pokaz['ten'], что изменилось бы; 'vkl' — готовое показывается
    один раз и убирается. pokaz — словарь-приёмник: vyvedeny, otkryto (в снимок выпуска), nulevaya_klyuchi (нулевую точку пишет dostavka), ten."""
    import vladelec
    voprosy, _ = vladelec.otfiltrovat_voprosy(c, voprosy, now.isoformat() if getattr(now, 'tzinfo', None) else None)   # закрытые владельцем вопросы не повторяем
    _, rows = zadachi(c)
    zz = [dict(id=z, razdel=f[1], sut=f[2], pr=int(f[3]), kto=f[4], gde=f[6], chto=(f[7].strip() if len(f) > 7 else ''), napr=(f[8].strip() if len(f) > 8 else '')) for z, f, _ in rows]
    zhurnal_vmesto_reestra(zz, now)                                   # Z76 п. 2: событие журнала новее строки реестра — показываем его
    pri = priyomki(c, now, poluchatel)                                # Z110 п. 1: приёмка — по ревизии и событию accepted, не по % реестра
    zakryty = set() if os.environ.get('AD2_BEZ_SETI') else zakrytye_zhurnalom()   # Z104 п. 4: закрыто в журнале с проверкой — не «без проверки»
    for z in zz:
        z['prinyata'] = z['id'] in pri['prinyatye']
        z['zakryta_zhurnal'] = z['id'] in zakryty
        if z['zakryta_zhurnal'] and z['pr'] < 100:                    # Z76 (живой обход 26.12, Z60): закрыта в журнале, а % реестра отстал — не открытая, не ⏳
            z['pr'] = 100
        z['prin'] = 'novoe' if z['id'] in pri['k_vypusku'] else None
    cikly = c.execute('SELECT snapshot,slot_utc FROM cycles ORDER BY slot_utc DESC LIMIT 2').fetchall()
    prezhde = None
    for (rid,) in c.execute("""SELECT d.report FROM deliveries d JOIN history h ON h.subject=d.report AND h.kind='delivered'
                               WHERE d.state='confirmed' ORDER BY h.seq DESC LIMIT 1""").fetchall():   # «было» — из последней ДОШЕДШЕЙ сводки
        p = c.execute('SELECT snapshot FROM cycles WHERE slot_utc=?', (rid.split('/')[1],)).fetchone()
        prezhde = json.loads(p[0]).get('reestr') if p else None
    if prezhde is None and len(cikly) == 2:
        prezhde = json.loads(cikly[1][0]).get('reestr')
    if prezhde is None and len(cikly) == 2:                        # прошлый цикл старый (до 2e703a7e8, без % реестра) —
        b_now = posl_batch(c, 'D03')                                # «прежде» = предыдущая версия реестра (18.12: первый живой
        b_prev = c.execute("""SELECT i.digest FROM imports i WHERE i.rowid < (SELECT rowid FROM imports WHERE digest=?) AND EXISTS
                             (SELECT 1 FROM legacy l WHERE l.batch=i.digest AND l.source='D03') ORDER BY i.rowid DESC LIMIT 1""",
                           (b_now,)).fetchone()                     # выпуск 13:38 вышел без строк «изменилось»)
        if b_prev:
            prezhde = {ref: int(raw.split('\t')[3]) for ref, raw in c.execute(
                "SELECT ref,raw FROM legacy WHERE batch=? AND source='D03' AND ref GLOB 'Z[0-9]*'", (b_prev[0],))}
    stoit = {}
    for z in zz:
        h = posl_nabl(c, z['id'], 'hod_last') if z['pr'] < 100 else None
        if h and h[0]:
            z['hod'] = h[0]                                        # запасной «дальше», когда «кто» пусто
    okna = shablon_okna(c, now)                                    # Z76 (круг 2 Astra А6): при workers_v2=vkl ход — и по событиям рабочих, окно в ходе — не стоит
    otkr = [z for z in zz if z['pr'] < 100]
    ocenki = ocenki_otkrytyh(c, now, otkr, okna)
    for z in otkr:
        o = ocenki[z['id']]
        if o['svezho'] is not None:
            z['svezho'] = o['svezho']                              # ход свежий — иначе в образце «нет свежих данных»
        if o['stoit'] is not None:
            stoit[z['id']] = o['stoit']
            z['stoit_ist'] = o['ist']
    try:                                                           # AD2: сводка не падает из-за строк пп. 1–5
        import vosstanovlenie
        napr = vosstanovlenie.stroki_svodki(c, cikly[0][1]) if cikly else []
    except Exception as e:  # noqa: BLE001
        napr = [f'❗ AD2: строки сбоев не собраны ({type(e).__name__})']      # молчать нельзя: так 20.12 потерялся NameError
    dop = []
    dostavka = stroki_dostavki(now)                                # Z150-n7: путь каждой сдачи до тест-сайта (читаем файл сторожа доставки)
    v = stroka_vykladki(now)                                       # выкладка владельцу — только пока идёт или красная; в покое — директору
    vykladka_vladeltsu = None
    if v and (v.startswith('❗ Выкладка') or v.startswith('🚀 Выкладка: ⏳')):
        dop.append(v)
        vykladka_vladeltsu = v
    elif v:
        napr.append(v)
    d = stroka_deneg(c)                                            # аудит 17 п. 4: слова владельца про деньги — владельцу в сводке, первой строкой
    if d:
        dop.insert(0, d)
    p = plan_dnya(c, now, zz)
    rab = next((x for x in p['ne_vidno'] if x.startswith('рабочие ')), None)
    if rab:                                                        # от этого зависит, можно ли верить «стоит N ч» — это владельцу
        dop.append(f'❗ Не видно рабочих на: {rab[len("рабочие "):]} — «стоит N ч» по их задачам может быть неполным')
    v_text, v_plan, v_plohie = razdelit_voprosy(voprosy)
    if proch is not None:
        proch.update(plan=p, direktoru=napr + rashozhdeniya_priemki(zz, pri) + stroki_oshibok_reestra(c) + stroki_utro_zhurnala(c) + stroki_lozhnye_zhurnala(c), voprosy_plan=v_plan, voprosy_ne_po_formatu=v_plohie, priemka=pri)
    if shablon:
        import sostav as sg
        import svodka_shablon as shb
        sost, sha, prichina = sg.zagruzit()
        napr6, napr6_prichina = napravleniya6_dlya_vypuska(c)
        kw = dict(voprosy=v_text, dengi=d, vykladka=vykladka_vladeltsu, rab=shb.rabotniki(c, now), prinyatye=pri['prinyatye'],
                  dostavka=dostavka, sut_v_baze={z['id'] for z in zz}, sost=sost, sha=sha, prichina=prichina, prior=shb.prioritet(c, sost),
                  ne_vidno=[x for x in p['ne_vidno'] if not x.startswith('рабочие ')], soobshch=soobshcheny(c), c=c, podrobno=shablon == 'plan',
                  nepolnye=[x for x in dop if x.startswith('❗ Не видно рабочих')], po_napr=rezhim_po_napravleniyam(),
                  v_hode=okna.get('okna_zanyato', len(okna['zanyaty'])) if okna else None, svobodno=okna.get('okna_svobodno') if okna else None,
                  svobodnye_stroka=okna.get('svobodnye_svodka') if okna else None,
                  napr6=napr6, napr6_oshibka=napr6_prichina, prostoi=okna.get('prostoi') if okna else None, rab_voprosy=okna.get('rab_voprosy') if okna else None)
        rzb = rezhim_razbora()
        if rzb in ('ten', 'vkl'):                                         # разбор 4 прошлых выпусков и простоев (razbor.py): считает код, сбой — None, выпуск не срывается
            import razbor_obhodov as razbor
            rr = razbor.dlya_svodki(c, now, sost, reestr={z['id']: z['pr'] for z in zz}, gotovoe_vkl=gotovoe == 'vkl', poluchatel=poluchatel,
                                    napr6=napr6, zz=zz, naznach=(okna or {}).get('naznach'))      # Z76-n31: направления разбора — те же 6, что в блоке «по 6» (napr6=None — прежние)
            if rr is not None:
                if rzb == 'vkl':
                    kw['razbor'] = razbor.stroki(rr, podrobno=shablon == 'plan')
                elif shablon is True and proch is not None and 'direktoru' in proch:      # тень: владельцу текст прежний, директору — что было бы в строке
                    proch['direktoru'] = list(proch['direktoru']) + [f'тень svodka_razbor: {x}' for x in razbor.stroki(rr)]
        pk_ = None
        if gotovoe in ('ten', 'vkl') and shablon is True:             # «готовое — один раз» (pokazano.py): не для /plan и не для вида Z104
            uzhe, est = pk.istoriya(c, poluchatel)
            pk_ = dict(rezhim=gotovoe, uzhe=uzhe, nulevaya=not est)
        t = shb.kratkaya(zz, prezhde, stoit, now, pokaz=pk_, **kw)
        if pk_ is not None and pokaz is not None:
            pokaz.update(pk_)
            if gotovoe == 'ten':                                      # тень: владелец видит прежний текст; здесь — что изменилось бы при включении
                novyj = shb.kratkaya(zz, prezhde, stoit, now, pokaz=dict(pk_, rezhim='vkl'), **kw)
                pokaz['ten'] = dict(bylo=len(t), stalo=len(novyj), skryto=[x for x in t if x not in novyj], dobavleno=[x for x in novyj if x not in t])
    else:
        dop += [x for x in dostavka if x.startswith('❗')][:2]            # прежний короткий вид тесный: только самое срочное, остальное — в виде по образцу и /plan
        t = kratkaya(zz, prezhde, stoit, now, v_text, dop=dop, soobshch=soobshcheny(c))
    return [esc(x, md) if not (x.startswith('*') and x.endswith('*')) else ('*' + esc(x[1:-1], md) + '*' if md else x) for x in t]


def sravnit(nashe, ego):
    """Построчно. → список «строка N: база … | директор …»."""
    bad = []
    for n in range(max(len(nashe), len(ego))):
        a = nashe[n] if n < len(nashe) else '—'
        b = ego[n] if n < len(ego) else '—'
        if a != b:
            bad.append(f'строка {n + 1}: база «{a}» | директор «{b}»')
    return bad


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--seychas'); a.add_argument('--md', action='store_true'); a.add_argument('--sravnit')
    x = a.parse_args(argv)
    now = datetime.fromisoformat(x.seychas) if x.seychas else datetime.now(timezone.utc)
    with s.tx(x.db, True) as c:
        nashe = sobrat(c, now, md=x.md or bool(x.sravnit))
    print('\n'.join(nashe))
    if x.sravnit:
        with open(x.sravnit, encoding='utf-8') as f:
            ego = f.read().rstrip('\n').split('\n')
        bad = sravnit(nashe, ego)
        print(f'\nсверка с {x.sravnit}: ' + ('совпало построчно' if not bad else f'расхождений {len(bad)}'))
        for b in bad:
            print('  ❗ ' + b)
        return 1 if bad else 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
