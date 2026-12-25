-- «Выйти» из «Админ» отзывает вход (дыра 9, Z130): подпись cookie хранит только срок, поэтому вышедший вход заносим сюда — по подписи cookie (`mac`).
-- Строка живёт, пока вход не истёк сам (`until_ms` — тот же срок в мс); просроченные при записи стираются. Идемпотентно.
create table if not exists admin_revoked_sessions (
  mac text primary key,
  until_ms bigint not null,
  revoked_at timestamptz not null default now()
);
create index if not exists admin_revoked_sessions_until_idx on admin_revoked_sessions (until_ms);
