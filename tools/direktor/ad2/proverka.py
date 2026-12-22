#!/usr/bin/env python3
"""AD2 · ПРОВЕРКА «МОЖНО ЛИ» — ОДНА для всех платных действий (аудит 17 п. 4–5; аудит Astra P0-1…P0-4, Б1–Б3, Б7; владелец TG 4093).

Зачем: слова владельца про деньги (vladelec.py) и состояние журналов (dozapis.kontrol) должны не лежать в базе, а останавливать действие.
Раньше проверка была отдельной функцией, которую никто не вызывал (Astra Б3). Теперь проверка стоит ВНУТРИ комплектных resources.order и resources.claim
(`vhod_order`/`vhod_claim` этого модуля; слово директора TG 4093 «❓29 да», хеши комплекта в test_ad2_kak_komplekt.py обновлены). ГРАНИЦА: AD2 охраняет только операции, заведённые
в AD2; драйверы Salad, Clore и шлюз Vercel AD2 не вызывают, их держат свои потолки (этап 2 — взятие операции в самих драйверах), а `mozhno` вызывают также выдача поручения
(`poruchenie.vydat(platnoe=…)`), выпуск указаний (`ukazaniya.vypustit(platnoe=…)`) и обе сводки (строка «платное стоит: причина»).

`mozhno(c, provajder, cel, summa, valyuta, …)` → dict(ok, prichiny, istochnik, srok, limit_operacii, limit_obshchij, mashin, potracheno, zarezervirovano,
kontrol). Ставит стоп (ok=False, причины списком), если ХОТЬ ЧТО-ТО неясно:
  • слова владельца: нет разрешения / отмена / срок / сумма не указана или отрицательная / сверх потолка (операции и общего) / неясное (`proverit`);
  • финансовое слово владельца, которое никто не разобрал (`neposmotrennye`) — платное стоит по ВСЕМ провайдерам, пока очередь не пуста (аудит-6 мелочь);
  • потраченное + зарезервированное + запрос больше общего потолка; расход неизвестен (резерв без верхней границы);
  • активных машин по цели уже столько, сколько разрешено;
  • перед запуском нужен остаток провайдера (не старше суток) и он меньше запроса;
  • контроль журналов (`ad2.kontrol`, пишет каждая дозапись): нет, старше 90 мин, срез не завершён, журнал недоступен/пуст при записях в базе, пропуски,
    потерянные правки, лишние записи, дубли, принятое начало файла изменилось.
Деньги — целые центы (USD); в операциях (`costs`, `r11.reserve`) — микро-доллары, 1 цент = 10 000.
"""
import json
import os
import re
import sqlite3
import sys
import unicodedata
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
import vladelec as v  # noqa: E402

PLATNYE = ('salad', 'clore', 'vercel')
SVEZHEST_KONTROLYA = timedelta(minutes=90)
MIKRO_V_CENT = 10_000
KIND_PLAT = 'ad2.plat'
KIND_PLAT_VZYATIE = 'ad2.plat.vzyatie'   # доработка-10: свежая запись взятия в работу (op, rev); триггер схемы требует её на КАЖДЫЙ переход платной операции в inflight
KIND_PLAT_STEND = 'ad2.plat.stend'       # доработка-9: заказ на стенде (проверки слов владельца нет) — отметка «операция заведена через order», в расход не считается
KODY_PROVERKI = ('staraya_redakciya', 'nepolnyj_otpechatok')          # записи `ad2.proverit`, которые стоят в очереди ручной проверки до `vozvrat` директора (аудит-4 К4)
OPERACII_ZANYATY =('queued', 'inflight', 'unknown', 'confirmed')     # машина занята до r11.stopped, в том числе после квитанции «confirmed» (Astra Н3)


def stroki_zhurnalov(c):
    """{(source, строка): строка журнала как dict} для слов владельца из журналов."""
    import import_tekushchee as imp
    return {(src, n): json.loads(raw) for src, n, raw in
            c.execute(f"SELECT source,line,raw FROM legacy WHERE source IN ({','.join('?' * len(imp.ZHURNALY))}) AND raw LIKE '%\"msg\"%'", tuple(imp.ZHURNALY))}


def otpechatok_slova(c, ref, stroki=None, msg=None):
    """Отпечаток содержания редакции слова: по строке журнала, откуда оно принято (`import_tekushchee.otpechatok`); строки журнала нет (слово принято иным путём) —
    по сводке содержания, записанной при приёме (`inbox.digest`), с префиксом «d»; нет и её — ''."""
    import import_tekushchee as imp
    try:
        ev = (stroki if stroki is not None else stroki_zhurnalov(c)).get((ref.split('/')[0], imp.stroka_ref(ref)))
    except (ValueError, IndexError):
        ev = None
    if ev:
        osn = imp.otpechatok(ev)
    else:
        r = c.execute('SELECT digest FROM inbox WHERE id=?', (msg,)).fetchone() if msg else None
        osn = 'd' + r[0][:16] if r and r[0] else ''
    if not osn or not msg:
        return osn
    # аудит-6 п.2: ПОЗДНЯЯ расшифровка голоса — новая редакция слова: её содержание входит в отпечаток; прежняя пометка («не деньги», решение по слову) на неё не переносится
    frag = sorted({d for (d,) in c.execute("SELECT digest FROM attachments WHERE msg=? AND kind='transcript_fragment'", (msg,))})
    return osn + ('+' + s.sha(json.dumps(frag))[:12] if frag else '')


def _provajder_slova(tekst):
    t = (tekst or '').lower()
    nashli = [p for p, slova in v.SLOVA_PROVAJDEROV.items() if any(x in t for x in slova)]
    return nashli[0] if len(nashli) == 1 else None


def fragmenty_slov(c):
    """{id слова: [начала присланных к нему расшифровок]} — голосовое «закину 10 долл.» читается так же, как текст."""
    fragmenty = {}
    for msg, raw in c.execute("""SELECT a.msg,l.raw FROM attachments a JOIN legacy l ON l.source=substr(a.ref,1,instr(a.ref,'/')-1)
                                 AND l.line=CAST(substr(a.ref,instr(a.ref,'/')+1) AS INTEGER) WHERE a.kind='transcript_fragment'"""):
        try:
            fragmenty.setdefault(msg, []).append(json.loads(raw).get('nachalo') or '')
        except ValueError:
            pass
    return fragmenty


def pohozhe_na_dengi(txt, fragmenty_slova=()):
    """Подсказка очереди: слово или его расшифровка содержат денежные слова. Только СОРТИРУЕТ очередь — ничего не снимает и не добавляет (аудит-5: слова не угадываем)."""
    return bool(v.DENGI.search((txt or '') + ' ' + ' '.join(fragmenty_slova)))


def zhivye_razresheniya(c, na=None):
    """[(время слова, rowid слова)] КАЖДОГО действующего разрешения владельца — из ЛЮБОГО бота и чата (аудит-6 п.1: один поток владельца): не переписанного, не просроченного,
    не отменённого, не мёртвого после архива (список razresheno из vladelec.sostoyanie)."""
    out = []
    for p in v.sostoyanie(c, na).values():
        for e in p['razresheno']:
            if e['bot'] in ('provajder', 'direktor') or e['perepisano']:
                continue
            out.append((e['t'], e['rowid']))
    return out


