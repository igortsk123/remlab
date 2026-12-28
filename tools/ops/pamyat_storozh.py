#!/usr/bin/env python3
"""Z172-n15 · сторож памяти pakardev (владелец 28.12: «загрузил нашу машину, хотя Azure простаивает»).
Раз в 5 минут (пользовательский systemd-таймер, без sudo): подкачка занята > 6 ГБ ИЛИ доступно < 2 ГБ →
строка директору в ХОД: «окно → ГБ» (ОЗУ + подкачка процессов по рабочей папке `~/remlab-wt/<окно>`), что держит больше всего; повтор не чаще 15 мин;
когда память вернулась в норму — одна строка «в норме». Ничего не гасит и не трогает (kill нельзя) — только читает /proc и пишет строку.
    pamyat_storozh.py            — один проход (его зовёт таймер)
    pamyat_storozh.py --proba    — ничего не пишет: показывает решение и строку, которая ушла бы
Пороги: --podkachka-gb 6 --dostupno-gb 2 --povtor-min 15; файл для строк — PAMYAT_HOD (по умолчанию ХОД директора); состояние — PAMYAT_STATE."""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

HOD = '~/remlab-logs/T-20261225-proverka/hod.txt'
STATE = '~/.local/state/remlab/pamyat-storozh.json'
KIB = 1024.0
GIB = 2.0 ** 30


def meminfo(text: str | None = None) -> dict:
    t = text if text is not None else open('/proc/meminfo', encoding='utf-8').read()
    d = {}
    for ln in t.splitlines():
        m = re.match(r'(\w+):\s+(\d+)', ln)
        if m:
            d[m.group(1)] = int(m.group(2)) * KIB
    return d


def reshenie(mi: dict, podkachka_gb: float = 6.0, dostupno_gb: float = 2.0) -> tuple[bool, float, float, float, list[str]]:
    """→ (тревога, подкачка занята ГБ, подкачка всего ГБ, доступно ГБ, причины)."""
    sw_vsego = mi.get('SwapTotal', 0.0) / GIB
    sw_zanyato = (mi.get('SwapTotal', 0.0) - mi.get('SwapFree', 0.0)) / GIB
    dost = mi.get('MemAvailable', 0.0) / GIB
    pr = []
    if sw_zanyato > podkachka_gb:
        pr.append(f'подкачка {sw_zanyato:.1f} из {sw_vsego:.1f} ГБ (порог {podkachka_gb:g})'.replace('.', ','))
    if dost < dostupno_gb:
        pr.append(f'доступно {dost:.1f} ГБ (порог {dostupno_gb:g})'.replace('.', ','))
    return bool(pr), sw_zanyato, sw_vsego, dost, pr


def okno(cwd: str, cmd: str) -> str:
    m = re.search(r'remlab-wt/([^/ ]+)', cwd) or re.search(r'remlab-wt/([^/ ]+)', cmd)
    if m:
        return m.group(1)
    if cwd.startswith('/home/pakar/igor/remlab'):
        return 'осн.копия'
    m = re.search(r'remlab-scratch/([^/ ]+)', cmd + cwd)
    if m:
        return 'scratch:' + m.group(1)[:20]
    return 'прочее'


VIDY = (('next-server', r'next-server|next dev|next start'), ('playwright', r'playwright|headless_shell|chrome'), ('vitest', r'vitest'),
        ('tsc', r'\btsc\b'), ('codex', r'codex'), ('prepush', r'prepush_check'), ('pytest/конвейер', r'scout/bin/python|ci-ops/bin/python|pytest'),
        ('postgres', r'postgres|psql'), ('stt', r'stt_local'), ('node', r'\bnode\b'))


def vid(cmd: str) -> str:
    for k, pat in VIDY:
        if re.search(pat, cmd):
            return k
    return 'прочее'


def snimok(proc: str = '/proc') -> list[tuple[str, str, float]]:
    """[(окно, вид, байт ОЗУ+подкачка)] по процессам; нечитаемые пропускаются."""
    out = []
    for p in os.listdir(proc):
        if not p.isdigit():
            continue
        try:
            st = open(f'{proc}/{p}/status', encoding='utf-8', errors='replace').read()
            rss = re.search(r'VmRSS:\s+(\d+) kB', st)
            sw = re.search(r'VmSwap:\s+(\d+) kB', st)
            b = ((int(rss.group(1)) if rss else 0) + (int(sw.group(1)) if sw else 0)) * KIB
            if b <= 0:
                continue
            cmd = open(f'{proc}/{p}/cmdline', 'rb').read().replace(b'\0', b' ').decode('utf-8', 'replace').strip()
            try:
                cwd = os.readlink(f'{proc}/{p}/cwd')
            except OSError:
                cwd = ''
            out.append((okno(cwd, cmd), vid(cmd), b))
        except OSError:
            continue
    return out


