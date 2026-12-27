#!/usr/bin/env python3
"""AD2 · ИМПОРТ ТЕКУЩЕГО СРЕЗА ДИРЕКТОРА В ТЕНЕВУЮ БАЗУ (T-20261217-ai-director-2 B; владелец TG 7502/7508 через директора 17.12).

Перенос `kit/stage03/db/import_snapshot.py` строка в строку: те же таблицы, ключи, состояния и имена статистики, та же одна транзакция.
Отличие одно — вход: вместо двух ZIP среза 17.12 утра — папка с сегодняшними копиями живых файлов под ролями комплекта
(03-MIGRATION-MAPPING.md; MIGRATION.md п. 4 «адаптировать разбор, ожидаемые числа не подгонять»):

    D02 glavnye-zadachi.txt      algor ~/.local/share/remlab/          → legacy, ссылка П при распознавании
    D03 zadachi.tsv              algor ~/.local/share/remlab/          → tasks (legacy), revisions, observations progress_pct, aliases TG и T
    D04 svodka-obhoda.md         algor ~/.local/state/remlab/ (/plan)  → legacy, observations для совпавших Z (только строки ⏳)
    D05 journal.jsonl            algor ~/.local/state/remlab/owner-journal/ → msg → inbox, tekst → attachments, zakryt — только legacy
    D06 plan-zadach.md           pakardev ~/igor/remlab/.memory_bank/  → legacy, ссылка П
    D08 obhod-direktora-posl-300.log  pakardev ~/.local/state/remlab/ (последние 300 строк) → legacy, ссылка П
    B   session-scratch.md       pakardev ~/igor/remlab/.memory_bank/_intake/ → три открытых дела блокнота (как в комплекте)

Импорт не создаёт разрешений, операций, выпусков, решений (routing) и не обращается к сети. Тот же вход — `already_imported`;
другой срез в непустую базу — отказ (Conflict). Битая строка — ValueError, ничего не записано.

    python import_tekushchee.py БАЗА ПАПКА_ВХОДА
Сверка без потерь и откат — `verify_tekushchee.py` (перенос `verify_import.py`).
"""
import argparse
import collections
import json
import os
import re
import sys
from pathlib import Path

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), 'db'), os.path.dirname(os.path.abspath(__file__))]
import sqlite_vybor  # noqa: E402,F401  — до store
from store import audit, check, create, encode, init, receive, sha, tx  # noqa: E402
import reestr as rst  # noqa: E402  — одно правило чтения реестра (7 или 8 полей, TG, ошибочная строка)

FAYLY = {2: 'glavnye-zadachi.txt', 3: 'zadachi.tsv', 4: 'svodka-obhoda.md', 5: 'journal.jsonl',
         6: 'plan-zadach.md', 8: 'obhod-direktora-posl-300.log'}
BLOKNOT = 'session-scratch.md'
POKAZANO = 'zadachi-pokazano.txt'   # необязательный: какие ✅ уже показаны владельцу (svodka-zadachi --otmetit) → legacy D04p
ZAMETKI = r'^- 2026-12-(10 21:13|11 17:12|15 01:51) '    # три открытых дела блокнота — те же, что в срезе комплекта
# Дело закрыто, только если назначение проверено по факту (MIGRATION п. 4; E22 «сохранены либо имеют проверенные назначения»).
# 18.12 ночной свод убрал их из блокнота: (а) и (б) → glavnye-zadachi.txt (строка «из блокнота памяти»), (в) → файл в git.
DELA = (('10 21:13', 'glavnye', '5096'), ('11 17:12', 'glavnye', 'OOMScore'), ('15 01:51', 'git', '.memory_bank/plans/pokaz-try-01.md'))
# ЖУРНАЛЫ ВЛАДЕЛЬЦА (20.12, директор переехал на pakardev): D05 — журнал бота algor (история, бот работает всегда; srez.sh берёт его
# с algor по ssh, где бы ни был директор), D05p — журнал бота pakardev (необязательный; первичный импорт его не берёт — дозапись
# читает его со своей позиции, нет позиции — с начала файла). Все пишутся как бот «tg-remlab», номера сообщений пересекаются — у D05p и D05c
# к боту добавляется суффикс: в базе это другой бот, (бот, номер) не сталкиваются. Источник → (файл среза, суффикс бота).
# D05c — журнал бота common (21.12, аудит 17 п. 1: у common бот tg-remlab принимал слова владельца, а база их не читала — 0 из 175).
# D05r — журнал бота router (Z166 п. 3, Astra 27.12 ошибка №4: директор с 26.12 говорит с владельцем через бота router, а его журнала в сборе не было).
ZHURNALY = {'D05': ('journal.jsonl', ''), 'D05p': ('journal-pakardev.jsonl', '@pakardev'), 'D05c': ('journal-common.jsonl', '@common'), 'D05r': ('journal-router.jsonl', '@router')}
# Журнал, которого бот ещё НИ РАЗУ не писал (на router 27.12 файла нет: плагин бота без патча журнала): пока он не принимался, «нет в срезе / не достали» — статус
# net_u_bota (виден, но платное и передачу не останавливает — иначе новый источник остановил бы всё платное в день подключения). Принят хоть раз — правила как у D05c.
DO_PERVOGO_PRIYOMA = ('D05r',)