def neposmotrennye(c):
    """Очередь ручной проверки (Astra Н2; слово директора 21.12; аудит-3 К1, К4; аудит-5 «закрыто по умолчанию»): КАЖДОЕ слово владельца, которое директор не пометил, — «деньги»
    (событие `ad2.vladelec` со ссылкой на слово, `vladelec.zapisat_slovom`) или «не деньги» (`vladelec.razobrat` — только точная редакция с отпечатком, запись
    `ad2.vladelec.reshenie`). Пока в очереди есть хоть одно слово — платное стоит по ВСЕМ провайдерам. Слова угадывать НЕ пытаемся: регулярка денежных слов (`vladelec.DENGI`) только
    ставит `podskazka` и сортирует очередь (подсказанные первыми), никогда не добавляет и не снимает слово. Граница очереди — МОМЕНТ ПОСТУПЛЕНИЯ в базу (порядок записи
    `inbox.rowid`): «архив до среза» (`vladelec.arkhiv_do_sreza`, одна запись на базу) выводит из очереди слова до границы, НО (а) все разрешения, записанные по словам до границы,
    после архива не действуют (`vladelec.sobytiya`: `arkhiv_mertvo`), (б) слово до границы, стоящее ПОСЛЕ ЛЮБОГО действующего разрешения (любой бот и чат; по поступлению ИЛИ по времени слова; разрешение внесено после границы или с
    `--posle-arkhiva`), остаётся в очереди (аудит-6 п.1: поток владельца один). Слово, пришедшее позже границы с любой — хоть прежней — датой, в очереди. Пометка относится к ТОЧНОЙ редакции слова — новая правка снова
    в очереди. В очереди также записи `ad2.proverit` (вернулась прежняя редакция; неполный отпечаток повтора) — пока директор не разберёт `vozvrat:<ссылка>`; архив их НЕ снимает.
    Нейросеть не участвует.
    → [dict(vid 'slovo'|'vozvrat', id, bot, chat, mid, rev, received, nachalo, otpechatok, podskazka, provajder)] по порядку поступления, подсказанные слова — вперёд."""
    gr = v.granica_arkhiva(c)
    pomecheno = {}                                                    # (бот, чат, номер) → редакции с пометкой «деньги»/«не деньги»
    for e in v.sobytiya(c):
        if e['bot'] not in ('provajder', 'direktor') and not e['otp_ustarel']:      # аудит-6 п.2: событие по слову, у которого после записи появилась расшифровка, слово не закрывает
            pomecheno.setdefault((e['bot'], e['chat'], str(e['mid'])), set()).add(e['rev'])
    pometki = v.pometki_reshenij(c)
    for k, r in pometki.items():                                      # «не деньги» — только с отпечатком, равным текущему отпечатку редакции (аудит-3 К1)
        pomecheno.setdefault(k, set()).add(r)
    protiv = v.protivorechiya_redakcij(c)                             # аудит-6 п.3: новая редакция с более ранним временем — в очередь, пока директор не пометит её «не деньги»
    stroki = stroki_zhurnalov(c)
    fragmenty = fragmenty_slov(c)
    zhivye = zhivye_razresheniya(c) if gr else []
    out = []
    for rid, i, bot, chat, mid, rev, ref, rec in c.execute("SELECT rowid,id,bot,chat,mid,rev,body_ref,received FROM inbox ORDER BY rowid"):
        k3 = (bot, chat, str(mid))
        if max(pomecheno.get(k3, (0,))) >= rev and not (k3 in protiv and pometki.get(k3, 0) < rev):   # пометка новой редакции покрывает старые, не наоборот
            continue
        if gr and rid <= gr[0] and k3 not in protiv:                              # архив: слово — история, КРОМЕ слов ПОЗЖЕ любого действующего разрешения (аудит-6 п.1: любой бот и чат, по поступлению ИЛИ по времени слова)
            tw = v.vremya(rec, 'время слова')
            if not any(rid > rr or tw > tr for tr, rr in zhivye):
                continue
        import import_tekushchee as imp
        ev = stroki.get((ref.split('/')[0], imp.stroka_ref(ref))) or {}
        txt = ev.get('nachalo') or ''
        out.append(dict(vid='slovo', id=i, bot=bot, chat=chat, mid=int(mid), rev=rev, received=rec, nachalo=txt, otpechatok=otpechatok_slova(c, ref, stroki, i),
                        podskazka=pohozhe_na_dengi(txt, fragmenty.get(i, ())), provajder=_provajder_slova(txt)))
    out.sort(key=lambda w: not w['podskazka'])                                      # подсказанные вперёд, внутри — порядок поступления (сортировка устойчива)
    razobrany = {sub for (sub,) in c.execute('SELECT subject FROM history WHERE kind=?', (v.KIND_VOZVRAT_RESHENIE,))}
    for seq, sub, raw in c.execute("SELECT seq,subject,details FROM history WHERE kind='ad2.proverit' ORDER BY seq"):
        d = json.loads(raw)
        if d.get('kod') in KODY_PROVERKI and sub not in razobrany:                 # аудит-5 п.5: архив эти записи НЕ снимает — их разбирает только директор (vozvrat)
            out.append(dict(vid='vozvrat', id=sub, bot=d['bot'], chat=d['chat'], mid=int(d['mid']), rev=0, received='', nachalo='', otpechatok='', podskazka=False, provajder=None))
    return out


def finansovye_slova(c, provajder=None):
    """Совместимое имя: очередь `neposmotrennye` (провайдер не фильтрует — непомеченное слово останавливает платное по всем)."""
    return neposmotrennye(c)


