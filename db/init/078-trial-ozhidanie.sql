-- Потолок ожидания мощности (Z120 шаг 4, совет 23.12 § 5 п. 4): `waiting_capacity` («DEV занят», «лимит подписки», «нет денег API») попытку не тратит —
-- без потолка задание ждёт в очереди бесконечно, а человек смотрит на «в очереди». `waiting_since` — когда задание ПЕРВЫЙ раз вернулось с
-- `waiting_capacity`; дольше `trialWaitCapMin` (30 мин) с этого момента — честный отказ `stale` («План слишком долго ждал…») и тревога директору
-- (воркер, по ответу ручки `fail`: `lib/trial/repo-worker.ts:failJob`). Пустая у всех, кто не ждал, — применять можно заранее. Данных не удаляет.
-- Файл применяется на КАЖДОМ деплое — идемпотентно. Откат (только руками, после pg_dump):
--   alter table trial_jobs drop column if exists waiting_since;

alter table trial_jobs add column if not exists waiting_since timestamptz;
