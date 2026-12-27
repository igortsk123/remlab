#!/usr/bin/env python3
"""AD2 · ДОЗАПИСЬ СРЕЗА ПО СМЕЩЕНИЮ в ту же теневую базу (T-20261217-ai-director-2, §2 п. 4; kit/MIGRATION.md п. 4:
«первичная загрузка в пустую базу, затем воспроизведение новых событий от сохранённых позиций; повтор того же входа не меняет результат»).

Вход — папка среза тех же имён, что у import_tekushchee (srez.sh). Одна транзакция:
  • журнал (D05) — только дописанное после сохранённой позиции; позиция = байты и SHA уже принятого начала файла. Начало файла
    не совпало (журнал переписан, а не дописан) — отказ, ничего не записано. msg → inbox: ключ бот+чат+номер+редакция (аудит 16 п. 2) —
    то же содержание ещё раз — повтор, пропуск и счёт; другое под тем же номером — новая редакция, прежняя и её решение целы;
    tekst → attachments последней редакции; номер есть в нескольких чатах — не привязывается, счёт; zakryt → legacy;
  • второй журнал (D05p, journal-pakardev.jsonl — бот pakardev, 20.12) — так же, со СВОЕЙ позицией (нет — с начала файла); его
    номера пересекаются с algor, поэтому бот в базе — с суффиксом (import_tekushchee.ZHURNALY); файла в срезе нет — не читается;
    общие строки двух журналов = один файл взят дважды (20.12 11:07 под именем algor лежал журнал pakardev) — отказ;
  • реестр (D03) — изменился → полная новая версия строк в legacy; новая задача → tasks (legacy) + наблюдение + алиасы; у старой —
    новое наблюдение %, новые TG; суть поменялась — наблюдение title (новая редакция — решение директора, не дозаписи);
    задача пропала из реестра — список, ничего не удаляется;
  • остальные файлы (D02, D04, D04p, D06, D08, блокнот) — изменились → новая версия строк; D04 → наблюдения % для задач (только ⏳).
Показанные ✅ (D04p) назад не уходят (аудит 16 п. 3): файла нет или из него пропала задача, которая в реестре по-прежнему 100 %, — отказ,
иначе сводка объявила бы старые завершения заново.
Тот же срез повторно — already_imported. Позиция пишется событием history `ad2.poziciya`.

    python dozapis.py БАЗА ПАПКА_СРЕЗА
"""
import argparse
import collections
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
from import_tekushchee import (BLOKNOT, DO_PERVOGO_PRIYOMA, FAYLY, POKAZANO, ZHURNALY, bot_zhurnala, expand, istochnik_bota, otpechatok, redakciya,  # noqa: E402
                               stroka_ref, zapomnit)
from nablyudeniya import posl_batch  # noqa: E402
import razbor as rz  # noqa: E402
import reestr as rst  # noqa: E402  — одно правило чтения реестра (7 или 8 полей, TG, ошибочная строка)

NEDOSTUPEN = '.nedostupen'     # srez.sh: журнал не достали — рядом лежит <файл>.nedostupen с причиной (пустой файл журнала — это «пуст», не «недоступен»)
ISTOCHNIKI = {'D02': FAYLY[2], 'D04': FAYLY[4], 'D06': FAYLY[6], 'D08': FAYLY[8], 'D04p': POKAZANO, 'B-scratch': BLOKNOT}


def poziciya(c, istochnik='D05'):
    """(байты, sha, строк) принятого начала журнала источника: последнее событие ad2.poziciya этого источника (у событий до 20.12 поля
    istochnik нет — это D05); нет события: у D05 — строки первичного импорта, у второго журнала (D05p) — начало файла."""
    r = c.execute("""SELECT details FROM history WHERE kind='ad2.poziciya' AND coalesce(json_extract(details, '$.istochnik'), 'D05')=?
                     ORDER BY seq DESC LIMIT 1""", (istochnik,)).fetchone()
    if r:
        p = json.loads(r[0])
        return p['bajty'], p['sha'], p['strok']
    if istochnik != 'D05':
        return 0, s.sha(b''), 0
    b0 = c.execute('SELECT digest FROM imports ORDER BY rowid LIMIT 1').fetchone()[0]
    lines = [x for (x,) in c.execute("SELECT raw FROM legacy WHERE batch=? AND source='D05' ORDER BY line", (b0,))]
    t = ''.join(x + '\n' for x in lines).encode()
    return len(t), s.sha(t), len(lines)


def razbor_ustarel(c, t03):
    """Текст реестра тот же, а правило разбора (reestr.py) другое: строки, отмеченные в базе ошибочными, ≠ ошибочные по нынешнему правилу → версию реестра
    переписать. Иначе сверка после дозаписи (proverit_c, по нынешнему правилу) откатывает КАЖДУЮ дозапись (27.12 12:54: пустой TG у Z147 стал исправным
    в 81238fded, в базе Z147 оставалась отметкой «error» — «реестр 156 ≠ последняя версия в базе 155: ['Z147']»)."""
    b = posl_batch(c, 'D03')
    if not b:
        return False
    v_baze = {i for (i,) in c.execute("SELECT line FROM legacy WHERE batch=? AND source='D03' AND ref=?", (b, rst.OSHIBKA))}
    return v_baze != {x['i'] for x in rst.razobrat(t03) if x['vid'] == 'oshibka'}


