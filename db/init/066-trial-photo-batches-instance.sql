-- Один живой запуск съёмщика автофото на workerId (Z101-Г, блокер Astra v3.7 «гонка автофото»; план T-20261221-test-sreda, Г6):
-- `trial_photo_batches.instance` — случайный номер запуска, взявшего партию (`claimAutoBatch`, пишется при выдаче; сравнивается в
-- `app/api/trial/worker/photos/claim/route.ts`: другой запуск того же id при живой аренде получает 409 `worker_instance_conflict`).
-- Выдача партий одному id сериализуется транзакционным advisory-замком (`lib/trial/auto-photos-lease.ts`), а не уникальным индексом:
-- у истёкшей аренды строка остаётся `leased` с тем же worker_id до перехвата, режим без SINGLE держит несколько партий одного id — индекс бы их ломал.
-- Колонка пустая и не читается, пока режим выключен — применять можно заранее. Перед применением на проде — pg_dump (`pg_dump -t trial_photo_batches`).
-- Откат (только руками, после pg_dump; режим SINGLE перед этим выключить):
--   alter table trial_photo_batches drop column if exists instance;

alter table trial_photo_batches add column if not exists instance text;