def otpechatok(ev: dict) -> str:
    """Отпечаток СОДЕРЖАНИЯ сообщения журнала (аудит 17, Astra В1; аудит-3 К4): есть `sha` — хеш полного текста (его пишет патч журнала с 21.12) и длина;
    нет (строки до патча) — хеш ВСЕХ полей строки, кроме времени сообщения (вид, начало, длина, автор, чат, если они есть), а не «вид и 80 символов»: совпали все — повтор доставки,
    иначе правка. Полного текста в такой строке нет (только 80 символов) — правка за 80-м символом при том же времени в старой строке невидима; новые строки её видят по `sha`.
    Совпали отпечатки — то же сообщение, нет — правка.
    Аудит-4 К4: есть ПОЛНЫЙ текст редакции (поле `tekst`/`polnyj_tekst`) — отпечаток = хеш полного текста и его длина (а не первых 80 знаков); есть `sha` — хеш и длина (оба);
    нет ни того ни другого, а текст обрезан (начало 80 знаков или длина больше начала) — содержание за 80-м знаком НЕ видно: отпечаток с префиксом «u» (неполный), и повтор такой строки
    дозапись не считает безобидным повтором, а несёт в очередь ручной проверки (`ad2.proverit`, код `nepolnyj_otpechatok`): правку той же длины после 80-го знака от повтора не отличить."""
    polnyj = next((ev[k] for k in ('tekst', 'polnyj_tekst') if isinstance(ev.get(k), str)), None)
    if polnyj is not None:
        return sha(encode(['f', ev.get('tip'), sha(polnyj), len(polnyj)]))
    if ev.get('sha'):
        return sha(encode(['p', ev.get('tip'), ev['sha'], ev.get('dlina')]))
    fp = sha(encode(['s', {k: val for k, val in ev.items() if k != 'ts'}]))              # время сообщения при повторной доставке то же, но в отпечаток не входит: оно не содержание
    nach = ev.get('nachalo') or ''
    dl = dlina_utf16(nach)                                                              # аудит-5 п.5: патч журнала режет `slice(0, 80)` и считает `length` в единицах UTF-16 — так же считаем и мы
    return ('u' + fp) if dl >= NACHALO_MAKS or (isinstance(ev.get('dlina'), int) and ev['dlina'] > dl) else fp


NACHALO_MAKS = 80      # журнал владельца хранит начало сообщения не длиннее этого (в единицах UTF-16, как `slice(0, 80)` в tools/ops/tg_patch_zhurnal.py)


def dlina_utf16(tekst: str) -> int:
    """Длина строки в единицах UTF-16 (как JS `.length`): символ вне BMP (эмодзи) — 2 единицы; одиночные суррогаты, оставшиеся от среза посреди пары, — по 1."""
    return len(tekst.encode('utf-16-le', 'surrogatepass')) // 2


def redakciya(est: dict, key: tuple, fp: str):
    """Одно правило для первичного импорта и дозаписи (Astra В1–В2). est[key] = dict(rev, id, last, vse) — последняя редакция сообщения.
    → (rev, kod): rev — номер новой редакции или None (не записывать); kod — 'novoe' · 'povtor' · 'redakciya' · 'staraya' (старая редакция пришла
    после новой: последней она НЕ становится, пункт идёт в ручную проверку) · 'bez_prezhnego' (прежний текст неизвестен — не считается повтором)."""
    e = est.get(key)
    if e is None:
        return 1, 'novoe'
    if e['last'] is None:
        return e['rev'] + 1, 'bez_prezhnego'
    if fp == e['last']:
        return None, ('nepolnyj_povtor' if fp.startswith('u') else 'povtor')      # неполный отпечаток: повтор или правка за 80-м знаком — неизвестно (аудит-4 К4)
    if fp in e['vse']:
        return None, 'staraya'
    return e['rev'] + 1, 'redakciya'


