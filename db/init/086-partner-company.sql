-- Партнёр = компания + несколько пользователей (Z139, п. 3; владелец TG 5708, ❓353). Идемпотентно (`if not exists`), данные не удаляются.
--  1) реквизиты компании для счёта и УПД: к уже имеющимся `legal_name` / `inn` / `kpp` (075) добавляются ОГРН (13 цифр — организация, 15 — ИП) и юридический адрес;
--  2) сотрудники (`partner_staff`, 071/073): имя для списка («Анна К.») и время последнего входа.
-- Откат (только руками, после pg_dump):
--   alter table partners drop column if exists ogrn, drop column if exists address;
--   alter table partner_staff drop column if exists name, drop column if exists last_login_at;

alter table partners add column if not exists ogrn text check (ogrn is null or ogrn ~ '^([0-9]{13}|[0-9]{15})$');
alter table partners add column if not exists address text check (address is null or char_length(address) between 5 and 300);

alter table partner_staff add column if not exists name text check (name is null or char_length(name) between 1 and 60);
alter table partner_staff add column if not exists last_login_at timestamptz;
