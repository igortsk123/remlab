-- /try С1 (план try-skvoznoy-02, Э2 + «Запись шагов»; владелец TG 1961/2034): таблица комнат ЖДЁТ «Далее» человека и номер записи шагов задания.
--   komnaty_state  — null (обычное задание) | 'wait' (воркер прислал таблицу, задание ждёт «Далее»: не берётся воркером, не «зависшее», не в счёте
--                    очереди) | 'go' (человек нажал «Далее» — задание снова в очереди, воркер строит план с правками);
--   komnaty        — документ экрана Э2 (`contracts/trial.ts:trialKomnatyDoc`, ≤ 256 КБ), от воркера;
--   komnaty_pravki — журнал правок руками [{stroka, pole, bylo, stalo, vremya}] с «Далее» (пусто — ничего не меняли);
--   komnaty_at     — когда таблица пришла (сколько ждёт);
--   trace_run_id / trace_seq — прогон `generation_runs` (pipeline_id try-etazhi) этого задания; seq — номер для /trace и страницы Э4 (`traceRunId`).
-- Только добавления. Файл применяется на КАЖДОМ деплое — идемпотентно. Перед первым применением на проде — pg_dump (директор).
-- Откат (только руками, после pg_dump):
--   alter table trial_jobs drop constraint if exists trial_jobs_komnaty_state_chk;
--   alter table trial_jobs drop column if exists komnaty_state, drop column if exists komnaty, drop column if exists komnaty_pravki,
--     drop column if exists komnaty_at, drop column if exists trace_run_id, drop column if exists trace_seq;

alter table trial_jobs add column if not exists komnaty_state text;
alter table trial_jobs add column if not exists komnaty jsonb;
alter table trial_jobs add column if not exists komnaty_pravki jsonb;
alter table trial_jobs add column if not exists komnaty_at timestamptz;
alter table trial_jobs add column if not exists trace_run_id text;
alter table trial_jobs add column if not exists trace_seq integer;
alter table trial_jobs drop constraint if exists trial_jobs_komnaty_state_chk;
alter table trial_jobs add constraint trial_jobs_komnaty_state_chk check (komnaty_state is null or komnaty_state in ('wait', 'go'));
