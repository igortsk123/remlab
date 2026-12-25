-- Суточный потолок расхода партнёра (дыра 6 проверки API r11, Z130): сколько генераций партнёр может принять за сутки по Москве.
-- `daily_cap` пусто — потолок по умолчанию (десятая часть пакета, но не меньше 20; `lib/partner-api/limit.ts`), владелец меняет в «Админ» (окно «Пакет партнёра»).
-- Новое сообщение `limit.unusual` — «сегодня израсходовано 80 % суточного потолка» (одно в сутки): вебхук и письмо партнёру, как у `limit.low`.
-- Набор типов — как в `069` плюс `limit.unusual`: проверку заменяем. Файл применяется на КАЖДОМ деплое — всё идемпотентно.
-- Откат (только руками, после pg_dump):
--   delete from partner_webhook_outbox where type = 'limit.unusual';
--   alter table partner_webhook_outbox drop constraint if exists partner_webhook_outbox_type_check;
--   alter table partner_webhook_outbox add constraint partner_webhook_outbox_type_check check (type in ('plan.ready', 'plan.failed', 'limit.low', 'limit.exhausted', 'ping'));
--   alter table partners drop column if exists daily_cap;

alter table partners add column if not exists daily_cap int check (daily_cap is null or (daily_cap >= 1 and daily_cap <= 1000000));

alter table partner_webhook_outbox drop constraint if exists partner_webhook_outbox_type_check;
alter table partner_webhook_outbox add constraint partner_webhook_outbox_type_check
  check (type in ('plan.ready', 'plan.failed', 'limit.low', 'limit.exhausted', 'limit.unusual', 'ping'));
