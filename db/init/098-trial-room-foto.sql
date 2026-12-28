-- Z177 зона Е (c3): состояние фото каждой комнаты тура — ОДНА текущая запись на (задание, комната) (план Astra § 5.1, § 6.1, этап I; контракт `kontrakt-e.md`).
-- Зачем: «устарело» жило только в памяти браузера, статусы — в файлах воркера на DEV вне БД, причины — в трёх словарях. Теперь сервер знает по подписи сцены:
--   scene_sig — подпись расстановки комнаты СЕЙЧАС (`variantSig`, lib/trial/auto-photos-pick.ts); photo_sig — подпись, по которой снят готовый кадр;
--   state: none | queued | shooting | ready | stale | failed (шесть, решение директора 28.12 № 7; отказ до заказа — тоже failed с кодом причины `code`); ready только при photo_sig = scene_sig,
--   любая правка комнаты → stale (ready без совпадения подписей не бывает).
-- Журнала событий здесь нет: события render.* пишет зона З (`lib/usage`). Баланс пакета и partner_limit_ledger не трогаются (инвариант I5 зоны В).
-- Колонки в trial_photo_tasks — связка очереди сайта (запасной путь) с тем же словарём: frame_key (ключ кадра в кэше Salad), cause, done_at.
-- Применять: на тест-стенд — слово владельца есть (❓481, TG 7605); на прод — только кнопкой владельца, вместе с выпуском. Перед прод-применением pg_dump (`-t trial_photo_tasks`).
-- Откат (только руками, после pg_dump):
--   drop table if exists trial_room_foto;
--   alter table trial_photo_tasks drop column if exists frame_key, drop column if exists cause, drop column if exists done_at;

create table if not exists trial_room_foto (
  job_id          text        not null references trial_jobs(id) on delete cascade,
  room_id         text        not null,
  variant_id      text,
  state           text        not null default 'none' check (state in ('none', 'queued', 'shooting', 'ready', 'stale', 'failed')),
  code            text        check (code is null or code ~ '^[a-z_]{1,40}$'),
  scene_sig       text,
  photo_sig       text,
  cams_sig        text,
  frame_key       text,
  bundle_version  integer     not null default 0,
  photo_version   integer,
  cause           text,
  tries           integer     not null default 0,
  cost_rub        numeric(10, 2) not null default 0,
  no_model        jsonb       not null default '[]'::jsonb,
  ordered_at      timestamptz,
  done_at         timestamptz,
  invalidated_at  timestamptz,
  updated_at      timestamptz not null default now(),
  primary key (job_id, room_id)
);
create index if not exists trial_room_foto_state_idx on trial_room_foto (job_id, state);

alter table trial_photo_tasks add column if not exists frame_key text;
alter table trial_photo_tasks add column if not exists cause text;
alter table trial_photo_tasks add column if not exists done_at timestamptz;