def _centy(micros):
    return -(-micros // MIKRO_V_CENT)


def plat_sobytiya(c, provajder, cel=None):
    out = []
    for subj, raw in c.execute('SELECT subject,details FROM history WHERE kind=? ORDER BY seq', (KIND_PLAT,)):
        d = json.loads(raw)
        if d['provajder'] == provajder and (cel is None or d['cel'] == cel):
            out.append(dict(d, op=subj))
    return out


def raskhod(c, provajder, cel, isklyuchit_op=None, valyuta=None):
    """(потрачено, зарезервировано, неизвестно) в центах по операциям, созданным через `order` этого модуля. Неизвестно — число операций, у которых
    нет верхней границы расхода (их нельзя вычесть из потолка)."""
    potracheno = zarez = neizv = 0
    for e in plat_sobytiya(c, provajder, cel):
        if e['op'] == isklyuchit_op:
            continue
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        platno = sum(n for n, in c.execute('SELECT micros FROM costs WHERE op=? AND currency=?', (e['op'], e.get('valyuta', 'USD'))))   # в валюте операции (пул)
        drugaya = bool(valyuta) and e.get('valyuta', 'USD') != valyuta
        final = c.execute("SELECT 1 FROM history WHERE kind='r11.final' AND subject=?", (e['op'],)).fetchone()
        if drugaya:                                                   # другая валюта, чем запрос: суммы разных валют НЕ складываются (аудит-3, высокие) — потраченное/резерв в неё
            if platno > 0 or not (st and st[0] in ('cancelled', 'failed') or final):    # не входят, а сам факт расхода/резерва в другой валюте делает общий счёт «неизвестным» → стоп
                neizv += 1
            continue
        potracheno += _centy(platno) if platno > 0 else 0
        if st and st[0] in ('cancelled', 'failed', 'review') or final:  # review (стоп по проверке) резерв не держит: взять её нельзя, а потолок она не съедает (аудит-3, высокие)
            continue
        if e.get('upper') is None:
            neizv += 1
        else:
            zarez += max(0, _centy(e['upper']) - (_centy(platno) if platno > 0 else 0))
    return potracheno, zarez, neizv


def mashin_zanyato(c, provajder, cel, isklyuchit_op=None):
    """Сколько машин по цели занято (Astra Н3). Машина занята от постановки до `r11.stopped` — `confirmed` (машина взята и работает) ТОЖЕ занята; число машин
    берётся из события операции (`mashin`), а не «одна на операцию». Отменённая/проваленная без запуска и операция на ручной проверке (`review`) машину не держат."""
    n = 0
    for e in plat_sobytiya(c, provajder, cel):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        ostanovlena = c.execute("SELECT 1 FROM history WHERE kind='r11.stopped' AND subject=?", (e['op'],)).fetchone()
        if e['op'] != isklyuchit_op and st and st[0] in OPERACII_ZANYATY and not ostanovlena:
            n += e.get('mashin', 1)
    return n


PREDEL_MASHIN = {'salad': 50}                                            # общий предел машин провайдера (resources.capacity считает ОПЕРАЦИИ, а в операции машин может быть много)


def mashin_vsego(c, provajder, isklyuchit_op=None):
    """Сколько машин провайдера занято ПО ВСЕМ целям (аудит-3, высокие: общий предел 50 — машины, не операции): сумма `mashin` по занятым операциям."""
    n = 0
    for e in plat_sobytiya(c, provajder):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        ostanovlena = c.execute("SELECT 1 FROM history WHERE kind='r11.stopped' AND subject=?", (e['op'],)).fetchone()
        if e['op'] != isklyuchit_op and st and st[0] in OPERACII_ZANYATY and not ostanovlena:
            n += e.get('mashin', 1)
    return n


def kontrol_prichiny(c, na=None, dlya_peredachi=False):
    """Причины стопа по контролю журналов — запись `ad2.kontrol` самого свежего среза. Пусто — контроль свежий и чистый. Последняя по порядку записи запись без времени
    снятия среза — стоп сама по себе (аудит-3 В1: «поздняя запись без времени» не пропускается в пользу более ранней со временем). `dlya_peredachi` — совместимое имя:
    оборванный хвост журнала теперь стоп ВСЕГДА, не только при передаче роли."""
    n = v.vremya(na, 'na') if na else v.seychas()
    rows = c.execute("SELECT details,at FROM history WHERE kind='ad2.kontrol' ORDER BY seq").fetchall()
    if not rows:
        return ['контроль журналов ни разу не записан — нужна дозапись свежего среза (dozapis.py)']
    if not json.loads(rows[-1][0]).get('snyato'):
        return ['последняя запись контроля журналов без времени снятия среза — нужна дозапись свежего среза (dozapis.py): срез без времени снятия свежим не бывает']
    # Astra Н1: свежесть — по времени СНЯТИЯ среза (`snyato`, манифест), не по времени записи контроля: повтор старого среза право не возвращает.
    # Берётся контроль самого свежего СНЯТОГО среза; запись без времени снятия (до этой доработки) свежей не бывает.
    def snyato(r):
        t = json.loads(r[0]).get('snyato')
        return v.vremya(t, 'snyato') if t else None
    s_vremenem = [(snyato(r), i, r) for i, r in enumerate(rows) if snyato(r)]
    if not s_vremenem:
        return ['контроль журналов записан без времени снятия среза — нужна дозапись свежего среза (dozapis.py)']
    t_snyato, _, row = max(s_vremenem, key=lambda x: (x[0], x[1]))
    d = json.loads(row[0])
    why = []
    vozrast = n - t_snyato
    if t_snyato > n + timedelta(minutes=5):
        why.append(f'срез {d["srez"]} снят в будущем ({d["snyato"]}) — время среза недостоверно')
    if vozrast > SVEZHEST_KONTROLYA:
        why.append(f'контроль журналов старый: срез {d["srez"]} снят {d["snyato"][:16]}Z ({int(vozrast.total_seconds() // 60)} мин назад, допустимо {int(SVEZHEST_KONTROLYA.total_seconds() // 60)}) — '
                   f'нужен свежий срез и дозапись; повтор старого среза свежести не возвращает')
    if not d.get('zaversheno'):
        why.append(f'срез {d["srez"]} не завершён: {d.get("prichina")}')
    for z in d['zhurnaly']:
        nazv = f"журнал {z['bot']}"
        if z['status'] in ('nedostupen', 'net_v_srese'):
            why.append(f'{nazv}: {"недоступен" if z["status"] == "nedostupen" else "нет в срезе"} — платное и передача стоят, пока журнал не прочитан')
        elif z['status'] == 'pust' and z['v_baze']:
            why.append(f'{nazv}: файл пуст, а в базе {z["v_baze"]} слов — журнал обнулён?')
        for k, t in (('propuski', 'не принято слов'), ('propuski_redakcij', 'потеряно правок'), ('lishnie_v_baze', 'лишних записей в базе'), ('dubli_v_baze', 'дублей в базе')):
            if z[k]:
                why.append(f'{nazv}: {t} — {z[k]}')
        if not z['prefiks_ok']:
            why.append(f'{nazv}: принятое начало файла изменилось (журнал переписан)')
        if z['hvost_oborvan']:
            why.append(f'{nazv}: последняя строка не дописана')
    return why


def mozhno(c, provajder, cel, summa, valyuta, *, na=None, mashin=1, isklyuchit_op=None, vneshnie=0):
    """ОДНА проверка «можно ли» (см. шапку). summa — центы. vneshnie — машины провайдера ВНЕ этой базы (сверенный внешний парк, `external` комплекта): общий предел
    машин считается по внешним и внутренним ВМЕСТЕ (аудит-4 п.6). Сомнение — стоп с причиной."""
    s.check(type(vneshnie) is int and vneshnie >= 0, 'внешний парк: целое неотрицательное число машин')
    r = v.razresheno(c, provajder, cel, summa, valyuta, na)
    why = r['prichiny']
    pot, zar, neizv = raskhod(c, provajder, cel, isklyuchit_op, valyuta)
    r.update(potracheno=pot, zarezervirovano=zar)
    r['preduprezhdeniya'] = stend_na_boevoj(c)                          # метка стенда на боевой базе — ИГНОР с ❗ (Astra Н4): проверка идёт как обычно, предупреждение видно
    if r['ok'] or r.get('istochnik'):
        p = v.sostoyanie(c, na, provajder).get(provajder)
        potolki = [x for x in (r.get('limit_obshchij'), _potolok_razresheniya(p, cel)) if x is not None]
        if neizv and potolki:
            why.append(f'есть {neizv} операц. без верхней границы расхода или в другой валюте, чем запрос ({valyuta}) — общий потолок посчитать нельзя (валюты не складываются)')
        elif potolki and type(summa) is int and pot + zar + summa > min(potolki):
            why.append(f'общий потолок {min(potolki) / 100:g} {valyuta}: потрачено {pot / 100:g} + в резерве {zar / 100:g} + запрос {summa / 100:g} — больше')
        zan = mashin_zanyato(c, provajder, cel, isklyuchit_op)
        if r.get('mashin') is not None and zan + mashin > r['mashin']:
            why.append(f'машин по «{cel}»: занято {zan} + запрошено {mashin} больше разрешённых {r["mashin"]}')
        if provajder in PREDEL_MASHIN:
            vnutri = mashin_vsego(c, provajder, isklyuchit_op)
            if vneshnie + vnutri + mashin > PREDEL_MASHIN[provajder]:
                why.append(f'общий предел {PREDEL_MASHIN[provajder]} машин {provajder}: снаружи {vneshnie} + в базе {vnutri} + запрос {mashin} — больше (считаются машины, не операции)')
        if r.get('balans_pered_zapuskom'):
            o = p['ostatok']
            if not o:
                why.append('перед запуском нужен остаток провайдера не старше суток — подтверждения нет или оно устарело')
            elif o['valyuta'] != valyuta or (type(summa) is int and o['summa'] < summa):
                why.append(f"остаток по провайдеру {o['summa'] / 100:g} {o['valyuta']} на {o['na_moment'][:16]} — меньше запроса")
    why += kontrol_prichiny(c, na)
    r['kontrol'] = not kontrol_prichiny(c, na)
    r['ok'] = not why
    return r


BEZ_PLATNOGO = 'net'


def razobrat_platnoe(zapis):
    """CLI/объявление: «провайдер:цель:центы:валюта[:машин]» → кортеж (провайдер, цель, центы, валюта, машин) для `mozhno`; «net»/«нет» — платного действия нет."""
    z = str(zapis).strip()
    if z.lower() in (BEZ_PLATNOGO, 'нет'):
        return BEZ_PLATNOGO
    p = z.split(':')
    s.check(len(p) in (4, 5) and p[2].isdigit() and (len(p) == 4 or (p[4].isdigit() and int(p[4]) >= 1)),
            'платное: провайдер:цель:сумма_в_центах:валюта[:машин], например salad:k6:200:USD:2 — или «net»')
    return (p[0], p[1], int(p[2]), p[3], int(p[4]) if len(p) == 5 else 1)


DEKLARACIYA = re.compile(r'^[ \t>*#-]*ПЛАТНОЕ[ \t]*:[ \t]*(\S+)[ \t]*$', re.M | re.I)


PRIZNAKI_PLATNOGO = re.compile(r'аренд|машин|долл|деньг|бюджет|бакс|\$|€|£|₽|\b(?:usd|eur|gbp|rub)\b|рубл|руб(?!\w)|евро(?!\w)|оплат|плат[иь]|заплат|платн|salad|салад|clore|клор|vercel|версел|gpu|гпу', re.I)   # слова платного действия (аудит-4 К3)

# аудит-8 (К3, смена подхода — решение директора): суммы в тексте больше НЕ читаем (восемь кругов показали: регулярками разборщик обходится всегда), а только ищем «признак денег».
# Функция одна — для поручений (`poruchenie.vydat`) и указаний (`ukazaniya.vypustit`) через `proverit_platnoe`.
#   0. текст нормализуем: NFKC (полноширинные цифры), любые цифры Unicode (арабские и др.) → 0–9, любые пробелы → один пробел, невидимые знаки (Cf) убираем;
#      строку декларации «ПЛАТНОЕ: …» убирает вызывающий (`proverit_platnoe`, по сырому тексту — до нормализации, чтобы скрытую сумму не спрятать «под декларацию»);
#   1. признак денег — любое из: знак валюты (класс Unicode Sc и иероглифы 円 元 圓 圆 원); слово из 3 заглавных латинских букв (USD, BRL, CNY …) или код валюты малыми буквами рядом
#      (≤ 2 слов) с числом; корень денежного слова (русские и английские: долл, бакс, руб, р, евро, юан, иен, цент, коп, фунт, стоим, цен, оплат, плат, купи, аренд, тариф, счёт, кошел …);
#   2. объявлено «ПЛАТНОЕ: нет» и есть хоть один признак — стоп, число не важно;
#   3. объявлена сумма: каждое число в окне ±3 слов от признака — только простая запись «N», «N,NN», «N.NN» не больше объявленной; любое другое число рядом, множитель
#      (тыс, к, k, млн, миллион …), число прописью около валюты, диапазон, многоточие, чужая валюта, валюта без числа — стоп. Сомнение = стоп (цена — лишние стопы, см. отчёт Z109).
_DENEZHNYE_IEROGLIFY = '円元圓圆원'
_SIMV_ISO = {'$': 'USD', '€': 'EUR', '£': 'GBP', '₽': 'RUB'}
# аудит-8 (доп. директора): слова из 3 заглавных букв, которые НЕ валюты — только точное совпадение; ни одного кода ISO 4217 (проверяет тест)
_NE_VALYUTY = frozenset('ADR SHA CPU RAM GPU API PDF URL UTF UTC HTTP SSD HDD VPN DNS SSH TCP UDP JPG PNG GLB CSV JSON'.split())
# буквы-двойники (латиница ↔ кириллица): текст проверяется в трёх видах — как есть, все двойники в кириллицу, все двойники в латиницу; признаки и причины складываются
_CYR_DVOJ, _LAT_DVOJ = 'рсеоахукмтвнРСЕОАХУКМТВН', 'pceoaxykmtbhPCEOAXYKMTBH'
_V_KIRILLICU = str.maketrans(_LAT_DVOJ, _CYR_DVOJ)
_V_LATINICU = str.maketrans(_CYR_DVOJ, _LAT_DVOJ)
_ISO_MALYE = frozenset('usd eur gbp rub cny jpy chf uah kzt byn aud cad pln czk sek nok dkk inr aed usdt usdc rmb brl mxn krw hkd sgd nzd zar thb idr myr vnd ils egp sar'.split())
# (регулярка от начала слова в нижнем регистре, вид: val — валюта | ctx — слово про оплату, валюта ISO, мелкая единица — центы/копейки)
_SLOVA_DENEG = (
    (r'долл|бакс|dollar|buck', 'val', 'USD', False),
    (r'рубл|руб(?![а-яё])|р$|ruble|rouble', 'val', 'RUB', False),
    (r'евро(?!п)|euro(?!p)|eur$', 'val', 'EUR', False),
    (r'фунт|pound', 'val', 'GBP', False),
    (r'юан|yuan', 'val', 'CNY', False),
    (r'иен|yen', 'val', 'JPY', False),
    (r'цент(?!р)|cents?$', 'val', 'USD', True),
    (r'коп(?:$|ейк|еек)|kopek|kopeck', 'val', 'RUB', True),
    (r'стоим|цен(?!тр)|оплат|плат(?!форм)|заплат|купи|покуп|аренд|тариф|сч[её]т(?!чик)|кошел|пополн|баланс|депозит|кредит|деньг|бюджет|price|cost|pay(?!load)|buy|rent|budget|money', 'ctx', None, False),
)
_MNOZH_SLOVO = re.compile(r'тыс|тыщ|млн|млрд|милл|лям|сотн|сотен|mln|bln|mil$|million|billion|thousand|hundred')
_MNOZH_BUKVA = frozenset({'k', 'к', 'm', 'м', 'kk', 'кк', 'mm', 'b', 'e', 'е'})          # сразу после числа: «5к», «2 k», «1e3»
_CH_KRUPNYE = re.compile(r'десят\w*|одиннадцат\w*|двенадцат\w*|тринадцат\w*|четырнадцат\w*|пятнадцат\w*|шестнадцат\w*|семнадцат\w*|восемнадцат\w*|девятнадцат\w*|двадцат\w*|тридцат\w*|сорок\w*|'
                         r'пятьдесят\w*|шестьдесят\w*|семьдесят\w*|восемьдесят\w*|девяност\w*|сто|ста|стам|двест\w*|трист\w*|четырест\w*|пятьсот\w*|шестьсот\w*|семьсот\w*|восемьсот\w*|девятьсот\w*|'
                         r'ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety')
_CH_MALYE = re.compile(r'нул\w*|ноль|одн\w*|один\w*|дв(?:а|е|ух|ум|умя)|тр(?:и|ёх|ех|ем|емя)|четыр\w*|пят\w*|шест\w*|сем(?:ь|и|ью)|восем\w*|восьм\w*|девят\w*|пар(?:а|у|ы)|полтор\w*|'
                       r'zero|one|two|three|four|five|six|seven|eight|nine|half')
_TOK = re.compile(r'''
   (?P<id>(?<![^\W_])(?:[^\W\d_]+\d+){2,}[^\W\d_]*|(?<![^\W_])(?:\d+[^\W\d_]+){2,}\d*|(?<![^\W_])(?!(?i:rs|kr)\d)(?![pPрР]\d\d)(?:[A-Za-z]{1,2}|[а-яёА-ЯЁ])\d+(?![^\W\d_]))
  |(?P<num>\d+(?:[.,'’_·]\d+)*(?:[ ]\d+(?:[.,'’_·]\d+)*)*)
  |(?P<cyr>[а-яёА-ЯЁ]+)
  |(?P<lat>[A-Z]{3,}(?=[a-z])|[A-Z]{2,}|[A-Z]?[a-z]+|[A-Z])
  |(?P<oth>\S)''', re.X)
_PROSTOE_CHISLO = re.compile(r'\d+(?:[.,]\d{1,2})?')


def normalizovat_tekst(tekst):
    """Нормализация текста перед поиском признаков денег (аудит-8, п.0)."""
    t = str(tekst).replace('\\n', ' ').replace('\\r', ' ').replace('\\t', ' ').replace('\\"', '"')       # текст указания приходит json-строкой
    t = unicodedata.normalize('NFKC', t)
    out = []
    for ch in t:
        cat = unicodedata.category(ch)
        if cat == 'Nd':
            out.append(str(unicodedata.decimal(ch)))
        elif cat == 'Cf':
            continue
        elif ch.isspace() or cat in ('Zs', 'Zl', 'Zp'):
            out.append(' ')
        elif ch in '٫٬':
            out.append('.' if ch == '٫' else ',')
        else:
            out.append(ch)
    return ''.join(out)


def _tokeny(t):
    """[(вид: num|word|sym|id, текст, начало, конец)] — знаки препинания не входят (слово = место в списке)."""
    out = []
    for m in _TOK.finditer(t):
        k, x = m.lastgroup, m.group(0)
        if k == 'oth':
            if unicodedata.category(x) == 'Sc' or x in _DENEZHNYE_IEROGLIFY:
                k = 'sym'
            else:
                continue
        elif k in ('cyr', 'lat'):
            k = 'word'
        out.append((k, x, m.start(), m.end()))
    return out


def _dengi_odin(t, objavleno):
    """Признаки денег в тексте (аудит-8). `objavleno` — None («ПЛАТНОЕ: нет») или (центы, валюта). → (признаки, причины):
    признаки — все найденные признаки денег (метки); причины — почему объявленная сумма не покрывает текст (пусто — покрывает; при None не считаются, стоп по самому признаку)."""
    toks = _tokeny(t)
    n = len(toks)
    chisla = [i for i, x in enumerate(toks) if x[0] == 'num']
    signaly = []                                                       # (место, вид, валюта ISO | None, мелкая единица, метка)
    for i, (k, x, a, b) in enumerate(toks):
        if k == 'sym':
            signaly.append((i, 'val', _SIMV_ISO.get(x), False, x))
        elif k == 'word':
            low = x.casefold()
            ryadom = any(abs(j - i) <= 2 for j in chisla)
            if ryadom and x not in _NE_VALYUTY and (re.fullmatch(r'[A-Z]{3}|USDT|USDC', x) or low in _ISO_MALYE):
                signaly.append((i, 'val', x.upper(), False, x))
                continue
            if ryadom and low in ('rs', 'kr'):                                 # рупия / кроны рядом с числом — деньги (Rs500 — тоже, см. _TOK)
                signaly.append((i, 'val', None, False, x))
                continue
            if low == 'р' and not _r_ryadom(t, toks, i, chisla):               # одинокое «р» — рубли только вплотную к числу («500 р.», «2 тыс. р.»), не «P-072»
                continue
            for rx, vid, iso, mel in _SLOVA_DENEG:
                if re.match(rx, low):
                    signaly.append((i, vid, iso, mel, x))
                    break
    priznaki = sorted({sg[4] for sg in signaly})
    if objavleno is None:
        return priznaki, []
    centy, val = objavleno
    pr = []
    pokryto = {}                                                       # место числа → признаки, в окне которых оно стоит
    for sg in signaly:
        i, vid, iso, _mel, metka = sg
        lo, hi = max(0, i - 3), min(n - 1, i + 3)
        okno = [j for j in range(lo, hi + 1) if toks[j][0] == 'num']
        if vid == 'val':
            if iso != val:
                pr.append(f'валюта «{metka}» — не объявленная {val}')
            if not okno:
                pr.append(f'валюта «{metka}» без числа рядом')
        for j in okno:
            pokryto.setdefault(j, []).append(sg)
        for j in range(lo, hi + 1):
            if toks[j][0] != 'word':
                continue
            low = toks[j][1].casefold()
            if _MNOZH_SLOVO.match(low) or _CH_KRUPNYE.fullmatch(low) or (vid == 'val' and _CH_MALYE.fullmatch(low)):
                pr.append(f'около «{metka}» слово «{toks[j][1]}» (множитель или число прописью)')
    for j, sgs in sorted(pokryto.items()):
        _k, x, a, b = toks[j]
        blizko = min(abs(sg[0] - j) for sg in sgs)
        sosedi = [sg for sg in sgs if abs(sg[0] - j) == blizko]
        sosedi = [sg for sg in sosedi if sg[1] == 'val'] or sosedi        # при равенстве — валюта важнее слова про оплату
        melkoe = all(sg[3] for sg in sosedi)
        if not _PROSTOE_CHISLO.fullmatch(x):
            pr.append(f'число «{x}» записано не простой записью «N» / «N,NN»')
            continue
        znach = Decimal(x.replace(',', '.'))
        if (znach if melkoe else znach * 100) > centy:
            pr.append(f'число {x} больше объявленной суммы {centy / 100:g} {val} — расход сверх объявленного')
        if j + 1 < n and toks[j + 1][0] == 'word' and toks[j + 1][1].casefold() in _MNOZH_BUKVA:
            pr.append(f'после числа «{x}» буква-множитель «{toks[j + 1][1]}»')
        for sosed, gap in ((j - 1, t[toks[j - 1][3]:a] if j else ''), (j + 1, t[b:toks[j + 1][2]] if j + 1 < n else '')):       # диапазон: тире/многоточие между числом и числом/валютой
            if 0 <= sosed < n and gap.strip(' ') and (set(gap.strip(' ')) <= set('-–—−~‐') or set(gap.strip(' ')) == {'.'} and len(gap.strip(' ')) >= 2):
                if toks[sosed][0] in ('num', 'sym') or any(sg[0] == sosed for sg in signaly):
                    pr.append(f'около числа «{x}» диапазон или многоточие')
    return priznaki, sorted(set(pr))


def _r_ryadom(t, toks, i, chisla):
    """Одинокое «р» — рубли, если оно само по себе слово (не часть «GРU») и число стоит вплотную (между ними только пробелы и точки: «500 р.», «р. 500») или через одно слово-множитель
    («2 тыс. р.», «5 к р.»); дефис и прочие знаки («P-072») — не рубли."""
    _k, _x, a_, b_ = toks[i]
    if (a_ > 0 and t[a_ - 1].isalpha()) or (b_ < len(t) and t[b_].isalpha()):
        return False
    for j in chisla:
        if j == i - 1 and not t[toks[j][3]:toks[i][2]].strip(' '):                                   # «500 р.»
            return True
        if j == i + 1 and t[toks[i][3]:toks[j][2]].strip(' ') in ('', '.'):                         # «р. 500»
            return True
        if j == i - 2:                                                                               # «2 тыс. р.»
            m = toks[i - 1]
            if m[0] == 'word' and (_MNOZH_SLOVO.match(m[1].casefold()) or m[1].casefold() in _MNOZH_BUKVA):
                if not t[toks[j][3]:m[2]].strip(' ') and t[m[3]:toks[i][2]].strip(' ') in ('', '.'):
                    return True
    return False


def dengi_v_tekste(tekst, objavleno=None):
    """Признаки денег в тексте (аудит-8). `objavleno` — None («ПЛАТНОЕ: нет») или (центы, валюта). → (признаки, причины):
    признаки — все найденные признаки денег (метки); причины — почему объявленная сумма не покрывает текст (пусто — покрывает; при None не считаются, стоп по самому признаку).
    Текст проверяется в трёх видах (как есть / двойники в кириллицу / двойники в латиницу), результаты складываются."""
    t = normalizovat_tekst(tekst)
    pri, pr = set(), set()
    for var in (t, t.translate(_V_KIRILLICU), t.translate(_V_LATINICU)):
        a, b = _dengi_odin(var, objavleno)
        pri |= set(a)
        pr |= set(b)
    return sorted(pri), sorted(pr)


def deklaraciya_v_tekste(tekst):
    """Объявление платного действия в тексте брифа — ОДНА строка «ПЛАТНОЕ: нет» или «ПЛАТНОЕ: провайдер:цель:центы:валюта[:машин]» (аудит-3 К3). → 'net' | кортеж | None (нет
    строки); больше одной строки — Conflict (какая из них правда, неизвестно)."""
    najdeno = DEKLARACIYA.findall(tekst or '')
    s.check(len(najdeno) <= 1, 'в тексте несколько строк «ПЛАТНОЕ:» — должна быть одна')
    return razobrat_platnoe(najdeno[0]) if najdeno else None


def _norm(platnoe):
    if platnoe == BEZ_PLATNOGO:
        return BEZ_PLATNOGO
    s.check(isinstance(platnoe, (tuple, list)) and len(platnoe) in (4, 5), 'платное действие поручения/указания надо назвать: (провайдер, цель, сумма_центы, валюта[, машин]) или явно «net»')
    return tuple(platnoe) + ((1,) if len(platnoe) == 4 else ())


KIND_PODOZR = 'ad2.podozrenie'


def _podozrenie(c, subekt, vid, objavleno, podskazki, telo):
    """Доработка-9: признаки денег в тексте — ПОДСКАЗКА, не блок. Пишет событие `ad2.podozrenie` и строку для сводки директора («бриф Zn: … при ПЛАТНОЕ: нет — проверь»);
    тот же текст того же брифа/указания второй раз не пишется (отпечаток). Ничего не останавливает: деньги тратит вызов провайдера, а не текст, и барьер на нём — `mozhno`."""
    if not podskazki:
        return None
    subekt = subekt or '?'
    otp = s.sha(telo)[:12]
    if c.execute("SELECT 1 FROM history WHERE kind=? AND subject=? AND json_extract(details,'$.otpechatok')=?", (KIND_PODOZR, subekt, otp)).fetchone():
        return None
    stroka = f'{vid} {subekt}: ' + '; '.join(podskazki) + f' при ПЛАТНОЕ: {objavleno} — проверь'
    s.audit(c, KIND_PODOZR, subekt, 'proverka', podskazki=list(podskazki), objavleno=objavleno, otpechatok=otp, stroka=stroka)
    return stroka


def stroki_podozrenij(c, chasov=48, maks=3):
    """Строки сводки директора про подозрения последних `chasov` часов (одинаковые не повторяются): «🔎 бриф Zn: … — проверь»; больше `maks` — «(и ещё N)». Нет — ''."""
    uvideli, stroki = set(), []
    for (raw,) in c.execute("SELECT details FROM history WHERE kind=? AND at>=strftime('%Y-%m-%dT%H:%M:%fZ','now',?) ORDER BY seq DESC", (KIND_PODOZR, f'-{int(chasov)} hours')):
        st = json.loads(raw).get('stroka')
        if st and st not in uvideli:
            uvideli.add(st)
            stroki.append(st)
    if not stroki:
        return ''
    return '\n'.join('🔎 ' + x for x in stroki[:maks]) + (f'\n🔎 (и ещё {len(stroki) - maks})' if len(stroki) > maks else '')


def proverit_platnoe(c, platnoe, objavleno, *teksty, subekt=None, vid='бриф'):
    """Проверка «можно ли» для поручений и указаний (Astra Б3; слово директора 21.12; аудит-3 К3; доработка-9 — решение советника, ответ 3).
    БЛОКОМ (Conflict) остаётся только то, что проверяется точно: `platnoe` названо ВСЕГДА (не по умолчанию); то же самое объявлено в самом тексте строкой «ПЛАТНОЕ: …» (`objavleno`:
    «net» или кортеж, `deklaraciya_v_tekste`; нет строки или она не равна названному — Conflict); при названной сумме — общая проверка `mozhno` (с числом машин; слова владельца,
    потолки, журналы), не прошла — Conflict.
    ПОДСКАЗКОЙ (событие `ad2.podozrenie` + строка директору, `subekt` — задача, `vid` — «бриф»/«указание») стало всё, что ищется по свободному тексту (проверка текста на деньги в принципе не
    сходится — девять кругов Astra): слова платных провайдеров и признаки платного действия (`PRIZNAKI_PLATNOGO`) при «net»; признак денег (`dengi_v_tekste`, самый широкий вариант — аудит-8б);
    при объявленной сумме — числа рядом с признаком не в простой записи или сверх объявленного, провайдер в тексте не тот, что объявлен, признаки платного без названного провайдера.
    Строка «ПЛАТНОЕ:» в поиск не входит (аудит-5 п.4). → результат `mozhno` | None."""
    platnoe = _norm(platnoe)
    s.check(objavleno is not None, 'в тексте поручения/указания нет строки «ПЛАТНОЕ: нет» или «ПЛАТНОЕ: провайдер:цель:центы:валюта[:машин]» — платное действие надо объявить')
    s.check(_norm(objavleno) == platnoe, f'объявленное в тексте платное действие {objavleno!r} не равно проверяемому {platnoe!r} — проверка относится к тому, что на самом деле выдаётся')
    telo = DEKLARACIYA.sub('', ' '.join(str(x) for x in teksty))
    t = telo.lower()
    nashli = [p for p, slova in v.SLOVA_PROVAJDEROV.items() if any(x in t for x in slova)]
    priznaki = sorted({m.group(0).lower() for m in PRIZNAKI_PLATNOGO.finditer(telo)})
    priznaki_deneg, prichiny_deneg = dengi_v_tekste(telo, None if platnoe == BEZ_PLATNOGO else (platnoe[2], platnoe[3]))
    podskazki = []
    if platnoe == BEZ_PLATNOGO:
        if nashli:
            podskazki.append(f'назван платный провайдер «{", ".join(nashli)}»')
        if priznaki:
            podskazki.append(f'признак платного действия «{", ".join(priznaki)}»')
        if priznaki_deneg:
            podskazki.append(f'признак денег «{", ".join(priznaki_deneg)}»')
        _podozrenie(c, subekt, vid, 'нет', podskazki, telo)
        return None
    if priznaki and not nashli:
        podskazki.append(f'признак платного действия «{", ".join(priznaki)}», а провайдер в содержании не назван')
    if not set(nashli) <= {platnoe[0]}:
        podskazki.append(f'объявлен провайдер {platnoe[0]}, а в тексте названы «{", ".join(nashli)}»')
    if prichiny_deneg:
        podskazki.append('деньги записаны не так, как объявлено («' + '; '.join(prichiny_deneg) + '»)')
    r = mozhno(c, platnoe[0], platnoe[1], platnoe[2], platnoe[3], mashin=platnoe[4])
    s.check(r['ok'], 'платное действие не разрешено: ' + '; '.join(r['prichiny']))
    _podozrenie(c, subekt, vid, f'{platnoe[0]}:{platnoe[1]}:{platnoe[2]}:{platnoe[3]}', podskazki, telo)
    return r


def tekst(r):
    osn = 'можно: ' + (r.get('istochnik') or '') if r['ok'] else 'стоп: ' + '; '.join(r['prichiny'])
    return osn + ''.join('\n' + x for x in r.get('preduprezhdeniya') or [])             # ❗ про метку стенда на боевой — видно и при «можно», и при «стоп»


def stop_obshchij(c, na=None):
    """Общие причины стопа платного без привязки к цели — для строки сводки: контроль журналов, неразобранные финансовые слова, неясное по провайдерам."""
    why = kontrol_prichiny(c, na)
    ocher = neposmotrennye(c)
    if ocher:
        why.append(f"слов владельца без пометки директора: {len(ocher)} (первое {ocher[0]['bot']}/{ocher[0]['chat']}/{ocher[0]['mid']}) — «деньги» или «не деньги», vladelec.py ochered")
    why += stend_na_boevoj(c)
    for prov, p in v.sostoyanie(c, na).items():
        why += [f"{prov}: {x['prichina']}" for x in p['proverit'][:2]]
    return why


def _potolok_razresheniya(p, cel):
    for x in (p or {}).get('razresheno', []):
        if x['cel'] == cel and x['summa'] is not None:
            return x['summa']
    return None


# ---------- платные операции: проверка ВНУТРИ комплектных resources.order/claim (Z109, Astra Б3; слово директора TG 4093 «❓29 да») ----------

KIND_STEND = 'ad2.stend'
BOEVAYA_UMOLCH = '~/.local/state/remlab/ad2/ad2.sqlite'


def put_bazy(c):
    """Настоящий путь файла базы этого соединения (PRAGMA database_list); у базы в памяти — пусто."""
    for _, imya, fajl in c.execute('PRAGMA database_list'):
        if imya == 'main' and fajl:
            return os.path.realpath(fajl)
    return ''


def boevaya(c):
    """База — БОЕВАЯ (живая теневая база директора: AD2_BOEVAYA_BAZA или ~/.local/state/remlab/ad2/ad2.sqlite). Копии боя (репетиции, приёмка) — другие файлы."""
    return put_bazy(c) == os.path.realpath(os.path.expanduser(os.environ.get('AD2_BOEVAYA_BAZA') or BOEVAYA_UMOLCH))


def metka_stenda(c):
    """Метка стенда ЭТОЙ базы (аудит-3 К5): запись ad2.stend с id экземпляра базы (project.instance), с записанным режимом базы (`rezhim`) и с ПУТЁМ файла, на котором метка
    поставлена (`put`). Чужая метка, метка без режима и метка, чей путь не равен текущему (действующую базу с меткой перенесли или скопировали в другое место), стендом
    не считаются: стенд — это база, которую пометил стенд там, где она лежит."""
    inst, rezhim = c.execute('SELECT instance,mode FROM project').fetchone()
    put = put_bazy(c)
    for (raw,) in c.execute('SELECT details FROM history WHERE kind=?', (KIND_STEND,)):
        d = json.loads(raw)
        # аудит-4 К5: записанный режим базы должен РАВНЯТЬСЯ действующему project.mode (метку поставили на базе в этом режиме; база переведена дальше — метка не действует)
        if d.get('instance') == inst and d.get('rezhim') and d['rezhim'] == rezhim and d.get('put') == put:
            return True
    return False


def pometit_stend(c):
    """ТОЛЬКО стенды репетиции и тесты на копиях/временных базах (f_ispolnenie.repeticiya, scenarii.e15): платное там — имитатор провайдера, проверка слов
    владельца не нужна. Метка пишется в history вместе с id экземпляра базы и действует только на базе-стенде (Astra Н4); на БОЕВОЙ базе не пишется
    вовсе (Conflict), а уже стоящая там метка игнорируется с ❗ (stend_na_boevoj)."""
    s.check(not boevaya(c), 'метка стенда на боевой базе не ставится')
    if not metka_stenda(c):
        s.audit(c, KIND_STEND, 'stend', 'stend', prichina='репетиция/стенд: платное — имитатор провайдера', instance=c.execute('SELECT instance FROM project').fetchone()[0],
                rezhim=c.execute('SELECT mode FROM project').fetchone()[0], put=put_bazy(c))


def _stend(c):
    """Платное идёт без проверки слов владельца ТОЛЬКО если: на базе есть метка стенда ЭТОГО экземпляра и база не боевая."""
    return metka_stenda(c) and not boevaya(c)


def stend_na_boevoj(c):
    """❗ Метка стенда лежит в боевой базе: она игнорируется, проверка слов владельца идёт как обычно. → [текст] | []."""
    if boevaya(c) and c.execute('SELECT 1 FROM history WHERE kind=?', (KIND_STEND,)).fetchone():
        return ['❗ в боевой базе стоит метка стенда — игнорируется, платное проверяется как обычно; метку внёс чужой код — разобрать']
    return []


def valyuta_operacii(c, permit):
    """Валюта операции — валюта ПУЛА заказа (resources.define), не всегда USD (Astra В)."""
    import resources as r11
    scope = r11.read(c, 'scope', permit)
    pool = r11.read(c, 'pool', scope['pool']) if scope else None
    s.check(pool, 'платное: пул заказа не найден — валюта неизвестна')
    return pool['currency']


def _pisat(c, kind, subject, actor, **details):
    """ЕДИНСТВЕННЫЙ путь записи событий `ad2.plat*` (доработка-10): триггер схемы `ad2_history_plat` пускает такие записи в history только пока в `ad2_gate` есть строка;
    строку ставит эта функция на время одной записи — открывает и закрывает её внутри ОДНОЙ явной транзакции (в автокоммите отказ: калитка не успевает стать видимой другим). Через `store.audit` и любой общий путь запись `ad2.plat*` отказывается."""
    s.check(c.in_transaction, 'ad2: калитка открывается только внутри явной транзакции (запись ad2.plat* вне транзакции отказана)')
    # доработка-12: весь чужой код (сериализация details, `__str__`/`items`/`__iter__` переданных объектов) выполняется ДО открытия калитки; пока она открыта — только наши INSERT/DELETE
    kind, subject, actor = str(kind), str(subject), str(actor)
    telo = s.encode(details)
    sobytie = s.uid()
    c.execute('INSERT OR IGNORE INTO ad2_gate(k) VALUES(1)')
    try:
        c.execute('INSERT INTO history(event_id,correlation,kind,actor,subject,details) VALUES(?,?,?,?,?,?)', (sobytie, subject, kind, actor, subject, telo))
    finally:
        c.execute('DELETE FROM ad2_gate')


def vhod_order(c, item, permit, provider, cel, upper, mashin=1, external=None):
    """Вызывается из resources.order до создания операции. Платная операция без проверки не создаётся. → dict для записи `ad2.plat` | None (стенд / повтор)."""
    if _stend(c):
        return dict(stend=True)
    s.check(provider in PLATNYE and cel, 'платное: провайдер из списка и цель (cel) обязательны')
    prev = c.execute('SELECT id FROM operations WHERE intent=?', (s.sha(s.encode(['r11', item, permit])),)).fetchone()
    if prev and c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_PLAT, prev[0])).fetchone():
        return None
    s.check(upper is not None and type(upper) is int and upper >= 0, 'платная операция без верхней границы расхода не создаётся')
    s.check(type(mashin) is int and mashin >= 1, 'платное: число машин — целое от 1')
    valyuta = valyuta_operacii(c, permit)
    r = mozhno(c, provider, cel, _centy(upper), valyuta, mashin=mashin, vneshnie=external if type(external) is int and external >= 0 else 0)
    s.check(r['ok'], 'платное не разрешено: ' + '; '.join(r['prichiny']))
    return dict(provajder=provider, cel=cel, upper=upper, summa=_centy(upper), valyuta=valyuta, mashin=mashin, istochnik=r['istochnik'])      # число машин и валюта — в событии


