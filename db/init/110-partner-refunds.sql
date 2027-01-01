-- Возврат остатка деньгами: запросы компании (Z4015, план Астры №963; спека `q44-maket/spec-vozvrat.md` § 1, § 2.5, § 4; решение c2 — возврат ручной, по запросу).
-- Здесь только схема: таблица запросов, её проверки, «один открытый запрос на компанию», ключ повтора и связь строк журнала лимита с запросом.
-- Расчёт суммы, подача, отзыв и переходы статусов — код (№964–967), не этот файл. Номер 110: 107 держим до решения Астры, 108 и 109 заняты соседними задачами.
--   partner_refund_requests           — один запрос = одна строка. Сумму, количество и пакеты (`pakety`, снимок) пишет сервер; реквизиты вводит компания.
--   partner_limit_ledger.refund_request_id — у строк `vozvrat` (снято по запросу) и `vozvrat_otmena` (вернули в тот же пакет) обязательно, у остальных видов пусто.
--                                        Сами виды и их форма — в `084-partner-srok.sql`: он пересоздаёт список видов на каждом деплое и остаётся одним местом правды.
-- Статусы (§ 4): podan (компания подала, остаток снят) → v_rabote (Админ взял) → otpravlen (деньги ушли: № и дата платёжки);
--   podan / v_rabote → otklonen (Админ, причина обязательна); podan → otozvan (компания, только до «В работе»). Открытыми считаются podan и v_rabote.
-- Реквизиты — данные компании, не секрет, но в логи приложения и трейс не пишутся (только номер запроса и последние 4 цифры счёта).
-- Файл применяется на КАЖДОМ деплое — идемпотентно: таблица и индексы `if not exists`, проверки журнала снимаются по имени и ставятся заново. Данных не меняет.
-- Откат (только руками, после pg_dump). Строки `vozvrat` / `vozvrat_otmena` НЕ удалять: за снятое могли уже отправить деньги — удаление вернёт планировки даром.
-- Они переводятся в `adjust` с той же qty и причиной (третья строка), остаток не меняется. Порядок важен: пока стоит vozvrat_ok, `adjust` с запросом не записать.
--   alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_vozvrat_ok;
--   alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_refund_request_fk;
--   update partner_limit_ledger set kind = 'adjust', note = 'возврат остатка, запрос № ' || refund_request_id where kind in ('vozvrat', 'vozvrat_otmena');
--   alter table partner_limit_ledger drop column if exists refund_request_id;
--   drop table if exists partner_refund_requests;
--   затем убрать этот файл из db/init (иначе следующий деплой поставит всё обратно), в 084 убрать виды vozvrat / vozvrat_otmena из обоих списков и применить 084.

