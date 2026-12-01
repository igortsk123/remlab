---
tier: 2
topic: pipeline-order-details
scope: Порядок конвейера — обоснования этапов и незакрытые места
tier1: "../core/pipeline-order.md"
updated: 2026-11-19
importance: med
source: manual
last_verified: 2026-12-01
---

# Порядок конвейера — детали

Сводка и таблица этапов — [[pipeline-order]].

## Почему обрезка стоит между отбором и очередью мешей
Вырезка — вход генератора: что срезано с фото, того не будет в меше; что прилипло от фона,
станет геометрией. Ставить её раньше отбора значит резать 32 тысячи карточек вместо 14 700;
ставить позже очереди — платить за генерацию по заведомо негодному входу. Внутри этапа
работают точечные правки по ролям: ковру возвращается потерянное поле (сеть держит только
линии узора), вазе/кашпо/статуэтке — силуэт вместо оптической прозрачности, коллажи и обрывки
фона отсеиваются (ADR-0133, уроки 319–322).

Мягкий декор (роли не `hunyuan3d` по `tools/scout/rules/asset-strategies.json`, `tools/scout/mesh_queue.py:_mesh_needed`) режется тоже (`cutout_sync.py:200-238` режет весь пул без фильтра по стратегии) — вырезка нужна витрине и вклейке, — но в очередь
мешей не попадает: плед, штора и ковёр рисуются плоско по фото, меш им ничего не добавит.

## Вердикт вырезки едет в задании
`mesh_queue.export()` кладёт в задание `role`, `photo_verdict` и `assessor_version`; забракованное
на обрезке на карту не отправляется вовсе (`mesh_queue.py:544-545`); вердикт `photo_too_small` по порогу
`tools/scout/rules/mesh-photo.json` (`min_cut_side_px=512`) — тоже (`photo_fit.py:235`); спрос берёт `image_url_hd`, иначе превью
(`mesh_photo.pick`, `mesh_queue.py:430-440`, T-96). Нода прогоняет ТУ ЖЕ цепочку `preprocess.prepare`
с той же ролью, поэтому маска воспроизводима, а расхождение вердиктов видно в манифесте.
До 29.08 в задании был только `image_url`, и нода резала исходник заново — наша вырезка была
справкой рядом с конвейером, а не его входом (критика Codex).

## Незакрытые места
1. **Планировщик генерации** (между 5 и 6) — ЗАКРЫТО: дневная партия набирается по приросту готовых сетов ярусами
   (комплекты по близости к готовности → дефицит заменителей → пилот проблемных ролей …) — `tools/scout/mesh_scheduler.py`,
   ночной шаг `mesh_schedule` (`tools/scout/refresh_daily.sh`); `mesh_queue.py:run` ведёт только спрос. Метрики уже считает ночной шаг `pipeline_metrics` (`tools/scout/pipeline_metrics.py`):
   готовые сеты, покрытие ячеек `band × style × tier`, p50/p95 «в очереди → принят», возраст старейшего задания в очереди.
   Открыто: сколько слотов разблокировал каждый меш и возраст старейшего задания по приоритету.
2. **Публикация ассета** (между 6 и 7): атомарный пакет GLB + канонический поворот + размеры +
   SHA маски + превью, после которого выставляется `asset_ready`. Сейчас готовность собирается
   по кускам из разных таблиц.
3. **Гейт `MESH_GATE_PHASE` переключать не по общей доле SKU:** 80% каталога бесполезны, если
   не хватает одного обязательного класса диванов. `hard_new` — когда shadow-сборка даёт целевое
   число полных сетов; `rolling` — по одному сету, у которого 100% нужных предметов готовы (это
   свойство сета, а не глобальный процент); `full` — когда у критических слотов есть замена.
4. **Судья (этап 8) в ночной цепочке отключён**, и перед ним нужна проверка выполнимости солвером.

## Судья (перенесено из Tier 1, 14.10)
Судья (`judge.py`) отключён — запускается только по команде владельца.

## «Сеты только с мешами» — неверно (перенесено из Tier 1, 14.10)
Мягкий декор мешей не получает; у предмета есть представление ПО СПОСОБУ ОТРИСОВКИ — покрытие считать как `asset_ready(sku, role)` — стратегия выводится из роли внутри (`tools/scout/render_strategy.py`).