def tablica(sn: list[tuple[str, str, float]], top: int = 6) -> list[tuple[str, float, int, str]]:
    """[(окно, ГБ, процессов, главный вид)] по убыванию памяти."""
    g = collections.defaultdict(lambda: [0.0, 0, collections.Counter()])
    for o, v, b in sn:
        g[o][0] += b
        g[o][1] += 1
        g[o][2][v] += b
    res = [(o, x[0] / GIB, x[1], x[2].most_common(1)[0][0]) for o, x in g.items()]
    return sorted(res, key=lambda r: -r[1])[:top]


def stroka(pr: list[str], tab, kogda: datetime) -> str:
    okna = ' · '.join(f'{o} ' + f'{gb:.1f}'.replace('.', ',') + f' ГБ ({n} процессов, больше всего «{v}»)' for o, gb, n, v in tab)
    return (f'[{kogda:%H:%M}] сторож-памяти ❗ pakardev: ' + '; '.join(pr) + '. Окно → ГБ (ОЗУ+подкачка процессов): ' + okna +
            '. Тяжёлое (next start/dev, playwright, vitest, pytest -n, prepush) — только на cpu1 (heavy-slot.sh на pakardev откажет); '
            'не гасим сами — кто в списке, освободите.')


def prochest(put: str) -> dict:
    try:
        d = json.load(open(os.path.expanduser(put), encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def zapisat(put: str, d: dict) -> None:
    p = os.path.expanduser(put)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)


def prohod(mi: dict, sn, now: float, sost: dict, podkachka_gb=6.0, dostupno_gb=2.0, povtor_min=15.0, london=None) -> tuple[str | None, dict]:
    """→ (строка для ХОД или None, новое состояние). Тревога повторяется не чаще povtor_min; выход из тревоги — одна строка «в норме»."""
    tr, sw, sw_vsego, dost, pr = reshenie(mi, podkachka_gb, dostupno_gb)
    kogda = datetime.fromtimestamp(now, ZoneInfo('Europe/London')) if london is None else london
    if tr:
        if now - float(sost.get('posl_ts', 0)) < povtor_min * 60:
            return None, dict(sost, alarm=True)
        return stroka(pr, tablica(sn), kogda), {'alarm': True, 'posl_ts': now}
    if sost.get('alarm'):
        return (f'[{kogda:%H:%M}] сторож-памяти ✅ pakardev: память в норме — подкачка {sw:.1f} из {sw_vsego:.1f} ГБ, доступно {dost:.1f} ГБ.'.replace('.', ','),
                {'alarm': False, 'posl_ts': 0})
    return None, sost


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--podkachka-gb', type=float, default=6.0)
    ap.add_argument('--dostupno-gb', type=float, default=2.0)
    ap.add_argument('--povtor-min', type=float, default=15.0)
    a = ap.parse_args(argv)
    mi, sn, now = meminfo(), snimok(), time.time()
    sost = prochest(os.environ.get('PAMYAT_STATE', STATE))
    line, nov = prohod(mi, sn, now, sost, a.podkachka_gb, a.dostupno_gb, a.povtor_min)
    tr, sw, sw_vsego, dost, pr = reshenie(mi, a.podkachka_gb, a.dostupno_gb)
    print(f'подкачка {sw:.1f} из {sw_vsego:.1f} ГБ, доступно {dost:.1f} ГБ → ' + ('ТРЕВОГА: ' + '; '.join(pr) if tr else 'норма'))
    if a.proba:
        print('строка ушла бы:' if line else 'строки нет (норма или повтор раньше 15 мин)')
        if line:
            print(line)
        return 0
    if line:
        with open(os.path.expanduser(os.environ.get('PAMYAT_HOD', HOD)), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    zapisat(os.environ.get('PAMYAT_STATE', STATE), nov)
    return 0


if __name__ == '__main__':
    sys.exit(main())
