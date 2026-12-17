-- «Планировка некорректна» на /try (Z44, К13, слово владельца TG 6687): человек истратил обе правки рамкой, ни одна версия (исходная, 1-я, 2-я
-- исправленная) не годится, жмёт «Планировка некорректна» → «Да». Одна строка = один такой случай на задание (повторное «Да» второй строки не даёт).
-- `snimok` — состав случая (версии плана, правки, лист-фото, какую версию человек держал); сами байты версий и журналы правок К3 копируются на
-- том рядом с заданием (`<том>/<id>/nekorrektna/`), чтобы чистки версий и пакетов их не стёрли. Разбирает владелец на служебной странице (К14).
-- `vybrano_nomer` — какую версию (0 исходная, 1, 2) человек держал в момент «Да»; null — не удалось определить.
-- Перед применением на проде/DEV — pg_dump. Откат (только руками, после pg_dump): drop table if exists trial_nekorrektnye;
-- Идемпотентно (`if not exists`): файлы db/init применяются по порядку на каждом деплое.

create table if not exists trial_nekorrektnye (
  id uuid primary key default gen_random_uuid(),
  job_id text not null references trial_jobs (id) on delete cascade,
  created_at timestamptz not null default now(),
  status text not null default 'novaya',
  note text,
  razobrana_at timestamptz,
  vybrano_nomer smallint,
  snimok jsonb not null default '{}'::jsonb,
  constraint trial_nekorrektnye_job_uq unique (job_id),
  constraint trial_nekorrektnye_status_chk check (status in ('novaya', 'razobrana')),
  constraint trial_nekorrektnye_nomer_chk check (vybrano_nomer is null or vybrano_nomer between 0 and 2)
);
create index if not exists trial_nekorrektnye_status_idx on trial_nekorrektnye (status, created_at desc, id);
