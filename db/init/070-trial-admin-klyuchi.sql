-- Ссылки и IP для админа (T-20261223-admin-klyuchi, план `remlab-logs/T-20261223-admin-klyuchi/plan.md` пп. 1 и 3; владелец ✅336/✅337).
-- 1. `trial_jobs.edit_key_enc` — ключ правки агента, ЗАШИФРОВАННЫЙ (AES-256-GCM, `lib/trial/key-box.ts`; секрет `TRIAL_KEY_SECRET` — только в env службы).
--    Пишется при загрузке, только если секрет задан; иначе null — как было. Проверка ссылки агента по-прежнему по `edit_key_hash`.
--    Уходит вместе с результатом (уборка ставит null у надгробия `expired`, `lib/trial/retention.ts`).
-- 2. `trial_access_log` — журнал доступа: загрузка и «Подтвердить планировку» (IP, браузер, время, номер задания) — только при `TRIAL_ACCESS_LOG=1`;
--    просмотр ссылки агента админом (`key_view`) — всегда. Живёт дольше задания (задание — около 30 дней), поэтому без внешнего ключа на `trial_jobs`;
--    срок — 365 дней (`TRIAL_ACCESS_LOG_DAYS`), чистит суточная уборка.
-- Колонка и таблица пустые, пока выключатели выключены, — применять можно заранее. Данных не удаляет. Перед применением на проде — pg_dump `trial_jobs`.
-- Откат (только руками, после pg_dump):
--   drop table if exists trial_access_log; alter table trial_jobs drop column if exists edit_key_enc;

alter table trial_jobs add column if not exists edit_key_enc text;

create table if not exists trial_access_log (
  id bigserial primary key,
  job_id text not null,
  event text not null check (event in ('upload', 'confirm', 'key_view')),
  ip text,
  user_agent text,
  at timestamptz not null default now()
);
create index if not exists trial_access_log_job_idx on trial_access_log (job_id, at);
create index if not exists trial_access_log_at_idx on trial_access_log (at);
create index if not exists trial_access_log_ip_idx on trial_access_log (ip text_pattern_ops);