## Банк комплектов — ночная автоподмена (22–24.10, ADR-0318, планы conv-14/conv-14b)
- **Ночной порядок** (`tools/scout/refresh_daily.sh`): обогащение и решения → `mesh_family_early` → `mesh_bind_early` (до сборки:
  ворота сборки читают `mesh_required`) → `bank_prepare` (чёрный список строит в начале сборки — текущие решения + семейства,
  `bank_pending.policy_blocks`; сборка кандидата `sets3.next.json` в изолированной копии, инварианты, сверка медиа
  `catalog_media.sync_sets` — сборщик пишет прямую ссылку фида, партнёрскую ставит только сверка) → `bank_pending` (ожидание по
  ячейке; спрос мешей `bank_candidate`) →
  `bank_promote` (готовые ячейки, экзамен, manifest) → писатель `bank_refresh.py` (у гостиной `write_enabled=false`; у спальни `true`, у прихожей `false` — `bank-candidate.json:rooms`).
- **Цепочка одной ночи (06.11, room-bank-01 этап А, T-20261106-60):** `tools/scout/refresh_daily.sh` задаёт `BANK_RUN_ID`
  (`night-<время>-<pid>`) и идёт `bank_prepare && bank_pending --night && bank_promote` с `--run-id`; писатель `bank_refresh` — только
  при целой цепочке (`bank_chain_ok`), сбой любого звена — строка `DIGEST:` «цепочка ночи … остановлена», живой банк не трогается,
  остальная ночь идёт как прежде (`tools/scout/tests_refresh_order.py`, подмена `FAIL_STEP`).
  Связка — `tools/scout/bank_run.py`: prepare кладёт номер в отчёт и в паспорт кандидата `<кандидат>.run.json` (номер + sha256 байт,
  `bank_run.py:attest`); pending и promote принимают только отчёт своей ночи и тот самый файл кандидата (`bank_run.py:candidate` —
  `pending_due`, путь, sha в отчёте и паспорте), promote судит ровно сверенные байты и пишет номер в manifest; писатель принимает
  только manifest своей ночи (`bank_refresh.py:write` — `run_id`, возраст `write_manifest_max_age_h`). Отказ — `ERROR:` + `DIGEST:`
  (`bank_run.py:refuse`); без `--run-id` — код 2 (`bank_run.py:need`).
- **Намерение писателя (`bank_refresh.py:recover`):** перед заменой живого банка — снимок-поколение, затем намерение intent.json в папке поколений
  (sha «до» и «после», готовая запись журнала), затем rename; намерение снимается последним. `recover` идёт в начале записи и отката:
  поколение уже в журнале — снять намерение; живой = «до» — `recover/abort`; живой = «после» и идентичность сошлась — доводка журнала,
  не сошлась — возврат снимка (`recover/restore`); живой ни то ни другое — отказ, код 1, разбор руками и `bank_refresh.py recover --abandon`.
- **Готовность ячейки** — `tools/scout/bank_ready.classify` по роли слота: cutout-роль = в продаже + живое фото + текущая ссылка + нет решения `replace_needed`/`reject` по мешу
  (иначе `blocked_policy`, `tools/scout/bank_ready.py:101-103`); вырезка для неё не требуется (`bank_ready.py:104-105`); ковёр — w,d; меш — гейт геометрии. Типы ожидания: `wait_asset`, `wait_catalog`,
  `redo`, `blocked_policy`, `legacy_unknown`. Журнал решений по мешам — файлы (`tools/scout/rules/mesh-asset-decisions.json`,
  `~/scout-scenes/mesh-asset-decisions.jsonl`), без БД.
- **Удержание** (`tools/scout/bank_keep.py`): источник — прошлый кандидат (`BANK_KEEP_FROM`), состояние `sets3.next.keep.json`; три
  сборки с разным `PYTHONHASHSEED` → 126/126 одинаковых `selection_hash`.
- **Скрытый сет** — `tools/scout/rules/bank-candidate.json:hidden_roles` = [диван]; демо его не берёт ни вариантом, ни источником ленты
  (`flat215_demo.hidden()`); при правиле «ушла любая ключевая роль» скрывались полные сеты (в правилах — «скрывало 6 и 11», `bank-candidate.json:_hidden_roles_why`) и демо теряло варианты.
- **Столовая по площади** — одна функция `compose2.dining_capacity(m2)` для окна подбора стульев и обрезки (было: окно на 4 стула, ставится
  2 при m2 < 22 → пустое окно молча снимало стол); снятие стола пишет `coverage_gap`.
