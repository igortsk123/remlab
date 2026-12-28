-- Z177, зона З (аналитика: компания → агент → генерация → покупатель → магазин; контракт `T-20261228-z177/kontrakt-z.md`).
-- Только то, чего нет в других таблицах: публикация и снятие ссылки, действия покупателя, товары, переходы в магазин, отказы без задания,
-- рендеры, доступ. Стадии, подтверждение и деньги НЕ дублируем — их выводят запросы из `trial_jobs`, `trial_rebuilds`, `partner_limit_ledger`.
-- Покупатель анонимный: ни IP, ни User-Agent, ни имён; `sid` — случайный номер визита из sessionStorage вкладки; `device` — класс (телефон/планшет/ПК).
-- Сроки (владелец, решения волны 1): сырые события 365 дней, дневная сводка 730 (`lib/usage/retention.ts:purgeUsage`).
-- Идемпотентна (`if not exists`), данных не удаляет. Откат (только руками): drop view if exists usage_money_v; drop table if exists usage_daily; drop table if exists usage_events;

create table if not exists usage_events (
  id bigserial primary key,
  at timestamptz not null default now(),
  event text not null,
  partner_id text,                -- компания; null — задание без компании (обычный /try)
  staff_id integer,               -- автор действия (`partner_staff.id`); у покупателя null
  channel text,                   -- lk / try / api / buyer / system
  job_id text,                    -- `trial_jobs.id` без внешнего ключа: задание становится «надгробием», события живут дольше
  sid text,                       -- номер визита покупателя
  room_key text,
  item_id text,                   -- id товара каталога, не название
  device text,
  meta jsonb not null default '{}'::jsonb,   -- закрытые поля события (`lib/usage/events.ts`), лишнее отсекает zod
  dedup text,                     -- защита от дублей: уникален, когда задан
  is_test boolean not null default false,    -- копия признака «тест» задания на момент записи
  constraint usage_events_event_chk check (event ~ '^[a-z0-9_]+(\.[a-z0-9_]+)+$'),
  constraint usage_events_channel_chk check (channel is null or channel in ('lk', 'try', 'api', 'buyer', 'system')),
  constraint usage_events_device_chk check (device is null or device in ('mobile', 'tablet', 'desktop')),
  constraint usage_events_sid_chk check (sid is null or sid ~ '^[A-Za-z0-9_-]{8,24}$'),
  constraint usage_events_meta_len check (pg_column_size(meta) <= 2048)
);
create index if not exists usage_events_partner_idx on usage_events (partner_id, at);
create index if not exists usage_events_job_idx on usage_events (job_id, at);
create index if not exists usage_events_event_idx on usage_events (event, at);
create index if not exists usage_events_staff_idx on usage_events (staff_id, at) where staff_id is not null;
create unique index if not exists usage_events_dedup_uq on usage_events (dedup) where dedup is not null;

-- Сводка по дням (график 14 дней, быстрые экраны). Пишется в той же транзакции, что и строка события; пульс покупателя в неё не входит.
-- Пустые значения — '' и 0, чтобы входили в первичный ключ.
create table if not exists usage_daily (
  day date not null,
  partner_id text not null default '',
  staff_id integer not null default 0,
  channel text not null default '',
  event text not null,
  is_test boolean not null default false,
  n integer not null default 0,
  primary key (day, partner_id, staff_id, channel, event, is_test)
);

-- Деньги по заданию из журнала лимита (единственный источник денег): сколько резервов, расчётов и возвратов. На одно задание должно быть ровно
-- один резерв и не больше одного расчёта или возврата — контрольные запросы (`lib/usage/reconcile.ts`) ищут отклонения.
create or replace view usage_money_v as
select l.partner_id, l.job_id,
       (count(*) filter (where l.kind = 'reserve'))::int as reserves,
       (count(*) filter (where l.kind = 'charge'))::int as charges,
       (count(*) filter (where l.kind = 'refund'))::int as refunds,
       min(l.created_at) as first_at,
       max(l.created_at) as last_at
  from partner_limit_ledger l
 where l.job_id is not null
 group by l.partner_id, l.job_id;

-- Строка на задание: автор, канал, «тест», статус, сроки и деньги из журнала. Колонки зоны А (`created_by_staff_id`, `source_channel`) и ветки a3 (`is_test`)
-- читаются через to_jsonb: пока их нет, значения пустые, представление работает; появятся — без правки представления.
create or replace view usage_jobs_v as
select j.id as job_id, j.partner_id,
       (to_jsonb(j)->>'created_by_staff_id')::int as staff_id,
       to_jsonb(j)->>'source_channel' as channel,
       coalesce((to_jsonb(j)->>'is_test')::boolean, false) as is_test,
       j.status, j.error_code, j.created_at, j.finished_at, j.result_expires_at, j.partner_revoked_at, j.spent_usd, j.stages,
       coalesce(m.reserves, 0) as reserves, coalesce(m.charges, 0) as charges, coalesce(m.refunds, 0) as refunds
  from trial_jobs j
  left join usage_money_v m on m.job_id = j.id;
