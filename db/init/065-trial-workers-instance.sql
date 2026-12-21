-- Один живой запуск воркера на workerId (Z101, блокер Astra Г5 «обход замка вторым воркером»; план T-20261221-test-sreda):
-- `trial_workers.instance` — случайный номер запуска, занявшего строку воркера (пишется ТОЛЬКО при TRIAL_WORKER_SINGLE=1;
-- `lib/trial/repo-worker.ts:touchWorkerSingle`). Пока на связи один запуск, второй с тем же id получает 409 `worker_instance_conflict`.
-- Колонка пустая и не читается, пока режим выключен — применять можно заранее, на работу воркера она не влияет.
-- Перед применением на проде — pg_dump (`pg_dump -t trial_workers`). Откат (только руками, после pg_dump; режим SINGLE перед этим выключить):
--   alter table trial_workers drop column if exists instance;

alter table trial_workers add column if not exists instance text;