def posle_order(c, t, op, vh):
    if vh and vh.get('stend'):
        if not c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_PLAT_STEND, op)).fetchone():
            _pisat(c, KIND_PLAT_STEND, op, t[2], stend=True)
        return
    if vh and not c.execute('SELECT 1 FROM history WHERE kind=? AND subject=?', (KIND_PLAT, op)).fetchone():
        _pisat(c, KIND_PLAT, op, t[2], **vh)


def vhod_claim(c, op, external=None):
    """Вызывается из resources.claim до взятия в работу: проверка повторяется В МОМЕНТ взятия (слова владельца и журналы могли измениться; внешний парк — тот же `external`)."""
    if _stend(c):
        return
    row = c.execute('SELECT target FROM operations WHERE id=?', (op,)).fetchone()
    s.check(row, 'операции нет')
    if row[0] in PLATNYE:
        e = c.execute('SELECT details FROM history WHERE kind=? AND subject=?', (KIND_PLAT, op)).fetchone()
        s.check(e, 'платная операция создана мимо проверки «можно ли» — не берётся')
        d = json.loads(e[0])
        r = mozhno(c, d['provajder'], d['cel'], d['summa'], d.get('valyuta', 'USD'), mashin=d.get('mashin', 1), isklyuchit_op=op,
                   vneshnie=external if type(external) is int and external >= 0 else 0)    # те же валюта и число машин, что при заказе
        s.check(r['ok'], 'платное не разрешено сейчас: ' + '; '.join(r['prichiny']))


