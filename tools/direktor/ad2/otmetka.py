#!/usr/bin/env python3
"""AD2 · ОТМЕТКА ДЛЯ ВНЕШНЕГО СТОРОЖА (аудит 16 п. 4). Таймер pakardev раз в 5 минут: читает базу (только чтение) и шлёт на сервер сайта,
какой обход сделан последним и какая сводка ДОСТАВЛЕНА последней. Решает и пишет владельцу сервер (`infra/server/direktor-deadman.py`) —
сессия директора в цепочке не участвует. В отметке нет ни текстов, ни имён, ни номеров сообщений.

    otmetka.py poslat БАЗА [--kuda ХОСТ]     отправить; в ответ сервер отдаёт последнюю строку своего журнала → vneshnij.json:
                                             сторож сам замолчал — «❗» в сводке (vosstanovlenie.stroki_svodki), проверка взаимная
    otmetka.py pokazat БАЗА                  показать отметку, никуда не слать
    otmetka.py pauza --do ISO | --snyat      объявленная пауза (перезагрузка, работы): сервер молчит до этого времени, но не дольше 12 ч
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402

KUDA = 'root@89.167.127.0'
PORT = '22222'
NA_SERVERE = ('mkdir -p /opt/remlab/ad2 && cat > /opt/remlab/ad2/otmetka.json.tmp && mv /opt/remlab/ad2/otmetka.json.tmp '
              '/opt/remlab/ad2/otmetka.json && { tail -n 1 /opt/remlab/ad2/zhurnal.jsonl 2>/dev/null || true; }')
MOLCHIT_MIN = 20


def slot_vypuska(rid):
    """«remlab-p070/<слот UTC>/<sha>» → слот."""
    return rid.split('/')[1]


def sobrat(db, now=None):
    ot = dict(vremya=(now or datetime.now(timezone.utc)).isoformat(timespec='seconds'))
    try:
        with open(rs.put('pauza-do', 'AD2_PAUZA'), encoding='utf-8') as f:
            ot['pauza_do'] = f.read().strip()
    except OSError:
        pass
    try:
        with s.tx(db, True) as c:
            ot['rezhim'], ot['epoch'] = c.execute('SELECT mode,epoch FROM project').fetchone()
            r = c.execute("SELECT slot_utc,state FROM cycles WHERE state<>'open' ORDER BY slot_utc DESC LIMIT 1").fetchone()
            ot['cikl'], ot['cikl_itog'] = r or (None, None)
            r = c.execute("""SELECT d.report,max(h.at) FROM deliveries d JOIN history h ON h.subject=d.report AND h.kind='delivered'
                             WHERE d.state='confirmed' GROUP BY d.report ORDER BY d.report DESC LIMIT 1""").fetchone()
            ot['vypusk'], ot['dostavleno'] = (slot_vypuska(r[0]), r[1]) if r else (None, None)
            ot['v_puti'] = [[slot_vypuska(i), st] for i, st in
                            c.execute("SELECT report,state FROM deliveries WHERE state IN ('queued','inflight','unknown') ORDER BY report")]
    except Exception as e:  # noqa: BLE001 — беда с базой и есть то, о чём надо сообщить
        ot['oshibka'] = f'{type(e).__name__}: {e}'[:160]
    return ot


def poslat(db, kuda=KUDA, run=subprocess.run, now=None):
    ot = sobrat(db, now)
    itog = dict(otpravleno=ot['vremya'], ok=False)
    try:
        r = run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-p', PORT, kuda, NA_SERVERE],
                input=json.dumps(ot, ensure_ascii=False), capture_output=True, text=True, timeout=60)
        itog['ok'] = r.returncode == 0
        if not itog['ok']:
            itog['prichina'] = f'ssh код {r.returncode}'
        elif r.stdout.strip():
            itog['storozh'] = json.loads(r.stdout.strip().splitlines()[-1]).get('vremya')
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        itog['prichina'] = type(e).__name__
    p = rs.put('vneshnij.json', 'AD2_VNESHNIJ')
    prezhnij = prochitat()
    itog['ok_posl'] = ot['vremya'] if itog['ok'] else prezhnij.get('ok_posl')
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(itog, f, ensure_ascii=False)
    os.replace(p + '.tmp', p)
    return itog


def prochitat():
    try:
        with open(rs.put('vneshnij.json', 'AD2_VNESHNIJ'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def stroka(now=None):
    """❗ в сводку, если отметки не уходят или сам сторож на сервере не работает; сторож не поставлен (файла нет) — None."""
    z = prochitat()
    if not z:
        return None
    now = now or datetime.now(timezone.utc)
    star = lambda x: not x or now - datetime.fromisoformat(x) > timedelta(minutes=MOLCHIT_MIN)  # noqa: E731
    if star(z.get('ok_posl')):
        return '❗ AD2: отметки внешнему сторожу не уходят'
    if star(z.get('storozh')):
        return '❗ AD2: внешний сторож на сервере не работает'
    return None


def main(argv=None):
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    for n in ('poslat', 'pokazat'):
        p = sub.add_parser(n)
        p.add_argument('db')
        if n == 'poslat':
            p.add_argument('--kuda', default=KUDA)
    p = sub.add_parser('pauza')
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--do')
    g.add_argument('--snyat', action='store_true')
    x = a.parse_args(argv)
    if x.cmd == 'pokazat':
        print(json.dumps(sobrat(x.db), ensure_ascii=False))
        return 0
    if x.cmd == 'pauza':
        do = '' if x.snyat else datetime.fromisoformat(x.do).astimezone(timezone.utc).isoformat(timespec='seconds')
        p = rs.put('pauza-do', 'AD2_PAUZA')
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(do)
        print('пауза снята' if x.snyat else f'пауза до {do}; уйдёт со следующей отметкой')
        return 0
    it = poslat(x.db, x.kuda)
    print(json.dumps(it, ensure_ascii=False))
    return 0 if it['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
