-- /try «второй проход» (T-20261205-27; владелец TG 5491/5492): в списке шагов экрана ожидания — «Проверяю» (стадия `verify`) и «Не получилось. Рисую 3D повторно» (стадия `redraw`).
-- Две новые стадии задания между `repair` и `export` (= contracts/trial.ts:trialStage, tools/floorplan/worker.py:STAGES). Воркер ставит их ТОЛЬКО при включённом
-- tools/scout/rules/try-vtoroj-prohod.json (сейчас выкл) — до включения строк с этими стадиями нет.
-- Только расширение списка. Файл применяется на КАЖДОМ деплое — идемпотентно. Перед первым применением на проде — pg_dump (директор).
-- Откат (только руками, после pg_dump и когда нет строк со стадиями verify/redraw):
--   alter table trial_jobs drop constraint if exists trial_jobs_stage_chk;
--   alter table trial_jobs add constraint trial_jobs_stage_chk check (stage in ('queued', 'raster', 'labels', 'walls', 'repair', 'export', 'done'));

alter table trial_jobs drop constraint if exists trial_jobs_stage_chk;
alter table trial_jobs add constraint trial_jobs_stage_chk check (stage in ('queued', 'raster', 'labels', 'walls', 'repair', 'verify', 'redraw', 'export', 'done'));
