#!/usr/bin/env python3
"""T-20261207-22: то же задание `try_etazhi.py job`, но полный путь после чтения НЕ считается — он идёт отдельной очередью пачкой на Salad (`progon_nabora.py`).
    python -u progon_tolko_chtenie.py <копия кода прогона> job <те же аргументы>
Код сайта не меняется: подменён только вызов `try_polnyj.step` (способ рабочего c1, T-20261207-08). Ответ агента готов → задание кончается кодом 3 с пометкой в error.json,
всё написанное остаётся на месте. Ответа нет — прежний шаг (он вернёт None, и `collect` назовёт настоящую причину)."""
import sys
from pathlib import Path

POMETKA = 'PROGON: только чтение — полный путь отдельной очередью'


def main(argv) -> int:
    fp = Path(argv[0]).resolve() / 'tools/floorplan'
    sys.path.insert(0, str(fp))
    import try_etazhi
    import try_polnyj
    prezhnij = try_polnyj.step
    try_polnyj.step = lambda ctx: POMETKA if try_etazhi.otvet_gotov(ctx.opus) else prezhnij(ctx)
    return try_etazhi.main(argv[1:])


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
