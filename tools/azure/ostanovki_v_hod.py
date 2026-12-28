#!/usr/bin/env python3
"""Z182-n3: каждая НАСТОЯЩАЯ остановка сторожа расходов — строкой в ХОД директору (владелец/директор 28.12, ❓472).

Сторож пишет строку JSON в `/var/log/remlab-guard/ostanovki.log` (папка читается всеми) на каждую остановку выключенного сервиса или CPU-машины.
Эта служба pakar раз в минуту переносит НОВЫЕ строки в ХОД: «[ЧЧ:ММ] сторож-расходов ⛔ ОСТАНОВКА: сервис, ресурс — что сделано; причина». Только чтение журнала и дописывание строки в ХОД.
Позиция в журнале — в файле состояния (байты); журнал стал короче (ротация) — читаем с начала. Недописанная последняя строка ждёт следующего прохода. Ключей и токенов не знает и не печатает.
"""
import json
import os
import sys
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
    LONDON = ZoneInfo('Europe/London')
except Exception:  # noqa: BLE001 — нет базы часовых поясов: UTC (зимой совпадает с Лондоном)
    LONDON = timezone.utc

LOG = os.environ.get('OSTANOVKI_LOG') or '/var/log/remlab-guard/ostanovki.log'
HOD = os.environ.get('OSTANOVKI_HOD') or os.path.expanduser('~/remlab-logs/T-20261225-proverka/hod.txt')
STATE = os.environ.get('OSTANOVKI_STATE') or os.path.expanduser('~/.local/state/remlab-ostanovki/pozitsiya')
MAKS_STROKA = 400


def stroka_hoda(zapis):
    """Одна запись журнала остановок → строка ХОД (без переводов строки, обрезана). Нечитаемое — None."""
    if not isinstance(zapis, dict):
        return None
    try:
        t = datetime.fromisoformat(str(zapis['ts'])).astimezone(LONDON).strftime('%H:%M')
    except (KeyError, ValueError):
        t = datetime.now(LONDON).strftime('%H:%M')
    chasti = [str(zapis.get(k, '')).replace('\n', ' ').replace('\r', ' ').strip() for k in ('servis', 'resurs', 'chto', 'prichina')]
    s = f'[{t}] сторож-расходов ⛔ ОСТАНОВКА: {chasti[0]}, {chasti[1]} — {chasti[2]}; причина: {chasti[3]}. Откат: флаг boevoj_ostanovka=false (бот, «⛔ Остановить сервис»).'
    return s[:MAKS_STROKA] + '\n'


def pozitsiya():
    try:
        with open(STATE, encoding='utf-8') as f:
            return max(0, int(f.read().strip()))
    except (OSError, ValueError):
        return 0


def zapomnit(n):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + '.tmp', 'w', encoding='utf-8') as f:
        f.write(str(n))
    os.replace(STATE + '.tmp', STATE)


def main():
    try:
        razmer = os.path.getsize(LOG)
    except OSError:
        return 0                                     # журнала ещё нет — остановок не было
    p = pozitsiya()
    if p > razmer:
        p = 0
    with open(LOG, 'rb') as f:
        f.seek(p)
        dannye = f.read()
    konec = dannye.rfind(b'\n') + 1                   # только целые строки
    novye = []
    for syroe in dannye[:konec].decode('utf-8', 'replace').splitlines():
        try:
            s = stroka_hoda(json.loads(syroe))
        except ValueError:
            s = None
        if s:
            novye.append(s)
    if novye:
        fd = os.open(HOD, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        with os.fdopen(fd, 'a', encoding='utf-8') as f:
            f.write(''.join(novye))
    zapomnit(p + konec)                              # позиция — только после записи в ХОД: сбой записи не теряет остановку
    return 0


if __name__ == '__main__':
    sys.exit(main())
