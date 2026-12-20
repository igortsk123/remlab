#!/usr/bin/env python3
"""AD2 · D: РЕПЕТИЦИЯ ВЫПУСКА НА ИМИТАТОРЕ ПОЛУЧАТЕЛЯ (T-20261217-ai-director-2 D; IMPLEMENT.md D, MIGRATION.md «Тень»).

Теневая база не трогается: её копия снимается штатным SQLite backup (MIGRATION п. 2: integrity_check, foreign_key_check, счёт строк),
и ТОЛЬКО в копии проект переводится в active с репетиционной сессией — как integration15/check_dispatch комплекта. Получатель — имитатор
(`dispatcher.TARGET` комплекта, demo-bot/demo-owner), Telegram не участвует. Текст выпуска — сводка из базы (`svodka_iz_bazy`),
путь — `dispatcher.observe/release/claim_report/lost/receipt/plan` комплекта (патч 13–14: свой freeze).

Сценарии (каждый — строкой журнала имитатора, JSONL):
  shtatno       обход 09:02 → выпуск 09:02 → отправка → квитанция → /plan = отправленный текст
  dva_signala   таймер и сторож в один слот → один цикл
  poteryan      ответ получателя потерян (unknown) → новый выпуск не создаётся → поздняя квитанция дважды → подтверждено один раз
  plan_chtenie  /plan и предпросмотр дважды — дамп базы не меняется (E09)
  tishina       21:30 по Лондону — выпуска нет (публикация 07:04–21:00, профиль 13–14 — тихо с 20:00)
  smena_roli    передача сессии B → старая сессия A получает отказ, новая выпускает

    python d_repeticiya.py ТЕНЕВАЯ_БАЗА ПАПКА_ВЫХОДА
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import dispatcher as d  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

TAB = ('tasks', 'revisions', 'inbox', 'legacy', 'observations', 'workers', 'cycles', 'history')


def at(iso):
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def bekap(src, dst):
    """MIGRATION п. 2: согласованная копия штатным backup, проверка восстановленной."""
    a = sys.modules['sqlite3'].connect(f'file:{src}?mode=ro', uri=True)
    b = sys.modules['sqlite3'].connect(dst)
    a.backup(b)
    a.close()
    s.check(b.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integrity_check копии')
    s.check(not b.execute('PRAGMA foreign_key_check').fetchall(), 'foreign_key_check копии')
    s.check(b.execute('PRAGMA journal_mode=WAL').fetchone() == ('wal',))
    b.close()
    with s.tx(src, True) as c1, s.tx(dst, True) as c2:
        schet = {t: c1.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TAB}
        s.check(schet == {t: c2.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TAB}, 'счёт строк копии')
    return schet


def freezer(tekst, now, *, gotovye=None, dop=None):
    """freeze для dispatcher.release (патч 13–14): выпуск = сводка из базы; состав завершений — как store.freeze комплекта:
    принятые (pass, accepted) и ещё не подтверждённые этому получателю → report_items (E10: каждое ровно в одном подтверждённом выпуске).
    gotovye — задачи, чьё завершение названо в тексте: остальные принятые ждут следующего выпуска (аудит 16 п. 6: Z53 был в составе, а в
    тексте нет); None — все (имитатор). dop — в снимок выпуска: ID снимка, отпечаток и состав полного плана."""
    def freeze(c, t, rid, target):
        s.auth(c, t)
        s.check(target == d.TARGET, 'получатель выпуска ≠ заданному dispatcher.TARGET')
        s.check(not c.execute("""SELECT 1 FROM deliveries x JOIN reports r ON x.report=r.id
              WHERE r.recipient=? AND x.state IN ('queued','unknown','inflight')""", (target,)).fetchone(), 'previous release unresolved')
        seq = c.execute('SELECT coalesce(max(seq),0) FROM history').fetchone()[0]
        rows = c.execute("""SELECT v.id,v.task FROM verdicts v JOIN tasks t ON t.id=v.task AND t.rev=v.rev
              WHERE v.result='pass' AND t.state='accepted' AND NOT EXISTS
              (SELECT 1 FROM report_items i JOIN deliveries x ON x.report=i.report JOIN reports r ON r.id=i.report
               WHERE i.completion=v.id AND x.state='confirmed' AND r.recipient=?) ORDER BY v.task""", (target,)).fetchall()
        rows = [(v,) for v, z in rows if gotovye is None or z in gotovye]
        c.execute('INSERT INTO reports(id,snapshot,recipient,text,digest) VALUES(?,?,?,?,?)',
                  (rid, s.encode([t, seq, {'at': now.isoformat(), 'format': 'markdownv2', **(dop or {})}]), target, tekst, s.sha(tekst)))
        c.executemany('INSERT INTO report_items VALUES(?,?)', [(rid, v) for (v,) in rows])
        c.execute("INSERT INTO deliveries(id,report,state) VALUES(?,?,'queued')", (s.uid(), rid))
        s.audit(c, 'frozen', rid, zaversheniy=len(rows))
    return freeze


def dump(db):
    with s.tx(db, True) as c:
        return sqlite_vybor.dump_sha(c)


def repeticiya(ten, vyhod):
    vyhod = Path(vyhod)
    vyhod.mkdir(parents=True, exist_ok=True)
    db = vyhod / 'repeticiya.sqlite'
    s.check(not db.exists(), 'папка репетиции уже использована')
    schet = bekap(ten, db)
    zhurnal = []

    def log(scen, **kw):
        zhurnal.append(dict(scenariy=scen, **kw))

    facts = {k: 'repeticiya' for k in d.SOURCES}
    with s.tx(db) as c:
        c.execute("UPDATE project SET mode='active',session='repeticiya-A',epoch=epoch+1")
        tA = s.token(c)
    with s.tx(db, True) as c:
        tekst = '\n'.join(sv.sobrat(c, at('2026-12-18T09:02:00+00:00'), md=True))

    # shtatno + dva_signala
    with s.tx(db) as c:
        n1 = d.observe(c, tA, at('2026-12-18T09:02:00+00:00'), 'timer', facts)
        n2 = d.observe(c, tA, at('2026-12-18T09:03:00+00:00'), 'watchdog', facts)
        log('dva_signala', cikl_novyj=[n1, n2], ciklov=c.execute('SELECT count(*) FROM cycles WHERE profile=?', (d.PROFILE,)).fetchone()[0])
        r1 = d.release(c, tA, at('2026-12-18T09:03:00+00:00'), freeze=freezer(tekst, at('2026-12-18T09:03:00+00:00')))
        s.check(r1, 'нет выпуска 09:02')
        s.check(d.claim_report(c, tA, r1, at('2026-12-18T09:04:00+00:00')), 'отправка не выдана')
    with s.tx(db) as c:
        otpr = c.execute('SELECT text FROM reports WHERE id=?', (r1,)).fetchone()[0]
        d.receipt(c, r1, d.TARGET, 'msg-1')
        pl = d.plan(c)
        log('shtatno', vypusk=r1, otpravleno_sha=s.sha(otpr), plan_sha=s.sha(pl[1]), plan_ravno=pl == (r1, otpr), strok=len(otpr.splitlines()))
        s.check(pl == (r1, otpr), '/plan ≠ отправленному')

    # plan_chtenie (E09)
    do = dump(db)
    with s.tx(db, True) as c:
        a1, a2 = d.plan(c), d.plan(c)
        pred = [sv.sobrat(c, at('2026-12-18T09:05:00+00:00')) for _ in range(2)]
    log('plan_chtenie', dump_ne_izmenen=do == dump(db), plan_odinakov=a1 == a2, predprosmotr_odinakov=pred[0] == pred[1])
    s.check(do == dump(db), 'чтение изменило базу')

    # poteryan
    with s.tx(db) as c:
        d.observe(c, tA, at('2026-12-18T09:17:00+00:00'), 'timer', facts)
        r2 = d.release(c, tA, at('2026-12-18T09:18:00+00:00'), freeze=freezer(tekst, at('2026-12-18T09:18:00+00:00')))
        s.check(r2 and d.claim_report(c, tA, r2, at('2026-12-18T09:18:00+00:00')))
        d.lost(c, r2)
    with s.tx(db) as c:
        d.observe(c, tA, at('2026-12-18T09:32:00+00:00'), 'timer', facts)
        povtor = d.release(c, tA, at('2026-12-18T09:33:00+00:00'), freeze=freezer(tekst, at('2026-12-18T09:33:00+00:00')))
        for _ in range(2):
            d.receipt(c, r2, d.TARGET, 'msg-2')
        sost = c.execute('SELECT state,receipt FROM deliveries WHERE report=?', (r2,)).fetchone()
        dost = c.execute("SELECT count(*) FROM history WHERE kind='delivered' AND subject=?", (r2,)).fetchone()[0]
        log('poteryan', novyj_vypusk_pri_unknown=povtor, sostoyanie=sost[0], podtverzhdeno_raz=dost)
        s.check(povtor is None and sost[0] == 'confirmed' and dost == 1, 'потерянный ответ')

    # tishina
    with s.tx(db) as c:
        d.observe(c, tA, at('2026-12-18T21:34:00+00:00'), 'night', facts)
        r3 = d.release(c, tA, at('2026-12-18T21:35:00+00:00'), freeze=freezer(tekst, at('2026-12-18T21:35:00+00:00')))
        log('tishina', vypusk=r3)
        s.check(r3 is None, 'выпуск в тихие часы')

    # smena_roli
    with s.tx(db) as c:
        s.drain(c, tA)
        tB = d.transfer(c, tA, 'repeticiya-B', eligible=True, isolated=True, reason='owner')
    otkaz = None
    try:
        with s.tx(db) as c:
            d.observe(c, tA, at('2026-12-18T10:02:00+00:00'), 'timer', facts)
    except s.Conflict as e:
        otkaz = str(e)
    with s.tx(db) as c:
        d.observe(c, tB, at('2026-12-18T10:02:00+00:00'), 'resume', facts)
        r4 = d.release(c, tB, at('2026-12-18T10:03:00+00:00'), freeze=freezer(tekst, at('2026-12-18T10:03:00+00:00')))
        log('smena_roli', staraya_sessiya_otkaz=otkaz, novaya_vypusk=bool(r4), epoch=[tA[1], tB[1]])
        s.check(otkaz and r4, 'смена роли')
    with s.tx(db, True) as c:
        s.check(c.execute('PRAGMA integrity_check').fetchall() == [('ok',)])
        s.check(not c.execute('PRAGMA foreign_key_check').fetchall())
        log('itog', reports=c.execute('SELECT count(*) FROM reports').fetchone()[0],
            deliveries=dict(c.execute('SELECT state,count(*) FROM deliveries GROUP BY state').fetchall()),
            operations=c.execute('SELECT count(*) FROM operations').fetchone()[0])
    log('bekap', schet=schet)
    with open(vyhod / 'zhurnal-imitatora.jsonl', 'w', encoding='utf-8') as f:
        for z in zhurnal:
            f.write(json.dumps(z, ensure_ascii=False, default=str) + '\n')
    return zhurnal


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('ten'); a.add_argument('vyhod')
    x = a.parse_args()
    for z in repeticiya(x.ten, x.vyhod):
        print(json.dumps(z, ensure_ascii=False, default=str))
