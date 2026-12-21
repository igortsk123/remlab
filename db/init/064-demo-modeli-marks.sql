-- Отметки «Брак» владельца на страницах «демо моделей» (Z98, слова владельца TG 3780–3785): брак ставит только человек, одной кнопкой на товар;
-- нажал — товар в браке, повторное нажатие снимает; не нажата — товар годен. Страница — статичная (`/test/<имя>/`, собирает tools/ops/demo_modeli_page.py),
-- запись идёт в ручку `/api/lab/demo-modeli/marks` (кука владельца, как у /lab/mesh-audit). Одна строка = (страница, товар); «снято» — bad = false,
-- история нажатий — в журнале `demo_modeli_marks_log`. Ничего не запускает (в отличие от «брака» /lab/mesh-check): это только отметка человека.
-- Перед применением на проде/DEV — pg_dump. Откат (только руками, после pg_dump): drop table if exists demo_modeli_marks_log, demo_modeli_marks;
-- Идемпотентно (`if not exists`): файлы db/init применяются по порядку на каждом деплое.

create table if not exists demo_modeli_marks (
  page text not null,
  item text not null,
  bad boolean not null,
  updated_at timestamptz not null default now(),
  constraint demo_modeli_marks_pk primary key (page, item),
  constraint demo_modeli_marks_page_chk check (page ~ '^[a-z0-9][a-z0-9-]{0,60}$'),
  constraint demo_modeli_marks_item_chk check (item ~ '^[A-Za-z0-9_-]{1,80}$')
);

create table if not exists demo_modeli_marks_log (
  id bigserial primary key,
  page text not null,
  item text not null,
  bad boolean not null,
  at timestamptz not null default now()
);
create index if not exists demo_modeli_marks_log_idx on demo_modeli_marks_log (page, item, at desc);
