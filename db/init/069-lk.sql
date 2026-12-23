-- ЛК партнёра и «Админ» (план T-20261223-lk-dizajn/plan-koda.md, кадры 8–8б): выключатель письма «осталось 15 %» у партнёра,
-- журнал действий владельца. Идемпотентно (`if not exists`), данные не удаляются. Таблицы входа сотрудников партнёра — отдельной миграцией
-- вместе с кодом ЛК партнёра (после «ПРИНЯТ» дизайнера).

-- Писать ли партнёру при 15 %: переключатель в окне «Пакет партнёра». «Лимит истёк» уходит всегда.
alter table partners add column if not exists low_mail boolean not null default true;

-- Письмо о 15 % при выключенном переключателе не шлём: отметка `off` (письмо и вебхук независимы, `lib/partner-api/limit-mail.ts`).
alter table partner_webhook_outbox drop constraint if exists partner_webhook_outbox_mail_status_check;
alter table partner_webhook_outbox add constraint partner_webhook_outbox_mail_status_check
  check (mail_status in ('pending', 'sent', 'failed', 'no_email', 'off'));

-- Что владелец менял и смотрел в «Админ»: пакет партнёра, показ ключа агента (шаг «Все загрузки»). Только дописывается.
create table if not exists admin_audit_log (
  id bigserial primary key,
  at timestamptz not null default now(),
  action text not null,
  partner_id text,
  detail jsonb not null default '{}'::jsonb
);
create index if not exists admin_audit_log_at_idx on admin_audit_log (at desc);
create index if not exists admin_audit_log_partner_idx on admin_audit_log (partner_id, at desc);
