-- Срок пакета 12 месяцев (Z134, договор п. 2.5.1, владелец TG 5621, 25.12): неиспользованные планировки пакета сгорают через 12 месяцев с даты зачисления,
-- партнёра предупреждаем за 30 дней.
--  1) у каждого зачисления (test / paid / comp) — дата сгорания `expires_at` (= дата зачисления + 12 месяцев; ставит триггер, если вставка её не задала);
--  2) у каждого списания (reserve / extend / refund) и у строки сгорания — `pack_id`: из какого пакета списано. Остаток пакета = его размер + сумма строк с его `pack_id`;
--     остаток партнёра — как и был, сумма ВСЕХ строк журнала (строка сгорания отрицательная, поэтому сгоревшее в остаток не входит);
--  3) новый вид строки `expire` («Сгорело N (пакет от …)») — только дописывание, старые строки по смыслу не меняются;
--  4) очередь писем «пакет сгорит» — `partner_limit_notice`, одна строка на пакет.
-- Файл применяется на КАЖДОМ деплое — идемпотентно. Данных не удаляет; существующие пакеты получают дату сгорания = зачисление + 12 месяцев, списания — пакет по очереди
-- «ближайшее сгорание первым». Проверки журнала, которые 079 ставит только если их нет, этот файл пересоздаёт уже с видом `expire`.
-- Этот файл — ЕДИНСТВЕННОЕ место списка видов строк журнала: он пересоздаёт обе проверки на каждом деплое, поэтому новый вид дописывается сюда, а не в файл
-- с бо́льшим номером (иначе при первой же строке нового вида следующий деплой упадёт на `add constraint`). Виды `vozvrat` / `vozvrat_otmena` — возврат остатка
-- деньгами (Z4015, спека q44 § 2.5): снятие по запросу и его отмена; их запрос и связь `refund_request_id` — в `110-partner-refunds.sql`.
-- Откат (только руками, после pg_dump и только когда в журнале нет строк `expire`, `vozvrat`, `vozvrat_otmena` — последние две сперва снять откатом из шапки 110):
--   drop table if exists partner_limit_notice;
--   drop trigger if exists partner_limit_ledger_srok on partner_limit_ledger; drop function if exists partner_limit_ledger_srok();
--   alter table partner_limit_ledger drop column if exists pack_id, drop column if exists expires_at;
--   затем проверки журнала вернуть так: снять partner_limit_ledger_kind_ok и partner_limit_ledger_shape_ok и применить db/init/079-partner-dogovor.sql

alter table partner_limit_ledger add column if not exists expires_at timestamptz;
alter table partner_limit_ledger add column if not exists pack_id bigint;
create index if not exists partner_limit_ledger_pack_idx on partner_limit_ledger (pack_id) where pack_id is not null;

-- На любой вставке (кабинет «Админ», консоль, тесты, прежний код во время выкладки):
--  • зачисление без даты сгорания — зачисление + 12 месяцев;
--  • списание (reserve / extend) без пакета — из пакета с ближайшим сгоранием (не сгорел, остаток > 0); возврат (refund) без пакета — в пакет своего резерва.
-- Приложение (`lib/partner-api/srok.ts`) указывает пакет само; триггер — страховка, чтобы журнал не остался без привязки, если строку пишет кто-то другой.
create or replace function partner_limit_ledger_srok() returns trigger language plpgsql as $f$
begin
  if new.kind in ('test', 'paid', 'comp') and new.expires_at is null then
    new.expires_at := coalesce(new.created_at, now()) + interval '12 months';
  elsif new.kind in ('reserve', 'extend') and new.pack_id is null then
    select t.id into new.pack_id from partner_limit_ledger t
      where t.partner_id = new.partner_id and t.kind in ('test', 'paid', 'comp') and t.expires_at > now()
        and t.qty + coalesce((select sum(c.qty) from partner_limit_ledger c where c.pack_id = t.id), 0) > 0
      order by t.expires_at, t.id limit 1;
  elsif new.kind = 'refund' and new.pack_id is null then
    select r.pack_id into new.pack_id from partner_limit_ledger r where r.job_id = new.job_id and r.kind = 'reserve' order by r.id limit 1;
  end if;
  return new;
end $f$;
drop trigger if exists partner_limit_ledger_srok on partner_limit_ledger;
create trigger partner_limit_ledger_srok before insert on partner_limit_ledger for each row execute function partner_limit_ledger_srok();