def pered_vzyatiem(c, op, external=None):
    """Вызывается из resources.claim СРАЗУ перед `s.claim` (UPDATE → inflight). Платная операция: «можно ли» проверяется заново (`vhod_claim`), и только после успеха в этой же
    транзакции пишется `ad2.plat.vzyatie` (op, rev задачи). Триггер схемы пускает платную операцию в inflight, только если записей `vzyatie` по ней БОЛЬШЕ, чем её прежних
    взятий (`claimed`): старое разрешение, запись стенда и повтор после REPLACE не проходят. На копии стенда (метка не на своём пути) `vhod_claim` требует боевую запись `ad2.plat`."""
    vhod_claim(c, op, external)
    row = c.execute('SELECT o.target,d.rev FROM operations o JOIN decisions d ON d.id=o.decision WHERE o.id=?', (op,)).fetchone()
    s.check(row, 'операции нет')
    if row[0] in PLATNYE:
        _pisat(c, KIND_PLAT_VZYATIE, op, 'proverka', rev=row[1], stend=bool(_stend(c)))


def order(c, t, job, version, permit, item, provider, upper, *, cel, external=None, mashin=1):
    """Совместимое имя: то же, что resources.order с целью (проверка стоит внутри комплектной функции)."""
    import resources as r11
    return r11.order(c, t, job, version, permit, item, provider, upper, external=external, cel=cel, mashin=mashin)