- **Факты 22–23.10:** живой банк — 126 ячеек, идентичность цела, но 187 ушедших позиций в 103 сетах, контракты лечения каждую ночь
  останавливает предохранитель `heal_policy` 25 %; ночь 23.10 — 0 подмен (кандидат пересобирался с нуля: совпадение 1109/2754 → keep).
  Свежая сборка даёт 8–10 ячеек со сломанным порядком тиров — follow-up conv-14b.

## Публикация демо — копия прежней версии и откат (06.11, T-20261105-59)
- **Ночью** `flat215_demo` собирает демо, `flat215_publish` везёт его на прод — только если определено состояние банка всех комнат
  (`bank_refresh --room X state`; иначе оба шага пропускаются, на проде остаётся вчерашнее) и прошли три ворота подряд: `demo_rt` (лёгкие копии моделей) → `cams_gate` (у вариантов есть `v.cams`) →
  `priced_3d` (`priced_vs_3d.py --guard`: в цене значит в 3D); любой отказ — на проде прежняя витрина, `DIGEST:!`; между сборкой и выкладкой — `trial_images` и платный `demo_real` (`tools/scout/refresh_daily.sh`, `tools/assets/demo_rt.sh`).
- **Сборка пишет выходные json подменой**, не обрезкой: временный файл в той же папке + fsync + `os.replace` (`tools/scout/atomic_io.py:write_json`,
  в `tools/scout/flat215_demo.py` — `_AIO`); в `tools/flat3d/build-scene-bundle.mjs:writeAtomic` и `tools/flat3d/demo-cams.mjs` —
  временный файл рядом + rename (без fsync).
  Упавшая посреди записи сборка оставляет прежний файл целым — публикация не увозит обрывок.
- **Публикация** (`tools/scout/publish_demo.sh`): перед rsync на сервере — полная копия живой папки (без `topsprites/`) в
  `<папка>.prev-<ГГГГММДД-ЧЧММСС UTC>` рядом, хранится `PUB_KEEP` (3); затем `rsync --checksum --delete` внутри той же папки (каталог
  не подменяется — монтирование Caddy). `PUB_DIR` — только `demo` или `test/<имя>`; публикация и откат одной папки — под `flock`.
- **Откат** `publish_demo.sh --rollback [метка]` (без метки — самая свежая обычная копия; повтор — ещё на шаг назад): содержимое
  переставляется переносом внутри той же папки, прежнее ложится в `<папка>.prev-<метка>-undo` (отмена — `--rollback <метка>-undo`);
  `--list` — какие копии есть. Самопроверка без сети — `tools/scout/tests/test_publish_demo.py` (CI).
- **Перевыпуск туров после выкладки (13.11, T-20261112-92/11):** `PUB_REISSUE=0` действует только при живом прогоне `refresh_daily`
  (`REFRESH_DAILY_RUN=$$`, экспорт в начале `tools/scout/refresh_daily.sh`; проверка `/proc/<pid>` в `publish_demo.sh:reissue_tours`); иначе
  WARN и перевыпуск всё равно. Придержать туры — только `~/scout-scenes/tour-reissue-hold.txt` (`tools/ops/tour-reissue.sh`). Деталь — [[deployment-details]].

## Комнаты — реестр возможностей и вход (06.11, T-20261106-72)
какие шаги есть у типа комнаты (каталог, витрина, спрос мешей, банк) —
`tools/scout/room_profile.py:CAPABILITIES`; кортежей комнат в коде нет, неизвестный тип — отказ. Спрос мешей: по слотам — только
bedroom (сборщик `compose_bedroom`); по вариантам витрины — `--want` (строки `tools/scout/rules/room-mesh-want.json`) и/или `--hall-bank`
(банк прихожей `compose_hall`), комнаты bedroom и hall (`tools/scout/room_mesh_demand.py`). Вход прихожей — `is_entrance` у
проёма в геометрии (`tools/scout/flat215-hall.json`, юг — владелец 06.11), не «первая южная дверь».

