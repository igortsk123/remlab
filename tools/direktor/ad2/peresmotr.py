#!/usr/bin/env python3
"""AD2 · ПЕРЕСМОТР LEGACY-ЗАДАЧ (§2 п. 2 perekluchenie.md; директор 17.12 23:06: «предложи таблицу Z → ready/inbox/cancelled/legacy,
утвержу я»).

  predlozhit  по последней версии реестра в базе — предложение статуса каждой задачи с причиной (правила ниже). Ничего не пишет.
  primenit    утверждённая директором таблица (TSV «Z<TAB>статус», строки с # — пропуск) → store.move комплекта legacy → ready |
              inbox | cancelled одной транзакцией; legacy — без изменений. Переход вне схемы, неизвестная задача или задача
              не в legacy — отказ всего (ничего не записано). Повтор той же таблицы — без изменений.

Правила предложения (решает директор, не код):
  • 100 % — legacy: «готово» в реестре — не приёмка комплекта (pass по проверке); ждёт приёмки, в работу не возвращается;
  • «очередь» в столбце «кто» — inbox (ждёт исполнителя);
  • пауза / ждёт владельца / отложено — inbox (ждёт решения), причина — из «кто»;
  • снята / отменена / не делаем — cancelled;
  • остальное открытое — ready (в работе или ждёт выкладки — видно в «кто»).
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402
from nablyudeniya import zadachi  # noqa: E402

PAUZA = re.compile(r'пауз|ждёт владельц|жду владельц|владелец (думает|проверит)|отлож', re.I)
SNYATA = re.compile(r'^\s*(задача )?(снят|отмен|не делаем)', re.I)    # в начале «кто»: «потолок снят» — не снятая задача (Z54, 17.12)


def predlozhit(c):
    _, rows = zadachi(c)
    out = []
    for z, f, _ in rows:
        pct, kto = int(f[3]), f[4]
        if pct >= 100:
            st, why = 'legacy', 'готово по реестру — ждёт приёмки комплекта (pass), в работу не возвращается'
        elif SNYATA.search(kto):
            st, why = 'cancelled', 'в «кто»: ' + kto[:60]
        elif kto.startswith('очередь'):
            st, why = 'inbox', 'в очереди — ждёт исполнителя'
        elif PAUZA.search(kto):
            st, why = 'inbox', 'ждёт решения: ' + kto[:60]
        else:
            st, why = 'ready', kto[:60] or 'открыта'
        out.append(dict(z=z, sut=f[2], pct=pct, kto=kto, status=st, pochemu=why,
                        sostoyanie=c.execute('SELECT state FROM tasks WHERE id=?', (z,)).fetchone()[0]))
    return out


def primenit(db, tablica):
    plan = []
    for line in open(tablica, encoding='utf-8'):
        if not line.strip() or line.startswith('#'):
            continue
        z, st = line.rstrip('\n').split('\t')[:2]
        s.check(st in ('ready', 'inbox', 'cancelled', 'legacy'), f'{z}: статус {st!r}')
        plan.append((z, st))
    s.check(len({z for z, _ in plan}) == len(plan), 'задача дважды')
    itog = {}
    with s.tx(db) as c:
        for z, st in plan:
            r = c.execute('SELECT state,version FROM tasks WHERE id=?', (z,)).fetchone()
            s.check(r, f'{z}: нет в базе')
            if st == 'legacy' or r[0] == st:
                itog[z] = r[0]
                continue
            s.check(r[0] == 'legacy', f'{z}: уже {r[0]} — пересмотр только из legacy')
            s.move(c, z, r[1], st)
            itog[z] = st
    return itog


def tablica_md(rows):
    out = ['| Z | суть | % | кто (реестр) | предлагаю | почему |', '|---|---|---:|---|---|---|']
    for r in sorted(rows, key=lambda x: int(x['z'][1:])):
        sut = r['sut'].replace('|', '/').replace('🔥 ', '')[:70]
        out.append(f"| {r['z']} | {sut} | {r['pct']} | {r['kto'].replace('|', '/')[:50]} | **{r['status']}** | {r['pochemu'].replace('|', '/')} |")
    return '\n'.join(out)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('predlozhit'); p.add_argument('db'); p.add_argument('--md'); p.add_argument('--tsv')
    q = sub.add_parser('primenit'); q.add_argument('db'); q.add_argument('tablica')
    x = a.parse_args()
    if x.cmd == 'predlozhit':
        with s.tx(x.db, True) as c:
            rows = predlozhit(c)
        if x.md:
            open(x.md, 'w', encoding='utf-8').write(tablica_md(rows) + '\n')
        if x.tsv:
            open(x.tsv, 'w', encoding='utf-8').write('# Z<TAB>статус — правьте второй столбец; утверждает директор\n' +
                                                     ''.join(f"{r['z']}\t{r['status']}\n" for r in rows))
        from collections import Counter
        print(dict(Counter(r['status'] for r in rows)))
    else:
        print(primenit(x.db, x.tablica))