def claim(c, t, op, *, external=None):
    import resources as r11
    return r11.claim(c, t, op, external=external)


def pereschitat_ochered(c, provajder, na=None):
    """После отмены/ограничения/нового слова владельца: операции провайдера в очереди, которым проверка уже отказывает, → `review` (триггер op_guard
    разрешает queued→review); взять их нельзя. → список (операция, причина)."""
    out = []
    for e in plat_sobytiya(c, provajder):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        if st and st[0] == 'queued':
            r = mozhno(c, provajder, e['cel'], e['summa'], e.get('valyuta', 'USD'), na=na, mashin=e.get('mashin', 1), isklyuchit_op=e['op'])
            if not r['ok']:
                c.execute("UPDATE operations SET status='review' WHERE id=? AND status='queued'", (e['op'],))
                _pisat(c, 'ad2.plat.stop', e['op'], 'proverka', provajder=provajder, cel=e['cel'], prichiny=r['prichiny'][:3])
                out.append((e['op'], r['prichiny'][0]))
    vozvrat_iz_proverki(c, provajder, na)
    return out


def vozvrat_iz_proverki(c, provajder, na=None):
    """Операция на ручной проверке (`review`, поставлена `pereschitat_ochered`), которой проверка снова РАЗРЕШАЕТ ход (стоп снят: исправленное слово владельца, свежий срез,
    разобранная очередь): комплектный триггер `op_guard` допускает из `review` только `cancelled` (в очередь она не возвращается), поэтому она ОТМЕНЯЕТСЯ — резерв и машины
    освобождаются — и пишется `ad2.plat.vozvrat`: заказать заново можно новой попыткой (новый ключ item в scope, `resources.order`: «new approved attempt required»).
    До снятия стопа `review` резерва не держит (`raskhod`) и машин не занимает (`OPERACII_ZANYATY`). → [операции]."""
    out = []
    for e in plat_sobytiya(c, provajder):
        st = c.execute('SELECT status FROM operations WHERE id=?', (e['op'],)).fetchone()
        if st and st[0] == 'review' and not c.execute("SELECT 1 FROM history WHERE kind='ad2.plat.vozvrat' AND subject=?", (e['op'],)).fetchone():
            r = mozhno(c, provajder, e['cel'], e['summa'], e.get('valyuta', 'USD'), na=na, mashin=e.get('mashin', 1), isklyuchit_op=e['op'])
            if r['ok']:
                c.execute("UPDATE operations SET status='cancelled' WHERE id=? AND status='review'", (e['op'],))
                _pisat(c, 'ad2.plat.vozvrat', e['op'], 'proverka', provajder=provajder, cel=e['cel'],
                        prichina='стоп снят: операция из ручной проверки отменена, резерв освобождён; заново — новой попыткой (новый ключ item)')
                out.append(e['op'])
    return out