def versiya(c, source):
    """Текст последней версии файла в базе (строки legacy последнего среза с этим источником) или None."""
    b = posl_batch(c, source)
    if not b:
        return None
    return '\n'.join(x for (x,) in c.execute('SELECT raw FROM legacy WHERE batch=? AND source=? ORDER BY line', (b, source)))


def soderzhanie(line):
    """Отпечаток содержания сообщения строки журнала (`import_tekushchee.otpechatok`: хеш полного текста, а у строк до патча — вид и первые 80
    символов) — им отличаем повтор от правки (Astra В1)."""
    return otpechatok(json.loads(line))


def obshchie_stroki(zhurnaly):
    """Сколько сообщений лежит дословно одинаково в двух журналах одного среза: у разных ботов таких быть не может."""
    nabory = [{x for x in zh.split(b'\n') if x and json_msg(x)} for zh in zhurnaly.values()]
    return len(set().union(*(a & b for k, a in enumerate(nabory) for b in nabory[k + 1:])))   # любая пара журналов (их стало три)


def json_msg(x):
    try:
        return json.loads(x).get('t') == 'msg'
    except ValueError:
        return False                                              # недописанная последняя строка


@contextlib.contextmanager
def _soedinenie(db):
    """`db` — путь (своя транзакция) ИЛИ уже открытое соединение внутри чужой транзакции (первичный импорт: журналы всех ботов — одной фиксацией, Astra В4)."""
    if isinstance(db, sqlite3.Connection):
        yield db
    else:
        with s.tx(db) as c:
            yield c


def raskhozhdeniya(c, istochnik, zh, strok0, predel=5):
    """Принятые строки журнала (первые strok0), которые в файле теперь другие: [(номер строки с 1, принятый текст или None, строка файла)], не больше predel.
    Принятый текст — дословно из legacy (его кладёт приём). Файл короче принятого — пустой список (это откат, не правка)."""
    prinyato = {k: raw for k, raw in c.execute('SELECT line,raw FROM legacy WHERE source=? AND line<=? ORDER BY batch', (istochnik, strok0))}
    stroki = zh.decode('utf-8', 'replace').split('\n')
    out = []
    for k in range(1, min(strok0, len(stroki) - 1) + 1):
        if prinyato.get(k) != stroki[k - 1]:
            out.append((k, prinyato.get(k), stroki[k - 1]))
            if len(out) >= predel:
                break
    return out


def _gde_raskhozhdenie(c, zs, zh, bajty, strok0):
    """Подсказка к отказу «переписан или откачен»: что именно разошлось (без текста строк — в них бывают секреты)."""
    nl = zh.count(b'\n')
    if len(zh) < bajty:
        return f'; файл короче принятого: {len(zh)} байт < {bajty}, строк {nl} < {strok0} (откат или обрыв записи)'
    r = raskhozhdeniya(c, zs, zh, strok0)
    if not r:
        return '; принятые строки на месте, расходится только SHA — сверить вручную'
    nomera = ', '.join(str(k) for k, _, _ in r)
    return (f'; изменены уже принятые строки {nomera} (в файле строк {nl}, принято {strok0}) — если это осознанная правка (например скрыт токен): '
            f'python3 tools/direktor/ad2/pereosnova.py БАЗА --istochnik {zs} --fayl <журнал из среза> (без --da — показ)')


