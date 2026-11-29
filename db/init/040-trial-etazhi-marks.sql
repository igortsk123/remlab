-- Самопроверка владельца на /try, чтение путём Этажей (T-try-etazhi-1, ADR-0498; владелец TG 4214/4216/4233):
-- * `trial_owner_marks` — отметка владельца к заданию: «можно строить» (`build`) / «нужна правка» (`fix`) + комментарий. Каждая отметка — НОВАЯ строка
--   (владелец передумал — последняя по времени главная, прежние остаются). Поля читателя (`sheet_sha`, `reader`, `snapshot`, `snapshot_sha`,
--   `verdict`, `rules`) берутся с сервера из результата задания (`result.etazhi`), а не из тела запроса: владелец не может записать чужие.
--   `synced_at` — строка ушла в журнал владельца на DEV (`tools/floorplan/owner_marks.py`): воркер забирает несинхронизированные
--   (`GET /api/trial/worker/marks`) и подтверждает (`POST …/marks`). Повтор безвреден: журнал ищет номер отметки.
-- * `trial_workers.paused_reason` — почему воркер сам себя притормозил (последний опрос); страница задания по нему говорит «очередь занята,
--   результат позже» (потолок прогонов в сутки и страж недели читателя Этажей), а не «машина выключена».
-- Перед применением на проде — pg_dump (`pg_dump -t trial_owner_marks -t trial_workers`). Откат (только руками, после pg_dump; отметки пропадут,
-- журнал владельца на DEV их уже содержит):
--   drop table if exists trial_owner_marks; alter table trial_workers drop column if exists paused_reason;

create table if not exists trial_owner_marks (
  id           bigserial primary key,
  job_id       text not null,
  sheet_sha    text not null,
  reader       text not null,
  snapshot     text,
  snapshot_sha text,
  verdict      text,
  rules        jsonb not null default '[]'::jsonb,
  mark         text not null check (mark in ('build', 'fix')),
  comment      text not null default '',
  created_at   timestamptz not null default now(),
  synced_at    timestamptz
);

create index if not exists trial_owner_marks_job on trial_owner_marks (job_id, created_at desc);
create index if not exists trial_owner_marks_unsynced on trial_owner_marks (id) where synced_at is null;

alter table trial_workers add column if not exists paused_reason text;
