-- Вход в кабинет партнёра по ссылке с почты (план T-20261223-lk-dizajn/plan-koda.md, шаг 1; решение директора по ❓33).
-- Идемпотентно (`if not exists`), данные не удаляются. Ключ API остаётся только для API партнёра — в кабинет по нему не входят.

-- Кто может входить в кабинет партнёра: почта, партнёр, роль, активен. Заводит владелец (почта партнёра в окне «Партнёры» = администратор;
-- строка создаётся при первом запросе ссылки), останавливает — тоже он. Одна почта — один кабинет.
create table if not exists partner_staff (
  id bigserial primary key,
  partner_id text not null references partners (id),
  email text not null,
  role text not null default 'admin' check (role in ('admin', 'accountant')),
  active boolean not null default true,
  created_at timestamptz not null default now()
);
create unique index if not exists partner_staff_email_uq on partner_staff (email);
create index if not exists partner_staff_partner_idx on partner_staff (partner_id);

-- Одноразовые ссылки входа: в базе только хеш (sha256 от самой ссылки), срок 15 минут, `used_at` — погашена.
create table if not exists lk_login_links (
  token_hash text primary key,
  staff_id bigint not null references partner_staff (id),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz
);
create index if not exists lk_login_links_staff_idx on lk_login_links (staff_id, created_at desc);
