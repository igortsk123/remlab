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
  Тип и имя комнат код не назначает (владелец 17.12, TG 7391): спальни по площади и окну (`spalni`, совет 104) убраны.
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
import time
from pathlib import Path

import conveyor
import opening_edits
import sovetnik_0569 as SV

VSE = '*'                                    # = conveyor.Rebuild.chosen: все комнаты, что ждут проверки размера
HERE = Path(__file__).resolve().parent


class EtazhiEdit(conveyor.EditRebuild):
    """`kind: edit` на пути Этажей → 'published' | 'stale' | 'lost' | 'stop' | 'failed:<код>'.
    `confirm` — «Подтвердить планировку»; `furnish` — настройка `TRIAL_ETAZHI_FURNISH` (выкл — подтверждение как правка: стены и проёмы)."""

    def __init__(self, w, lease: dict, wd, hb, result_path, job_id: str, rooms, edits, opening_edits=None, confirm=False, furnish=True,
                 nejroset=False, plan_path=None):
        super().__init__(w, lease, wd, hb, result_path, job_id, rooms, edits, opening_edits=opening_edits, confirm=confirm)
        # `nejroset` — режим 2 настройки `TRIAL_ETAZHI_FURNISH` (T-20261209-04, владелец TG 4267): мебель по ответу нейросети (`opus_mebel_tur.py`),
        # старые стадии (гостиная `trial_demo`, спальни `trial_bedroom`) не идут; `plan_path` — копия плана агента с сервера (`worker.agent_plan`)
        self.opus = bool(self.confirm and furnish and nejroset)
        self.opus_base: Path | None = None           # действующая версия страницы (с сервера): новая с меньшим числом комнат с мебелью не публикуется
        self.opus_fail: str | None = None            # код отказа/обрыва шага v1-final — версия не публикуется
        self.mebel = bool(self.confirm and furnish and not self.opus)
        if self.opus and plan_path is not None and Path(plan_path).is_file():
            self.opus_plan = Path(plan_path)
        if self.mebel:
            self.want = [VSE]                    # подтвердил план — согласие «размеры примерные» для всех ждущих проверки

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
        и размеру, нет товара — серая коробка), `opus_mebel_tur.py` вместо стадий гостиной и спален. Сборщик отказал или шаг оборвался по сроку —
        НИЧЕГО не публикуется (`failed:pipeline_error` / `failed:timeout`, страница остаётся на прежней версии; раньше уходила версия «стены и проёмы»
        без мебели и пересборка закрывалась done — лист 027, 18.12: мебель 3 → 0). Так же — версия с меньшим числом комнат с мебелью, чем у действующей (`publish`).
        Плана агента нет — версия «стены и проёмы» уходит, только если у действующей версии мебели тоже нет."""
        t0 = time.time()
        if self.opus_plan is None:
            self.log('etazhi: мебель по нейросети — плана агента задания нет, версия «стены и проёмы» без мебели')
        else:
            self.log(f'etazhi: «Подтвердить планировку» — мебель по ответу нейросети (план {self.opus_plan.name}), правленые комнаты {sorted(self.dirty)}')
        self.walls = True

        def fallback(code):
            self.opus_fail = code
            self.detail = f'мебель по нейросети не собралась ({code}); версия не опубликована, страница осталась прежней'
            self.log(f'etazhi: {self.detail}')
            return None
        self.step('v1-final', None, None, fallback)
        self.timings['rebuild_s'] = round(time.time() - t0, 1)
        if self.stopped:
            return self.stopped
        if self.opus_fail:
            return 'failed:timeout' if self.opus_fail == 'bundle_timeout' else 'failed:pipeline_error'
        if self.cur is None:
            return 'failed:pipeline_error'
        self.log(f'мебель по нейросети: {self.outcome}, время {json.dumps(self.timings)}')
        if self.outcome in ('published', 'stale'):
            return self.outcome
        return 'failed:pipeline_error'

    @staticmethod
    def mebel_komnat(bundle: dict) -> int:
        """Комнат с мебелью в версии: `furniture_outcome == 'furnished'` (нет поля — по `furniture_state == 'ready'`)."""
        import korobki as K
        ulica = K.bez_mebeli_na_ulice()
        n = 0
        for r in bundle.get('apartment_rooms') or []:
            if ulica and K.ulichnaya(r):              # балкон без мебели (TG 3704) — не «потерянная комната»
                continue
            out = r.get('furniture_outcome')
            if out == 'furnished' or (out is None and r.get('furniture_state') == 'ready'):
                n += 1
        return n

    def _trevoga_mebel(self, tag: str, n0: int, n1: int) -> None:
        """П.9 (советник за владельца 20.12, TG 3709, ADR-0569): версия вышла, а мебели в ней меньше — строка в журнал тревог директора и в его окно
        (в фоне, до 150 с; `TRIAL_TREVOGA_OKNO=0` — только журнал). Сбой записи сборку не роняет."""
        import threading
        import time as _t
        import try_etazhi
        line = (f'[{_t.strftime("%Y-%m-%d %H:%M", _t.gmtime())} UTC] /try {self.jid}: после «Доработать» комнат с мебелью было {n0}, стало {n1} — версия опубликована '
                '(правило п.9, ADR-0569); проверить лист глазом')
        try:
            f = try_etazhi.trevoga_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, 'a', encoding='utf-8') as fh:
                fh.write(line + '\n')
        except OSError:
            pass
        self.log(f'{tag}: {line}')
        threading.Thread(target=try_etazhi.trevoga_direktoru, args=(line,), daemon=True).start()

    def publish(self, tag: str, data: bytes) -> bool:
        """Режим 2: шаг сборки оборвался или отказал — версия на страницу не уходит (027: 3 → 0 после обрыва сборки; это `_rebuild_opus`, до `publish`).
        Сборка ПРОШЛА, а комнат с мебелью меньше, чем в действующей: по слову советника за владельца 20.12 (TG 3709, ADR-0569, п.9) версия ВЫХОДИТ,
        потеря — в журнал и тревогой директору (`try-sovetnik-0569.json:publikaciya_po_sboyu`; выключено — как было: не публикуем). Плана агента нет — шаг не шёл, как было."""
        if self.opus and self.opus_base is not None:
            try:
                n0 = self.mebel_komnat(json.loads(self.opus_base.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                n0 = 0
                self.log(f'{tag}: действующая версия не прочиталась — охрана «мебели меньше» пропущена')
            n1 = self.mebel_komnat(json.loads(data))
            if n1 < n0 and self.opus_plan is not None and SV.vkl('publikaciya_po_sboyu'):
                self._trevoga_mebel(tag, n0, n1)
            elif n1 < n0:
                self.opus_fail = 'furniture_less'
                self.detail = f'в новой версии комнат с мебелью {n1}, в действующей {n0}; версия не опубликована'
                self.outcome = 'rejected'
                self.log(f'{tag}: {self.detail}')
                return False
        return super().publish(tag, data)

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
