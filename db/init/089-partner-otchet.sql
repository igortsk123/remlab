-- Z134 этап 2 (отчёт «планировки за период по офисам и ключам»): задание партнёра хранит код офиса (необязательное поле `office` при отправке) и ключ, по которому принято.
-- Идемпотентна; данных не удаляет. Откат (только руками): alter table trial_jobs drop column if exists partner_office, drop column if exists partner_key_hash;
alter table trial_jobs add column if not exists partner_office text;
alter table trial_jobs add column if not exists partner_key_hash text;
create index if not exists trial_jobs_partner_created_idx on trial_jobs (partner_id, created_at) where partner_id is not null;