## Ночные шаги каталогов комнат (06.11, T-20261106-84)
Каталоги спальни и прихожей идут в голове ночи рядом с шагами гостиной (`tools/scout/refresh_daily.sh`): `rooms_alive` (живость фото,
`img_alive.py --rooms`, поле `room_catalog.photo_alive`, миграция `tools/scout/017-room-photo-alive.sql`), платные `style_bedroom` (`style_score.py --source room_catalog`)
и `style_hall` (`--source hall`), `rooms_cutout` (`cutout_sync.py --rooms-only`, потолок `CUTOUT_ROOMS_MAX`); строка комнаты в дайджесте —
`refresh_daily.sh:room_digest`. Обязательный декор сцены по типу комнаты — данными `tools/scout/rules/scene-artifacts.json:required_by_kind` (гостиная ковёр+ваза,
спальня ковёр, прихожая — ничего); `list_only` не считается «без текстуры».

## Банки других комнат — спальня, прихожая (06–07.11, план room-bank-01 этапы Б–Ж)
- **Одна спецификация комнаты** `tools/scout/room_bank_spec.py:RoomBankSpec` (`for_room`, `room_arg`, `bind`): пути живого/кандидата/
  отчёта/pending/manifest/поколений/замка, ключ ячейки, адаптеры сборщика и готовности. Все `bank_*` берут константы через неё и
  принимают `--room X`; гостиная — прежние пути и env побайтно (эталон `tools/scout/tests/test_bank_spec_golden.py`, в CI;
  правка `bank_*` selftest или `rules/bank-*.json` меняет эталон — прогон и `--record` тем же коммитом).
- **Флаги комнаты** — `tools/scout/rules/bank-candidate.json:rooms.<комната>.{enabled,prepare_enabled,promote_enabled,write_enabled,
  rehearse_enabled,publish,mesh_gate}`; нет ключа — выключено, правила гостиной не наследуются. `BANK_WRITE` без `--room` — только
  гостиная. Спальня (с 07.11) — все включены, `publish: live` (ночной `mesh_publish` выкладывает её модели); прихожая — только сборка
  кандидата, живого банка нет.
- **Идентичность** — `tools/scout/room_identity.py:cell`/`set_id_of`: id набора от ячейки `room_id|purpose|band|style|tier` (формат
  `bed-xxxxxxxx`), матрица — из профиля (`tools/scout/compose_bedroom.py:cells`), в записи `provenance` (правка профиля её меняет).
- **Поколение 0** — только `tools/scout/room_bootstrap.py --room bedroom run --confirm-lead` при `write_enabled`; откат — живой
  переименовывается в папку поколений. Суд `room_bootstrap.py:verdict` — `compose_bedroom.check_bank(spare='warn')`: нехватка запаса
  замен у поколения 0 — строка журнала поколения; ночная замена — `spare='hard'` (решение ведущего 06.11).
- **Писатель учится комнате** (`tools/scout/bank_refresh.py`): ключ ячейки из спецификации; новые ячейки дописываются в хвост, вне
  матрицы — `retired` (решение ведущего 07.11 «add + retired»). Чужой manifest (поле `room`) — отказ.
- **Репетиция** `tools/scout/bank_rehearsal.py:rehearse` (флаг `rehearse_enabled`): копия живого банка и журнала → настоящий
  `bank_refresh.write` в копию → откат по SHA; живой банк, прод и сеть не трогаются, сбой — WARN.
- **Сборщики:** `tools/scout/compose_bedroom.py`, `tools/scout/compose_hall.py` (правила `tools/scout/rules/bedroom-composition.json`,
  `tools/scout/rules/hall-composition.json`), общее (цвет, палитра) — `tools/scout/compose_common.py`; порядок кандидатов
  (`compose_bedroom.rank_key`): модели ещё нет в этом стиле → ярус цвета (preferred → allowed → discouraged) → меш (готов → сгенерирован →
  нет → брак) → декор, подходящий по названию (`preferred is False`, идёт первым; `compose_bedroom.py:rank_key`) → другие стили → балл → цена → SKU; на позиции `has_mesh`/`mesh_defect`; `report.json → shortage, mesh_need`. При
  `bedroom-composition.json:style_requires_core=true` стиль без групп ядра ночью не собирается — WARN и строка сводки
  (`compose_bedroom.py:core_skip`); стиль живого банка так не пропускается — ERROR, код 1, кандидат не пишется. Суд не ослабляется.
- **Стили комнат:** спальня — 6 (`bedroom-composition.json:styles`, владелец 06.11 «вся квартира во всех стилях», отменяет ADR-0330 п.3),
  прихожая — 5 без неоклассики (`hall-composition.json:_styles_why`, владелец 07.11). Квота и спрос мешей берут стили из правил комнаты.
