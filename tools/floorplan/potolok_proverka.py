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
    """→ (код, строка). Остаток = потолок − занято − задания, что уже стоят в очереди сервера (воркер их ещё не взял, в «занято» их нет; Z75 ❓7).
    Хватает — код 0 и «потолок: осталось N из C, пачке нужно M — хватает»; нет — код 3 и «потолок: осталось N, пачке нужно M» (+ когда освободится).
    Очередь сервера воркер не отдал (старый воркер/сервер не отвечает) — остаток без неё, и строка так и говорит: «очередь сервера не учтена»."""
    now = time.time() if now is None else now
    st = try_etazhi.read_potolok(base, now)
    if st is None:
        return NE_ZNAYU, f'потолок: не знаю — воркер не пишет {try_etazhi.POTOLOK_FILE} (нет или старше 5 мин); пачке нужно {batch}'
    queued = st.get('queued')
    left = max(0, st['left'] - (queued or 0))
    note = 'очередь сервера не учтена — воркер её не отдал' if queued is None else f'в очереди сервера {queued}, уже вычтены'
    if left >= batch:
        return OK, f'потолок: осталось {left} из {st["cap"]}, пачке нужно {batch} — хватает ({note})'
    free = f'; ближайшее место освободится {st["free_at"]}' if st.get('free_at') else ''
    return NE_HVATAET, f'потолок: осталось {left}, пачке нужно {batch} ({note}){free}'


def vorota(batch: int, base=BASE_DEFAULT, bez_proverki: bool = False, hod=None, who: str = 'p1', out=print) -> int:
    """ОБЩИЙ вход подачи пачки (Z75, ❓7): печатает строку, при отказе дописывает «[ЧЧ:ММ London] who → директор: …» в `hod`. → код (0 — подавать можно; 3 не хватает; 4 статуса нет).
    `bez_proverki` — обход по слову директора: строка всё равно печатается, подача разрешена. Подключено: `tools/ops/trial_e2e.py` (--live), раннер сотни, CLI ниже."""
    code, line = proverit(base, batch)
    if bez_proverki:
        out(f'{line} — проверка обойдена (--bez-proverki)')
        return OK
    out(line)
    if code != OK and hod:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        t = datetime.now(ZoneInfo('Europe/London')).strftime('%H:%M')
        with open(hod, 'a', encoding='utf-8') as f:
            f.write(f'[{t} London] {who} → директор: {line}\n')
    return code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--batch', type=int, required=True, help='сколько новых прогонов агента нужно пачке')
    ap.add_argument('--base', type=Path, default=BASE_DEFAULT)
    ap.add_argument('--hod', type=Path, help='дописать строку «[ЧЧ:ММ] … → директор: …» в этот файл при отказе')
    ap.add_argument('--who', default='p1', help='подпись в строке директору')
    a = ap.parse_args(argv)
    return vorota(a.batch, a.base, hod=a.hod, who=a.who)


if __name__ == '__main__':
    sys.exit(main())
