-- Z4615 (Z4604, Z4602 В-1): вердикты «фото магазина сменилось, а товар тот же вид» для готовности мешей.
-- Одна строка = одна ПАРА хешей фото: фото, по которому сделана ревизия модели (16 знаков из `asset_revisions.revision_key`), и ПОЛНЫЙ хеш текущего фото
-- (`product_photo_current.source_sha`). Фото сменилось ещё раз — хеш другой, строка не действует (пересчёт только по новой паре).
-- verdict: same — тот же товар и вид, ревизия годна для нового фото (читает `tools/scout/mesh_ready.py:photo_match_sql`, ТОЛЬКО при включённом рубильнике
-- `tools/scout/rules/mesh-ready.json:photo_same_verdict.on`); colour — форма та же, цвет не тот (НЕ годна: «нужна перекраска»); other — другой товар (НЕ годна).
-- judged_by: code — признаки считает `tools/scout/photo_same_judge.py` (пороги в правилах); human — вердикт человека, код его не перезаписывает.
-- Только добавление, идемпотентно (файлы db/init применяются по порядку на каждом деплое); без рубильника таблицу не читает никто. Пишет только `photo_same_judge.py --sql` (текст для psql, сам не пишет).
-- Перед применением на проде — pg_dump не нужен (новая таблица). Откат (только руками): drop table if exists photo_same_verdict;
create table if not exists photo_same_verdict (
  sku         text    not null,
  old_sha16   text    not null check (length(old_sha16) = 16),
  new_sha     text    not null check (length(new_sha) >= 16),
  verdict     text    not null check (verdict in ('same', 'colour', 'other')),
  de          real,
  ncc         real,
  iou         real,
  judged_by   text    not null default 'code' check (judged_by in ('code', 'human')),
  rules_note  text,
  judged_at   timestamptz not null default now(),
  primary key (sku, old_sha16, new_sha)
);
create index if not exists photo_same_verdict_sku_idx on photo_same_verdict (sku) where verdict = 'same';