-- Прежние зачисления: дата сгорания = зачисление + 12 месяцев (повтор ничего не меняет: берём только пустые).
update partner_limit_ledger set expires_at = created_at + interval '12 months' where kind in ('test', 'paid', 'comp') and expires_at is null;

-- Прежние списания: из какого пакета. Порядок как у кабинета до этого: по номеру строки, пакет с ближайшим сгоранием первым, при равенстве — старый.
-- Возврат — в пакет своего резерва. Брали больше, чем выдано (пакет не нашёлся) — `pack_id` остаётся пустым, сумма остатка от этого не меняется.
do $$
declare r record; pk bigint;
begin
  for r in select id, partner_id, kind, job_id from partner_limit_ledger where kind in ('reserve', 'extend', 'refund') and pack_id is null order by id loop
    pk := null;
    if r.kind = 'refund' then
      select pack_id into pk from partner_limit_ledger where job_id = r.job_id and kind = 'reserve' order by id limit 1;
    else
      select t.id into pk from partner_limit_ledger t
        where t.partner_id = r.partner_id and t.kind in ('test', 'paid', 'comp') and t.id < r.id
          and t.qty + coalesce((select sum(c.qty) from partner_limit_ledger c where c.pack_id = t.id), 0) > 0
        order by t.expires_at, t.id limit 1;
    end if;
    if pk is not null then update partner_limit_ledger set pack_id = pk where id = r.id; end if;
  end loop;
end $$;

-- Виды строк журнала: + expire, + vozvrat / vozvrat_otmena (Z4015). Снимаем свои две проверки по имени (их ставит 079) и ставим заново. `adjust` («Корректировка»,
-- ветка кабинета r8/z134-dizajn, проверки 079) оставлен в списке, чтобы этот файл его не отнял: на main такой строки ещё нет, лишний вид безвреден.
-- vozvrat — снято по запросу на возврат денег (минус, из конкретного пакета); vozvrat_otmena — запрос отозван или отклонён, планировки вернулись в тот же пакет (плюс).
-- Чей запрос — `refund_request_id` (колонка и проверка «есть у этих двух видов и только у них» — в 110).
alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_kind_ok;
alter table partner_limit_ledger drop constraint if exists partner_limit_ledger_shape_ok;
alter table partner_limit_ledger add constraint partner_limit_ledger_kind_ok
  check (kind in ('test', 'paid', 'comp', 'adjust', 'reserve', 'charge', 'refund', 'extend', 'expire', 'vozvrat', 'vozvrat_otmena'));
alter table partner_limit_ledger add constraint partner_limit_ledger_shape_ok
  check ((kind in ('test', 'paid', 'comp') and qty > 0 and job_id is null)
      or (kind = 'reserve' and qty = -1 and job_id is not null)
      or (kind = 'charge' and qty = 0 and job_id is not null)
      or (kind = 'refund' and qty = 1 and job_id is not null)
      or (kind = 'extend' and qty = -1 and job_id is not null)
      or (kind = 'adjust' and qty <> 0 and job_id is null and length(btrim(coalesce(note, ''))) >= 3)
      or (kind = 'expire' and qty < 0 and job_id is null and pack_id is not null)
      or (kind = 'vozvrat' and qty < 0 and job_id is null and pack_id is not null)
      or (kind = 'vozvrat_otmena' and qty > 0 and job_id is null and pack_id is not null));

-- Письма «пакет сгорит»: одна строка на пакет (уникальный `pack_id`), повторы 1, 5, 15, 60 мин — как у писем о лимите (`limit-mail.ts`).
-- Это юридическое уведомление (п. 2.5.1): шлём всегда, раз на пакет, переключатель «писать партнёру» и потолок «2 в месяц» к нему не применяются.
-- mail_status: pending — ждёт; sent; failed — повторы кончились; no_email — у партнёра нет почты; off — к отправке в пакете уже ничего нет.
create table if not exists partner_limit_notice (
  id bigserial primary key,
  partner_id text not null references partners (id) on delete cascade,   -- строка очереди без партнёра не нужна (и тесты, чистящие партнёров, не падают)
  pack_id bigint not null unique,
  qty integer not null,
  expires_at timestamptz not null,
  mail_status text not null default 'pending' check (mail_status in ('pending', 'sent', 'failed', 'no_email', 'off')),
  mail_attempts integer not null default 0,
  mail_next_at timestamptz not null default now(),
  sent_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists partner_limit_notice_due_idx on partner_limit_notice (mail_next_at) where mail_status = 'pending';
create index if not exists partner_limit_notice_partner_idx on partner_limit_notice (partner_id, sent_at);
