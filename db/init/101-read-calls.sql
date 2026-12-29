-- Z195-Э2 (план vyzyvalshchik-01, Астра § 4 п. 4–8): общий учёт вызовов чтения на сервере — кто вызвал, какое задание, подписка или API, длительность, итог.
-- Один счёт переходов на API по заданию считает СЕРВЕР (`lib/trial/read-calls.ts`, под замком задания), а не локальный журнал воркера: параллельные чтения комнат и два воркера счёт не обходят.
-- События вызова: api_chosen (выбран API) → request_sent (запрос ушёл) → answer_received (ответ пришёл) → spend_confirmed (расход подтверждён); plus lease_lost, call_failed.
-- Деньги/ключи не хранит: сумма — как её сообщил воркер (журнал трат Э4 остаётся источником расчёта).

create table if not exists read_calls (
  id text primary key check (length(id) between 1 and 64),
  job_id text not null references trial_jobs (id) on delete cascade,
  worker_id text not null default '',
  attempt integer not null default 0,
  lease_token text not null default '',
  -- отпечаток запроса (хеш входа): один открытый платный вызов на задание и отпечаток; разные запросы (комнаты) идут параллельно
  key text not null default '',
  phase text not null default '',
  path text not null check (path in ('api', 'subscription')),
  reason text not null default '',
  -- переход на API из-за нехватки учётки подписки (TRIAL_OPUS_AVTO): под потолком «≤2 на задание» (queue — 1); рубильник владельца — false, потолком не ограничен
  transition boolean not null default false,
  -- chosen → sent → answered → settled | failed; void — запрос не уходил (не успеваем, нет ключа): в счёт не входит; lost — не закрыт за срок: в счёте остаётся
  state text not null default 'chosen' check (state in ('chosen', 'sent', 'answered', 'settled', 'failed', 'void', 'lost')),
  error_code text,
  tokens_in integer,
  tokens_out integer,
  usd numeric(10, 4),
  duration_ms integer,
  lease_lost boolean not null default false,
  opened_at timestamptz not null default now(),
  closed_at timestamptz
);
create index if not exists read_calls_job_idx on read_calls (job_id, opened_at);
create index if not exists read_calls_open_idx on read_calls (job_id) where state in ('chosen', 'sent', 'answered');

create table if not exists read_call_events (
  id bigserial primary key,
  call_id text not null references read_calls (id) on delete cascade,
  kind text not null check (kind in ('api_chosen', 'request_sent', 'answer_received', 'spend_confirmed', 'call_failed', 'call_void', 'lease_lost')),
  at timestamptz not null default now(),
  detail jsonb
);
create index if not exists read_call_events_call_idx on read_call_events (call_id, at, id);
