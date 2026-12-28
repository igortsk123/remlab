#!/usr/bin/env python3
"""Z172-n16 (д): тревога диска сайта 85 / 90 / 95 %. Работает на pakardev (таймер раз в час), на прод ходит по ssh ТОЛЬКО читать df
и (при тревоге) отправить одно сообщение тем же ботом, что и disk-watchdog прода (токен остаётся на проде, сюда не приходит).
Дополняет, а не заменяет `infra/server/disk-watchdog.sh` (тот на 80 % запускает очистку и пишет раз в сутки).
  85 — жёлтая (раз в 24 ч), 90 — оранжевая (раз в 12 ч), 95 — красная (раз в 6 ч); новый, более высокий уровень шлётся сразу;
  при снижении ниже 85 — одна строка «в норме». Всегда — строка в ХОД директору.
  --proba — только показать, что было бы (ничего не шлёт и не пишет)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

PROD = os.environ.get('PROD_SSH', 'root@89.167.127.0')
STATE = os.environ.get('PROD_DISK_STATE', os.path.expanduser('~/.local/state/remlab/prod-disk-storozh.json'))
HOD = os.environ.get('PROD_DISK_HOD', os.path.expanduser('~/remlab-logs/T-20261225-proverka/hod.txt'))
UROVNI = [(95, 'красный', 6 * 3600), (90, 'оранжевый', 12 * 3600), (85, 'жёлтый', 24 * 3600)]
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', PROD]
TG_SKRIPT = ('. /opt/remlab/catalog-watchdog/.env 2>/dev/null; [ -n "${TG_BOT_TOKEN:-}" ] && [ -n "${TG_CHAT_ID:-}" ] && '
             'curl -sf --max-time 20 "https://api.telegram.org/bot${TG_BOT_TOKEN}/sendMessage" -d chat_id="${TG_CHAT_ID}" '
             '--data-urlencode text@- >/dev/null && echo SENT || echo NOT_SENT')


def izmerit() -> tuple[int, int]:
    """(процент, свободно МБ) корня прода."""
    r = subprocess.run(SSH + ["df -m --output=pcent,avail / | tail -1"], capture_output=True, text=True, timeout=60)
    p = r.stdout.split()
    return int(p[0].strip('%')), int(p[1])


def uroven(pct: int) -> tuple[int, str, int]:
    for porog, imya, gap in UROVNI:
        if pct >= porog:
            return porog, imya, gap
    return 0, 'норма', 0


def reshenie(pct: int, state: dict, now: float) -> tuple[str, int]:
    """('molchat'|'tревога'|'norma', уровень)."""
    por, _, gap = uroven(pct)
    prev = int(state.get('uroven', 0))
    if por == 0:
        return ('norma' if prev else 'molchat'), 0
    if por > prev or now - float(state.get('kogda', 0)) >= gap:
        return 'trevoga', por
    return 'molchat', por


def tekst(pct: int, svobodno_mb: int, por: int, imya: str) -> str:
    return (f'Диск сервера сайта занят на {pct} % ({imya} уровень {por} %), свободно {svobodno_mb / 1024:.1f} ГБ. '
            'Когда дойдёт до 100 %, сайт и демо встанут. Что делаем: папки старых показов уходят в архив в Azure и снимаются с сервера '
            '(по списку, с проверкой), логи сжаты. Если это сообщение повторится — нужно ваше решение, что убрать ещё.')


def otpravit_tg(msg: str) -> bool:
    r = subprocess.run(SSH + [TG_SKRIPT], input=msg, capture_output=True, text=True, timeout=60)
    return 'SENT' in r.stdout and 'NOT_SENT' not in r.stdout


def v_hod(line: str) -> None:
    t = time.strftime('%H:%M', time.gmtime())  # Лондон зимой = UTC
    with open(HOD, 'a', encoding='utf-8') as f:
        f.write(f'[{t}] сторож-диска-прода {line}\n')


def main(argv: list[str]) -> int:
    proba = '--proba' in argv
    pct, free = izmerit()
    try:
        state = json.load(open(STATE))
    except (OSError, ValueError):
        state = {}
    now = time.time()
    act, por = reshenie(pct, state, now)
    _, imya, _ = uroven(pct)
    if proba:
        print(f'прод диск {pct} %, свободно {free} МБ → {act} (уровень {por})')
        if act == 'trevoga':
            print(tekst(pct, free, por, imya))
        return 0
    if act == 'trevoga':
        msg = tekst(pct, free, por, imya)
        sent = otpravit_tg(msg)
        v_hod(f'❗ прод {pct} % ({imya}, порог {por}), свободно {free / 1024:.1f} ГБ; владельцу в Telegram: {"отправлено" if sent else "НЕ отправлено (токена нет/сбой)"}')
        state = {'uroven': por, 'kogda': now}
    elif act == 'norma':
        v_hod(f'✅ прод {pct} % — ниже 85 %, свободно {free / 1024:.1f} ГБ')
        state = {'uroven': 0, 'kogda': now}
    else:
        state = dict(state, uroven=por if por else state.get('uroven', 0))
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(state, open(STATE, 'w'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
