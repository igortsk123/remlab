-- Z30 Ф6 «фото сразу» (план советника fon-try-07, ❓ 4): пульс страницы агента. Автофото в фоне ставим, только пока страница агента ОТКРЫТА — иначе брошенные
-- загрузки и боты тратят деньги. Страница с ключом `?k=` раз в ~30 с шлёт `POST /api/trial/<id>/pulse` (`lib/trial/repo-pulse.ts`), здесь — время последнего знака.
-- Читает его только постановка фото (`lib/trial/auto-photos-fon.ts`), и только при включённом `foto_srazu` (`tools/floorplan/etazhi/rules/fon-try.json`, по умолчанию выкл).
-- Файл применяется на КАЖДОМ деплое — идемпотентно. Откат: `alter table trial_jobs drop column if exists page_seen_at;` (фото сразу просто не поставятся).
alter table trial_jobs add column if not exists page_seen_at timestamptz;
