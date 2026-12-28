-- Z134 (владелец 28.12, TG 7309, ❓458): письмо партнёру «3D-тур скоро закончится» — за 14 суток и ещё раз за 3 суток (числа — lib/lk/usloviya.json).
-- Очередь — `partner_tour_notice`: одна строка на (задание, порог, конец срока); письмо уходит ОДНО на партнёра и порог (все задания, чей срок попал в окно),
-- строки группы помечаются вместе. Продлили тур — конец срока другой, новая строка (старая при отправке гасится как `off`). Льготного срока после конца НЕТ.
-- Файл применяется на КАЖДОМ деплое — идемпотентно. Данных не удаляет.
-- Откат (только руками): drop table if exists partner_tour_notice;

create table if not exists partner_tour_notice (
  id bigserial primary key,
  job_id text not null,
  partner_id text not null references partners (id) on delete cascade,
  days integer not null check (days > 0),
  until timestamptz not null,
  mail_status text not null default 'pending' check (mail_status in ('pending', 'sent', 'failed', 'no_email', 'off')),
  mail_attempts integer not null default 0,
  mail_next_at timestamptz not null default now(),
  sent_at timestamptz,
  created_at timestamptz not null default now(),
  unique (job_id, days, until)
);
create index if not exists partner_tour_notice_due_idx on partner_tour_notice (mail_next_at) where mail_status = 'pending';
create index if not exists partner_tour_notice_partner_idx on partner_tour_notice (partner_id, days);