- **Прихожая:** каталог — `tools/scout/hall_catalog.py` + `tools/scout/rules/hall-roles.json` (`room_catalog.py` не тронут); солвер —
  `services/planner-solver/planner/hall.py`, проверки `hall_checks.py:validate_hall`; вход — `is_entrance` в `tools/scout/flat215-hall.json`.
  Модуль «прихожая» в составе есть (идеал 80×35×190, хранение — `hall-composition.json`), но у большинства товаров нет полного
  габарита — такие в 3D не идут; доля квоты общая со шкафом-купе (`demo-swap.json` rooms.hall.share); банкетку добирают пуф/скамья по
  форме (≥ 60 см, Ш/Г ≥ 1,4, Г 25–52, В 38–52). Оценка стиля — `style_score.py --source hall` (свой `style-scores-hall.json`).

## Спальня 10–12.11 — изголовье, узкие комнаты, угловые кровати, ковёр, шаблоны (свод блокнота 12.11)
- **Сторож изголовья** `tools/scout/bed_headboard.py` (спинка = самый высокий торец; у вытянутой рамы — только короткие торцы) в каскаде
  `tools/scout/orient_worker.py` и проходом `--bed-guard --apply` в `tools/scout/refresh_daily.sh` до привязки (шаг `orient_bed_guard`).
  Доворот пишется только на 90° с подтверждением формой (`headboard_fix`); 180° / без формы — `headboard_flip`, боком без торца —
  `headboard_sideways` → в привязке `orientation_mismatch` (жёсткий блок). Сухо 10.11 по 103 кроватям: исправлено 5 (Кейла/Лория 120
  270→0, Барроу 180), в порядке 90. На прод исправление доходит через ориент-паблиш волны мешей и ночную сборку /demo (урок 624).
- **Узкие спальни 5,8–5,9 м²:** изголовье только под окно (подоконник 85) → одна проба на размер, затем низкие рамы у окна
  (`tools/scout/trial_bedroom.py:window_low_beds`); регресс 36 спален: лучше 7, хуже 0 (урок 621). Шкаф/комод пробы — от широкого, что
  влезает в стену, к узкому, до 3 размеров на роль (`tools/scout/trial_bedroom.py:EXTRA_ROLES`/`EXTRA_SIZES`; T-20261111-06/2 часть В) —
  влито в main (`a312f6ff`), флага нет (на 11.11 регресс давал хуже 1 и рост времени 2–5×).
- **Угловые кровати (T-20261112-31):** признак боковой спинки (меш → семейство → название; 7 мешей, 51 SKU) — только в угол спинкой к стене,
  не для пары (`services/planner-solver/planner/bedroom.py`, правила `services/planner-solver/rules/bedroom.json`); полоса прохода у бока —
  на всю длину, у изголовья только тумба/лампа. Ковёр — по норме `rug_fit` (выступ 45–70 см, верх 70 —
  `services/planner-solver/rules/occupancy.json:bed_rug_overhang_tolerated_max`, источники верхнего предела не ставят; у кровати боком к
  стене — норма только с открытых сторон; до стен ≥ 30 см, в комнатах ≤ 16 м² — 15), читает `tools/scout/compose_bedroom.py:rug_norm`.
  С ковром 18 из 60 вариантов; спальня 2 у пары 0/15 — изножье у дуги двери (дефект шаблона → шаблоны P1–P10).
- **Дыры каталога ковров:** 180–190×270–300 (пара), 110–120×150–240 (узкие угловые).
- **Переход банка** — только ночной цепочкой: сторож изголовья → сборка → продвижение ≤ 25 %/ночь (`BANK_MAX_PROMOTE_SHARE=1` — разом);
  живой `sets-bedroom.json` в `.gitignore`, ручная подмена ломает журнал (урок 623). Сбой `orient_bed_guard` ночью цепочку спальни НЕ останавливает — шаг только пишет FAIL в
  сводку (`tools/scout/refresh_daily.sh`); блок поштучный: кровати с `headboard_flip`/`headboard_sideways` получают `orientation_mismatch`.
- **Шаблоны целой комнаты (ADR-0369):** каталог Codex P1–P10 (`_intake/codex/2026-11-12-bedroom-templates-answer.md`), уровни-составы,
  формат `room-composition/1`; план `plans/bedroom-groups-01.md` (draft); схемы на реальных комнатах (T-20261112-38) приняты 12.11 (ADR-0384) с поправками: пара в тесной — кровать 140; шкаф в 9–10 м² — только во вытянутой; без кровати — «кабинет». Дальше Т1 — перенос в солвер.
  Узкие кровати 90 — включить, когда появятся модели (TG 736–750).