def dozapis(db, vhod, tolko_zhurnaly=False):
    """tolko_zhurnaly — режим восстановления (Astra 4.1): читаются ТОЛЬКО журналы владельца (сообщения, их правки, закрытия → routing); реестр,
    задачи, наблюдения, блокнот и прочие файлы не трогаются. Свой batch — позже тот же срез полным режимом не считается «уже принятым»."""
    vhod = Path(vhod)
    raw = {n: (vhod / FAYLY[n]).read_bytes() for n in FAYLY}
    pok = (vhod / POKAZANO).read_bytes() if (vhod / POKAZANO).exists() else None
    mem = (vhod / BLOKNOT).read_bytes()
    src = {FAYLY[n]: s.sha(raw[n]) for n in sorted(raw)}
    if pok is not None:
        src[POKAZANO] = s.sha(pok)
    zhurnaly = {'D05': raw[5]}                                   # D05 = FAYLY[5], обязателен; второй журнал — если есть в срезе
    nedostupny = {zs for zs, (imya, _) in ZHURNALY.items() if zs != 'D05' and (vhod / (imya + NEDOSTUPEN)).exists()}
    for zs, (imya, _) in ZHURNALY.items():
        if zs != 'D05' and zs not in nedostupny and (vhod / imya).exists():
            zhurnaly[zs] = (vhod / imya).read_bytes()
            src[imya] = s.sha(zhurnaly[zs])                       # дописка только во второй журнал — тоже новый срез
    for zs in nedostupny:                                          # метка недоступности меняет batch: тот же срез с меткой ≠ без неё (Astra Б5)
        src[ZHURNALY[zs][0] + NEDOSTUPEN] = s.sha((vhod / (ZHURNALY[zs][0] + NEDOSTUPEN)).read_bytes())
    n = obshchie_stroki(zhurnaly)
    s.check(not n, f'в двух журналах среза {n} одинаковых сообщений — под двумя именами один и тот же журнал, источник взят неверно')
    batch = s.sha(s.sha(s.encode(src)) + ':' + s.sha(mem))
    if tolko_zhurnaly:
        batch = s.sha(batch + ':tolko-zhurnaly')
    b12 = batch[:12]
    stats = collections.Counter()
    with _soedinenie(db) as c:
        s.check(c.execute('SELECT mode FROM project').fetchone()[0] in ('shadow', 'active', 'draining'), 'приём событий в recovery — нет')
        s.check(c.execute('SELECT count(*) FROM imports').fetchone()[0] > 0, 'сначала первичный импорт (import_tekushchee)')
        # позиции журналов — ДО «уже принято» (Codex d1c57f5d6): срез A → B → снова A (журнал откатили) — это Conflict, не повтор
        pozicii = {}
        for zs, zh in zhurnaly.items():
            bajty, sha0, strok0 = pozicii[zs] = poziciya(c, zs)
            if not (len(zh) >= bajty and s.sha(zh[:bajty]) == sha0):
                s.check(False, f'журнал {ZHURNALY[zs][0]} ({zs}) переписан или откачен, а не дописан — сверить вручную'
                        + _gde_raskhozhdenie(c, zs, zh, bajty, strok0))
        prev = c.execute('SELECT stats FROM imports WHERE digest=?', (batch,)).fetchone()
        if prev:
            kontrol_zapisat(c, vhod)                                    # контроль журналов — каждый обход, даже если срез уже принят
            return dict(json.loads(prev[0]), povtor_statistika_pervogo_importa=True), 'already_imported'
        byli = {x.strip() for x in (versiya(c, 'D04p') or '').splitlines() if x.strip()} if not tolko_zhurnaly else set()
        sto = {f[0] for f in (x.split('\t') for x in raw[3].decode().splitlines() if x[:1] == 'Z') if len(f) > 3 and f[3] == '100'}
        propali = sorted((byli & sto) - {x.strip() for x in (pok or b'').decode().splitlines()})
        s.check(not propali, f'{POKAZANO}: ' + ('файла нет в срезе' if pok is None else f'пропало {len(propali)} показанных ({", ".join(propali[:5])}…)')
                + ' — завершения ушли бы владельцу повторно; вернуть файл из прошлого среза')
        for zs in ZHURNALY:                                   # был принят, а в срезе нет: дозапись его не читает, proverit не сверяет
            if zs in nedostupny:                                  # аудит 17 п. 1: «не достали» ≠ «пустой» ≠ «в срезе нет» — три разных счёта
                stats['nedostupen_' + zs] = 1
            elif zs not in zhurnaly and poziciya(c, zs)[0]:
                stats['net_zhurnala_' + zs] = 1

        def keep(name, i, ref, line):
            c.execute('INSERT INTO legacy VALUES(?,?,?,?,?)', (batch, name, i, ref, line))

        def alias(job, ns, value, ref):
            c.execute("INSERT INTO aliases VALUES(?,?,?,?,'candidate') ON CONFLICT DO NOTHING", (job, ns, value, ref))

        # журналы по смещению — у каждого своя позиция (20.12: algor D05 и pakardev D05p; номера пересекаются — у D05p бот с суффиксом)
        est = {}                                                       # (бот, чат, номер) → dict(rev, id, last, vse): последняя редакция и отпечатки ВСЕХ принятых
        stroki = {(src, n): r for src, n, r in c.execute(f"SELECT source,line,raw FROM legacy WHERE source IN ({','.join('?' * len(ZHURNALY))}) AND raw LIKE '%\"msg\"%'", tuple(ZHURNALY))}
        for b, ch, m, rev, i, ref in c.execute('SELECT bot,chat,mid,rev,id,body_ref FROM inbox ORDER BY rev'):
            r = stroki.get((ref.split('/')[0], stroka_ref(ref)))
            zapomnit(est, (b, ch, m), rev, i, soderzhanie(r) if r else None)
        chaty = collections.defaultdict(set)
        for b, ch, m in est:
            chaty[(b, m)].add(ch)
        for zs, zh in zhurnaly.items():
            suf = '' if zs == 'D05' else '_' + zs                    # имена счёта D05 — как раньше
            bajty, sha0, strok0 = pozicii[zs]
            novye = zh[bajty:].decode().splitlines()
            if zh[bajty:] and not zh.endswith(b'\n'):
                novye = novye[:-1]                                     # недописанная последняя строка — в следующий раз
            prinyato = ''.join(x + '\n' for x in novye).encode()
            for k, line in enumerate(novye, strok0 + 1):
                ev = json.loads(line)
                ref = f'{zs}/{k}@{b12}'
                keep(zs, k, str(ev.get('id', ev.get('t', '?'))), line)   # каждая строка журнала — дословно, в т.ч. napom (поле ids, без id)
                stats['events_' + str(ev.get('t')) + suf] += 1
                if ev.get('t') not in ('msg', 'tekst', 'zakryt') or 'id' not in ev:
                    stats['propushcheno_' + str(ev.get('t')) + suf] += 1   # напоминания и прочее: только legacy (18.12 14:08 упал на napom)
                    continue
                bot, mid = bot_zhurnala(zs, ev['bot']), str(ev['id'])
                if ev['t'] == 'msg':
                    key = (bot, str(ev['chat']), mid)
                    otp = soderzhanie(line)
                    rev, kod = redakciya(est, key, otp)                # одно правило с первичным импортом (Astra В1–В2, В4)
                    if kod == 'povtor':
                        stats['msg_povtor' + suf] += 1
                        continue
                    if kod == 'nepolnyj_povtor':                       # аудит-4 К4: повтор строки с обрезанным текстом — повтор это или правка за 80-м знаком, неизвестно
                        stats['msg_nepolnyj_otpechatok' + suf] += 1
                        s.audit(c, 'ad2.proverit', ref, 'dozapis', kod='nepolnyj_otpechatok', bot=bot, chat=key[1], mid=mid)
                        continue
                    if kod == 'staraya':                               # старая редакция после новой: последней не становится, но и молча не теряется
                        stats['msg_staraya_redakciya' + suf] += 1
                        s.audit(c, 'ad2.proverit', ref, 'dozapis', kod='staraya_redakciya', bot=bot, chat=key[1], mid=mid)
                        continue
                    if kod == 'redakciya':
                        stats['msg_redakciya' + suf] += 1
                    elif kod == 'bez_prezhnego':
                        stats['msg_bez_prezhnego_teksta' + suf] += 1
                    zapomnit(est, key, rev, s.receive(c, 'legacy', batch + ':' + ref, bot, key[1], mid, rev, ev['tip'], ref, ev['ts']), otp)
                    chaty[(bot, mid)].add(key[1])
                elif ev['t'] == 'tekst':
                    gde = {str(ev['chat'])} if 'chat' in ev else chaty[(bot, mid)]     # у строки tekst чата нет — берётся единственный
                    if len(gde) > 1:
                        stats['tekst_neodnoznachno' + suf] += 1
                        continue
                    msg = (est.get((bot, *gde, mid)) or {}).get('id') if gde else None
                    if msg:
                        c.execute('INSERT INTO attachments(id,msg,kind,ref,digest) VALUES(?,?,?,?,?)', (ref, msg, 'transcript_fragment', ref, s.sha(line)))
                    else:
                        stats['tekst_bez_soobshcheniya' + suf] += 1
            s.audit(c, 'ad2.poziciya', batch, istochnik=zs, bajty=bajty + len(prinyato), sha=s.sha(zh[:bajty + len(prinyato)]),
                    strok=strok0 + len(novye))
        if tolko_zhurnaly:
            for k, v in rz.privyazat_zakrytiya(c, batch).items():
                if v:
                    stats['routing_' + k] += v

        # реестр
        t03 = raw[3].decode()
        pravilo_novoe = not tolko_zhurnaly and razbor_ustarel(c, t03)
        if not tolko_zhurnaly and (t03.rstrip('\n') != (versiya(c, 'D03') or '').rstrip('\n') or pravilo_novoe):
            stats['reestr_izmenen'] = 1
            if pravilo_novoe:
                stats['reestr_pravilo_razbora'] = 1
            b_old = posl_batch(c, 'D03')
            staroe = {ref: line.split('\t') for ref, line in c.execute(
                "SELECT ref,raw FROM legacy WHERE batch=? AND source='D03' AND ref GLOB 'Z[0-9]*'", (b_old,))}
            novoe = set()
            razbor_reestra = rst.razobrat(t03)
            ispravnye = {x['z'] for x in razbor_reestra if x['vid'] == 'zadacha'}
            s.check(ispravnye or not any(x['vid'] == 'oshibka' for x in razbor_reestra),
                    'в реестре нет ни одной исправной строки, есть ошибочные — файл не прочитан')
            k_zapisi = []                                              # (номер строки legacy, строка): исправные + прежняя версия задач с ошибочной строкой
            for x in razbor_reestra:
                if x['vid'] == 'comment':
                    keep('D03', x['i'], 'comment', x['line'])
                elif x['vid'] == 'oshibka':                            # Z110 п. 3: явная отметка; остальные строки читаются; задача не пропадает
                    keep('D03', x['i'], rst.OSHIBKA, x['line'])
                    s.audit(c, 'ad2.reestr_oshibka', f"D03/{x['i']}@{b12}", stroka=x['i'], z=x['z'], prichina=x['prichina'], sha=s.sha(x['line']))
                    stats['reestr_oshibok'] += 1
                    if x['z'] in staroe and x['z'] not in ispravnye:
                        k_zapisi.append((rst.PERENOS + x['i'], '\t'.join(staroe[x['z']])))
                        stats['reestr_perenos_proshlogo'] += 1
                else:
                    k_zapisi.append((x['i'], x['line']))
            for i, line in k_zapisi:
                z, section, title, pr, worker, tg, where = line.split('\t')[:7]
                ref = f'D03/{i}@{b12}'
                keep('D03', i, z, line)
                novoe.add(z)
                if z not in staroe and not c.execute('SELECT 1 FROM tasks WHERE id=?', (z,)).fetchone():
                    s.create(c, z, title, 'legacy-unverified', ref, 'legacy')
                    stats['zadach_novyh'] += 1
                rev = c.execute('SELECT rev FROM tasks WHERE id=?', (z,)).fetchone()[0]
                c.execute('INSERT INTO observations VALUES(?,?,?,NULL,?,?,?,?,?)', (ref, z, rev, 'progress_pct', pr, 'reported', ref, 'unknown'))
                st = staroe.get(z)
                if st and st[3] != pr:
                    stats['pct_izmenen'] += 1
                if st and st[2] != title:
                    c.execute("INSERT INTO observations VALUES(?,?,?,NULL,'title',?,'reported',?,'unknown')", (ref + '/title', z, rev, title, ref))
                    stats['sut_izmenena'] += 1
                for val in sorted(expand(tg)):
                    alias(z, 'TG', str(val), ref)
                for val in sorted(set(re.findall(r'T-\d{8}-[\w-]+', where))):
                    alias(z, 'T', val, ref)
            s.check(ispravnye or not staroe, 'реестр в срезе пуст, а в базе задачи есть — файл не прочитан, не «всё готово»')
            stats['ischezli'] = len(set(staroe) - novoe)

        if not tolko_zhurnaly:                                         # закрытия — после создания новых задач среза (Astra В16)
            for k, v in rz.privyazat_zakrytiya(c, batch).items():
                if v:
                    stats['routing_' + k] += v
        # остальные файлы
        teksty = {'D02': raw[2], 'D04': raw[4], 'D06': raw[6], 'D08': raw[8], 'D04p': pok, 'B-scratch': mem}
        if tolko_zhurnaly:
            teksty = {}
        for name, b in teksty.items():
            if b is None:
                continue
            t = b.decode()
            if t.rstrip('\n') == (versiya(c, name) or '').rstrip('\n'):
                continue
            stats['izmenen_' + name] = 1
            for i, line in enumerate(t.splitlines(), 1):
                ref = 'context'
                if name == 'D04':
                    m = re.search(r'⏳ (\d+[а-я]?)\. .*?— (\d+) %', line.replace(chr(92), ''))
                    ref = 'Z' + m[1] if m else 'header'
                    if m and c.execute('SELECT 1 FROM tasks WHERE id=?', (ref,)).fetchone():
                        rev = c.execute('SELECT rev FROM tasks WHERE id=?', (ref,)).fetchone()[0]
                        o = f'D04/{i}@{b12}'
                        c.execute('INSERT INTO observations VALUES(?,?,?,NULL,?,?,?,?,?)', (o, ref, rev, 'progress_pct', m[2], 'reported', o, 'snapshot'))
                elif name == 'D04p':
                    ref = line.strip() or 'context'
                elif name in ('D02', 'D06', 'D08'):
                    m = re.match(r'^\**(П\d+\.\d+) ·', line)
                    ref = m[1] if m else 'context'
                keep(name, i, ref, line)
        stats = dict(stats, srez=vhod.name, sources_sha256=src, **({'rezhim': 'tolko_zhurnaly'} if tolko_zhurnaly else {}))
        c.execute('INSERT INTO imports(digest,origin,stats) VALUES(?,?,?)', (batch, 'AD2 dozapis ' + vhod.name, s.encode(stats)))   # legacy→imports отложенная ссылка
        s.audit(c, 'ad2.dozapis', batch, stats=stats)
        s.check(not c.execute('PRAGMA foreign_key_check').fetchall())
        bad = proverit_c(c, vhod, tolko_zhurnaly)                      # Astra В15: сверка ДО фиксации — расхождение откатывает всю запись
        s.check(not bad, 'сверка после дозаписи: расхождений ' + str(len(bad)) + ' — запись откатана: ' + '; '.join(bad[:3]))
        kontrol_zapisat(c, vhod)
    return stats, 'imported'


