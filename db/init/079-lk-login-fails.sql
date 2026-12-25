-- Счёт неверных попыток входа в кабинет — по ПАРЕ «кто + адрес клиента», а не по человеку (дыра 5 проверки API r11, Z130).
-- Раньше пять неверных кодов от кого угодно закрывали вход самому партнёру на 15 минут (`partner_staff.login_fails` / `locked_until`): знающий телефон держал его закрытым.
-- Теперь закрывается пара: чужой адрес закрывает вход только себе. Строки:
--   who     — `s:<id сотрудника>` (настоящий телефон) или `p:<хеш телефона>` (такого телефона в кабинете нет): по ответам не видно, кто настоящий;
--   ip_hash — хеш адреса клиента (сам адрес не хранится); `*` — общий потолок на сотрудника (kind = 'day');
--   kind    — `perm` (постоянный код), `tg` (код из бота) — счётчики раздельные: верный код из бота входит, когда постоянный закрыт; `day` — потолок за сутки.
-- Столбцы `partner_staff.login_fails` / `locked_until` остаются (идемпотентные миграции не удаляют), но вход их больше не читает.
-- Идемпотентно (`if not exists`).
create table if not exists lk_login_fails (
  who text not null,
  ip_hash text not null,
  kind text not null check (kind in ('perm', 'tg', 'day')),
  fails int not null default 0,
  locked_until timestamptz,
  window_start timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (who, ip_hash, kind)
);
create index if not exists lk_login_fails_updated_idx on lk_login_fails (updated_at);
