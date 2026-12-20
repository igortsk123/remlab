#!/usr/bin/env python3
"""AD2 · ПЕРЕКЛЮЧЕНИЕ И ВОЗВРАТ (kit/MIGRATION.md «Порядок переключения», «Возврат»; T-20261217-ai-director-2). Запускает директор.

  proverit   БАЗА [--stend itog.json]  условия: режим shadow, нет операций и выпусков в пути (queued/inflight/unknown), позиция журнала
             записана, свежий срез (< 20 мин), пересмотр legacy сделан (есть ready), вердикт стенда без провалов. → список препятствий.
  aktivirovat БАЗА --sessiya S --osnovanie "TG 7580"   shadow → active: новая сессия, epoch+1 (триггер комплекта authority_guard);
             только если proverit пуст; событие history `pereklyuchenie` с основанием. Не «слепой флаг»: старый токен после этого не действует.
  peredat    БАЗА --staraya S --novaya N --osnovanie "…"   смена действующего директора: drain старой + handover новой (epoch+1),
             одной транзакцией; в пути выпусков/операций быть не должно (20.12, algor → pakardev).
  zamorozit  БАЗА --sessiya S     active → draining (store.drain; триггер pause_queued снимает очередь выпусков и операций).
  vozvrat    БАЗА                 → recovery: AD2 выключен; снова включить — только новым instance (триггеры комплекта).
  sostoyanie БАЗА                 режим, epoch, сессия, выпуски по состояниям, операции в пути.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402


def sostoyanie(db):
    with s.tx(db, True) as c:
        mode, epoch, sess = c.execute('SELECT mode,epoch,session FROM project').fetchone()
        return dict(mode=mode, epoch=epoch, sessiya=sess,
                    vypuski=dict(c.execute('SELECT state,count(*) FROM deliveries GROUP BY state').fetchall()),
                    operacii_v_puti=c.execute("SELECT count(*) FROM operations WHERE status IN ('queued','inflight','unknown')").fetchone()[0],
                    statusy=dict(c.execute('SELECT state,count(*) FROM tasks GROUP BY state').fetchall()))


def proverit(db, stend=None, *, svezhest_min=20):
    bad = []
    with s.tx(db, True) as c:
        if c.execute('SELECT mode FROM project').fetchone()[0] != 'shadow':
            bad.append('режим не shadow')
        n = c.execute("SELECT count(*) FROM operations WHERE status IN ('queued','inflight','unknown')").fetchone()[0]
        if n:
            bad.append(f'операций в пути {n}')
        n = c.execute("SELECT count(*) FROM deliveries WHERE state IN ('queued','inflight','unknown')").fetchone()[0]
        if n:
            bad.append(f'выпусков в пути {n}')
        if not c.execute("SELECT 1 FROM history WHERE kind='ad2.poziciya'").fetchone():
            bad.append('позиция журнала не записана (не было дозаписи)')
        if not c.execute("SELECT 1 FROM tasks WHERE state='ready'").fetchone():
            bad.append('пересмотр legacy не сделан (нет ready)')
        at = c.execute("SELECT max(at) FROM history WHERE kind IN ('ad2.dozapis','snapshot_imported')").fetchone()[0]
    if at:
        vozr = (datetime.now(timezone.utc) - datetime.fromisoformat(at.replace('Z', '+00:00'))).total_seconds() / 60
        if vozr > svezhest_min:
            bad.append(f'последний срез {int(vozr)} мин назад (> {svezhest_min}) — сначала srez.sh + dozapis.py')
    if stend:
        it = json.load(open(stend, encoding='utf-8'))
        if it.get('ne_proshli'):
            bad.append('стенд: провалы ' + ','.join(it['ne_proshli']))
    return bad


def aktivirovat(db, sessiya, osnovanie, stend=None):
    s.check(sessiya and sessiya != 'unassigned' and osnovanie and osnovanie.strip(), 'сессия и основание обязательны')
    bad = proverit(db, stend)
    s.check(not bad, 'переключение запрещено: ' + '; '.join(bad))
    with s.tx(db) as c:
        c.execute("UPDATE project SET mode='active',session=?,epoch=epoch+1", (sessiya,))
        s.audit(c, 'pereklyuchenie', sessiya, osnovanie=osnovanie, token=s.token(c))
        return s.token(c)


def peredat(db, staraya, novaya, osnovanie, prichina='owner'):
    """Смена ДЕЙСТВУЮЩЕГО директора (20.12: algor → pakardev) штатно по комплекту: заморозка старой сессии (store.drain, очередь
    выпусков снята) и передача новой (dispatcher.transfer → store.handover: epoch+1, триггер authority_guard) — одной транзакцией.
    Старый токен после этого не действует. Только из active, старая сессия названа верно, в пути нет выпусков и операций (их квитанции —
    у старой сессии). Событие history `pereklyuchenie` с основанием, как у aktivirovat. → новый токен."""
    import dispatcher as d
    s.check(novaya and novaya not in ('unassigned', staraya) and osnovanie and osnovanie.strip(), 'новая сессия и основание обязательны')
    with s.tx(db) as c:
        t = s.token(c)
        s.check(c.execute('SELECT mode FROM project').fetchone() == ('active',), 'передача — только из active')
        s.check(t[2] == staraya, f'действующая сессия {t[2]}, не {staraya}')
        n = c.execute("SELECT (SELECT count(*) FROM deliveries WHERE state IN ('inflight','unknown'))"
                      " + (SELECT count(*) FROM operations WHERE status IN ('inflight','unknown'))").fetchone()[0]
        s.check(not n, f'в пути выпусков/операций {n} — сперва квитанции старой сессии')
        s.drain(c, t)
        nov = d.transfer(c, t, novaya, eligible=True, isolated=True, reason=prichina)
        s.audit(c, 'pereklyuchenie', novaya, osnovanie=osnovanie, prezhnyaya=staraya, token=nov)
        return nov


def zamorozit(db, sessiya):
    with s.tx(db) as c:
        t = s.token(c)
        s.check(t[2] == sessiya, 'заморозить может только действующая сессия')
        s.drain(c, t)


def vozvrat(db):
    with s.tx(db) as c:
        c.execute("UPDATE project SET mode='recovery'")
        s.audit(c, 'vozvrat', 'project')


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    for name in ('proverit', 'aktivirovat', 'peredat', 'zamorozit', 'vozvrat', 'sostoyanie'):
        p = sub.add_parser(name)
        p.add_argument('db')
        if name == 'peredat':
            p.add_argument('--staraya', required=True)
            p.add_argument('--novaya', required=True)
            p.add_argument('--osnovanie', required=True)
            p.add_argument('--prichina', default='owner', choices=['owner', 'limit', 'silence30'])
        if name in ('proverit', 'aktivirovat'):
            p.add_argument('--stend')
        if name in ('aktivirovat', 'zamorozit'):
            p.add_argument('--sessiya', required=True)
        if name == 'aktivirovat':
            p.add_argument('--osnovanie', required=True)
    x = a.parse_args()
    if x.cmd == 'proverit':
        bad = proverit(x.db, x.stend)
        print('можно переключать' if not bad else 'НЕЛЬЗЯ: ' + '; '.join(bad))
        sys.exit(1 if bad else 0)
    elif x.cmd == 'aktivirovat':
        print('AD2 включён:', aktivirovat(x.db, x.sessiya, x.osnovanie, x.stend))
    elif x.cmd == 'peredat':
        print('AD2 передан:', peredat(x.db, x.staraya, x.novaya, x.osnovanie, x.prichina))
    elif x.cmd == 'zamorozit':
        zamorozit(x.db, x.sessiya)
    elif x.cmd == 'vozvrat':
        vozvrat(x.db)
    print(json.dumps(sostoyanie(x.db), ensure_ascii=False))