- **Отказы спален в турах после нормы проходов T-68 (T-20261112-96/2, PASS 20:08, влито пачкой batch-2015):** причина — правило, не время
  (бюджет поднимать бесполезно). Починено: (1) стык ядра с нишей/проходом (дверь без полотна) — не дверь: полоса 76 только у двери с
  полотном, у стыка — узкая `JUNCTION_STRIP_CM` 20 см, спинкой в воздух нельзя (`services/planner-solver/planner/bedroom.py:_Statics`);
  (2) память отказа кровати на ядре — «не встала» вместо `budget`, решатель второй раз не зовётся (`tools/scout/trial_bedroom.py:bed_nofit_known`,
  `note_bed_nofit`); (3) тумба гостевой/одиночной — через `compact` (ADR-0404, `services/planner-solver/rules/room-templates/bedroom.json:53,73` (`sleep_before_mode`)). Туры main→ветка: iT0X 18→24,
  sVE0 0→5, aRQV 17→16 (граница бюджета 30 с на загруженной машине).
- **Было открыто, закрыто T-96/3 (12.11):** в туре ЛЮБАЯ кровать каталога спальни подменялась витринной — `tools/scout/trial_bundle.py:catalog_goods` искал
  товар через `catalog_media.media` только в таблице `products`, а каталог спальни — `room_catalog` (1376 из 1376 кроватей нет); теперь читает и
  его (`trial_bundle.py:room_rows`, `:512`); углубление (recess) не передавалось решателю как стык → шкаф/комод iT0X b1 к «глухой стене»; теперь
  передаётся при `recess_open` (`tools/scout/trial_room.py:recess_open`, `tools/scout/trial_room.py:solver_openings`); общая причина algor —
  солвер видит только прямоугольник ядра, а `trial_bedroom.py:back_off_wall` меряет до настоящего контура (полоса 40 см у окна → брак).
  **Перевыпуск туров — СТОП** (стоп-файл ночного `tour_reissue`) до T-96/3: один перевыпуск на всё. **Закрыто 12–13.11:** владелец TG 1309 разрешил
  перевыпуск до T-96/3 (22:07), T-96/3 влит (В1 углубление — портал/пристройка, `e1fa7315`/`eb89134d`; В2 общий resolver; В3 — лимит вызовов
  решателя, ADR-0414), второй перевыпуск прошёл; 13.11 06:0x туры перевыпущены сами 18/18 после выкладки.
- **Каталог шаблонов спальни — тенью (T-120, влито `c9c0123a` 13.11 04:47):** 24 шаблона `services/planner-solver/rules/room-templates/bedroom-catalog.json`
  (Codex 12.11 + правки 13.11 `_intake/codex/2026-11-13-t120-bedroom-catalog-answer.md`): ключ сравнения — без жёстких нарушений → по цели
  раньше compact → уровень → полнота хранения (фронт шкафа / target) → ширина кровати → специфичность → priority; UK single — свои
  `br.narrow_*` с кроватью 90; игровая зона 150/120 и `head_wall_side_gap_min` 30 — гипотезы. Назначение комнаты 6–7,5 м² — ADR-0408.
  Листы — `tools/scout/bedroom_catalog_schemes.py`. Движок читает `bedroom.json` (4 шаблона); переход — после «ок» владельца; условие —
  лампа на каждую тумбу. П1.44 — пауза (владелец TG 1490).
- **Банк спален 12.11 (T-47/3):** `promote_enabled` спальни снова `true` (`tools/scout/rules/bank-candidate.json`, влито 9a49b57e после П1.21);
  ночная подмена 15/60 — 2 ячейки без ковра (норма `rug_fit` T-31: кровати 160 подходит только ковёр 300×200) откатаны (`bank_refresh.py
  --room bedroom rollback last`), 13 пройдут следующей ночью. Директор: спальню без ковра на демо не публиковать; `--force` против
  выключенного флага — только с его слова. Остаток дефицита мешей держит проверка поворота (шкаф 46, комод 41, тумба 18), не деньги.

