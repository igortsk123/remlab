"""Пересборки `edit` на пути Этажей (`TRIAL_READER=etazhi`): правка окон и дверей владельцем (план try-skvoznoy-02, срез С4; T-try-S4) и
«Подтвердить планировку» → мебель (T-try-mebel-etazhi; владелец TG 2362, совет 101).

Первый проход пути Этажей строит только стены (`conveyor.Conveyor.walls_only`: мебели до подтверждения нет — TG 2362, «4214»).
* Правка окон, дверей и проёмов (владелец — С4; агент своим ключом — S1 плана try-redaktor-plana-01) и комнат агента (имя, вид, Ш × Д —
  площадь Ш × Д до сотых, S3) без подтверждения — ОДНА версия «стены и проёмы» без стадий мебели: правки ложатся на копию канона
  (`conveyor.Rebuild.overlay` → `room_edits.apply`, `opening_edits.apply`, как в туре), сборщик собирает версию с ракурсами, она уходит на
  `…/rebuild/publish`. Стены 2D и 3D не двигаются (тяга стен — S4); в план для 3D идут проёмы, имя и площадь комнаты (`plan_edits`).
* «Подтвердить планировку» (`confirm`, ручка `confirm/route.ts`) при включённой настройке (`TRIAL_ETAZHI_FURNISH`, умолчание 1; откат 0) — пересборка
  старого пути `conveyor.EditRebuild` целиком: стены → гостиная (`trial_demo.py`, общая очередь тяжёлых, наши ядра) → спальни (`trial_bedroom.py`) →
  ОДНА итоговая версия с мебелью. Человек подтвердил план — комнаты, что ждут проверки размера, обставляются «как есть» (`approx_consent`, все `*`:
  страница пишет «размеры примерные»), иначе на пути Этажей (масштаб по площадям, часто «не подтверждён») гостиная не обставилась бы никогда.
  Ход «Расставляем мебель · N из M» — `progress.json` (гостиная и спальни этой версии) → пульс аренды → `…/rebuild/heartbeat`.
* Фото тура (рендеры Salad) на пути Этажей нет ни в каком случае (`_tour` — пусто): только мебель.
Агент Opus и платное не зовутся: лист заново не читается. После публикации воркер переносит итог проёмов на исходный план агента для 3D
(`plan_edits.from_result`, `worker.send_edited_plan`). Модуль отдельный (директор 29.11): `try_etazhi.py` и `conveyor.py` не меняются.
"""
from __future__ import annotations

import json
import time

import conveyor

VSE = '*'                                    # = conveyor.Rebuild.chosen: все комнаты, что ждут проверки размера


class EtazhiEdit(conveyor.EditRebuild):
    """`kind: edit` на пути Этажей → 'published' | 'stale' | 'lost' | 'stop' | 'failed:<код>'.
    `confirm` — «Подтвердить планировку»; `furnish` — настройка `TRIAL_ETAZHI_FURNISH` (выкл — подтверждение как правка: стены и проёмы)."""

    def __init__(self, w, lease: dict, wd, hb, result_path, job_id: str, rooms, edits, opening_edits=None, confirm=False, furnish=True):
        super().__init__(w, lease, wd, hb, result_path, job_id, rooms, edits, opening_edits=opening_edits, confirm=confirm)
        self.mebel = bool(self.confirm and furnish)
        if self.mebel:
            self.want = [VSE]                    # подтвердил план — согласие «размеры примерные» для всех ждущих проверки

    def _tour(self, tag: str, data: bytes) -> None:
        """Фото тура (Salad) на пути Этажей не ставим — ни после правки, ни после мебели (бриф T-try-mebel-etazhi)."""
        return None

    def _progress_init(self) -> None:
        """Ход «Расставляем мебель · N из M»: кроме правленых комнат (как в туре) — гостиная и спальни версии, что ждут мебели."""
        if not self.mebel:
            return super()._progress_init()
        if self.prog is not None or self.cur is None:
            return None
        super()._progress_init()
        for a in self.cur.get('apartment_rooms') or []:
            rid, st = a.get('id'), a.get('furniture_state')
            kind = 'living' if rid == 'living' else 'bedroom' if a.get('kind') == conveyor.BEDROOM else None
            if kind and rid not in self.prog and st in ('pending', 'awaiting_check'):
                self.prog_kind[rid] = kind
                self.prog[rid] = 'queued'
        self._progress_write()
        return None

    def rebuild(self) -> str:
        if self.mebel:
            self.log(f'etazhi: «Подтвердить планировку» — мебель (гостиная, спальни), правленые комнаты {sorted(self.dirty)}')
            return super().rebuild()
        t0 = time.time()
        if not self.dirty:
            self.log(f'правки не к чему приложить: проёмов {len(self.opening_edits)}, приложено {len(self.applied_ops)}, комнат {len(self.edits)}'
                     + (' (подтверждение без мебели: TRIAL_ETAZHI_FURNISH=0)' if self.confirm else ''))
            return 'failed:no_match'
        self.log(f'etazhi: правка плана (комнаты {len(self.applied)}, окна и двери {len(self.applied_ops)}) — задетые комнаты {sorted(self.dirty)}; '
                 'одна версия «стены и проёмы», без мебели')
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
