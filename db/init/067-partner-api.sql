-- API партнёров, ступень 1 (план `.memory_bank/plans/partner-api-01.md` v4, TG 4793–4851): карточка партнёра, журнал лимита генераций,
-- ключ API с правом (scope), задание /try от партнёра. Остаток лимита = сумма журнала — ни одного «счётчика в поле» (раздел «Лимит — как считается»).
-- Бесплатного срока нет (TG 4851): пополнения только «тест» и «оплачено».

create table if not exists partners (
  id text primary key check (id ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
  name text not null,
  -- тест (по умолчанию 10 генераций) → боевой: переключает только админ (владелец)
  mode text not null default 'test' check (mode in ('test', 'live')),
  -- online — первый приоритет (наравне с людьми /try), queue — второй (TG 4813)
  speed text not null default 'online' check (speed in ('online', 'queue')),
  email text,
  domains text[] not null default '{}',
  stopped boolean not null default false,
  created_at timestamptz not null default now()
);

-- старые ключи страницы отчёта застройщика — только `report`; ключ API — `api`
alter table partner_keys add column if not exists scopes text[] not null default '{report}';

create table if not exists partner_limit_ledger (
  id bigserial primary key,
  partner_id text not null references partners (id),
  -- test/paid — пополнение (+N); reserve — резерв при приёме (−1); charge — списание резерва, когда планировка получилась (0);
  -- refund — возврат резерва: «не план» (решает Gemini, TG 4851 ❓306) или наш сбой (+1). На задание — ровно один charge или refund.
  kind text not null check (kind in ('test', 'paid', 'reserve', 'charge', 'refund')),
  qty integer not null,
  price_rub numeric(10, 2),
  job_id text,
  note text,
  created_at timestamptz not null default now(),
  check ((kind in ('test', 'paid') and qty > 0 and job_id is null)
      or (kind = 'reserve' and qty = -1 and job_id is not null)
      or (kind = 'charge' and qty = 0 and job_id is not null)
      or (kind = 'refund' and qty = 1 and job_id is not null))
);
create index if not exists partner_limit_ledger_partner_idx on partner_limit_ledger (partner_id, created_at);
create unique index if not exists partner_limit_ledger_reserve_uq on partner_limit_ledger (job_id) where kind = 'reserve';
create unique index if not exists partner_limit_ledger_settle_uq on partner_limit_ledger (job_id) where kind in ('charge', 'refund');

-- задание от партнёра: чей, его номер (непрозрачный externalRef) и режим, снятый с карточки при приёме
alter table trial_jobs add column if not exists partner_id text;
alter table trial_jobs add column if not exists partner_ref text;
alter table trial_jobs add column if not exists partner_speed text;
create unique index if not exists trial_jobs_partner_ref_uq on trial_jobs (partner_id, partner_ref) where partner_id is not null;