def proverit(db, vhod, tolko_zhurnaly=False):
    """После дозаписи: база = срез (только чтение, отдельным вызовом; сама дозапись сверяет то же ДО фиксации). tolko_zhurnaly — режим восстановления:
    сверяются те же журналы, что принимала запись, реестр полной сверкой НЕ трогается (Astra: после `--tolko-zhurnaly` реестр уже не тот, что в срезе)."""
    with s.tx(db, True) as c:
        return proverit_c(c, Path(vhod), tolko_zhurnaly)


def proverit_c(c, vhod, tolko_zhurnaly=False):
    """База = срез. Реестр — по строкам (те же задачи, последний % каждой, TG), журнал — все сообщения файла (бот, чат, номер)."""
    bad = []
    reestr = {}
    if not tolko_zhurnaly:
        razbor_reestra = rst.razobrat((vhod / FAYLY[3]).read_text(encoding='utf-8'))
        reestr = {x['z']: (x['pct'], x['tg_nomera']) for x in razbor_reestra if x['vid'] == 'zadacha'}
        oshibki = [x for x in razbor_reestra if x['vid'] == 'oshibka']
    msg, est = set(), set()                                         # (бот, чат, номер): то же число в другом чате — другое сообщение
    for zs, (imya, _) in ZHURNALY.items():                         # все журналы: бот не-первого — с суффиксом, как в базе
        if not (vhod / imya).exists() or (vhod / (imya + NEDOSTUPEN)).exists():
            continue                                                # нет в срезе или недоступен — его сообщения в базе не сверяем (Codex d1c57f5d6)
        est.add(zs)
        zh = (vhod / imya).read_text(encoding='utf-8')
        stroki = zh.splitlines() if zh.endswith('\n') or not zh else zh.splitlines()[:-1]   # недописанная строка — как у дозаписи
        msg |= {(bot_zhurnala(zs, e['bot']), str(e['chat']), str(e['id'])) for e in map(json.loads, stroki) if e['t'] == 'msg'}
    if not tolko_zhurnaly:
        b3 = posl_batch(c, 'D03')
        z = {r for (r,) in c.execute("SELECT ref FROM legacy WHERE batch=? AND source='D03' AND ref GLOB 'Z[0-9]*'", (b3,))}
        perenos = {x['z'] for x in oshibki if x['z']}                     # задача с ошибочной строкой — прежняя версия в базе (или её нет вовсе)
        if not set(reestr) <= z or z - set(reestr) - perenos:
            bad.append(f'реестр {len(reestr)} ≠ последняя версия в базе {len(z)}: {sorted(z ^ set(reestr))[:8]}')
        v_baze = c.execute("SELECT count(*) FROM legacy WHERE batch=? AND source='D03' AND ref=?", (b3, rst.OSHIBKA)).fetchone()[0]
        if v_baze != len(oshibki):
            bad.append(f'ошибочных строк реестра {len(oshibki)}, отмечено в базе {v_baze}')
        for k, (pct, tg) in sorted(reestr.items()):
            v = c.execute("SELECT value FROM observations WHERE task=? AND metric='progress_pct' AND id LIKE 'D03/%' ORDER BY rowid DESC LIMIT 1",
                          (k,)).fetchone()
            if not v or v[0] != pct:
                bad.append(f'{k}: % в базе {v and v[0]}, в реестре {pct}')
            a = {int(x) for (x,) in c.execute("SELECT value FROM aliases WHERE task=? AND namespace='TG'", (k,))}
            if not tg <= a:
                bad.append(f'{k}: TG нет в базе {sorted(tg - a)[:5]}')
    inbox = {(b, ch, m) for b, ch, m in c.execute('SELECT bot,chat,mid FROM inbox') if istochnik_bota(b) in est}
    if inbox != msg:
        bad.append(f'сообщений в журнале {len(msg)}, в базе {len(inbox)}')
    return bad


