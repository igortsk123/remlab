#!/usr/bin/env python3
"""AD2 · F: ИСПОЛНЕНИЕ И РАСХОДЫ (T-20261217-ai-director-2 F; kit/stage11 resources.py + одна правка Z109: проверка «можно ли» внутри order/claim, см. README; IMPLEMENT.md F).

1. `naznacheniya` — кто чем занят по базе: рабочий из колонки «кто» открытых задач (кандидат: первое «pN»/«рN»; текст свободный —
   как алиас-кандидат комплекта, не доказательство) против живых окон `workers`. Списки: окно без задачи (простой), задача у рабочего
   без окна, рабочий на нескольких открытых задачах.
2. `resursy` — платные группы Salad по ЛОКАЛЬНОМУ реестру держателей (`~/.local/state/remlab/salad-holders/*.json`, без сети):
   держатель жив (pid и время старта процесса) или нет, задача держателя есть ли в базе (алиас T) → `resources.resource` комплекта.
   Состояния группы у провайдера без чтения Salad нет → running неизвестен → комплект отвечает «reconcile» (сверить), не «стоп».
3. `repeticiya` — на КОПИИ теневой базы (штатный backup), активна только копия: одна настоящая открытая задача проходит
   legacy → ready → назначение → попытка → бронь файла; заказ через grant и pool комплекта: повтор того же заказа — та же операция
   (нет двойной выдачи), тот же товар по другому разрешению — отказ, бюджет с потолком — отказ сверх потолка, пул без потолка (P-072:
   денежного потолка нет) — допуск; квитанция имитатора провайдера → счёт → закрытие; счёт без квитанции — отказ; второй редактор
   того же файла — отказ; после передачи роли старая сессия не выдаёт; чужой ресурс — do-not-touch.

    python f_ispolnenie.py БАЗА [--repeticiya ПАПКА] [--derzhateli ПАПКА]
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import d_repeticiya  # noqa: E402
import dispatcher as d  # noqa: E402
import resources as r  # noqa: E402
from scenarii import v_ready  # noqa: E402
import store as s  # noqa: E402
from nablyudeniya import MASHINY, zadachi  # noqa: E402

RABOCHIJ = re.compile(r'(?<![\w])[pр](\d{1,2})(?![\w])')


def naznacheniya(c):
    _, rows = zadachi(c)
    okna = {sess.split()[-1].replace('р', 'p') for (sess,) in c.execute(
        "SELECT session FROM workers WHERE node='pakardev' AND status<>'offline' AND session GLOB 'рабочий p*'")}
    kto = {}
    for z, f, _ in rows:
        if int(f[3]) >= 100:
            continue
        m = RABOCHIJ.search(f[4])
        if m:
            kto.setdefault('p' + m[1], []).append(z)
    return dict(
        okno_bez_zadachi=sorted(okna - set(kto), key=lambda x: int(x[1:])),
        zadacha_bez_okna={w: zs for w, zs in sorted(kto.items()) if w not in okna},
        neskolko_zadach={w: zs for w, zs in sorted(kto.items()) if len(zs) > 1},
        bez_ispolnitelya=sorted((z for z, f, _ in rows if int(f[3]) < 100 and not RABOCHIJ.search(f[4])), key=lambda z: int(z[1:])))


def zanyatost(c):
    """Кто занят — по доказательству (E13): рабочий подтвердил поручение (assignment acked/running) И его окно видел последний обход.
    Окно без поручения — свободно; машина не ответила — неизвестно, и занятым такого рабочего не считаем; окно пропало — отдельно."""
    r = c.execute('SELECT snapshot FROM cycles ORDER BY slot_utc DESC LIMIT 1').fetchone()
    src = json.loads(r[0])['sources'].get('workers', '') if r else ''
    molchat = sorted(n for n, _ in MASHINY if not src or f'{n} ?' in src)
    v_rabote = {w: (a, t) for w, a, t in c.execute("SELECT worker,id,task FROM assignments WHERE state IN ('acked','running') ORDER BY id")}
    out = dict(zanyaty={}, svobodny=[], neizvestno=[], propali=[], molchat=molchat)
    for w, node, st in c.execute('SELECT id,node,status FROM workers ORDER BY id'):
        if node in molchat:
            out['neizvestno'].append(w)
        elif st == 'offline':
            if w in v_rabote:
                out['propali'].append(w)
        elif w in v_rabote:
            out['zanyaty'][w] = dict(zip(('poruchenie', 'zadacha'), v_rabote[w]))
        else:
            out['svobodny'].append(w)
    return out


def zhiv(rec):
    """Держатель жив: та же машина, pid есть и время старта процесса совпало (как holder_registry)."""
    if rec.get('host') != os.uname().nodename:
        return None                                        # чужая машина — проверить нельзя
    try:
        with open(f"/proc/{int(rec['pid'])}/stat") as f:
            start = f.read().rsplit(')', 1)[1].split()[19]
    except (OSError, ValueError, KeyError, IndexError):
        return False
    return str(rec.get('pid_start')) == start


def resursy(c, papka=None):
    papka = papka or os.path.expanduser('~/.local/state/remlab/salad-holders')
    t_ids = {v: task for task, v in c.execute("SELECT task,value FROM aliases WHERE namespace='T'")}
    out = []
    for p in sorted(glob.glob(os.path.join(papka, '*.json'))):
        try:
            rec = json.load(open(p, encoding='utf-8'))
        except (OSError, ValueError):
            out.append(dict(gruppa=os.path.basename(p), reshenie='reconcile', pochemu='запись не читается'))
            continue
        task = next((t_ids[k] for k in t_ids if k in str(rec.get('task', ''))), None)
        alive = zhiv(rec)
        tishina = (time.time() - float(rec.get('heartbeat_at') or 0)) / 60
        resh = r.resource(owned=task is not None, protected=False, running=None, silence=tishina, idle=None)
        out.append(dict(gruppa=rec.get('group'), derzhatel=rec.get('task'), host=rec.get('host'), zhiv=alive,
                        zadacha=task, tishina_min=round(tishina), reshenie=resh))
    return out


def repeticiya(ten, vyhod):
    vyhod = Path(vyhod)
    vyhod.mkdir(parents=True, exist_ok=True)
    db = vyhod / 'repeticiya-f.sqlite'
    s.check(not db.exists(), 'папка репетиции уже использована')
    d_repeticiya.bekap(ten, db)
    itog = {}
    t = d_repeticiya.aktivirovat_kopiyu(db, 'repeticiya-F')
    with s.tx(db) as c:
        import proverka
        proverka.pometit_stend(c)                                  # копия: платное — имитатор (Z109)
    with s.tx(db) as c:
        _, rows = zadachi(c)
        job = next(z for z, f, _ in rows if int(f[3]) < 100)
        vr = v_ready(c, job)                                       # пересмотр legacy → ready (уже ready — как есть; только копия)
        c.execute("INSERT INTO workers VALUES('rep/p1','rep','рабочий p1',NULL,'available') ON CONFLICT(id) DO NOTHING")
        c.execute("INSERT INTO workers VALUES('rep/p2','rep','рабочий p2',NULL,'available') ON CONFLICT(id) DO NOTHING")
        c.execute("INSERT INTO assignments VALUES('a1',?,1,'rep/p1','tools/x','base','issued')", (job,))
        c.execute("INSERT INTO reservations(assignment,repo,path) VALUES('a1','remlab','tools/direktor/x.py')")
        s.move(c, job, vr, 'running')
        for st in ('acked', 'running'):
            c.execute('UPDATE assignments SET state=? WHERE id=?', (st, 'a1'))
        c.execute("INSERT INTO attempts VALUES('a1-1','a1',1,'started',NULL)")
        try:
            c.execute("INSERT INTO assignments VALUES('a2',?,1,'rep/p2','tools/y','base','issued')", (job,))
            c.execute("INSERT INTO reservations(assignment,repo,path) VALUES('a2','remlab','tools/direktor/x.py')")
            itog['vtoroj_redaktor'] = 'ПРОПУЩЕН'
        except Exception as e:  # noqa: BLE001 — sqlite IntegrityError из подменённого модуля
            itog['vtoroj_redaktor'] = 'отказ: ' + str(e)
    with s.tx(db) as c:
        c.execute("INSERT INTO grants VALUES('g-rep','order','salad','owner',?,unixepoch()+3600,0,2)", (t[3],))
        c.execute("INSERT INTO grants VALUES('g-rep2','order','salad','owner',?,unixepoch()+3600,0,1)", (t[3],))
        r.define(c, t, 'bez-potolka', 'USD', None, 'P-072: денежного потолка нет')
        r.define(c, t, 's-potolkom', 'USD', 1_000_000, 'репетиция потолка')
        r.bind(c, t, 'g-rep', 'bez-potolka', ['tovar-1', 'tovar-2'], job, vr + 1, new_trial=False, approved=['tovar-1', 'tovar-2'],
               preflight=True, not_worse=True, owner_ok=True, evidence='репетиция')
        op1 = r.order(c, t, job, vr + 1, 'g-rep', 'tovar-1', 'salad', None, external=0)
        op1b = r.order(c, t, job, vr + 1, 'g-rep', 'tovar-1', 'salad', None, external=0)
        itog['povtor_zakaza'] = 'та же операция' if op1 == op1b else 'ДВОЙНАЯ ВЫДАЧА'
        r.bind(c, t, 'g-rep2', 's-potolkom', ['tovar-1'], job, vr + 1, new_trial=True, approved=['tovar-1'],
               preflight=True, not_worse=None, owner_ok=False, evidence='репетиция')
        try:
            r.order(c, t, job, vr + 1, 'g-rep2', 'tovar-1', 'salad', 500_000, external=0)
            itog['tot_zhe_tovar_drugoe_razreshenie'] = 'ПРОПУЩЕН'
        except s.Conflict as e:
            itog['tot_zhe_tovar_drugoe_razreshenie'] = 'отказ: ' + str(e)
    with s.tx(db) as c:
        c.execute("INSERT INTO grants VALUES('g-rep3','order','clore','owner',?,unixepoch()+3600,0,1)", (t[3],))
        r.bind(c, t, 'g-rep3', 's-potolkom', ['tovar-9'], job, vr + 1, new_trial=True, approved=['tovar-9'],
               preflight=True, not_worse=None, owner_ok=False, evidence='репетиция')
        try:
            r.order(c, t, job, vr + 1, 'g-rep3', 'tovar-9', 'clore', 2_000_000)
            itog['byudzhet'] = 'ПРОПУЩЕН'
        except s.Conflict as e:
            itog['byudzhet'] = 'отказ: ' + str(e)
    with s.tx(db) as c:
        try:
            r.bill(c, op1, 'salad', 'schet-0', 100, 'USD', 'имитатор')
            itog['schet_bez_kvitancii'] = 'ПРОПУЩЕН'
        except Exception as e:  # noqa: BLE001
            itog['schet_bez_kvitancii'] = 'отказ: ' + str(e)
    with s.tx(db) as c:
        r.claim(c, t, op1, external=0)
        s.reconcile(c, op1, 'salad', 'imitator-1', 'confirmed', 'имитатор провайдера')
        for _ in range(2):
            r.bill(c, op1, 'salad', 'schet-1', 250_000, 'USD', 'имитатор')
        r.closed(c, op1, 'salad', 'imitator-1', 'остановлено', final_bill='итог')
        itog['schet'] = dict(zip(('oplacheno', 'derzhim', 'neizvestno'), r.balance(c, 'bez-potolka')))
        itog['chuzhoj_resurs'] = r.resource(owned=False, protected=False, running=True, silence=1, idle=0)
        s.drain(c, t)
        t2 = d.transfer(c, t, 'repeticiya-F2', eligible=True, isolated=True, reason='owner')
    with s.tx(db) as c:
        try:
            r.order(c, t, job, vr + 1, 'g-rep', 'tovar-2', 'salad', None, external=0)
            itog['staraya_sessiya'] = 'ПРОПУЩЕНА'
        except s.Conflict as e:
            itog['staraya_sessiya'] = 'отказ: ' + str(e)
        itog['novaya_sessiya_epoch'] = t2[1]
        s.check(c.execute('PRAGMA foreign_key_check').fetchall() == [])
    itog['zadacha'] = job
    (vyhod / 'itog-f.json').write_text(json.dumps(itog, ensure_ascii=False, indent=1), encoding='utf-8')
    return itog


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--repeticiya'); a.add_argument('--derzhateli')
    x = a.parse_args()
    with s.tx(x.db, True) as c:
        print(json.dumps(dict(zanyatost=zanyatost(c), naznacheniya=naznacheniya(c), resursy=resursy(c, x.derzhateli)), ensure_ascii=False, indent=1))
    if x.repeticiya:
        print(json.dumps(repeticiya(x.db, x.repeticiya), ensure_ascii=False, indent=1))