create table if not exists partner_refund_requests (
  id             bigserial primary key,
  partner_id     text not null references partners (id),          -- без cascade: запрос о деньгах вместе с компанией не исчезает
  staff_id       bigint references partner_staff (id),            -- кто из сотрудников подал (как в partner_topup_requests)
  idem_key       text check (idem_key is null or char_length(idem_key) between 8 and 100),  -- ключ повтора из формы: второе нажатие вернёт тот же запрос
  rezhim         text not null check (rezhim in ('ves', 'chast')), -- «Весь остаток» / «Часть»
  zaprosheno_rub integer check (zaprosheno_rub > 0),              -- что ввела компания (только при «Части»)
  qty            integer not null check (qty > 0),                -- сколько планировок снято (считает сервер)
  sum_rub        integer not null check (sum_rub > 0),            -- сумма к возврату = Σ qty × цена пакета (считает сервер)
  pakety         jsonb not null,                                   -- снимок [{pack_id, qty, unit_rub}], после подачи не меняется
  poluchatel     text not null check (char_length(btrim(poluchatel)) between 2 and 300),
  inn            text not null check (inn ~ '^([0-9]{10}|[0-9]{12})$'),
  kpp            text check (kpp is null or kpp ~ '^[0-9]{9}$'),
  bik            text not null check (bik ~ '^[0-9]{9}$'),
  bank           text check (bank is null or char_length(bank) <= 300),
  rs             text not null check (rs ~ '^[0-9]{20}$'),
  ks             text not null check (ks ~ '^30101[0-9]{15}$'),
  status         text not null default 'podan' check (status in ('podan', 'v_rabote', 'otpravlen', 'otklonen', 'otozvan')),
  prichina       text,
  platezh_no     text check (platezh_no is null or char_length(platezh_no) <= 50),
  platezh_data   date,
  admin_kto      text,
  created_at     timestamptz not null default now(),
  vzyat_at       timestamptz,
  closed_at      timestamptz,
  -- пара (id, partner_id) — цель связи журнала: строка журнала может ссылаться только на запрос своей же компании
  constraint partner_refund_requests_id_partner_uq unique (id, partner_id),
  -- снимок пакетов — непустой список
  -- (case, а не and: jsonb_array_length на не-списке — ошибка, а не «ложь»)
  constraint partner_refund_requests_pakety_ok check (case when jsonb_typeof(pakety) = 'array' then jsonb_array_length(pakety) > 0 else false end),
  -- «Часть» — с запрошенной суммой, итог не больше её (планировки целые, § 2.3); «Весь остаток» — без неё
  constraint partner_refund_requests_rezhim_ok check (
    (rezhim = 'ves' and zaprosheno_rub is null)
    or (rezhim = 'chast' and zaprosheno_rub is not null and sum_rub <= zaprosheno_rub)),
  -- КПП обязателен для юрлица (ИНН из 10 цифр), § 3
  constraint partner_refund_requests_kpp_ok check (char_length(inn) = 12 or kpp is not null),
  -- что обязано быть заполнено в каждом статусе (§ 4): причина отказа, номер и дата платёжки, кто из Админов и когда
  constraint partner_refund_requests_status_ok check (
    (status = 'podan' and vzyat_at is null and closed_at is null and prichina is null and platezh_no is null and platezh_data is null and admin_kto is null)
    or (status = 'v_rabote' and vzyat_at is not null and closed_at is null and prichina is null and platezh_no is null and platezh_data is null
        and admin_kto is not null)
    or (status = 'otpravlen' and vzyat_at is not null and closed_at is not null and prichina is null
        and length(btrim(coalesce(platezh_no, ''))) > 0 and platezh_data is not null and admin_kto is not null)
    or (status = 'otklonen' and closed_at is not null and length(btrim(coalesce(prichina, ''))) >= 3
        and platezh_no is null and platezh_data is null and admin_kto is not null)
    or (status = 'otozvan' and vzyat_at is null and closed_at is not null and prichina is null and platezh_no is null and platezh_data is null
        and admin_kto is null))
);
-- Один открытый запрос на компанию (§ 1): второй до закрытия первого — отказ «Запрос № N уже рассматривается». Держит и одновременные подачи.
create unique index if not exists partner_refund_requests_open_uq on partner_refund_requests (partner_id) where status in ('podan', 'v_rabote');
-- Повторное нажатие с тем же ключом не создаёт второй запрос (§ 1).
create unique index if not exists partner_refund_requests_idem_uq on partner_refund_requests (partner_id, idem_key) where idem_key is not null;
-- Журнал запросов компании и счётчик Админа «Запросы на возврат: N, самый старый — X дн.» (§ 5).
create index if not exists partner_refund_requests_partner_idx on partner_refund_requests (partner_id, created_at desc);
create index if not exists partner_refund_requests_open_idx on partner_refund_requests (created_at) where status in ('podan', 'v_rabote');

-- Связь строк журнала лимита с запросом.
alter table partner_limit_ledger add column if not exists refund_request_id bigint;
create index if not exists partner_limit_ledger_refund_request_idx on partner_limit_ledger (refund_request_id) where refund_request_id is not null;
-- На запрос и пакет — одно снятие и не больше одной отмены (как reserve_uq / settle_uq у заданий в 067): повтор кода или двойное нажатие
-- не снимет дважды и не вернёт планировки дважды. Отмену после «Отправлено» держит код перехода (№967), не схема.
create unique index if not exists partner_limit_ledger_vozvrat_uq on partner_limit_ledger (refund_request_id, pack_id, kind)
  where kind in ('vozvrat', 'vozvrat_otmena');
do $$
begin
  if not exists (select 1 from pg_constraint where conrelid = 'partner_limit_ledger'::regclass and conname = 'partner_limit_ledger_refund_request_fk') then
    alter table partner_limit_ledger add constraint partner_limit_ledger_refund_request_fk
      foreign key (refund_request_id, partner_id) references partner_refund_requests (id, partner_id);
  end if;
end $$;
-- У vozvrat / vozvrat_otmena запрос обязателен, у остальных видов его нет (возврат резерва за задание `refund` — другое и запроса не имеет).
alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_vozvrat_ok;
alter table partner_limit_ledger add constraint partner_limit_ledger_vozvrat_ok
  check ((kind in ('vozvrat', 'vozvrat_otmena')) = (refund_request_id is not null));
