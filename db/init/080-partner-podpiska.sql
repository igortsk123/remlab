-- Подписка крупной компании (Z134, Приложение № 2 к договору; слово владельца TG 5589/5594): регулярный счёт на Пакет постоянного объёма.
-- Подписка — удобство клиента, а не обязательство: статус только «действует» / «отменена» (по заявке клиента); неоплата ничего не меняет, автопаузы нет.
--   partners.contract_no/contract_date      — номер и дата договора (для назначения платежа и «Основания» в счёте); `if not exists`: ту же пару ставит и 079;
--   partner_subscriptions                   — подписка: объём в месяц, число выставления 1–28, месяц первого счёта, почта для счетов, оператор и ID ЭДО;
--   partner_subscription_changes            — журнал изменений и отмен: что и с какого месяца действует (заявка за 5 рабочих дней — с ближайшего счёта);
--   partner_sub_invoices                    — ежемесячные счета (один на подписку и месяц — повторный запуск таймера второй не создаст), готовый PDF, оплачено, зачислено;
--   partner_advance                         — аванс (деньги сверх счёта) в копейках: «внесён» плюс, «зачтён в счёт» и «возвращён» минус;
--   partner_bank_payments                   — платежи из выписки банка (1С): ключ — номер и дата платёжного поручения плюс ИНН; повтор выписки ничего не зачтёт дважды.
-- Только добавление, данные не меняются; повтор безопасен. Откат: drop этих пяти таблиц и двух колонок partners.
alter table partners add column if not exists contract_no text;
alter table partners add column if not exists contract_date date;

create table if not exists partner_subscriptions (
  id            bigserial primary key,
  partner_id    text not null references partners (id),
  qty           integer not null check (qty > 0),
  day           smallint not null check (day between 1 and 28),
  first_month   date not null check (extract(day from first_month) = 1),
  invoice_email text not null,
  edo_operator  text,
  edo_id        text,
  status        text not null default 'active' check (status in ('active', 'cancelled')),
  source        text not null default 'cabinet' check (source in ('cabinet', 'admin', 'email')),
  staff_id      bigint references partner_staff (id),
  requested_at  timestamptz not null default now(),
  confirmed_at  timestamptz,
  cancelled_from date
);
-- у партнёра одна действующая подписка
create unique index if not exists partner_subscriptions_live_uq on partner_subscriptions (partner_id) where status = 'active';

create table if not exists partner_subscription_changes (
  id              bigserial primary key,
  subscription_id bigint not null references partner_subscriptions (id),
  requested_at    timestamptz not null default now(),
  -- с какого месяца счетов действует (первое число месяца счёта)
  from_month      date not null check (extract(day from from_month) = 1),
  qty             integer check (qty is null or qty > 0),
  day             smallint check (day is null or day between 1 and 28),
  invoice_email   text,
  cancel          boolean not null default false,
  source          text not null default 'cabinet' check (source in ('cabinet', 'admin', 'email')),
  staff_id        bigint references partner_staff (id)
);
create index if not exists partner_subscription_changes_sub_idx on partner_subscription_changes (subscription_id, from_month, id);

create table if not exists partner_sub_invoices (
  id              bigserial primary key,
  subscription_id bigint not null references partner_subscriptions (id),
  partner_id      text not null references partners (id),
  month           date not null check (extract(day from month) = 1),
  qty             integer not null check (qty > 0),
  unit_rub        integer not null check (unit_rub > 0),
  gross_kop       bigint not null check (gross_kop > 0),
  advance_kop     bigint not null default 0 check (advance_kop >= 0),
  sum_kop         bigint not null check (sum_kop >= 0),
  invoice_no      text not null,
  invoice_date    date not null,
  purpose         text not null,
  invoice_pdf     bytea,
  status          text not null default 'open' check (status in ('open', 'paid')),
  paid_kop        bigint not null default 0 check (paid_kop >= 0),
  credited_qty    integer not null default 0 check (credited_qty >= 0),
  ledger_id       bigint,
  paid_at         timestamptz,
  -- письмо со счётом ушло (пусто — таймер повторит в течение 3 суток)
  mailed_at       timestamptz,
  created_at      timestamptz not null default now(),
  unique (subscription_id, month)
);
create unique index if not exists partner_sub_invoices_no_uq on partner_sub_invoices (invoice_no);
create index if not exists partner_sub_invoices_open_idx on partner_sub_invoices (partner_id, status);

create table if not exists partner_bank_payments (
  id          bigserial primary key,
  doc_no      text not null,
  doc_date    date not null,
  payer_inn   text not null default '',
  payer_name  text,
  amount_kop  bigint not null check (amount_kop > 0),
  purpose     text not null default '',
  status      text not null default 'unmatched' check (status in ('matched', 'waiting', 'unmatched')),
  partner_id  text references partners (id),
  invoice_id  bigint references partner_sub_invoices (id),
  how         text check (how in ('number', 'code', 'inn', 'manual')),
  note        text,
  created_at  timestamptz not null default now(),
  unique (doc_no, doc_date, payer_inn)
);
create index if not exists partner_bank_payments_status_idx on partner_bank_payments (status, id);

create table if not exists partner_advance (
  id          bigserial primary key,
  partner_id  text not null references partners (id),
  kind        text not null check (kind in ('in', 'used', 'refund')),
  amount_kop  bigint not null check (amount_kop <> 0),
  invoice_id  bigint references partner_sub_invoices (id),
  payment_id  bigint references partner_bank_payments (id),
  note        text,
  created_at  timestamptz not null default now(),
  check ((kind = 'in' and amount_kop > 0) or (kind in ('used', 'refund') and amount_kop < 0))
);
create index if not exists partner_advance_partner_idx on partner_advance (partner_id, id);
