#!/usr/bin/env python3
"""AD2 · ПРОГНОЗЫ (decisions этапа 3 + director.compare этапа 4; E08, E18; T-20261217-ai-director-2 §2 п. 1).

  dat         прогноз по задаче: метрика, единица, выборка, метод, начало, срок, цель — строка decisions с текущими версиями
              полномочий и задачи (06-DIRECTOR-ALGORITHM §5). Внешних команд нет — operations не создаются.
  peresmotr   новая редакция: НОВАЯ строка decisions со ссылкой на прежнюю, причиной и своим сроком; прежняя остаётся
              с исходным сроком (E08). Задача — та же; П1 не подбирается.
  zamer       наблюдение по прогнозу (observations с decision; measured — с числом).
  proverit    что делать сейчас (E18): до срока при движении — observe (без перезапуска); срок прошёл, финального замера нет —
              diagnose с ответственным и временем следующей проверки; есть замер на срок — итог director.compare (met/missed/…).
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import director as D  # noqa: E402
import store as s  # noqa: E402

KLYUCHI = ('metric', 'unit', 'sample', 'method', 'start', 'due', 'target')


def dat(c, t, task, forecast, basis, *, prezhnij=None, prichina=None):
    s.check(set(KLYUCHI) <= set(forecast) and basis and basis.strip(), 'прогноз неполный или без основания')
    s.check(type(forecast['start']) is int and type(forecast['due']) is int and forecast['due'] > forecast['start'], 'срок')
    rev, ver = c.execute('SELECT rev,version FROM tasks WHERE id=?', (task,)).fetchone()
    f = dict(forecast, task=task, rev=rev, prezhnij=prezhnij, prichina=prichina)
    did = s.uid()
    c.execute('INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?,?)',
              (did, task, rev, ver, t[0], t[1], t[2], t[3], basis, s.encode(f),
               datetime.fromtimestamp(forecast['due'], timezone.utc).isoformat()))
    s.audit(c, 'forecast', task, decision=did, prezhnij=prezhnij, prichina=prichina)
    return did


def peresmotr(c, t, prezhnij, novyj_srok, prichina):
    s.check(prichina and prichina.strip(), 'пересмотр без причины')
    task, basis, f = c.execute('SELECT task,basis,forecast FROM decisions WHERE id=?', (prezhnij,)).fetchone()
    f = json.loads(f)
    return dat(c, t, task, dict({k: f[k] for k in KLYUCHI}, due=novyj_srok), basis, prezhnij=prezhnij, prichina=prichina)


def zamer(c, decision, value, observed, source, status='measured'):
    task, rev = c.execute('SELECT task,rev FROM decisions WHERE id=?', (decision,)).fetchone()
    oid = f'prognoz/{decision[:8]}/{observed}'
    c.execute('INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)',
              (oid, task, rev, decision, json.loads(c.execute('SELECT forecast FROM decisions WHERE id=?', (decision,)).fetchone()[0])['metric'],
               None if value is None else str(value), status, source, str(observed)))
    return oid


def proverit(c, decision, now, *, kto='исполнитель задачи', shag_min=15):
    f = json.loads(c.execute('SELECT forecast FROM decisions WHERE id=?', (decision,)).fetchone()[0])
    obs = c.execute("SELECT value,observed,status FROM observations WHERE decision=? ORDER BY CAST(observed AS INTEGER)", (decision,)).fetchall()
    posl = obs[-1] if obs else None
    if now < f['due']:
        return dict(deystvie='observe', pochemu='срок не настал' + (', движение есть' if posl and posl[2] == 'measured' else ''),
                    sleduyushchaya=min(f['due'], now + shag_min * 60))
    finalnyj = [o for o in obs if o[2] == 'measured' and int(o[1]) == f['due']]
    if not finalnyj:
        return dict(deystvie='diagnose', kto=kto, pochemu='срок прошёл, финального замера нет — сигнал пропал, не провал исполнителя',
                    sleduyushchaya=now + shag_min * 60)
    v, ts, st = finalnyj[-1]
    ozhid = dict({k: f[k] for k in ('metric', 'unit', 'sample', 'method', 'start', 'due', 'target')}, task=f['task'], rev=f['rev'])
    fakt = dict(ozhid, status=st, observed=int(ts), value=float(v))
    return dict(deystvie='itog', itog=D.compare(ozhid, fakt))


def istoriya(c, task):
    """Все редакции прогнозов задачи: (id, срок, прежний, причина)."""
    out = []
    for did, f in c.execute('SELECT id,forecast FROM decisions WHERE task=? ORDER BY rowid', (task,)):
        f = json.loads(f)
        out.append((did, f['due'], f.get('prezhnij'), f.get('prichina')))
    return out


def seychas():
    return int(datetime.now(timezone.utc).timestamp())


__all__ = ['dat', 'peresmotr', 'zamer', 'proverit', 'istoriya', 'timedelta']