SNYATO = 'SNYATO'     # файл среза: время снятия, записанное при снятии (srez.sh); входит в SHA256SUMS — копирование его не меняет (аудит-3 В1: копия без mtime не «молодеет»)
OBYAZATELNYE = tuple(FAYLY.values()) + (BLOKNOT, SNYATO)     # без них срез не срез; журналы common/pakardev — необязательные, но тогда рядом метка .nedostupen


def srez_zaversheno(vhod):
    """Срез снят до конца (Astra В: неполный манифест = незавершённый срез). SHA256SUMS есть (srez.sh пишет его последним); в нём перечислен КАЖДЫЙ файл папки
    (кроме него самого) и ничего лишнего; каждая строка — файл на месте с тем же хешем; обязательные файлы (реестр, главные, /plan, журнал algor, блокнот…) есть;
    у принимающего журнала без файла — метка `.nedostupen`. → (да|нет, причина)."""
    vhod = Path(vhod)
    f = vhod / 'SHA256SUMS'
    if not f.is_file():
        return False, 'нет SHA256SUMS — срез не закончен'
    perechisleno = []
    for line in f.read_text(encoding='utf-8').splitlines():
        h, _, name = line.partition('  ')
        p = vhod / name
        if not name or not p.is_file():
            return False, f'в срезе нет файла {name or "?"}'
        if hashlib.sha256(p.read_bytes()).hexdigest() != h:
            return False, f'{name}: хеш не совпал'
        perechisleno.append(name)
    if not perechisleno:
        return False, 'SHA256SUMS пуст'
    v_papke = {p.name for p in vhod.iterdir() if p.is_file() and p.name != 'SHA256SUMS'}
    if v_papke - set(perechisleno):
        return False, 'в SHA256SUMS не перечислено: ' + ', '.join(sorted(v_papke - set(perechisleno))[:4]) + ' — манифест неполный'
    if len(set(perechisleno)) != len(perechisleno):
        return False, 'в SHA256SUMS файл перечислен дважды'
    net = [n for n in OBYAZATELNYE if n not in v_papke]
    if net:
        return False, 'в срезе нет обязательного: ' + ', '.join(net)
    return True, ''                                       # нет файла принимающего журнала без метки — это «нет в срезе», его останавливает `kontrol`


