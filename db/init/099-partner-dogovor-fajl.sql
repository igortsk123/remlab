-- Подписанный договор партнёра: файл и разбор моделью (Z179; слова владельца TG 7605/7608: «загрузить подписанный договор, он через GPT прогонится,
-- и номер и всё для акта подставится»). Только добавление, данные не меняются; повтор безопасен (`if not exists`).
--   partners.contract_signer       — подписант Заказчика («должность, ФИО»), подставляется из разбора; номер, дата, название, ИНН, КПП, ОГРН и адрес уже есть в карточке.
--   partner_contract_files         — один загруженный файл = одна строка: сам файл (bytea, как PDF счёта в partner_topup_requests), его хэш (тот же файл второй раз не
--                                    разбирается), статус разбора и предложенные поля. До «Подставить» в `partners` не пишется ничего: предложение живёт только здесь.
--                                    Файл и текст договора — только админу; в логи и трейс прогонов не попадают.
--   «Убрать файл» обнуляет body и ставит removed_at; строка и журнал остаются.
-- Статусы: razbor (идёт), predlozheno (ждёт владельца), primeneno (подставлено), otkloneno, oshibka (карточка не менялась).
-- Откат (только руками, после pg_dump): drop table if exists partner_contract_files; alter table partners drop column if exists contract_signer;
alter table partners add column if not exists contract_signer text;

create table if not exists partner_contract_files (
  id             bigserial primary key,
  partner_id     text not null references partners (id),
  file_name      text not null check (char_length(file_name) between 1 and 200),
  mime           text not null check (mime in ('application/pdf', 'image/jpeg', 'image/png')),
  size_bytes     integer not null check (size_bytes > 0),
  sha256         text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  body           bytea,
  uploaded_at    timestamptz not null default now(),
  status         text not null default 'razbor' check (status in ('razbor', 'predlozheno', 'primeneno', 'otkloneno', 'oshibka')),
  fields         jsonb,
  model          text,
  tokens_in      integer,
  tokens_out     integer,
  cost_usd       numeric(8, 5),
  error          text,
  applied_at     timestamptz,
  applied_fields jsonb,
  removed_at     timestamptz
);
-- один и тот же файл у партнёра — одна живая строка (убранный можно загрузить снова)
create unique index if not exists partner_contract_files_sha_uq on partner_contract_files (partner_id, sha256) where removed_at is null;
create index if not exists partner_contract_files_partner_idx on partner_contract_files (partner_id, uploaded_at desc);
-- суточный счётчик разборов (потолок 5 на партнёра и 30 всего)
create index if not exists partner_contract_files_day_idx on partner_contract_files (uploaded_at desc);
