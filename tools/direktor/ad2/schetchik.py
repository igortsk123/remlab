#!/usr/bin/env python3
"""AD2 · СЧЁТЧИК ИСПЫТАНИЯ ЗА ОКНО (владелец TG 7989 через директора 18.12 13:46: «сутки, потом выгрузка аудита»). Только чтение.

  vypuski       выпуски окна: по состояниям доставки (confirmed / unknown / inflight / withdrawn), с номерами сообщений-квитанций
  propuski      слоты публикации (dispatcher.publication: 07:04–21:00 по Лондону, каждые 15 мин) без выпуска — с причиной
                (нет цикла / цикл есть, выпуска нет / прошлый не подтверждён)
  lozhnye       ❗ строки выпусков, которые не означают «застряло»: задача на 100 %, или по «кто» ждёт внешнего (выкладки, пачки,
                кадров, владельца) — хода и не должно быть; причина у каждой
  bez_zakrytiya слова владельца без решения на конец окна (routing; clarify — открыто) + сравнение со счётом журнала, если дан

    python schetchik.py БАЗА --ot 2026-12-18T14:02Z [--do …] [--zhurnal-schet N] [--json файл]
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import dispatcher as d  # noqa: E402
import dostavka  # noqa: E402
import razbor as rz  # noqa: E402
import store as s  # noqa: E402

from svodka_iz_bazy import ZHDYOT  # noqa: E402  — один признак «ждёт внешнего» со сводкой
STROKA = re.compile(r'^❗ (?:Z(\d+) · |(\d+)\\?\. )')   # новый вид (Z104) и прежний — в уже отправленных выпусках


def vremya(x):
    return datetime.fromisoformat(x.replace('Z', '+00:00')).astimezone(timezone.utc)


def reestr_na(c, kogda):
    """Реестр (последняя версия D03, импортированная не позже момента kogda): {Z: (%, кто)}."""
    rows = c.execute("""SELECT i.digest, i.at FROM imports i WHERE EXISTS(SELECT 1 FROM legacy l WHERE l.batch=i.digest AND l.source='D03')
                        ORDER BY i.rowid""").fetchall()
    b = None
    for dg, at in rows:
        if vremya(at.replace(' ', 'T') + ('' if 'Z' in at or '+' in at else 'Z')) <= kogda:
            b = dg
    b = b or (rows[-1][0] if rows else None)
    return {ref: (int(raw.split('\t')[3]), raw.split('\t')[4]) for ref, raw in
            c.execute("SELECT ref,raw FROM legacy WHERE batch=? AND source='D03' AND ref GLOB 'Z[0-9]*'", (b,))}


def schitat(db, ot, do, zhurnal_schet=None):
    with s.tx(db, True) as c:
        rep = []
        for rid, text, created, state, receipt in c.execute(
                """SELECT r.id, r.text, r.created, dl.state, dl.receipt FROM reports r JOIN deliveries dl ON dl.report=r.id
                   WHERE r.recipient<>'demo-bot/demo-owner' ORDER BY r.created"""):
            slot = vremya(rid.split('/')[1])
            if ot <= slot <= do:
                rep.append(dict(slot=slot.isoformat(timespec='minutes'), state=state, strok=len(text.splitlines()),
                                kvitanciya=dostavka.tr_nomer(c, rid, receipt), text=text))
        vypushcheno = {r['slot'] for r in rep}
        propuski = []
        for slot in d.slots(ot, do):
            if not d.publication(slot) or d.publication(slot) != d.stamp(slot):
                continue
            k = slot.isoformat(timespec='minutes')
            if k in vypushcheno:
                continue
            cyc = c.execute('SELECT state FROM cycles WHERE profile=? AND slot_utc=?', (d.PROFILE, d.stamp(slot))).fetchone()
            propuski.append(dict(slot=k, prichina='нет цикла — обход/выпуск не запускался' if not cyc
                                 else f'цикл {cyc[0]}, выпуска нет (прошлый не подтверждён или обход не дошёл до выпуска)'))
        lozhnye, vsego_vosklic = [], 0
        for r in rep:
            reestr = reestr_na(c, vremya(r['slot']) + timedelta(minutes=15))
            for line in r['text'].splitlines():
                m = STROKA.match(line)
                if not m:
                    continue
                vsego_vosklic += 1
                z = 'Z' + (m[1] or m[2])
                pct, kto = reestr.get(z, (None, ''))
                if pct == 100:
                    lozhnye.append(dict(slot=r['slot'], z=z, prichina='задача на 100 % — не застряла'))
                elif ZHDYOT.search(kto):
                    lozhnye.append(dict(slot=r['slot'], z=z, prichina='ждёт внешнего, хода и не должно быть: «' + kto[:70] + '»'))
        otkr = rz.nerazobrano(c)
    return dict(
        okno=dict(ot=ot.isoformat(timespec='minutes'), do=do.isoformat(timespec='minutes')),
        vypuski=dict(vsego=len(rep), po_sostoyaniyam={st: sum(1 for r in rep if r['state'] == st) for st in {r['state'] for r in rep}},
                     strok_max=max((r['strok'] for r in rep), default=0), spisok=[{k: v for k, v in r.items() if k != 'text'} for r in rep]),
        propuski=dict(vsego=len(propuski), spisok=propuski),
        vosklicanij=vsego_vosklic, lozhnye=dict(vsego=len(lozhnye), spisok=lozhnye),
        bez_zakrytiya=dict(ad2=len(otkr), iz_nih_clarify=sum(1 for *_, z in otkr if z), zhurnal=zhurnal_schet,
                           raznica=(len(otkr) - sum(1 for *_, z in otkr if z) - zhurnal_schet) if zhurnal_schet is not None else None))


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--ot', required=True); a.add_argument('--do'); a.add_argument('--zhurnal-schet', type=int)
    a.add_argument('--json')
    x = a.parse_args()
    r = schitat(x.db, vremya(x.ot), vremya(x.do) if x.do else datetime.now(timezone.utc), x.zhurnal_schet)
    if x.json:
        open(x.json, 'w', encoding='utf-8').write(json.dumps(r, ensure_ascii=False, indent=1))
    print(json.dumps({k: (v if k != 'vypuski' else {kk: vv for kk, vv in v.items() if kk != 'spisok'}) for k, v in r.items()},
                     ensure_ascii=False, indent=1))
