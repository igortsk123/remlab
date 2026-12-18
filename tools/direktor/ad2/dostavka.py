#!/usr/bin/env python3
"""AD2 · АДАПТЕР ДОСТАВКИ через того же бота (T-20261217-ai-director-2, §2 п. 3 perekluchenie.md; директор 17.12 23:06).

Второго приёмника нет: в Telegram AD2 не ходит. Выпуск замораживает и выдаёт текст сервис (dispatcher комплекта), отправляет его
действующая сессия директора своим ботом, номер сообщения бота возвращается квитанцией `dispatcher.receipt`.

    dostavka.py vydat      БАЗА --sessiya S --poluchatel БОТ/ЧАТ [--seychas ISO] [--papka P]
        наблюдение слота (если ещё нет) → release (freeze = сводка из базы) → claim_report (inflight) → текст в файл P/<слот>.md.
        Печатает JSON {vypusk, fayl (короткая сводка владельцу, 5–8 строк — её и замораживает выпуск), fayl_plan (полная — в /plan), strok};
        --vopros «❓ 118, 121 — у владельца» (повторяемый) — строки ❓ директора в конец короткой сводки, место под них оставляется; выпуска нет (тихие часы, слот уже выпущен, прошлый не подтверждён) — {vypusk: null, pochemu}.
    dostavka.py kvitanciya БАЗА ВЫПУСК НОМЕР_СООБЩЕНИЯ --poluchatel БОТ/ЧАТ
        квитанция: номер сообщения, которое бот отправил. Повтор того же номера — без изменений; другой номер — отказ.
    dostavka.py poteryan   БАЗА ВЫПУСК     — отправка была, ответа нет (unknown): новый выпуск не создаётся до квитанции.
    dostavka.py plan       БАЗА            — /plan = текст последнего ПОДТВЕРЖДЁННОГО выпуска (dispatcher.plan).

Полномочия: --sessiya должна совпасть с действующей сессией базы (mode=active); иначе отказ — старая сессия ничего не выпускает.
Получатель (dispatcher.TARGET) задаётся при запуске, файл комплекта не меняется; имитатор комплекта demo-bot/demo-owner — только в тестах.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import d_repeticiya as rep  # noqa: E402
import dispatcher as d  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402


def poluchatel(p):
    s.check(p and '/' in p and p != 'demo-bot/demo-owner' or os.environ.get('AD2_IMITATOR') == '1', 'получатель БОТ/ЧАТ; имитатор — только в тестах')
    d.TARGET = p


def token(c, sessiya):
    t = s.token(c)
    s.check(t[2] == sessiya, 'сессия не действующая — выпуск только у действующего директора')
    s.auth(c, t)
    return t


def vydat(db, sessiya, now, papka, *, okna=None, koren=None, voprosy=()):
    with s.tx(db, True) as c:
        t = token(c, sessiya)
    slot = d.stamp(d.latest(now))
    with s.tx(db, True) as c:
        est = c.execute('SELECT 1 FROM cycles WHERE profile=? AND slot_utc=?', (d.PROFILE, slot)).fetchone()
    if not est:
        nab.sobrat(db, now, okna=okna, koren=koren, token=t)
    with s.tx(db) as c:
        token(c, sessiya)
        tekst = '\n'.join(sv.kratkaya_iz_bazy(c, now, list(voprosy)))   # владельцу: 5–8 строк (правило 18.12 07:05)
        polnyj = '\n'.join(sv.sobrat(c, now, md=True))                                             # полное — в /plan
        rid = d.release(c, t, now, freeze=rep.freezer(tekst, now))
        if not rid:
            return dict(vypusk=None, pochemu='нет выпуска: тихие часы, слот уже выпущен или прошлый не подтверждён')
        s.check(d.claim_report(c, t, rid, now), 'выпуск просрочен')
    Path(papka).mkdir(parents=True, exist_ok=True)
    fayl = Path(papka) / (slot.replace(':', '') + '.md')
    fayl.write_text(tekst + '\n', encoding='utf-8')
    fayl_plan = Path(papka) / (slot.replace(':', '') + '-plan.md')
    fayl_plan.write_text(polnyj + '\n', encoding='utf-8')
    return dict(vypusk=rid, fayl=str(fayl), strok=len(tekst.splitlines()), fayl_plan=str(fayl_plan))


def kvitanciya(db, rid, nomer):
    s.check(str(nomer).strip().isdigit(), 'номер сообщения бота — число')
    with s.tx(db) as c:
        d.receipt(c, rid, d.TARGET, str(nomer).strip())
        return c.execute('SELECT state,receipt FROM deliveries WHERE report=?', (rid,)).fetchone()


def poteryan(db, rid):
    with s.tx(db) as c:
        d.lost(c, rid)


def plan(db):
    with s.tx(db, True) as c:
        return d.plan(c)


def main(argv=None):
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    v = sub.add_parser('vydat'); v.add_argument('db'); v.add_argument('--sessiya', required=True); v.add_argument('--poluchatel', required=True)
    v.add_argument('--seychas'); v.add_argument('--papka', default='vypuski')
    v.add_argument('--vopros', action='append', default=[], help='строка ❓ директора (повторяемый) — в конец короткой сводки')
    k = sub.add_parser('kvitanciya'); k.add_argument('db'); k.add_argument('rid'); k.add_argument('nomer'); k.add_argument('--poluchatel', required=True)
    p = sub.add_parser('poteryan'); p.add_argument('db'); p.add_argument('rid')
    pl = sub.add_parser('plan'); pl.add_argument('db')
    x = a.parse_args(argv)
    if x.cmd == 'vydat':
        poluchatel(x.poluchatel)
        now = datetime.fromisoformat(x.seychas) if x.seychas else datetime.now(timezone.utc)
        print(json.dumps(vydat(x.db, x.sessiya, now, x.papka, voprosy=x.vopros), ensure_ascii=False))
    elif x.cmd == 'kvitanciya':
        poluchatel(x.poluchatel)
        print(kvitanciya(x.db, x.rid, x.nomer))
    elif x.cmd == 'poteryan':
        poteryan(x.db, x.rid)
    else:
        r = plan(x.db)
        print(r[1] if r else '(подтверждённых выпусков нет)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
