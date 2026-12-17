"""Пересборки `edit` на пути Этажей (`TRIAL_READER=etazhi`): правка окон и дверей владельцем (план try-skvoznoy-02, срез С4; T-try-S4) и
«Подтвердить планировку» → мебель (T-try-mebel-etazhi; владелец TG 2362, совет 101).

Первый проход пути Этажей строит только стены (`conveyor.Conveyor.walls_only`: мебели до подтверждения нет — TG 2362, «4214»).
* Правка окон, дверей и проёмов (владелец — С4; агент своим ключом — S1 плана try-redaktor-plana-01) и комнат агента (имя, вид, Ш × Д —
  площадь Ш × Д до сотых, S3) без подтверждения — ОДНА версия «стены и проёмы» без стадий мебели: правки ложатся на копию канона
  (`conveyor.Rebuild.overlay` → `room_edits.apply`, `opening_edits.apply`, как в туре), сборщик собирает версию с ракурсами, она уходит на
  `…/rebuild/publish`. Стены сдвигаются только контуром комнаты (S4: тяга общей стены, стороны непрямоугольной комнаты) — и на 2D, и в 3D; без
  контура стены как прочитаны. В план для 3D идут проёмы, имя, площадь и стены комнаты (`plan_edits`).
* «Подтвердить планировку» (`confirm`, ручка `confirm/route.ts`) при включённой настройке (`TRIAL_ETAZHI_FURNISH`, умолчание 1; откат 0) — пересборка
  старого пути `conveyor.EditRebuild` целиком: стены → гостиная (`trial_demo.py`, общая очередь тяжёлых, наши ядра) → спальни (`trial_bedroom.py`) →
  ОДНА итоговая версия с мебелью. Человек подтвердил план — комнаты, что ждут проверки размера, обставляются «как есть» (`approx_consent`, все `*`:
  страница пишет «размеры примерные»), иначе на пути Этажей (масштаб по площадям, часто «не подтверждён») гостиная не обставилась бы никогда.
  Ход «Расставляем мебель · N из M» — `progress.json` (гостиная и спальни этой версии) → пульс аренды → `…/rebuild/heartbeat`.
  Спальни для мебели (совет 104 § 3): имена Этажей (kod-d) зовут вторую жилую «Комната N» (kind other) — до стадий `spalni` делает её
  спальней на копии результата (`result-spalni.json`, флаг `bedroom_assigned`, имя не меняется); пороги — `rules/etazhi-spalni.json`.
  С 29.11 то же правило зовёт и первый проход (`try_etazhi.build_result`): спальни есть в туре ещё до «Подтвердить»; здесь оно
  досчитывает старые задания (их result.json собран без него) — у новых комнат kind other для него уже не осталось.
  Итог мебели версии — `trial.furniture_outcome` пакета (`trial_bundle.furniture_summary`).
  РЕЖИМ 2 (`TRIAL_ETAZHI_FURNISH=2`, T-20261209-04, владелец TG 4267): подтверждение собирает версию `opus_mebel_tur.py` — мебель ВО ВСЕХ комнатах, где
  нейросеть дала предметы (центр, размер, поворот — из ответа), товар наш по типу и размеру, нет товара — серая коробка; один вариант на комнату,
  стили не переключаются; стадии `trial_demo`/`trial_bedroom` не идут. Откат — значение 1 (старый конвейер) или 0 (без мебели).
* Фото тура (рендеры Salad) на пути Этажей нет ни в каком случае (`_tour` — пусто): только мебель.
Агент Opus и платное не зовутся: лист заново не читается. После публикации воркер переносит итог проёмов на исходный план агента для 3D
(`plan_edits.from_result`, `worker.send_edited_plan`). Модуль отдельный (директор 29.11): `try_etazhi.py` и `conveyor.py` не меняются.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import conveyor
import opening_edits

VSE = '*'                                    # = conveyor.Rebuild.chosen: все комнаты, что ждут проверки размера
HERE = Path(__file__).resolve().parent
SPALNI = json.loads((HERE.parent / 'scout' / 'rules' / 'etazhi-spalni.json').read_text(encoding='utf-8'))
BEDROOM_ASSIGNED = 'bedroom_assigned'


def _living_candidate(name) -> bool:
    """Одно определение «жилой-кандидат» с запасным правилом гостиной переходника (`etazhi/plan_to_result.living_candidate`)."""
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    from plan_to_result import living_candidate
    return living_candidate(name)


def spalni(result: dict) -> list:
    """Спальни ДЛЯ МЕБЕЛИ на копии результата (совет 104 § 3; пороги — `rules/etazhi-spalni.json`, у каждого `_why`): на панели с гостиной
    комната kind other становится bedroom (флаг `bedroom_assigned`, имя не меняется), если она жилая-кандидат (`living_candidate`: нейтральное
    имя — «Комната N», «Помещение N», безымянная, «жилая»; явное нежилое слово — кладовая, гардероб, коридор… — нет), не балкон (`outdoor`),
    площадью ≥ `spalnya_min_m2` и с окном у стены — если окна на панели известны. Нейтральное имя спальню не решает (директор router 30.11):
    «Комната 2» и «Помещение 2» — одно и то же, решают тип, площадь и окно (иначе переименование имён снимало бы спальни).
    Однушка (гостиная — единственная жилая) и панель без гостиной — 0 спален. Меняет `result` на месте → [(панель, id, имя, м²)]."""
    got = []
    for p in result.get('panels') or []:
        rooms = p.get('rooms') or []
        if not any(r.get('kind') == 'living' for r in rooms):
            continue
        okna = [o['c'] for o in p.get('openings') or [] if o.get('kind') == 'window' and isinstance(o.get('c'), list) and len(o['c']) >= 2]
        for r in rooms:
            n = str(r.get('name') or '').lower()
            if (r.get('kind') != 'other' or 'outdoor' in (r.get('flags') or []) or not _living_candidate(n)
                    or float(r.get('areaM2') or 0) < SPALNI['spalnya_min_m2']):
                continue
            if okna and not any(opening_edits.wall_dist(r, c) <= SPALNI['okno_cm'] for c in okna):
                continue
            r['kind'] = conveyor.BEDROOM
            r['flags'] = list(r.get('flags') or []) + [BEDROOM_ASSIGNED]
            got.append((p.get('id'), r.get('id'), r.get('name'), r.get('areaM2')))
    return got


class EtazhiEdit(conveyor.EditRebuild):
    """`kind: edit` на пути Этажей → 'published' | 'stale' | 'lost' | 'stop' | 'failed:<код>'.
    `confirm` — «Подтвердить планировку»; `furnish` — настройка `TRIAL_ETAZHI_FURNISH` (выкл — подтверждение как правка: стены и проёмы)."""

    def __init__(self, w, lease: dict, wd, hb, result_path, job_id: str, rooms, edits, opening_edits=None, confirm=False, furnish=True,
                 nejroset=False, plan_path=None):
        super().__init__(w, lease, wd, hb, result_path, job_id, rooms, edits, opening_edits=opening_edits, confirm=confirm)
        # `nejroset` — режим 2 настройки `TRIAL_ETAZHI_FURNISH` (T-20261209-04, владелец TG 4267): мебель по ответу нейросети (`opus_mebel_tur.py`),
        # старые стадии (гостиная `trial_demo`, спальни `trial_bedroom`) не идут; `plan_path` — копия плана агента с сервера (`worker.agent_plan`)
        self.opus = bool(self.confirm and furnish and nejroset)
        self.mebel = bool(self.confirm and furnish and not self.opus)
        if self.opus and plan_path is not None and Path(plan_path).is_file():
            self.opus_plan = Path(plan_path)
        if self.mebel:
            self.want = [VSE]                    # подтвердил план — согласие «размеры примерные» для всех ждущих проверки
        if self.mebel or self.opus:
            res = json.loads(json.dumps(self.result))       # копия: канон (`self.canon`) не трогаем
            got = spalni(res)
            if got:
                self.result_path = self._write('result-spalni.json', res)
                self.result = res
            self.log('etazhi: спальни для мебели (совет 104) — ' + (', '.join(f'{p}/{i} «{nm}» {a} м²' for p, i, nm, a in got) or 'нет'))

    def _log_off_wall(self) -> None:
        """S4 (тяга стены): проём, что после правок комнат стоит не у стены (не влез на сдвинутую), — причина в журнал задания."""
        for _key, why in opening_edits.off_wall(self.result, self.applied_ops):
            self.log('etazhi: ' + why)

    def _tour(self, tag: str, data: bytes) -> None:
        """Путь Этажей: после правки стен фото нет (комнат с предметами нет — заказывать нечего); после версии с мебелью — заказ фото комнат на Salad
        одной общей функцией (`Worker.tour_foto` → `render_foto.zakaz_kadrov`, владелец 18.12, TG 7276/7281). Без предметов в версии заказ не уходит сам."""
        f = getattr(self.w, 'tour_foto', None)
        if callable(f):
            try:
                f(self.jid, data, tag)
            except Exception as e:  # noqa: BLE001 — фото не должны ронять сборку
                self.log(f'{tag}: фото комнат — крючок не сработал ({e!r})')

    def _progress_write(self) -> None:
        if getattr(self, '_progress_tikho', False):  # промежуточная запись внутри _progress_init — не на диск (CI 05.12, гонка с пульсом)
            return
        super()._progress_write()

    def _progress_init(self) -> None:
        """Ход «Расставляем мебель · N из M»: кроме правленых комнат (как в туре) — гостиная и спальни версии, что ждут мебели."""
        if not self.mebel:
            return super()._progress_init()
        if self.prog is not None or self.cur is None:
            return None
        self._progress_tikho = True                  # базовый класс пишет ход до мебельных комнат — пульс успевал унести «0 из 0»
        try:
            super()._progress_init()
        finally:
            self._progress_tikho = False
        for a in self.cur.get('apartment_rooms') or []:
            rid, st = a.get('id'), a.get('furniture_state')
            kind = 'living' if rid == 'living' else 'bedroom' if a.get('kind') == conveyor.BEDROOM else None
            if kind and rid not in self.prog and st in ('pending', 'awaiting_check'):
                self.prog_kind[rid] = kind
                self.prog[rid] = 'queued'
        self._progress_write()
        return None

    def _rebuild_opus(self) -> str:
        """Мебель по ответу нейросети: ОДНА итоговая версия — стены и проёмы плюс предметы ответа (центр, размер, поворот — из ответа; товар наш по типу
        и размеру, нет товара — серая коробка), `opus_mebel_tur.py` вместо стадий гостиной и спален. Плана агента нет или сборщик отказал —
        версия «стены и проёмы», как при `TRIAL_ETAZHI_FURNISH=0` (подтверждение не теряется)."""
        t0 = time.time()
        if self.opus_plan is None:
            self.log('etazhi: мебель по нейросети — плана агента задания нет, версия «стены и проёмы» без мебели')
        else:
            self.log(f'etazhi: «Подтвердить планировку» — мебель по ответу нейросети (план {self.opus_plan.name}), правленые комнаты {sorted(self.dirty)}')
        self.walls = True

        def fallback(code):
            self.log(f'etazhi: мебель по нейросети не собралась ({code}) — версия «стены и проёмы» без мебели')
            self.opus_plan = None
            return None, None
        self.step('v1-final', None, None, fallback)
        self.timings['rebuild_s'] = round(time.time() - t0, 1)
        if self.stopped:
            return self.stopped
        if self.cur is None:
            return 'failed:pipeline_error'
        self.log(f'мебель по нейросети: {self.outcome}, время {json.dumps(self.timings)}')
        if self.outcome in ('published', 'stale'):
            return self.outcome
        return 'failed:pipeline_error'

    def rebuild(self) -> str:
        self._log_off_wall()
        if self.opus:
            return self._rebuild_opus()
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
        self.walls = True                            # итоговая версия без стадий мебели: комнаты «ждут подтверждения», не «подбираются» (T-20261130-tur-mebel)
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
