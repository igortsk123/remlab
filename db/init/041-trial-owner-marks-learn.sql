-- Комментарий владельца «для обучения» на странице итога /try (Э4, план try-skvoznoy-02, срез С1; владелец TG 2002/2003/2034): третье значение
-- `trial_owner_marks.mark` — `learn`. Строка идёт тем же путём, что «можно строить» / «нужна правка»: воркер DEV → журнал владельца
-- (`tools/floorplan/owner_marks.py`) → напоминание в Telegram; разбор — отдельным агентом.
-- Выкладывать ОДНИМ разом с `contracts/trial.ts:trialMarkKind` (разведка С1 п.3): база с `learn` при старом контракте роняет выдачу отметок
-- воркеру целиком (`trialMarkRow.parse`), контракт с `learn` при старой базе — отказ вставки (CHECK).
-- Перед применением на проде — pg_dump (`pg_dump -t trial_owner_marks`). Повтор безвреден (снять и поставить то же условие).
-- Откат (только руками, после pg_dump; строки `learn` сперва убрать или перевести, иначе условие не встанет):
--   alter table trial_owner_marks drop constraint if exists trial_owner_marks_mark_check;
--   alter table trial_owner_marks add constraint trial_owner_marks_mark_check check (mark in ('build', 'fix'));

alter table trial_owner_marks drop constraint if exists trial_owner_marks_mark_check;
alter table trial_owner_marks add constraint trial_owner_marks_mark_check check (mark in ('build', 'fix', 'learn'));
