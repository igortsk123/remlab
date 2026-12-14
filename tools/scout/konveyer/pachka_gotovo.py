"""Сколько товаров пачки 75 готовы — ОДИН источник для обхода директора (`obhod-shablon` и `obhod-problema`).

14.12: два обхода называли разное и неверное — «9 из 75» из файла от 11.12, «4 из 75» по статусу самого свежего паспорта (пробные прогоны затирали готовые).
Готов = у товара есть значок «ГОДЕН» (решение человека, P-064) хотя бы в одном конвейере — читается со страницы конвейеров, то есть ровно то, что видит владелец.

Запуск без установки проекта: `python3 tools/scout/konveyer/pachka_gotovo.py [страница]` — одна строка; rc=1, если посчитать не из чего. Ничего не пишет.
"""
from __future__ import annotations

import os
import re
import sys
import time

STRANICA = os.environ.get('SCHET_STRANICY') or '/mnt/hdd/remlab-logs/T-20261212-konvejery/stranica/index.html'
STARAYA_MIN = 180                                                                    # страницу пересобирают после каждого прогона и вердикта
SEKCIYA = re.compile(r'<section data-k="?([\w-]+)"?[^>]*>')
STROKA = re.compile(r'<div class=row data-n="([^"]+)" data-v="?(\w+)"?')


def poschitat(put: str = STRANICA) -> dict | None:
    """→ {'gotovo', 'vsego', 'po_konvejeram': {ключ: годен}, 'kogda'} или None: страницы нет или на ней нет ни одной строки товара."""
    try:
        with open(put, encoding='utf-8') as f:
            tekst = f.read()
        kogda = os.path.getmtime(put)
    except OSError:
        return None
    kuski = SEKCIYA.split(tekst)[1:]                                                 # [ключ, тело, ключ, тело …]
    vse, godnye, po = set(), set(), {}
    for klyuch, telo in zip(kuski[::2], kuski[1::2]):
        stroki = STROKA.findall(telo)
        if not stroki:
            continue
        ok = {nomer for nomer, v in stroki if v == 'ok'}
        vse |= {nomer for nomer, _ in stroki}
        godnye |= ok
        po[klyuch] = len(ok)
    if not vse:
        return None
    return {'gotovo': len(godnye), 'vsego': len(vse), 'po_konvejeram': po, 'kogda': kogda}


def stroka(r: dict, seychas: float | None = None) -> str:
    po = ' · '.join(f'к{k.lstrip("k")} {n}' for k, n in r['po_konvejeram'].items())
    staraya = (seychas or time.time()) - r['kogda'] > STARAYA_MIN * 60
    kogda = time.strftime('%d.%m %H:%M', time.localtime(r['kogda']))
    return (f'Пачка 75: годных товаров {r["gotovo"]} из {r["vsego"]} (глазом директора, хоть по одной дороге; {po}) · '
            f'{"❗ страница устарела, от" if staraya else "страница от"} {kogda}')


def main(argv=None) -> int:
    puti = sys.argv[1:] if argv is None else argv
    put = puti[0] if puti else STRANICA
    r = poschitat(put)
    if not r:
        print(f'Пачка 75: не посчитана — на странице конвейеров нет строк товаров ({put})')
        return 1
    print(stroka(r))
    return 0


if __name__ == '__main__':
    sys.exit(main())
