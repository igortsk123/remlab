-- Отчёты партнёра в поддержку из «Проверки API» (Z177-q20, шаг Р2; владелец TG 1006; решение Astra medium 30.12: всем админам, хранить 90 дней, остановленным разрешить).
-- Одна строка = один отчёт, отправленный кнопкой «Отправить отчёт». Тело уже очищено сервером (`lib/lk/support-scrub.ts`): ни ключей, ни токенов, ни файлов, ни телефонов.
-- Защита от дубля: `(partner_id, report_id)` уникально (повтор того же окна — тот же `report_id`), плюс `body_sha` одной компании за 10 минут.
-- `notified_at` пуст — уведомление админам не ушло (бот не настроен или сбой): запись всё равно есть, админ видит её в списке.
-- Срок хранения — 90 дней (`SUPPORT_REPORTS_DAYS`), удаляет суточная уборка `modules/retention/run.ts` (`lib/lk/support-report.ts:purgeSupportReports`).
-- Перед применением на проде — pg_dump не нужен (новая таблица). Откат (только руками): drop table if exists partner_support_reports;
-- Идемпотентно (`if not exists`): файлы db/init применяются по порядку на каждом деплое.
create table if not exists partner_support_reports (
  id          bigserial primary key,
  report_id   text   not null check (report_id ~ '^[0-9a-f-]{36}$'),
  partner_id  text   not null references partners (id),
  staff_id    bigint references partner_staff (id),
  kind        text   not null default 'api-proverka' check (kind in ('api-proverka')),
  status      text   not null default 'new' check (status in ('new', 'seen', 'done')),
  body        jsonb  not null,
  body_sha    text   not null,
  size_bytes  integer not null check (size_bytes between 1 and 8192),
  notified_at timestamptz,
  created_at  timestamptz not null default now(),
  closed_at   timestamptz
);
create unique index if not exists partner_support_reports_uq on partner_support_reports (partner_id, report_id);
create index if not exists partner_support_reports_open_idx on partner_support_reports (status, created_at desc);
create index if not exists partner_support_reports_sha_idx on partner_support_reports (partner_id, body_sha, created_at desc);
