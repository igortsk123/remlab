#!/usr/bin/env python3
"""AD2 · ПРОВЕРКА ИМПОРТА ТЕКУЩЕГО СРЕЗА (перенос `kit/stage03/db/verify_import.py`; T-20261217-ai-director-2 B).

Как в комплекте, во временных базах: импорт → целостность → повтор того же входа даёт already_imported и тот же дамп →
битая строка реестра откатывает всё → другой срез в ту же базу отвергнут. Вместо зашитых чисел среза 17.12 утра (47, 163, 97, 218) —
сверка с исходниками построчно (директор 17.12 21:46: «строк в реестре = задач в базе, каждый % и TG»): каждая строка реестра —
задача с той же сутью, тем же % и тем же набором TG; каждое сообщение журнала — в inbox; каждая строка всех файлов — в legacy.

    python verify_tekushchee.py ПАПКА_ВХОДА [--baza ПУТЬ]      --baza: дополнительно сверить постоянную теневую базу
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'db'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sqlite_vybor  # noqa: E402,F401  — до store
from store import Conflict, check, sha, tx  # noqa: E402
from import_tekushchee import BLOKNOT, FAYLY, ZHURNALY, bot_zhurnala, expand, import_folder, otpechatok  # noqa: E402


def iskhodnik(vhod):
    """Независимый от импортёра разбор: что должно оказаться в базе."""
    vhod = Path(vhod)
    reestr = {}
    import reestr as rst
    for z, x in rst.zadachi((vhod / FAYLY[3]).read_text(encoding='utf-8')).items():
        reestr[z] = (x['sut'], x['pct'], x['tg_nomera'])
    msg = {}                                                         # (бот, ЧАТ, номер) → число разных редакций (отпечатков) в журнале: ВСЕ принимающие журналы среза (Astra В4)
    for zs, (imya, _) in ZHURNALY.items():
        if not (vhod / imya).exists() or (vhod / (imya + '.nedostupen')).exists():
            continue
        zh = (vhod / imya).read_text(encoding='utf-8')
        for line in (zh.splitlines() if zh.endswith('\n') or not zh else zh.splitlines()[:-1]):
            ev = json.loads(line)
            if ev['t'] == 'msg':
                msg.setdefault((bot_zhurnala(zs, ev['bot']), str(ev['chat']), str(ev['id'])), set()).add(otpechatok(ev))
    strok = {('D%02d' % n): len((vhod / FAYLY[n]).read_text(encoding='utf-8').splitlines()) for n in FAYLY}
    return reestr, {k: len(v) for k, v in msg.items()}, strok


def sverka(p, vhod):
    """→ расхождения базы с исходниками (пусто — без потерь)."""
    reestr, msg, strok = iskhodnik(vhod)
    bad = []
    with tx(p, True) as c:
        z = {r[0] for r in c.execute("SELECT id FROM tasks WHERE id GLOB 'Z[0-9]*'")}
        if len(z) != len(reestr) or z != set(reestr):
            bad.append(f'строк в реестре {len(reestr)} ≠ задач в базе {len(z)}: {sorted(z ^ set(reestr))[:10]}')
        for k, (title, pct, tg) in sorted(reestr.items()):
            t = c.execute('SELECT title,state FROM tasks WHERE id=?', (k,)).fetchone()
            if t != (title, 'legacy'):
                bad.append(f'{k}: суть/состояние {t}')
            v = [r[0] for r in c.execute("SELECT value FROM observations WHERE task=? AND metric='progress_pct' AND id LIKE 'D03/%'", (k,))]
            if v != [pct]:
                bad.append(f'{k}: % в базе {v}, в реестре {pct}')
            a = {int(r[0]) for r in c.execute("SELECT value FROM aliases WHERE task=? AND namespace='TG'", (k,))}
            if a != tg:
                bad.append(f'{k}: TG расходятся {sorted(a ^ tg)[:5]}')
        inbox = {}                                                   # чат и редакции не теряются: (бот, чат, номер) и число редакций у каждого
        for b, ch, m in c.execute('SELECT bot,chat,mid FROM inbox'):
            inbox[(b, ch, m)] = inbox.get((b, ch, m), 0) + 1
        if inbox != msg:
            bad.append(f'сообщений журнала {len(msg)} ≠ в базе {len(inbox)}; расходятся: {sorted(set(inbox.items()) ^ set(msg.items()))[:5]}')
        for src, n in strok.items():
            m = c.execute("SELECT count(*) FROM legacy WHERE source=?", (src,)).fetchone()[0]
            if m != n:
                bad.append(f'{src}: строк в файле {n}, в legacy {m}')
    return bad


def snapshot(p):
    with tx(p, True) as c:
        check(c.execute('PRAGMA integrity_check').fetchall() == [('ok',)])
        check(not c.execute('PRAGMA foreign_key_check').fetchall())
        n = c.execute("SELECT count(*) FROM tasks WHERE state='legacy'").fetchone()[0]
        check(n == c.execute("SELECT count(*) FROM legacy WHERE source='D03' AND ref<>'comment'").fetchone()[0])
        for name in ('verdicts', 'operations', 'deliveries', 'routing', 'grants'):
            check(c.execute('SELECT count(*) FROM ' + name).fetchone() == (0,))
        return sqlite_vybor.dump_sha(c)


def verify(vhod):
    with tempfile.TemporaryDirectory() as root:
        p = Path(root) / 'shadow.db'
        stats, status = import_folder(p, vhod)
        check(status == 'imported')
        bad = sverka(p, vhod)
        check(not bad, 'сверка: ' + '; '.join(bad[:5]))
        old = snapshot(p)
        again, result = import_folder(p, vhod)
        check(again == stats and result == 'already_imported' and old == snapshot(p))
        broken = Path(root) / 'broken'
        shutil.copytree(vhod, broken)
        (broken / FAYLY[3]).write_bytes(b'Z100\tabort\n')          # Z110 п. 3: одна ошибочная строка среди исправных — отмечается; реестр БЕЗ исправных строк — отказ
        q = Path(root) / 'negative.db'
        try: import_folder(q, broken)
        except (ValueError, Conflict) as err: check('исправной' in str(err) or 'unpack' in str(err))
        else: raise AssertionError('broken TSV passed')
        with tx(q, True) as c:
            for tab in ('tasks', 'revisions', 'inbox', 'legacy', 'history', 'imports', 'aliases'):
                check(c.execute('SELECT count(*) FROM ' + tab).fetchone() == (0,))
        try: import_folder(p, broken)
        except Conflict: pass
        else: raise AssertionError('mixed snapshots')
        check(old == snapshot(p))
        return dict(counts=stats, replay=result, identical_dump=True, broken_input_rollback=True, lossless=True,
                    mixed_snapshot_rejected=True, zero_external_commands=True, foreign_keys='ok', integrity='ok')


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('vhod'); a.add_argument('--baza')
    x = a.parse_args()
    out = verify(x.vhod)
    if x.baza:
        out['baza'] = sverka(x.baza, x.vhod) or 'без потерь'
    print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
