-- /try «Готовим ваш тур» (T-try-taimer-2; владелец TG 2361/2362, директор router 29.11): ТОЧНАЯ пауза таймера у таблицы комнат.
-- `komnaty_at` (050) перезаписывается и когда таблица пришла, и при «Далее» — двух моментов по нему не восстановить. Два поля, каждое пишется ОДИН раз
-- и не перезаписывается (`coalesce(поле, now())`); вид задания отдаёт их как `komnaty.shownAt` / `komnaty.goAt`:
--   komnaty_shown_at — таблица пришла от воркера и отдаётся человеку (`acceptWorkerKomnaty`);
--   komnaty_go_at    — человек нажал «Далее» / «Подтвердить» (`goKomnaty`).
-- `komnaty_at` не трогается (по нему сутки до уборки, `lib/trial/retention.ts`). У заданий, созданных до этого файла, поля null — страница считает
-- паузу по запасному пути (метка страницы, стадии `stages`).
-- Только добавления. Файл применяется на КАЖДОМ деплое — идемпотентно. Перед первым применением на проде — pg_dump (директор).
-- Откат (только руками, после pg_dump):
--   alter table trial_jobs drop column if exists komnaty_shown_at, drop column if exists komnaty_go_at;

alter table trial_jobs add column if not exists komnaty_shown_at timestamptz;
alter table trial_jobs add column if not exists komnaty_go_at timestamptz;