def pereschitat_vse(c, na=None):
    """Стоп мог сняться словом директора, свежим срезом или разбором очереди — то же пересчитать по всем платным провайдерам комплекта."""
    return [(p, pereschitat_ochered(c, p, na)) for p in ('salad', 'clore')]


def zavershit_srez(papka):
    """ТОЛЬКО для стендов и тестов: довести папку до завершённого среза, как srez.sh — недописанный хвост журналов отрезан (в базу он не входит),
    недостающие журналы принимающих ботов созданы пустыми (на базе без их слов это допустимо), SHA256SUMS записан последним. Боевой срез делает srez.sh."""
    import hashlib
    import import_tekushchee as imp
    os.makedirs(papka, exist_ok=True)
    for imya, _ in imp.ZHURNALY.values():
        p = os.path.join(papka, imya)
        if os.path.exists(p):
            raw = open(p, 'rb').read()
            open(p, 'wb').write(raw[:raw.rfind(b'\n') + 1])
        elif not os.path.exists(p + '.nedostupen'):
            open(p, 'wb').close()
    import dozapis as dz
    if not os.path.exists(os.path.join(papka, dz.SNYATO)):           # время снятия — как у srez.sh (файл внутри среза, под хешем манифеста)
        open(os.path.join(papka, dz.SNYATO), 'w', encoding='utf-8').write(v.seychas().strftime('%Y-%m-%dT%H:%M:%SZ') + '\n')
    for imya in dz.OBYAZATELNYE:                                     # обязательные файлы среза (реестр, главные, блокнот…): у стенда без них — пустые
        if not os.path.exists(os.path.join(papka, imya)):
            open(os.path.join(papka, imya), 'wb').close()
    with open(os.path.join(papka, 'SHA256SUMS'), 'w', encoding='utf-8') as f:
        for imya in sorted(x for x in os.listdir(papka) if x != 'SHA256SUMS'):
            f.write(f"{hashlib.sha256(open(os.path.join(papka, imya), 'rb').read()).hexdigest()}  {imya}\n")
    return papka