def vremya_snyatiya(vhod):
    """Когда срез СНЯТ (Astra Н1; аудит-3 В1): время из файла `SNYATO` внутри среза (его пишет srez.sh до манифеста, оно под хешем SHA256SUMS), раннее из него, времени
    манифеста и времени в имени папки (ГГГГММДДTЧЧММZ[-N]). Нет `SNYATO` или он не читается — None: срез без записанного времени снятия свежим не бывает (копия «без
    сохранения времени» в папку любого имени раньше омолаживалась). Время записи контроля в базу сюда не входит. → datetime UTC | None."""
    vhod = Path(vhod)
    try:
        t0 = datetime.fromisoformat((vhod / SNYATO).read_text(encoding='utf-8').strip().replace('Z', '+00:00'))
    except (OSError, ValueError):
        return None
    if t0.tzinfo is None:
        return None
    ts = [t0.astimezone(timezone.utc)]
    f = vhod / 'SHA256SUMS'
    if f.is_file():
        ts.append(datetime.fromtimestamp(f.stat().st_mtime, timezone.utc))
    m = re.match(r'(\d{8}T\d{4})Z(?:-\d+)?$', vhod.name)
    if m:
        ts.append(datetime.strptime(m[1], '%Y%m%dT%H%M').replace(tzinfo=timezone.utc))
    return min(ts)


