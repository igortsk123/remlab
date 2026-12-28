-- Z130 №4 (директор 28.12): повтор «продлить тур» без срока (`POST /plans/{id}/extend` с пустым телом) не должен списать вторую планировку.
-- Ключ повтора — в строке журнала продления: тот же `Idempotency-Key` того же партнёра на тот же тур = тот же запрос, второй раз ничего не списывается.
-- Без ключа повтор ловится по окну (см. `EXTEND_REPLAY_SEC` в lib/partner-api/limit.ts). Ключ необязателен: контракт API не меняется.
-- Откат (вручную, данные не теряются): drop index if exists partner_limit_ledger_extend_idem_uq; alter table partner_limit_ledger drop column if exists idem_key;
alter table partner_limit_ledger add column if not exists idem_key text;
create unique index if not exists partner_limit_ledger_extend_idem_uq on partner_limit_ledger (partner_id, job_id, idem_key) where kind = 'extend' and idem_key is not null;
