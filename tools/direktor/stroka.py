#!/usr/bin/env python3
"""СТРОКА В ОКНО ДИРЕКТОРА для сторожей без своего кода отправки (T-20261217-ai-director-2 B п.7).

Адресат — только `kto.py` (строка «Директор:» плана), вставка — `puls.stroka_direktoru` (окно не найдено или открыт выбор →
не печатает, код 1 и причина). Повод: `limity-plan-chas` и `sbor-storozh` слали на router после переезда директора на algor.

    python3 tools/direktor/stroka.py [--shapka '[x] '] [--plan ФАЙЛ] [--proba] ТЕКСТ…     (нет ТЕКСТА — читает stdin)
--proba: только напечатать, куда ушло бы; ничего не слать. Код выхода: 0 — вставлено (или проба), 1 — нет.
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kto as KTO  # noqa: E402
import puls  # noqa: E402


def main(argv=None, run=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('tekst', nargs='*')
    ap.add_argument('--shapka', default='')
    ap.add_argument('--plan', default=os.environ.get('DIREKTOR_PLAN') or KTO.PLAN)
    ap.add_argument('--proba', action='store_true')
    a = ap.parse_args(argv)
    t = ' '.join(a.tekst) if a.tekst else sys.stdin.read()
    if not t.strip():
        print('❗ пустая строка — не шлю', file=sys.stderr)
        return 1
    try:
        mashina = KTO.iz_plana(a.plan)
    except KTO.NeOpredelen as e:
        print(f'❗ директор не определён: {e}', file=sys.stderr)
        return 1
    kuda = f'директор {mashina}, окно {KTO.MASHINY[mashina].okno}'
    if a.proba:
        print(f'ПРОБА: {kuda}')
        return 0
    prichina = puls.stroka_direktoru(t, a.plan, **({'run': run} if run else {}), shapka=a.shapka)
    if prichina:
        print(f'❗ не вставлено: {kuda} — {prichina}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
