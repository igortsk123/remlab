"""Строка директору в его окно (`tools/direktor/stroka.py`) — отдельный малый модуль без зависимостей от пути Этажей.

Жила в `try_etazhi.py`, но суточная строка `svodka_try.py --direktoru` (Z120) брала её оттуда, а `try_etazhi` тянет `tools/scout/pipeline.py`: цепочка
`pipeline → vlm → llm_gateway → podpiska_chat → opus_agent → uchetki → api_opus → tg_money → svodka_try → try_etazhi` втащила конвейер мебели в отпечаток кода разбора листа
(CI: `test_regress_cache.test_real_code_fingerprint_covers_loaded_modules`). Здесь только стандартная библиотека. `try_etazhi.trevoga_direktoru` — этот же объект (имя оттуда
не ушло: тесты и `etazhi_edit.py` берут её там; `tests/floorplan/conftest.py` подменяет её `__defaults__`)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def trevoga_direktoru(line: str, env=os.environ, run=subprocess.run, *, shapka: str = '[потолок /try] ') -> str:
    """Строка тревоги — в окно директора (`tools/direktor/stroka.py`: адресат по строке «Директор:» плана, как у сторожей `limity-plan-chas` и `sbor-storozh`):
    журнал `trevoga_file` никто не читает, а тревога нужна до упора. → '' — вставлена, иначе причина (окно занято/не найдено, `TRIAL_TREVOGA_OKNO=0` — выключено)."""
    if env.get('TRIAL_TREVOGA_OKNO') == '0':
        return 'выключено (TRIAL_TREVOGA_OKNO=0)'
    stroka = Path(__file__).resolve().parents[1] / 'direktor' / 'stroka.py'
    try:
        r = run([sys.executable, str(stroka), '--shapka', shapka, line], capture_output=True, encoding='utf-8', errors='replace', timeout=150)
    except (OSError, subprocess.SubprocessError) as e:
        return f'{type(e).__name__}: {e}'[:200]
    return '' if r.returncode == 0 else ((r.stderr or '').strip()[-200:] or f'код {r.returncode}')
