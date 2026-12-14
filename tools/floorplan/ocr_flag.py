#!/usr/bin/env python3
"""Флаг «имена словами на листе» с пределом потоков OCR — считается ДО прогонщика снимка (T-20261214-r3).

Прогонщик /try (`run_sb100.agent.py` снимка → `clean_all.words_from_sheet` → `words_on_sheet.flag_for`) при промахе кэша запускает `words_on_sheet.py`
подпроцессом без предела: onnxruntime берёт все ядра. Снимок и замороженный файл не правим: тот же флаг считаем заранее с пределом `ocr_potoki` и кладём
в тот же кэш `<прогон>/words_flags.json` — прогонщик находит готовую запись и OCR не запускает. Любой сбой — кэш не трогаем, прогонщик посчитает сам, как раньше.

Запуск обёртки (питон ocr-trial): `WORDS_FLAGS_CACHE=<кэш> python -I -B ocr_flag.py <папка words_on_sheet> <лист>`."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KESH = 'words_flags.json'


def zapolnit(vdir, run, sheet, py: str, timeout: float = 300.0) -> bool:
    """Положить флаг листа в `<run>/words_flags.json` (основа — прежний кэш прогона, нет его — кэш снимка `vdir`, как делает сам прогонщик). → получилось ли."""
    vdir, run = Path(vdir), Path(run)
    if not (vdir / 'words_on_sheet.py').is_file() or not os.path.exists(py):
        return False
    tmp = run / (KESH + '.zaranee')
    try:
        run.mkdir(parents=True, exist_ok=True)
        baza = run / KESH if (run / KESH).exists() else vdir / KESH
        if baza.exists():
            shutil.copyfile(baza, tmp)
        p = subprocess.run([py, '-I', '-B', str(HERE / 'ocr_flag.py'), str(vdir), str(sheet)], capture_output=True, timeout=timeout,
                           env={**os.environ, 'WORDS_FLAGS_CACHE': str(tmp), 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
        if p.returncode == 0 and tmp.exists():
            os.replace(tmp, run / KESH)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    tmp.unlink(missing_ok=True)
    return False


def main(argv: list) -> int:
    vdir, sheet = argv
    sys.path.append(str(HERE))
    import ocr_potoki
    ocr_potoki.ogranichit()                                     # ДО создания движка RapidOCR
    sys.path.insert(0, vdir)
    import words_on_sheet as WS
    print(json.dumps(WS.words_cached(sheet), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