def podtverzhdennye(c, zs, raw):
    """{номер строки: отпечаток}: строки журнала `zs`, правку которых директор подтвердил переосновой (`pereosnova.py`, событие `ad2.poziciya` с пометкой `pereosnova`).
    Отпечаток — у строки В ФАЙЛЕ, но только пока начало файла до подтверждённой позиции совпадает с SHA события: правили ещё раз — подтверждение не действует.
    Без этого контроль считал бы подтверждённую правку «потерянной» (принятый текст в `legacy` остаётся прежним: его правка — решение владельца базы)."""
    out, stroki = {}, None
    for (d,) in c.execute("""SELECT details FROM history WHERE kind='ad2.poziciya' AND json_extract(details, '$.pereosnova') IS NOT NULL
                             AND coalesce(json_extract(details, '$.istochnik'), 'D05')=? ORDER BY seq""", (zs,)):
        p = json.loads(d)
        if len(raw) < p['bajty'] or s.sha(raw[:p['bajty']]) != p['sha']:
            continue
        stroki = stroki if stroki is not None else raw.split(b'\n')
        for k in p['pereosnova']['stroki']:
            try:
                ev = json.loads(stroki[k - 1])
            except (ValueError, IndexError):
                continue
            if isinstance(ev, dict) and ev.get('t') == 'msg':
                out[k] = otpechatok(ev)
    return out


def kontrol(c, vhod, do=None, ot=None):
    """Состояние каждого журнала владельца в срезе (аудит 17 п. 1 и 3; Astra Б4–Б5, В3), только чтение. do, ot — окно по времени слова (ISO UTC).
    → [dict(istochnik, bot, status, strok, unikalnyh, v_baze, propuski, propuski_redakcij, lishnie_v_baze, dubli_v_baze, prefiks_ok, hvost_oborvan,
    poslednij_istochnik, poslednij_baza)].
    status: ok · pust (файл есть, сообщений нет) · nedostupen (метка .nedostupen или файла нет, хотя журнал уже принимался) · net_v_srese (файла нет и
    журнал не принимался). propuski — сообщения источника, которых нет в базе; propuski_redakcij — отпечатки правок источника, которых нет в базе
    (потерянная правка); prefiks_ok — принятое начало файла не изменилось; hvost_oborvan — последняя строка не дописана. poslednij_* — номер ПОСЛЕДНЕГО
    по времени сообщения (не max по номеру: у pakardev есть служебный номер 9000017)."""
    vhod = Path(vhod)
    out = []
    stroki_l = {(src, n): r for src, n, r in c.execute(f"SELECT source,line,raw FROM legacy WHERE source IN ({','.join('?' * len(ZHURNALY))}) AND raw LIKE '%\"msg\"%'", tuple(ZHURNALY))}
    for zs, (imya, suf) in ZHURNALY.items():
        f = vhod / imya
        baza, fp_baza, linii = {}, {}, {}
        for b, ch, m, rev, rec, ref in c.execute('SELECT bot,chat,mid,rev,received,body_ref FROM inbox'):
            if istochnik_bota(b) == zs and (not do or rec <= do) and (not ot or rec >= ot):
                baza.setdefault((b, ch, m), []).append((rev, rec))
                if ref.split('/')[0] == zs:
                    linii.setdefault((b, ch, m), set()).add(stroka_ref(ref))
                r = stroki_l.get((ref.split('/')[0], stroka_ref(ref)))
                if r:
                    fp_baza.setdefault((b, ch, m), set()).add(soderzhanie(r))
        bajty, sha0, _ = poziciya(c, zs)
        prinyat = bool(baza) or bajty > 0
        last_b = max(((x[1], int(k[2])) for k, xs in baza.items() for x in xs), default=None)   # (время слова, номер) последнего по времени
        r = dict(istochnik=zs, bot='tg-remlab' + suf, strok=0, unikalnyh=0, v_baze=len(baza), propuski=0, propuski_redakcij=0, lishnie_v_baze=0,
                 dubli_v_baze=0, prefiks_ok=True, hvost_oborvan=False, poslednij_istochnik=None, poslednij_baza=last_b[1] if last_b else None)
        if zs in DO_PERVOGO_PRIYOMA and not prinyat and (not f.exists() or (vhod / (imya + NEDOSTUPEN)).exists()):
            r['status'] = 'net_u_bota'                              # Z166 п. 3: бот ещё ни разу не писал журнал (router 27.12) — видно, но не стоп платного и передачи
        elif (vhod / (imya + NEDOSTUPEN)).exists() or (zs == 'D05' and not f.exists()) or (not f.exists() and prinyat):
            r['status'] = 'nedostupen'
        elif not f.exists():
            r['status'] = 'net_v_srese'
        else:
            raw = f.read_bytes()
            zh = raw.decode('utf-8')
            r['prefiks_ok'] = len(raw) >= bajty and s.sha(raw[:bajty]) == sha0
            r['hvost_oborvan'] = bool(raw) and not raw.endswith(b'\n')
            stroki = zh.splitlines() if zh.endswith('\n') or not zh else zh.splitlines()[:-1]
            podtv = podtverzhdennye(c, zs, raw)                     # подтверждённые переосновой правки принятых строк — не «потерянные»
            for k, nomera in linii.items():
                for n in nomera:
                    if n in podtv:
                        fp_baza.setdefault(k, set()).add(podtv[n])
            evs = [e for e in map(json.loads, stroki) if e.get('t') == 'msg' and (not do or e['ts'] <= do) and (not ot or e['ts'] >= ot)]
            kl = {}
            for e in evs:
                kl.setdefault((bot_zhurnala(zs, e['bot']), str(e['chat']), str(e['id'])), set()).add(otpechatok(e))
            r.update(strok=len(evs), unikalnyh=len(kl), propuski=len(set(kl) - set(baza)), lishnie_v_baze=len(set(baza) - set(kl)),
                     propuski_redakcij=sum(len(kl[k] - fp_baza[k]) for k in set(kl) & set(baza) if k in fp_baza),
                     dubli_v_baze=sum(max(0, len(baza[k]) - len(kl[k])) for k in set(baza) & set(kl)),
                     poslednij_istochnik=int(evs[-1]['id']) if evs else None, status='ok' if evs else 'pust')
        out.append(r)
    return out


