#!/usr/bin/env python3
"""AD2 · C: ТЕНЕВОЙ ОБХОД ИЗ БАЗЫ (T-20261217-ai-director-2 C; директор 17.12 22:06).

Только чтение теневой базы (store.tx read) → снимок этапа 4 (`director.Item`/`Snapshot`, сигналы по таблице 04-DIRECTOR-ALGORITHM §2)
→ `director.plan` (что сделал бы директор комплекта) → `bulletin.render` (сводка комплекта, профиль 13–14) → построчная сверка
с действующей сводкой директора (`svodka-obhoda.md`, она же /plan) и реестром (`zadachi.tsv`) — расхождения списком.
director.py, bulletin.py, profile.json — копии комплекта без изменений. Ничего не пишет в базу, не шлёт, не вызывает модель.

Сигналы из фактов базы (адаптер этапа 4; «всё хорошо» рабочего сам по себе не healthy):
  conflict — у задачи два разных % (реестр D03 и сводка D04);  missing — открытой задачи нет в опубликованной сводке
  (наблюдения D04 нет);  quiet — остальное. Состояние берётся из tasks (после импорта все legacy).

    python c_obhod.py БАЗА ПАПКА_ВХОДА [--vyhod ПАПКА]     → plan-iz-bazy.md, sverka.md, snimok.json
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import bulletin  # noqa: E402
import director as D  # noqa: E402
import store as s  # noqa: E402
from import_tekushchee import FAYLY  # noqa: E402
from nablyudeniya import pervyj_batch, posl_batch, svoj  # noqa: E402


def fakty(c):
    """Задачи из базы: D03-строка (раздел, кто, «где» — дословно из legacy), все % с источником, TG."""
    out = {}
    b3, b4, b0 = posl_batch(c, 'D03'), posl_batch(c, 'D04'), pervyj_batch(c)
    for tid, rev, ver, state, title in c.execute("SELECT id,rev,version,state,title FROM tasks ORDER BY id"):
        obs = c.execute("SELECT id,value,observed FROM observations WHERE task=? AND metric='progress_pct' ORDER BY id", (tid,)).fetchall()
        obs = [o for o in obs if svoj(o[0], b3 if o[0].startswith('D03/') else b4, b0)]
        raw = c.execute("SELECT raw FROM legacy WHERE source='D03' AND ref=? AND batch=?", (tid, b3)).fetchone()
        f = raw[0].split('\t') if raw else [''] * 7
        out[tid] = dict(rev=rev, version=ver, state=state, title=title, razdel=f[1], kto=f[4], gde=f[6],
                        d03=[int(v) for (i, v, _) in obs if i.startswith('D03/')], d04=[(i, int(v)) for (i, v, _) in obs if i.startswith('D04/')],
                        tg=sorted(int(v) for (v,) in c.execute("SELECT value FROM aliases WHERE task=? AND namespace='TG'", (tid,))))
    return out


def signal(t):
    pct = t['d03'][0] if t['d03'] else None
    if t['d04'] and any(p != pct for _, p in t['d04']):
        return 'conflict'
    if pct is not None and pct < 100 and not t['d04']:
        return 'missing'
    return 'quiet'


def snimok(c, now):
    zadachi = fakty(c)
    seq = c.execute('SELECT coalesce(max(seq),0) FROM history').fetchone()[0]
    order = tuple(r[0] for r in c.execute('SELECT task FROM priorities WHERE ordering=(SELECT max(ordering) FROM priorities) ORDER BY rank'))
    items = tuple(D.Item(k, t['rev'], t['version'], t['state'], signal(t), (), tuple(i for i, _ in t['d04']) + tuple(f'D03:{k}' for _ in t['d03'][:1]))
                  for k, t in sorted(zadachi.items()))
    snap = D.Snapshot(id=f'seq{seq}', authority=s.token(c), order=order, items=items, now=int(now.timestamp()),
                      mode=c.execute('SELECT mode FROM project').fetchone()[0])
    return zadachi, snap, seq


def vypusk(zadachi, snap, seq, srez):
    """Вход bulletin.render только из базы: главные — подтверждённые priorities (после импорта их нет: D02 — legacy)."""
    otkr = [t['d03'][0] for t in zadachi.values() if t['d03'] and t['d03'][0] < 100]
    konflikt = [k for k, t in zadachi.items() if signal(t) == 'conflict']
    return dict(seq=seq, version=1, priority=list(snap.order), plan=(round(sum(otkr) / len(otkr)), srez) if otkr else None,
                change=f'срез {srez[11:16]} UTC: задач {len(zadachi)}, открыто {len(otkr)}',
                tasks=[dict(id=k, rev=zadachi[k]['rev'], task_version=zadachi[k]['version'], goal=zadachi[k]['title'],
                            progress=None, state=zadachi[k]['state']) for k in snap.order],
                blocker=('расходятся % ' + ', '.join(konflikt)) if konflikt else 'задачи в legacy: нужен пересмотр директора',
                done='', completed=[], next='пересмотр legacy → ready/inbox по подтверждению директора', questions=[])


STROKA = re.compile(r'^(✅|⏳|🕓) (\d+[а-я]?)\. (.*) — (\d{1,3}) %(?: · ❗ стоит (\d+) ч)?$')


def sverka(zadachi, svodka_text, reestr_text, pokazano):
    """Построчно: каждая строка сводки ↔ задача базы и строка реестра; каждая строка реестра ↔ показана или скрыта по правилу."""
    bad, v_svodke, razdel = [], {}, None
    reestr = {}
    import reestr as rst
    for z, x in rst.zadachi(reestr_text).items():                     # ошибочные строки сюда не попадают (отмечены в базе, Z110 п. 3)
        reestr[z] = [z, x['razdel'], x['sut'], x['pct'], x['kto'], x['tg'], x['gde']] + ([x['dop']] if x['dop'] is not None else [])
    otkr = [t['d03'][0] for t in zadachi.values() if t['d03'] and t['d03'][0] < 100]
    for n, line in enumerate(svodka_text.splitlines(), 1):
        t = line.replace('\\', '')
        if n == 1:
            m = re.search(r'открыто задач (\d+), готовность (\d+) %', t)
            ozh = (len(otkr), round(sum(otkr) / len(otkr)) if otkr else 100)
            if not m and re.search(r'по плану дня|открытых задач не было', t):
                continue                                              # шапка с 20.12 (аудит 16 п. 7): «открыто N» — второй строкой, ниже
            if not m or (int(m[1]), int(m[2])) != ozh:
                bad.append(f'сводка 1: шапка «{t.strip("*")[:70]}», по базе открыто {ozh[0]}, готовность {ozh[1]} %')
            continue
        if t.startswith('📋'):
            m = re.search(r'открыто (\d+)', t)
            if not m or int(m[1]) != len(otkr):
                bad.append(f'сводка {n}: «{t[:40]}» — по базе открыто {len(otkr)}')
            continue
        if t.startswith('снимок '):
            continue
        if t.startswith(('🎨', '👷')):
            bad.append(f'сводка {n}: «{t[:40]}…» — источника (status.txt к5, окна tmux, Salad, Clore) в базе нет')
            continue
        if not t.strip():
            continue
        if t.startswith('*') and t.endswith('*'):
            razdel = t.strip('*')
            continue
        m = STROKA.match(t)
        if not m:
            bad.append(f'сводка {n}: строка не задачи и не раздела — «{t[:60]}»')
            continue
        znak, num, sut, pct, stoit = m.groups()
        z = 'Z' + num
        v_svodke[z] = n
        if z not in zadachi:
            bad.append(f'сводка {n}: {z} нет в базе')
            continue
        b = zadachi[z]
        if b['d03'] != [int(pct)]:
            bad.append(f'сводка {n}: {z} {pct} % ≠ база/реестр {b["d03"]}')
        if sut != b['title']:
            bad.append(f'сводка {n}: {z} суть расходится с базой')
        if razdel != b['razdel']:
            bad.append(f'сводка {n}: {z} в разделе «{razdel}», в реестре «{b["razdel"]}»')
        ozhid = '✅' if b['d03'] and b['d03'][0] >= 100 else ('🕓' if b['kto'].startswith('очередь') else '⏳')
        if znak != ozhid:
            bad.append(f'сводка {n}: {z} знак {znak}, по реестру {ozhid}')
        if znak == '🕓':
            bad.append(f'сводка {n}: {z} 🕓 «в очереди» — разбор комплекта (D04: только ⏳) это наблюдение не берёт')
        if stoit:
            bad.append(f'сводка {n}: {z} «стоит {stoit} ч» — источника (hod.txt) в базе нет')
    for z, f in sorted(reestr.items(), key=lambda x: int(x[0][1:])):
        if z in v_svodke:
            continue
        pct = int(f[3])
        if pct >= 100 and z in pokazano:
            continue                                                # ✅ показан раньше — скрыт по правилу сводки
        bad.append(f'реестр: {z} ({pct} %) нет в сводке' + (' — готова, но в «показанных» не отмечена' if pct >= 100 else ''))
    for z in sorted(set(zadachi) - set(reestr)):
        bad.append(f'база: {z} нет в реестре')
    return bad, v_svodke


def vidy(bad):
    """Расхождения сверки по видам (E04): у кого разный %, чьего ID нет в реестре, какая задача пропущена и сказано ли почему."""
    out = dict(protsenty={}, net_id=[], propushcheny=[])
    for b in bad:
        m = re.match(r'сводка \d+: (Z\S+) (\d+) % ≠ база/реестр \[(\d*)\]', b)
        if m:
            out['protsenty'][m[1]] = [int(m[3]) if m[3] else None, int(m[2])]      # [реестр, сводка]
        m = re.match(r'сводка \d+: (Z\S+) нет в базе', b)
        if m:
            out['net_id'].append(m[1])
        m = re.match(r'реестр: (Z\S+) \((\d+) %\) нет в сводке', b)
        if m and int(m[2]) < 100:
            out['propushcheny'].append(m[1])
    return out


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('vhod'); a.add_argument('--vyhod')
    x = a.parse_args(argv)
    vhod = Path(x.vhod)
    out = Path(x.vyhod or vhod.parent.parent)
    with s.tx(x.db, True) as c:
        srez_m = re.search(r'(\d{8}T\d{4}Z)', vhod.name)
        now = datetime.strptime(srez_m[1], '%Y%m%dT%H%MZ').replace(tzinfo=timezone.utc) if srez_m else datetime.now(timezone.utc)
        srez = now.isoformat()
        zadachi, snap, seq = snimok(c, now)
    plan = D.plan(snap)
    x_in = vypusk(zadachi, snap, seq, srez)
    tekst = bulletin.render(x_in, now)
    pok_path = vhod / 'zadachi-pokazano.txt'
    pokazano = set(pok_path.read_text(encoding='utf-8').split()) if pok_path.exists() else set()
    svodka = (vhod / FAYLY[4]).read_text(encoding='utf-8')
    bad, v_svodke = sverka(zadachi, svodka, (vhod / FAYLY[3]).read_text(encoding='utf-8'), pokazano)
    shagi = {}
    for task, step, actions in plan:
        shagi.setdefault(step, []).append(task)
    sig = {}
    for i in snap.items:
        sig.setdefault(i.signal, []).append(i.task)
    (out / 'plan-iz-bazy.md').write_text(tekst + '\n', encoding='utf-8')
    (out / 'snimok.json').write_text(json.dumps(dict(snapshot=snap.id, order=snap.order, mode=snap.mode, signals=sig, plan=shagi,
                                                     bulletin_input=x_in), ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    otchet = [f'# Сверка: сводка из базы ↔ svodka-obhoda.md ↔ zadachi.tsv · срез {srez}', '',
              f'Сводка комплекта (bulletin.render): {len(tekst.splitlines())} строк; действующая: {len(svodka.splitlines())} строк, '
              f'задач в ней {len(v_svodke)}.', f'Сигналы: ' + '; '.join(f'{k} {len(v)}' for k, v in sorted(sig.items())),
              f'director.plan: ' + '; '.join(f'{k} {len(v)}' for k, v in sorted(shagi.items())), '',
              f'## Расхождения ({len(bad)})', ''] + [f'- {b}' for b in bad]
    (out / 'sverka.md').write_text('\n'.join(otchet) + '\n', encoding='utf-8')
    print('\n'.join(otchet))
    print('\n--- plan-iz-bazy.md ---\n' + tekst)
    return 0


if __name__ == '__main__':
    sys.exit(main())
