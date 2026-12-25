-- Партнёр под договор (Z134, договор с ГК «Этажи», владелец TG 5542–5551, 25.12):
--  1) журнал лимита: три новых вида строк — `comp` (компенсация по претензии: бесплатная переделка, цены нет), `extend` (продление 3D-тура
--     ещё на 365 дней: −1 планировка из пакета, строка привязана к заданию) и `adjust` («Корректировка»: ± N, причина обязательна, в `note`);
--  2) карточка партнёра: «Договор № … от …» — идёт в счёт строкой «Основание» (пусто — строки нет);
--  3) заявка на пополнение: к какому счёту привязано зачисление (`topup_ledger_id`, чтобы акт и возврат остатка видели цену пакета).
-- Файл применяется на КАЖДОМ деплое — идемпотентно. Данных не удаляет; старые строки журнала проходят новые проверки (test/paid/reserve/charge/refund).
-- Откат (только руками, после pg_dump и только когда нет строк comp/extend):
--   alter table partners drop column if exists contract_no, drop column if exists contract_date;
--   alter table partner_topup_requests drop column if exists topup_ledger_id;
--   (проверки журнала вернуть из db/init/067-partner-api.sql: они безымянные, имена по умолчанию — kind_check и check)

alter table partners add column if not exists contract_no text;
alter table partners add column if not exists contract_date date;
alter table partner_topup_requests add column if not exists topup_ledger_id bigint;

-- Проверки журнала снимаем ПО ИМЕНИ (не «все подряд»): в 067 они безымянные, Postgres дал им имена по умолчанию; свои две — для повторного применения.
-- Любая другая проверка этой таблицы (если появится) остаётся на месте.
alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_kind_check;
alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_check;
-- Свои две проверки ставим, только если их ещё нет: файл применяется на КАЖДОМ деплое, а с 082 (срок пакета) в журнале есть строки `expire`, которых
-- в этом списке нет, — безусловное «снять и поставить» упало бы на них. Итоговые проверки (с `expire`) ставит 082 после этого файла.
do $$ begin
  if not exists (select 1 from pg_constraint where conrelid = 'partner_limit_ledger'::regclass and conname = 'partner_limit_ledger_kind_ok') then
    alter table partner_limit_ledger add constraint partner_limit_ledger_kind_ok
      check (kind in ('test', 'paid', 'comp', 'adjust', 'reserve', 'charge', 'refund', 'extend'));
  end if;
  if not exists (select 1 from pg_constraint where conrelid = 'partner_limit_ledger'::regclass and conname = 'partner_limit_ledger_shape_ok') then
    alter table partner_limit_ledger add constraint partner_limit_ledger_shape_ok
      check ((kind in ('test', 'paid', 'comp') and qty > 0 and job_id is null)
          or (kind = 'reserve' and qty = -1 and job_id is not null)
          or (kind = 'charge' and qty = 0 and job_id is not null)
          or (kind = 'refund' and qty = 1 and job_id is not null)
          or (kind = 'extend' and qty = -1 and job_id is not null)
          or (kind = 'adjust' and qty <> 0 and job_id is null and length(btrim(coalesce(note, ''))) >= 3));
  end if;
end $$;
