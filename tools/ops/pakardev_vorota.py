#!/usr/bin/env python3
"""Z172-n15 · ворота тяжёлого на pakardev (владелец 28.12). Зовёт `heavy-slot.sh` до очереди:
    pakardev_vorota.py [--na-pakardev] -- <команда…>     rc 0 — можно; rc 126 — отказ (подсказка «запусти на cpu1» в stderr)
Отказ на pakardev (по имени машины) для: next start/dev (и pnpm dev), playwright / pnpm e2e, vitest / pnpm test, pytest -n, prepush_check.
`--na-pakardev` пускает ТОЛЬКО директора (REMLAB_ROLE=директор); у рабочих — отказ с тем же текстом. На других машинах (cpu1) ворота открыты.
Отказы — строкой в ~/remlab-logs/heavy-slot-otkazy.log. HEAVY_SLOT_VOROTA=0 — ворота выключены (самопроверки очереди); HEAVY_SLOT_HOST — имя машины в тестах."""
from __future__ import annotations

import os
import re
import socket
import sys
import time

MASHINA = 'pakardev'
ZAPRET = (
    ('next start/dev', r'\bnext\s+(start|dev)\b|\bpnpm\s+(run\s+)?dev\b|\bnext-server\b'),
    ('playwright', r'\bplaywright\b|\bpnpm\s+(run\s+)?e2e\b'),
    ('vitest', r'\bvitest\b|\bpnpm\s+(run\s+)?test\b'),
    ('pytest -n', r'\bpytest\b.*\s-n\s*(\d+|auto)\b|\bpytest\b.*\s-n(\d+|auto)\b'),
    ('prepush', r'\bprepush_check\b'),
)
CPU1 = "ssh -i ~/.ssh/remlab_azure remlab@51.12.86.134   (16 ядер, 62 ГБ; код — в /home/remlab/<своя папка>, свой git bundle; prepush — tools: ~/remlab-logs/push-na-cpu1.sh <копия> 1200 <лог>)"


def vid(cmd: str) -> str | None:
    for nazv, rx in ZAPRET:
        if re.search(rx, cmd):
            return nazv
    return None


def reshit(argv: list[str], host: str, role: str, env: dict | None = None) -> tuple[int, str]:
    env = os.environ if env is None else env
    if env.get('HEAVY_SLOT_VOROTA') == '0' or host != MASHINA:
        return 0, ''
    na = '--na-pakardev' in argv[:argv.index('--')] if '--' in argv else '--na-pakardev' in argv
    cmd = ' '.join(argv[argv.index('--') + 1:]) if '--' in argv else ''
    v = vid(cmd)
    if v is None:
        return 0, ''
    if na and role == 'директор':
        return 0, ''
    kak = 'флаг --na-pakardev — только для директора (REMLAB_ROLE=директор); у рабочих отказ' if na else 'Флаг --na-pakardev пускает только директора (REMLAB_ROLE=директор).'
    return 126, (f'heavy-slot: «{v}» на pakardev запрещено (владелец 28.12, Z172-n15): здесь нет памяти — подкачка 13 из 14 ГБ, нагрузка 79, обходы не успевают.\n'
                 f'Запусти на cpu1: {CPU1}\n{kak}.')


def main(argv: list[str]) -> int:
    host = os.environ.get('HEAVY_SLOT_HOST') or socket.gethostname()
    rc, msg = reshit(argv, host, os.environ.get('REMLAB_ROLE', ''))
    if rc:
        print(msg, file=sys.stderr)
        try:
            os.makedirs(os.path.expanduser('~/remlab-logs'), exist_ok=True)
            with open(os.path.expanduser('~/remlab-logs/heavy-slot-otkazy.log'), 'a', encoding='utf-8') as f:
                f.write(f'{time.strftime("%F %T")} отказ rc={rc}: {" ".join(argv)[:300]}\n')
        except OSError:
            pass
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