def zapomnit(est: dict, key: tuple, rev: int, mid, fp):
    e = est.setdefault(key, dict(rev=0, id=None, last=None, vse=set()))
    e.update(rev=rev, id=mid, last=fp)
    if fp is not None:
        e['vse'].add(fp)


def bot_zhurnala(source: str, bot: str) -> str:
    return bot + ZHURNALY[source][1]


def istochnik_bota(bot: str) -> str:
    """Обратное bot_zhurnala: из какого журнала сообщение (бот с суффиксом — второй журнал, без «@» — D05)."""
    return next((zs for zs, (_, suf) in ZHURNALY.items() if suf and bot.endswith(suf)), 'D05')


def zakryt_sql(l: str = 'l', i: str = 'i') -> str:
    """SQL-условие «строка legacy {l} — закрытие сообщения inbox {i}»: тот же номер и бот того же журнала (суффикс источника)."""
    def bot(suf):
        return f"{i}.bot LIKE '%{suf}'" if suf else f"instr({i}.bot, '@') = 0"
    po = ' OR '.join(f"({l}.source='{src}' AND {bot(suf)})" for src, (_, suf) in ZHURNALY.items())
    # редакция 2+ (аудит 16 п. 2): закрытие, записанное до неё, её не закрывает — строка закрытия должна быть позже строки сообщения
    pozzhe = f"({i}.rev=1 OR {l}.line > CAST(substr({i}.body_ref, instr({i}.body_ref,'/')+1) AS INTEGER))"
    return f"({po}) AND {l}.raw LIKE '%\"zakryt\"%' AND {l}.ref={i}.mid AND {pozzhe}"


def stroka_ref(ref: str) -> int:
    """Номер строки журнала из ссылки «D05/123@abc»; не из журнала — 0."""
    m = re.match(r'D05[pcr]?/(\d+)', ref)
    return int(m[1]) if m else 0


def dela_bloknota(bloknot, glavnye, repo=None):
    """→ {дата: 'v_bloknote' | 'naznacheno: …' | None}. None — дело потеряно (нет в блокноте и назначение не найдено)."""
    import subprocess
    repo = repo or os.environ.get('REMLAB_REPO') or os.path.expanduser('~/igor/remlab')
    out = {}
    for data, gde, metka in DELA:
        if any(re.match(r'^- 2026-12-' + data + ' ', z) for z in bloknot.splitlines()):
            out[data] = 'v_bloknote'
        elif gde == 'glavnye' and metka in glavnye:
            out[data] = 'naznacheno: glavnye-zadachi.txt «' + next(z for z in glavnye.splitlines() if metka in z)[:60] + '»'
        elif gde == 'git' and subprocess.run(['git', '-C', repo, 'ls-files', '--error-unmatch', metka], capture_output=True).returncode == 0:
            out[data] = 'naznacheno: в git ' + metka
        else:
            out[data] = None
    return out


def expand(raw):
    try:
        return rst.tg_ssylki(raw)
    except rst.OshibkaStroki as e:
        check(False, f'unparsed Telegram reference: {e}')


