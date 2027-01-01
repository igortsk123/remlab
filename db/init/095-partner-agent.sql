-- Z177 зона А (план Astra «сквозной сценарий» § 6.1, контракт ~/remlab-logs/T-20261228-z177/kontrakt-A.md § 2): агент-риэлтор как роль компании,
-- его права (/try и API), личный ключ агента, автор и канал задания, отзыв постоянного кода вместе с открытыми входами.
-- Идемпотентно, данные не удаляются. Права ролей — НЕ здесь, а одной таблицей в коде (`lib/access/roles.ts`).
-- Откат (вручную, данные не теряются):
--   alter table partner_staff drop constraint if exists partner_staff_role_check;
--   alter table partner_staff add constraint partner_staff_role_check check (role in ('admin', 'accountant'));   -- только если агентов нет
--   alter table partner_staff drop column if exists can_try, drop column if exists can_api, drop column if exists sessions_after;
--   alter table partner_keys drop column if exists staff_id;
--   drop index if exists trial_jobs_partner_author_idx;
--   drop index if exists trial_jobs_partner_ref_uq;
--   create unique index trial_jobs_partner_ref_uq on trial_jobs (partner_id, partner_ref) where partner_id is not null;   -- только если дублей по паре нет
--   alter table trial_jobs drop column if exists created_by_staff_id, drop column if exists source_channel, drop column if exists api_key_id, drop column if exists legacy;

-- Роль агента. Имя проверки — то, что Postgres дал проверке из 071 (`<таблица>_<колонка>_check`).
-- Z3996: только если «agent» в проверке ещё нет. Раньше тут был безусловный drop+add с тремя ролями — на каждом деплое он сбрасывал проверку,
-- а с ролью «manager» (107) такой сброс упал бы на первой же строке менеджера. 107 ставит итоговую проверку с четырьмя ролями.
do $$ begin
  if not exists (select 1 from pg_constraint where conrelid = 'partner_staff'::regclass and conname = 'partner_staff_role_check' and pg_get_constraintdef(oid) like '%''agent''%') then
    alter table partner_staff drop constraint if exists partner_staff_role_check;
    alter table partner_staff add constraint partner_staff_role_check check (role in ('admin', 'accountant', 'agent'));
  end if;
end $$;

-- Что разрешено агенту: новый /try и загрузка в кабинете (can_try), API личным ключом (can_api). У admin/accountant флаги не значат ничего.
alter table partner_staff add column if not exists can_try boolean not null default false;
alter table partner_staff add column if not exists can_api boolean not null default false;
-- Входы, открытые раньше этой отметки, больше не действуют (отзыв постоянного кода, `lib/access/staff.ts:revokePermanentCode`). null — действуют все.
alter table partner_staff add column if not exists sessions_after timestamptz;

-- Личный ключ агента: чей ключ. null — ключ компании (все прежние ключи). Принимается, пока агент активен и у него can_api (`lib/access/keys.ts`).
alter table partner_keys add column if not exists staff_id bigint references partner_staff (id);
create index if not exists partner_keys_staff_idx on partner_keys (staff_id) where staff_id is not null;

-- Кто и каким путём создал задание. Пишет приём (зона В) один раз, дальше не меняется.
--   created_by_staff_id — сотрудник (агент/админ); null — ключ компании, публичный /try или задание до этой миграции;
--   source_channel — api (ключом) / lk (загрузка в кабинете) / try (новый /try со входом) / public (/try без входа);
--   api_key_id — номер ключа, `left(partner_keys.key_hash, 16)` (тот же вид, что `lib/lk/keys.ts:keyId`), только у api.
alter table trial_jobs add column if not exists created_by_staff_id bigint references partner_staff (id) on delete set null;
-- Р1 (сборка c2, 28.12): сотрудника удалили — задание остаётся, автор пуст. На базе, где 095 уже стояла со связью без `on delete`, связь пересоздаётся.
do $$
declare c text;
begin
  select con.conname into c from pg_constraint con join pg_attribute att on att.attrelid = con.conrelid and att.attnum = any (con.conkey)
    where con.conrelid = 'trial_jobs'::regclass and con.contype = 'f' and att.attname = 'created_by_staff_id' and con.confdeltype <> 'n' limit 1;
  if c is not null then
    execute format('alter table trial_jobs drop constraint %I', c);
    alter table trial_jobs add constraint trial_jobs_created_by_staff_id_fkey foreign key (created_by_staff_id) references partner_staff (id) on delete set null;
  end if;
end $$;
alter table trial_jobs add column if not exists source_channel text;
alter table trial_jobs add column if not exists api_key_id text;
do $$ begin
  if not exists (select 1 from pg_constraint where conname = 'trial_jobs_source_channel_check') then
    alter table trial_jobs add constraint trial_jobs_source_channel_check check (source_channel in ('api', 'lk', 'try', 'public'));
  end if;
end $$;

-- Канал старых заданий: загрузка в кабинете подписана номером `lk-<id>` (`lib/lk/upload.ts`), прочие партнёрские — API, без партнёра — публичный /try.
update trial_jobs set source_channel = case
    when partner_id is null then 'public'
    when partner_ref like 'lk-%' then 'lk'
    else 'api' end
  where source_channel is null;

-- «Агент видит свои задания» и отчёты по автору (зона З).
create index if not exists trial_jobs_partner_author_idx on trial_jobs (partner_id, created_by_staff_id, created_at desc) where partner_id is not null;

-- Старые задания кабинета (решения директора №2, п. 3): legacy = true ставится ОДИН раз — когда колонку добавляют; повторный прогон новых не трогает.
-- Покупательская ссылка старого задания открывается как раньше; править старое — только из сессии кабинета компании (`lib/access/jobs.ts`).
do $$ begin
  if not exists (select 1 from information_schema.columns where table_name = 'trial_jobs' and column_name = 'legacy' and table_schema = current_schema()) then
    alter table trial_jobs add column legacy boolean not null default false;
    update trial_jobs set legacy = true where partner_id is not null and partner_ref like 'lk-%';
  end if;
end $$;

-- Номер задания партнёра (clientRef = partner_ref) уникален в паре «компания, сотрудник» (решения №2, п. 5): другой агент с тем же номером получает НОВОЕ задание,
-- чужое не возвращается. Ключ компании и задания до этой миграции — сотрудник 0. Поиск «уже есть такое» у приёма (зона В) — по той же тройке.
-- Имя индекса прежнее (из 067): 067 при повторном прогоне делает `create … if not exists` по имени и новый индекс не трогает (иначе упал бы на «дублях» двух агентов).
do $$ begin
  if not exists (select 1 from pg_indexes where indexname = 'trial_jobs_partner_ref_uq' and schemaname = current_schema() and indexdef like '%created_by_staff_id%') then
    drop index if exists trial_jobs_partner_ref_uq;
    create unique index trial_jobs_partner_ref_uq on trial_jobs (partner_id, coalesce(created_by_staff_id, 0), partner_ref) where partner_id is not null;
  end if;
end $$;