## Привязка товар → модель (05–07.11, room-pipeline-01 В-1, ADR-0330)
- Таблица дев-БД `offer_asset_binding` (`tools/scout/016-offer-asset-binding.sql`; владелец 05.11 TG 126 «можно править базу»),
  снимок-файл — откат; строит `tools/scout/room_bindings.py --build` (ночной шаг `room_bindings`). Политика —
  `tools/scout/rules/catalog-bindings.json` (`policy_version`; смена числа → новая версия, чужой снимок не читается).
- **Машинный вердикт — лестница** `machine_verdict_ladder` generated < geometry_valid < scene_ready < web_ready, годно «от generated
  и выше» (v2; список v1 выбивал меши, которые приёмка подняла выше — 07.11 так скрылась вся спальня 2).
- **Годность для сцены** `room_bindings.py:usable` — одно правило у банка спальни и витрины. **Модель сцены** `room_bindings.py:scene_msid`
  (и для гостиной, `flat215_demo._msid`): модель привязки, если у строки есть файл (`local_3d`) или привязка явно взяла представителя
  (`via_family`); представителя семьи молча не берём (было: оливковый «Мелтон» вместо бежевого) — модели нет, штатная замена.
- **Пересборка привязки меняет stateId вариантов** → фото нейросети устаревают; после правок мешей и разворотов — пересборка,
  прогрев, досъёмка (06.11: привязка 05.11 21:28 собрана до решений разворота — новые модели не доходили до демо).
- **Выкладка своих моделей** — `tools/scout/room_publish.py` по привязке (спальня; с 07.11 и гостиная); галерея берёт тот же файл
  (`tools/scout/mesh_publish.py`: `GALLERY_FROM_BINDING=1`), иначе ночной пинг-понг байтов; исключения — `tools/scout/rules/bank-candidate.json:publish_hold`.
  Смена файла под тем же msid фото не обновляет — переснимать.
- **Кружки цвета** («Цвета этой модели») — по семье `sku.fam` (представитель), не по msid (`tools/scout/flat215-demo/index.html:famKey`).
- **Глубина стульев divan.ru** (план dims-effective-01, политика v4): «Ширина габаритная» у них = копия ширины; свой меш сверяет глубину
  по следу (`passport.d_by_mesh`), сцене — `passport.effective_dims` (солвер, 3D, фото), каталог/банк/цены — каталожная, подпись — каталожная
  (`d_catalog`). Откат — `effective: false` или `FLAT215_EFFECTIVE_DIMS=0`.

## Квота мешей комнат, полоса и добор (06–07.11)
- 30 моделей с мешем на (комната × стиль), доли ролей, только влезающие в полосу слота (−20…+10 %) — `tools/scout/rules/demo-swap.json`
  (раздел комнат); единица счёта — SKU, цвета одной модели — разные товары (владелец 06.11 TG 261–262;
  `tools/scout/room_mesh_demand.py:room_count_unit`); меш всё равно один на семейство (ADR-0196). Шкаф, шкаф-купе и модуль «прихожая» —
  одна доля хранения. Источники каталога прихожей — divan (112923), ormatek (93965), tvoydom (99272) (`tools/scout/rules/hall-roles.json`); спальни — они же и ещё
  114667 (mnogomebeli) и 114082 (divanboss) (`tools/scout/rules/bedroom-roles.json`, с 14.10).
- Выкладка мешей и цель «10 на роль» — по полосе слота (`tools/scout/demo_band.py`); конверт ленты — ширины по роли в см (`tools/scout/rules/demo-swap.json:room_fit_envelope_cm`, например столик 70–132,
  диван 144–198; `demo_swap_pool.fits` пропускает при `lo ≤ w ≤ hi`) —
  только «все размеры» за чипом; расширять выкладку до конверта нельзя (замер 07.11: +190 моделей / 788 МБ мелочи).
- **Роль ядра у соседа** — `tools/scout/demo_fill.py:neighbour_fill` (confusable_pairs + цвет получателя) вместо снижения порога одному
  стилю: без него один стиль без столика ломал общую расстановку всем шести (07.11).
- **Цвет гостиной на трёх ступенях** (T-25/2–4): сборка `compose2.pick2`, дозаполнение `demo_fill.fill_set`/`color_order`, ленты
  `demo_fill.lane_color` (forbidden снимает, discouraged — в хвост); замену по цвету брать той же высоты, иначе выпадает из расстановки.

