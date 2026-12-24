-- Вход в кабинет партнёра по телефону (владелец, TG 5225/5226, правка 1): код из Телеграм-бота или постоянный код из 6 цифр.
-- Заменяет вход по ссылке с почты (071): таблица lk_login_links остаётся как есть, но больше не используется; данные не удаляются.
-- Идемпотентно (`if not exists`).

-- Телефон партнёра для входа администратора кабинета: 11 цифр, 7XXXXXXXXXX. Почта остаётся — на неё идёт письмо «осталось 15 %».
alter table partners add column if not exists phone text;

-- Сотрудник входит по телефону; почта больше не обязательна (у вошедших раньше — осталась).
alter table partner_staff alter column email drop not null;
alter table partner_staff add column if not exists phone text;
create unique index if not exists partner_staff_phone_uq on partner_staff (phone) where phone is not null;

-- Постоянный код: в базе только подпись кода (HMAC на серверном ключе), сам код видит админ один раз при выдаче.
-- Неверные попытки по сотруднику (код из бота и постоянный — общий счётчик): 5 подряд — вход закрыт на 15 минут.
alter table partner_staff add column if not exists code_hash text;
alter table partner_staff add column if not exists code_set_at timestamptz;
alter table partner_staff add column if not exists login_fails int not null default 0;
alter table partner_staff add column if not exists locked_until timestamptz;

-- Кто какому телефону подключил бота: человек нажал Start в боте и поделился СВОИМ номером (бот сверяет, что контакт — его собственный).
create table if not exists lk_tg_contacts (
  phone text primary key,
  chat_id bigint not null,
  created_at timestamptz not null default now()
);

-- Одноразовые коды из бота: в базе подпись, срок 10 минут; живой код у сотрудника один — новый гасит прежние.
create table if not exists lk_login_codes (
  id bigserial primary key,
  staff_id bigint not null references partner_staff (id),
  code_hash text not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz
);
create index if not exists lk_login_codes_staff_idx on lk_login_codes (staff_id, created_at desc);