def sostoyanie_zhurnalov(db, vhod, do=None, ot=None):
    """kontrol() отдельным чтением базы (CLI `--zhurnaly`, передача роли)."""
    with s.tx(db, True) as c:
        return kontrol(c, vhod, do, ot)


def kontrol_zapisat(c, vhod):
    """Записать контроль в базу событием `ad2.kontrol` — это и есть «состояние источников» для проверки «можно ли» (`proverka.py`): платное идёт
    только при свежем и чистом контроле. Пишется на каждом обходе — и при `already_imported`."""
    zav, prichina = srez_zaversheno(vhod)
    t = vremya_snyatiya(vhod)                                       # время СНЯТИЯ среза — по нему свежесть (Astra Н1); повтор старого среза её не возвращает
    det = dict(srez=Path(vhod).name, snyato=t.isoformat(timespec='seconds') if t else None, zaversheno=zav, prichina=prichina, zhurnaly=kontrol(c, vhod))
    posl = c.execute("SELECT details FROM history WHERE kind='ad2.kontrol' ORDER BY seq DESC LIMIT 1").fetchone()
    if posl and json.loads(posl[0]) == det:                         # тот же срез, тот же итог — запись не плодим (повтор не меняет базу)
        return
    s.audit(c, 'ad2.kontrol', det['srez'], 'dozapis', **det)
    import proverka                                                 # свежий чистый контроль снимает стоп — операции на ручной проверке возвращаются (аудит-3, высокие)
    proverka.pereschitat_vse(c)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('vhod')
    a.add_argument('--zhurnaly', action='store_true', help='только состояние журналов (без записи): источник / база / пропуски / дубли / отставание')
    a.add_argument('--tolko-zhurnaly', action='store_true', help='режим восстановления: только журналы владельца, реестр и прочее не трогать')
    a.add_argument('--do', help='верхняя граница по времени слова, ISO UTC (контроль среза)')
    a.add_argument('--ot', help='нижняя граница по времени слова, ISO UTC (окно контроля)')
    x = a.parse_args()
    if x.zhurnaly:
        for r in sostoyanie_zhurnalov(x.db, x.vhod, x.do, x.ot):
            print(json.dumps(r, ensure_ascii=False, sort_keys=True))
        sys.exit(0)
    st, status = dozapis(x.db, x.vhod, x.tolko_zhurnaly)
    print(json.dumps({'result': status, 'stats': st, **({'primechanie': 'повтор: stats — статистика ПЕРВОГО импорта этого среза, сейчас ничего не записано'} if status != 'imported' else {})},
                     ensure_ascii=False, indent=1, sort_keys=True))
    bad = proverit(x.db, x.vhod, x.tolko_zhurnaly)
    print('сверка: ' + ('без потерь' if not bad else f'РАСХОЖДЕНИЙ {len(bad)}'))
    for b in bad:
        print('  ❗ ' + b)
    sys.exit(1 if bad else 0)