## Стыки этапов (ADR-0272)
Пороги — `tools/scout/rules/pipeline-map.json`, расчёт — `tools/scout/pipeline_map.py`, страница `/test/pipeline/`; тревога при смене состояния, напоминание жёлтый/72 ч, красный/24 ч.

## Дополнено сводом недели (свод недели 06–12.11 по журналам, T-20261112-85)
- **Прихожая — комплекты из модулей** (T-71, 06.11): товар роли «прихожая» с признаками комплекта (`kits` в
  `tools/scout/rules/hall-roles.json`: `name_re` «модульн|комплект|\bнабор\b|\bстенк» (границы слов) или ≥2 модуля «Серия-N» в параметрах;
  `tools/scout/hall_catalog.py:kit_of`) получает `footprint_ok=false` — идёт только по фото, меш и спрос не нужны. Правило общее, не по SKU.
- **Прихожая — типоразмеры слотов** (T-90, 06.11): у слотов обувница/банкетка/консоль `sizes` `{id, ideal}`
  (`tools/scout/compose_common.py:slot_sizes`, `tools/scout/compose_hall.py:fit_size`); допуск −20…+10 % — внутри типоразмера,
  в запись набора идёт типоразмер товара, суд `check_bank` проверяет по нему же. Квота мешей прихожей от этого 34 → 54.
- **Прихожая — распашной шкаф** (T-10/2, 07.11): роль «шкаф» в прихожей — габарит `min` w80 d40 h150, `max` w200 d66
  (`hall-roles.json`, проверка `max` — `tools/scout/room_catalog.py:role_guard`); у спальни `max` нет. Квота «купе + распашной» + модуль «прихожая» общая (11 на стиль: 8 + 3, `tools/scout/rules/demo-swap.json` → `rooms.hall.roles`).
- **«В стиле» — одно правило** (T-90): `tools/scout/room_profile.py:in_style` — балл ≥ `in_style_min` (6,6; «голодным» парам пула замен — 6,0, `demo-swap.json:hungry_style`), `universal` не засчитывается;
  им пользуются `style_score.py` и `compose_bedroom.py` (раньше скорер брал 6,5 или `universal`).
- **Годность модели спальни** (T-51/T-70/T-93, 06.11): одно правило `tools/scout/room_bindings.py:usable` (режимы `strict` | `orient`; `BEDROOM_MESH_GATE=0` — выключить сторож — обрабатывает только `flat215_demo.py`),
  его зовут сторож витрины и адаптер банка (банк не импортирует тяжёлый `flat215_demo`). Переключатель `BEDROOM_MESH_GATE`
  (`tools/scout/flat215_demo.py:BEDROOM_MESH_GATE_ENV`, по умолчанию `orient`: привязка `ready` или заблокированная только по `orientation_*`,
  каждая такая — `WARN:bedroom_orient_unresolved`); неизвестное значение — отказ. Для банка режим — `rooms.<комната>.mesh_gate`.
- **Запасной ковёр стиля** (T-11/2, 07.11): если у стиля НЕТ ни одного своего ковра — нейтральный «универсальный»
  (`tools/scout/demo_swap_pool.py:universal_rugs`, правила `rug_universal` в `tools/scout/rules/demo-swap.json`: серый/бежевый/белый/
  кремовый/молочный, однотонный); общая функция для дозаполнения (`demo_fill.RUG_SQL`) и ленты (`rug_sql`). Стили со своими коврами не меняются.
- **Таймаут ракурсов** (T-47, 07.11): `flat215_demo.demo_cams` ловит `TimeoutExpired` (300 с) — `WARN:demo_cams … таймаут`, сборка идёт
  дальше, у вариантов нет `v.cams`, ракурс считает страница (`tools/scout/flat215_demo.py`, блок `except subprocess.TimeoutExpired`).
  Причина замедления 07.11 — `camPairAll` на каждый стиль при промахе «двух концов» (112 → 259 с).
- **Сторож изголовья — внутри блока комнат** (T-20/3–4, 10.11): шаг `orient_bed_guard` в `tools/scout/refresh_daily.sh` стоит под
  `[ -n "$rooms_on" ]` перед `mesh_color_guard` и `room_bindings`; вне блока при выключенных комнатах он рвал цепочку писателя банка
  (ловит `tools/scout/tests_refresh_order.py`).
- **Источники каталога комнат** — только divan.ru, tvoydom.ru, ormatek.com; новые магазины и фиды не ищем (владелец 06.11, TG 262).