def srez_iz_bazy(db, papka):
    """ТОЛЬКО для стендов: журналы, как они принесены в базу (legacy), → завершённый срез. Так стенд передаёт роль, не обходя проверку журналов."""
    import import_tekushchee as imp
    os.makedirs(papka, exist_ok=True)
    with s.tx(db, True) as c:
        for zs, (imya, _) in imp.ZHURNALY.items():
            rows = c.execute('SELECT raw FROM legacy WHERE source=? GROUP BY line ORDER BY line', (zs,)).fetchall()
            open(os.path.join(papka, imya), 'w', encoding='utf-8').write(''.join(r[0] + '\n' for r in rows))
    return zavershit_srez(papka)


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser(description='можно ли платное действие (только чтение)')
    a.add_argument('db')
    a.add_argument('provajder')
    a.add_argument('cel')
    a.add_argument('summa', type=int, help='центы')
    a.add_argument('--valyuta', default='USD')
    a.add_argument('--na')
    a.add_argument('--mashin', type=int, default=1, help='сколько машин запрашивается (по умолчанию одна)')
    a.add_argument('--vneshnie', type=int, default=0, help='сколько машин провайдера уже занято вне базы (сверенный внешний парк); предел машин — внешние + внутренние вместе')
    x = a.parse_args()
    with s.tx(x.db, True) as c:
        r = mozhno(c, x.provajder, x.cel, x.summa, x.valyuta, na=x.na, mashin=x.mashin, vneshnie=x.vneshnie)
        print(tekst(r))
        sys.exit(0 if r['ok'] else 2)


# ---------- доработка-9/10: триггеры нижнего слоя на платные цели ----------
# С доработки-10 триггеры живут в самой схеме `db/001.sql` (между строками AD2-ZASHCHITA-НАЧАЛО/КОНЕЦ) — в любой новой базе, для любого кода, без загрузки этого файла.
# Для баз, рождённых до доработки-10, `dozalit_bazu` ставит тот же блок и меняет дайджест схемы ОДНОЙ транзакцией (BEGIN IMMEDIATE; идемпотентно, гонка двух процессов безопасна).
# Чужой код (без этого файла) такую старую базу не откроет вовсе: store.tx отвечает «migration mismatch» — защита закрывается, а не открывается.
# Сообщение «ad2: …» от триггера на выходе из `s.tx` становится `s.Conflict`.
# Граница честно: сырая запись SQL в базу (INSERT в history/ad2_gate, REPLACE с recursive_triggers=OFF, правка схемы) — вне охраны AD2; на боевой базе пишет только код AD2.
# Защита от чужого кода с правом записи — права файла базы (этап 2). Драйверы Salad, Clore и шлюз Vercel AD2 не вызывают — их держат свои потолки.
BLOK_NACHALO = '-- AD2-ZASHCHITA-NACHALO'
BLOK_KONEC = '-- AD2-ZASHCHITA-KONEC'
STARYJ_DAJDZHEST = 'a4eaeda5b00bd1e145adb914bcf0b34ef44223ea3c615460a1d34ee5b27076f1'      # дайджест схемы комплекта до блока (db/001.sql без блока защиты)
DAJDZHEST_10 = 'ff67e781f06027411f0bb8bf9bbc24d648bdafb57c95c1be65c6a74f85762c04'          # схема доработки-10 (7a05a946b): блок со счётным телом триггера взятия
STARYE_DAJDZHESTY = (STARYJ_DAJDZHEST, DAJDZHEST_10)


def blok_zashchity(sql=None):
    sql = sql if sql is not None else s.SQL.read_text(encoding='utf8')
    return sql[sql.index(BLOK_NACHALO):sql.index(BLOK_KONEC) + len(BLOK_KONEC)]


_connect0 = getattr(s.connect, '_ad2_connect0', s.connect)            # комплектный connect — им пользуется сама дозаливка (без рекурсии)


def dozalit_bazu(path, tiho=False):
    """Старая база (дайджест схемы — один из STARYE_DAJDZHESTY) получает блок защиты и новый дайджест одной транзакцией: каждый триггер блока сперва `DROP TRIGGER IF EXISTS`, затем
    `CREATE` (старое тело одноимённого триггера НЕ остаётся — доработка-11, путь 5). Новая/уже дозаправленная/чужая база — ничего не делает."""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return False
    sql = s.SQL.read_text(encoding='utf8')
    blok = blok_zashchity(sql)
    c = _connect0(path)
    try:
        if c.execute('PRAGMA user_version').fetchone()[0] != 1:
            return False
        row = c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone()
        if not row or row[0] not in STARYE_DAJDZHESTY:
            return False
        sbros = ''.join('DROP TRIGGER IF EXISTS %s;\n' % imya for imya in re.findall(r'^CREATE TRIGGER (\w+)', blok, re.M))
        starye = ','.join("'%s'" % x for x in STARYE_DAJDZHESTY)
        c.executescript('BEGIN IMMEDIATE;\n' + sbros + blok + "\nUPDATE schema_versions SET digest='" + s.sha(sql) + "' WHERE version=1 AND digest IN (" + starye + ");\nCOMMIT;")
        return True
    except sqlite3.OperationalError:
        if not tiho:
            raise
        return False
    finally:
        c.close()


def _s_zashchitoj():
    """Оборачивает комплектные `s.connect` (проверка дайджеста схемы у КАЖДОГО входа в базу: старая — дозаливка, чужая — отказ, как в `s.tx`) и `s.tx` (отказ нашего триггера → Conflict)."""
    if s.tx.__dict__.get('_ad2_zashchita'):
        return
    tx0 = s.tx

    def connect(path):
        c = _connect0(path)
        if c.execute('PRAGMA user_version').fetchone()[0] != 1:
            return c
        tekushchij = s.sha(s.SQL.read_text(encoding='utf8'))
        try:
            row = c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone()
        except sqlite3.OperationalError:
            return c
        if row == (tekushchij,):
            return c
        c.close()
        if row and row[0] in STARYE_DAJDZHESTY:
            dozalit_bazu(path)
            c = _connect0(path)
            if c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone() == (tekushchij,):
                return c
            c.close()
        raise s.Conflict('migration mismatch')

    connect._ad2_connect0 = _connect0

    @contextmanager
    def tx(path, read=False):
        try:
            with tx0(path, read) as c:
                yield c
        except Exception as e:      # noqa: BLE001 — только отказ нашего триггера становится Conflict
            if not isinstance(e, s.Conflict) and str(e).startswith('ad2:'):
                raise s.Conflict(str(e)) from e
            raise

    tx._ad2_zashchita = True
    s.connect, s.tx = connect, tx


_s_zashchitoj()