def import_folder(path, vhod):
    vhod = Path(vhod)
    raw = {n: (vhod / FAYLY[n]).read_bytes() for n in FAYLY}
    mem = (vhod / BLOKNOT).read_bytes()
    pok = (vhod / POKAZANO).read_bytes() if (vhod / POKAZANO).exists() else None
    src = {FAYLY[n]: sha(raw[n]) for n in sorted(raw)}
    if pok is not None: src[POKAZANO] = sha(pok)
    src_sha = sha(encode(src))
    batch = sha(src_sha + ':' + sha(mem))
    init(path)
    with tx(path) as c:
        check(c.execute('SELECT mode FROM project').fetchone() == ('shadow',), 'shadow only')
        prev = c.execute('SELECT stats FROM imports WHERE digest=?', (batch,)).fetchone()
        if prev: return json.loads(prev[0]), 'already_imported'
        check(not c.execute('SELECT 1 FROM imports UNION ALL SELECT 1 FROM tasks UNION ALL SELECT 1 FROM inbox').fetchone(), 'use a fresh shadow database for a new snapshot')

        def keep(name, i, ref, line):
            c.execute('INSERT INTO legacy VALUES(?,?,?,?,?)', (batch, name, i, ref, line))

        def lines(n):
            return enumerate(raw[n].decode().splitlines(), 1)

        def alias(job, ns, value, ref):
            c.execute("INSERT INTO aliases VALUES(?,?,?,?,'candidate')", (job, ns, value, ref))
        stats = {'sources_sha256': src, 'memory_sha256': sha(mem)}
        ids = set(); msgs = {}; counts = collections.Counter(); closed = set(); est = {}; redakcii = collections.Counter()
        for i, line in lines(5):
            ev = json.loads(line); kind = ev['t']; counts[kind] += 1
            ref = 'D05/' + str(i)
            keep('D05', i, str(ev.get('id', kind)), line)              # napom и прочие без id — только legacy (18.12 14:08)
            if 'id' not in ev:
                continue
            k = (ev['bot'], ev['id'])
            if kind == 'msg':
                rev, kod = redakciya(est, (k[0], str(ev['chat']), str(k[1])), otpechatok(ev))   # правка и повтор — как у дозаписи (Astra В4)
                if kod != 'novoe':
                    redakcii[kod] += 1
                if kod == 'nepolnyj_povtor':                           # то же начало и та же длина, а полного текста нет — в очередь ручной проверки (аудит-4 К4)
                    audit(c, 'ad2.proverit', ref, 'import', kod='nepolnyj_otpechatok', bot=k[0], chat=str(ev['chat']), mid=str(k[1]))
                if rev is None:
                    continue
                mid = receive(c, 'legacy', batch + ':' + ref, k[0], str(ev['chat']), str(k[1]), rev, ev['tip'], ref, ev['ts'])
                zapomnit(est, (k[0], str(ev['chat']), str(k[1])), rev, mid, otpechatok(ev))
                msgs.setdefault(k, []).append(mid)
                if k[0] == 'tg-remlab': ids.add(k[1])
            if kind == 'zakryt': closed.add(k)
        unresolved = 0
        for i, line in lines(5):
            ev = json.loads(line)
            if ev['t'] == 'tekst' and 'id' in ev:
                targets = msgs.get((ev['bot'], ev['id']), [])
                if len(targets) != 1: unresolved += 1; continue
                ref = 'D05/' + str(i)
                c.execute('INSERT INTO attachments(id,msg,kind,ref,digest) VALUES(?,?,?,?,?)', (ref, targets[0], 'transcript_fragment', ref, sha(line)))
        if redakcii:
            stats['redakcii'] = dict(redakcii)                      # правки и повторы строк журнала (в дозаписи — msg_redakciya, msg_povtor)
        stats.update(events=dict(counts), unresolved_transcripts=unresolved,
                     open_messages=len([k for k in msgs if k[0] == 'tg-remlab' and k not in closed]))
        tasks = {}; refs = set(); prior = set()
        razbor_reestra = {x['i']: x for x in rst.razobrat(raw[3].decode())}
        check(any(x['vid'] == 'zadacha' for x in razbor_reestra.values()) or not any(x['vid'] == 'oshibka' for x in razbor_reestra.values()),
              'в реестре нет ни одной исправной строки, есть ошибочные — файл не прочитан')
        for i, line in lines(3):
            if not line.strip() or line.startswith('#'): continue
            if razbor_reestra[i]['vid'] == 'oshibka':               # Z110 п. 3: ошибочная строка — явная отметка, остальные читаются
                keep('D03', i, rst.OSHIBKA, line)
                audit(c, 'ad2.reestr_oshibka', 'D03/' + str(i), stroka=i, z=razbor_reestra[i]['z'], prichina=razbor_reestra[i]['prichina'], sha=sha(line))
                stats['reestr_oshibok'] = stats.get('reestr_oshibok', 0) + 1
                continue
            z, section, title, pr, worker, tg, where = line.split('\t')[:7]
            ref = 'D03/' + str(i)
            keep('D03', i, z, line)
            create(c, z, title, 'legacy-unverified', ref, 'legacy')
            tasks[z] = int(pr)
            c.execute('INSERT INTO observations VALUES(?,?,1,NULL,?,?,?,?,?)', (ref, z, 'progress_pct', pr, 'reported', ref, 'unknown'))
            for val in sorted(expand(tg)): alias(z, 'TG', str(val), ref); refs.add(val)
            prior.update(int(x) for x in tg.split(',') if x.isdigit())
            for val in sorted(set(re.findall(r'T-\d{8}-[\w-]+', where))): alias(z, 'T', val, ref)
        for i, line in lines(3):                                   # комментарии реестра — тоже дословно (в срезе комплекта их не было)
            if not line.strip() or line.startswith('#'): keep('D03', i, 'comment', line)
        report = {}
        m0 = re.search(r'Обход (\d\d:\d\d)', raw[4].decode())
        when = (m0[1] if m0 else 'unknown') + ' Europe/London (snapshot)'
        for i, line in lines(4):
            m = re.search(r'⏳ (\d+[а-я]?)\. .*?— (\d+) %', line.replace(chr(92), ''))
            keep('D04', i, 'Z' + m[1] if m else 'header', line)
            if m:
                z = 'Z' + m[1]; report[z] = int(m[2])
                if z in tasks:
                    ref = 'D04/' + str(i)
                    c.execute('INSERT INTO observations VALUES(?,?,1,NULL,?,?,?,?,?)', (ref, z, 'progress_pct', m[2], 'reported', ref, when))
        if pok is not None:
            for i, line in enumerate(pok.decode().splitlines(), 1): keep('D04p', i, line.strip() or 'context', line)
        for n in [2, 6, 8]:
            for i, line in lines(n):
                m = re.match(r'^\**(П\d+\.\d+) ·', line)
                keep('D%02d' % n, i, m[1] if m else 'context', line)
        scratch = mem.decode().splitlines()
        backlog = 0
        for i, line in enumerate(scratch, 1):
            if re.match(ZAMETKI, line):
                keep('B-scratch', i, 'review', line); backlog += 1
        dela = dela_bloknota(mem.decode(), raw[2].decode())
        check(all(dela.values()), 'snapshot-specific unresolved notes differ: ' + ', '.join(k for k, v in dela.items() if not v))
        for n, (k, v) in enumerate(sorted(dela.items()), 1):
            if v != 'v_bloknote':
                keep('B-scratch', 100000 + n, 'naznachenie', f'- 2026-12-{k} — {v}')
        stats.update(tasks=len(tasks), reported_done=sum(x == 100 for x in tasks.values()), refs=len(refs),
                     previous_refs=len(prior), added_refs=sorted(refs - prior), matched_numeric=len(refs & ids),
                     unmatched_numeric=len(refs - ids), above_journal_max=len([x for x in refs if x > max(ids)]),
                     unresolved_notes=backlog, notes_assigned=sorted(k for k, v in dela.items() if v != 'v_bloknote'), unmapped_report=sorted(report.keys() - tasks.keys()),
                     conflicting_pct={k: [tasks[k], v] for k, v in report.items() if k in tasks and v != tasks[k]},
                     T_candidates=c.execute("SELECT COUNT(*) FROM aliases WHERE namespace='T'").fetchone()[0])
        c.execute('INSERT INTO imports(digest,origin,stats) VALUES(?,?,?)', (batch, 'RemLab ' + vhod.name, encode(stats)))
        audit(c, 'snapshot_imported', batch, stats=stats)
        check(not c.execute('PRAGMA foreign_key_check').fetchall())
        # Astra В4 и повторный аудит: первичный импорт, дозапись и контроль — один путь для всех ботов И ОДНА ФИКСАЦИЯ. Раньше дозапись шла второй транзакцией:
        # сбой между ними оставлял только algor, повтор отвечал «already_imported», а его статистика отличалась от первой (ломало `again == stats`).
        # Теперь журналы остальных ботов пишутся тут же, на этом соединении; итог дозаписи лежит в её собственной записи imports, в статистику первого импорта не входит.
        if any((vhod / imya).exists() and not (vhod / (imya + '.nedostupen')).exists() for zs, (imya, _) in ZHURNALY.items() if zs != 'D05'):
            import dozapis
            dozapis.dozapis(c, vhod)
    return stats, 'imported'


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('vhod')
    x = a.parse_args()
    stats, status = import_folder(x.db, x.vhod)
    print(json.dumps({'result': status, 'counts': stats}, ensure_ascii=False, indent=2, sort_keys=True))
