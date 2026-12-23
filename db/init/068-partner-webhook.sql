-- API партнёров, П2 (план `.memory_bank/plans/partner-api-01.md` § «Ручки v1» п. 8, § «Ключи», § «Защита»): сообщения партнёру (вебхук).
-- Адрес и секрет — в карточке партнёра; секрет хранится ЗАШИФРОВАННЫМ ключом сервера (`PARTNER_SECRET_KEY`, `lib/partner-api/secret-box.ts`),
-- не хешем: им подписываем. Смена секрета — две версии на время перехода (`webhook_secret_prev_enc` до `webhook_secret_prev_until`).
alter table partners add column if not exists webhook_url text;
alter table partners add column if not exists webhook_secret_enc text;
alter table partners add column if not exists webhook_secret_prev_enc text;
alter table partners add column if not exists webhook_secret_prev_until timestamptz;

-- Очередь сообщений: ставится в той же транзакции, что расчёт задания (`lib/partner-api/settle.ts`), отправляет минутный таймер
-- (`/api/internal/signals/flush` → `lib/partner-api/webhook.ts`). `event_id` при повторе тот же — партнёр отбрасывает дубль (Standard Webhooks).
create table if not exists partner_webhook_outbox (
  id bigserial primary key,
  event_id text not null unique,
  partner_id text not null references partners (id),
  type text not null check (type in ('plan.ready', 'plan.failed', 'limit.low', 'limit.exhausted')),
  job_id text,
  payload jsonb not null,
  -- pending — ждёт отправки; sent — партнёр ответил 2xx; failed — повторы кончились или адрес негодный; no_url — у партнёра нет адреса
  status text not null default 'pending' check (status in ('pending', 'sent', 'failed', 'no_url')),
  attempts integer not null default 0,
  next_at timestamptz not null default now(),
  last_error text,
  sent_at timestamptz,
  created_at timestamptz not null default now()
);
create unique index if not exists partner_webhook_outbox_job_uq on partner_webhook_outbox (job_id, type) where job_id is not null;
create index if not exists partner_webhook_outbox_due_idx on partner_webhook_outbox (status, next_at);

-- Письма о лимите (15 % и ноль, `lib/partner-api/limit-mail.ts`): та же строка `limit.*`, своя отметка письма — письмо и вебхук идут независимо.
-- Строки итога (`plan.*`) писем не шлют: `mail_status` пуст.
alter table partner_webhook_outbox add column if not exists mail_status text check (mail_status in ('pending', 'sent', 'failed', 'no_email'));
alter table partner_webhook_outbox add column if not exists mail_attempts integer not null default 0;
alter table partner_webhook_outbox add column if not exists mail_next_at timestamptz not null default now();
create index if not exists partner_webhook_outbox_mail_idx on partner_webhook_outbox (mail_next_at) where mail_status = 'pending';
