"""Z183-zamer2: обёртка очереди тяжёлых для процессов `tools/scout` (trial_demo, trial_bundle) — запись ожидания в замер задания (`tools/floorplan/zamer_stadij.py`).

`obertka(chto, cm)`: есть `ZAMER_DIR` (его ставит `conveyor._stage` дочернему процессу) — `cm` обёрнут в `zamer_stadij.ozhidanie_slota` (строка `ozhidanie:<chto>` при получении слота,
при отказе очереди — с причиной); нет `ZAMER_DIR` или любая ошибка — возвращается тот же `cm`, поведение процесса не меняется. `zamer_stadij` грузится ПО ПУТИ файла (importlib), а не добавлением
`tools/floorplan` в `sys.path`: имена модулей того каталога (`pipeline`, `worker`, `conveyor`…) в процессе не появляются."""
from __future__ import annotations

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def obertka(chto: str, cm):
    try:
        if not os.environ.get('ZAMER_DIR'):
            return cm
        mod = sys.modules.get('zamer_stadij')
        if mod is None or not hasattr(mod, 'ozhidanie_slota'):
            spec = importlib.util.spec_from_file_location('_zamer_stadij_slot', os.path.join(HERE, '..', 'floorplan', 'zamer_stadij.py'))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod.ozhidanie_slota(None, chto, cm)
    except Exception:  # noqa: BLE001
        return cm
