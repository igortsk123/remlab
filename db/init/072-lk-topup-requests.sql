-- Заявки партнёра на пополнение пакета (кабинет → «Лимит» → «Пополнить пакет», кадры 4г/4д; решение владельца 23.12: «Пополнить пакет» = заявка админу с расчётом).
-- Заявка ничего не списывает и не добавляет: размер пакета ставит администратор в «Партнёры → Пакет». Открытая заявка у партнёра одна:
-- новая заменяет прежнюю (двойной клик — одна заявка). Админ пополнил пакет — заявка закрывается (`done`).
create table if not exists partner_topup_requests (
  id          bigserial primary key,
  partner_id  text not null references partners (id),
  staff_id    bigint references partner_staff (id),
  qty         integer not null check (qty > 0),
  unit_rub    integer not null check (unit_rub > 0),
  sum_rub     integer not null check (sum_rub > 0),
  status      text not null default 'open' check (status in ('open', 'done')),
  created_at  timestamptz not null default now(),
  closed_at   timestamptz
);
create unique index if not exists partner_topup_requests_open_uq on partner_topup_requests (partner_id) where status = 'open';
