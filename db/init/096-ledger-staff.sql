-- Z177 (зона В, решение директора 28.12): кто из сотрудников компании потратил планировку — автор в журнале лимита.
-- Строки `reserve` (приём задания из кабинета и /try за входом) и `extend` (продление тура из кабинета) пишут `staff_id` сотрудника;
-- у API-ключа компании, у пополнений, возвратов и расчёта — null. Остаток по-прежнему считается только по `qty` (автор на деньги не влияет).
-- Идемпотентно (`if not exists`), данные не удаляются. Порядок миграций зоны: 095 (А) → 096 (В) → 097 (З) → 098 (Е).
-- Откат (только руками, после pg_dump):
--   drop index if exists partner_limit_ledger_staff_idx;
--   alter table partner_limit_ledger drop column if exists staff_id;

alter table partner_limit_ledger add column if not exists staff_id bigint references partner_staff(id) on delete set null;
create index if not exists partner_limit_ledger_staff_idx on partner_limit_ledger (partner_id, staff_id) where staff_id is not null;
