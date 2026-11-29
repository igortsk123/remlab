"""Правка окон и дверей владельцем на пути Этажей (план try-skvoznoy-02, срез С4; T-try-S4; `TRIAL_READER=etazhi`).

Путь Этажей строит только стены (`conveyor.Conveyor.walls_only`: мебели и фото тура нет, слово владельца 4214), поэтому и пересборка правки —
ОДНА версия «стены и проёмы» без стадий мебели: правки ложатся на копию канона (`conveyor.Rebuild.overlay` → `opening_edits.apply`, как в туре),
сборщик собирает версию с ракурсами, она уходит на `…/rebuild/publish`. Агент Opus и платное не зовутся: лист заново не читается.
После публикации воркер переносит тот же итог проёмов на исходный план агента для 3D (`plan_edits.from_result`, `worker.send_edited_plan`).
Модуль отдельный (директор 29.11): `try_etazhi.py` и `conveyor.py` не меняются.
"""
from __future__ import annotations

import json
import time

import conveyor


class EtazhiEdit(conveyor.EditRebuild):
    """`kind: edit` на пути Этажей → 'published' | 'stale' | 'lost' | 'stop' | 'failed:<код>'."""

    def rebuild(self) -> str:
        t0 = time.time()
        if not self.dirty:
            self.log(f'правки не к чему приложить: проёмов {len(self.opening_edits)}, приложено {len(self.applied_ops)}, комнат {len(self.edits)}')
            return 'failed:no_match'
        self.log(f'etazhi: правка окон и дверей — задетые комнаты {sorted(self.dirty)}; одна версия «стены и проёмы», без мебели')
        self.step('v1-final', None, None, None)
        self.timings['rebuild_s'] = round(time.time() - t0, 1)
        if self.stopped:
            return self.stopped
        if self.cur is None:
            return 'failed:pipeline_error'
        self.log(f'правка окон и дверей: {self.outcome}, время {json.dumps(self.timings)}')
        if self.outcome in ('published', 'stale'):
            return self.outcome
        return 'failed:pipeline_error'
