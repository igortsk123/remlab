#!/usr/bin/env python3
"""AD2 · ВНЕШНИЙ НАБЛЮДАТЕЛЬ ДИРЕКТОРА (dispatcher.watch этапа 10; E11; T-20261217-ai-director-2 §2 п. 1).

Только чтение и вердикт, никого не включает и ничего не шлёт — второй активный директор появиться не может.
Факты: узел директора отвечает (ssh, машина — kto.py), окно директора есть (tmux), файл /plan есть и сколько минут молчит,
состояние цикла последнего слота в базе AD2. → watch(): ok | check-sources | diagnose | check-candidate | external-alert.

    python nablyudatel.py БАЗА [--seychas ISO]
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE, os.path.dirname(HERE)]
import sqlite_vybor  # noqa: E402,F401  — до store
import dispatcher as d  # noqa: E402
import kto as KTO  # noqa: E402
import store as s  # noqa: E402

FAYL = '.local/state/remlab/svodka-obhoda.md'
# Строка «Директор:» — из РАБОЧЕЙ копии (как srez.sh), не из копии ветки: 17.12 в main она «router», и стенд из копии ветки
# смотрел на router (сводка там молчит 4 дня), когда директор — algor. Расхождение — препятствие §2.6 perekluchenie.md.
PLAN = os.path.join(os.environ.get('REMLAB_REPO') or os.path.expanduser('~/igor/remlab'), '.memory_bank', 'plan-zadach.md')


def fakty_uzla(run=subprocess.run, plan=None):
    """{'service','session','signal_file','mtime'} узла директора; узел не ответил — service False."""
    mashina = KTO.iz_plana(plan or PLAN)
    m = KTO.MASHINY[mashina]
    sh = (f'tmux has-session -t {m.okno.split(":")[0]} 2>/dev/null && echo S1 || echo S0; '
          f'[ -f ~/{FAYL} ] && stat -c %Y ~/{FAYL} || echo F0')
    argv = ['bash', '-c', sh] if m.ssh is None else ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', m.ssh, sh]
    try:
        r = run(argv, capture_output=True, text=True, timeout=30)
        if r.returncode != 0 and not r.stdout:
            raise RuntimeError(r.stderr)
    except Exception:  # noqa: BLE001 — узел не ответил
        return dict(mashina=mashina, service=False, session=False, signal_file=False, mtime=None)
    out = r.stdout.split()
    mt = None if 'F0' in out else int(out[-1])
    return dict(mashina=mashina, service=True, session='S1' in out, signal_file=mt is not None, mtime=mt)


def reshenie(db, f, now, *, limit=False):
    slot = d.stamp(d.latest(now))
    with s.tx(db, True) as c:
        r = c.execute('SELECT state FROM cycles WHERE profile=? AND slot_utc=?', (d.PROFILE, slot)).fetchone()
    tishina = (now.timestamp() - f['mtime']) / 60 if f.get('mtime') else 0     # нет файла — молчание неизвестно: diagnose, не кандидат
    v = d.watch(service=f['service'], session=f['session'], signal_file=f['signal_file'],
                cycle_state=r[0] if r else None, minutes_silent=int(tishina), limit=limit)
    return dict(slot=slot, cikl=r[0] if r else None, tishina_min=int(tishina) if f.get('mtime') else None, vyvod=v, fakty=f)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--seychas')
    x = a.parse_args()
    now = datetime.fromisoformat(x.seychas) if x.seychas else datetime.now(timezone.utc)
    print(json.dumps(reshenie(x.db, fakty_uzla(), now), ensure_ascii=False, default=str))
