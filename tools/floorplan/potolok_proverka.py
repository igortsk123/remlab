#!/usr/bin/env python3
"""Проверка суточного потолка прогонов ДО подачи пачки (владелец TG 7431/7433, 17.12: сотня встала на потолке 200/200 молча).

Остаток потолка берётся из `<base>/etazhi-potolok.json` — его пишет воркер (`worker.potolok_tick`) с ДЕЙСТВУЮЩИМ потолком процесса. Файла нет или он старше 5 мин —
воркер потолок не показывает: пачку не подаём вслепую (строка «потолок: не знаю»), обойти — `--bez-proverki`.

Пример: `python3 tools/floorplan/potolok_proverka.py --batch 100 --hod <файл строк директору>` → код 0 — хватает; 3 — не хватает («потолок: осталось N, пачке нужно M»); 4 — статус не читается.
Из раннера: `from potolok_proverka import proverit`."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import try_etazhi  # noqa: E402

BASE_DEFAULT = Path.home() / 'remlab-logs' / 'trial'
OK, NE_HVATAET, NE_ZNAYU = 0, 3, 4


def proverit(base, batch: int, now: float | None = None) -> tuple[int, str]:
    """→ (код, строка). Хватает — код 0 и строка «потолок: осталось N из C, пачке нужно M — хватает»; нет — код 3 и «потолок: осталось N, пачке нужно M» (+ когда освободится)."""
    now = time.time() if now is None else now
    st = try_etazhi.read_potolok(base, now)
    if st is None:
        return NE_ZNAYU, f'потолок: не знаю — воркер не пишет {try_etazhi.POTOLOK_FILE} (нет или старше 5 мин); пачке нужно {batch}'
    left = max(0, st['left'])
    if left >= batch:
        return OK, f'потолок: осталось {left} из {st["cap"]}, пачке нужно {batch} — хватает'
    free = f'; ближайшее место освободится {st["free_at"]}' if st.get('free_at') else ''
    return NE_HVATAET, f'потолок: осталось {left}, пачке нужно {batch}{free}'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--batch', type=int, required=True, help='сколько новых прогонов агента нужно пачке')
    ap.add_argument('--base', type=Path, default=BASE_DEFAULT)
    ap.add_argument('--hod', type=Path, help='дописать строку «[ЧЧ:ММ] … → директор: …» в этот файл при отказе')
    ap.add_argument('--who', default='p1', help='подпись в строке директору')
    a = ap.parse_args(argv)
    code, line = proverit(a.base, a.batch)
    print(line)
    if code != OK and a.hod:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        t = datetime.now(ZoneInfo('Europe/London')).strftime('%H:%M')
        with open(a.hod, 'a', encoding='utf-8') as f:
            f.write(f'[{t} London] {a.who} → директор: {line}\n')
    return code


if __name__ == '__main__':
    sys.exit(main())
