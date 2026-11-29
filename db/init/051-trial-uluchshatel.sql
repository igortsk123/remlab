-- /try С3 «улучшатель плохих фото» (план try-uluchshatel-01, совет 93; владелец TG 2137; директор router 29.11 — третье поле uluchsh_why).
-- Шаг воркера DEV (`tools/floorplan/try_uluchshatel.py`) на листе «плохой» по проверке листа OpenCV: перерисовка A8 агентом → PNG → картинка
-- `<id>.uluchsh.webp` на томе рядом с файлом задания. Кладёт `POST /api/trial/worker/<id>/uluchsh`; отдаётся ТОЛЬКО владельцу по ключу `o`
-- (`app/api/trial/[id]/uluchsh/*`); уходит вместе с результатом (`lib/trial/retention.ts`).
--   uluchsh_state — wait (идёт) · ok (готово) · fail (не вышло) · off (лист плохой, выключатель TRIAL_ULUCHSH выкл); null — шага не было (лист не плохой)
--   uluchsh_why   — причина «не вышло»: chertezh (проверка чертежа) · oshibka (сбой) · potolok (суточный потолок) · limit (лимит подписки) · vremya (чтение не дождалось 3 мин)
--   uluchsh_path  — имя картинки на томе (как preview_path, 033)
-- Только добавляет колонки и проверки. Файл применяется на КАЖДОМ деплое — идемпотентно.
-- Перед применением на проде — pg_dump. Откат (только руками, после pg_dump; файлы `*.uluchsh.webp` затем снимет уборка сирот):
--   alter table trial_jobs drop constraint if exists trial_jobs_uluchsh_state_chk;
--   alter table trial_jobs drop constraint if exists trial_jobs_uluchsh_why_chk;
--   alter table trial_jobs drop constraint if exists trial_jobs_uluchsh_path_chk;
--   alter table trial_jobs drop column if exists uluchsh_state, drop column if exists uluchsh_why, drop column if exists uluchsh_path;

alter table trial_jobs add column if not exists uluchsh_state text;
alter table trial_jobs add column if not exists uluchsh_why text;
alter table trial_jobs add column if not exists uluchsh_path text;
alter table trial_jobs drop constraint if exists trial_jobs_uluchsh_state_chk;
alter table trial_jobs add constraint trial_jobs_uluchsh_state_chk
  check (uluchsh_state is null or uluchsh_state in ('wait', 'ok', 'fail', 'off'));
alter table trial_jobs drop constraint if exists trial_jobs_uluchsh_why_chk;
alter table trial_jobs add constraint trial_jobs_uluchsh_why_chk
  check (uluchsh_why is null or uluchsh_why in ('chertezh', 'oshibka', 'potolok', 'limit', 'vremya'));
alter table trial_jobs drop constraint if exists trial_jobs_uluchsh_path_chk;
alter table trial_jobs add constraint trial_jobs_uluchsh_path_chk
  check (uluchsh_path is null or uluchsh_path ~ '^[A-Za-z0-9_-]{22}\.uluchsh\.webp$');
