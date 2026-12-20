#!/usr/bin/env python3
"""КТО ДИРЕКТОР remlab — одна истина: строка «Директор: <машина> …» в .memory_bank/plan-zadach.md (T-20261213-pravila/1).

Все, кому нужна машина директора (сторож CI, пульс обхода, `peredacha.py`), берут её здесь — вместе с адресом ssh и окном tmux.
Строк не одна или машина незнакома → `NeOpredelen`: молча выбирать первую нельзя (13.12 тревоги уходили прежнему директору).
`~/.local/state/limity/roli.tsv` (счёт лимитов) из той же строки собирает `peredacha.py`.

    python3 tools/direktor/kto.py              машина директора (common)
    python3 tools/direktor/kto.py --okno       окно tmux ведущего remlab на ней (common:tg-remlab)
    python3 tools/direktor/kto.py --ssh        адрес ssh с pakardev (пусто — сама pakardev)
    python3 tools/direktor/kto.py --ssh-mashiny algor   адрес ssh названной машины (план не читается)
    --plan ФАЙЛ                                другой файл плана (проверки)
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import NamedTuple

KOREN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
PLAN = os.path.join(KOREN, '.memory_bank', 'plan-zadach.md')
METKA = 'Директор:'


class Mashina(NamedTuple):
    ssh: str | None     # как достучаться с pakardev; None — это и есть pakardev
    ip: str
    okno: str           # окно tmux ведущего remlab


MASHINY = {
    'pakardev': Mashina(None, '192.168.0.44', 'pakardev:tg-remlab'),
    'common': Mashina('common@192.168.0.45', '192.168.0.45', 'common:tg-remlab'),
    'algor': Mashina('algor@192.168.0.33', '192.168.0.33', 'tg-remlab:claude'),
    'router': Mashina('common@192.168.0.195', '192.168.0.195', 'common:tg-remlab'),
}


class NeOpredelen(ValueError):
    """Директор по плану не определён — причина в тексте."""


def stroki(text: str) -> list[str]:
    return [s for s in (text or '').split('\n') if s.startswith(METKA)]


def kto(text: str) -> str:
    """Машина директора из текста плана."""
    s = stroki(text)
    if len(s) != 1:
        raise NeOpredelen(f'строк «{METKA}» в плане {len(s)}, нужна ровно одна')
    slova = s[0][len(METKA):].split()
    imya = slova[0].rstrip(',;.').lower() if slova else ''
    if imya not in MASHINY:
        raise NeOpredelen(f'незнакомая машина «{imya}» в строке «{METKA}»; известны: {", ".join(MASHINY)}')
    return imya


def iz_plana(path: str = PLAN) -> str:
    try:
        with open(path, encoding='utf-8') as f:
            return kto(f.read())
    except OSError as e:
        raise NeOpredelen(f'план не прочитан: {e}') from e


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--okno', action='store_true')
    g.add_argument('--ssh', action='store_true')
    g.add_argument('--ssh-mashiny', choices=sorted(MASHINY), help='адрес ssh названной машины (не директора), пусто — pakardev')
    ap.add_argument('--plan', default=PLAN)
    a = ap.parse_args(argv)
    if a.ssh_mashiny:                                   # srez.sh AD2: журнал бота algor — с algor, где бы ни был директор (20.12)
        print(MASHINY[a.ssh_mashiny].ssh or '')
        return 0
    try:
        imya = iz_plana(a.plan)
    except NeOpredelen as e:
        print(f'❗ {e}', file=sys.stderr)
        return 1
    print(MASHINY[imya].okno if a.okno else (MASHINY[imya].ssh or '') if a.ssh else imya)
    return 0


if __name__ == '__main__':
    sys.exit(main())
