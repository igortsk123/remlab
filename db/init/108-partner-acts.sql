-- Месячные акты компании (план Астры №969, Б8: `partner_month_acts`, номера, снимки; Z4021). Один акт на компанию и месяц; номер акта — сквозной, выдаёт
-- последовательность `partner_act_no_seq`, а не «максимум плюс один» (два одновременных акта не получат один номер; удалённая строка не отдаёт номер обратно).
-- НОМЕР ФАЙЛА 199 — РАБОЧИЙ: по слову задачи «индекс 107 не ставить до решения Астры» настоящий номер выдаёт директор (координатор) перед вливанием: `git mv` файла,
-- содержимое не меняется (порядок применения важен только относительно 067-partner-api.sql, где созданы `partners`).
-- Идемпотентно (`if not exists`, `create or replace`): файлы db/init применяются по порядку на каждом деплое. Повторное применение НЕ сбрасывает номера:
-- последовательность создаётся только если её нет, `setval` нигде не вызывается, таблица и строки не пересоздаются.
-- Номер, компанию и месяц акта менять нельзя; выпущенный акт (его номер уходит клиенту) не правится и не удаляется (триггеры `partner_month_acts_keep`, `partner_month_acts_nodel`); черновик править и удалять можно.
-- Номера уникальны и растут, но с пропусками: `nextval` расходуется и при неудачной вставке (конфликт, откат). Приложение само `act_no` не передаёт и сперва проверяет, есть ли акт месяца.
-- Поля итогов не плодим: всё, что показано в акте, лежит снимком в `snapshot` (jsonb-объект) на момент выпуска; источник правды по движению — `partner_limit_ledger`.
-- Перед применением на проде — pg_dump не нужен (новые объекты, старые таблицы не меняются). Откат (только руками, СБРОСИТ номера — на проде с выпущенными актами не делать):
--   drop trigger if exists partner_month_acts_nodel on partner_month_acts; drop function if exists partner_month_acts_nodel(); drop trigger if exists partner_month_acts_keep on partner_month_acts; drop function if exists partner_month_acts_keep();
--   drop table if exists partner_month_acts; drop sequence if exists partner_act_no_seq;

create sequence if not exists partner_act_no_seq as bigint minvalue 1 start with 1;

create table if not exists partner_month_acts (
  id          bigserial primary key,
  partner_id  text not null references partners (id),
  month       date not null check (extract(day from month) = 1),                     -- всегда первое число месяца (без date_trunc: он зависит от часового пояса сессии)
  act_no      bigint not null default nextval('partner_act_no_seq') check (act_no > 0),
  status      text not null default 'draft' check (status in ('draft', 'issued')),
  contract_no text,                                                                      -- номер договора на момент акта; пусто — договора нет (состояние «нет договора»)
  snapshot    jsonb not null default '{}'::jsonb check (jsonb_typeof(snapshot) = 'object'),
  created_at  timestamptz not null default now(),
  issued_at   timestamptz,
  check ((status = 'issued') = (issued_at is not null))                                 -- выпущенный акт имеет время выпуска, черновик — нет
);

-- один акт на компанию и месяц; уникальный номер
create unique index if not exists partner_month_acts_partner_month_uq on partner_month_acts (partner_id, month);
create unique index if not exists partner_month_acts_no_uq on partner_month_acts (act_no);
create index if not exists partner_month_acts_month_idx on partner_month_acts (month desc, partner_id);

create or replace function partner_month_acts_keep() returns trigger language plpgsql as $$
begin
  if new.act_no is distinct from old.act_no or new.partner_id is distinct from old.partner_id or new.month is distinct from old.month then
    raise exception 'partner_month_acts: номер, компания и месяц акта не меняются' using errcode = '23514';
  end if;
  if old.status = 'issued' and new.status = 'draft' then
    raise exception 'partner_month_acts: выпущенный акт не возвращается в черновик' using errcode = '23514';
  end if;
  if old.status = 'issued' and (new.snapshot is distinct from old.snapshot or new.contract_no is distinct from old.contract_no
      or new.issued_at is distinct from old.issued_at or new.created_at is distinct from old.created_at) then
    raise exception 'partner_month_acts: выпущенный акт — документ, снимок, договор и время выпуска не меняются' using errcode = '23514';
  end if;
  return new;
end
$$;

create or replace function partner_month_acts_nodel() returns trigger language plpgsql as $$
begin
  if old.status = 'issued' then
    raise exception 'partner_month_acts: выпущенный акт не удаляется' using errcode = '23514';
  end if;
  return old;
end
$$;

drop trigger if exists partner_month_acts_keep on partner_month_acts;
create trigger partner_month_acts_keep before update on partner_month_acts for each row execute function partner_month_acts_keep();

drop trigger if exists partner_month_acts_nodel on partner_month_acts;
create trigger partner_month_acts_nodel before delete on partner_month_acts for each row execute function partner_month_acts_nodel();
