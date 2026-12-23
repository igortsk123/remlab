-- API партнёров, П5 (план `.memory_bank/plans/partner-api-01.md`; совет v4 § 7 «веб-хук дошёл обратно»): пробное сообщение `ping`.
-- Партнёр сам просит его ручкой `POST /api/partner/v1/ping` и видит, что сообщение с подписью доходит до его адреса (сервер в России — проверка
-- дороги от нас к нему). Путь тот же, что у прочих сообщений: очередь, подпись, повторы (`lib/partner-api/webhook.ts`).
-- Набор типов — как в `068` плюс `ping`: проверку заменяем (068 создаёт таблицу один раз). Файл применяется на КАЖДОМ деплое — всё идемпотентно.
-- Откат (только руками, после pg_dump):
--   delete from partner_webhook_outbox where type = 'ping';
--   alter table partner_webhook_outbox drop constraint if exists partner_webhook_outbox_type_check;
--   alter table partner_webhook_outbox add constraint partner_webhook_outbox_type_check check (type in ('plan.ready', 'plan.failed', 'limit.low', 'limit.exhausted'));

alter table partner_webhook_outbox drop constraint if exists partner_webhook_outbox_type_check;
alter table partner_webhook_outbox add constraint partner_webhook_outbox_type_check
  check (type in ('plan.ready', 'plan.failed', 'limit.low', 'limit.exhausted', 'ping'));
