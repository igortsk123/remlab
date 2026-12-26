-- Вход «Админ» по телефону (Z144, владелец TG 5762): код из Телеграм-бота или постоянный код из 6 цифр, как в кабинете партнёра (073).
-- Кто может войти — список телефонов службы (`ADMIN_PHONES`), в базе их нет. Здесь только разовые коды из бота: подпись (HMAC), срок 10 минут, один раз.
-- Счёт неверных попыток — общая таблица `lk_login_fails` (080) с метками `a:`/`q:` (у кабинета партнёра `s:`/`p:`), чтобы счётчики входов не пересекались.
-- Идемпотентно (`if not exists`).
create table if not exists admin_login_codes (
  id bigserial primary key,
  who text not null,                       -- `a:<хеш телефона>`: сам телефон в базе не лежит
  code_hash text not null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz
);
create index if not exists admin_login_codes_who_idx on admin_login_codes (who, created_at desc);
